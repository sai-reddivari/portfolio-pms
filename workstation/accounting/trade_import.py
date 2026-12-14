"""Import institutional listed paper fills at the as-traded opening price.

CSV columns: external_id,trade_date,sleeve,symbol,quantity. Quantity is signed whole
shares. Within a session, tickets execute in file order. A stable external ID
makes the same ticket safe to submit again.
"""
import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from itertools import groupby
import json
from pathlib import Path
import re

import psycopg

from .institutional import ACCOUNT, NAME, OPENING, fee_for, marks, publish_eod, read_targets
from .listed import book_listed_fill
from ..market_data.price_history import trading_days
from ..storage.postgres import prepare

SOURCE = "INSTITUTIONAL_CSV"
COLUMNS = ("external_id", "trade_date", "sleeve", "symbol", "quantity")


@dataclass(frozen=True)
class Ticket:
    external_id: str
    trade_date: date
    sleeve: str
    symbol: str
    quantity: int


@dataclass(frozen=True)
class Receipt:
    external_id: str
    booking_id: int
    status: str
    price: Decimal
    fee: Decimal


def read_tickets(stream):
    reader = csv.DictReader(stream)
    if not reader.fieldnames or sorted(reader.fieldnames) != sorted(COLUMNS):
        raise ValueError("Expected CSV columns " + ", ".join(COLUMNS))
    tickets = []
    for row in reader:
        try:
            if None in row or any(not (row[c] or "").strip() for c in COLUMNS):
                raise ValueError("Missing or extra fields")
            external, day, sleeve, symbol, signed = (row[c].strip() for c in COLUMNS)
            if not re.fullmatch(r"[+-]?[0-9]+", signed) or not int(signed):
                raise ValueError("Quantity must be signed nonzero whole shares")
            tickets.append(Ticket(external, date.fromisoformat(day), sleeve, symbol.upper(), int(signed)))
        except ValueError as exc:
            raise ValueError(f"CSV row {reader.line_num}: {exc}") from exc
    if not tickets:
        raise ValueError("CSV has no trades")
    return tickets


def _book(db, tickets, through):
    account = db.execute("""SELECT a.portfolio_id, a.account_id FROM paper_book.account a
        JOIN paper_book.portfolio p USING(portfolio_id)
        WHERE p.name=%s AND a.name=%s FOR UPDATE OF a""", (NAME, ACCOUNT)).fetchone()
    if not account:
        raise ValueError("Book the institutional opening basket first")
    pid, aid = account
    # This importer is the funded core stock book. Empty hedge sleeves have their own
    # trade sources and must not become required equity valuation cutoffs.
    sleeves = dict(db.execute("""SELECT s.name,s.sleeve_id FROM paper_book.sleeve s
        JOIN paper_book.sleeve_allocation a USING(sleeve_id) WHERE s.portfolio_id=%s""",(pid,)))
    targets, _ = read_targets()
    allowed = {(r["sleeve"], r["symbol"]) for r in targets}
    symbols = {sym for _, sym in allowed}
    instruments = dict(db.execute("""SELECT symbol,instrument_id FROM paper_book.listed_instrument
                                     WHERE symbol=ANY(%s)""", (list(symbols),)))
    sleeve_ids = list(sleeves.values())
    cutoffs = dict(db.execute("""SELECT sleeve_id,max(session) FROM paper_book.institutional_eod
                                 WHERE sleeve_id=ANY(%s) GROUP BY sleeve_id""", (sleeve_ids,)))
    if cutoffs.keys() != set(sleeve_ids) or len(set(cutoffs.values())) != 1:
        raise ValueError("Publish institutional EOD for every sleeve before importing")
    published = next(iter(cutoffs.values()))
    through = through or published
    if through > published or through < OPENING:
        raise ValueError(f"Cutoff must be within the published history through {published}")
    sessions = trading_days(OPENING.isoformat(), through.isoformat())
    last_event, = db.execute("SELECT max(event_date) FROM paper_book.booking WHERE account_id=%s", (aid,)).fetchone()
    receipts = []
    changed = False
    for day, daily in groupby(sorted(tickets, key=lambda t: t.trade_date), key=lambda t: t.trade_date):
        if day.isoformat() not in sessions:
            raise ValueError(f"{day} is outside verified trading sessions through {through}")
        inventory = None
        for ticket in daily:
            if (ticket.sleeve, ticket.symbol) not in allowed or ticket.symbol not in instruments:
                raise ValueError(f"Unknown or ineligible sleeve/instrument {ticket.sleeve}/{ticket.symbol}")
            sid = sleeves[ticket.sleeve]
            iid = instruments[ticket.symbol]
            existing = db.execute("""SELECT booking_id,b.sleeve_id,b.event_date,f.instrument_id,f.quantity,f.price,f.fee
                FROM paper_book.booking b JOIN paper_book.listed_fill f USING(booking_id)
                WHERE account_id=%s AND source=%s AND external_id=%s""", (aid,SOURCE,ticket.external_id)).fetchone()
            if existing:
                if existing[1:5] != (sid, day, iid, ticket.quantity):
                    raise ValueError(f"Conflicting trade ID {ticket.external_id}")
                receipts.append(Receipt(ticket.external_id, existing[0], "already_booked", *existing[5:]))
                continue
            if day < last_event:
                raise ValueError(f"Backdated fill {day} precedes the latest account event on {last_event}")
            if inventory is None:
                # Apply splits and cash payments before today's opening fills. Replaying
                # also brings any earlier fills in this batch into today's balances.
                publish_eod(db, pid, aid, sleeves, day)
                inventory = {(s,i): q for s,i,q in db.execute("""SELECT sleeve_id,instrument_id,quantity
                    FROM paper_book.institutional_holding_eod WHERE session=%s AND sleeve_id=ANY(%s)""",
                    (day,sleeve_ids))}
                cash = dict(db.execute("""SELECT sleeve_id,cash FROM paper_book.institutional_eod
                    WHERE session=%s AND sleeve_id=ANY(%s)""", (day,sleeve_ids)))
                account_cash, = db.execute("""SELECT coalesce(sum(c.amount),0) FROM paper_book.cash_entry c
                    JOIN paper_book.booking b USING(booking_id) WHERE account_id=%s AND event_date<=%s""",
                    (aid,day)).fetchone()
                opens = marks(symbols, day, day, db).get(day, {})
            quote = opens.get(ticket.symbol)
            if not quote or quote[0] is None or not quote[0].is_finite() or quote[0] <= 0:
                raise ValueError(f"Missing as-traded open for {ticket.symbol} on {day}")
            price = quote[0]
            qty = ticket.quantity
            fee = fee_for(qty,price)
            debit = qty*price+fee
            key = (sid,iid)
            new_quantity = inventory.get(key,0) + qty
            if new_quantity < 0:
                raise ValueError(f"Sale exceeds {ticket.sleeve} inventory for {ticket.symbol}")
            if cash[sid] < debit or account_cash < debit:
                raise ValueError(f"Insufficient funded cash for {ticket.external_id} in {ticket.sleeve}")
            bid = book_listed_fill(db,pid,aid,sid,iid,ticket.symbol,day,qty,price,fee,ticket.external_id,SOURCE)
            inventory[key] = new_quantity
            cash[sid] -= debit
            account_cash -= debit
            last_event = day
            changed = True
            receipts.append(Receipt(ticket.external_id,bid,"booked",price,fee))
    if changed:
        # Even when a caller restricts trade dates, all later published marks must
        # reflect the updated book. The publisher checks corporate actions and cash.
        publish_eod(db,pid,aid,sleeves,published)
    return receipts


def import_csv(db, stream, through=None):
    tickets = read_tickets(stream)
    with db.transaction():
        return _book(db,tickets,through)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file",type=Path)
    parser.add_argument("--through",type=date.fromisoformat,help="Last permitted trade date (defaults to published cutoff)")
    args = parser.parse_args()
    with args.file.open(newline="",encoding="utf-8-sig") as stream:
        with psycopg.connect(**prepare(),user="saix_owner",autocommit=True) as db:
            receipts = import_csv(db,stream,args.through)
    print(json.dumps([asdict(r) for r in receipts],indent=2,default=str))


if __name__ == "__main__":
    main()
