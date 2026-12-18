// Isolated website simulator. No API, private ledger, browser persistence or outbound requests.
function createPublicDesk({mandates, basket, model}) {
  const dates = ['01','02','03','04','07','08','09','10','11','14','15','16'].map(x=>'2026-12-'+x);
  const prices = {AAPL:202, MSFT:400, JPM:200, XLK:125, GLD:250, VTI:400, SPY:600, TLT:90, LQD:105};
  const tickers = new Set([...Object.keys(prices), ...basket, ...model.map(x=>x.symbol)]);
  for(const t of tickers) prices[t] ??= 45 + t.charCodeAt(0) + t.length * 12;
  const book = {mandates, prices: dates.flatMap(session=>Object.entries(prices).map(([symbol,mark])=>({session, symbol,mark}))),
    routes:[], positions:[], tickets:[], trades:[], ideas:[], events:[], executions:[], funds:[], cash:{balances:[],activity:[]}};
  const check = (ok,txt)=>{ if(!ok) throw Error(txt); };
  const num = v => { const a=Number(v); check(Number.isFinite(a)&&a>0&&a<=1e8,'Enter a positive value up to 100 million.'); return a; };
  function cents(v) {
    const exact=num(v)*100, rounded=Math.round(exact);
    check(Math.abs(exact-rounded)<0.00001, 'Use at most two decimals in this simulation.');
    return rounded;
  }
  const label = s=>{const t=String(s||'').trim();check(t.length && t.length<=70,'Enter a name of up to 70 characters.');return t;};
  const route=id=>book.routes.find(r=>r.id===+id);
  const acct=id=>book.cash.balances.find(a=>a.account_id===route(id).account_id);
  const latest=day=>check(dates.includes(day),'Choose an available simulation date.');
  function movement(a,day,amount,kind,source) {
    a.closing=(Math.round(a.closing*100)+amount)/100;
    const booking_id=book.cash.activity.length+1;
    book.cash.activity.push({date:day,account_id:a.account_id,booking_id,external_id:source,kind,amount:amount/100,balance:a.closing});
    return booking_id;
  }
  function destination(pid,account,strategy,sub,cash,existing=false){
    const f=book.funds.find(f=>f.portfolio_id===pid);
    const prior=book.routes.find(r=>r.portfolio_id===pid&&r.account===account&&r.strategy===strategy&&r.sub_strategy===sub);
    if(prior){check(existing,'This allocation already exists.');return prior.id;}
    let a=book.cash.balances.find(x=>x.portfolio_id===pid&&x.account===account);
    if(!a){
      a={account,portfolio_id:pid,account_id:book.cash.balances.length+1,closing:0,date:f.day};
      book.cash.balances.push(a);
      movement(a,f.day,cents(cash),'Funding','Opening');
    }
    const id=book.routes.length+1;
    book.routes.push({id,portfolio_id:pid,portfolio:f.name,account,strategy,sub_strategy:sub,account_id:a.account_id});
    return id;
  }
  function pos(destination,symbol){
    let p=book.positions.find(r=>r.destination===destination&&r.symbol===symbol);
    if(!p){
      p={symbol,destination,held:0,lots:[],basis:0,realized:0,mark:prices[symbol],working:0};
      book.positions.push(p);
    }
    return p;
  }
  function update(){
    for(const p of book.positions){
      p.held=p.lots.reduce((s,l)=>s+l.qty,0);
      p.basis=p.lots.reduce((s,l)=>s+Math.round(l.basis*100),0)/100;
      p.working=book.tickets.filter(t=>t.symbol===p.symbol).reduce((s,t)=>s+t.side*(t.legs.find(l=>l.destination===p.destination)?.leaves||0),0);
      p.projected=p.held+p.working;
      p.value=p.held*p.mark;p.unrealized=p.value-p.basis;
    }
  }
  function submit(b,source='Paper OMS'){
    latest(b.day);
    check(tickers.has(b.symbol),'Choose a supported ticker.');
    const side=b.side==='BUY'?1:-1, limit=cents(b.price), seen=new Set();
    check(b.allocations.length>0&&b.allocations.length<=32,'Use 1 to 32 allocations.');
    const legs=b.allocations.map(l=>{
      const d=+l.destination, shares=num(l.shares);
      check(!seen.has(d)&&route(d),'Use each destination once.');seen.add(d);
      check(Number.isInteger(shares)&&shares<=1000000,'Enter whole shares up to one million.');
      const a=acct(d);check(b.day>=a.date,'Choose a date on or after '+a.date+'.'); a.date=b.day;
      const p=pos(d,b.symbol);
      const reserved=book.tickets.filter(t=>t.side===-1&&t.symbol===b.symbol).reduce((s,t)=>s+(t.legs.find(x=>x.destination===d)?.leaves||0),0);
      if(side<0)check(p.held-reserved>=shares,'The sale exceeds available shares after working orders.');
      return {destination:d,shares,filled:0,leaves:shares};
    }).sort((a,b)=>a.destination-b.destination);
    const t={id:book.tickets.length+1,session:b.day,symbol:b.symbol,side,limit_px:limit/100,legs,source,filled:0,status:'Working',leaves:legs.reduce((s,l)=>s+l.shares,0)};
    book.tickets.unshift(t);
    for(const a of new Set(legs.map(l=>acct(l.destination)))){
      const reserved=book.tickets.filter(t=>t.side===1).reduce((sum,t)=>sum+Math.round(t.limit_px*100)*t.legs.reduce((s,l)=>s+(acct(l.destination)===a?l.leaves:0),0),0);
      check(reserved<=Math.round(a.closing*100),'Insufficient cash after reserving open orders.');
    }
    update();return t.id;
  }
  function fill(t,d,qty,price,day,eid){
    const p=pos(d,t.symbol), a=acct(d);
    let trade=book.trades.find(x=>x.order_id===t.id&&x.destination===d&&x.session===day);
    if(!trade){
      trade={trade_id:book.trades.length+1,session:day,destination:d,order_id:t.id,symbol:t.symbol,qty:0,gross:0,fills:0,source:t.source};
      book.trades.push(trade);
    }
    trade.fills++;trade.qty+=qty*t.side;trade.gross+=qty*price;
    trade.average=trade.gross/Math.abs(trade.qty)/100;
    if(t.side>0){
      let lot=p.lots.find(l=>l.trade===trade.trade_id);
      if(!lot){lot={trade:trade.trade_id,qty:0,basis:0};p.lots.push(lot);}
      lot.qty+=qty;lot.basis=(Math.round(lot.basis*100)+qty*price)/100;
    }else{
      let left=qty;
      while(left){
        const l=p.lots[0];check(l,'Cannot sell more than you hold.');
        const count=Math.min(left,l.qty),cost=Math.round(l.basis*100*count/l.qty);
        p.realized+=(price*count-cost)/100;l.basis=(Math.round(l.basis*100)-cost)/100;l.qty-=count;left-=count;
        if(!l.qty)p.lots.shift();
      }
    }
    const amount=-t.side*qty*price;
    const booking_id=movement(a,day,amount,t.side===1?'Purchase':'Sale','O'+t.id+' / E'+eid);
    book.executions.push({execution:eid,trade_id:trade.trade_id,booking_id,symbol:t.symbol,signed_quantity:qty*t.side,price:price/100,principal:amount/100});
  }
  function event(b){
    const t=book.tickets.find(t=>t.id===+b.order);
    check(t?.leaves,'This order is closed.');latest(b.day);
    for(const l of t.legs){const a=acct(l.destination);check(b.day>=a.date,'Choose a date on or after '+a.date+'.');a.date=b.day;}
    const e={ticket:t.id,session:b.day,id:book.events.length+1,kind:b.action};
    const pending=t.status==='Cancel pending';
    if(b.action==='cancel'){check(!pending,'Cancel already requested.');t.status='Cancel pending';}
    else if(b.action==='ack'){
      check(pending,'Request cancellation first.');t.status='Canceled';t.leaves=0;t.legs.forEach(l=>l.leaves=0);
    }else{
      const n=num(b.shares),price=cents(b.price);
      check(Number.isInteger(n)&&n<=t.leaves,'Check the remaining quantity.');
      check(t.side*(price-Math.round(100*t.limit_px))<=0,'Fill price is outside the order limit.');
      e.qty=n;e.px=price/100;
      const size=t.filled+t.leaves;
      const sizes=t.legs.map(l=>n===t.leaves?l.leaves:0);
      if(n!==t.leaves){
        if(t.legs.length===1)sizes[0]=n;
        else for(let k=t.filled+1;k<=t.filled+n;k++){
          let j=0,max=-Infinity;
          t.legs.forEach((l,i)=>{const gap=k*l.shares-size*(l.filled+sizes[i]);if(gap>max){j=i;max=gap;}});
          sizes[j]++;
        }
      }
      sizes.forEach((q,i)=>{if(q){const l=t.legs[i];l.filled+=q;l.leaves-=q;fill(t,l.destination,q,price,b.day,e.id);}});
      t.filled+=n;t.leaves-=n;t.status=t.leaves?(pending?'Cancel pending':'Partial'):'Filled';
    }
    book.events.push(e);update();return t.id;
  }
  function create(b){
    const name=label(b.name),account=label(b.account),cash=cents(b.cash),rows=[];
    check(!book.funds.some(f=>f.name===name),'Choose another portfolio name.');
    if(b.mode==='CSV'){
      const lines=b.csv.trim().replace(/^\uFEFF/,'').split(/\r?\n/);
      check(lines.shift()==='external_id,trade_date,sleeve,symbol,quantity'&&lines.length>0&&lines.length<=250,'Use the sample header and 1–250 simple CSV rows.');
      const ids=new Set();
      for(const line of lines){
        const parts=line.split(',').map(x=>x.trim()),[id,day,sleeve,sym,n]=parts;
        check(parts.length===5&&id&&!ids.has(id)&&/^-?\d+$/.test(n)&&tickers.has(sym),'Check the ID, ticker and signed shares in each CSV row.');
        ids.add(id);rows.push([day,label(sleeve),sym,+n]);
      }
      rows.sort((a,b)=>a[0].localeCompare(b[0]));b.day=rows[0][0];
    }else if(b.mode!=='Blank'){
      const assets=b.mode==='SAIX'?basket.map(symbol=>({symbol,sleeve:'Index',weight:prices[symbol]})):model;
      const sum=assets.reduce((s,a)=>s+a.weight,0);
      for(const item of assets){
        const q=Math.floor(cash/100*(item.weight/sum)/prices[item.symbol]);
        check(q>0,'Increase funding to purchase at least one share of each holding.');
        rows.push([b.day,item.sleeve,item.symbol,q]);
      }
    }
    latest(b.day);
    const portfolio=book.funds.length+1;
    book.funds.push({name,portfolio_id:portfolio,day:b.day,origin:b.mode,mandate:book.mandates[b.mandate||'none'].join(' · ')});
    const add=s=>destination(portfolio,account,s,'Main',b.cash,true);
    const target=add(rows[0]?.[1]||'Core');
    for(const [day,sleeve,symbol,n] of rows){
      const price=prices[symbol],shares=Math.abs(n);
      const order=submit({day,symbol,price,side:n>0?'BUY':'SELL',allocations:[{destination:add(sleeve),shares}]},b.mode);
      event({action:'fill',day,order,shares,price});
    }
    return {portfolio,destination:target};
  }
  const day=dates.at(-1);
  const opening=create({name:'US Equity',account:'B',cash:100000,mode:'Blank',day,mandate:'growth'});
  for(const [n,q,limit,price] of [[50,50,190,190],[100,75,202,200]]){
    const order=submit({day,symbol:'AAPL',side:'BUY',price:limit,allocations:[{destination:opening.destination,shares:n}]});
    event({day,order,action:'fill',price,shares:q});
  }
  return {
    read:()=>book,
    post(b){
      const before=structuredClone(book);
      try {
        if(b.action==='create')return create(b);
        if(b.action==='destination')return {destination:destination(+b.portfolio,label(b.account),label(b.strategy),label(b.sub),b.cash)};
        if(b.action==='submit')return {order:submit(b)};
        return {order:event(b)};
      } catch(err){Object.assign(book,before);throw err;}
    }
  };
}
if(typeof module!=='undefined')module.exports=createPublicDesk;
