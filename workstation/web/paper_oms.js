// A single simulated MES order chain. Prices are integer ticks, money is cents.
// Commands represent trader requests or explicit outcomes from a test venue.
const PaperOMS = (() => {
  'use strict';
  const check = (ok, message) => { if (!ok) throw new Error(message); };
  const price = ticks => (ticks / 4).toFixed(2);
  const direction = n => n > 0 ? 'Buy' : 'Sell';
  const position = n => n === 0 ? 'Flat' : (n > 0 ? 'Long ' : 'Short ') + Math.abs(n);
  const empty = () => ({side:0, qty:0, filled:0, cancelled:0, pending:false,
    pos:0, basis:0, limit:0, stop:0, target:0, protected:0, realized:0, fills:[], events:[]});
  const open = s => s.qty - s.filled - s.cancelled;
  const gap = s => Math.abs(s.pos) - s.protected;
  const cost = (qty, stop) => qty * stop * 125;
  function apply(prev, cmd) {
    const s = {...prev, events:[...prev.events], fills:[...prev.fills]};
    const log = (source, text) => s.events.push({id:s.events.length+1,source,text,
      pos:s.pos, open:open(s), covered:s.protected});
    const fill = (signed, ticks, order) => {
      const id = 'F'+(s.fills.length+1);
      s.fills.push({id,signed,ticks,order});
      s.pos += signed;
      log('Venue · '+id, direction(signed)+' '+Math.abs(signed)+' at '+price(ticks)+' · '+order);
    };
    const tradeable = n => Number.isSafeInteger(n) && n >= 22000 && n <= 26000;
    const entry = n => {
      check(open(s)>0 && Number.isInteger(n) && n>0 && n<=open(s),'Quantity exceeds the unfilled amount.');
      const px=cmd.ticks;
      check(tradeable(px) && px===s.limit,'This exercise fills at the entry limit.');
      s.filled+=n;
      s.basis+=n*px;
      fill(n*s.side,px,'Entry');
    };
    switch(cmd.type){
      case 'submit':
      case 'amend': {
        const {qty,side,limit,stop,target}=cmd;
        const amend=cmd.type==='amend';
        check(amend ? (open(s)>0 && !s.pending && side===s.side) : !s.qty,'This entry cannot be changed.');
        check([1,-1].includes(side) && Number.isInteger(qty) && qty>s.filled && qty<=5,
          'Use 1 to 5 contracts. The amended total must exceed the quantity already filled.');
        check(tradeable(limit),'Use a limit from 5,500 to 6,500 in quarter points.');
        check(limit-side*stop>=22000 && limit-side*stop<=26000 && limit+side*target>=22000 && limit+side*target<=26000,'Both exits must stay inside the exercise price range.');
        check([stop,target].every(n=>Number.isInteger(n)&&n>=1&&n<=80),'Use 1 to 80 ticks for each exit.');
        check(!s.filled || (limit===s.limit && stop===s.stop && target===s.target),
          'Only the total size can change after the first fill.');
        check(cost(qty,stop)<=10000,'The planned stop loss exceeds this exercise’s $100 limit.');
        Object.assign(s,{qty,side,limit,stop,target});
        log('Trader', (amend?'Amend':'Submit')+' · '+direction(side)+' '+qty+' at '+price(limit)+' limit · stop '+stop+' / target '+target+' ticks.');
        log('Venue', 'Accepted · '+open(s)+' working.'); break;
      }
      case 'fill':
        check(!s.pending && !gap(s),'Resolve outstanding reports first.');
        entry(cmd.qty);
        s.protected=Math.abs(s.pos);
        log('Exit service','Stop and target confirmed for '+s.protected+' each.'); break;
      case 'cancel':
        check(open(s)>0 && !s.pending,'No cancellable entry.');
        s.pending=true;
        log('Trader','Cancel requested for '+open(s)+'. The balance can still fill.');break;
      case 'ack':
      case 'late':
        check(s.pending,'No pending cancellation.');
        if(cmd.type==='late') entry(cmd.qty);
        s.pending=false;
        if(open(s)){
          const remaining=open(s);
          s.cancelled+=remaining;
          log('Venue','Cancellation confirmed for '+remaining+'.');
        } else log('Venue','Cancellation rejected. The entry filled first.');
        if(gap(s)) log('Exit service','No exit confirmation for the latest '+gap(s)+'.');
        break;
      case 'sync':
        check(gap(s)>0,'No missing exit confirmations.');
        s.protected=Math.abs(s.pos);
        log('Exit service','Updated stop and target confirmed for '+s.protected+' each.');break;
      case 'stop':
      case 'target':
      case 'close': {
        check(!open(s) && s.pos && !gap(s),'Resolve the entry and exit confirmations first.');
        const qty=Math.abs(s.pos), ticks=cmd.ticks, levels=exits(s);
        check(tradeable(ticks),'Price outside the exercise range.');
        check(cmd.type!=='close' || ticks===s.limit,'The simulated close uses the entry price.');
        if(cmd.type==='stop')check((ticks-levels.stop)*s.side<=0,'Stop price has not been reached.');
        if(cmd.type==='target')check((ticks-levels.target)*s.side>=0,'Target price has not been reached.');
        if(cmd.type==='close') log('Trader','Close requested for '+qty+'.');
        s.protected=0;
        if(cmd.type==='close')log('Exit service','Both exits canceled before the closing fill.');
        s.realized=(ticks*qty-s.basis)*s.side*125;
        fill(-s.pos,ticks,cmd.type);
        if(cmd.type!=='close')log('Exit service','Paired exit cancellation confirmed.');
        break;
      }
      default: throw new Error('Unknown paper instruction.');
    }
    check(s.pos===s.fills.reduce((n,f)=>n+f.signed,0) && open(s)>=0 && gap(s)>=0,'Reconciliation failed.');
    return s;
  }
  function exits(s){
    const mid=s.filled ? s.basis/s.filled : s.limit;
    return {stop:Math.round(mid-s.side*s.stop),target:Math.round(mid+s.side*s.target)};
  }
  function replay(commands){return commands.reduce(apply,empty());}
  return {empty,apply,open,gap,cost,position,price,exits,replay};
})();
if(typeof module!=='undefined')module.exports=PaperOMS;
