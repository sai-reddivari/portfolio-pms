"""Build a local, read-only review edition from a pinned, verified public snapshot."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import json
import re
import hedges
import insights
from guide_pdf import update

SRC = Path(__file__).resolve().parent
ROOT = SRC.parent
BASE = ROOT / "output"
OUT = ROOT / "output" / "saifi-review"
VERSION = "e6b6056e2aa4e337256a3598c985c898299c46a41ae239e5ddecc6dca9da46eb"


def asset(name):
    return (SRC/name).read_text()


def replace(t, key, value):
    if t.count(key) != 1:
        raise ValueError("Unexpected layout: " + key)
    return t.replace(key,value)


def desk(t):
    start = t.index('function ideasDemo(el)')
    stop = t.index('module.exports = ideasDemo;',start)+len('module.exports = ideasDemo;')
    t = t[:start]+asset('ideas.js')+t[stop:]
    t = replace(t,'</head>','<style>'+asset('payoff.css')+asset('ideas.css')+'</style></head>')
    t = replace(t,'function fridayDesk(el) {',asset('payoff.js')+'\nfunction fridayDesk(el) {\n  let move = 5;')
    t = replace(t,'      basket +', '      basket +\n      '+json.dumps(asset('payoff.html'))+' +')
    t = replace(t,'    el.querySelector(\'form\').onsubmit',"""    drawPayoff(el,choices,limits,move,p=>move=p);
    const chart = el.querySelector('.payoff');
    const run = el.querySelector('.hedge-run');
    chart.before(run);
    const stateNote = document.createElement('p');
    stateNote.className='pay-position';
    stateNote.textContent = !order.qty ? 'Before trading · No futures held.' :
      'Confirmed position · ' + n + (n===1?' short':' shorts') + (actual.failed.length ? ' · Missed limits · '+actual.failed.join(' and ')+'.' : ' · Within limits.') +
      (open ? ' A second fill would '+(possible.failed.length?'miss the '+possible.failed.join(' and ').toLowerCase()+' limit.':'meet the limits.'):'');
    chart.querySelector('.pay-decision').after(stateNote);
    const form = el.querySelector('#limitsForm');
    form.oninput = () => {
      const startButton = el.querySelector('[data-step="start"]');
      if (startButton) startButton.disabled = true;
      form.querySelector('button').textContent = 'Apply new limits';
      stateNote.textContent='Limits edited. Apply the new limits to update the comparison.';
    };
    el.querySelector('form').onsubmit""")
    t = replace(t,'class="panel"><h2>Run the order simulation', 'class="panel hedge-run"><h2>Run the order simulation')
    t = replace(t, "    if (k === 'reset') {\n      order = PaperOMS.empty();", "    if (k === 'reset') {\n      move=5;\n      order = PaperOMS.empty();")
    t = replace(t, "    $('reload').hidden = ['friday','ideas'].includes(tab);", """    $('reload').hidden = !scoped;
    document.querySelector('.pd header + p').hidden = !scoped;
    document.querySelector('.pd h1').textContent = scoped ? 'Portfolio Desk' : tabs[tab];
    document.querySelector('.pd .eyebrow').textContent = tab==='ideas' ? 'AI prototype · Scripted simulation' : 'Trading desk · Browser simulation';
    document.querySelectorAll('.nav-desk a[href^="desk.html"]').forEach(a=>{
      if(a.hash===(scoped?'':'#'+tab)) a.setAttribute('aria-current','page');
      else a.removeAttribute('aria-current');
    });""")
    t = t.replace('Ideas · Beta','Text to Trade · Beta')
    t = t.replace('Scripted demo · Limit losses through Friday while keeping some upside. Does the hedge still fit after you sell stock?', 'The goal is to keep some upside while limiting losses. Sell stock and test whether the hedge still fits.')
    t = t.replace('Portfolio Hedge · Beta</h2>', 'How much protection can you keep?</h2>')
    t = t.replace('Practice only · Uses the browser MES simulator.', 'Practice only · Uses the browser futures simulator.')
    t = t.replace('Run the order simulation</h2>', 'Run the order simulation</h2><p class="meta">One short Micro E-mini S&amp;P 500 future (MES) offsets $30,000 of stock exposure in this example.</p>')
    t = t.replace('Temporary simulation · Simulated US stock and ETF fills · No fees, interest or corporate actions. The four strategy books are separate. Beta demos run only in your browser. No broker connection.', 'Simulated trades stay in this tab. They do not change the four paper portfolios or reach a broker.')
    return t


def review_navigation(t):
    # Move the existing families in document order, preserving the active page and sublinks.
    start = t.index('<section class="nav-portfolios">')
    end = t.index('</section>', start) + len('</section>')
    dashboards = replace(t[start:end], '<h2>Portfolios &amp; Strategies</h2>',
                         '<h2>Portfolio Dashboards</h2>')
    operations = '<section class="nav-book">'
    return replace(t[:start] + t[end:], operations,
                   insights.navigation() + dashboards + operations)


def revise(name,t):
    t=hedges.enhance(name,t)
    if name in ('usdjpy-decision-clock.html','usdjpy-decision-window.html'):
        t=replace(t,'</head>',"""<style>
        .wrap{grid-template-columns:minmax(0,1fr)}
        .wrap>*{min-width:0;overflow-wrap:anywhere}
        .wrap figure{margin-inline:0;min-width:0}
        @media(max-width:990px){.wrap .chart::before{content:"Scroll across to follow the timeline →";display:block;color:var(--muted);margin-bottom:.6rem}}
        </style></head>""")
    t=t.replace('You’re welcome to share a link to the workbench or this guide.', 'Please keep access details and materials private.')
    t=t.replace('Sharing a link grants no permission','Access grants no permission')
    t=t.replace('PaperTrading Portfolio Workbench','Paper Trading Workbench')
    if name=='index.html':
        start=t.index('<header class="guide-intro">')
        end=t.index('<section class="architecture-panel">',start)
        t=t[:start]+asset('home.html')+t[end:]
        t=t.replace('Workstation Guide ·','Explore ·')
    if name=='technical-guide.html':
        t=replace(t,'A hypothetical Fed hedge', '<a href="hedge-research.html#size-hedge">A hypothetical Fed hedge</a>')
        t=t.replace('Each portfolio embeds AI-assisted research tailored to its strategy, grounded in the same instruments, prices and positions used to value the book.', 'Each strategy uses its own holdings and price history. Reviewed research, rules-based decisions and scripted AI examples are labeled separately.')
    if name=='desk.html':
        t=desk(t)
    if name=='retail.html':
        t=t.replace('In the <a href="#related-contracts">Contract Payoff Lab</a><a class="subnav" href="chicago.html">Chicago Temperature</a>,', 'In the <a href="#related-contracts">Contract Payoff Lab</a>,')
        t=t.replace('The research assistant pairs it','The saved research pairs it')
    if name=='usdjpy.html':
        t=replace(t,'<h2>Booked historical round trips</h2>','<h2 id="ti-roundtrips">Booked historical round trips</h2>')
    t=t.replace('>Ideas · Beta</a>', '>Text to Trade · Beta</a>')
    if 'class="nav-book"' in t:
        t=review_navigation(t)
        t=replace(t,'</head>','<style>'+asset('review.css')+'</style></head>')
        if name not in ['index.html','desk.html','insights.html','technical-guide.html']:
            tag,explain={
                'operations.html':('Paper replay','Recorded decisions and ledger checks'),
                'investment-team.html':('Paper research','Recorded plans and rules-based decisions'),
                'hedge-research.html':('Interactive simulation','Resizing leaves the paper tickets unchanged'),
                'chicago.html':('Paper replay','Recorded decisions with illustrative quotes and marks'),
                'trade-lab.html':('Interactive simulation','Practice only'),
                'paper-oms.html':('Interactive simulation','Simulated orders and fills'),
                'prices.html':('Illustrative data','Synthetic prices for practice'),
                'saix-cash-first.html':('Historical simulation','Alternative rebalance policy'),
            }.get(name, ('Paper portfolio','Dec 17, 2026 snapshot · Valuation dates vary by instrument'))
            t=replace(t,'<main id="main">',f'<main id="main"><div class="sr-tag"><b>{tag}</b>{explain}<a href="index.html#explore">Explore SaiFi →</a></div>')
    if name=='order-recovery.html':
        t=t.replace('<div class="eyebrow">Trading desk</div>','<div class="eyebrow">Trading desk · Interactive simulation</div>')
    return t


def build():
    archive=BASE/'SaiFi-Release.zip'
    manifest=json.loads((BASE/'SaiFi-release-manifest.json').read_text())
    if sha256(archive.read_bytes()).hexdigest()!=VERSION or manifest['sha256']!=VERSION:
        raise ValueError('Snapshot changed. Recheck dates, ticket prices and controls before updating.')
    with ZipFile(archive) as z:
        assets={k:z.read(k) for k in manifest['assets']}
    if {k:sha256(v).hexdigest() for k,v in assets.items()}!=manifest['assets']:
        raise ValueError('Asset mismatch')
    pages={k:v.decode() for k,v in assets.items() if k.endswith('.html')}
    shell=pages['operations.html'].split('<main id="main">')[0]
    shell=re.sub('<title>.*?</title>','<title>Trading Insights · SaiFi Investment Lab</title>',shell).replace(' aria-current="page"','')
    pages['insights.html']=shell+'<main id="main">'+insights.render(pages)+'</main></div></body></html>'
    fund=[p for p in insights.grid(pages['positions.html']) if p['portfolio']==insights.FUND]
    section=insights.research_ui.mandates(insights.research_ui.portfolio(fund))
    pages['investment-team.html']=replace(pages['investment-team.html'],'<h2>Fund Allocation</h2>',section+'<h2>Fund Allocation</h2>')
    for k,t in pages.items():
        t=revise(k,t)
        if re.search(r'localhost|127\.0\.0\.1|[.]local-runtime|/Users/|/private/tmp|deskKey|desk\.json|api[_-]key|password=|<script[^>]* src=|fetch\s*\(|private hiring|interview prep|postgres(?:ql)?://|welcome to share',t,re.I):
            raise ValueError('Review disclosure in '+k)
        assets[k]=t.encode()
    assets['technical-guide.pdf']=update(assets['technical-guide.pdf'])
    site=OUT/'site'
    site.mkdir(parents=True,exist_ok=True)
    for k,data in assets.items():
        (site/k).write_bytes(data)
    if {p.name for p in site.iterdir() if not p.name.startswith('.')}!=set(assets):
        raise ValueError("Unexpected preview files")
    (OUT/'manifest.json').write_text(json.dumps({'baseline':VERSION,'assets':{k:sha256(v).hexdigest() for k,v in assets.items()}},indent=2))
    print('Local preview only',len(pages),'pages in',site)

if __name__=='__main__':
    build()
