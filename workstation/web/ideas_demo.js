// One scripted, browser-only example. Each mount has its own preview.
function ideasDemo(el) {
  const usd = n => n.toLocaleString('en-US', {
    style: 'currency', currency: 'USD', maximumFractionDigits: 0
  });
  const positions = [
    {symbol: 'XLK', name: 'Technology', qty: 240, price: 125},
    {symbol: 'GLD', name: 'Gold', qty: 20, price: 250},
    {symbol: 'VTI', name: 'Broad US stocks', qty: 150, price: 400}
  ];
  const cash = 5000;
  const [tech, gold] = positions;
  const value = p => p.qty * p.price;
  const total = (book, dollars) => book.reduce((sum, p) => sum + value(p), dollars);
  const nav = total(positions, cash);
  const weight = amount => (amount / nav * 100).toFixed(0) + '%';
  const target = nav / 10;
  const amount = target - value(gold);
  // These fixed marks allow both legs to trade in whole shares.
  const orders = [
    {asset: tech, change: -amount / tech.price},
    {asset: gold, change: amount / gold.price}
  ];
  const projected = positions.map(p => {
    const order = orders.find(o => o.asset === p);
    return {...p, qty: p.qty + (order ? order.change : 0)};
  });
  const cashAfter = orders.reduce((n, o) => n - o.change * o.asset.price, cash);
  const actions = ['Interpret idea', 'Confirm target', 'Approve simulated trades', 'Simulate fills'];
  let step = 0;

  function portfolio() {
    const compare = step >= 2;
    const heading = step === 4 ? 'After fills' : 'Proposed';
    const cell = p => `<td>${p.qty} shares · ${usd(value(p))} (${weight(value(p))})</td>`;
    return `<section class="panel">
      <div class="bar"><h2>Synthetic portfolio</h2><span class="meta">Fixed example prices · USD</span></div>
      <div class="scroll"><table class="wide">
        <thead><tr><th>Holding</th><th>Price</th><th>${compare ? 'Before' : 'Current'}</th>${compare ? `<th>${heading}</th>` : ''}</tr></thead>
        <tbody>${positions.map((p, i) => `<tr class="${compare && p.qty !== projected[i].qty ? 'focus' : ''}">
          <td><strong>${p.symbol}</strong> · ${p.name}</td><td>${usd(p.price)}</td>
          ${cell(p)}${compare ? cell(projected[i]) : ''}</tr>`).join('')}
          <tr><td>Cash</td><td>—</td><td>${usd(cash)} (${weight(cash)})</td>${compare ? `<td>${usd(cashAfter)} (${weight(cashAfter)})</td>` : ''}</tr>
          <tr><th>Total</th><td></td><th>${usd(nav)}</th>${compare ? `<th>${usd(total(projected, cashAfter))}</th>` : ''}</tr>
        </tbody>
      </table></div>
    </section>`;
  }

  function research() {
    // Only the two dedicated sleeves move in this illustrative stress test.
    const shock = book => (8 * value(book[1]) - 4 * value(book[0])) / 100;
    const before = shock(positions), after = shock(projected);
    return `<div class="panel">
      <h3>What changes if prices move?</h3>
      <div class="scroll"><table class="wide">
        <thead><tr><th>Example move</th><th>Before</th><th>${step === 4 ? 'After fills' : 'Proposed'}</th></tr></thead>
        <tbody><tr><td>GLD +8% · XLK −4%</td><td>${usd(before)}</td><td>${usd(after)}</td></tr>
        <tr><td>GLD −8% · XLK +4%</td><td>${usd(-before)}</td><td>${usd(-after)}</td></tr></tbody>
      </table></div>
      <div class="meta">The shift cuts the first loss by ${usd(after - before)} and gives up the same gain in reverse. Hypothetical portfolio changes with VTI and cash held flat.</div>
    </div>`;
  }

  function review() {
    const filled = step === 4;
    const trades = orders.map(({asset, change}) => {
      const side = change < 0 ? (filled ? 'Sold' : 'Sell') : (filled ? 'Bought' : 'Buy');
      return `<p><strong>${side} ${Math.abs(change)} ${asset.symbol}</strong> × ${usd(asset.price)} = ${usd(Math.abs(change) * asset.price)}</p>`;
    }).join('');
    const heading = filled ? 'Two simulated fills' : step === 3 ? 'Approved · awaiting simulation' : 'Proposed trades';
    return `<div class="grid2">
      <div class="panel">
        <h3>${heading}</h3>
        <div class="meta">Gold target ${usd(target)} less ${usd(value(gold))} held = ${usd(amount)} to buy.</div>
        ${trades}
        <div class="meta">Sell first, then buy with the proceeds. Full fills at the prices shown, with no fees or slippage.</div>
      </div>
      ${research()}
    </div>`;
  }

  function show() {
    const labels = ['Your idea', 'AI interpretation · simulated', 'Research and sizing', 'Approval recorded', 'Preview complete'];
    const summaries = [
      'Start with this scripted idea. Review the interpretation before seeing trades.',
      `Raise the gold holding from ${weight(value(gold))} to 10% (${usd(target)}). Trim the technology fund from ${weight(value(tech))} to ${weight(value(projected[0]))}. Keep broad US stocks and ${usd(cash)} cash unchanged.`,
      'Target confirmed. Check the two trades and the risk trade-off before approving the simulation.',
      'You approved both trades for this preview. Neither has filled yet.',
      `Gold rose from ${weight(value(gold))} to ${weight(value(projected[1]))}. Technology fell from ${weight(value(tech))} to ${weight(value(projected[0]))}. Cash is still ${usd(cashAfter)}.`
    ];
    el.innerHTML = `<div class="hero">
      <div class="bar"><strong>Ideas · Beta</strong><span>Scripted demo · Isolated preview</span></div>
      <p>“Bring gold up to a tenth of my portfolio. Fund it from my tech fund and leave cash alone.”</p>
    </div>
    <section class="panel">
      <div class="eyebrow">Step ${step + 1} of 5</div>
      <h2 tabindex="-1" data-idea-heading>${labels[step]}</h2>
      <p class="${step === 4 ? 'hint' : ''}">${summaries[step]}</p>
      ${step >= 2 ? review() : ''}
      <div class="row" style="margin-top:1rem">
        ${step < 4 ? `<button type="button" data-idea-next>${actions[step]}</button>` : ''}
        ${step ? '<button type="button" class="quiet" data-idea-reset>Reset example</button>' : ''}
        <span class="meta">No live AI, market data or orders. Your books stay untouched.</span>
      </div>
    </section>
    ${portfolio()}
    <section class="panel"><h2>Decision record</h2>
    <p class="meta"><strong>Origin</strong> You (scripted) · <strong>Research</strong> ${step >= 2 ? 'Scripted AI example · calculated from holdings' : 'Pending confirmation'} ·
      <strong>Approval</strong> ${step >= 3 ? 'You (simulation)' : 'Pending'} ·
      <strong>Mandate</strong> Diversified growth · long-only funds · <strong>Target</strong> ${step >= 2 ? '10% gold from XLK, preserve cash and VTI' : 'Unconfirmed'} ·
      <strong>Execution</strong> ${step === 4 ? 'Local simulator at fixed prices' : 'No fills'}</p>
    <p class="meta">The investor proposed this change. A delegated portfolio manager would appear as the originator of its own proposals.</p></section>`;

    const current = step;
    function move(to) {
      if (current !== step) return;
      step = to;
      show();
      el.querySelector('[data-idea-heading]').focus();
    }
    if (step < 4) el.querySelector('[data-idea-next]').onclick = () => move(current + 1);
    if (step) el.querySelector('[data-idea-reset]').onclick = () => move(0);
  }
  show();
}

if (typeof module !== 'undefined') module.exports = ideasDemo;
