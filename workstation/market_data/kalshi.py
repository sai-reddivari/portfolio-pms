"""Read Kalshi binary-market daily bars. Prices are dollars per YES contract."""
import json
import ssl
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

BASE = "https://external-api.kalshi.com/trade-api/v2"


NEW_YORK = ZoneInfo("America/New_York")


def session_end(day):
    return datetime.combine(day + timedelta(days=1), time.min, NEW_YORK)


def request_history(db, instrument_id, day):
    db.execute("""INSERT INTO paper_market.history_request(instrument_id,through_at)
                  VALUES (%s,%s) ON CONFLICT DO NOTHING""", (instrument_id,session_end(day)))


def read_json(path, params=None):
    ca_file = Path("/etc/ssl/cert.pem")
    context = ssl.create_default_context(cafile=str(ca_file) if ca_file.is_file() else None)
    url = BASE + path + ("?" + urlencode(params) if params else "")
    with urlopen(url, timeout=12, context=context) as response:
        return json.load(response)


def daily_bars(series, ticker, start, end):
    """Return complete bars through the cutoff, preserving missing trades and quotes."""
    symbol = quote(ticker, safe="")
    path = f"/series/{quote(series, safe='')}/markets/{symbol}/candlesticks"
    params = {"start_ts": int(start.timestamp()), "end_ts": int(end.timestamp()),
              "period_interval": 1440}
    try:
        result = read_json(path, params)
    except HTTPError as exc:
        if exc.code != 404:
            raise
        result = read_json(f"/historical/markets/{symbol}/candlesticks", params)
    if result.get("ticker", ticker) != ticker:
        raise ValueError(f"Unexpected ticker in {ticker} price response")
    bars = []
    seen = set()
    for item in result["candlesticks"]:
        period_end = datetime.fromtimestamp(item["end_period_ts"], timezone.utc)
        if not start <= period_end <= end or period_end in seen:
            raise ValueError(f"Invalid or duplicate {ticker} period ending {period_end}")
        seen.add(period_end)
        prices = []
        for key in ("yes_bid", "yes_ask", "price"):
            value = (item.get(key) or {}).get("close_dollars")
            prices.append(None if value is None else Decimal(str(value)))
        volume = item.get("volume_fp")
        bars.append((period_end, *prices, None if volume is None else Decimal(str(volume))))
    return bars
