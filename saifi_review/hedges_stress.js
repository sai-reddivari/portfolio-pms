(()=>{
  const $=id=>document.getElementById(id);
  const fed=$('fed-units'), gdp=$('gdp-units'), day=$('stress-date'), report=$('stress-result');
  const fmt=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'});
  const usd=c=>fmt.format(c/100).replace('-','−');
  const fee=(n,p)=>Math.ceil(7*n*p*(100-p)/10000);
  function show(){
    const f=fed.valueAsNumber, g=gdp.valueAsNumber;
    const guide=f===50000 && g===0 && day.selectedIndex===0 && $('fed-result').value==='pays';
    $('guide-preset').setAttribute('aria-pressed', String(guide));
    $('booked-preset').setAttribute('aria-pressed', String(f===1000 && g===500));
    $('bare-preset').setAttribute('aria-pressed', String(f===0 && g===0));
    $('fed-result').disabled=f===0;
    $('gdp-result').disabled=g===0;
    if (![fed,gdp].every(el=>el.validity.valid && Number.isInteger(el.valueAsNumber))){
      report.textContent='Enter a whole number from 0 to 100,000 for each contract. Use 0 to exclude a hedge.';
      return;
    }
    const base=Number(day.value), fees=fee(f,4)+fee(g,9), cost=f*4+g*9+fees;
    const gross=100*((document.getElementById('fed-result').value==='pays'?f:0)+($('gdp-result').value==='pays'?g:0));
    const net=gross-cost, total=base+net;
    const scale=Math.abs(base-cost);
    const bar=(label,c,active=false)=>`<div class="hz-bar"><span>${label}</span><div class="hz-track" aria-hidden="true"><span style="width:${Math.abs(c)/scale*100}%;background:${c>=0?'#167464':active?'#4161aa':'#98a9c7'}"></span></div><strong class="${active?'combined':''}">${usd(c)}</strong></div>`;
    report.innerHTML=`<strong>${net>0?usd(net)+' offset':net<0?usd(-net)+' added to the loss':'No change'} · ${usd(total)} combined P&amp;L</strong>
    <p>Paid ${usd(cost)} including ${usd(fees)} in estimated fees. Selected outcomes return ${usd(gross)}.</p>
    ${bar('Unhedged',base)}${bar('Selected outcomes',total,true)}${bar('No payout',base-cost)}
    <small>Bar length shows the size of the gain or loss in dollars.</small>`;
  }
  function preset(f,g){
    fed.value=f; gdp.value=g;
    day.selectedIndex=0;
    $('fed-result').value='pays'; $('gdp-result').value='misses';
    show();
  }
  $('guide-preset').onclick=()=>preset(50000,0);
  $('booked-preset').onclick=()=>preset(1000,500);
  $('bare-preset').onclick=()=>{fed.value=0;gdp.value=0;show()};
  $('size-hedge').addEventListener('input',show);
  $('size-hedge').addEventListener('change',show);
  show();
})();
