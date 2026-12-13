const {test}=require('node:test');
const assert=require('node:assert/strict');
const core=require('../tools/enemy_lifecycle_core.js');

function row(change={}){
  return {entity_id:'enemy:1',oi:781,spawn_generation:0,phase_id:'phase:0',base_maximum:68,
    maximum:136,hp:136,factor:2,x:944,y:767,layer:0,state:'alive',revision:1,
    death_command:null,absorb_command:null,consumed_by:null,...change};
}
function snapshot(rows=[row()],change={}){
  return {schema:core.SCHEMA,world_id:'world',map_id:'map-a',epoch:0,revision:1,
    entities:rows,...change};
}

test('a host snapshot with a scaled living enemy validates',()=>{
  const data=core.validate(snapshot());
  assert.equal(data.entities[0].hp,136);
  assert.equal(data.entities[0].factor,2);
});

test('map, epoch, duplicate identity and stale rows are rejected',()=>{
  assert.throws(()=>core.validate(snapshot(),{map_id:'map-b'}));
  assert.throws(()=>core.validate(snapshot(),{epoch:1}));
  assert.throws(()=>core.validate(snapshot([row(),row()])));
  assert.throws(()=>core.validate(snapshot([row({revision:2})],{revision:1})));
  assert.throws(()=>core.validate(snapshot([row({maximum:135})])));
  assert.throws(()=>core.validate(snapshot([row({state:'dead'})])));
});

test('the mirror emits spawn, death, corpse, absorbed and expire actions in order',()=>{
  const mirror=new core.Mirror('map-a',0);
  let result=mirror.apply(snapshot());
  assert.deepEqual(result.actions.map(a=>a.kind),['spawn']);
  result=mirror.apply(snapshot([row({hp:100,revision:2})],{revision:2}));
  assert.deepEqual(result.actions.map(a=>a.kind),['update']);
  result=mirror.apply(snapshot([row({hp:0,state:'dead',revision:3})],{revision:3}));
  assert.deepEqual(result.actions.map(a=>a.kind),['death']);
  result=mirror.apply(snapshot([row({hp:0,state:'corpse',revision:4})],{revision:4}));
  assert.deepEqual(result.actions.map(a=>a.kind),['corpse']);
  result=mirror.apply(snapshot([row({hp:0,state:'absorbed',consumed_by:'p1',revision:5})],{revision:5}));
  assert.deepEqual(result.actions.map(a=>a.kind),['absorbed']);
  result=mirror.apply(snapshot([row({hp:0,state:'expired',consumed_by:'p1',revision:6})],{revision:6}));
  assert.deepEqual(result.actions.map(a=>a.kind),['expire']);
  assert.equal(result.alive,0);
});

test('the mirror removes an entity that disappears from the host snapshot',()=>{
  const mirror=new core.Mirror('map-a',0);
  mirror.apply(snapshot());
  const result=mirror.apply(snapshot([],{revision:2}));
  assert.equal(result.actions[0].kind,'remove');
  assert.equal(mirror.entities.size,0);
});

test('stale or reordered snapshots are rejected without changing the mirror',()=>{
  const mirror=new core.Mirror('map-a',0);
  mirror.apply(snapshot());
  assert.throws(()=>mirror.apply(snapshot([],{revision:1})));
  assert.throws(()=>mirror.apply(snapshot([],{revision:0})));
  const next=snapshot([row({revision:2})],{revision:2});
  mirror.apply(next);
  assert.throws(()=>mirror.apply(snapshot([row({revision:1})],{revision:1})));
});

test('a row revision cannot go backwards inside a newer snapshot',()=>{
  const mirror=new core.Mirror('map-a',0);
  mirror.apply(snapshot([row({revision:5})],{revision:5}));
  assert.throws(()=>mirror.apply(snapshot([row({revision:4})],{revision:6})));
});

test('hit intents must target the armed set and stay in bounds',()=>{
  const active=new Set(['enemy:1']);
  const good={sequence:1,target:'enemy:1',damage:12.5,weapon:349};
  assert.deepEqual(core.hit(good,active),good);
  for(const change of [{sequence:0},{target:'enemy:2'},{damage:0},{damage:1e9},{weapon:-1}]){
    assert.throws(()=>core.hit({...good,...change},active));
  }
});
