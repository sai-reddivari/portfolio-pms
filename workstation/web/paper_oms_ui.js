(() => {
'use strict';
const {apply,open:remaining,gap,position,exits,cost,price,replay}=PaperOMS;
const el=id=>document.getElementById(id);
const key='saifi.paper.mes.v1';
let commands=[],lost=null,desk=false,index=null,canSave=true;
const usd=n=>(n<0?'−':'')+'$'+(Math.abs(n)/100).toFixed(2);
const fields=['side','qty','price','stop','target'];
const ticket=()=>({side:+el('side').value,qty:+el('qty').value,limit:4*el('price').value,
  stop:+el('stop').value,target:+el('target').value});
function save(){
  try{sessionStorage.setItem(key,JSON.stringify({commands,lost,desk}));}
  catch{canSave=false;}
}
try {
  const d=JSON.parse(sessionStorage.getItem(key));
  if(d){
    if(!Array.isArray(d.commands)||d.commands.length>500||
       (d.lost!==null && !(Number.isInteger(d.lost)&&d.lost>=0&&d.lost<=d.commands.length)))throw Error();
    replay(d.commands);
    commands=d.commands;lost=d.lost;desk=lost!==null&&d.desk===true;
  }
} catch {canSave=false;el('issue').textContent='Saved session unavailable. Starting an isolated practice account.';}
function problem(msg){
  el('issue').textContent=msg;
  if(msg)el('issue').scrollIntoView({block:'nearest'});
}
function preview(){
  const t=ticket(), levels=exits(t);
  el('preview').innerHTML='Stop <b>'+price(levels.stop)+'</b> · Target <b>'+price(levels.target)+'</b><br>Planned loss at stop <b>'+usd(cost(t.qty,t.stop))+'</b>';
}
function syncTicket(s){
  if(s.qty)for(const id of fields)el(id).value=id==='price'?price(s.limit):s[id];
  preview();
}
function run(cmd){
  try{
    if(index!==null || (lost!==null && (!desk||!['late','ack'].includes(cmd.type))))return;
    if(commands.length>=500)throw Error('Reset the session to continue.');
    const s=apply(replay(commands),cmd);
    commands.push(cmd);save();problem('');syncTicket(s);render();
    if(matchMedia('(max-width:1030px)').matches)el('summary').scrollIntoView({block:'start'});
  }catch(err){problem(err.message);}
}
const btn=(id,label,sub=false)=>'<button type="button" data-go="'+id+'" class="'+(sub?'sub':'')+'">'+label+'</button>';
function controls(s,hidden){
  const left=remaining(s);
  let title='',copy='',actions='';
  if(index!==null){
    title='Reviewing step '+index+' of '+commands.length;
    copy='The ticket is locked while you review earlier decisions.';
    actions=(index?btn('prev','← Back',true):'')+(index<commands.length?btn('next','Next step'):'')+btn('done','Return to desk',true);
  }else if(hidden){
    title='Phone disconnected';
    copy='The last confirmed quantities are frozen. Switch to support to decide what happened while the phone was offline.';
    actions=btn('desk','View support desk')+btn('online','Reconnect phone',true);
  }else if(s.pending){
    title=desk?'Support desk · cancellation pending':'Did the last contract fill?';
    copy='Choose which message arrives first. A fill can still change the position until the venue confirms the cancellation.';
    actions=(!desk?btn('offline','Disconnect phone'):'')+btn('ack','Confirm cancel',true)+btn('late','Fill '+left+' before cancel',true);
  }else if(desk){
    title='Support desk · outcome received';
    copy=gap(s)?'The fill is confirmed. The last exit report still covers only '+s.protected+'. The phone has not received either update.':'Compare the desk records with the last position the phone received.';
    actions=btn('online','Reconnect phone')+btn('phone','See offline phone',true);
  }else if(!s.qty){
    title='Did the third contract fill?';
    copy='Start with the three-contract ticket. Fill two, request cancellation of the last one and disconnect the phone. See whether the exits still match your position.';
    actions='<small>Or set your own side, size, limit and exits in the ticket.</small>';
  }else if(left){
    title='Simulated venue · '+left+' left to fill';
    copy='Fill part or all at the order limit. Each fill activates a stop and a profit target for the filled quantity.';
    actions='<label>Fill quantity<input id="take" type="number" min="1" max="'+left+'" value="'+Math.min(2,left)+'"></label>'+btn('fill','Fill at '+price(s.limit))+btn('cancel','Cancel remaining '+left,true);
  }else if(gap(s)){
    title='Verify the remaining exits';
    copy='The order filled before cancellation. Only '+s.protected+' of '+Math.abs(s.pos)+' contracts have confirmed exits. A new order could duplicate an exit. Request the missing report first.';
    actions=btn('sync','Receive updated exit report');
  }else if(s.pos){
    title='Simulate an exit';
    copy='Choose which exit fills, or cancel both exits and close at the entry price. This exercise assumes immediate confirmation for these exits.';
    actions=btn('stop','Stop at '+price(exits(s).stop),true)+btn('target','Target at '+price(exits(s).target),true)+btn('close','Close at entry');
  }else{
    title='Order complete';copy='The account is flat with no open orders. Review the history or start another ticket.';actions=btn('new','New session');
  }
  el('controls').innerHTML='<h2>'+title+'</h2><p>'+copy+'</p><div class="act">'+actions+'</div>';
}
function render(){
  const hidden=lost!==null&&!desk;
  const count=index??(hidden?lost:commands.length);
  const s=replay(commands.slice(0,count)),left=remaining(s),levels=exits(s);
  document.querySelector('.oms').classList.toggle('submitted',!!s.qty||index!==null);
  const lock=lost!==null||index!==null||s.pending||(!left&&s.qty>0);
  for(const f of fields)el(f).disabled=lock||Boolean(s.qty&&f==='side')||Boolean(s.filled&&f!=='qty');
  el('send').disabled=lock;
  el('send').textContent=index!==null?'Review mode':s.pending?'Cancel pending':s.qty?(left?'Amend paper order':'Entry complete'):'Submit paper order';
  el('review').disabled=!commands.length||lost!==null||index!==null;
  const message=hidden?'Phone offline. Current position and open orders unknown. Showing the last confirmed snapshot.':
    gap(s)?'Exit coverage unconfirmed for '+gap(s)+(gap(s)===1?' contract.':' contracts.')+' The position is verified.':
    s.pending?'Cancel requested. Up to '+left+' more could fill, making the position '+position(s.pos+s.side*left).toLowerCase()+'.':
    left?'If the rest fills, the position becomes '+position(s.pos+s.side*left).toLowerCase()+'.':
    s.pos?'Stop and target cover the same '+s.protected+(s.protected===1?' contract.':' contracts.')+' Only one exit should fill in this simulation.':
    s.qty?'Flat. No orders can reopen this position.':'Submit an order to begin. Your position changes only after a fill.';
  const figures=[[hidden?'Last known position':index!==null?'Replay position':'Net position',position(s.pos)],['Entry filled',s.qty?s.filled+' of '+s.qty:'—'],['Confirmed exits',s.pos?s.protected+' of '+Math.abs(s.pos):'—'],['Realized P&L',usd(s.realized)]];
  el('summary').innerHTML='<div class="figures">'+figures.map(([label,v])=>'<div><span>'+label+'</span><b>'+v+'</b></div>').join('')+'</div><p class="'+(hidden||gap(s)||s.pending?'warn':'')+'">'+message+'</p>';
  controls(s,hidden);
  const row=(name,px,text,side)=>'<div class="ticketrow"><b>'+name+'<small>'+side+'</small></b><span>'+price(px)+'</span><span>'+text+'</span></div>';
  const entrySide=s.side>0?'Buy':'Sell',exitSide=s.side>0?'Sell':'Buy';
  const last=s.fills.at(-1)?.order;
  const status=which=>s.protected?'Working × '+s.protected:gap(s)?'Unconfirmed':!s.filled&&!s.cancelled?'Waiting for fill':last===which?'Filled':s.filled?'Canceled':'Inactive';
  el('orders').innerHTML=!s.qty?'<p class="muted">Your entry and its linked stop and target will appear here.</p>':
    row('Entry',s.limit,s.pending?'Cancel pending':left?left+' working':s.cancelled?s.cancelled+' canceled':'Filled',entrySide+' '+s.qty)+
    row('Stop',levels.stop,status('stop'),exitSide)+row('Target',levels.target,status('target'),exitSide);
  el('timeline').innerHTML=s.events.length?s.events.slice().reverse().map(e=>
    '<div class="event"><small>#'+e.id+' · '+e.source+'</small><span>'+e.text+'</span><small>'+position(e.pos)+' · '+e.open+' entry left</small></div>').join(''):
    '<p class="muted">The history will show the trader’s instructions, venue responses and exit confirmations in sequence.</p>';
  el('persistence').textContent=canSave?'Saved in this tab for reloads. Reset clears this practice session.':'Temporary session. Reloading may discard this exercise.';
}
el('entry').oninput=preview;
el('entry').onsubmit=e=>{e.preventDefault();run({...ticket(),type:commands.length?'amend':'submit'});};
function reset(){
  if(commands.length&&!confirm('Clear this simulated order and its history?'))return;
  commands=[];lost=null;index=null;desk=false;save();el('entry').reset();preview();problem('');render();
}
el('clearBook').onclick=reset;
el('review').onclick=()=>{index=0;el('entry').reset();preview();render();};
el('controls').onclick=e=>{
  const type=e.target.dataset.go;if(!type)return;
  const s=replay(commands);
  if(type==='new')return reset();
  if(type==='offline'){lost=commands.length;desk=false;}
  else if(type==='desk'||type==='phone')desk=type==='desk';
  else if(type==='online'){lost=null;desk=false;}
  else if(type==='prev')index--;
  else if(type==='next')index++;
  else if(type==='done')index=null;
  else if(type==='fill'||type==='late')return run({type,qty:type==='late'?remaining(s):+el('take').value,ticks:s.limit});
  else if(['target','stop','close'].includes(type))return run({type,ticks:type==='close'?s.limit:exits(s)[type]});
  else return run({type});
  save();problem('');
  if(index===0)el('entry').reset();
  syncTicket(replay(commands.slice(0,index??(lost!==null&&!desk?lost:commands.length))));
  render();
};
syncTicket(replay(commands.slice(0,lost!==null&&!desk?lost:commands.length)));render();
})();
