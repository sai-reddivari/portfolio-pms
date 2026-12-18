// All account data comes from the embedded synthetic replay. No network or order API.
(() => {
'use strict';
const $ = id => document.getElementById(id);
const cases = JSON.parse($('payload').textContent).scenarios;
const modal = $('modal'), menu = $('scenario'), narrow = matchMedia('(max-width:850px)');
const btn = (action,label,cls='') => `<button data-act="${action}" class="${cls}">${label}</button>`;
const fmt = n => Number(n).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const pos = n => n===0?'Flat':(n>0?'Long ':'Short ')+Math.abs(n);
const money = n => n===0?'$0':(n>0?'+$':'−$')+Math.abs(n);
const roles = {desktop:['Desktop','M2 4h20v13H2z M8 21h8 M12 17v4'],phone:['Phone','M6 2h12v20H6z M11 19h2'],desk:['Support desk','M3 15v-3a9 9 0 0 1 18 0v4 M3 12h4v7H3z M17 12h4v7h-4z M21 18q0 4-8 4']};
let key='race', index=5, role='desktop', filter='', playing=null;
const path=()=>cases[key], now=()=>path()[index], end=()=>index===path().length-1;
const main=()=>['race','gap'].includes(key);
const behind=()=>role==='phone' && now().phone!=='online';
const lastGood=()=>path().slice(0,index+1).findLastIndex(f=>f.verified && (role!=='phone'||f.phone==='online'));
const visible=()=>behind()?lastGood():index;
const frame=()=>path()[visible()];
const working=()=>frame().orders.filter(o=>o.remaining>0);
const available=()=>!behind() && now().verified;
const pending=o=>o.state.toLowerCase().includes('cancel')&&o.remaining>0;
const heading=(a,b)=>`<div class="row"><h2>${a}</h2>${b||''}</div>`;
const ref=id=>btn('ref-'+id,id,'badge');

function surface(){
  const f=frame(), active=working(), buys=active.filter(o=>o.side==='Buy').length, sells=active.length-buys;
  const open=active.length, wait=active.filter(pending).length;
  const status=behind()?(now().phone==='offline'?'Phone offline':'Recovering'):!f.verified?'Unconfirmed':'Confirmed';
  const good=available(), time=path()[lastGood()].time.slice(0,8);
  const label=behind()?'Last known':good?'Net position':'Provisional';
  const clock=good?'Confirmed':'Last confirmed';
  let title=f.title,desc=f.detail;
  if(good && !f.position && open===4 && !wait){
    title='You’re flat. Four orders can still execute.';
    desc='One fill can reopen your position. Choose a side to see the orders.';
  }
  if(good && wait && !f.position && main()){
    title=f.title+'. A1 can still fill.';
    desc='A request leaves the stop active until the route confirms cancellation.';
  }
  if(good && main() && index===9){
    title='A1 sold one MES while cancellation was pending.';
    desc='The paired target A2 could still execute. Both buy orders remain active.';
  }
  if(good && main() && end()){
    title=role==='phone'?'You went short while the phone was offline.':'A1 filled before cancellation completed.';
    desc='Your sell stop filled before cancellation completed. The paired target was canceled. Both buy orders can still execute.';
  }
  if(key==='partial'&&end()){
    title='Why am I long four after I canceled?';
    desc='Three filled before the request and one more filled before confirmation. Only the last contract was canceled.';
  }
  if(!good){
    title=behind()?'Current position unavailable.':f.title;
    desc=now().issue||'Orders may still execute. The phone has no current confirmation from the route.';
  }
  const side = (name,num) => num ? `<button data-act="filter-${name}" aria-pressed="${filter===name}"><span class="${name==='Buy'?'accent':'negative'}">${name==='Buy'?'↗':'↘'} ${name} fills</span><b>${pos(f.position+(name==='Buy'?1:-1))} →</b></button>`:'';
  return `<section class="surface ${good?'':'danger'}">
    <div class="account"><div><strong>${f.account}</strong> · CME · MES Mar 2027</div><span class="time"><i class="dot"></i>${status} <span class="narrow">${good?'·':'· Last confirmed'} ${time} CT</span></span></div>
    <div class="facts"><div><small>${label}</small><b>${pos(f.position)}</b><small>${good?(f.position?'MES':'0 MES'):'At last update'}</small></div>
    <div><small>${good?'Open orders':'Last reported orders'}</small><b>${open}</b><small>${buys} buy · ${sells} sell${wait?' · '+wait+' pending':''}</small></div>
    <div><small>${clock}</small><b class="clock">${time} CT</b><small>Dec 16, 2026</small></div></div>
    <div class="headline">${title}</div><p class="sub">${desc}</p>
    ${good&&open?`<div class="choice">${side('Buy',buys)}${side('Sell',sells)}</div>`:''}</section>`;
}
function orders(){
 const rows=frame().orders.filter(o=>!filter||(o.side===filter&&o.remaining));
 const head=filter?filter+' orders':available()?'Order details':'Reported orders';
 const right=filter?btn('all','Show all','text'):`<span class="muted">SIM-MES-01</span>`;
 let html=heading(head,right);
 if(filter){
    const net=frame().position+(filter==='Buy'?1:-1);
    html+=`<div class="copy">If one contract fills, you’d be ${pos(net).toLowerCase()}. A one-point rise would mean ${money(net*5)} and a one-point fall ${money(-net*5)}. Other fills can change this again.</div>`;
 }
 if(rows.length){
   html+='<div class="list"><div class="labels"><span>Order</span><span>Side / type</span><span>Left</span><span>Price</span><span>Status</span></div>';
   for(const o of rows){
     html+=btn('order-'+o.id,`<strong>${o.id}</strong><span><span class="${o.side.toLowerCase()}">${o.side}</span> ${o.kind}<small class="narrow">${o.remaining} left · ${fmt(o.price)}</small></span><span class="wide">${o.remaining}</span><span class="wide">${fmt(o.price)}</span><span class="badge ${pending(o)?'pending':o.remaining?'':'done'}">${o.state}</span><span>›</span>`,'order');
   }
   html+='</div>';
 }else html+='<p class="copy">No orders to display at this point in the replay.</p>';
 html+=`<div class="foot">${key==='partial'?'Original order for five MES':'Server-managed · Select an order for details'}${btn('help','Desk assistance','text')}</div>`;
 return '<section class="panel">'+html+'</section>';
}
function guide(){
 let title='Follow the order',desc='Step through the exchange reports one at a time.',actions=btn('next','Next event →','primary');
 if(key==='partial'){
   title='Case SIM-0092';
   desc='Review the evidence behind a five-contract order that left the trader long four.';
   actions=role!=='desk'?btn('desk','Open support case →','primary'):end()?btn('start','Replay from start'):btn('finish','Show final position');
 }else if(key==='close'){
   title='Close vs. offset';
   desc='Starting long one, Close waits for both exit cancellations before selling. An independent sale can leave both brackets active.';
   actions=(end()?'':btn('next','Next event →','primary'))+btn('compare','Compare outcomes');
 }else if(end()){
   title='Try another outcome';
   desc='Keep the same starting position and change what the route confirms first.';
   actions=btn('reset','Back to handoff','primary')+btn('compare','Compare Close')+btn('dispute','Cancel five, filled four');
 }else if(index<5){
   title='Two independent entries';
   desc='Buy one MES with a stop and target, then sell one with its own pair of exits.';
   actions=btn('next','Next event →','primary')+btn('handoff','Jump to handoff');
 }else if(index===5&&main()){
   title='Leaving the desk?';
   desc=role==='phone'?'The stops and targets live on the server. Try canceling A1 and follow the response.':'Check the same account on a phone, then try canceling sell stop A1.';
   actions=(role==='desktop'?btn('phone','View on phone →','primary'):'')+(role!=='desk'?btn('confirm','Cancel A1',role==='phone'?'primary':''):'')+btn('compare','Compare Close');
 }else if(index===6&&main()){
   title='Request sent';desc='Wait for the route to acknowledge your request. The order can still execute.';actions=btn('next','Check response →','primary');
 }else if(index===7&&main()){
   title='Which happens first?';
   desc='Follow a fill during a phone outage or see a successful cancellation.';
   actions=btn('disconnect','Disconnect phone →','primary')+btn('success','Cancel succeeds');
 }else if(main()&&index>=8&&index<=12){
   title=role==='phone'?'The phone lost its connection':'The server is still processing orders';
   desc=role==='phone'?'Check the support desk for new evidence or reconnect to see what changed.':'The phone still shows the last confirmed snapshot. Follow each event or replay the completed sequence.';
   actions=(role==='phone'?btn('desk','View support desk →','primary'):index<12?btn('next','Next event →','primary'):'')+btn('reconnect','Reconnect phone')+btn('gap','Try missing evidence');
 }else if(main()&&index===13){
   title='An update is missing';desc='Restoring the connection alone cannot confirm the position. Check the missing route report against the account snapshot.';actions=btn('reconnect','Restore and reconcile →','primary');
 }
 return `<section class="banner"><div class="eyebrow">Simulation controls</div><h3>${title}</h3><p>${desc}</p><div class="flex">${actions}</div></section>`;
}
function timeline(){
 const events=path().slice(0,visible()+1).reverse();
 return `<section class="panel">${heading('Event history','<span class="muted">Chicago time</span>')}
 ${behind()?'<p class="copy">History stops at the last phone update.</p>':''}
 <ol class="events">${events.map((f,i)=>`<li>${btn('ref-'+f.id,`<time>${f.time}</time><span><strong>${f.title}</strong>${i?'':'<span class="desc">'+f.detail+'</span>'}</span>`,'event'+(i?'':' current'))}</li>`).join('')}</ol></section>`;
}
function support(){
 const f=now(), partial=key==='partial', ready=available()&&(end()||(main()&&index===12));
 const draft=partial?`<p>Three contracts filled before the request. ${ref('E1')}${ref('C1')} One more filled while cancellation was pending. ${ref('E2')} The last one was canceled. ${ref('C2')} You started flat and now hold four. ${ref('P0')}${ref('P1')}</p>`:
 main()?`<p>The sell stop filled before cancellation completed. ${ref('E1')}${ref('R1')} The paired target was canceled. ${ref('C3')} The account is short one with two open buys. ${ref('P1')}</p>`:'<p>'+f.detail+' '+ref(f.id)+'</p>';
 return `<section class="case"><div class="eyebrow">Support · ${partial?'SIM-0092':'SIM-0081'}</div>
 <h2>${partial?'Why am I long four?':'Recovery review'}</h2>
 <p>Phone <b>${f.phone}</b> · Desk <b>${f.verified?'verified':'unconfirmed'}</b></p>
 ${ready?'<h3>Draft for review</h3>'+draft+'<span class="muted">Scripted explanation · No message sent</span>':'<p>'+(f.issue||'Waiting for final confirmation. Keep this case open.')+'</p>'}
 <div class="foot">${btn('help','Review escalation steps','text')}${partial?'':btn('dispute','Open disputed fill','text')}</div></section>`;
}
function show(title,body,links=''){
 modal.innerHTML='<div class="row"><span class="eyebrow">Paper simulation</span>'+btn('dismiss','Done','text')+'</div><h2 id="dialog-title">'+title+'</h2>'+body+'<div class="flex">'+links+'</div>';
 if(!modal.open)modal.showModal();
}
function details(o){
 const delta=o.side==='Buy'?1:-1;
 const related=o.sibling?' · Paired with '+o.sibling:'';
 const canCancel=o.id==='A1'&&index===5&&role!=='desk'&&main();
 show(o.id+' · '+o.side+' '+o.quantity+' MES '+o.kind.toLowerCase(),`
 <p>${o.parent||'Standalone order'}${related} · ${o.manager} managed</p>
 <dl><dt>Order price</dt><dd>${fmt(o.price)}</dd><dt>State</dt><dd>${o.state}</dd>${o.cancel_result?'<dt>Cancellation</dt><dd>'+o.cancel_result+'</dd>':''}
 <dt>Filled / canceled / left</dt><dd>${o.filled} / ${o.canceled} / ${o.remaining}</dd><dt>Last update</dt><dd>${o.updated} CT</dd></dl>
 ${available()&&o.remaining?`<p>A one-contract fill would leave you ${pos(frame().position+delta).toLowerCase()}.${o.sibling?' The server would request cancellation of '+o.sibling+'. Other brackets remain independent.':''}</p>`:''}
 ${pending(o)?'<p>Cancellation is unconfirmed. This order can still execute.</p>':''}
 ${o.kind==='Stop'?'<p class="muted">A stop can fill away from its trigger.</p>':''}
 ${!available()?'<p>Current status cannot be verified.</p>':''}`,
 canCancel?btn('confirm','Simulate cancellation','primary')+(key==='race'?btn('success','See successful cancellation'):''):o.id==='B1'&&index===5?btn('buy','Simulate buy fill','primary'):'');
}
function render(){
 const mobile=role==='phone'||narrow.matches;
 menu.value=key;
 $('views').innerHTML=Object.entries(roles).map(([k,[label,icon]])=>`<button data-act="${k}" aria-pressed="${role===k}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true"><path d="${icon}"/></svg>${label}</button>`).join('');
 $('progress').innerHTML='<span>'+(index+1)+' / '+path().length+'</span>'+path().map((f,i)=>`<button aria-label="Event ${i+1}" title="Event ${i+1}" data-act="step-${i}" class="${i<index?'past':''}" ${i===index?'aria-current="step"':''}></button>`).join('');
 document.querySelector('[data-act=back]').disabled=index===0;
 document.querySelector('.playback [data-act=next]').disabled=end();
 $('play').textContent=playing?'Ⅱ Pause':'▶ Replay';
 const small=narrow.matches;
 $('display').innerHTML=`<div class="grid ${role==='phone'?'phone':''} ${mobile?'compact':''}">
 <div class="stack trader">${surface()}${small?guide():''}${role==='desk'&&small?support():''}${orders()}</div>
 <div class="stack">${small?'':guide()}${role==='desk'&&!small?support():''}${timeline()}</div></div>`;
 $('announce').textContent=role+' · '+(available()?pos(frame().position)+', '+working().length+' orders. '+frame().title:'Cannot confirm current position.');
}
function stop(){clearInterval(playing);playing=null;}
function jump(k,i,v=role){key=k;index=i;role=v;filter='';render();}
function handle(a){
 stop();
 if(modal.open)modal.close();
 if(a==='play'){
   jump(key,0);
   playing=setInterval(()=>{if(index+1>=path().length-1)stop();jump(key,Math.min(index+1,path().length-1));},2100);
 }else if(a==='next')jump(key,Math.min(index+1,path().length-1));
 else if(a==='back')jump(key,Math.max(0,index-1));
 else if(a==='start')jump(key,0);
 else if(a==='finish')jump(key,path().length-1);
 else if(a==='reset')jump('race',5,'desktop');
 else if(a==='handoff')jump(key,5);
 else if(Object.hasOwn(roles,a))jump(key,index,a);
 else if(a==='all')filter='';
 else if(a.startsWith('step-'))jump(key,Number(a.slice(5)));
 else if(a.startsWith('filter-'))filter=filter===a.slice(7)?'':a.slice(7);
 else if(a==='disconnect')jump(key,8,'phone');
 else if(a==='reconnect')jump(key,path().length-1,'phone');
 else if(a==='gap')jump('gap',13,'phone');
 else if(a==='success')jump('cancel',8);
 else if(a==='close')jump('close',2);
 else if(a==='buy')jump('buy',6);
 else if(a==='dispute')jump('partial',6,'desk');
 else if(a==='request')jump(key,6);
 else if(a==='compare')show('Two ways to get back to zero',
 '<p>Start long one MES with a stop and a target on SIM-MES-01.</p><dl><dt>Independent sell bracket</dt><dd>Flat · 4 open</dd><dt>Confirmed Close</dt><dd>Flat · 0 open</dd></dl><p>Close waits for cancellations on this account and contract, then sells the remaining position. An offset alone leaves both brackets working.</p>',btn('close','Start Close example','primary')+btn('reset','Show offset'));
 else if(a==='help')show('Review with the desk','<p>Use your broker’s verified contact channel. Confirm identity, account PAPER-1042 and the March 2027 CME Micro E-mini S&amp;P 500 contract.</p><p>Ask for the latest position, executions, remaining orders and pending cancellations. If a report is missing, request a reconciliation before relying on the display.</p><p>An inquiry is separate from a trade instruction. This exercise cannot place a call or submit an order.</p>',btn('desk','Simulate desk view','primary'));
 else if(a==='confirm')show('Simulate cancellation of A1?','<p>Sell 1 MES stop at 5,997.50. The other three orders will remain active unless their status changes independently.</p><p>A1 can still execute until cancellation is confirmed.</p>',btn('dismiss','Keep order')+btn('request','Request paper cancellation','primary'));
 else if(a.startsWith('order-'))details(frame().orders.find(o=>o.id===a.slice(6)));
 else if(a.startsWith('ref-')){
    const f=path().slice(0,visible()+1).find(f=>f.id===a.slice(4));
    if(f)show(f.id+' · '+f.title,`<p>${f.detail}</p><dl><dt>Source</dt><dd>${f.source}</dd><dt>Chicago time</dt><dd>${f.time}</dd><dt>Account</dt><dd>${f.account}</dd><dt>Report sequence</dt><dd>${f.seq}</dd><dt>Position at event</dt><dd>${f.verified?pos(f.position):'Unconfirmed'}</dd><dt>Orders with quantity left</dt><dd>${f.orders.filter(o=>o.remaining).length}</dd></dl>`,btn('step-'+(f.seq-1),'View this event','primary'));
 }
 render();
}
document.addEventListener('click',event=>{
 const b=event.target.closest('button[data-act]');
 if(!b)return;
 if(b.id==='play'&&playing){stop();render();return;}
 const a=b.dataset.act;
 handle(a);
 if(!modal.open && !b.isConnected)document.querySelector('button[data-act="'+a+'"]')?.focus({preventScroll:true});
});
menu.addEventListener('change',()=>{
 stop();const k=menu.value;
 jump(k,{race:5,cancel:7,buy:5,close:2,gap:13,partial:6}[k],k==='gap'?'phone':k==='partial'?'desk':'desktop');
});
narrow.addEventListener('change',render);
render();
})();
