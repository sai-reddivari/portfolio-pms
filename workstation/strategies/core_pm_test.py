"""Offline acceptance checks for illustrative core allocation."""
from datetime import date, timedelta
from decimal import Decimal as D
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from psycopg.pq import TransactionStatus

from . import core_pm as pm

DAY = date(2026, 12, 16)
NEXT = date(2026, 12, 17)
DECISION = pm.clock(DAY, "close") + timedelta(hours=2)
CLOSE = pm.clock(NEXT, "close")


def fixture():
    macro = dict.fromkeys(pm.COUNTRIES, "-.04")
    macro.update(TLT=".01", TIP=".01", EWA="-.07")
    equities = dict(XOM="-.08", MSFT="-.02", PG="-.03")
    bonds = dict(LQD=".002", VCIT=".002", FLOT="0", IEF=".008")
    return {
        s: dict(nav="1000000", cash="10000", positions={
            k: dict(close="100", held="1000", target=".1", return_5d=v, instrument_id=i)
            for i, (k, v) in enumerate(view.items())})
        for s, view in zip(pm.CORES, (macro, equities, bonds))
    }


class CorePlanTests(TestCase):
    def test_one_action_per_sleeve_and_budget(self):
        plan, _ = pm.plan(fixture(), NEXT)
        self.assertEqual([(d["symbol"], d["action"]) for d in plan],
                         [("EWA", "Trim"), ("XOM", "Trim"), ("IEF", "Buy")])
        self.assertLessEqual(sum(d["notional"] for d in plan)*1.02, 15000)

    def test_no_churn_and_thin_cash(self):
        book = fixture()
        book[pm.BONDS]["cash"] = "201"
        result, _ = pm.plan(book, NEXT, {(pm.MACRO, "EWA"), (pm.EQUITY, "XOM")})
        self.assertTrue(all(x["quantity"] == 0 for x in result))

    def test_fund_defensive_veto(self):
        book = fixture()
        book[pm.EQUITY]["positions"]["XOM"]["return_5d"] = ".10"
        result, _ = pm.plan(book, NEXT)
        self.assertEqual(result[1]["action"], "Hold")
        self.assertIn("blocks", result[1]["thesis"])

    def test_equal_markets_hold(self):
        book = fixture()
        for sleeve in book.values():
            for row in sleeve["positions"].values():
                row["return_5d"] = ".01"
        self.assertTrue(all(d["action"] == "Hold" for d in pm.plan(book, NEXT)[0]))

    def test_holiday_and_end_of_supported_calendar(self):
        self.assertEqual(pm.next_day(date(2026, 12, 24)), date(2026, 12, 28))
        self.assertIsNone(pm.next_day(date(2026, 12, 31)))

    def test_fill_gates(self):
        d = pm.plan(fixture(), NEXT)[0][-1]
        def reason(price="100", received=CLOSE, cash=5101, held=1000):
            return pm._block(d, D(price), received, D(cash), D(held), NEXT, CLOSE)
        self.assertIsNone(reason())
        self.assertTrue(reason("103"))
        self.assertTrue(reason("99", received=CLOSE-timedelta(minutes=1)))
        self.assertTrue(reason(received=CLOSE+timedelta(minutes=1)))
        self.assertTrue(reason(cash=5100))
        self.assertTrue(reason(held=500))

    def test_no_outside_close_execution(self):
        db = Mock()
        db.info.transaction_status = TransactionStatus.IDLE
        with self.assertRaises(ValueError):
            pm.execute_due(db, NEXT, previous=DAY)

    def test_future_fill_roundtrip_and_retry(self):
        book = fixture()
        plan = pm.plan(book, NEXT)[0]
        approved = dict(book=book, cooldown=[], review=dict(paper_enabled=True,
            execution_session=str(NEXT), decisions=plan, decided_at=DECISION.isoformat()))
        stored = {"plan/"+str(DAY): (json.loads(json.dumps(approved)), DECISION)}
        def save(db, key, target, now, payload):
            stored[key] = (payload, now)
        db = Mock()
        db.info.transaction_status = TransactionStatus.INTRANS
        now = CLOSE + timedelta(hours=1)
        def execute(sql, params=None):
            rows = Mock()
            if "clock_timestamp" in sql:
                rows.fetchone.return_value = (now,)
            elif "FOR UPDATE" in sql:
                rows.fetchone.return_value = (1, 2)
            elif "ANY" in sql:
                rows.fetchall.return_value = zip(pm.CORES, (5, 6, 7))
            else:
                rows.fetchone.return_value = (D("100"), CLOSE, D(10000), D(1000))
            return rows
        db.execute.side_effect = execute
        with patch.object(pm,"_saved",side_effect=lambda _, k: stored.get(k, (None,None))), \
                patch.object(pm, "_persist", side_effect=save), \
                patch.object(pm, "book_listed_fill", return_value=42) as book_fill, \
                patch.object(pm.institutional, "publish_eod") as publish:
            saved = stored["plan/"+str(DAY)][0]["review"]
            saved["paper_enabled"] = False
            self.assertEqual(pm.execute_due(db, NEXT, previous=DAY), [])
            saved["paper_enabled"] = True
            saved["decided_at"] = pm.clock(NEXT, "open").isoformat()
            self.assertEqual(pm.execute_due(db, NEXT, previous=DAY), [])
            saved["decided_at"] = DECISION.isoformat()
            self.assertEqual(pm.execute_due(db, NEXT, previous=date(2026,12,15)), [])
            book_fill.assert_not_called()
            receipts = pm.execute_due(db, NEXT, previous=DAY)
            self.assertEqual(receipts, pm.execute_due(db, NEXT, previous=DAY))
            self.assertEqual(book_fill.call_count, 3)
            publish.assert_called_once()
            self.assertTrue(all(r["status"]=="Booked" for r in receipts))
