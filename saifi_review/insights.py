"""Reconcile published paper evidence at build time. No credentials, network or account writes."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal as D
from html import escape, unescape
from pathlib import Path
import re
import decisions as research_ui

HERE = Path(__file__).parent
FX = "USD/JPY Portfolio"
FUND = "Institutional Multi-Strategy"
RETAIL = "Prediction Markets Retail Trading"
ETF = "SAIX ETF Portfolio"
BOOKS = {FUND:"Multi-Strategy", RETAIL:"Events & Perps", ETF:"SAIX Index Tracker"}


def grid(page):
    rows = page.split("<tbody>",1)[1].split("</tbody>",1)[0]
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", rows, re.S):
        yield {k:unescape(v) for k,v in re.findall(r'data-key="([^"]+)" data-value="([^"]*)"',row)}


def require(test):
    if not test:
        raise ValueError("Trading Insights evidence changed. Review the snapshot and findings.")


def money(n, yen=False):
    return ("−" if n < 0 else "") + (f"¥{abs(n):,.0f}" if yen else f"${abs(n):,.2f}")


def yen(s):
    return D(s.replace("¥","").replace("−","-").replace(",",""))


def fx_review(page, ledger):
    table = page.split("Entry ID</th>",1)[1].split("</tbody>",1)[0]
    durations = defaultdict(list)
    used = set()
    for row in re.findall(r'<tr>(.*?)</tr>',table,re.S):
        a,b,start,end,units,fee,net = [unescape(s) for s in re.findall(r'<td>([^<]*)</td>',row)]
        buy,sell = ledger[a], ledger[b]
        require(a!=b and not used.intersection([a,b]) and buy["action"]=="BUY" and sell["action"]=="SELL")
        require(buy["quantity"]==sell["quantity"]==units.replace(",","") and buy["portfolio"]==sell["portfolio"]==FX)
        require(sum(D(t["fee"]) for t in (buy,sell))==yen(fee))
        require(sum(D(t["principal"]) for t in (buy,sell))-yen(fee)==yen(net))
        hours = (datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()/3600
        require(hours in (13,14))
        durations[int(hours)].append(yen(net))
        used.update((a,b))
    require(used == {k for k,t in ledger.items() if t["portfolio"]==FX})
    pnl = [x for group in durations.values() for x in group]
    winners = [p for p in pnl if p>0]
    losers = [p for p in pnl if p<0]
    spread = yen(re.search(r'Modeled spread cost</[^>]+>\s*<td[^>]*>([^<]+)',page)[1])
    fees = sum(D(ledger[k]["fee"]) for k in used)
    gross = sum(pnl)+spread+fees
    require((gross,fees,spread,len(winners),len(losers),sum(winners))==(-6687,1760,3520,45,43,11282))
    row_html = "".join(f'<tr><td>{h} hours</td><td>{len(vals)}</td><td>{sum(x>0 for x in vals)}</td><td>{money(sum(vals),True)}</td></tr>' for h,vals in sorted(durations.items()))
    return f'''<div class="ti-hero">
    <div class="ti-label">USD/JPY · Historical simulation · Oct 22, 2025 – Oct 21, 2026</div>
    <h1>45 of 88 trades made money. The strategy still lost ¥11,967.</h1>
    <p>The average loss was more than twice the average gain. Even with free execution, this dollar–yen strategy would have lost ¥6,687 on the same trades.</p>
    <div class="ti-result">
    <div><span>45 winning trades</span><strong>+{money(sum(winners),True)}</strong>
    <div class="ti-track"><div style="width:{abs(sum(winners)/sum(losers))*100:.2f}%"></div></div>{money(sum(winners)/len(winners),True)} average gain</div>
    <div><span>43 losing trades</span><strong>{money(sum(losers),True)}</strong>
    <div class="ti-track"><div style="background:#f1abb3;width:100%"></div></div>{money(sum(losers)/len(losers),True)} average loss</div></div>
    </div><div class="ti-grid">
    <section><h2>Execution costs accounted for 44% of the loss</h2>
    <p>Reduce the spread and commissions together while holding the signals and trade sizes fixed.</p>
    <label for="ti-costs">Share of modeled costs <output id="ti-percent">100%</output></label>
    <input type="range" id="ti-costs" min="0" max="100" step="5" value="100">
    <div class="ti-math" aria-live="polite"><span>Before costs <b>−¥6,687</b></span>
    <span>Spread <b id="ti-spread">−¥3,520</b></span><span>Fees <b id="ti-fees">−¥1,760</b></span>
    <span>Net result <b id="ti-net">−¥11,967</b></span></div>
    <p class="ti-note">The spread models the difference between buying and selling prices. Each round trip used $1,000 of exposure.</p></section>
    <section><h2>Longer trades accounted for more of the loss</h2>
    <table><thead><tr><th>Time held</th><th>Trades</th><th>Wins</th><th>Net result</th></tr></thead><tbody>{row_html}</tbody></table>
    <p>New York’s clock change shifts the time between the Tokyo entry and New York exit. Timing and season move together, so these results alone cannot tell us whether exiting earlier would help.</p>
    <a href="usdjpy.html#ti-roundtrips">Inspect all 88 entry and exit pairs →</a></section>
    </div>'''


@dataclass(frozen=True)
class Decision:
    """Keep purpose, decision source and evidence separate from the book and its execution."""
    booking: str
    source: str
    evidence: str
    originator: str | None = None
    researcher: str | None = None
    approved_by: str | None = None
    mandate: str | None = None
    proposal_id: str | None = None

    @property
    def role(self):
        # A holding's economic role is known even when its original author isn't.
        return {
            "Rules-based overlay":"Automated hedge",
            "Reviewed scenario":"Research hedge",
            "Core":"Core portfolio",
            "Event Trading":"Event positions",
            "Perps":"Directional futures",
            "Weather rules":"Weather strategy",
        }.get(self.source,self.source)


def attribution(t, overlays):
    k=t["booking_id"]
    if k in overlays:
        return Decision(k,"Rules-based overlay","operations.html#overlay", mandate=t['strategy'])
    if t["price_source"]=="FINAL_PAYOUT":
        return Decision(k,"Settlement","retail.html")
    if t["portfolio"]==FX:
        return Decision(k,"Model replay","usdjpy.html")
    if t["portfolio"]==ETF:
        return Decision(k,"Index replication","saix-full-replication.html")
    if t["sub_strategy"]=="Chicago Temperature":
        return Decision(k,"Weather rules","chicago.html")
    if t["portfolio"]==FUND and t["sub_strategy"]=="Hedge":
        return Decision(k,"Reviewed scenario","hedge-research.html")
    if t["portfolio"]==FUND and t["sub_strategy"]=="Core":
        return Decision(k,"Core","investment-team.html",mandate=t["strategy"])
    if t["portfolio"]==RETAIL and t["strategy"] in ("Event Trading","Perps"):
        return Decision(k,t["strategy"],"retail.html")
    raise ValueError(f"Review the portfolio role for booking {k}")


CONTEXT = {
    FUND: """<div class="ti-context">
    <p><strong>Core portfolio</strong> · Three simulated portfolio managers follow simple rules for global macro, US equities and fixed income. Their holdings stand in for an investor’s existing portfolio. <a href="investment-team.html#mandates">View their mandates →</a></p>
    <p><strong>Research hedges</strong> · The December 10 review led to the Fed and GDP trades. The Fed trade sits in fixed income. TLT belongs to global macro, where the rules separately check long yields and Fed decisions.</p>
    <p><strong>Automated hedges</strong> · The trial allowed one purchase per sleeve and $50 per trade including fees. The oil and gold trades used $99.94 of the $100 trial budget. <a href="#ti-overlays">Inspect both trades →</a></p></div>""",
    RETAIL: """<p>The Payoff Lab uses reviewed links between specific events, including the Lutnick deadlines and the football playoffs. It recalculates payouts as you change size. Chicago follows separate weather rules. <a href="retail.html#related-contracts">Test a hedge against a holding →</a></p>""",
    ETF: """<p>The tracker rebalances to match its index. It runs without an event hedge. <a href="factor-risk.html">Inspect its six factor exposures →</a> · <a href="saix-rebalancing-policy.html">Review the trading rules →</a></p>""",
}


def receipts(positions, ledger, decisions):
    html=[]
    for k in sorted(k for k,d in decisions.items() if d.source=="Rules-based overlay"):
        t=ledger[k]
        asset,market = {"3201":("Exxon","Brent crude"),"3204":("GLD","Gold")}[k]
        pos,=[p for p in positions if p["portfolio"]==FUND and p["symbol"]==t["symbol"] and p["sub_strategy"]=="Hedge"]
        paid = -D(t["principal"])+D(t["fee"])
        require((k,t['symbol'],paid) in {('3201','KXBRENTD-26DEC1717-T83.50',D('50.00')),('3204','KXGOLDW-26DEC1817-T3594.99',D('49.94'))})
        require(D(t["quantity"])==D(pos["quantity"]) and t["outcome"]=="NO" and paid==D(pos["basis"]))
        require(D(pos['market_value'])-paid==D(pos['itd_pnl']))
        html.append(f'''<section><div class="ti-label">{escape(t["strategy"])} · {escape(t["date"])}</div>
        <h3>{market} protection for {asset}</h3><p>{t["quantity"]} NO contracts · {money(D(t["price"]))} each · {money(D(t["fee"]))} fees</p>
        <p>{escape(pos["name"])}</p>
        <div class="ti-math"><span>Paid <b>{money(paid)}</b></span><span>Open P&amp;L <b>{money(D(pos["itd_pnl"]))}</b></span>
        <span>If NO wins <b>+{money(D(t["quantity"])-paid)}</b></span><span>If YES wins <b>{money(-paid)}</b></span></div>
        <a href="trades.html#booking_id={k}">Check booking #{k} →</a></section>''')
    return "".join(html)


def contributors(positions, ledger, decisions):
    panels=[]
    for code in BOOKS:
        ps=[p for p in positions if p["portfolio"]==code]
        ts=[t for t in ledger.values() if t["portfolio"]==code]
        pnl=lambda p:D(p["itd_pnl"])
        grouped=defaultdict(list)
        for p in ps: grouped[p["strategy"]].append(p)
        groups="".join(f'<span>{escape(s)} <b>{money(sum(map(pnl,vals)))}</b></span>' for s,vals in grouped.items())
        sources=defaultdict(list)
        rows=[]
        for p in sorted(ps,key=pnl):
            fills=[t for t in ts if all(t[key]==p[key] for key in ("symbol","strategy","sub_strategy","account"))]
            require(fills)
            links=" ".join(f'<a href="trades.html#booking_id={k}">#{k}</a>' for k in [t["booking_id"] for t in fills])
            d=decisions[fills[0]['booking_id']]
            require(all(decisions[t["booking_id"]].source == d.source for t in fills))
            sources[d.role].append(p)
            rows.append(f'''<tr><td>{escape(p["symbol"])}</td><td>{escape(p["strategy"])}</td>
            <td><a href="{d.evidence}">{d.role}</a></td><td>{p["price_date"]}</td>
            <td>{money(pnl(p))}</td><td>{links}</td></tr>''')
        origin_groups="".join(f'<span>{escape(s)} <b>{money(sum(map(pnl,vals)))}</b></span>' for s,vals in sources.items())
        panels.append(f'''<div data-ti-book="{KEYS[code]}">
        {CONTEXT[code]}
        <div class="ti-math" data-ti-by="strategy">{groups}</div>
        <div class="ti-math" data-ti-by="source" hidden>{origin_groups}</div>
        <p>Of {len(ps)} current holdings, <strong>{escape(max(ps,key=pnl)["symbol"])}</strong> contributed the most and <strong>{escape(min(ps,key=pnl)["symbol"])}</strong> lost the most.
        Across the full book, {len(ts)} transaction records include <strong>{money(sum(D(t["fee"]) for t in ts))}</strong> in fees.</p>
        <div class="scroll" tabindex="0"><table><thead><tr><th>Ticker</th><th>Strategy</th><th>Portfolio role</th><th>Mark date</th><th>P&amp;L</th><th>Bookings</th></tr></thead>
        <tbody>{''.join(rows)}</tbody></table></div></div>''')
    return "".join(panels)


def scenarios(page):
    """Keep conditional outcomes for unfilled proposals out of the ledger totals."""
    saved = page.split('id="screen"',1)[1]
    rows = re.findall(r'<details class="saved-card"><summary>([^<]+)</summary>(.*?)</details>', saved, re.S)
    require(len(rows)==7)
    for title,body in rows:
        sleeve, risk, contract, status = unescape(title).split(' · ')
        require(status=='Declined')
        rationale, decision = re.findall(r'<p>(.*?)</p>',body,re.S)
        explanation = unescape(decision.split('</b> · ',1)[1])
        values = re.findall(r'<strong>([^<]+)</strong>',body)
        before, pay, miss = (D(v.replace('−','-').replace('$','').replace(',','')) for v in values)
        require(miss < before < pay)
        yield sleeve,risk,contract,unescape(rationale),explanation,before,pay,miss


def declined(page):
    options,cards=[],[]
    for index,(sleeve,risk,contract,rationale,explanation,before,pay,miss) in enumerate(scenarios(page)):
        options.append(f'<option value="{index}">{escape(risk)} · {escape(contract)}</option>')
        cards.append(f"""<div data-alternative="{index}" {'' if not index else 'hidden'}>
        <h3>{escape(sleeve)} · {escape(risk)}</h3>
        <p>{escape(unescape(rationale))}</p><p><b>Why the strategy declined</b> · {escape(explanation)}</p>
        <div class="ti-math"><span>Unhedged loss <b>{money(before)}</b></span>
        <span>Loss if it pays <b>{money(pay)}</b></span><span>Loss if it misses <b>{money(miss)}</b></span></div>
        <p>Under this shock, a payout reduces the loss by <b>{money(pay-before)}</b>. A miss adds <b>{money(before-miss)}</b> to the loss.</p></div>""")
    return f"""<h2>Why the strategy declined seven proposed hedges</h2>
    <section><p>Revisit one candidate at a time. Each uses its own saved stress test. No trade was booked and these outcomes are hypothetical.</p>
    <label>Exposure and proposed contract <select id="ti-declined">{''.join(options)}</select></label>
    {''.join(cards)}<a href="operations.html#screen">Inspect the saved research →</a></section>"""


def evidence(pages):
    trades=list(grid(pages["trades.html"]))
    positions=list(grid(pages["positions.html"]))
    ledger={t["booking_id"]:t for t in trades}
    require(len(ledger)==len(trades)==254 and len(positions)==51)
    overlays=set(re.findall(r'trades.html#booking_id=(\d+)',pages["operations.html"].split('id="overlay"')[1].split('id="screen"')[0]))
    require(overlays=={"3201","3204"})
    decisions={k:attribution(t,overlays) for k,t in ledger.items()}
    return positions,ledger,decisions


KEYS = {ETF:"saix", FUND:"multi-strategy", RETAIL:"events", FX:"usdjpy"}
NAMES = {ETF:"SAIX Index Tracker", FUND:"Multi-Strategy", RETAIL:"Events & Perps", FX:"USD/JPY"}


def navigation():
    links = ''.join(f'<a href="insights.html#{key}">{escape(NAMES[code])}</a>' for code,key in KEYS.items())
    links+='<a href="insights.html#research">Research Decisions</a>'
    return f'<section class="nav-insights"><h2><a href="insights.html">Trading Insights</a></h2>{links}</section>'


def signed(value):
    return ('+' if value>0 else '') + money(value)


def comparison(left,right):
    """Show proportional magnitudes using one scale per pair."""
    largest = max(abs(left[1]), abs(right[1]))
    bars=[]
    for title,n,display,note in (left,right):
        color = '#f1abb3' if n<0 else '#77d6c1'
        bars.append(f"""<div><span>{title}</span><strong>{display}</strong>
        <div class="ti-track"><div style="background:{color};width:{abs(n)*100/largest:.2f}%"></div></div>{note}</div>""")
    return '<div class="ti-result">'+''.join(bars)+'</div>'


def tracker(page,ps):
    table=page.split('Matched Closes and Cumulative Returns</summary>')[1].split('</tbody>')[0]
    points=re.findall(r'<tr><td>([\d-]+)</td><td>([+-][\d.]+)%</td><td>([+-][\d.]+)%</td>',table)
    require(len(points)==55 and points[0]==('2026-09-30','+0.00','+0.00') and points[-1]==('2026-12-16','-17.27','-17.13'))
    require(sorted(set(row[0] for row in points))==[row[0] for row in points])
    series=[]
    for date,f,b in points:
        gap=D(f)-D(b)
        series.append(f'<span data-close="{date}" data-fund="{f}%" data-index="{b}%" data-gap="{gap:+.2f} pp"></span>')
    stocks=sorted(ps,key=lambda p:D(p["itd_pnl"]))
    require([p['symbol'] for p in stocks[:3]]==['COIN','SNOW','HOOD'] and len(ps)==10)
    worst=sum(D(p['itd_pnl']) for p in stocks[:3])
    drag=sum(min(D(p['itd_pnl']),0) for p in ps)
    rows=''.join(f'<tr><td>{p["symbol"]}</td><td>{money(D(p["itd_pnl"]))}</td></tr>' for p in stocks[:3])
    bars=comparison(('Paper ETF',-1727,'−17.27%','Full replication'),('Ten-stock index',-1713,'−17.13%','Reference basket'))
    return f"""<div class="ti-hero"><div class="ti-label">SAIX Index Tracker · Sep 30 – Dec 16, 2026</div>
    <h1>SAIX fell 17.27% and finished just 0.14 percentage points behind its index.</h1>
    <p>The fund aims to match ten stocks. The index itself lost 17.13%, so the decline tells us much more about the stocks than about how closely the fund tracked them.</p>{bars}</div>
    <div class="ti-grid"><section><h2>Compare the fund and index at any close</h2>
    <p>Move through 55 trading days. Both returns start at the September 30 close.</p>
    <label for="ti-day">Valuation date <output id="ti-date">Dec 16, 2026</output></label>
    <input id="ti-day" type="range" min="0" max="54" value="54"><div hidden>{''.join(series)}</div>
    <div class="ti-math" aria-live="polite"><span>Fund <b id="ti-fund"></b></span><span>Index <b id="ti-index"></b></span><span>Difference <b id="ti-gap"></b></span></div>
    <p class="ti-note">Difference in percentage points (pp) uses the displayed returns. The fund measures return per share to account for investor deposits and withdrawals.</p>
    <a href="performance-saix.html">See the tracking history →</a></section>
    <section><h2>Three stocks produced {worst/drag:.0%} of gross losses</h2>
    <p>Coinbase, Snowflake and Robinhood led the decline. These are dollar losses through December 16, before gains elsewhere in the portfolio.</p>
    <table><thead><tr><th>Stock</th><th>Loss since inception</th></tr></thead><tbody>{rows}</tbody></table>
    <a href="saix-full-replication.html">Follow a rebalance from cash to trades →</a></section></div>"""


def multi(ps):
    core=[p for p in ps if p['sub_strategy']=='Core']
    require(len(core)==26 and all(p['price_date']=='2026-12-16' for p in core))
    by_sleeve=defaultdict(lambda:D(0))
    for p in core:
        by_sleeve[p['strategy']]+=D(p['itd_pnl'])
    stocks=sum(D(p['itd_pnl']) for p in core if p['symbol'] in ('CAT','MSFT'))
    bonds=by_sleeve['US Fixed Income']
    require(stocks==D('-235146.77') and bonds==D('54546.86') and sum(by_sleeve.values())==D('-378086.58'))
    bars=comparison(('Caterpillar and Microsoft',stocks,signed(stocks),'Two US equity holdings'),('Fixed income',bonds,signed(bonds),'Six bond funds'))
    controls=''.join(f'<label><input type="checkbox" checked data-sleeve="{v}"> {escape(k)}<b>{signed(v)}</b></label>' for k,v in by_sleeve.items())
    return f"""<div class="ti-hero"><div class="ti-label">Multi-Strategy · Core positions through Dec 16, 2026</div>
    <h1>Bond gains offset {bonds/-stocks:.0%} of the loss on just two stocks.</h1>
    <p>Caterpillar and Microsoft lost $235,147 together. By November 30, 63% of that loss had already occurred. The first recorded hedges came on December 10. The later index screen covered both stocks as part of a basket and declined the trade.</p>{bars}</div>
    <div class="ti-grid"><section><h2>Which parts of the fund drove the loss?</h2>
    <p>Choose which groups to include in the total. Each keeps its original position sizes.</p>
    <div class="ti-choices">{controls}</div>
    <div class="ti-sum">Selected core holdings <b aria-live="polite" id="ti-sleeve-total"></b></div>
    <p class="ti-note">Totals cover 26 core holdings since inception. The four event hedges appear separately below.</p></section>
    <section><h2>What the hedge screen could catch</h2>
    <p>AI-assisted research informed the risk scenarios. The recurring screen uses fixed rules to match current holdings to eight market families. It can spot a shared market exposure across these stocks, but it cannot anticipate a company-specific loss.</p>
    <p>The December 17 run checked 788 markets. Index and rate contracts require review. Only oil and gold qualify for automatic paper trades.</p>
    <a href="#ti-overlays">Check the payouts on oil and gold →</a>
    <a href="hedge-research.html#size-hedge">Test a larger Fed hedge →</a></section></div>"""


def events(ps,ledger):
    open_pnl=sum(D(p['itd_pnl']) for p in ps)
    futures=sum(D(p['itd_pnl']) for p in ps if p['strategy']=='Perps')
    sports=sum(D(p['itd_pnl']) for p in ps if p['sub_strategy']=='Sports')
    closed={t['symbol'] for t in ledger.values() if t['portfolio']==RETAIL and t['action']=='SETTLE'}
    require(not closed.intersection(p['symbol'] for p in ps) and len(closed)==2)
    settled=sum(D(t['principal'])-D(t['fee']) for t in ledger.values() if t['portfolio']==RETAIL and t['symbol'] in closed)
    total=open_pnl+settled
    require({p['symbol']:D(p['quantity']) for p in ps if p['sub_strategy']=='Sports'}=={'KXNCAAF-27-ND':338,'KXNCAAF-27-WAKE':335})
    require((total,futures,sports,settled)==(D('6.868029'),D('6.671029'),D('-15.525'),D('2.16')))
    bars=comparison(('Perpetual futures',futures,signed(futures),'Three open positions'),('All event contracts',total-futures,signed(total-futures),'Open and settled contracts'))
    rows=''.join(f'<tr><td>{label}</td><td>{signed(value)}</td></tr>' for label,value in [('Open events incl. weather',open_pnl-futures),('Settled oil and gold',settled),('Perpetual futures',futures)])
    return f"""<div class="ti-hero"><div class="ti-label">Events &amp; Perps · Paper book through Dec 17, 2026</div>
    <h1>Perpetual futures contributed $6.67 of the book’s $6.87 gain.</h1>
    <p>The event contracts nearly broke even. Gains on settled oil and gold contracts offset losses across the open event positions. Most of the remaining gain came from a short Bitcoin position.</p>{bars}</div>
    <div class="ti-grid"><section><h2>Settled trades added $2.16</h2>
    <p>Open positions alone show a $4.71 gain. Include the two completed contracts to reconcile the account.</p>
    <table><thead><tr><th>Source</th><th>Profit or loss</th></tr></thead><tbody>{rows}</tbody></table>
    <label class="ti-toggle"><input type="checkbox" id="ti-settled" data-open="{open_pnl}" data-total="{total}" checked> Include settled contracts</label>
    <div class="ti-sum"><span id="ti-scope">Full book</span><b id="ti-event-total" aria-live="polite"></b></div>
    <a href="retail.html">Check the account balance →</a></section>
    <section><h2>Two football positions share an early exit risk</h2>
    <p>The book holds 338 Notre Dame and 335 Wake Forest title contracts. A quarterfinal loss would eliminate either team’s chance to win the title.</p>
    <p>For Notre Dame, ten contracts on missing the semifinals cost $3.15 in the saved scenario. An early exit pays $10, reducing the loss by $6.85. If the team advances, the hedge costs $3.15 even if it later loses.</p>
    <p class="ti-note">This proposed hedge is outside the booked results.</p><a href="retail.html#related-contracts">Resize the hedge in the Payoff Lab →</a></section></div>"""


def equity_review(ps,ledger,operations):
    pair=[p for p in ps if p['symbol'] in ('CAT','MSFT')]
    require(len(pair)==2 and len([p for p in ps if p['strategy']=='US Equities' and p['sub_strategy']=='Core'])==8)
    require(sorted(t['date'] for t in ledger.values() if t['portfolio']==FUND and t['symbol'] in ('CAT','MSFT'))==['2026-10-01']*2)
    require(sorted(t['date'] for t in ledger.values() if t['portfolio']==FUND and t['sub_strategy']=='Hedge')==['2026-12-10']*2+['2026-12-16']*2)
    prior=sum(D(p['itd_pnl'])-D(p['mtd_pnl']) for p in pair)
    exposure=sum(D(p['exposure']) for p in pair)
    require((prior,exposure)==(D('-147634.59'),D('740765.02')))
    require('8 market families screened' in operations and '788 markets inspected' in operations)
    row=operations.split('US Equities · 8 US stocks · NO KXINXU-',1)[1].split('</details>')[0]
    require('Declined' in row and 'one beta purchase' in row)
    before,pay,miss=[D(v.replace('−','-').replace('$','').replace(',','')) for v in re.findall('<strong>(.*?)</strong>', row)]
    require((before,pay-before,before-miss)==(D('-31921.79'),199,50))
    return f"""<section class="ti-history"><h2>The December screen found a hedge too small to cover even 1% of the modeled loss</h2>
    <div class="ti-steps">
    <div><div class="ti-label">Oct 1 – Nov 30 · Holdings</div><h3>{money(prior)} before December</h3>
    <p>The simulated equity manager bought <a href="trades.html#booking_id=24">Caterpillar</a> and <a href="trades.html#booking_id=19">Microsoft</a> on October 1. By November 30 the pair had already incurred 63% of its loss through December 16.</p>
    <p class="ti-note">November’s closing result equals the pair’s loss since purchase minus its December loss.</p></div>
    <div><div class="ti-label">Dec 10 &amp; 16 · Paper trades</div><h3>Four hedges targeted other risks</h3>
    <p>The first recorded hedges covered Fed and GDP outcomes. Automated rules later added oil and gold contracts. None specifically covered these two stocks.</p>
    <a href="#ti-overlays">Inspect the automated trades →</a></div>
    <div><div class="ti-label">Dec 17 · Saved review</div><h3>Eight stocks, one index test</h3>
    <p>The screen tested a joint decline across all eight US stocks. The S&amp;P 500 contract could offset {money(pay-before)} of a {money(-before)} loss ({(pay-before)/-before:.2%}). A miss would cost another {money(before-miss)}. The sleeve had also used its one allowed purchase.</p>
    <a href="#ti-equity-test">Compare both outcomes →</a></div></div>
    <p class="ti-note">The two stocks still represented {money(exposure)} on December 16. The rules screen for shared market risk. Either stock can fall while the index stays above the contract threshold. We cannot verify continuous screening in October or November or say that an earlier hedge would have prevented these losses.</p></section>"""


def overview():
    entries={
        ETF:('The fund fell 17.27% but tracked its index closely.', 'The ten-stock index lost 17.13%. Compare both returns across 55 closes to separate the market decline from the tracking gap.', 'Compare returns'),
        FUND:('Two stocks lost $235,147. Most of that loss came before the first recorded hedge.', 'Trace the timing of the losses and see why the December review declined an index hedge for eight stocks.', 'Review hedge coverage'),
        RETAIL:('Futures contributed $6.67 of a $6.87 gain.', 'Separate the open positions from two settled contracts, then see how an early playoff exit could affect the book.', 'Reconcile the gain'),
        FX:('45 of 88 trades made money. The strategy still lost ¥11,967.', 'The average loss was more than twice the average gain. Test the same historical trades with lower execution costs.', 'Test execution costs'),
    }
    cards=[]
    for code,(title,desc,action) in entries.items():
        cards.append(f'<a href="#{KEYS[code]}"><span class="ti-label">{escape(NAMES[code])}</span><h2>{title}</h2><p>{desc}</p><b>{action} →</b></a>')
    return f"""<div class="ti-overview"><h1>What drove each portfolio’s result?</h1>
    <p>Explore four paper portfolios. Check how closely the fund tracked its index, what the hedges covered, which trades earned money and how much execution cost.</p>
    <div class="ti-grid">{''.join(cards)}</div><p><a href="insights.html#research">Research Decisions · Compare seven declined hedges →</a></p></div>"""


def render(pages):
    positions,ledger,decisions=evidence(pages)
    holdings=lambda code:[p for p in positions if p['portfolio']==code]
    views={
        ETF: tracker(pages['performance-saix.html'],holdings(ETF)),
        FUND: multi(holdings(FUND)),
        RETAIL: events(holdings(RETAIL),ledger),
        FX: fx_review(pages["usdjpy.html"],ledger),
    }
    leads=''.join(f'<article data-view="{KEYS[c]}" hidden>{body}</article>' for c,body in views.items())
    history=equity_review(holdings(FUND),ledger,pages['operations.html'])
    return f'''<style>{(HERE/'insights.css').read_text()}</style>
    <div class="ti"><div class="ti-top"><div class="ti-label">Trading Insights · Paper records · Dec 17, 2026</div>
    <a href="insights.html" id="ti-back" hidden>All portfolios →</a></div>
    {overview()}{leads}{research_ui.research(research_ui.portfolio(holdings(FUND)),scenarios(pages['operations.html']),money)}
    <div data-view="multi-strategy" hidden>{history}</div>
    <div id="ti-holdings" hidden>
    <h2 id="ti-contributors">Trace each open position to its trades</h2>
    <section><div class="ti-controls"><label>Group totals by <select id="ti-group"><option value="source">Portfolio role</option><option value="strategy">Strategy</option></select></label></div>
    <p class="ti-note">Profit and loss since inception, for positions still held. Start dates and position sizes vary. Closed positions and account cash are excluded. Fees are shown for context and should not be deducted again.</p>
    {contributors(positions,ledger,decisions)}
    <p class="ti-note">Open a booking to check the fill. Portfolio role describes why a position is in the book. The original decision maker was not recorded for every trade.</p></section></div>
    <div data-view="multi-strategy" hidden>
    <h2 id="ti-overlays">Two automated hedges cost $99.94 and still await settlement</h2>
    <p>Both contracts were open at the snapshot. Compare their gains or losses at settlement with the change in the protected holdings over the same period. A contract can miss even if the holding falls.</p>
    <div class="ti-grid">{receipts(positions,ledger,decisions)}</div>
    <p class="ti-note">Each scenario shows contract profit or loss after fees, excluding the underlying holding. A NO contract pays $1 when the answer is no.</p>
    <div id="ti-equity-test">{declined(pages['operations.html'])}</div></div></div>
    <script>{(HERE/'insights.js').read_text()}</script>'''
