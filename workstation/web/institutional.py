"""Present the institutional paper book and its three strategy sleeves."""
import csv
from calendar import monthrange
from datetime import date
from decimal import Decimal
from pathlib import Path

from ..market_data.price_history import trading_days
from ..reports.institutional import _sum
from .decision_support import contract_link
from .names import display_name
from .views import e, metric, page, table, usd

TARGETS = Path(__file__).resolve().parents[1] / "research" / "targets.csv"


def pending_targets():
    with TARGETS.open(newline="") as stream:
        return {"portfolio":"Institutional multi-strategy portfolio","status":"Awaiting booking",
                "targets":list(csv.DictReader(stream))}


def _date_label(month, daily):
    included = [str(row["session"]) for row in daily if str(row["session"]).startswith(month)]
    if not included:
        return month
    first, last = min(included), max(included)
    day = date.fromisoformat(last)
    if day.year == 2026:
        calendar = trading_days(f"{month}-01",f"{month}-{monthrange(day.year,day.month)[1]:02}")
        if first == min(calendar) and last == max(calendar):
            return month
    return f"{month} (partial, {first} – {last})"


def _pct(value):
    return "—" if value is None else f"{value:.2%}"


def _ratio(value):
    return "—" if value is None else f"{value:.2f}"


def oversight_grid(report, offline):
    day=report["as_of"]
    perf="performance-institutional.html" if offline else f"/performance?portfolio=institutional&amp;as_of={e(day)}"
    directory="benchmarks.html" if offline else "/benchmarks"
    research="hedge-research.html" if offline else "/hedge-research"
    markets=report.get("market_comparison",[])
    market=table(["Market","Ccy","As of","Daily","MTD","YTD","Since inception¹","Vol.²","Sharpe²"],
                 ((display_name(r["name"]),r["currency"] or "—",r["as_of"] or "—",_pct(r["daily"]),_pct(r["mtd"]),
                   _pct(r["ytd"]),_pct(r["period"]),_pct(r["vol"]),_ratio(r["sharpe"])) for r in markets))
    market+='<details><summary>Periods, risk and index methodology</summary>'
    market+=f'<p>¹ Fund returns include income and day-one P&L. The SAIX reference basket starts at its initial reference close. Other indices start at their first local close on or after {e(report.get("market_risk_start","fund inception"))}. For books and baskets launched this year, YTD begins at inception. Established indices require the preceding year-end close. Japanese indices are in yen.</p>'
    market+='<p>² Volatility and Sharpe use daily returns over the since-inception window, annualized using 252 sessions, with at least 20 matched observations. USD Sharpe uses matched New York Fed SOFR Index intervals. JPY Sharpe awaits local cash-rate history.</p>'
    market+=table(["Series","Return basis","Risk start","Vol. observations","SOFR observations"],
                  ((r["name"],r["basis"],r["start"] or "—",r["samples"],r["rf_samples"]) for r in markets))+'</details>'
    strategy_rows=report.get('strategy_performance',[])
    def strategy_table(data, label):
        footer = (label, usd(_sum(r["nav"] for r in data)), usd(_sum(r["ytd_pnl"] for r in data)),
                  "", "", "", "", "") if data else None
        return table(["Strategy","NAV","YTD P&L","Since inception","Vol.","Sharpe","Alpha²","Beta"],
                     ((r["name"],usd(r["nav"]),usd(r["ytd_pnl"]),_pct(r["period"]),_pct(r["vol"]),
                       _ratio(r["sharpe"]),_pct(r["alpha"]),_ratio(r["beta"])) for r in data), footer=footer)
    strategies=strategy_table(strategy_rows, "Fund total")
    strategies+='<details><summary>Sub-strategies and comparison indices</summary>'
    for r in strategy_rows:
        strategies+=f'<h3>{e(r["name"])}</h3>'
        if r["matched_start"]:
            strategies+=f'<p>{e(r["matched_start"])} – {e(r["matched_end"])} · Strategy {_pct(r["matched_fund"])} · {e(r["benchmark"])} {_pct(r["matched_index"])}</p>'
        else:
            strategies+='<p>No designated comparison index or matched return interval.</p>'
        strategies+=strategy_table(r["children"], r["name"] + " total")
    strategies+='<p>² Annualized alpha and beta use at least 20 matched daily USD excess returns. YTD P&L includes all activity since funding for strategies launched this year. Transfers are treated as start-of-day cash flows. A newly funded hedge sleeve can have a one-session return before it qualifies for annualized metrics.</p></details>'
    fills=report["fills"]
    booked_by_id={r['booking_id']:r for r in fills}
    proposals=report.get("trade_proposals",[])
    origins={"INSTITUTIONAL":"Opening allocation import", "INSTITUTIONAL_HEDGE":"Approved hedge research",
             "INSTITUTIONAL_CSV":"Book import", "OVERLAY_BETA_V1":"Event overlay beta",
             "CORE_PM_PAPER":"Core PM simulation", "KALSHI_PAPER_SETTLEMENT":"Event settlement"}
    proposal_ids={p['proposal_id'] for p in proposals}
    def origin(f):
        if f['external_id'] in proposal_ids:
            return 'PM closeout instruction'
        return origins.get(f['source'],f['source'])
    grouped={}
    for fill in fills:
        label=origin(fill)
        grouped[label]=grouped.get(label,0)+1
    activity=table(["Origin","Booked trades"],sorted(grouped.items()), footer=("All booked trades", len(fills)))
    if proposals:
        activity+=table(["Ticket","Shares","Execution"],((p["symbol"],p["signed_quantity"],
                 f'Booked #{p["booking_id"]}' if p["booking_id"] in booked_by_id else
                 f'Pending verified {p["execution_session"]} open') for p in proposals))
    activity+='<details><summary>Inspect booked trades</summary>'+table(
          ["Date","Strategy / sleeve","Instrument","Action","Qty","Price","Fee","Origin","Booking"],
          ((f["date"],f["sleeve"],f["symbol"],f["action"]+(" "+f["outcome"] if f["outcome"] else ""),
            f["quantity"],usd(f["price"]),usd(f["fee"]),origin(f),f["booking_id"]) for f in fills),
          footer=("Fees", "", "", "", "", "", usd(_sum(f["fee"] for f in fills)), "", ""))+'</details>'
    tickets=report.get("hedge_tickets",[])
    hedge=''
    for h in tickets:
        risk=h['assessment']
        linked=booked_by_id.get(h['booking_id'])
        title=linked["name"] if linked else h.get("title")
        hedge+=f'<h3>{contract_link(h["ticker"], title)}</h3><p>{e(h["strategy"])} · {e(h["side"])} × {e(h["quantity"])} · {e(h["state"])}'
        if linked:
            hedge+=f' #{e(linked["booking_id"])}'
        hedge+='</p>'+f'<p>{e(risk["residual_risk"])}</p>'+table(
            ["Premium + fee at risk","Unhedged stress","If hedge pays","If hedge misses"],
            [[usd(risk[k]) for k in ("max_loss","stress_pnl","stress_plus_win","stress_plus_miss")]])
        hedge+=f'<p class="panel-caption">Hypothetical portfolio shock at {e(risk["price_date"])} marks, with this hedge in isolation.</p>'
    if not tickets:
        hedge="<p>No hedge research ticket for the selected snapshot.</p>"
    exposures = []
    exposure_values = []
    nav = report["totals"]["nav"]
    for symbol, driver in (("TLT", "Long Treasury duration"), ("HYG", "High-yield credit spreads")):
        holdings = [p for p in report["positions"] if p["symbol"] == symbol]
        complete = all(p["market_value"] is not None for p in holdings)
        value = sum((p["market_value"] for p in holdings), Decimal(0)) if complete else None
        weight = value / nav if nav and value is not None else None
        exposure_values.append(value)
        exposures.append((symbol, driver, usd(value), _pct(weight)))
    selected_value = _sum(exposure_values)
    selected_weight = selected_value/nav if nav and selected_value is not None else None
    profile = (f'<p>Selected holdings at the {e(day)} valuation. A rise in long yields can hurt TLT. '
               'Widening credit spreads can hurt HYG even if the Fed leaves its policy rate unchanged.</p>'
               + table(["Holding", "Risk driver", "Market value", "Share of NAV"], exposures,
                       footer=("Selected holdings", "", usd(selected_value), _pct(selected_weight)))
               + '<p>The Fed hedge addresses one policy-rate outcome. The GDP overlay addresses weak growth across sleeves. '
                 'Use the neighboring scenarios to see how much loss remains when a hedge pays or misses.</p>')
    tabs = """<style>
    .institutional-dash .fund-performance{grid-column:1/-1}
    .fund-performance [role=tablist]{display:flex;gap:.5rem;margin:.7rem 0}
    .fund-performance [role=tab]{color:#2b4876;background:white;border:1px solid #aab6c8}
    .fund-performance [aria-selected=true]{color:white;background:#294c88}
    .fund-performance td:not(:first-child){white-space:nowrap;overflow-wrap:normal;font-variant-numeric:tabular-nums}
    .fund-performance tr>*:first-child{min-width:9rem}
    .fund-performance [hidden]{display:none}
    </style><div class="portfolio-dashboard institutional-dash" aria-label="Institutional oversight">
    <section class="fund-performance"><h2>Performance</h2>
    <div role="tablist" aria-label="Performance view">
    <button type="button" id="tab-markets" role="tab" aria-selected="true" aria-controls="perf-markets">Market Comparison</button>
    <button type="button" id="tab-strategies" role="tab" aria-selected="false" tabindex="-1" aria-controls="perf-strategies">Strategy Performance</button></div>"""
    tabs+=f'<div id="perf-markets" role="tabpanel" tabindex="0" aria-labelledby="tab-markets">{market}<p class="panel-links"><a href="{perf}">Fund vs. Benchmark Performance</a> · <a href="{directory}">Benchmark Directory</a></p></div>'
    tabs+=f'<div id="perf-strategies" role="tabpanel" tabindex="0" aria-labelledby="tab-strategies" hidden>{strategies}<p class="panel-links"><a href="#positions">Positions and Exposure</a></p></div></section>'
    controls="""<script>
    (() => {
        const buttons = [...document.querySelectorAll('.fund-performance [role=tab]')];
        function activate(chosen) {
            for (const tab of buttons) {
                const active = tab === chosen;
                tab.setAttribute('aria-selected', String(active));
                tab.tabIndex = active ? 0 : -1;
                document.getElementById(tab.getAttribute('aria-controls')).hidden = !active;
            }
        }
        for (const tab of buttons) {
            tab.addEventListener('click', () => activate(tab));
            tab.addEventListener('keydown', event => {
                if (!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
                event.preventDefault();
                const next = event.key === 'Home' ? buttons[0] : event.key === 'End' ? buttons[buttons.length-1] :
                    buttons[(buttons.indexOf(tab) + (event.key === 'ArrowLeft' ? -1 : 1) + buttons.length) % buttons.length];
                activate(next);
                next.focus();
            });
        }
    })();
    </script>"""
    return (tabs+f'<section><h2>Portfolio Risk Profile</h2>{profile}</section>'
            +f'<section><h2>Event Contract Hedge Research</h2>{hedge}<p class="panel-links"><a href="{research}">Review Event Contract Hedge Research</a></p></section></div><details><summary>Trade Activity and Pending Orders</summary>{activity}</details>'+controls)


def institutional_html(r, offline=False):
    out = f'<h1>{e(display_name(r["portfolio"]))}</h1>'
    if r.get("status") == "Awaiting booking":
        out += "<p>Proposed opening allocations · awaiting ledger booking</p>" + table(
            ["Sleeve","Sleeve allocation","Ticker","Name","Weight in sleeve"],
            ((t["sleeve"],f'{Decimal(t["sleeve_weight"]):.0%}',t["symbol"],t["name"],
              f'{Decimal(t["weight"]):.1%}') for t in r["targets"]))
        return page(r["portfolio"],out,offline)
    day = str(r["as_of"])
    out += f'<p>USD paper portfolio · valuation snapshot for {e(day)}</p>'
    out += '<p>Three core sleeves invest in global macro, US equities and US fixed income. An AI-assisted research workflow starts with the holdings, shocks their exposures and identifies Kalshi contracts with settlement conditions that could offset a sleeve or whole-fund loss. The original Fed and GDP scenarios show how a contract can miss the very loss it was meant to offset. The local paper desk also screens new contracts against the latest holdings and checks settlement rules, available size and cost.</p>'
    if not offline:
        out += ('<p class="panel-links"><a href="/operations#overlay">Event overlay decisions</a> · '
                '<a href="/operations#core">Core portfolio plans</a> · <a href="/investment-team">Investment team</a></p>')
        out += '<form><label>As of <select name="date">' + "".join(
            f'<option{" selected" if str(d) == day else ""}>{e(d)}</option>' for d in r["sessions"]
        ) + '</select></label> <button>View close</button></form>'
    carried = r.get("carried_marks",{})
    if carried.get("count"):
        out+=f'<p class="panel-caption">Partial valuation · {carried["count"]} positions use prior-session marks dated {e(", ".join(carried["dates"]))}. Returns through this snapshot are provisional.</p>'
    totals = r["totals"]
    out += '<div class="metrics">'+"".join(metric(label,usd(totals[k])) for k,label in (
        ("nav","Net assets"),("cash","Cash"),("market_value","Market value"),("receivable","Receivable"),
        ("pnl","Daily P&L")))+'</div>'
    out += oversight_grid(r,offline)
    from .book import grid
    out += '<h2 id="positions">Positions and Exposure</h2>'+grid(r["positions"],portfolio=True,as_of=day,offline=offline)
    out += "<h2>Monthly P&L</h2>"+table(["Month","P&L"],
        ((_date_label(str(m["month"])[:7],r["daily"]),usd(m["pnl"])) for m in r["monthly"]),
        footer=("Period total",usd(_sum(m["pnl"] for m in r["monthly"]))))
    out += "<details><summary>Daily P&L</summary>"+table(["Session","Closing NAV","P&L"],
        ((d["session"],usd(d["nav"]),usd(d["pnl"])) for d in reversed(r["daily"])))+"</details>"
    dividends = [a for a in r["actions"] if a["action_type"] == "DIVIDEND"]
    out += "<details><summary>Corporate actions</summary>"+table(
        ["Ex-date","Pay date","Sleeve","Ticker","Action type","Entitlement","Accrued dividend","Paid dividend"],
        ((a["ex_date"],a["pay_date"] or "—",a["sleeve"],a["symbol"],a["action_type"],
          usd(a["entitlement"]),usd(a["accrued"]),usd(a["paid"])) for a in r["actions"]),
        footer=("Dividend total", "", "", "", "", *(usd(_sum(a[k] for a in dividends)) for k in ("entitlement", "accrued", "paid"))) if dividends else None)+"</details>"
    if not offline:
        out += f'<p><a href="/institutional.json?date={e(day)}">Portfolio JSON</a></p>'
    return page(r["portfolio"],out,offline)
