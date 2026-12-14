"""Stage the reviewed December 10 paper close-out example from the Dec 9 position snapshot."""
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from .strategy import ensure_hierarchy

DECISION_SESSION = date(2026,12,9)
EXECUTION_SESSION = date(2026,12,10)
EASTERN = ZoneInfo("America/New_York")
PROPOSALS = (
    ("TLT", -814, 8146, "Global Macro", "Trim long US Treasury duration"),
    ("HYG",-3205, 3205, "US Fixed Income", "Close the high-yield credit position"),
)


def stage(db):
    ensure_hierarchy(db)
    with db.transaction():
        for symbol,quantity,expected,strategy,purpose in PROPOSALS:
            key = f"institutional:20261210:core:{symbol}:opening"
            row = db.execute("""SELECT portfolio_id,account_id,sleeve_id,instrument_id,h.quantity
                FROM paper_book.position_performance_eod h
                JOIN paper_book.strategy_directory d USING(portfolio_id,sleeve_id)
                JOIN paper_book.listed_instrument i USING(instrument_id)
                WHERE h.session=%s AND i.symbol=%s AND d.strategy=%s AND d.sub_strategy='Core'""",
                (DECISION_SESSION,symbol,strategy)).fetchone()
            if not row or row[4]!=expected:
                raise ValueError(f"Proposed {symbol} size requires review against current holdings")
            if db.execute("SELECT 1 FROM paper_book.listed_trade_proposal WHERE proposal_id=%s",(key,)).fetchone():
                continue
            decided = datetime.now(EASTERN)
            if decided>=datetime.combine(EXECUTION_SESSION,time(9,30),EASTERN):
                raise ValueError("The planned opening auction has passed; a new decision date is required")
            db.execute("""INSERT INTO paper_book.listed_trade_proposal
                (proposal_id,portfolio_id,account_id,sleeve_id,instrument_id,as_of_session,decided_at,
                 execution_session,symbol,signed_quantity,held_quantity,execution_basis,purpose)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'AS_TRADED_OPEN',%s)""",
                (key,*row[:4],DECISION_SESSION,decided,EXECUTION_SESSION,symbol,quantity,expected,purpose))


def book_verified(db):
    """Import approved dated proposals once official open and closing history are published."""
    import csv
    from io import StringIO
    from .trade_import import COLUMNS, import_csv
    if datetime.now(EASTERN)<datetime.combine(EXECUTION_SESSION,time(16,0),EASTERN):
        raise ValueError("Closing history for the approved execution session is not final yet")
    stream = StringIO()
    out = csv.writer(stream)
    out.writerow(COLUMNS)
    with db.transaction():
        proposals = db.execute("""SELECT p.proposal_id,p.execution_session,s.name,p.symbol,p.signed_quantity
            FROM paper_book.listed_trade_proposal p JOIN paper_book.sleeve s USING(sleeve_id)
            WHERE p.execution_session=%s ORDER BY p.proposal_id""", (EXECUTION_SESSION,)).fetchall()
        if not proposals:
            raise ValueError("No staged close-out proposals")
        out.writerows(proposals)
        stream.seek(0)
        receipts = import_csv(db,stream)
        if db.execute("SELECT to_regclass('paper_book.hedge_ticket') IS NOT NULL").fetchone()[0]:
            from .hedge_orders import reassess
            reassess(db)
        return receipts


if __name__=="__main__":
    import argparse
    import psycopg
    from ..storage.postgres import prepare
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--book-verified",action="store_true")
    args = parser.parse_args()
    with psycopg.connect(**prepare(),user="saix_owner") as db:
        if args.book_verified:
            print(book_verified(db))
        else:
            stage(db)
