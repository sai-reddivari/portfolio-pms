"""Offline refresh regression tests for coverage, chronology and ledger retries."""
import json
import unittest
from io import BytesIO
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from unittest.mock import patch
from urllib.error import HTTPError

from . import market_refresh, perp_refresh

AT = datetime(2026, 12, 16, 22, tzinfo=timezone.utc)


class Result:
    def __init__(self, rows=(), rowcount=0):
        self.rows = rows
        self.rowcount = rowcount

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class PaperDB:
    def __init__(self, *, binaries=(), perps=(), fail_booking=None):
        self.binaries = binaries
        self.perps = perps
        self.quotes = {}
        self.marks = {}
        self.bookings = []
        self.funding = {}
        self.cash = []
        self.fail_booking = fail_booking

    @contextmanager
    def transaction(self):
        snapshot = deepcopy((self.quotes, self.marks, self.bookings, self.funding, self.cash))
        try:
            yield
        except Exception:
            self.quotes, self.marks, self.bookings, self.funding, self.cash = snapshot
            raise

    def execute(self, query, params=()):
        sql = " ".join(query.split())
        if "FROM paper_book.positions GROUP BY" in sql:
            return Result(self.binaries)
        if sql.startswith("INSERT INTO paper_market.binary_quote"):
            return self._insert_quote(self.quotes, params)
        if "SELECT yes_bid,yes_ask FROM paper_market.binary_quote" in sql:
            return Result([self.quotes[params]])
        if sql.startswith("INSERT INTO paper_market.perp_mark"):
            return self._insert_quote(self.marks, params)
        if "SELECT mark,mark_basis FROM paper_market.perp_mark" in sql:
            return Result([self.marks[params]])
        if sql.startswith("SELECT f.booking_id,f.ticker"):
            return Result(self.perps)
        if sql.startswith("SELECT account_id FROM paper_book.account"):
            return Result([(params[0],)])
        if sql.startswith("SELECT f.booking_id FROM paper_book.perp_fill"):
            return Result([(fill.booking_id,) for fill in self.perps
                           if fill.account_id == params[0] and fill.opened_at < params[1]])
        if sql.startswith("SELECT p.opening_booking_id"):
            fill_ids = {fill.booking_id for fill in self.perps if fill.account_id == params[0]}
            return Result([(*key, *values) for key, values in self.funding.items()
                           if key[0] in fill_ids and key[1] <= params[1]])
        if sql.startswith("INSERT INTO paper_book.perp_funding"):
            _, bid, instant, rate, price, amount = params
            self.funding[bid, instant] = rate, price, amount
            return Result(rowcount=1)
        if sql.startswith("INSERT INTO paper_book.cash_entry"):
            self.cash.append(params)
            return Result(rowcount=1)
        raise AssertionError(sql)

    @staticmethod
    def _insert_quote(target, params):
        key, value = tuple(params[:2]), tuple(params[2:])
        if key in target:
            return Result()
        target[key] = value
        return Result(rowcount=1)

    def begin_booking(self, db, pid, aid, sid, day, source, ref, request):
        if any(a == aid and d > day for a, d, _ in self.bookings):
            raise ValueError("Backdated input requires a chronological replay of the account")
        if request["opening_booking_id"] == self.fail_booking:
            raise ValueError("Simulated booking failure")
        self.bookings.append((aid, day, ref))
        return len(self.bookings), True


def binary(ticker, **changes):
    market = dict(ticker=ticker, market_type="binary", notional_value_dollars="1.0000",
                  open_time=(AT - timedelta(days=5)).isoformat(), close_time=(AT + timedelta(days=1)).isoformat(),
                  status="active", updated_time=(AT - timedelta(minutes=1)).isoformat(), yes_bid_dollars=".4",
                  yes_ask_dollars=".42", yes_bid_size_fp="2", yes_ask_size_fp="3")
    return dict(market, **changes)


class BinaryRefreshTest(unittest.TestCase):
    def test_fresh_open_quote_is_idempotent_and_other_market_states_are_reported(self):
        db = PaperDB(binaries=[(1, "ACTIVE", 2), (2, "CLOSED", 1), (3, "FINAL", 2), (4, "STALE", 1),
                              (5, "MISSING", 1), (6, "NO-TIME", 1), (7, "NO-SIZE", 1)])
        prior = (AT - timedelta(hours=1)).isoformat()
        markets = {
            "ACTIVE": binary("ACTIVE"),
            "CLOSED": binary("CLOSED", status="determined", result="yes", close_time=prior),
            "FINAL": binary("FINAL", status="finalized", result="no", settlement_value_dollars="0",
                            close_time=prior, settlement_ts=(AT - timedelta(minutes=10)).isoformat()),
            "STALE": binary("STALE", updated_time=prior),
            "NO-TIME": binary("NO-TIME", updated_time=None),
            "NO-SIZE": binary("NO-SIZE", yes_ask_size_fp="0"),
        }

        def provider(path, params=None):
            if path == "/exchange/status":
                return {"exchange_active": True, "trading_active": True}
            if path.endswith("/orderbook"):
                return {"orderbook_fp": {"yes_dollars": [], "no_dollars": []}}
            ticker = path.rsplit("/", 1)[-1]
            if ticker == "MISSING" or (ticker == "FINAL" and not path.startswith("/historical/")):
                raise HTTPError("https://example.test" + path, 404, "missing", {}, BytesIO())
            return {"market": markets[ticker]}

        with patch.object(market_refresh, "utc_now", return_value=AT), patch.object(market_refresh, "read_json", provider):
            first = market_refresh.refresh(db)
            second = market_refresh.refresh(db)
        self.assertEqual(first["coverage"], dict(open_instruments=7, marked_instruments=1, inserted_quotes=1))
        self.assertEqual(second["coverage"]["inserted_quotes"], 0)
        self.assertEqual(db.quotes, {(1, AT - timedelta(minutes=1)): (D(".4"), D(".42"))})
        self.assertEqual(db.cash, [])
        self.assertEqual({row["ticker"]: row["code"] for row in first["exceptions"]},
                         {"CLOSED": "market_closed", "FINAL": "final_result", "STALE": "quote_unavailable",
                          "MISSING": "market_missing", "NO-TIME": "quote_unavailable", "NO-SIZE": "quote_unavailable"})
        self.assertEqual(next(row for row in first["exceptions"] if row["ticker"] == "FINAL")["result"], "no")
        self.assertEqual(first["observations"][0]["timestamp_basis"], "provider_market_update")
        json.dumps(first)

    def test_active_market_with_stale_metadata_uses_direct_book_receipt(self):
        db = PaperDB(binaries=[(1, "ACTIVE", 1), (2, "CLOSED", 1)])
        receipt = AT + timedelta(seconds=3)
        requests = []

        def provider(path, params=None):
            requests.append((path, params))
            if path == "/exchange/status":
                return {"exchange_active": True, "trading_active": True}
            if path == "/markets/ACTIVE/orderbook":
                return {"orderbook_fp": {"yes_dollars": [[".31", "4"]], "no_dollars": [[".64", "6"]]}}
            ticker = path.rsplit("/", 1)[-1]
            return {"market": binary(ticker, updated_time=(AT - timedelta(days=1)).isoformat(),
                                     status=ticker.lower())}

        with patch.object(market_refresh, "utc_now", side_effect=[AT, AT, receipt, receipt]), \
                patch.object(market_refresh, "read_json", provider):
            result = market_refresh.refresh(db)
        self.assertEqual(db.quotes, {(1, receipt): (D(".31"), D(".36"))})
        self.assertEqual(result["observations"], [
            {"ticker": "ACTIVE", "instrument_id": 1, "portfolios": 1, "timestamp_basis": "orderbook_receipt",
             "observed_at": receipt.isoformat(), "received_at": receipt.isoformat()},
        ])
        self.assertEqual(requests, [("/markets/ACTIVE", None), ("/exchange/status", None),
                                    ("/markets/ACTIVE/orderbook", {"depth": 1}), ("/markets/CLOSED", None)])
        self.assertEqual(result["exceptions"][0]["code"], "market_closed")

    def test_direct_book_rejects_bad_depth_crossed_quotes_and_ticker_mismatch(self):
        responses = [
            {"orderbook_fp": {"yes_dollars": [[".50", "1"]], "no_dollars": [[".60", "1"]]}},
            {"orderbook_fp": {"yes_dollars": [[".20", "0"]], "no_dollars": [[".30", "1"]]}},
            {"ticker": "DIFFERENT", "orderbook_fp": {"yes_dollars": [[".20", "1"]], "no_dollars": [[".30", "1"]]}},
        ]
        for book in responses:
            with self.subTest(book=book):
                db = PaperDB(binaries=[(1, "ACTIVE", 1)])
                data = [{"market": binary("ACTIVE", updated_time=None)},
                        {"exchange_active": True, "trading_active": True}, book]
                with patch.object(market_refresh, "utc_now", return_value=AT), \
                        patch.object(market_refresh, "read_json", side_effect=data):
                    result = market_refresh.refresh(db)
                self.assertFalse(db.quotes)
                self.assertEqual(result["exceptions"][0]["code"], "quote_unavailable")

    def test_direct_book_requires_trading_available_on_market_exchange_index(self):
        db = PaperDB(binaries=[(1, "ACTIVE", 1)])
        data = [{"market": binary("ACTIVE", updated_time=None, exchange_index=1)},
                {"exchange_active": True, "trading_active": True,
                 "exchange_index_statuses": [{"exchange_index": 1, "exchange_active": True, "trading_active": False}]}]
        with patch.object(market_refresh, "utc_now", return_value=AT), \
                patch.object(market_refresh, "read_json", side_effect=data) as reader:
            result = market_refresh.refresh(db)
        self.assertEqual(reader.call_count, 2)
        self.assertFalse(db.quotes)
        self.assertIn("availability is unverified", result["exceptions"][0]["reason"])


def fill(bid, ticker, aid, opened):
    return perp_refresh.Fill(bid, ticker, bid, D("1"), opened, opened.replace(hour=21), aid, aid, aid)


class PerpRefreshTest(unittest.TestCase):
    def setUp(self):
        self.first = fill(1, "FIRST", 1, AT.replace(day=14, hour=20))
        self.second = fill(2, "SECOND", 1, AT.replace(day=15, hour=20))
        self.other = fill(3, "OTHER", 2, AT.replace(day=16, hour=20))
        self.days = {
            "FIRST": [14, 15, 16],
            "SECOND": [15, 16],
            "OTHER": [16],
        }

    def provider(self, path, params=None):
        if path == "/margin/funding_rates/historical":
            ticker = params["ticker"]
            return {"funding_rates": [
                {"market_ticker": ticker, "funding_time": AT.replace(day=day, hour=21).isoformat(),
                 "funding_rate": "0.01", "mark_price": "50"}
                for day in reversed(self.days[ticker])
            ]}
        ticker = path.rsplit("/", 1)[-1]
        return {"market": {"ticker": ticker, "asset_class": "Equities", "settlement_mark_price": {
            "price": "51", "ts_ms": int((AT - timedelta(minutes=30)).timestamp() * 1000)}}}

    def run_refresh(self, db):
        with patch.object(perp_refresh, "utc_now", return_value=AT), patch.object(perp_refresh, "read_json", self.provider), \
                patch.object(perp_refresh, "_begin_booking", db.begin_booking):
            return perp_refresh.refresh(db)

    def test_overlapping_account_funding_is_ordered_and_retry_is_idempotent(self):
        db = PaperDB(perps=[self.first, self.second, self.other])
        first = self.run_refresh(db)
        second = self.run_refresh(db)
        self.assertEqual(first["exceptions"], [])
        self.assertEqual(first["coverage"]["inserted_funding_bookings"], 6)
        self.assertEqual(first["coverage"]["inserted_marks"], 3)
        self.assertEqual([day.day for aid, day, _ in db.bookings if aid == 1], [14, 15, 15, 16, 16])
        self.assertEqual(second["coverage"]["inserted_funding_bookings"], 0)
        self.assertEqual(second["coverage"]["inserted_marks"], 0)
        self.assertEqual(len(db.cash), 6)
        json.dumps(first)

    def test_gap_blocks_entire_account_without_blocking_marks_or_another_account(self):
        self.days["SECOND"] = [16]
        db = PaperDB(perps=[self.first, self.second, self.other])
        result = self.run_refresh(db)
        self.assertEqual(result["coverage"]["completed_funding_accounts"], 1)
        self.assertEqual(result["coverage"]["inserted_marks"], 3)
        self.assertEqual(list(db.funding), [(3, AT.replace(hour=21))])
        self.assertEqual(result["exceptions"][0]["code"], "funding_gap_or_conflict")

    def test_error_during_funding_rolls_back_account_only(self):
        db = PaperDB(perps=[self.first, self.second, self.other], fail_booking=2)
        result = self.run_refresh(db)
        self.assertEqual(result["coverage"]["inserted_funding_bookings"], 1)
        self.assertEqual(result["coverage"]["inserted_marks"], 3)
        self.assertEqual(list(db.funding), [(3, AT.replace(hour=21))])
        self.assertEqual(len(db.cash), 1)
        self.assertEqual(result["exceptions"][0]["code"], "funding_write_failed")

    def test_stale_mark_does_not_block_finalized_funding(self):
        db = PaperDB(perps=[self.first])
        provider = self.provider

        def stale_mark(path, params=None):
            data = provider(path, params)
            if "market" in data:
                marked = data["market"]["settlement_mark_price"]
                marked["ts_ms"] -= 3 * 86400 * 1000
            return data

        self.provider = stale_mark
        result = self.run_refresh(db)
        self.assertEqual(result["coverage"]["inserted_funding_bookings"], 3)
        self.assertEqual(result["coverage"]["inserted_marks"], 0)
        self.assertEqual(result["exceptions"][0]["code"], "perp_mark_unavailable")


if __name__ == "__main__":
    unittest.main()
