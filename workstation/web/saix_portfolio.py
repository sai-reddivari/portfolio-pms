"""SAIX portfolio overview, share activity and policy comparison."""
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from ..reports.saix_attribution import daily_attribution
from .rebalances import rebalance_activity
from .saix_reconciliation import cash_nav_reconciliation, session_selector
from .saix_dashboard import dashboard, session_panel
from .shell import page
from .views import e, metric, table, usd

POLICIES = {"full-replication": "Full Replication", "cash-first": "Cash-First Scenario"}


def policy_links(report, offline):
    links = []
    for policy, label in POLICIES.items():
        url = f"saix-{policy}.html" if offline else f"/saix?policy={policy}"
        selected = ' aria-current="page"' if policy == report["policy"] else ""
        links.append(f'<a href="{url}"{selected}>{label}</a>')
    return '<div class="saix-policies" aria-label="SAIX policies">' + "".join(links) + '</div>'


def positions(report, latest, day_metrics):
    nav = Decimal(latest["nav"])
    basket = Decimal(latest["benchmark_value"])
    book_metrics = {p["instrument_id"]:p for p in report.get("position_metrics", [])} if latest["date"] == report["snapshots"][-1]["date"] else {}
    rows = []
    measures = []
    equity_value = index_value = Decimal(0)
    for holding in sorted(latest["positions"], key=lambda p: Decimal(p["value"]), reverse=True):
        key = holding["instrument_id"]
        value, close = Decimal(holding["value"]), Decimal(holding["close"])
        totals = book_metrics.get(key, day_metrics[key])
        measures.append(totals)
        equity_value += value
        index_value += 20 * close
        rows.append((holding["symbol"], f'{holding["quantity"]:,}', usd(close), usd(value),
                     f'{value/nav:.2%}', f'{20*close/basket:.2%}', f'{Decimal(holding["active_bp"]):+.2f}',
                     *(usd(totals[k]) for k in ("daily_pnl","mtd_pnl","itd_pnl"))))
    fund_weight = equity_value / nav
    index_weight = index_value / basket
    pnl_totals = []
    for key in ("daily_pnl", "mtd_pnl", "itd_pnl"):
        amounts = [row[key] for row in measures]
        pnl_totals.append(usd(sum(Decimal(v) for v in amounts)) if all(v is not None for v in amounts) else "Pending")
    footer = ("Equity positions", "", "", usd(equity_value), f"{fund_weight:.2%}", f"{index_weight:.2%}",
              f"{(fund_weight-index_weight)*10000:+.2f}", *pnl_totals)
    return table(["Ticker", "Shares", "Close", "Market value", "Fund weight", "Index weight",
                  "Active weight (bp)", "Daily P&L", "MTD P&L", "ITD P&L"], rows, footer=footer)


def fund_capital(report):
    events = report["capital_events"]
    payments = [event["effective_at"][:10] for event in events if event["kind"] == "redemption_payment"]
    units = 0
    capital = []
    for event in events:
        day = event["effective_at"][:10]
        before = units
        units += event["fund_shares_delta"]
        paid = next((pay for pay in payments if pay >= day), "Outstanding") if event["kind"] == "redemption" else "—"
        capital.append((day, event["kind"].replace("_"," ").title(), f"{before:,}",
                        f'{event["fund_shares_delta"]:+,}', f'{units:,}',
                        usd(event["nav_per_share"]) if event["nav_per_share"] is not None else "—",
                        usd(event["cash_requested"]) if event.get("cash_requested") is not None else "—",
                        usd(event["cash_returned"]) if event.get("cash_returned") is not None else "—",
                        usd(event["cash_delta"]), usd(event["payable_delta"]), paid))
    net_cash = sum(Decimal(event["cash_delta"]) for event in events)
    net_payable = sum(Decimal(event["payable_delta"]) for event in events)
    footer = ("Net capital activity", "", "", f"{units:+,}", "", "", "", "", usd(net_cash), usd(net_payable), "")
    return ('<section id="capital"><h2>Fund Capital</h2>' + table(
        ["Date","Fund event","Opening ETF shares","Issued / canceled","Closing ETF shares","NAV/share",
         "Cash requested","Cash returned","Fund cash movement","Payable change","Payment date"],capital,footer=footer) + '</section>')


def policy_research_note(primary, alternative):
    """Describe observable position and cost differences with a one-stock shock."""
    full, cash = primary["snapshots"][-1], alternative["snapshots"][-1]
    largest = max(cash["positions"], key=lambda p:abs(Decimal(p["active_bp"])))
    symbol = e(largest["symbol"])
    held = next(p for p in full["positions"] if p["instrument_id"] == largest["instrument_id"])
    delta = largest["quantity"] - held["quantity"]
    fee_difference = Decimal(alternative["summary"]["fees_usd"]) - Decimal(primary["summary"]["fees_usd"])
    gross_difference = (Decimal(alternative["summary"]["gross_traded_usd"]) -
                        Decimal(primary["summary"]["gross_traded_usd"]))
    def gap(position):
        active = Decimal(position["active_bp"])
        if active == 0:
            return "at its index weight"
        return f'{abs(active):.2f} bp {"above" if active > 0 else "below"} its index weight'
    def shock(position, snapshot):
        # Active basis points / 10,000 × NAV gives active dollars before the shocked return.
        return Decimal(position["active_bp"]) / 10000 * Decimal(snapshot["nav"]) * Decimal(".01")
    fee_direction = "higher" if fee_difference > 0 else "lower"
    cost = "Fees were identical" if not fee_difference else f'Cash-first fees were {usd(abs(fee_difference))} {fee_direction}'
    turnover_direction = "more" if gross_difference > 0 else "less"
    turnover = "gross trading was identical" if not gross_difference else f'the scenario traded {usd(abs(gross_difference))} {turnover_direction}'
    count = "the same number of shares" if delta == 0 else f'{abs(delta):,} {"more" if delta > 0 else "fewer"} shares'
    return ('<details class="saix-review"><summary>Review the Cost and Tracking Tradeoff</summary>'
            f'<p>{cost} over the replay and {turnover}. On {e(cash["date"])}, '
            f'<b>{symbol}</b> had the largest absolute active weight in cash-first. That basket held {count} '
            f'of {symbol} than full replication. Cash-first ended {gap(largest)} and full replication ended {gap(held)}.</p>'
            f'<p>If {symbol} rose 1% from this close with other holdings flat, the difference in investment P&amp;L '
            f'versus a dollar-matched index would be <b>{usd(shock(largest,cash))}</b> for cash-first and '
            f'<b>{usd(shock(held,full))}</b> for full replication, before any new trades.</p>'
            '<p class="muted">Rule-based review using each policy’s closing positions, reference weights and recorded fees. '
            'The one-stock shock holds quantities fixed.</p></details>')


def comparison_table(report, comparison):
    body = ('<section id="comparison"><h2>Rebalancing Policy Comparison</h2>'
            '<p><b>Full replication</b> aims for the target whole-share basket at each rebalance and reserves cash for fees. '
            '<b>Cash-first</b> allows a five-basis-point target band around each index weight to reduce corrective trading. '
            'Whole shares, cash limits and subsequent price moves affect the achieved gap.</p>')
    if not comparison:
        return body + '</section>'
    reports = {r["policy"]:r for r in (report, comparison)}
    ordered = [reports[p] for p in POLICIES]
    first_days, second_days = ([s["date"] for s in r["snapshots"]] for r in ordered)
    if first_days != second_days:
        raise ValueError("SAIX policy comparison requires matching valuation dates")
    rows = []
    for r in ordered:
        summary, latest = r["summary"], r["snapshots"][-1]
        rows.append((POLICIES[r["policy"]], summary["filled_orders"], usd(summary["gross_traded_usd"]),
                     usd(summary["fees_usd"]), usd(latest["cash"]), f'{Decimal(latest["max_abs_active_bp"]):.2f}',
                     f'{Decimal(summary["fund_return"]):.2%}', f'{Decimal(summary["benchmark_return"]):.2%}'))
    body += table(["Policy","Filled orders","Gross dollars traded","Total fees","Ending cash","Largest ending |active bp|",
                   "Fund return","Index return"], rows)
    body += policy_research_note(*ordered)
    sessions = [r["snapshots"] for r in ordered]
    grouped = []
    for r in ordered:
        index = defaultdict(list)
        for fill in r["fills"]:
            index[fill["effective_at"][:10]].append(fill)
        grouped.append(index)
    details = []
    for left, right in zip(*sessions):
        day = left["date"]
        if not any(g[day] for g in grouped):
            continue
        for r, snapshot, group in zip(ordered, (left,right), grouped):
            batch = group[day]
            amount = sum((abs(f["quantity"])*Decimal(f["price"]) for f in batch), Decimal(0))
            fees = sum((Decimal(f["fee"]) for f in batch), Decimal(0))
            details.append((day,POLICIES[r["policy"]],len(batch),usd(amount),usd(fees),usd(snapshot["cash"]),
                            f'{Decimal(snapshot["max_abs_active_bp"]):.2f}'))
    body += '<details><summary>Compare the Policies on Each Trading Day</summary>' + table(
        ["Date","Policy","Filled orders","Gross dollars traded","Fees","Ending cash","Largest |active bp|"], details) + '</details>'
    latest_by_key = [{p["instrument_id"]:p for p in r["snapshots"][-1]["positions"]} for r in ordered]
    holdings = []
    for left in sorted(latest_by_key[0].values(),key=lambda p:p["symbol"]):
        right = latest_by_key[1][left["instrument_id"]]
        holdings.append((left["symbol"],f'{left["quantity"]:,}',f'{right["quantity"]:,}',
                         f'{right["quantity"]-left["quantity"]:+,}',f'{Decimal(left["active_bp"]):+.2f}',
                         f'{Decimal(right["active_bp"]):+.2f}'))
    body += '<details><summary>Compare Ending Positions</summary>' + table(
        ["Ticker","Full replication shares","Cash-first shares","Cash-first less full (shares)",
         "Full replication active bp","Cash-first active bp"], holdings) + '</details>'
    return body + '</section>'


def supporting_detail(report):
    latest = report["snapshots"][-1]
    basket = Decimal(latest["benchmark_value"])
    body = '<details id="benchmark"><summary>Reference Index Constituents</summary>'
    members = [(p["symbol"], Decimal(p["close"])) for p in latest["positions"]]
    represented = sum(20 * close for _, close in members)
    body += table(["Ticker","Reference shares","Close","Reference value","Index weight"],
        ((symbol,20,usd(close),usd(20*close),f'{20*close/basket:.2%}') for symbol,close in members),
        footer=("Index basket", "", "", usd(represented), f"{represented/basket:.2%}")) + '</details>'
    monthly = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for snap in report["snapshots"]:
        amount = monthly[snap["date"][:7]]
        amount[0] += Decimal(snap["pnl"])
        amount[1] += Decimal(snap["flow"])
    body += '<details><summary>Monthly Performance</summary>' + table(["Month","Investment P&L","Net external flow"],
            ((month,usd(pnl),usd(flow)) for month,(pnl,flow) in monthly.items()),
            footer=("Period total", usd(sum(v[0] for v in monthly.values())), usd(sum(v[1] for v in monthly.values())))) + '</details>'
    orders = {order["external_id"]:order for order in report["orders"]}
    events = {x["effective_at"][:10]:x["kind"].replace("_"," ") for x in report["capital_events"]}
    fills = []
    for fill in report["fills"]:
        order = orders[fill["order_id"]]
        day = order["decision_date"]
        reason = events.get(day, order["reason"])
        fills.append((fill.get("booking_id","Scenario"), day, reason.title(), fill["effective_at"], fill["symbol"],
                      fill["quantity"],usd(fill["price"]),fill["price_source"],usd(fill["fee"]),fill["settle_on"]))
    return body + '<details><summary>Trades and Settlement</summary>' + table(
        ["Booking","Decision date","Trigger","Execution","Ticker","Signed shares","Price","Price source","Fees","Settles"],fills,
        footer=("All fills", "", "", "", "", "", "", "", usd(sum(Decimal(f["fee"]) for f in report["fills"])), "")) + '</details>'


def render(report, offline=False, comparison=None):
    latest = report["snapshots"][-1]
    session = latest["date"]
    daily = daily_attribution(report)
    source = "Booked Paper Portfolio" if report.get("booked") else "Simulated Portfolio"
    risk_url = "factor-risk.html" if offline else "/factor-risk"
    benchmark = "#benchmark" if offline else "/benchmarks/benchmark-1"
    # Portfolio-specific styling stays embedded in the portable HTML export.
    style = Path(__file__).with_name("saix_portfolio.css").read_text()
    body = (f'<style>{style}</style><h1>SAIX Index Tracker</h1>'
            f'<p class="saix-asof">{e(source)} · {e(POLICIES[report["policy"]])} · History through {e(session)}</p>'
            f'<p>The fund tracks the <a href="{benchmark}">SAIX Ten-Stock Reference Index</a>. '
            'The index holds 20 reference shares of each stock. Its weights move with the market. '
            'The fund monitors those weights daily, invests new subscriptions and sells holdings to fund redemptions. Full Replication is the booked policy. It buys or sells whole shares to approach every target after reserving fees. Cash-First runs the same flows but spends cash on underweights first and tolerates small gaps within five basis points.</p>'
            f'<p>Trace a rebalance through fills, cash settlement and NAV, or inspect <a href="{risk_url}">six equity factor exposures</a> for the fund and index. Planned next experiment: compare trading costs while constraining how far the fund can stray from the benchmark on each factor.</p>')
    body += policy_links(report,offline)
    body += session_selector(report,daily) + dashboard(report,daily,offline)
    body += '<section id="holdings"><h2>All Positions and Exposure</h2>'
    for snap in report["snapshots"]:
        detail=positions(report,snap,daily[snap["date"]]["security_pnl"])
        body+=session_panel(snap["date"],session,detail)
    if report.get("booked") and not offline:
        body+=f'<p><a href="/trades?portfolio_id={report["booking_portfolio_id"]}">Explore Booked Trades</a></p>'
    body += '</section>' + cash_nav_reconciliation(report,daily)
    body += comparison_table(report,comparison)
    body += '<section id="activity">' + rebalance_activity(report) + '</section>' + fund_capital(report) + supporting_detail(report)
    script=Path(__file__).with_name("saix_reconciliation.js").read_text()
    body += '<script>' + script + '</script>'
    if not offline:
        body += f'<p><a href="/saix.json?policy={e(report["policy"])}">Portfolio JSON</a></p>'
    return page("SAIX ETF Portfolio",body,offline)
