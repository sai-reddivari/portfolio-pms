"""Observe each authorized paper ticket once after the venue reopens and book verified executions."""
import argparse
import json
import re
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from .accounting.booking import CENT, _ensure_retail_book, book_binary_fill
from .market_data.history import process_history
from .market_data.kalshi import NEW_YORK, read_json, request_history
from .market_data.price_history import DATABASE
from .security_master.setup import register_markets
from .storage.migrations import apply_sql
from .storage.postgres import PRIVATE

D = Decimal
SOURCE = 'KALSHI_PAPER_DEPTH'
MIGRATION = Path(__file__).with_name('accounting') / 'retail_tickets.sql'


def now():
    return datetime.now(timezone.utc)


def venue(product):
    return '/margin' if product == 'PERP' else ''


def check_ticket(t):
    if not re.fullmatch(r'[A-Za-z0-9._-]+', t['id']) or not re.fullmatch(r'[A-Z0-9.-]+', t['ticker']):
        raise ValueError('Invalid ticket identity')
    sides = {'BINARY':('YES','NO'), 'PERP':('LONG','SHORT')}
    if t['side'] not in sides[t['product']] or not D(t['budget_usd']).is_finite() or D(t['budget_usd']) <= 0:
        raise ValueError('Invalid paper side or cash budget')
    if t['product']=='PERP' and (not D(t['leverage']).is_finite() or D(t['leverage']) < 1):
        raise ValueError('Missing target leverage')


def top(levels, highest):
    valid = [(D(p),D(q)) for p,q in levels if D(q)>0]
    if not valid:
        return None
    price = (max if highest else min)(p for p,q in valid)
    return [str(price),str(sum(q for p,q in valid if p==price))]


def capture(t):
    """All provider calls are public GET requests. Order book quotes are native dollar prices."""
    prefix = venue(t['product'])
    path = prefix+'/markets/'+t['ticker']
    m = read_json(path)['market']
    if m['ticker'] != t['ticker']:
        raise ValueError('Provider returned a different market')
    evidence = {'market':m}
    if t['product']=='BINARY':
        if m['market_type']!='binary' or D(m['notional_value_dollars'])!=1 or m.get('is_provisional'):
            raise ValueError('Market is not a standard non-provisional dollar binary')
        event=read_json('/events/'+m['event_ticker'])['event']
        if event['event_ticker'] != m['event_ticker']:
            raise ValueError('Provider event mismatch')
        series=read_json('/series/'+event['series_ticker'])['series']
        if series['ticker']!=event['series_ticker']:
            raise ValueError('Provider series mismatch')
        evidence.update(series_ticker=series['ticker'],fee_type=event.get('fee_type_override') or series['fee_type'],
                        fee_multiplier=event.get('fee_multiplier_override') if event.get('fee_multiplier_override') is not None
                        else series['fee_multiplier'])
        raw=read_json(path+'/orderbook',dict(depth=1))['orderbook_fp']
        observed=now()
        evidence.update(yes_bid=top(raw['yes_dollars'],True), no_bid=top(raw['no_dollars'],True))
    else:
        risk=read_json('/margin/risk_parameters')
        funding=read_json('/margin/funding_rates/estimate',dict(ticker=t['ticker']))
        evidence['funding_due_at']=funding.get('next_funding_time') if funding.get('market_ticker')==t['ticker'] else None
        evidence['initial_margin_multiplier']=risk['initial_margin_multiplier'].get(t['ticker'])
        evidence['liquidation_margin_ratio_threshold']=risk['liquidation_margin_ratio_threshold']
        raw=read_json(path+'/orderbook',dict(depth=1))['orderbook']
        observed=now()
        evidence.update(bid=top(raw['bids'],True),ask=top(raw['asks'],False))
    evidence.update(observed_at=observed.isoformat(),exchange_status=read_json(prefix+'/exchange/status'))
    return evidence


def price_binary(ticket, e):
    m=e['market']
    if not e['exchange_status']['trading_active'] or m['status']!='active':
        return None,'Trading paused or market inactive'
    if datetime.fromisoformat(m['close_time'])<=datetime.fromisoformat(e['observed_at']):
        return None,'Market has closed'
    if e['fee_type'] not in ('quadratic','quadratic_with_maker_fees') or D(str(e['fee_multiplier']))<0:
        return None,'Unverified taker-fee convention'
    yes,no=e['yes_bid'],e['no_bid']
    if yes and no and D(yes[0])+D(no[0])>1:
        return None,'Crossed book'
    offer=no if ticket['side']=='YES' else yes
    if offer is None:
        return None,'No native offer'
    price=1-D(offer[0])
    if not 0 < price < 1:
        return None,'No usable price within the binary payout bounds'
    fee_unit=D('.07')*D(str(e['fee_multiplier']))*price*(1-price)
    budget=D(ticket['budget_usd'])
    qty=int(min(D(offer[1]),budget/(price+fee_unit)))
    while qty>0:
        fee=(qty*fee_unit).quantize(CENT,rounding=ROUND_CEILING)
        if qty*price+fee<=budget:
            return (qty,price,fee),''
        qty-=1
    return None,'Whole-contract depth or budget exhausted'


def store_quote(db,t):
    try:
        evidence=capture(t)
        observed=datetime.fromisoformat(evidence['observed_at'])
        state,reason='CAPTURED',None
    except Exception as ex:
        observed=now()
        state,reason='UNFILLED',f'Quote attempt failed: {ex}'
        evidence={'observed_at':observed.isoformat()}
    db.execute("""UPDATE paper_book.paper_ticket_attempt SET outcome=%s,observed_at=%s,evidence=%s,reason=%s
                  WHERE ticket_id=%s AND outcome='OBSERVING'""",(state,observed,Jsonb(evidence),reason,t['id']))


def book_captured(db,scope,t,e,database):
    from .accounting.strategy import retail_sleeve
    pid,aid,_=scope
    sid=retail_sleeve(db,pid,t['ticker'],t['product'])
    scope=(pid,aid,sid)
    if t['product']=='PERP':
        from .accounting.perp_open import book_captured_perp
        return book_captured_perp(db,scope,t,e,database)
    fill,reason=price_binary(t,e)
    if fill is None:
        return 'UNFILLED',reason,None
    qty,price,fee=fill
    market=dict(e['market'],series_ticker=e['series_ticker'])
    iid=register_markets([market],database)[t['ticker']]
    db.execute("""INSERT INTO paper_market.instrument
        (instrument_id,ticker,series_ticker,event_ticker,title,rules,opens_at,closes_at,payout_usd)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1) ON CONFLICT (instrument_id) DO NOTHING""",
        (iid,t['ticker'],market['series_ticker'],market['event_ticker'],market['title'],
         market['rules_primary'],market['open_time'],market['close_time']))
    day=datetime.fromisoformat(e['observed_at']).astimezone(NEW_YORK).date()
    bid=book_binary_fill(db,pid,aid,sid,iid,t['ticker'],day,'BUY',t['side'],qty,price,fee,
                         t['id'],'KALSHI_OBSERVED_ORDERBOOK',SOURCE)
    bid_px=D(e['yes_bid'][0]) if e['yes_bid'] else None
    ask_px=1-D(e['no_bid'][0]) if e['no_bid'] else None
    db.execute('INSERT INTO paper_market.binary_quote VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING',
               (iid,e['observed_at'],bid_px,ask_px))
    if datetime.fromisoformat(market['open_time']).astimezone(NEW_YORK).date()<day:
        request_history(db,iid,day-timedelta(days=1))
    return 'BOOKED',None,bid


def run_one(db,scope,t,database):
    # The persistent claim predates the quote. A crash during a request cannot cause a second quote attempt.
    db.execute('SELECT pg_advisory_lock(hashtextextended(%s,0))',(t['id'],))
    try:
        with db.transaction():
            saved=db.execute('SELECT request,outcome FROM paper_book.paper_ticket_attempt WHERE ticket_id=%s',(t['id'],)).fetchone()
            if saved and saved[0]!=t:
                raise ValueError('Conflicting ticket ID '+t['id'])
            if not saved:
                db.execute("""INSERT INTO paper_book.paper_ticket_attempt (ticket_id,portfolio_id,instrument_ticker,request,
                    outcome,observed_at,evidence) VALUES(%s,%s,%s,%s,'OBSERVING',clock_timestamp(),'{}')""",
                    (t['id'],scope[0],t['ticker'],Jsonb(t)))
            elif saved[1]=='OBSERVING':
                db.execute("""UPDATE paper_book.paper_ticket_attempt SET outcome='PENDING',
                    reason='Check interrupted before quote persisted; explicit reauthorization required' WHERE ticket_id=%s""",(t['id'],))
        if not saved:
            store_quote(db,t)
    finally:
        db.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))',(t['id'],))
    # Keep the exact one-off quote independently from a failed booking. A restart reuses that observation.
    with db.transaction():
        record=db.execute('SELECT outcome,evidence,reason,booking_id FROM paper_book.paper_ticket_attempt WHERE ticket_id=%s FOR UPDATE',
                          (t['id'],)).fetchone()
        if record[0]!='CAPTURED':
            return record[0],record[2],record[3]
        try:
            with db.transaction():
                state,reason,bid=book_captured(db,scope,t,record[1],database)
        except Exception as ex:
            state,reason,bid='PENDING',str(ex),None
        db.execute('UPDATE paper_book.paper_ticket_attempt SET outcome=%s,reason=%s,booking_id=%s WHERE ticket_id=%s',
                   (state,reason,bid,t['id']))
        return state,reason,bid


def run(path, through, receipt=None):
    tickets=json.loads(path.read_text())
    for t in tickets:
        check_ticket(t)
    if len({t['id'] for t in tickets})!=len(tickets):
        raise ValueError('Duplicate ticket identity')
    with psycopg.connect(host=str(PRIVATE),dbname='postgres',user='saix_owner',autocommit=True) as db:
        with db.transaction():
            apply_sql(db,MIGRATION)
            scope=_ensure_retail_book(db)
        waiting=list(tickets)
        last_print=None
        while waiting and now()<through:
            by_product={}
            for t in waiting:
                by_product.setdefault(t['product'],[]).append(t)
            for product,group in by_product.items():
                try:
                    status=read_json(venue(product)+'/exchange/status')
                except OSError as ex:
                    print('Status unavailable',ex,flush=True)
                    continue
                if not status['trading_active']:
                    continue
                for t in group:
                    if now()>=through: break
                    state,reason,bid=run_one(db,scope,t,DATABASE)
                    print(now().isoformat(),t['ticker'],state,reason or '',bid or '',flush=True)
                    waiting.remove(t)
            if waiting:
                if last_print is None or now()-last_print>timedelta(minutes=5):
                    print(now().isoformat(),'Monitoring venue status for',len(waiting),'tickets',flush=True)
                    last_print=now()
                time.sleep(15)
        if waiting:
            print('Authorized date expired before reopening', [t['ticker'] for t in waiting],flush=True)
        else:
            if receipt:
                rows=db.execute('''SELECT ticket_id,outcome,observed_at,reason,booking_id,request,evidence
                    FROM paper_book.paper_ticket_attempt WHERE ticket_id=ANY(%s) ORDER BY observed_at''',([t['id'] for t in tickets],)).fetchall()
                items=[]
                for key,state,at,reason,bid,request,evidence in rows:
                    economics=None
                    if bid is not None:
                        source='binary_fill' if request['product']=='BINARY' else 'perp_fill'
                        economics=db.execute('SELECT to_jsonb(f) FROM paper_book.'+source+' f WHERE booking_id=%s',(bid,)).fetchone()[0]
                    items.append(dict(ticket_id=key,outcome=state,observed_at=at,reason=reason,booking_id=bid,
                                      instruction=request,quote=evidence,fill=economics))
                with receipt.with_suffix('.tmp').open('w') as f:
                    json.dump(dict(completed_at=now(),tickets=items),f,default=str,indent=2)
                receipt.with_suffix('.tmp').replace(receipt)
            warnings=process_history(db)
            print('History import',warnings,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tickets',type=Path)
    parser.add_argument('--through',required=True,type=datetime.fromisoformat)
    parser.add_argument('--receipt',type=Path)
    args=parser.parse_args()
    if args.through.tzinfo is None:
        parser.error('Provide the terminal time with UTC offset')
    run(args.tickets,args.through,args.receipt)
