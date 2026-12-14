"""Four date-aligned panels for the ETF oversight dashboard."""
from collections import defaultdict
from decimal import Decimal
from statistics import stdev
from math import sqrt

from .views import e, metric, table, usd


def session_panel(day, latest, body):
    hidden = "" if day == latest else " hidden"
    return f'<div data-session-view="{e(day)}"{hidden}>{body}</div>'


def dashboard(report, daily, offline):
    snapshots = report["snapshots"]
    latest = snapshots[-1]["date"]
    decisions = defaultdict(list)
    for order in report["orders"]:
        decisions[order["decision_date"]].append(order)
    panels = [[], [], [], []]
    headers = []
    active = []
    fund_growth = index_growth = Decimal(1)
    year = None
    risk = "factor-risk.html" if offline else "/factor-risk"
    for snap in snapshots:
        day = snap["date"]
        if str(day)[:4] != year:
            year = str(day)[:4]
            fund_ytd = index_ytd = Decimal(1)
        rec = daily[day]
        headers.append(session_panel(day, latest,
            '<div class="metrics">' + metric("Fund NAV", usd(snap["nav"])) +
            metric("NAV per ETF Share", usd(snap["nav_per_share"])) +
            metric("ETF Shares Outstanding", f'{snap["fund_shares"]:,}') +
            metric("Trade-Date Cash", usd(snap["cash"])) + '</div>'))
        largest = sorted(snap["positions"], key=lambda p: abs(Decimal(p["active_bp"])), reverse=True)[:3]
        nav = Decimal(snap["nav"])
        basket = Decimal(snap["benchmark_value"])
        displayed_fund = sum(Decimal(p["value"]) for p in largest) / nav
        displayed_index = sum(20 * Decimal(p["close"]) for p in largest) / basket
        holdings = table(["Ticker","Fund","Index","Active (bp)"],
            ((p["symbol"],f'{Decimal(p["value"])/nav:.2%}',f'{20*Decimal(p["close"])/basket:.2%}',
              f'{Decimal(p["active_bp"]):+.2f}') for p in largest),
            footer=("Displayed holdings", f"{displayed_fund:.2%}", f"{displayed_index:.2%}",
                    f"{(displayed_fund-displayed_index)*10000:+.2f}"))
        panels[0].append(session_panel(day,latest,holdings))
        fund, index = snap["portfolio_return"], snap["benchmark_return"]
        if fund is not None and index is not None:
            fund, index = Decimal(fund), Decimal(index)
            fund_growth *= 1+fund
            index_growth *= 1+index
            fund_ytd *= 1+fund
            index_ytd *= 1+index
            active.append(float(fund-index))
        performance = table(["Close-to-close return","This session","YTD","Since inception"],[
            ("Fund",f"{fund:.2%}" if fund is not None else "—",f"{fund_ytd-1:.2%}",f"{fund_growth-1:.2%}"),
            ("Index",f"{index:.2%}" if index is not None else "—",f"{index_ytd-1:.2%}",f"{index_growth-1:.2%}")])
        volatility = f"{stdev(active)*sqrt(252):.2%}" if len(active)>1 else "—"
        performance += f'<p>Annualized tracking error <strong>{volatility}</strong> · {len(active)} matched daily returns</p>'
        scope = "SAIX Fund and Benchmark Factor Exposures" if report["policy"] == "full-replication" else "Factor Exposures of the Booked SAIX Fund"
        performance += f'<p class="panel-links"><a href="{risk}#model=proxy&amp;day={e(day)}">{scope}</a></p>'
        panels[1].append(session_panel(day,latest,performance))
        reconciled = table(["Closing value","Reconstructed","Reported","Difference"], [
            ("NAV",usd(rec["closing_nav"]),usd(snap["nav"]),usd(rec["nav_difference"])),
            ("Trade-date cash",usd(rec["trade_date_cash"]),usd(snap["cash"]),usd(rec["cash_difference"]))])
        reconciled += f'<p>Redemption payable <b>{usd(rec["payable"])}</b> · Settled cash <b>{usd(rec["settled"])}</b></p>'
        panels[2].append(session_panel(day, latest, reconciled))
        orders = decisions[day]
        flow = ", ".join(t.replace("_"," ").title() for t in rec["event_types"]) or "No fund capital event"
        activity = f'<p><strong>{e(flow)}</strong></p>'
        if orders:
            activity += f'<p>{len(orders)} stock orders proposed · execution session {e(orders[0]["eligible_date"])}</p>'
        elif not rec["fills"]:
            activity += '<p>No new stock orders or fills this session.</p>'
        activity += table(["Filled trades","Gross dollars traded","Fees"],
                          [(rec["fills"],usd(rec["sales"]-rec["purchases"]),usd(rec["fees"]))])
        if str(day) == "2026-11-02":
            activity += f'<p><a href="{risk}#model=replay&amp;day={e(day)}">Factor Coverage at This Decision</a></p>'
        panels[3].append(session_panel(day,latest,activity))
    comparison = "performance-saix.html" if offline else "/performance?portfolio=saix"
    performance_links = f'<a href="{comparison}">SAIX Returns and Tracking Risk</a>' if report["policy"]=="full-replication" else '<a href="#comparison">Compare Both Policies</a>'
    titles = ["Positions and Exposure","Benchmark Performance","NAV and Cash Reconciliation","Rebalance Decisions"]
    footers = ['<a href="#holdings">All Positions and P&amp;L</a>', performance_links,
               '<a href="#reconciliation">Open Reconciliation Details</a>', '<a href="#activity">View Orders and Fills</a>']
    notes = ["Largest absolute stock-weight differences at the selected close.","Fund returns exclude external capital flows.","Ledger differences at the selected close.","Fund events, stock orders and executions for this session."]
    grid = '<div class="portfolio-dashboard" aria-label="ETF oversight">'
    for title,note,series,footer in zip(titles,notes,panels,footers):
        grid += f'<section><h2>{title}</h2><p class="panel-caption">{note}</p>'+''.join(series)+f'<p class="panel-links">{footer}</p></section>'
    return ''.join(headers) + grid + '</div>'
