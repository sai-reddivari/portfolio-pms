  // Share the original lab's dated bids and one-fill taker fee. Use cents
  // throughout the search so quantities exactly at a user limit stay eligible.
  const budgetBox = el('#protection'), goal = el('#protection-goal'), budget = el('#protection-budget');
  const result = el('#protection-result'), matchBtn = el('#protection-match'), previewBtn = el('#protection-preview');
  const actions = el('.hz-actions'), note = el('#protection-limit'), holding = el('#protection-holding');
  const dollars = cents => money(cents / 100);
  function updateBudget(idea, auto) {
    budgetBox.hidden = idea.id !== 'nd-field';
    if (budgetBox.hidden) return;
    const quote = data.quotes[idea.legs[0][0]], yes = quote?.yes_bid;
    const price = 100 - Math.round(Number(yes?.[0]) * 100);
    const size = Math.min(idea.max_units, Math.floor(Number(yes?.[1])));
    const multiplier = Number(quote?.fee_multiplier);
    const original = Math.round(Number(idea.holdings[0].basis)*100);
    const bad = message => {
      result.textContent = message;
      note.textContent = '';
      actions.hidden = true;
      if (auto) qtyInput.value = '';
    };
    holding.textContent = '';
    if (!(price>0 && price<100 && size>0 && quote.venue_active && quote.market_status==='active'
        && ['quadratic','quadratic_with_maker_fees'].includes(quote.fee_type)
        && multiplier>0 && Number.isFinite(multiplier) && (100-price)/100===Number(yes[0]))
        || (quote.no_bid && Number(quote.no_bid[0])>price/100)) {
      return bad('Sizing unavailable. Check the saved quote, available quantity and fees.');
    }
    holding.textContent = 'Your '+idea.holdings[0].units+' Notre Dame title contracts cost '+dollars(original)+
      '. If the team exits in the quarterfinal, that money is lost. A NO on semifinal qualification costs '+
      price+'¢ before fees and pays $1 in that outcome. If the team advances and then loses, both trades lose.';
    if (![goal,budget].every(f=>f.value!=='' && f.validity.valid))
      return bad('Enter both amounts between $0 and $1,000,000 in dollars and cents.');
    const want = Math.round(goal.valueAsNumber*100), available = Math.round(budget.valueAsNumber*100);
    const cost = n => n*price + Math.ceil(n*7*multiplier*price*(100-price)/10000);
    const benefit = n => n*100 - cost(n);
    // Scan the finite quote depth to avoid assumptions about fee rounding.
    let max = 0, needed = null;
    for (let n=0; n<=size; n++) {
      if (cost(n)<=available && benefit(n)>benefit(max)) max=n;
      if (benefit(n)>=want) {needed=n; break;}
    }
    const feasible = needed!==null && cost(needed)<=available;
    const pick = feasible ? needed : max;
    if (auto) qtyInput.value=pick;
    const n=qtyInput.valueAsNumber, valid=Number.isInteger(n) && n>=0 && n<=size;
    actions.hidden=false;
    matchBtn.dataset.count=pick;
    matchBtn.textContent=(feasible?'Target size':'Within budget')+' · '+pick;
    previewBtn.hidden=needed===null || feasible;
    if (!previewBtn.hidden) {
      previewBtn.dataset.count=needed;
      previewBtn.textContent='Preview over budget · '+needed;
    }
    let extra = '';
    if (needed===null) extra='The recorded offer has only '+size.toLocaleString('en-US')+' whole contracts. This target is out of reach at that price.';
    else if (!feasible) extra='Reaching the target takes '+needed+' contracts at '+dollars(cost(needed))+
       ', or '+dollars(cost(needed)-available)+' above budget.';
    const headline = feasible ? 'Target met with '+pick+(pick===1?' contract':' contracts') : 'Budget covers '+dollars(benefit(pick))+' of your target · Short by '+dollars(want-benefit(pick));
    result.innerHTML='<strong>'+headline+'</strong><p>'+pick+(pick===1?' contract costs ':' contracts cost ')+dollars(cost(pick))+
      ' including fees. A quarterfinal exit would leave you '+dollars(benefit(pick))+' better off'+'. '+extra+'</p>'+
      (want ? '<div class="hz-track" aria-hidden="true"><span style="width:'+ Math.min(100,benefit(pick)/want*100)+'%"></span></div>'+
       '<small>'+dollars(benefit(pick))+' of '+dollars(want)+' requested</small>' : '');
    if (want>original) result.insertAdjacentHTML('beforeend','<p>Above '+dollars(original)+', the target includes a gain if the team exits early.</p>');
    note.textContent=valid ? 'Table below · '+n+' NO contracts'+(cost(n)>available?' · Over budget':'')+
      (benefit(n)<want?' · Below target':'')+' · Loss if Notre Dame advances and then loses is '+dollars(original+cost(n))+'.'
      : 'Enter a valid quantity within the available offer to compare the outcomes below.';
    for (const b of [matchBtn,previewBtn,el('#protection-ten')]) {
      b.setAttribute('aria-pressed', String(valid && Number(b.dataset.count)===n));
    }
  }
  el('#protection-ten').dataset.count='10';
  for(const field of [goal,budget]) field.addEventListener('input',()=>render(true));
  el('#protection-reset').onclick=()=>{goal.value=50;budget.value=20;render(true)};
  actions.onclick=e=>{
    if (e.target.dataset.count!==undefined) {qtyInput.value=e.target.dataset.count;render(false)}
  };
