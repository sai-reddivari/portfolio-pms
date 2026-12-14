"""Dated linear perpetual contract exposure and mark-to-market on a USD cash margin account."""
from collections import defaultdict, deque
from datetime import timedelta
from decimal import Decimal

from ..accounting.valuation import perp_valuation
from .positions_common import rows, table_exists

Z = Decimal(0)


def _state(fills,marks,cutoff):
    lots = deque()
    fees = funding = collateral = initial = maintenance = realized = Z
    last = None
    for f in fills:
        if f['session']>cutoff:
            break
        last = f
        qty = f['signed_quantity']
        while lots and qty*lots[0][0]<0:
            n,px = lots.popleft()
            closed = min(abs(n),abs(qty)) * (1 if n>0 else -1)
            realized += closed*(f['price']-px)
            n -= closed
            qty += closed
            if n:
                lots.appendleft((n,px))
        if qty:
            lots.append((qty,f['price']))
        fees += f['fee']
        funding += sum((amount for day,amount in f['funding'] if day<=cutoff),Z)
        collateral += f['posted_collateral']
        initial += f['estimated_initial_margin']
        maintenance += f['estimated_maintenance_margin']
    quantity = sum((n for n,_ in lots),Z)
    signed_basis = sum((n*p for n,p in lots),Z)
    avg = signed_basis/quantity if quantity else None
    m = next((m for m in reversed(marks) if m['session']<=cutoff),None)
    if m and last and m['observed_at']<last['opened_at']:
        m = None
    price = m['mark'] if m else None
    exposure,unrealized = perp_valuation(quantity,avg,price) if quantity else (Z,Z)
    realized_net = realized-fees
    return dict(quantity=quantity,avg_entry=avg,basis=abs(signed_basis),price=price,
        price_date=m['session'] if m else None,mark_time=m['observed_at'] if m else None,
        price_source=m['mark_basis'] if m else 'Missing price',exposure=exposure,market_value=unrealized,
        funded_collateral=collateral,initial_margin=initial,maintenance_margin=maintenance,funding=funding,
        realized_pnl=realized_net,unrealized_pnl=unrealized,
        itd_pnl=realized_net+unrealized+funding if unrealized is not None else None)


def positions(db, day):
    if not table_exists(db,'paper_book.perp_fill'):
        return []
    groups = defaultdict(list)
    funding = defaultdict(list)
    for r in rows(db,"""SELECT opening_booking_id,(funding_time AT TIME ZONE 'America/New_York')::date
              AS session,amount FROM paper_book.perp_funding WHERE funding_time<((%s::date+1)::timestamp
              AT TIME ZONE 'America/New_York') ORDER BY funding_time""",(day,)):
        funding[r['opening_booking_id']].append((r['session'],r['amount']))
    for f in rows(db,"""SELECT f.*,b.account_id,b.sleeve_id,b.event_date AS session FROM paper_book.perp_fill f
             JOIN paper_book.booking b USING(booking_id) WHERE b.event_date<=%s ORDER BY f.opened_at,b.booking_id""",(day,)):
        f['funding']=funding[f['booking_id']]
        groups[f['account_id'],f['sleeve_id'],f['instrument_id']].append(f)
    marks = defaultdict(list)
    for m in rows(db,"""SELECT *,(observed_at AT TIME ZONE 'America/New_York')::date AS session FROM paper_market.perp_mark
                 WHERE observed_at<((%s::date+1)::timestamp AT TIME ZONE 'America/New_York') ORDER BY observed_at""",(day,)):
        marks[m['instrument_id']].append(m)
    result = []
    for (aid,sid,iid),fills in groups.items():
        f = fills[-1]
        market = marks[iid]
        cutoff = max([f['session']]+[m['session'] for m in market]+
                     [d for item in fills for d,_ in item['funding']])
        r = _state(fills,market,cutoff)
        itd = r['itd_pnl']
        previous = _state(fills,market,cutoff-timedelta(days=1))['itd_pnl']
        month_open = _state(fills,market,cutoff.replace(day=1)-timedelta(days=1))['itd_pnl']
        r.update(account_id=aid,sleeve_id=sid,instrument_id=iid,valuation_date=cutoff,
                 symbol=f['ticker'],name=f['ticker'],instrument_type='FUTURE',instrument_subtype='PERPETUAL',
                 side='Long' if r['quantity']>0 else ('Short' if r['quantity'] else 'Flat'),
                 target_leverage=f['target_leverage'],multiplier=f['underlying_multiplier'],
                 effective_leverage=abs(r['exposure'])/(r['funded_collateral']+r['itd_pnl'])
                 if r['exposure'] is not None and r['funded_collateral']+r['itd_pnl']>0 else None,
                 daily_pnl=itd-previous if itd is not None and previous is not None else None,
                 mtd_pnl=itd-month_open if itd is not None and month_open is not None else None,
                 accrued_dividend=None,paid_dividend=None)
        result.append(r)
    return result
