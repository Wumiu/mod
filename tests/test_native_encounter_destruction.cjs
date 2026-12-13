'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');
const start=source.indexOf('const destructionHook='),end=source.indexOf('\nrpc.exports=',start);
assert(start>=0&&end>start);
function fixture(r){
 let hook;const cleanups=[],actors=new Map([[r.num,r]]),ctx={complete:false,started:true,closing:false,current:()=>true,
  game:{base:{add:n=>n}},Interceptor:{attach:(_address,callbacks)=>{hook=callbacks;}},owned:[r],
  CONFIG:{body:{num:1},visual:{num:2}},encounterActors:actors,encounterById:new Map([['blood-knight',{}]]),
  inTable:()=>true,hostAttack:null,EncounterAttackCore:require('../tools/encounter_attack_core.js'),
  valid:()=>true,ptr:n=>n,reinsert:()=>{},cleanup:reason=>cleanups.push(reason),finish:()=>{},send:()=>{}};
 vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
 const invocation={context:{ecx:{toInt32:()=>r.num}}};hook.onEnter.call(invocation);hook.onLeave.call(invocation);
 return{cleanups,actors};
}
test('source-driven Boss death and gate expiry keep the session alive',()=>{
 for(const oi of [812,814]){
  const r={num:5,creation_id:7,oi,hidden:false,queued:false,spawn:{parent_id:'blood-knight'}};
  const f=fixture(r);assert.deepEqual(f.cleanups,[]);assert.equal(r.queued,true);assert.equal(f.actors.size,0);
 }
});
test('natural native attack expiry keeps the session alive',()=>{
 const r={num:5,creation_id:7,oi:791,hidden:false,queued:false,encounter_attack:true};
 assert.deepEqual(fixture(r).cleanups,[]);assert.equal(r.queued,true);
});

test('source-driven Boss companion replacement does not destroy the session',()=>{
 const r={num:5,creation_id:7,oi:791,hidden:false,queued:false,encounter_companion:true};
 assert.deepEqual(fixture(r).cleanups,[]);assert.equal(r.queued,true);
});
test('an expired detached visual or an unrecognized owner still triggers cleanup',()=>{
 for(const extra of [{hidden:true,spawn:{parent_id:'blood-knight'}},{hidden:false,spawn:{parent_id:'other'}}]){
  const r={num:5,creation_id:7,oi:937,queued:false,...extra};
  assert.deepEqual(fixture(r).cleanups,['native frame destruction']);
 }
});
