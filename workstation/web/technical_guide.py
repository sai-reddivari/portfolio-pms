"""Public guide shared by the local workstation and its static reviewer edition."""
from .names import FX, INSTITUTIONAL, RETAIL, SAIX
from .shell import href, page


ABOUT = (
    '<p>I built SaiFi Investment Lab for independent research and practice. Trades are simulated '
    'and market inputs are dated. You’re welcome to share a link to the workbench or this guide. '
    'Third-party market data is subject to each provider’s terms. Sharing a link grants no '
    'permission to copy or redistribute that data.</p>'
    '<p>Questions, feedback or a paper portfolio idea? Email '
    '<a href="mailto:reddivari.sai95@gmail.com">reddivari.sai95@gmail.com</a>.</p>'
)


def render(offline=False):
    steps = (
        ("Identify", "Identify equities by ticker, FX by pair and derivatives by contract. For Kalshi, record payout terms and queue price history."),
        ("Book", "One PostgreSQL booking links the fill, fee and cash entries to the account and strategy sleeve."),
        ("Value", "Python values open lots at the instrument’s mark and calculates exposure, P&L and net asset value."),
        ("Serve", "Python serves local reports as HTML or JSON. Offline, the browser resizes hedges using saved inputs."),
    )
    books = (
        (SAIX, "/saix",
         "A passive ETF tracks a custom ten-stock US index. On subscriptions and redemptions, full replication targets each index weight. "
         "Cash-first allows 5 basis points of drift to limit trading. Trace a $209,158.92 redemption and compare returns, tracking error "
         "and exposure to the Fama–French five factors plus momentum against the benchmark."),
        (INSTITUTIONAL, "/hedge-research",
         "An institutional fund spans macro, equities and bonds. AI research proposes event contracts as a portfolio overlay for risk and return. "
         "Rising yields threaten its TLT Treasury and LQD corporate bond holdings. A hypothetical Fed hedge at 4¢ costs "
         "$2,134 with fees for 50,000 contracts. If January’s Fed upper bound exceeds 4.5%, the stress loss falls from $93,830 to $45,965. A miss costs $2,134."),
        (RETAIL, "/retail#related-contracts",
         "A retail trader can explore views on real-world events alongside perpetual futures in this paper book. AI research finds trades "
         "that hedge or extend an existing position. For a Notre Dame football title position, ten contracts on missing the semifinals cost $3.15 "
         "and pay $10 on a quarterfinal exit, saving $6.85. Both products use Kalshi today. Other exchanges could follow."),
        (FX, "/usdjpy/research",
         "For my CQF research, I developed a CatBoost model using gradient-boosted decision trees to forecast dollar gains against the yen. "
         "Its 34 inputs span FX momentum, US–Japan yield gaps, equities, volatility, oil, gold, yen positioning and scheduled events. "
         "The replay and forward paper trial buy dollars on a qualifying signal or stay in yen."),
    )
    diagram = ''.join(f'<li><h3>{label}</h3><p>{detail}</p></li>' for label, detail in steps)
    cards = ''.join(f'<section><h3><a href="{href(route, offline)}">{name}</a></h3><p>{detail}</p></section>'
                    for name, route, detail in books)
    body = (
        '<article class="technical-guide"><header><h1>SaiFi Investment Lab <span>Technical Guide</span></h1>'
        '<p>A multi-asset paper trading platform for retail and institutional portfolios. '
        'Each portfolio embeds AI-assisted research tailored to its strategy, grounded in the same instruments, prices and positions used to value the book.</p>'
        '<div class="architecture-links"><a class="guide-download" href="technical-guide.pdf" download>'
        'Download the one-page PDF <span aria-hidden="true">↓</span></a>'
        '<a class="source-link" href="https://github.com/sai-reddivari/portfolio-pms">View source on GitHub '
        '<span aria-hidden="true">↗</span></a></div></header>'
        f'<section class="guide-flow"><h2>From a paper fill to a marked position</h2><ol>{diagram}</ol></section>'
        '<section class="asset-coverage"><h2>Asset Coverage</h2><dl>'
        '<div><dt>Equities &amp; ETFs</dt><dd>Listed stocks and funds across equity, bond and commodity markets.</dd></div>'
        '<div><dt>Foreign exchange</dt><dd>USD/JPY spot for the dollar–yen strategy.</dd></div>'
        '<div><dt>Event contracts &amp; perps</dt><dd>Binary event contracts and perpetual futures on Kalshi.</dd></div>'
        '</dl></section>'
        f'<h2>Research inside each portfolio</h2><div class="guide-examples">{cards}</div>'
        '<h2>Engineering the shared platform</h2><p>Independent research projects '
        'and illustrative portfolios share one security master, pricing model and ledger. I use Python for booking and valuation, PostgreSQL for storage, '
        'and JavaScript for interactive scenarios.</p>'
        '<p><strong>Planned live paper edition.</strong> The hosted and offline editions use dated snapshots today. SAIX will rebalance, '
        'institutional research will revisit hedges as risks and markets change, new event contracts and perps in the retail book will prompt fresh research, '
        'and USD/JPY will paper trade qualifying signals.</p>'
        f'<footer><h2>About this edition</h2>{ABOUT}</footer></article>'
    )
    return page("Technical Guide", body, offline)
