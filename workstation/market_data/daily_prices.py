"""Refresh completed-session OHLCV from original providers, partitioned by price basis."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
from datetime import date, datetime, timedelta, timezone
import io
import json
import math
import os
from pathlib import Path
from zoneinfo import ZoneInfo
import sqlite3

from .price_catalog import publish_coverage
from .price_history import DATABASE
from .research_refresh import api_key, get

MODULE = Path(__file__).parent
PRICE_DATABASE = DATABASE.parent.parent / ".local-runtime/market-data/daily_price_data.sqlite"
FMP = "https://financialmodelingprep.com/stable/historical-price-eod/"
JQUANTS = "https://api.jquants.com/v2/indices/bars/daily"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv"
RESEARCH_START = date(2020, 10, 22)
PAPER_START = date(2026, 9, 30)
LISTED_TYPES = {"EQUITY", "FIXED_INCOME", "COMMODITY", "CURRENCY"}


def instruments(catalog):
    with closing(sqlite3.connect(Path(catalog).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("""
            SELECT s.instrument_id,s.provider_symbol AS symbol,s.reference_source AS provider,
                   c.instrument_type,s.instrument_subtype,s.currency,
                   d.units AS research_units,d.series_id
            FROM securities s JOIN instrument_classes c USING(instrument_subtype)
            LEFT JOIN research_price_defaults d USING (instrument_id)
            ORDER BY s.instrument_id""")]


def price_fields(record, aliases):
    """Preserve null optional fields and check numeric domains."""
    values = []
    for fields in aliases:
        value = next((record[k] for k in fields if record.get(k) is not None), None)
        if value in (None, "", "."):
            values.append(None)
        else:
            value = float(value)
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"Invalid price field {fields[0]}")
            values.append(value)
    return values


def get_chunk(instrument, basis, start, end, key):
    provider, symbol = instrument["provider"], instrument["symbol"]
    if provider == "FMP":
        route = {"AS_TRADED": "non-split-adjusted", "ADJUSTED": "dividend-adjusted", "FX_SPOT": "full"}[basis]
        endpoint = FMP + route
        params = {"symbol": symbol, "from": start, "to": end, "apikey": key}
        id_field, day_field = "symbol", "date"
        ohlc = [(k,) if basis == "FX_SPOT" else ("adj" + k.title(), k) for k in ("open","high","low","close")]
    elif provider == "J-Quants":
        endpoint = JQUANTS
        params = {"code": symbol, "from": start, "to": end}
        id_field, day_field = "Code", "Date"
        ohlc = [(k,) for k in "OHLC"]
    else:
        endpoint = FRED
        params = {"id": symbol, "cosd": start, "coed": end}
        id_field, day_field = None, "observation_date"
        ohlc = [("open",),("high",),("low",),(symbol,)]
    headers = {"x-api-key":key} if provider == "J-Quants" else {}
    units = instrument["research_units"] or ("Index points" if basis == "PRICE_INDEX" else "USD per share")
    pages, days = set(), set()
    while True:
        raw = get(endpoint, params, headers)
        fetched = datetime.now(timezone.utc).isoformat()  # This page has actually arrived.
        next_page = None
        if endpoint == FRED:
            records = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
            if symbol not in (records.fieldnames or ()):
                raise ValueError(f"FRED response missing column {symbol}")
        else:
            payload = json.loads(raw)
            if provider == "J-Quants":
                next_page, records = payload.get("pagination_key"), payload["data"]
            else:
                records = payload
            if not isinstance(records, list):
                raise ValueError(f"Invalid {symbol} provider response")
        for record in records:
            session = date.fromisoformat(record[day_field])
            if id_field and str(record[id_field]) != symbol:
                raise ValueError(f"Unexpected instrument in {symbol} response")
            if not start <= session <= end or session in days:
                raise ValueError(f"Unexpected or duplicate session for {symbol}: {session}")
            days.add(session)
            if basis == "FX_SPOT" and (session.weekday() >= 5 or session.strftime("%m-%d") in ("01-01","12-25")
                                        or record.get("volume") == 0):
                continue
            values = price_fields(record, ohlc + [("volume",),("vwap",)])
            if values[3] is None and endpoint == FRED:
                continue
            if values[3] is None:
                raise ValueError(f"Missing {symbol} {basis} close on {session}")
            yield (instrument["instrument_id"],symbol,session.isoformat(),provider,basis,*values,
                   instrument["currency"],units,endpoint,fetched)
        if not next_page:
            return
        if next_page in pages or len(pages) >= 100:
            raise ValueError(f"Invalid pagination for {symbol}")
        pages.add(next_page)
        params["pagination_key"] = next_page


def fetch_item(task):
    instrument, basis, start, end, key = task
    rows = []
    # Bound requests below provider maximums. No missing range is inferred to be a holiday.
    cursor = start
    while cursor <= end:
        last = min(end,date(cursor.year + 2,12,31))
        rows.extend(get_chunk(instrument,basis,cursor,last,key))
        cursor = last + timedelta(days=1)
    if not rows:
        raise ValueError(f"No {basis} data for {instrument['symbol']} ({start} to {end})")
    return instrument,basis,start,end,rows


def refresh(catalog, price_db, through_us, through_japan, symbols=(), *, listed_start=PAPER_START, since=None):
    selections = []
    requested = set(symbols)
    for item in instruments(catalog):
        if requested and item["symbol"] not in requested:
            continue
        provider = item["provider"]
        if item["instrument_type"] == "FX" and provider == "FMP":
            bases = ("FX_SPOT",)
        elif provider in ("J-Quants","FRED","FRED (Nikkei)") and item["instrument_type"] == "INDEX":
            bases = ("PRICE_INDEX",)
        elif provider == "FMP" and item["instrument_type"] in LISTED_TYPES:
            bases = ("AS_TRADED","ADJUSTED")
        else:
            continue
        start = RESEARCH_START if item["series_id"] else listed_start
        if since is not None:
            start = max(start,since)
        end = through_japan if provider in ("J-Quants","FRED (Nikkei)") else through_us
        tokyo = provider in ("J-Quants", "FRED (Nikkei)")
        local_now = datetime.now(ZoneInfo("Asia/Tokyo" if tokyo else "America/New_York"))
        # Tokyo cash equities close at 15:30, NY cash equities at 16:00 and FX at 17:00.
        close_minute = 930 if tokyo else (1020 if item["instrument_type"] == "FX" else 960)
        if end > local_now.date() or (end == local_now.date()
                                      and local_now.hour * 60 + local_now.minute < close_minute):
            raise ValueError(f"Requested session is still open for {item['symbol']}")
        if end < start:
            raise ValueError(f"End precedes start for {item['symbol']}")
        selections.extend((item,b,start,end) for b in bases)
    missing = requested - {s[0]["symbol"] for s in selections}
    if missing or not selections:
        raise ValueError(f"No supported source for {sorted(missing or requested)}")
    keys = {p: api_key(p) for p in {s[0]["provider"] for s in selections} if p in ("FMP","J-Quants")}
    tasks = [(*s,keys.get(s[0]["provider"])) for s in selections]
    with ThreadPoolExecutor(max_workers=3) as pool:
        batches = list(pool.map(fetch_item,tasks))
    path = Path(price_db)
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd = os.open(path,os.O_CREAT | os.O_RDWR,0o600)
    os.close(fd)
    with closing(sqlite3.connect(path, timeout=30)) as db, db:
        db.executescript("BEGIN IMMEDIATE;\n" + (MODULE/"daily_price_data.sql").read_text())
        for item,basis,start,end,rows in batches:
            # Replace the complete requested interval with the latest provider response.
            # A truncated/withdrawn response must be reviewed before displacing existing data.
            existing = {r[0] for r in db.execute("""SELECT session FROM daily_price_data
                WHERE instrument_id=? AND provider=? AND price_basis=? AND session BETWEEN ? AND ?""",
                (item["instrument_id"],item["provider"],basis,start.isoformat(),end.isoformat()))}
            if existing - {r[2] for r in rows}:
                raise ValueError(f"Provider dropped existing {basis} sessions for {item['symbol']}")
            db.executemany("""INSERT INTO daily_price_data VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(instrument_id,session,provider,price_basis) DO UPDATE SET
                    open=excluded.open,high=excluded.high,low=excluded.low,close=excluded.close,
                    volume=excluded.volume,vwap=excluded.vwap,units=excluded.units,
                    currency=excluded.currency,endpoint=excluded.endpoint,retrieved_at=excluded.retrieved_at
                WHERE excluded.retrieved_at >= daily_price_data.retrieved_at""", rows)
    publish_coverage(catalog,path)
    return [(s["symbol"],basis,len(rows),min(r[2] for r in rows),max(r[2] for r in rows))
            for s,basis,_,_,rows in batches]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog",type=Path,default=DATABASE)
    parser.add_argument("--price-db",type=Path,default=PRICE_DATABASE)
    parser.add_argument("--through-us",type=date.fromisoformat,required=True)
    parser.add_argument("--through-japan",type=date.fromisoformat,required=True)
    parser.add_argument("--listed-start",type=date.fromisoformat,default=PAPER_START)
    parser.add_argument("symbols",nargs="*")
    args = parser.parse_args()
    for result in refresh(args.catalog,args.price_db,args.through_us,args.through_japan,
                          args.symbols,listed_start=args.listed_start):
        print(*result)


if __name__ == "__main__":
    main()
