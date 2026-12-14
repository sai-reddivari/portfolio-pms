"""Research and policy screens. Scenario controls change only the local comparison."""
from decimal import Decimal
import json
from itertools import product

from .views import e, metric, page, table, usd


from .names import display_name

# The URL identifies the market within the event, including its exact strike.
CONTRACTS = {
    "KXFED-27JAN-T4.50": ("Will the upper bound of the federal funds rate be above 4.50% following the January 27, 2027 meeting?",
                          "https://kalshi.com/markets/kxfed/fed-funds-rate/kxfed-27jan"),
    "KXGDP-27JAN28-T1.0": ("Will Q4 US GDP growth be above 1.0%?",
                           "https://kalshi.com/markets/kxgdp/us-gdp-growth/kxgdp-27jan28"),
}


def contract_link(ticker, title=None):
    market = CONTRACTS.get(ticker)
    if market is None:
        return e(title or ticker)
    question, event_url = market
    return f'<a href="{e(event_url)}?op_market_ticker={e(ticker)}">{e(title or question)}</a>'


def algorithm_html(data, offline=False, portfolio=None):
    title={"saix":"SAIX Rebalancing Policy","usdjpy":"USD/JPY Execution Policies"}.get(portfolio,"Trading Algorithms")
    body=f"<h1>{title}</h1><p>Each policy is assigned to a portfolio and a strategy sleeve. Open the portfolio to inspect its decisions and fills.</p>"
    for row in data["algorithms"]:
        if portfolio and not row["key"].startswith(portfolio+"-"):
            continue
        path=("saix-full-replication.html" if offline else "/saix") if row["key"].startswith("saix") else ("usdjpy.html" if offline else "/usdjpy")
        mapping=(f'<a href="{path}">{e(display_name(row["portfolio"]))}</a> / {e(row["strategy"])}' if row["portfolio"] else "Awaiting portfolio assignment")
        anchor={"saix-replication-v1":"saix-policy","usdjpy-forward-v1":"fx-policy"}.get(row["key"],row["key"])
        body+=f'<section id="{e(anchor)}"><h2>{e(row["name"])}</h2><p>{mapping}</p><p>{e(row["purpose"])} {e(row["decision_rule"])} {e(row["execution"])}</p></section>'
    return page(title,body,offline)


def hedge_html(data, offline=False):
    body='<h1>Event Contract Hedge Research</h1><p>How much of a portfolio loss could the Fed and GDP contracts offset? Start with the institutional holdings stress, then change each contract outcome to see the protection bought and the loss that remains.</p>'
    tickets=data["tickets"]
    if not tickets:
        return page("Institutional Hedge Scenarios",body+"<p>No assessed tickets are available for this book.</p>",offline)
    current=data.get("current_stress")
    if current:
        base=Decimal(tickets[0]["assessment"]["stress_pnl"])
        updated=Decimal(current["stress_pnl"])
        body+=('<h2>Review Current Exposures</h2>'
            f'<p>The published holdings through {e(current["holdings_through"])} were revalued under the research shock using {e(current["price_date"])} marks. Cash and receivables are held flat.</p>'
            +'<div class="metrics">'+metric("Original reviewed stress",usd(base))+metric("Recalculated stock-book stress",usd(updated))+metric("Change",usd(updated-base))+'</div>')
        contributions=[]
        for symbol,t in current["terms"].items():
            impact=Decimal(t["quantity"])*Decimal(t["close"])*Decimal(t["shock"])
            contributions.append((impact,symbol,t["shock"]))
        shown = sorted(contributions)[:5]
        body+='<details><summary>Largest Contributors to the Stress</summary>'+table(["Instrument","Assumed shock","Modeled P&L"],
            ((symbol,f"{Decimal(shock):.2%}",usd(impact)) for impact,symbol,shock in shown),
            footer=("Displayed contributors", "", usd(sum(x[0] for x in shown))) if shown else None)+'</details>'
    elif data.get("incomplete"):
        body+=f'<p>Current stress requires review. {e(data["incomplete"])}</p>'
    for t in tickets:
        a=t["assessment"]
        body+=f'<section><h2>{e(t["strategy"])} / Hedge</h2><h3>{contract_link(t["ticker"], t.get("title"))}</h3><p>{e(a["residual_risk"])}</p>'
        body+=table(["Proposed trade","Quantity","Price limit","Max loss incl. fees","Net gain if it pays","Status"],
            [(str(t["side"])+" · "+t["ticker"],t["quantity"],usd(t["limit_price"]),usd(a["max_loss"]),usd(a["net_if_win"]),t["state"])])
        body+=f'<details><summary>Inspect Paper Ticket</summary><p>{e(t["ticket_id"])} · Decision {e(t["decision_at"])} · '+(f'Booking #{e(t["booking_id"])}' if t["booking_id"] else 'No booked fill')+'</p>'
        if t.get("reason"): body+=f'<p>{e(t["reason"])}</p>'
        body+=f'<p>Stress measured on {e(a["price_date"])} · holdings through {e(a["holdings_through"])} · premium at risk {e(a["max_loss_nav_bp"])} bp of fund NAV.</p></details></section>'
    baseline=tickets[0]["assessment"]
    if len(tickets)==2 and all(t["assessment"]["stress_pnl"]==baseline["stress_pnl"] and t["assessment"]["holdings_through"]==baseline["holdings_through"] for t in tickets):
        body+='<h2>Combined Portfolio Stress</h2><p>Hold the underlying shock fixed and choose how the two contracts settle. Figures use the proposed quantities at their limits and include modeled fees. This combines a holdings stress with terminal contract payouts.</p>'
        base=Decimal(baseline["stress_pnl"])
        rows=[]
        for outcomes in product((False,True),repeat=2):
            gain=sum(Decimal(t["assessment"]["net_if_win" if hit else "net_if_miss"]) for t,hit in zip(tickets,outcomes))
            rows.append(("Pays" if outcomes[0] else "Misses","Pays" if outcomes[1] else "Misses",usd(base),usd(gain),usd(base+gain)))
        values=[]
        for t in tickets:
            a=t["assessment"]
            values.append({"pays":str(a["net_if_win"]),"misses":str(a["net_if_miss"]),"omit":"0"})
        chosen_base=Decimal(current["stress_pnl"]) if current else base
        body+='<div class="hedge-sim" data-payouts="'+e(json.dumps(values))+'" data-underlying="'+str(chosen_base)+'"><div class="grid-tools">'
        for idx,t in enumerate(tickets):
            body+=f'<label>{e(t["ticker"])}<select class="outcome"><option value="omit">Exclude this hedge</option><option value="pays">Pays</option><option value="misses">Misses</option></select></label>'
        body+=('</div><p>Combined stress using latest available holdings <strong class="combined" aria-live="polite">'+usd(chosen_base)+'</strong></p></div>'
            '<script>(()=>{const box=document.currentScript.previousElementSibling;const values=JSON.parse(box.dataset.payouts);'
            'box.onchange=()=>{let total=Number(box.dataset.underlying);box.querySelectorAll("select").forEach((v,i)=>{total+=Number(values[i][v.value]);});'
            'box.querySelector(".combined").textContent=total.toLocaleString("en-US",{style:"currency",currency:"USD"});};})();</script>')
        body+='<details><summary>Original Ticket Sizing Scenarios</summary>'+table([tickets[0]["ticker"],tickets[1]["ticker"],"Underlying stress","Hedge P&L","Combined P&L"],rows)+"</details>"
        body+='<p>Use the limits to see the maximum protection the proposed size can deliver. A rate or growth contract can miss its threshold even when the holdings lose value.</p>'
    return page("Institutional Hedge Scenarios",body,offline)


def comparison_table(rows):
    if not rows:
        return ""
    fmt=lambda value:f"{value:.2%}"
    return ('<h2>Strategy Benchmarks</h2><p>Matched closing dates. Sleeve returns include investment income and remove capital transfers. The S&amp;P 500 price index excludes dividends; the US Corporate Index includes income.</p>'+
        table(["Core sleeve","Comparison index","Index basis","From close","To close","Sleeve return","Index return","Difference (pp)"],
              ((r["strategy"],r["benchmark"],r["basis"],r["start"],r["end"],fmt(r["sleeve_return"]),fmt(r["benchmark_return"]),f'{100*r["difference"]:+.2f}') for r in rows)))
