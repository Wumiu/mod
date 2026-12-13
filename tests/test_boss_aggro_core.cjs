const test=require('node:test');
const assert=require('node:assert/strict');
const BossAggroCore=require('../tools/boss_aggro_core.js');

const ARENA={min_x:1120,max_x:2016,min_y:400,max_y:1150};
const BOSS=(over={})=>({id:'dynamic:boss:reaper:native:13136:3232450:0',boss_id:'reaper',x:1500,y:700,hp:10000,in_attack:false,arena:ARENA,...over});

test('BossAggroCore picks closer living player initially and refuses ping-pong within hysteresis / minLock',()=>{
 const aggro=BossAggroCore.create({minLockTicks:120});
 const host={alive:true,x:1450,y:700}; // 50px away
 const client={alive:true,same_resource:true,x:1650,y:700}; // 150px away
 let d=aggro.step(BOSS(),host,client);
 assert.equal(d.target,'host');
 assert.equal(d.mode,1);

 // Client steps slightly closer (45px vs 50px) -> must NOT flip during minLockTicks or within 18% hysteresis:
 for(let i=0;i<150;i++){
  d=aggro.step(BOSS(),{alive:true,x:1450,y:700},{alive:true,same_resource:true,x:1545,y:700});
  assert.equal(d.target,'host','no ping-pong when distances are nearly equal');
 }
});

test('BossAggroCore never flips target mid-attack unless locked player dies or leaves arena',()=>{
 const aggro=BossAggroCore.create({minLockTicks:10,burstLockTicks:5});
 const host={alive:true,x:1480,y:700};
 const client={alive:true,same_resource:true,x:1900,y:700};
 assert.equal(aggro.step(BOSS(),host,client).target,'host');

 // Let minLock expire while neutral:
 for(let i=0;i<15;i++)aggro.step(BOSS(),host,client);

 // Boss starts an attack (in_attack=true). Client runs into Boss face and deals huge damage:
 aggro.recordDamage(BOSS().id,'client',1500);
 for(let i=0;i<40;i++){
  const d=aggro.step(BOSS({in_attack:true}),{alive:true,x:1900,y:700},{alive:true,same_resource:true,x:1510,y:700});
  assert.equal(d.target,'host','must hold target steady through the active attack');
 }

 // The moment the attack finishes (in_attack=false), Boss cleanly switches to Client:
 const switched=aggro.step(BOSS({in_attack:false}),{alive:true,x:1900,y:700},{alive:true,same_resource:true,x:1510,y:700});
 assert.equal(switched.target,'client');
 assert.equal(switched.mode,2);
});

test('BossAggroCore hard overrides immediately on host down, client down, or leaving arena even mid-attack',()=>{
 const aggro=BossAggroCore.create();
 const boss=BOSS({in_attack:true});
 const host={alive:true,x:1480,y:700};
 const client={alive:true,same_resource:true,x:1650,y:700};
 assert.equal(aggro.step(boss,host,client).target,'host');

 // Host dies mid-attack -> instant switch to living client:
 let d=aggro.step(boss,{alive:false,x:1480,y:700},client);
 assert.equal(d.target,'client');
 assert.equal(d.mode,2);
 assert.equal(d.reason,'host_down');

 // Client leaves Boss arena while Host is revived inside arena -> instant switch back to Host:
 d=aggro.step(boss,host,{alive:true,same_resource:true,x:3500,y:700});
 assert.equal(d.target,'host');
 assert.equal(d.mode,1);
 assert.equal(d.reason,'client_outside_arena');

 // Client disconnects / changes map -> stays locked on Host:
 d=aggro.step(boss,host,{alive:true,same_resource:false,x:1500,y:700});
 assert.equal(d.target,'host');
 assert.equal(d.reason,'client_unavailable');
});

test('BossAggroCore burst damage pulls aggro early and anti-tunneling rotates when both players stay alive',()=>{
 const aggro=BossAggroCore.create({minLockTicks:180,burstLockTicks:60,softHoldTicks:100});
 const host={alive:true,x:1450,y:700};
 const client={alive:true,same_resource:true,x:1750,y:700};
 assert.equal(aggro.step(BOSS(),host,client).target,'host');

 // Wait past burstLockTicks (60), then Client lands massive burst damage -> breaks aggro before minLockTicks (180):
 for(let i=0;i<65;i++)aggro.step(BOSS(),host,client);
 aggro.recordDamage(BOSS().id,'client',900);
 const pulled=aggro.step(BOSS(),host,client);
 assert.equal(pulled.target,'client');
 assert.equal(pulled.reason,'burst_threat');

 // Now hold steady with zero damage from either side: after minLock + softHoldTicks, anti-tunneling rotates back to Host:
 let rotated=false;
 for(let i=0;i<500;i++){
  const d=aggro.step(BOSS(),{alive:true,x:1550,y:700},{alive:true,same_resource:true,x:1550,y:700});
  if(d.target==='host'){rotated=true;break;}
 }
 assert.equal(rotated,true,'anti-tunneling rotates aggro so Boss does not tunnel one player indefinitely');

 // Prune removes defeated Boss so a rematch starts fresh:
 aggro.prune(new Set());
 assert.equal(aggro.summary().tracked,0);
 assert.equal(aggro.step(null,host,client).mode,0);
});
