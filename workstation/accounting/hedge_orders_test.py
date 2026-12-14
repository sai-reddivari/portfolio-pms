"""Paper hedge execution rules and transactional reconciliation; real ledgers remain unchanged."""
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row

from . import hedge_orders as orders
from .institutional_test_fixture import institutional_book
from ..market_data.price_history import DATABASE
from ..storage.postgres import PRIVATE


def evidence(t,offer):
    k=t["ticker"]
    stamp=t['decision_at']+timedelta(seconds=1)
    side=t['side']
    return dict(observed_at=stamp.isoformat(),series_ticker=k.split("-")[0],
        market=dict(ticker=k,status="active",title="Rollback-only hedge",strike_type="greater",
        floor_strike=str(orders.ORDERS[k][5]),event_ticker=k.rsplit("-",1)[0],notional_value_dollars="1",
        open_time=(stamp-timedelta(days=2)).isoformat(),close_time=(stamp+timedelta(days=30)).isoformat(),
        rules_primary="Rollback-only USD payout"),exchange_status=dict(trading_active=True),
        yes_bid=[str(1-offer) if side=="NO" else str(offer-D(".01")),str(t["quantity"])],
        no_bid=[str(1-offer) if side=="YES" else str(offer-D(".01")),str(t["quantity"])],
        fee_type="quadratic",fee_multiplier=1)


class HedgeOrderTests(unittest.TestCase):
    def test_limits_and_depth(self):
        at=orders.EXPIRES-timedelta(hours=2)
        for k,(_,_,side,n,limit,_,_) in orders.ORDERS.items():
            t=dict(ticker=k,side=side,quantity=n,limit_price=limit,decision_at=at,expires_at=orders.EXPIRES)
            e=evidence(t,limit)
            self.assertEqual(orders.evaluate(t,e)[0][:2],(limit,orders.fee(n,limit)))
            self.assertIsNone(orders.evaluate(t,evidence(t,limit+D(".01")))[0])
            opp="no_bid" if side=="YES" else "yes_bid"
            e[opp][1]=str(n-1)
            self.assertIsNone(orders.evaluate(t,e)[0])
            e=evidence(t,limit)
            e['exchange_status']['trading_active']=False
            self.assertIsNone(orders.evaluate(t,e)[0])

    @unittest.skipUnless(os.getenv("PMS_TEST_PAPER_DB")=="1","Requires seeded institutional account")
    def test_atomic_cash_allocations_and_one_observation(self):
        with tempfile.TemporaryDirectory() as tmp:
            local=Path(tmp)/"isolated.sqlite"
            with closing(sqlite3.connect(DATABASE.resolve().as_uri()+"?mode=ro",uri=True)) as src,closing(sqlite3.connect(local)) as dest:
                src.backup(dest)
            name = 'Test — Institutional Hedge Execution'
            with (psycopg.connect(host=str(PRIVATE),dbname='postgres',user='saix_owner',autocommit=True) as db,
                  institutional_book(db,orders.DECISION_SESSION,name),
                  patch.object(orders,'NAME',name), patch.object(orders,'GROUP','test-hedge-execution')):
                orders.stage(db)
                db.execute("UPDATE paper_book.hedge_ticket SET decision_at=%s WHERE group_id=%s",
                           (orders.EXPIRES-timedelta(hours=2),orders.GROUP))
                with db.cursor(row_factory=dict_row) as cur:
                    cur.execute("SELECT * FROM paper_book.hedge_ticket WHERE group_id=%s ORDER BY ticket_id",(orders.GROUP,))
                    tickets=cur.fetchall()
                self.assertEqual(len(tickets),2)
                for t in tickets:
                    # Exercise an isolated request even after the real dated order has completed.
                    key=t['ticket_id']+':rollback'
                    db.execute("""INSERT INTO paper_book.hedge_ticket
                        (ticket_id,portfolio_id,account_id,sleeve_id,funding_sleeve_id,ticker,side,quantity,limit_price,
                        group_id,group_budget,decision_at,expires_at,assessment) SELECT %s,portfolio_id,account_id,sleeve_id,
                        funding_sleeve_id,ticker,side,quantity,limit_price,group_id||':rollback',group_budget,
                        decision_at,expires_at,assessment FROM paper_book.hedge_ticket WHERE ticket_id=%s""",(key,t['ticket_id']))
                    e=evidence(t,t['limit_price'])
                    # Registration must use the market identity already present in the master.
                    with closing(sqlite3.connect(local)) as master:
                        listed = master.execute("SELECT name FROM securities WHERE reference_source='KALSHI' "
                                                "AND provider_symbol=?",(t['ticker'],)).fetchone()
                    if listed:
                        e['market']['title'] = listed[0]
                    with patch.object(orders,"capture",return_value=e) as watcher:
                        orders.observe(db,key,local)
                        orders.observe(db,key,local)
                        self.assertEqual(watcher.call_count,1)
                    state,reason,bid,out_id,in_id,cost=db.execute("""SELECT state,reason,booking_id,funding_out_id,funding_in_id,
                        booked_cost FROM paper_book.hedge_ticket WHERE ticket_id=%s""",(key,)).fetchone()
                    self.assertEqual((state,reason),("BOOKED",None))
                    expected=t["quantity"]*t["limit_price"]+orders.fee(t["quantity"],t["limit_price"])
                    self.assertEqual(cost,expected)
                    def amounts(ids):
                        return db.execute("""SELECT sum(amount) FROM paper_book.cash_entry WHERE booking_id=ANY(%s)""",(ids,)).fetchone()[0]
                    self.assertEqual(amounts([out_id,in_id]),0)
                    self.assertEqual(amounts([out_id,in_id,bid]),-expected)
                    leaves=db.execute("SELECT sleeve_id FROM paper_book.booking WHERE booking_id=%s",(bid,)).fetchone()
                    self.assertEqual(leaves,(t["sleeve_id"],))
                    self.assertEqual(D(t['assessment']['stress_pnl']),D('-93830.28'))
                # Tests run under a rollback; verify each unfilled case writes zero cash and zero positions.
                k=tickets[0]['ticket_id']+':rollback-failed'
                db.execute("""INSERT INTO paper_book.hedge_ticket
                  (ticket_id,portfolio_id,account_id,sleeve_id,funding_sleeve_id,ticker,side,quantity,limit_price,group_id,
                   group_budget,decision_at,expires_at,assessment) SELECT %s,portfolio_id,account_id,sleeve_id,
                   funding_sleeve_id,ticker,side,quantity,limit_price,group_id||':rollback-failed',0.01,
                   decision_at,expires_at,assessment FROM paper_book.hedge_ticket WHERE ticket_id=%s""",(k,tickets[0]['ticket_id']))
                with patch.object(orders,"capture",return_value=evidence(tickets[0],tickets[0]['limit_price'])):
                    orders.observe(db,k,local)
                self.assertEqual(db.execute("SELECT state,booking_id FROM paper_book.hedge_ticket WHERE ticket_id=%s",(k,)).fetchone(),("REVIEW",None))
                self.assertFalse(db.execute("SELECT 1 FROM paper_book.booking WHERE source=%s AND external_id=ANY(%s)",
                                           (orders.SOURCE,[k,k+':out',k+':in'])).fetchone())
