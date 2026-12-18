"""USD/JPY forecast, execution, and accounting dashboard."""
from base64 import b64encode
from decimal import Decimal
from functools import lru_cache
from zoneinfo import ZoneInfo

from ..reports.usdjpy_research import BUNDLE
from .views import e, metric, page, table, usd
from .fx_research import index_url

NY=ZoneInfo("America/New_York")


def yen(n):
    if n is None:
        return "Pending"
    return f"{'−' if n<0 else ''}¥{abs(n):,.2f}"


@lru_cache(maxsize=3)
def _image(name):
    return b64encode((BUNDLE / (name+".png")).read_bytes()).decode("ascii")


def _figure(name,alt,caption):
    return (f'<figure class="fx-figure"><img src="data:image/png;base64,{_image(name)}" alt="{e(alt)}">'
            f'<figcaption>{e(caption)}</figcaption></figure>')


def _forecast(m):
    worked=m["worked"]
    return ('<section><h2>What the Model Predicts</h2>'
            '<p>At the New York close, CatBoost asks whether the dollar will strengthen against the yen by the next eligible FX close. '
            'A positive outcome must exceed the larger of 0.10% and half the trailing 20-session volatility.</p>'
            '<h3>September 30, 2026 · Frozen Forecast</h3>'
            '<div class="metrics">'+metric("Model score",f'{worked["score"]:.4f}')+
            metric("Entry cutoff",f'{m["threshold"]:.4f}')+metric("Signal","Qualifies")+'</div>'
            f'<p>The score crossed the development cutoff. USD/JPY subsequently rose {worked["realized_bp"]:.2f} bp by October 1, above that day’s {worked["hurdle_bp"]:.2f} bp hurdle. '
            'This score was reproduced retrospectively. Its magnitude reflects model evidence; probability calibration was unverified.</p>'
            '<details><summary>How well did it rank days?</summary>'+
            table(["Frozen model","Pooled reserved-year AUC"],[(k,f"{v:.3f}") for k,v in m["auc"].items()])+
            f'<p>Across {m["scored"]} eligible forecasts, CatBoost ranked a randomly selected positive day above a negative day about 59% of the time. '
            'CatBoost was designated before reserved scoring. XGBoost subsequently ranked higher.</p>'+
            _figure("reserved_pairs","Quarterly held-out ROC-AUC for shortlist and own-price models, with results varying across R1 to R4.",
                    "Reserved-year results by quarter. The table above pools all eligible forecasts.")+
            _figure("selection_comparison","Development ROC-AUC across three research selection designs.",
                    "Earlier development experiments. The dashed segments change several settings; the solid segments change the wrapper selection step.")+
            '</details></section>')


def _features(m):
    parts=['<section><h2>Model Inputs</h2><p>The frozen model uses 34 fitted inputs. Open a family to see each field, source and calculation.</p><div class="fx-families">']
    for fam in m["families"]:
        parts.append(f'<details><summary>{e(fam["name"])} <span>{len(fam["features"])}</span></summary><p>{e(fam["summary"])}</p>')
        for row in fam["features"]:
            parts.append(f'<div class="fx-field"><strong>{e(row["name"])}</strong><small>Input {row["order"]} · {e(row["source"])}</small><p>{e(row["formula"])}</p></div>')
        parts.append('</details>')
    parts.append('</div><p><small>Inputs follow the source publication or assumed availability time. The original eligibility pipeline also checked five additional candidate fields.</small></p></section>')
    return "".join(parts)


def _observation(observation):
    if not observation:
        return ""
    labels = {
        "historical_live_quote_and_delivery_coverage": "Historical forecast delivery and executable quotes",
        "post_holdout_to_forward_funding": "Between the holdout and forward funding",
        "forward_observation": "Forward supervised sessions and market evidence",
    }
    reasons = {
        "no_predeclared_supervised_session": "No approved supervised session is connected.",
        "frozen_replay_mismatch": "Frozen replay reconciliation requires review.",
        "forward_account_mismatch": "Forward account reconciliation requires review.",
        "open_position_requires_exit_review": "An open position requires exit review.",
        "same_session_exit_cooldown": "Same-session reentry cooldown is in effect.",
    }
    status = reasons.get(observation["reason"], "No eligible forward decision was observed.")
    periods = [
        (labels.get(period["kind"], "Forward decision coverage"),
         period.get("from_session", period.get("session")),
         period.get("through_session", period.get("through_as_of", "")[:10]))
        for period in observation["uncovered_periods"]
    ]
    audit = observation["historical_replay"]
    audit_message = ""
    if audit and audit["reconciled"]:
        audit_message = (
            f'<p>Reconciled {audit["round_trips"]} modeled round trips and {audit["fill_count"]} booked legs '
            f'with {yen(Decimal(audit["cash_jpy"]))} in ending cash.</p>'
        )
    return ('<h3>Evidence Coverage</h3>'+f'<p>{e(status)}</p>'+audit_message
            +table(["Uncovered period", "From", "Through"], periods))


def _execution(r):
    live=r["forward"]
    body=('<section><h2>Decision and Execution</h2><ol class="fx-clock">'
          '<li><strong>5:00 p.m. New York · Observe</strong><br>Assume the FMP close is available. Check all other inputs against their publication and eligibility times.</li>'
          '<li><strong>5:05 p.m. · Decide</strong><br>A qualifying forward score permits one fully funded US$1,000 purchase. Seek a fresh ask before 5:10 p.m.</li>'
          '<li><strong>Next eligible session, 5:00 p.m. · Exit</strong><br>Sell at the first qualified bid. An unfilled exit stays open and suspends new entries. Skip same-date reentry.</li></ol>'
          '<details><summary>Entry requirements and historical fills</summary>'
          '<p>Forward entry needs a quote ≤60 seconds old, sufficient displayed size and a spread ≤¥0.10 per dollar. The trial is designed for 20 supervised sessions.</p>'
          '<p>The historical replay used the next eligible Tokyo fixing to enter and that day’s New York close to exit. '
          'Assumed full spread was four pips, plus ¥10 commission on each fill.</p>'+
          _figure("information_clock","Example research clock showing Tokyo, US close and New York FX anchor relative to the next session.",
                  "Original study example of the assumed information clock. The forward paper decision adds five minutes after the FX anchor.")+'</details>')
    if live:
        body+=('<h3>Forward Paper Account</h3>'
               f'<p>Funded {e(live["inception"])} · {yen(live["cash_jpy"])} cash · {live["base_units_usd"]:,.0f} open USD units · {live["fill_count"]} paper fills.</p>')
        if live["mark"] is not None:
            body+=f'<p><small>Account value {usd(live["nav_usd"])} at {live["mark"]:,.3f} JPY/USD, {e(live["mark_session"])} FMP close.</small></p>'
    return body+_observation(r.get("observation"))+'</section>'


def _performance(r):
    h=r["historical"]
    m=r["research"]
    benchmark=m["long_benchmark"]
    return (f'<section><h2>Historical Replay Performance</h2><p>{e(r["first_session"])} through {e(r["last_session"])} · separately funded JPY account</p>'
            '<div class="metrics">'+metric("Trading P&L",yen(h["net_jpy"]))+
            metric("Return on seed",f'{h["return_pct"]:.3f}%')+metric("Exit-translated P&L",usd(h["attributed_usd"]))+'</div>'+
            table(["Policy","Round trips","Net trading P&L"],[
                ("Frozen signal",h["round_trips"],yen(h["net_jpy"])),
                ("Buy on every eligible score",benchmark["trades"],yen(Decimal(benchmark["net_jpy"]))),
                ("Hold JPY cash at zero interest",0,yen(0))])+
            '<p>The two trading policies share the same execution assumptions and cooldown. Their time in the market differs.</p>'
            '<details><summary>Cash and costs</summary>'+table(["Item","JPY amount"],[
                ("Opening cash",yen(h["seed_jpy"])),("Gross trading P&L",yen(h["gross_jpy"])),
                ("Modeled spread cost",yen(h["modeled_spread_jpy"])),("Commissions",yen(h["fees_jpy"])),
                ("Closing cash",yen(h["cash_jpy"]))])+'</details></section>')


def render(r,offline=False):
    title="USD/JPY Portfolio"
    body='<h1>USD/JPY Upside Strategy</h1><p>This portfolio tests whether economic and market signals can time a fully funded USD position against JPY cash. A historical execution replay and a separately funded forward trial use the same frozen upside model.</p>'
    body += f'<p><a href="{index_url(offline)}">Explore USD/JPY Forecast Research</a></p>'
    if not r["ready"]:
        return page(title,body+"<p>The local book is awaiting the original CQF replay inputs.</p>",offline)
    m=r["research"]
    h=r["historical"]
    report_link="research-report.pdf" if offline else m["report_url"]
    appendix_link="technical-appendix.pdf" if offline else m["appendix_url"]
    body+=(f'<p class="fx-research-links"><a href="{e(m["repository"])}">GitHub Research Repository</a> · '
           f'<a href="{e(report_link)}">Research Report (PDF)</a> · <a href="{e(appendix_link)}">Technical Appendix (PDF)</a></p>'
           '<style>.fx-research-links{margin-bottom:1rem}.fx-figure{margin:1rem 0}.fx-figure img{display:block;width:100%;height:auto}.fx-figure figcaption{font-size:.82rem;color:#536076}.fx-families details{border-bottom:1px solid #d9dce3;padding:.25rem 0}.fx-families summary span{font:600 .75rem system-ui;color:#41365c;background:#ebe6f4;border-radius:1rem;padding:.15rem .5rem}.fx-field{padding:.4rem .25rem;overflow-wrap:anywhere}.fx-field strong,.fx-field small{display:block}.fx-field p{font-size:.86rem}.fx-clock{padding-left:1.3rem}.fx-clock li{padding:.15rem 0 .5rem}</style>'
           '<div class="portfolio-dashboard">'+_forecast(m)+_features(m)+_execution(r)+_performance(r)+'</div>')
    body+=('<details><summary>USD Account Reconciliation</summary>'+table(["USD measure","Amount","Calculation"],[
        ("Opening account value",usd(h["opening_usd"]),"Opening yen cash ÷ opening JPY per USD"),
        ("Closing account value",usd(h["closing_usd"]),"Closing yen cash ÷ closing JPY per USD"),
        ("USD change in account value",usd(h["usd_change"]),"Closing USD value less opening USD value"),
        ("Currency effect on idle seed cash",usd(h["cash_translation_usd"]),"Opening yen seed revalued at the closing exchange rate"),
        ("Strategy effect at closing rate",usd(h["strategy_at_final_fix_usd"]),"Net yen trading P&L ÷ closing JPY per USD"),
        ("Trading P&L translated at each exit",usd(h["attributed_usd"]),"Sum of each trade’s yen P&L divided by its exit reference rate")])+
        "<p>The currency effect plus the strategy effect at the closing rate equals the change in USD account value.</p></details>")
    body+='<details><summary>Monthly Realized Trading P&L</summary>'+table(
        ["Month","Round trips","Net trading P&L (JPY)","Translated at each exit (USD)"],
        [(m["month"],m["trades"],yen(m["net_jpy"]),usd(m["net_usd_at_exit"])) for m in r["monthly"]], footer=("Total", h["round_trips"], yen(h["net_jpy"]), usd(h["attributed_usd"])))+'</details>'
    if not offline:
        body+=('<details><summary>Booked Historical Round Trips</summary>'+table(
            ["Entry ID","Exit ID","Entry (New York)","Exit (New York)","USD units","Entry JPY/USD","Exit JPY/USD","Net JPY"],
            ((t["entry_booking"],t["exit_booking"],t["entry_at"].astimezone(NY).strftime("%Y-%m-%d %H:%M"),
              t["exit_at"].astimezone(NY).strftime("%Y-%m-%d %H:%M"),f'{t["units"]:,}',t["entry"],t["exit"],yen(t["net_jpy"])) for t in r["trips"]), footer=("Total", "", "", "", "", "", "", yen(h["net_jpy"])))+
            "</details>"+f'<p><a href="/trades?portfolio_id={int(r["portfolio_id"])}&amp;start_date={e(r["first_session"])}&amp;end_date={e(r["last_session"])}">View All {h["fill_count"]} Booked Fills</a></p>')
    return page(title,body,offline)
