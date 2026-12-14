"""Cross-fund report and book reconciliation (integration transactions always roll back)."""
from datetime import date
from decimal import Decimal as D
import os
import unittest
from unittest.mock import patch

import psycopg

from . import institutional, positions, trades
from ..accounting.booking import _begin_booking, book_binary_fill
from ..accounting.institutional_test_fixture import institutional_book
from ..accounting.strategy import retail_sleeve
from ..accounting.trade_import import import_csv
from ..accounting.trade_import_test import example
from ..storage.postgres import PRIVATE


@unittest.skipUnless(os.getenv("PMS_TEST_PAPER_DB")=="1","Local seeded paper database")
class BookReports(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(host=str(PRIVATE),dbname="postgres",user="saix_owner",autocommit=True)
        self.addCleanup(self.db.close)

    def test_capital_and_prices_reconcile(self):
        r=positions.report(self.db,{"date":"2026-12-09"})
        inst=[p for p in r["positions"] if p["portfolio"]=="Institutional Multi-Strategy"]
        saix=[p for p in r["positions"] if p["portfolio"]=="SAIX ETF Portfolio"]
        self.assertEqual(len(inst),27)
        self.assertEqual(sum(p["itd_pnl"] for p in inst),D("-52042.48"))
        self.assertEqual(sum(p["itd_pnl"] for p in saix).quantize(D(".01")),D("-1204547.49"))
        self.assertEqual(sum(p["accrued_dividend"] for p in inst),D("9116.50"))
        self.assertEqual(sum(p["paid_dividend"] for p in inst),D("35952.93"))
        politics=retail_sleeve(self.db,1,"KXLUTNICKOUT-26SEP-27MAR01")
        self.assertEqual(politics,1)
        for day,receivable,paid in (("2026-10-26","766.10","0"),("2026-11-19","0","766.10")):
            cat=positions.report(self.db,dict(ticker="CAT",date=day))["positions"][0]
            self.assertEqual((cat["accrued_dividend"],cat["paid_dividend"]),(D(receivable),D(paid)))
        original=trades.report(self.db,dict(start_date="2026-12-09",end_date="2026-12-09",ticker="27MAR01"))["trades"][0]
        self.assertEqual((original["action"],original["outcome"],original["principal"]),("SELL","NO",-50))

    def test_full_close_still_reports_income_and_fifo(self):
        with institutional_book(self.db, date(2026,12,9), "Test — Position Close") as (pid, _, _):
            filters = dict(date="2026-12-09", ticker="HYG", portfolio_id=pid)
            before=positions.report(self.db, filters)["positions"][0]
            fill,=import_csv(self.db,example([("rollback-hyg-exit","2026-12-09","US Fixed Income","HYG",-3205)]))
            opened=positions.report(self.db, filters)["positions"]
            closed,=positions.report(self.db,{**filters, "include_closed":1})["positions"]
            self.assertEqual(opened,[])
            self.assertEqual(closed["quantity"],0)
            self.assertEqual(closed["realized_pnl"],fill.price*3205-fill.fee-before["basis"])
            self.assertEqual(closed["paid_dividend"],before["paid_dividend"])

    def test_funded_hedge_aggregates_once(self):
        d=date(2026,12,9)
        name = "Test — Funded Hedge"
        with (institutional_book(self.db,d,name) as (pid,aid,_),
              patch.object(institutional, "NAME", name)):
            before=institutional.report(self.db,str(d))
            leaves=self.db.execute("""SELECT strategy,sub_strategy,sleeve_id FROM paper_book.strategy_directory
                WHERE portfolio_id=%s AND strategy='US Fixed Income'""",(pid,)).fetchall()
            sids={r[1]:r[2] for r in leaves}
            for leaf,amount in (("Core",-60),("Hedge",60)):
                bid,_=_begin_booking(self.db,pid,aid,sids[leaf],d,"test","move-"+leaf,{"amount":amount})
                self.db.execute("INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES (%s,'TRANSFER',%s)",(bid,amount))
            iid,ticker=self.db.execute("SELECT instrument_id,ticker FROM paper_market.instrument WHERE ticker LIKE '%27FEB01' LIMIT 1").fetchone()
            book_binary_fill(self.db,pid,aid,sids["Hedge"],iid,ticker,d,"BUY","YES",1,D(".36"),D(".02"),"test-hedge","example")
            after=institutional.report(self.db,str(d))
            row,=[p for p in after['positions'] if p['sub_strategy']=='Hedge']
            self.assertEqual(row['symbol'],ticker)
            self.assertEqual(after['totals']['cash'],before['totals']['cash']-D(".38"))
            self.assertEqual(after['totals']['nav']-before['totals']['nav'],row['market_value']-D(".38"))
            self.assertEqual(after['totals']['nav'],row['fund_nav'])
            self.assertEqual(after['totals']['pnl']-before['totals']['pnl'],row['itd_pnl'])
