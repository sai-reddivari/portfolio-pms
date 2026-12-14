"""Publish four reviewed USD/JPY research exhibits in the workstation and offline bundle."""
from dataclasses import dataclass
from html import escape
from pathlib import Path
import re

from .shell import BRAND, page


SOURCE = Path(__file__).resolve().parents[1] / "research" / "usdjpy_machinelearning_research"
TITLE = "USD/JPY Forecast Research"


@dataclass(frozen=True)
class Exhibit:
    filename: str
    title: str
    description: str


# The private working manifest includes licensed daily observations.
# Only its separately reviewed shareable edition belongs in either presentation.
EXHIBITS = {
    "decision-clock": Exhibit("USD_JPY Decision Clock.html", "Decision Clock",
        "Compare three forecast designs on the same timeline. Select a design to see where an input overlaps the outcome it tries to predict."),
    "decision-window": Exhibit("USD_JPY Decision Window.html", "Decision Window",
        "Follow a Monday forecast into Tuesday. See when each input was measured, when it became available and how old it was at the decision."),
    "feature-manifest": Exhibit("Feature Manifest - Public.html", "Feature Manifest",
        "Inspect the candidate features by economic family on July 30, 2024. Read their definitions and compare the forecast hurdle with the next session’s outcome."),
    "feature-funnel": Exhibit("USD_JPY Feature Funnel.html", "Feature Funnel",
        "Trace candidates through correlation clustering, mutual information, and model-based selection. Compare training-window experiments with the 34-input frozen classifier."),
}
HURDLE = "The hurdle is the larger of 0.10% and half the trailing 20-session volatility."
TIMING = ("The research assumes the FX close is available at 5:00 p.m. New York time. "
          "The forward paper strategy checks its signal at 5:05 p.m. and requires a fresh quote to enter.")


def index_url(offline):
    return "usdjpy-research.html" if offline else "/usdjpy/research"


def exhibit_url(slug, offline):
    return f"usdjpy-{slug}.html" if offline else f"/usdjpy/research/{slug}"


def render_index(offline=False):
    portfolio = "usdjpy.html" if offline else "/usdjpy"
    cards = "".join(
        f'<section><h2><a href="{exhibit_url(slug, offline)}">{exhibit.title}</a></h2>'
        f'<p>{escape(exhibit.description)}</p></section>'
        for slug, exhibit in EXHIBITS.items()
    )
    body = (f'<a href="{portfolio}">USD/JPY Upside Strategy</a><h1>{TITLE}</h1>'
            '<p>The study tests whether the next eligible New York close will clear an upside hurdle. '
            f'{HURDLE} {TIMING}</p>'
            '<p>The 0.3418 model-score cutoff is a separate trading decision. An eligible score at or above the full-precision cutoff qualifies for the long signal.</p>'
            f'<div class="portfolio-dashboard">{cards}</div>')
    return page(TITLE, body, offline)


def render_exhibit(slug, offline=False):
    exhibit = EXHIBITS[slug]
    html = (SOURCE / exhibit.filename).read_text(encoding="utf-8")
    # The artwork uses locally installed typefaces from the authored CSS fallback stacks.
    html = re.sub(r'<link\s+rel="stylesheet" href="https://fonts\.googleapis\.com/[^"]+">', "", html)
    for original in ("The hurdle is half of the trailing 20-day volatility.",
                     "The hurdle is half of the last twenty days' volatility."):
        html = html.replace(original, HURDLE)
    html = html.replace("<html>", '<html lang="en">', 1)
    html = html.replace("</title>", f" · {BRAND}</title>", 1)
    home = "index.html" if offline else "/"
    navigation = (f'<nav aria-label="Exhibit navigation" style="max-width:1180px;margin:auto;padding:15px 20px 0">'
                  f'<a style="color:#284f99" href="{home}">{BRAND}</a> / '
                  f'<a style="color:#284f99" href="{index_url(offline)}">{TITLE}</a></nav>')
    note = ("The original study’s candidate feature set and selection experiments preceded the frozen 34-input model."
            if slug.startswith("feature-") else TIMING)
    return html.replace("<body>", "<body>" + navigation, 1).replace(
        "</header>", f'<p style="margin-top:0.6rem"><small>{note}</small></p></header>', 1)


def offline_pages():
    pages = {index_url(True): render_index(offline=True)}
    pages.update({exhibit_url(slug, True): render_exhibit(slug, offline=True) for slug in EXHIBITS})
    return pages
