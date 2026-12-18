"""JPY cash accounting, USD trading attribution and portfolio currency translation."""
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal

from ..accounting.fx_monitor import assess
from ..accounting.strategy import FX_PORTFOLIO
from .usdjpy_research import model_research
from .positions_common import report_date,rows,table_exists

ZERO = Decimal(0)
ROUND_TRIPS = """
    SELECT b.account_id,b.sleeve_id,f.instrument_id,b.event_date AS day,o.filled_at AS entry_at,
        f.filled_at AS exit_at,o.booking_id AS entry_booking,f.booking_id AS exit_booking,
        o.usd_quantity AS units,o.jpy_per_usd AS entry,f.jpy_per_usd AS exit,
        o.fee_jpy+f.fee_jpy AS fees,
        o.usd_quantity*(f.reference_jpy_per_usd-o.reference_jpy_per_usd) AS gross_jpy,
        o.usd_quantity*(f.jpy_per_usd-o.jpy_per_usd)-o.fee_jpy-f.fee_jpy AS net_jpy,
        f.reference_jpy_per_usd AS exit_reference
    FROM paper_book.fx_spot_fill f JOIN paper_book.fx_spot_fill o ON o.booking_id=f.opening_booking_id
    JOIN paper_book.booking b ON b.booking_id=f.booking_id
    WHERE b.account_id=%s AND b.event_date<=%s ORDER BY f.filled_at
"""


def current_fix(db,iid,day):
    fix=db.execute("""SELECT session,close FROM paper_ref.daily_price_data
        WHERE instrument_id=%s AND provider='FMP' AND session<=%s AND close>0 AND price_basis<>'ADJUSTED'
        ORDER BY session DESC LIMIT 1""",(iid,day)).fetchone()
    return fix if fix else (None,None)


def _accounts(db,pid,cutoff):
    return rows(db,"""SELECT a.account_id,a.name,a.currency,st.strategy,st.sleeve_id,
        coalesce(sum(c.amount) FILTER (WHERE c.kind='FUNDING'),0) AS seed_jpy,
        sum(c.amount) AS cash_jpy,min(b.event_date) AS inception FROM paper_book.cash_entry c
        JOIN paper_book.booking b USING(booking_id) JOIN paper_book.account a USING(portfolio_id,account_id)
        JOIN paper_book.strategy_directory st USING(portfolio_id,sleeve_id)
        WHERE b.portfolio_id=%s AND b.event_date<=%s GROUP BY a.account_id,st.strategy,st.sleeve_id
        ORDER BY min(b.event_date)""",(pid,cutoff))


def _metadata(db):
    if not table_exists(db,"paper_book.fx_replay"):
        return None
    data=rows(db,"""SELECT r.portfolio_id,r.instrument_id,r.first_session,r.last_session,r.initial_fix,
        r.final_fix,r.model,r.threshold,r.historical_account_id,r.forward_account_id,p.name AS portfolio
        FROM paper_book.fx_replay r JOIN paper_book.portfolio p USING(portfolio_id) WHERE p.name=%s""",(FX_PORTFOLIO,))
    return data[0] if data else None


def report(db):
    meta=_metadata(db)
    if meta is None:
        return dict(portfolio=FX_PORTFOLIO,ready=False)
    day=report_date()
    by_account={r['account_id']:r for r in _accounts(db,meta['portfolio_id'],day)}
    h=by_account[meta['historical_account_id']]
    trips=rows(db,ROUND_TRIPS,(h['account_id'],meta['last_session']))
    cash=h['cash_jpy']
    total=lambda key: sum((t[key] for t in trips),ZERO)
    gross,fees,net=total('gross_jpy'),total('fees'),total('net_jpy')
    if h['seed_jpy']+net!=cash:
        raise ValueError("USD/JPY historical trades and cash disagree")
    dollar_attribution=sum((t['net_jpy']/t['exit_reference'] for t in trips),ZERO)
    latest_session,latest_fix=current_fix(db,meta['instrument_id'],day)
    final_cash_usd=cash/meta['final_fix']
    cash_benchmark_final=h['seed_jpy']/meta['final_fix']
    opening_usd=h['seed_jpy']/meta['initial_fix']
    monthly=defaultdict(lambda:dict(trades=0,net_jpy=ZERO,net_usd_at_exit=ZERO))
    for trip in trips:
        month=monthly[str(trip['day'])[:7]]
        month['trades']+=1
        month['net_jpy']+=trip['net_jpy']
        month['net_usd_at_exit']+=trip['net_jpy']/trip['exit_reference']
    history=dict(h,round_trips=len(trips),fill_count=2*len(trips),net_jpy=net,gross_jpy=gross,
        modeled_spread_jpy=gross-net-fees,fees_jpy=fees,return_pct=100*net/h['seed_jpy'],
        attributed_usd=dollar_attribution,opening_usd=opening_usd,closing_usd=final_cash_usd,
        idle_closing_usd=cash_benchmark_final,usd_change=final_cash_usd-opening_usd,
        strategy_at_final_fix_usd=final_cash_usd-cash_benchmark_final,
        cash_translation_usd=cash_benchmark_final-opening_usd)
    live=by_account.get(meta['forward_account_id'])
    if live:
        count,units=db.execute("""SELECT count(*),coalesce(sum(f.usd_quantity),0) FROM paper_book.fx_spot_fill f
            JOIN paper_book.booking b USING(booking_id) WHERE b.account_id=%s AND b.event_date<=%s""",(live['account_id'],day)).fetchone()
        live=dict(live,base_units_usd=units,fill_count=count,as_of=day,mark_session=latest_session,
                  mark=latest_fix,nav_usd=live['cash_jpy']/latest_fix+units if latest_fix else None)
    return dict(meta,ready=True,research=model_research(),historical=history,forward=live,trips=trips,
                observation=assess(db,datetime.now(UTC)),
                monthly=[dict(month=month,**item) for month,item in sorted(monthly.items())])


def positions(db, day):
    """All replay round trips complete within a New York session. Report the closed position in USD."""
    meta=_metadata(db)
    if not meta or day<meta['first_session']:
        return []
    cutoff=min(day,meta['last_session'])
    trades=rows(db,ROUND_TRIPS,(meta['historical_account_id'],cutoff))
    if not trades:
        return []
    month=day.replace(day=1)
    usd=sum((t['net_jpy']/t['exit_reference'] for t in trades),ZERO)
    daily=sum((t['net_jpy']/t['exit_reference'] for t in trades if t['day']==day),ZERO)
    mtd=sum((t['net_jpy']/t['exit_reference'] for t in trades if t['day']>=month),ZERO)
    last=trades[-1]
    # Cross-portfolio holdings report uses USD throughout. Translate JPY cash once for the requested day.
    mark_day,mark=current_fix(db,meta['instrument_id'],day)
    accounts=_accounts(db,meta['portfolio_id'],day)
    nav=sum((a['cash_jpy'] for a in accounts),ZERO)/mark if mark else None
    return [dict(account_id=last['account_id'],sleeve_id=last['sleeve_id'],instrument_id=meta['instrument_id'],
        symbol='USDJPY',name='USD/JPY',instrument_type='FX',instrument_subtype='FX_SPOT',quantity=ZERO,
        price=mark,price_date=mark_day,price_source='FMP · JPY per USD',basis=ZERO,avg_entry=None,
        valuation_date=day,market_value=ZERO,exposure=ZERO,exposure_units='USD base units',realized_pnl=usd,
        unrealized_pnl=ZERO,daily_pnl=daily,mtd_pnl=mtd,itd_pnl=usd,accrued_dividend=None,paid_dividend=None,
        fund_nav=nav,weight=ZERO if nav else None)]

