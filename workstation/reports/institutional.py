"""Dated institutional strategy reporting from booked cash, holdings and income."""
from collections import defaultdict
from datetime import date
from decimal import Decimal as D

from ..accounting.institutional import NAME
from . import positions as position_report
from .positions_common import rows, table_exists
from . import trades as trade_report

Z = D(0)


def _sum(values):
    values=list(values)
    return None if any(value is None for value in values) else sum(values,Z)


def _hedge_dates(db,pid):
    fills = rows(db,"""SELECT f.instrument_id,min(b.event_date) AS inception FROM paper_book.binary_fill f
               JOIN paper_book.booking b USING(booking_id) WHERE b.portfolio_id=%s GROUP BY f.instrument_id""",(pid,))
    if not fills:
        return set()
    starts={r['instrument_id']:r['inception'] for r in fills}
    dates = {r[0] for r in db.execute("""SELECT DISTINCT b.event_date FROM paper_book.booking b
             WHERE portfolio_id=%s AND event_date>=%s""",(pid,min(starts.values())))}
    price_dates = list(db.execute("""SELECT instrument_id,((period_end AT TIME ZONE 'America/New_York')
               -interval '1 microsecond')::date FROM paper_market.latest_daily_bars WHERE instrument_id=ANY(%s)""",
               (list(starts),)))
    if table_exists(db,'paper_market.binary_quote'):
        price_dates += list(db.execute("""SELECT instrument_id,(observed_at AT TIME ZONE 'America/New_York')::date
                FROM paper_market.binary_quote WHERE instrument_id=ANY(%s)""",(list(starts),)))
    dates.update(d for iid,d in price_dates if d>=starts[iid])
    return dates


def report(db, as_of=None, *, with_sleeve_history=False):
    portfolio=db.execute("SELECT portfolio_id FROM paper_book.portfolio WHERE name=%s",(NAME,)).fetchone()
    if portfolio is None:
        raise LookupError("Institutional book unavailable")
    pid=portfolio[0]
    # Existing stock snapshots have reconciled NAV until the first non-equity fill.
    daily_by_date = {r["session"]: r for r in rows(db,"""SELECT session,sum(nav) AS nav,sum(pnl) AS pnl
                    FROM paper_book.institutional_eod JOIN paper_book.sleeve USING(sleeve_id)
                    WHERE portfolio_id=%s GROUP BY session ORDER BY session""",(pid,))}
    hedge_dates=_hedge_dates(db,pid)
    sessions=sorted(set(daily_by_date)|hedge_dates)
    if not sessions:
        raise LookupError("No published valuations")
    day=date.fromisoformat(str(as_of)) if as_of else sessions[-1]
    if day not in sessions:
        raise ValueError("No published valuation for that session")
    directory=rows(db,"""SELECT d.*,coalesce(a.opening_capital,0) AS capital
                        FROM paper_book.strategy_directory d
                        LEFT JOIN paper_book.sleeve_allocation a USING(sleeve_id)
                        WHERE d.portfolio_id=%s ORDER BY d.strategy,d.sub_strategy""",(pid,))
    cash_events=rows(db,"""SELECT b.sleeve_id,b.event_date,c.kind,sum(c.amount) AS amount
        FROM paper_book.booking b JOIN paper_book.cash_entry c USING(booking_id)
        WHERE b.portfolio_id=%s AND b.event_date<=%s GROUP BY b.sleeve_id,b.event_date,c.kind""",(pid,day))
    sleeve_history = {}
    if with_sleeve_history:
        for session, sid, nav, pnl in db.execute("""SELECT e.session, e.sleeve_id, e.nav, e.pnl
                FROM paper_book.institutional_eod e JOIN paper_book.sleeve s USING(sleeve_id)
                WHERE s.portfolio_id=%s AND e.session<=%s""", (pid, day)):
            sleeve_history[(session, sid)] = (nav, pnl)
    prior_itd={}
    by_sleeve=[]
    position_rows=[]
    # Re-evaluate the mixed book only from its first binary trade. Ordinary equity-only
    # history is already in the daily projection. Calculate the previous ITD for attribution.
    eligible=[s for s in sessions if s<=day]
    recompute={day}
    if hedge_dates:
        recompute.update(s for s in eligible if s>=min(hedge_dates))
    first=min(recompute)
    dates_before=[s for s in eligible if s<first]
    if dates_before:
        previous=dates_before[-1]
        prior_itd=dict(db.execute("""SELECT e.sleeve_id,e.realized+e.unrealized+e.income
                FROM paper_book.institutional_eod e JOIN paper_book.sleeve s USING(sleeve_id)
                WHERE s.portfolio_id=%s AND e.session=%s""",(pid,previous)))
    for d in sorted(recompute):
        data=position_report.report(db,{"date":str(d),"portfolio_id":pid,"include_closed":"true"})["positions"]
        grouped=defaultdict(list)
        for r in data:
            grouped[r['sleeve_id']].append(r)
        current=[]
        for leaf in directory:
            sid=leaf["sleeve_id"]
            ps=grouped[sid]
            cash=sum((item["amount"] for item in cash_events if item["sleeve_id"]==sid and item["event_date"]<=d),Z)
            mv=_sum(p["market_value"] for p in ps)
            accrued=_sum(p["accrued_dividend"] or Z for p in ps)
            income=_sum((p["accrued_dividend"] or Z)+(p["paid_dividend"] or Z) for p in ps)
            realized=_sum(p['realized_pnl'] for p in ps)
            unrealized=_sum(p['unrealized_pnl'] for p in ps)
            itd=_sum(p['itd_pnl'] for p in ps)
            prev=prior_itd.get(sid,Z)
            pnl=itd-prev if itd is not None and prev is not None else None
            prior_itd[sid]=itd
            current.append(dict(**leaf,cash=cash,receivable=accrued,market_value=mv,
                          nav=None if mv is None else cash+accrued+mv,pnl=pnl,realized=realized,
                          unrealized=unrealized,income=income))
        daily_by_date[d]=dict(session=d,nav=_sum(s['nav'] for s in current),pnl=_sum(s['pnl'] for s in current))
        if with_sleeve_history:
            sleeve_history.update({(d, row["sleeve_id"]): (row["nav"], row["pnl"]) for row in current})
        if d==day:
            by_sleeve=current
            position_rows=[r for r in data if r['quantity']]
    total_fields=('capital','cash','receivable','market_value','nav','pnl','realized','unrealized','income')
    totals={k:_sum(s[k] for s in by_sleeve) for k in total_fields}
    for p in position_rows:
        p.update(close=p['price'],pnl=p['unrealized_pnl'])
    daily=[daily_by_date[d] for d in eligible]
    monthly=defaultdict(list)
    for r in daily:
        monthly[str(r['session'])[:7]].append(r['pnl'])
    trades=trade_report.report(db,{"portfolio_id":pid,"start_date":str(sessions[0]),"end_date":str(day)})["trades"]
    actions=rows(db,"""SELECT s.name AS sleeve,i.symbol,a.vendor_event_id,
             CASE WHEN bool_or(a.phase='SPLIT') THEN 'SPLIT' ELSE 'DIVIDEND' END AS action_type,
             min(b.event_date) FILTER (WHERE a.phase IN ('EX','SPLIT')) AS ex_date,
             max(a.pay_date) AS pay_date,max(a.amount) FILTER (WHERE a.phase='EX') AS entitlement,
             sum(CASE WHEN a.phase='EX' THEN a.amount WHEN a.phase='PAY' THEN -a.amount ELSE 0 END) AS accrued,
             coalesce(sum(a.amount) FILTER (WHERE a.phase='PAY'),0) AS paid
             FROM paper_book.booking b JOIN paper_book.listed_action a USING(booking_id)
             JOIN paper_book.sleeve s USING(sleeve_id) JOIN paper_book.listed_instrument i USING(instrument_id)
             WHERE b.portfolio_id=%s AND b.event_date<=%s
             GROUP BY s.sleeve_id,s.name,i.symbol,a.vendor_event_id ORDER BY ex_date DESC,i.symbol""",(pid,day))
    pending=rows(db,"""SELECT p.proposal_id,p.decided_at,p.execution_session,p.symbol,p.signed_quantity,
                   p.execution_basis,p.purpose,b.booking_id FROM paper_book.listed_trade_proposal p
                   LEFT JOIN paper_book.booking b ON b.account_id=p.account_id AND b.source='INSTITUTIONAL_CSV'
                   AND b.external_id=p.proposal_id AND b.event_date<=%s WHERE p.portfolio_id=%s AND
                   (%s::date IS NULL OR (p.decided_at AT TIME ZONE 'America/New_York')::date<=%s)
                   ORDER BY p.proposal_id""",(day,pid,day if as_of else None,day))
    from ..accounting.strategy_closeout_worker import load_status
    result = dict(portfolio=NAME,as_of=str(day),closeout_refresh=load_status() if not as_of else None,sessions=list(map(str,sessions)),sleeves=by_sleeve,totals=totals,
                positions=position_rows,daily=daily,monthly=[dict(month=m,pnl=_sum(v)) for m,v in monthly.items()],
                fills=trades,actions=actions,trade_proposals=pending)
    if with_sleeve_history:
        result["_leaf_history"] = sleeve_history
    return result
