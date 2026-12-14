"""Institutional dashboard observations from booked sleeve accounts and dated index closes."""
from collections import defaultdict
from datetime import date, timedelta

from .institutional import _sum
from .portfolio_comparison import compare, ratio, sample_vol, scaled, sofr_levels
from ..market_data.price_history import trading_days
from ..strategies.saix import START as SAIX_REFERENCE_DATE

COMPARATORS = {"US Equities": "sp-500", "US Fixed Income": "us-corporate-bonds"}


def funded_levels(observations):
    """Chain investment P&L, pricing net cash transfers at the opening of their effective day."""
    levels = {}
    prior_nav = 0
    wealth = 1.0
    for day, (nav, pnl) in sorted(observations.items()):
        if nav is None or pnl is None or prior_nav is None:
            levels[day] = None
            prior_nav = nav
            wealth = 1.0
            continue
        flow = nav - prior_nav - pnl
        opening = prior_nav + flow
        if opening > 0:
            wealth *= 1 + float(pnl / opening)
            levels[day] = wealth
        elif nav or pnl:
            levels[day] = None
        prior_nav = nav
    return levels


# JPX cash market holidays published by Japan Exchange Group.
# https://www.jpx.co.jp/english/corporate/about-jpx/calendar/index.html
JPX_2026 = set("01-01 01-02 01-12 02-11 02-23 03-20 04-29 05-04 05-05 05-06 "
               "07-20 08-11 09-21 09-22 09-23 10-12 11-03 11-23 12-31".split())


def _sessions(start, end, currency):
    if start > end or currency not in {"USD", "JPY"}:
        return []
    if start.year == end.year == 2026 and currency == "USD":
        return sorted(trading_days(str(start), str(end)))
    result = []
    for offset in range((end-start).days+1):
        day = start+timedelta(days=offset)
        if day.weekday()>=5:
            continue
        if day.year == 2026 and currency == "JPY":
            if day.strftime("%m-%d") not in JPX_2026:
                result.append(str(day))
        elif day.year == 2026 and currency == "USD":
            result.extend(trading_days(str(day),str(day)))
        elif day.year == 2025 and day.month == 12:
            # Only the final 2025 close is required to anchor the 2026 YTD return.
            if day.day != (31 if currency == "JPY" else 25):
                result.append(str(day))
    return result


def market_stats(levels, currency, cutoff, risk_start, *, book=False, index_inception=None):
    days = sorted(d for d, px in levels.items() if d <= cutoff and px is not None and px > 0)
    empty = dict(as_of=None, daily=None, mtd=None, ytd=None, period=None, vol=None,
                 sharpe=None, samples=0, rf_samples=0, start=risk_start)
    if not days:
        return empty
    last = days[-1]
    end = date.fromisoformat(cutoff)
    last_date = date.fromisoformat(last)
    def period_before(start):
        if last_date < start:
            return None
        anchors = _sessions(start-timedelta(days=10), start-timedelta(days=1), currency)
        if not anchors or not levels.get(anchors[-1]) or any(px is None for d, px in levels.items() if anchors[-1] < d <= last):
            return None
        return levels[last] / levels[anchors[-1]] - 1
    month_start = end.replace(day=1)
    year_start = month_start.replace(month=1)
    if index_inception:
        risk_start = index_inception
    sample_days = [d for d in days if risk_start <= d]
    calendar = _sessions(date.fromisoformat(risk_start),last_date,currency)
    day_pairs = [(a,b) for a,b in zip(calendar, calendar[1:]) if levels.get(a) and levels.get(b)]
    series, excess = [], []
    rf = sofr_levels() if currency == 'USD' else {}
    for a, b in day_pairs:
        change = levels[b]/levels[a] - 1
        series.append(change)
        if a in rf and b in rf:
            excess.append(change - (rf[b]/rf[a] - 1))
    period = None
    if sample_days and not any(x is None for d,x in levels.items() if risk_start <= d <= last):
        if book:
            period = levels[last]-1
        else:
            # Each local benchmark uses the first observed close on/after the fund's opening.
            period = levels[last]/levels[sample_days[0]]-1 if len(sample_days)>=2 else None
    nearby = _sessions(last_date-timedelta(days=10),last_date,currency)
    daily = None
    if len(nearby)>=2 and nearby[-1]==last and levels.get(nearby[-2]):
        daily = levels[last]/levels[nearby[-2]]-1
    if book and len(days)==1 and last==risk_start:
        daily = levels[last]-1
    ytd = period_before(year_start)
    if (book or index_inception) and str(year_start) <= risk_start <= last:
        if book or risk_start in days:
            ytd = period
    return dict(as_of=last, daily=daily, mtd=period_before(month_start), ytd=ytd,
                period=period, vol=scaled(sample_vol(series)) if len(series)>=20 else None,
                sharpe=ratio(excess,sample_vol(excess)) if len(excess)>=20 else None,
                samples=len(series), rf_samples=len(excess), start=sample_days[0] if sample_days else None)


def benchmark_history(db, earliest, cutoff):
    directory=db.execute("""SELECT b.slug,b.name,b.methodology,i.instrument_id,i.quote_currency
            FROM paper_book.benchmark b LEFT JOIN paper_ref.security_master i ON i.provider_symbol=b.level_symbol
            AND i.instrument_type='INDEX' ORDER BY b.name""").fetchall()
    result={}
    for slug,name,method,iid,currency in directory:
        origin = None
        if slug=="benchmark-1":
            origin = SAIX_REFERENCE_DATE
            prices=db.execute("""SELECT session,sum(value) FROM paper_book.saix_basket_prices
                    WHERE session BETWEEN %s AND %s AND priced_members=10
                    GROUP BY session""",(earliest,cutoff))
            currency='USD'
        elif iid is not None:
            prices=db.execute("""SELECT session,close FROM paper_ref.resolved_price
                    WHERE instrument_id=%s AND session BETWEEN %s AND %s AND close>0""",(iid,earliest,cutoff))
        else:
            prices=()
        result[slug]=dict(name=name,basis=method,currency=currency, inception=str(origin) if origin else None,
                          levels={str(s):float(close) for s,close in prices})
    return result


def enrich(db, result):
    history = result.pop('_leaf_history', None)
    if history is None:
        from .institutional import report
        history = report(db, result['as_of'], with_sleeve_history=True)['_leaf_history']
    cutoff=result['as_of']
    inception=str(result['daily'][0]['session'])
    year_anchor=date.fromisoformat(cutoff).replace(month=1,day=1)-timedelta(days=10)
    indices=benchmark_history(db,min(str(year_anchor),inception),cutoff)
    book={str(r['session']):(r['nav'],r['pnl']) for r in result['daily']}
    result['market_comparison']=[dict(name=result['portfolio'],currency='USD',basis='Fund P&L including income',
            **market_stats(funded_levels(book),'USD',cutoff,inception,book=True))]
    for key,index in indices.items():
        result['market_comparison'].append(dict(name=index['name'],currency=index['currency'],basis=index['basis'],
                slug=key,**market_stats(index['levels'],index['currency'],cutoff,inception,index_inception=index['inception'])))
    strategies=defaultdict(list)
    for leaf in result['sleeves']:
        strategies[leaf['strategy']].append(leaf)
    def summarize(leaves, index):
        ids={leaf['sleeve_id'] for leaf in leaves}
        groups=defaultdict(list)
        for (day,sid),amounts in history.items():
            if sid in ids:
                groups[str(day)].append(amounts)
        observations={d:(_sum(v[0] for v in group),_sum(v[1] for v in group)) for d,group in groups.items()}
        levels=funded_levels(observations)
        stats=market_stats(levels,'USD',cutoff,inception,book=True)
        pair=compare(levels,index['levels'],sofr_levels()) if index else None
        return dict(nav=_sum(s['nav'] for s in leaves),ytd_pnl=_sum(pnl for d,(_,pnl) in observations.items() if d[:4]==cutoff[:4]),
                    period=stats['period'],vol=stats['vol'],sharpe=stats['sharpe'],samples=stats['samples'],
                    matched_fund=pair['period_fund'] if pair else None,
                    matched_index=pair['period_benchmark'] if pair else None,
                    matched_start=pair['start'] if pair else None, matched_end=pair['end'] if pair else None,
                    alpha=pair['alpha'] if pair and pair['rf_samples']>=20 else None,
                    beta=pair['beta'] if pair and pair['rf_samples']>=20 else None,
                    benchmark=index['name'] if index else None)
    result['strategy_performance']=[]
    for name,leaves in strategies.items():
        index=indices.get(COMPARATORS.get(name))
        row=dict(name=name,**summarize(leaves,index))
        row['children']=[dict(name=s['sub_strategy'],**summarize([s],index if s['sub_strategy']=='Core' else None)) for s in leaves]
        result['strategy_performance'].append(row)
    result['market_risk_start']=inception
    carried = [p for p in result["positions"] if p.get("mark_status")=="Prior session"]
    result["carried_marks"] = {"count":len(carried),"dates":sorted({str(p["price_date"]) for p in carried})}
    return result
