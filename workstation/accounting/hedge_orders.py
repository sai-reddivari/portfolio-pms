"""Institutional hedge decisions, one-time quote checks and fully funded simulated fills."""
import argparse
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path
import time

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .booking import CENT, _begin_booking, book_binary_fill
from .institutional import NAME, ACCOUNT
from ..market_data.history import process_history
from ..market_data.kalshi import NEW_YORK, read_json, request_history
from ..market_data.price_history import DATABASE
from ..retail_tickets import capture
from ..security_master.setup import register_markets
from ..storage.migrations import apply_sql
from ..storage.postgres import PRIVATE

GROUP = "institutional-20261210-kalshi-overlay"
CAP = D("250")
EXPIRES = datetime(2026, 12, 10, 16, tzinfo=NEW_YORK)
DECISION_SESSION = date(2026, 12, 9)
SOURCE = "INSTITUTIONAL_HEDGE"
ORDERS = {
    "KXFED-27JAN-T4.50": ("US Fixed Income","US Fixed Income","YES",1000,D(".04"),D("4.50"),
        "Higher nominal rates weigh on intermediate bonds. Credit-only or long-end losses can occur with an unchanged Fed target."),
    "KXGDP-27JAN28-T1.0": ("Portfolio Overlay","US Equities","NO",500,D(".09"),D("1.0"),
        "Weak advance growth can coincide with losses across sleeves. A selloff can precede a strong GDP release."),
}
SHOCKS = {
    "TLT":D("-.02"),"TIP":D("-.0075"),"IGOV":D("-.0075"),"EMB":D("-.0075"),"GLD":D(0),
    "HYG":D("-.015"),"VCSH":D("-.0025"),"FLOT":D("-.001"),
}
# The other reviewed names all receive a -1% shock in the research worksheet.
ONE_PERCENT = set("EWJ EWG EWU EWC EWA EEM EWW MSFT JPM AMZN XOM UNH CAT PG NEE LQD VCIT IEF MUB".split())
SHOCKS.update({s:D("-.01") for s in ONE_PERCENT})


def utcnow():
    return datetime.now(timezone.utc)


def fee(n,p,multiplier=D(1)):
    return (D(".07")*multiplier*n*p*(1-p)).quantize(CENT,rounding=ROUND_CEILING)


def assessments(db, pid, cutoff):
    """Keep pricing and changes to holdings separately dated. Fund NAV is last published EOD."""
    session, = db.execute("""SELECT max(session) FROM paper_book.institutional_eod e JOIN paper_book.sleeve s
        USING(sleeve_id) WHERE s.portfolio_id=%s AND session<=%s""",(pid,cutoff)).fetchone()
    if session is None:
        raise ValueError("Missing institutional EOD baseline")
    nav, = db.execute("""SELECT sum(e.nav) FROM paper_book.institutional_eod e JOIN paper_book.sleeve s
        USING(sleeve_id) WHERE s.portfolio_id=%s AND e.session=%s""",(pid,session)).fetchone()
    prices, quantities = {}, {}
    for sym,q,px in db.execute("""SELECT i.symbol,sum(h.quantity),h.close FROM paper_book.institutional_holding_eod h
        JOIN paper_book.sleeve s USING(sleeve_id) JOIN paper_book.listed_instrument i USING(instrument_id)
        WHERE s.portfolio_id=%s AND h.session=%s GROUP BY i.symbol,h.close""",(pid,session)):
        prices[sym], quantities[sym] = px, q
    for sym,q in db.execute("""SELECT f.symbol,sum(f.quantity) FROM paper_book.listed_fill f JOIN paper_book.booking b
        USING(booking_id) WHERE b.portfolio_id=%s AND b.event_date>%s AND b.event_date<=%s GROUP BY f.symbol""",
        (pid,session,cutoff)):
        if sym not in quantities:
            if sym not in SHOCKS:
                raise ValueError(f"Unreviewed risk for {sym}")
            found=db.execute("""SELECT p.close FROM paper_ref.daily_price_data p JOIN paper_ref.instrument i USING(instrument_id)
                WHERE i.provider_symbol=%s AND p.session=%s AND p.price_basis='AS_TRADED' AND p.provider='FMP'""",
                (sym,session)).fetchone()
            if not found:
                raise ValueError(f"No last-close stress price for {sym}")
            prices[sym],quantities[sym]=found[0],D(0)
        quantities[sym] += q
    if set(quantities)-SHOCKS.keys():
        raise ValueError("Unreviewed underlying holdings for stress")
    terms = {s:{"quantity":str(q),"close":str(prices[s]),"shock":str(SHOCKS[s])}
             for s,q in sorted(quantities.items())}
    stress=sum(q*prices[s]*SHOCKS[s] for s,q in quantities.items())
    return dict(price_date=session.isoformat(), holdings_through=cutoff.isoformat(), fund_nav=str(nav),
                source="Published EOD holdings and marks, plus later committed stock quantities through cutoff",
                assumptions="One-session hypothetical shocks at last close, cash and receivables flat; terminal binary payouts modeled separately.",
                stress_pnl=str(stress.quantize(CENT)),terms=terms)


def ticket_risk(base,ticker,n,p,multiplier=D(1)):
    f=fee(n,p,multiplier)
    debit=n*p+f
    nav=D(base["fund_nav"])
    stress=D(base["stress_pnl"])
    payoff=n-debit
    return {**base, "max_loss":str(debit),"max_loss_nav_bp":str((10000*debit/nav).quantize(D(".0001"))),
            "taker_fee":str(f),"net_if_win":str(payoff),"net_if_miss":str(-debit),
            "stress_plus_win":str(stress+payoff),"stress_plus_miss":str(stress-debit),
            "stress_offset_pct":str((payoff/abs(stress)*100).quantize(D(".0001"))) if stress else None,
            "residual_risk":ORDERS[ticker][-1]}


def stage(db):
    with db.transaction():
        apply_sql(db,Path(__file__).with_suffix(".sql"))
        pid,aid=db.execute("""SELECT p.portfolio_id,a.account_id FROM paper_book.portfolio p JOIN paper_book.account a USING(portfolio_id)
            WHERE p.name=%s AND a.name=%s AND a.currency='USD'""",(NAME,ACCOUNT)).fetchone()
        base = assessments(db,pid,DECISION_SESSION)
        for ticker,(strategy,funding,side,n,limit,strike,risk) in ORDERS.items():
            sid,src=[db.execute("""SELECT sleeve_id FROM paper_book.strategy_directory WHERE portfolio_id=%s AND strategy=%s
                AND sub_strategy=%s""",(pid,name,leaf)).fetchone()[0] for name,leaf in ((strategy,'Hedge'),(funding,'Core'))]
            ident=GROUP+":"+ticker
            data=(pid,aid,sid,src,ticker,side,n,limit,GROUP,CAP,EXPIRES)
            row=db.execute("""SELECT portfolio_id,account_id,sleeve_id,funding_sleeve_id,ticker,side,quantity,limit_price,
                group_id,group_budget,expires_at FROM paper_book.hedge_ticket WHERE ticket_id=%s""",(ident,)).fetchone()
            if row is None:
                db.execute("""INSERT INTO paper_book.hedge_ticket
                    (ticket_id,portfolio_id,account_id,sleeve_id,funding_sleeve_id,ticker,side,quantity,limit_price,group_id,
                     group_budget,expires_at,assessment) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (ident,*data,Jsonb(ticket_risk(base,ticker,n,limit))))
            elif row!=data:
                raise ValueError("Conflicting paper instruction "+ident)


def evaluate(t,e):
    m=e['market']
    offer=e['no_bid'] if t['side']=='YES' else e['yes_bid']
    stamp=datetime.fromisoformat(e['observed_at'])
    status=e['exchange_status']
    individual=[s for s in status.get('exchange_index_statuses',[]) if s['exchange_index']==m.get('exchange_index',0)]
    if not status['trading_active'] or (individual and not individual[0]['trading_active']):
        return None,'Venue paused at the quote'
    if (m['ticker']!=t['ticker'] or m['event_ticker']!=t['ticker'].rsplit('-',1)[0] or
        m['strike_type']!='greater' or D(str(m['floor_strike']))!=ORDERS[t['ticker']][5] or
        m['status']!='active' or not datetime.fromisoformat(m['open_time']) <=stamp<datetime.fromisoformat(m['close_time'])):
        return None,'Market terms, status or hours inconsistent with authorization'
    if stamp<t['decision_at'] or stamp>=t['expires_at']:
        return None,'Quote outside authorized window'
    if e['yes_bid'] and e['no_bid'] and D(e['yes_bid'][0])+D(e['no_bid'][0])>1:
        return None,'Crossed quote'
    if not offer:
        return None,'No offer for requested outcome'
    p=1-D(offer[0])
    if not 0<p<=t['limit_price']:
        return None,f'Offer {p} outside limit {t["limit_price"]}'
    if D(offer[1])<t['quantity']:
        return None,f'Offered depth {offer[1]} below full quantity {t["quantity"]}'
    if e['fee_type'] not in ('quadratic','quadratic_with_maker_fees') or D(str(e['fee_multiplier']))!=1:
        return None,'Fee convention differs from the authorized scenario'
    waiver=m.get('fee_waiver_expiration_time')
    multiplier=D(0) if waiver and datetime.fromisoformat(waiver)>stamp else D(1)
    return (p,fee(t['quantity'],p,multiplier),multiplier),None


def attribution(db,t,debit,day):
    """Move exactly the cost between allocation IDs in the same USD investment account."""
    pid,aid=t['portfolio_id'],t['account_id']
    db.execute("SELECT account_id FROM paper_book.account WHERE portfolio_id=%s AND account_id=%s FOR UPDATE",(pid,aid))
    cash=db.execute("""SELECT coalesce(sum(c.amount),0) FROM paper_book.cash_entry c JOIN paper_book.booking b USING(booking_id)
        WHERE b.portfolio_id=%s AND b.account_id=%s AND b.sleeve_id=%s AND b.event_date<=%s""",
        (pid,aid,t['funding_sleeve_id'],day)).fetchone()[0]
    if cash<debit:
        raise ValueError("Insufficient funded cash in source Core sleeve")
    legs=[]
    for leaf,amount,leg in ((t['funding_sleeve_id'],-debit,'out'),(t['sleeve_id'],debit,'in')):
        receipt,new=_begin_booking(db,pid,aid,leaf,day,SOURCE,t['ticket_id']+':'+leg,
            dict(ticket=t['ticket_id'],amount=str(amount),from_sleeve=t['funding_sleeve_id'],to_sleeve=t['sleeve_id']))
        if new:
            db.execute("INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES(%s,'TRANSFER',%s)",(receipt,amount))
        legs.append(receipt)
    return legs


def book(db,t,e,economics,database):
    """Requires an enclosing transaction with the ticket row locked."""
    p,f,multiplier=economics
    n=t['quantity']
    debit=n*p+f
    # Serialize the cap and the allocation even in separate processes running different tickets.
    db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(t['group_id'],))
    spent=db.execute("SELECT coalesce(sum(booked_cost),0) FROM paper_book.hedge_ticket WHERE group_id=%s",(t['group_id'],)).fetchone()[0]
    if spent+debit>t['group_budget']:
        raise ValueError("Group premium and fee cap exceeded")
    m=dict(e['market'],series_ticker=e['series_ticker'])
    iid=register_markets([m],database)[t['ticker']]
    timestamp=datetime.fromisoformat(e['observed_at'])
    day=timestamp.astimezone(NEW_YORK).date()
    db.execute("""INSERT INTO paper_market.instrument VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (instrument_id) DO NOTHING""",(iid,m['ticker'],m['series_ticker'],m['event_ticker'],m['title'],
        m['rules_primary'],m['open_time'],m['close_time'],D(m['notional_value_dollars'])))
    if db.execute("SELECT ticker FROM paper_market.instrument WHERE instrument_id=%s",(iid,)).fetchone()!=(m['ticker'],):
        raise ValueError("Instrument ID conflict")
    out_id,in_id=attribution(db,t,debit,day)
    booking=book_binary_fill(db,t['portfolio_id'],t['account_id'],t['sleeve_id'],iid,t['ticker'],day,
                             'BUY',t['side'],n,p,f,t['ticket_id'],'KALSHI_OBSERVED_ORDERBOOK',SOURCE)
    db.execute("""INSERT INTO paper_market.binary_quote(instrument_id,observed_at,yes_bid,yes_ask) VALUES (%s,%s,%s,%s)
        ON CONFLICT DO NOTHING""",(iid,timestamp,D(e['yes_bid'][0]) if e['yes_bid'] else None,
        1-D(e['no_bid'][0]) if e['no_bid'] else None))
    if datetime.fromisoformat(m['open_time']).astimezone(NEW_YORK).date()<day:
        request_history(db,iid,day-timedelta(days=1))
    risk=ticket_risk(assessments(db,t['portfolio_id'],day),t['ticker'],n,p,multiplier)
    db.execute("""UPDATE paper_book.hedge_ticket SET state='BOOKED',reason=NULL,booked_cost=%s,booking_id=%s,
        funding_out_id=%s,funding_in_id=%s,evidence=evidence || %s::jsonb WHERE ticket_id=%s""",
        (debit,booking,out_id,in_id,Jsonb(dict(at_execution=risk)),t['ticket_id']))


def observe(db,ticket_id,database=DATABASE):
    """A committed observation claim prevents a process restart from silently re-pricing a ticket."""
    db.execute('SELECT pg_advisory_lock(hashtextextended(%s,0))',(ticket_id,))
    try:
        with db.transaction(), db.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM paper_book.hedge_ticket WHERE ticket_id=%s FOR UPDATE",(ticket_id,))
            t=cur.fetchone()
            if t['state']=='OBSERVING':
                db.execute("UPDATE paper_book.hedge_ticket SET state='REVIEW', reason='Interrupted during one-time observation' WHERE ticket_id=%s",(ticket_id,))
                return
            if t['state']=='WAITING':
                db.execute("UPDATE paper_book.hedge_ticket SET state='OBSERVING' WHERE ticket_id=%s",(ticket_id,))
            elif t['state']!='CAPTURED':
                return
        if t['state']=='WAITING':
            try:
                e=capture(dict(product='BINARY',ticker=t['ticker']))
            except Exception as ex:
                db.execute("UPDATE paper_book.hedge_ticket SET state='REVIEW',reason=%s WHERE ticket_id=%s",
                           ('One-time quote could not be verified: '+str(ex),ticket_id))
                return
            db.execute("""UPDATE paper_book.hedge_ticket SET state='CAPTURED',observed_at=%s,evidence=%s
                WHERE ticket_id=%s""",(e['observed_at'],Jsonb(e),ticket_id))
        else:
            e=t['evidence']
        with db.transaction():
            economics,reason=evaluate(t,e)
            if economics is None:
                db.execute("UPDATE paper_book.hedge_ticket SET state='UNFILLED',reason=%s WHERE ticket_id=%s",(reason,ticket_id))
                return
            try:
                with db.transaction():
                    book(db,t,e,economics,database)
            except Exception as ex:
                db.execute("UPDATE paper_book.hedge_ticket SET state='REVIEW',reason=%s WHERE ticket_id=%s",
                           ('Captured paper quote; ledger rejected: '+str(ex),ticket_id))
    finally:
        db.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))',(ticket_id,))


def reassess(db):
    """Call after the approved TLT/HYG opening batch posts to preserve the revised stress and its sources."""
    with db.transaction():
        fills=list(db.execute("""SELECT b.booking_id,b.event_date FROM paper_book.listed_trade_proposal q
            JOIN paper_book.booking b ON (b.account_id=q.account_id AND b.external_id=q.proposal_id)
            JOIN paper_book.listed_fill USING(booking_id)
            WHERE q.execution_session=%s AND q.symbol=ANY(%s) ORDER BY b.booking_id""",
            (date(2026,12,10),['HYG','TLT'])))
        if len(fills)!=2:
            return False
        cutoff=max(d for _,d in fills)
        latest=max(b for b,_ in fills)
        for key,pid,sym,n,limit,booking,cost in db.execute("""SELECT ticket_id,portfolio_id,ticker,quantity,
            limit_price,booking_id,booked_cost FROM paper_book.hedge_ticket WHERE group_id=%s""",(GROUP,)):
            if booking:
                px,actual_fee=db.execute("SELECT price,fee FROM paper_book.binary_fill WHERE booking_id=%s",(booking,)).fetchone()
            else:
                px,actual_fee=limit,None
            risk=ticket_risk(assessments(db,pid,cutoff),sym,n,px,D(0) if actual_fee==0 else D(1))
            risk.update(source_closeout_booking_ids=[k for k,_ in fills],hedge_booked_cost=str(cost) if cost else None)
            db.execute("""INSERT INTO paper_book.hedge_reassessment(ticket_id,source_booking_id,assessment)
                VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""",(key,latest,Jsonb(risk)))
        return True


def write_receipt(db, destination):
    if destination is None:
        return
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT t.ticket_id,d.portfolio,d.strategy,d.sub_strategy,t.ticker,t.side,t.quantity,t.limit_price,
            t.group_budget,t.state,t.reason,t.decision_at,t.observed_at,t.booking_id,t.booked_cost,t.funding_out_id,
            t.funding_in_id,t.assessment,t.evidence FROM paper_book.hedge_ticket t JOIN paper_book.strategy_directory d
            USING(portfolio_id,sleeve_id) WHERE t.group_id=%s ORDER BY t.ticket_id""",(GROUP,))
        rows=cur.fetchall()
    destination.parent.mkdir(parents=True,exist_ok=True)
    temporary=destination.with_suffix('.tmp')
    temporary.write_text(json.dumps(dict(as_of=utcnow(),tickets=rows),default=str,indent=2))
    temporary.replace(destination)


def run(db,wait=False,receipt=None):
    stage(db)
    write_receipt(db,receipt)
    print('Authorized paper hedge queue',GROUP,flush=True)
    while True:
        pending=db.execute("""SELECT ticket_id,state FROM paper_book.hedge_ticket
            WHERE group_id=%s AND state IN ('WAITING','OBSERVING','CAPTURED') ORDER BY ticket_id""",(GROUP,)).fetchall()
        if not pending:
            break
        if utcnow()>=EXPIRES:
            db.execute("""UPDATE paper_book.hedge_ticket SET state='EXPIRED',reason='Authorization window ended'
                WHERE group_id=%s AND state='WAITING'""",(GROUP,))
        try:
            active=read_json('/exchange/status')['trading_active']
        except OSError as ex:
            active=False
            print('Status unavailable, retaining pending instructions:',ex,flush=True)
        for key,state in pending:
            if state!='WAITING' or (active and utcnow()<EXPIRES):
                observe(db,key)
                write_receipt(db,receipt)
        if not wait:
            break
        if not active:
            time.sleep(15)
    reassess(db)
    write_receipt(db,receipt)
    if db.execute("SELECT 1 FROM paper_book.hedge_ticket WHERE group_id=%s AND state='BOOKED' LIMIT 1",(GROUP,)).fetchone():
        for warning in process_history(db):
            print("Retryable price-history warning:",warning,flush=True)
    for row in db.execute("""SELECT ticker,side,quantity,limit_price,state,booking_id,booked_cost,reason
        FROM paper_book.hedge_ticket WHERE group_id=%s ORDER BY ticket_id""",(GROUP,)):
        print(*row,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wait',action='store_true',help='wait for the first tradable book on this decision date')
    parser.add_argument('--receipt',type=Path,help='write a dated local JSON ticket receipt')
    parser.add_argument('--reassess',action='store_true',help='save a new assessment after the core trades have posted')
    args=parser.parse_args()
    with psycopg.connect(host=str(PRIVATE),dbname='postgres',user='saix_owner',autocommit=True) as conn:
        if args.reassess:
            print('Reassessed' if reassess(conn) else 'Waiting for both approved core fills')
        else:
            run(conn,args.wait,args.receipt)
