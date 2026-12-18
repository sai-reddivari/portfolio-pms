"""Offline fixture tests for the rolling, bounded paper hedge beta."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
import unittest
from unittest.mock import patch

from . import overlay_review as overlay
from ..accounting.overlay_execution import capacity


class OverlayTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(UTC)
        self.close = (self.now+timedelta(days=2)).astimezone(overlay.NEW_YORK).replace(hour=17,minute=0,second=0)
        date = f'{self.close:%B} {self.close.day}, {self.close.year}'
        self.spec = next(s for s in overlay.SCREENS if s[2]=='KXGOLDW')
        self.m = dict(ticker='KXGOLDW-ROLL-T3400',event_ticker='KXGOLDW-ROLL',
                      strike_type='greater',floor_strike=3400,status='active',market_type='binary',
                      rules_secondary='Fixture fallback for missing underlying values.',
                      notional_value_dollars='1',exchange_index=2,
                      open_time=(self.now-timedelta(days=1)).isoformat(),
                      updated_time=(self.now-timedelta(hours=3)).isoformat(),
                      close_time=self.close.isoformat(),yes_bid_dollars='0.80',yes_ask_dollars='0.82',
                      rules_primary=f'If the close price of the 1-minute candlestick for gold on {date} '
                                    f'at 5:00 PM {self.close:%Z} is above 3400 USD/t.oz, '
                                    'then the market resolves to Yes.')
        self.e = dict(market=self.m,observed_at=self.now.isoformat(),
                      yes_bid=['.80','100.7'],no_bid=['.18','500'],fee_multiplier=1,
                      fee_type='quadratic',series_ticker='KXGOLDW',
                      exchange_status=dict(exchange_active=True,trading_active=True,
                          exchange_index_statuses=[dict(exchange_active=True,trading_active=True,exchange_index=2)]))
        self.book = dict(sleeves={'Global Macro':{'GLD':dict(qty='20',value=100000,stress=0)}},
                         purchases=[],hedges=[],session=str(self.now.astimezone(overlay.NEW_YORK).date()))

    def proposal(self):
        with patch.object(overlay,'read_json',return_value={'markets':[self.m]}), \
                patch.object(overlay,'capture',return_value=self.e):
            return overlay.screen(self.spec,self.book)[0]

    def test_depth_cost_and_stress(self):
        i=self.proposal()
        self.assertEqual((i['quantity'],i['price'],i['fee']),(100,.20,1.12))
        self.assertEqual((i['stress'],i['if_pays'],i['if_misses']),(-2000,-1921.12,-2021.12))
        self.assertEqual(i['offset_pct'],3.94)
        self.assertIn('at or below',i['rules'])
        self.assertEqual(i['status'],'Review')
        wrong=self.m|dict(rules_primary=self.m['rules_primary'].replace('1-minute','5-minute'))
        self.assertFalse(overlay._authorized_fixing('KXGOLDW',wrong,'3400'))
        self.assertFalse(overlay._authorized_fixing('KXGOLDW',self.m|dict(rules_secondary=None),'3400'))

    def test_rolling_expiry_and_complete_chain(self):
        later=dict(self.m,close_time=(self.close+timedelta(days=1)).isoformat())
        expired=dict(self.m,close_time=self.now.isoformat())
        with patch.object(overlay,'read_json',return_value={'markets':[later,expired,self.m]}) as get:
            selected,n=overlay.select_chain(*self.spec[2:5])
            self.assertEqual((selected,n),(self.m,3))
            self.assertEqual(get.call_args.args[1]['series_ticker'],'KXGOLDW')
        with patch.object(overlay,'read_json',return_value={'markets':[self.m],'cursor':'next'}):
            with self.assertRaises(ValueError):
                overlay.select_chain(*self.spec[2:5])

    def test_overlap_by_exposure(self):
        self.book['hedges']=[dict(ticker='KXGOLDD-OTHER-T3150')]
        self.assertEqual(self.proposal()['status'],'Pass')
        self.book['hedges']=[dict(ticker='KXFED-27JAN-T4.50')]
        self.assertEqual(overlay._overlap(self.book,'KXFEDDECISION'),['KXFED-27JAN-T4.50'])
        self.assertEqual(self.proposal()['status'],'Review')

    def test_trading_opt_in_and_session(self):
        i=self.proposal()
        self.assertEqual(overlay._decision([i],self.book,self.now,False)['state'],'OBSERVE')
        self.assertEqual(overlay._decision([i],self.book,self.now,True)['state'],'SELECTED')
        self.assertEqual(overlay._decision([i],self.book,self.now+timedelta(days=1),True)['state'],'PASS')
        self.assertEqual(overlay._decision([i|dict(series='KXINXU')],self.book,self.now,True)['state'],'PASS')

    def test_one_per_sleeve_and_trial_limit(self):
        orders=[dict(sleeve='US Equities',cost='45')]
        self.assertTrue(capacity(orders,'US Equities',D(1)))
        self.assertTrue(capacity(orders,'Global Macro',D('50.01')))
        self.assertFalse(capacity(orders,'Global Macro',D(50)))
        orders.append(dict(sleeve='US Fixed Income',cost='45'))
        self.assertTrue(capacity(orders,'Global Macro',D(11)))
        self.assertFalse(capacity(orders,'Global Macro',D(10)))

    def test_confirm_after_decision_and_hold_if_terms_move(self):
        i=self.proposal()
        decision = self.now+timedelta(seconds=1)
        evidence=self.e|dict(observed_at=(decision+timedelta(seconds=1)).isoformat())
        now=decision+timedelta(seconds=2)
        self.assertEqual(overlay._validate(i,evidence,decision,now),(100,D('.20'),D('1.12')))
        for changed in (self.e, evidence|dict(observed_at=(now+timedelta(seconds=1)).isoformat()),
                        evidence|dict(yes_bid=['.79','100']), evidence|dict(yes_bid=['.80','99.99']),
                        evidence|dict(no_bid=['.10','10']),evidence|dict(fee_multiplier='1.1'),
                        evidence|dict(market=self.m|dict(rules_secondary='new rules')),
                        evidence|dict(market=self.m|dict(updated_time=(now+timedelta(days=1)).isoformat())),
                        evidence|dict(exchange_status=self.e['exchange_status']|dict(exchange_index_statuses=[]))):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                overlay._validate(i,changed,decision,now)
        with self.assertRaises(ValueError):
            overlay._validate(i,evidence,decision,now+timedelta(seconds=31))

    def test_no_long_exposure_no_market_request(self):
        self.book['sleeves']['Global Macro']['GLD']['qty']='-1'
        with patch.object(overlay,'read_json') as api:
            self.assertIsNone(self.proposal())
            api.assert_not_called()


if __name__=='__main__':
    unittest.main()
