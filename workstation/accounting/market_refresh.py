"""Refresh the public two-sided Kalshi quotes for all open paper binary markets."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, DecimalException
from urllib.error import HTTPError
from urllib.parse import quote

import psycopg

from ..market_data.kalshi import NEW_YORK, read_json

MAX_QUOTE_AGE = timedelta(minutes=15)
CLOSED_STATUSES = {"closed", "determined", "disputed", "amended", "finalized"}


def utc_now():
    return datetime.now(timezone.utc)


def timestamp(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("Provider timestamp lacks a time zone")
    return result.astimezone(timezone.utc)


def finite_decimal(value):
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("A finite numeric observation is required")
    return number


def _market(ticker):
    path = f"/markets/{quote(ticker, safe='')}"
    try:
        return read_json(path)["market"]
    except HTTPError as exc:
        if exc.code != 404:
            raise
        exc.close()
    return read_json("/historical" + path)["market"]


def _final_result(market, received):
    result = market.get("result")
    settled = timestamp(market["settlement_ts"])
    closed = timestamp(market["close_time"])
    if result not in {"yes", "no", "scalar"} or not closed <= settled <= received:
        raise ValueError("Invalid final result or settlement timestamp")
    payout = market.get("settlement_value_dollars")
    if payout is not None or result == "scalar":
        payout = finite_decimal(payout)
        if not 0 <= payout <= 1 or (result == "yes" and payout != 1) or (result == "no" and payout != 0):
            raise ValueError("Final result disagrees with the venue payout")
    return {"result": result, "settled_at": settled.isoformat(),
            "yes_payout": str(payout) if payout is not None else None}


def _quote(market, received):
    opened = timestamp(market["open_time"])
    closed = timestamp(market["close_time"])
    # The REST snapshot can be cached. Preserve the provider's market timestamp
    # and require both quoted sides to have size; never substitute receipt time.
    observed = timestamp(market["updated_time"])
    if not opened <= observed <= received < closed:
        raise ValueError("Quote timestamp is outside the open trading window or in the future")
    if received - observed > MAX_QUOTE_AGE:
        raise ValueError("Provider's two-sided quote snapshot is stale")
    bid = finite_decimal(market["yes_bid_dollars"])
    ask = finite_decimal(market["yes_ask_dollars"])
    if not 0 <= bid <= ask <= 1:
        raise ValueError("Missing, invalid or crossed YES bid/ask")
    if min(finite_decimal(market["yes_bid_size_fp"]), finite_decimal(market["yes_ask_size_fp"])) <= 0:
        raise ValueError("Both YES quote sides require positive quoted size")
    return observed, bid, ask


def _capture_orderbook(market, ticker):
    status = read_json("/exchange/status")
    index = market.get("exchange_index", 0)
    if index != 0:
        status = next((item for item in status.get("exchange_index_statuses", [])
                       if item.get("exchange_index") == index), {})
    if status.get("exchange_active") is not True or status.get("trading_active") is not True:
        raise ValueError("Kalshi exchange trading availability is unverified")

    response = read_json(f"/markets/{quote(ticker, safe='')}/orderbook", {"depth": 1})
    received = utc_now()
    book = response["orderbook_fp"]
    # Kalshi supplies no ticker or book timestamp in the ordinary response.
    # The active market identity was verified before requesting this ticker's book.
    for payload in (response, book):
        for field in ("ticker", "market_ticker"):
            if field in payload and payload[field] != ticker:
                raise ValueError("Provider returned a different order book")
    if not timestamp(market["open_time"]) <= received < timestamp(market["close_time"]):
        raise ValueError("Order book receipt is outside the open trading window")

    prices = []
    for side in ("yes_dollars", "no_dollars"):
        levels = book[side]
        if len(levels) != 1:
            raise ValueError("Both sides require a best price with positive depth")
        raw_price, raw_size = levels[0]
        price, size = finite_decimal(raw_price), finite_decimal(raw_size)
        if not 0 < price < 1 or size <= 0:
            raise ValueError("Invalid best price or depth in the order book")
        prices.append(price)
    bid, no_bid = prices
    ask = 1 - no_bid
    if bid > ask:
        raise ValueError("Crossed order book")
    return received, bid, ask


def _save_quote(db, instrument_id, observation):
    observed, bid, ask = observation
    with db.transaction():
        inserted = db.execute("""INSERT INTO paper_market.binary_quote(instrument_id,observed_at,yes_bid,yes_ask)
            VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""", (instrument_id, observed, bid, ask)).rowcount
        if not inserted:
            existing = db.execute("""SELECT yes_bid,yes_ask FROM paper_market.binary_quote
                WHERE instrument_id=%s AND observed_at=%s""", (instrument_id, observed)).fetchone()
            if existing != (bid, ask):
                raise ValueError("Conflicting binary quote at the same observation timestamp")
    return inserted


def refresh(db):
    """Store current quotes on the caller's connection and report exceptions without booking cash."""
    started = utc_now()
    with db.transaction():
        instruments = db.execute("""SELECT instrument_id,ticker,count(DISTINCT portfolio_id)
            FROM paper_book.positions GROUP BY instrument_id,ticker ORDER BY instrument_id,ticker""").fetchall()
    coverage = dict(open_instruments=len(instruments), marked_instruments=0, inserted_quotes=0)
    exceptions = []
    observations = []
    for instrument_id, ticker, portfolios in instruments:
        context = dict(ticker=ticker, instrument_id=instrument_id, portfolios=portfolios)
        try:
            market = _market(ticker)
            received = utc_now()
            if market["ticker"] != ticker or market["market_type"] != "binary":
                raise ValueError("Provider returned a different instrument")
            if finite_decimal(market["notional_value_dollars"]) != 1 or market.get("is_provisional"):
                raise ValueError("Provider did not confirm a standard $1 binary")
            status = market["status"]
            if status == "finalized":
                try:
                    final = _final_result(market, received)
                except (KeyError, TypeError, ValueError, DecimalException) as exc:
                    exceptions.append(dict(context, code="unverified_final_result", reason=str(exc)))
                else:
                    exceptions.append(dict(context, code="final_result", **final))
            elif status in CLOSED_STATUSES or timestamp(market["close_time"]) <= received:
                exceptions.append(dict(context, code="market_closed", status=status))
            elif status != "active":
                exceptions.append(dict(context, code="market_unavailable", status=status))
            else:
                try:
                    observation = _quote(market, received)
                    timestamp_basis = "provider_market_update"
                except (KeyError, TypeError, ValueError, DecimalException):
                    observation = _capture_orderbook(market, ticker)
                    received = observation[0]
                    timestamp_basis = "orderbook_receipt"
                coverage["inserted_quotes"] += _save_quote(db, instrument_id, observation)
                coverage["marked_instruments"] += 1
                observations.append(dict(context, timestamp_basis=timestamp_basis,
                                         observed_at=observation[0].isoformat(), received_at=received.isoformat()))
        except HTTPError as exc:
            exc.close()
            code = "market_missing" if exc.code == 404 else "market_unavailable"
            exceptions.append(dict(context, code=code, reason=f"Kalshi HTTP {exc.code}"))
        except psycopg.Error as exc:
            exceptions.append(dict(context, code="quote_write_failed", reason=str(exc)))
        except (OSError, KeyError, TypeError, ValueError, DecimalException) as exc:
            exceptions.append(dict(context, code="quote_unavailable", reason=str(exc)))
    return {"as_of": started.isoformat(), "session_date": started.astimezone(NEW_YORK).date().isoformat(),
            "coverage": coverage, "observations": observations, "exceptions": exceptions}
