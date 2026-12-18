const test = require('node:test');
const assert = require('node:assert/strict');
const create = require('./public_desk.js');
const day='2026-12-16';
const make=()=>create({mandates:{growth:['Growth'],none:['None']},basket:['AAPL','MSFT'],model:[{symbol:'GLD',sleeve:'Gold',weight:1}]});
test('two same-day executions aggregate, and a reload starts over',()=>{
 const s=make(),d=s.read();
 assert.deepEqual([d.positions[0].held,d.positions[0].working,d.positions[0].projected],[125,25,150]);
 s.post({action:'fill',day,order:2,shares:25,price:202});
 assert.equal(d.trades.length,2);assert.equal(d.trades[1].average,200.5);
 assert.equal(d.cash.balances[0].closing,70450);assert.equal(d.positions[0].held,150);
 assert.equal(make().read().positions[0].held,125);
});
test('a pending cancel can fill and a failed fill cannot change cash',()=>{
 const s=make();
 s.post({action:'cancel',order:2,day});
 assert.throws(()=>s.post({action:'fill',day,order:2,shares:25,price:203}));
 assert.equal(s.read().cash.balances[0].closing,75500);
 s.post({action:'fill',day,order:2,shares:5,price:202});
 s.post({action:'ack',order:2,day});
 assert.equal(s.read().positions[0].held,130);assert.equal(s.read().positions[0].working,0);
});
test('replication and import build holdings from fills, bad rows roll back',()=>{
 const s=make();
 for(const mode of ['SAIX','Multi-Strategy','CSV']){
 s.post({action:'create',name:mode,account:'B',day,cash:100000,mode,csv:'external_id,trade_date,sleeve,symbol,quantity\nx,2026-12-15,Core,MSFT,5'});
 }
 assert.equal(s.read().trades.length,6);assert.equal(s.read().funds.length,4);
 assert.throws(()=>s.post({action:'create',name:'bad',account:'B',cash:100000,mode:'CSV',csv:'external_id,trade_date,sleeve,symbol,quantity\nx,2026-12-15,Core,MSFT,5\ny,2026-12-16,Core,MSFT,-7'}));
 assert.equal(s.read().funds.length,4);
});
test('allocations keep independent trades and a common order',()=>{
 const s=make(), legs=[{destination:1,shares:25}];
 for(const account of ['C','D','E'])legs.push({...s.post({action:'destination',portfolio:1,account,strategy:'Core',sub:'Main',cash:20000}),shares:25});
 const {order}=s.post({action:'submit',day,side:'BUY',symbol:'MSFT',allocations:legs,price:405});
 for(const shares of [75,25])s.post({action:'fill',order,day,shares,price:400});
 const trades=s.read().trades.filter(t=>t.order_id===order);
 assert.equal(trades.length,4);assert.ok(trades.every(t=>t.qty===25&&t.fills===2));
});
