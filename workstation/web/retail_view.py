"""Portfolio totals, binary settlement outcomes and isolated perpetual risk."""
from decimal import Decimal
from .names import RETAIL
from .views import e,metric,page,table,usd
from ..market_data.kalshi import NEW_YORK
from ..reports.related_contracts import related
from .related_view import render as related_panel

D=lambda x:Decimal(str(x))


def account_interest(r):
    if not (r.get("prediction_interest") or r.get("perp_interest")):
        return ""
    body = '<section id="retail-income"><h2>Account Interest</h2>'
    interest=r.get("prediction_interest")
    if interest:
        body+='<h3>Prediction account</h3><p>3.50% variable APY · $250 minimum average monthly balance.</p>'
        body+=table(["Most recent completed cutoff (ET)","Measured days","Cash attribution","Position attribution","Total estimated MTD","Status"],
            [(interest["last_session"],interest["known_days"],usd(interest["cash_estimate"]),usd(sum(interest["positions"].values(),D(0))),
              usd(interest["account_estimate"]),interest["status"])])
        body+='<small>Midnight last-trade values; provisional income is excluded from booked NAV pending eligibility and payment. <a href="'+e(interest["terms"])+'">Program terms</a></small>'
    perp_interest=r.get("perp_interest")
    if perp_interest and (r.get("perp_positions") or perp_interest["known_days"]):
        status = perp_interest["status"]
        if status == "No completed funded snapshots" and r.get("perp_positions"):
            status = "Conditional 7% program · awaiting first funded cutoff"
        body+="<h3>Margin account</h3>"+table(
            ["Completed days","Standard estimate","Estimate with conditional rate","Paid","Eligibility"],
            [(perp_interest["known_days"],usd(perp_interest["base_only_estimate"]),usd(perp_interest["account_estimate"]),
              usd(perp_interest["paid_interest"]),status)])
        body+="<small>3.50% standard APY. Qualifying open interest can move a portion of posted collateral to a conditional 7% rate. The two estimates cover the same account. Eligibility and program capacity are provisional.</small>"
    return body + "</section>"


def amount_total(values):
    """A partial mark cannot be presented as the total value of a book."""
    total = Decimal(0)
    for value in values:
        if value is None:
            return None
        total += D(value)
    return total


def contract_table(headers, rows, ideas=None, footer=None):
    """Both product families show the same instrument identity in the summary tables."""
    head = "".join(f'<th scope="col">{e(column)}</th>' for column in ("Instrument", "Description", *headers))
    body = []
    for ticker, title, label, values in rows:
        instrument = e(ticker)
        if ideas and ticker in ideas:
            instrument = f'<button type="button" data-related="{e(ideas[ticker])}" aria-label="Explore payoff scenarios for {e(ticker)}">{instrument}</button>'
        description = title or ticker
        if label and label.casefold() not in description.casefold():
            description = f"{label} · {description}"
        cell = f'<span class="contract-description" title="{e(description)}">{e(description)}</span>'
        cells = "".join(f"<td>{e(value)}</td>" for value in values)
        body.append(f"<tr><td>{instrument}</td><td>{cell}</td>{cells}</tr>")
    foot = ""
    if footer is not None:
        foot = "<tfoot><tr>" + "".join(f"<td>{e(value)}</td>" for value in footer) + "</tr></tfoot>"
    return '<div class="scroll"><table><thead><tr>' + head + '</tr></thead><tbody>' + "".join(body) + '</tbody>' + foot + '</table></div>'


def render(r,offline=False):
    binaries=r["positions"]
    perps=r.get("perp_positions",[])
    body=f'<h1>{e(RETAIL)}</h1><p>This USD paper portfolio trades binary event contracts and can hold perpetual futures in an isolated-margin account. Follow a ticket from its original side and price through fees, cash, exposure and portfolio P&amp;L. Each fill retains the side entered, while the book values the resulting economic position. Open a holding to reconcile its cost basis, mark and possible settlement payouts.</p>'
    body+=('<p>In the <a href="#related-contracts">Contract Payoff Lab</a>, start with a contract you hold. '
           'The research assistant pairs it with a second trade whose payout depends on the same event, deadline or playoff result. '
           'Change the trade size to see what it would cost and how much you would gain or lose in each outcome. '
           'The comparisons use reviewed research and dated quotes.</p>')
    capital=sum((D(x["cost_basis"]) for x in binaries),D(0))
    margin=sum((D(x["posted_collateral"]) for x in perps),D(0))
    free=D(r.get("free_cash",r["cash"]))+D(r.get("margin_cash",0))-margin
    body+='<div class="metrics">'+"".join(metric(label,usd(v)) for label,v in (
        ("Total NAV",r["nav"]),("Total P&L",r["pnl"]),("Available cash",free),
        ("Open binary cost at risk",capital),("Margin posted",margin),("Trading fees",r["fees"])))+"</div>"
    body+=account_interest(r)
    data=r["combined_positions"]
    research=r.get("related_contracts") or related(r)
    body+='<div class="portfolio-dashboard"><section><h2>Holdings and P&amp;L</h2>'
    lookup={t:i["id"] for i in reversed(research["ideas"]) for t in i["anchors"]}
    holding_rows = []
    contributions = []
    for pos in data:
        perp = "PERPETUAL" in pos["instrument_subtype"]
        side = pos.get("outcome") or ("Long" if pos["quantity"] > 0 else "Short" if pos["quantity"] < 0 else "Flat")
        value = pos.get("unrealized_pnl") if perp else pos.get("market_value")
        contributions.append(value)
        holding_rows.append((pos["symbol"], pos.get("contract_title") or pos.get("name"), pos.get("contract_label"),
                             (side, pos["quantity"], usd(value), usd(pos["itd_pnl"]))))
    holdings_footer = ("Positions total", "", "", "", usd(amount_total(contributions)),
                       usd(amount_total(p["itd_pnl"] for p in data)))
    body+=contract_table(("Side", "Units", "NAV contribution", "ITD P&L"), holding_rows, lookup, holdings_footer)
    body+='<p><small>Select a highlighted ticker to compare payoffs. Binary holdings contribute marked value; perpetuals contribute price P&amp;L and margin stays in account cash.</small></p>'
    body+='<details><summary>Daily and Monthly Performance</summary>'+table(["Instrument","Sub-strategy","Mark","Daily P&L","MTD P&L"],
          ((p["symbol"],p["sub_strategy"],usd(p["price"]),usd(p["daily_pnl"]),usd(p["mtd_pnl"])) for p in data))+'</details></section>'
    body+='<section id="related-contracts"><h2>Contract Payoff Lab</h2>'+related_panel(research)+'</section>'
    body+='<section><h2>Settlement and Leverage</h2>'
    settlement_rows = []
    for h in binaries:
        qty, basis = D(h["quantity"]), D(h["cost_basis"])
        yes = (qty if h["outcome"] == "YES" else 0) - basis
        no = (qty if h["outcome"] == "NO" else 0) - basis
        settlement_rows.append((h["ticker"], h["title"], h.get("contract_label"),
                                (h["outcome"], usd(yes), usd(no))))
    body+=contract_table(("Outcome", "P&L if YES", "P&L if NO"), settlement_rows)
    if perps:
        perp_totals = tuple(usd(amount_total(p[field] for p in perps))
                            for field in ("notional", "posted_collateral", "funding", "pnl"))
        body+=contract_table(("Signed notional", "Collateral", "Funding", "P&L"), (
            (p["ticker"], p.get("contract_title"), None,
             (usd(p["notional"]), usd(p["posted_collateral"]), usd(p["funding"]), usd(p["pnl"])))
            for p in perps), footer=("Perpetuals total", "", *perp_totals))
    else:
        body+='<p>No open perpetual positions.</p>'
    body+='</section><section><h2>Cash and Activity</h2>'
    body+=table(["Account balance","Amount"],[("Prediction cash",usd(r["cash"])),("Margin account cash",usd(r.get("margin_cash",0))),
            ("Posted collateral",usd(margin)),("Available cash",usd(free)),("Trading fees to date",usd(r["fees"]))])
    body+=f'<p>{len(r["fills"])} binary fills. Open the activity below to inspect tickets, principal and fees.</p>'
    body+='<p><a href="#retail-activity">View Booked Trades</a> · <a href="#retail-income">View Interest</a></p></section></div>'
    body+="<h2>Binary Position Detail</h2>"
    binary_rows=[]
    for h in binaries:
        qty=D(h["quantity"]); basis=D(h["cost_basis"])
        fills=[v for v in r["fills"] if v["instrument_id"]==h["instrument_id"] and v.get("sleeve_id")==h.get("sleeve_id")]
        realized=sum((D(x["realized_pnl"]) for x in fills),D(0))
        when=h.get("period_end")
        binary_rows.append((h["title"],h["outcome"],h.get("sub_strategy",h.get("sleeve","—")),qty,
            usd(basis/qty) if qty else "—",usd(basis),usd(h["mark"]),when.astimezone(NEW_YORK).strftime("%b %d %H:%M %Z") if when else "Pending",
            usd(h["pnl"]),usd(realized),h.get("expiry") or "—",usd((qty if h["outcome"]=="YES" else 0)-basis),
            usd((qty if h["outcome"]=="NO" else 0)-basis),f'{D(h.get("apy",0)):.2%}' if "apy" in h else "—",
            f'{D(h["provisional_interest"]):.4f}' if h.get("provisional_interest") is not None else "Pending"))
    body+=table(["Contract","Outcome","Sub-strategy","Units","Avg entry incl. fees","Basis","Mark","Mark time",
                 "Unrealized P&L","Realized P&L","Expiry","Open P&L if YES","Open P&L if NO","APY","Est. interest MTD ($)"],binary_rows)
    body+="<h2>Perpetual futures</h2>"
    if perps:
        body+=table(["Ticker","Contracts","Multiplier","Entry","Mark","Signed notional","Collateral","Entry leverage","Mark leverage","Price P&L","Funding","Net P&L"],
          ((p["ticker"],p["signed_quantity"],p["underlying_multiplier"],usd(p["price"]),usd(p["mark"]),usd(p["notional"]),usd(p["posted_collateral"]),
            str(p["target_leverage"])+"×",f'{abs(D(p["notional"]))/(D(p["posted_collateral"])+D(p["pnl"])):.2f}×' if p["notional"] is not None and p["pnl"] is not None and D(p["posted_collateral"])+D(p["pnl"])>0 else "—",
            usd(p["price_pnl"]),usd(p["funding"]),usd(p["pnl"])) for p in perps))
    else: body+="<p>No open perpetual positions.</p>"
    body+='<details id="retail-activity"><summary>Booked trades</summary>'+table(["Date","Booking","Ticker","Action","Outcome","Quantity","Native price","Fee"],
         ((f["trade_date"],f["booking_id"],f["ticker"],f["action"],f["outcome"],f["quantity"],usd(f["price"]),usd(f["fee"])) for f in r["fills"]),
         footer=("Binary fills", "", "", "", "", "", "", usd(amount_total(f["fee"] for f in r["fills"]))))+"</details>"
    body+='<details><summary>Cash activity</summary>'+table(["Date","Booking","Activity","Cash movement"],
        ((c["trade_date"],c["booking_id"],c["kind"].title(),usd(c["amount"])) for c in r["cash_entries"]))+"</details>"
    if not offline: body+=f'<p><a href="/positions?portfolio_id={r["portfolio_id"]}">View positions and exposure</a> · <a href="/trades?portfolio_id={r["portfolio_id"]}">Trade history</a> · <a href="/retail.json">Portfolio JSON</a></p>'
    return page(r["portfolio"],body,offline)
