"""Portable research and ledger controls. Only expose fields needed by the reader."""
from pathlib import Path
from decimal import Decimal
from . import operations as ops, routes, book
from .names import LABELS, display_name
from .views import e, table, usd, metric
from .usdjpy import NY, yen
from ..reports import usdjpy, institutional as institutional_data
from ..reports.reference import securities

WEB=Path(__file__).parent
STYLE="""<style>
.saved-tools{display:flex;flex-wrap:wrap;align-items:end;gap:.65rem;padding:.85rem 1rem;margin:1rem 0;background:#eaf1fc;border:1px solid #cfdbef;border-radius:.5rem}
.saved-tools label{font-size:.88rem;font-weight:600;color:#213959;max-width:100%;min-width:0}
.saved-tools :is(input,select){background:white;color:#172c4c;font-weight:400;max-width:min(16rem,100%);min-height:36px}
.saved-tools button{min-height:36px}.saved-count{font-weight:600;padding:.45rem}
.saved-card{border:1px solid #d1ddef;background:white;padding:1rem;border-radius:.5rem;margin:.8rem 0}
.saved-card h2{margin:0 0 .55rem}.saved-links{display:flex;flex-wrap:wrap;gap:.6rem 1.3rem;margin:.85rem 0;font-weight:600}
.saved-card details{overflow-wrap:anywhere}.saved-card .scroll{max-height:28rem}
.saved-card th{position:sticky;top:0}.saved-card th:first-child{min-width:8rem}
.saved-card[hidden],tr[hidden]{display:none!important}.saved-card .metrics{margin:.7rem 0}
</style>"""


def operations(op):
    checks=op['checks']
    overlay=op['overlay']
    plans=op['core']
    paid=overlay.get('prior_orders',[])
    ideas=overlay.get('ideas',[])
    ids=set(LABELS)
    accounts=[a for a in checks['accounts'] if a['portfolio'] in ids]
    stats=''.join(metric(k,checks[v]) for k,v in [('Bookings','bookings'),('Fills','fills'),('Cash entries','cash_entries')])
    stats+=metric('Reconciliation','Matched' if checks.get('breaks')==[] else 'Review needed')
    html=ops.STYLE+'<div class="paper-operations"><h1>Paper Operations</h1>'
    html+='<p>Trace a portfolio decision from the proposed trade to its effect on cash and risk. The figures below come from one saved reconciliation run.</p>'
    html+='<div class="saved-links"><a href="#core">Core trade plans</a><a href="#overlay">Booked hedges</a><a href="#screen">Candidate stress tests</a><a href="investment-team.html">Investment Team</a><a href="chicago.html">Chicago Temperature</a></div>'
    html+='<div class="metrics">'+stats+'</div><p>Saved run · '+ops._time_element(ops._timestamp(op['at']))+'</p>'
    html+='<div class="portfolio-dashboard"><section><h2>Ledger reconciliation</h2>'
    html+='<p>Independent replay · '+str(len(checks['breaks']))+' differences. One fill can create multiple cash entries.</p>'
    html+=table(['Paper portfolio','Currency','Account cash'],[(display_name(a['portfolio'])+' · '+a['name'],a['currency'],f"{Decimal(a['cash']):,.2f}") for a in accounts])
    html+='<div class="saved-links"><a href="trades.html">Inspect fills →</a><a href="cash.html">Reconcile cash →</a></div></section>'
    html+='<section><h2>Market coverage</h2><p>Compare open instruments with the number marked during this run.</p>'
    html+=table(['Market','Open','Marked','Exceptions'],[(label,op[key]['coverage']['open_instruments'],op[key]['coverage']['marked_instruments'],len(op[key]['exceptions'])) for key,label in [('binary','Event contracts'),('perps','Perpetuals')]])
    html+=f'<p>SAIX close · {e(checks["saix_close"])}<br>Multi-Strategy close · {e(checks["institutional_close"])}</p>'
    html+=f'<p>USD/JPY · {e(op["fx"]["status"])} · {e(op["fx"]["reason"]).replace("_"," ")}</p><a href="usdjpy.html">Review signal checks →</a></section></div>'
    html+=ops._plans(plans)
    html+='<section id="overlay"><h2>Booked paper hedges</h2><p>Only the oil and gold strategies qualify for purchases in this trial. Each has a $50 limit, including fees. The core sleeve funds each hedge.</p>'
    spent=sum(Decimal(str(r['cost'])) for r in paid)
    html+='<div class="metrics">'+metric('Purchases',len(paid))+metric('Paid including fees',usd(spent))+metric('Trial budget left',usd(100-spent))+'</div>'
    html+='<div class="portfolio-dashboard">'
    for r in paid:
        html+=f'<section><h3>{e(r["sleeve"])} · {e(r["focus"])}</h3><p>{e(r["thesis"])}</p>'
        html+=f'<p><strong>{e(r["quantity"])} {e(r["outcome"])}</strong> · {e(r["ticker"])} · {e(r["state"])}</p>'
        html+='<p>Cost with fees '+usd(r['cost'])+' · P&amp;L '+usd(r.get('pnl'))+'</p>'
        html+=f'<a href="trades.html#booking_id={int(r["booking_id"])}">Review booking #{int(r["booking_id"])} →</a></section>'
    html+='</div></section><section id="screen"><h2>Candidate stress tests</h2>'
    html+=f'<p>{len(overlay["discovery"])} market families screened · {sum(r["inspected"] for r in overlay["discovery"])} markets inspected. Each scenario tests one candidate against the same sleeve shock. A pass means the strategy declined that trade. These are conditional outcomes, not forecasts.</p>'
    for r in ideas:
        verdict='Declined' if r['status']=='Pass' else e(r['status'])
        html+=f'<details class="saved-card"><summary>{e(r["sleeve"])} · {e(r["focus"])} · {e(r["outcome"])} {e(r["ticker"])} · {verdict}</summary>'
        html+=f'<p>{e(r["thesis"])}</p><p><b>Decision</b> · {e(r["reason"])}</p>'
        html+='<div class="metrics">'+''.join(metric(k,usd(r[v])) for k,v in [('Without hedge','stress'),('If it pays','if_pays'),('If it misses','if_misses')])+'</div></details>'
    return html+'</section></div>'


def directory(db):
    rows=securities(db)['securities']
    cols=['provider_symbol','name','instrument_type','instrument_subtype','exchange','base_currency','quote_currency','reference_source','setup_method']
    head=['Ticker','Name','Type','Subtype','Exchange','Base','Quote','Source','Setup']
    html='<h1>Security Master</h1><p>Find the instrument behind a holding. Review how it was registered and trace its activity in this dated edition.</p>'
    return html+table(head,([r[k] or '—' for k in cols] for r in rows))


def activity(db):
    r=usdjpy.report(db)
    trips=r['trips']
    if len(trips)!=r['historical']['round_trips']:
        raise ValueError('FX count mismatch')
    return ('<section class="saved-card"><h2>Booked historical round trips</h2>'
        f'<p>{len(trips)} completed paper trades · New York time · Net trading result {yen(sum(t["net_jpy"] for t in trips))}. Select a booking to see its fill.</p>'
        +table(['Entry ID','Exit ID','Bought USD','Sold USD','USD units','Fees (JPY)','Net P&L (JPY)'],
        [(t['entry_booking'],t['exit_booking'],t['entry_at'].astimezone(NY).strftime('%Y-%m-%d %H:%M'),
          t['exit_at'].astimezone(NY).strftime('%Y-%m-%d %H:%M'),f'{t["units"]:,}',yen(t['fees']),yen(t['net_jpy'])) for t in trips])+'</section>')


def institutional(db):
    data=routes.institutional_report(db)
    result='<section class="saved-card"><h2>Compare portfolio closes</h2><p>Choose a saved date to inspect the fund and its sleeve exposures at that close. The dashboard below stays on its original snapshot.</p>'
    result+='<div class="saved-links"><a href="operations.html#core">Core plans</a><a href="operations.html#overlay">Booked hedges</a><a href="operations.html#screen">Stress tests</a><a href="investment-team.html">Investment Team</a></div>'
    days=list(reversed(data['sessions']))
    result+='<label>As of<select id="close-date">'+''.join(f'<option>{e(d)}</option>' for d in days)+'</select></label>'
    for j,d in enumerate(days):
        r=data if d==data['as_of'] else institutional_data.report(db,str(d))
        if str(r['as_of'])!=str(d):raise ValueError('Unexpected close')
        result+='<div data-close="'+e(d)+'"'+(' hidden' if j else '')+'><div class="metrics">'
        result+=''.join(metric(label,usd(r["totals"][v])) for v,label in [('nav','Net assets'),('cash','Cash'),('market_value','Market value'),('receivable','Receivable'),('pnl','Daily P&L')])+'</div>'
        if r.get('carried_marks',{}).get('count'):
            result+=f'<p>Partial valuation · {r["carried_marks"]["count"]} positions carry earlier marks.</p>'
        result+='<details><summary>Holdings at this close · '+str(len(r["positions"]))+'</summary>'+table(['Sleeve','Ticker','Units','Market value','Daily P&L'],[(p['strategy'],p['symbol'],book.fmt(p['quantity'],'quantity'),usd(p['market_value']),usd(p['daily_pnl'])) for p in r['positions']])+'</details></div>'
    return result+'</section>'


def decorate(files,db):
    script='<script>'+WEB.joinpath('hosted_controls.js').read_text()+'</script>'
    def update(name,content):
        key=name+'.html'
        html=files[key].decode()
        files[key]=html.replace('</main>',STYLE+content+script.replace('<script>',f'<script data-report="{name}">',1)+'</main>' ).encode()
    files['operations.html']=files['operations.html'].replace(b'</main>',STYLE.encode()+b'</main>')
    update('usdjpy',activity(db))
    key='institutional.html'
    html=files[key].decode()
    anchor='<div class="metrics">'
    if anchor not in html: raise ValueError('Missing institutional totals')
    files[key]=html.replace(anchor,institutional(db)+anchor,1).encode()
    for name in ('securities','corporate-actions','pricing-rules','prices','positions','trades','institutional','retail','saix-full-replication'):
        update(name,'')


def verify(files):
    expected={
        'chicago':['Open paper positions','What the strategy knew','ch-cycle','ch-audit'],
        'operations':['Ledger reconciliation','Market coverage','Core portfolio plans','Candidate stress tests'],
        'institutional':['close-date','data-close='],
        'usdjpy':['Booked historical round trips','Entry ID'],
        'securities':['Source','Setup'],
        'prices':['id="prices"'],
        'corporate-actions':['Outstanding accrued'],
        'trades':['data-setting="trade"'],
        'positions':['data-setting="position"'],
        'desk':['createPublicDesk'],
    }
    for key,labels in expected.items():
        text=files[key+'.html'].decode()
        for label in labels:
            if label not in text:
                raise ValueError(f'Missing {label} in {key}')
        if key not in ('desk','chicago','operations') and 'data-report=' not in text:
            raise ValueError('Missing portable controls in '+key)
    if any(term in files['chicago.html'] for term in (b'window.chicagoReplay',b'ask_size',b'source_id',b'received_at')):
        raise ValueError('Private weather evidence cannot be exported')
