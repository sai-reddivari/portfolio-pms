"""Read-only version of the decision review, evaluated against the pinned export."""
import sys
from pathlib import Path
from decimal import Decimal as D
from html import escape
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from saifi_decisions import policy as p

def portfolio(positions):
    rows={s:{} for s in p.CAP}
    for h in positions:
        if h['sub_strategy']!='Core':
            continue
        sym=h['symbol']
        dest=rows[h['strategy']]
        p.check(sym not in dest and h['price_date']=='2026-12-16' and D(h['quantity'])*D(h['price'])==D(h['market_value']),'Review price, holdings or date')
        dest[sym]=dict(qty=h['quantity'],value=h['market_value'])
    data=p.assess(rows)
    p.check(data['core']==D('9126555.49') and len(data['positions'])==26,'Unexpected opening book')
    return data

def mandates(data):
    rows=[]
    for x in data['limits']:
        flag='Review' if x['excess'] else 'Within range'
        rows.append(f"""<tr><td>{escape(x['name'])}</td><td>{x['weight']:.2f}%</td>
            <td>{x['low']}–{x['high']}%</td><td>{flag}</td></tr>""")
    basket=data['limits'][-1]
    p.check([x for x in data['limits'] if x['excess']]==[basket],'Review changes in mandate diagnostics')
    return f"""<div id="mandates"><h2>Three bond funds exceed the proposed concentration limit</h2>
    <p><b>Multi-Strategy · December 16 close · Policy {p.VERSION}</b></p>
    <p>LQD, VCIT and VCSH make up {basket['weight']:.2f}% of invested fixed income. Moving ${basket['excess']:,.2f} from these funds into other holdings in the same sleeve would bring the group to 65% at these prices. This is a review estimate. No order was placed.</p>
    <div style="overflow:auto"><table><thead><tr><th>Investment</th><th>Weight</th><th>Review band</th><th>Finding</th></tr></thead>
    <tbody>{''.join(rows)}</tbody></table></div>
    <p>The fund targets 40% macro, 35% equities and 25% fixed income, with three percentage points of room on either side. Sleeve weights use the ${data['core']:,.2f} invested core. Each holding uses its own sleeve as the denominator. Cash and hedges are separate.</p>
    <p>These three fixed-rate corporate bond funds share credit risk. Their combined target is 60%. A five-point allowance accommodates price drift. Before trading, check the <a href="operations.html#core">pending 120-share LQD trim</a>, refresh prices and account for reinvestment and turnover. The limit flags increases for review.</p>
    <details><summary>Who identifies the risk and who can act?</summary>
    <p><b>Risk Research Director</b> · Review the fund, each sleeve, exposures shared across sleeves and individual holdings. Identify risks the investor wants to retain.</p>
    <p><b>Hedge Research</b> · Within risk research, find contracts, check settlement terms, explain how the hedge can fail and compare costs, available size and outcomes against no trade.</p>
    <p><b>Overlay Portfolio Manager</b> · Compare competing proposals, protect the budget, explain selection or rejection and plan entry and exit. The local paper workflow requires investor approval. Scheduled research cannot submit orders.</p></details>
    <p><a href="insights.html#research">Compare seven declined proposals →</a></p></div>"""

def research(data,records,money):
    options,panels=[],[]
    for j,(sleeve,risk,contract,rationale,reason,base,pay,miss) in enumerate(records):
        baseline=p.stress(data,risk=='GLD')
        p.check(baseline[sleeve]==base,'Saved stress differs from the funding sleeve')
        total=sum(baseline.values())
        win,loss=pay-base,miss-base
        name={'KXINXU':'S&amp;P 500','KXFEDDECISION':'Fed hike','KXBRENTD':'Brent oil','KXWTI':'WTI oil','KXNOTE10Y':'10-year yield','KXGOLDD':'Daily gold','KXGOLDW':'Weekly gold'}[contract.split()[1].split('-')[0]]
        options.append(f'<option value="{j}" {"selected" if "KXINXU" in contract else ""}>{escape(risk)} · {name}</option>')
        rows=''
        for label,initial in (('Contract alone',D(0)),(sleeve,base),('Fund',total)):
            rows+=f'<tr><td>{escape(label)}</td><td>{money(initial)}</td><td>{money(initial+win)}</td><td>{money(initial+loss)}</td></tr>'
        panels.append(f"""<div data-review="{j}" hidden><div class="ti-hero"><div class="ti-label">Multi-Strategy · Declined · {name}</div>
        <h1>A payout would offset {100*win/abs(base):.2f}% of the sleeve’s loss</h1>
        <p>{escape(rationale)} The contract could save {money(win)} if it paid or add {money(-loss)} to the loss if it missed.</p>
        <div class="ti-result"><div>Without a new hedge<strong>{money(total)}</strong>Fund stress</div>
        <div>With a payout<strong>{money(total+win)}</strong>Fund stress</div></div></div>
        <h2>What the contract would change</h2><section><b>{escape(contract)} · {win-loss:,.0f} contracts</b>
        <div style="overflow:auto"><table><thead><tr><th>Scope</th><th>No trade</th><th>Pays</th><th>Misses</th></tr></thead><tbody>{rows}</tbody></table></div>
        <p><b>Why the strategy passed</b> · {escape(reason)}</p>
        <p class="ti-note">Each row includes the same proposed trade once. The fund includes the sleeve. These are conditional outcomes after costs. No fill or subsequent return is assumed.</p></section></div>""")
    return f"""<article data-view="research" hidden><h2>Research Decisions · Seven hedges the strategy declined</h2>
    <label>Compare a proposal <select id="ti-review">{''.join(options)}</select></label>
    {''.join(panels)}
    {budget_demo(data)}
    <details><summary>How the fund loss is calculated</summary><p>Apply the December 17 review to 26 holdings marked December 16. TLT falls 2%, TIP, IGOV and EMB fall 0.75%, VCSH falls 0.25%, FLOT falls 0.1% and all other holdings fall 1% except GLD. GLD falls 2% in gold tests and stays flat otherwise. Add the three sleeve results rounded to cents. Existing hedges and cash stay flat. The stress is an illustration.</p></details>
    <p><a href="investment-team.html#mandates">Check the fund limits →</a> · <a href="operations.html#screen">Read the original research →</a></p></article>"""


def budget_demo(data):
    """Run the same sizing policy with synthetic liquidity, isolated from the paper account."""
    base=p.stress(data)['US Equities']
    p.check(base==D('-31921.79'),'Check equity scenario')
    panels=[]
    for depth in [249, 50000]:
        cases=p.compare(dict(price='.30',depth=depth,target_loss=-base),0,0,25000)
        cards=[]
        for name,(annual,cap,_) in p.POLICIES.items():
            x=cases[name]
            cards.append(f"""<div><b>{name}</b><br>${annual:,} a year · ${cap:,} per trade
            <h3>{x['qty']:,} contracts</h3>Cost with fees <b>${x['cost']:,.2f}</b><br>
            Net gain if paid <b>${x['pays']:,.2f}</b></div>""")
        panels.append(f"""<div class="ti-steps" data-depth="{depth}" data-max="{cases['Conservative']['qty']}" hidden>{''.join(cards)}</div>""")
    return f"""<section id="ti-budgets" style="margin-top:1rem">
    <div class="ti-label">S&amp;P 500 · Separate sizing simulation</div>
    <h2>A larger budget only helps if more contracts are available</h2>
    <p>Keep the same ${-base:,.2f} loss on eight stocks. Try a hypothetical index contract at 30¢ with a $1 payout. Change the quantity for sale to see when the budget starts to matter.</p>
    <label>Contracts available <select id="ti-depth"><option value="249">249</option><option value="50000">50,000</option></select></label>
    {''.join(panels)}
    <label for="ti-size">Try a smaller order within the conservative limit <output id="ti-units" for="ti-size"></output></label>
    <input type="range" id="ti-size" min="0" max="249" value="249">
    <div class="ti-math" aria-live="polite"><span>No hedge<b>−${-base:,.2f}</b></span><span>Cost with fees<b id="ti-cost"></b></span><span>With payout<b id="ti-pays"></b></span><span>Without payout<b id="ti-misses"></b></span></div>
    <p class="ti-note">Modeled US equity results include the contract once. The stocks can fall without the index crossing the payout threshold. Assumes $25,000 cash, unused budgets and a modeled fee of 1.47¢ per contract rounded up to the next cent in total. This exercise cannot place an order or change the recorded decision.</p></section>"""
