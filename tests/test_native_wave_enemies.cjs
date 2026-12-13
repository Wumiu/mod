'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');

function fnSlice(startMarker,endMarker){
 const start=source.indexOf(startMarker),end=source.indexOf(endMarker,start);
 assert(start>=0&&end>start,'missing slice '+startMarker+' -> '+endMarker);
 return source.slice(start,end);
}

function makeValueArray(avs){
 return {
  add(byteOff){
   const index=(byteOff/16)|0;
   return {
    readU32:()=>{
     const v=avs.get(index);
     return v===undefined||Number.isInteger(v)?0:2;
    },
    writeU32(){},
    add(n){
     assert.equal(n,8);
     return {
      readS32:()=>avs.get(index)||0,
      readDouble:()=>avs.get(index)||0,
      writeS32:v=>{avs.set(index,v|0);},
      writeDouble:v=>{avs.set(index,v);},
     };
    },
   };
  },
 };
}

function makeFakeMemoryObject(slot,oi,creationId,x,y,layer,initialAvs={}){
 const avs=new Map(Object.entries(initialAvs).map(([k,v])=>[Number(k),v]));
 let flags=0,objFlags=0,queued=false,shown=false;
 const valueArray=makeValueArray(avs);
 const p={
  _slot:slot,_oi:oi,_cid:creationId,_avs:avs,
  _getFlagBits:()=>flags,_getObjFlags:()=>objFlags,_isQueued:()=>queued,_setQueued:v=>{queued=v;},
  _setX:v=>{x=v;},_setY:v=>{y=v;},_getX:()=>x,_getY:()=>y,_getLayer:()=>layer,
  _markShown:()=>{shown=true;},_wasShown:()=>shown,
  readS16:()=>slot,
  isNull:()=>false,
  equals:other=>other===p,
  toString:()=>'ptr:'+slot,
  add(off){
   return {
    add(delta){return p.add(off+delta);},
    readS16:()=>(off===0x14||off===0x16)?-1:0,
    readU16:()=>{
     if(off===0x12)return oi;
     if(off===0x1a)return creationId;
     if(off===0x7c)return objFlags;
     return 0;
    },
    readU32:()=>{
     if(off===0x80)return 0x100;
     if(off===4)return 0x400;
     if(off===0x84)return layer;
     if(off===0x104)return 32;
     if(off===0x168)return flags;
     return 0;
    },
    readS32:()=>{
     if(off===0x4c)return x;
     if(off===0x54)return y;
     return 0;
    },
    readPointer:()=>{
     if(off===0x1c)return {toString:()=>'oil:'+oi};
     if(off===0x100)return valueArray;
     return null;
    },
    writeU32:v=>{if(off===0x168)flags=v>>>0;},
   };
  },
 };
 return p;
}

function createWaveContext(role,waveSpawners){
 const RoleTrialCore=require('../tools/role_trial_core.js');
 const events=[],owned=[],retired=[],createdCalls=[];
 const enemies=new Map(),encounterById=new Map(),dynamicOrdinals=new Map(),encounterActors=new Map();
 const waveSpawnerById=new Map(waveSpawners.map(w=>[w.spawner_id,w]));
 const waveEnemies=new Map(),waveRetiredIds=new Set(),waveRetiring=[],wavePeerState=new Map();
 const healthBackups=new Map();
 const tableObjects=new Map();
 let nextSlot=10,currentGroupOffset=0;
 function oiGroups(){
  const groups=new Map();
  for(const [slot,p]of tableObjects){
   if(p._isQueued()||(p._getObjFlags()&1))continue;
   if(!groups.has(p._oi))groups.set(p._oi,[]);
   groups.get(p._oi).push(slot);
  }
  return [...groups.entries()];
 }
 const ctx={
  CONFIG:{role,trial:'wave-test',frame_resource:9,width:20000,body:{num:1,oi:122,creation_id:1,addr:0x10001,layer:6},
   target_proxy:{num:2,oi:748,creation_id:1,addr:0x10002},initial_hit_ack:0,markers:[],wave_spawners:waveSpawners},
  RoleTrialCore,
  allowDeath:true,enemyLifecycle:false,combatOpen:true,hostAttack:null,peer:null,
  targets:null,authority:null,spawningHostPeerWave:false,
  program:{add:n=>({n,toString:()=>'prog:'+n})},
  rh:{
   add(off){
    if(off===0xe0)return {readPointer:()=>({sub:()=>({toUInt32:()=>currentGroupOffset})})};
    if(off===0x40)return {readU32:()=>64};
    if(off===0x54)return {readU32:()=>oiGroups().length};
    if(off===0x58)return {
     readPointer:()=>({
      add(byteOff){
       const index=(byteOff/0x92)|0,entry=oiGroups()[index];
       return {
        readU16:()=>entry?entry[0]:0,
        add(subOff){
         if(subOff===6)return {readS16:()=>entry&&entry[1].length?entry[1][0]:-1};
         if(subOff===0x10)return {readS32:()=>entry?entry[1].length:0};
         throw new Error('unexpected oil offset '+subOff);
        },
       };
      },
     }),
    };
    if(off===0x1278)return {
     readPointer:()=>({
      add:byteOff=>({readPointer:()=>tableObjects.get(byteOff/8)||{isNull:()=>true}}),
      readByteArray(bytes){
       const buf=new ArrayBuffer(bytes),view=new DataView(buf);
       for(const [slot]of tableObjects)if(slot*8+4<=bytes)view.setUint32(slot*8,0x10000+slot,true);
       return buf;
      },
     }),
    };
    throw new Error('unexpected rh offset '+off);
   },
  },
  ptr(address){
   const slot=address-0x10000;
   const p=tableObjects.get(slot);
   if(!p)throw new Error('missing ptr for slot '+slot);
   return p;
  },
  valid:(p,e)=>!!(p&&!p.isNull()&&p.readS16()===e.num&&p.add(0x12).readU16()===e.oi&&p.add(0x1a).readU16()===e.creation_id&&!p._isQueued()),
  show:p=>{if(p&&p._markShown)p._markShown();},
  enemies,encounterById,dynamicOrdinals,encounterActors,
  waveSpawners,waveSpawnerById,waveEnemies,waveRetiredIds,waveRetiring,wavePeerState,healthBackups,owned,
  send:msg=>events.push(msg),
  record:p=>({p,num:p.readS16(),oi:p.add(0x12).readU16(),creation_id:p.add(0x1a).readU16(),queued:false}),
  fixed:r=>((r.creation_id<<16)|(r.num&0xffff))>>>0,
  inTable:r=>!!(r&&r.p&&tableObjects.get(r.num)===r.p&&!r.p._isQueued()),
  ownNativeAttack(r){
   if(!owned.some(o=>o.num===r.num&&o.creation_id===r.creation_id)){
    r.hidden=false;r.oil=r.p.add(0x1c).readPointer();owned.push(r);
   }
  },
  retire(r){if(ctx.inTable(r)&&!r.queued){r._setQueued?r._setQueued():r.p._setQueued(true);r.queued=true;tableObjects.delete(r.num);retired.push(r);}},
  rememberHealth(r){if(!healthBackups.has(r.num+':'+r.creation_id))healthBackups.set(r.num+':'+r.creation_id,{r,hp:ctx.combatHP(r)});},
  maskNPC:()=>{},maskWorldFacts:()=>{},maskDeathSideEffects:()=>{},
  lethalFor:r=>Boolean(r&&r.wave_enemy),
  valueCell:(p,index)=>{
   if(!p._avs.has(index))throw new Error('trial numeric index outside live storage: '+index);
   return p.add(0x100).readPointer().add(index*16);
  },
  ensureValueCell:(p,index)=>{
   if(!p._avs.has(index))p._avs.set(index,0);
   return p.add(0x100).readPointer().add(index*16);
  },
  numericCell:c=>{
   const tag=c.readU32();
   if(tag===0)return c.add(8).readS32();
   if(tag===2)return c.add(8).readDouble();
   throw new Error('non-numeric cell');
  },
  number:(p,index)=>ctx.numericCell(ctx.valueCell(p,index)),
  create(hfii,oi,x,y,dir,flags,layer,b){
   createdCalls.push({hfii,oi,x,y,dir,flags,layer,b});
   const slot=nextSlot++,p=makeFakeMemoryObject(slot,oi,3,x,y,layer,{7:0,12:0});
   tableObjects.set(slot,p);
   return slot;
  },
  _setGroupOffset:off=>{currentGroupOffset=off;},
  _putObject:(slot,oi,cid,x,y,layer,avs)=>{
   const p=makeFakeMemoryObject(slot,oi,cid,x,y,layer,avs);
   tableObjects.set(slot,p);
   return p;
  },
  _tableObjects:tableObjects,
  _events:events,
  _retired:retired,
  _createdCalls:createdCalls,
 };

 const code=[
  fnSlice('function safeNumber(p,index){','function ownedSlots(){'),
  fnSlice('function setHP(r,hp){','function readBars(){'),
  fnSlice('function ensureWaveCombatTargets(){','function operation('),
 ].join('\n');
 vm.createContext(ctx);
 vm.runInContext(code,ctx);
 return ctx;
}

const PARASITE_SPAWNER={
 spawner_id:'wave-walking-parasite',spawner_oi:1160,enemy_oi:1158,hp_carrier_oi:null,
 companion_ois:[1159,1615],hfii:736,initialization_av:12,despawn_flag:4,
 layer_from_player:true,copy_y_to_av:24,spawn_av_init:{},
 spawn_actions:[{source_group:9803,offset:2508920,action_offset:2509388}],
 client_mask_groups:[{source_group:9803,offset:2508920}],
};

const MERMAID_SPAWNER={
 spawner_id:'wave-corridor-mermaid',spawner_oi:2528,enemy_oi:2527,hp_carrier_oi:1754,
 companion_ois:[1752,1753,1754,1755],hfii:8107,initialization_av:12,despawn_flag:null,
 layer_from_player:false,copy_y_to_av:null,spawn_av_init:{'12':-5},
 spawn_actions:[{source_group:13644,offset:3366632,action_offset:3366742}],
 client_mask_groups:[{source_group:13644,offset:3366632}],
};

test('host registerWaveBirth binds triggered wave enemies with pending initialization and monotonic ordinals',()=>{
 const ctx=createWaveContext('host',[PARASITE_SPAWNER,MERMAID_SPAWNER]);
 const p0=ctx._putObject(5,1158,2,2400,1200,6,{7:0,12:0});
 ctx._setGroupOffset(2508920);
 assert.equal(ctx.registerWaveBirth(p0),true);
 const r0=ctx.enemies.get(5);
 assert.equal(r0.id,'dynamic:wave:wave-walking-parasite:native:9803:2509388:0');
 assert.equal(r0.pending_initialization,true);
 assert.equal(r0.wave_enemy,true);
 assert.equal(ctx.combatHP(r0),0);

 const p1=ctx._putObject(6,1158,2,2450,1200,6,{7:0,12:0});
 assert.equal(ctx.registerWaveBirth(p1),true);
 assert.equal(ctx.enemies.get(6).id,'dynamic:wave:wave-walking-parasite:native:9803:2509388:1');

 // Non-wave group offset (e.g. normal map enemy group) must not claim wave ownership
 ctx._setGroupOffset(123456);
 const p2=ctx._putObject(7,1158,2,100,100,6,{7:100});
 assert.equal(ctx.registerWaveBirth(p2),false);
});

test('client syncWaveEnemies creates attached 1158, waits for init, arms targets, and tears down cleanly',()=>{
 const ctx=createWaveContext('client',[PARASITE_SPAWNER]);
 const state={
  id:'dynamic:wave:wave-walking-parasite:native:9803:2509388:0',
  oi:1158,x:2400,y:1200,layer:6,hp:120,
  spawn:{kind:'wave',parent_id:'wave-walking-parasite',event_point:'native:9803:2509388',ordinal:0,generation:1},
 };
 // Already dead host wave enemy must not be spawned on client
 ctx.syncWaveEnemies([{...state,hp:0}]);
 assert.equal(ctx._createdCalls.length,0);

 // Live host wave enemy creates attached OI 1158 via create(...) and writes AV24 = state.y
 ctx.syncWaveEnemies([state]);
 assert.equal(ctx._createdCalls.length,1);
 assert.deepEqual(ctx._createdCalls[0],{hfii:736,oi:1158,x:2400,y:1200,dir:-1,flags:0,layer:6,b:-1});
 const r=ctx.waveEnemies.get(state.id);
 assert(r&&r.hidden===false);
 assert.equal(r.p._avs.get(24),1200);
 assert.equal(r.pending_initialization,true);
 assert.equal(ctx.targets,null);

 // Still waiting for native G10311 init (AV12=1, AV7>0)
 ctx.syncWaveEnemies([state]);
 assert.equal(r.pending_initialization,true);
 assert.equal(ctx.targets,null);

 // Native init completes -> pending_initialization clears and target is armed
 r.p._avs.set(7,120);r.p._avs.set(12,1);
 const c1=ctx._putObject(20,1159,4,2400,1200,6,{4:ctx.fixed(r)});
 ctx.syncWaveEnemies([state]);
 assert.equal(r.pending_initialization,false);
 assert(ctx.targets&&ctx.targets.has(state.id));

 // Host despawns 1158 -> sets flag 4 first, then retires root + linked 1159 after 6 ticks
 ctx.syncWaveEnemies([]);
 assert.equal(ctx.waveEnemies.has(state.id),false);
 assert.equal(ctx.targets.has(state.id),false);
 assert.equal(Boolean(r.p._getFlagBits()&(1<<4)),true);
 assert.equal(ctx._retired.length,0);
 for(let i=0;i<6;i++)ctx.syncWaveEnemies([]);
 assert.deepEqual(ctx._retired.map(x=>x.oi).sort((a,b)=>a-b),[1158,1159]);
 assert(c1._isQueued()&&r.p._isQueued());
});

test('forced wave retirement unregisters only this enemy and its graphic before destruction',()=>{
 const spawner={...PARASITE_SPAWNER,unregister:{offset:987,registered_ois:[1158,1159]}};
 for(const role of ['host','client']){
  const ctx=createWaveContext(role,[spawner]);
  const r=ctx.record(ctx._putObject(10,1158,3,2400,1200,6,{7:38,12:1}));
  r.wave_spawner=spawner;
  const graphic=ctx._putObject(11,1159,4,2400,1200,6,{4:ctx.fixed(r)});
  const hitbox=ctx._putObject(12,1615,5,2400,1200,6,{4:ctx.fixed(r)});
  const other=ctx._putObject(13,1159,6,2400,1200,6,{4:ctx.fixed(r)+1});
  let runs=0;
  ctx.eventRegistrar=()=>({oi:738});
  ctx.attackDomain=offset=>({run(bindings){
   assert.equal(offset,987);
   assert.equal(ctx._retired.length,0);
   assert.equal(bindings.get(738)[0].oi,738);
   assert.equal(bindings.get(1158)[0],r);
   assert.equal(bindings.get(1159).length,1);
   assert.equal(bindings.get(1159)[0].p,graphic);
   assert.equal(bindings.has(1615),false);
   runs++;
  }});
  ctx.retireWaveCompanionAndRoot(r);
  ctx.retireWaveCompanionAndRoot(r);
  assert.equal(runs,1);
  assert(r.p._isQueued()&&graphic._isQueued()&&hitbox._isQueued());
  assert.equal(other._isQueued(),false);
 }
});

test('forced wave retirement skips ForEach unregister during frame teardown (!current) and catches registrar loss while closing',()=>{
 const spawner={...PARASITE_SPAWNER,unregister:{offset:987,registered_ois:[1158,1159]}};
 // 1. Frame already tearing down (!current()) -> skip attackDomain, still retire companions and root
 {
  const ctx=createWaveContext('host',[spawner]);
  ctx.current=()=>false;
  const r=ctx.record(ctx._putObject(10,1158,3,2400,1200,6,{7:38,12:1}));
  r.wave_spawner=spawner;
  const graphic=ctx._putObject(11,1159,4,2400,1200,6,{4:ctx.fixed(r)});
  let runs=0;
  ctx.eventRegistrar=()=>{throw new Error('should not be called when !current()');};
  ctx.attackDomain=()=>({run(){runs++;}});
  ctx.retireWaveCompanionAndRoot(r);
  assert.equal(runs,0);
  assert(r.p._isQueued()&&graphic._isQueued());
 }
 // 2. Closing cleanup with expired registrar -> catch so cleanup() never aborts unmasking
 {
  const ctx=createWaveContext('client',[spawner]);
  ctx.current=()=>true;
  ctx.closing=true;
  const r=ctx.record(ctx._putObject(10,1158,3,2400,1200,6,{7:38,12:1}));
  r.wave_spawner=spawner;
  const graphic=ctx._putObject(11,1159,4,2400,1200,6,{4:ctx.fixed(r)});
  ctx.eventRegistrar=()=>{throw new Error('native ForEach registrar expired');};
  ctx.retireWaveCompanionAndRoot(r);
  assert(r.p._isQueued()&&graphic._isQueued());
 }
});

test('corridor mermaid writes initial AV12=-5, reads/writes HP strictly on 1754 without altering 2527.AV7',()=>{
 const ctx=createWaveContext('client',[MERMAID_SPAWNER]);
 const state={
  id:'dynamic:wave:wave-corridor-mermaid:native:13644:3366742:0',
  oi:2527,x:12650,y:1440,layer:6,hp:350,
  spawn:{kind:'wave',parent_id:'wave-corridor-mermaid',event_point:'native:13644:3366742',ordinal:0,generation:1},
 };
 ctx.syncWaveEnemies([state]);
 const r=ctx.waveEnemies.get(state.id);
 assert.equal(r.p._avs.get(12),-5);
 r.p._avs.set(7,999); // sentinel AI scratch in 2527.AV7

 // Before 1754 exists, combatHP is 0 and setHP is a safe no-op that never overwrites 2527.AV7
 assert.equal(ctx.combatHP(r),0);
 ctx.setHP(r,200);
 assert.equal(r.p._avs.get(7),999);

 // Native G28071 creates companions including 1754 with AV4 = fixed(2527) and G28099 sets AV12 = 5
 const hpCarrier=ctx._putObject(30,1754,5,12650,1440,6,{4:ctx.fixed(r),7:350});
 r.p._avs.set(12,5);
 ctx.syncWaveEnemies([state]);
 assert.equal(r.pending_initialization,false);
 assert.equal(ctx.combatHP(r),350);
 ctx.setHP(r,180);
 assert.equal(hpCarrier._avs.get(7),180);
 assert.equal(r.p._avs.get(7),999,'2527.AV7 must never be clobbered by setHP');

 // Immediate cleanup removes both 2527 and linked 1754
 ctx.retireAllClientWaveEnemies();
 assert.deepEqual(ctx._retired.map(x=>x.oi).sort((a,b)=>a-b),[1754,2527]);
});

test('destructionHook ignores natural destruction of wave_enemy and wave_companion actors',()=>{
 const start=source.indexOf('const destructionHook='),end=source.indexOf('\nrpc.exports=',start);
 assert(start>=0&&end>start);
 const waveRoot={num:5,creation_id:7,oi:1158,id:'dynamic:wave:wave-walking-parasite:native:9803:2509388:0',hidden:false,queued:false,wave_enemy:true};
 const waveComp={num:6,creation_id:7,oi:1159,hidden:false,queued:false,wave_companion:true};
 for(const r of [waveRoot,waveComp]){
  let hook;const cleanups=[];
  const enemies=new Map([[waveRoot.num,waveRoot]]),waveEnemies=new Map([[waveRoot.id,waveRoot]]),waveRetiredIds=new Set(),targets=new Set([waveRoot.id]);
  const ctx={complete:false,started:true,closing:false,current:()=>true,game:{base:{add:n=>n}},
   Interceptor:{attach:(_address,callbacks)=>{hook=callbacks;}},owned:[r],
   CONFIG:{body:{num:1},visual:{num:2}},encounterActors:new Map(),encounterById:new Map(),
   enemies,waveEnemies,waveRetiredIds,targets,
   inTable:()=>true,hostAttack:null,EncounterAttackCore:require('../tools/encounter_attack_core.js'),
   valid:()=>true,ptr:n=>n,reinsert:()=>{},cleanup:reason=>cleanups.push(reason),finish:()=>{},send:()=>{}};
  vm.createContext(ctx);vm.runInContext(source.slice(start,end),ctx);
  const inv={context:{ecx:{toInt32:()=>r.num}}};
  hook.onEnter.call(inv);hook.onLeave.call(inv);
  assert.deepEqual(cleanups,[]);
  assert.equal(r.queued,true);
  if(r.wave_enemy){
   assert.equal(waveEnemies.size,0);
   assert.equal(targets.size,0);
   assert.equal(waveRetiredIds.has(waveRoot.id),true);
  }
 }
});

test('host stepHostWaveSpawners spawns proximity parasite for distant client, charges cooldown, and preserves native host waves',()=>{
 const peerParasite={
  ...PARASITE_SPAWNER,
  show_on_spawn:false,
  peer_trigger:{
   kind:'proximity',max_live:2,charge_ticks:150,precharge_cap:125,cooldown_oi:1161,
   cooldown_ticks:150,range_x:320,range_y:176,x_jitter:150,
   triggers:[{handle:714,x:2400,y:1200,layer:11}],
  },
 };
 const ctx=createWaveContext('host',[peerParasite]);
 ctx._putObject(1,122,1,500,500,6,{});
 ctx._putObject(2,748,1,500,500,6,{});
 const cd=ctx._putObject(4,1161,1,0,0,0,{0:0});

 // Client approaches trigger along same Y outside range_x -> precharges to 125 and stops
 ctx.peer={resource:9,character:{hp:100},target_pose:{proxy_x:1900,proxy_y:1200}};
 for(let i=0;i<140;i++)ctx.stepHostWaveSpawners();
 assert.equal(ctx._createdCalls.length,0);
 assert.equal(ctx.wavePeerState.get('wave-walking-parasite').timers.get(714),125);

 // Client steps into (320, 176) range -> 24 more ticks still no spawn, 25th tick spawns OI 1158 with AV24=trigger.y
 ctx.peer.target_pose={proxy_x:2200,proxy_y:1200};
 for(let i=0;i<24;i++)ctx.stepHostWaveSpawners();
 assert.equal(ctx._createdCalls.length,0);
 ctx.stepHostWaveSpawners();
 assert.equal(ctx._createdCalls.length,1);
 assert.equal(ctx._createdCalls[0].oi,1158);
 assert.equal(ctx._createdCalls[0].y,1200);
 assert.equal(ctx._createdCalls[0].layer,6);
 assert.equal(cd._avs.get(0),150);

 // Cooldown 1161.AV0 > 0 blocks immediate re-spawn even when client remains inside trigger
 for(let i=0;i<160;i++)ctx.stepHostWaveSpawners();
 assert.equal(ctx._createdCalls.length,1);

 // When host is ALSO inside the same trigger range after cooldown clears, stepHostWaveSpawners defers to native G9803
 cd._avs.set(0,0);
 ctx._putObject(2,748,1,2350,1200,6,{});
 for(let i=0;i<160;i++)ctx.stepHostWaveSpawners();
 assert.equal(ctx._createdCalls.length,1);

 // Adding a non-owned native wave enemy + retiring peer-owned waves on host keeps the native one alive
 const nativeRoot=ctx._putObject(8,1158,2,2350,1200,6,{7:100,12:1});
 ctx._setGroupOffset(2508920);
 assert.equal(ctx.registerWaveBirth(nativeRoot),true);
 ctx.retireAllClientWaveEnemies(true);
 assert.equal(nativeRoot._isQueued(),false);
 assert.equal(ctx._retired.filter(r=>r.oi===1158&&r.wave_owned).length,1);
});

test('host stepHostWaveSpawners drives corridor mermaid for client and retires stranded peer mermaids',()=>{
 const peerMermaid={
  ...MERMAID_SPAWNER,
  show_on_spawn:true,
  spawn_actions:[
   {source_group:13644,offset:3366632,action_offset:3366742,direction:6,x_min:-80,x_max:280},
   {source_group:13645,offset:3367022,action_offset:3367132,direction:4,x_min:-280,x_max:80},
  ],
  peer_trigger:{
   kind:'corridor',min_x:12704,max_x_av:5,max_y:1312,
   interval_av:1,max_live_av:2,live_count_av:3,fallback_y:1440,fallback_layer:6,
  },
 };
 const ctx=createWaveContext('host',[peerMermaid]);
 ctx._putObject(1,122,1,1000,2000,6,{});
 ctx._putObject(2,748,1,1000,2000,6,{});
 ctx._putObject(3,2528,1,12704,1440,6,{1:10,2:1,3:0,5:14000});

 // Client enters corridor from left -> spawns after interval=10 ticks with AV12=-5 and show()
 ctx.peer={resource:9,character:{hp:100},target_pose:{proxy_x:12704,proxy_y:1100}};
 for(let i=0;i<9;i++)ctx.stepHostWaveSpawners();
 assert.equal(ctx._createdCalls.length,0);
 ctx.peer.target_pose={proxy_x:12800,proxy_y:1100};
 ctx.stepHostWaveSpawners();
 assert.equal(ctx._createdCalls.length,1);
 const mermaidRec=[...ctx.waveEnemies.values()][0];
 assert.equal(mermaidRec.p._avs.get(12),-5);
 assert.equal(mermaidRec.p._wasShown(),true);
 assert.equal(mermaidRec.wave_peer_triggered,true);

 // Respects max_live=1 while client keeps walking in corridor
 for(let i=0;i<20;i++)ctx.stepHostWaveSpawners();
 assert.equal(ctx._createdCalls.length,1);

 // Once companion 1754 initializes it and BOTH players leave far away, stranded peer mermaid is retired
 mermaidRec.p._avs.set(12,5);
 mermaidRec.pending_initialization=false;
 ctx._putObject(35,1754,2,12900,1440,6,{4:ctx.fixed(mermaidRec),7:300});
 ctx.peer.target_pose={proxy_x:2000,proxy_y:2000};
 ctx.stepHostWaveSpawners();
 assert.equal(mermaidRec.p._isQueued(),true);
 assert.equal(ctx.waveEnemies.size,0);
});

test('proximity cluster clamps virtual camera to trigger bounds so client never spawns underground',()=>{
 const peerParasite={
  ...PARASITE_SPAWNER,
  show_on_spawn:false,
  peer_trigger:{
   kind:'proximity',max_live:2,charge_ticks:150,precharge_cap:125,cooldown_oi:1161,
   cooldown_ticks:150,range_x:320,range_y:176,x_jitter:150,
   triggers:[
    {handle:714,x:2400,y:1200,layer:11},
    {handle:1092,x:3040,y:1200,layer:11},
    {handle:715,x:3680,y:1200,layer:11},
   ],
  },
 };
 const ctx=createWaveContext('host',[peerParasite]);
 ctx._putObject(1,122,1,500,500,6,{});
 ctx._putObject(2,748,1,500,500,6,{});
 const cd=ctx._putObject(4,1161,1,0,0,0,{0:0});

 const cases=[
  {px:2092,py:1113,rand:0,expectedX:2250,lo:2250,hi:2550},
  {px:2092,py:1113,rand:0.9999,expectedX:2550,lo:2250,hi:2550},
  {px:3040,py:1200,rand:0,expectedX:2890,lo:2890,hi:3190},
  {px:3952,py:1119,rand:0.9999,expectedX:3830,lo:3530,hi:3830},
  {px:3952,py:1119,rand:0,expectedX:3530,lo:3530,hi:3830},
 ];
 const origRandom=vm.runInContext('Math.random',ctx);
 const ctxMath=vm.runInContext('Math',ctx);
 try{
  for(const c of cases){
   cd._avs.set(0,0);
   for(const [id,r]of [...ctx.waveEnemies])ctx.retireWaveRecord(id,r,true);
   for(const s of ctx.wavePeerState.values()){s.timers.clear();s.lastPeerPos=null;}
   ctx.peer={resource:9,character:{hp:100},target_pose:{proxy_x:c.px,proxy_y:c.py}};
   ctxMath.random=()=>c.rand;
   for(let i=0;i<150;i++)ctx.stepHostWaveSpawners();
   const created=ctx._createdCalls[ctx._createdCalls.length-1];
   assert.equal(created.x,c.expectedX);
   assert(created.x>=c.lo&&created.x<=c.hi,'spawnX outside room camera jitter bounds');
  }
 }finally{
  ctxMath.random=origRandom;
 }
});

test('proximity containment despawns and drains on boundary exit, empty zone, peer death, and screen distance',()=>{
 const peerParasite={
  ...PARASITE_SPAWNER,
  show_on_spawn:false,
  peer_trigger:{
   kind:'proximity',max_live:2,charge_ticks:10,precharge_cap:5,cooldown_oi:1161,
   cooldown_ticks:10,range_x:320,range_y:176,x_jitter:150,
   triggers:[
    {handle:714,x:2400,y:1200,layer:11},
    {handle:1092,x:3040,y:1200,layer:11},
    {handle:715,x:3680,y:1200,layer:11},
   ],
  },
 };

 function makeEnv(){
  const ctx=createWaveContext('host',[peerParasite]);
  ctx._putObject(1,122,1,1824,1209,6,{});
  ctx._putObject(2,748,1,1824,1209,6,{});
  ctx._putObject(4,1161,1,0,0,0,{0:0});
  return ctx;
 }

 function spawnAndInitPeer(ctx,px=2400,py=1200){
  ctx.peer={resource:9,character:{hp:100},target_pose:{proxy_x:px,proxy_y:py}};
  for(let i=0;i<10;i++)ctx.stepHostWaveSpawners();
  const r=[...ctx.waveEnemies.values()][ctx.waveEnemies.size-1];
  r.pending_initialization=false;r.p._avs.set(7,38);r.p._avs.set(12,1);
  const comp=ctx._putObject(r.num+50,1159,9,r.p._getX(),1200,6,{4:ctx.fixed(r)});
  return {r,comp};
 }

 // 1. Leaving zone bounds retires both peer-triggered and host-native parasites via Flag 4 + drain
 {
  const ctx=makeEnv();
  // Spawn peer-triggered while host is outside, then move host inside & register native wave
  const {r:rPeer,comp:cPeer}=spawnAndInitPeer(ctx,2400,1200);
  ctx._putObject(2,748,1,2400,1200,6,{});
  const natP=ctx._putObject(9,1158,5,2400,1200,6,{7:38,12:1});
  ctx._setGroupOffset(2508920);
  assert.equal(ctx.registerWaveBirth(natP),true);
  const rNat=ctx.waveEnemies.get('dynamic:wave:wave-walking-parasite:native:9803:2509388:1');
  rNat.pending_initialization=false;
  const cNat=ctx._putObject(55,1159,10,2400,1200,6,{4:ctx.fixed(rNat)});

  rPeer.p._setX(2040); // < 2080 - 32
  rNat.p._setX(4040);  // > 4000 + 32
  ctx.stepHostWaveSpawners();
  assert.equal(Boolean(rPeer.p._getFlagBits()&(1<<4)),true);
  assert.equal(Boolean(rNat.p._getFlagBits()&(1<<4)),true);
  assert.equal(ctx.waveEnemies.size,0);
  for(let i=0;i<6;i++)ctx.stepHostWaveSpawners();
  assert(rPeer.p._isQueued()&&cPeer._isQueued());
  assert(rNat.p._isQueued()&&cNat._isQueued());
 }

 // 2. Client leaving zone while host is in another room despawns and drains
 {
  const ctx=makeEnv();
  const {r,comp}=spawnAndInitPeer(ctx,2400,1200);
  ctx.peer.target_pose={proxy_x:1972,proxy_y:1115};
  ctx.stepHostWaveSpawners();
  assert.equal(Boolean(r.p._getFlagBits()&(1<<4)),true);
  assert.equal(ctx.waveEnemies.size,0);
  for(let i=0;i<6;i++)ctx.stepHostWaveSpawners();
  assert(r.p._isQueued()&&comp._isQueued());
 }

 // 3. Client death while host is in another room despawns and drains
 {
  const ctx=makeEnv();
  const {r,comp}=spawnAndInitPeer(ctx,2400,1200);
  ctx.peer.character.hp=0;
  ctx.stepHostWaveSpawners();
  assert.equal(Boolean(r.p._getFlagBits()&(1<<4)),true);
  assert.equal(ctx.waveEnemies.size,0);
  for(let i=0;i<6;i++)ctx.stepHostWaveSpawners();
  assert(r.p._isQueued()&&comp._isQueued());
 }

 // 4. Wide multi-screen zone enforces > 640px screen-distance despawn
 {
  const ctx=makeEnv();
  ctx._putObject(1,122,1,500,500,6,{});
  ctx._putObject(2,748,1,500,500,6,{});
  const {r,comp}=spawnAndInitPeer(ctx,2400,1200);
  r.p._setX(2400);
  ctx.peer.target_pose={proxy_x:3200,proxy_y:1200};
  ctx.stepHostWaveSpawners();
  assert.equal(Boolean(r.p._getFlagBits()&(1<<4)),true);
  assert.equal(ctx.waveEnemies.size,0);
  for(let i=0;i<6;i++)ctx.stepHostWaveSpawners();
  assert(r.p._isQueued()&&comp._isQueued());
 }
});

test('proximity peer jump resets accumulated precharge timers',()=>{
 const peerParasite={
  ...PARASITE_SPAWNER,
  show_on_spawn:false,
  peer_trigger:{
   kind:'proximity',max_live:2,charge_ticks:150,precharge_cap:125,cooldown_oi:1161,
   cooldown_ticks:150,range_x:320,range_y:176,x_jitter:150,
   triggers:[{handle:714,x:2400,y:1200,layer:11}],
  },
 };
 const ctx=createWaveContext('host',[peerParasite]);
 ctx._putObject(1,122,1,500,500,6,{});
 ctx._putObject(2,748,1,500,500,6,{});
 ctx._putObject(4,1161,1,0,0,0,{0:0});
 ctx.peer={resource:9,character:{hp:100},target_pose:{proxy_x:1900,proxy_y:1200}};
 for(let i=0;i<130;i++)ctx.stepHostWaveSpawners();
 assert.equal(ctx.wavePeerState.get('wave-walking-parasite').timers.get(714),125);

 // Jump >= 351px directly into range -> clears old precharge before ticking to 1
 ctx.peer.target_pose={proxy_x:2260,proxy_y:1200};
 ctx.stepHostWaveSpawners();
 assert.equal(ctx.wavePeerState.get('wave-walking-parasite').timers.get(714),1);
 assert.equal(ctx._createdCalls.length,0);
});

test('corridor mermaid uses signed direction bounds, clamps to [min_x, maxX], and cleans up on death or out-of-corridor',()=>{
 const peerMermaid={
  ...MERMAID_SPAWNER,
  show_on_spawn:true,
  spawn_actions:[
   {source_group:13644,offset:3366632,action_offset:3366742,direction:6,x_min:-80,x_max:280},
   {source_group:13645,offset:3367022,action_offset:3367132,direction:4,x_min:-280,x_max:80},
  ],
  peer_trigger:{
   kind:'corridor',min_x:12704,max_x_av:5,max_y:1312,
   interval_av:1,max_live_av:5,live_count_av:3,fallback_y:1440,fallback_layer:6,
  },
 };
 // dir=6 signed bounds [-80, 280] + virtualCamX clamp at left edge
 {
  const ctx=createWaveContext('host',[peerMermaid]);
  const ctxMath=vm.runInContext('Math',ctx),origRandom=ctxMath.random;
  try{
   ctx._putObject(1,122,1,1000,2000,6,{});
   ctx._putObject(2,748,1,1000,2000,6,{});
   const spObj=ctx._putObject(3,2528,1,12704,1440,6,{1:1,2:5,3:0,5:14000});
   ctx.peer={resource:9,character:{hp:100},target_pose:{proxy_x:12704,proxy_y:1100}};
   ctxMath.random=()=>0;
   ctx.stepHostWaveSpawners();
   assert.equal(ctx._createdCalls[0].x,12944); // 13024 - 80
   ctxMath.random=()=>0.9999;
   ctx.stepHostWaveSpawners();
   assert.equal(ctx._createdCalls[1].x,13304); // 13024 + 280
   // Tight corridor upper clamp
   spObj._avs.set(5,13200);
   ctx.peer.target_pose={proxy_x:13150,proxy_y:1100};
   ctx.stepHostWaveSpawners();
   assert.equal(ctx._createdCalls[2].x,13200);
  }finally{ctxMath.random=origRandom;}
 }

 // dir=4 signed bounds [-280, 80] + left clamp + out-of-corridor + peer death cleanup
 {
  const ctx=createWaveContext('host',[peerMermaid]);
  const ctxMath=vm.runInContext('Math',ctx),origRandom=ctxMath.random;
  try{
   ctx._putObject(1,122,1,1000,2000,6,{});
   ctx._putObject(2,748,1,1000,2000,6,{});
   const spObj=ctx._putObject(3,2528,1,12704,1440,6,{1:1,2:5,3:0,5:14000});
   // Approach from right to lock dir=4, then step inside
   ctx.peer={resource:9,character:{hp:100},target_pose:{proxy_x:14000,proxy_y:1100}};
   ctx.stepHostWaveSpawners();
   ctx.peer.target_pose={proxy_x:13950,proxy_y:1100};
   ctxMath.random=()=>0;
   ctx.stepHostWaveSpawners();
   assert.equal(ctx._createdCalls[0].x,13400); // 13680 - 280
   ctxMath.random=()=>0.9999;
   ctx.stepHostWaveSpawners();
   assert.equal(ctx._createdCalls[1].x,13760); // 13680 + 80
   // Out of corridor retires immediately even while peer is alive inside
   const [m0,m1]=[...ctx.waveEnemies.values()];
   m0.pending_initialization=false;m1.pending_initialization=false;
   m0.p._avs.set(12,5);m1.p._avs.set(12,5);
   const h0=ctx._putObject(40,1754,2,m0.p._getX(),1440,6,{4:ctx.fixed(m0),7:300});
   const h1=ctx._putObject(41,1754,2,m1.p._getX(),1440,6,{4:ctx.fixed(m1),7:300});
   m0.p._setX(12400); // < min_x - 200
   ctx.peer.target_pose={proxy_x:13500,proxy_y:1100}; // keep peer alive inside & near m1
   spObj._avs.set(1,10); // avoid extra spawn on containment-check tick
   ctx.stepHostWaveSpawners();
   assert.equal(m0.p._isQueued(),true);
   assert.equal(h0._isQueued(),true);
   assert.equal(m1.p._isQueued(),false);

   // Tight left clamp
   spObj._avs.set(1,1);
   spObj._avs.set(5,12900);
   ctx.peer.target_pose={proxy_x:12800,proxy_y:1100};
   ctxMath.random=()=>0;
   ctx.stepHostWaveSpawners();
   assert.equal(ctx._createdCalls.length,3);
   assert.equal(ctx._createdCalls[2].x,12704); // max(12704, 12800 - 280)

   // Peer death retires remaining initialized mermaids while host is elsewhere
   const m2=[...ctx.waveEnemies.values()].find(r=>r!==m1);
   m2.pending_initialization=false;
   const h2=ctx._putObject(42,1754,2,m2.p._getX(),1440,6,{4:ctx.fixed(m2),7:300});
   ctx.peer.character.hp=0;
   ctx.stepHostWaveSpawners();
   assert.equal(ctx.waveEnemies.size,0);
   assert(m1.p._isQueued()&&h1._isQueued()&&m2.p._isQueued()&&h2._isQueued());
  }finally{ctxMath.random=origRandom;}
 }
});
