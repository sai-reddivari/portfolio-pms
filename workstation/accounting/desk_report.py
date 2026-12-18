"""Portfolio views for the dedicated listed paper desk."""

from collections import defaultdict, deque
from decimal import Decimal

from ..reports import cash, trades
from ..reports.positions_common import rows
from .desk import MANDATES, require


def lots(history):
    """Average each order/day allocation and relieve the resulting lots FIFO."""
    remaining = defaultdict(deque)
    realized = defaultdict(Decimal)
    for t in history:
        key = t["destination"], t["symbol"]
        book = remaining[key]
        if t["qty"] > 0:
            book.append(dict(trade=t["trade_id"], qty=t["qty"], basis=t["principal"]))
            continue
        left = -t["qty"]
        released = Decimal(0)
        while left:
            require(book, "Broken lot history.")
            lot = book[0]
            qty = min(left, lot["qty"])
            cost = lot["basis"] if qty == lot["qty"] else lot["basis"] * qty / lot["qty"]
            released += cost
            lot["qty"] -= qty
            lot["basis"] -= cost
            left -= qty
            if not lot["qty"]:
                book.popleft()
        realized[key] += -t["principal"] - released
    return remaining, realized


def report(db):
    prices = rows(
        db,
        """SELECT p.session,p.mark,p.source,i.symbol FROM desk.price p
          JOIN paper_book.listed_instrument i USING(instrument_id) ORDER BY p.session,i.symbol""",
    )
    marks = {(p["session"], p["symbol"]): p["mark"] for p in prices}
    end = max(p["session"] for p in prices)
    history = rows(db, "SELECT * FROM desk.trade_history ORDER BY session,first_booking")
    routes = rows(db, "SELECT * FROM desk.routing ORDER BY id")
    dests = {r["id"]: r for r in routes}
    funds = rows(
        db,
        """SELECT f.*,p.name FROM desk.fund f JOIN paper_book.portfolio p USING(portfolio_id)
                     ORDER BY 1""",
    )
    tickets = rows(db, "SELECT * FROM desk.ticket ORDER BY id DESC")
    allocations = rows(db, "SELECT * FROM desk.working ORDER BY ticket,destination")
    events = rows(db, "SELECT * FROM desk.event ORDER BY id")
    pending = {e["ticket"] for e in events if e["kind"] == "cancel"}
    canceled = {e["ticket"] for e in events if e["kind"] == "ack"}
    working = defaultdict(int)
    for t in tickets:
        oid = t["id"]
        t["legs"] = [r for r in allocations if r["ticket"] == oid]
        for leg in t["legs"]:
            if leg["leaves"]:
                working[leg["destination"], t["symbol"]] += leg["leaves"] * t["side"]
        t["filled"] = sum(r["filled"] for r in t["legs"])
        t["leaves"] = sum(r["leaves"] for r in t["legs"])
        t["status"] = (
            "Canceled"
            if oid in canceled
            else "Filled"
            if not t["leaves"]
            else "Cancel pending"
            if oid in pending
            else "Partial"
            if t["filled"]
            else "Working"
        )
    books, realized = lots(history)
    positions = []
    for dest, symbol in sorted(set(books) | set(working)):
        key = dest, symbol
        held = sum(l["qty"] for l in books[key])
        basis = sum(l["basis"] for l in books[key])
        mark = marks.get((end, symbol))
        positions.append(
            dict(
                destination=dest,
                symbol=symbol,
                held=held,
                basis=basis,
                mark=mark,
                realized=realized[key],
                lots=list(books[key]),
                working=working[key],
                projected=held + working[key],
                value=held * mark if mark else None,
                unrealized=held * mark - basis if mark else None,
            )
        )
    ledger = cash.report(db, dict(end_date=end.isoformat()))
    executions = trades.report(db, dict(start_date="2026-12-01", end_date=end.isoformat()))[
        "trades"
    ]
    postings = {p["booking_id"]: p for p in rows(db, "SELECT * FROM desk.posting")}
    inventory = defaultdict(int)
    for f in executions:
        f.update(postings[f["booking_id"]])
        inventory[f["account_id"], f["sleeve_id"], f["symbol"]] += f["signed_quantity"]
    for p in positions:
        r = dests[p["destination"]]
        require(
            p["held"] == inventory.pop((r["account_id"], r["sleeve_id"], p["symbol"]), 0),
            "Trade lots disagree with posted shares.",
        )
    require(not any(inventory.values()), "Unmatched PMS inventory.")
    return dict(
        mandates=MANDATES,
        prices=prices,
        funds=funds,
        routes=routes,
        tickets=tickets,
        events=events,
        positions=positions,
        trades=history,
        executions=executions,
        cash=ledger,
        ideas=rows(db, "SELECT * FROM desk.idea ORDER BY id"),
    )
