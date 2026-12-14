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
from ..market_data.price_history import DATABASE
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
        decision = _json_record({k:v for k,v in model.items()
                                 if k not in ('snapshots','capital_events','settlements','fills')})
        db.execute("""INSERT INTO paper_book.saix_run VALUES (%s,%s,%s,%s,'Benchmark 1',%s,%s,%s)
            ON CONFLICT(portfolio_id) DO NOTHING""",(portfolio,account,sleeve,entity,START,max(closes),Jsonb(decision)))
        stored, = db.execute("SELECT decision_report FROM paper_book.saix_run WHERE portfolio_id=%s",
                             (portfolio,)).fetchone()
        if stored != decision:
            raise ValueError("The booked SAIX run differs from the proposed replay. Review its input revisions.")
        for instrument,symbol,name,subtype,shares,close in members:
            register_listed_instrument(db,instrument,symbol,name,subtype)
            db.execute("INSERT INTO paper_book.saix_benchmark_member VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                       (portfolio,instrument,shares,Decimal(str(close))))
        # Stable ordering within one timestamp preserves the simulator's sell-before-buy execution.
        events = sorted(model["capital_events"] + model["fills"], key=lambda e:e["effective_at"])
        for event in events:
            if "kind" in event:
                _book_capital(db,ids,event)
                continue
            when = event["effective_at"]
            bid = book_listed_fill(db,portfolio,account,sleeve,event["instrument_id"],event["symbol"],
                                   date.fromisoformat(when[:10]),event["quantity"],event["price"],event["fee"],
                                   event["external_id"],SOURCE,price_source=event["price_source"])
            db.execute("INSERT INTO paper_book.saix_fill_detail VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                       (bid,event["order_id"],when,event["settle_on"],Jsonb(_json_record(event["fees"]))))
        for snapshot in model["snapshots"]:
            day = snapshot["date"]
            record = _json_record(snapshot)
            db.execute("INSERT INTO paper_book.saix_eod VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                       (portfolio,day,Jsonb(record)))
        report = booked_report(db)
        if report["snapshots"] != _json_record(model["snapshots"]):
            raise ValueError("Stored SAIX snapshots differ from replay.")
        _reconcile(report)
    return report


def booked_report(db):
    if db.execute("SELECT to_regclass('paper_book.saix_run')").fetchone()[0] is None:
        raise LookupError("SAIX reference book has not been imported")
    info = db.execute("""SELECT r.portfolio_id,r.account_id,r.decision_report,r.legal_entity_id,r.benchmark_id
        FROM paper_book.saix_run r JOIN paper_book.portfolio p USING(portfolio_id) WHERE p.name=%s""", (FUND,)).fetchone()
    if info is None:
        raise LookupError("SAIX reference book has not been imported")
    portfolio,account,report,entity,benchmark = info
    report.update(booked=True,legal_entity_id=entity,benchmark_id=benchmark,booking_portfolio_id=portfolio)
    report["snapshots"] = [r[0] for r in db.execute("""SELECT snapshot FROM paper_book.saix_eod
        WHERE portfolio_id=%s ORDER BY session""",(portfolio,))]
    report["capital_events"] = []
    for bid,external,kind,when,units,debt,unit_nav,requested,returned,cash in db.execute("""
        SELECT b.booking_id,b.external_id,c.kind,c.effective_at,c.fund_shares_delta,c.payable_delta,c.nav_per_share,
            c.cash_requested,c.cash_returned,coalesce(sum(a.amount),0)
        FROM paper_book.saix_capital c JOIN paper_book.booking b USING(booking_id)
        LEFT JOIN paper_book.cash_entry a USING(booking_id) WHERE b.account_id=%s
        GROUP BY b.booking_id,c.booking_id ORDER BY c.effective_at,b.booking_id""",(account,)):
        event = dict(booking_id=bid,external_id=external,kind=kind,effective_at=when.astimezone(US_EASTERN).isoformat(),
                     fund_shares_delta=units,payable_delta=debt,nav_per_share=unit_nav,cash_delta=cash)
        if requested is not None:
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
        settlements[day] += cash
        report["fills"].append(dict(booking_id=bid,external_id=external,order_id=order_id,effective_at=when.astimezone(US_EASTERN).isoformat(),
            settle_on=day,instrument_id=k,symbol=symbol,quantity=n,price=price,fee=fee,fees=parts,
            price_source=source,price_date=when.date().isoformat(),trade_cash=cash))
    cutoff=report["snapshots"][-1]["date"]
    report["settlements"] = [dict(effective_at=timestamp(d,"open"),cash_delta=c,
                                 external_id=f"SAIX:full-replication:{d}:settlement")
                             for d,c in sorted(settlements.items()) if d <= cutoff]
    return report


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
