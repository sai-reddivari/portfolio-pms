"""Render portfolio reports as HTML."""
from decimal import Decimal
from html import escape

from ..market_data.kalshi import NEW_YORK


STYLE = """
:root{font:16px/1.55 'Helvetica Neue',Arial,sans-serif;color:#152f37;background:#f5f5ee}
*{box-sizing:border-box}body{margin:0}nav{background:#153a3e;color:white;padding:1rem max(4vw,1rem)}
nav a{color:white;margin-right:1.6rem}main{max-width:1140px;margin:auto;padding:2rem 4vw 4rem}
h1,h2{font-family:Georgia,serif;font-weight:500;line-height:1.15}h1{font-size:clamp(2rem,5vw,3.8rem);margin:.5rem 0}
h2{font-size:1.7rem;margin:2rem 0 .7rem}p{margin:.6rem 0}a{color:#126760}
.metrics{display:flex;gap:1rem;flex-wrap:wrap;margin:1.6rem 0}.metric{background:white;border-top:3px solid #387a6e;padding:.8rem 1.2rem;min-width:145px}
.metric strong{display:block;font-size:1.65rem;font-variant-numeric:tabular-nums}
.scroll{overflow:auto;background:#fff}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:.92rem}
td,th{text-align:left;white-space:nowrap;padding:.6rem .8rem;border-bottom:1px solid #e1e6e4}th{color:#375753;background:#e8efeb}
summary{cursor:pointer;font-weight:600}details{margin-top:1rem}code{font-size:.85em}
"""


def e(value):
    return escape(str(value))


def usd(value):
    return "Pending" if value is None else f"${Decimal(value):,.2f}"


def table(columns, rows):
    head = "".join(f'<th scope="col">{e(c)}</th>' for c in columns)
    body = "".join("<tr>" + "".join(f"<td>{e(v)}</td>" for v in r) + "</tr>" for r in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def metric(label, value):
    return f'<div class="metric">{e(label)}<strong>{e(value)}</strong></div>'


def page(title, body, offline=False):
    nav = "Paper portfolios" if offline else '<a href="/retail">Retail portfolio</a><a href="/saix">SAIX replay</a>'
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(title)}</title><style>{STYLE}</style></head>'
            f'<body><nav>{nav}</nav><main>{body}</main></body></html>')


def retail_html(r, offline=False):
    times = [h["requested_end"] for h in r["positions"] if h["requested_end"]]
    as_of = max(times).astimezone(NEW_YORK).strftime("%b %d, %Y at %H:%M %Z") if times else "pending"
    body = (f'<h1>{e(r["portfolio"])}</h1><p>{e(r["account"])} · {e(r["sleeve"])} sleeve · USD</p>'
            f'<p>Simulated fills on Dec 9, 2026. Valuation cutoff {e(as_of)}.</p>'
            '<div class="metrics">' + metric("Net assets",usd(r["nav"])) + metric("Cash",usd(r["cash"]))
            + metric("Total P&L",usd(r["pnl"])) + metric("Trading fees",usd(r["fees"])) + '</div><h2>Positions</h2>')
    body += table(["Contract","Outcome","Quantity","Basis incl. fees","Mark","Market value","Unrealized P&L"],
                  ((h["title"],h["outcome"],h["quantity"],usd(h["cost_basis"]),
                    "Pending" if h["mark"] is None else f'{h["mark"]*100:g}¢',usd(h["market_value"]),usd(h["pnl"]))
                   for h in r["positions"]))
    for h in r["positions"]:
        body += f'<details><summary>{e(h["ticker"])} · fills and valuation</summary>'
        body += table(["Booking","Ticket","Quantity","Native price","Fee","Premium cash"],
                      ((f["booking_id"],f["action"]+" "+f["outcome"],f["quantity"],usd(f["price"]),usd(f["fee"]),usd(f["principal"]))
                       for f in r["fills"] if f["instrument_id"]==h["instrument_id"]))
        body += (f'<p>{e(h["mark_basis"])} · YES bid {e(usd(h["yes_bid"]))} · YES ask {e(usd(h["yes_ask"]))}'
                 f' · last YES trade {e(usd(h["last_trade"]))} · bar revision {e(h["revision"] or "pending")}</p></details>')
    body += '<h2>Cash activity</h2>' + table(["Date","Booking","Activity","Cash movement"],
              ((c["trade_date"],c["booking_id"],c["kind"].title(),usd(c["amount"])) for c in r["cash_entries"]))
    if not offline:
        body += '<p><a href="/retail.json">Portfolio JSON</a></p>'
    return page(r["portfolio"],body,offline)


def saix_html(r, offline=False):
    s = r["snapshots"][-1]
    body = ('<h1>SAIX ETF Portfolio</h1><p>Strategy replay · ' + e(r["policy"]) +
            ' · through ' + e(s["date"]) + '</p><p><a href="/saix?policy=full-replication">Full replication</a> · '
            '<a href="/saix?policy=cash-first">Cash-first</a></p><div class="metrics">' +
            metric("Net assets",usd(s["nav"])) + metric("NAV per share",usd(s["nav_per_share"])) +
            metric("Cash",usd(s["cash"])) + metric("Fund shares",f'{s["fund_shares"]:,}') + '</div>')
    body += '<h2>Holdings</h2>' + table(["Ticker","Shares","Close","Value","Active weight (bp)"],
                ((p["symbol"],p["quantity"],usd(p["close"]),usd(p["value"]),f'{p["active_bp"]:.2f}') for p in s["positions"]))
    body += '<h2>Fund activity</h2>' + table(["Date","Event","Cash change","Payable change","ETF shares issued / redeemed"],
                ((c["effective_at"], c["kind"].replace("_"," ").title(), usd(c["cash_delta"]), usd(c["payable_delta"]),
                  c["fund_shares_delta"]) for c in r["capital_events"]))
    body += '<details><summary>Simulated fills</summary>' + table(["Time","Symbol","Signed shares","Price","Fees"],
                ((f["effective_at"],f["symbol"],f["quantity"],usd(f["price"]),usd(f["fee"])) for f in r["fills"])) + '</details>'
    if not offline:
        body += '<p><a href="/saix.json?policy='+e(r["policy"])+'">Replay JSON</a></p>'
    else:
        for policy in ("full-replication","cash-first"):
            body = body.replace("/saix?policy="+policy, "saix-"+policy+".html")
    return page("SAIX ETF Portfolio",body,offline)
