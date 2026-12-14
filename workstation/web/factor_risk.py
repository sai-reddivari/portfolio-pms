"""Dated SAIX exposures and single-factor shocks for the site and portable HTML."""
from html import escape
import json
from pathlib import Path

from .shell import page
from .views import metric, table

JS = Path(__file__).with_suffix(".js").read_text()
DESCRIPTIONS = {
    "official": "Historical reference using the Kenneth French Data Library’s five US factors plus momentum. Each stock’s exposure is estimated over 504 sessions on the selected date.",
    "proxy": "Historical reconstruction using the independent xang1234 US equity factors and a 252-session window. Each portfolio close uses the latest complete set of ten stock estimates and its matching covariance measured by that close.",
    "replay": "Evidence available for the November 2 rebalance at 4 p.m. New York time. The manager could verify six stock estimates by that cutoff.",
}


def pct(value):
    return "—" if value is None else f"{value:.2%}"


def total_weight(constituents, field):
    weights = [c[field] for c in constituents]
    return pct(sum(weights)) if weights and all(w is not None for w in weights) else "—"


def num(value):
    return "—" if value is None else f"{value:+.3f}"



def market_comparison(r, data):
    reference = r.get("market_reference")
    if not reference or r["exposures"]["fund"] is None:
        return ""
    rows = []
    for j, label in enumerate(data["factors"]):
        fund = r["exposures"]["fund"][j]
        oef = reference["oef"][j]
        rows.append((label, num(fund), num(oef), num(fund - oef)))
    return ('<section class="market-comparison" aria-label="S&amp;P 100 comparison">'
            '<h2>SAIX vs. the S&amp;P 100 ETF</h2>'
            f'<p>Fund holdings at {r["date"]}. Both sides use the same six independent U.S. factors '
            f'over {reference["n_obs"]} sessions, {reference["window_start"]} through {r["measurement"]}.</p>'
            + table(["Factor beta", "SAIX fund", "iShares S&P 100 ETF (OEF)", "SAIX − OEF"], rows)
            + '<p>SAIX uses closing fund weights and stock betas. OEF is an S&amp;P 100 proxy estimated '
              'from daily NAV returns with distributions reinvested.</p>'
            + '<details><summary>S&amp;P 100 price index cross-check and sources</summary>'
            + '<p>The S&amp;P 100 price index (OEX) excludes dividends. Its index-return regression '
              'uses the same dates and factors.</p>'
            + table(["Factor beta", "S&P 100 price index (OEX)"], [
                (label, num(reference["oex"][j])) for j, label in enumerate(data["factors"])])
            + '<p><a href="https://www.ishares.com/us/products/239723/OEF">iShares fund data</a> · '
              '<a href="https://www.spglobal.com/spdji/en/indices/equity/sp-100/">S&amp;P index definition</a> · '
              '<a href="https://finance.yahoo.com/quote/%5EOEX/history/">OEX price history</a> · '
              '<a href="https://github.com/xang1234/factors/tree/daily-2026-12-04">Independent factor release</a>'
              '</p></details></section>')


def panel(r, data):
    mode = r["series"]
    size = len(r["constituents"])
    partial = r["covered"] < size
    body = f'<p>{DESCRIPTIONS[mode]}</p><div class="metrics">'
    body += metric("Holdings date", r["date"])
    body += metric("Constituents covered", f'{r["covered"]} of {size}')
    body += metric("Benchmark weight covered", pct(r["bench_coverage"]))
    body += metric("Invested fund weight covered", pct(r["fund_coverage"]))
    if r["measurement"]:
        body += metric("Factor estimate date", r["measurement"])
        age = f'{r["age_days"]} calendar days'
        if r["age_sessions"] is not None:
            age += f' · {r["age_sessions"]} sessions'
        body += metric("Measurement age", age)
    body += '</div>'
    exposures = r["exposures"]
    if exposures:
        body += market_comparison(r, data)
        body += "<h2>" + ("Covered Factor Contributions" if partial else "Factor Exposures") + "</h2>"
        coverage_text = ("Only the covered names contribute to these totals. Weights retain their share of the entire portfolio."
                         if partial else "Each beta is multiplied by its closing portfolio weight. Cash has zero factor exposure.")
        body += f"<p>{coverage_text} Active exposure is fund minus benchmark.</p>"
        body += table(["Factor", "Fund", "Benchmark", "Active"], [
            (label, num(exposures["fund"][j] if exposures["fund"] is not None else None),
             num(exposures["benchmark"][j]), num(exposures["active"][j] if exposures["active"] is not None else None))
            for j, label in enumerate(data["factors"])])
        volatility = r["annualized_systematic_vol"]
        body += "<h3>Annualized systematic volatility" + (" · covered names" if partial else "") + "</h3>"
        body += table(["Fund", "Benchmark", "Active"], [[pct(volatility[k]) for k in ("fund", "benchmark", "active")]])
        body += "<p><small>Uses the six betas and their matched daily covariance, annualized over 252 sessions. Security-specific risk is excluded.</small></p>"
        if exposures["fund"] is not None:
            payload = escape(json.dumps({"fund": exposures["fund"], "active": exposures["active"], "nav": r["fund_nav"]}), quote=True)
            options = "".join(f'<option value="{j}">{escape(label)}</option>' for j, label in enumerate(data["factors"]))
            scope = "covered holdings" if partial else "holdings"
            body += (f'<section class="shock" data-shock="{payload}"><h2>Single-Factor Shock</h2>'
                     f'<p>Move one factor and hold the others flat. Dollar impact uses the {scope} and closing fund NAV.</p>'
                     '<div class="grid-tools"><label>Factor<select class="shock-factor">'+options+'</select></label>'
                     '<label>Factor move (%)<input class="shock-size" type="number" step="0.25" value="-1" min="-100" max="100"></label>'
                     '<output aria-live="polite"></output></div></section>')
    else:
        body += "<p><strong>No usable factor observations for this model and date.</strong> Pick an earlier session or explicitly select another model.</p>"
    body += "<h2>Constituent Coverage</h2>" + table(
        ["Ticker", "Fund weight", "Index weight", "Last observation", "Estimate"],
        [(c["ticker"], pct(c["fund_weight"]), pct(c["benchmark_weight"]), c["last_observation_date"] or "—",
          c["availability_status"].replace("_", " ") if c["status"] == "ok" else c["status"].replace("_", " "))
         for c in r["constituents"]],
        footer=("Constituents", total_weight(r["constituents"], "fund_weight"),
                total_weight(r["constituents"], "benchmark_weight"), "", ""))
    if exposures:
        body += "<details><summary>Constituent betas and model vintage</summary>" + table(
            ["Ticker", *data["factors"]], [(c["ticker"], *[num(x) for x in (c["betas"] or [None] * 6)]) for c in r["constituents"]])
        body += f'<p><small>Model {escape(r["model"])} · Input vintage {escape(r["vintage"])}</small></p></details>'
    return body


def render(data, offline=False):
    title = "SAIX Equity Factor Risk"
    link = "saix-full-replication.html" if offline else "/saix"
    body = (f'<h1>{title}</h1><p><a href="{link}">SAIX Index Tracker</a> and {escape(data["benchmark"])}. '
            'Compare their six equity-factor exposures and see how a factor move affects the fund.</p>')
    ordered = ("proxy", "official", "replay")
    choices = {s: sorted(data["series"][s]) for s in ordered if data["series"].get(s)}
    if not choices:
        return page(title, body + "<p>The SAIX research bundle has not been imported.</p>", offline)
    selected = next(iter(choices))
    preferred = {}
    for s, dates in choices.items():
        complete = [d for d in dates if data["series"][s][d]["exposures"] is not None]
        preferred[s] = complete[-1] if complete else dates[-1]
    session = preferred[selected]
    catalog = escape(json.dumps(choices), quote=True)
    body += f'<div class="grid-tools" id="factor-controls" data-dates="{catalog}" data-preferred="{escape(json.dumps(preferred), quote=True)}"><label>Model and use<select id="factor-series">'
    body += "".join(f'<option value="{s}"' + (" selected" if s == selected else "") + f'>{escape(data["labels"][s])}</option>' for s in choices)
    body += f'</select></label><label>Portfolio close<select id="factor-day"><option>{session}</option></select></label></div>'
    body += '<section id="factor-result">' + panel(data["series"][selected][session], data) + "</section>"
    for s, dates in choices.items():
        for day in dates:
            body += f'<template id="factor-{s}-{day}">{panel(data["series"][s][day], data)}</template>'
    return page(title, body + f"<script>{JS}</script>", offline)
