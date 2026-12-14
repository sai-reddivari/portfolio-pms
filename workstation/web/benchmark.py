"""Benchmark directory and reports."""
from urllib.parse import urlencode
from ..reports.benchmark_registry import SAIX
from .views import page, table, e, usd

BASE="/benchmarks/benchmark-1"
STYLES=""


def render_report(report):
    day=report["session"]
    options="".join(f'<option{" selected" if d==day else ""}>{e(d)}</option>' for d in report["sessions"])
    out=f'<h1>{e(SAIX)}</h1><p>SAIX ETF · tracking benchmark · USD</p><form><label>Trading session<select name="date">{options}</select></label><button>View close</button></form>'
    out+=f'<h2>{usd(report["reference_basket_value_usd"])}</h2><p>Reference basket at the {e(day)} close · 20 shares per security</p>'
    out+=table(["Ticker","Security","Reference shares","Close","Basket value","Weight"],
        ((m["ticker"],m["name"],m["reference_shares"],usd(m["close"]),usd(m["value_usd"]),f'{m["weight"]:.2%}') for m in report["members"]),
        footer=("Basket total", "", "", "", usd(report["reference_basket_value_usd"]),
                f'{sum(m["weight"] for m in report["members"]):.2%}'))
    return page(SAIX,out+f'<p><a href="{BASE}.json?date={day}">Benchmark JSON</a></p>')


from .names import display_name


def registry_html(data,offline=False):
    if "benchmarks" not in data:
        out=f'<h1>{e(data["name"])}</h1><p>{e(data["methodology"])} · {e(data["level_symbol"])} · index points</p>'
        out+=table(["Portfolio","Eligible use","Effective from","Through"],
            ((display_name(m["portfolio"]),m["purpose"],m["effective_from"],m["effective_to"] or "Open") for m in data["eligibility"]))
        out+="<h2>Recent levels</h2>"+table(["Session","Closing level","Provider"],((r["session"],r["close"],r["provider"]) for r in data["levels"]))
        if data.get("instrument_id"):
            out+=f'<p><a href="/prices?instrument_id={data["instrument_id"]}">View pricing history</a></p>'
        return page(data["name"],out)
    out='<h1>Benchmarks</h1><div class="scroll"><table><thead><tr>'
    for label in ("Benchmark","Methodology","Level date","Closing level","Fund eligibility"): out+=f'<th>{label}</th>'
    out+='</tr></thead><tbody>'
    for r in data["benchmarks"]:
        assignments=", ".join(display_name(m["portfolio"])+" · "+m["purpose"] for m in r["eligibility"])
        name=e(r["name"]) if offline else f'<a href="/benchmarks/{e(r["slug"])}">{e(r["name"])}</a>'
        out+=f'<tr><td>{name}</td><td>{e(r["methodology"])}</td><td>{e(r["session"] or "—")}</td><td>{e(r["close"] or "See basket")}</td><td>{e(assignments or "Unassigned")}</td></tr>'
    return page("Benchmarks",out+"</tbody></table></div>",offline)
