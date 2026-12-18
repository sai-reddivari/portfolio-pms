// Run with node --test workstation/web/paper_oms_test.js
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {replay,open,gap,apply,empty,exits}=require('./paper_oms.js');
const order={type:'submit',qty:3,limit:24000,stop:8,target:16,side:1};
const fill={type:'fill',qty:2,ticks:24000};
const pending=[order,fill,{type:'cancel'}];
const late=[...pending,{type:'late',ticks:24000,qty:1}];
test('sending an order and requesting cancellation do not change the filled position',()=>{
  assert.equal(replay([order]).pos,0);
  const s=replay(pending);
  assert.equal(s.pos,2);assert.equal(open(s),1);assert.equal(s.protected,2);
  const r=apply(s,{type:'ack'});
  assert.equal(r.pos,2);assert.equal(r.cancelled,1);assert.equal(open(r),0);
  assert.throws(()=>apply(r,fill));
  assert.deepEqual(s,replay(pending));
});
test('a late fill can be confirmed before its linked exits',()=>{
  const s=replay(late);
  assert.equal(s.pos,3);assert.equal(s.protected,2);assert.equal(gap(s),1);
  assert.throws(()=>apply(s,{type:'stop',ticks:23992}));
  const t=apply(s,{type:'sync'});
  assert.equal(gap(t),0);assert.equal(t.pos,3);
  const closed=apply(t,{type:'stop',ticks:23992});
  assert.equal(closed.realized,-3000);assert.equal(closed.pos,0);
  assert.throws(()=>apply(closed,{type:'target',ticks:24016}));
  assert.deepEqual(s,replay(late));
});
test('amend checks, bounded size, quarter ticks, oversize fills and duplicate requests',()=>{
  for(const bad of [{qty:6},{qty:2.5},{limit:24000.1},{stop:80},{side:0}])
    assert.throws(()=>apply(empty(),{...order,...bad}));
  assert.throws(()=>replay([order,order]));
  assert.throws(()=>replay([order,{...fill,qty:4}]));
  const amended={...order,type:'amend',qty:4};
  assert.equal(open(replay([order,fill,amended])),2);
  assert.throws(()=>replay([order,fill,{...amended,qty:1}]));
  assert.throws(()=>replay([...pending,amended]));
  assert.throws(()=>replay([...pending,{type:'cancel'}]));
});
test('short target and closing after a partially filled entry',()=>{
  const s=replay([{...order,side:-1},fill,{type:'cancel'},{type:'ack'}]);
  assert.equal(s.pos,-2);assert.deepEqual(exits(s),{stop:24008,target:23984});
  assert.equal(apply(s,{type:'target',ticks:23984}).realized,4000);
  assert.equal(apply(s,{type:'close',ticks:24000}).pos,0);
});
test('no fill before a successful cancel leaves a flat account',()=>{
 const s=replay([order,{type:'cancel'},{type:'ack'}]);
 assert.equal(s.pos,0);assert.equal(s.protected,0);assert.equal(open(s),0);
});
