const {test} = require('node:test');
const assert = require('node:assert/strict');
const {Ownership, Trigger, identity} = require('../tools/actor_scope_core.js');
function selected(extra={}) {return {groupOffset:100, sameSelectionEvent:true,selectedCount:1,
  live:true,destroying:false,slot:200,generation:17,...extra};}
test('only a verified owned root can route an actor',()=>{
  const owners=new Ownership([100]);owners.add(200,17,'p2');
  assert.equal(owners.selected(selected()),'p2');
  assert.equal(owners.selected(selected({slot:201})),null);
  assert.equal(owners.selected(selected({generation:18})),null);
});
test('world groups and stale or multiple selections do not inherit ownership',()=>{
  const owners=new Ownership([100]);owners.add(200,17,'p2');
  for(const extra of [{groupOffset:101},{sameSelectionEvent:false},{selectedCount:2},{selectedCount:0},
    {live:false},{destroying:true}]) assert.equal(owners.selected(selected(extra)),null);
});
test('removing an old generation does not remove a reused slot',()=>{
  const owners=new Ownership([100]);owners.add(200,17,'p2');owners.add(200,18,'p1');
  owners.remove(200,17);assert.equal(owners.selected(selected()),null);
  assert.equal(owners.selected(selected({generation:18})),'p1');
  assert.throws(()=>owners.add(200,18,'p2'));
});
test('held or repeated attack packets produce one edge and respect the cooldown',()=>{
  const trigger=new Trigger(24);
  assert.equal(trigger.read(true,60),true);
  assert.equal(trigger.read(true,61),false);
  assert.equal(trigger.read(false,62),false);
  assert.equal(trigger.read(true,63),false);
  assert.equal(trigger.read(false,84),false);
  assert.equal(trigger.read(true,85),true);
});
test('malformed native identities and attack clocks are rejected',()=>{
  for(const args of [[-1,1],[32768,1],[1,65536],[1,NaN]])assert.throws(()=>identity(...args));
  const trigger=new Trigger();assert.throws(()=>trigger.read(1,0));assert.throws(()=>trigger.read(true,-1));
});
