// Search the exported paper records without any request to the workstation.
(() => {
  const page=document.currentScript.dataset.report, main=document.querySelector('main');
  const query=()=>new URLSearchParams(location.hash.slice(1));
  const make=(tag,text)=>{const el=document.createElement(tag); if(text!=null) el.textContent=text;return el};
  const href=(file,params)=>file+'.html#'+new URLSearchParams(params);
  function link(label,file,params){
    const a=make('a',label); a.href=href(file,params);return a;
  }
  function jump(target,links){
    const block=make('div');block.className='saved-links';
    for(const a of links)block.append(a);
    target.after(block);
  }
  const funds={institutional:'Institutional Multi-Strategy',retail:'Prediction Markets Retail Trading',
    'saix-full-replication':'SAIX ETF Portfolio',usdjpy:'USD/JPY Portfolio'};
  if(funds[page]){
    const f={portfolio:funds[page]};
    const links=[link('View booked trades →','trades',f)];
    if(page!=='usdjpy') links.unshift(link('Review positions →','positions',f));
    if(page==='retail') links.push(link('Chicago Temperature →','chicago',{}));
    jump(main.querySelector('h1'),links);
  }
  if(page==='institutional'){
    const sel=document.getElementById('close-date');
    sel.onchange=()=>main.querySelectorAll('[data-close]').forEach(d=>d.hidden=d.dataset.close!==sel.value);
    sel.onchange();
  }
  // Each filter works on the original rows, preserving native column sorting.
  function filters(table,fields,opts={}){
    const rows=Array.from(table.tBodies[0].rows), tools=make('div'), count=make('span');
    const grid=table.closest('.book-grid'),group=grid?.querySelector('.groupby');
    tools.className='saved-tools';count.className='saved-count';count.setAttribute('role','status');
    const controls=fields.map(([name,label,kind,get])=>{
      const l=make('label',label), u=make(kind==='select'?'select':'input');
      u.name=name; l.append(u);tools.append(l);
      if(kind==='select'){
        u.add(new Option('All',''));
        const map=new Map(rows.map(r=>[get(r),name==='portfolio'?r.querySelector('[data-key=portfolio]').textContent:get(r)]));
        for(const v of [...map.keys()].filter(Boolean).sort())u.add(new Option(map.get(v),v));
      }else{u.type=kind==='from'||kind==='to'?'date':'search';if(kind==='search')u.placeholder='Search';}
      return {u,name,kind,get};
    });
    const reset=make('button','Reset');reset.type='button';tools.append(reset,count);
    (grid||table.closest('.scroll')||table).before(tools);
    const priorGroup=()=>group?.value;
    let previous='';
    function apply(){
      const active=controls.filter(c=>c.u.value);
      // Saved subtotals cover the full grid. Suppress them during ad-hoc filtering.
      if(group){
        if(active.length && priorGroup()){previous=group.value;group.value='';group.dispatchEvent(new Event('change'));}
        group.disabled=!!active.length;
      }
      const visible=[];
      for(const r of rows){
        r.hidden=!active.every(({u,kind,get})=>{
          const v=get(r), s=u.value.trim();
          if(kind==='from')return v>=s;
          if(kind==='to')return v<=s;
          if(kind==='search')return v.toLowerCase().includes(s.toLowerCase());
          return v===s;
        });
        if(!r.hidden)visible.push(r);
      }
      if(group&&!active.length&&previous){group.value=previous;previous='';group.dispatchEvent(new Event('change'));}
      if(table.tFoot)table.tFoot.hidden=!!active.length;
      let info=visible.length+' of '+rows.length+' '+(opts.unit||'rows');
      if(active.length&&visible.length&&opts.summary)info+=' · '+opts.summary(visible);
      if(!visible.length)info+=' · No match in this snapshot';
      count.textContent=info;
    }
    function init(){
      for(const {u,name,kind} of controls){
        const requested=query().get(name)||'';
        if(kind==='select' && requested && ![...u.options].some(o=>o.value===requested)){
          u.add(new Option(requested+' (no records)',requested));
        }
        u.value=requested;
      }
      apply();
    }
    tools.addEventListener('input',apply);tools.addEventListener('change',apply);
    reset.onclick=()=>{if(location.hash)history.replaceState(null,'',location.pathname+location.search);controls.forEach(c=>c.u.value='');apply()};
    addEventListener('hashchange',init);init();
  }
  const cell=i=>r=>r.cells[i].textContent.trim();
  const val=k=>r=>r.querySelector('[data-key="'+k+'"]')?.dataset.value||'';
  function appendColumn(table,title,fn){
    table.tHead.rows[0].append(make('th',title));
    for(const row of table.tBodies[0].rows)row.insertCell().append(...fn(row));
  }
  if(['positions','trades'].includes(page)){
    const t=main.querySelector('table.grid');
    if(!t)return;
    const f=[['portfolio','Portfolio','select'],['account','Account','select'],['strategy','Strategy','select'],
      ['sub_strategy','Sub-strategy','select'],['symbol','Ticker','select'],['instrument_subtype','Subtype','select']];
    if(page==='trades')f.push(['booking_id','Booking ID','select'],['from','From','from','date'],['to','Through','to','date']);
    else for(const r of t.tBodies[0].rows){
      const details=Object.fromEntries(f.slice(0,5).map(([k])=>[k,val(k)(r)]));
      r.querySelector('td[data-key=symbol]').append(make('br'),link('Fills','trades',details));
    }
    filters(t,f.map(([k,label,kind,src])=>[k,label,kind,val(src||k)]),{unit:page==='trades'?'fills':'positions',
      summary:rs=>page==='positions'?(rs.every(r=>val('market_value')(r)!=='')?'Market value '+rs.reduce((a,r)=>a+Number(val('market_value')(r)),0).toLocaleString('en-US',{style:'currency',currency:'USD'}):'Market value pending'):'Trade amounts shown in their own currencies'});
  }
  if(page==='usdjpy'){
    const t=main.querySelector('.saved-card table');
    for(const r of t.tBodies[0].rows)for(const i of [0,1]){
      const v=cell(i)(r);r.cells[i].replaceChildren(link(v,'trades',{booking_id:v}));
    }
    filters(t,[['from','Entry from','from',r=>cell(2)(r).slice(0,10)],['to','Through','to',r=>cell(2)(r).slice(0,10)],
      ['result','Result','select',r=>cell(6)(r).startsWith('−')?'Loss':cell(6)(r)==='¥0.00'?'Flat':'Gain']],{unit:'trips'});
  }
  if(page==='securities'){
    const t=main.querySelector('table');
    appendColumn(t,'Activity',r=>[link('Trades','trades',{symbol:cell(0)(r)}),' · ',link('Actions','corporate-actions',{ticker:cell(0)(r)}),' · ',link('Prices','prices',{ticker:cell(0)(r)})]);
    filters(t,[['ticker','Ticker or name','search',r=>cell(0)(r)+' '+cell(1)(r)],['type','Type','select',cell(2)],['subtype','Subtype','select',cell(3)],['currency','Quote currency','select',cell(6)],['source','Source','select',cell(7)]],{unit:'instruments'});
  }
  if(page==='corporate-actions'){
    const t=main.querySelector('table');
    for(const r of t.tBodies[0].rows){const v=cell(0)(r);r.cells[0].replaceChildren(link(v,'securities',{ticker:v}));}
    filters(t,[['ticker','Ticker','search',cell(0)],['action','Action','select',cell(1)],['from','Ex-date from','from',cell(2)],['to','Through','to',cell(2)]],{unit:'events'});
  }
  if(page==='pricing-rules'){
    filters(main.querySelector('table'),[['type','Type','select',cell(0)],['purpose','Purpose','select',cell(3)]]);
  }
  if(page==='prices'){
    const t=main.querySelector('#prices').closest('table');
    appendColumn(t,'Security',r=>[link('Look up ticker','securities',{ticker:cell(0)(r)})]);
    filters(t,[['ticker','Desk ticker','search',cell(0)]],{unit:'desk prices'});
    const panel=make('section');panel.className='saved-card';
    panel.append(make('h2','Explore an illustrative price history'),make('p','These generated daily bars show how valuation fields differ. The last close matches the fixed desk example. Earlier bars are synthetic and never set execution prices.'));
    const fields=make('div');fields.className='saved-tools';
    const symbol=make('select'),series=make('select'),chart=make('div');
    for(const [input,label] of [[symbol,'Instrument'],[series,'Price field']]){
      const l=make('label',label);l.append(input);fields.append(l);
    }
    const base=new Map([...t.tBodies[0].rows].map(r=>[cell(0)(r),Number(cell(1)(r))]));
    for(const k of base.keys())symbol.add(new Option(k,k));
    for(const k of ['Close','Open','High','Low'])series.add(new Option(k,k));
    const dates=['01','02','03','04','07','08','09','10','11','14','15','16'];
    function draw(){
      chart.replaceChildren();
      if(!symbol.value){chart.textContent='No simulated bars for this ticker. Choose another desk instrument.';return;}
      const px=base.get(symbol.value),seed=symbol.value.charCodeAt(0);
      const curve=j=>px*(1+0.025*(Math.sin(seed+j/3)-Math.sin(seed+11/3)));
      const points=dates.map((d,i)=>{const a=curve(i-1),b=curve(i);return {Open:a,High:Math.max(a,b)*1.005,Low:Math.min(a,b)*0.995,Close:b}});
      const tbl=make('table'),head=tbl.createTHead().insertRow(),body=tbl.createTBody();
      for(const k of ['Session','Open','High','Low','Close',series.value+' change'])head.append(make('th',k));
      points.forEach((p,i)=>{
        const row=body.insertRow(0);row.insertCell().textContent='2026-12-'+dates[i];
        for(const k of ['Open','High','Low','Close']){const td=row.insertCell();td.textContent=p[k].toFixed(2);if(k===series.value)td.style.fontWeight='bold';}
        row.insertCell().textContent=i?((p[series.value]/points[i-1][series.value]-1)*100).toFixed(2)+'%':'—';
      });chart.append(tbl);
    }
    function selectTicker(){
      const v=query().get('ticker');symbol.value=v||base.keys().next().value;
      if(!symbol.value){symbol.add(new Option('Select ticker','',true,true));}
      draw();
    }
    fields.onchange=draw;addEventListener('hashchange',selectTicker);selectTicker();
    chart.className='scroll';panel.append(fields,chart);main.querySelector('h1').nextElementSibling.after(panel);
  }
})();
