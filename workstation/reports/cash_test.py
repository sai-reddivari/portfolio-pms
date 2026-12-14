"""A filtered cash statement carries cash from before its activity window."""
import os
import unittest
from decimal import Decimal

import psycopg

from .cash import report
from ..storage.postgres import PRIVATE


@unittest.skipUnless(os.getenv("PMS_TEST_PAPER_DB") == "1", "Local seeded paper database")
class CashStatements(unittest.TestCase):
    def test_native_balances_include_prior_activity(self):
        with psycopg.connect(host=str(PRIVATE), dbname="postgres", user="saix_reader") as db:
            data = report(db, {"start_date":"2026-12-01", "end_date":"2026-12-09", "currency":"JPY"})
            balances = {row["account"]:row for row in data["balances"]}
            replay = balances["Replay JPY Cash"]
            self.assertEqual(replay["opening"], Decimal("1488033"))
            self.assertEqual(replay["opening"], replay["closing"])
            self.assertEqual(replay["movement"], 0)
            self.assertEqual(data["activity"], [])
            self.assertTrue(all(row["currency"] == "JPY" for row in balances.values()))

    def test_date_range_rolls_up_by_account(self):
        with psycopg.connect(host=str(PRIVATE), dbname="postgres", user="saix_reader") as db:
            data = report(db, {"start_date":"2026-11-01", "end_date":"2026-11-30"})
            for account in data["balances"]:
                movements = sum(r["amount"] for r in data["activity"] if r["account_id"]==account["account_id"])
                self.assertEqual(account["closing"], account["opening"]+movements)
            with self.assertRaises(ValueError):
                report(db, {"start_date":"2026-12-10", "end_date":"2026-12-09"})

