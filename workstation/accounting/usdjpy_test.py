"""Acceptance checks for the paper FX import, native currencies and reporting numeraires."""
from decimal import Decimal
import os
import unittest

import psycopg

from .booking import fund_cash
from .usdjpy import setup
from ..reports.usdjpy import report
from ..reports.positions import report as positions
from ..reports.trades import report as trades
from ..web.usdjpy import render
from ..storage.postgres import PRIVATE


@unittest.skipUnless(os.getenv("PMS_TEST_PAPER_DB")=="1","Requires seeded local PostgreSQL")
class FxReplayBookTest(unittest.TestCase):
    def test_reconciliation_and_safe_retry(self):
        with psycopg.connect(host=str(PRIVATE),dbname="postgres",user="saix_owner") as db:
            with db.transaction(force_rollback=True):
                self.assertTrue(setup(db))
                r=report(db)
                h=r["historical"]
                a=trades(db,{"portfolio_id":r["portfolio_id"],"start_date":r["first_session"],"end_date":r["last_session"]})
                bids=[trade["booking_id"] for trade in a["trades"]]
                self.assertEqual((len(bids),len(set(bids))),(176,176))
                self.assertTrue(all(t["currency"]=="JPY" for t in a["trades"]))
                self.assertEqual(h["net_jpy"],Decimal(-11967))
                self.assertEqual(h["cash_jpy"],Decimal(1488033))
                self.assertEqual(round(h["attributed_usd"],2),Decimal("-77.01"))
                self.assertEqual(round(h["strategy_at_final_fix_usd"],2),Decimal("-75.68"))
                self.assertEqual(round(h["usd_change"]-h["cash_translation_usd"]-h["strategy_at_final_fix_usd"],9),0)
                self.assertEqual(r["forward"]["fill_count"],0)
                self.assertEqual(r["forward"]["cash_jpy"],Decimal(1500000))
                self.assertTrue(setup(db))
                b=trades(db,{"portfolio_id":r["portfolio_id"],"start_date":r["first_session"],"end_date":r["last_session"]})
                self.assertEqual(bids,[trade["booking_id"] for trade in b["trades"]])
                p=positions(db,{"portfolio_id":r["portfolio_id"],"date":r["last_session"],"include_closed":"1"})["positions"]
                self.assertEqual(len(p),1)
                self.assertEqual(p[0]["quantity"],0)
                self.assertEqual(round(p[0]["realized_pnl"],2),Decimal("-77.01"))
                with self.assertRaisesRegex(ValueError,"currency"):
                    fund_cash(db,r["portfolio_id"],h["account_id"],r["last_session"],1,"accidental-usd")
                offline=render(r,offline=True)
                self.assertIn("Monthly Realized Trading P&L",offline)
                self.assertNotIn("View All 176 Booked Fills",offline)

