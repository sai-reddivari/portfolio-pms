// Local-only scripted research. Gold retains the existing allocations and ticket logic.
function ideasDemo(el) {
  const cases = {gold: 'Reallocate to gold', volatility: 'Trade volatility', inflation: 'Hedge inflation'};
  const url = typeof location === 'undefined' ? null : new URL(location.href);
  const requested = url?.searchParams.get('idea');
  let key = Object.hasOwn(cases, requested) ? requested : 'gold';
  function mount() {
    if (!el.querySelectorAll) return goldPreview(el);
    el.innerHTML = `<div class="idea-picker row" role="group" aria-label="Choose a scripted investment idea">
      <strong>Text to Trade · Beta</strong>
      ${Object.entries(cases).map(([id, name])=>`<button type="button" class="quiet" data-case="${id}" aria-pressed="${key===id}">${name}</button>`).join('')}
      </div><div class="idea-body"></div>`;
    for (const button of el.querySelectorAll('[data-case]')) button.onclick = () => {
      if (key === button.dataset.case) return;
      key = button.dataset.case;
      url.searchParams.set('idea', key);
      if (url.protocol !== 'file:') history.replaceState(null, '', url);
      mount();
      el.querySelector('[aria-pressed="true"]').focus();
    };
    const body = el.querySelector('.idea-body');
    if (key === 'gold') goldPreview(body);
    else derivativesPreview(body, key);
  }
  mount();
}

function goldPreview(el) {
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
      'Move $5,000 from technology to gold in this $100,000 portfolio. Compare the potential loss avoided with the upside you could give up.',
      `Raise the gold holding from ${weight(value(gold))} to 10% (${usd(target)}). Trim the technology fund from ${weight(value(tech))} to ${weight(value(projected[0]))}. Keep broad US stocks and ${usd(cash)} cash unchanged.`,
      'Target confirmed. Check the two trades and the risk trade-off before approving the simulation.',
      'You approved both trades for this preview. Neither has filled yet.',
      `Gold rose from ${weight(value(gold))} to ${weight(value(projected[1]))}. Technology fell from ${weight(value(tech))} to ${weight(value(projected[0]))}. Cash is still ${usd(cashAfter)}.`
    ];
    el.innerHTML = `<div class="hero">
      <div class="bar"><strong>Double the gold allocation without touching cash</strong><span>Scripted demo · No live AI</span></div>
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


// Scenarios use separate terminal prices and volatility fixings. No forecast is implied.
function ideaCases(kind) {
  if (kind === 'volatility') {
    const inputs = [
      ['Steady rise',110,0,15,'The market rose 10% in small steps. A large final move rewarded the options even though day-to-day volatility was low.'],
      ['Sharp drop',90,2,32,'The contract pair earned as much on a 10% fall as on a 10% rise. The high volatility fixing also triggered the event payout.'],
      ['Swings, then flat',100,2,19,'Every daily swing counted for the variance swap. Both options expired worthless when the index came back to 100.'],
      ['Quiet month',100,0,14,'The index stayed at 100. With no move to pay for the options, you lost the full $500 premium.']
    ];
    const scenarios = inputs.map(([label,end,wiggle,vix,note])=>{
      // Alternate daily log returns around the trend to keep the endpoint exact.
      const drift = Math.log(end/100)/20;
      const returns = Array.from({length:20},(_,i)=>drift + (i%2 ? -1:1)*wiggle/100);
      const variance = 252/20 * returns.reduce((s,r)=>s+(100*r)**2,0);
      let mark = 100;
      const path = [mark,...returns.map(r=>mark*=Math.exp(r))];
      return {label, note, path, values:[0,100*Math.abs(end-100)-500,100*(vix-18),1000*Number(vix>25)-200,Math.round(variance-400)],
        caption:`Index 100 → ${end} · Realized volatility ${Math.sqrt(variance).toFixed(1)}% annualized · VIX settlement ${vix}`};
    });
    return {
      title:'A volatile month can still cost you the entire option premium',
      quote:'I expect a big move over the next month. I have no idea which way.',
      context:'$10,000 in cash · No open positions · 20 trading days',
      intro:'Explore two meanings of a big move. The index could finish far from its starting point, or swing wildly along the way and finish flat. Different trades reward each view.',
      goal:'Assume you mean a large move by expiration in either direction. Confirm a $500 loss limit and a 20-day horizon for this example. If you meant daily swings, compare the variance swap below before approving.',
      plan:'A long straddle pairs a call and a put at the same strike price. It breaks even at 95 or 105 at expiry. Try “Swings, then flat” to see why the path matters.',
      ticket:'One call and one put · 100 strike · Same expiry',
      legs:['1 index call at $2.50 × 100 = $250','1 index put at $2.50 × 100 = $250'],
      settlement:'$9,500 cash plus the two options at $500 entry cost. The largest possible loss on the pair is $500.',
      methods:['Keep cash','Long straddle','Mini VIX future','VIX event · example','Variance swap · reference'],
      notes:[
        'The cash account earns no interest here.',
        'A call pays above 100 and a put below 100. At expiry each point away from 100 pays $100. Subtract $500. Time decay can erode both options before expiry.',
        'Buy one Mini VIX future at 18. Each point of change to its settlement value is worth $100. This reflects expected volatility at settlement. Margin calls can precede expiry.',
        'A hypothetical 1,000 YES contracts cost 20¢ each. They pay $1 each only if the VIX settlement exceeds 25. No listing is assumed.',
        'An institutional comparison only. Each point of annualized realized variance above or below 400 earns or loses $1. Every daily return counts. This swap is unavailable in the simulator.'
      ],
      assumption:'The synthetic index stands in for the S&P 500. Each 20-day path uses constant daily log returns with alternating ±2 percentage points in the sharp drop and round trip. Annualized variance equals 252 times the average squared daily log return in percent. VIX settlement is a separate assumption. The VIX measures expected volatility over the next 30 days using S&P 500 option prices. All examples share a hypothetical end date.',
      links:[['Options Industry Council · Long straddle','https://www.optionseducation.org/strategies/all-strategies/long-straddle'],['Cboe · VIX settlement','https://www.cboe.com/en/tradable-products/vix/vix-futures/'],['Cboe · Mini VIX multiplier','https://cdn.cboe.com/resources/regulation/rule_book/cfe-rule-book.pdf#page=265'],['Cboe · Variance','https://www.cboe.com/insights/posts/making-sense-of-variance-futures-a-quick-guide-for-traders']],
      scenarios, selected:1, start:2, mandate:'Limited premium · $500 maximum loss', target:'Absolute move above 5% by expiry'
    };
  }
  const inputs = [
    ['Hot CPI, stocks fall',0.5,-5,-5,'The event pays $2,000. After the $400 premium it offsets $1,600 of the $4,000 stock loss.'],
    ['Other selloff',0.2,-5,-5,'Same stock loss, different cause. Inflation misses the threshold and the premium adds $400 to your loss. The put still pays.'],
    ['Hot CPI, stocks rise',0.5,5,5,'The event pays even as stocks rally. The short future gives up half of the gain.'],
    ['Fund lags index',0.3,-3,-1,'At exactly 0.3% the event expires worthless. The future offsets only the smaller index move.']
  ];
  return {
    title:'An inflation contract can pay even when stocks rise',
    quote:'Keep my technology holdings. I want protection if the next inflation report comes in hot.',
    context:'400 shares of a technology fund at $200 · $80,000 invested · $10,000 cash',
    intro:'Test a $400 inflation hedge against a put and a short index future. The event contract pays on the inflation reading. Stocks can still fall when inflation is low.',
    goal:'Use the next reported monthly change in the US Consumer Price Index (CPI). Assume “hot” means strictly above 0.3%. Keep every share and spend at most $400 on the event.',
    plan:'Buy a fixed payout tied to CPI. Compare the same 5% stock loss under two different inflation reports. The loss can grow if the contract misses.',
    ticket:'CPI above 0.3% · Hypothetical monthly contract',
    legs:['2,000 YES at $0.20 = $400'],
    settlement:'$9,600 cash plus 2,000 YES contracts at $400 entry cost. You still own all 400 shares. The hedge can lose $400 in addition to any stock loss.',
    methods:['Hold fund','Short index future','Protective puts','CPI event · example'],
    notes:[
      '400 shares at $200. Each 1% move changes portfolio value by $800.',
      'Sell one Micro E-mini Nasdaq-100 future at 20,000. At $2 per point, it offsets $40,000 of matching exposure. A rally creates losses and can trigger margin calls.',
      'Buy four $196 puts at $2 per share, covering 400 shares. These pay below $196 at expiration and cost $800, exceeding the $400 budget.',
      'A hypothetical YES contract pays $1 if the first seasonally adjusted monthly CPI-U reading exceeds 0.3%. The $400 budget buys 2,000 at 20¢ each. No listing is assumed.'
    ],
    assumption:'For comparison the fund, puts and index future are valued at a common expiration after the release. The index and the fund can move differently. The event uses the first published figure, ignoring later revisions.',
    links:[['CME · Index contract specifications','https://www.cmegroup.com/markets/equities/nasdaq/micro-e-mini-nasdaq-100/specs']],
    scenarios:inputs.map(([label,cpi,fund,index,note])=>{
      const base=800*fund;
      const move=n=> (n>0?'+':'')+n+'%';
      return {label,note,caption:`Monthly CPI +${cpi}% · Fund ${move(fund)} · Index ${move(index)}`,
        values:[base,base-400*index,base+400*Math.max(0,196-(200+2*fund))-800,base+2000*Number(cpi>0.3)-400]};
    }),selected:3,start:0,mandate:'Retain shares · $400 premium cap',target:'Offset $1,600 if monthly CPI exceeds 0.3%'
  };
}

function derivativesPreview(el, key) {
  const demo=ideaCases(key), vol=key==='volatility';
  const dollars=n=>(n<0?'−':n>0?'+':'')+'$'+Math.abs(n).toLocaleString('en-US');
  let step=0, index=demo.start;
  const labels=['Your idea','Confirm the economic goal','Compare the alternatives','Approval recorded','Simulated purchase complete'];
  const actions=['Interpret idea','Confirm target','Approve simulated trades','Simulate fills'];
  const descriptions=[demo.intro,demo.goal,demo.plan,'You approved this scripted order. The simulator has received no fills yet.',demo.settlement];

  function results() {
    const s=demo.scenarios[index], max=Math.max(1,...s.values.map(Math.abs));
    const path=s.path?`<svg class="idea-path" role="img" aria-label="Illustrative index path over 20 sessions" viewBox="0 0 260 70">
      <path d="M2 35 H258" stroke="#a3b5cd" stroke-dasharray="4 4"/>
      <polyline points="${s.path.map((y,i)=>`${2+12.8*i},${35-(y-100)*2.8}`).join(' ')}" fill="none" stroke="#2754a3" stroke-width="2.5"/>
      </svg>`:'';
    const rows=demo.methods.map((name,i)=>{
      const n=s.values[i], pct=Math.abs(n)/max*49;
      return `<div class="idea-line${i===demo.selected?' proposed':''}"><span>${name}${i===demo.selected?`<small>${step===4?'Simulated fill':step===3?'Approved':'Proposed'}</small>`:''}</span>
        <div aria-hidden="true"><b style="left:${n<0?50-pct:50}%;width:${pct}%;background:${n<0?'#b65331':'#0a7769'}"></b></div>
        <strong>${dollars(n)}</strong></div>`;
    }).join('');
    return `<div class="idea-result">
      <div class="idea-move">${path}<div><strong>${s.caption}</strong><p>${s.note}</p></div></div>
      <h3>${vol?'Gain or loss on each trade':'Portfolio gain or loss including the stock position'}</h3>
      ${rows}
      <p class="meta">Each row is a separate example at expiry. Sizes and capital requirements differ. Values include premiums and exclude fees, slippage, interest and margin requirements. Futures can lose more than the amount deposited.</p>
      </div>`;
  }
  function render() {
    el.innerHTML=`<div class="hero">
      <div class="bar"><strong>${demo.title}</strong><span>Scripted demo · No live AI</span></div>
      <p>“${demo.quote}”</p>
      <div class="idea-base">${demo.context}</div>
    </div>
    <section class="panel">
      <div class="eyebrow">Step ${step+1} of 5 · Illustrative prices</div>
      <h2 tabindex="-1" data-idea-heading>${labels[step]}</h2>
      <p>${descriptions[step]}</p>
      ${step>=2?`<div class="idea-compare">
        <div>
          <h3>Try a different market outcome</h3>
          <div class="row">${demo.scenarios.map((s,i)=>`<button type="button" class="quiet" data-choice="${i}" aria-pressed="${index===i}">${s.label}</button>`).join('')}</div>
          <div aria-live="polite" data-results>${results()}</div>
        </div>
        <div class="idea-ticket">
          <div class="eyebrow">${step===4?'Simulated fills':step===3?'Approved order':'Proposed order'}</div>
          <h3>${demo.ticket}</h3>
          ${demo.legs.map(leg=>`<p>${step===4?'Bought':'Buy'} ${leg}</p>`).join('')}
          <p class="meta">Changing a market outcome leaves the ticket unchanged. Only the highlighted trade is simulated.</p>
          <details><summary>Check the calculations</summary>
          ${demo.notes.map((n,i)=>`<p><strong>${demo.methods[i]}</strong><br>${n}</p>`).join('')}
          <p>${demo.assumption}</p>
          ${demo.links.map(([txt,url])=>`<p><a href="${url}" target="_blank" rel="noopener noreferrer">${txt} ↗</a></p>`).join('')}</details>
        </div>
      </div>`:''}
      <div class="row" style="margin-top:1rem">
        ${step<4?`<button type="button" data-idea-next>${actions[step]}</button>`:''}
        ${step?'<button type="button" class="quiet" data-idea-reset>Reset example</button>':''}
        <span class="meta">Browser simulation only. No live orders or changes to your books.</span>
      </div>
    </section>
    <section class="panel"><h2>Decision record</h2>
      <p class="meta"><strong>Origin</strong> Investor (scripted) · <strong>Research</strong> ${step>=2?'Simulated AI comparison':'Pending confirmation'} ·
      <strong>Target</strong> ${step>=2?demo.target:'Unconfirmed'} · <strong>Mandate</strong> ${demo.mandate} ·
      <strong>Approval</strong> ${step>=3?'You (simulation)':'Pending'} · <strong>Execution</strong> ${step===4?'Local simulator at fixed prices':'No fills'}</p>
    </section>`;
    const current=step;
    const move=next=>{
      if(current!==step) return;
      step=next;
      if(!step) index=demo.start;
      render();
      el.querySelector('[data-idea-heading]').focus();
    };
    if(step<4) el.querySelector('[data-idea-next]').onclick=()=>move(current+1);
    if(step) el.querySelector('[data-idea-reset]').onclick=()=>move(0);
    const buttons=el.querySelectorAll('[data-choice]');
    for (const button of buttons) button.onclick=()=>{
      index=Number(button.dataset.choice);
      for (const b of buttons) b.setAttribute('aria-pressed',String(b===button));
      el.querySelector('[data-results]').innerHTML=results();
    };
  }
  render();
}

if(typeof module!=='undefined') module.exports=Object.assign(ideasDemo,{ideaCases});
