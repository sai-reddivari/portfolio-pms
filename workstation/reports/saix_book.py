"""Import the SAIX reference replay into shared accounting and read the resulting book."""
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sqlite3

from psycopg.types.json import Jsonb

from ..accounting.booking import _begin_booking
from ..accounting.listed import book_listed_fill, ensure_listed_schema, register_listed_instrument
from ..market_data.price_history import DATABASE, trading_days
from ..storage.migrations import apply_sql
from ..strategies.saix import START, US_EASTERN, read_open_close_inputs, replay, timestamp

FUND = "SAIX ETF Portfolio"
SOURCE = "SAIX_FULL_REPLICATION"
ACCOUNT = "SAIX-USD"
SLEEVE = "replication"


def _json_record(data):
    return json.loads(json.dumps(data, default=str, allow_nan=False))


def _identities(db):
    db.execute("INSERT INTO paper_book.portfolio(name) VALUES (%s) ON CONFLICT DO NOTHING", (FUND,))
    portfolio, = db.execute("SELECT portfolio_id FROM paper_book.portfolio WHERE name=%s", (FUND,)).fetchone()
    db.execute("""INSERT INTO paper_book.account(portfolio_id,name,currency)
               VALUES (%s,%s,'USD') ON CONFLICT DO NOTHING""", (portfolio, ACCOUNT))
    db.execute("INSERT INTO paper_book.sleeve(portfolio_id,name) VALUES (%s,%s) ON CONFLICT DO NOTHING",
               (portfolio,SLEEVE))
    account, = db.execute("SELECT account_id FROM paper_book.account WHERE portfolio_id=%s AND name=%s",
                          (portfolio,ACCOUNT)).fetchone()
    sleeve, = db.execute("SELECT sleeve_id FROM paper_book.sleeve WHERE portfolio_id=%s AND name=%s",
                         (portfolio,SLEEVE)).fetchone()
    return portfolio,account,sleeve


def _book_capital(db, ids, event):
    portfolio,account,_ = ids
    kind = event["kind"]
    booked, new = _begin_booking(db,portfolio,account,None,date.fromisoformat(event["effective_at"][:10]),
                                 SOURCE,event["external_id"],_json_record(event))
    if new:
        delta = event["cash_delta"]
        if delta:
            cash_kind = "REDEMPTION_PAYMENT" if kind == "redemption_payment" else "FUNDING"
            db.execute("INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES (%s,%s,%s)",
                       (booked,cash_kind,delta))
        db.execute("""INSERT INTO paper_book.saix_capital
            (booking_id,kind,effective_at,fund_shares_delta,payable_delta,nav_per_share,cash_requested,cash_returned)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (booked,kind,event["effective_at"],event["fund_shares_delta"],
                event["payable_delta"],event["nav_per_share"],event.get("cash_requested"),event.get("cash_returned")))


def _decision(model):
    return _json_record({key: value for key, value in model.items()
                         if key not in ("snapshots", "capital_events", "settlements", "fills")})


def _append_activity(db, ids, model, *, after=""):
    portfolio, account, sleeve = ids
    # Stable ordering within one timestamp preserves the simulator's sell-before-buy execution.
    events = sorted(model["capital_events"] + model["fills"], key=lambda e: e["effective_at"])
    for event in events:
        when = event["effective_at"]
        if when[:10] <= after:
            continue
        if "kind" in event:
            _book_capital(db, ids, event)
            continue
        bid = book_listed_fill(db, portfolio, account, sleeve, event["instrument_id"], event["symbol"],
                               date.fromisoformat(when[:10]), event["quantity"], event["price"], event["fee"],
                               event["external_id"], SOURCE, price_source=event["price_source"])
        db.execute("INSERT INTO paper_book.saix_fill_detail VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                   (bid, event["order_id"], when, event["settle_on"], Jsonb(_json_record(event["fees"]))))
    for snapshot in model["snapshots"]:
        if snapshot["date"] > after:
            db.execute("INSERT INTO paper_book.saix_eod VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                       (portfolio, snapshot["date"], Jsonb(_json_record(snapshot))))


def book_reference(db, *, catalog=DATABASE, prices_database=None):
    """Book and verify the fixed 45-session reference in one transaction, including retries."""
    symbols, opens, closes = read_open_close_inputs(catalog, prices_database=prices_database)
    model = replay(symbols, closes, opens=opens)
    with closing(sqlite3.connect(Path(catalog).resolve().as_uri()+"?mode=ro", uri=True)) as master:
        members = master.execute("""SELECT m.instrument_id,s.provider_symbol,s.name,s.instrument_subtype,
            m.reference_shares,m.reference_close FROM benchmark_members m JOIN securities s USING(instrument_id)
            WHERE m.benchmark_id='Benchmark 1' AND m.reference_date=?""", (START,)).fetchall()
        entity, = master.execute("SELECT entity_id FROM portfolios WHERE portfolio_id='SAIX' AND portfolio_name=?",
                                 (FUND,)).fetchone()
    with db.transaction():
        ensure_listed_schema(db)
        apply_sql(db,Path(__file__).with_suffix(".sql"))
        ids = _identities(db)
        portfolio,account,sleeve = ids
        decision = _decision(model)
        db.execute("""INSERT INTO paper_book.saix_run VALUES (%s,%s,%s,%s,'Benchmark 1',%s,%s,%s)
            ON CONFLICT(portfolio_id) DO NOTHING""",(portfolio,account,sleeve,entity,START,max(closes),Jsonb(decision)))
        stored, = db.execute("SELECT decision_report FROM paper_book.saix_run WHERE portfolio_id=%s FOR UPDATE",
                             (portfolio,)).fetchone()
        if stored != decision:
            raise ValueError("The booked SAIX run differs from the proposed replay. Review its input revisions.")
        for instrument,symbol,name,subtype,shares,close in members:
            register_listed_instrument(db,instrument,symbol,name,subtype)
            db.execute("INSERT INTO paper_book.saix_benchmark_member VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                       (portfolio,instrument,shares,Decimal(str(close))))
        _append_activity(db, ids, model)
        report = booked_report(db)
        if report["snapshots"] != _json_record(model["snapshots"]):
            raise ValueError("Stored SAIX snapshots differ from replay.")
        _reconcile(report)
    return report


def _booked_run(db, *, lock=False):
    if db.execute("SELECT to_regclass('paper_book.saix_run')").fetchone()[0] is None:
        raise LookupError("SAIX reference book has not been imported")
    query = """SELECT r.portfolio_id,r.account_id,r.sleeve_id,r.legal_entity_id,r.benchmark_id,
        r.reference_date,r.cutoff_date,r.decision_report FROM paper_book.saix_run r
        JOIN paper_book.portfolio p USING(portfolio_id) WHERE p.name=%s"""
    if lock:
        query += " FOR UPDATE OF r"
    run = db.execute(query, (FUND,)).fetchone()
    if run is None:
        raise LookupError("SAIX reference book has not been imported")
    return run


def booked_cutoff(db):
    """Return the official session through which the full-replication book is published."""
    *_, cutoff, _decision_report = _booked_run(db)
    return cutoff.isoformat()


def extend_reference(db, cutoff, *, catalog=DATABASE, prices_database=None):
    """Verify a booked replay and atomically append complete sessions through cutoff."""
    target = date.fromisoformat(str(cutoff)).isoformat()
    if target not in trading_days(START, target):
        raise ValueError("SAIX extension cutoff must be an equity trading session.")
    symbols, opens, closes = read_open_close_inputs(catalog, target, prices_database=prices_database)
    with db.transaction():
        portfolio, account, sleeve, _, benchmark, reference, saved, decision = _booked_run(db, lock=True)
        if not db.execute("""SELECT 1 FROM paper_book.account WHERE portfolio_id=%s AND account_id=%s
            AND name=%s AND currency='USD' FOR UPDATE""", (portfolio, account, ACCOUNT)).fetchone():
            raise ValueError("SAIX booked account mismatch.")
        previous = saved.isoformat()
        if previous > target:
            raise ValueError("SAIX extension cannot move the booked cutoff backward.")
        if previous not in closes or benchmark != "Benchmark 1" or reference.isoformat() != START:
            raise ValueError("SAIX booked cutoff or benchmark does not match the replay inputs.")
        members = list(db.execute("""SELECT m.instrument_id,i.symbol,m.reference_shares,m.reference_close
            FROM paper_book.saix_benchmark_member m JOIN paper_book.listed_instrument i USING(instrument_id)
            WHERE m.portfolio_id=%s ORDER BY m.instrument_id""", (portfolio,)))
        if members != [(k, symbols[k], 20, closes[START][k]) for k in sorted(symbols)]:
            raise ValueError("SAIX booked benchmark members do not match the replay inputs.")
        ids = portfolio, account, sleeve
        prefix = replay(symbols, {d: prices for d, prices in closes.items() if d <= previous}, opens=opens)
        if decision != _decision(prefix):
            raise ValueError("SAIX booked decisions differ from replay at the stored cutoff.")
        report = booked_report(db)
        _verify_replay(db, ids, report, prefix)
        if previous == target:
            return report
        model = replay(symbols, closes, opens=opens)
        _append_activity(db, ids, model, after=previous)
        db.execute("""UPDATE paper_book.saix_run SET cutoff_date=%s,decision_report=%s WHERE portfolio_id=%s""",
                   (target, Jsonb(_decision(model)), portfolio))
        report = booked_report(db)
        _verify_replay(db, ids, report, model)
    return report


def booked_report(db):
    portfolio, account, _, entity, benchmark, _, cutoff, decision = _booked_run(db)
    report = dict(decision, booked=True, legal_entity_id=entity, benchmark_id=benchmark,
                  booking_portfolio_id=portfolio)
    rows = list(db.execute("""SELECT session,snapshot FROM paper_book.saix_eod
        WHERE portfolio_id=%s ORDER BY session""", (portfolio,)))
    if not rows or rows[-1][0] != cutoff or any(session.isoformat() != row["date"] for session, row in rows):
        raise ValueError("SAIX booked snapshots do not match the stored sessions and cutoff.")
    report["snapshots"] = [snapshot for _, snapshot in rows]
    report["capital_events"] = []
    for bid,external,kind,when,units,debt,unit_nav,requested,returned,cash in db.execute("""
        SELECT b.booking_id,b.external_id,c.kind,c.effective_at,c.fund_shares_delta,c.payable_delta,c.nav_per_share,
            c.cash_requested,c.cash_returned,coalesce(sum(a.amount),0)
        FROM paper_book.saix_capital c JOIN paper_book.booking b USING(booking_id)
        LEFT JOIN paper_book.cash_entry a USING(booking_id) WHERE b.account_id=%s
        GROUP BY b.booking_id,c.booking_id ORDER BY c.effective_at,b.booking_id""",(account,)):
        event = dict(booking_id=bid,external_id=external,kind=kind,effective_at=when.astimezone(US_EASTERN).isoformat(),
                     fund_shares_delta=units,payable_delta=debt,nav_per_share=unit_nav,cash_delta=cash)
        if requested is not None or returned is not None:
            event.update(cash_requested=requested,cash_returned=returned)
        report["capital_events"].append(event)
    report["fills"] = []
    settlements = defaultdict(Decimal)
    for bid,external,order_id,when,settles,k,symbol,n,price,fee,source,parts,cash in db.execute("""
        SELECT b.booking_id,b.external_id,t.order_id,t.effective_at,t.settle_on,f.instrument_id,f.symbol,
            f.quantity,f.price,f.fee,f.price_source,t.fee_breakdown,sum(c.amount)
        FROM paper_book.listed_fill f JOIN paper_book.booking b USING (booking_id)
        JOIN paper_book.saix_fill_detail t USING (booking_id) JOIN paper_book.cash_entry c USING (booking_id)
        WHERE b.account_id=%s GROUP BY b.booking_id,f.booking_id,t.booking_id ORDER BY t.effective_at,b.booking_id""",
        (account,)):
        day = settles.isoformat()
        when = when.astimezone(US_EASTERN)
        settlements[day] += cash
        report["fills"].append(dict(booking_id=bid,external_id=external,order_id=order_id,effective_at=when.isoformat(),
            settle_on=day,instrument_id=k,symbol=symbol,quantity=n,price=price,fee=fee,fees=parts,
            price_source=source,price_date=when.date().isoformat(),trade_cash=cash))
    cutoff = cutoff.isoformat()
    report["settlements"] = [dict(effective_at=timestamp(d,"open"),cash_delta=c,
                                 external_id=f"SAIX:full-replication:{d}:settlement")
                             for d,c in sorted(settlements.items()) if d <= cutoff]
    return report


def _verify_replay(db, ids, report, model):
    if report["snapshots"] != _json_record(model["snapshots"]):
        raise ValueError("SAIX booked snapshots differ from replay.")
    for key in ("capital_events", "fills", "settlements"):
        booked = [{k: v for k, v in event.items() if k != "booking_id"} for event in report[key]]
        expected = model[key]
        if key == "fills":
            expected = [dict(fill, fees=_json_record(fill["fees"])) for fill in expected]
        if booked != expected:
            raise ValueError(f"SAIX booked {key.replace('_', ' ')} differ from replay.")
    _, account, sleeve = ids
    expected_cash = set()
    for event in model["capital_events"]:
        when = date.fromisoformat(event["effective_at"][:10])
        amount = event["cash_delta"]
        kind = "REDEMPTION_PAYMENT" if event["kind"] == "redemption_payment" else "FUNDING"
        expected_cash.add((SOURCE, event["external_id"], when, None, kind if amount else None, amount if amount else None))
    for fill in model["fills"]:
        when = date.fromisoformat(fill["effective_at"][:10])
        booking = SOURCE, fill["external_id"], when, sleeve
        expected_cash.add((*booking, "PRINCIPAL", -fill["quantity"] * fill["price"]))
        expected_cash.add((*booking, "FEE", -fill["fee"]))
    booked_cash = set(db.execute("""SELECT b.source,b.external_id,b.event_date,b.sleeve_id,c.kind,c.amount
        FROM paper_book.booking b LEFT JOIN paper_book.cash_entry c USING(booking_id)
        WHERE b.account_id=%s""", (account,)))
    if booked_cash != expected_cash:
        raise ValueError("SAIX account bookings or cash entries differ from replay.")
    _reconcile(report)


def _reconcile(report):
    cash, units, debt = Decimal(0),0,Decimal(0)
    holdings,settlement_cash = defaultdict(int),defaultdict(Decimal)
    for snap in report["snapshots"]:
        day = snap["date"]
        for event in report["capital_events"]:
            if event["effective_at"][:10] == day:
                cash += event["cash_delta"]
                debt += event["payable_delta"]
                units += event["fund_shares_delta"]
        for fill in report["fills"]:
            if fill["effective_at"][:10] == day:
                if fill["trade_cash"] != -fill["quantity"]*fill["price"]-fill["fee"]:
                    raise ValueError(f"Fill cash mismatch on booking {fill['booking_id']}")
                cash += fill["trade_cash"]
                settlement_cash[fill["settle_on"]] += fill["trade_cash"]
                holdings[fill["instrument_id"]] += fill["quantity"]
        nav = cash - debt + sum(holdings[p["instrument_id"]]*Decimal(p["close"]) for p in snap["positions"])
        unsettled = sum(v for k,v in settlement_cash.items() if k>day)
        if (cash!=Decimal(snap["cash"]) or units!=snap["fund_shares"] or debt!=Decimal(snap["payable"])
                or nav!=Decimal(snap["nav"]) or unsettled!=Decimal(snap["unsettled_cash"])
                or cash-unsettled!=Decimal(snap["settled_cash"])
                or any(holdings[p["instrument_id"]] != p["quantity"] for p in snap["positions"])):
            raise ValueError(f"SAIX ledger reconciliation failed for {day}.")


if __name__ == "__main__":
    import psycopg
    from ..storage.postgres import prepare
    with psycopg.connect(**prepare(),user="saix_owner") as db:
        result = book_reference(db)
    print(f"SAIX booked: {len(result['fills'])} fills, {len(result['snapshots'])} reconciled sessions.")
