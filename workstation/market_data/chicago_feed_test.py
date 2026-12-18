import json
from datetime import UTC, date, datetime, timedelta
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from workstation.market_data import chicago_feed as feed


DAY = date(2026, 12, 17)
NOW = datetime(2026, 12, 17, 2, tzinfo=UTC)
ROW_KEYS = {'kind', 'source', 'key', 'event_at', 'received_at', 'session', 'payload'}


class FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


def market(event_ticker, suffix='B38.5', **fields):
    return {
        'event_ticker': event_ticker,
        'ticker': f'{event_ticker}-{suffix}',
        'yes_sub_title': '38° to 39°',
        'status': 'active',
        'close_time': '2026-12-18T05:59:00Z',
        'updated_time': '2026-12-16T22:53:00Z',
        'rules_primary': ('Chicago (CLIMDW) ' + ('maximum' if 'HIGH' in event_ticker else 'minimum')
                          + ' temperature on Dec 17, 2026 as reported by The Weather Company.'),
        'rules_secondary': 'Preliminary readings may differ from the final reported value.',
        'yes_bid_dollars': '0.0300',
        'yes_ask_dollars': '0.0400',
        'yes_bid_size_fp': '76.00',
        'yes_ask_size_fp': '585.36',
        **fields,
    }


def period(start, temp, unit='F'):
    return {'startTime': start, 'temperature': temp, 'temperatureUnit': unit}


class ChicagoFeedTest(TestCase):
    def setUp(self):
        self.high = 'KXHIGHCHI-26DEC17'
        self.low = 'KXLOWTCHI-26DEC17'
        self.documents = {
            self.high: {'cursor': '', 'markets': [market(self.high)]},
            self.low: {'cursor': '', 'markets': [market(self.low, 'B23.5', yes_sub_title='23° to 24°')]},
            feed.NWS_STATION: {'properties': {
                'stationId': 'KMDW', 'timestamp': '2026-12-17T01:55:00+00:00',
                'temperature': {'unitCode': 'wmoUnit:degC', 'value': -2},
            }},
            feed.NWS_HOURLY: {'properties': {
                'updateTime': '2026-12-16T20:40:46+00:00',
                'generatedAt': '2026-12-16T22:37:55+00:00',
                'periods': [
                    period('2026-12-17T05:00:00Z', -10),
                    *[period((datetime(2026, 12, 17, 6, tzinfo=UTC) + timedelta(hours=hour)).isoformat(),
                             30 + (hour % 6)) for hour in range(24)],
                    period('2026-12-18T06:00:00Z', 99),
                ],
            }},
        }
        self.fetched = []

    def fetch(self, url):
        self.fetched.append(url)
        query = parse_qs(urlsplit(url).query)
        key = query.get('event_ticker', [url])[0]
        document = self.documents[key]
        if isinstance(document, Exception):
            raise document
        return document

    def collect(self, day=DAY):
        with patch.object(feed, '_get_json', side_effect=self.fetch), patch.object(feed, 'datetime', FixedClock):
            rows = feed.collect(day)
        json.dumps(rows, allow_nan=False)
        for row in rows:
            self.assertEqual(ROW_KEYS, set(row))
            self.assertEqual('2026-12-17T02:00:00Z', row['received_at'])
        return rows

    def test_public_sources_map_to_session_rows(self):
        high, low, station, forecast = self.collect()

        self.assertEqual([
            f'{feed.KALSHI_MARKETS}?event_ticker={self.high}',
            f'{feed.KALSHI_MARKETS}?event_ticker={self.low}',
            feed.NWS_STATION,
            feed.NWS_HOURLY,
        ], self.fetched)
        self.assertEqual(('quote', 'kalshi_high', self.high + '-B38.5', '2026-12-17', None),
                         (high['kind'], high['source'], high['key'], high['session'], high['event_at']))
        self.assertEqual({
            'label': '38° to 39°', 'side': 'high', 'bid': 0.03, 'ask': 0.04,
            'bid_size': 76.0, 'ask_size': 585.36, 'status': 'active',
            'close_time': '2026-12-18T05:59:00Z',
            'rules': market(self.high)['rules_primary'] + '\n\n' + market(self.high)['rules_secondary'],
        }, high['payload'])
        self.assertEqual(('kalshi_low', 'low', None), (low['source'], low['payload']['side'], low['event_at']))
        self.assertEqual(('observation', 'nws_station', 'KMDW', '2026-12-16', '2026-12-17T01:55:00Z'),
                         (station['kind'], station['source'], station['key'], station['session'], station['event_at']))
        self.assertAlmostEqual(28.4, station['payload']['temp_f'])
        self.assertEqual(('forecast', 'nws_hourly', '2026-12-17', '2026-12-17', '2026-12-16T20:40:46Z'),
                         (forecast['kind'], forecast['source'], forecast['key'], forecast['session'], forecast['event_at']))
        self.assertEqual({'low_f': 30.0, 'high_f': 35.0, 'hours': 24, 'full_session': True}, forecast['payload'])

    def test_closed_and_empty_books_preserve_market_metadata(self):
        self.documents[self.high]['markets'] = [
            market(self.high, 'B38.5', status='closed'),
            market(self.high, 'B40.5', close_time='2026-12-17T01:00:00Z'),
            market(self.high, 'B42.5', yes_bid_dollars='0.0000', yes_bid_size_fp='0.00', yes_ask_size_fp=None),
            market(self.high, 'B44.5', yes_ask_dollars='1.0000', yes_ask_size_fp='0.00'),
        ]
        closed, elapsed, one_sided, empty_ask, *_ = self.collect()

        for row in (closed, elapsed):
            self.assertEqual([None, None, None, None],
                             [row['payload'][field] for field in ('bid', 'ask', 'bid_size', 'ask_size')])
        self.assertEqual('closed', closed['payload']['status'])
        self.assertIsNone(one_sided['payload']['bid'])
        self.assertEqual(0, one_sided['payload']['bid_size'])
        self.assertEqual(0.04, one_sided['payload']['ask'])
        self.assertIsNone(one_sided['payload']['ask_size'])
        self.assertIsNone(empty_ask['payload']['ask'])
        self.assertEqual(0, empty_ask['payload']['ask_size'])

    def test_independent_health_rows_omit_remote_error_details(self):
        self.documents[self.high] = HTTPError('https://unused.invalid/private', 503, 'remote text', {}, None)
        self.documents[self.low]['markets'].append(
            market(self.low, 'B42.5', rules_primary='Chicago (CLIOHD) rules'))
        self.documents[feed.NWS_STATION] = URLError('secret remote error')
        self.documents[feed.NWS_HOURLY]['properties']['periods'] = [period('2026-12-17T06:00:00Z', None)]
        rows = self.collect()

        self.assertEqual(4, len(self.fetched))
        self.assertEqual(['kalshi_low'], [row['source'] for row in rows if row['kind'] == 'quote'])
        errors = {row['source']: row for row in rows if row['kind'] == 'health'}
        self.assertEqual({'kalshi_high', 'kalshi_low', 'nws_station', 'nws_hourly'}, set(errors))
        self.assertEqual('HTTP 503', errors['kalshi_high']['payload']['error'])
        self.assertIn('CLIMDW', errors['kalshi_low']['payload']['error'])
        self.assertEqual('network error', errors['nws_station']['payload']['error'])
        self.assertIn('no usable', errors['nws_hourly']['payload']['error'])
        for source, row in errors.items():
            self.assertEqual((source, '2026-12-17', None), (row['key'], row['session'], row['event_at']))

    def test_fall_back_forecast_counts_both_distinct_repeated_hours(self):
        day = date(2026, 11, 1)
        self.documents['KXHIGHCHI-26NOV01'] = {'markets': []}
        self.documents['KXLOWTCHI-26NOV01'] = {'markets': []}
        self.documents[feed.NWS_HOURLY]['properties'] = {
            'generatedAt': '2026-10-31T13:00:00-05:00',
            'periods': [
                period('2026-11-01T01:00:00-05:00', 1.0, 'C'),
                period('2026-11-01T01:00:00-06:00', 32),
                period('2026-11-01T07:00:00Z', 32),
            ],
        }
        forecast = next(row for row in self.collect(day) if row['kind'] == 'forecast')
        self.assertEqual('2026-10-31T18:00:00Z', forecast['event_at'])
        self.assertEqual({'low_f': 32, 'high_f': 33.8, 'hours': 2, 'full_session': False}, forecast['payload'])

    def test_wrong_station_and_unproven_forecast_time(self):
        self.documents[feed.NWS_STATION]['properties']['stationId'] = 'KORD'
        p=self.documents[feed.NWS_HOURLY]['properties']
        del p['updateTime'],p['generatedAt']
        self.assertEqual({r['source'] for r in self.collect() if r['kind']=='health'},
                         {'nws_station','nws_hourly'})
        p['updateTime']='2026-12-18T00:00:00Z'
        self.assertFalse(any(r['kind']=='forecast' for r in self.collect()))

    def test_wrong_settlement_date(self):
        m=self.documents[self.high]['markets'][0]
        m['rules_primary']=m['rules_primary'].replace('Dec 17','Dec 16')
        self.assertTrue(any(r['source']=='kalshi_high' and r['kind']=='health' for r in self.collect()))
