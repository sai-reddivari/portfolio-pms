"""Illustrative prediction-account APY attribution using completed midnight ET snapshots."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from ..accounting.booking import RETAIL
from .perp_apy import perp_apy, attach_perp_interest

D = Decimal
RATE = D(".035")
DAILY = (1 + RATE) ** (D(1)/365) - 1
EASTERN = ZoneInfo("America/New_York")
TERMS = "https://help.kalshi.com/en/articles/13823847-apy-on-kalshi"


def prediction_apy(db, as_of):
    """Current month's provisional interest. A missing position mark invalidates that day's estimate."""
    date_today = datetime.now(EASTERN).date()
    as_of = min(date.fromisoformat(str(as_of)[:10]), date_today)
    last = min(as_of, date_today - timedelta(days=1))
    start = as_of.replace(day=1)
    fund = db.execute("""SELECT a.account_id,min(b.event_date) FROM paper_book.account a
            JOIN paper_book.portfolio p USING(portfolio_id) JOIN paper_book.booking b USING(account_id)
            WHERE p.name=%s AND a.name='Paper Cash' GROUP BY a.account_id""",(RETAIL,)).fetchone()
    output = dict(program="Predictions", rate=RATE, minimum_monthly_average=D(250),
                  first_session=start,last_session=last,status="Provisional · monthly eligibility pending",
                  positions={},cash_estimate=D(0),account_estimate=D(0),known_days=0,missing_days=0,terms=TERMS)
    if not fund or last < start: return output
    aid,inception=fund
    if last < inception: return output
    cash_changes=dict(db.execute("""SELECT b.event_date,sum(c.amount) FROM paper_book.cash_entry c
            JOIN paper_book.booking b USING(booking_id) WHERE account_id=%s AND event_date<=%s GROUP BY 1""",(aid,last)))
    changes=defaultdict(list)
    for day,sleeve,iid,delta in db.execute("""SELECT b.event_date,b.sleeve_id,f.instrument_id,
            sum(CASE WHEN (f.action='BUY')=(f.outcome='YES') THEN f.quantity ELSE -f.quantity END)
            FROM paper_book.binary_fill f JOIN paper_book.booking b USING(booking_id)
            WHERE account_id=%s AND event_date<=%s GROUP BY 1,2,3""",(aid,last)):
        changes[day].append(((sleeve,iid),delta))
    prices={(d,i):p for d,i,p in db.execute("""SELECT
            (period_end AT TIME ZONE 'America/New_York')::date-1,instrument_id,last_trade
            FROM paper_market.latest_daily_bars WHERE last_trade IS NOT NULL AND
            (period_end AT TIME ZONE 'America/New_York')::time=time '00:00' AND
            (period_end AT TIME ZONE 'America/New_York')::date-1 BETWEEN %s AND %s""",(start,last))}
    cash=D(0)
    quantities=defaultdict(int)
    allocations=defaultdict(Decimal)
    day=inception
    while day<=last:
        cash+=cash_changes.get(day,D(0))
        for key,delta in changes.get(day,[]): quantities[key]+=delta
        if day>=start:
            values={}
            for (sid,iid),qty in quantities.items():
                if qty:
                    yes=prices.get((day,iid))
                    if yes is None: break
                    values[sid,iid]=abs(qty)*(yes if qty>0 else 1-yes)
            else:
                output['known_days']+=1
                output['cash_estimate']+=cash*DAILY
                for key,base in values.items(): allocations[key]+=base*DAILY
                day+=timedelta(days=1)
                continue
            output['missing_days']+=1
        day+=timedelta(days=1)
    output['positions']={f"{k[0]}/{k[1]}":v for k,v in allocations.items()}
    output['account_estimate']=None if output['missing_days'] else output['cash_estimate']+sum(allocations.values())
    if output['missing_days']: output['status']="Incomplete · missing midnight last trade"
    return output


def attach_position_interest(db,data,as_of):
    retail=[r for r in data if r.get('portfolio')==RETAIL]
    if not retail: return
    summary=prediction_apy(db,as_of)
    attach_perp_interest(db, retail, as_of)
    for row in retail:
        if row.get('instrument_subtype')=='KALSHI_BINARY':
            row['apy']=RATE
            row['interest_status']=summary['status']
            row['accrued_interest']=None if summary['missing_days'] else summary['positions'].get(
                f"{row['sleeve_id']}/{row['instrument_id']}",D(0))
            row['paid_interest']=D(0)



def annotate_retail(db,report):
    as_of=datetime.now(EASTERN).date()
    summary=prediction_apy(db,as_of)
    terms=dict(db.execute("SELECT instrument_id,closes_at FROM paper_market.instrument"))
    sleeves=dict(db.execute("SELECT sleeve_id,sub_strategy FROM paper_book.strategy_directory")) if db.execute(
        "SELECT to_regclass('paper_book.strategy_directory')").fetchone()[0] else {}
    for holding in report["positions"]:
        expiry=terms.get(holding["instrument_id"])
        holding["expiry"]=expiry.astimezone(EASTERN).isoformat() if expiry else None
        holding["sub_strategy"]=sleeves.get(holding["sleeve_id"],holding.get("sleeve"))
    report["perp_interest"]=perp_apy(db,as_of)
    report['prediction_interest']=summary
    for row in report['positions']:
        row['apy']=RATE
        row['provisional_interest']=None if summary['missing_days'] else summary['positions'].get(
            f"{row['sleeve_id']}/{row['instrument_id']}",D(0))
    return report

