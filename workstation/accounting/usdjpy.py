"""Book the frozen USD/JPY spot replay and a separately funded forward paper trial."""
from datetime import date, datetime
from decimal import Decimal
import json
import os
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from .booking import _begin_booking
from .strategy import ensure_hierarchy, FX_PORTFOLIO, FX_HISTORY, FX_FORWARD
from ..research import usdjpy_replay as research
from ..storage.migrations import apply_sql

SOURCE = "USDJPY_FROZEN_REFERENCE_V1"
FORWARD_START = date(2026, 12, 10)
DEFAULT_RESEARCH = Path.home() / "CQF/ML and Data Science/Module 4/USDJPY Upside Forecasting"
SUMMARY = Path(__file__).resolve().parents[1] / "research/usdjpy_replay_summary.json"
ZERO = Decimal(0)


def _create_accounts(db):
    db.execute("INSERT INTO paper_book.portfolio(name) VALUES (%s) ON CONFLICT DO NOTHING", (FX_PORTFOLIO,))
    pid, = db.execute("SELECT portfolio_id FROM paper_book.portfolio WHERE name=%s", (FX_PORTFOLIO,)).fetchone()
    ensure_hierarchy(db)
    accounts = {}
    for strategy, name in ((FX_HISTORY,"Replay JPY Cash"),(FX_FORWARD,"Forward JPY Cash")):
        db.execute("""INSERT INTO paper_book.account(portfolio_id,name,currency) VALUES (%s,%s,'JPY')
                      ON CONFLICT DO NOTHING""", (pid,name))
        account = db.execute("""SELECT a.account_id,d.sleeve_id FROM paper_book.account a
            JOIN paper_book.strategy_directory d USING(portfolio_id)
            WHERE a.portfolio_id=%s AND a.name=%s AND a.currency='JPY' AND d.strategy=%s""",
                             (pid,name,strategy)).fetchone()
        if account is None:
            raise ValueError("FX account, settlement currency or strategy mapping is missing")
        accounts[strategy] = (pid,*account)
    return accounts


def _seed(db, ids, day):
    booking, created = _begin_booking(db,*ids,day,SOURCE,"JPY-SEED",{"currency":"JPY","funding":"1500000"},
                                      account_currency="JPY")
    if created:
        db.execute("INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES (%s,'FUNDING',%s)",
                   (booking,research.SEED))


def _book_leg(db, ids, instrument_id, trade, opening=None):
    buying = opening is None
    signed = Decimal(trade["units_usd"]) * (1 if buying else -1)
    price = Decimal(trade["simulated_ask"] if buying else trade["simulated_bid"])
    reference = Decimal(trade["entry_reference_jpy_per_usd"] if buying else trade["exit_reference_jpy_per_usd"])
    filled = datetime.fromisoformat(trade["entered_at"] if buying else trade["exited_at"])
    decision = datetime.fromisoformat(trade["decision_at"])
    source = "BOJ 17:00 Tokyo midpoint + half spread" if buying else "FMP 17:00 New York close − half spread"
    external = trade["decision"] + (":ENTRY" if buying else ":EXIT")
    request = dict(instrument_id=instrument_id,signed_usd=str(signed),jpy_per_usd=str(price),fee_jpy=str(research.FEE),
                   decision_at=decision.isoformat(),filled_at=filled.isoformat(),reference=str(reference),source=source,
                   opening_booking_id=opening)
    booking, created = _begin_booking(db,*ids,filled.astimezone(research.ET).date(),SOURCE,external,request,
                                      account_currency="JPY")
    if created:
        db.execute("""INSERT INTO paper_book.fx_spot_fill
            (booking_id,instrument_id,decision_at,filled_at,usd_quantity,jpy_per_usd,reference_jpy_per_usd,
             fee_jpy,price_source,opening_booking_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                   (booking,instrument_id,decision,filled,signed,price,reference,research.FEE,source,opening))
        db.execute("""INSERT INTO paper_book.cash_entry(booking_id,kind,amount)
            VALUES (%s,'PRINCIPAL',%s),(%s,'FEE',%s)""", (booking,-signed*price,booking,-research.FEE))
    return booking


def _check_ledger(db, replay_account, snapshot):
    count, usd = db.execute("""SELECT count(*),coalesce(sum(f.usd_quantity),0)
        FROM paper_book.fx_spot_fill f JOIN paper_book.booking b USING(booking_id)
        WHERE b.account_id=%s AND b.source=%s""",(replay_account,SOURCE)).fetchone()
    cash, = db.execute("""SELECT sum(c.amount) FROM paper_book.cash_entry c
        JOIN paper_book.booking b USING(booking_id) WHERE b.account_id=%s AND b.source=%s""",
                       (replay_account,SOURCE)).fetchone()
    if count != 2*snapshot["trades"] or usd != ZERO or cash != Decimal(snapshot["ending_jpy"]):
        raise ValueError("USD/JPY paper history does not reconcile to the frozen replay")


def setup(db, research_root=None):
    """Atomic, payload-checked import. Once booked the server can run without private source files."""
    frozen = json.loads(SUMMARY.read_text())
    root = Path(research_root or os.environ.get("USDJPY_RESEARCH_ROOT") or DEFAULT_RESEARCH)
    with db.transaction():
        apply_sql(db,Path(__file__).with_suffix(".sql"))
        existing = db.execute("""SELECT historical_account_id,provenance FROM paper_book.fx_replay r
            JOIN paper_book.portfolio p USING(portfolio_id) WHERE p.name=%s""",(FX_PORTFOLIO,)).fetchone()
        if existing:
            if existing[1] != frozen["source_sha256"]:
                raise ValueError("USD/JPY source versions changed; assign a new replay version")
            _check_ledger(db,existing[0],frozen["cases"]["signal"])
            return True
        # A clean shared installation still serves the other paper books.
        if not root.is_dir():
            if research_root is not None:
                raise FileNotFoundError(root)
            return False
        threshold, predictions, sessions, fixes = research.sources(root)
        summary, audit = research.replay(threshold,predictions,sessions,fixes,research.PRIMARY_SPREAD)
        instrument = db.execute("""SELECT instrument_id FROM paper_ref.instrument
            WHERE base_currency='USD' AND quote_currency='JPY' AND instrument_subtype='FX_SPOT'""").fetchall()
        if len(instrument) != 1:
            raise ValueError("Expected exactly one USD/JPY spot security-master identity")
        iid = instrument[0][0]
        first, last = min(sessions),max(sessions)
        accounts = _create_accounts(db)
        history, forward = accounts[FX_HISTORY], accounts[FX_FORWARD]
        _seed(db,history,date.fromisoformat(first))
        _seed(db,forward,FORWARD_START)
        for trade in audit["trades"]:
            opening = _book_leg(db,history,iid,trade)
            _book_leg(db,history,iid,trade,opening)
        _check_ledger(db,history[1],frozen["cases"]["signal"])
        if summary["net_jpy"]!=Decimal(frozen["cases"]["signal"]["net_jpy"]):
            raise ValueError("Replay economics changed")
        db.execute("""INSERT INTO paper_book.fx_replay
            (portfolio_id,historical_account_id,forward_account_id,instrument_id,first_session,last_session,
             initial_fix,final_fix,model,threshold,provenance) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                   (history[0],history[1],forward[1],iid,first,sessions[last]["next_date"],sessions[first]["close"],
                    sessions[last]["next_close_px"],"nw_catboost",threshold,Jsonb(frozen["source_sha256"])))
    return True


if __name__ == "__main__":
    from ..storage.postgres import prepare
    with psycopg.connect(**prepare(),user="saix_owner",autocommit=True) as connection:
        print("USD/JPY replay reconciled" if setup(connection) else "Original replay files required")

