"""Shared navigation for the local workstation and its portable reports."""
from html import escape
from pathlib import Path

from .names import FX, INSTITUTIONAL, RETAIL, SAIX, display_name

BRAND = "SaiFi Investment Lab"
DESCRIPTOR = "PaperTrading Portfolio Workbench"

STYLE = Path(__file__).with_name("workstation.css").read_text()
BOOK = (("/positions", "Positions"), ("/trades", "Trade History"), ("/cash", "Cash Ledger"))
DESK = (("/paper-oms", "Paper OMS"), ("/order-recovery", "Order Recovery"), ("/trade-lab", "Paper Trade Lab"))
PORTFOLIOS = (
    ("/saix", SAIX, (
        ("/factor-risk", "Equity Factor Exposures"),
        ("/performance?portfolio=saix", "Fund vs. Tracking Index"),
        ("/saix/rebalancing-policy", "Index Rebalancing Policy"))),
    ("/institutional", INSTITUTIONAL, (
        ("/performance?portfolio=institutional", "Benchmark Analytics"),
        ("/hedge-research", "Event-Contract Hedge Scenarios"))),
    ("/retail", RETAIL, (
        ("/retail#related-contracts", "Contract Payoff Lab"),)),
    ("/usdjpy", FX, (
        ("/usdjpy/research", "Forecast Design and Evidence"),
        ("/usdjpy/execution-policy", "Signal and Execution Policy"))),
)
REFERENCE = (("/securities", "Security Master"), ("/prices", "Pricing Data"),
             ("/corporate-actions", "Corporate Actions"), ("/benchmarks", "Benchmarks"),
             ("/pricing-rules", "Pricing Rules"))
FILES = {"/": "index.html", "/retail": "retail.html", "/saix": "saix-full-replication.html",
         "/saix/rebalancing-policy":"saix-rebalancing-policy.html", "/usdjpy/execution-policy":"usdjpy-execution-policy.html",
         "/institutional": "institutional.html", "/usdjpy": "usdjpy.html", "/usdjpy/research": "usdjpy-research.html",
         "/performance?portfolio=saix": "performance-saix.html",
         "/performance?portfolio=institutional": "performance-institutional.html"}
for route in ("/paper-oms", "/order-recovery", "/technical-guide", "/securities", "/trade-lab", "/cash", "/positions", "/trades", "/benchmarks", "/factor-risk", "/trading-algorithms", "/hedge-research"):
    FILES[route] = route[1:] + ".html"


def href(route, offline):
    if not offline:
        return route
    base, sep, anchor = route.partition("#")
    return FILES[base] + sep + anchor


def page(title, body, offline=False):
    current = {"Technical Guide": "/technical-guide", "Workstation Guide": "/", "SAIX ETF Portfolio": "/saix",
               "Prediction Markets Retail Trading": "/retail", "Institutional Multi-Strategy": "/institutional",
               "USD/JPY Portfolio": "/usdjpy", "Cash Ledger": "/cash", "Positions": "/positions",
               "SAIX Rebalancing Policy": "/saix/rebalancing-policy", "USD/JPY Execution Policies": "/usdjpy/execution-policy", "Trade history": "/trades", "Benchmarks": "/benchmarks", "Factor Risk": "/factor-risk",
               "SAIX Equity Factor Risk": "/factor-risk", "Institutional Benchmark Analytics": "/performance?portfolio=institutional", "SAIX Fund vs. Tracking Index": "/performance?portfolio=saix", "Institutional Hedge Scenarios": "/hedge-research",
               "USD/JPY Forecast Research": "/usdjpy/research"}.get(title)
    if current is None:
        current = next((route for route,name in (*DESK,*BOOK,*REFERENCE)
                        if name.casefold() == title.casefold()), None)
    family = next(((route,name) for route,name,children in PORTFOLIOS
                   if current == route or any(current==child for child,_ in children)), None)
    if title == "Paper Operations":
        current = "/operations"
    if title == "Investment Team":
        current, family = "/investment-team", ("/institutional", INSTITUTIONAL)
    region = "guide"
    crumb = ""
    if family:
        parent,name=family
        region=parent[1:]
        if current != parent:
            crumb=f'<div class="breadcrumb"><a href="{escape(href(parent,offline))}">{escape(name)}</a> <span aria-hidden="true">/</span> {escape(title)}</div>'
    elif current in dict(BOOK):
        region="operations"
    elif current in dict(REFERENCE):
        region="reference"

    def link(route, label, nested=False):
        active = ' aria-current="page"' if route == current or title.casefold() == label.casefold() else ''
        css = ' class="subnav"' if nested else ''
        return f'<a href="{escape(href(route,offline))}"{css}{active}>{escape(label)}</a>'
    guide_current = ' aria-current="page"' if current == "/technical-guide" else ''
    nav = [f'<div class="guide-nav"><a href="{href("/technical-guide",offline)}"{guide_current}>'
           'Technical Guide <span aria-hidden="true">→</span></a></div>',
           '<section class="nav-desk"><h2>Trading Desk</h2>',
           ''.join(link(*pair) for pair in DESK),
           '</section><section class="nav-book"><h2>Portfolio Operations</h2>',
           '' if offline else link('/operations','Paper Operations'),
           ''.join(link(*pair) for pair in BOOK),
           '</section><section class="nav-reference"><h2>Reference Data</h2>',
           ''.join(link(*pair) for pair in REFERENCE if not offline or pair[0] in FILES),
           '</section><section class="nav-portfolios"><h2>Portfolios &amp; Strategies</h2>']
    for route, name, children in PORTFOLIOS:
        if route == "/institutional" and not offline:
            children = (*children, ("/investment-team", "Investment Team"))
        if route == "/retail" and not offline:
            children = (*children, ("/chicago", "Chicago Temperature"))
        nav_class="nav-family current-family" if family and family[0]==route else "nav-family"
        nav.append(f'<div class="{nav_class}">'+link(route,name)+''.join(link(*p,nested=True) for p in children)+'</div>')
    nav.append('</section>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(display_name(title))} · {BRAND}</title><style>{STYLE}</style></head>'
            f'<body class="area-{region}"><a class="skip" href="#main">Skip to content</a><div class="layout">'
            f'<aside><a class="brand" href="{href("/",offline)}"><span class="wordmark">{BRAND}</span><small>{DESCRIPTOR}</small></a>'
            '<button class="menu" aria-label="Toggle navigation" aria-expanded="false" '
            'onclick="this.setAttribute(\'aria-expanded\',this.getAttribute(\'aria-expanded\')!==\'true\')">Menu</button>'
            '<nav aria-label="Workbench navigation">'+''.join(nav)+'</nav></aside><main id="main">'+crumb+body+'</main></div></body></html>')
