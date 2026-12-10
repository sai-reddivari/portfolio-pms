"""HTML rendering for the original benchmark report."""
import html


BASE = "/benchmarks/benchmark-1"


def render_report(report):
    day = report["session"]
    options = "".join(f'<option{" selected" if d == day else ""}>{d}</option>' for d in report["sessions"])
    rows = "".join(
        f'<tr><th scope="row">{html.escape(m["ticker"])}</th><td>{html.escape(m["name"])}</td>'
        f'<td>{m["reference_shares"]}</td><td>${m["close"]:,.2f}</td>'
        f'<td>${m["value_usd"]:,.2f}</td><td>{m["weight"]:.2%}</td></tr>' for m in report["members"])
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <link rel="stylesheet" href="/benchmarks/style.css"><title>Benchmark 1 · Portfolio PMS</title><main><a href="/">Portfolio PMS</a>
    <h1>Benchmark 1</h1><form><label>Trading session <select name="date">{options}</select></label>
    <button>View close</button></form><h2>${report['reference_basket_value_usd']:,.2f}</h2>
    <p>Reference basket value at the {day} close · USD · FMP unadjusted prices</p>
    <table><caption>Benchmark constituents</caption><thead><tr><th>Ticker</th><th>Security</th>
    <th>Reference shares</th><th>Close</th><th>Basket value</th><th>Weight</th>
    </tr></thead><tbody>{rows}</tbody></table><p><a href="{BASE}.json?date={day}">View JSON</a></p>
    </main></html>"""

STYLES = """
:root {color-scheme: light; font: 16px/1.55 Inter, system-ui, sans-serif; color: #173332; background: #f3f6f4;}
main {max-width: 62rem; margin: 3rem auto; padding: 2.5rem; background: white; border-top: 4px solid #176964; overflow-x: auto;}
a {color: #176964;} h1 {font: 2.6rem Georgia,serif; margin: .5rem 0 1.25rem;}
h2 {font-size: 2rem; margin: 1.25rem 0 0;} p {margin-top: .2rem;}
select,button {padding: .45rem; font: inherit;} button {color: white; background: #175954; border: 0; border-radius: 3px;}
table {width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums;}
caption {text-align: left; font-weight: 700; margin: 1rem 0 .4rem;}
td,th {padding: .5rem; border-bottom: 1px solid #dce5e0; text-align: right;}
th:first-child,td:nth-child(2),th:nth-child(2) {text-align: left;} thead {background: #eef4f0;}
@media(max-width: 700px) {main {margin: 0; padding: 1rem;} td,th {padding: .3rem;}}
"""
