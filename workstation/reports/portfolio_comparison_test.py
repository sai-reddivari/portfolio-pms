"""Numerical checks for close matching, cash-flow adjustment and excess-return ratios."""
import math
import os
import unittest
from decimal import Decimal
from statistics import mean,stdev

import psycopg

from .portfolio_comparison import compare,institutional_levels,report
from ..storage.postgres import PRIVATE
from ..web.portfolio_comparison import render

DAYS=["2026-10-01","2026-10-02","2026-10-05","2026-10-06"]


def levels(r):
    value=100
    output={DAYS[0]:value}
    for day,ret in zip(DAYS[1:],r,strict=True):
        value*=1+ret
        output[day]=value
    return output


class MathTest(unittest.TestCase):
    def test_factor_slope_intercept_and_sharpe(self):
        rf=[.0001,.0003,.0001]
        x=[.01,-.02,.015]
        y=[.0007+1.5*b for b in x]
        p=[r+t for r,t in zip(rf,y)]
        b=[r+t for r,t in zip(rf,x)]
        result=compare(levels(p),levels(b),levels(rf))
        self.assertAlmostEqual(result['beta'],1.5)
        self.assertAlmostEqual(result['alpha'],252*.0007)
        self.assertAlmostEqual(result['fund_sharpe'],math.sqrt(252)*mean(y)/stdev(y))
        self.assertAlmostEqual(result['tracking_error'],math.sqrt(252)*stdev(i-j for i,j in zip(p,b)))
        self.assertAlmostEqual(result['period_fund'],math.prod(1+r for r in p)-1)

    def test_gap_excluded_from_daily_statistics_but_period_retained(self):
        p=levels([.01,.02,.03]);b=p.copy();b.pop(DAYS[1])
        r=compare(p,b,{})
        self.assertEqual((r['samples'],r['expected'],r['rf_samples']),(1,3,0))
        self.assertAlmostEqual(r['period_fund'],.061106)
        self.assertEqual(r['period_fund'],r['period_benchmark'])
        self.assertIsNone(r['fund_sharpe']);self.assertIsNone(r['tracking_error'])

    def test_investor_flow_and_unpriced_book(self):
        rows=[dict(session=DAYS[0],nav=Decimal(100),pnl=Decimal(0)),
              dict(session=DAYS[1],nav=Decimal(220),pnl=Decimal(20)),
              dict(session=DAYS[2],nav=Decimal(242),pnl=Decimal(22))]
        fund=institutional_levels(rows)
        self.assertAlmostEqual(fund[DAYS[2]],1.32)
        g=levels([.01,.02,.03]);g[DAYS[1]]=None
        r=compare(g,levels([0,0,0]),{})
        self.assertEqual(r['start'],DAYS[2]);self.assertAlmostEqual(r['period_fund'],.03)

    def test_tiny_denominators_are_unavailable(self):
        f=levels([0,0,0])
        r=compare(f,f,f)
        self.assertEqual(r["tracking_error"],0)
        for k in ("information_ratio","fund_sharpe","alpha","beta"):
            self.assertIsNone(r[k])


@unittest.skipUnless(os.getenv("PMS_TEST_PAPER_DB")=="1","Requires seeded paper workstation")
class SeededComparisonTest(unittest.TestCase):
    def test_booked_saix(self):
        with psycopg.connect(host=str(PRIVATE),dbname="postgres",user="saix_reader") as db:
            saix=report(db,"saix")
        r=saix['comparisons']['benchmark-1']
        self.assertEqual((r['samples'],r['rf_samples']),(44,40))
        self.assertAlmostEqual(r['period_fund'],-.1166067630)
        self.assertAlmostEqual(r['tracking_error'],.00987858638)
        self.assertNotIn('id="comparison-picker"',render(saix,True))

    def test_institutional_as_of_and_benchmark_admission(self):
        with psycopg.connect(host=str(PRIVATE),dbname="postgres",user="saix_reader") as db:
            data=report(db,"institutional","2026-11-02")
        self.assertEqual(data['book_through'],"2026-11-02")
        self.assertEqual(set(data['comparisons']),{'sp-500','nasdaq-100','dow-industrials','us-corporate-bonds'})
        self.assertTrue(all(r['end']<="2026-11-02" for r in data['comparisons'].values()))
        self.assertIn('id="comparison-picker"',render(data,True))

