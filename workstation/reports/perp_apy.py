"""Conditional paper APY estimates on funded USD collateral and unencumbered cash."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
BASE = D(".035")
BONUS = D(".07")
DAILY_BASE = (1 + BASE) ** (D(1) / 365) - 1
TERMS = "https://kalshi-public-docs.s3.amazonaws.com/regulatory-kinetics/documents/Perpetual%20Futures%20Interest%20Program.pdf"
ELIGIBILITY = "https://help.kalshi.com/en/articles/13823847-apy-on-kalshi"
PRIME_START = date(2026,10,15)
PRIME_END = date(2027,8,28)
# Explicit dated scope of the signed-Customer-Agreement program. Later changes require versioning.
QUALIFYING = frozenset("KXBTCPERP KXETHPERP KXSOLPERP KXHYPEPERP KXGOLDPERP KXSILVERPERP KXUS500PERP KXUSTECH100PERP".split())
RETAIL = "Prediction Markets Retail Trading"
ZERO = D(0)


def allocation(session,cash_balance,fills,marks,capacity_scale=D(1)):
    """Build one calendar day's conditional estimate from the opening-only paper ledger."""
    if not 0 <= capacity_scale <= 1:
        raise ValueError("Capacity scale must be between zero and one")
    collateral=defaultdict(D)
    net=defaultdict(D)
    for sid,iid,ticker,qty,posted in fills:
        collateral[f"{sid}/{iid}"]+=posted
        net[ticker]+=qty
    total=sum(collateral.values(),ZERO)
    free=cash_balance-total
    if free<0:
        return {"status":"Funding movement requires a reconciled collateral allocation"}
    eligible={k:v for k,v in net.items() if k in QUALIFYING and v}
    in_program=PRIME_START<=session<PRIME_END
    oi=sum((abs(q)*marks[k] for k,q in eligible.items() if k in marks),ZERO)
    if in_program and set(eligible)-set(marks):
        return {"status":"Missing contemporaneous mark for qualifying notional"}
    months=(session.year-PRIME_START.year)*12+session.month-PRIME_START.month
    cap=min(D(100_000_000),D(10_000_000)*2**min(4,max(months,0)))
    high=min(oi/D("1.5"),total,cap)*capacity_scale if in_program else ZERO
    # Allocate eligible USD collateral to its funding positions pro rata. No position gets interest on leverage.
    positions={}
    for key,amount in collateral.items():
        upgraded=high*amount/total if total else ZERO
        positions[key]=upgraded*BONUS/360 + (amount-upgraded)*DAILY_BASE
    cash_estimate=free*DAILY_BASE
    return dict(status="Provisional",posted_collateral=total,available_cash=free,eligible_open_interest=oi,
                upgraded_collateral=high,base_only_estimate=cash_balance*DAILY_BASE,
                positions=positions,cash_estimate=cash_estimate,account_estimate=cash_estimate+sum(positions.values(),ZERO))


def perp_apy(db,as_of=None,*,capacity_scale=D(1)):
    """Month-to-date at completed paper midnights, for the specified as-of session."""
    today=datetime.now(ET).date()
    as_of=date.fromisoformat(str(as_of or today))
    first=as_of.replace(day=1)
    last=min(as_of,today-timedelta(days=1))
    result=dict(program="Perpetuals",rate=BASE,promotional_rate=BONUS,
        first_session=first,last_session=last,positions={},cash_estimate=ZERO,account_estimate=ZERO,base_only_estimate=ZERO,
        paid_interest=ZERO,known_days=0,missing_days=0,snapshots=[],status="No completed funded snapshots",
        minimum_monthly_average=D(250),capacity_scale=capacity_scale,terms=TERMS,eligibility_source=ELIGIBILITY,
        methodology="Estimated at midnight New York. Kalshi Prime selects an undisclosed daily snapshot. Standard 3.5% is modeled as effective annual yield; the promotional 7% uses actual days / 360. Eligibility, participant approval, actual scale and payout are unverified. The eight contracts in the October 15 Prime terms define eligible net notional for this estimate.")
    if not db.execute("SELECT to_regclass('paper_book.perp_fill')").fetchone()[0] or last<first:
        return result
    account=db.execute("""SELECT a.account_id FROM paper_book.account a JOIN paper_book.portfolio p USING(portfolio_id)
        WHERE p.name=%s AND a.name='Paper Isolated Margin'""",(RETAIL,)).fetchone()
    if not account:
        return result
    aid=account[0]
    # Explicit cash timestamps for fills/funding. Other transfers use their actual recording time.
    cash=list(db.execute("""SELECT coalesce(f.opened_at,g.funding_time,b.recorded_at) AS effective,c.amount,c.kind
        FROM paper_book.booking b JOIN paper_book.cash_entry c USING(booking_id)
        LEFT JOIN paper_book.perp_fill f USING(booking_id) LEFT JOIN paper_book.perp_funding g USING(booking_id)
        WHERE b.account_id=%s ORDER BY effective,b.booking_id""",(aid,)))
    fills=list(db.execute("""SELECT f.opened_at,b.sleeve_id,f.instrument_id,f.ticker,f.signed_quantity,f.posted_collateral
        FROM paper_book.perp_fill f JOIN paper_book.booking b USING(booking_id) WHERE b.account_id=%s ORDER BY f.opened_at""",(aid,)))
    if not cash:
        return result
    marks=list(db.execute("""SELECT f.ticker,p.observed_at,p.mark FROM paper_market.perp_mark p JOIN
        (SELECT DISTINCT f.instrument_id,f.ticker FROM paper_book.perp_fill f JOIN paper_book.booking b USING(booking_id)
         WHERE b.account_id=%s) f USING(instrument_id) ORDER BY p.observed_at""",(aid,)))
    day=max(first,cash[0][0].astimezone(ET).date())
    totals=defaultdict(D)
    while day<=last:
        cutoff=datetime.combine(day+timedelta(days=1),time.min,ET)
        balance=sum((amount for t,amount,k in cash if t<cutoff),ZERO)
        opened=[f[1:] for f in fills if f[0]<cutoff]
        # An hour is the maximum permitted mark age for this hourly-funded scenario estimate.
        prices={k:px for k,t,px in marks if cutoff-timedelta(hours=1)<=t<=cutoff}
        snapshot=allocation(day,balance,opened,prices,D(capacity_scale))
        result["snapshots"].append({"session":day,**snapshot})
        if snapshot["status"]!="Provisional":
            result["missing_days"]+=1
        else:
            result["known_days"]+=1
            for k in ("cash_estimate","account_estimate","base_only_estimate"):
                result[k]+=snapshot[k]
            for k,v in snapshot["positions"].items():
                totals[k]+=v
        day+=timedelta(days=1)
    result["paid_interest"]=sum((amount for t,amount,kind in cash if kind=="INTEREST" and first<=t.astimezone(ET).date()<=as_of),ZERO)
    result["positions"]=dict(totals)
    if result["missing_days"]:
        result.update(account_estimate=None,status="Incomplete · check midnight collateral or mark")
    elif result["known_days"]:
        result["status"]="Conditional estimate · $250 monthly balance, program eligibility and capacity unconfirmed"
    return result


def attach_perp_interest(db,rows,as_of):
    summary=perp_apy(db,as_of)
    for row in rows:
        if row.get("portfolio")!=RETAIL or "PERPETUAL" not in str(row.get("instrument_subtype","")):
            continue
        key=f"{row['sleeve_id']}/{row['instrument_id']}"
        row.update(apy=None,base_apy=BASE,conditional_apy=BONUS,interest_status=summary["status"],
                   accrued_interest=None if summary["missing_days"] else summary["positions"].get(key,ZERO),paid_interest=ZERO)
    return summary
