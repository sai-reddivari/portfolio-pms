"""Paper PM registry regressions run in a rollback-only scratch transaction."""

import json
import os
import unittest

import psycopg
from psycopg.errors import ObjectNotInPrerequisiteState

from . import pm_registry


def decision(**changes):
    return {
        "decision_id": "equities-risk-1",
        "agent_key": "us_equities_overlay",
        "strategy": "US Equities",
        "sub_strategy": "Hedge",
        "mode": "contemporaneous",
        "decided_at": "2026-09-30T21:30:00Z",
        "as_of_at": "2026-09-30T21:15:00Z",
        "exposure_ref": "portfolio-exposure:2026-09-30:31",
        "exposure_as_of": "2026-09-30T21:15:00Z",
        "price_ref": "market-marks:2026-09-30:23",
        "price_as_of": "2026-09-30T20:00:00Z",
        "thesis": "A hypothetical market payoff has weak overlap with sector risk.",
        "decision": {"view": "pass", "basis_risk": True},
        **changes,
    }


class PMRegistryTest(unittest.TestCase):
    def setUp(self):
        dsn = os.getenv("SAIFI_PM_REGISTRY_TEST_DSN")
        if not dsn:
            self.skipTest("Set SAIFI_PM_REGISTRY_TEST_DSN to a writable scratch PostgreSQL database")
        self.db = psycopg.connect(dsn, connect_timeout=3)
        self.addCleanup(self.db.close)
        self.addCleanup(self.db.rollback)
        self.db.execute("SET LOCAL lock_timeout = '5s'")
        if self.db.execute("""
            SELECT to_regnamespace('paper_book') IS NOT NULL OR to_regnamespace('paper_pm') IS NOT NULL
        """).fetchone()[0]:
            self.fail("Use a scratch database without paper_book or paper_pm schemas")
        if not self.db.execute("SELECT 1 FROM pg_roles WHERE rolname = 'saix_reader'").fetchone():
            self.db.execute("CREATE ROLE saix_reader")
        self.db.execute("""
            CREATE SCHEMA paper_book;
            CREATE TABLE paper_book.portfolio (
                portfolio_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                name text UNIQUE NOT NULL
            );
            CREATE TABLE paper_book.strategy (
                strategy_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                portfolio_id bigint NOT NULL REFERENCES paper_book.portfolio,
                name text NOT NULL,
                UNIQUE (portfolio_id, strategy_id),
                UNIQUE (portfolio_id, name)
            );
            INSERT INTO paper_book.portfolio (name) VALUES ('Another Portfolio');
        """)
        self.pid = self.db.execute("""
            INSERT INTO paper_book.portfolio (name) VALUES (%s) RETURNING portfolio_id
        """, (pm_registry.PORTFOLIO,)).fetchone()[0]
        for strategy in (*pm_registry.CORES, "Portfolio Overlay"):
            self.db.execute("INSERT INTO paper_book.strategy (portfolio_id, name) VALUES (%s, %s)",
                            (self.pid, strategy))
        pm_registry.install(self.db)

    def test_install_roster_and_reader(self):
        initial = pm_registry.report(self.db)
        pm_registry.install(self.db)
        self.assertEqual(pm_registry.report(self.db), initial)
        self.assertEqual((initial["status"], initial["portfolio_id"]), ("research only", self.pid))
        roster = initial["agents"]
        self.assertEqual(len(roster), 8)
        self.assertEqual(sum(len(agent["mandates"]) for agent in roster), 12)
        self.assertTrue(all(agent["latest_contemporaneous"] is None and agent["latest_historical_replay"] is None
                            for agent in roster))
        mandates = [(m["strategy"], m["sub_strategy"]) for agent in roster for m in agent["mandates"]]
        for strategy in pm_registry.CORES:
            self.assertEqual({leaf for parent, leaf in mandates if parent == strategy}, {"Core", "Hedge", "Event Alpha"})
        self.assertEqual({leaf for parent, leaf in mandates if parent == "Portfolio Overlay"},
                         {"Cross-Asset Hedge", "Tactical Exposure", "Event Alpha"})
        with self.db.transaction():
            self.db.execute("SET LOCAL ROLE saix_reader")
            self.assertEqual(pm_registry.report(self.db), initial)
            self.assertFalse(self.db.execute("""
                SELECT has_table_privilege(current_user, 'paper_pm.decision', 'INSERT')
            """).fetchone()[0])
            self.db.execute("RESET ROLE")

    def test_decision_retry_and_replay(self):
        self.assertTrue(pm_registry.record(self.db, **decision()))
        repeat = decision(decided_at="2026-09-30T17:30:00-04:00",
                          decision={"basis_risk": True, "view": "pass"})
        self.assertFalse(pm_registry.record(self.db, **repeat))
        with self.assertRaisesRegex(ValueError, "Conflicting paper PM decision"):
            pm_registry.record(self.db, **decision(decision={"view": "pass", "basis_risk": 1}))

        self.assertTrue(pm_registry.record(self.db, **decision(
            decision_id="equities-replay-1", mode="historical_replay", decided_at="2026-10-15T18:30:00Z"
        )))
        pm_registry.install(self.db)
        report = pm_registry.report(self.db)
        agent = next(item for item in report["agents"] if item["agent_key"] == "us_equities_overlay")
        latest = agent["latest_contemporaneous"]
        self.assertEqual(latest["decision_id"], "equities-risk-1")
        self.assertEqual(latest["decided_at"], "2026-09-30T21:30:00+00:00")
        self.assertEqual(latest["exposure_ref"], "portfolio-exposure:2026-09-30:31")
        self.assertEqual(agent["latest_historical_replay"]["decision_id"], "equities-replay-1")
        self.assertEqual(self.db.execute("SELECT count(*) FROM paper_pm.decision").fetchone(), (2,))
        json.dumps(report)

    def test_scope_timing_and_append_only(self):
        for changes, error in [
            ({"sub_strategy": "Core"}, "has no mandate"),
            ({"strategy": None, "sub_strategy": None}, "Specify a strategy"),
            ({"price_as_of": "2026-09-30T22:00:00Z"}, "Snapshot timestamps"),
            ({"decided_at": "2026-09-30T21:30:00"}, "timezone-aware"),
            ({"mode": "historical_replay", "decided_at": "2026-09-30T21:15:00Z"}, "cutoff must precede"),
        ]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, error):
                pm_registry.record(self.db, **decision(**changes))

        self.assertTrue(pm_registry.record(self.db, **decision(
            agent_key="total_fund", strategy=None, sub_strategy=None,
            decision={"retained_risks": ["liquidity"], "risk_budgets": {"US Equities": "research proposal"}}
        )))
        for sql in ("UPDATE paper_pm.decision SET thesis = 'other'", "DELETE FROM paper_pm.decision",
                    "TRUNCATE paper_pm.decision"):
            with self.subTest(sql=sql), self.assertRaises(ObjectNotInPrerequisiteState), self.db.transaction():
                self.db.execute(sql)
