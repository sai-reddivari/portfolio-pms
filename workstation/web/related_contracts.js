(() => {
  const panel = document.currentScript.previousElementSibling;
  const data = JSON.parse(panel.dataset.scenarios);
  const el = selector => panel.querySelector(selector);
  const select = el(".related-selection"), qtyInput = el(".related-qty");
  const money = x => new Intl.NumberFormat("en-US", {style:"currency", currency:"USD"}).format(x);
  const tableRows = (selector, values) => {
    const body = el(selector);
    body.replaceChildren();
    for (const valuesRow of values) {
      const row = body.insertRow();
      for (const value of valuesRow) row.insertCell().textContent = value;
    }
  };
  function render(reset) {
    const idea = data.ideas.find(item => item.id === select.value);
    qtyInput.max = idea.max_units;
    if (reset) qtyInput.value = idea.default_units;
    const q = qtyInput.valueAsNumber;
    const valid = Number.isInteger(q) && q >= 0 && q <= idea.max_units;
    const units = valid ? q : 0;
    const stamp = data.quotes[idea.legs[0][0]].observed_at;
    const asOf = new Date(stamp).toLocaleString("en-US",{timeZone:"America/New_York",month:"short",day:"numeric",year:"numeric",hour:"numeric",minute:"2-digit",timeZoneName:"short"});
    el(".related-context").textContent = idea.context + " · Quote snapshot " + asOf;
    el(".related-why").textContent = idea.explanation;
    el(".related-failure").textContent = "Where it fails: " + idea.failure;
    const warning = el(".related-warning"), bookUse = new Map(), quotesList = el(".related-quotes");
    const prices = [], fees = [], quoteIssues = [];
    quotesList.replaceChildren();
    const sources = new Set(idea.anchors);
    for (const [ticker, side] of idea.legs) {
      const o = data.quotes[ticker];
      // Selling YES and buying NO consume the same resting YES bids.
      const bookSide = side === "BUY YES" ? "no_bid" : "yes_bid";
      const key = ticker + " " + bookSide, level = o[bookSide];
      const tick = level ? Math.round(Number(level[0]) * 10000) : null;
      const price = tick === null ? null : side === "SELL YES" ? tick : 10000 - tick;
      const demand = (bookUse.get(key) || 0) + units;
      bookUse.set(key,demand);
      if (tick === null || tick<=0 || tick>=10000) quoteIssues.push("Missing quote for " + ticker);
      else if (Number(level[1]) < demand) quoteIssues.push("Shared depth on " + ticker + ": " + demand + " required, " + level[1] + " displayed.");
      if (o.yes_bid && o.no_bid && (Number(o.yes_bid[0])+Number(o.no_bid[0])>1.0000001))
        quoteIssues.push("Crossed book for " + ticker);
      if (!["quadratic","quadratic_with_maker_fees"].includes(o.fee_type)) quoteIssues.push("Fee method unavailable.");
      if (o.market_status!=="active") quoteIssues.push("Inactive contract at the observation.");
      const feeCents = price === null ? 0 : Math.ceil(units*7*Number(o.fee_multiplier)*price*(10000-price)/100000000);
      fees.push(feeCents/100);
      prices.push((side==="SELL YES" ? -1 : 1)*units*(price || 0)/10000);
      const li = document.createElement("li");
      const venue = o.venue_active ? "venue active at capture" : "venue paused at capture";
      li.textContent = side+" "+ticker+" · "+(level? money(price/10000)+" × "+level[1]+" displayed":"Quote unavailable")+" · "+o.observed_at+" · "+venue;
      quotesList.appendChild(li);
      sources.add(ticker);
    }
    el(".related-terms").textContent = Array.from(sources,t=>data.quotes[t].rule).join(" ");
    if (idea.context.includes("hypothetical")) {
      const t=idea.anchors[0], o=data.quotes[t], bid=o.no_bid, base=idea.holdings[0];
      const li=document.createElement("li");
      li.textContent="Hypothetical opening BUY YES "+t+" · "+money(1-Number(bid[0]))+" × "+bid[1]+" displayed · estimated opening debit "+money(Number(base.basis))+" including fee · "+o.observed_at;
      quotesList.prepend(li);
    }
    const totalFees=fees.reduce((a,b)=>a+b,0), deltaCost=prices.reduce((a,b)=>a+b,0)+totalFees;
    const priced=valid && (units===0 || quoteIssues.length===0);
    warning.textContent = !valid ? "Enter a whole number from 0 to "+idea.max_units+"." : priced ? "Historical quote scenario. Adjusting the size has no effect on the ledger." : quoteIssues.join(" ");
    el(".related-cost").textContent = priced ? money(deltaCost)+" net debit, including "+money(totalFees)+" in estimated fees." : "Unavailable at this quantity.";
    const basis=idea.holdings.reduce((sum,h)=>sum+Number(h.basis),0);
    const pnlRows=[], payoutRows=[];
    for (const [outcome,anchorWins,perUnitChange] of idea.scenarios) {
      const original=idea.holdings.reduce((sum,h,i)=>sum+h.units*anchorWins[i],0);
      const changed=original+units*perUnitChange;
      pnlRows.push([outcome,money(original-basis),priced?money(changed-basis-deltaCost):"—",priced?money(changed-original-deltaCost):"—"]);
      payoutRows.push([outcome,money(original),valid?money(changed):"—"]);
    }
    tableRows(".related-states",pnlRows);
    tableRows(".related-gross",payoutRows);
    const links=el(".related-links");
    links.replaceChildren();
    for(const [name,href] of [[idea.source_label,idea.source],["Official playoff bracket",idea.bracket]]) {
      if(!href) continue;
      const a=document.createElement("a");
      a.href=href; a.textContent=name; links.append(a," ");
    }
  }
  select.addEventListener("change",()=>render(true));
  qtyInput.addEventListener("input",()=>render(false));
  for(const button of document.querySelectorAll("button[data-related]")) {
    button.addEventListener("click",()=>{
      select.value=button.dataset.related; render(true); select.focus();
    });
  }
  render(true);
})();

