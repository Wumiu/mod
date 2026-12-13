const {test}=require('node:test');
const assert=require('node:assert/strict');
const {Ids,candidate,interested,ShortLived}=require('../tools/world_visual_core.js');
test('session IDs survive culling and change on destruction, slot reuse and generation wrap',()=>{
  const ids=new Ids(),a=ids.observe(2,'native-a');assert.equal(ids.observe(2,'native-a'),a);
  assert.ok(ids.observe(2,'native-b')>a);const b=ids.observe(2,'native-b');
  assert.ok(ids.observe(2,'native-b',true)>b);ids.sweep(new Set());assert.equal(ids.slots.size,0);
  assert.ok(ids.observe(2,'native-a')>b);
});
test('world scope includes weapons, enemies and drops without a per-weapon catalog',()=>{
  for(const oi of [1631,781,782,1500])assert.equal(candidate({oi,type:2,layer:6,flags:0,oe_flags:0},6),true);
  assert.equal(candidate({oi:991,type:7,layer:6,flags:0,oe_flags:0},6),true);
  assert.equal(candidate({oi:989,type:3,layer:6,flags:0,oe_flags:0},6),true);
  for(const change of [{oi:937},{type:32},{layer:7},{flags:1},{oe_flags:0x800}])
    assert.equal(candidate({oi:1631,type:2,layer:6,flags:0,oe_flags:0,...change},6),false);
});
test('interest tests object bounds rather than only its hotspot and retain backdrop layers',()=>{
  const model={x:2500,y:100,layer:6,hotspot_x:1000,hotspot_y:0,width:1100,height:10};
  assert.equal(interested(model,{x:1000,y:100},6),true);
  assert.equal(interested({...model,x:5000},{x:1000,y:100},6),false);
  assert.equal(interested({...model,layer:1,x:5000},{x:1000,y:100},6),true);
});
test('a two-frame native effect survives the six-frame snapshot gap and expires from bounded history',()=>{
  const s=new ShortLived();s.observe(10,{id:10,x:20},1);s.observe(10,{id:10,x:25},2);s.observe(10,null,3);
  assert.deepEqual(s.wire(6),[{id:10,x:25,born:1,died:3}]);assert.equal(s.wire(64).length,0);
  assert.equal(s.active.size,0);
});
test('long-lived or never-visible objects are not replayed as short effects and floods remain bounded',()=>{
  const s=new ShortLived();s.observe(1,{id:1},0);assert.equal(s.observe(1,{id:1},6),false);s.forget(1);
  s.observe(2,null,7);assert.equal(s.wire(7).length,0);
  for(let i=0;i<150;i++){s.observe(10+i,{id:10+i},8);s.observe(10+i,null,9);}
  assert.equal(s.wire(10).length,128);assert.equal(s.dropped,22);
});
