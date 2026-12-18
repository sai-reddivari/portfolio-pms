"""Rolling, rules-based event hedge research. Only paper fills can be enabled."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from hashlib import sha256
import json
import re

from ..accounting.hedge_orders import SHOCKS, fee
from ..accounting.overlay_execution import LIMIT, capacity, prior_orders, commit_paper
from ..market_data.price_history import DATABASE
from ..accounting.strategy import INSTITUTIONAL
from ..market_data.kalshi import read_json, NEW_YORK
from ..retail_tickets import capture, price_binary
from ..storage import pm_registry, event_store

# Fixed research hypotheses, rolling open-market discovery within each series.
# Proxy-specific shocks are illustrative, never a prediction of joint outcomes.
SCREENS = [
    ('Global Macro', ('TLT',), 'KXUST30AM', 'YES', '30Y U.S. Treasury',
     'Higher long yields can reduce the value of the long Treasury position.',
     'TLT holds a basket. Its losses can precede or outlast the yield fixing.'),
    ('Global Macro', ('GLD',), 'KXGOLDW', 'NO', 'candlestick for gold',
     'A fall in gold can reduce the value of GLD. Model a 2% GLD loss for this test.',
     'The ETF closes before the gold observation. The price can recover in that hour.'),
    ('US Fixed Income', ('IEF','LQD','VCIT'), 'KXNOTE10Y', 'YES', '10Y US Treasury Yield',
     'Intermediate Treasuries and corporate bonds share exposure to a rise in Treasury yields.',
     'Credit spreads can widen even if the Treasury yield misses the strike.'),
    ('US Equities', ('XOM',), 'KXWTI', 'NO', 'WTI crude oil',
     'A lower oil price can reduce upstream earnings at Exxon.',
     'Oil is only a proxy. Refining, natural gas and company news also move the stock.'),
    ('US Equities', ('MSFT','JPM','AMZN','XOM','UNH','CAT','PG','NEE'),
     'KXINXU','NO','end-of-day S&P 500',
     'A broad market decline can hit all eight US stocks together.',
     'These eight stocks can lose money even if the S&P 500 finishes above the threshold.')
]
SCREENS.extend([
    ('Global Macro', ('GLD',), 'KXGOLDD', 'NO', 'candlestick for gold',
     'Compare the next daily gold observation with the weekly hedge on GLD.',
     'A daily close may miss an intraday fall or a decline later in the week.'),
    ('US Equities', ('XOM',), 'KXBRENTD', 'NO', 'candlestick for brent crude oil',
     'Brent offers another oil benchmark for Exxon’s upstream exposure.',
     'Brent and WTI can diverge. Exxon also earns refining and gas revenue.'),
    ('Global Macro', ('TLT',), 'KXFEDDECISION', 'YES', 'Hike of more than 25bps',
     'An unusually large policy hike could put pressure on long Treasuries.',
     'A change in the policy rate is distinct from its level. Long yields can rise without a hike.')
])
RISKS = {'KXGOLDD':'gold','KXGOLDW':'gold','KXWTI':'oil','KXBRENTD':'oil',
         'KXFEDDECISION':'rates','KXFED':'rates','KXNOTE10Y':'rates','KXUST30AM':'rates',
         'KXINXU':'equities'}
# Auto mode permits direct gold and oil proxy screens only. Fed path, rates
# and equity breadth remain available to review with the same diagnostics.
AUTO = {'KXGOLDD','KXGOLDW','KXWTI','KXBRENTD'}
MAX_SPREAD = D('.05')


def exposures(db):
    day = db.execute('SELECT max(session) FROM paper_book.institutional_eod').fetchone()[0]
    rows = db.execute("""SELECT s.name,i.symbol,h.quantity,h.market_value
        FROM paper_book.position_performance_eod h JOIN paper_book.sleeve s USING(sleeve_id)
        JOIN paper_book.listed_instrument i USING(instrument_id)
        JOIN paper_book.portfolio p ON p.portfolio_id=h.portfolio_id
        WHERE p.name=%s AND h.session=%s AND h.quantity<>0 ORDER BY 1,2""",(INSTITUTIONAL,day)).fetchall()
    risk = {}
    for sleeve,symbol,quantity,value in rows:
        risk.setdefault(sleeve,{})[symbol]=dict(qty=str(quantity),value=float(value),
            stress=float(value*SHOCKS[symbol]))
    hedges = [dict(ticker=t,outcome=o,units=q,cost=float(c)) for t,o,q,c in db.execute("""
        SELECT h.ticker,h.outcome,h.quantity,h.cost_basis FROM paper_book.positions h
        JOIN paper_book.portfolio p USING(portfolio_id) WHERE p.name=%s ORDER BY 1""",(INSTITUTIONAL,))]
    cash = db.execute("""SELECT sum(c.amount) FROM paper_book.cash_entry c
        JOIN paper_book.booking b USING(booking_id) JOIN paper_book.portfolio p USING(portfolio_id)
        WHERE p.name=%s""",(INSTITUTIONAL,)).fetchone()[0]
    return dict(session=day.isoformat(),sleeves=risk,hedges=hedges,cash=float(cash),
                purchases=prior_orders(db))


def select_chain(series, outcome, terms):
    """Only complete pages. Never let an incomplete chain win a best-strike comparison."""
    response = read_json('/markets',dict(series_ticker=series,status='open',limit=1000))
    if response.get('cursor'):
        raise ValueError('Incomplete market chain.')
    chain = response['markets']
    now = datetime.now(UTC)
    candidates = []
    fed = series=='KXFEDDECISION'
    for m in chain:
        event = m['event_ticker']
        suffix = '-H26' if fed else r'-T\d+(?:\.\d+)?'
        if (not re.fullmatch(series+r'-[A-Z0-9]+',event) or not re.fullmatch(event+suffix,m['ticker'])
                or terms not in m['rules_primary'] or m['status']!='active'):
            continue
        expiry = datetime.fromisoformat(m['close_time'])
        if not now+timedelta(minutes=10)<expiry<=now+timedelta(days=62):
            continue
        bid = D(str(m.get('yes_bid_dollars') or 0))
        ask = D(str(m.get('yes_ask_dollars') or 1))
        price = ask if outcome=='YES' else 1-bid
        if 0 < bid < ask < 1 and (fed or D('.10')<=price<=D('.30')):
            candidates.append((expiry,ask-bid,abs(price-D('.20')),m['ticker'],m))
    return (min(candidates,key=lambda c:c[:4])[4] if candidates else None), len(chain)


def _terms(m):
    return {k:m.get(k) for k in ('ticker','event_ticker','strike_type','floor_strike',
                                 'rules_primary','rules_secondary','open_time','close_time',
                                 'market_type','notional_value_dollars','exchange_index')}


def _quote(e, series, outcome, now):
    """Use the REST depth receipt clock, never the listing's metadata clock as quote time."""
    m = e['market']
    status = e['exchange_status']
    indices = [x for x in status.get('exchange_index_statuses',[])
               if x.get('exchange_index')==m['exchange_index']]
    if len(indices)!=1 or not all(s.get('trading_active') is True and s.get('exchange_active') is True
                                  for s in (status,indices[0])):
        raise ValueError('Trading status is unavailable for this exchange.')
    observed = datetime.fromisoformat(e['observed_at'])
    if (e['series_ticker']!=series or m['status']!='active' or m['market_type']!='binary'
            or m.get('is_provisional') or D(m['notional_value_dollars'])!=1
            or not datetime.fromisoformat(m['open_time'])<=observed<=now<observed+timedelta(seconds=30)
            or now+timedelta(minutes=10)>=datetime.fromisoformat(m['close_time'])
            or datetime.fromisoformat(m['updated_time'])>observed):
        raise ValueError('Market identity, hours or quote receipt invalid.')
    if not e['yes_bid'] or not e['no_bid']:
        raise ValueError('Both sides require positive size.')
    for p,q in (e['yes_bid'],e['no_bid']):
        if not 0<D(p)<1 or not D(q).is_finite() or D(q)<=0:
            raise ValueError('Invalid top of book.')
    spread = 1-D(e['yes_bid'][0])-D(e['no_bid'][0])
    if spread<=0:
        raise ValueError('Locked or crossed book.')
    waiver = m.get('fee_waiver_expiration_time')
    if waiver and datetime.fromisoformat(waiver)>observed:
        raise ValueError('Fee waiver requires separate review.')
    fill,problem = price_binary(dict(side=outcome,budget_usd=LIMIT),e)
    if not fill:
        raise ValueError(problem)
    qty,px,fees = fill
    if series!='KXFEDDECISION' and not D('.10')<=px<=D('.30'):
        raise ValueError('Offer moved outside research screen.')
    depth = D(e['no_bid' if outcome=='YES' else 'yes_bid'][1])
    return qty,px,fees,spread,depth


def _overlap(book,series):
    return [h['ticker'] for h in book['hedges']
            if RISKS.get(h['ticker'].split('-',1)[0])==RISKS[series]]


def screen(spec,book):
    sleeve,names,series,outcome,terms,thesis,reason = spec
    held = book['sleeves'].get(sleeve,{})
    matched = [k for k in names if k in held and D(held[k]['qty'])>0]
    if not matched:
        return None,None,0
    exposure = sum(D(str(held[k]['value'])) for k in matched)
    selected,count = select_chain(series,outcome,terms)
    if selected is None:
        return None,None,count
    ticker = selected['ticker']
    e = capture(dict(product='BINARY',ticker=ticker))
    m = e['market']
    if _terms(m)!=_terms(selected):
        raise ValueError('Settlement terms changed during research.')
    qty,px,fees,spread,depth = _quote(e,series,outcome,datetime.now(UTC))
    cost = qty*px+fees
    stress = sum(D(str(h['stress'])) for h in held.values())
    focus_loss = -sum(D(str(held[k]['stress'])) for k in matched)
    if names==('GLD',):
        focus_loss = exposure*D('.02')
        stress -= focus_loss
    if focus_loss<=0:
        raise ValueError('No downside in the selected stress.')
    overlap = _overlap(book,series)
    gates = []
    if spread>MAX_SPREAD:
        gates.append('Spread exceeds 5¢.')
    if overlap:
        gates.append('Potential overlap with '+', '.join(overlap)+'.')
    offset = 100*(qty-cost)/focus_loss
    if offset<1 or offset>100:
        gates.append('Net payout falls outside 1–100% of targeted stress loss.')
    budget = capacity(book['purchases'],sleeve,cost)
    if budget:
        gates.append(budget)
    rule = m['rules_primary']
    if outcome=='NO':
        rule = rule.replace(' is above ', ' is at or below ').replace('resolves to Yes','pays on NO')
        if 'pays on NO' not in rule or 'at or below' not in rule:
            raise ValueError('Review the downside rule before displaying NO.')
    return dict(sleeve=sleeve,focus=' + '.join(matched) if len(matched)<=3 else f'{len(matched)} US stocks',
                exposure=float(exposure),thesis=thesis,ticker=ticker,outcome=outcome,series=series,
                target_loss=round(float(focus_loss),2),offset_pct=round(float(offset),2),overlap=overlap,
                rules=rule,status='Pass' if gates else 'Review',reason=' '.join([*gates,reason]),
                quantity=qty,price=float(px),fee=float(fees),depth=float(depth),spread=float(spread),
                cost=float(cost),stress=round(float(stress),2),if_pays=round(float(stress+qty-cost),2),
                if_misses=round(float(stress-cost),2),observed_at=e['observed_at'],
                inspected=count,close=m['close_time'],terms=_terms(m)),e,count


def _authorized_fixing(series, market, strike):
    """Freeze the auto-approved payoff shape while permitting new dates and strikes."""
    if not market.get('rules_secondary'):
        return False
    close = datetime.fromisoformat(market['close_time']).astimezone(NEW_YORK)
    day = f'{close:%B} {close.day}, {close.year}'
    if series=='KXWTI':
        start = r'If the daily settlement price for WTI crude oil\([A-Z][a-z]+ \d{4} contract\) on '
        expected = start+re.escape(f'{day} is above {strike} USD/Bbl, then the market resolves to Yes.')
        return bool(re.fullmatch(expected,market['rules_primary']))
    name,unit = ('brent crude oil','USD/Bbl') if series=='KXBRENTD' else ('gold','USD/t.oz')
    return (close.hour,close.minute)==(17,0) and market['rules_primary']==(
        f'If the close price of the 1-minute candlestick for {name} on {day} at 5:00 PM {close:%Z} '
        f'is above {strike} {unit}, then the market resolves to Yes.')


def _validate(idea,e,decision_at,now):
    series = idea['series']
    if (idea['status']!='Review' or series not in AUTO or idea['outcome']!='NO'
            or _terms(e['market'])!=idea['terms'] or idea['overlap']
            or not decision_at <= datetime.fromisoformat(e['observed_at']) <= now
            or not datetime.fromisoformat(idea['observed_at'])<=decision_at<=now
            or now-datetime.fromisoformat(idea['observed_at'])>timedelta(seconds=60)):
        raise ValueError('Unapproved proxy, changed terms or invalid execution clock.')
    m=e['market']
    # Allow only the reviewed strict threshold form, including unit and fixing date.
    strike = idea['ticker'].split('-T')[-1]
    if (m['strike_type']!='greater' or D(str(m['floor_strike']))!=D(strike)
            or not _authorized_fixing(series,m,strike)):
        raise ValueError('Unverified strike or settlement date.')
    qty,px,_,spread,depth = _quote(e,series,idea['outcome'],now)
    n = idea['quantity']
    if (qty<n or depth<n or px>D(str(idea['price'])) or spread>MAX_SPREAD
            or D(str(e['fee_multiplier']))!=1):
        raise ValueError('Depth, spread, fee schedule or offer moved outside decision limits.')
    fees=fee(n,px)
    cost=n*px+fees
    if cost>D(str(idea['cost'])) or n-cost>D(str(idea['target_loss'])):
        raise ValueError('Cost or coverage exceeds the approved bounds.')
    return n,px,fees


def _decision(ideas,book,now,execute):
    if not execute:
        return dict(state='OBSERVE',reason='Paper execution is disabled.')
    if book['session']!=now.astimezone(NEW_YORK).date().isoformat():
        return dict(state='PASS',reason='Wait for the current New York close.')
    for idea in ideas:
        if (idea['status']=='Review' and idea['series'] in AUTO
                and _authorized_fixing(idea['series'],idea['terms'],idea['ticker'].split('-T')[-1])):
            return dict(state='SELECTED',ticker=idea['ticker'],sleeve=idea['sleeve'],
                        reason='Largest eligible net stress offset in dollars. Other ideas are alternatives.')
    return dict(state='PASS',reason='No eligible incremental gold or oil hedge within the trial limits.')


def review(db, *, execute=False, database=DATABASE):
    with db.transaction():
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        book = exposures(db)
    session=book['session']
    ideas,proof,missing,discovery=[],{},[],[]
    for spec in SCREENS:
        try:
            idea,confirmation,count=screen(spec,book)
            discovery.append(dict(series=spec[2],inspected=count,selected=idea and idea["ticker"]))
            if not idea:
                continue
            ideas.append(idea)
            proof[idea['ticker']]=confirmation
        except Exception as exc:
            missing.append(spec[2]+' · '+(str(exc)[:120] if type(exc)==ValueError else 'Source unavailable'))
    now=datetime.now(UTC)
    at=now.isoformat()
    stress=round(sum(h['stress'] for sleeve in book['sleeves'].values() for h in sleeve.values()),2)
    held=', '.join(f"{h['units']} {h['outcome']} {h['ticker']}" for h in book['hedges'])
    if book['cash']<3*float(LIMIT) or (now.astimezone(NEW_YORK).date()-datetime.fromisoformat(session).date()).days>1:
        for i in ideas:
            i.update(status='Pass',reason='Refresh holdings and verify cash first. '+i['reason'])
    ideas.sort(key=lambda i: (i['status']!='Review', -(i['if_pays']-i['stress'])))
    summary=(f'Existing paper overlays include {held or "no tickets"}. Compare alternatives one at a time. '
             'One $50 all-in paper purchase per sleeve, $100 across the trial. The GLD test adds a 2% gold decline. '
             'Depth times are REST receipt times. Conditional savings do not estimate expected returns.')
    execution=_decision(ideas,book,now,execute)
    result=dict(at=at,session=session,stress=stress,ideas=ideas,summary=summary,unavailable=missing,
                discovery=discovery,execution=execution,prior_orders=book["purchases"])
    stamp=sha256(json.dumps(book,sort_keys=True).encode()).hexdigest()[:16]
    with db.transaction():
        if exposures(db)!=book:
            raise ValueError('Holdings changed during review')
        event_store.ingest(db,[dict(source='overlay_review',kind='research',key='institutional',
            session=session,event_at=at,received_at=at,payload=dict(book=book,review=result,proof=proof))])
        def save(agent,thesis,decision,strategy=None,sub=None):
            pm_registry.record(db,decision_id=f'{agent}/{at}',agent_key=agent,mode='contemporaneous',
                decided_at=now,as_of_at=now,exposure_ref='holdings/'+stamp,
                exposure_as_of=datetime.fromisoformat(session+'T16:00:00').replace(tzinfo=NEW_YORK),
                price_ref='overlay_review/'+at,price_as_of=now,thesis=thesis,decision=decision,
                strategy=strategy,sub_strategy=sub)
        for sleeve in book['sleeves']:
            slug=sleeve.lower().replace(' ','_')
            choices=[i for i in ideas if i['sleeve']==sleeve]
            notes=' '.join(i['status']+' '+i['ticker']+'. '+i['reason'] for i in choices)
            save(slug+'_overlay',notes or 'No verified market. Pass.',dict(ideas=choices,missing=missing),sleeve,'Hedge')
        save('head_of_overlay',summary,dict(ideas=ideas,unavailable=missing,decision=execution))
    if execution['state']=='SELECTED':
        idea=next(i for i in ideas if i['ticker']==execution['ticker'])
        try:
            evidence=capture(dict(product='BINARY',ticker=idea['ticker']))
            result['execution']=commit_paper(db,book,idea,evidence,now,database,exposures,_validate)
        except ValueError as exc:
            result['execution']=dict(execution,state='PASS',reason=str(exc)[:150])
        except Exception as exc:
            missing.append('Paper execution · '+type(exc).__name__)
            result['execution']=dict(execution,state='REVIEW',reason='Verify ledger and evidence before retry.')
    result['prior_orders']=prior_orders(db)
    return result
