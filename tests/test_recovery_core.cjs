const {test}=require('node:test'),assert=require('node:assert/strict');
const {Recovery}=require('../tools/recovery_core.js');
const patient={x:100,y:200},helper={x:140,y:200,hp:311};

test('a downed teammate needs three uninterrupted seconds and revives with one quarter HP plus immunity',()=>{
  const r=new Recovery();for(let tick=0;tick<179;tick++)assert.equal(r.step(tick,true,patient,helper),false);
  assert.equal(r.step(179,true,patient,helper),true);assert.equal(r.restored(179,311),78);
  assert.equal(r.canTakeDamage(298),false);assert.equal(r.canTakeDamage(299),true);
  assert.equal(r.snapshot(179).revives,1);assert.equal(r.snapshot(179).revive_progress,0);
});

test('damage, departure, a dead helper or skipped simulation ticks interrupt a revival',()=>{
  for(const change of [{x:300},{hp:0},{hp:310}]){
    const r=new Recovery(3);r.step(0,true,patient,helper);r.step(1,true,patient,helper);
    assert.equal(r.step(2,true,patient,{...helper,...change}),false);assert.equal(r.progress,0);
  }
  const r=new Recovery(3);r.step(0,true,patient,helper);r.step(2,true,patient,helper);assert.equal(r.progress,0);
  assert.throws(()=>r.step(2,true,patient,helper));
});

test('slow continuous movement cannot bypass the stationary rescue requirement',()=>{
  const r=new Recovery(180);
  for(let tick=0;tick<200;tick++)assert.equal(r.step(tick,true,patient,{...helper,x:140+(tick%20)}),false);
});

test('a statue gives full health and immunity without inventing a second enemy reset',()=>{
  const r=new Recovery();assert.equal(r.restored(100,311,true),311);
  assert.equal(r.snapshot(100).invulnerable_ticks,120);
  for(let tick=101;tick<300;tick++)assert.equal(r.step(tick,false,patient,helper),false);
});

test('invalid recovery state cannot request a native life action',()=>{
  assert.throws(()=>new Recovery(0));const r=new Recovery();
  for(const value of [0,NaN,Infinity,10000001])assert.throws(()=>r.restored(0,value));
  assert.throws(()=>r.step(0,true,{x:NaN,y:0},helper));
});
