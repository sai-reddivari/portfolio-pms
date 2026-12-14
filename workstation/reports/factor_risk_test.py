"""Replay cutoff and signed-exposure regressions against the published workstation."""
from datetime import date
import unittest
import psycopg

from .factor_risk import FACTORS, _latest_complete_proxy, report
from ..storage.postgres import PRIVATE
from ..web.factor_risk import render


class SAIXFactorRisk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            db = psycopg.connect(host=str(PRIVATE), dbname="postgres", user="saix_reader", connect_timeout=2)
        except psycopg.OperationalError as exc:
            raise unittest.SkipTest("Local PostgreSQL is unavailable") from exc
        with db:
            if not db.execute("SELECT to_regclass('paper_ref.factor_estimate')").fetchone()[0]:
                raise unittest.SkipTest("SAIX factor inputs have not been published")
            cls.data = report(db)

    def test_reference_exposures_and_fund_cash(self):
        s = self.data["series"]["official"]["2026-09-30"]
        self.assertEqual(s["covered"], 10)
        self.assertEqual(s["bench_coverage"], 1.0)
        self.assertIsNone(s["fund_coverage"])  # Before first purchases there is no invested gross weight.
        expected = [1.44498, .05779, -.37331, -1.06755, -.42663, -.61747]
        for actual, value in zip(s["exposures"]["benchmark"], expected, strict=True):
            self.assertAlmostEqual(actual, value, places=5)

    def test_historical_decision_eligibility(self):
        s = self.data["series"]["replay"]["2026-11-02"]
        self.assertEqual(s["covered"], 6)
        self.assertAlmostEqual(s["bench_coverage"], .67884582)
        self.assertEqual((s["age_days"], s["age_sessions"]), (63, 44))
        self.assertEqual(s["measurement"], "2026-08-31")
        self.assertEqual({r["ticker"] for r in s["constituents"] if r["betas"] is None},
                         {"WRBY", "AFRM", "GDRX", "SNOW"})
        self.assertTrue(all(r["availability_status"] == "verified_by_study_cutoff"
                            for r in s["constituents"] if r["betas"] is not None))
        self.assertAlmostEqual(s["exposures"]["benchmark"][0], .985253475)
        if s["fund_present"]:
            self.assertAlmostEqual(s["exposures"]["active"][0], -.097874996)
            self.assertAlmostEqual(s["annualized_systematic_vol"]["active"], .021958224)

    def test_series_remain_independent(self):
        official, proxy = (self.data["series"][k] for k in ("official", "proxy"))
        self.assertEqual(max(d for d, s in official.items() if s["covered"]), "2026-10-30")
        self.assertEqual(max(s["measurement"] for s in proxy.values() if s["covered"]), "2026-11-27")
        self.assertEqual(official["2026-11-02"]["covered"], 0)
        latest = proxy["2026-12-02"]
        measured = proxy["2026-11-27"]
        self.assertEqual((latest["date"], latest["measurement"], latest["age_days"]), ("2026-12-02","2026-11-27",5))
        self.assertEqual(latest["vintage"], measured["vintage"])
        self.assertEqual(latest["covered"], 10)
        self.assertEqual([r["betas"] for r in latest["constituents"]], [r["betas"] for r in measured["constituents"]])
        for i, actual in enumerate(latest["exposures"]["benchmark"]):
            expected = sum(r["benchmark_weight"] * r["betas"][i] for r in latest["constituents"])
            self.assertAlmostEqual(actual, expected)
        self.assertNotEqual(latest["exposures"]["benchmark"], measured["exposures"]["benchmark"])

    def test_market_reference_uses_the_same_measurement_and_independent_factors(self):
        proxy = self.data["series"]["proxy"]
        ready = proxy["2026-12-02"]["market_reference"]
        self.assertEqual(ready, proxy["2026-11-27"]["market_reference"])
        self.assertEqual((ready["window_start"], ready["n_obs"]), ("2025-11-26", 252))
        self.assertAlmostEqual(ready["oef"][3], 0.0901639849)
        self.assertAlmostEqual(ready["oex"][3], 0.0905650484)
        self.assertNotIn("market_reference", self.data["series"]["official"]["2026-09-30"])
        self.assertNotIn("market_reference", self.data["series"]["replay"]["2026-11-02"])
        panel = render(self.data, offline=True).split('id="factor-result">', 1)[1].split("<template", 1)[0]
        for text in ["SAIX vs. the S&amp;P 100 ETF", "OEF", "OEX", "-1.253", "252 sessions"]:
            self.assertIn(text, panel)

    def test_portable_export_uses_only_inline_assets(self):
        html = render(self.data, offline=True)
        self.assertIn('href="saix-full-replication.html"', html)
        self.assertIn('id="factor-replay-2026-11-02"', html)
        self.assertIn("67.88%", html)
        first_panel = html.split('id="factor-result">', 1)[1].split("<template", 1)[0]
        self.assertIn('<option value="proxy" selected>', html)
        for item in ("Holdings date", "2026-12-02", "Factor estimate date", "2026-11-27", "10 of 10"):
            self.assertIn(item, first_panel)
        self.assertNotIn("<script src=", html)
        self.assertNotIn("yahoo-20261210.json", html)


class ProxyAsOfTests(unittest.TestCase):
    def test_selects_one_complete_prior_vintage_with_matching_covariance(self):
        dates = [date(2026, 10, n) for n in (1, 2, 3, 4, 5)]
        history = {day: {n: dict(status="ok", measurement_date=day, model_version="independent",
                                 input_vintage="v1") for n in [10, 11]} for day in dates}
        matrices = {("independent", "v1", day): dict.fromkeys(FACTORS) for day in dates}
        members = {10: True, 11: True}
        history[dates[1]][11]["status"] = "missing_factor_date"
        history[dates[2]][11]["input_vintage"] = "v2"
        matrices[("independent", "v1", dates[3])].pop("mom")
        self.assertIs(_latest_complete_proxy(dates[3], members, history, matrices), history[dates[0]])
        self.assertFalse(_latest_complete_proxy(date(2026, 9, 30), members, history, matrices))
        self.assertFalse(_latest_complete_proxy(dates[3], {**members, 12: True}, history, matrices))
