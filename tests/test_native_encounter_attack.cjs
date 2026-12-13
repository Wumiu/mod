'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const core=require('../tools/encounter_attack_core.js');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');
function object(oi,hfii,num=1,generation=1){return {oi,num,creation_id:generation,p:{add(offset){return {readU16:()=>hfii};}}};}
function spec(){return {source_group:13524,parent_oi:812,actor_ois:[42,738,791],created:[
  {oi:791,hfii:251,action_offset:20},{oi:792,hfii:252,action_offset:30},{oi:793,hfii:253,action_offset:40}],
  trigger:{oi:791,hfii:251,action_offset:20}};}
test('whole three-object attack has one exact manifest and rejects missing or extra creations',()=>{
  const s=spec(),made=[object(791,251,1),object(792,252,2),object(793,253,3)],captured=made.map(r=>({r,sourceGroup:13524}));
  assert.deepEqual(core.matchCreation(s,captured,made).map(row=>row.r.oi),[791,792,793]);
  assert.throws(()=>core.matchCreation(s,captured.slice(1),made.slice(1)),/count differs/);
  const extra=object(946,260,4);
  assert.throws(()=>core.matchCreation(s,[...captured,{r:extra,sourceGroup:13524}],[...made,extra]),/count differs/);
  assert.throws(()=>core.matchCreation(s,[...captured.slice(1),{r:extra,sourceGroup:13524}],[...made.slice(1),extra]),/undeclared object/);
  assert.throws(()=>core.matchCreation(s,captured.map((row,i)=>i?row:{...row,sourceGroup:13528}),made),/authorized source group/);
});
test('dynamic actor binding never falls back to a same-OI original player',()=>{
  const s=spec(),boss=object(812,100,8),authorized=object(791,251,9),calls=[];
  const sources={dynamic:oi=>oi===791,dynamicRecords:oi=>{calls.push(oi);return [authorized];},registrar:()=>object(738,1,10),
    staticRecords:oi=>{assert.notEqual(oi,791);return [object(42,1,11)];}};
  const bound=core.bindings(s,boss,sources);
  assert.deepEqual(calls,[791]);assert.equal(bound.get(791)[0],authorized);assert.equal(bound.get(812)[0],boss);
  assert.throws(()=>core.bindings(s,boss,{...sources,dynamicRecords:()=>[]}),/missing or ambiguous/);
  assert.throws(()=>core.bindings(s,boss,{...sources,dynamicRecords:()=>[authorized,object(791,251,12)]}),/missing or ambiguous/);
  assert.throws(()=>core.bindings(s,object(813,100,8),sources),/authorized Boss/);
});

test('hook and table records compare native identity rather than JavaScript wrapper identity',()=>{
 const s=spec(),made=[object(791,251,1),object(792,252,2),object(793,253,3)];
 const captured=made.map(r=>({r:{...r},sourceGroup:13524}));
 assert.deepEqual(core.matchCreation(s,captured,made).map(row=>row.r),made);
 const duplicate=[captured[0],captured[0],captured[2]];
 assert.throws(()=>core.matchCreation(s,duplicate,made),/authorized source group/);
 const wrong=captured.map(row=>({...row,r:{...row.r,p:object(row.r.oi,250).p}}));
 assert.throws(()=>core.matchCreation(s,wrong,made),/authorized source group/);
});

test('a private single-group attack replay does not require a reentrant JavaScript birth hook',()=>{
 const s=spec(),made=[object(791,251,1),object(792,252,2),object(793,253,3)];
 assert.deepEqual(core.matchCreation(s,[],made).map(row=>row.r),made);
 assert.throws(()=>core.matchCreation(s,[],made.slice(1)),/count differs/);
});

test('multi-group constructor provenance requires an unambiguous source template and exact counts',()=>{
 const manifest=[{source_group:5,created:[{oi:791,hfii:251}]},{source_group:6,created:[{oi:792,hfii:252}]}];
 const made=[object(792,252,1),object(791,251,2)];
 assert.deepEqual(core.matchConstructor(manifest,made).map(row=>row.source_group),[5,6]);
 assert.throws(()=>core.matchConstructor(manifest,made.slice(1)),/count differs/);
 assert.throws(()=>core.matchConstructor([{source_group:5,created:[{oi:791,hfii:251}]},{source_group:6,created:[{oi:791,hfii:251}]}],
  [object(791,251,1),object(791,251,2)]),/ambiguous/);
 assert.throws(()=>core.matchConstructor(manifest,[made[0],object(793,253,3)]),/undeclared/);
});

test('Boss spawn ordinal is stable when host and client allocate different table slots',()=>{
 const manifest=[{source_group:13107,created:[{oi:812,hfii:1802},{oi:2086,hfii:830}]}];
 const host=[object(812,1802,20),object(2086,830,21)],client=[object(2086,830,3),object(812,1802,12)];
 assert.deepEqual(core.matchConstructor(manifest,host).map(row=>row.r.oi),[812,2086]);
 assert.deepEqual(core.matchConstructor(manifest,client).map(row=>row.r.oi),[812,2086]);
});

test('two gate create actions with three bound anchors require exactly six gate instances',()=>{
 const manifest=[{source_group:13121,created:[{oi:909,hfii:365,parent_oi:2136},{oi:909,hfii:365,parent_oi:2136}]}];
 const parents=[object(2136,1839,10),object(2136,1022,11),object(2136,2031,12)],bindings=new Map([[2136,parents]]);
 const made=Array.from({length:6},(_,i)=>object(909,365,i));
 const rows=core.matchConstructor(manifest,made,[],bindings);
 assert.equal(rows.length,6);assert.ok(rows.every(row=>row.source_group===13121));
 assert.throws(()=>core.matchConstructor(manifest,made.slice(1),[],bindings),/expected 6, native 5/);
 assert.equal(core.matchConstructor(manifest,[],[],new Map([[2136,[]]])).length,0);
 assert.throws(()=>core.matchConstructor(manifest,made,[],new Map([[2136,Array(129).fill(parents[0])]])),/multiplicity exceeds/);
});

test('later relative creates can use a parent created earlier in the same private application',()=>{
 const manifest=[{source_group:1,created:[{oi:812,hfii:1802,parent_oi:65535}]},
  {source_group:2,created:[{oi:2189,hfii:3188,parent_oi:812}]}];
 const made=[object(2189,3188,3),object(812,1802,7)];
 assert.deepEqual(core.matchConstructor(manifest,made,[],[]).map(row=>row.r.oi),[812,2189]);
});
test('actual capture emits one intent for a multi-create source group',()=>{
  const s=spec(),boss=object(812,100,8),intents=[],events=[];
  function p(oi,hfii,num){return {readS16:()=>num,add(offset){return {readS32:()=>offset===0x4c?100:200,readU32:()=>6,readU16:()=>offset===0x10?hfii:1};}};}
  const ctx={CONFIG:{role:'host'},attackOis:new Set([791,792,793]),attackReplicationReady:()=>true,
    allAttackGroups:[{...s,offset:5000,encounter_id:'blood-knight'}],rh:{add:()=>({readPointer:()=>({sub:()=>({toUInt32:()=>5000})})})},program:{},
    armedRecords:()=>[boss],selectedNative:()=>boss,queueAttack:intent=>{intents.push(intent);return intents.length;},owned:[],send:event=>events.push(event),combatGeneration:7,attackSequence:1};
  vm.createContext(ctx);const start=source.indexOf('function captureAttack('),end=source.indexOf('\n/* Enemy attack replay',start);
  vm.runInContext(source.slice(start,end),ctx);
  ctx.captureAttack(p(791,251,1),791);ctx.captureAttack(p(792,252,2),792);ctx.captureAttack(p(793,253,3),793);
  assert.equal(intents.length,1);assert.equal(intents[0].target,boss.id);assert.equal(intents[0].combat_generation,7);
  assert.equal(events.filter(e=>e.kind==='trial_enemy_attack_captured').length,1);assert.equal(events[0].created_count,3);
});
test('natural attack expiry is local and snapshot retirement removes every owned group member',()=>{
  const shot=object(791,251,1);shot.encounter_attack=true;shot.hidden=false;
  assert.equal(core.naturalDestruction(shot),true);assert.equal(core.naturalDestruction(object(812,100,2)),false);
  const other=object(792,252,2);other.encounter_attack=true;const actors=new Map([[1,shot],[2,other]]),retired=[];
  const ctx={owned:[shot,other],encounterActors:actors,inTable:()=>true,retire:r=>{retired.push(r);r.queued=true;}};
  vm.createContext(ctx);const start=source.indexOf('function retireEncounterAttacks('),end=source.indexOf('\nfunction replayEncounterAttack',start);
  vm.runInContext(source.slice(start,end),ctx);assert.equal(ctx.retireEncounterAttacks(),2);
  assert.equal(retired.length,2);assert.equal(actors.size,0);assert.equal(ctx.retireEncounterAttacks(),0);
});

test('a world snapshot retiring attacks keeps Boss animation and collision companions alive',()=>{
 const companion=object(791,298,3);companion.encounter_companion=true;companion.hidden=false;
 const shot=object(946,493,4);shot.encounter_attack=true;shot.hidden=false;
 const retired=[],ctx={owned:[companion,shot],encounterActors:new Map([[3,companion],[4,shot]]),inTable:()=>true,retire:r=>retired.push(r)};
 vm.createContext(ctx);const start=source.indexOf('function retireEncounterAttacks('),end=source.indexOf('\nfunction replayEncounterAttack',start);
 vm.runInContext(source.slice(start,end),ctx);assert.equal(ctx.retireEncounterAttacks(),1);
 assert.deepEqual(retired,[shot]);assert.equal(ctx.encounterActors.get(3),companion);
});
