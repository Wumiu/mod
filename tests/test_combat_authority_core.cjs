const {test}=require('node:test'),assert=require('node:assert/strict');
const {entityId,Encounter,Authority,SCHEMA}=require('../tools/combat_authority_core.js');

const DAT='2dff5608144a3cd95f454c865243a55931e8fc3a790792931f5473656858d4f2';
const mk=(origin,ordinal)=>entityId({dat:DAT,resource:9,origin,ordinal});
const A=mk('placement:1808'),B=mk('spawn:2205024:12016');

test('entity identity is stable, bounded and rejects addresses/templates',()=>{
  assert.equal(A,'2dff5608144a3cd9/r9/placement:1808');
  assert.equal(entityId({dat:DAT,resource:9,origin:'placement:1808'}),
               entityId({dat:DAT,resource:9,origin:'placement:1808'}));
  assert.notEqual(A,mk('placement:1804'));
  assert.notEqual(A,entityId({dat:DAT,resource:10,origin:'placement:1808'}));
  for(const bad of [{dat:'short',resource:9,origin:'x'},{dat:DAT,resource:-1,origin:'x'},
      {dat:DAT,resource:9,origin:''},{dat:DAT,resource:9,origin:'x',ordinal:-1},
      {dat:DAT,resource:9,origin:'x'.repeat(200)},null])
    assert.throws(()=>entityId(bad));
});

test('the encounter refuses to stack our scale on the native G19 doubling',()=>{
  assert.throws(()=>new Encounter(1,2,true),/refuse to stack/);
  assert.equal(new Encounter(1,1,true).durabilityScale,1);
  assert.equal(new Encounter(1,2,false).durabilityScale,2);
  for(const bad of [[-1,2,false],[1,0,false],[1,17,false],[1.5,2,false],[1,2,'yes']])
    assert.throws(()=>new Encounter(...bad));
});

test('halving damage at settlement doubles effective durability without touching stored HP',()=>{
  const auth=new Authority(new Encounter(7,2,false));
  auth.bind(A,68);
  // Original single-player kill: 68 -> 42 -> 16 -> -10 with three 26-damage hits.
  const solo=new Authority(new Encounter(7,1,false));
  solo.bind(A,68);
  let seq=0,kills=0;
  for(let i=0;i<10;i++){
    const r=solo.proposeHit({id:A,player:0,sequence:++seq,damage:26});
    if(r.killed){kills=seq;break}
  }
  assert.equal(kills,3);
  seq=0;let coopKills=0;
  for(let i=0;i<12;i++){
    const r=auth.proposeHit({id:A,player:0,sequence:++seq,damage:26});
    if(r.killed){coopKills=seq;break}
  }
  assert.equal(coopKills,6);                 // exactly twice the solo hits
  assert.equal(auth.entities.get(A).baseHp,68);  // stored HP was never doubled
  assert.equal(auth.entities.get(A).hp,0);
});

test('hits from both players accumulate on one authoritative entity',()=>{
  const auth=new Authority(new Encounter(1,2,false));
  auth.bind(A,100);
  const r1=auth.proposeHit({id:A,player:0,sequence:1,damage:40});
  const r2=auth.proposeHit({id:A,player:1,sequence:1,damage:40});
  assert.equal(r1.after,80);assert.equal(r2.after,60);
  assert.deepEqual(auth.entities.get(A).sequence,{0:1,1:1});
  assert.equal(auth.summary().settledHits,2);
});

test('replayed and out-of-order intents cannot double-apply damage',()=>{
  const auth=new Authority(new Encounter(1,2,false));
  auth.bind(A,100);
  auth.proposeHit({id:A,player:0,sequence:1,damage:20});
  const dup=auth.proposeHit({id:A,player:0,sequence:1,damage:20});
  assert.equal(dup.duplicate,true);
  assert.equal(auth.entities.get(A).hp,90);
  assert.equal(auth.summary().duplicates,1);
  assert.throws(()=>auth.proposeHit({id:A,player:0,sequence:5,damage:20}),/sequence gap/);
  assert.throws(()=>auth.proposeHit({id:mk('placement:9999'),player:0,sequence:1,damage:1}),/unbound/);
  assert.throws(()=>auth.proposeHit({id:A,player:9,sequence:2,damage:1}),/player slot/);
  assert.throws(()=>auth.proposeHit({id:A,player:0,sequence:2,damage:-1}),/damage out of range/);
  assert.throws(()=>auth.proposeHit({id:A,player:0,sequence:2,damage:1e9}),/damage out of range/);
});

test('an enemy dies once and later hits are ignored, not re-applied',()=>{
  const auth=new Authority(new Encounter(1,1,false));
  auth.bind(A,10);
  const kill=auth.proposeHit({id:A,player:0,sequence:1,damage:25});
  assert.equal(kill.killed,true);assert.equal(auth.entities.get(A).state,'dead');
  const after=auth.proposeHit({id:A,player:1,sequence:1,damage:25});
  assert.equal(after.ignored_not_alive,true);
  assert.equal(auth.entities.get(A).hp,0);
  assert.equal(auth.entities.get(A).state,'dead');
});

test('corpse consumption is exactly-once and a simultaneous second absorber loses the race',()=>{
  const auth=new Authority(new Encounter(1,1,false));
  auth.bind(A,10);auth.proposeHit({id:A,player:0,sequence:1,damage:10});
  auth.toCorpse(A);
  const first=auth.consumeCorpse(A,0);
  assert.equal(first.granted,true);assert.equal(first.race,false);
  const second=auth.consumeCorpse(A,1);          // same frame, other player
  assert.equal(second.granted,false);assert.equal(second.race,true);assert.equal(second.owner,0);
  const replay=auth.consumeCorpse(A,0);          // network replay by the winner
  assert.equal(replay.granted,true);assert.equal(replay.race,false);
  assert.equal(auth.entities.get(A).state,'absorbed');
  assert.equal(auth.consumeCorpse(A,1).owner,0);
  assert.throws(()=>auth.toCorpse(A),/only a dead entity/);
});

test('a unique reward can be granted to both players once each but never twice',()=>{
  const auth=new Authority(new Encounter(1,1,false));
  assert.equal(auth.grant('chest:r9:handle:5676',0).granted,true);
  assert.equal(auth.grant('chest:r9:handle:5676',1).granted,true);
  assert.equal(auth.grant('chest:r9:handle:5676',0).granted,false);
  assert.equal(auth.grant('chest:r9:handle:5676',1).duplicate,true);
  assert.equal(auth.summary().grants,2);
  assert.throws(()=>auth.grant('',0));assert.throws(()=>auth.grant('k',9));
});

test('scripted transitions bypass the damage scale so phase resets stay original',()=>{
  const auth=new Authority(new Encounter(1,2,false));
  auth.bind(A,1200);
  auth.proposeHit({id:A,player:0,sequence:1,damage:100});
  assert.equal(auth.entities.get(A).hp,1150);
  auth.setState(A,1200,'alive','phase2');        // boss phase reset, absolute
  assert.equal(auth.entities.get(A).hp,1200);
  auth.setState(A,0,'dead','scripted_kill');     // scripted kill is not doubled
  assert.equal(auth.entities.get(A).state,'dead');
  assert.throws(()=>auth.setState(A,5,'bogus'));
  assert.throws(()=>auth.setState(A,NaN,'alive'));
});

test('a reconnect restores health exactly, with no rollback and no second doubling',()=>{
  const auth=new Authority(new Encounter(3,2,false));
  auth.bind(A,100);auth.bind(B,60);
  auth.proposeHit({id:A,player:0,sequence:1,damage:40});
  auth.proposeHit({id:B,player:1,sequence:1,damage:30});
  const snap=auth.snapshot();
  assert.equal(snap.schema,SCHEMA);
  const restored=new Authority(new Encounter(3,2,false));
  restored.restore(snap);
  assert.equal(restored.entities.get(A).hp,80);
  assert.equal(restored.entities.get(B).hp,45);
  assert.equal(restored.entities.get(A).sequence[0],1);
  // The same intent replayed after a reconnect is still deduplicated.
  assert.equal(restored.proposeHit({id:A,player:0,sequence:1,damage:40}).duplicate,true);
  assert.equal(restored.entities.get(A).hp,80);
  assert.throws(()=>new Authority(new Encounter(4,2,false)).restore(snap),/another encounter epoch/);
  assert.throws(()=>new Authority(new Encounter(3,4,false)).restore(snap),/different durability scale/);
  assert.throws(()=>restored.restore(Object.assign({},snap,{schema:'other'})),/schema differs/);
});

test('rebinding a live entity never silently resets its authoritative health',()=>{
  const auth=new Authority(new Encounter(1,2,false));
  auth.bind(A,100);auth.proposeHit({id:A,player:0,sequence:1,damage:20});
  assert.equal(auth.bind(A,100).hp,90);                 // plain re-observation is a no-op
  assert.throws(()=>auth.bind(A,100,{hp:100}),/silently overwrite/);
  assert.equal(auth.bind(A,100,{rebind:true,hp:100}).hp,90);
  const small=new Authority(new Encounter(1,2,false),{maxEntities:1});
  small.bind(A,10);assert.throws(()=>small.bind(B,10),/bound exceeded/);
});

test('a late joiner receives the consumed-corpses ledger so rewards are not re-granted',()=>{
  const auth=new Authority(new Encounter(1,1,false));
  auth.bind(A,10);auth.proposeHit({id:A,player:0,sequence:1,damage:10});
  auth.toCorpse(A);auth.consumeCorpse(A,0);auth.grant('skill:351',0);auth.grant('skill:351',1);
  const late=new Authority(new Encounter(1,1,false));
  late.restore(auth.snapshot());
  assert.equal(late.consumeCorpse(A,1).granted,false);
  assert.equal(late.grant('skill:351',0).duplicate,true);
  assert.equal(late.grant('skill:351',1).duplicate,true);
  assert.equal(late.entities.get(A).state,'absorbed');
  assert.equal(late.expire(A).state,'absorbed');
});

test('expiry is terminal and summary reports the state census',()=>{
  const auth=new Authority(new Encounter(1,2,false));
  auth.bind(A,10);auth.bind(B,10);
  auth.proposeHit({id:A,player:0,sequence:1,damage:20});   // scale 2 -> 10 applied -> dead
  auth.expire(B);
  assert.equal(auth.expire(B).state,'expired');
  const s=auth.summary();
  assert.deepEqual(s.byState,{dead:1,expired:1});
  assert.equal(s.epoch,1);assert.equal(s.durabilityScale,2);
  assert.equal(s.entities,2);
});

test('death can be disabled for a nonlethal diagnostic run',()=>{
  const auth=new Authority(new Encounter(1,1,false),{allowDeath:false});
  auth.bind(A,10);
  const r=auth.proposeHit({id:A,player:0,sequence:1,damage:99});
  assert.equal(r.killed,false);
  assert.equal(auth.entities.get(A).state,'alive');
  assert.ok(auth.entities.get(A).hp>=1);
});
