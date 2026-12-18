from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest import TestCase

from workstation.strategies import chicago_weather as weather


DAY = date(2026, 12, 17)
NOW = datetime(2026, 12, 17, 2, tzinfo=UTC)


def row(kind, source, key, session, received, payload, event_at=None):
    return {
        'kind': kind,
        'source': source,
        'key': key,
        'session': session.isoformat(),
        'received_at': received.isoformat(),
        'event_at': event_at.isoformat() if event_at else None,
        'payload': payload,
    }


def quote(side='high', suffix='B34.5', condition='between 34-35', label='34° to 35°',
          day=DAY, now=NOW, **fields):
    series, measure = weather.MARKETS[side]
    date_code = f'{day:%y%b%d}'.upper()
    day_label = f'{day:%b} {day.day}, {day.year}'
    rules = (f'If the {measure} temperature recorded at Chicago (CLIMDW) for {day_label}, is '
             f'{condition}° fahrenheit according to The Weather Company, then the market resolves to Yes.\n\n'
             'Preliminary readings may differ from the final reported value.')
    return row('quote', f'kalshi_{side}', f'{series}-{date_code}-{suffix}', day, now, {
        'side': side, 'label': label, 'rules': rules, 'status': 'active',
        'close_time': (now + timedelta(days=1)).isoformat(),
        'bid': '0.18', 'ask': '0.20', 'bid_size': '10.0', 'ask_size': '10.0',
        **fields,
    })


def nws_rows(day=DAY, now=NOW, hours=24):
    observation_at = now - timedelta(minutes=40)
    return [
        row('forecast', 'nws_hourly', day.isoformat(), day, now,
            {'full_session': True, 'hours': hours, 'high_f': 35.0, 'low_f': 30.0},
            now - timedelta(hours=3)),
        row('observation', 'nws_station', 'KMDW', observation_at.astimezone(weather.CHICAGO).date(),
            now, {'temp_f': 37.0}, observation_at),
    ]


class ChicagoWeatherTest(TestCase):
    def test_high_and_low_use_distinct_forecast_extrema(self):
        high = quote()
        low = quote('low', 'B30.5', 'between 30-31', '30° to 31°')
        events = [*nws_rows(), high, low]
        for side, contract in [('high', high), ('low', low)]:
            with self.subTest(side=side):
                signal = weather.decide(events, DAY, side, NOW)
                self.assertEqual('Candidate', signal['status'])
                self.assertEqual(side, signal['side'])
                self.assertEqual(contract['key'], signal['ticker'])
                self.assertEqual('YES', signal['outcome'])
                self.assertAlmostEqual(0.3720789733, signal['probability'])
                self.assertEqual(0.20, signal['price'])

    def test_chooses_largest_net_edge_across_quotes_using_opposite_yes_depth_for_no(self):
        high_tail = quote('high', 'T41', 'greater than 41', '42° or above',
                          bid='0.85', ask='0.90', bid_size='1.1', ask_size='40')
        decision = weather.decide([*nws_rows(), quote(), high_tail], DAY, 'high', NOW)
        self.assertEqual(('Candidate', high_tail['key'], 'NO', 0.15),
                         (decision['status'], decision['ticker'], decision['outcome'], decision['price']))
        self.assertAlmostEqual(0.99942297496, decision['probability'])
        high_tail['payload']['bid_size'] = '0.8'
        decision = weather.decide([*nws_rows(), quote(), high_tail], DAY, 'high', NOW)
        self.assertEqual(quote()['key'], decision['ticker'])

    def test_inclusive_tail_uses_half_degree_rounding(self):
        low_tail = quote('low', 'T29', 'less than 29', '28° or below', ask='0.10', bid='0.09')
        decision = weather.decide([*nws_rows(), low_tail], DAY, 'low', NOW)
        self.assertEqual('Candidate', decision['status'])
        self.assertAlmostEqual(0.2266273524, decision['probability'])

    def test_market_validation_checks_side_date_settlement_source_label_and_ticker(self):
        market = quote()
        self.assertTrue(weather.valid_market(market, DAY, 'high'))
        self.assertFalse(weather.valid_market(market, DAY, 'low'))
        self.assertFalse(weather.valid_market(market, DAY + timedelta(days=1), 'high'))
        self.assertFalse(weather.valid_market(dict(market, key='KXHIGHCHI-26DEC17-B35.5'), DAY, 'high'))
        for original, replacement in [('CLIMDW', 'CLIOHD'), ('Dec 17', 'Dec 16'),
                                      ('maximum', 'minimum'), ('The Weather Company', 'NWS')]:
            with self.subTest(replacement=replacement):
                rules = market['payload']['rules'].replace(original, replacement)
                self.assertFalse(weather.valid_market(quote(rules=rules), DAY, 'high'))
        self.assertFalse(weather.valid_market(quote(label='34° to 36°'), DAY, 'high'))
        self.assertFalse(weather.valid_market(quote('high', 'T41', 'greater than 41', '41° or above'), DAY, 'high'))

    def test_fee_rounding_and_budget_apply_before_threshold(self):
        market = quote(bid='0.30', ask='0.31')
        decision = weather.decide([*nws_rows(), market], DAY, 'high', NOW)
        self.assertEqual('Skip', decision['status'])
        self.assertIn('net edge', decision['reason'])
        self.assertEqual(Decimal('0.185'), weather._net_edge(0.9, Decimal('0.70'), Decimal(10)))

    def test_requires_fresh_sources_ordered_by_receipt(self):
        for index, bad_time in [(0, None), (0, NOW + timedelta(seconds=1)),
                                (0, NOW - timedelta(hours=12, seconds=1)),
                                (1, NOW - timedelta(hours=2, seconds=1)),
                                (2, NOW + timedelta(seconds=1)), (2, NOW - timedelta(minutes=6))]:
            with self.subTest(index=index, bad_time=bad_time):
                events = [*nws_rows(), quote()]
                events[index]['event_at'] = bad_time.isoformat() if bad_time else None
                self.assertEqual('Skip', weather.decide(events, DAY, 'high', NOW)['status'])

        forecast, observation = nws_rows()
        forecast['received_at'] = (NOW + timedelta(seconds=1)).isoformat()
        self.assertEqual('Skip', weather.decide([forecast, observation, quote()], DAY, 'high', NOW)['status'])
        stale_quote = quote(now=NOW - timedelta(minutes=6))
        self.assertEqual('Skip', weather.decide([*nws_rows(), stale_quote], DAY, 'high', NOW)['status'])

    def test_future_rows_are_invisible_and_latest_health_blocks_previous_success(self):
        current = quote(now=NOW - timedelta(seconds=10))
        failure = row('health', 'kalshi_high', 'kalshi_high', DAY, NOW, {'error': 'HTTP 503'})
        events = [*nws_rows(), current, failure]
        self.assertEqual('Skip', weather.decide(events, DAY, 'high', NOW)['status'])
        failure['received_at'] = (NOW + timedelta(seconds=1)).isoformat()
        self.assertEqual('Candidate', weather.decide(events, DAY, 'high', NOW)['status'])
        failure['source'] = 'kalshi_low'
        failure['received_at'] = NOW.isoformat()
        self.assertEqual('Candidate', weather.decide(events, DAY, 'high', NOW)['status'])

    def test_uses_latest_market_snapshot_and_requires_active_two_sided_books(self):
        old = quote(now=NOW - timedelta(seconds=5))
        for fields in ({'ask': None}, {'bid': '0.20'}, {'bid': '0.21'}, {'ask_size': '0.9'},
                       {'status': 'closed'}, {'close_time': NOW.isoformat()}):
            with self.subTest(fields=fields):
                new = quote('high', 'B36.5', 'between 36-37', '36° to 37°', **fields)
                self.assertEqual('Skip', weather.decide([*nws_rows(), old, new], DAY, 'high', NOW)['status'])

    def test_requires_kmdw_and_true_full_session_coverage(self):
        for change in ('wrong station', 'partial forecast', 'wrong hour count', 'inconsistent extrema'):
            with self.subTest(change=change):
                forecast, station = nws_rows()
                if change == 'wrong station':
                    station['key'] = 'KORD'
                elif change == 'partial forecast':
                    forecast['payload']['full_session'] = False
                elif change == 'wrong hour count':
                    forecast['payload']['hours'] = 23
                else:
                    forecast['payload']['low_f'] = 40.0
                self.assertEqual('Skip', weather.decide([forecast, station, quote()], DAY, 'high', NOW)['status'])

    def test_dst_day_uses_actual_hour_count_and_local_session(self):
        for day, now, hours in ((date(2026, 3, 8), datetime(2026, 3, 8, 2, tzinfo=UTC), 23),
                                (date(2026, 11, 1), datetime(2026, 11, 1, 2, tzinfo=UTC), 25)):
            with self.subTest(day=day):
                market = quote(day=day, now=now)
                self.assertEqual('Candidate', weather.decide([*nws_rows(day, now, hours), market],
                                                             day, 'high', now)['status'])
                self.assertEqual('Skip', weather.decide([*nws_rows(day, now), market], day, 'high', now)['status'])
        late = NOW + timedelta(hours=4)
        self.assertEqual('Skip', weather.decide([*nws_rows(), quote()], DAY, 'high', late)['status'])
