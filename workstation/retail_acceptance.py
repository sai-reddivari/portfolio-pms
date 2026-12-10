"""Exercise a missing-price retry and duplicate import in a rolled-back workshop transaction."""
import sqlite3
import tempfile
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import psycopg

from .accounting.booking import PAPER_DATE
from .storage.postgres import prepare
from .market_data.price_history import DATABASE
from .market_data.history import process_history
from .retail import book_example
from .market_data.kalshi import session_end
from .reports.retail import valued_retail


def main():
    # Copy the seed catalog with SQLite's snapshot API. The test uses the existing paper book.
    with tempfile.TemporaryDirectory() as tmp:
        catalog = Path(tmp) / "master.sqlite"
        with closing(sqlite3.connect(DATABASE.resolve().as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(catalog)) as dest:
                src.backup(dest)
        with psycopg.connect(**prepare(),user="saix_owner",autocommit=True) as db:
            with db.transaction(force_rollback=True):
                ids = book_example(db, catalog)
                book_example(db, catalog)
                baseline = valued_retail(db)
                assert len(baseline["fills"]) == 2 and len(baseline["cash_entries"]) == 5
                assert len(baseline["positions"]) == 2 and all(h["quantity"] == 100 for h in baseline["positions"])
                assert Decimal(baseline["cash"]) == Decimal("4910.63")
                # Clear only the two test marks inside this rolled-back transaction.
                end = session_end(PAPER_DATE)
                for instrument in ids.values():
                    db.execute("DELETE FROM paper_market.daily_bar WHERE instrument_id=%s AND period_end=%s",
                               (instrument,end))
                    db.execute("""UPDATE paper_market.history_request SET status='pending'
                                  WHERE instrument_id=%s AND through_at=%s""",(instrument,end))
                with patch("workstation.market_data.history.daily_bars",side_effect=TimeoutError("test outage")):
                    assert len(process_history(db)) == 2
                missing = valued_retail(db)
                assert missing["nav"] is None and missing["cash"] == baseline["cash"]
                assert len(missing["positions"]) == 2
                simulated_bar = [(end,Decimal(".40"),Decimal(".42"),None,Decimal(0))]
                with patch("workstation.market_data.history.daily_bars",return_value=simulated_bar):
                    assert process_history(db) == []
                recovered = valued_retail(db)
                assert recovered["nav"] == Decimal("4992.63")
                assert recovered["fills"] == baseline["fills"]
            print("Verified retry, cash, positions, marks, NAV and duplicate import; rolled back test data.")


if __name__ == "__main__":
    main()
