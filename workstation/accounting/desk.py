"""Listed paper order service. One allocation/day trade, many immutable fill bookings."""

from datetime import date
from decimal import Decimal as D
from io import StringIO

from psycopg.types.json import Jsonb

from ..reports.positions_common import rows
from .booking import fund_cash
from .listed import book_listed_fill
from .trade_import import read_tickets


def require(ok, why):
    if not ok:
        raise ValueError(why)


def label(value, length=70):
    require(
        isinstance(value, str) and 0 < len(value.strip()) <= length and "\x00" not in value,
        f"Enter a name or description of 1 to {length} characters.",
    )
    return value.strip()


def number(v, cap=100_000_000, places=2):
    s = str(v)
    require(
        0 < len(s) <= 20 and s.replace(".", "", 1).isascii() and s.replace(".", "", 1).isdigit(),
        "Enter a positive number.",
    )
    n = D(s)
    require(
        0 < n <= cap and n.as_tuple().exponent >= -places,
        f"Enter a positive number up to {cap} with at most {places} decimal places.",
    )
    return n


def integer(v, cap=2**53 - 1):
    return int(number(v, cap, 0))


def one(db, sql, args=()):
    r = db.execute(sql, args).fetchone()
    require(r is not None, "Unknown portfolio, allocation or order.")
    return r[0]


def price(db, symbol, day):
    r = db.execute(
        """SELECT i.instrument_id,p.mark,p.source FROM desk.price p
         JOIN paper_book.listed_instrument i USING(instrument_id) WHERE i.symbol=%s AND p.session=%s""",
        (symbol, day),
    ).fetchone()
    require(
        r and r[1].is_finite() and r[1] > 0,
        f"No valid mark for {symbol} on {day}. Choose a covered session.",
    )
    return r


def destination(db, pid, account, strategy, sub):
    # Use the workstation's existing strategy → sub-strategy → physical sleeve mapping.
    def get(table, col, field):
        params = (pid, field)
        result = db.execute(
            f"SELECT {col} FROM paper_book.{table} WHERE portfolio_id=%s AND name=%s", params
        ).fetchone()
        if result:
            return result[0]
        usd = ",currency" if table == "account" else ""
        val = ",'USD'" if usd else ""
        return one(
            db,
            f"INSERT INTO paper_book.{table}(portfolio_id,name{usd}) VALUES(%s,%s{val}) RETURNING {col}",
            params,
        )

    account, strategy, sub = map(label, (account, strategy, sub))
    aid = get("account", "account_id", account)
    parent = get("strategy", "strategy_id", strategy)
    sid = get("sleeve", "sleeve_id", strategy + " / " + sub)
    db.execute(
        "INSERT INTO paper_book.sub_strategy VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (sid, pid, parent, sub),
    )
    require(
        db.execute(
            "SELECT 1 FROM paper_book.sub_strategy WHERE sleeve_id=%s AND strategy_id=%s AND name=%s",
            (sid, parent, sub),
        ).fetchone(),
        "Ambiguous sleeve name.",
    )
    db.execute(
        "INSERT INTO desk.destination(portfolio_id,account_id,sleeve_id) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
        (pid, aid, sid),
    )
    return one(
        db, "SELECT id FROM desk.destination WHERE account_id=%s AND sleeve_id=%s", (aid, sid)
    )


def route(db, dest):
    return rows(db, "SELECT * FROM desk.routing WHERE id=%s", (dest,))[0]


def balance(db, aid):
    return one(
        db,
        """SELECT coalesce(sum(amount),0) FROM paper_book.cash_entry JOIN paper_book.booking
                  USING(booking_id) WHERE account_id=%s""",
        (aid,),
    )


def availability(db, dest, symbol, day, side, shares, limit, exclude=None):
    r = rows(db, "SELECT * FROM desk.routing WHERE id=%s", (dest,))
    require(r, "Choose an existing account and sleeve.")
    r = r[0]
    aid = r["account_id"]
    cutoff = one(
        db,
        """SELECT greatest((SELECT max(event_date) FROM paper_book.booking WHERE account_id=%s),
        (SELECT max(t.session) FROM desk.ticket t JOIN desk.allocation a ON a.ticket=t.id
          JOIN desk.destination d ON d.id=a.destination WHERE d.account_id=%s),
        (SELECT max(e.session) FROM desk.event e JOIN desk.allocation a USING(ticket)
          JOIN desk.destination d ON d.id=a.destination WHERE d.account_id=%s))""",
        (aid, aid, aid),
    )
    require(day >= cutoff, "This account has newer activity. Use a later session.")
    if side == 1:
        reserved = one(
            db,
            """SELECT coalesce(sum(leaves*limit_px),0) FROM desk.working w
               JOIN desk.destination d ON d.id=w.destination
               WHERE account_id=%s AND side=1 AND ticket IS DISTINCT FROM %s""",
            (aid, exclude),
        )
        require(
            shares * limit <= balance(db, aid) - reserved,
            "Insufficient cash after reserving working orders.",
        )
    else:
        held = one(
            db,
            "SELECT coalesce(sum(qty),0) FROM desk.trade_history WHERE destination=%s AND symbol=%s",
            (dest, symbol),
        )
        reserved = one(
            db,
            """SELECT coalesce(sum(leaves),0) FROM desk.working WHERE side=-1 AND
               destination=%s AND symbol=%s AND ticket IS DISTINCT FROM %s""",
            (dest, symbol, exclude),
        )
        require(
            shares <= held - reserved, "Sale exceeds held shares after reserving working orders."
        )
    return r


def submit(db, symbol, side, limit, day, allocations, source="Paper OMS"):
    symbol = label(symbol).upper()
    price(db, symbol, day)
    require(
        side in (-1, 1) and 0 < len(allocations) <= 32,
        "Choose buy or sell and one to 32 allocations.",
    )
    limit = number(limit, places=6)
    oid = one(
        db,
        """INSERT INTO desk.ticket(symbol,side,limit_px,session,source)
                VALUES(%s,%s,%s,%s,%s) RETURNING id""",
        (symbol, side, limit, day, source),
    )
    for dest, n in allocations.items():
        n = integer(n, 1_000_000)
        availability(db, dest, symbol, day, side, n, limit)
        db.execute("INSERT INTO desk.allocation VALUES(%s,%s,%s)", (oid, dest, n))
    return oid


def split(routes, qty):
    """Weighted round robin by cumulative shortfall. A partial never reverses an earlier allocation."""
    if len(routes) == 1:
        return [qty]
    weights = [r["shares"] for r in routes]
    total = sum(weights)
    done = [r["filled"] for r in routes]
    if total - sum(done) == qty:
        return [w - n for w, n in zip(weights, done)]
    added = [0] * len(routes)
    for k in range(sum(done) + 1, sum(done) + qty + 1):
        j = max(range(len(routes)), key=lambda i: k * weights[i] - total * done[i])
        done[j] += 1
        added[j] += 1
    return added


def event(db, oid, kind, day, n=None, px=None):
    ticket = rows(db, "SELECT * FROM desk.ticket WHERE id=%s FOR UPDATE", (oid,))
    require(ticket, "Unknown order.")
    o = ticket[0]
    alloc = rows(db, "SELECT * FROM desk.working WHERE ticket=%s ORDER BY destination", (oid,))
    leaves = sum(r["leaves"] for r in alloc)
    require(leaves > 0, "This order is complete.")
    pending, latest = db.execute(
        """SELECT count(*) FILTER (WHERE kind='cancel')>0,max(session)
                                 FROM desk.event WHERE ticket=%s""",
        (oid,),
    ).fetchone()
    require(day >= (latest or o["session"]), "Order events must be chronological.")
    require(
        db.execute("SELECT 1 FROM desk.price WHERE session=%s", (day,)).fetchone(),
        f"No replay session with a valid mark on {day}.",
    )
    if kind != "fill":
        require(
            (kind == "ack" and pending) or (kind == "cancel" and not pending),
            "Invalid cancellation state.",
        )
        db.execute("INSERT INTO desk.event(ticket,session,kind) VALUES(%s,%s,%s)", (oid, day, kind))
        return
    n = integer(n, 1_000_000)
    px = number(px, places=6)
    require(n <= leaves, "Fill exceeds the working quantity.")
    side = o["side"]
    require(side * (px - o["limit_px"]) <= 0, "Fill is outside the order limit.")
    iid, _, src = price(db, o["symbol"], day)
    eid = one(
        db,
        """INSERT INTO desk.event(ticket,kind,session,qty,px) VALUES(%s,'fill',%s,%s,%s)
                  RETURNING id""",
        (oid, day, n, px),
    )
    for part, count in zip(alloc, split(alloc, n), strict=True):
        if not count:
            continue
        dest = part["destination"]
        require(count <= part["leaves"], "Allocation would overfill.")
        r = availability(db, dest, o["symbol"], day, side, count, px, oid)
        db.execute(
            """INSERT INTO desk.trade(ticket,destination,session) VALUES(%s,%s,%s)
                      ON CONFLICT DO NOTHING""",
            (oid, dest, day),
        )
        tid = one(
            db,
            "SELECT id FROM desk.trade WHERE ticket=%s AND destination=%s AND session=%s",
            (oid, dest, day),
        )
        bid = book_listed_fill(
            db,
            r["portfolio_id"],
            r["account_id"],
            r["sleeve_id"],
            iid,
            o["symbol"],
            day,
            side * count,
            px,
            0,
            f"O{oid}/T{tid}/F{eid}",
            "PAPER_DESK",
            price_source="Paper fill · " + src + " reference",
        )
        db.execute("INSERT INTO desk.posting VALUES(%s,%s,%s,%s,%s)", (bid, oid, eid, tid, day))
    # Cross-check both sides of the execution before allowing the transaction to commit.
    posted = db.execute(
        """SELECT sum(f.quantity),sum(c.amount),bool_and(
            f.symbol=o.symbol AND f.price=e.px AND b.account_id=d.account_id AND
            b.sleeve_id=d.sleeve_id AND b.event_date=e.session)
        FROM desk.posting p JOIN desk.trade t ON t.id=p.trade_id
        JOIN desk.event e ON e.id=p.execution JOIN desk.ticket o ON o.id=p.ticket
        JOIN desk.destination d ON d.id=t.destination
        JOIN paper_book.listed_fill f ON f.booking_id=p.booking_id
        JOIN paper_book.booking b ON b.booking_id=p.booking_id
        JOIN paper_book.cash_entry c ON c.booking_id=p.booking_id AND c.kind='PRINCIPAL'
        WHERE p.execution=%s""",
        (eid,),
    ).fetchone()
    require(
        posted == (side * n, -side * n * px, True),
        "Allocated shares or cash do not match the fill.",
    )


# Preset descriptions persist as the portfolio owner's choice. These are
# informational templates, independent of model replication and order limits.
MANDATES = {
    "none": ("No mandate", "No investment guidelines selected."),
    "growth": ("US growth", "Higher risk · S&P 500 reference · 80–100% in equities"),
    "balanced": (
        "Balanced",
        "Moderate risk · 60% stocks / 40% bonds reference · 50–70% in equities",
    ),
    "income": ("Income", "Lower risk target · US aggregate bond reference · Up to 30% in equities"),
    "tracker": ("SAIX tracker", "Equity risk · SAIX reference · 95–100% in index constituents"),
}


def create(db, b):
    mode = b["mode"]
    require(mode in ("Blank", "CSV", "SAIX", "Multi-Strategy"), "Unknown portfolio source.")
    amount = number(b["cash"])
    profile = b.get("mandate") or "none"
    require(profile in MANDATES, "Choose a listed mandate or leave it unset.")
    mandate = " · ".join(MANDATES[profile]) if profile != "none" else "No mandate"
    day = date.fromisoformat(b["day"]) if mode != "CSV" else None
    trades = []
    if mode == "CSV":
        tickets = read_tickets(StringIO(b["csv"].lstrip("\ufeff")))
        require(
            len(tickets) <= 500 and len({t.external_id for t in tickets}) == len(tickets),
            "Supply up to 500 unique external IDs.",
        )
        for t in sorted(tickets, key=lambda x: x.trade_date):
            trades.append(
                (
                    t.trade_date,
                    t.sleeve,
                    t.symbol,
                    t.quantity,
                    price(db, t.symbol, t.trade_date)[1],
                    "CSV · " + label(t.external_id),
                )
            )
        day = trades[0][0]
    if mode in ("SAIX", "Multi-Strategy"):
        targets = rows(
            db,
            """SELECT t.sleeve,i.symbol,p.mark,t.value FROM desk.template t JOIN desk.price p
          USING(instrument_id,session) JOIN paper_book.listed_instrument i USING(instrument_id)
          WHERE t.model=%s AND t.session=%s ORDER BY 1,2""",
            (mode, day),
        )
        require(
            targets and (mode != "SAIX" or len(targets) == 10),
            "Missing benchmark or model components.",
        )
        total = sum(r["value"] for r in targets)
        for t in targets:
            qty = int((amount * t["value"]) // (total * t["mark"]))
            require(qty > 0, f"Increase funding to include at least one share of {t['symbol']}.")
            trades.append((day, t["sleeve"], t["symbol"], qty, t["mark"], mode))
    require(
        db.execute("SELECT 1 FROM desk.price WHERE session=%s", (day,)).fetchone(),
        "Unsupported session.",
    )
    pid = one(
        db,
        "INSERT INTO paper_book.portfolio(name) VALUES(%s) RETURNING portfolio_id",
        (label(b["name"]),),
    )
    db.execute("INSERT INTO desk.fund VALUES(%s,%s,%s,%s)", (pid, mandate, day, mode))
    account = label(b["account"])
    dest = destination(db, pid, account, trades[0][1] if trades else "Core", "Main")
    fund_cash(db, pid, route(db, dest)["account_id"], day, amount, "opening", "DESK_CASH")
    for d, s, sym, qty, px, source in trades:
        dest = destination(db, pid, account, s, "Main")
        oid = submit(db, sym, 1 if qty > 0 else -1, px, d, {dest: abs(qty)}, source)
        event(db, oid, "fill", d, abs(qty), px)
    return dict(portfolio=pid, destination=dest)


def execute(db, b):
    """A retry returns the first receipt. All allocations and cash move together."""
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(38917,1)")
        key = label(b["request_id"])
        receipt = db.execute(
            "SELECT body,result FROM desk.receipt WHERE request_id=%s", (key,)
        ).fetchone()
        if receipt:
            require(receipt[0] == b, "This event ID already has different economics.")
            return receipt[1]
        kind = b["action"]
        if kind == "create":
            result = create(db, b)
        elif kind == "destination":
            pid = integer(b["portfolio"])
            dest = destination(db, pid, b["account"], b["strategy"], b["sub"])
            aid = route(db, dest)["account_id"]
            if not db.execute(
                "SELECT 1 FROM paper_book.booking WHERE account_id=%s", (aid,)
            ).fetchone():
                day = one(db, "SELECT inception FROM desk.fund WHERE portfolio_id=%s", (pid,))
                fund_cash(db, pid, aid, day, number(b["cash"]), "opening", "DESK_CASH")
            result = dict(destination=dest)
        elif kind == "submit":
            require(
                not b.get("idea") and not b.get("idea_id"),
                "Saved ideas are read-only. Submit a standalone order.",
            )
            items = b["allocations"]
            routes = {integer(x["destination"]): integer(x["shares"], 1_000_000) for x in items}
            require(len(routes) == len(items), "Combine repeated destinations.")
            oid = submit(
                db,
                b["symbol"],
                {"BUY": 1, "SELL": -1}[b["side"]],
                b["price"],
                date.fromisoformat(b["day"]),
                routes,
            )
            result = dict(order=oid)
        elif kind in ("cancel", "ack", "fill"):
            oid = integer(b["order"])
            event(db, oid, kind, date.fromisoformat(b["day"]), b.get("shares"), b.get("price"))
            result = dict(order=oid)
        else:
            raise ValueError("Unknown action.")
        db.execute("INSERT INTO desk.receipt VALUES(%s,%s,%s)", (key, Jsonb(b), Jsonb(result)))
        return result
