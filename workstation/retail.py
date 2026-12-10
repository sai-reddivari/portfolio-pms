"""Set up the retail paper book and run its market-data imports."""
import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg

from .accounting.booking import PAPER_DATE, book_retail_demo
from .market_data.history import process_history
from .market_data.kalshi import NEW_YORK, request_history
from .market_data.price_history import DATABASE
from .reports.retail import retail_report
from .security_master.setup import register_markets
from .storage.migrations import apply_sql
from .storage.postgres import prepare


DIRECTORY = Path(__file__).parent


def book_example(db, database=DATABASE, through=PAPER_DATE):
    markets = json.loads((DIRECTORY / "fixtures/retail_markets.json").read_text())["markets"]
    ids = register_markets(markets, database)
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(38041,1)")
        apply_sql(db, DIRECTORY / "market_data" / "market_data.sql")
        for market in markets:
            identity = (ids[market["ticker"]], market["ticker"], market["series_ticker"],
                        market["event_ticker"], market["title"], market["rules_primary"],
                        market["open_time"], market["close_time"], market["notional_value_dollars"])
            db.execute("""INSERT INTO paper_market.instrument VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                          ON CONFLICT (instrument_id) DO NOTHING""", identity)
            saved = db.execute("SELECT ticker FROM paper_market.instrument WHERE instrument_id=%s",
                               identity[:1]).fetchone()
            if saved[0] != market["ticker"]:
                raise ValueError("Kalshi master ID conflict")
            if through != PAPER_DATE:
                request_history(db,identity[0],through)
        book_retail_demo(db, ids)
        db.execute("GRANT USAGE ON SCHEMA paper_book TO saix_reader")
        db.execute("GRANT SELECT ON ALL TABLES IN SCHEMA paper_book TO saix_reader")
    return ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=date.fromisoformat, default=PAPER_DATE)
    parser.add_argument("--book-only", action="store_true")
    args = parser.parse_args()
    if not PAPER_DATE <= args.through <= datetime.now(timezone.utc).astimezone(NEW_YORK).date():
        parser.error("Select a date from paper inception through today.")
    with psycopg.connect(**prepare(), user="saix_owner", autocommit=True) as db:
        book_example(db, through=args.through)
        if not args.book_only:
            errors = process_history(db)
            if errors:
                raise SystemExit("Booked; pricing pending. " + " | ".join(errors))
        report = retail_report(db)
        print(f"{report['portfolio']}: {len(report['fills'])} paper fills, USD {report['cash']} cash")


if __name__ == "__main__":
    main()
