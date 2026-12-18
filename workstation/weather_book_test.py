"""Offline checks. Integration uses an explicitly restored, rollback-only scratch ledger."""
from datetime import datetime, timedelta
from decimal import Decimal
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

import psycopg

from . import chicago, weather_book as weather
from .storage import event_store, ledger_stream
from .strategies.chicago_weather_test import DAY, NOW, quote, nws_rows


def sample():
    row = quote(title='Simulated Chicago high', standard_binary=True,
                open_time=(NOW - timedelta(hours=6)).isoformat(),bid=.18,ask=.20)
    p = row['payload']
    p['close_time'] = p['close_time'].replace('+00:00','Z')
    primary, secondary = p['rules'].split('\n\n')
    market = dict(ticker=row['key'], event_ticker=row['key'].rsplit('-',1)[0],market_type='binary',
                  title=p['title'],yes_sub_title=p['label'],open_time=p['open_time'],
                  close_time=p['close_time'],notional_value_dollars='1',rules_primary=primary,
                  rules_secondary=secondary,status='active')
    evidence = dict(market=market,observed_at=NOW.isoformat(),series_ticker='KXHIGHCHI',
                    yes_bid=['0.18','7'],no_bid=['0.80','3.75'],fee_type='quadratic',fee_multiplier=1,
                    exchange_status={'exchange_active':True,'trading_active':True})
    ticket = dict(side='high',outcome='YES',ticker=row['key'],at=NOW.isoformat(),
                  session=DAY.isoformat(),price=.20,probability=.37)
    return row,evidence,ticket


class ConfirmationTests(TestCase):
    def test_rounds_down_to_displayed_depth_and_rounds_fee_up(self):
        row, e, t = sample()
        self.assertEqual(weather.confirm(t,e,row['payload'],NOW)[:3],
                         (3,Decimal('.20'),Decimal('.04')))
        e['no_bid'][1] = '200'
        self.assertEqual(weather.confirm(t,e,row['payload'],NOW)[0],10)

    def test_bad_books_and_terms_never_fill(self):
        row, e, t = sample()
        for delta in [dict(observed_at=(NOW-timedelta(minutes=1)).isoformat()),
                      dict(observed_at=(NOW+timedelta(seconds=1)).isoformat()),
                      dict(no_bid=['0.80','.99']),dict(no_bid=['0.79','5']),
                      dict(no_bid=None),dict(yes_bid=['0.22','5']),
                      dict(exchange_status={'trading_active':True,'exchange_active':False}),
                      dict(market=dict(e['market'],rules_primary='Other station')),
                      dict(fee_multiplier=20)]:
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                weather.confirm(t,e|delta,row['payload'],NOW)


class FixedClock(datetime):
    instant = NOW

    @classmethod
    def now(cls,tz=None):
        return cls.instant.astimezone(tz)


class PaperCycleTest(TestCase):
    def test_atomic_replay_and_hold(self):
        dsn = os.getenv('SAIFI_LEDGER_TEST_DSN')
        if not dsn:
            self.skipTest('Requires a scratch ledger before Chicago activation')
        with psycopg.connect(dsn,autocommit=True) as db, db.transaction(force_rollback=True), \
                tempfile.TemporaryDirectory() as tmp, patch.object(weather,'datetime',FixedClock), \
                patch.object(chicago,'datetime',FixedClock):
            self.assertIsNone(db.execute("SELECT to_regnamespace('paper_stream')").fetchone()[0])
            event_store.install(db)
            ledger_stream.install(db)
            weather.install(db)
            master = Path(tmp)/'copy.sqlite'
            # Allocate IDs outside the range of the restored catalog.
            import sqlite3
            from .security_master.setup import prepare_master
            from contextlib import closing
            with closing(sqlite3.connect(master)) as src:
                prepare_master(src)
                with src:
                    src.execute('BEGIN')
                    from .security_master.setup import register
                    register(src,'KALSHI','TEST','Placeholder','KALSHI_BINARY','USD',exchange='KALSHI')
                    src.execute("UPDATE securities SET instrument_id=9999999 WHERE provider_symbol='TEST'")
            row,e,_ = sample()
            low = dict(row,kind='health',source='kalshi_low',key='kalshi_low',payload={'error':'Test outage'})

            def cycle(offset, arm):
                FixedClock.instant = NOW+timedelta(seconds=offset)
                at = FixedClock.instant.isoformat()
                rows = [dict(r,received_at=at) for r in [row,low,*nws_rows()]]
                with patch.object(chicago,'collect',return_value=rows), \
                        patch.object(weather,'capture',return_value=dict(e,observed_at=at)):
                    return chicago.poll(db,DAY,database=master,enabled=lambda:arm)

            start = cycle(0,False)
            before = weather.read_frame(db,start)['trading']
            with patch.object(weather,'save_frame',side_effect=RuntimeError('interrupt')), \
                    self.assertRaisesRegex(RuntimeError,'interrupt'):
                cycle(1,True)
            self.assertEqual(db.execute('SELECT count(*) FROM paper_stream.weather_entry').fetchone()[0],0)
            self.assertEqual(float(weather.retail_report(db)['cash']),before['cash'])
            entry = cycle(2,True)
            event_store.restore(db)
            latest = weather.read_frame(db,cycle(3,True))
            self.assertEqual(len(latest['trading']['positions']),1)
            position = latest['trading']['positions'][0]
            self.assertEqual(position['checkpoint'],entry)
            self.assertEqual(position['cost'],.64)
            self.assertAlmostEqual(before['cash']-latest['trading']['cash'],.64)
            self.assertEqual([d['status'] for d in latest['trading']['decisions']],['Hold','Skip'])
            self.assertEqual(weather.read_frame(db,start)['trading'],before)
            self.assertEqual(ledger_stream.audit(db)['mismatched_ids'],[])
            self.assertFalse(event_store.reconcile(db))
