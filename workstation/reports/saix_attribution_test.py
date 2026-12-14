"""Regression tests for NAV, settlement and attribution on both SAIX policies."""
from copy import deepcopy
from decimal import Decimal
import unittest

from ..strategies.saix import replay, START, OPENING
from ..web.views import saix_html
from .saix_attribution import daily_attribution


class ReconciliationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        symbols = {1: "ONE", 2: "TWO"}
        day_after = "2026-10-02"
        close = {START:{1:Decimal(10),2:Decimal(15)},OPENING:{1:Decimal(14),2:Decimal(21)},
                 day_after:{1:Decimal(15),2:Decimal(19)}}
        opening = {START:close[START], OPENING:{1:Decimal(12),2:Decimal(18)},day_after:close[day_after]}
        cls.policies = [replay(symbols,close,p,opens=opening) for p in ("full-replication","cash-first")]

    def test_reconciliation_and_settlement(self):
        for report in self.policies:
            days = daily_attribution(report)
            for day in days.values():
                for key in ("nav_difference","bridge_difference","cash_difference","settled_difference",
                            "unsettled_difference","unit_difference"):
                    self.assertEqual(day[key],0,key)
                self.assertEqual(sum(p["daily_pnl"] for p in day["security_pnl"].values()),day["investment_pnl"])
            self.assertLess(days[OPENING]["unsettled"],0)
            self.assertEqual(days["2026-10-02"]["unsettled"],0)
            self.assertEqual(days[OPENING]["trade_date_cash"],days["2026-10-02"]["trade_date_cash"])

    def test_independent_differences_detect_bad_reported_cash_and_nav(self):
        report = deepcopy(self.policies[0])
        report["snapshots"][-1]["cash"] += Decimal(3)
        report["snapshots"][-1]["nav"] += Decimal(4)
        last = daily_attribution(report)["2026-10-02"]
        self.assertEqual(last["cash_difference"],3)
        self.assertEqual(last["nav_difference"],4)
        self.assertEqual(last["bridge_difference"],4)

    def test_offline_scenario_uses_its_own_metrics_and_portable_links(self):
        primary, alternate = self.policies
        html = saix_html(alternate,offline=True,comparison=primary)
        self.assertIn('href="saix-full-replication.html"',html)
        self.assertIn('href="factor-risk.html"',html)
        self.assertNotIn('href="/',html)
        self.assertLess(html.index("Positions and Exposure"),html.index("NAV and Cash Reconciliation"))
        self.assertIn("Compare Ending Positions",html)


    def test_policy_review_selects_largest_absolute_position_and_scales_the_shock(self):
        from ..web.saix_portfolio import policy_research_note
        full, cash = deepcopy(self.policies)
        full_snapshot, cash_snapshot = full["snapshots"][-1], cash["snapshots"][-1]
        full_snapshot["nav"], cash_snapshot["nav"] = Decimal(1_000_000), Decimal(2_000_000)
        cash_snapshot["positions"][0]["active_bp"] = Decimal("0.2")
        cash_snapshot["positions"][1]["active_bp"] = Decimal("-12")
        full_snapshot["positions"][1]["active_bp"] = Decimal("3")
        review = policy_research_note(full,cash)
        self.assertIn("<b>TWO</b>", review)
        self.assertIn("<b>−$24.00</b>",review)
        self.assertIn("<b>$3.00</b>",review)
        self.assertIn("Rule-based review",review)
