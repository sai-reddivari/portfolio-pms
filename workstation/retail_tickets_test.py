"""Validate opening tickets, aggregate NAV and funding using a rolled-back paper-book transaction."""
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import patch
import psycopg

from .accounting.booking import _ensure_retail_book
from .accounting.perp_open import price_perp
from .accounting.perp_refresh import funding_amount
from .market_data.price_history import DATABASE
from .reports.retail import valued_retail
from .retail_tickets import MIGRATION, price_binary, run_one
from .storage.migrations import apply_sql
from .storage.postgres import PRIVATE

AT=datetime(2026,12,10,8,0,tzinfo=timezone.utc)
B={'id':'test-ticket-wake','product':'BINARY','side':'YES','budget_usd':'25','ticker':'KXNCAAF-TEST-WAKE'}
P={'id':'test-ticket-btc','product':'PERP','side':'SHORT','budget_usd':'125','leverage':'2','ticker':'KXTESTBTCPERP'}


def binary_evidence():
    return dict(observed_at=AT.isoformat(),market=dict(ticker=B['ticker'],market_type='binary',status='active',title='Test Wake',
       event_ticker='KXNCAAF-27',open_time=(AT-timedelta(days=5)).isoformat(),close_time=(AT+timedelta(days=5)).isoformat(),
       rules_primary='Test only.',notional_value_dollars='1'),series_ticker='KXNCAAF',exchange_status={'trading_active':True},
       yes_bid=['.06','500'],no_bid=['.93','32.9'],fee_type='quadratic_with_maker_fees',fee_multiplier=1)


def perp_evidence():
    return dict(observed_at=AT.isoformat(),exchange_status={'trading_active':True},funding_due_at=(AT+timedelta(hours=5)).isoformat(),
        market=dict(ticker=P['ticker'],status='active',title='Test BTC',underlying_ticker='BTC',asset_class='Crypto',contract_size='0.000100',
        underlying_multiplier='1.0',minimum_quantity='1',fractional_trading_enabled=False,schedule={'is_open':True},
        short_leverage_estimates={'1000':5},halt_sources=[]),initial_margin_multiplier=1.3,bid=['5','8'],ask=['5.02','6'])


class TicketTests(unittest.TestCase):
    def test_binary_budget_and_observed_depth(self):
        e=binary_evidence()
        self.assertEqual(price_binary(B,e)[0],(32,D('.07'),D('.15')))
        self.assertEqual(price_binary(dict(B,budget_usd='.13'),e)[0][0],1)
        e['exchange_status']['trading_active']=False
        self.assertIsNone(price_binary(B,e)[0])

    def test_continuously_traded_market_and_missing_schedule(self):
        evidence=perp_evidence()
        evidence['market']['schedule']=None
        self.assertEqual(price_perp(P,evidence)[1],'BOOKED')
        evidence['exchange_status']['trading_active']=False
        self.assertIsNone(price_perp(P,evidence)[0])
        del evidence['market']['schedule']
        self.assertEqual(price_perp(P,evidence)[1],'PENDING')

    def test_short_equity_and_funding(self):
        e=perp_evidence()
        fill,_,_=price_perp(P,e)
        self.assertEqual(fill['signed_quantity'], -8)
        self.assertEqual(fill['posted_collateral'],D('20.00'))
        self.assertEqual(fill['fee'],D('.05'))
        self.assertEqual(funding_amount(D(-8),D('5'),D('.001')),D('.04'))
        self.assertIsNone(price_perp(dict(P,leverage='5'),e)[0])

    @unittest.skipUnless(os.environ.get('PMS_TEST_PAPER_DB')=='1','Requires local funded paper book')
    def test_retry_and_portfolio_nav(self):
        with tempfile.TemporaryDirectory() as tmp:
            local=Path(tmp)/'catalog.sqlite'
            with closing(sqlite3.connect(DATABASE.resolve().as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(local)) as dst:
                src.backup(dst)
            with psycopg.connect(host=str(PRIVATE),dbname='postgres',user='saix_owner',autocommit=True) as db, db.transaction(force_rollback=True):
                apply_sql(db,MIGRATION)
                scope=_ensure_retail_book(db)
                before=valued_retail(db)
                for ticket,evidence in [(B,binary_evidence()),(P,perp_evidence())]:
                    with patch('workstation.retail_tickets.capture',return_value=evidence) as mocked:
                        result=run_one(db,scope,ticket,local)
                        self.assertEqual(result[0],'BOOKED',result)
                        self.assertEqual(run_one(db,scope,ticket,local),result)
                        self.assertEqual(mocked.call_count,1)
                r=valued_retail(db)
                # 32 YES at .07 (mark .065), .15 fee. 8 short futures at 5 (mark 5.01), .05 fee.
                self.assertEqual(r['nav']-before['nav'],-D('.44'))
                self.assertEqual(r['margin_cash']-before['margin_cash'],D(20))
                self.assertEqual(D(r['cash'])-D(before['cash']),-D('2.44'))
                self.assertEqual(sum(D(c['amount']) for c in r['cash_entries']),D(r['cash']))
                self.assertIn('Sports',[h['sleeve'] for h in r['positions']])
