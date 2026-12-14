"""Institutional return intervals, missing marks and multi-sleeve aggregation."""
from decimal import Decimal
import os
import unittest

import psycopg
from .institutional import report
from .institutional_dashboard import enrich, funded_levels, market_stats
from ..storage.postgres import PRIVATE
from ..web.institutional import institutional_html


class ReturnPeriods(unittest.TestCase):
    def test_flows_do_not_create_return(self):
        levels=funded_levels({'2026-10-01':(Decimal(101),Decimal(1)),'2026-10-02':(Decimal(202),Decimal(1))})
        self.assertAlmostEqual(levels['2026-10-02'],1.01*(1+1/201))

    def test_skip_missing_sessions_and_period_anchors(self):
        levels={'2026-10-01':100,'2026-10-05':101}
        s=market_stats(levels,'USD','2026-10-05','2026-10-01')
        self.assertIsNone(s['daily'])
        self.assertEqual(s['samples'],0)
        self.assertIsNone(s['ytd'])
        self.assertIsNone(s['mtd'])

    def test_inception_year_return_requires_a_known_launch(self):
        levels = {"2026-10-01": 1.01, "2026-10-02": 1.04}
        book = market_stats(levels, "USD", "2026-10-02", "2026-10-01", book=True)
        self.assertAlmostEqual(book["ytd"], .04)
        basket = market_stats(levels, "USD", "2026-10-02", "2026-10-02", index_inception="2026-10-01")
        self.assertAlmostEqual(basket["ytd"], 1.04 / 1.01 - 1)
        self.assertEqual(basket["period"], basket["ytd"])
        self.assertIsNone(market_stats(levels, "USD", "2027-01-05", "2026-10-01", book=True)["ytd"])

    def test_japanese_holiday_and_native_rate(self):
        levels={'2025-12-30':80,'2026-10-09':100,'2026-10-13':105}
        s=market_stats(levels,'JPY','2026-10-13','2026-10-09')
        self.assertAlmostEqual(s['daily'],.05)
        self.assertAlmostEqual(s['ytd'],105/80-1)
        self.assertEqual(s['samples'],1)
        self.assertIsNone(s['sharpe'])


@unittest.skipUnless(os.getenv('PMS_TEST_PAPER_DB')=='1','Requires the local seeded book')
class DashboardIntegration(unittest.TestCase):
    def test_portfolio_and_sleeves_reconcile(self):
        with psycopg.connect(host=str(PRIVATE),dbname='postgres',user='saix_reader') as db:
            r=enrich(db,report(db,'2026-12-02',with_sleeve_history=True))
        self.assertEqual(len(r['market_comparison']),8)
        self.assertEqual(len(r['strategy_performance']),4)
        self.assertNotIn('_leaf_history',r)
        self.assertEqual(sum(s['nav'] for s in r['strategy_performance']),r['totals']['nav'])
        self.assertEqual(sum(s['ytd_pnl'] for s in r['strategy_performance']),sum(d['pnl'] for d in r['daily']))
        self.assertTrue(all(x['as_of']<=r['as_of'] for x in r['market_comparison']))
        self.assertTrue(all(x['sharpe'] is None for x in r['market_comparison'] if x['currency']=='JPY'))
        self.assertTrue(any(s['sharpe'] is not None and s['alpha'] is not None for s in r['strategy_performance']))
        html=institutional_html(r,True)
        self.assertIn('role="tablist"',html)
        self.assertIn('performance-institutional.html',html)
