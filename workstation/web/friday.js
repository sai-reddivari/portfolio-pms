// A frozen-position sensitivity is independent of execution and stop history.
function fridayComparison(stock, limits) {
  return [0, 1, 2].map(n => {
    const exposure = stock - 30000 * n,
      rally = exposure * .05,
      down = -rally,
      headroom = 10000 - 4500 * n;
    const failed = [];
    if (down < -limits.loss) failed.push('Downside');
    if (rally < limits.gain) failed.push('Upside');
    if (headroom < limits.reserve) failed.push('Cash');
    return {
      n,
      exposure,
      rally,
      down,
      headroom,
      failed
    };
  });
}
if (typeof module !== 'undefined') module.exports = fridayComparison;

function fridayDesk(el) {
  const usd = v => v.toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 0
  });
  const limits = {
    loss: 3500,
    gain: 2500,
    reserve: 500
  };
  let order = PaperOMS.empty(),
    sold = false;

  function show() {
    const holdings = [
      ['AAPL · Apple', sold ? 50 : 200, 200],
      ['MSFT · Microsoft', 100, 400],
      ['JPM · JPMorgan Chase', 200, 200]
    ];
    const stock = holdings.reduce((sum, [, qty, px]) => sum + qty * px, 0);
    const basket = `<section class="panel"><div class="bar"><h2>US stocks · simulated account</h2>
      <strong>Stock account cash · ${usd(sold ? 30000 : 0)}</strong></div>
      <div class="scroll"><table><thead><tr><th>Holding</th><th>Shares</th><th>Price</th><th>Value</th></tr></thead>
      <tbody>${holdings.map(([name, qty, px], i) => `<tr class="${!i && sold ? 'focus' : ''}"><td>${name}</td>
      <td>${qty}</td><td>${usd(px)}</td><td>${usd(qty * px)}</td></tr>`).join('')}</tbody></table></div>
      <p class="meta">${sold ? 'Sold 150 Apple shares at $200. The $30,000 stays here and cannot cover futures losses.' :
      'For this example, all three stocks move with the index. The futures account holds a separate $10,000.'}</p></section>`;
    const n = -order.pos,
      open = PaperOMS.open(order);
    const choices = fridayComparison(stock, limits),
      match = choices.filter(x => !x.failed.length);
    const actual = choices[n],
      possible = choices[n + open];
    const action = (id, label) => '<button type="button" data-step="' + id + '">' + label + '</button>';
    const input = (k, label) => '<label>' + label + '<input type="number" min="0" max="100000" name="' + k +
      '" required value="' + limits[k] + '"></label>';
    const state = !order.qty ? 'Compare three possible holdings. Nothing has been ordered.' :
      !sold ? 'One short is confirmed. The second can still fill. What happens if you sell some stock?' :
      open ? (order.pending ? 'Cancellation requested. ' : 'The original sell order is still working. ') +
      'You hold one short now. The second could still fill. Wait for confirmation before resizing.' :
      'Order resolved. You are short ' + n + (n === 1 ? ' contract. ' : ' contracts. ') + (PaperOMS.gap(order) ?
        'Protective exits are confirmed for one. ' : '') +
      (actual.failed.length ? 'Review the limits above before making a new decision.' :
        'The current position meets the stated limits.');
    el.innerHTML = '<div class="hero"><div class="bar"><h2>Portfolio Hedge · Beta</h2>' + action('reset',
        'Reset example') + '</div>' +
      '<p>Scripted demo · Limit losses through Friday while keeping some upside. Does the hedge still fit after you sell stock?</p>' +
      '<div class="numbers"><span>Stocks<strong>' + usd(stock) + '</strong></span><span>Confirmed shorts<strong>' +
      n + '</strong></span><span>Working sells<strong>' + open +
      '</strong></span><span>Net index exposure<strong>' + usd(actual.exposure) + '</strong></span></div></div>' +
      basket +
      '<div class="panel"><h2>Investor limits through Friday</h2><p>Each short Micro E-mini S&amp;P 500 futures contract (MES) offsets $30,000 of stock exposure in this example.</p><form id="limitsForm">' + input('loss',
        'Maximum loss at −5%') + input('gain', 'Minimum gain at +5%') + input('reserve',
      'Minimum cash left at +5%') + '<button>Recheck limits</button></form>' +
      '<p><strong>Futures cushion</strong> is what’s left in the futures account after a loss and the amount you must keep on deposit. In a 5% rally, each short loses $1,500 and requires $3,000 on deposit. With two shorts, $10,000 falls to $1,000 available. A negative number means a shortfall.</p>' +
      '<div class="scroll"><table><thead><tr><th>MES short</th><th>Index exposure</th><th>Market −5%</th><th>Market +5%</th><th>Cash left at +5%</th><th>Missed limits</th></tr></thead><tbody>' +
      choices.map(x => '<tr class="' + (x.n === n ? 'focus' : '') + '"><td>' + x.n + (x.n === n ? ' · held' : '') +
        (open && x.n === possible.n ? ' · if filled' : '') + '</td><td>' + usd(x.exposure) + '</td><td>' + usd(x
          .down) + '</td><td>' + usd(x.rally) + '</td><td>' + usd(x.headroom) + '</td><td class="' + (x.failed
          .length ? 'bad' : 'ok') + '">' + (x.failed.join(', ') || 'Meets all') + '</td></tr>').join('') +
      '</tbody></table></div><p class="hint ' + (!match.length ? 'bad' : '') + '">' + (!match.length ?
        'No tested size meets all limits. Review the missed limits or consider another instrument. No order proposed.' :
        'Short contracts meeting all limits · ' + match.map(x => x.n).join(' or ') + '.' + (sold && n === 2 &&
          actual.rally < limits.gain ? ' With two, the gain falls ' + usd(limits.gain - actual.rally) +
          ' short of the goal.' : '')) + '</p></div>' +
      '<div class="panel"><h2>Run the order simulation</h2><p>' + state + '</p><div class="row">' +
      (!order.qty ? (choices[2].failed.length ? 'The two-contract exercise requires limits it can meet at entry.' :
          action('start', 'Sell two MES · fill one')) :
        !sold ? action('sell', 'Sell $30,000 of stock') :
        open ? (order.pending ? action('ack', 'Cancel confirmed') + action('late', 'Second fills before cancel') :
          action('cancel', 'Cancel remaining one')) :
        PaperOMS.gap(order) ? action('sync', 'Receive exit report') : action('reset', 'Try the other outcome')) +
      '</div><p class="meta">Practice only · Uses the browser MES simulator. No postings to the listed paper books.</p></div>' +
      '<p class="meta">The index stays at 6,000 through the sale. The 5% moves are hypothetical. This comparison excludes fees and exit orders. Deposit requirements are illustrative.</p>' +
      '<p class="meta"><strong>Planned research</strong> · Compare futures, options and event contracts against the same investor limits, then review actual results. This beta only compares sizes of one futures contract.</p>';
    el.querySelector('form').onsubmit = e => {
      e.preventDefault();
      e.stopPropagation();
      for (const [k, v] of new FormData(e.target)) limits[k] = Number(v);
      show();
    };
  }
  el.onclick = e => {
    const k = e.target.dataset.step;
    if (!k) return;
    if (k === 'reset') {
      order = PaperOMS.empty();
      sold = false;
      Object.assign(limits, {
        loss: 3500,
        gain: 2500,
        reserve: 500
      })
    } else if (k === 'start') order = PaperOMS.replay([{
      type: 'submit',
      qty: 2,
      side: -1,
      limit: 24000,
      stop: 8,
      target: 16
    }, {
      type: 'fill',
      qty: 1,
      ticks: 24000
    }]);
    else if (k === 'sell') sold = true;
    else order = PaperOMS.apply(order, {
      type: k,
      qty: 1,
      ticks: 24000
    });
    show();
  };
  show();
}
