"""Offline fixtures for the automated listed paper close."""
from contextlib import closing, nullcontext
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from psycopg.pq import TransactionStatus

from . import listed_close as close

DAY = date(2026, 12, 17)
BEFORE = datetime(2026, 12, 17, 22, 9, tzinfo=timezone.utc)
NOW = BEFORE + timedelta(minutes=1)
ITEM = {"instrument_id": 1, "symbol": "SPY", "currency": "USD"}
SQL = (Path(close.daily_prices.__file__).parent / "daily_price_data.sql").read_text()


def price(basis, *, symbol="SPY", price=101.5, stamp=NOW):
    return (1, symbol, str(DAY), "FMP", basis, 100, 103, 98, price, 1000, 101,
            "USD", "USD per share", close.daily_prices.FMP + close.LISTED_BASES[basis], stamp.isoformat())


def database(path, schema, rows=()):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(schema)
        if rows:
            db.executemany(close.PRICE_INSERT, rows)


def records(path, table):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(f"SELECT * FROM {table}").fetchall()


class ListedCloseTest(unittest.TestCase):
    def test_gate_uses_new_york_schedule_and_2026_market_calendar(self):
        self.assertEqual(close._candidate(BEFORE), (None, "before_close_window"))
        self.assertEqual(close._candidate(NOW), (DAY, None))
        self.assertEqual(close._candidate(NOW + timedelta(days=8)), (None, "non_session"))
        self.assertEqual(close._candidate(NOW + timedelta(days=16)), (None, "calendar"))
        self.assertEqual(close.run(Mock(), NOW.replace(tzinfo=None))["reason"], "invalid_clock")

    def test_open_session_and_wrong_identity_or_receipt_fail_validation(self):
        lower = NOW - timedelta(hours=1, minutes=10)
        self.assertTrue(close._valid_price(price("AS_TRADED", stamp=lower), ITEM, "AS_TRADED", DAY, NOW))
        cases = (price("AS_TRADED", stamp=lower - timedelta(seconds=1)),
                 price("AS_TRADED", stamp=NOW + timedelta(seconds=1)),
                 price("AS_TRADED", symbol="QQQ"))
        for row in cases:
            self.assertFalse(close._valid_price(row, ITEM, "AS_TRADED", DAY, NOW))

    def test_only_the_missing_basis_is_copied_from_a_fresh_capture(self):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            prices, scratch, catalog = work / "prices", work / "scratch", work / "catalog"
            original = price("AS_TRADED")
            new_adjusted = price("ADJUSTED")
            database(prices, SQL, [original])

            def refresh(staged_catalog, destination, start, end, symbols, *, since):
                self.assertEqual((staged_catalog, destination, start, end, symbols, since),
                                 (catalog, scratch, DAY, DAY, ["SPY"], DAY))
                database(scratch, SQL, [price("AS_TRADED", price=102), new_adjusted])

            with patch.object(close.daily_prices, "refresh", side_effect=refresh) as fetch, \
                    patch.object(close.price_catalog, "publish_coverage"), \
                    patch.object(close, "datetime", wraps=datetime) as clock:
                clock.now.return_value = NOW
                close._stage_prices(catalog, prices, scratch, {"SPY": ITEM}, [DAY], NOW)
                close._stage_prices(catalog, prices, scratch, {"SPY": ITEM}, [DAY], NOW)
            fetch.assert_called_once()
            self.assertCountEqual(records(prices, "daily_price_data"), [original, new_adjusted])

    def test_an_incomplete_capture_stays_out_of_the_stage(self):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            prices, scratch = work / "prices", work / "scratch"
            database(prices, SQL)
            database(scratch, SQL, [price("AS_TRADED")])
            with patch.object(close.daily_prices, "refresh"), \
                    patch.object(close, "datetime", wraps=datetime) as clock, \
                    self.assertRaisesRegex(close.NotReady, "incomplete_price_capture"):
                clock.now.return_value = NOW
                close._stage_prices(work / "catalog", prices, scratch, {"SPY": ITEM}, [DAY], NOW)
            self.assertEqual(records(prices, "daily_price_data"), [])

    def test_a_retroactive_action_disappearance_fails_closed(self):
        with TemporaryDirectory() as directory:
            actions = Path(directory) / "actions"
            database(actions, close.corporate_actions.SCHEMA)
            with closing(sqlite3.connect(actions)) as db, db:
                db.execute("""INSERT INTO action_event(action_id,symbol,kind,ex_date,dividend)
                    VALUES ('existing','SPY','DIVIDEND','2026-12-16','1')""")

            def refresh_actions(symbols, start, end, *, database):
                with closing(sqlite3.connect(database)) as db, db:
                    db.execute("DELETE FROM action_event")
                    db.execute("INSERT INTO action_coverage VALUES ('SPY',?,?,'FMP',?)",
                               (str(start), str(end), NOW.isoformat()))

            with patch.object(close.corporate_actions, "refresh_actions", side_effect=refresh_actions), \
                    patch.object(close, "datetime", wraps=datetime) as clock, \
                    self.assertRaisesRegex(close.NotReady, "historical_action_revision"):
                clock.now.return_value = NOW
                close._stage_actions(actions, {"SPY"}, close.BASELINE, DAY, NOW)

    def test_promotion_appends_validated_capture_and_preserves_existing_rows(self):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            cat, prices, actions = (work / name for name in ("catalog", "prices", "actions"))
            stage_cat, stage_prices, stage_actions = (work / ("stage_" + path.name)
                                                     for path in (cat, prices, actions))
            catalog_schema = SQL + """CREATE TABLE securities (instrument_id INTEGER, provider_symbol TEXT);
                INSERT INTO securities VALUES (1,'SPY');
                CREATE TABLE daily_price_coverage(n INTEGER);
                INSERT INTO daily_price_coverage VALUES (1);"""
            old = price("AS_TRADED")
            added = price("ADJUSTED")
            database(cat, catalog_schema)
            database(prices, SQL, [old])
            database(actions, close.corporate_actions.SCHEMA)
            for live, stage in ((cat, stage_cat), (prices, stage_prices), (actions, stage_actions)):
                close._copy(live, stage)
            with closing(sqlite3.connect(stage_cat)) as db, db:
                db.execute("UPDATE daily_price_coverage SET n=2")
            with closing(sqlite3.connect(stage_prices)) as db, db:
                db.execute(close.PRICE_INSERT, added)
            with closing(sqlite3.connect(stage_actions)) as db, db:
                db.execute("INSERT INTO action_coverage VALUES ('SPY','2026-10-01',?,'FMP',?)",
                           (str(DAY), NOW.isoformat()))
            with patch.multiple(close, CATALOG=cat, PRICES=prices, ACTIONS=actions):
                close._promote(stage_cat, stage_prices, stage_actions)
                close._promote(stage_cat, stage_prices, stage_actions)
                with closing(sqlite3.connect(prices)) as db, db:
                    db.execute("UPDATE daily_price_data SET close=999 WHERE price_basis='AS_TRADED'")
                with self.assertRaisesRegex(close.NotReady, "cache_changed"):
                    close._promote(stage_cat, stage_prices, stage_actions)
            self.assertEqual(records(cat, "daily_price_coverage"), [(2,)])
            self.assertEqual(len(records(actions, "action_coverage")), 1)
            self.assertCountEqual([r[8] for r in records(prices, "daily_price_data")], [999, added[8]])

    def test_pending_proposals_prevent_any_provider_acquisition(self):
        db = Mock(autocommit=True, info=SimpleNamespace(transaction_status=TransactionStatus.IDLE))
        db.execute.return_value.fetchone.return_value = (True,)
        with patch.object(close, "_cutoffs", return_value=(close.BASELINE, close.BASELINE)), \
                patch.object(close, "_copy") as stage:
            result = close.run(db, NOW)
        self.assertEqual(result["reason"], "pending_listed_proposal")
        stage.assert_not_called()

    def test_existing_book_snapshot_change_stops_promotion(self):
        db = Mock()
        db.transaction.return_value = nullcontext()
        instruments = {"SPY": ITEM}
        cutoffs = (close.BASELINE, close.BASELINE)
        with patch.object(close, "_lock"), patch.object(close, "_guard_proposals"), \
                patch.object(close, "_cutoffs", side_effect=[cutoffs, (DAY, DAY)]), \
                patch.object(close, "_sleeve_eod", side_effect=["before", "revised"]), \
                patch.object(close, "_guard_reference", return_value=(set(), set())), \
                patch.object(close, "_verify_published_prices"), patch.object(close.reference_sync, "sync"), \
                patch.object(close.institutional, "refresh_book"), patch.object(close.saix_book, "extend_reference"), \
                patch.object(close, "_promote") as promote, self.assertRaisesRegex(close.NotReady, "eod_reconciliation"):
            close._publish(db, cutoffs, DAY, None, None, None, instruments, None)
        promote.assert_not_called()

    def test_fx_failure_keeps_published_listed_close_and_hides_exception(self):
        db = Mock(autocommit=True, info=SimpleNamespace(transaction_status=TransactionStatus.IDLE))
        cutoffs = (close.BASELINE, close.BASELINE)
        items = [dict(ITEM, instrument_id=i, symbol=f"TEST{i}", instrument_type="EQUITY", provider="FMP")
                 for i in range(41)]
        order = []

        def publish(*args, core_enabled):
            self.assertIs(core_enabled, False)
            order.append("listed")

        def publish_fx(*args):
            order.append("fx")
            raise RuntimeError("provider error containing sensitive detail")

        with TemporaryDirectory() as directory:
            work = Path(directory)
            cat, prices, actions = (work / name for name in ("catalog", "prices", "actions"))
            database(cat, "CREATE TABLE fixture (id INTEGER);")
            database(prices, SQL)
            database(actions, close.corporate_actions.SCHEMA)
            with patch.multiple(close, CATALOG=cat, PRICES=prices, ACTIONS=actions), \
                    patch.object(close, "_cutoffs", return_value=cutoffs), patch.object(close, "_guard_proposals"), \
                    patch.object(close.corporate_actions, "eligible_symbols", return_value=[i["symbol"] for i in items]), \
                    patch.object(close.daily_prices, "instruments", return_value=items), \
                    patch.object(close, "_stage_prices") as staged, patch.object(close, "_stage_actions"), \
                    patch.object(close, "_publish", side_effect=publish), \
                    patch.object(close, "_publish_fx", side_effect=publish_fx):
                result = close.run(db, NOW)
        self.assertEqual(order, ["listed", "fx"])
        self.assertEqual(staged.call_args.args[4], [DAY])
        self.assertEqual(result, {"state": "READY", "reason": "published", "session": str(DAY),
                                  "through": str(DAY), "symbols": 41, "fx": "unavailable"})

    def test_ready_current_is_json_safe_and_skips_capture(self):
        db = Mock(autocommit=True, info=SimpleNamespace(transaction_status=TransactionStatus.IDLE))
        with patch.object(close, "_cutoffs", return_value=(DAY, DAY)), patch.object(close, "_copy") as stage:
            result = close.run(db, NOW)
        self.assertEqual(json.loads(json.dumps(result)),
                         {"state": "READY", "reason": "already_current", "session": str(DAY), "through": str(DAY)})
        stage.assert_not_called()


if __name__ == "__main__":
    unittest.main()
