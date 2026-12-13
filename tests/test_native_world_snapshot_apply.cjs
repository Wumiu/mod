const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');
const start=source.indexOf('function applyWorldSnapshot(snapshot){'),end=source.indexOf('\nfunction dropRemotePresentation()',start);

test('Boss flag31 survives live and corpse snapshots through strict unsigned native writes',()=>{
 for(const corpse of [false,true]){
  let bits=0x82000002;const events=[];
  const flags={readU32:()=>bits,writeU32:n=>{assert.ok(Number.isInteger(n)&&n>=0&&n<=0xffffffff,'expected an unsigned integer');bits=n;}};
  const timer={writeU32:()=>{},add:()=>({writeS32:()=>{}})};
  const r={num:1,creation_id:1,p:{add:off=>off===0x80?{readU32:()=>0x100}:off===4?{readU32:()=>0x300}:flags}};
  const ctx={CONFIG:{role:'host'},MAX_SNAPSHOT_ENTITIES:4096,enemyLifecycle:true,
   recordFor:()=>r,coopFor:()=>true,lethalFor:()=>true,numericCell:()=>0,valueCell:()=>timer,
   ensureValueCell:()=>timer,lifecycleBackups:new Map(),setHP:()=>{},position:()=>{},setNumber:()=>{},
   retireEncounterAttacks:()=>{},operationJournal:{applySnapshot:()=>{}},reconciledHits:[],reconciledAttacks:[],send:e=>events.push(e)};
  vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
  assert.equal(ctx.applyWorldSnapshot({entities:[{id:'boss',hp:corpse?0:800,x:1,y:2,phase:0,dead:corpse,corpse,absorbed:false}],attacks:[],generation:2,checksum:'boss'}),true);
  assert.equal(bits,corpse?0x82000012:0x82000002);
  assert.equal(events.at(-1).kind,'trial_snapshot_applied');
 }
});

test('a malformed later enemy cannot change an earlier enemys HP before snapshot validation completes',()=>{
 const changes=[],events=[],records=new Map(['a','b'].map(id=>[id,{id,p:id}]));
 const ctx={CONFIG:{},MAX_SNAPSHOT_ENTITIES:4096,enemyLifecycle:false,
  recordFor:id=>records.get(id),coopFor:()=>true,lethalFor:()=>true,numericCell:()=>1,valueCell:()=>1,
  setHP:(r,hp)=>changes.push([r.id,hp]),position:()=>changes.push('position'),setNumber:()=>changes.push('phase'),
  send:e=>events.push(e)};
 vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
 const a={id:'a',hp:10,x:1,y:2,phase:0},b={id:'b',hp:20,x:3,y:4,phase:NaN};
 assert.equal(ctx.applyWorldSnapshot({entities:[a,b],generation:1,checksum:'sum'}),false);
 assert.deepEqual(changes,[]);assert.equal(events[0].kind,'trial_snapshot_failed');
 assert.match(events[0].error,/pose\/phase/);
});

test('off-screen despawned static marker defers instead of failing the snapshot barrier',()=>{
 const events=[],deferred=new Map();
 const liveRec={num:3,creation_id:1,p:'live'};
 const ctx={CONFIG:{role:'client',boss_markers:[]},MAX_SNAPSHOT_ENTITIES:4096,enemyLifecycle:true,
  markerById:new Map([['m-offscreen',{id:'m-offscreen'}],['m-live',{id:'m-live'}]]),
  deferredSnapshotEntities:deferred,
  recordFor:id=>id==='m-live'?liveRec:null,
  coopFor:()=>true,lethalFor:()=>true,numericCell:()=>0,
  valueCell:()=>({writeU32:()=>{},add:()=>({writeS32:()=>{}})}),
  ensureValueCell:()=>({writeU32:()=>{},add:()=>({writeS32:()=>{}})}),
  lifecycleBackups:new Map(),setHP:()=>{},position:()=>{},setNumber:()=>{},
  retireEncounterAttacks:()=>{},operationJournal:{applySnapshot:()=>{}},
  reconciledHits:[],reconciledAttacks:[],send:e=>events.push(e)};
 liveRec.p={add:off=>off===0x80?{readU32:()=>0x100}:off===4?{readU32:()=>0x300}:{readU32:()=>0,writeU32:()=>{}}};
 vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
 const ok=ctx.applyWorldSnapshot({
  entities:[
   {id:'m-offscreen',hp:0,x:100,y:200,phase:0,dead:true,corpse:true,absorbed:false},
   {id:'m-live',hp:40,x:600,y:200,phase:1,dead:false,corpse:false,absorbed:false},
  ],
  attacks:[],generation:4,checksum:'ok-deferred'
 });
 assert.equal(ok,true);
 assert.equal(deferred.has('m-offscreen'),true);
 assert.equal(events.at(-1).kind,'trial_snapshot_applied');
 assert.equal(events.at(-1).bound.length,1);
 assert.equal(events.at(-1).bound[0].id,'m-live');
});

test('defeated normal Boss retired via Flag 4 before observeDeath still passes finish() health verification',()=>{
 const stepStart=source.indexOf('function stepHostNormalBosses(){'),stepEnd=source.indexOf('\nfunction clampI16Range(',stepStart);
 const noteStart=source.indexOf('function noteLethalDeath(r){'),noteEnd=source.indexOf('\nfunction activate()',noteStart);
 const finishStart=source.indexOf('function finish(){'),finishEnd=source.indexOf('\nconst birthHook=',finishStart);
 const succubusId='dynamic:boss:succubus:native:13150:3227566:0';
 const bossRec={
  id:succubusId,num:42,creation_id:7,oi:2117,normal_boss:true,queued:false,spawn:{kind:'normal_boss'},
  p:{add:off=>off===0x7c?{readU16:()=>0}:off===0x80?{readU32:()=>0x100}:off===4?{readU32:()=>0x300}:{readU32:()=>16}}
 };
 const events=[],deathObserved=new Set(),corpseObserved=new Set();
 const normalBossRecords=new Map([[succubusId,bossRec]]),enemies=new Map([[42,bossRec]]),targets=new Set([succubusId]);
 const healthBackups=new Map([['42:7',{r:bossRec,hp:4500}]]);
 const ctx={
  CONFIG:{role:'host',epoch:3,frame_resource:10},
  RoleTrialCore:{keyOf:x=>x},
  normalBosses:[{boss_id:'succubus',main_oi:2117,arena:{},combat_birth_groups:[]}],
  normalBossRecords,enemies,targets,normalBossScanTicks:0,
  inTable:()=>true,getFlagBit:(_p,bit)=>bit===4,lethalFor:()=>true,combatHP:()=>0,healthRecord:r=>r,
  syncLeaveRoomJumpSeals:()=>{},activeLivingBossIds:()=>new Set(),
  deathObserved,corpseObserved,rewardBaseline:0,globals:()=>()=>0,armedRecords:()=>[],
  complete:false,owned:[],cleanReason:'native travel',pendingRendezvous:null,
  healthBackups,phaseBackups:new Map(),
  received:10,applied:10,localHits:72,hostCommits:7,hitSequence:0,attackSequence:0,
  combatGeneration:3,combatOpen:false,
  operationJournal:{summary:()=>({operations:0,counts:{awaiting_reconciliation:0}})},
  reconciledHits:[],reconciledAttacks:[],masked:[],conditionBackups:[],
  worldInterest:null,dualTarget:null,switchFacts:null,syncMode:'guest',saveGuard:null,
  counterPresentation:null,remoteBars:new Map(),barOriginals:new Map(),barUpdates:0,
  encounterObserver:null,encounterAdapter:null,guide:null,authority:null,attacksReplayed:0,
  skillEffects:{summary:()=>({})},absorption:null,hostAttack:null,enemyProvenance:null,nativeMetrics:{},
  send:e=>events.push(e)
 };
 vm.createContext(ctx);
 vm.runInContext(source.slice(noteStart,noteEnd)+'\n'+source.slice(stepStart,stepEnd)+'\n'+source.slice(finishStart,finishEnd),ctx);
 ctx.stepHostNormalBosses();
 assert.equal(normalBossRecords.has(succubusId),false);
 assert.equal(targets.has(succubusId),false);
 assert.equal(deathObserved.has(succubusId),true);
 ctx.finish();
 const completeEvt=events.find(e=>e.kind==='complete');
 assert.ok(completeEvt);
 assert.equal(completeEvt.restored_health,true);
 assert.equal(completeEvt.health_outcomes[0].disposition,'preserved_dead');
 assert.ok(completeEvt.death_observed.includes(succubusId));
});
