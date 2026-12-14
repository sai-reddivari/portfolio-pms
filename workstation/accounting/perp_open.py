"""Open isolated, fully collateralized-to-target paper perp tickets from public venue evidence."""
from contextlib import closing
from datetime import datetime
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
import sqlite3

from .booking import _begin_booking
from ..market_data.kalshi import NEW_YORK
from ..security_master.setup import register

# Tier 0 exchange fee paid through an FCM, as filed October 2026. Personal broker add-ons are unknown.
FEE_SOURCE = '2026-10 Kalshi FCM tier-0 exchange schedule, modeled pass-through; cent-ceiling; no broker add-ons'
FEE_URL = 'https://www.cftc.gov/filings/orgrules/rules10182634487.pdf'
FEES = {'Indices':D('.000072'),'Crypto':D('.0012'),'Equities':D(0)}
SUBTYPE = {'Indices':'KALSHI_INDEX_PERPETUAL','Crypto':'KALSHI_CRYPTO_PERPETUAL','Equities':'KALSHI_EQUITY_PERPETUAL'}
CENT=D('.01')
ACCOUNT='Paper Isolated Margin'


def ceil_cent(value):
    return value.quantize(CENT,rounding=ROUND_CEILING)


def price_perp(t,e):
    m=e['market']
    observed=datetime.fromisoformat(e['observed_at'])
    # The margin API explicitly returns schedule=null for continuously traded markets.
    # A missing field is incomplete evidence; an explicit closed schedule overrides asset hours.
    if 'schedule' not in m:
        return None,'PENDING','Missing perpetual schedule evidence'
    schedule=m['schedule']
    if (not e['exchange_status']['trading_active'] or m['status']!='active'
            or (schedule is not None and not schedule.get('is_open')) or m.get('halt_sources')):
        return None,'UNFILLED','Perpetual venue or contract closed/halted'
    bid,ask=e['bid'],e['ask']
    if not bid or not ask or not 0<D(bid[0])<=D(ask[0]):
        return None,'UNFILLED','Missing or crossed perpetual order book'
    is_long=t['side']=='LONG'
    level=ask if is_long else bid
    price,size=map(D,level)
    step=D(m['minimum_quantity']) if m['fractional_trading_enabled'] else D(1)
    if step<=0 or m['asset_class'] not in FEES or D(m['contract_size'])<=0 or D(m['underlying_multiplier'])<=0:
        return None,'PENDING','Unverified fee schedule or contract specifications'
    target=D(t['leverage'])
    budget=D(t['budget_usd'])
    if budget*target>1000:
        return None,'PENDING','This opening policy supports the verified $1,000 public risk bracket'
    estimate=m.get('long_leverage_estimates' if is_long else 'short_leverage_estimates') or {}
    lev_est=D(str(estimate.get('1000') or 0))
    im_mult=D(str(e.get('initial_margin_multiplier') or 0))
    if lev_est<=0 or im_mult<1 or not e.get('funding_due_at'):
        return None,'PENDING','Missing initial/maintenance risk parameter or next funding time'
    funding_due=datetime.fromisoformat(e['funding_due_at'])
    if funding_due<=observed:
        return None,'PENDING','Venue supplied an invalid next funding time'
    rate=FEES[m['asset_class']]
    qty=min(size,budget/(price*(1/target+rate)))
    qty=(qty/step).to_integral_value(rounding=ROUND_FLOOR)*step
    while qty>0:
        notional=qty*price
        collateral=ceil_cent(notional/target)
        fee=ceil_cent(notional*rate)
        if collateral+fee<=budget: break
        qty-=step
    if qty<=0:
        return None,'UNFILLED','Available depth/budget below smallest allowed contract unit'
    # Apply the published initial multiplier to the reciprocal side-specific leverage estimate
    # as a conservative paper requirement. Public estimates need not match an actual account.
    maintenance=ceil_cent(notional/lev_est)
    initial=ceil_cent(im_mult*notional/lev_est)
    if collateral<initial:
        return None,'UNFILLED','Requested leverage exceeds estimated public margin allowance'
    return dict(signed_quantity=qty if is_long else -qty,price=price,fee=fee,posted_collateral=collateral,
                estimated_initial_margin=initial,estimated_maintenance_margin=maintenance,fee_rate=rate,
                mark=(D(bid[0])+D(ask[0]))/2),'BOOKED',None


def register_perp(database,market):
    subtype=SUBTYPE[market['asset_class']]
    with closing(sqlite3.connect(database)) as master, master:
        master.execute('PRAGMA foreign_keys=ON')
        master.execute('BEGIN IMMEDIATE')
        master.execute('INSERT INTO instrument_classes(instrument_subtype,instrument_type) VALUES (?,?) ON CONFLICT DO NOTHING',
                       (subtype,'FUTURE'))
        if master.execute('SELECT instrument_type FROM instrument_classes WHERE instrument_subtype=?',(subtype,)).fetchone()!=('FUTURE',):
            raise ValueError('Existing perpetual classification conflicts')
        return register(master,'KALSHI',market['ticker'],market['title'],subtype,'USD',exchange='KALSHI',setup_method='PROVIDER_IMPORT')


def book_captured_perp(db,scope,t,e,database):
    fill,state,reason=price_perp(t,e)
    if fill is None:
        return state,reason,None
    pid,cash_account,sid=scope
    m=e['market']
    iid=register_perp(database,m)
    instant=datetime.fromisoformat(e['observed_at'])
    day=instant.astimezone(NEW_YORK).date()
    db.execute('INSERT INTO paper_book.account(portfolio_id,name,currency) VALUES(%s,%s,\'USD\') ON CONFLICT DO NOTHING',(pid,ACCOUNT))
    margin_account=db.execute('SELECT account_id FROM paper_book.account WHERE portfolio_id=%s AND name=%s',(pid,ACCOUNT)).fetchone()[0]
    request={'paper_ticket':t['id'],'cash':str(fill['posted_collateral']+fill['fee']),'to_account':margin_account}
    source='KALSHI_PAPER_DEPTH'
    transfer,new=_begin_booking(db,pid,cash_account,sid,day,source,t['id']+'/cash-out',request)
    bid,new_fill=_begin_booking(db,pid,margin_account,sid,day,source,t['id'],dict(t,execution=str(fill['price']),observed_at=e['observed_at']))
    if new!=new_fill: raise ValueError('Incomplete margin funding transfer')
    if not new: return 'BOOKED',None,bid
    cash=db.execute('''SELECT coalesce(sum(c.amount),0) FROM paper_book.cash_entry c JOIN paper_book.booking b USING(booking_id)
                       WHERE b.account_id=%s''',(cash_account,)).fetchone()[0]
    delta=fill['posted_collateral']+fill['fee']
    if delta>cash:
        raise ValueError('Insufficient available cash to fund margin plus fees')
    # At inception only collateral changes accounts. Futures notional is exposure, never a paid premium or NAV asset.
    with db.cursor() as cur:
        cur.executemany('INSERT INTO paper_book.cash_entry(booking_id,kind,amount) VALUES (%s,%s,%s)',
                        [(transfer,'TRANSFER',-delta),(bid,'TRANSFER',delta),(bid,'FEE',-fill['fee'])])
    cols=('signed_quantity','price','fee','posted_collateral','estimated_initial_margin','estimated_maintenance_margin','fee_rate')
    db.execute('''INSERT INTO paper_book.perp_fill (booking_id,instrument_id,ticker,signed_quantity,price,fee,
        posted_collateral,estimated_initial_margin,estimated_maintenance_margin,fee_rate,target_leverage,
        contract_size,underlying_multiplier,underlying_ticker,opened_at,funding_due_at,fee_basis)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
        (bid,iid,m['ticker'],*(fill[k] for k in cols),D(t['leverage']),D(m['contract_size']),D(m['underlying_multiplier']),
         m['underlying_ticker'],instant,e['funding_due_at'],FEE_SOURCE))
    db.execute('INSERT INTO paper_market.perp_mark VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING',
               (iid,instant,fill['mark'],'Kalshi observed book midpoint'))
    return 'BOOKED',None,bid
