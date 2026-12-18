"""Entry point and reviewer directory for both editions of the workstation."""
from .technical_guide import ABOUT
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
            '<section class="guide-desk"><h2>Trading Desk</h2>'
            '<p>Three contracts ordered. Two filled. You asked to cancel the last one. How many do you own, and how many have a confirmed stop?</p>'
            '<div class="ops-links">'
            f'<a href="{href("/paper-oms",offline)}">Place a paper futures order →</a>'
            f'<a href="{href("/order-recovery",offline)}">Explore Order Recovery →</a>'
            f'<a href="{href("/trade-lab",offline)}">Try the Paper Trade Lab →</a>'
            '</div></section>'
            '<section class="architecture-panel"><h2>System Architecture</h2>'
            '<p>Follow one fill through instrument identification, trade and cash booking, and position valuation. '
            'See how Python and PostgreSQL turn those records into the figures in each dashboard.</p>'
            '<div class="architecture-links">'
            f'<a href="{href("/technical-guide",offline)}">Read the Technical Guide <span aria-hidden="true">→</span></a>'
            '<a class="source-link" href="https://github.com/sai-reddivari/portfolio-pms">Explore the source on GitHub '
            '<span aria-hidden="true">↗</span></a></div></section>'
            '<section class="guide-operations"><h2>Portfolio Operations</h2><div class="ops-links">')
    for route,label in (("/positions","Explore positions"),("/trades","Review booked trades"),("/cash","Reconcile cash")):
        body += f'<a href="{href(route,offline)}">{label} <span aria-hidden="true">→</span></a>'
    body += '</div></section><h2>Portfolio Dashboards</h2><div class="guide-grid">'
    for key,name,description,route,action in PORTFOLIO_PATHS:
        body += (f'<section class="guide-card {key}"><h3>{name}</h3><p>{description}</p>'
                 f'<a href="{href(route,offline)}">{action} →</a></section>')
    body += ('</div><div class="guide-notes"><section><h2>Reference Data &amp; Accounting</h2>'
             f'<p>The <a href="{href("/securities",offline)}">Security Master</a> gives each instrument a common identity across trades, '
             'holdings and prices. A fund can hold the same ETF in two sleeves. Each sleeve keeps its own quantity and cost basis, '
             'while both use the same instrument and closing price.</p>'
             f'<p>Open <a href="{href("/trades",offline)}">Trade History</a> to see who owns a fill and what they paid. '
             f'The <a href="{href("/cash",offline)}">Cash Ledger</a> follows the money by account and currency, including '
             'trade principal, fees and settlement.</p>'
             f'<p>The <a href="{href("/saix",offline)}">SAIX redemption</a> shows why those records matter together. Canceling ETF shares '
             'creates an amount owed to the investor. Selling stocks raises the cash. Once the sales settle and the investor is paid, '
             'the fund can reconcile the cash balance and clear the payable.</p>'
             '</section>'
             '<section><h2>Valuation, Performance &amp; Risk</h2><p>A stock position is shares multiplied by its as-traded closing price. FIFO matches sales against purchases to separate realized gains from the P&amp;L on open lots. Dividend entitlement enters the book on the ex-date and moves from receivable to cash on payment.</p><p>Binary contracts use a dated probability-price mark and outcome-specific settlement. Perpetual exposure reflects signed quantity and contract size, while margin remains part of the account cash. FX reports distinguish trading gains in yen from changes in their dollar value.</p><p>FMP equity closes mark the stock books. Kalshi bid and ask snapshots supply contract midpoints. FRED index levels and J-Quants Japanese market data support comparisons and research. Fund performance strips out subscriptions and redemptions; annualized tracking error measures the variability of daily fund-minus-index returns. The SAIX factor view weights each stock’s estimated sensitivities by its share of NAV.</p></section></div><section><h2>About This Edition</h2>')
    body += ('<p>This edition captures the paper books at export. Date controls, hedge scenarios and factor shocks work in your browser offline.</p>' if offline
             else '<p>This local edition queries the paper books as you navigate. Each dashboard shows its own valuation dates and links to the research used by that portfolio.</p>')
    body += ABOUT + "</section>"
    return page("Workstation Guide",body,offline)
