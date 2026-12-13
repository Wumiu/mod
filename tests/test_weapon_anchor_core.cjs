const {test}=require('node:test');
const assert=require('node:assert/strict');
const core=require('../tools/weapon_anchor_core.js');

function plan(groups=335){
  const anchors=core.ANCHORS.map((a,i)=>({oi:a.oi,role:a.role,handle:100+i,layer:i===0?6:0}));
  const cap=core.capacity(groups,16);
  return {family_groups:groups,actors:16,required:cap.required,limits:cap.limits,anchors};
}
function instances(){return core.ANCHORS.map((a,i)=>({oi:a.oi,num:20+i,creation_id:3+i}));}

test('the plan keeps exactly the five private runtime anchors',()=>{
  const p=core.validatePlan(plan());
  assert.equal(p.anchors.length,5);
  assert.deepEqual(p.anchors.map(a=>a.oi),[703,777,778,833,834]);
  assert.equal(core.validatePlan(plan(40)).limits.members,128);
  assert.equal(core.validatePlan(plan(335)).limits.members,512);
});

test('capacity reports default versus expanded and refuses more than the ceiling',()=>{
  assert.deepEqual(core.capacity(40,16).required,{members:40,actors:16,depth:144});
  assert.equal(core.capacity(40,16).expanded,false);
  assert.deepEqual(core.capacity(335,16).limits,{members:512,actors:64,depth:512});
  assert.throws(()=>core.capacity(513,16));
  assert.throws(()=>core.capacity(335,65));
  assert.throws(()=>core.capacity(0,16));
});

test('missing, duplicate or relabelled anchors are rejected',()=>{
  let p=plan();p.anchors.pop();assert.throws(()=>core.validatePlan(p));
  p=plan();p.anchors[1].oi=p.anchors[0].oi;assert.throws(()=>core.validatePlan(p));
  p=plan();p.anchors[0].role='weapon_effect';assert.throws(()=>core.validatePlan(p));
  p=plan();p.anchors[0].handle=-1;assert.throws(()=>core.validatePlan(p));
  p=plan();p.anchors[0].layer=32;assert.throws(()=>core.validatePlan(p));
});

test('a plan cannot claim a wider domain than its family requires',()=>{
  const p=plan(335);p.family_groups=40;p.actors=16;
  assert.throws(()=>core.validatePlan(p),/audited capacity/);
});

test('binding requires one live instance per anchor and keeps a stable order',()=>{
  const bound=core.bindingPlan(plan(),instances());
  assert.deepEqual(bound.map(i=>i.oi),[703,777,778,833,834]);
  assert.deepEqual(bound.map(i=>i.role),core.ANCHORS.map(a=>a.role));
  const missing=instances();missing.pop();
  assert.throws(()=>core.bindingPlan(plan(),missing),/missing/);
  const duplicate=instances();duplicate[1].oi=duplicate[0].oi;
  assert.throws(()=>core.bindingPlan(plan(),duplicate));
  const bad=instances();bad[0].num=-1;assert.throws(()=>core.bindingPlan(plan(),bad));
});

test('cleanup runs in reverse anchor order so dependent hitboxes leave first',()=>{
  const bound=core.bindingPlan(plan(),instances());
  assert.deepEqual(core.cleanupOrder(bound).map(i=>i.oi),[834,833,778,777,703]);
  assert.notEqual(core.cleanupOrder(bound),bound);
});
