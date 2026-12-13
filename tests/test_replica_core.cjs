const {test}=require('node:test');
const assert=require('node:assert/strict');
const {Buffer}=require('../tools/replica_core.js');
const config={width:19200,height:5120,dat_sha256:'pinned'};
const pose={x:100,y:200,animation:0,direction:16,frame:3,scale_x:1,scale_y:1,angle:0};
function state(revision=0,tick=6){return {revision,data:{frame_resource:9,dat:'pinned',tick,
  visuals:{p1:{...pose},p2:{...pose}},p2_vitals:{hp:287,max_hp:311,dead:false}}};}
test('host poses interpolate without client simulation or extrapolation',()=>{
  const b=new Buffer(config);b.accept(state(),1000);const second=state(1,12);second.data.visuals.p2.x=160;b.accept(second,1100);
  assert.equal(b.render(1100).poses.p2.x,100);assert.equal(b.render(1150).poses.p2.x,130);
  assert.equal(b.render(1300).poses.p2.x,160);assert.equal(b.render(1700).stale,true);
});
test('old snapshots do not move a native replica backwards',()=>{
  const b=new Buffer(config);b.accept(state(1,12),1000);assert.equal(b.accept(state(0,6),1010),false);
  assert.throws(()=>b.accept(state(2,6),1020));assert.equal(b.render(1020).host_tick,12);
});
test('wrong frame or build is rejected before native rendering',()=>{
  for(const changes of [{frame_resource:10},{dat:'other'}]){
    const p=state();Object.assign(p.data,changes);assert.throws(()=>new Buffer(config).accept(p,1000));
  }
});

test('other original regions use their own geometry and reject a snapshot from the previous region',()=>{
  for(const resource of [10,11,12,13,14]){
    const b=new Buffer({...config,width:38400,height:10208,frame_resource:resource});
    const p=state();p.data.frame_resource=resource;p.data.visuals.p2.x=30000;b.accept(p,1000);
    assert.equal(b.render(1000).poses.p2.x,30000);
    assert.throws(()=>b.accept(state(1,12),1100));assert.equal(b.revision,0);
  }
});
test('invalid geometry, animation and health cannot reach native functions',()=>{
  for(const change of [{x:NaN},{x:999999},{animation:-1},{direction:32},{frame:Infinity},{scale_x:0}]){
    const p=state();Object.assign(p.data.visuals.p2,change);assert.throws(()=>new Buffer(config).accept(p,1000));
  }
  const p=state();p.data.p2_vitals.hp=999;assert.throws(()=>new Buffer(config).accept(p,1000));
  for(const vitals of [{hp:0,max_hp:311,dead:false},{hp:1,max_hp:311,dead:true},{hp:1,max_hp:311,dead:'false'}]){
    const bad=state();bad.data.p2_vitals=vitals;assert.throws(()=>new Buffer(config).accept(bad,1000));
  }
});
const appearance={layer:6,z:4,effect:0x10001009,effect_param:0xb9c00000};
function worldState(revision=0,tick=6){
  const p=state(revision,tick);p.data.world={schema:1,entities:[{id:1,oi:1631,hfii:6136,...pose,...appearance}]};return p;
}
test('any native Active template uses the same birth, pose and removal path',()=>{
  const b=new Buffer(config),first=worldState();
  first.data.world.entities.push({id:2,oi:781,hfii:332,...pose,...appearance});b.accept(first,1000);
  const next=worldState(1,12);next.data.world.entities[0].x=160;b.accept(next,1100);
  assert.equal(b.render(1150).world[0].x,130);assert.equal(b.render(1150).world.length,1);
  const empty=state(2,18);empty.data.world={schema:1,entities:[]};b.accept(empty,1200);assert.deepEqual(b.render(1200).world,[]);
});
test('build-295 runtime angles are portable degrees, including fractional rotations',()=>{
  const b=new Buffer(config),p=worldState();p.data.world.entities[0].angle=93.5;b.accept(p,1000);
  assert.equal(b.render(1000).world[0].angle,93.5);
  const bad=worldState(1,12);bad.data.world.entities[0].angle=1119485952;
  assert.throws(()=>b.accept(bad,1100));assert.equal(b.revision,0);
});
test('wrong templates, duplicate identities and native shader pointers reject atomically',()=>{
  const cfg={...config,world_templates:[{oi:1631,hfii:6136}],body:{layer:6}};
  for(const change of [e=>e.oi=781,e=>e.layer=7,e=>{e.effect=13;e.effect_param=0x12345678;},e=>e.id=-1]){
    const p=worldState();Object.values(p.data.visuals).forEach(v=>Object.assign(v,appearance));change(p.data.world.entities[0]);
    const b=new Buffer(cfg);assert.throws(()=>b.accept(p,1000));assert.equal(b.revision,-1);assert.equal(b.frames.length,0);
  }
  const p=worldState();p.data.world.entities.push({...p.data.world.entities[0]});assert.throws(()=>new Buffer(config).accept(p,1000));
  p.data.world.entities=Array.from({length:513},(_,i)=>({...p.data.world.entities[0],id:i+1}));
  assert.throws(()=>new Buffer(config).accept(p,1000));
});
test('custom shaders carry no process-owned parameters and live IDs keep their template',()=>{
  const b=new Buffer(config),p=worldState();p.data.world.entities[0].effect=13;p.data.world.entities[0].effect_param=null;
  b.accept(p,1000);assert.equal(b.render(1000).world[0].effect_param,null);
  const other=worldState(1,12);other.data.world.entities[0].oi=781;assert.throws(()=>b.accept(other,1100));
  assert.equal(b.revision,0);
});
test('short effects appear and disappear on their original sub-snapshot timeline without duplicate instances',()=>{
  const b=new Buffer(config),p=worldState();p.data.world.entities=[];
  const e={id:5,oi:1631,hfii:6136,...pose,...appearance,born:1,died:3};p.data.world.transients=[e];
  b.accept(p,1000);assert.equal(b.render(1000).world.length,0);
  assert.equal(b.render(1025).world.length,1);assert.equal(b.render(1060).world.length,0);
  const next=worldState(1,12);next.data.world.transients=[e];next.data.world.entities[0].id=5;b.accept(next,1100);
  assert.equal(b.render(1100).world.filter(v=>v.id===5).length,1);
});
test('HUD and Boss-bar counters travel in a separate layer channel',()=>{
  const counter={id:10,oi:1018,hfii:222,kind:'counter',x:10,y:20,width:100,height:20,
    box_width:100,box_height:20,minimum:0,maximum:136,minimum_double:0,maximum_double:136,
    value:100,color1:0,color2:0,layer:10,z:1,effect:0,effect_param:0};
  const b=new Buffer(config),p=worldState();p.data.world.entities=[];p.data.world.hud=[counter];
  b.accept(p,1000);assert.equal(b.render(1000).hud[0].maximum,136);assert.equal(b.render(1000).hud[0].layer,10);
  for(const change of [{layer:6},{layer:32},{id:-1},{kind:'bad'}]){
    const q=worldState();q.data.world.entities=[];q.data.world.hud=[{...counter,...change}];
    assert.throws(()=>new Buffer(config).accept(q,1000));
  }
  const many=worldState();many.data.world.hud=Array.from({length:65},(_,i)=>({...counter,id:i+1}));
  assert.throws(()=>new Buffer(config).accept(many,1000));
});
test('invalid effect histories cannot partially advance replica state',()=>{
  for(const change of [{born:4,died:3},{born:1,died:8},{died:7},{id:-1}]){
    const b=new Buffer(config),p=worldState();p.data.world.transients=[{id:5,oi:1631,hfii:6136,...pose,...appearance,born:1,died:3,...change}];
    assert.throws(()=>b.accept(p,1000));assert.equal(b.revision,-1);assert.equal(b.transients.size,0);
  }
});
