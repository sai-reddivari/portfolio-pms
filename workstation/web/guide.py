"""Entry point and reviewer directory for both editions of the workstation."""
from .names import FX, INSTITUTIONAL, RETAIL, SAIX
from .shell import BRAND, DESCRIPTOR, href, page

PORTFOLIO_PATHS = (
    ("saix", SAIX, "Follow a cash redemption from ETF share cancellation to stock sales and settlement. Compare the tracking cost of two rebalance policies.", "/saix", "Open ETF dashboard"),
    ("institutional", INSTITUTIONAL, "Compare the four strategies, inspect a proposed stock sale, and test how a Fed or GDP contract changes the loss under stress.", "/institutional", "Open multi-strategy dashboard"),
    ("retail", RETAIL, "Open the Contract Payoff Lab to compare a holding with a second contract tied to the same event. Change the quantity to see what the pair earns or loses under each outcome.", "/retail", "Explore the retail book"),
    ("fx", FX, "Trace a model score from its economic inputs through a paper trading decision. Inspect the historical fills and the separately funded forward trial.", "/usdjpy", "Explore the FX strategy"),
)


def render(offline=False):
    body = (f'<header class="guide-intro"><h1>{BRAND}</h1><div class="guide-subtitle">{DESCRIPTOR}</div>'
            '<p>Follow a paper trade from execution to cash, holdings and P&amp;L, then examine the investment decision behind it. Explore equity and ETF rebalancing, binary contracts, perpetual futures and an FX signal. We’re building an AI research assistant into each portfolio and trading algorithm to investigate potential sources of return and ways to hedge risk. Explore the evidence behind a proposed hedge or compare two trades against the same benchmark.</p>'
            '<p class="guide-note">These illustrative portfolios test the workbench against real portfolio decisions. Fills are simulated. Each dashboard identifies its data dates, research assumptions and booked activity.</p></header>'
            '<section class="guide-operations"><h2>Portfolio Operations</h2><div class="ops-links">')
    for route,label in (("/positions","Explore positions"),("/trades","Review booked trades"),("/cash","Reconcile cash"),("/trade-lab","Try a paper trade")):
        body += f'<a href="{href(route,offline)}">{label} <span aria-hidden="true">→</span></a>'
    body += '</div></section><h2>Portfolio Dashboards</h2><div class="guide-grid">'
    for key,name,description,route,action in PORTFOLIO_PATHS:
        body += (f'<section class="guide-card {key}"><h3>{name}</h3><p>{description}</p>'
                 f'<a href="{href(route,offline)}">{action} →</a></section>')
    body += ('</div><div class="guide-notes"><section><h2>System Architecture</h2>'
             '<p>A paper fill carries a portfolio, account, strategy sleeve and instrument. Python resolves the instrument in the security master. For a newly registered event market, its Kalshi ticker and payout terms identify the contract and a history request tells the market-data loader what to backfill. Subsequent refreshes use the configured provider and price basis.</p>'
             '<p>The booking module links the fill to its cash entries in PostgreSQL. SQL joins instruments, transactions and dated marks by ID. Python builds positions and values them by product. The read-only web API serves those reports as HTML or JSON, and the exporter packages snapshots for offline use.</p>'
             '<p><a href="https://github.com/sai-reddivari/portfolio-pms">Explore the source on GitHub</a></p></section>'
             '<section><h2>Valuation, Performance &amp; Risk</h2><p>A stock position is shares multiplied by its as-traded closing price. FIFO matches sales against purchases to separate realized gains from the P&amp;L on open lots. Dividend entitlement enters the book on the ex-date and moves from receivable to cash on payment.</p><p>Binary contracts use a dated probability-price mark and outcome-specific settlement. Perpetual exposure reflects signed quantity and contract size, while margin remains part of the account cash. FX reports distinguish trading gains in yen from changes in their dollar value.</p><p>FMP equity closes mark the stock books. Kalshi bid and ask snapshots supply contract midpoints. FRED index levels and J-Quants Japanese market data support comparisons and research. Fund performance strips out subscriptions and redemptions; annualized tracking error measures the variability of daily fund-minus-index returns. The SAIX factor view weights each stock’s estimated sensitivities by its share of NAV.</p></section></div><section><h2>Reviewing This Edition</h2>')
    body += ('<p>This download captures the paper books at export. Date controls, hedge scenarios and factor shocks work in your browser offline.</p>' if offline
             else '<p>This local edition queries the paper books as you navigate. Each dashboard shows its own valuation dates and links to the research used by that portfolio.</p>')
    body += ('<p>Have a paper portfolio idea you’d like to see here? Email <a href="mailto:reddivari.sai95@gmail.com">reddivari.sai95@gmail.com</a> with the investment question you want to test. For feedback on a report, include the portfolio, valuation date and figure.</p>'
             '</section>')
    return page("Workstation Guide",body,offline)
