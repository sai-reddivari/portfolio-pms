"""Book the institutional opening basket and publish sleeve and holding valuations."""
import argparse
import csv
import sqlite3
from collections import defaultdict, deque
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal as D, ROUND_HALF_UP
from pathlib import Path

import psycopg

from .booking import _begin_booking
from .corporate_actions import Action, ActionReviewRequired, load_actions
from .valuation import position_value
from .strategy import ensure_hierarchy
from .listed import book_listed_fill, ensure_listed_schema, register_listed_instrument
from ..market_data.price_history import DATABASE, trading_days
from ..security_master.setup import register
from ..storage.migrations import apply_sql
from ..storage.postgres import prepare

NAME = "Institutional Multi-Strategy"
ACCOUNT = "USD Paper Cash"
SEED = D("10000000")
DECISION = date(2026, 9, 30)
OPENING = date(2026, 10, 1)
THROUGH = date(2026, 12, 9)
CENT = D(".01")
ROOT = Path(__file__).resolve().parents[2]
TARGETS = ROOT / "workstation/research/targets.csv"
PRICES = ROOT / ".local-runtime/market-data/daily_price_data.sqlite"


def read_targets():
    with TARGETS.open(newline="") as f:
        targets = list(csv.DictReader(f))
    weights = {}
    totals = defaultdict(D)
    seen = set()
    for r in targets:
        symbol, sleeve = r["symbol"], r["sleeve"]
        if (sleeve, symbol) in seen:
            raise ValueError(f"Repeated target {sleeve}/{symbol}")
        seen.add((sleeve,symbol))
        w, sleeve_w = D(r["weight"]), D(r["sleeve_weight"])
        if not 0 < w <= 1 or not 0 < sleeve_w <= 1 or weights.setdefault(sleeve,sleeve_w) != sleeve_w:
            raise ValueError("Invalid target weight")
        totals[sleeve] += w
    if any(w != 1 for w in totals.values()) or sum(weights.values()) != 1:
        raise ValueError("Target and sleeve weights must each sum to 1")
    return targets, {s: SEED*w for s,w in weights.items()}


def has_reference(db):
    return db is not None and db.execute("SELECT to_regclass('paper_ref.security_master') IS NOT NULL").fetchone()[0]


def marks(symbols, start, end, db=None):
    grid = defaultdict(dict)
    if has_reference(db):
        # Use the same resolved mark and price basis as the GUI and preserve source attribution.
        records = db.execute("""SELECT i.provider_symbol,p.session,p.open,p.close FROM paper_ref.resolved_price p
            JOIN paper_ref.instrument i USING(instrument_id) WHERE i.provider_symbol=ANY(%s) AND p.provider='FMP'
            AND p.price_basis='AS_TRADED' AND p.session BETWEEN %s AND %s""",(list(symbols),start,end))
        for symbol, session, opening, close in records:
            grid[session][symbol] = (opening,close)
        return grid
    with closing(sqlite3.connect(PRICES.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        for sym in symbols:
            rows = db.execute("""SELECT session,open,close FROM daily_price_data
                WHERE symbol=? AND provider='FMP' AND price_basis='AS_TRADED' AND session BETWEEN ? AND ?""",
                (sym,start.isoformat(),end.isoformat()))
            for session, opening, close in rows:
                grid[date.fromisoformat(session)][sym] = (D(str(opening)),D(str(close)))
    return grid


def catalog_ids(targets,db=None):
    if has_reference(db):
        result = {}
        for item in targets:
            sym = item["symbol"]
            matches = db.execute("""SELECT instrument_id,name,instrument_subtype FROM paper_ref.security_master
                WHERE provider_symbol=%s AND reference_source='FMP' AND quote_currency='USD'""",(sym,)).fetchall()
            if len(matches)!=1 or matches[0][2]!=item["subtype"]:
                raise ValueError(f"Missing or ambiguous reference instrument {sym}")
            result[sym] = matches[0]
        return result
    with closing(sqlite3.connect(DATABASE.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        ids = {}
        for r in targets:
            rows = db.execute("""SELECT instrument_id, name, instrument_subtype FROM securities
                WHERE provider_symbol=? AND reference_source='FMP' AND currency='USD'""",(r["symbol"],)).fetchall()
            if len(rows)!=1 or rows[0][2] != r["subtype"]:
                raise ValueError(f"Missing or ambiguous security {r['symbol']}")
            ids[r["symbol"]] = rows[0]
        return ids


def fee_for(quantity, price):
    return min(price*abs(quantity)*D(".01"), max(D(1),abs(quantity)*D(".005"))).quantize(CENT,ROUND_HALF_UP)


def register_targets(targets):
    """Resolve or register a reviewed USD listing before its prices or fills are loaded."""
    with closing(sqlite3.connect(DATABASE.resolve().as_uri()+"?mode=rw",uri=True)) as catalog, catalog:
        catalog.execute("PRAGMA foreign_keys=ON")
        catalog.execute("BEGIN IMMEDIATE")
        for row in targets:
            matches = catalog.execute(
                "SELECT instrument_subtype,currency FROM securities "
                "WHERE reference_source='FMP' AND provider_symbol=?", (row["symbol"],)
            ).fetchall()
            if matches:
                if matches != [(row["subtype"], "USD")]:
                    raise ValueError(f"Review the listing identity for {row['symbol']}")
            else:
                register(catalog,"FMP",row["symbol"],row["name"],row["subtype"],"USD",
                         setup_method="PAPER_TARGET_IMPORT")


def book_opening(db):
    targets, capitals = read_targets()
    if not has_reference(db):
        register_targets(targets)
    ids = catalog_ids(targets,db)
    grid = marks(ids, DECISION, OPENING,db)
    with db.transaction():
        ensure_listed_schema(db)
        apply_sql(db,Path(__file__).with_suffix(".sql"))
        db.execute("INSERT INTO paper_book.portfolio(name) VALUES (%s) ON CONFLICT DO NOTHING",(NAME,))
        pid, = db.execute("SELECT portfolio_id FROM paper_book.portfolio WHERE name=%s",(NAME,)).fetchone()
        db.execute("""INSERT INTO paper_book.account(portfolio_id,name,currency) VALUES (%s,%s,'USD')
                      ON CONFLICT DO NOTHING""",(pid,ACCOUNT))
        aid, = db.execute("SELECT account_id FROM paper_book.account WHERE portfolio_id=%s AND name=%s FOR UPDATE",
                          (pid,ACCOUNT)).fetchone()
        sleeves = {}
        for sleeve, capital in capitals.items():
            db.execute("INSERT INTO paper_book.sleeve(portfolio_id,name) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                       (pid,sleeve))
            sid, = db.execute("SELECT sleeve_id FROM paper_book.sleeve WHERE portfolio_id=%s AND name=%s",
                              (pid,sleeve)).fetchone()
            sleeves[sleeve] = sid
            db.execute("INSERT INTO paper_book.sleeve_allocation VALUES (%s,%s) ON CONFLICT DO NOTHING",(sid,capital))
            bid,new = _begin_booking(db,pid,aid,sid,OPENING,"INSTITUTIONAL","seed:"+sleeve,
                                     {"capital_usd":str(capital)})
            if new:
                db.execute("INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES (%s,'FUNDING',%s)",
                           (bid,capital))
        ensure_hierarchy(db)
        remaining = capitals.copy()
        for r in targets:
            sleeve,sym = r["sleeve"],r["symbol"]
            instrument,name,subtype = ids[sym]
            register_listed_instrument(db,instrument,sym,name,subtype)
            previous_close = grid[DECISION][sym][1]
            price = grid[OPENING][sym][0]
            qty = int(capitals[sleeve]*D(".99")*D(r["weight"])/previous_close)
            fee = fee_for(qty,price)
            remaining[sleeve] -= qty*price + fee
            if qty<=0 or remaining[sleeve]<0:
                raise ValueError(f"Infeasible opening basket for {sleeve} at observed fills")
            book_listed_fill(db,pid,aid,sleeves[sleeve],instrument,sym,OPENING,qty,price,fee,
                             f"20261001:{sleeve}:{sym}","INSTITUTIONAL")
    return pid,aid,sleeves


class Holding:
    """Long FIFO lots retain aggregate basis through splits and partial sales."""
    def __init__(self):
        self.lots = deque()
        self.realized = D(0)

    @property
    def quantity(self):
        return sum(n for n,_ in self.lots)

    @property
    def basis(self):
        return sum((b for _,b in self.lots),D(0))

    def fill(self, quantity, price, fee):
        if quantity>0:
            self.lots.append((quantity,quantity*price+fee))
            return
        sold = -quantity
        if sold>self.quantity:
            raise ValueError("Sale exceeds long inventory")
        remaining = sold
        released = D(0)
        while remaining:
            count,basis = self.lots.popleft()
            matched = min(count,remaining)
            used = basis if matched==count else basis*matched/count
            released += used
            if matched<count:
                self.lots.appendleft((count-matched,basis-used))
            remaining -= matched
        self.realized += sold*price-fee-released


def record_action(db,pid,aid,sid,iid,day,action,phase,amount,before,after):
    key = f"{sid}:{action.action_id}:{phase}"
    detail = dict(phase=phase,symbol=action.symbol,amount=str(amount),before=str(before),after=str(after),
                  pay_date=str(action.pay_date) if action.pay_date else None)
    bid,new = _begin_booking(db,pid,aid,sid,day,"CORPORATE_ACTION",key,detail)
    if new:
        db.execute("INSERT INTO paper_book.listed_action VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                   (bid,iid,action.action_id,phase,amount,before,after,action.pay_date))
        if phase=="PAY":
            db.execute("INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES (%s,'DIVIDEND',%s)",
                       (bid,amount))


def booked_actions(db, ids, start, end):
    if not has_reference(db):
        return load_actions(ids,start,end)
    ids_by_symbol = {symbol:row[0] for symbol,row in ids.items()}
    coverage = {r[0] for r in db.execute("""SELECT instrument_id FROM paper_ref.action_coverage
       WHERE start_date<=%s AND through_date>=%s AND provider='FMP' AND instrument_id=ANY(%s)""",
       (start,end,list(ids_by_symbol.values())))}
    missing = [symbol for symbol,iid in ids_by_symbol.items() if iid not in coverage]
    if missing:
        raise ValueError(f"Missing corporate-action coverage through {end}: {', '.join(missing)}")
    events = [Action(*row) for row in db.execute("""SELECT a.action_id,i.provider_symbol,a.kind,
        a.ex_date,a.pay_date,a.dividend,a.numerator,a.denominator FROM paper_ref.corporate_action a
        JOIN paper_ref.instrument i USING(instrument_id) WHERE a.provider='FMP'
        AND instrument_id=ANY(%s) AND ex_date BETWEEN %s AND %s
        ORDER BY a.ex_date,i.provider_symbol,a.kind DESC,a.action_id""",(list(coverage),start,end))]
    split_days = {(a.symbol,a.ex_date) for a in events if a.kind=="SPLIT"}
    if any((a.symbol,a.ex_date) in split_days for a in events if a.kind=="DIVIDEND"):
        raise ActionReviewRequired("Review dividend basis on a simultaneous split")
    return events


def publish_eod(db,pid,aid,sleeves,end):
    targets, capitals = read_targets()
    ids = catalog_ids(targets,db)
    prices = marks(ids,OPENING,end,db)
    sessions = {date.fromisoformat(s) for s in trading_days(OPENING.isoformat(),end.isoformat())}
    actions = defaultdict(list)
    for a in booked_actions(db,ids,OPENING,end):
        actions[a.ex_date].append(a)
    with db.transaction():
        db.execute("SELECT account_id FROM paper_book.account WHERE account_id=%s FOR UPDATE",(aid,))
        fills = defaultdict(list)
        for sid,day,sym,q,p,fee in db.execute("""SELECT b.sleeve_id,b.event_date,f.symbol,f.quantity,f.price,f.fee
                 FROM paper_book.booking b JOIN paper_book.listed_fill f USING(booking_id)
                 WHERE b.account_id=%s AND b.event_date<=%s ORDER BY b.event_date,b.booking_id""",(aid,end)):
            if day not in sessions or sid not in sleeves.values():
                raise ValueError(f"Unexpected sleeve or session for {sym} fill on {day}")
            fills[day,sid].append((sym,q,p,fee))
        balance = {sid:capitals[s] for s,sid in sleeves.items()}
        transfers = defaultdict(D)
        for booked_day,sid,amount in db.execute("""SELECT b.event_date,b.sleeve_id,sum(c.amount)
            FROM paper_book.booking b JOIN paper_book.cash_entry c USING(booking_id)
            WHERE b.account_id=%s AND b.event_date<=%s AND c.kind='TRANSFER'
            AND b.sleeve_id=ANY(%s) GROUP BY b.event_date,b.sleeve_id""",(aid,end,list(sleeves.values()))):
            transfers[booked_day,sid] = amount
        net_transfers = defaultdict(D)
        prior_transfers = defaultdict(D)
        opening_nav = balance.copy()
        prior_nav = balance.copy()
        receivable, income = defaultdict(D), defaultdict(D)
        positions = {sid:defaultdict(Holding) for sid in sleeves.values()}
        payments = defaultdict(list)
        earned_by_position, paid_by_position = defaultdict(D), defaultdict(D)
        previous_pnl, month_pnl_base = defaultdict(D), {}
        holding_rows, sleeve_rows, performance_rows = [], [], []
        day = OPENING
        while day<=end:
            for sid, holdings in positions.items():
                movement = transfers[day,sid]
                net_transfers[sid] += movement
                balance[sid] += movement
                for a in actions[day]:
                    pos = holdings.get(a.symbol)
                    if not pos or not pos.quantity: continue
                    before = pos.quantity
                    iid = ids[a.symbol][0]
                    if a.kind=="SPLIT":
                        pos.lots = deque(a.split_lot(n,basis) for n,basis in pos.lots)
                        record_action(db,pid,aid,sid,iid,day,a,"SPLIT",D(0),before,pos.quantity)
                    else:
                        earned = a.entitlement(before)
                        earned_by_position[sid,a.symbol] += earned
                        income[sid] += earned
                        receivable[sid] += earned
                        record_action(db,pid,aid,sid,iid,day,a,"EX",earned,before,before)
                        if a.pay_date:
                            payments[a.pay_date,sid].append((a,earned,before))
                for a,amount,entitled in payments[day,sid]:
                    balance[sid] += amount
                    paid_by_position[sid,a.symbol] += amount
                    receivable[sid] -= amount
                    record_action(db,pid,aid,sid,ids[a.symbol][0],day,a,"PAY",amount,entitled,entitled)
                for sym,q,p,fee in fills[day,sid]:
                    holdings[sym].fill(q,p,fee)
                    balance[sid] -= q*p+fee
                if day not in sessions: continue
                mv = unr = realized = D(0)
                for sym,pos in holdings.items():
                    realized += pos.realized
                    close = None
                    value = D(0)
                    if pos.quantity:
                        if sym not in prices[day]:
                            raise ValueError(f"Incomplete valuation: missing {sym} close on {day}")
                        close = prices[day][sym][1]
                    value,unrealized = position_value(pos.quantity,pos.basis,close)
                    if pos.quantity:
                        holding_rows.append((sid,day,ids[sym][0],pos.quantity,pos.basis,close,value,unrealized))
                    mv += value
                    unr += unrealized
                    key = (sid,sym)
                    earned, paid = earned_by_position[key], paid_by_position[key]
                    itd = pos.realized+unrealized+earned
                    previous = previous_pnl[key]
                    month_start = month_pnl_base.setdefault((sid,sym,day.year,day.month),previous)
                    performance_rows.append((pid,aid,sid,ids[sym][0],day,pos.quantity,pos.basis,close,value,
                                             pos.realized,unrealized,earned-paid,paid,itd,itd-previous,itd-month_start))
                    previous_pnl[key] = itd
                nav = balance[sid]+mv+receivable[sid]
                if abs(nav-opening_nav[sid]-net_transfers[sid] - (realized+unr+income[sid])) > D(".000001"):
                    raise ValueError(f"P&L attribution failed for sleeve {sid} on {day}")
                sleeve_pnl = nav-prior_nav[sid]-(net_transfers[sid]-prior_transfers[sid])
                sleeve_rows.append((sid,day,balance[sid],receivable[sid],mv,nav,sleeve_pnl,realized,unr,income[sid]))
                prior_nav[sid] = nav
                prior_transfers[sid] = net_transfers[sid]
            day += timedelta(days=1)
        for sleeve,sid in sleeves.items():
            cash, = db.execute("""SELECT sum(c.amount) FROM paper_book.cash_entry c JOIN paper_book.booking b USING(booking_id)
                                WHERE b.sleeve_id=%s AND b.account_id=%s AND b.event_date<=%s""",(sid,aid,end)).fetchone()
            if balance[sid]!=cash:
                raise ValueError(f"Cash ledger failed reconciliation for {sleeve}")
        # Derived tables can be regenerated from the append-only ledger in a single transaction.
        db.execute("""DELETE FROM paper_book.position_performance_eod WHERE portfolio_id=%s AND account_id=%s
                    AND session BETWEEN %s AND %s""",(pid,aid,OPENING,end))
        for t in ("institutional_holding_eod","institutional_eod"):
            db.execute(f"DELETE FROM paper_book.{t} WHERE sleeve_id=ANY(%s) AND session BETWEEN %s AND %s",
                       (list(sleeves.values()),OPENING,end))
        with db.cursor() as cur:
            cur.executemany("""INSERT INTO paper_book.position_performance_eod VALUES
                (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",performance_rows)
            cur.executemany("INSERT INTO paper_book.institutional_eod VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",sleeve_rows)
            cur.executemany("INSERT INTO paper_book.institutional_holding_eod VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",holding_rows)
    return len(sessions)


def refresh_book(db,end):
    """Publish EOD through end, executing any staged session before replay advances past it."""
    from .strategy_proposals import EXECUTION_SESSION, book_verified
    with db.transaction():
        pid,aid,sleeves = book_opening(db)
        pending = db.execute("""SELECT EXISTS(SELECT FROM paper_book.listed_trade_proposal p
            WHERE p.portfolio_id=%s AND p.execution_session<=%s
            AND NOT EXISTS(SELECT FROM paper_book.booking b WHERE b.account_id=p.account_id
                AND b.source='INSTITUTIONAL_CSV' AND b.external_id=p.proposal_id))""",(pid,end)).fetchone()[0]
        if pending:
            # Publishing validates all official marks and corporate-action coverage. The
            # importer and its subsequent EOD replay run in the same database transaction.
            publish_eod(db,pid,aid,sleeves,EXECUTION_SESSION)
            book_verified(db)
        return pid,aid,len(sleeves),publish_eod(db,pid,aid,sleeves,end)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through",type=date.fromisoformat,default=THROUGH)
    end = parser.parse_args().through
    if not OPENING<=end:
        parser.error("Pick an end on or after inception")
    with psycopg.connect(**prepare(),user="saix_owner",autocommit=True) as db:
        pid,aid,sleeve_count,sessions = refresh_book(db,end)
    print(f"{NAME}: portfolio {pid}, account {aid}, {sleeve_count} funded sleeves, {sessions} sessions")


if __name__=="__main__":
    main()
