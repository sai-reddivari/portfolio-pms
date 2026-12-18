"""Dated cross-fund position metrics from booked fills and published market marks."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal as D

from ..accounting.institutional import Holding
from ..accounting.valuation import binary_mark, position_value
from . import positions_perps
from .positions_common import Directory, filter_options, filter_rows, listed_type, report_date, rows, table_exists

Z = D(0)


def institutional(db, day):
    if not table_exists(db,"paper_book.position_performance_eod"):
        return []
    data = rows(db,"""
        WITH cutoff AS (SELECT max(session) AS session FROM paper_book.position_performance_eod WHERE session<=%s),
        nav AS (SELECT sum(e.nav) AS total FROM paper_book.institutional_eod e JOIN cutoff USING(session))
        SELECT h.*,h.session AS valuation_date,h.close AS price,h.session AS price_date,i.symbol,i.name,
               i.subtype AS instrument_subtype,nav.total AS fund_nav
        FROM paper_book.position_performance_eod h JOIN cutoff USING(session) CROSS JOIN nav
        JOIN paper_book.listed_instrument i USING(instrument_id)""",(day,))
    for r in data:
        r.update(instrument_type=listed_type(r['instrument_subtype']),price_source='FMP as-traded close',
                 exposure=r['market_value'],avg_entry=r['basis']/r['quantity'] if r['quantity'] else None)
        if not r['quantity']:
            r['price_date'] = None
    return data


def saix(db, day):
    # Use the exact as-traded marks the official book used. The comparison policy is excluded.
    if not table_exists(db,'paper_book.saix_eod'):
        return []
    fills = defaultdict(list)
    for f in rows(db,"""SELECT b.event_date,f.* FROM paper_book.saix_fill_detail d
            JOIN paper_book.booking b USING(booking_id) JOIN paper_book.listed_fill f USING(booking_id)
            WHERE b.event_date<=%s ORDER BY b.event_date,b.booking_id""",(day,)):
        fills[f['event_date']].append(f)
    holdings = defaultdict(Holding)
    previous, month_start = defaultdict(D),{}
    result = []
    for e in rows(db,"""SELECT e.session,e.snapshot,r.account_id,r.sleeve_id FROM paper_book.saix_eod e
                         JOIN paper_book.saix_run r USING(portfolio_id)
                         WHERE e.session<=%s ORDER BY e.session""",(day,)):
        d, snap = e['session'], e['snapshot']
        for f in fills[d]:
            holdings[f['instrument_id']].fill(f['quantity'],f['price'],f['fee'])
        result = []
        for p in snap['positions']:
            iid = p['instrument_id']
            if iid not in holdings:
                continue
            lots = holdings[iid]
            if lots.quantity != p['quantity']:
                raise ValueError("SAIX FIFO inventory differs from the published close")
            px, nav = D(p['close']),D(snap['nav'])
            val,unr = position_value(lots.quantity,lots.basis,px)
            if val != D(p['value']):
                raise ValueError("SAIX marked asset value differs from the published close")
            itd = lots.realized+unr
            mt = month_start.setdefault((iid,d.year,d.month),previous[iid])
            active = D(p['active_bp'])
            weight = val/nav
            result.append(dict(account_id=e['account_id'],sleeve_id=e['sleeve_id'],instrument_id=iid,
                symbol=p['symbol'],name=p['symbol'],instrument_type='EQUITY',instrument_subtype='COMMON_STOCK',
                quantity=lots.quantity,basis=lots.basis,avg_entry=lots.basis/lots.quantity if lots.quantity else None,
                price=px,price_date=d,valuation_date=d,price_source='FMP as-traded close',market_value=val,exposure=val,
                fund_nav=nav,weight=weight,active_bp=active,benchmark_weight=weight-active/10000,
                accrued_dividend=Z,paid_dividend=Z,realized_pnl=lots.realized,unrealized_pnl=unr,
                daily_pnl=itd-previous[iid],mtd_pnl=itd-mt,itd_pnl=itd))
            previous[iid]=itd
    return result


def _binary_state(fills, quotes, cutoff):
    """Reconstruct open basis using lot matches whose closing trade existed at the cutoff."""
    signed = basis = realized = Z
    last_fill = None
    for f in fills:
        if f['date']>cutoff:
            break
        signed += f['quantity'] if f['opening_outcome']=='YES' else -f['quantity']
        basis += f['opening_basis']-f['released']
        realized += f['principal']+f['opening_basis']-f['fee']-f['released']
        last_fill = f['date']
    qty = abs(signed)
    side = 'YES' if signed>0 else ('NO' if signed<0 else None)
    mark = next((q for q in reversed(quotes) if q['session']<=cutoff),None)
    if mark and last_fill and mark['session']<last_fill:
        mark = None
    px = mark['price'] if mark else None
    if side=='NO' and px is not None:
        px = 1-px
    value,unr = position_value(qty,basis,px)
    return dict(quantity=qty,outcome=side,yes_equivalent_quantity=signed,basis=basis,
                price=px,price_source=mark['source'] if mark else 'Missing price',
                price_date=mark['session'] if mark else None,
                mark_time=mark['observed_at'] if mark else None,
                market_value=value,realized_pnl=realized,unrealized_pnl=unr,
                itd_pnl=realized+unr if unr is not None else None)


def binaries(db,day):
    groups = defaultdict(list)
    for f in rows(db,"""SELECT b.account_id,b.sleeve_id,b.event_date AS date,i.title,i.closes_at,
            f.*,c.amount AS principal,coalesce(m.released,0) AS released
            FROM paper_book.booking b JOIN paper_book.binary_fill f USING(booking_id)
            JOIN paper_market.instrument i USING(instrument_id)
            JOIN paper_book.cash_entry c ON c.booking_id=b.booking_id AND c.kind='PRINCIPAL'
            LEFT JOIN LATERAL (SELECT sum(released_basis) AS released FROM paper_book.lot_close
                               WHERE closing_fill_id=b.booking_id) m ON true
            WHERE b.event_date<=%s ORDER BY b.event_date,b.booking_id""",(day,)):
        groups[f['account_id'],f['sleeve_id'],f['instrument_id']].append(f)
    quotes = defaultdict(list)
    data = rows(db,"""SELECT instrument_id,period_end AS observed_at,
            ((period_end AT TIME ZONE 'America/New_York')-interval '1 microsecond')::date AS session,
            yes_bid,yes_ask,last_trade,'closing' AS origin FROM paper_market.latest_daily_bars
            WHERE period_end<=((%s::date+1)::timestamp AT TIME ZONE 'America/New_York')""",(day,))
    if table_exists(db,'paper_market.binary_quote'):
        data += rows(db,"""SELECT instrument_id,observed_at,(observed_at AT TIME ZONE 'America/New_York')::date
            AS session,yes_bid,yes_ask,NULL::numeric AS last_trade,'observed book' AS origin
            FROM paper_market.binary_quote
            WHERE observed_at<=statement_timestamp()
              AND observed_at<((%s::date+1)::timestamp AT TIME ZONE 'America/New_York')""",(day,))
    for q in sorted(data,key=lambda r:r['observed_at']):
        px,method = binary_mark(q['yes_bid'],q['yes_ask'],q['last_trade'])
        if px is not None:
            q.update(price=px,source=f"Kalshi {q['origin']} {method}")
            quotes[q['instrument_id']].append(q)
    result = []
    # Per-account as-of is the last held-market valuation or fill on/before the requested date.
    account_date = {}
    for (aid,_,iid),fills in groups.items():
        relevant = [fills[-1]['date']]
        if quotes[iid]:
            relevant.append(quotes[iid][-1]['session'])
        account_date[aid] = max(*relevant,account_date.get(aid,fills[-1]['date']))
    for (aid,sid,iid),fills in groups.items():
        cutoff = account_date[aid]
        q = quotes[iid]
        r = _binary_state(fills,q,cutoff)
        before = _binary_state(fills,q,cutoff-timedelta(days=1))['itd_pnl']
        month = _binary_state(fills,q,cutoff.replace(day=1)-timedelta(days=1))['itd_pnl']
        itd,qty,side,basis = (r[k] for k in ('itd_pnl','quantity','outcome','basis'))
        r.update(account_id=aid,sleeve_id=sid,instrument_id=iid,symbol=fills[0]['ticker'],name=fills[0]['title'],
                 instrument_type='EVENT_CONTRACT',instrument_subtype='KALSHI_BINARY',expiry=fills[0]['closes_at'],
                 avg_entry=basis/qty if qty else None,valuation_date=cutoff,exposure=r['yes_equivalent_quantity'],
                 exposure_units='signed YES-equivalent contracts',accrued_dividend=None,paid_dividend=None,
                 daily_pnl=itd-before if itd is not None and before is not None else None,
                 mtd_pnl=itd-month if itd is not None and month is not None else None,
                 pnl_if_yes=(qty if side=='YES' else 0)-basis,pnl_if_no=(qty if side=='NO' else 0)-basis)
        result.append(r)
    return result


def report(db,params=None):
    params = params or {}
    day = report_date(params.get('date'))
    directory = Directory(db)
    from .usdjpy import positions as fx_positions
    data = institutional(db,day)+saix(db,day)+binaries(db,day)+positions_perps.positions(db,day)+fx_positions(db,day)
    for r in data:
        directory.describe(r)
        r['accrued_interest'] = r['paid_interest'] = None
        r['interest_status'] = 'Not calculated' if r['instrument_subtype']=='KALSHI_BINARY' else 'N/A'
        r['status'] = 'Open' if r['quantity'] else 'Closed'
        r['mark_status'] = ('Closed' if not r['quantity'] else 'Missing' if r['price'] is None else
                            'Prior session' if r['price_date']!=day else 'Available')
        r.setdefault('exposure_units','USD')
    by_fund = defaultdict(list)
    for r in data:
        by_fund[r['portfolio_id']].append(r)
    for pid, positions in by_fund.items():
        if positions[0]['portfolio']=='SAIX ETF Portfolio' or positions[0].get('currency')=='JPY':
            continue  # These books supply their own payable or currency translation in USD NAV.
        cash = db.execute("""SELECT coalesce(sum(c.amount),0) FROM paper_book.cash_entry c
            JOIN paper_book.booking b USING(booking_id) WHERE b.portfolio_id=%s AND b.event_date<=%s""",(pid,day)).fetchone()[0]
        complete = all(p['market_value'] is not None for p in positions)
        nav = cash+sum(p['market_value']+(p['accrued_dividend'] or Z) for p in positions) if complete else None
        for p in positions:
            p.update(fund_nav=nav,weight=p['market_value']/nav if nav else None)
    from .apy import attach_position_interest
    attach_position_interest(db,data,day)
    include = str(params.get('include_closed','false')).lower() in ('1','true','on','yes')
    matched = filter_rows(data,params)
    visible = [r for r in matched if r['quantity'] or include]
    visible.sort(key=lambda r:(r['portfolio'],r['strategy'],r['sub_strategy'],r['symbol']))
    return dict(positions=visible,as_of=str(day),include_closed=include,filters=filter_options(data))
