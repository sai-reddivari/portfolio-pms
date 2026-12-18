"""Render the local paper operations dashboard from an audit snapshot."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from .shell import page
from .views import e, metric, table, usd

RUN_STALE_SECONDS = 15 * 60
QUOTE_FRESH_SECONDS = 5 * 60
UNAVAILABLE = "Unavailable"

LINKS = (
    ("/order-recovery", "Order Recovery"),
    ("/chicago", "Chicago Temperature"),
    ("/retail", "Retail"),
    ("/institutional", "Institutional"),
    ("/investment-team", "Investment Team"),
    ("/usdjpy", "USD/JPY"),
    ("/saix", "SAIX"),
    ("/stream-audit.json", "Stream Audit JSON"),
)

STYLE = """<style>
.paper-operations .ops-intro{max-width:70ch}
.paper-operations #core,.paper-operations #overlay{background:white;border:1px solid #d5dff0;
border-top:3px solid #977fc4;border-radius:.55rem;padding:1rem 1.3rem;margin:1.2rem 0;overflow-wrap:anywhere}
.paper-operations #core{border-top-color:#5981c1}
.paper-operations #core h2,.paper-operations #overlay h2{margin-top:.2rem}
.paper-operations .portfolio-dashboard>section{min-width:0;overflow-wrap:anywhere}
.paper-operations #overlay .portfolio-dashboard>section{background:#f6f8fd}
.paper-operations #overlay .portfolio-dashboard>section:only-child{grid-column:1/-1}
.paper-operations .ops-status,.paper-operations .ops-next{padding:1rem 1.2rem;
    background:#eaf1fc;border:1px solid #cedbf0;border-radius:.45rem}
.paper-operations .ops-status[data-attention]{background:#fff6e6;border-color:#e2c493}
.paper-operations .ops-status p{margin:0}
.paper-operations .ops-status p+p{margin-top:.3rem}
.paper-operations .ops-links{margin:.9rem 0}
.paper-operations .ops-research .portfolio-dashboard{margin-top:.8rem}
.paper-operations .ops-ticker{margin:.1rem 0 .5rem;overflow-wrap:anywhere;font-size:1.25rem}
.paper-operations .ops-quote{color:#3b546f;font-size:.9rem}
.paper-operations .ops-scenarios{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));
    margin:1rem 0;background:#eef3fa;border:1px solid #d7dfe9;border-radius:.3rem}
.paper-operations .ops-scenarios div{padding:.55rem .7rem}
.paper-operations .ops-scenarios div+div{border-left:1px solid #d7dfe9}
.paper-operations .ops-scenarios dt{font-size:.8rem;color:#3e5068}
.paper-operations .ops-scenarios dd{margin:.1rem 0 0;font-size:1.05rem;font-weight:650;
    font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.paper-operations .ops-events{padding-left:1.15rem;overflow-wrap:anywhere}
.paper-operations .ops-events li+li{margin-top:.3rem}
.paper-operations .ops-next h2{margin:0}
@media(max-width:460px){
    .paper-operations .ops-scenarios{grid-template-columns:1fr}
    .paper-operations .ops-scenarios div+div{border-left:0;border-top:1px solid #d7dfe9}
}
</style>"""


def _object(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def _text(value, missing=UNAVAILABLE):
    return value.strip() if isinstance(value, str) and value.strip() else missing


def _amount(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() else None


def _money(value):
    amount = _amount(value)
    return UNAVAILABLE if amount is None else usd(amount)


def _units(value, *, places=0):
    amount = _amount(value)
    return UNAVAILABLE if amount is None else f"{amount:,.{places}f}"


def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp.astimezone(timezone.utc) if stamp.tzinfo is not None else None


def _time_element(stamp):
    if stamp is None:
        return UNAVAILABLE
    label = stamp.strftime("%Y-%m-%d %H:%M:%S UTC")
    return f'<time datetime="{stamp.isoformat()}">{label}</time>'


def _run_status(run_at, age, errors):
    if run_at is None or age is None or age < 0:
        return "Run time unavailable"
    if age >= RUN_STALE_SECONDS:
        return "Stale run"
    if errors:
        return "Run reported errors"
    return "Current run"


def _quote_status(idea, run_at, age):
    observed_at = _timestamp(idea.get("observed_at"))
    quote = [_amount(idea.get(key)) for key in ("price", "spread", "depth")]
    if observed_at is None or any(value is None or value < 0 for value in quote):
        return "Quote evidence incomplete", _time_element(observed_at)
    if run_at is None or observed_at > run_at or age is None or age < 0:
        return "Quote time unverified", _time_element(observed_at)
    elapsed = (run_at - observed_at).total_seconds() + float(age)
    status = "Fresh quote" if elapsed <= QUOTE_FRESH_SECONDS else "Dated quote or mark"
    return status, _time_element(observed_at)


def _receipts(overlay):
    execution = _object(overlay.get("execution"))
    if not execution:
        return ""
    discovery = _list(overlay.get("discovery"))
    paid = _list(overlay.get("prior_orders"))
    spent = sum((_amount(row["cost"]) for row in paid), Decimal(0))
    count = sum(row.get("inspected", 0) for row in discovery)
    html = ('<section id="overlay"><h2>Institutional event overlays</h2>'
            '<p>Each cycle starts with the closing holdings. The rules check settlement terms, overlap with existing '
            'contracts, spread, available size and cash. Only gold and oil proxies qualify for automatic paper purchases.</p>'
            '<div class="metrics">'
            + metric("Series screened", len(discovery)) + metric("Markets inspected", f"{count:,}")
            + metric("Paper purchases", len(paid)) + metric("Trial cost with fees", _money(spent))
            + metric("Unused budget", _money(100 - spent)) + '</div>'
            + f'<p class="ops-status"><strong>Latest decision · {e(execution["state"])}</strong> · '
              f'{e(execution["reason"])}</p>')
    if paid:
        html += '<h3>Booked paper hedges</h3><div class="portfolio-dashboard">'
        for order in paid:
            cost = _amount(order["cost"])
            gain = _amount(order["quantity"]) - cost
            stress = _amount(order.get("stress"))
            loss = _amount(order.get("target_loss"))
            html += (f'<section><h3>{e(order["sleeve"])} · {e(order.get("focus",""))}</h3>'
                     f'<p>Booking #{e(order["booking_id"])} · {e(order["ticker"])}</p>'
                     f'<p>{e(order.get("thesis",""))}</p>'
                     f'<p><b>{_units(order["quantity"])} {e(order["outcome"])}</b> at {_money(order["price"])} '
                     f'plus {_money(order["fee"])} in fees · {_money(cost)} total</p>'
                     f'<p>{e(order.get("rules",""))}</p>')
            if order.get("state") == "Open":
                html += (f'<p><strong>Open</strong> · Marked value {_money(order.get("marked_value"))} '
                         f'· P&amp;L {_money(order.get("pnl"))} including fees</p>'
                         f'<p class="ops-quote">Mark · {_time_element(_timestamp(order.get("mark_time")))}</p>')
            elif order.get("state") == "Settled":
                html += (f'<p><strong>Settled</strong> · #{e(order["settlement_id"])} · Payout '
                         f'{_money(order["payout"])} · Realized P&amp;L {_money(order["pnl"])}</p>')
            if order.get("transfers"):
                html += (f'<details><summary>Trace the cash</summary><p>Transfer #{e(order["transfers"][0])} debited '
                         f'the core sleeve. Transfer #{e(order["transfers"][1])} funded its hedge sleeve by the same '
                         f'{_money(cost)}. The purchase used that cash once, including fees.</p></details>')
            if stress is not None and loss:
                html += (f'<p>Net benefit if it pays <b>{_money(gain)}</b>, or {gain*100/loss:.1f}% of the '
                         f'{_money(loss)} modeled loss on {e(order["focus"])}.</p>'
                         '<dl class="ops-scenarios">'
                         f'<div><dt>Sleeve stress</dt><dd>{_money(stress)}</dd></div>'
                         f'<div><dt>If it pays</dt><dd>{_money(stress+gain)}</dd></div>'
                         f'<div><dt>If it misses</dt><dd>{_money(stress-cost)}</dd></div></dl>')
            html += (f'<p><strong>Where it can fail</strong> · {e(order.get("reason",""))}</p>'
                     f'<p class="ops-quote">At entry · {_time_element(_timestamp(order.get("observed_at")))}</p></section>')
        html += '</div><p class="panel-caption">Each stress test holds the original shock fixed. The two outcomes are alternatives. These amounts are conditional at entry, separate from current marked P&amp;L.</p>'
    html += '<details><summary>Review the markets searched</summary>' + table(
        ("Series", "Markets", "Candidate at screening"),
        ((d["series"], d["inspected"], d["selected"] or "No qualifying market") for d in discovery))
    return html + '</details></section>'


def _plans(core):
    if not core:
        return '<section id="core"><h2>Core portfolio plans</h2><p>No sleeve plan recorded in this cycle.</p></section>'
    decisions = _list(core.get("decisions"))
    html = ('<section id="core"><h2>Core portfolio plans</h2>'
            f'<p><strong>{e(core["status"])}</strong> · {e(core.get("session"))} close · {e(core["summary"])}</p>')
    if decisions:
        total = sum(Decimal(str(d["notional"])) for d in decisions)
        html += table(("Sleeve", "Action", "Shares", "Ticker", "Indicative value", "Target open"),
                      ((d["sleeve"], d["action"], abs(d["quantity"]), d["symbol"], _money(d["notional"]),
                        d["execution_session"]) for d in decisions),
                      footer=("Gross planned", "", "", "", _money(total), ""))
        html += ('<p class="panel-caption">Five-session returns include cash dividends. A plan can become a simulated fill only '
                 'after the next close verifies the opening print, timing, inventory and cash. A gap over 2% expires the instruction.</p>')
        for d in decisions:
            html += f'<p><strong>{e(d["symbol"])}</strong> · {e(d["thesis"])}</p>'
    if core.get("receipts"):
        html += '<h3>Prior plan outcomes</h3>' + table(("Sleeve", "Instrument", "Status", "Evidence"),
                    ((r["sleeve"], r["symbol"], r["status"],
                      f'Booking #{r["booking_id"]} at {_money(r["open"])}' if "booking_id" in r else r["reason"])
                     for r in core["receipts"]))
    return html + '</section>'


def _idea_card(idea, run_at, age):
    ticker = e(_text(idea.get("ticker"), "Contract unavailable"))
    sleeve = e(_text(idea.get("sleeve"), "Sleeve unavailable"))
    focus = e(_text(idea.get("focus"), "Exposure detail unavailable"))
    status = e(_text(idea.get("status"), "Unreviewed"))
    reason = e(_text(idea.get("reason"), "Review status detail unavailable."))
    rules = e(_text(idea.get("rules"), "Settlement terms unavailable."))
    thesis = e(_text(idea.get("thesis"), "Scenario rationale unavailable."))
    outcome = e(_text(idea.get("outcome"), "Unavailable"))
    quote_status, observation = _quote_status(idea, run_at, age)
    return (
        '<section>'
        f'<h3 class="ops-ticker">{focus} · {outcome}</h3>'
        f'<p class="panel-caption">{sleeve} · {ticker} · Exposure {e(_money(idea.get("exposure")))}</p>'
        f'<p>{thesis}</p>'
        f'<p><strong>Side</strong> {outcome} · {_units(idea.get("quantity"))} contracts</p>'
        f'<p><strong>Conditional payout</strong> {rules}</p>'
        f'<p class="ops-quote"><strong>{quote_status}</strong> · Observed {observation}<br>'
        f'Price {_money(idea.get("price"))} per contract · Spread {_money(idea.get("spread"))}'
        f' · Quoted depth {_units(idea.get("depth"), places=2)} contracts</p>'
        '<dl class="ops-scenarios">'
        f'<div><dt>Total cost incl. fee</dt><dd>{_money(idea.get("cost"))}</dd></div>'
        f'<div><dt>Sleeve P&amp;L if it pays</dt><dd>{_money(idea.get("if_pays"))}</dd></div>'
        f'<div><dt>Sleeve P&amp;L if it misses</dt><dd>{_money(idea.get("if_misses"))}</dd></div>'
        '</dl>'
        f'<p class="panel-caption">Sleeve stress without this contract {_money(idea.get("stress"))}</p>'
        f'<p><strong>Screening decision · {status}</strong> · {reason}</p>'
        f'<p class="panel-caption">Targeted loss {_money(idea.get("target_loss"))} · Conditional offset {_units(idea.get("offset_pct"),places=2)}%</p>'
        '</section>'
    )


def _research(overlay, run_at, age):
    ideas = [idea for idea in _list(overlay.get("ideas")) if isinstance(idea, dict)]
    summary = e(_text(overlay.get("summary"), ""))
    session = e(_text(overlay.get("session")))
    observed = _time_element(_timestamp(overlay.get("at")))
    notes = f'<p>At the start of this review · {summary}</p>' if summary else ""
    if overlay:
        notes += (
            f'<p class="muted">Dated exposure marks for {session} · Research run {observed}'
            f' · Modeled portfolio stress {_money(overlay.get("stress"))}</p>'
        )
    cards = (
        '<div class="portfolio-dashboard">' + "".join(_idea_card(idea, run_at, age) for idea in ideas) + '</div>'
        if ideas else '<p>Contract scenarios are unavailable for this run.</p>'
    )
    return (
        '<section class="ops-research" aria-labelledby="ops-research-title">'
        '<h2 id="ops-research-title">Candidate stress tests</h2>'
        '<p>Each scenario models one proposed contract and excludes existing overlays. Settlement depends on its '
        'own trigger, and losses can remain even when it pays. Each comparison uses the quantity selected within the displayed depth. Review candidates and passes are research decisions. The booked purchases above show actual paper activity.</p>'
        + notes + cards + '</section>'
    )


def _events(items, fallback):
    if not items:
        return f'<p>{fallback}</p>'
    return '<ul class="ops-events">' + "".join(f'<li>{e(item)}</li>' for item in items) + '</ul>'


def _account_table(accounts):
    if not accounts:
        return '<p>Account cash balances are unavailable.</p>'
    rows = (
        (_text(account.get("portfolio")), _text(account.get("name")), _text(account.get("currency")),
         _units(account.get("cash"), places=2))
        for account in accounts
    )
    return table(("Portfolio", "Account", "Currency", "Ledger cash"), rows)


def _cash_panel(checks, breaks):
    accounts = [account for account in _list(checks.get("accounts")) if isinstance(account, dict)]
    complete = all(_amount(checks.get(key)) is not None for key in ("bookings", "fills", "cash_entries"))
    if breaks:
        ledger = "Reconciliation breaks reported"
    elif isinstance(checks.get("breaks"), list) and complete:
        ledger = "Reconciled booking, fill and cash totals"
    else:
        ledger = "Reconciliation status unavailable"
    return (
        '<section aria-labelledby="ops-reconciliation"><h2 id="ops-reconciliation">Ledger Reconciliation</h2>'
        f'<p class="panel-caption">{ledger}</p>'
        + _events(breaks, "No ledger breaks reported." if isinstance(checks.get("breaks"), list) else
                  "Ledger exception data is unavailable.")
        + _account_table(accounts) + '</section>'
    )


def _source_panel(data, checks, errors):
    fx = _object(data.get("fx"))
    rows = []
    events = []
    for key, label in (("binary", "Binary contracts"), ("perps", "Perpetual futures")):
        source = _object(data.get(key))
        coverage = _object(source.get("coverage"))
        exceptions = source.get("exceptions")
        open_instruments = _units(coverage.get("open_instruments"))
        marked = _units(coverage.get("marked_instruments"))
        rows.append((label, open_instruments, marked))
        if not isinstance(exceptions, list):
            events.append(f"{label} exception data is unavailable.")
        for entry in _list(exceptions):
            item = _object(entry)
            ticker = _text(item.get("ticker"), label)
            events.append(f'{ticker} · {_text(item.get("reason"), "Exception detail unavailable.")}')
    fx_status = e(_text(fx.get("status"), "Status unavailable"))
    fx_reason = e(_text(fx.get("reason"), "").replace("_"," "))
    return (
        '<section aria-labelledby="ops-sources"><h2 id="ops-sources">Sources and Exceptions</h2>'
        + table(("Market data", "Open instruments", "Marked instruments"), rows)
        + '<p class="panel-caption">Mark coverage reflects valuation evidence in the snapshot. Check the '
          'research cards for quote times.</p>'
        + f'<p><strong>USD/JPY</strong> · {fx_status}' + (f' · {fx_reason}' if fx_reason else "") + '</p>'
        + f'<p><strong>Dated closes</strong> · SAIX {e(_text(checks.get("saix_close")))}'
          f' ({_units(checks.get("saix_sessions"))} sessions)'
          f' · Institutional {e(_text(checks.get("institutional_close")))}'
          f' ({_units(checks.get("institutional_sessions"))} sessions)</p>'
        + _events(errors + events, "No source or run exceptions reported.") + '</section>'
    )


def render(data):
    """Return the operations page without contacting sources or changing the ledger."""
    data = _object(data)
    checks = _object(data.get("checks"))
    at = _timestamp(data.get("at"))
    age = _amount(data.get("age_seconds"))
    errors = [error for error in _list(data.get("errors")) if isinstance(error, str)]
    breaks = [issue for issue in _list(checks.get("breaks")) if isinstance(issue, str)]
    status = _run_status(at, age, errors)
    attention = "" if status == "Current run" else " data-attention"
    age_detail = f' · {age / 60:.1f} min old' if age is not None and age >= 0 else ""
    links = "".join(f'<a href="{route}">{label}</a>' for route, label in LINKS)
    counts = "".join(metric(label, _units(checks.get(key))) for key, label in
                     (("bookings", "Bookings"), ("fills", "Fills"), ("cash_entries", "Cash entries")))
    body = (
        STYLE + '<div class="paper-operations"><h1>Paper Operations</h1>'
        '<p class="ops-intro">Check reconciliations, then follow a paper decision from the sleeve exposure to the simulated trade.</p>'
        f'<section class="ops-status"{attention} aria-label="Run status">'
        f'<p><strong>{status}</strong> · Last completed run {_time_element(at)}{age_detail}</p>'
        '</section>'
        f'<div class="ops-links" style="display:flex;gap:1rem;flex-wrap:wrap" aria-label="Workstation views">{links}</div>'
        f'<div class="metrics">{counts}</div>'
        + '<div class="portfolio-dashboard">'
        + _cash_panel(checks, breaks)
        + _source_panel(data, checks, errors)
        + '</div>'
        + _receipts(_object(data.get("overlay")))
        + _plans(_object(data.get("core")))
        + _research(_object(data.get("overlay")), at, age)
        + '<section class="ops-next"><h2>Next Steps</h2><ol class="ops-events">'
        '<li>Open the <a href="/stream-audit.json">stream audit</a> to trace the run, source exceptions and any ledger breaks.</li>'
        '<li>Review Chicago weather and eligible quote evidence in <a href="/chicago">Chicago Temperature</a>. '
        'Check feed status in <a href="/usdjpy">USD/JPY</a>.</li>'
        '<li>Review the exposure, settlement terms and quoted size in <a href="/investment-team">Investment Team</a> '
        'alongside the decision records.</li>'
        '</ol></section></div>'
    )
    return page("Paper Operations", body)
