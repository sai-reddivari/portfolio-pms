"""Public Chicago temperature inputs for one local market session."""

import json
import math
import os
import re
import ssl
from datetime import UTC, date, datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


CHICAGO = ZoneInfo('America/Chicago')
KALSHI_MARKETS = 'https://external-api.kalshi.com/trade-api/v2/markets'
NWS_STATION = 'https://api.weather.gov/stations/KMDW/observations/latest'
NWS_HOURLY = 'https://api.weather.gov/gridpoints/LOT/72,69/forecast/hourly'
REQUEST_TIMEOUT = 8
SYSTEM_CA_FILE = Path('/etc/ssl/cert.pem')
MONTH_CODES = 'JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split()


class SourceDataError(ValueError):
    """A source failure whose locally produced message is safe to store."""


def _get_json(url):
    context = ssl.create_default_context()
    verify_paths = ssl.get_default_verify_paths()
    # Framework Python on macOS may have no CA bundle configured.
    if (
        not verify_paths.cafile
        and not verify_paths.capath
        and verify_paths.openssl_cafile_env not in os.environ
        and verify_paths.openssl_capath_env not in os.environ
        and SYSTEM_CA_FILE.is_file()
    ):
        context.load_verify_locations(cafile=SYSTEM_CA_FILE)
    request = Request(url, headers={
        'Accept': 'application/geo+json, application/json',
        'User-Agent': 'SaiFi/1.0 (Chicago temperature data)',
    })
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT, context=context) as response:
            return json.load(response)
    except (ValueError, RecursionError):
        raise SourceDataError('invalid JSON response') from None


def _utc_iso(value):
    return value.astimezone(UTC).isoformat().replace('+00:00', 'Z')


def _parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    if timestamp.tzinfo is None:
        return None
    return timestamp.astimezone(UTC)


def _number(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _fahrenheit(value, unit):
    temperature = _number(value)
    if temperature is None:
        return None
    if unit in ('F', 'wmoUnit:degF'):
        return temperature
    if unit in ('C', 'wmoUnit:degC'):
        return _number(temperature * 1.8 + 32)
    return None


def _properties(document):
    properties = document.get('properties') if isinstance(document, dict) else None
    if not isinstance(properties, dict):
        raise SourceDataError('missing NWS properties')
    return properties


def _row(kind, source, key, session, received, payload, event_at=None):
    return {
        'kind': kind,
        'source': source,
        'key': key,
        'event_at': _utc_iso(event_at) if event_at else None,
        'received_at': _utc_iso(received),
        'session': session,
        'payload': payload,
    }


def _health(source, session, received, message):
    return _row('health', source, source, session, received, {'error': message})


def _book_side(market, side):
    price = _number(market.get(f'yes_{side}_dollars'))
    size = _number(market.get(f'yes_{side}_size_fp'))
    if size == 0:
        return None, 0.0
    if price is None or not 0 < price < 1:
        return None, None
    return price, size if size is not None and size > 0 else None


def _market_quote(market, event_ticker, side, source, session, received):
    if not isinstance(market, dict) or market.get('event_ticker') != event_ticker:
        raise SourceDataError('unexpected event ticker in Kalshi market')
    ticker = market.get('ticker')
    if not isinstance(ticker, str) or not ticker.startswith(f'{event_ticker}-'):
        raise SourceDataError('invalid Kalshi market ticker')
    primary = market.get('rules_primary')
    if not isinstance(primary, str) or not re.search(r'\bChicago\s+\(CLIMDW\)', primary):
        raise SourceDataError('Kalshi primary rules did not confirm Chicago (CLIMDW)')
    expected = 'maximum' if side == 'high' else 'minimum'
    day = date.fromisoformat(session)
    day_label = f'{day:%b} {day.day}, {day.year}'
    if expected not in primary.lower() or day_label not in primary or 'The Weather Company' not in primary:
        raise SourceDataError('market date, temperature measure or settlement source mismatch')
    secondary = market.get('rules_secondary')
    rules = f'{primary}\n\n{secondary}' if isinstance(secondary, str) and secondary else primary
    close_time = _parse_time(market.get('close_time'))
    status = market.get('status')
    label = market.get('yes_sub_title')
    if close_time is None or not all(isinstance(value, str) and value.strip() for value in (status, label)):
        raise SourceDataError('Kalshi market missing status, label, or close time')

    bid = ask = bid_size = ask_size = None
    if status == 'active' and close_time > received:
        bid, bid_size = _book_side(market, 'bid')
        ask, ask_size = _book_side(market, 'ask')
    return _row('quote', source, ticker, session, received, {
        **({'title': market['title'], 'open_time': market['open_time'],
            'standard_binary': (market.get('market_type') == 'binary'
                and _number(market.get('notional_value_dollars')) == 1
                and not market.get('is_provisional'))}
           if market.get('title') and _parse_time(market.get('open_time')) else {}),
        'label': label,
        'side': side,
        'bid': bid,
        'ask': ask,
        'bid_size': bid_size,
        'ask_size': ask_size,
        'status': status,
        'close_time': _utc_iso(close_time),
        'rules': rules,
    })


def _market_rows(document, event_ticker, side, source, session, received):
    markets = document.get('markets') if isinstance(document, dict) else None
    if not isinstance(markets, list) or not markets:
        raise SourceDataError(f'no markets returned for {event_ticker}')
    rows = []
    errors = set()
    for market in markets:
        try:
            rows.append(_market_quote(market, event_ticker, side, source, session, received))
        except SourceDataError as error:
            errors.add(str(error))
    if errors:
        rows.append(_health(source, session, received, ', '.join(sorted(errors))))
    return rows


def _observation(document, source, received):
    properties = _properties(document)
    timestamp = _parse_time(properties.get('timestamp'))
    station = properties.get('stationId') or str(properties.get('station', '')).rsplit('/', 1)[-1]
    if station != 'KMDW':
        raise SourceDataError('unverified observation station')
    if timestamp is None or timestamp > received:
        raise SourceDataError('missing or invalid KMDW observation time')
    temperature = properties.get('temperature')
    if not isinstance(temperature, dict):
        raise SourceDataError('missing KMDW observation temperature')
    temp_f = _fahrenheit(temperature.get('value'), temperature.get('unitCode'))
    if temp_f is None:
        raise SourceDataError('missing or invalid KMDW observation temperature')
    session = timestamp.astimezone(CHICAGO).date().isoformat()
    return _row('observation', source, 'KMDW', session, received, {'temp_f': temp_f}, timestamp)


def _forecast(document, source, day, session, received):
    properties = _properties(document)
    periods = properties.get('periods')
    if not isinstance(periods, list):
        raise SourceDataError('missing NWS hourly forecast periods')
    temperatures = {}
    for period in periods:
        if not isinstance(period, dict):
            continue
        start = _parse_time(period.get('startTime'))
        if start is None or start.astimezone(CHICAGO).date() != day:
            continue
        temp_f = _fahrenheit(period.get('temperature'), period.get('temperatureUnit'))
        if temp_f is not None:
            temperatures[start] = temp_f
    if not temperatures:
        raise SourceDataError('no usable NWS hourly temperatures for Chicago session')
    updated = _parse_time(properties.get('updateTime')) or _parse_time(properties.get('generatedAt'))
    if updated is None or updated > received:
        raise SourceDataError('missing or future NWS forecast timestamp')
    midnight = datetime(day.year,day.month,day.day,tzinfo=CHICAGO)
    first = midnight.astimezone(UTC)
    end = (midnight + timedelta(days=1)).astimezone(UTC)
    required = {first + timedelta(hours=i) for i in range((end-first)//timedelta(hours=1))}
    return _row('forecast', source, session, session, received, {
        'full_session': set(temperatures) == required,
        'low_f': min(temperatures.values()),
        'high_f': max(temperatures.values()),
        'hours': len(temperatures),
    }, updated)


def collect(day: date) -> list[dict]:
    """Poll public sources for a Chicago local date, typically tomorrow."""
    session = day.isoformat()
    market_date = f'{day.year % 100:02d}{MONTH_CODES[day.month - 1]}{day.day:02d}'
    events = {'kalshi_high': f'KXHIGHCHI-{market_date}', 'kalshi_low': f'KXLOWTCHI-{market_date}'}
    urls = {source: f'{KALSHI_MARKETS}?{urlencode({"event_ticker": ticker})}' for source, ticker in events.items()}
    urls.update(nws_station=NWS_STATION, nws_hourly=NWS_HOURLY)
    rows = []
    for source, url in urls.items():
        try:
            document = _get_json(url)
            received = datetime.now(UTC)
            if source in events:
                side = 'high' if source == 'kalshi_high' else 'low'
                rows.extend(_market_rows(document, events[source], side, source, session, received))
            elif source == 'nws_station':
                rows.append(_observation(document, source, received))
            else:
                rows.append(_forecast(document, source, day, session, received))
        except HTTPError as error:
            rows.append(_health(source, session, datetime.now(UTC), f'HTTP {error.code}'))
        except URLError as error:
            message = 'network error'
            if isinstance(error.reason, ssl.SSLCertVerificationError):
                message = 'TLS certificate verification failed'
            elif isinstance(error.reason, TimeoutError):
                message = 'request timed out'
            rows.append(_health(source, session, datetime.now(UTC), message))
        except TimeoutError:
            rows.append(_health(source, session, datetime.now(UTC), 'request timed out'))
        except (OSError, HTTPException):
            rows.append(_health(source, session, datetime.now(UTC), 'network error'))
        except SourceDataError as error:
            rows.append(_health(source, session, datetime.now(UTC), str(error)))
    return rows
