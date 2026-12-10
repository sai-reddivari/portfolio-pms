"""Load a dated benchmark's FMP unadjusted daily closes into the workshop database."""
import json
import math
import os
import sqlite3
import ssl
import time
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

DATABASE = Path(__file__).resolve().parents[1] / "etf_workshop.sqlite"
# NYSE 2026 full-day closures. Early closes are trading sessions.
HOLIDAYS_2026 = frozenset("01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25".split())


def trading_days(start, end):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if first > last or first.year != 2026 or last.year != 2026:
        raise ValueError("Supply an inclusive date range within the supported 2026 calendar.")
    return {day.isoformat() for offset in range((last - first).days + 1)
            if (day := first + timedelta(days=offset)).weekday() < 5
            and day.strftime("%m-%d") not in HOLIDAYS_2026}


def fmp_history(symbol, start, end):
    key = os.environ.get("FMP_API_KEY") or (
        Path.home() / ".config/portfolio-pms/fmp_api_key").read_text().strip()
    query = urlencode({"symbol": symbol, "from": start, "to": end, "apikey": key})
    url = "https://financialmodelingprep.com/stable/historical-price-eod/non-split-adjusted?" + query
    context = ssl.create_default_context(cafile="/etc/ssl/cert.pem" if Path("/etc/ssl/cert.pem").exists() else None)
    for attempt in range(3):
        try:
            with urlopen(url, timeout=20, context=context) as response:
                rows = json.load(response)
            if not isinstance(rows, list):
                raise ValueError(f"{symbol}: FMP did not return a list of daily prices.")
            return rows
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise RuntimeError(f"{symbol}: FMP returned HTTP {exc.code}.") from None
        except (URLError, TimeoutError):
            if attempt == 2:
                raise RuntimeError(f"{symbol}: could not reach FMP over verified HTTPS.") from None
        time.sleep(2 ** attempt)


def load_benchmark_closes(start, end, benchmark_id="Benchmark 1", reference_date="2026-09-30",
                          database=DATABASE, *, fetch=fmp_history):
    """One range request per member. Validate the entire basket before committing."""
    days = trading_days(start, end)
    if not days:
        raise ValueError("The range contains no exchange sessions.")
    rows = []
    uri = Path(database).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        members = db.execute("""
            SELECT instrument_id, fmp_symbol, s.currency, m.reference_close FROM benchmark_members m
            JOIN securities s USING (instrument_id) WHERE benchmark_id=? AND reference_date=?
            ORDER BY fmp_symbol""", (benchmark_id, reference_date)).fetchall()
        if not members:
            raise ValueError("No members for this benchmark and reference date.")
        for instrument, symbol, currency, reference_close in members:
            seen = set()
            for record in fetch(symbol, start, end):
                day = record["date"]
                if record["symbol"] != symbol or day not in days or day in seen:
                    raise ValueError(f"{symbol}: unexpected symbol, session, or duplicate for {day}.")
                # This particular unadjusted endpoint calls its as-traded close adjClose.
                price = float(record["adjClose"])
                if not math.isfinite(price) or price <= 0:
                    raise ValueError(f"{symbol}: invalid close for {day}.")
                if day == reference_date and price != reference_close:
                    raise ValueError(f"{symbol}: close differs from saved benchmark on {day}.")
                seen.add(day)
                rows.append((instrument, day, price, "FMP", currency))
            if seen != days:
                raise ValueError(f"{symbol}: missing FMP sessions {sorted(days - seen)}.")
        # Keep the prior data intact on a provider revision or any incomplete response.
        with db:
            db.execute("BEGIN IMMEDIATE")
            before = db.total_changes
            for instrument, day, price, source, currency in rows:
                prior = db.execute("""SELECT price,currency FROM closing_prices
                    WHERE instrument_id=? AND price_date=? AND price_source=?""",
                    (instrument, day, source)).fetchone()
                if prior is None:
                    db.execute("""INSERT INTO closing_prices
                        (instrument_id,price_date,price,price_source,currency) VALUES (?,?,?,?,?)""",
                        (instrument, day, price, source, currency))
                elif prior != (price, currency):
                    raise ValueError(f"Conflicting stored price or currency for instrument {instrument}, {day}.")
            inserted = db.total_changes - before
    return dict(securities=len(members), sessions=len(days), validated=len(rows), inserted=inserted)


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start")
    parser.add_argument("end")
    args = parser.parse_args()
    print(load_benchmark_closes(args.start, args.end))


if __name__ == "__main__":
    main()
