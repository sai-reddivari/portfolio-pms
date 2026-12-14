"""Reconciliation of the decision screens against the local seeded paper book."""
import os
import unittest
from datetime import date
from decimal import Decimal

import psycopg

from .decision_support import algorithms, benchmarks_by_sleeve, hedge_review
from ..storage.postgres import PRIVATE


@unittest.skipUnless(os.environ.get("PMS_TEST_PAPER_DB")=="1","Requires the seeded workstation")
class DecisionSupportTest(unittest.TestCase):
    def setUp(self):
        self.db=psycopg.connect(host=str(PRIVATE),dbname="postgres",user="saix_reader")
        self.addCleanup(self.db.close)

    def test_comparison_periods_and_return_bases(self):
        rows=benchmarks_by_sleeve(self.db,date(2026,12,8))
        self.assertEqual({r["strategy"]:r["basis"] for r in rows},
                         {"US Equities":"Price return","US Fixed Income":"Total return"})
        for row in rows:
            self.assertLessEqual(row["end"],date(2026,12,8))
            self.assertEqual(row["sleeve_return"]-row["benchmark_return"],row["difference"])

    def test_paper_policy_assignments(self):
        rows=algorithms(self.db)["algorithms"]
        self.assertEqual({r["key"] for r in rows},
                         {"saix-replication-v1","usdjpy-forward-v1","usdjpy-replay-v1"})
        self.assertTrue(all(r["portfolio_id"] and r["strategy_id"] and r["sleeve_id"] for r in rows))

    def test_hedge_assessment_is_reproducible(self):
        data=hedge_review(self.db)
        self.assertEqual(len(data["tickets"]),2)
        assessment=data["current_stress"]
        raw=sum(Decimal(r["quantity"])*Decimal(r["close"])*Decimal(r["shock"])
                for r in assessment["terms"].values())
        self.assertEqual(raw.quantize(Decimal(".01")),Decimal(assessment["stress_pnl"]))
        self.assertEqual(hedge_review(self.db,date(2026,12,8))["tickets"],[])

