"""Offline controls on settlement evidence, released exposure and hedge sleeve NAV."""
from datetime import datetime, UTC, timedelta
from decimal import Decimal as D
import unittest

from .binary_settlement import _verify_close, _verify_overlay, payout
from ..reports.positions import _binary_state


class OverlaySettlement(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,17,22,15,tzinfo=UTC)
        self.ticker='KXGOLDD-26DEC1717-T3500'
        self.market=dict(ticker=self.ticker,event_ticker='KXGOLDD-26DEC1717',market_type='binary',
                         strike_type='greater',floor_strike=3500,rules_primary='Gold settlement',
                         rules_secondary='Use 1-minute close.',notional_value_dollars='1.00',
                         close_time='2026-12-17T22:00:00Z',settlement_ts='2026-12-17T22:04:00Z',
                         status='finalized',result='no',settlement_value_dollars='0')
        self.proof=dict(receipt=dict(ticker=self.ticker,quantity=10,outcome='NO'),
                        evidence=dict(market=self.market|dict(status='active')))

    def test_match_execution_and_trigger(self):
        _verify_overlay(self.market,self.proof,self.ticker,10,'NO')
        for changed in (dict(rules_secondary='Different fallback'),dict(floor_strike=3510),
                        dict(event_ticker='KXGOLDD-OTHER'),dict(rules_primary='Other condition')):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                _verify_overlay(self.market|changed,self.proof,self.ticker,10,'NO')
        with self.assertRaises(ValueError):
            _verify_overlay(self.market,self.proof,self.ticker,12,'NO')

    def test_invalid_settlement_does_not_pay(self):
        for changed in (dict(result='yes'),dict(result='scalar'),dict(status='determined'),
                        dict(is_provisional=True),dict(settlement_ts='2026-12-17T22:50:00Z'),
                        dict(settlement_ts='2026-12-17T21:50:00Z')):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                payout(self.market|changed,self.ticker,'NO',self.now)

    def test_no_settles_to_cash_or_zero(self):
        day=self.now.date()
        opened=dict(date=day-timedelta(days=1),opening_outcome='NO',quantity=10,opening_basis=D('2.12'),
                    released=0,principal=-2,fee=D('.12'))
        mark=dict(session=day,price=D('.70'),source='test',observed_at=self.now)
        original=_binary_state([opened],[mark],day)
        original.update(fund_nav=D('1000'))
        for result,value,amount in (('yes','1',0),('no','0',10)):
            m=self.market|dict(result=result,settlement_value_dollars=value)
            when,price=payout(m,self.ticker,'NO',self.now)
            self.assertLess(when,self.now)
            self.assertEqual(price*10,amount)
            final=dict(date=day,opening_outcome='YES',quantity=10,opening_basis=0,
                       released=D('2.12'),principal=amount,fee=0)
            closed=_binary_state([opened,final],[mark],day)
            _verify_close((original,5),closed,dict(cash=5+amount),997+amount,amount)
            for wrong in ((closed,5+amount,1000+amount),(closed,5,996+amount),
                          (closed|dict(quantity=1),5+amount,997+amount)):
                with self.assertRaises(ValueError):
                    _verify_close((original,5),wrong[0],dict(cash=wrong[1]),wrong[2],amount)


if __name__=='__main__':
    unittest.main()
