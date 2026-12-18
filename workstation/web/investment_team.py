"""Local read-only institutional research roster and decision memory."""
from html import escape

from .shell import page


def _memory(item, label):
    if not item:
        return f'<div><b>{label}</b> · No decision recorded</div>'
    return (f'<details><summary>{label} · {escape(item["decision_id"])}</summary>'
            f'<p>{escape(item["thesis"])}</p><small>Evidence through {escape(str(item["as_of_at"]))}'
            f' · Recorded {escape(str(item["recorded_at"]))}</small></details>')


def render(data):
    body = ['''<style>
    .pm-roster{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(315px,100%),1fr));gap:14px}
    .pm-roster article{background:white;border:1px solid #d3dff1;border-top:3px solid #7495d4;
        padding:17px;border-radius:7px;overflow-wrap:anywhere}
    .pm-roster article.overlay{border-top-color:#9b81c6}
    .pm-roster h3{margin:0;font-size:1.16rem;color:#1d3154}
    .pm-roster div,.pm-roster details{font-size:.86rem;color:#445677;padding-top:6px}
    .pm-roster small{color:#395784}
    .pm-top{background:#172943;color:white;border-radius:7px;padding:20px}
    .pm-top p{max-width:80ch;margin:6px 0;color:white}
    .pm-top strong{color:#c5dcff}
    </style><h1>Investment Team</h1>
    <div class="pm-top"><strong>Multi-Strategy Allocation Fund · Paper mandates</strong>
    <p>The fund PM allocates risk across three sleeves and identifies the exposures to keep.
    The overlay team evaluates event contracts against the same holdings and cash limits.</p>
    <p>The local beta uses explicit rules for sleeve decisions and event screens. The mandates describe the wider research remit. A proposal is separate from an executed paper trade.</p></div>''']
    body.append('<p><a href="/operations#overlay">Inspect paper overlay fills</a> · <a href="/operations#core">Review core plans</a></p>')
    for title, roles in (("Fund Allocation", ("total_fund_pm", "head_of_overlay")),
                         ("Core Portfolios", ("core_pm",)), ("Event Contract Research", ("overlay_analyst",))):
        body.append(f'<h2>{title}</h2><section class="pm-roster">')
        for a in data["agents"]:
            if a["role"] not in roles:
                continue
            kind = "overlay" if "overlay" in a["role"] else "core"
            mandates = " · ".join(escape(m["sub_strategy"]) for m in a["mandates"])
            body.append(f'<article class="{kind}"><h3>{escape(a["name"])}</h3>'
                        f'<small>{mandates or "Fund-wide mandate"}</small><p>{escape(a["remit"])}</p>'
                        + _memory(a["latest_contemporaneous"], "Forward")
                        + _memory(a["latest_historical_replay"], "Replay") + "</article>")
        body.append("</section>")
    return page("Investment Team", "".join(body))
