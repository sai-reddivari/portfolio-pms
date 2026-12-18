"""Server-rendered views for the private SaiFi paper account."""
from html import escape as esc
from urllib.parse import quote

from .orders import attribution, block
from .review import D, clock, load, p
from .ui_helpers import form, usd

PREVIEW = 'http://127.0.0.1:8918/'
MARKETS = {
    'KXNOTE10Y': '10-year yield', 'KXWTI': 'WTI crude', 'KXBRENTD': 'Brent crude',
    'KXGOLDD': 'Daily gold', 'KXGOLDW': 'Weekly gold', 'KXFEDDECISION': 'Fed decision',
}


def screen(content, back='', empty=False):
    local = (f'<a href="{back}">← Back without booking</a>' if back else '''
        <a href="#compare">Compare proposals</a>
        <a href="#risk">Portfolio limits</a>
        <a href="#results">Paper results</a>
        <a href="#history">Previous runs</a>''')
    if empty:
        local = ''
    return f'''
    <a class="skip" href="#main">Skip to review</a>
    <div class="layout">
      <aside>
        <a class="brand" href="{PREVIEW}index.html">SaiFi Investment Lab<small>Paper Trading Workbench</small></a>
        <input id="menu" type="checkbox" aria-label="Show navigation"><label for="menu">Menu</label>
        <nav aria-label="Workbench">
          <h2>Private account</h2>
          <a aria-current="page" href="#main">{"Compare size" if back else "Research Decisions"}</a>
          {local}
          <h2>Trading Insights</h2>
          <a href="{PREVIEW}insights.html#multi-strategy">Multi-Strategy</a>
          <a href="{PREVIEW}insights.html#research">Saved examples ↗</a>
          <h2>Portfolios &amp; Strategies</h2>
          <a class="fund" href="{PREVIEW}institutional.html">Multi-Strategy Allocation Fund</a>
          <a class="sub" href="{PREVIEW}investment-team.html">Investment Team</a>
          <a class="sub" href="{PREVIEW}hedge-research.html">Event-Contract Hedge Scenarios</a>
        </nav>
      </aside>
      <main id="main">{content}</main>
    </div>'''


def stamp(value):
    return esc(value[:19].replace('T', ' ')) + '&nbsp;UTC'


def coverage(pct):
    # A near-complete offset can still leave a loss. Avoid rounding through review thresholds.
    pct = D(str(pct))
    if 0 < pct < D('.005'):
        return '&lt;0.01%'
    for threshold in (1, 100):
        if threshold - D('.005') <= pct < threshold:
            return f'&lt;{threshold}%'
    return f'{pct:.2f}%'


def market(idea):
    series = idea['ticker'].split('-')[0]
    return esc(MARKETS.get(series, series))


def fund_delta(candidate):
    return sum(D(str(x)) for x in candidate['baseline'].values())


def table(headers, rows, title):
    head = ''.join(f'<th scope="col">{h}</th>' for h in headers)
    return (f'<div class="scroll" tabindex="0" role="region" aria-label="{title}">'
            f'<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>')


def decision(risk):
    exceptions = [x for x in risk['limits'] if D(str(x['excess'])) > 0]
    if not exceptions:
        return ('All portfolio weights are within limits',
                'Check whether any proposed contract covers enough of its target loss to justify the cost.')
    x = max(exceptions, key=lambda item: D(str(item['excess'])))
    high = D(str(x['weight'])) > D(str(x['high']))
    bound = x['high'] if high else x['low']
    item = esc(x['name'])
    title = f'Review {item} before adding a hedge'
    if x['name'] == 'LQD + VCIT + VCSH':
        title = 'Review the bond concentration before adding a hedge'
        item += ' account for'
    else:
        item += ' is at'
    base = ('of invested US Fixed Income assets ' if x['name'] == 'LQD + VCIT + VCSH' else '')
    return title, (f'{item} {D(str(x["weight"])):.2f}% {base}against a {bound}% '
                   f'{"ceiling" if high else "minimum"}. The gap is <b>{usd(x["excess"])}</b> '
                   'at unchanged invested value. A hedge would leave the weights unchanged. '
                   '<a href="#risk">Check the limits ↓</a>')


def exposures(risk):
    groups = sorted(risk['groups'].items(), key=lambda pair: -D(str(pair[1])))
    core = D(str(risk['core']))
    bars = holdings = ''
    for group, amount in groups:
        pct = 100 * D(str(amount)) / core
        bars += f'''<div class="exposure">
            <div class="row"><b>{esc(group)}</b><b>{pct:.2f}%</b></div>
            <div class="track" aria-hidden="true"><i style="width:{pct:.4f}%"></i></div>
            <span>{usd(amount)}</span></div>'''
        rows = ''.join(f'<tr><th scope="row">{esc(s)}</th><td>{esc(x["risk"])}</td>'
                       f'<td>{usd(x["value"])}</td></tr>'
                       for s, x in risk['positions'].items() if x['group'] == group)
        holdings += f'<h3>{esc(group)} · {usd(amount)}</h3>' + table(
            ['Holding', 'Exposure', 'Value'], rows, 'Holdings by exposure')
    limits = ''
    for x in risk['limits']:
        flag = D(str(x['excess'])) > 0
        amount = f'<small>Review {usd(x["excess"])}</small>' if flag else ''
        limits += f'''<tr class="{'flag' if flag else ''}"><th scope="row">{esc(x['name'])}{amount}</th>
            <td>{D(str(x['weight'])):.2f}%</td><td>{x['low']}–{x['high']}%</td></tr>'''
    return f'''<section id="risk">
        <h2>Where the portfolio carries risk</h2>
        <div class="pair">
          <div class="panel"><h3>{usd(core)} in core investments</h3>
            <p class="hint">Share of invested value across strategies</p>{bars}</div>
          <div class="panel limits"><h3>Allocation and concentration</h3>
            {table(['Exposure', 'Weight', 'Range'], limits, 'Portfolio limits')}
            <p class="hint">Each strategy, or sleeve, is a share of core investments. Holding limits use the
            value invested in that sleeve. Review amounts assume the same invested value, with any
            concentration excess reinvested in the sleeve. No rebalance orders are generated.</p></div>
        </div>
        <details class="panel holdings"><summary>Exposure by risk group and holding</summary>{holdings}</details>
    </section>'''


def budgets(data):
    rows = ''.join(f'<tr><th scope="row">{esc(name)}</th><td>{usd(annual)}</td>'
                   f'<td>{usd(each)}</td><td>{usd(active)}</td></tr>'
                   for name, (annual, each, active) in p.POLICIES.items())
    return f'''<details class="budgets"><summary>How the budgets work</summary>
      <p>Paid this year <b>{usd(data['spent'])}</b> · Open cost <b>{usd(data['outstanding'])}</b></p>
      {table(['Policy', 'Per year', 'Per proposal', 'Outstanding'], rows, 'Budget limits')}
      <p>Each policy uses whole contracts at the same observed offer, limited by available quantity,
      cash and budget. Net payout cannot exceed the targeted stress loss. Only the conservative
      size or less can be submitted for review.</p></details>'''


def comparison(data, reviews):
    rows = ''
    for idx, (_, _, decision_kind, why) in enumerate(reviews):
        c = data['candidates'][idx]
        i, case = c['idea'], c['cases']['Conservative']
        pct = D(str(case['pays'])) * 100 / D(str(i['target_loss']))
        status = esc(decision_kind) if decision_kind else ('Scenario only' if why else 'Review size')
        if i.get('overlap'):
            status += '<small class="overlap">Existing hedge</small>'
        rows += f'''<tr><th scope="row"><a href="#case-{idx}">{market(i)} ↓</a>
            <small>{esc(i['focus'])} · {esc(i['outcome'])}</small></th>
            <td>{usd(i['target_loss'])}</td><td>{usd(case['cost'])}</td>
            <td>{usd(case['pays'])}</td><td><b>{coverage(pct)}</b></td><td>{status}</td></tr>'''
    if not rows:
        return '<section class="panel" id="compare"><h2>No proposals in this review</h2>' + budgets(data) + '</section>'
    return f'''<section class="panel" id="compare"><h2>How much of each loss could a hedge cover?</h2>
        <p>Compare one proposal at a time at its conservative size. If the contract misses, you lose
        the cost including fees. Coverage is the net gain if it pays divided by the target loss.</p>
        {table(['Proposal', 'Target loss', 'Cost', 'Gain if paid', 'Coverage', 'Status'], rows, 'Conservative sizes')}
        {budgets(data)}</section>'''


def sizing_limit(c):
    sizes = {int(c['cases'][name]['qty']) for name in p.POLICIES}
    if len(sizes) != 1 or not next(iter(sizes)):
        return ''
    n = next(iter(sizes))
    if n == int(c['idea']['depth']):
        reason = f'Only {n:,} whole contracts were available at this price.'
    else:
        reason = 'The cash available or the target loss limits the size before a larger budget helps.'
    return f'<p><b>All three budgets allow the same size.</b> {reason}</p>'


def proposal(data, idx, key, kind, why):
    c = data['candidates'][idx]
    i = c['idea']
    total = fund_delta(c)
    overlap = ('<p class="overlap">Overlaps existing protection on ' +
               ', '.join(esc(t) for t in i.get('overlap', [])) +
               '. The comparison tests this proposal on its own.</p>') if i.get('overlap') else ''
    rows = ''
    for name in ['No new hedge', *p.POLICIES]:
        case = c['cases'][name]
        rows += f'''<tr class="{'selected' if name == 'Conservative' else ''}">
          <th scope="row">{esc(name)}</th><td>{int(case['qty']):,}</td>
          <td>{usd(case['miss'])}</td><td>{usd(case['pays'])}</td>
          <td>{usd(total + D(str(case['pays'])))}</td></tr>'''
    if kind:
        controls = f'<b>Investor decision · {esc(kind)}</b>'
    else:
        n = int(c['cases']['Conservative']['qty'])
        buttons = (f'<label>Contracts <input type="number" min="1" max="{n}" name="qty" value="{n}"></label>'
                   '<button name="action" value="size">Compare size</button>') if n else ''
        buttons += '<button class="secondary" name="action" value="reject">Decline</button>'
        controls = (f'<p class="warning"><b>Scenario only</b> · {esc(why)}</p>' if why else '')
        controls += form(dict(key=key), buttons)
    return f'''<article class="panel" id="case-{idx}">
       <div class="row"><span class="kicker">{idx+1:02} &nbsp; {esc(i['sleeve'])} · {esc(i['focus'])}</span>
       <a href="#compare">Compare proposals ↑</a></div>
       <h2>{market(i)} · {esc(i['outcome'])}</h2>
       <p class="lead">{esc(i['thesis'])}</p>
       {overlap}
       <p><b>{esc(i['ticker'])}</b> · {esc(i['rules'])}</p>
       <p class="hint">Offer {usd(i['price'])} · {int(i['depth']):,} contracts available · {stamp(i['observed_at'])}</p>
       <p>Target loss <b>{usd(i['target_loss'])}</b> · Core portfolio under stress <b>{usd(total)}</b>.
       Existing hedges are held flat.</p>
       {table(['Policy', 'Contracts', 'If it misses', 'If it pays', 'Fund if paid'], rows, 'Net changes by policy')}
       {sizing_limit(c)}
       <p class="hint"><b>Earlier automated trial rules and risks</b> · {esc(i['reason'])}</p>
       <footer>{controls}</footer></article>'''


def render(db, slot='', message=''):
    runs = db.execute("select ref,recorded from saifi_control.journal where kind='research' order by recorded desc limit 30").fetchall()
    if not runs:
        return screen('<h1>Review the portfolio before adding a hedge</h1>' +
                      form({}, '<button name="action" value="refresh">Run research</button>'), empty=True)
    ref = next((x for x, t in runs if x == 'run/' + slot), runs[0][0])
    data = load(db, ref)
    title, lead = decision(data['risk'])
    now = clock()
    reviews = []
    for idx, c in enumerate(data['candidates']):
        key = ref[4:] + '/' + str(idx)
        row = db.execute('select kind from saifi_control.journal where ref=%s', ('review/' + key,)).fetchone()
        reviews.append((idx, key, row[0] if row else '', '' if row else block(data, c, now)))
    status = f'<p class="notice" role="status">{esc(message)}</p>' if message else ''
    refresh = form({}, '<button name="action" value="refresh">Refresh research</button>')
    dates = ''.join(f'<a href="/?slot={quote(k[4:], safe="")}">{t:%Y-%m-%d %H:%M:%S %Z}</a>' for k, t in runs)
    prior = '<b>Previous run · </b>' if ref != runs[0][0] else ''
    reasons = {why for _, _, kind, why in reviews if not kind}
    if len(reasons) == 1 and '' not in reasons:
        status += f'<p class="warning"><b>Scenario only</b> · {esc(reasons.pop())}</p>'
    html = f'''<header>
      <div class="row"><span class="kicker">Research Decisions · Multi-Strategy</span><b>Private paper account</b></div>
      <h1>{title}</h1><p class="lead">{lead}</p>
      <div class="row evidence"><div>{prior}Holdings <b>{esc(data['session'])}</b> · Review <b>{stamp(data['finished'])}</b>
      <br>{len(reviews)} proposals · Only an approved paper fill changes the portfolio.</div>{refresh}</div>
      {status}
      <details id="history"><summary>Previous research runs</summary><div class="dates">{dates}</div></details>
    </header>'''
    note = db.execute("select evidence->>'text' from saifi_control.journal where ref=%s", ('note/' + ref[4:],)).fetchone()
    if note:
        html += '<section class="panel"><h2>Scheduled research assessment</h2><p class="note">' + esc(note[0]) + '</p></section>'
    html += comparison(data, reviews) + exposures(data['risk'])
    html += ''.join(proposal(data, *review) for review in reviews)
    skipped = ''.join('<li>' + esc(x) + '</li>' for x in data['skipped'])
    html += '<section class="panel"><h2>Skipped markets</h2>' + ('<ul>' + skipped + '</ul>' if skipped else '<p>None.</p>') + '</section>'
    html += '<section class="panel" id="results"><h2>Investor-approved paper results</h2>'
    rows = attribution(db)
    if not rows:
        html += '<p>No approved fills yet. Scenario values are excluded.</p>'
    for order, bid, ticker, cost, sid, pnl in rows:
        outcome = f'Settlement #{sid} · Net result {usd(pnl)}' if sid else 'Awaiting settlement'
        html += f'<p>{esc(order)} · Booking #{bid} · {esc(ticker)} · Paid {usd(cost)} · {outcome}</p>'
    return screen(html + '</section><a href="#main">Back to the review ↑</a>')


def size_page(data, c, i, n, why, approval, key):
    slot, idx = key.split('/')
    back = f'/?slot={quote(slot, safe="")}#case-{int(idx)}'
    total, cost = fund_delta(c), D(str(i['cost']))
    offset = n - cost
    overlap = ('<p class="overlap">Existing protection overlaps this scenario. Review ' +
               ', '.join(esc(t) for t in i['overlap']) + ' before comparing payouts.</p>') if i.get('overlap') else ''
    rows = ''
    for name, base, pays, misses in [
        ('Contract', 0, offset, -cost),
        (esc(i['sleeve']), i['stress'], i['if_pays'], i['if_misses']),
        ('Core portfolio', total, total + offset, total - cost),
    ]:
        rows += f'<tr><th scope="row">{name}</th><td>{usd(base)}</td><td>{usd(pays)}</td><td>{usd(misses)}</td></tr>'
    return screen(f'''<header>
      <div class="row"><span class="kicker">Research Decisions · Compare size</span><b>Private paper account</b></div>
      <h1>{n:,} contract{'s' if n != 1 else ''} could offset {coverage(i['offset_pct'])} of the target loss</h1>
      <p class="lead">If {esc(i['outcome'])} pays, the net gain is <b>{usd(offset)}</b> against
      a modeled loss of {usd(i['target_loss'])} on {esc(i['focus'])}. Otherwise you lose <b>{usd(cost)}</b>,
      including {usd(i['fee'])} in fees.</p>
      <p class="hint">Holdings {esc(data['session'])} · Review {stamp(data['finished'])}</p>
    </header>
    <section class="panel sizing">
      <div class="kicker">{market(i)} · {esc(i['outcome'])} · {esc(i['ticker'])}</div>
      <h2>What changes under the same market shock?</h2>
      {overlap}
      <p>{esc(i['rules'])}</p>
      <p class="hint">Offer {usd(i['price'])} · {int(i['depth']):,} contracts available · {stamp(i['observed_at'])}</p>
      {table(['Modeled change', 'No new hedge', 'If it pays', 'If it misses'], rows, 'Stress comparison')}
      <p class="hint">The portfolio includes the selected strategy. Existing hedges are held flat.
      All figures show changes in value, including modeled fees.</p>
      <footer><div class="{'warning' if why else 'approval'}">{approval}</div>
      <a href="{back}">← Back without booking</a></footer>
    </section>''', back)
