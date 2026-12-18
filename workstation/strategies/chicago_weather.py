"""Offline screening for next-day Chicago temperature paper trades."""

import math
import re
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING

from workstation.market_data.chicago_feed import CHICAGO, MONTH_CODES


MIN_EDGE = Decimal('0.05')
BUDGET = Decimal('5.00')
MAX_QTY = 10
FORECAST_MAX_AGE = timedelta(hours=12)
OBSERVATION_MAX_AGE = timedelta(hours=2)
QUOTE_MAX_AGE = timedelta(minutes=5)

# Illustrative assumptions. Forecast error has not been calibrated against CLIMDW.
ERROR_SIGMA_F = 2.0
STANDARD_TAKER_FEE_RATE = Decimal('0.07')
CENT = Decimal('0.01')
MARKETS = {'high': ('KXHIGHCHI', 'maximum'), 'low': ('KXLOWTCHI', 'minimum')}


def _timestamp(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime) or value.utcoffset() is None:
        return None
    try:
        return value.astimezone(UTC)
    except (OverflowError, ValueError):
        return None


def _decimal(value):
    if not isinstance(value, (Decimal, float, int, str)) or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def _finite_float(value):
    parsed = _decimal(value)
    if parsed is None:
        return None
    number = float(parsed)
    return number if math.isfinite(number) else None


def _latest(events, source, include, now):
    """Keep the latest visible reply from one source, including its health rows."""
    latest_receipt = None
    rows = []
    for row in events:
        if not isinstance(row, dict) or row.get('source') != source or not include(row):
            continue
        received = _timestamp(row.get('received_at'))
        if received is None or received > now:
            continue
        if latest_receipt is None or received > latest_receipt:
            latest_receipt = received
            rows = []
        if received == latest_receipt:
            rows.append(row)
    return rows, latest_receipt


def _fresh_event(row, received, now, max_age):
    timestamp = _timestamp(row.get('event_at'))
    return timestamp is not None and timestamp <= received and now - timestamp <= max_age


def _market_band(event, day, side):
    """Return inclusive integer bounds, with None on the open end of a tail."""
    if side not in MARKETS or type(day) is not date or not isinstance(event, dict):
        return None
    payload = event.get('payload')
    if (event.get('kind') != 'quote' or event.get('source') != f'kalshi_{side}'
            or event.get('session') != day.isoformat() or not isinstance(payload, dict)
            or payload.get('side') != side):
        return None

    ticker = event.get('key')
    label = payload.get('label')
    rules = payload.get('rules')
    if not all(isinstance(value, str) for value in (ticker, label, rules)):
        return None

    series, measure = MARKETS[side]
    month = MONTH_CODES[day.month - 1]
    event_ticker = f'{series}-{day.year % 100:02d}{month}{day.day:02d}'
    day_label = f'{month.title()} {day.day}, {day.year}'
    primary = rules.partition('\n\n')[0].strip()
    terms = re.fullmatch(
        rf'If the {measure} temperature recorded at Chicago \(CLIMDW\) for {day_label}, '
        r'is (.+?)°\s*fahrenheit according to The Weather Company, then the market resolves to Yes\.',
        primary, flags=re.IGNORECASE,
    )
    if terms is None:
        return None

    condition = terms[1].lower()
    between = re.fullmatch(r'between (-?[0-9]{1,3})\s*[-–]\s*(-?[0-9]{1,3})', condition)
    if between:
        lower, upper = int(between[1]), int(between[2])
        midpoint = Decimal(lower + upper) / 2
        if (lower <= upper and ticker == f'{event_ticker}-B{midpoint:.1f}'
                and label == f'{lower}° to {upper}°'):
            return lower, upper
        return None

    tail = re.fullmatch(r'(less|greater) than (-?[0-9]{1,3})', condition)
    if tail and ticker == f'{event_ticker}-T{int(tail[2])}':
        threshold = int(tail[2])
        if tail[1] == 'less' and label == f'{threshold - 1}° or below':
            return None, threshold - 1
        if tail[1] == 'greater' and label == f'{threshold + 1}° or above':
            return threshold + 1, None
    return None


def valid_market(event: dict, day: date, side: str) -> bool:
    """Confirm the event, contract band and primary CLIMDW rules."""
    return _market_band(event, day, side) is not None


def _yes_probability(mean, band):
    lower, upper = band
    divisor = ERROR_SIGMA_F * math.sqrt(2)
    below = 0.0 if lower is None else math.erfc((mean - (lower - 0.5)) / divisor) / 2
    through = 1.0 if upper is None else math.erfc((mean - (upper + 0.5)) / divisor) / 2
    return through - below


def _net_edge(probability, price, size):
    fee_unit = STANDARD_TAKER_FEE_RATE * price * (1 - price)
    for qty in range(int(min(size, MAX_QTY)), 0, -1):
        fee = (qty * fee_unit).quantize(CENT, rounding=ROUND_CEILING)
        if qty * price + fee <= BUDGET:
            return Decimal(str(probability)) - price - fee / qty
    return None


def _book(event, received, now):
    # Public market snapshots sometimes supply only the local receipt timestamp.
    if event.get('event_at') is not None and not _fresh_event(event, received, now, QUOTE_MAX_AGE):
        return None
    payload = event['payload']
    close_time = _timestamp(payload.get('close_time'))
    if payload.get('status') != 'active' or close_time is None or close_time <= now:
        return None
    bid, ask, bid_size, ask_size = (_decimal(payload.get(key)) for key in ('bid', 'ask', 'bid_size', 'ask_size'))
    if (None in (bid, ask, bid_size, ask_size) or not 0 < bid < ask < 1
            or min(bid_size, ask_size) < 1):
        return None
    return bid, ask, bid_size, ask_size


def decide(events: list[dict], day: date, side: str, now: datetime) -> dict:
    """Choose the largest qualifying model edge from rows visible at the cutoff."""
    def skip(reason):
        return {'side': side, 'status': 'Skip', 'reason': reason}

    if side not in MARKETS:
        return skip('Unsupported Chicago temperature side.')
    if not isinstance(now, datetime) or now.utcoffset() != timedelta(0):
        return skip('A UTC as-of timestamp is required.')
    today = now.astimezone(CHICAGO).date()
    if type(day) is not date or day != today + timedelta(days=1):
        return skip('The market date must be tomorrow in Chicago.')
    session = day.isoformat()

    def for_session(row):
        return row.get('session') == session

    forecast, forecast_receipt = _latest(events, 'nws_hourly', for_session, now)
    if any(row.get('kind') == 'health' for row in forecast):
        return skip('NWS hourly forecast source reported a health error.')
    if len(forecast) != 1 or forecast[0].get('kind') != 'forecast' or forecast[0].get('key') != session:
        return skip('A current NWS hourly forecast for this session is missing.')
    forecast = forecast[0]
    if not _fresh_event(forecast, forecast_receipt, now, FORECAST_MAX_AGE):
        return skip('NWS forecast source time is missing, stale or after receipt.')
    payload = forecast.get('payload')
    midnight = datetime.combine(day, time.min, CHICAGO)
    end = (midnight + timedelta(days=1)).astimezone(UTC)
    hours = (end - midnight.astimezone(UTC)) // timedelta(hours=1)
    if (not isinstance(payload, dict) or payload.get('full_session') is not True
            or payload.get('hours') != hours):
        return skip('NWS hourly forecast lacks full Chicago session coverage.')
    low, high = _finite_float(payload.get('low_f')), _finite_float(payload.get('high_f'))
    if low is None or high is None or low > high:
        return skip('NWS forecast extrema are missing or invalid.')

    observation_sessions = (today.isoformat(), (today - timedelta(days=1)).isoformat())

    def for_station(row):
        if row.get('kind') == 'health':
            return for_session(row)
        return row.get('session') in observation_sessions

    observations, station_receipt = _latest(events, 'nws_station', for_station, now)
    if any(row.get('kind') == 'health' for row in observations):
        return skip('NWS station source reported a health error.')
    if len(observations) != 1:
        return skip('A recent KMDW observation is required.')
    station = observations[0]
    payload = station.get('payload')
    if (station.get('kind') != 'observation' or station.get('key') != 'KMDW'
            or not isinstance(payload, dict) or _finite_float(payload.get('temp_f')) is None
            or not _fresh_event(station, station_receipt, now, OBSERVATION_MAX_AGE)
            or _timestamp(station['event_at']).astimezone(CHICAGO).date().isoformat() != station.get('session')):
        return skip('A recent KMDW observation with a valid source time is required.')

    quotes, quote_receipt = _latest(events, f'kalshi_{side}', for_session, now)
    if any(row.get('kind') == 'health' for row in quotes):
        return skip('Kalshi source reported a health error for this market side.')
    if quote_receipt is None or now - quote_receipt > QUOTE_MAX_AGE:
        return skip('A fresh Kalshi quote snapshot is required.')

    mean = high if side == 'high' else low
    ticker_counts = Counter(row['key'] for row in quotes if isinstance(row.get('key'), str))
    best = None
    eligible_book = False
    for quote in quotes:
        band = _market_band(quote, day, side)
        if band is None or ticker_counts[quote['key']] != 1:
            continue
        book = _book(quote, quote_receipt, now)
        if book is None:
            continue
        eligible_book = True
        bid, ask, bid_size, ask_size = book
        yes_probability = _yes_probability(mean, band)
        for outcome, probability, price, size in (
            ('YES', yes_probability, ask, ask_size),
            ('NO', 1 - yes_probability, 1 - bid, bid_size),
        ):
            edge = _net_edge(probability, price, size)
            if edge is not None and edge >= MIN_EDGE:
                candidate = (edge, quote['key'], outcome, probability, price)
                if best is None or candidate > best:
                    best = candidate

    if best is None:
        if eligible_book:
            return skip('No outcome meets the $0.05 net edge after estimated fees within the paper budget.')
        return skip('No verified active CLIMDW contract has a fresh, uncrossed two-sided book with depth.')

    edge, ticker, outcome, probability, price = best
    return {
        'side': side,
        'status': 'Candidate',
        'reason': f'Illustrative NWS model net edge ${edge:.3f} per contract after estimated taker fees.',
        'ticker': ticker,
        'outcome': outcome,
        'probability': probability,
        'price': float(price),
    }
