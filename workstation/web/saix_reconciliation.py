"""Present the selected day's SAIX capital, holdings and cash bridge, also offline."""
from .views import e, table, usd


def session_selector(report, daily):
    options, shortcuts = [], []
    latest = report["snapshots"][-1]["date"]
    for snapshot in reversed(report["snapshots"]):
        day = snapshot["date"]
        events = ", ".join(x.replace("_", " ").title() for x in daily[day]["event_types"])
        label = day + (" · " + events if events else "")
        options.append(f'<option value="{e(day)}"{" selected" if day==latest else ""}>{e(label)}</option>')
        if events:
            shortcuts.append(f'<button type="button" data-session="{e(day)}">{e(events)} · {e(day[5:])}</button>')
    return ('<div class="saix-selector"><label>Valuation date<select id="saix-session">'
            + "".join(options) + '</select></label><div class="saix-jumps" aria-label="Capital events">'
            + "".join(reversed(shortcuts)) + '</div></div>')


def cash_nav_reconciliation(report, daily):
    snapshots = report["snapshots"]
    latest = snapshots[-1]["date"]
    panels = []
    for snapshot in reversed(snapshots):
        day = snapshot["date"]
        rec = daily[day]
        nav_rows = [
            ("Opening NAV", rec["opening_nav"]),
            ("Net shareholder flow", rec["flow"]),
            ("Investment P&L after trade fees", rec["investment_pnl"]),
            ("Reconstructed closing NAV", rec["opening_nav"] + rec["flow"] + rec["investment_pnl"]),
            ("Reported closing NAV", snapshot["nav"]),
            ("NAV difference", rec["bridge_difference"]),
        ]
        cash_rows = [
            ("Opening trade-date cash", rec["opening_cash"]),
            ("Fund cash received / paid", rec["capital_cash"]),
            ("Stock purchases", rec["purchases"]),
            ("Stock sale proceeds", rec["sales"]),
            ("Trading fees", -rec["fees"]),
            ("Reconstructed trade-date cash", rec["trade_date_cash"]),
            ("Reported trade-date cash", snapshot["cash"]),
            ("Cash difference", rec["cash_difference"]),
        ]
        nav_check = (
            ("Equity holdings at closing prices", rec["market_value"]),
            ("Trade-date cash", rec["trade_date_cash"]),
            ("Redemption payable", -rec["payable"]),
            ("Net assets from holdings and cash", rec["closing_nav"]),
            ("Difference to reported NAV", rec["nav_difference"]),
        )
        cash_check = (
            ("Opening settled cash", rec["opening_settled"]),
            ("Fund cash received / paid", rec["capital_cash"]),
            ("Trades settling today, net of fees", rec["settled_movement"]),
            ("Closing settled cash", rec["settled"]),
            ("Closing unsettled trade cash", rec["unsettled"]),
            ("Difference to reported settled cash", rec["settled_difference"]),
            ("Difference to reported unsettled cash", rec["unsettled_difference"]),
        )
        def amount_table(rows):
            return table(["Component", "USD"], ((label, usd(value)) for label, value in rows))
        units_change = rec["closing_units"] - rec["opening_units"]
        unit_note = (f'Opening ETF shares <b>{rec["opening_units"]:,}</b> · Net issuance '
                     f'<b>{units_change:+,}</b> · Closing ETF shares <b>{rec["closing_units"]:,}</b> · '
                     f'Share difference <b>{rec["unit_difference"]:,}</b>')
        panels.append(f'<article data-recon-day="{e(day)}"{" hidden" if day != latest else ""}>'
                      '<div class="saix-bridges"><section><h3>NAV Reconciliation</h3>' + amount_table(nav_rows)
                      + '<details><summary>Holdings and cash check</summary>' + amount_table(nav_check)
                      + '</details></section><section><h3>Cash Reconciliation</h3>' + amount_table(cash_rows)
                      + '<details><summary>Settled and unsettled cash</summary>' + amount_table(cash_check)
                      + '</details></section></div><p class="saix-units">' + unit_note + '</p></article>')
    return ('<section id="reconciliation"><h2>Reconciliation Details</h2>'
            '<p>Reconstructed at the selected close from fund capital, trades and settlement.</p>'
            + "".join(panels) + '</section>')
