import sqlite3
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from .corporate_actions import Action, ActionReviewRequired, load_actions, refresh_actions


class CorporateActionTests(unittest.TestCase):
    def test_native_entitlement_and_splits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "actions.sqlite"
            def feed(symbol, endpoint):
                if symbol == "B":
                    return []
                if endpoint == "splits":
                    return [{"symbol":"A","date":"2026-10-06","numerator":3,"denominator":2}]
                return [{"symbol":"A","date":"2026-10-02","dividend":"0.315","adjDividend":"0.21",
                         "paymentDate":"2026-10-15","frequency":"Quarterly"}]
            for _ in range(2):
                refresh_actions(["A","B"], "2026-10-01","2026-10-31",database=path,fetch=feed)
            cash, split = load_actions(["A","B"],"2026-10-01","2026-10-31",database=path)
            self.assertEqual(cash.entitlement(10),Decimal("3.15"))
            self.assertEqual(cash.entitlement(-10),Decimal("-3.15"))
            self.assertEqual(cash.entitlement(0),Decimal("0.00"))
            self.assertEqual(cash.pay_date,date(2026,10,15))
            self.assertEqual(split.split_lot(10, 102), (15, Decimal(102)))
            with self.assertRaises(ActionReviewRequired):
                split.split_lot(1, 10)
            self.assertEqual(load_actions(["B"],"2026-10-01","2026-10-31",database=path),[])
            with self.assertRaises(ValueError):
                load_actions(["UNKNOWN"],"2026-10-01","2026-10-31",database=path)

    def test_unknown_payment_is_pending(self):
        event = Action("A","A","DIVIDEND",date(2026,10,2),dividend=Decimal(".315"))
        self.assertEqual(event.entitlement(1),Decimal(".32"))
        self.assertIsNone(event.pay_date)
