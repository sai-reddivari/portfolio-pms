"""Refresh venue settlement marks and append finalized funding to paper margin accounts."""
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal as D, DecimalException, ROUND_HALF_UP
from typing import NamedTuple
from urllib.parse import quote

import psycopg

from .booking import _begin_booking
from .market_refresh import finite_decimal, timestamp, utc_now
from ..market_data.kalshi import NEW_YORK, read_json
from ..storage.postgres import PRIVATE

SIX = D(".000001")
SOURCE = "KALSHI_PAPER_FUNDING"
SETTLEMENT_MARK = "Kalshi settlement mark"
# Kalshi reports funding at these Eastern times, including zero-rate events.
# https://help.kalshi.com/en/articles/19008083-funding
FUNDING_HOURS = {"Crypto": (0, 8, 16), "Indices": (16,), "Equities": (16,)}
MAX_MARK_AGE = timedelta(days=1)


class Fill(NamedTuple):
    booking_id: int
    ticker: str
    instrument_id: int
    quantity: D
    opened_at: datetime
    funding_due_at: datetime
    portfolio_id: int
    account_id: int
    sleeve_id: int


class Funding(NamedTuple):
    instant: datetime
    fill: Fill
    rate: D
    price: D
    amount: D


def funding_amount(qty, price, rate):
    # Preserve the existing paper ledger convention for posted and new amounts.
    return (-qty * price * rate).quantize(SIX, rounding=ROUND_HALF_UP)


def _expected_funding(fill, cutoff, asset_class):
    hours = FUNDING_HOURS.get(asset_class)
    if hours is None:
        raise ValueError("Funding schedule is unverified for this asset class")
    day = fill.opened_at.astimezone(NEW_YORK).date()
    through = max(cutoff, fill.funding_due_at).astimezone(NEW_YORK).date()
    days = (through - day).days + 1
    scheduled = [datetime.combine(day + timedelta(days=n), time(hour), NEW_YORK).astimezone(timezone.utc)
                 for n in range(days) for hour in hours]
    after_open = [instant for instant in scheduled if fill.opened_at < instant]
    if not after_open or after_open[0] != fill.funding_due_at:
        raise ValueError("Opening funding due time disagrees with the published funding schedule")
    return {instant for instant in after_open if instant <= cutoff}


def _funding_series(ticker, opened_at, cutoff):
    result = read_json("/margin/funding_rates/historical",
                       dict(ticker=ticker, start_ts=int(opened_at.timestamp()), end_ts=int(cutoff.timestamp())))
    series = {}
    for row in result["funding_rates"]:
        if row["market_ticker"] != ticker:
            raise ValueError("Provider returned a different funding series")
        instant = timestamp(row["funding_time"])
        if instant <= opened_at:
            continue
        if instant > cutoff or instant in series:
            raise ValueError("Duplicate or out-of-cutoff funding observation")
        rate, price = finite_decimal(row["funding_rate"]), finite_decimal(row["mark_price"])
        if price <= 0:
            raise ValueError("Finalized funding requires a positive venue mark")
        series[instant] = rate, price
    return series


def _stage_funding(fill, cutoff, asset_class, series):
    expected = _expected_funding(fill, cutoff, asset_class)
    observed = {instant for instant in series if instant > fill.opened_at}
    if missing := expected - observed:
        raise ValueError(f"Missing {len(missing)} finalized funding observation(s), first at {min(missing).isoformat()}")
    if unexpected := observed - expected:
        raise ValueError(f"Unexpected funding observation at {min(unexpected).isoformat()}")
    return [Funding(instant, fill, *series[instant], funding_amount(fill.quantity, *series[instant]))
            for instant in expected]


def _settlement_mark(market, received):
    mark = market["settlement_mark_price"]
    millis = mark["ts_ms"]
    if type(millis) is not int or millis <= 0:
        raise ValueError("Missing or invalid venue settlement mark timestamp")
    observed = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=millis)
    price = finite_decimal(mark["price"])
    if observed > received or price <= 0:
        raise ValueError("Invalid venue settlement mark timestamp or price")
    if received - observed > MAX_MARK_AGE:
        raise ValueError("Venue settlement mark is stale")
    return observed, price


def _save_mark(db, iid, observed, price):
    with db.transaction():
        inserted = db.execute("""INSERT INTO paper_market.perp_mark(instrument_id,observed_at,mark,mark_basis)
            VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""", (iid, observed, price, SETTLEMENT_MARK)).rowcount
        if not inserted:
            existing = db.execute("""SELECT mark,mark_basis FROM paper_market.perp_mark
                WHERE instrument_id=%s AND observed_at=%s""", (iid, observed)).fetchone()
            if existing != (price, SETTLEMENT_MARK):
                raise ValueError("Conflicting perpetual mark at the same provider timestamp")
    return inserted


def _book_funding(db, fills, events, cutoff):
    account_id = fills[0].account_id
    with db.transaction():
        db.execute("SELECT account_id FROM paper_book.account WHERE account_id=%s FOR UPDATE", (account_id,))
        current_fills = db.execute("""SELECT f.booking_id FROM paper_book.perp_fill f JOIN paper_book.booking b USING (booking_id)
            WHERE b.account_id=%s AND f.opened_at<%s""", (account_id, cutoff)).fetchall()
        if {bid for bid, in current_fills} != {fill.booking_id for fill in fills}:
            raise ValueError("Account fills changed while the funding evidence was being collected")
        existing = {(bid, instant): (rate, price, amount) for bid, instant, rate, price, amount in db.execute("""
            SELECT p.opening_booking_id,p.funding_time,p.rate,p.mark_price,p.amount FROM paper_book.perp_funding p
                JOIN paper_book.booking b ON b.booking_id=p.opening_booking_id
            WHERE b.account_id=%s AND p.funding_time<=%s""", (account_id, cutoff)).fetchall()}
        inserted = 0
        for instant, fill, rate, price, amount in sorted(events, key=lambda item: (item.instant, item.fill.booking_id)):
            key = fill.booking_id, instant
            if key in existing:
                if existing[key] != (rate, price, amount):
                    raise ValueError(f"Conflicting finalized funding for opening booking {fill.booking_id} at {instant.isoformat()}")
                continue
            ref = f"{fill.booking_id}/{instant.isoformat()}"
            event_date = instant.astimezone(NEW_YORK).date()
            request = dict(ticker=fill.ticker, opening_booking_id=fill.booking_id, rate=str(rate), price=str(price),
                           quantity=str(fill.quantity), amount=str(amount))
            booking_id, new = _begin_booking(db, fill.portfolio_id, account_id, fill.sleeve_id, event_date, SOURCE, ref, request)
            if not new:
                raise ValueError(f"Ledger booking {booking_id} is missing its funding details")
            db.execute("""INSERT INTO paper_book.perp_funding
                 (booking_id,opening_booking_id,funding_time,rate,mark_price,amount) VALUES (%s,%s,%s,%s,%s,%s)""",
                       (booking_id, fill.booking_id, instant, rate, price, amount))
            db.execute("INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES (%s,'PERP_FUNDING',%s)",
                       (booking_id, amount))
            inserted += 1
    return inserted


def refresh(db):
    """Stage public evidence, then write independent marks and chronological account funding."""
    cutoff = utc_now()
    with db.transaction():
        fills = [Fill(*row) for row in db.execute("""SELECT f.booking_id,f.ticker,f.instrument_id,f.signed_quantity,
            f.opened_at,f.funding_due_at,b.portfolio_id,b.account_id,b.sleeve_id
            FROM paper_book.perp_fill f JOIN paper_book.booking b USING(booking_id)
            WHERE f.opened_at<%s ORDER BY f.opened_at,f.booking_id""", (cutoff,)).fetchall()]
    by_ticker = defaultdict(list)
    by_account = defaultdict(list)
    for fill in fills:
        by_ticker[fill.ticker].append(fill)
        by_account[fill.account_id].append(fill)

    exceptions = []
    marks = []
    events = defaultdict(list)
    blocked_accounts = set()
    eligible_accounts = {fill.account_id for fill in fills if fill.funding_due_at <= cutoff}
    for ticker, positions in by_ticker.items():
        market = None
        try:
            response = read_json(f"/margin/markets/{quote(ticker, safe='')}")["market"]
            received = utc_now()
            if response["ticker"] != ticker:
                raise ValueError("Provider returned a different perpetual market")
            market = response
            observed, price = _settlement_mark(market, received)
            instrument_ids = {fill.instrument_id for fill in positions if fill.opened_at < observed}
            if not instrument_ids:
                raise ValueError("Venue settlement mark predates the paper positions")
            marks.extend((ticker, iid, observed, price) for iid in sorted(instrument_ids))
        except (OSError, KeyError, OverflowError, TypeError, ValueError, DecimalException) as exc:
            exceptions.append(dict(ticker=ticker, code="perp_mark_unavailable", reason=str(exc)))

        due = [fill for fill in positions if fill.funding_due_at <= cutoff]
        if not due:
            continue
        try:
            if not market:
                raise ValueError("Funding schedule requires verified perpetual market identity")
            asset_class = market["asset_class"]
            series = _funding_series(ticker, due[0].opened_at, cutoff)
        except (OSError, KeyError, TypeError, ValueError, DecimalException) as exc:
            blocked_accounts.update(fill.account_id for fill in due)
            exceptions.append(dict(ticker=ticker, code="funding_unavailable", reason=str(exc),
                                   account_ids=sorted({fill.account_id for fill in due})))
            continue
        for fill in due:
            try:
                events[fill.account_id].extend(_stage_funding(fill, cutoff, asset_class, series))
            except (ValueError, DecimalException) as exc:
                blocked_accounts.add(fill.account_id)
                exceptions.append(dict(ticker=ticker, account_id=fill.account_id, opening_booking_id=fill.booking_id,
                                       code="funding_gap_or_conflict", reason=str(exc)))

    coverage = dict(open_instruments=len({fill.instrument_id for fill in fills}), marked_instruments=0, inserted_marks=0,
                    funding_accounts=len(eligible_accounts), completed_funding_accounts=0, inserted_funding_bookings=0)
    for ticker, iid, observed, price in marks:
        try:
            coverage["inserted_marks"] += _save_mark(db, iid, observed, price)
            coverage["marked_instruments"] += 1
        except (psycopg.Error, ValueError) as exc:
            exceptions.append(dict(ticker=ticker, instrument_id=iid, code="perp_mark_write_failed", reason=str(exc)))
    for account_id in sorted(eligible_accounts - blocked_accounts):
        try:
            coverage["inserted_funding_bookings"] += _book_funding(db, by_account[account_id], events[account_id], cutoff)
            coverage["completed_funding_accounts"] += 1
        except (psycopg.Error, ValueError) as exc:
            exceptions.append(dict(account_id=account_id, code="funding_write_failed", reason=str(exc)))

    return {"as_of": cutoff.isoformat(), "session_date": cutoff.astimezone(NEW_YORK).date().isoformat(),
            "coverage": coverage, "exceptions": exceptions}


if __name__ == "__main__":
    import json

    with psycopg.connect(host=str(PRIVATE), dbname="postgres", user="saix_owner", autocommit=True) as db:
        print(json.dumps(refresh(db), indent=2))
