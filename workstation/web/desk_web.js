(() => {
  'use strict';
  const $ = id => document.getElementById(id),
    esc = v => String(v ?? '').replace(/[&<>"']/g, k => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;'
    } [k]));
  const money = x => x == null ? 'Unavailable' : Number(x).toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD'
  });
  const px = x => x == null ? '—' : Number(x).toLocaleString('en-US', {
    maximumFractionDigits: 6,
    minimumFractionDigits: 2
  });
  const panel = (h, b, cls = '') => '<div class="panel ' + cls + '"><h2>' + h + '</h2>' + b + '</div>';
  const table = (heads, data) => data.length ? '<div class="scroll"><table><thead><tr>' + heads.map(h => '<th>' +
    h + '</th>').join('') + '</tr></thead><tbody>' + data.map(row => '<tr>' + row.map(c => '<td>' + c +
    '</td>').join('') + '</tr>').join('') + '</tbody></table></div>' : '<p class="meta">No activity yet.</p>';
  const btn = (text, action, quiet = false) => '<button type="button" class="' + (quiet ? 'quiet' : '') +
    '" data-do="' + esc(action) + '">' + esc(text) + '</button>';
  const opt = (val, name, chosen) => '<option value="' + esc(val) + '" ' + (String(val) === String(chosen) ?
    'selected' : '') + '>' + esc(name) + '</option>';
  const numbers = items => '<div class="numbers">' + items.map(([h, n]) => '<span>' + h + '<strong>' + n +
    '</strong></span>').join('') + '</div>';
  const field = (name, cap, value = '', type = 'text', extra = '') => '<label>' + cap + '<input name="' + name +
    '" type="' + type + '" value="' + esc(value) + '" ' + extra + ' required></label>';
  const select = (name, cap, list) => '<label>' + cap + '<select name="' + name + '" required>' + list +
    '</select></label>';
  const meta = s => '<p class="meta">' + s + '</p>';
  const tabs = {
    funds: 'Portfolios',
    new: 'Create portfolio',
    orders: 'Orders',
    positions: 'Positions',
    trades: 'Trades & fills',
    cash: 'Cash',
    ideas: 'Ideas · Beta',
    friday: 'Portfolio Hedge · Beta'
  };
  const requestKeys = new Map();
  let data, tab = Object.hasOwn(tabs, location.hash.slice(1)) ? location.hash.slice(1) : 'funds',
    pid = Number(new URLSearchParams(location.search).get('portfolio')) || 0,
    day, dates, selected = 0,
    symbol = 'AAPL',
    busy = false,
    trace = 0;
  const routes = () => data.routes.filter(r => !pid || pid === r.portfolio_id);
  const route = id => data.routes.find(r => r.id === Number(id));
  const path = id => {
    const r = route(id);
    return [r.portfolio, r.account, r.strategy, r.sub_strategy].join(' / ')
  };
  const accounts = () => data.cash.balances.filter(r => !pid || r.portfolio_id === pid);
  const positions = () => data.positions.filter(p => !pid || route(p.destination).portfolio_id === pid);
  const nav = () => positions().some(p => p.held && p.value == null) ? null : accounts().reduce((s, r) => s +
    Number(r.closing), 0) + positions().reduce((s, p) => s + Number(p.value), 0);
  const options = (chosen = selected) => data.routes.map(r => opt(r.id, path(r.id), chosen)).join('');
  const dateOptions = d => dates.map(s => opt(s, s, d)).join('');
  const price = (sym, d) => data.prices.find(p => p.symbol === sym && p.session === d)?.mark;

  function message(s = '', error = false) {
    $('msg').textContent = s;
    $('msg').className = error ? 'err' : ''
  }
  window.addEventListener('hashchange', () => {
    if (data && Object.hasOwn(tabs, location.hash.slice(1))) go(location.hash.slice(1))
  });

  function go(next) {
    tab = next;
    message();
    render();
    window.scrollTo(0, 0)
  }
  async function refresh() {
    const r = await fetch('/desk.json', {
      cache: 'no-store'
    });
    data = await r.json();
    if (!r.ok) throw Error(data.error);
    dates = [...new Set(data.prices.map(p => p.session))];
    day = day || dates.at(-1);
    if (!data.funds.some(f => f.portfolio_id === pid)) pid = data.funds.at(-1)?.portfolio_id || 0;
    if (pid && !routes().some(r => r.id === selected)) selected = routes()[0].id;
    render();
  }
  async function post(b, next, msg) {
    if (busy) return;
    busy = true;
    try {
      const signature = JSON.stringify(b);
      if (!requestKeys.has(signature)) requestKeys.set(signature, crypto.randomUUID());
      const r = await fetch('/desk.json', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Desk': deskKey
        },
        body: JSON.stringify({
          ...b,
          request_id: requestKeys.get(signature)
        })
      });
      const v = await r.json();
      if (!r.ok) throw Error(v.error);
      if (v.portfolio) pid = v.portfolio;
      if (v.destination) selected = v.destination;
      if (v.order) trace = v.order;
      if (b.day) day = b.day;
      if (b.symbol) symbol = b.symbol;
      tab = next;
      await refresh();
      requestKeys.delete(signature);
      message(msg);
      window.scrollTo(0, 0);
    } catch (e) {
      message(e.message || 'Check ledger before retrying.', true);
      $('msg').scrollIntoView()
    } finally {
      busy = false
    }
  }

  function create() {
    return panel('Start a paper portfolio', '<form id="create">' + select('mode', 'Starting point', ['Blank',
          'Multi-Strategy', 'SAIX', 'CSV'
        ].map((x, i) => opt(x, ['Blank · cash only', 'Replicate model · Multi-Strategy',
          'Track benchmark · SAIX', 'Import trades · CSV'
        ][i])).join('')) +
        field('name', 'Portfolio name', '', 'text', 'maxlength="70"') + field('account', 'Account', 'B') + field(
          'cash', 'Initial USD', 500000, 'number', 'min=".01" step=".01"') + select('day', 'Portfolio start date',
          dateOptions(day)) +
        select('mandate', 'Mandate (optional)', Object.entries(data.mandates).map(([key,[label]]) => opt(key, label)).join('')) +
        '<div class="wide meta" id="policy"></div><div id="modeHelp" class="hint wide"></div>' +
        '<div id="csvFields" class="wide" hidden><input type="file" id="csvFile" accept=".csv,text/csv"><textarea name="csv" aria-label="CSV trades">external_id,trade_date,sleeve,symbol,quantity\ntrade-1,2026-12-15,Core,MSFT,5</textarea></div>' +
        '<button>Create portfolio</button></form>');
  }

  function changeMode() {
    const f = $('create').elements;
    const mode = f.mode.value;
    $('csvFields').hidden = mode !== 'CSV';
    f.day.disabled = f.day.parentElement.hidden = mode === 'CSV';
    $('policy').textContent = data.mandates[f.mandate.value][1].replace(/\.$/, '') +
      ' · For reference only. Choosing a mandate does not generate ideas, place trades or enforce limits.';
    const date = f.day.value;
    const prices = ' Purchases use whole shares at the saved closing prices on ' + date +
      '. Any unspent money stays in cash. Positions are valued through ' + dates.at(-1) + '.';
    $('modeHelp').textContent = {
      Blank: 'Cash is available from ' + date + '. This is the first day you can trade. You start with no holdings.',
      CSV: 'The first trade sets the start date. Each row uses its trade date and saved closing price. Enter signed whole shares and unique external IDs. One invalid row stops the import.',
      SAIX: 'Buy the ten SAIX stocks at their index weights once, without automatic rebalancing.' + prices,
      'Multi-Strategy': 'Copy the relative weights of the model’s listed holdings by sleeve. Excludes cash and derivatives.' + prices
    }[mode];
  }

  function funds() {
    if (!pid)
    return '<div class="hero"><h2>From order to position</h2><p>Create a portfolio, submit a paper order and see each confirmed fill change the shares you hold. Follow the trade back to the order that created it.</p>' +
      btn('Create portfolio', 'new') + '</div>';
    const f = data.funds.find(x => x.portfolio_id === pid);
    const notes = data.ideas.filter(i => route(i.destination)?.portfolio_id === pid);
    return '<div class="hero"><h2>' + esc(f.name) + '</h2><p>' + esc(f.mandate) + '</p>' + numbers([
        ['Portfolio value', money(nav())],
        ['Trade-date cash', money(accounts().reduce((s, c) => s + Number(c.closing), 0))],
        ['Source', esc(f.origin === 'AAPL exercise' ? 'Paper trades' : f.origin)],
        ['Valuation', dates.at(-1)]
      ]) + btn('Enter order', 'orders') + ' ' + btn('Review positions', 'positions') + '</div>' +
      (notes.length ? '<details class="panel"><summary>Saved ideas · read only (' + notes.length + ')</summary>' +
        notes.map(i => '<p><strong>Idea ' + i.id + '</strong> · ' + esc(i.thesis) + '</p>' +
          meta(esc(i.objective) + (i.target_pct ? ' · ' + esc(i.target_pct) + '%' : ''))).join('') + '</details>' : '') +
      panel('Allocation destinations', table(['Account', 'Sleeve', 'Sub-sleeve', 'Destination'], routes().map(
          r => [esc(r.account), esc(r.strategy), esc(r.sub_strategy), 'D' + r.id])) +
        '<details><summary>Add an account or sleeve</summary><form id="destination">' + field('account',
          'Account', routes()[0].account) + field('strategy', 'Sleeve', 'Core') + field('sub', 'Sub-sleeve',
          'Main') + field('cash', 'New account USD', 100000, 'number', 'min=".01" step=".01"') +
        '<button>Add destination</button></form>' + meta(
          'A new account receives the specified cash. Existing accounts share their current balance across sleeves.'
          ) + '</details>') +
      panel('Cash by account', table(['Account', 'Trade-date USD'], accounts().map(c => [esc(c.account), money(c
        .closing)])));
  }

  function leg(extra = false) {
    return '<div class="leg">' + select('destination', 'Portfolio / Account / Sleeve / Sub-sleeve', options()) +
      field('shares', 'Shares', extra ? 1 : 100, 'number', 'min="1" max="1000000"') + (extra ? btn('Remove',
        'remove', true) : '') + '</div>'
  }

  function orders() {
    const all = data.tickets.filter(t => t.legs.some(l => route(l.destination).portfolio_id === pid));
    const live = all.filter(t => t.leaves);
    const syms = data.prices.filter(p => p.session === day).map(p => opt(p.symbol, p.symbol, symbol)).join('');
    return panel('Enter a paper order', '<form id="submit">' + select('symbol', 'Ticker', syms) + select('side',
          'Side', opt('BUY', 'Buy') + opt('SELL', 'Sell')) + field('price', 'Limit USD', price(symbol, day),
          'number', 'min=".000001" step=".000001"') + select('day', 'Order date', dateOptions(day)) +
        '<p class="wide meta" id="quote"></p><div class="wide" id="legs">' + leg() + '</div>' + btn(
          'Add allocation', 'add', true) +
        '<button>Submit paper order</button></form>' +
        meta(
          'Long inventory only. The order quantity is the sum of its allocations. Partial fills follow the largest proportional shortfall, with ties by destination ID. Orders remain working across sessions until filled or canceled.'
          )) +
      (live.length ? live.map(t => {
        const pending = t.status === 'Cancel pending';
        return panel('O' + t.id + ' · ' + (t.side > 0 ? 'Buy ' : 'Sell ') + esc(t.symbol) + ' · ' + t.status,
          numbers([
            ['Filled', t.filled],
            ['Still working', t.leaves],
            ['Order limit', '$' + px(t.limit_px)]
          ]) +
          table(['Destination', 'Ordered', 'Filled', 'Leaves'], t.legs.map(l => [esc(path(l.destination)),
            l.shares, l.filled, l.leaves
          ])) +
          (pending ?
            '<p class="hint">The cancel request is pending. A fill can still change your position.</p>' :
            '') +
          '<form class="fill" data-order="' + t.id + '">' + field('shares', 'Fill quantity', Math.min(1000000, t.leaves), 'number', 'min="1" max="' + Math.min(1000000, t.leaves) + '"') +
          field('price', 'Fill price', t.limit_px, 'number', 'min=".000001" step=".000001"') + select(
            'day', 'Fill date', dateOptions(data.events.filter(e => e.ticket === t.id).at(-1)?.session || t
              .session)) +
          '<button>' + (pending ? 'Fill before cancel' : 'Book simulated fill') + '</button>' + btn(
            pending ? 'Confirm cancellation' : 'Request cancel', pending ? 'ack' : 'cancel', true) +
          '</form>' +
          btn('Trace order', 'trace:' + t.id, true), 'soft')
      }).join('') : panel('Working orders', meta('No open orders. Submit a ticket above to simulate a fill.'))) +
      panel('Order history', table(['Order', 'Date', 'Ticker', 'Side', 'Filled', 'Leaves', 'Status'], all.map(
        t => [btn('O' + t.id, 'trace:' + t.id, true), t.session, esc(t.symbol), t.side > 0 ? 'Buy' : 'Sell',
          t.filled, t.leaves, t.status
        ])));
  }

  function positionPage() {
    return panel('Positions at ' + dates.at(-1), meta(
          'Held shares come only from confirmed fills. Working shares include pending cancels. The projection assumes every open order fills.'
          ) +
        table(['Holding', 'Allocation', 'Held', 'Working ±', 'If filled', 'Avg. cost', 'Basis', 'Mark', 'Value',
          'Unrealized', 'Realized'
        ], positions().map(p => [esc(p.symbol), esc(path(p.destination)), p.held, p.working, p.projected, p
          .held ? px(p.basis / p.held) : '—', money(p.basis), px(p.mark), money(p.value), money(p
          .unrealized), money(p.realized)
        ]))) +
      panel('Open lots', table(['Holding', 'Allocation', 'Trade', 'Shares left', 'Remaining cost'], positions()
        .flatMap(p => p.lots.map(l => [esc(p.symbol), esc(path(p.destination)), btn('T' + l.trade, 'trade:' + l
          .trade, true), l.qty, money(l.basis)]))) + meta(
        'Each buy trade creates a lot. Sales use the oldest lot first. AAPL uses synthetic marks.'));
  }

  function tradePage() {
    const relevant = t => route(t.destination).portfolio_id === pid;
    const tx = data.trades.filter(t => trace ? t.order_id === trace : relevant(t)).reverse();
    const ids = new Set(tx.map(t => t.trade_id));
    return (trace ? panel('Order O' + trace + ' · all allocations', btn('Show portfolio trades', 'all', true) +
        table(['Event', 'Session', 'Message', 'Quantity', 'Price'], data.events.filter(e => e.ticket === trace)
          .map(e => ['E' + e.id, e.session, ({
            fill: 'Fill',
            ack: 'Cancel confirmed',
            cancel: 'Cancel requested'
          })[e.kind], e.qty ?? '—', px(e.px)]))) : '') +
      panel('Trades', meta(
          'One trade per order, destination and business day. Select an order to see its full allocation and execution history.'
          ) +
        table(['Trade', 'Order', 'Date', 'Ticker', 'Destination', 'Signed qty', 'Avg. fill', 'Fills', 'Origin'],
          tx.map(t => ['T' + t.trade_id, btn('O' + t.order_id, 'trace:' + t.order_id, true), t.session, esc(t
            .symbol), esc(path(t.destination)), t.qty, px(t.average), t.fills, esc(t.source) + (t.idea_id ?
            ' · Idea ' + t.idea_id : '')]))) +
      panel('Allocated fills', table(['Fill', 'Trade', 'Booking', 'Ticker', 'Quantity', 'Price', 'Cash USD'],
        data.executions.filter(f => ids.has(f.trade_id)).map(f => ['E' + f.execution, 'T' + f.trade_id, 'B' + f
          .booking_id, esc(f.symbol), f.signed_quantity, px(f.price), money(f.principal)
        ])));
  }

  function cashPage() {
    const ids = new Set(accounts().map(r => r.account_id));
    return panel('Cash ledger', meta(
        'Trade-date USD. Funding and every allocated fill share the PMS cash ledger.') +
      table(['Date', 'Account', 'Booking', 'Source ID', 'Entry', 'Movement', 'Balance'], data.cash.activity
        .filter(r => ids.has(r.account_id) && Number(r.amount)).map(r => [r.date, esc(accounts().find(a => a
          .account_id === r.account_id).account), 'B' + r.booking_id, esc(r.external_id), r.kind, money(r
          .amount), money(r.balance)])));
  }

  function quote() {
    const f = $('submit');
    if (!f) return;
    const sym = f.elements.symbol.value,
      d = f.elements.day.value,
      p = price(sym, d);
    $('quote').textContent = (sym === 'AAPL' ? 'Synthetic price' : 'FMP closing mark') + ' · ' + d +
      ' · ' + money(p) + ' · Zero fees';
  }

  function render() {
    const url = new URL(location.href);
    if (pid && !['new', 'ideas', 'friday'].includes(tab)) url.searchParams.set('portfolio', pid);
    else url.searchParams.delete('portfolio');
    url.hash = tab;
    history.replaceState(null, '', url);
    $('tabs').innerHTML = Object.entries(tabs).map(([k, v]) => '<button data-do="' + k + '" ' + (tab === k ?
      'aria-current="page"' : '') + '>' + v + '</button>').join('');
    const scoped = !['new', 'friday', 'ideas'].includes(tab);
    const bar = pid && scoped ? '<div class="bar">' + select('fund', 'Paper portfolio', data.funds.map(f => opt(f
        .portfolio_id, f.name, pid)).join('')) + meta('Dated price replay · ' + dates[0] + ' to ' + dates.at(-
      1)) + '</div>' : '';
    const draw = {
      funds,
      new: create,
      orders,
      positions: positionPage,
      trades: tradePage,
      cash: cashPage,
      ideas: () => '<div id="ideaDemo"></div>',
      friday: () => '<div id="friday"></div>'
    };
    $('workspace').innerHTML = bar + (!pid && scoped ? funds() : draw[tab]());
    $('reload').hidden = ['friday','ideas'].includes(tab);
    if (tab === 'ideas') ideasDemo($('ideaDemo'));
    if (tab === 'new') changeMode();
    if (tab === 'friday') fridayDesk($('friday'));
    quote();
  }
  $('reload').onclick = () => refresh().catch(e => message(e.message, true));
  document.addEventListener('change', async e => {
    const a = e.target;
    if (a.name === 'fund') {
      pid = +a.value;
      selected = routes()[0].id;
      trace = 0;
      render()
    }
    if (a.closest('#create') && ['mode', 'mandate', 'day'].includes(a.name)) changeMode();
    if (a.id === 'csvFile' && a.files[0]) $('create').elements.csv.value = await a.files[0].text();
    if (a.closest('#submit') && ['symbol', 'day'].includes(a.name)) {
      const f = $('submit');
      f.elements.price.value = price(f.elements.symbol.value, f.elements.day.value) || '';
      quote()
    }
    if (a.name === 'destination' && a.closest('#submit')) quote();
  });
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-do]');
    if (!b || busy) return;
    const [action, v] = b.dataset.do.split(':');
    if (Object.hasOwn(tabs, action)) {
      trace = 0;
      go(action)
    } else if (action === 'add') {
      $('legs').insertAdjacentHTML('beforeend', leg(true));
      quote()
    } else if (action === 'remove') {
      b.closest('.leg').remove();
      quote()
    } else if (action === 'trace' || action === 'trade' || action === 'all') {
      trace = action === 'all' ? 0 : action === 'trace' ? +v : data.trades.find(t => t.trade_id === +v)
        .order_id;
      go('trades')
    } else if (action === 'ack' || action === 'cancel') {
      const f = b.closest('form');
      post({
          action,
          order: +f.dataset.order,
          day: f.elements.day.value
        }, 'orders', action === 'ack' ? 'Cancellation confirmed. Only filled shares remain.' :
        'Cancel requested. The balance is still working.')
    }
  });
  document.addEventListener('submit', e => {
    const f = e.target;
    e.preventDefault();
    const b = Object.fromEntries(new FormData(f));
    b.action = f.id || 'fill';
    if (f.id === 'create') {
      if (b.mode !== 'CSV') delete b.csv;
      post(b, 'funds', 'Portfolio created.')
    }
    if (f.id === 'destination') post({
      ...b,
      portfolio: pid
    }, 'funds', 'Destination saved.');
    if (f.id === 'submit') {
      b.allocations = [...f.querySelectorAll('.leg')].map(l => ({
        destination: l.querySelector('[name=destination]').value,
        shares: l.querySelector('[name=shares]').value
      }));
      delete b.destination;
      delete b.shares;
      post(b, 'orders', 'Order accepted. Positions change on fills only.');
    }
    if (f.classList.contains('fill')) post({
      ...b,
      order: +f.dataset.order
    }, 'orders', 'Fill booked. Review Positions, Trades & fills or Cash.');
  });
  refresh().catch(e => message(e.message, true));
})();
