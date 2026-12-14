"""Shared PostgreSQL booking for executed, USD-denominated listed instruments."""
from decimal import Decimal
from pathlib import Path

from .booking import _begin_booking
from ..storage.migrations import apply_sql


def ensure_listed_schema(db):
    apply_sql(db, Path(__file__).with_name("booking.sql"))
    apply_sql(db, Path(__file__).with_suffix(".sql"))


def register_listed_instrument(db, instrument_id, symbol, name, subtype):
    db.execute("""INSERT INTO paper_book.listed_instrument VALUES (%s,%s,%s,%s)
                  ON CONFLICT (instrument_id) DO NOTHING""", (instrument_id,symbol,name,subtype))
    saved = db.execute("SELECT symbol,subtype FROM paper_book.listed_instrument WHERE instrument_id=%s",
                       (instrument_id,)).fetchone()
    if saved != (symbol, subtype):
        raise ValueError(f"Security master mismatch for {symbol}")


def book_listed_fill(db, portfolio_id, account_id, sleeve_id, instrument_id, symbol, event_date,
                     quantity, price, fee, external_id, source, *, price_source="FMP_AS_TRADED_OPEN"):
    """Capture actual fill economics. The order simulator checks funding and sellable lots."""
    price, fee = Decimal(str(price)), Decimal(str(fee))
    if type(quantity) is not int or not quantity or not sleeve_id or not price_source:
        raise ValueError("Listed fills require a sleeve, signed whole shares and a price source")
    if not price.is_finite() or price <= 0 or not fee.is_finite() or fee < 0:
        raise ValueError("Invalid listed fill economics")
    request = dict(instrument_id=instrument_id,symbol=symbol,quantity=quantity,
                   price=format(price.normalize(),"f"),fee=format(fee.normalize(),"f"),price_source=price_source)
    with db.transaction():
        bid, new = _begin_booking(db, portfolio_id, account_id, sleeve_id, event_date, source,
                                  external_id,request)
        if new:
            db.execute("INSERT INTO paper_book.listed_fill VALUES (%s,%s,%s,%s,%s,%s,%s)",
                       (bid,instrument_id,symbol,quantity,price,fee,price_source))
            db.execute("""INSERT INTO paper_book.cash_entry (booking_id,kind,amount)
                          VALUES (%s,'PRINCIPAL',%s),(%s,'FEE',%s)""", (bid,-quantity*price,bid,-fee))
        return bid
