"""Book fully funded $1 binary paper fills and their USD cash effects in PostgreSQL."""
from datetime import date
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

from psycopg.types.json import Jsonb

from ..storage.migrations import apply_sql
from ..market_data.kalshi import request_history


RETAIL = "Prediction Markets Retail Trading"
PAPER_DATE = date(2026, 12, 9)
EVENT = "KXLUTNICKOUT-26SEP"
FEBRUARY = EVENT + "-27FEB01"
MARCH = EVENT + "-27MAR01"
CENT = Decimal("0.01")


def _ensure_retail_book(db):
    db.execute("INSERT INTO paper_book.portfolio(name) VALUES (%s) ON CONFLICT DO NOTHING", (RETAIL,))
    portfolio_id, = db.execute("SELECT portfolio_id FROM paper_book.portfolio WHERE name=%s", (RETAIL,)).fetchone()
    db.execute("""INSERT INTO paper_book.account(portfolio_id,name,currency) VALUES (%s,'Paper Cash','USD')
                  ON CONFLICT DO NOTHING""", (portfolio_id,))
    db.execute("""INSERT INTO paper_book.sleeve(portfolio_id,name) VALUES (%s,'Retail')
                  ON CONFLICT DO NOTHING""", (portfolio_id,))
    account_id, = db.execute("""SELECT account_id FROM paper_book.account
                                WHERE portfolio_id=%s AND name='Paper Cash'""", (portfolio_id,)).fetchone()
    sleeve_id, = db.execute("""SELECT sleeve_id FROM paper_book.sleeve
                               WHERE portfolio_id=%s AND name='Retail'""", (portfolio_id,)).fetchone()
    return portfolio_id, account_id, sleeve_id


def _begin_booking(db, portfolio_id, account_id, sleeve_id, event_date, source, external_id, request, *, account_currency="USD"):
    # Serialize all cash and inventory decisions for this account.
    if not db.execute("""SELECT 1 FROM paper_book.account WHERE portfolio_id=%s AND account_id=%s AND currency=%s
                         FOR UPDATE""", (portfolio_id, account_id, account_currency)).fetchone():
        raise ValueError("Portfolio account or booking currency does not match")
    saved = db.execute("""SELECT booking_id,sleeve_id,event_date,request FROM paper_book.booking
                          WHERE account_id=%s AND source=%s AND external_id=%s""",
                       (account_id, source, external_id)).fetchone()
    if saved:
        if saved[1:] != (sleeve_id, event_date, request):
            raise ValueError(f"Conflicting paper booking {source}/{external_id}")
        return saved[0], False
    if db.execute("""SELECT 1 FROM paper_book.booking WHERE account_id=%s AND event_date>%s LIMIT 1""",
                  (account_id, event_date)).fetchone():
        raise ValueError("Backdated input requires a chronological replay of the account")
    row = db.execute("""INSERT INTO paper_book.booking
        (portfolio_id,account_id,sleeve_id,event_date,source,external_id,request)
        VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING booking_id""",
        (portfolio_id, account_id, sleeve_id, event_date, source, external_id, Jsonb(request))).fetchone()
    return row[0], True


def fund_cash(db, portfolio_id, account_id, event_date, amount, external_id, source="PAPER_IMPORT"):
    amount = Decimal(str(amount))
    if not amount.is_finite() or amount <= 0:
        raise ValueError("Funding must be a positive finite USD amount")
    with db.transaction():
        booking_id, new = _begin_booking(db, portfolio_id, account_id, None, event_date, source,
                                         external_id, {"funding_usd": format(amount.normalize(), "f")})
        if new:
            db.execute("INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES (%s,'FUNDING',%s)",
                       (booking_id, amount))
        return booking_id


def book_binary_fill(db, portfolio_id, account_id, sleeve_id, instrument_id, ticker, event_date,
                     action, outcome, quantity, price, fee, external_id, price_source, source="PAPER_IMPORT"):
    """Book one fully funded fill. Opposite inventory closes FIFO before new exposure opens."""
    price, fee = Decimal(str(price)), Decimal(str(fee))
    if action not in ("BUY", "SELL") or outcome not in ("YES", "NO"):
        raise ValueError("A binary fill requires BUY/SELL and YES/NO")
    if type(quantity) is not int or quantity <= 0 or not price.is_finite() or not 0 <= price <= 1:
        raise ValueError("Expected positive whole contracts and a $0–$1 native outcome price")
    if not fee.is_finite() or fee < 0 or not price_source or not sleeve_id:
        raise ValueError("A sleeve, price source and nonnegative fee are required")
    held_side = outcome if action == "BUY" else ("NO" if outcome == "YES" else "YES")
    opening_price = price if action == "BUY" else 1 - price
    request = dict(instrument_id=instrument_id, ticker=ticker, action=action, outcome=outcome,
                   quantity=quantity, price=format(price.normalize(), "f"), fee=format(fee.normalize(), "f"),
                   price_source=price_source)
    with db.transaction():
        booking_id, new = _begin_booking(db, portfolio_id, account_id, sleeve_id, event_date, source,
                                         external_id, request)
        if not new:
            return booking_id
        if not db.execute("""SELECT 1 FROM paper_market.instrument
                             WHERE instrument_id=%s AND ticker=%s AND payout_usd=1""",
                          (instrument_id, ticker)).fetchone():
            raise ValueError("Expected a registered $1 binary market matching both instrument ID and ticker")
        opposite = db.execute("""SELECT booking_id,quantity,cost_basis,sleeve_id FROM paper_book.remaining_lots
            WHERE account_id=%s AND instrument_id=%s AND outcome<>%s ORDER BY booking_id""",
            (account_id, instrument_id, held_side)).fetchall()
        remaining = quantity
        matches = []
        for opening_id, available, basis, opening_sleeve in opposite:
            if not remaining:
                break
            if opening_sleeve != sleeve_id:
                raise ValueError("Opposite exposure in another sleeve needs an explicit allocation")
            matched = min(available, remaining)
            released = basis if matched == available else basis * matched / available
            matches.append((booking_id, opening_id, matched, released))
            remaining -= matched
        closed = quantity - remaining
        principal = closed * (1 - opening_price) - remaining * opening_price
        cash, = db.execute("""SELECT COALESCE(sum(c.amount),0) FROM paper_book.cash_entry c
                              JOIN paper_book.booking b USING (booking_id) WHERE b.account_id=%s""",
                           (account_id,)).fetchone()
        if cash + principal - fee < 0:
            raise ValueError("Insufficient USD cash for paper premium and fee")
        opening_basis = remaining * opening_price + fee * remaining / quantity
        db.execute("""INSERT INTO paper_book.binary_fill
            (booking_id,instrument_id,ticker,action,outcome,quantity,price,fee,opening_outcome,
             opening_quantity,opening_basis,price_source) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (booking_id, instrument_id, ticker, action, outcome, quantity, price, fee,
             held_side, remaining, opening_basis, price_source))
        with db.cursor() as cur:
            cur.executemany("""INSERT INTO paper_book.lot_close
                (closing_fill_id,opening_fill_id,quantity,released_basis) VALUES (%s,%s,%s,%s)""", matches)
            cur.executemany("""INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES (%s,%s,%s)""",
                            [(booking_id, "PRINCIPAL", principal), (booking_id, "FEE", -fee)])
        if source != 'KALSHI_PAPER_SETTLEMENT':
            request_history(db,instrument_id,event_date)
        return booking_id


def book_retail_demo(db, instruments):
    """Import the dated paper example atomically. Retrying the same example has no economic effect."""
    with db.transaction():
        # Concurrent first imports must serialize DDL before resolving generated IDs.
        db.execute("SELECT pg_advisory_xact_lock(38041,1)")
        apply_sql(db, Path(__file__).with_suffix(".sql"))
        portfolio_id, account_id, sleeve_id = _ensure_retail_book(db)
        fund_cash(db, portfolio_id, account_id, PAPER_DATE, "5000.00", "20261209:seed")
        for ticker, action, outcome, price in (
            (FEBRUARY, "BUY", "YES", Decimal(".36")), (MARCH, "SELL", "NO", Decimal(".50"))
        ):
            # Simulated marketable fills. Series multiplier 1, rounded up per ticket to whole cents.
            # The March NO bid is inferred from the pictured YES ask (1 - .50).
            fee = (Decimal(".07") * 100 * price * (1-price)).quantize(CENT, rounding=ROUND_CEILING)
            book_binary_fill(db, portfolio_id, account_id, sleeve_id, instruments[ticker], ticker,
                             PAPER_DATE, action, outcome, 100, price, fee, "20261209:"+ticker,
                             "USER_SCREENSHOT_SIMULATED")
