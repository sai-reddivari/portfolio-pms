"""Flow-adjusted USD book returns alongside eligible index closes and the New York Fed SOFR Index."""
import csv
from datetime import date
from functools import lru_cache
from math import sqrt
from pathlib import Path
from statistics import mean, stdev

from ..market_data.price_history import trading_days
from . import institutional

YEAR = 252
ROOT = Path(__file__).with_name("usd_sofr_index.csv")
SOFR_SOURCE = "https://markets.newyorkfed.org/api/rates/secured/sofrai/search.json?startDate=2026-09-25&endDate=2026-12-10&type=rate"
SOFR_INFO = "https://www.newyorkfed.org/markets/reference-rates/sofr-averages-and-index"
PORTFOLIOS = {"saix":"SAIX ETF Portfolio", "institutional":"Institutional Multi-Strategy"}


@lru_cache(maxsize=1)
def sofr_levels():
    with ROOT.open(newline="") as f:
        return {r["value_date"]:float(r["index"]) for r in csv.DictReader(f)}


def sample_vol(series):
    return stdev(series) if len(series)>=2 else None


def scaled(vol):
    return None if vol is None else vol*sqrt(YEAR)


def ratio(series, denominator):
    return sqrt(YEAR)*mean(series)/denominator if denominator is not None and denominator>1e-12 else None


def compare(fund, benchmark, risk_free):
    """Levels at dated closes. Daily statistics omit intervals with missing endpoint observations."""
    days=sorted(fund)
    matched=[i for i,d in enumerate(days) if d in benchmark and benchmark[d]>0 and fund[d] is not None and fund[d]>0]
    if len(matched)<2:
        return None
    # A gap in booked valuation breaks the funded wealth chain. Use the most
    # recent continuous segment ending at the last shared endpoint.
    end=matched[-1]
    reset=max((i for i in range(end) if fund[days[i]] is None),default=-1)
    matched=[i for i in matched if i>reset]
    if len(matched)<2:
        return None
    first,last=days[matched[0]],days[end]
    path=[{"date":days[i],"fund":fund[days[i]]/fund[first]-1,
           "benchmark":benchmark[days[i]]/benchmark[first]-1} for i in matched]
    history=days[matched[0]:end+1]
    # The supported equity books use the 2026 NY exchange calendar. Observations
    # on a crypto-only weekend are included in period performance, not as extra
    # daily samples when annualizing a listed-index comparison.
    if first[:4]==last[:4]=="2026":
        sessions=sorted(trading_days(first,last))
    else:
        sessions=history
    portfolio_returns=[]
    benchmark_returns=[]
    fund_excess=[]
    index_excess=[]
    for earlier,later in zip(sessions,sessions[1:]):
        if any(fund.get(d) is None or not benchmark.get(d) for d in (earlier,later)):
            continue
        p=fund[later]/fund[earlier]-1
        b=benchmark[later]/benchmark[earlier]-1
        portfolio_returns.append(p)
        benchmark_returns.append(b)
        if earlier in risk_free and later in risk_free:
            rf=risk_free[later]/risk_free[earlier]-1
            fund_excess.append(p-rf)
            index_excess.append(b-rf)
    active=[p-b for p,b in zip(portfolio_returns,benchmark_returns)]
    active_vol=sample_vol(active)
    beta=alpha=None
    if len(index_excess)>=2:
        xp,yp=mean(index_excess),mean(fund_excess)
        denominator=sum((x-xp)**2 for x in index_excess)
        if denominator>1e-20:
            beta=sum((x-xp)*(y-yp) for x,y in zip(index_excess,fund_excess))/denominator
            alpha=(yp-beta*xp)*YEAR
    return dict(start=first,end=last,path=path,
                period_fund=path[-1]["fund"],period_benchmark=path[-1]["benchmark"],
                difference=path[-1]["fund"]-path[-1]["benchmark"],
                samples=len(active),expected=max(0,len(sessions)-1),rf_samples=len(fund_excess),
                fund_vol=scaled(sample_vol(portfolio_returns)),benchmark_vol=scaled(sample_vol(benchmark_returns)),
                tracking_error=scaled(active_vol),information_ratio=ratio(active,active_vol),
                fund_sharpe=ratio(fund_excess,sample_vol(fund_excess)),
                benchmark_sharpe=ratio(index_excess,sample_vol(index_excess)),alpha=alpha,beta=beta)


def institutional_levels(rows):
    """Chain the fund's published investment P&L against prior total NAV (flows already removed)."""
    values={}
    wealth=1.
    prior=None
    for row in sorted(rows,key=lambda r:r["session"]):
        day=str(row["session"])
        nav=row["nav"]
        if nav is None or nav<=0:
            values[day]=None
        elif prior is None:
            wealth=1.
            values[day]=wealth
        elif row["pnl"] is None:
            values[day]=None
        else:
            wealth*=1+float(row["pnl"]/prior)
            values[day]=wealth
        prior=nav if values[day] is not None else None
    return values


def report(db, portfolio, as_of=None):
    if portfolio not in PORTFOLIOS:
        raise ValueError("Choose the SAIX or institutional portfolio")
    cutoff=date.fromisoformat(str(as_of)).isoformat() if as_of else None
    default="benchmark-1" if portfolio=="saix" else "sp-500"
    data=dict(portfolio=PORTFOLIOS[portfolio],key=portfolio,default=default,comparisons={},
              book_through=None,risk_free="New York Fed SOFR Index",risk_free_through=max(sofr_levels()),
              risk_free_source=SOFR_SOURCE)
    if portfolio=="saix":
        if not db.execute("SELECT to_regclass('paper_book.saix_eod')").fetchone()[0]:
            return data
        rows=db.execute("""SELECT s.session,(s.snapshot->>'nav_per_share')::numeric,
                  (s.snapshot->>'benchmark_value')::numeric FROM paper_book.saix_eod s
                JOIN paper_book.portfolio p USING(portfolio_id)
                WHERE p.name=%s AND (%s::date IS NULL OR s.session<=%s) ORDER BY s.session""",
                (PORTFOLIOS[portfolio],cutoff,cutoff)).fetchall()
        fund={str(day):float(nav) if nav else None for day,nav,_ in rows}
        levels={str(day):float(px) for day,_,px in rows if px}
        result=compare(fund,levels,sofr_levels())
        if result:
            data["comparisons"][default]=dict(**result,name="SAIX Ten-Stock Reference Index",
                basis="20 reference shares per stock · USD price return",role="Official tracking benchmark")
    else:
        if not db.execute("SELECT to_regclass('paper_book.institutional_eod')").fetchone()[0] or not db.execute(
                "SELECT EXISTS(SELECT FROM paper_book.institutional_eod)").fetchone()[0]:
            return data
        history=institutional.report(db)["daily"]
        fund=institutional_levels([row for row in history if not cutoff or str(row["session"])<=cutoff])
        if not fund:
            return data
        indices=db.execute("""SELECT b.slug,b.name,b.methodology,i.instrument_id,e.effective_from,e.effective_to
            FROM paper_book.benchmark_eligibility e JOIN paper_book.portfolio p USING(portfolio_id)
            JOIN paper_book.benchmark b USING(slug) JOIN paper_ref.security_master i ON i.provider_symbol=b.level_symbol
            AND i.instrument_type='INDEX' AND i.quote_currency='USD'
            WHERE p.name=%s AND e.purpose='Comparison' ORDER BY b.name""",(PORTFOLIOS[portfolio],)).fetchall()
        for slug,name,basis,iid,begin,stop in indices:
            levels={str(s):float(px) for s,px in db.execute("""SELECT session,close FROM paper_ref.resolved_price
                        WHERE instrument_id=%s AND session BETWEEN %s AND %s AND close>0""",
                        (iid,max(min(fund),str(begin)),min(max(fund),str(stop)) if stop else max(fund)))}
            result=compare(fund,levels,sofr_levels())
            if result:
                data["comparisons"][slug]=dict(**result,name=name,basis=f"USD {basis.lower()}",
                                                role="Whole-fund comparator")
    data["book_through"]=max(fund) if fund else None
    if default not in data["comparisons"] and data["comparisons"]:
        data["default"]=next(iter(data["comparisons"]))
    return data

