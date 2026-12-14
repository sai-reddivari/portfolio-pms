"""One-time, restartable Dec 10 paper opening-price verification and booking task."""
import argparse
from contextlib import closing
from datetime import datetime, time, timedelta
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time as clock

import psycopg

from .corporate_actions import ACTION_DB, refresh_actions
from .institutional import OPENING, ROOT, read_targets, refresh_book
from .strategy_proposals import EASTERN, EXECUTION_SESSION
from ..market_data.daily_prices import DATABASE, PRICE_DATABASE, refresh
from ..storage.postgres import PRIVATE, prepare
from ..storage.reference_sync import sync

STATUS=ROOT/"output"/"institutional-closeout-status.json"
LOCK=ROOT/".local-runtime"/"strategy-closeout.lock"
FIRST=datetime.combine(EXECUTION_SESSION,time(16,5),EASTERN)
REVIEW_AT=FIRST+timedelta(days=3)
LABEL="com.portfolioworkstation.saix.institutional-closeouts.20261210"


def load_status():
    return json.loads(STATUS.read_text()) if STATUS.exists() else {}


def write_status(state, **fields):
    payload=dict(state=state,session=EXECUTION_SESSION.isoformat(),updated_at=datetime.now(EASTERN).isoformat(),**fields)
    STATUS.parent.mkdir(parents=True,exist_ok=True)
    tmp=STATUS.with_name(f".{STATUS.name}.{os.getpid()}")
    tmp.write_text(json.dumps(payload,default=str,indent=2)+"\n")
    tmp.replace(STATUS)
    return payload


def receipts(db):
    return [dict(proposal_id=k,booking_id=b,symbol=s,quantity=n,price=p,fee=f) for k,b,s,n,p,f in db.execute("""
        SELECT q.proposal_id,b.booking_id,q.symbol,q.signed_quantity,f.price,f.fee
        FROM paper_book.listed_trade_proposal q LEFT JOIN paper_book.booking b
        ON b.account_id=q.account_id AND b.source='INSTITUTIONAL_CSV' AND b.external_id=q.proposal_id
        LEFT JOIN paper_book.listed_fill f USING(booking_id) WHERE q.execution_session=%s
        ORDER BY q.proposal_id""",(EXECUTION_SESSION,))]


def refresh_once(db):
    if datetime.now(EASTERN)<FIRST:
        raise ValueError("The verified-session check is not yet due")
    symbols={r["symbol"] for r in read_targets()[0]}
    # Acquire only this session. A delayed observation leaves the entire fill batch pending.
    with closing(sqlite3.connect(PRICE_DATABASE.resolve().as_uri()+"?mode=ro",uri=True)) as p:
        captured={s for s,stamp in p.execute("""SELECT symbol,retrieved_at FROM daily_price_data WHERE
            session=? AND provider='FMP' AND price_basis='AS_TRADED' AND open>0 AND close>0""",
            (str(EXECUTION_SESSION),)) if stamp and datetime.fromisoformat(stamp)>=FIRST-timedelta(minutes=5)}
    if symbols-captured:
        refresh(DATABASE,PRICE_DATABASE,EXECUTION_SESSION,EXECUTION_SESSION,sorted(symbols-captured),since=EXECUTION_SESSION)
    with closing(sqlite3.connect(ACTION_DB.resolve().as_uri()+"?mode=ro",uri=True)) as a:
        covered={s for s, in a.execute("""SELECT DISTINCT symbol FROM action_coverage
            WHERE start<=? AND through>=? AND provider='FMP'""",(str(OPENING),str(EXECUTION_SESSION)))}
    if symbols-covered:
        refresh_actions(sorted(symbols-covered),OPENING,EXECUTION_SESSION)
    with db.transaction():
        sync(db)
        refresh_book(db,EXECUTION_SESSION)
        tickets=receipts(db)
        if len(tickets)!=2 or not all(t['booking_id'] for t in tickets):
            raise RuntimeError("Close-out receipts do not reconcile")
        return tickets


def wait_until(moment):
    while (remaining:=(moment-datetime.now(EASTERN)).total_seconds())>0:
        clock.sleep(min(60,remaining))


def run():
    LOCK.parent.mkdir(parents=True,exist_ok=True)
    with LOCK.open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        state=load_status()
        if state.get("state") in {"BOOKED","REVIEW_REQUIRED"}:
            if sys.platform=="darwin" and os.getppid()==1:
                # A launchctl submit job is kept alive by launchd. Retire this
                # one-shot label once the immutable terminal receipt is on disk.
                subprocess.run(["/bin/launchctl","remove",LABEL],capture_output=True)
            return
        attempts=int(state.get("attempts",0))
        next_check=max(FIRST,datetime.fromisoformat(state['next_check']) if state.get('next_check') else FIRST)
        while datetime.now(EASTERN)<REVIEW_AT:
            write_status("WAITING",pid=os.getpid(),attempts=attempts,next_check=next_check,
                         message="Pending completed-session opening prices and corporate-action coverage")
            wait_until(next_check)
            if datetime.now(EASTERN)>=REVIEW_AT: break
            attempts+=1
            try:
                with psycopg.connect(**prepare(),user="saix_owner",autocommit=True) as db:
                    tickets=receipts(db)
                    if len(tickets)!=2:
                        raise ValueError("Expected two staged proposals")
                    if not all(t['booking_id'] for t in tickets):
                        tickets=refresh_once(db)
                write_status("BOOKED",attempts=attempts,receipts=tickets)
                return
            except (OSError,ValueError,RuntimeError,psycopg.Error,sqlite3.Error,subprocess.SubprocessError) as exc:
                # Credentials or full vendor payloads can occur inside provider exceptions.
                # Store only the failure class and retry time in the browsable receipt.
                delay=min(3600,300*2**min(attempts-1,4))
                next_check=min(datetime.now(EASTERN)+timedelta(seconds=delay),REVIEW_AT)
                write_status("RETRYING",pid=os.getpid(),attempts=attempts,error_type=type(exc).__name__,
                             next_check=next_check,message="Incomplete verified data or local database unavailable")
                wait_until(next_check)
        write_status("REVIEW_REQUIRED",attempts=attempts,message="Three-day verification window elapsed; proposals remain dated December 10")


def arm():
    if load_status().get("state") in {"BOOKED","REVIEW_REQUIRED"}:
        return
    with psycopg.connect(host=str(PRIVATE),dbname="postgres",user="saix_reader") as db:
        if not db.execute("SELECT to_regclass('paper_book.listed_trade_proposal')").fetchone()[0]:
            return
        tickets=receipts(db)
    if len(tickets)!=2:
        return
    if all(t['booking_id'] for t in tickets):
        write_status("BOOKED",receipts=tickets)
        return
    # Start in the active workstation so module imports and provider configuration resolve.
    if sys.platform=="darwin":
        if subprocess.run(["/bin/launchctl","list",LABEL],capture_output=True).returncode==0:
            return
        subprocess.run(["/bin/launchctl","submit","-l",LABEL,"--",sys.executable,"-B","-c",
                       "import os,sys;os.chdir(sys.argv[1]);from workstation.accounting.strategy_closeout_worker import run;run()",
                       str(ROOT)],check=True)
    else:
        subprocess.Popen([sys.executable,"-B","-m","workstation.accounting.strategy_closeout_worker","--run"],
                         cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                         start_new_session=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",action="store_true")
    if parser.parse_args().run: run()
    else: arm()
