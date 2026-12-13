const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');

function presenceContext(){
 const start=source.indexOf('presence(command){'),end=source.indexOf('},cancel(){',start);
 const events=[];const ctx={CONFIG:{role:'host',epoch:2,frame_resource:10},peerAuthorized:true,
  peer:{epoch:2,sequence:5,resource:10},peerKnown:true,peerVisible:true,combatOpen:true,peerEpoch:2,peerSequence:5,
  attackSequence:7,attackOutbox:[{sequence:7}],targets:new Set(['x']),targetsPending:['x'],authority:{},
  pendingHits:[{}],presencePending:null,snapshotBatches:new Map(),reconciledHits:[],reconciledAttacks:[],hitReceipts:[],attackReceipts:[],combatGeneration:1,dropRemotePresentation:()=>{ctx.dropped=true;},send:e=>events.push(e),
  closeOperations(reason){const closed={hits:ctx.pendingHits.length,attacks:ctx.attackOutbox.length};ctx.reconciledHits.push(...ctx.pendingHits.map(h=>({...h,outcome:'awaiting_reconciliation',reason})));ctx.reconciledAttacks.push(...ctx.attackOutbox.map(a=>({...a,outcome:'cancelled',reason})));ctx.pendingHits.length=0;ctx.attackOutbox.length=0;return closed;},
  RoleTrialCore:{validate:()=>true}};
 vm.createContext(ctx);
 const holder=vm.runInContext('({'+source.slice(start,end+1)+'})',ctx);
 return {ctx,events,presence:holder.presence};
}

test('presence loss closes the old generation without native thread work',()=>{
 const {ctx,events,presence}=presenceContext();
 assert.equal(presence({present:false,role:'client'}),true);
 assert.equal(ctx.peerAuthorized,false);assert.equal(ctx.peerKnown,false);assert.equal(ctx.peerVisible,false);assert.equal(ctx.combatOpen,false);assert.equal(ctx.peer,null);
 assert.equal(ctx.attackOutbox.length,0);assert.equal(ctx.targets,null);assert.equal(ctx.pendingHits.length,0);
 assert.equal(ctx.attackSequence,0);assert.equal(ctx.hitSequence,0);assert.equal(ctx.presencePending.present,false);
 assert.equal(ctx.reconciledHits.length,1);assert.equal(ctx.reconciledAttacks.length,1);
 assert.equal(ctx.dropped,undefined,'native retire must be deferred to the game thread');
 assert.equal(events[0].kind,'trial_peer_absent');assert.equal(events[0].peer_ack,undefined);
});

test('warm presence restores only identity and visibility, never combat',()=>{
 const {ctx,events,presence}=presenceContext();
 ctx.peer=null;ctx.peerKnown=false;ctx.peerEpoch=2;ctx.peerSequence=0;
 const warm={epoch:3,sequence:0,receipts:[]};
 assert.equal(presence({present:true,role:'client',resource:10,peer_state:warm}),true);
 assert.equal(ctx.peerAuthorized,true);assert.equal(ctx.peer.epoch,3);assert.equal(ctx.peer.sequence,-1);assert.equal(ctx.peerEpoch,3);
 assert.equal(ctx.peerSequence,-1);assert.equal(ctx.lastPeerApplied,-2);assert.equal(ctx.combatOpen,false);
 assert.equal(ctx.attackSequence,7);assert.equal(ctx.attackOutbox.length,1);assert.equal(events[0].kind,'trial_peer_ready');
 assert.equal(events[0].peer_ack,undefined);
});

test('world snapshot applies bindings and reconciles the operation journal',()=>{
 const start=source.indexOf('function applyWorldSnapshot('),end=source.indexOf('function dropRemotePresentation(',start);
 const events=[],applied=[],journal={rows:new Map(),applySnapshot(id,checksum,committed){journal.called={id,checksum,committed};}};
 const ctx={CONFIG:{role:'client'},MAX_SNAPSHOT_ENTITIES:4096,allowDeath:true,enemyLifecycle:false,coopFor:()=>true,snapshotApplied:null,owned:[],inTable:()=>true,retire:()=>{},retireEncounterAttacks:()=>0,reconciledHits:[],reconciledAttacks:[],attackSnapshotRequired:true,
  numericCell:()=>10,valueCell:()=>1,operationJournal:journal,RoleTrialCore:{identity:row=>String(row.sequence)},recordFor:id=>({num:1,creation_id:2}),setHP:()=>applied.push('hp'),position:()=>applied.push('pos'),setNumber:()=>applied.push('phase'),send:e=>events.push(e)};
 vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
 const ok=ctx.applyWorldSnapshot({checksum:'sum',world_revision:3,generation:2,resource:9,attacks:[],receipts:[],
  entities:[{id:'enemy',hp:40,x:10,y:20,phase:1}]});
 assert.equal(ok,true,JSON.stringify(events));assert.equal(ctx.snapshotApplied.checksum,'sum');assert.equal(ctx.attackSnapshotRequired,false);assert(journal.called);
 assert.equal(events[0].kind,'trial_snapshot_applied');assert.equal(events[0].bound.length,1);
 assert.equal(events[0].bound[0].id,'enemy');assert.equal(events[0].bound[0].slot,1);assert.equal(events[0].bound[0].creation_id,2);
});

test('full receipt queue stops incremental replication and requests a snapshot',()=>{
 const start=source.indexOf('function attackReplicationReady(){'),end=source.indexOf('function captureAttack(',start);
 const events=[];const ctx={CONFIG:{role:'host',enemy_attack_replay:true,frame_resource:10},attackSnapshotRequired:false,
  targets:new Set(['x']),peerKnown:true,peerVisible:true,combatOpen:true,peer:{resource:10},attackOutbox:Array.from({length:8},(_,i)=>({sequence:i+1})),pendingHits:[],reconciledHits:[],reconciledAttacks:[],
  attackSequence:8,combatGeneration:1,send:e=>events.push(e),cancelled:false,encounterAttackGroups:[],retireEncounterAttacks:()=>0,discardLocalEnemyShots:()=>events.push({kind:'shots_cancelled'}),operation:(channel,sequence,body)=>({channel,sequence,...body}),closeOperations(reason){const closed={hits:0,attacks:ctx.attackOutbox.length};ctx.reconciledAttacks.push(...ctx.attackOutbox.map(a=>({...a,outcome:'cancelled',reason})));ctx.attackOutbox.length=0;return closed;}};
 vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
 assert.equal(ctx.queueAttack({target:'x',oi:899}),0);
 assert.equal(ctx.attackOutbox.length,0);assert.equal(ctx.attackSequence,8);assert.equal(ctx.cancelled,false);assert.equal(ctx.combatOpen,false);assert.equal(ctx.attackSnapshotRequired,true);
 const required=events.find(e=>e.kind==='trial_enemy_attack_snapshot_required');assert(required);assert.equal(required.attacks,8);assert(events.some(e=>e.kind==='shots_cancelled'));
 assert.equal(ctx.queueAttack({target:'x',oi:899}),0,'degraded mode cannot enqueue more attacks');
 ctx.attackSnapshotRequired=false;ctx.combatOpen=true;assert.equal(ctx.queueAttack({target:'x',oi:899}),9);
 assert.equal(ctx.attackOutbox[0].sequence,9);
 ctx.combatOpen=false;ctx.attackOutbox.length=0;assert.equal(ctx.queueAttack({target:'x',oi:899}),0);
 assert.equal(ctx.attackOutbox.length,0);
});
