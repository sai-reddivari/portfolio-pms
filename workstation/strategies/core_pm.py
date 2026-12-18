"""Illustrative daily core mandates and bounded, prospective paper opening fills.

One immutable plan per close. The PM memory and stream share an evidence ID.
Orders are simulations at the next session's published open, verified after
that session closes. They never go to a broker or alter a prior close.
"""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from statistics import mean, median

from psycopg.pq import TransactionStatus

from ..accounting import institutional
from ..accounting.listed import book_listed_fill
from ..accounting.strategy import CORES
from ..market_data.price_history import trading_days
from ..storage import event_store, pm_registry
from .saix import US_EASTERN, timestamp

SOURCE = "core_pm_v1"
BOOKING = "CORE_PM_PAPER"
MACRO, EQUITY, BONDS = CORES
COUNTRIES = ("EEM", "EWJ", "EWG", "EWU", "EWA", "EWC", "EWW")
CASH_RESERVE = D(200)
TURNOVER = D(".005")
OPEN_BAND = D(".02")


def clock(day, phase):
    return datetime.fromisoformat(timestamp(str(day), phase))


def next_day(day):
    if day.year != 2026 or day >= date(2026, 12, 31):
        return None
    days = trading_days(str(day + timedelta(days=1)), "2026-12-31")
    return date.fromisoformat(min(days)) if days else None


def _source(db, day, now):
    """5-session simple holding returns. Cash dividends enter on ex-date, once."""
    start = sorted(trading_days(str(day - timedelta(days=15)), str(day)))[-6]
    first = date.fromisoformat(start)
    targets, _ = institutional.read_targets()
    target = {(r["sleeve"], r["symbol"]): r["weight"] for r in targets}
    capital = {s: dict(nav=str(nav), cash=str(cash), positions={})
               for s, nav, cash in db.execute("""SELECT s.name, e.nav, e.cash
            FROM paper_book.institutional_eod e JOIN paper_book.sleeve s USING(sleeve_id)
            JOIN paper_book.portfolio p USING(portfolio_id)
            WHERE e.session=%s AND p.name=%s""", (day, institutional.NAME))}
    if set(capital) != set(CORES) or any(D(c["nav"]) <= 0 for c in capital.values()):
        raise ValueError("Incomplete institutional close")
    latest = clock(day, "close")
    for sleeve, iid, symbol, qty, close, prior, stamp, old_stamp, coverage, cash, split in db.execute("""
        SELECT s.name,h.instrument_id,i.symbol,h.quantity,h.close,y.close,x.retrieved_at,y.retrieved_at,
          (SELECT max(fetched_at) FROM paper_ref.action_coverage a WHERE a.provider='FMP'
             AND a.instrument_id=h.instrument_id AND a.start_date<=%s AND a.through_date>=%s),
          coalesce(sum(a.dividend) FILTER (WHERE a.kind='DIVIDEND'),0),
          bool_or(a.kind='SPLIT')
        FROM paper_book.institutional_holding_eod h JOIN paper_book.sleeve s USING(sleeve_id)
        JOIN paper_book.portfolio p USING(portfolio_id)
        JOIN paper_book.listed_instrument i USING(instrument_id)
        JOIN paper_ref.daily_price_data x ON x.instrument_id=h.instrument_id AND x.session=h.session
          AND x.provider='FMP' AND x.price_basis='AS_TRADED' AND x.close=h.close AND x.currency='USD'
        JOIN paper_ref.daily_price_data y ON y.instrument_id=h.instrument_id AND y.session=%s
          AND y.provider='FMP' AND y.price_basis='AS_TRADED' AND y.currency='USD'
        LEFT JOIN paper_ref.corporate_action a ON a.instrument_id=h.instrument_id AND a.provider='FMP'
          AND a.ex_date>%s AND a.ex_date<=h.session
        WHERE h.session=%s AND p.name=%s
        GROUP BY s.name,h.instrument_id,i.symbol,h.quantity,h.close,y.close,x.retrieved_at,y.retrieved_at
        ORDER BY 1,3""", (first, day, first, first, day, institutional.NAME)):
        if (split or not stamp or not old_stamp or not coverage or min(close, prior, qty) <= 0
                or not clock(day, "close") <= stamp <= now
                or not clock(day, "close") <= coverage <= now
                or not clock(first, "close") <= old_stamp <= now):
            raise ValueError(f"Verify {symbol} close, split or evidence time")
        latest = max(latest, stamp, old_stamp, coverage)
        capital[sleeve]["positions"][symbol] = dict(
            instrument_id=iid, held=str(qty), close=str(close), prior=str(prior), dividend=str(cash),
            target=target[sleeve, symbol], first=start, return_5d=str((close + cash) / prior - 1),
            received=stamp.isoformat(), prior_received=old_stamp.isoformat(), coverage=coverage.isoformat())
    expected = db.execute("""SELECT count(*) FROM paper_book.institutional_holding_eod h
        JOIN paper_book.sleeve s USING(sleeve_id) JOIN paper_book.portfolio p USING(portfolio_id)
        WHERE h.session=%s AND p.name=%s""", (day, institutional.NAME)).fetchone()[0]
    if sum(len(c["positions"]) for c in capital.values()) != expected:
        raise ValueError("Missing paired FMP close")
    return capital, latest


def _signal(sleeve, returns):
    """Rank the strongest eligible shift in each independently specified mandate."""
    if sleeve == MACRO:
        regional = mean(returns[s] for s in COUNTRIES)
        defensive = mean(returns[s] for s in ("TLT", "TIP"))
        gap = regional - defensive
        sym = (max if gap > 0 else min)(COUNTRIES, key=returns.get)
        why = f"Country ETFs averaged {regional:+.2%} against {defensive:+.2%} for TLT and TIP."
        threshold = D(".02")
    elif sleeve == EQUITY:
        midpoint = median(returns.values())
        sym = max(sorted(returns), key=lambda s: abs(returns[s] - midpoint))
        gap = returns[sym] - midpoint
        why = f"The median held stock returned {midpoint:+.2%}. This price signal uses no news feed."
        threshold = D(".02")
    else:
        credit = mean(returns[s] for s in ("LQD", "VCIT"))
        spread = credit - returns["IEF"]
        term = returns["IEF"] - returns["FLOT"]
        if abs(spread) >= abs(term):
            sym = (max if spread > 0 else min)(("LQD", "VCIT"), key=returns.get)
            gap = spread
            why = f"Corporate ETFs averaged {credit:+.2%} against {returns['IEF']:+.2%} for IEF."
        else:
            sym, gap = "IEF", term
            why = f"Intermediate Treasuries outpaced floating rate notes by {term:.2%}." if term > 0 else (
                f"Intermediate Treasuries trailed floating rate notes by {-term:.2%}.")
        threshold = D(".0035")
    direction = 1 if gap > 0 else -1
    thesis = f"{sym} returned {returns[sym]:+.2%} over five sessions. {why}"
    if abs(gap) < threshold or returns[sym] * direction <= 0:
        return sym, 0, thesis + " Absolute and relative trends do not clear the screen."
    return sym, direction, thesis


def plan(book, execution, cooldown=()):
    moves = {s: {k: D(p["return_5d"]) for k, p in c["positions"].items()} for s, c in book.items()}
    defensive = median(moves[EQUITY].values()) <= D("-.02")
    decisions = []
    for sleeve in CORES:
        capital = book[sleeve]
        nav = D(capital["nav"])
        symbol, direction, thesis = _signal(sleeve, moves[sleeve])
        p = capital["positions"][symbol]
        held, price = D(p["held"]), D(p["close"])
        limit = nav * TURNOVER
        if direction and (sleeve, symbol) in cooldown:
            direction = 0
            thesis += " Allow three sessions after the last paper fill."
        if defensive and direction > 0 and (sleeve != BONDS or symbol != "IEF"):
            direction = 0
            thesis += " Broad equity weakness blocks new cyclical risk."
        budget = limit
        if direction > 0:
            headroom = nav * D(p["target"]) * D("1.20") - price * held
            budget = min(limit, D(capital["cash"]) - CASH_RESERVE - 5, headroom)
        elif direction < 0:
            budget = min(limit, price * held * D(".05"))
        qty = direction * max(0, int(budget / (price * (1 + OPEN_BAND))))
        if direction and not qty:
            thesis += " Size, cash or concentration limit binds."
        action = "Buy" if qty > 0 else "Trim" if qty < 0 else "Hold"
        decisions.append(dict(sleeve=sleeve, symbol=symbol, action=action, quantity=qty,
                              notional=float(round(price * abs(qty), 2)), budget=str(max(0, budget)),
                              held=p["held"], instrument_id=p["instrument_id"], close=p["close"],
                              execution_session=str(execution), thesis=thesis))
    regime = ("Weak equity breadth limits additions to intermediate Treasuries." if defensive else
              "No fund-level restriction on qualifying long additions.")
    summary = (f"{regime} Gross turnover is capped at 0.5% of each sleeve per session. "
               "A 5% adverse move on new exposure alone risks at most 2.5 bp of core NAV before fees.")
    return decisions, summary


def _saved(db, key):
    row = db.execute("""SELECT payload,recorded_at FROM paper_stream.event
        WHERE source=%s AND source_id=%s""", (SOURCE, key)).fetchone()
    return row if row else (None, None)


def _persist(db, key, day, now, payload):
    event_store.ingest(db, [dict(source=SOURCE, source_id=key, kind=key.partition("/")[0],
                          key="institutional", session=str(day), event_at=now.isoformat(),
                          received_at=now.isoformat(), payload=payload)])


def review(db, *, enabled=False):
    """Call after reconciliation. Changing the enabled flag never promotes a saved preview."""
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(38041,1)")
        day, now = db.execute("SELECT max(session),clock_timestamp() FROM paper_book.institutional_eod").fetchone()
        at = now.isoformat()
        key = f"plan/{day}"
        saved, _ = _saved(db, key)
        receipts, _ = _saved(db, f"fills/{day}")
        trailer = dict(receipts=(receipts or {}).get("receipts", []))
        if saved:
            result = saved["review"] | trailer
            if now >= clock(date.fromisoformat(result["execution_session"]), "open"):
                result["status"] = "Awaiting next verified close"
            return result
        execution = next_day(day)
        if not execution or not clock(day, "close") <= now < clock(execution, "open"):
            return dict(session=str(day), status="Waiting", decisions=[],
                        summary="No eligible forward session for this close.", **trailer)
        book, observed = _source(db, day, now)
        recent = sorted(trading_days(str(day-timedelta(days=14)), str(day)))[-3]
        cooldown = set(db.execute("""SELECT s.name,f.symbol FROM paper_book.booking b
            JOIN paper_book.sleeve s USING(sleeve_id) JOIN paper_book.listed_fill f USING(booking_id)
            WHERE b.source=%s AND b.event_date BETWEEN %s AND %s""", (BOOKING, recent, day)).fetchall())
        decisions, summary = plan(book, execution, cooldown)
        status = "Paper plan" if enabled else "Review only"
        result = dict(session=str(day), status=status, summary=summary, decisions=decisions,
                      execution_session=str(execution), decided_at=at, paper_enabled=enabled is True)
        _persist(db, key, day, now, dict(review=result, book=book, cooldown=sorted(cooldown)))
        common = dict(mode="contemporaneous", decided_at=now, as_of_at=now,
                      exposure_as_of=clock(day, "close"), price_as_of=observed,
                      exposure_ref=f"{SOURCE}/{key}", price_ref=f"{SOURCE}/{key}")
        for d in decisions:
            agent = d["sleeve"].lower().replace(" ", "_") + "_core"
            text = f"{status} for {execution}. {d['action']} {abs(d['quantity'])} {d['symbol']}."
            if not d["quantity"]:
                text = f"Hold {d['symbol']}."
            pm_registry.record(db, decision_id=f"{SOURCE}/{day}/{agent}", agent_key=agent,
                               thesis=text+" "+d["thesis"], strategy=d["sleeve"], sub_strategy="Core",
                               decision=d | dict(paper_enabled=enabled is True), **common)
        pm_registry.record(db, decision_id=f"{SOURCE}/{day}/total_fund", agent_key="total_fund",
                           thesis=summary, decision=result, **common)
        return result | trailer


def _block(d, opening, received, cash, held, target, now):
    if (not opening or not opening.is_finite() or opening <= 0 or not received
            or not clock(target, "close") <= received <= now):
        return "Unverified opening price"
    qty = d["quantity"]
    if abs(opening/D(d["close"]) - 1) > OPEN_BAND or abs(qty)*opening > D(d["budget"]):
        return "Opening gap or budget"
    if held != D(d["held"]) or held + qty < 0:
        return "Inventory changed"
    if qty > 0 and cash - qty*opening - institutional.fee_for(qty, opening) < CASH_RESERVE:
        return "Insufficient cash after reserve"
    return None


def execute_due(db, target, *, previous=None):
    """Use only inside listed_close._publish, before committing the new session."""
    if db.info.transaction_status != TransactionStatus.INTRANS:
        raise ValueError("Run only inside the listed publication transaction")
    now = db.execute("SELECT clock_timestamp()").fetchone()[0]
    key = f"fills/{target}"
    existing, _ = _saved(db, key)
    if existing:
        return existing["receipts"]
    if (now.astimezone(US_EASTERN).date() != target or now < clock(target, "close")
            or previous is None or next_day(previous) != target):
        return []
    saved, recorded = _saved(db, f"plan/{previous}")
    if not saved or not saved["review"]["paper_enabled"]:
        return []
    r = saved["review"]
    if (r["execution_session"] != str(target) or
            not clock(previous, "close") <= datetime.fromisoformat(r["decided_at"]) <= recorded < clock(target, "open")):
        return []
    approved, _ = plan(saved["book"], target, {tuple(x) for x in saved["cooldown"]})
    if approved != r["decisions"]:
        raise ValueError("Invalid saved core plan")
    pid, aid = db.execute("""SELECT a.portfolio_id,a.account_id FROM paper_book.account a
        JOIN paper_book.portfolio p USING(portfolio_id) WHERE p.name=%s AND a.name=%s FOR UPDATE OF a""",
        (institutional.NAME, institutional.ACCOUNT)).fetchone()
    sleeves = dict(db.execute("""SELECT name,sleeve_id FROM paper_book.sleeve WHERE portfolio_id=%s
        AND name=ANY(%s)""", (pid, list(CORES))).fetchall())
    receipts = []
    for d in approved:
        qty = d["quantity"]
        if not qty:
            continue
        sleeve, symbol, iid = d["sleeve"], d["symbol"], d["instrument_id"]
        sid = sleeves[sleeve]
        row = db.execute("""SELECT p.open,p.retrieved_at,e.cash,h.quantity
              FROM paper_book.institutional_eod e
              JOIN paper_book.institutional_holding_eod h USING(sleeve_id,session)
              JOIN paper_book.listed_instrument i USING(instrument_id)
              JOIN paper_ref.daily_price_data p USING(instrument_id,session)
              WHERE e.sleeve_id=%s AND e.session=%s AND i.instrument_id=%s AND i.symbol=%s
                AND p.price_basis='AS_TRADED' AND p.provider='FMP' AND p.currency='USD'""",
              (sid,target,iid,symbol)).fetchone()
        reason = _block(d, *row, target, now) if row else "Holding or opening evidence unavailable"
        receipt = dict(sleeve=sleeve, symbol=symbol, quantity=qty, session=str(target))
        if reason:
            receipt.update(status="Expired", reason=reason)
        else:
            opening, received = row[:2]
            fee = institutional.fee_for(qty, opening)
            bid = book_listed_fill(db,pid,aid,sid,iid,symbol,target,qty,opening,fee,
                                   f"{SOURCE}/{previous}/{sleeve}", BOOKING)
            receipt.update(status="Booked", booking_id=bid, open=str(opening), fee=str(fee),
                           received_at=received.isoformat())
        receipts.append(receipt)
    if any(item["status"] == "Booked" for item in receipts):
        institutional.publish_eod(db, pid, aid, sleeves, target)
    _persist(db, key, target, now, dict(receipts=receipts, plan=f"plan/{previous}"))
    return receipts
