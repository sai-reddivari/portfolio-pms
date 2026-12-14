"""Render the same dated benchmark comparison for the HTTP and offline workstation."""
from html import escape

from .shell import page
from .views import metric, table

STYLE="""
.comparison-chart{border:1px solid var(--line);background:white;padding:.85rem;margin:.75rem 0}
.comparison-chart svg{display:block;width:100%;max-height:270px;height:auto}
.comparison-legend{display:flex;gap:1rem;align-items:center;flex-wrap:wrap;font-size:.83rem}
.comparison-legend span:before{display:inline-block;content:"";width:1.9rem;margin-right:.3rem;border-top:3px solid #315eb3;vertical-align:middle}
.comparison-legend span:nth-child(2):before{border-color:#8056a0;border-top-style:dashed}
.comparison-panel[hidden]{display:none}
.comparison-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:1rem;align-items:start}
"""

def pct(n):
    return "—" if n is None else f"{n:+.2%}"


def vol(n):
    return "—" if n is None else f"{n:.2%}"


def dec(n):
    return "—" if n is None else f"{n:.2f}"


def summary(data,offline=False):
    """A dashboard panel for the default comparator, with a link to all measures."""
    key=data["key"]
    url=f"performance-{key}.html" if offline else f"/performance?portfolio={key}"
    comp=data["comparisons"].get(data["default"])
    if not comp:
        return "<h2>Benchmark Comparison</h2><p>Awaiting two matched closes.</p>"
    return ('<h2>Benchmark Comparison</h2>'
            f'<p>{escape(comp["name"])} · {comp["start"]} to {comp["end"]}</p>'
            +table(["Fund return","Index return","Tracking error (ann.)"],
                  [(pct(comp["period_fund"]),pct(comp["period_benchmark"]),vol(comp["tracking_error"]))])
            +f'<p><a href="{url}">View Returns and Risk</a></p>')


def chart(row):
    data=row["path"]
    values=[point[key] for point in data for key in ("fund","benchmark")]
    lo,hi=min(values),max(values)
    if hi-lo<.000001:
        lo-=.0001
        hi+=.0001
    x0,x1,y0,y1=76,766,15,174
    def y(v):
        return y0+(hi-v)/(hi-lo)*(y1-y0)
    # Plot by calendar time so a holiday or a missing comparison close leaves its true spacing.
    from datetime import date
    dates=[date.fromisoformat(p["date"]).toordinal() for p in data]
    xs=[x0+(d-dates[0])/(dates[-1]-dates[0])*(x1-x0) for d in dates]
    def coordinates(key):
        return " ".join(f'{x:.2f},{y(p[key]):.2f}' for x,p in zip(xs,data))
    lines=[]
    for v in sorted({lo,hi,0.},reverse=True):
        yy=y(v)
        lines.append(f'<path d="M{x0} {yy:.2f}H{x1}" stroke="#d9dce3"/><text x="68" y="{yy+4:.2f}" text-anchor="end">{v:.1%}</text>')
    name=escape(row["name"])
    return (f'<figure class="comparison-chart"><figcaption class="comparison-legend"><span>Fund</span><span>{name}</span></figcaption>'
            f'<svg viewBox="0 0 810 206" role="img" aria-label="Cumulative returns. Fund {pct(row["period_fund"])}; {name} {pct(row["period_benchmark"])}.">'
            '<g fill="#49566c" font-family="system-ui,sans-serif" font-size="12">'+''.join(lines)+
            f'<text x="{x0}" y="198">{row["start"]}</text><text x="{x1}" y="198" text-anchor="end">{row["end"]}</text></g>'
            f'<polyline points="{coordinates("fund")}" fill="none" stroke="#315eb3" stroke-width="3"/>'
            f'<polyline points="{coordinates("benchmark")}" fill="none" stroke="#8056a0" stroke-width="2.5" stroke-dasharray="6 3"/></svg></figure>')


def panel(r):
    body=(f'<p><strong>{escape(r["name"])}</strong> · {escape(r["role"])} · {escape(r["basis"])}. '
          f'Matched closes {r["start"]} through {r["end"]}.</p><div class="metrics">'
          +metric("Fund return",pct(r["period_fund"]))+metric("Index return",pct(r["period_benchmark"]))
          +metric("Difference",f'{100*r["difference"]:+.2f} pp')+'</div>'+chart(r))
    body+='<div class="comparison-metrics"><div><h2>Return and Volatility</h2>'+table(
        ["Metric","Fund","Benchmark"],[("Period return",pct(r["period_fund"]),pct(r["period_benchmark"])),
            ("Annualized realized volatility",vol(r["fund_vol"]),vol(r["benchmark_vol"])),
            ("Annualized Sharpe ratio",dec(r["fund_sharpe"]),dec(r["benchmark_sharpe"]))])+'</div>'
    body+='<div><h2>Relative Risk</h2>'+table(["Metric","Estimate"],[
        ("Annualized tracking error",vol(r["tracking_error"])),("Information ratio",dec(r["information_ratio"])),
        ("Benchmark beta",dec(r["beta"])),("Annualized regression alpha",pct(r["alpha"]))])+'</div></div>'
    body+=f'<p>{r["samples"]} matched daily returns across {r["expected"]} exchange intervals. {r["rf_samples"]} intervals also have both SOFR Index endpoints for Sharpe, alpha and beta.</p>'
    body+='<details><summary>Matched Closes and Cumulative Returns</summary>'+table(
        ["Session","Fund","Benchmark"],((p["date"],pct(p["fund"]),pct(p["benchmark"])) for p in r["path"]),
        footer=("Matched-period return", pct(r["period_fund"]), pct(r["period_benchmark"])))+'</details>'
    return body


from .names import display_name


def render(data,offline=False):
    title="Institutional Benchmark Analytics" if data["key"]=="institutional" else "SAIX Fund vs. Tracking Index"
    body=f'<style>{STYLE}</style><h1>{title}</h1><p>{escape(display_name(data["portfolio"]))} · USD · paper portfolio</p>'
    if not data["comparisons"]:
        return page(title,body+"<p>At least two matched booked and benchmark closes are needed for this comparison.</p>",offline)
    if data["key"]=="institutional":
        body+='<p>Select a USD comparison index to explore the whole multi-strategy fund. Income is included in fund returns. A price-return equity index excludes dividends. The corporate bond total-return index includes income. The fund has no designated policy blend.</p>'
    else:
        body+='<p>The booked full-replication fund is measured against its official ten-stock basket. ETF NAV per share accounts for capital flows. Benchmark shares stay fixed while prices move.</p>'
    body+=f'<p>Latest booked valuation {data["book_through"]}.</p>'
    if len(data["comparisons"])>1:
        options="".join(f'<option value="{escape(slug)}"'+(" selected" if slug==data["default"] else "")+f'>{escape(r["name"])}</option>' for slug,r in data["comparisons"].items())
        body+=f'<label>Comparison index<select id="comparison-picker">{options}</select></label>'
    for slug,r in data["comparisons"].items():
        body+=(f'<section class="comparison-panel" data-comparator="{escape(slug)}"'+(" hidden" if slug!=data["default"] else "")+'>'+panel(r)+'</section>')
    body+=('<details><summary>Calculation Methods</summary>'
        '<p>Both return curves start at zero at the first shared close. For institutional holdings, previous NAV sets the denominator and booked investment P&amp;L removes cash transfers. Period differences are percentage points.</p>'
        '<p>Volatility and tracking error use the sample standard deviation of daily returns and of daily fund-minus-index returns, respectively, scaled by √252. The information ratio annualizes mean daily active return divided by its standard deviation. Daily statistics require adjacent US trading closes observed on both series.</p>'
        '<p>Sharpe uses average daily return above the USD secured overnight cash proxy, divided by the standard deviation of daily excess returns, scaled by √252. Beta is the slope of daily fund excess returns on daily benchmark excess returns. Alpha is the daily intercept multiplied by 252. Tiny or undefined denominators are displayed as a dash. Short samples make all annualized estimates sensitive to individual sessions.</p>'
        f'<p>Risk-free proxy: published <a href="https://www.newyorkfed.org/markets/reference-rates/sofr-averages-and-index">New York Fed SOFR Index</a>, snapshot through {data["risk_free_through"]}. Cash returns are changes between two observed index values. Missing endpoints are excluded.</p></details>'
        '<script>(()=>{const p=document.getElementById("comparison-picker");if(p)p.addEventListener("change",()=>{for(const s of document.querySelectorAll("[data-comparator]"))s.hidden=s.dataset.comparator!==p.value;});})();</script>')
    return page(title,body,offline)
