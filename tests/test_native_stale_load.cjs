const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const ROOT=path.resolve(__dirname,'..');
const ROLE_TRIAL_CORE=fs.readFileSync(path.join(ROOT,'tools/role_trial_core.js'),'utf8');
const ENEMY_BINDING_CORE=fs.readFileSync(path.join(ROOT,'tools/enemy_binding_core.js'),'utf8');
const NATIVE_DETACHED=fs.readFileSync(path.join(ROOT,'tools/native_detached_objects.js'),'utf8');
const NATIVE_ROLE_EFFECTS=fs.readFileSync(path.join(ROOT,'tools/native_role_effects.js'),'utf8');
const NATIVE_ROLE_TRIAL=fs.readFileSync(path.join(ROOT,'tools/native_role_trial.js'),'utf8');

function makeAddr(val,mem){
 const num=typeof val==='number'?val:Number(val);
 return {
  _addr:num,
  isNull:()=>num===0,
  equals:other=>!!other&&other._addr===num,
  toUInt32:()=>num>>>0,
  toString:()=>'0x'+(num>>>0).toString(16),
  add:off=>makeAddr(num+off,mem),
  sub:other=>makeAddr(num-(typeof other==='number'?other:other._addr),mem),
  readPointer:()=>{
   if(mem.unmapped(num))throw new Error('access violation accessing 0x'+(num>>>0).toString(16));
   return makeAddr(mem.ptrs.get(num)??0,mem);
  },
  readU16:()=>{
   if(mem.unmapped(num))throw new Error('access violation accessing 0x'+(num>>>0).toString(16));
   return mem.u16.get(num)??0;
  },
  writeU16:v=>{
   if(mem.unmapped(num))throw new Error('access violation accessing 0x'+(num>>>0).toString(16));
   mem.u16.set(num,v&0xffff);
  },
  readS16:()=>{
   if(mem.unmapped(num))throw new Error('access violation accessing 0x'+(num>>>0).toString(16));
   return mem.s16.get(num)??0;
  },
  readS32:()=>{
   if(mem.unmapped(num))throw new Error('access violation accessing 0x'+(num>>>0).toString(16));
   return mem.s32.get(num)??0;
  },
  readU32:()=>{
   if(mem.unmapped(num))throw new Error('access violation accessing 0x'+(num>>>0).toString(16));
   return mem.u32.get(num)??0;
  },
 };
}

function runFullTrialScript({role='client',staleReason='rh_changed'}){
 const GAME_BASE=0x400000;
 const RH=0x10000000;
 const FRAME=0x11000000;
 const PROG=0x27ae9020; // exact unmapped program address pattern from live R11 crash
 const NEW_RH=0x12000000;
 let programTouched=false,programExpired=staleReason!=='during_load';
 const mem={
  ptrs:new Map(),
  u16:new Map(),
  s16:new Map(),
  s32:new Map(),
  u32:new Map(),
  unmapped(addr){
   if(programExpired&&addr>=PROG&&addr<PROG+0x700000){
    programTouched=true;
    return true;
   }
   if(staleReason==='rh_changed'&&addr>=RH&&addr<RH+0x2000)return true;
   return false;
  },
 };
 if(staleReason==='rh_changed'){
  mem.ptrs.set(GAME_BASE+0x9e5dc,NEW_RH);
 }else if(staleReason==='rh_quitting'){
  mem.ptrs.set(GAME_BASE+0x9e5dc,RH);
  mem.ptrs.set(RH+0x1c,FRAME);
  mem.s16.set(RH+0x30,3); // rhQuit = 3 (mid native travel)
  mem.ptrs.set(RH+0x88,PROG);
 }else if(staleReason==='program_changed'){
  mem.ptrs.set(GAME_BASE+0x9e5dc,RH);
  mem.ptrs.set(RH+0x1c,FRAME);
  mem.s16.set(RH+0x30,0);
  mem.ptrs.set(RH+0x88,0x30000000);
 }else if(staleReason==='during_load'){
  mem.ptrs.set(GAME_BASE+0x9e5dc,RH);
  mem.ptrs.set(RH+0x1c,FRAME);
  mem.ptrs.set(RH+0x88,PROG);
 }

 const events=[];
 let attachCount=0,dualTargetCreated=0;
 const ctx={
  CONFIG:{
   role,trial:'stale-load-test',epoch:6,frame_resource:11,width:20000,height:5000,
   dat_sha256:'a'.repeat(64),runheader:RH,frame:FRAME,program:PROG,program_length:6864168,
   body:{num:1,oi:122,creation_id:1,addr:0x20000000,hfii:1,layer:6},
   visual:{num:2,oi:937,creation_id:1,addr:0x20001000,hfii:2,layer:6},
   player_health_bar:{num:3,oi:769,creation_id:1,addr:0x20002000},
   global_owner:0x20003000,
   markers:[],boss_markers:[],encounters:[],weapon_images:[],effect_templates:[],
   player_effects:{types:[],births:[]},
   damage_actions:[],npc_attack_groups:[],attack_ois:[],
   wave_spawners:[{
    spawner_id:'wave-walking-parasite',enemy_oi:1234,
    client_mask_groups:[{source_group:9953,offset:2557676,flags:0}],
   }],
   normal_bosses:[{
    boss_id:'thief',main_oi:2487,visual_oi:2481,hp_carrier_oi:2482,config_oi:2484,
    client_mask_groups:[{source_group:23500,offset:2600000,flags:0}],
    attack_groups:[],
   }],
   dual_target:role==='host',
   target_config:{groups:[]},
   absorption_proof:staleReason==='during_load',
   allow_death:true,enemy_lifecycle:true,normal_boss_events:true,
  },
  Process:{getModuleByName:()=>({base:makeAddr(GAME_BASE,mem)})},
  ptr:v=>makeAddr(v,mem),
  NativeFunction:function(){return ()=>0;},
  Memory:{alloc:()=>makeAddr(0x50000000,mem)},
  Interceptor:{attach:()=>{attachCount++;return {detach(){}}; }},
  NativeDualTarget:{create:()=>{dualTargetCreated++;throw new Error('must not touch stale rh in NativeDualTarget');}},
  NativeAbsorptionTrial:{create:()=>{
   assert.equal(mem.u16.get(PROG+2557676+4),0x4000);
   mem.ptrs.set(RH+0x88,0x30000000);
   programExpired=true;
   throw new Error('frame expired during setup');
  }},
  rpc:{exports:null},
  send:msg=>events.push(msg),
 };
 ctx.globalThis=ctx;
 vm.createContext(ctx);
 vm.runInContext(ROLE_TRIAL_CORE+'\n'+ENEMY_BINDING_CORE+'\n'+NATIVE_DETACHED+'\n'+NATIVE_ROLE_EFFECTS+'\n'+NATIVE_ROLE_TRIAL,ctx);
 return {ctx,events,attachCount,dualTargetCreated,programTouched};
}

for(const staleReason of ['rh_changed','rh_quitting','program_changed']){
 for(const role of ['client','host']){
  test(`stale-frame load (${role}, ${staleReason}) avoids unmapped program AV, registers rpc.exports, and completes cleanly as native travel`,()=>{
   const {ctx,events,attachCount,dualTargetCreated,programTouched}=runFullTrialScript({role,staleReason});
   assert.equal(programTouched,false,'must never read/write unmapped program memory');
   assert.equal(attachCount,0,'must attach zero hooks on stale frame');
   assert.equal(dualTargetCreated,0,'must not instantiate NativeDualTarget on stale frame');
   assert.ok(ctx.rpc.exports,'rpc.exports MUST be registered');
   assert.equal(typeof ctx.rpc.exports.cancel,'function','rpc.exports.cancel MUST exist');
   assert.equal(typeof ctx.rpc.exports.stop,'function','rpc.exports.stop MUST exist');
   assert.equal(typeof ctx.rpc.exports.accept,'function','rpc.exports.accept MUST exist');
   assert.equal(typeof ctx.rpc.exports.presence,'function','rpc.exports.presence MUST exist');

   // Late coordinator RPCs must be safe no-ops rather than throwing:
   assert.equal(ctx.rpc.exports.presence({present:true,role:role==='host'?'client':'host',resource:11,epoch:6}),false);
   assert.equal(ctx.rpc.exports.accept({}),false);
   assert.doesNotThrow(()=>ctx.rpc.exports.cancel());
   assert.equal(ctx.rpc.exports.stop().hooks_detached,true);

   const ready=events.find(e=>e.kind==='ready');
   assert.ok(ready&&ready.stale_load===true,'emits ready with stale_load=true');
   const done=events.find(e=>e.kind==='complete');
   assert.ok(done,'emits complete immediately for coordinator travel retry');
   assert.equal(done.reason,'native travel');
   assert.equal(done.owned_remaining,0);
   assert.equal(done.restored_groups,true);
   assert.equal(done.restored_conditions,true);
   assert.equal(done.restored_health,true);
   assert.equal(done.restored_phase,true);
   assert.equal(events.some(e=>e.kind==='probe_error'||e.kind==='cleanup_error'),false,'no probe/cleanup errors');
  });
 }
}

test('an event program replaced after masking is never touched during startup rollback',()=>{
 const {events,programTouched}=runFullTrialScript({staleReason:'during_load'});
 assert.equal(programTouched,false);
 assert.equal(events.find(e=>e.kind==='ready').stale_load,true);
 assert.equal(events.find(e=>e.kind==='complete').reason,'native travel');
});

test('live sub-app frame between ticks (0x9e5dc=outer container, 0x9e5f0 registry has gameplay rh) is NOT treated as stale',()=>{
 const GAME_BASE=0x400000,OUTER_RH=0x09000000,OUTER_APP=0x09010000,OUTER_FRAME=0x09020000;
 const RH=0x17861798,FRAME=0x19715a18,PROG=0x15999020,GAME_APP=0x17000000,APP_ARR=0x08000000;
 const mem={ptrs:new Map(),u16:new Map(),s16:new Map(),s32:new Map(),u32:new Map(),unmapped:()=>false};
 // Between ticks: 0x9e5dc points to outer container, NOT gameplay rh!
 mem.ptrs.set(GAME_BASE+0x9e5dc,OUTER_RH);
 // Global CRunApp registry (0x9e5f0..0x9e5f8) holds [OUTER_APP, GAME_APP]
 mem.s32.set(GAME_BASE+0x9e5f0,2);
 mem.s32.set(GAME_BASE+0x9e5f4,8);
 mem.ptrs.set(GAME_BASE+0x9e5f8,APP_ARR);
 mem.ptrs.set(APP_ARR,OUTER_APP);
 mem.ptrs.set(APP_ARR+4,GAME_APP);
 mem.ptrs.set(OUTER_APP+0x1d8,OUTER_FRAME);
 mem.ptrs.set(OUTER_FRAME+0x7c,OUTER_RH);
 mem.ptrs.set(GAME_APP+0x1d8,FRAME);
 mem.ptrs.set(FRAME+0x7c,RH);
 mem.ptrs.set(RH+0x1c,FRAME);
 mem.s16.set(RH+0x30,0);
 mem.ptrs.set(RH+0x88,PROG);

 const events=[];
 let attachCount=0;
 const ctx={
  CONFIG:{
   role:'host',trial:'subapp-live-test',epoch:1,frame_resource:9,width:19200,height:5120,
   dat_sha256:'a'.repeat(64),runheader:RH,frame:FRAME,program:PROG,program_length:4000000,
   body:{num:1,oi:122,creation_id:1,addr:0x20000000,hfii:1,layer:6},
   visual:{num:2,oi:937,creation_id:1,addr:0x20001000,hfii:2,layer:6},
   player_health_bar:{num:3,oi:769,creation_id:1,addr:0x20002000},
   global_owner:0x20003000,
   markers:[],boss_markers:[],encounters:[],weapon_images:[],effect_templates:[],
   player_effects:{types:[],births:[]},
   damage_actions:[],npc_attack_groups:[],attack_ois:[],
   wave_spawners:[],normal_bosses:[],
   dual_target:false,allow_death:true,enemy_lifecycle:true,normal_boss_events:false,
  },
  Process:{getModuleByName:()=>({base:makeAddr(GAME_BASE,mem)})},
  ptr:v=>makeAddr(v,mem),
  NativeFunction:function(){return ()=>0;},
  Memory:{alloc:()=>makeAddr(0x50000000,mem)},
  Interceptor:{attach:()=>{attachCount++;return {detach(){}}; }},
  rpc:{exports:null},
  send:msg=>events.push(msg),
 };
 ctx.globalThis=ctx;
 vm.createContext(ctx);
 vm.runInContext(ROLE_TRIAL_CORE+'\n'+ENEMY_BINDING_CORE+'\n'+NATIVE_DETACHED+'\n'+NATIVE_ROLE_EFFECTS+'\n'+NATIVE_ROLE_TRIAL,ctx);
 const ready=events.find(e=>e.kind==='ready');
 assert.ok(ready,'emits ready');
 assert.equal(ready.stale_load,false,'live sub-app between ticks must NOT be treated as stale_load');
 assert.equal(events.some(e=>e.kind==='complete'),false,'must NOT trigger immediate native travel');
 assert.ok(attachCount>=4,'must attach native runtime hooks');
});

test('init exception in NativeEnemyProvenance or Interceptor.attach still registers rpc.exports (cancel/stop) and cleans up cleanly',()=>{
 for(const failWhere of ['provenance','hook']){
  const GAME_BASE=0x400000,RH=0x10000000,FRAME=0x11000000,PROG=0x15000000;
  const mem={ptrs:new Map(),u16:new Map(),s16:new Map(),s32:new Map(),u32:new Map(),unmapped:()=>false};
  mem.ptrs.set(GAME_BASE+0x9e5dc,RH);
  mem.ptrs.set(RH+0x1c,FRAME);
  mem.s16.set(RH+0x30,0);
  mem.ptrs.set(RH+0x88,PROG);
  mem.u16.set(PROG+2557676+4,0);
  const events=[];
  let attachCalls=0,detachCalls=0;
  const ctx={
   CONFIG:{
    role:'client',trial:'init-fail-test',epoch:6,frame_resource:11,width:20000,height:5000,
    dat_sha256:'a'.repeat(64),runheader:RH,frame:FRAME,program:PROG,program_length:6864168,
    body:{num:1,oi:122,creation_id:1,addr:0x20000000,hfii:1,layer:6},
    visual:{num:2,oi:937,creation_id:1,addr:0x20001000,hfii:2,layer:6},
    player_health_bar:{num:3,oi:769,creation_id:1,addr:0x20002000},
    global_owner:0x20003000,
    markers:[],boss_markers:[],encounters:[],weapon_images:[],effect_templates:[],
    player_effects:{types:[],births:[]},
    damage_actions:[],npc_attack_groups:[],attack_ois:[],
    wave_spawners:[{spawner_id:'w1',enemy_oi:1234,client_mask_groups:[{source_group:9953,offset:2557676,flags:0}]}],
    normal_bosses:[],
    enemy_provenance:failWhere==='provenance'?{roots:[],placements:[]}:null,
    dual_target:false,allow_death:true,enemy_lifecycle:true,normal_boss_events:false,
   },
   Process:{getModuleByName:()=>({base:makeAddr(GAME_BASE,mem)})},
   ptr:v=>makeAddr(v,mem),
   NativeFunction:function(){return ()=>0;},
   Memory:{alloc:()=>makeAddr(0x50000000,mem)},
   Interceptor:{attach:()=>{
    attachCalls++;
    if(failWhere==='hook'&&attachCalls===2)throw new Error('simulated hook attach failure');
    return {detach(){detachCalls++;}};
   }},
   NativeEnemyProvenance:{create:()=>{throw new Error('simulated provenance load failure');}},
   rpc:{exports:null},
   send:msg=>events.push(msg),
  };
  ctx.globalThis=ctx;
  vm.createContext(ctx);
  assert.doesNotThrow(()=>vm.runInContext(ROLE_TRIAL_CORE+'\n'+ENEMY_BINDING_CORE+'\n'+NATIVE_DETACHED+'\n'+NATIVE_ROLE_EFFECTS+'\n'+NATIVE_ROLE_TRIAL,ctx));
  assert.ok(ctx.rpc.exports,'rpc.exports MUST always be bound even after top-level init error');
  assert.equal(typeof ctx.rpc.exports.cancel,'function','rpc.exports.cancel MUST exist (prevents unable to find method cancel)');
  assert.equal(typeof ctx.rpc.exports.stop,'function','rpc.exports.stop MUST exist');
  assert.doesNotThrow(()=>ctx.rpc.exports.cancel());
  assert.equal(ctx.rpc.exports.stop().hooks_detached,true);
  // Mask written before failure MUST be restored cleanly:
  assert.equal(mem.u16.get(PROG+2557676+4),0,'live mask restored cleanly on init failure');
  const done=events.find(e=>e.kind==='complete');
  assert.ok(done&&done.restored_groups===true&&done.owned_remaining===0,'completes with verified restoration');
  if(failWhere==='hook')assert.equal(detachCalls,1,'earlier hook detached cleanly by stop()');
 }
});
