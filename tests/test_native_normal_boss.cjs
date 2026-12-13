const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const ROOT=path.resolve(__dirname,'..');
const ROLE_TRIAL_SOURCE=fs.readFileSync(path.join(ROOT,'tools/native_role_trial.js'),'utf8');

function fnSlice(startMarker,endMarker){
 const start=ROLE_TRIAL_SOURCE.indexOf(startMarker);
 assert.notEqual(start,-1,'missing start marker: '+startMarker);
 const end=ROLE_TRIAL_SOURCE.indexOf(endMarker,start);
 assert.notEqual(end,-1,'missing end marker: '+endMarker);
 return ROLE_TRIAL_SOURCE.slice(start,end);
}

function makeFakeObject(slot,oi,x=100,y=200,{hfii=1,creationId=1,layer=6,hp=500,av12=1,av8=0,av13=0,av4=0,flags=0,objFlags=0}={}){
 const values=new Map([[2,0],[4,av4],[7,hp],[8,av8],[12,av12],[13,av13]]);
 let curX=x,curY=y,curFlags=flags>>>0,curObjFlags=objFlags>>>0,queued=false,rcChanged=0,anim={anim:1,dir:2,frame:3,sx:1,sy:1,ang:0},spr={effect:0,param:0,flags:0x20};
 const valueCellAt=index=>({
  readU32:()=>0,
  add(off){
   if(off!==8)throw new Error('unexpected cell offset '+off);
   return {
    readS32:()=>values.get(index)||0,
    writeS32:v=>{values.set(index,v|0);},
    readDouble:()=>values.get(index)||0,
    writeDouble:v=>{values.set(index,v);},
   };
  },
  writeU32:()=>{},
 });
 const valueArray={
  add(byteOff){
   const index=(byteOff/16)|0;
   return valueCellAt(index);
  },
 };
 const p={
  _slot:slot,_oi:oi,_hfii:hfii,_creationId:creationId,_layer:layer,_values:values,
  _getX:()=>curX,_getY:()=>curY,_setPos:(nx,ny)=>{curX=nx;curY=ny;rcChanged=1;},
  _getRcChanged:()=>rcChanged,_setRcChanged:v=>{rcChanged=v|0;},
  _getFlags:()=>curFlags>>>0,_setFlags:f=>{curFlags=f>>>0;},
  _getObjFlags:()=>curObjFlags,_setObjFlags:f=>{curObjFlags=f|0;},
  _isQueued:()=>queued,_setQueued:v=>{queued=!!v;},
  _getAnim:()=>({...anim}),
  _getSpr:()=>({...spr}),_setSpr:(e,pm)=>{spr.effect=e>>>0;spr.param=pm>>>0;},
  _getSprFlags:()=>spr.flags,_setSprFlags:f=>{spr.flags=f&0xffff;},
  isNull:()=>false,
  equals:other=>!!other&&other._slot===slot,
  readS16:()=>slot,
  toUInt32:()=>0x10000+slot,
  add(off){
   return {
    add:sub=>p.add(off+sub),
    readS16:()=>off===0x18?2:0,
    readU16:()=>{
     if(off===0x10)return hfii;
     if(off===0x12)return oi;
     if(off===0x1a)return creationId;
     if(off===0x7c)return curObjFlags;
     if(off===0x1c0)return spr.flags;
     return 0;
    },
    writeU16:v=>{if(off===0x7c)curObjFlags=v;else if(off===0x1c0)spr.flags=v&0xffff;},
    readU32:()=>{
     if(off===4)return 0x200;
     if(off===0x80)return 0x100;
     if(off===0x84)return layer;
     if(off===0xb8)return 0x140;
     if(off===0xbc)return 0x1a0;
     if(off===0x104)return 64;
     if(off===0x168)return curFlags>>>0;
     if(off===0x1b8)return spr.effect>>>0;
     if(off===0x1bc)return spr.param>>>0;
     return 0;
    },
    writeU32:v=>{
     if(off===0x168)curFlags=v>>>0;
     else if(off===0x1b8)spr.effect=v>>>0;
     else if(off===0x1bc)spr.param=v>>>0;
    },
    readS32:()=>{
     if(off===0x4c)return curX;
     if(off===0x54)return curY;
     if(off===0xfc)return rcChanged;
     if(off===0xec||off===0x144||off===0x158)return anim.dir;
     if(off===0x140||off===0x150)return anim.anim;
     if(off===0x18c||off===0x184)return anim.frame;
     return 0;
    },
    writeS32:v=>{
     if(off===0x140)anim.anim=v;
     else if(off===0x144||off===0xec)anim.dir=v;
     else if(off===0x18c)anim.frame=v;
     else if(off===0xfc)rcChanged=v|0;
    },
    readFloat:()=>{
     if(off===0xe0)return anim.sx;
     if(off===0xe4)return anim.sy;
     if(off===0xe8)return anim.ang;
     return 0;
    },
    writeFloat:v=>{
     if(off===0xe0)anim.sx=v;
     else if(off===0xe4)anim.sy=v;
     else if(off===0xe8)anim.ang=v;
    },
    readPointer:()=>{
     if(off===0x1c)return {toString:()=>'oil:'+oi};
     if(off===0x100)return valueArray;
     if(off===0xd4)return {isNull:()=>false,toString:()=>'sprite:'+oi};
     return null;
    },
   };
  },
 };
 return p;
}

function makeProgramMemory(size=4096){
 const buf=Buffer.alloc(size);
 // Put authentic Never condition (size=16, oi=-1, opcode=-42) at offset 64:
 const NEVER_OFF=64;
 buf.writeUInt16LE(16,NEVER_OFF);
 buf.writeInt16LE(-1,NEVER_OFF+2);
 buf.writeInt16LE(-42,NEVER_OFF+4);
 for(let i=6;i<16;i++)buf[NEVER_OFF+i]=0x5a;
 function makePtr(offset){
  return {
   _off:offset,
   equals:other=>!!other&&other._off===offset,
   sub:base=>({toInt32:()=>offset-base._off}),
   add:n=>makePtr(offset+n),
   readU16:()=>buf.readUInt16LE(offset),
   writeU16:v=>buf.writeUInt16LE(v&0xffff,offset),
   readS16:()=>buf.readInt16LE(offset),
   readByteArray:len=>Uint8Array.from(buf.subarray(offset,offset+len)).buffer,
   writeByteArray:arr=>{Buffer.from(arr).copy(buf,offset);},
  };
 }
 return {buf,NEVER_OFF,program:makePtr(0),makePtr};
}

function baseSnapshot(role,cfg,overrides={}){
 return {
  schema:'bloodroot.original_role_trial.v1',
  trial:cfg.trial,
  role,
  epoch:1,
  combat_generation:overrides.combat_generation??1,
  sequence:overrides.sequence??1,
  ack:0,
  resource:cfg.frame_resource,
  dat:cfg.dat_sha256,
  pose:{x:100,y:200,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0},
  target_pose:null,
  character:{
   weapon:1,category:0,hp:100,max_hp:100,mp:10,max_mp:10,level:5,currency:0,
   attributes:[1,1,1,1,1,1],equipment:new Array(14).fill(0),skill_rewards:new Array(7).fill(0),
   inventory:new Array(150).fill(0),item_state:new Array(50).fill(0),
  },
  enemies:[],
  effects:[],
  weapons:[],
  hits:[],
  attacks:[],
  casts:[],
  active_keys:[],
  receipts:[],
  facts:null,
  bars:null,
  absorption:null,
  ...overrides,
 };
}

test('RoleTrialCore validates Host normal_boss with visual_pose and boss_state and rejects malformed variants',()=>{
 const RoleTrialCore=require('../tools/role_trial_core.js');
 const cfg={
  trial:'boss-validate',
  frame_resource:14,
  width:25000,
  height:5000,
  dat_sha256:'a'.repeat(64),
  body:{layer:6},
  markers:[],
  encounters:[],
  wave_spawners:[],
  normal_bosses:[{
   boss_id:'yuris-r14',
   main_oi:2383,
   combat_birth_groups:[{source_group:18970,action_offset:100}],
  }],
  weapon_images:[],
  effect_templates:[],
  allow_death:true,
  enemy_lifecycle:true,
  epoch:1,
 };
 const row={
  id:'dynamic:boss:yuris-r14:native:18970:100:0',
  oi:2383,
  x:16800,
  y:1100,
  layer:6,
  hp:0,
  phase:2,
  flags:0x80000000,
  absorbed:0,
  state:'dead',
  spawn:{kind:'normal_boss',parent_id:'yuris-r14',event_point:'native:18970:100',ordinal:0,generation:1},
  visual_pose:{x:16800,y:1100,animation:4,direction:1,frame:2,scale_x:1,scale_y:1,angle:0},
  boss_state:{gate_locked:true,config_av8:2,config_av13:50,form_flags:0x100},
 };
 const snap=baseSnapshot('host',cfg,{enemies:[row],active_keys:[row.id]});
 assert.doesNotThrow(()=>RoleTrialCore.validate(snap,cfg,'host'));

 const clientSnap=baseSnapshot('client',cfg,{enemies:[row],active_keys:[row.id]});
 assert.throws(()=>RoleTrialCore.validate(clientSnap,cfg,'client'),/client cannot export/);

 const badProv=baseSnapshot('host',cfg,{enemies:[{...row,oi:9999}],active_keys:[row.id]});
 assert.throws(()=>RoleTrialCore.validate(badProv,cfg,'host'),/normal boss family/);

 const badState=baseSnapshot('host',cfg,{
  enemies:[{...row,boss_state:{gate_locked:true,config_av8:9999,config_av13:0,form_flags:0}}],
  active_keys:[row.id],
 });
 assert.throws(()=>RoleTrialCore.validate(badState,cfg,'host'),/invalid normal boss state/);
});

function createBossVm(role,bosses,downPolicy,extra={}){
 const RoleTrialCore=require('../tools/role_trial_core.js');
 const mem=makeProgramMemory(4096);
 const tableObjects=new Map();
 const owned=[],events=[],enemies=new Map(),dynamicOrdinals=new Map(),encounterActors=new Map();
 const encounterById=new Map(),healthBackups=new Map(),masked=[],conditionBackups=[];
 const waveEnemies=new Map(),waveRetiredIds=new Set(),waveRetiring=[];
 const companionPoseMirrored=new Map(),normalBossVisualMirrored=new Map(),normalBossHitboxMirrored=new Map(),encounterVisualMirrored=new Map(),normalBossDefeated=new Map(),hostDefeatedBossBroadcast=new Map();
 const hiddenCalls=[],shownCalls=[],flushedSprites=[];
 let nextSlot=10,localHp=extra.localHp??100,peerState=extra.peer??null;

 const ctx={
  CONFIG:{
   role,trial:'boss-vm',frame_resource:extra.resource??14,width:extra.width??25000,height:5000,
   body:{num:1,oi:122,creation_id:1,addr:0x10001,layer:6},
   visual:{num:2,oi:937,creation_id:1,addr:0x10002},
   initial_hit_ack:0,markers:[],encounters:[],wave_spawners:[],
   normal_bosses:bosses,boss_down_policy:downPolicy,
   attack_never_condition:mem.NEVER_OFF,
  },
  RoleTrialCore,allowDeath:true,enemyLifecycle:true,combatOpen:true,rescuePreludeLive:false,hostAttack:null,
  peer:peerState,targets:null,authority:null,program:mem.program,
  rh:{
   add(off){
    if(off===0xe0)return {readPointer:()=>({sub:()=>({toUInt32:()=>extra.groupOffset??0})})};
    if(off===0x40)return {readU32:()=>128};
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
  ptr:addr=>tableObjects.get(addr-0x10000),
  record:p=>({p,num:p._slot,oi:p._oi,creation_id:p._creationId,queued:false}),
  inTable:r=>{if(!r||!r.p)return false;const p=tableObjects.get(r.num);return !!p&&!p._isQueued()&&p._creationId===r.creationId?true:!!p&&!p._isQueued()&&p._creationId===r.creation_id;},
  fixed:r=>((r.creation_id&0xffff)<<16)|(r.num&0xffff),
  ownedSlots:()=>new Set(owned.filter(r=>ctx.inTable(r)).map(r=>r.num)),
  ownNativeAttack:r=>{if(!owned.some(o=>o.num===r.num&&o.creation_id===r.creation_id)){r.hidden=false;owned.push(r);}},
  number:(p,i)=>{const v=p._values.get(i);if(v===undefined)throw new Error('missing AV '+i);return v;},
  valueCell:(p,i)=>({
   readU32:()=>0,
   add:off=>({readS32:()=>p._values.get(i)||0,writeS32:v=>{p._values.set(i,v|0);},readDouble:()=>p._values.get(i)||0,writeDouble:v=>{p._values.set(i,v);}}),
   writeU32:()=>{},
  }),
  ensureValueCell:(p,i)=>({
   readU32:()=>0,
   add:off=>({readS32:()=>p._values.get(i)||0,writeS32:v=>{p._values.set(i,v|0);},readDouble:()=>p._values.get(i)||0,writeDouble:v=>{p._values.set(i,v);}}),
   writeU32:()=>{},
  }),
  numericCell:cell=>cell.readU32()===2?cell.add(8).readDouble():cell.add(8).readS32(),
  retire:r=>{r.queued=true;r.p._setQueued(true);},
  create:(hfii,oi,x,y,dir,flags,layer)=>{
   const slot=nextSlot++;
   const p=makeFakeObject(slot,oi,x,y,{hfii,layer,av12:1,hp:600});
   tableObjects.set(slot,p);
   if(extra.onCreate)extra.onCreate(p,slot,tableObjects);
   return slot;
  },
  position:(p,x,y)=>{p._setPos(x,y);},
  updateActiveSprite:p=>{flushedSprites.push({oi:p._oi,x:p._getX(),y:p._getY()});},
  animate:()=>{},
  hide:p=>{p._setSprFlags((p._getSprFlags()&~0x20)|1);hiddenCalls.push(p._oi);},
  show:p=>{p._setSprFlags((p._getSprFlags()&~1)|0x20);shownCalls.push(p._oi);},
  pose:p=>({x:p._getX(),y:p._getY(),animation:p._getAnim().anim,direction:p._getAnim().dir,frame:p._getAnim().frame,scale_x:p._getAnim().sx,scale_y:p._getAnim().sy,angle:p._getAnim().ang}),
  send:m=>events.push(m),
  originalPlayerHp:()=>localHp,
  rememberHealth:r=>{healthBackups.set(r.num,{r,hp:r.p._values.get(7)});},
  maskLiveGroup(spec,source){
   if(!spec||!Number.isInteger(spec.offset))return null;
   const p=mem.program.add(spec.offset+4);
   if(masked.some(row=>row.p.equals(p)))return null;
   const value=p.readU16(),row={p,value,source};
   masked.push(row);p.writeU16(value|0x4000);return row;
  },
  enemies,owned,events,dynamicOrdinals,encounterActors,encounterById,healthBackups,masked,conditionBackups,
  waveEnemies,waveRetiredIds,waveRetiring,companionPoseMirrored,normalBossVisualMirrored,normalBossHitboxMirrored,encounterVisualMirrored,normalBossDefeated,hostDefeatedBossBroadcast,tableObjects,
  hiddenCalls,shownCalls,flushedSprites,
  setLocalHp:v=>{localHp=v;},
  setPeer:p=>{ctx.peer=p;},
 };
 vm.createContext(ctx);
 const declSlice=
  'var normalBosses=CONFIG.normal_boss_events===false?[]:(CONFIG.normal_bosses||[]);\n'+
  'var normalBossById=new Map(normalBosses.map(b=>[b.boss_id,b]));\n'+
  'var encounterBossSyncById=new Map((CONFIG.encounter_boss_sync||[]).map(b=>[b.encounter_id,b]));\n'+
  'var lastBossHitboxSig="";\n'+
  'var normalBossAttackGroups=[];\n'+
  'var normalBossRecords=new Map(),normalBossRetiredIds=new Set(),normalBossRetiring=[];\n'+
  'var bossDownPolicy=CONFIG.boss_down_policy||null;\n'+
  'var staticClientMaskOffsets=new Set(extraStaticMaskOffsets||[]);\n'+
  'var bossDownStopSeals=new Map(),leaveRoomJumpSeals=new Map();\n'+
  'var returnStatueSeal=null,charStatsFlag4Backup=null,normalBossScanTicks=0;\n'+
  'var targets=null,authority=null;\n'+
  'function lethalFor(r){return !!(r&&(r.wave_enemy||r.normal_boss));}\n';
 ctx.extraStaticMaskOffsets=extra.staticMaskOffsets||[];
 const helperSlice=fnSlice('function sealStaticClientGroup(spec,source){','function sealRescueGroup(')+'\n'+
  fnSlice('function safeNumber(p,index){','function readBars(')+'\n'+
  fnSlice('function enemyVisualCompanion(enemy){','function encounterBirthSpec(')+'\n'+
  fnSlice('function recordFor(id){','function selectedNative(')+'\n'+
  fnSlice('function ensureWaveCombatTargets(){','function bindHostWaveRecord(')+'\n'+
  fnSlice('function getFlagBit(p,bit){','function operation(channel,sequence,body){');
 vm.runInContext(declSlice+helperSlice,ctx);
 return {ctx,mem,tableObjects,events,masked,conditionBackups,flushedSprites};
}

test('client syncNormalBosses retires arena stray, syncs gate/config/form/Flag31, and cleans up companions',()=>{
 const boss={
  boss_id:'yuris-r14',resource:14,main_oi:2383,main_hfii:77,visual_oi:2384,hp_carrier_oi:2386,
  config_oi:2388,gate_oi:3303,form_oi:3195,form_flag:8,initialization_av:12,
  companion_ois:[2384,2386,2387],
  arena:{min_x:16352,max_x:17440,min_y:800,max_y:1250},
  spawn_av_init:{'19':-30},spawn_flag_init:{'25':true},
  combat_birth_groups:[{source_group:18970,action_offset:100,hfii:77}],
  leave_room_jump_groups:[{source_group:13454,offset:800,flags:0,conditions:[{offset:820,size:16}]}],
 };
 const vmEnv=createBossVm('client',[boss],null,{
  onCreate(p,_slot,table){
   // Native companion init attaches 2384 (visual) and 2386 (hp carrier) with AV4=fixed(boss)
   const bossFixed=((p._creationId&0xffff)<<16)|(p._slot&0xffff);
   const vis=makeFakeObject(50,2384,p._getX(),p._getY(),{av4:bossFixed});
   const hpObj=makeFakeObject(51,2386,p._getX(),p._getY(),{av4:bossFixed,hp:450});
   table.set(50,vis);table.set(51,hpObj);
  },
 });
 // Pre-existing dormant unowned stray boss in arena + gate + config + form + other-arena gate:
 const stray=makeFakeObject(12,2383,16800,1100,{hp:500});
 const strayFixed=((stray._creationId&0xffff)<<16)|(stray._slot&0xffff);
 const strayVis=makeFakeObject(13,2384,16800,1100,{av4:strayFixed});
 const arenaGate=makeFakeObject(14,3303,16400,1100,{});
 const farGate=makeFakeObject(15,3303,9000,1100,{});
 const cfgObj=makeFakeObject(16,2388,16500,900,{av8:0,av13:7});
 const formObj=makeFakeObject(17,3195,16500,900,{flags:0});
 vmEnv.tableObjects.set(12,stray);vmEnv.tableObjects.set(13,strayVis);
 vmEnv.tableObjects.set(14,arenaGate);vmEnv.tableObjects.set(15,farGate);
 vmEnv.tableObjects.set(16,cfgObj);vmEnv.tableObjects.set(17,formObj);

 // Host is on frame 14 and sends normal_boss state with gate_locked=true & form flag 8 ON:
 vmEnv.ctx.setPeer({
  resource:14,character:{hp:100},
  enemies:[{
   id:'dynamic:boss:yuris-r14:native:18970:100:0',oi:2383,x:16800,y:1100,layer:6,hp:450,
   flags:0x80000000,
   spawn:{kind:'normal_boss',parent_id:'yuris-r14',event_point:'native:18970:100',ordinal:0,generation:1},
   boss_state:{gate_locked:true,config_av8:3,config_av13:12,form_flags:1<<8},
  }],
 });
 vmEnv.ctx.syncNormalBosses(vmEnv.ctx.peer.enemies);

 assert.equal(stray._isQueued(),true,'stray pre-existing boss retired');
 assert.equal(strayVis._isQueued(),true,'stray pre-existing visual retired');
 const synced=vmEnv.ctx.normalBossRecords.get('dynamic:boss:yuris-r14:native:18970:100:0');
 assert.ok(synced,'synced normal boss bound on client');
 assert.equal(synced.p._values.get(19),-30,'spawn_av_init applied');
 assert.equal(((synced.p._getFlags()>>>25)&1),1,'spawn_flag_init applied');
 assert.equal(((synced.p._getFlags()>>>31)&1),1,'Flag[31] combat active synced');
 assert.equal(arenaGate._getFlags()&3,2,'arena gate Flag 1 (red combat barrier) ON, Flag 0 cleared');
 assert.equal(farGate._getFlags(),0,'distant room gate untouched');
 assert.equal(cfgObj._values.get(8),3,'config AV8 synced');
 assert.equal(cfgObj._values.get(13),12,'config AV13 synced');
 assert.equal(((formObj._getFlags()>>>8)&1),1,'form Flag 8 synced');
 assert.ok(vmEnv.ctx.targets.has(synced.id),'synced normal boss armed in shared targets');

 // Unlock transition when host unlocks gate clears BOTH Flag 1 and Flag 0 (destroying 909 & 1276):
 vmEnv.ctx.syncNormalBosses([{
  ...vmEnv.ctx.peer.enemies[0],
  boss_state:{gate_locked:false,config_av8:4,config_av13:12,form_flags:0},
 }]);
 assert.equal(arenaGate._getFlags()&3,0,'arena gate Flag 1 and Flag 0 both cleared on unlock');
 // Subsequent unlocked tick keeps gate cleanly unlocked:
 vmEnv.ctx.syncNormalBosses([{
  ...vmEnv.ctx.peer.enemies[0],
  boss_state:{gate_locked:false,config_av8:4,config_av13:12,form_flags:0},
 }]);
 assert.equal(arenaGate._getFlags()&3,0,'gate stays cleanly unlocked');

 // Client-side leave-room jump group was sealed while Boss was active:
 assert.notEqual(vmEnv.mem.buf.readUInt16LE(800+4)&0x4000,0,'leave-room jump group masked while active');

 // Full retire removes root + companions & releases leave-room jump seals:
 vmEnv.ctx.retireAllClientNormalBosses(true);
 vmEnv.ctx.releaseLeaveRoomJumpSeals();
 assert.equal(vmEnv.tableObjects.get(synced.num)._isQueued(),true,'root retired');
 assert.equal(vmEnv.tableObjects.get(50)._isQueued(),true,'visual companion retired');
 assert.equal(vmEnv.tableObjects.get(51)._isQueued(),true,'hp companion retired');
 assert.equal(vmEnv.mem.buf.readUInt16LE(800+4)&0x4000,0,'leave-room jump group unmasked');
});

test('client syncNormalBosses wakes Reaper rematch from zero-HP/sleeping trap and retires Flag4 stand-in',()=>{
 const reaper={
  boss_id:'reaper',resource:12,main_oi:2307,main_hfii:1906,visual_oi:2309,hp_carrier_oi:2310,
  config_oi:2312,gate_oi:2290,initialization_av:12,
  companion_ois:[2309,2310,2311],
  arena:{min_x:1120,max_x:2016,min_y:400,max_y:1150},
  spawn_av_init:{'19':-30},spawn_flag_init:{'25':true},
  combat_birth_groups:[{source_group:13136,action_offset:3232450,hfii:1906}],
  non_combat_birth_groups:[{source_group:13284,offset:900,flags:0,conditions:[{offset:920,size:16}]}],
  leave_room_jump_groups:[],
 };
 const vmEnv=createBossVm('client',[reaper],null,{
  resource:12,
  onCreate(p,_slot,table){
   // Simulate G15912 creating visual 2309 (initially in sleeping anim 31) and hp carrier 2310 (starting at HP=0)
   p._values.set(7,0);
   p._values.set(12,0);
   const bossFixed=((p._creationId&0xffff)<<16)|(p._slot&0xffff);
   const vis=makeFakeObject(60,2309,p._getX(),p._getY(),{av4:bossFixed});
   vis.add(0x140).writeS32(31);
   const hpObj=makeFakeObject(61,2310,p._getX(),p._getY(),{av4:bossFixed,hp:0});
   table.set(60,vis);table.set(61,hpObj);
  },
 });
 // Pre-existing Flag[4]=ON sleeping stand-in NPC + uninitialized config_oi (AV3=0, stale flags=0x14):
 const standIn=makeFakeObject(12,2307,1567,1033,{hp:0,flags:1<<4});
 const standInFixed=((standIn._creationId&0xffff)<<16)|(standIn._slot&0xffff);
 const standInVis=makeFakeObject(13,2309,1567,1033,{av4:standInFixed});
 const cfgObj=makeFakeObject(16,2312,1200,500,{av8:9,av13:0,flags:(1<<2)|(1<<4)});
 vmEnv.tableObjects.set(12,standIn);vmEnv.tableObjects.set(13,standInVis);vmEnv.tableObjects.set(16,cfgObj);

 const hostEnemy={
  id:'dynamic:boss:reaper:native:13136:3232450:0',oi:2307,x:1292,y:640,layer:6,hp:10000,
  flags:0x80000000,
  spawn:{kind:'normal_boss',parent_id:'reaper',event_point:'native:13136:3232450',ordinal:0,generation:1},
  visual_pose:{x:1292,y:640,animation:1,direction:0,frame:0,scale_x:1,scale_y:1,angle:0},
  boss_state:{gate_locked:true,config_av8:0,config_av13:0,config_flags:0,form_flags:0},
 };
 vmEnv.ctx.setPeer({resource:12,character:{hp:100},enemies:[hostEnemy]});

 // Tick 1: creates Reaper, retires Flag[4]=ON stand-in, seeds config AV3 & main AV7 + Flag31 immediately (AV12 still 0):
 vmEnv.ctx.syncNormalBosses(vmEnv.ctx.peer.enemies);
 assert.equal(standIn._isQueued(),true,'Flag[4]=ON stand-in retired');
 assert.equal(standInVis._isQueued(),true,'Flag[4]=ON stand-in visual retired');
 assert.equal(cfgObj._values.get(3),10000,'config_oi AV3 seeded with Host HP before creation');
 assert.equal(cfgObj._getFlags(),0,'stale config_oi flags cleared from Host boss_state');
 const synced=vmEnv.ctx.normalBossRecords.get(hostEnemy.id);
 assert.ok(synced,'Reaper created on client');
 assert.equal(synced.p._values.get(7),10000,'main AV7 seeded immediately so G15908 cannot sleep');
 assert.equal(((synced.p._getFlags()>>>31)&1),1,'Flag[31] set immediately on creation so G15940 cannot fire');
 assert.equal(((synced.p._getFlags()>>>4)&1),0,'Flag[4] kept OFF');
 assert.equal(synced.pending_initialization,true,'waits for AV12 companion init');

 // Tick 2: G15912 finishes (AV12=1), even if 2310 AV7 was 0, syncNormalBosses seeds 2310 AV7=10000, wakes vis from anim 31, and arms recordFor:
 synced.p._values.set(12,1);
 // Simulate Client local Reaper entering ghost-dash (2312 Flag 15 ON, 2310 AV[2]=3 invincible, 2309 semi-trans=94) while Host is already opaque & hittable:
 cfgObj._setFlags(1<<15);
 vmEnv.tableObjects.get(61)._values.set(2,3);
 vmEnv.tableObjects.get(60)._setSpr(1,94);
 vmEnv.ctx.syncNormalBosses([{
  ...hostEnemy,
  boss_state:{...hostEnemy.boss_state,carrier_state:0,vis_effect:0,vis_effect_param:0},
 }]);
 assert.equal(synced.pending_initialization,false,'pending_initialization cleared despite 0-HP carrier');
 assert.equal(vmEnv.tableObjects.get(61)._values.get(7),10000,'hp carrier 2310 seeded to 10000');
 assert.equal(vmEnv.tableObjects.get(61)._values.get(2),0,'hp carrier AV[2] synced back to hittable (0) from Host');
 assert.equal(vmEnv.tableObjects.get(60)._getSpr().param,0,'visual semi-transparency synced back to opaque (0) from Host');
 assert.equal(((cfgObj._getFlags()>>>15)&1),1,'ongoing tick does NOT clobber Client ephemeral config_oi attack flags');
 assert.equal(vmEnv.ctx.recordFor(hostEnemy.id),synced,'recordFor resolves live Reaper for attack replay');
 assert.equal(vmEnv.ctx.companionPoseMirrored.size,0,'wake pose released back to native animation control');
 assert.notEqual(vmEnv.mem.buf.readUInt16LE(900+4)&0x4000,0,'non_combat_birth_groups sealed on client while Reaper active');
});

test('dual-side stepBossPlayerDownPolicy supports 客机先死, 主机先死, 双人全灭, dormant guard, and cleanup',()=>{
 // Seed original condition bytes inside program buffer at offsets 400, 500, 600:
 const boss={
  boss_id:'rapier',resource:9,main_oi:1326,main_hfii:20,visual_oi:1327,hp_carrier_oi:1328,
  config_oi:1330,gate_oi:1332,initialization_av:12,companion_ois:[1327,1328],
  arena:{min_x:768,max_x:2048,min_y:1984,max_y:2400},
  spawn_av_init:{},spawn_flag_init:{},
  combat_birth_groups:[{source_group:15100,action_offset:100,hfii:20}],
  leave_room_jump_groups:[],
 };
 const downPolicy={
  resource:9,char_stats_oi:678,keep_fighting_flag:4,
  return_to_statue_group:{source_group:2259,offset:600,flags:0,conditions:[{offset:616,size:16}]},
  p1_down_stop_groups:{
   rapier:[
    {source_group:15147,offset:400,flags:0,conditions:[{offset:416,size:16}]},
    {source_group:15148,offset:500,flags:0,conditions:[{offset:516,size:16}]},
   ],
  },
 };

 for(const role of ['client','host']){
  const vmEnv=createBossVm(role,[boss],downPolicy,{resource:9,localHp:100,peer:{resource:9,character:{hp:100},enemies:[]}});
  // Write recognizable non-zero original bytes to condition offsets:
  vmEnv.mem.buf.fill(0x21,416,432);vmEnv.mem.buf.writeUInt16LE(16,416);
  vmEnv.mem.buf.fill(0x31,516,532);vmEnv.mem.buf.writeUInt16LE(16,516);
  vmEnv.mem.buf.fill(0x41,616,632);vmEnv.mem.buf.writeUInt16LE(16,616);

  const statsObj=makeFakeObject(20,678,100,100,{flags:0});
  const bossRoot=makeFakeObject(30,1326,1400,2200,{hp:500,av12:1,flags:0}); // Flag 31 OFF (dormant)
  const bossFixed=((bossRoot._creationId&0xffff)<<16)|(bossRoot._slot&0xffff);
  const bossVis=makeFakeObject(31,1327,1400,2200,{av4:bossFixed});
  vmEnv.tableObjects.set(20,statsObj);
  vmEnv.tableObjects.set(30,bossRoot);
  vmEnv.tableObjects.set(31,bossVis);

  const r={
   p:bossRoot,num:30,oi:1326,creation_id:1,queued:false,
   id:'dynamic:boss:rapier:native:15100:100:0',
   spawn:{kind:'normal_boss',parent_id:'rapier',event_point:'native:15100:100',ordinal:0,generation:1},
   normal_boss:true,normal_boss_id:'rapier',normal_boss_profile:boss,
   visual_oi:1327,hp_carrier_oi:1328,initialization_av:12,pending_initialization:false,
  };
  vmEnv.ctx.enemies.set(30,r);
  vmEnv.ctx.normalBossRecords.set(r.id,r);
  vmEnv.ctx.targets=new Set([r.id]);

  // 1) Local down while Boss is DORMANT (Flag 31 OFF) -> must NOT seal!
  vmEnv.ctx.setLocalHp(0);
  vmEnv.ctx.stepBossPlayerDownPolicy();
  assert.equal(vmEnv.masked.length,0,role+': dormant boss does not activate down policy');
  assert.equal(((statsObj._getFlags()>>>4)&1),0);

  // 1b) Boss enters combat (Flag 31 ON) while BOTH players are STILL ALIVE -> MUST pre-arm BEFORE local dies
  //     so the native player-down stop group (e.g. G15937) cannot deactivate Boss AI inside the lethal frame!
  vmEnv.ctx.setLocalHp(100);
  bossRoot._setFlags(1<<31);
  vmEnv.ctx.stepBossPlayerDownPolicy();
  assert.equal(vmEnv.masked.length,3,role+': pre-arms 2 down-stop groups + return_to_statue_group while both alive');
  assert.equal(((statsObj._getFlags()>>>4)&1),1,role+': pre-arms OI 678 Flag 4 ON while partner alive');

  // 2) Local now dies while partner stays alive (客机先死 for client / 主机先死 for host) -> stays sealed seamlessly:
  vmEnv.ctx.setLocalHp(0);
  vmEnv.ctx.stepBossPlayerDownPolicy();
  assert.equal(vmEnv.masked.length,3,role+': keeps 2 down-stop groups + return_to_statue_group sealed');
  assert.equal(vmEnv.conditionBackups.length,3,role+': replaces first condition of all 3 groups with Never');
  assert.equal(vmEnv.mem.buf.readInt16LE(416+2),-1,'G15147 cond0 rewritten to OI=-1 Never');
  assert.equal(vmEnv.mem.buf.readInt16LE(416+4),-42,'G15147 cond0 opcode=-42');
  assert.equal(vmEnv.mem.buf.readUInt16LE(600+4)&0x4000,0x4000,'return_to_statue masked');
  assert.equal(((statsObj._getFlags()>>>4)&1),1,role+': sets OI 678 Flag 4 ON while partner alive');

  // When role === 'client', syncDeadCompanionPoses mirrors host visual_pose onto visual_oi (1327):
  if(role==='client'){
   vmEnv.ctx.setPeer({
    resource:9,character:{hp:100},
    enemies:[{id:r.id,visual_pose:{x:1455,y:2190,animation:7,direction:3,frame:5,scale_x:1,scale_y:1,angle:0}}],
   });
   vmEnv.ctx.syncDeadCompanionPoses();
   assert.equal(bossVis._getX(),1455,'client mirrors host visual companion X while down');
   assert.equal(bossVis._getAnim().anim,8,'client mirrors host visual animation+1 while down');
  }

  // 3) Partner ALSO dies (双人全灭!) -> immediately releases ALL seals & restores OI 678 Flag 4!
  vmEnv.ctx.setPeer({resource:9,character:{hp:0},enemies:[]});
  vmEnv.ctx.stepBossPlayerDownPolicy();
  assert.equal(vmEnv.masked.length,0,role+': party wipe unseals all groups');
  assert.equal(vmEnv.conditionBackups.length,0,role+': party wipe restores all Never condition rewrites');
  assert.equal(vmEnv.mem.buf[418],0x21,'G15147 cond0 raw bytes restored');
  assert.equal(vmEnv.mem.buf[618],0x41,'return_to_statue cond0 raw bytes restored');
  assert.equal(((statsObj._getFlags()>>>4)&1),0,role+': OI 678 Flag 4 restored on party wipe');

  // 4) Re-engage down policy, then Boss dies -> releases everything again!
  vmEnv.ctx.setPeer({resource:9,character:{hp:100},enemies:[]});
  vmEnv.ctx.stepBossPlayerDownPolicy();
  assert.equal(vmEnv.masked.length,3);
  bossRoot._values.set(7,0);
  vmEnv.ctx.stepBossPlayerDownPolicy();
  assert.equal(vmEnv.masked.length,0,role+': Boss death releases down policy');
  assert.equal(((statsObj._getFlags()>>>4)&1),0);
 }
});

test('client hides normal-Boss main_oi placeholder and mirrors visual pose, alpha, visibility, hurtbox, and hitbox while alive',()=>{
 const RoleTrialCore=require('../tools/role_trial_core.js');
 const reaper={
  boss_id:'reaper',resource:12,main_oi:2307,main_hfii:1906,visual_oi:2309,hp_carrier_oi:2310,
  config_oi:2312,gate_oi:2290,initialization_av:12,
  companion_ois:[2309,2310,2311],
  arena:{min_x:1120,max_x:2016,min_y:400,max_y:1150},
  spawn_av_init:{'19':-30},spawn_flag_init:{'25':true},
  combat_birth_groups:[{source_group:13136,action_offset:3232450,hfii:1906}],
  leave_room_jump_groups:[],
 };
 // Validate vis_visible boolean in RoleTrialCore
 const cfg={
  trial:'reaper-vis',frame_resource:12,width:4000,height:2000,dat_sha256:'b'.repeat(64),
  body:{layer:6},markers:[],encounters:[],wave_spawners:[],normal_bosses:[reaper],
  weapon_images:[],effect_templates:[],allow_death:true,enemy_lifecycle:true,epoch:1,
 };
 const row={
  id:'dynamic:boss:reaper:native:13136:3232450:0',oi:2307,x:1350,y:640,layer:6,hp:8000,
  phase:0,flags:0x80000000,absorbed:0,state:'alive',
  spawn:{kind:'normal_boss',parent_id:'reaper',event_point:'native:13136:3232450',ordinal:0,generation:1},
  visual_pose:{x:1350,y:647,animation:16,direction:16,frame:4,scale_x:1,scale_y:1,angle:0},
  boss_state:{gate_locked:true,config_av8:0,config_av13:0,config_flags:0,form_flags:0,carrier_state:0,vis_effect:0x10001000,vis_effect_param:0xffffffff,vis_visible:true},
 };
 assert.doesNotThrow(()=>RoleTrialCore.validate(baseSnapshot('host',cfg,{enemies:[row],active_keys:[row.id]}),cfg,'host'));
 assert.throws(()=>RoleTrialCore.validate(baseSnapshot('host',cfg,{enemies:[{...row,boss_state:{...row.boss_state,vis_visible:1}}],active_keys:[row.id]}),cfg,'host'),/invalid normal boss state/);

 const vmEnv=createBossVm('client',[reaper],null,{
  resource:12,localHp:100,
  onCreate(p,_slot,table){
   const bossFixed=((p._creationId&0xffff)<<16)|(p._slot&0xffff);
   const vis=makeFakeObject(60,2309,1800,647,{av4:bossFixed});
   const hpObj=makeFakeObject(61,2310,1800,647,{av4:bossFixed,hp:8000});
   const atkObj=makeFakeObject(62,2311,1800,647,{av4:bossFixed});
   table.set(60,vis);table.set(61,hpObj);table.set(62,atkObj);
  },
 });
 vmEnv.ctx.setPeer({resource:12,character:{hp:100},enemies:[row]});
 vmEnv.ctx.syncNormalBosses(vmEnv.ctx.peer.enemies);
 const synced=vmEnv.ctx.normalBossRecords.get(row.id);
 assert.ok(synced,'reaper spawned on client');
 assert.equal(synced.p._getSprFlags()&1,1,'normal-Boss main_oi (2307) hidden immediately on client spawn');
 assert.ok(vmEnv.ctx.hiddenCalls.includes(2307),'hide() invoked for main_oi 2307');

 // Simulate Client local AI desync during 0x27150 event loop:
 // 2307 dashed far right, 2309 turned semi-transparent/hidden with wrong anim/pos, 2310 turned invincible (AV[2]=3)
 const vis=vmEnv.tableObjects.get(60),hpObj=vmEnv.tableObjects.get(61),atkObj=vmEnv.tableObjects.get(62);
 synced.p._setPos(1900,640);
 vis._setPos(1900,647);vis._setSpr(0x10001000,0x00ffffff);vis._setSprFlags(1);
 vis.add(0x140).writeS32(0);vis.add(0x144).writeS32(0);
 hpObj._setPos(1900,647);hpObj._values.set(2,3);
 atkObj._setPos(1900,647);

 // Post-event / 60fps pose enforcement while Client is ALIVE:
 vmEnv.ctx.stepClientNormalBossPoses(false,true);
 assert.equal(synced.p._getX(),1350,'main_oi 2307 snapped back to Host X');
 assert.equal(vis._getX(),1350,'visual_oi 2309 snapped to Host visual_pose X');
 assert.equal(vis._getY(),647,'visual_oi 2309 snapped to Host visual_pose Y');
 assert.equal(vis._getAnim().anim,17,'visual_oi 2309 mirrors Host animation+1 while alive');
 assert.equal(vis._getAnim().dir,16,'visual_oi 2309 mirrors Host direction');
 assert.equal(vis._getSpr().param,0xffffffff,'visual_oi 2309 restored to opaque from Host vis_effect_param');
 assert.equal(vis._getSprFlags()&1,0,'visual_oi 2309 restored visible from Host vis_visible=true');
 assert.equal(hpObj._getX(),1350,'hp_carrier_oi 2310 aligned to Host visual_pose X');
 assert.equal(hpObj._values.get(2),0,'hp_carrier_oi 2310 restored hittable (AV[2]=0)');
 assert.equal(atkObj._getX(),1350,'attack_hitbox_oi 2311 aligned to Host visual_pose X');
 assert.equal(atkObj._getAnim().dir,16,'attack_hitbox_oi 2311 aligned to Host direction');

 // When Host hides visual (e.g. Succubus/Yuris op=26), Client hides visual too:
 vmEnv.ctx.setPeer({resource:12,character:{hp:100},enemies:[{...row,boss_state:{...row.boss_state,vis_visible:false}}]});
 vmEnv.ctx.stepClientNormalBossPoses(false,true);
 assert.equal(vis._getSprFlags()&1,1,'visual_oi hidden when Host vis_visible=false');

 // When Boss dies (hp=0), normalBossVisualMirrored releases cleanly so native death animation plays:
 vmEnv.ctx.setPeer({resource:12,character:{hp:100},enemies:[{...row,hp:0,state:'dead'}]});
 vmEnv.ctx.stepClientNormalBossPoses(false,false);
 assert.equal(vmEnv.ctx.normalBossVisualMirrored.size,0,'normalBossVisualMirrored released on Boss death');
});

test('client normal-Boss defeat keeps Flag 4 OFF and preserves post-defeat talkable NPC until rematch or cleanup',()=>{
 const succubus={
  boss_id:'succubus',resource:10,main_oi:2115,main_hfii:1441,visual_oi:2117,hp_carrier_oi:2119,
  config_oi:2120,gate_oi:2136,initialization_av:12,
  companion_ois:[2117,2118,2119],
  arena:{min_x:3616,max_x:4500,min_y:0,max_y:600},
  spawn_av_init:{'19':-30},spawn_flag_init:{'25':true},
  combat_birth_groups:[{source_group:13150,action_offset:3227566,hfii:1441}],
  leave_room_jump_groups:[],
 };
 const vmEnv=createBossVm('client',[succubus],null,{
  resource:10,localHp:100,
  onCreate(p,_slot,table){
   const bossFixed=((p._creationId&0xffff)<<16)|(p._slot&0xffff);
   const vis=makeFakeObject(70,2117,p._getX(),p._getY(),{av4:bossFixed});
   const hpObj=makeFakeObject(71,2119,p._getX(),p._getY(),{av4:bossFixed,hp:4500});
   const atkObj=makeFakeObject(72,2118,p._getX(),p._getY(),{av4:bossFixed});
   table.set(70,vis);table.set(71,hpObj);table.set(72,atkObj);
  },
 });
 const arenaGate=makeFakeObject(18,2136,3650,320,{flags:0});
 vmEnv.tableObjects.set(18,arenaGate);
 const liveRow={
  id:'dynamic:boss:succubus:native:13150:3227566:0',oi:2115,x:4100,y:480,layer:6,hp:4500,
  flags:0x80000000,state:'alive',
  spawn:{kind:'normal_boss',parent_id:'succubus',event_point:'native:13150:3227566',ordinal:0,generation:1},
  visual_pose:{x:4100,y:480,animation:14,direction:16,frame:2,scale_x:1,scale_y:1,angle:0},
  boss_state:{gate_locked:true,config_av8:0,config_av13:0,config_flags:0,form_flags:0,carrier_state:0,vis_effect:1,vis_effect_param:64,vis_visible:false},
 };
 vmEnv.ctx.setPeer({resource:10,character:{hp:100},enemies:[liveRow]});
 vmEnv.ctx.syncNormalBosses(vmEnv.ctx.peer.enemies);
 const synced=vmEnv.ctx.normalBossRecords.get(liveRow.id);
 assert.ok(synced,'succubus spawned on client');
 vmEnv.ctx.stepClientNormalBossPoses(true,false);
 const vis=vmEnv.tableObjects.get(70),hpObj=vmEnv.tableObjects.get(71);
 assert.equal(vis._getSprFlags()&1,1,'visual hidden while Host vis_visible=false');
 assert.equal(arenaGate._getFlags()&3,2,'arena gate locked with Flag 1 during fight');

 // Host commits killing blow and broadcasts hp=0 + Flag 4 ON + gate unlocked:
 const deadRow={
  ...liveRow,hp:0,flags:0x80000010,state:'corpse',
  boss_state:{...liveRow.boss_state,gate_locked:false,vis_visible:true},
 };
 vmEnv.ctx.setPeer({resource:10,character:{hp:100},enemies:[deadRow]});
 vmEnv.ctx.syncNormalBosses(vmEnv.ctx.peer.enemies);

 assert.equal(synced.p._values.get(7),0,'main AV[7] zeroed so native defeat triggers');
 assert.equal(hpObj._values.get(7),0,'hp carrier AV[7] zeroed');
 assert.equal(((synced.p._getFlags()>>>4)&1),0,'Flag 4 MUST stay OFF so native G15300/G15567 runs on Client');
 assert.equal(((synced.p._getFlags()>>>31)&1),1,'Flag 31 stays ON until native G15304 clears it');
 assert.equal(synced.p._isQueued(),false,'defeated Boss is NOT destroyed (stays as post-defeat talkable NPC)');
 assert.equal(vmEnv.ctx.normalBossRetiring.length,0,'no 240-tick delayed deletion queued for defeated Boss');
 assert.equal(vmEnv.ctx.normalBossRecords.has(liveRow.id),false,'removed from active combat normalBossRecords');
 assert.equal(vmEnv.ctx.normalBossDefeated.get('succubus'),synced,'tracked in normalBossDefeated');
 assert.equal(vmEnv.ctx.normalBossVisualMirrored.size,0,'visual pose force released');
 assert.equal(vis._getAnim().anim,0,'raAnimForced cleared back to 0');
 assert.equal(vis._getSprFlags()&1,0,'visual restored visible for defeat sequence');
 assert.equal(vis._getSpr().param,0,'semi-transparency cleared to opaque');
 assert.equal(arenaGate._getFlags()&3,0,'arena gate unlocked on Boss defeat');

 // Subsequent ticks with empty Host enemies must NOT clear Flag 31 or delete the defeated NPC:
 vmEnv.ctx.setPeer({resource:10,character:{hp:100},enemies:[]});
 vmEnv.ctx.syncNormalBosses([]);
 assert.equal(((synced.p._getFlags()>>>31)&1),1,'stray silencer skips defeated Boss waiting for G15300');
 assert.equal(synced.p._isQueued(),false,'post-defeat NPC survives Host broadcast expiry');

 // Host temporarily traveling away (!combatOpen -> includeDefeated=false) preserves post-defeat NPC for Client:
 vmEnv.ctx.retireAllClientNormalBosses(true,false);
 assert.equal(synced.p._isQueued(),false,'temporary combat close preserves post-defeat talkable NPC');

 // Full Client cleanup (map exit / disconnect -> includeDefeated=true) retires root + companions cleanly:
 vmEnv.ctx.retireAllClientNormalBosses(true,true);
 assert.equal(synced.p._isQueued(),true,'full cleanup retires defeated Boss root');
 assert.equal(vis._isQueued(),true,'full cleanup retires defeated Boss visual');
 assert.equal(vmEnv.ctx.normalBossDefeated.size,0,'normalBossDefeated cleared');
});

test('succubus form_av syncs Phase-2 AV[40], yuris-r14 preserves 3387 native offset, and bloated-root preserves 1878.AV[8] Max HP',()=>{
 // 1. Host captures succubus form_av (2120.AV[40]=1), RoleTrialCore validates it, and Client syncs it:
 const succubus={
  boss_id:'succubus',resource:10,main_oi:2115,main_hfii:1441,visual_oi:2117,hp_carrier_oi:2119,
  config_oi:2120,gate_oi:2136,form_av:40,initialization_av:12,
  companion_ois:[2117,2118,2119,2143],
  arena:{min_x:3600,max_x:4600,min_y:160,max_y:600},
  spawn_av_init:{},spawn_flag_init:{},
  combat_birth_groups:[{source_group:13150,action_offset:3227566,hfii:1441}],
  leave_room_jump_groups:[],
 };
 const hostVm=createBossVm('host',[succubus],null,{resource:10,localHp:100});
 const hMain=makeFakeObject(10,2115,4100,480,{hp:3000});
 const hFixed=((hMain._creationId&0xffff)<<16)|(hMain._slot&0xffff);
 const hVis=makeFakeObject(11,2117,4100,480,{av4:hFixed});
 const hCfg=makeFakeObject(12,2120,3700,300,{av8:0,av13:2});
 hCfg._values.set(40,1);
 hostVm.tableObjects.set(10,hMain);hostVm.tableObjects.set(11,hVis);hostVm.tableObjects.set(12,hCfg);
 const hRec=hostVm.ctx.record(hMain);
 hRec.normal_boss=true;hRec.normal_boss_id='succubus';hRec.normal_boss_profile=succubus;hRec.visual_oi=2117;hRec.hp_carrier_oi=2119;
 const captured=hostVm.ctx.captureNormalBossState(hRec);
 assert.equal(captured.form_av,1,'host captures 2120.AV[40] into boss_state.form_av');
 const RoleTrialCore=require('../tools/role_trial_core.js');
 const vCfg={trial:'t',dat_sha256:'dat',frame_resource:10,epoch:1,width:6000,height:3000,body:{layer:6},markers:[],effect_templates:[],normal_bosses:[succubus]};
 const basePkt={
  schema:RoleTrialCore.SCHEMA,trial:'t',role:'host',dat:'dat',resource:10,epoch:1,sequence:1,ack:0,combat_generation:1,
  active_keys:[],attacks:[],absorption:null,bars:null,casts:[],receipts:[],facts:null,target_pose:null,
  pose:{x:4000,y:480,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0},
  character:{weapon:106,category:-6,hp:100,max_hp:100,mp:100,max_mp:100,level:1,currency:0,attributes:[1,1,1,1,1,1],equipment:Array(14).fill(0),skill_rewards:Array(7).fill(0),inventory:Array(150).fill(0),item_state:Array(50).fill(0)},
  enemies:[{id:'dynamic:boss:succubus:native:13150:3227566:0',oi:2115,x:4100,y:480,layer:6,hp:3000,
   spawn:{kind:'normal_boss',parent_id:'succubus',event_point:'native:13150:3227566',ordinal:0,generation:1},
   boss_state:captured}],
  effects:[],weapons:[],hits:[],
 };
 const okPkt=RoleTrialCore.validate(basePkt,vCfg,'host');
 assert.equal(okPkt.enemies[0].boss_state.form_av,1,'RoleTrialCore accepts integer form_av');
 assert.throws(()=>RoleTrialCore.validate({...basePkt,enemies:[{...basePkt.enemies[0],boss_state:{...captured,form_av:9999}}]},vCfg,'host'),/invalid normal boss state/);

 const clientVm=createBossVm('client',[succubus],null,{resource:10,localHp:100});
 const cCfg=makeFakeObject(20,2120,3700,300,{av8:0,av13:2});
 cCfg._values.set(40,0);
 clientVm.tableObjects.set(20,cCfg);
 clientVm.ctx.syncBossConfigAndForm(succubus,{hp:3000,boss_state:captured},false);
 assert.equal(cCfg._values.get(40),1,'client writes form_av to 2120.AV[40]');

 // 2. R14 Yuris (洩光羽根之剣士): when 3195 Flag 8 is ON, Host captures 3387 as active visual
 // and Client snaps 3387 to Host visual_pose, syncs AV[23]/AV[24], hides 2384, and flushes GPU sprite:
 const yuris={
  boss_id:'yuris-r14',resource:14,main_oi:2383,main_hfii:77,visual_oi:2384,alt_visual_oi:3387,hp_carrier_oi:2386,
  config_oi:2388,gate_oi:3303,form_oi:3195,form_flag:8,pos_av_x:23,pos_av_y:24,initialization_av:12,
  companion_ois:[2384,2386,2387,3387],
  arena:{min_x:16352,max_x:17440,min_y:800,max_y:1250},
  spawn_av_init:{},spawn_flag_init:{},
  combat_birth_groups:[{source_group:13440,action_offset:100,hfii:77}],
  leave_room_jump_groups:[],
 };
 const yHostVm=createBossVm('host',[yuris],null,{resource:14,localHp:100});
 const yhMain=makeFakeObject(10,2383,16800,1100,{hp:8000});
 const yhFixed=((yhMain._creationId&0xffff)<<16)|(yhMain._slot&0xffff);
 const yh2384=makeFakeObject(11,2384,16800,1093,{av4:yhFixed});yh2384._setSprFlags(1);
 const yh3387=makeFakeObject(12,3387,16800,1093,{av4:yhFixed});yh3387._setSprFlags(0x20);
 const yhForm=makeFakeObject(13,3195,16500,900,{flags:1<<8});
 yHostVm.tableObjects.set(10,yhMain);yHostVm.tableObjects.set(11,yh2384);yHostVm.tableObjects.set(12,yh3387);yHostVm.tableObjects.set(13,yhForm);
 const yhRec=yHostVm.ctx.record(yhMain);
 yhRec.spawn={kind:'normal_boss',parent_id:'yuris-r14'};yhRec.normal_boss=true;yhRec.normal_boss_id='yuris-r14';yhRec.normal_boss_profile=yuris;yhRec.visual_oi=2384;yhRec.hp_carrier_oi=2386;
 assert.equal(yHostVm.ctx.enemyVisualCompanion(yhRec).oi,3387,'host selects 3387 as active visual when 3195 Flag 8 ON');
 assert.equal(yHostVm.ctx.captureNormalBossState(yhRec).vis_visible,true,'host captures 3387 visibility (not hidden 2384)');

 const yVm=createBossVm('client',[yuris],null,{
  resource:14,localHp:100,
  onCreate(p,_slot,table){
   const bFixed=((p._creationId&0xffff)<<16)|(p._slot&0xffff);
   table.set(50,makeFakeObject(50,2384,p._getX(),p._getY()-7,{av4:bFixed}));
   table.set(51,makeFakeObject(51,2386,p._getX(),p._getY()-7,{av4:bFixed,hp:8000}));
   table.set(52,makeFakeObject(52,2387,p._getX(),p._getY()-7,{av4:bFixed}));
   table.set(53,makeFakeObject(53,3387,16400,1152,{av4:bFixed}));
  },
 });
 yVm.tableObjects.set(19,makeFakeObject(19,3195,16500,900,{flags:0}));
 const yRow={
  id:'dynamic:boss:yuris-r14:native:13440:100:0',oi:2383,x:16800,y:1100,layer:6,hp:8000,flags:0x80000000,
  spawn:{kind:'normal_boss',parent_id:'yuris-r14',event_point:'native:13440:100',ordinal:0,generation:1},
  visual_pose:{x:16800,y:1093,animation:25,direction:16,frame:1,scale_x:1,scale_y:1,angle:0},
  boss_state:{gate_locked:true,config_av8:0,config_av13:2,form_flags:1<<8,vis_visible:true},
 };
 yVm.ctx.setPeer({resource:14,character:{hp:100},enemies:[yRow]});
 yVm.ctx.syncNormalBosses(yVm.ctx.peer.enemies);
 // Simulate Client local AI desync drifting 2383/3387 to far-left wall before tickHook:
 const ySynced=yVm.ctx.normalBossRecords.get(yRow.id);
 ySynced.p._setPos(16400,1152);ySynced.p._values.set(23,16400);ySynced.p._values.set(24,1152);
 yVm.tableObjects.get(53)._setPos(16400,1145);
 yVm.flushedSprites.length=0;
 yVm.ctx.stepClientNormalBossPoses(true,false);
 assert.equal(ySynced.p._values.get(23),16800,'yuris-r14 AV[23] synced to Host X');
 assert.equal(ySynced.p._values.get(24),1100,'yuris-r14 AV[24] synced to Host Y');
 assert.equal(yVm.tableObjects.get(53)._getX(),16800,'3387 alt visual snapped from left wall to Host X');
 assert.equal(yVm.tableObjects.get(53)._getY(),1093,'3387 alt visual snapped to Host Y (2383.Y-7)');
 assert.equal(yVm.tableObjects.get(53)._getAnim().anim,26,'3387 mirrors exclusive animation 25 (+1)');
 assert.equal(yVm.tableObjects.get(53)._getRcChanged(),0,'3387 GPU sprite flushed via updateActiveSprite');
 assert.ok(yVm.flushedSprites.some(s=>s.oi===3387&&s.x===16800&&s.y===1093),'updateActiveSprite flushed 3387 at Host coords');
 assert.equal(yVm.tableObjects.get(50)._getSprFlags()&1,1,'2384 kept hidden while 3387 is active visual');
 assert.equal(yVm.tableObjects.get(52)._getY(),1093,'2387 aux hitbox follows visual_pose');

 // 3. Bloated-root preserves 1878.AV[8] (Max HP = 19000+) instead of clobbering it with clamped config_av8:
 const rootBoss={
  boss_id:'bloated-root',resource:14,main_oi:3372,main_hfii:3585,visual_oi:1859,hp_carrier_oi:1865,
  config_oi:1878,initialization_av:12,companion_ois:[1859,1861,1865,1866],
  arena:{min_x:18500,max_x:20500,min_y:2500,max_y:3500},
  spawn_av_init:{},spawn_flag_init:{},combat_birth_groups:[],leave_room_jump_groups:[],room_wipe_destroy_groups:[],
 };
 const bVm=createBossVm('client',[rootBoss],null,{resource:14,localHp:100});
 const bCfg=makeFakeObject(30,1878,19632,3088,{av8:19000,av13:0});
 bVm.tableObjects.set(30,bCfg);
 bVm.ctx.syncBossConfigAndForm(rootBoss,{hp:18500,boss_state:{config_av8:1000,config_av13:0}},true);
 assert.equal(bCfg._values.get(8),19000,'bloated-root 1878.AV[8] Max HP is never overwritten by clamped config_av8');
 bCfg._values.set(8,0);
 bVm.ctx.syncBossConfigAndForm(rootBoss,{hp:18500,boss_state:{config_av8:1000,config_av13:0}},true);
 assert.equal(bCfg._values.get(8),18500,'bloated-root seeds 1878.AV[8] from Host HP only when uninitialized (<=0)');
});

test('queen-shadow syncs AV[23]/AV[24] and flushes GPU sprite, OR-branch Never seals all branches, and succubus/water-spirit alt visuals stay locked',()=>{
 const qs={
  boss_id:'queen-shadow',resource:14,main_oi:3396,main_hfii:200,visual_oi:3397,hp_carrier_oi:3400,
  config_oi:3399,gate_oi:3303,pos_av_x:23,pos_av_y:24,initialization_av:12,
  companion_ois:[3397,3398,3400],
  arena:{min_x:16352,max_x:17440,min_y:800,max_y:1250},
  spawn_av_init:{},spawn_flag_init:{},
  combat_birth_groups:[{source_group:13245,action_offset:120,hfii:200}],
  leave_room_jump_groups:[{source_group:13261,offset:900,flags:0,never_conditions:[{offset:920,size:20},{offset:960,size:16},{offset:990,size:24},{offset:1030,size:16}]}],
  room_wipe_destroy_groups:[],
 };
 const vmEnv=createBossVm('client',[qs],null,{
  resource:14,localHp:100,
  onCreate(p,_slot,table){
   const bFixed=((p._creationId&0xffff)<<16)|(p._slot&0xffff);
   table.set(60,makeFakeObject(60,3397,p._getX(),p._getY()-7,{av4:bFixed}));
   table.set(61,makeFakeObject(61,3400,p._getX(),p._getY()-7,{av4:bFixed,hp:9000}));
   table.set(62,makeFakeObject(62,3398,p._getX(),p._getY()-7,{av4:bFixed}));
  },
 });
 // 1. Verify sealStaticClientGroup patches ALL OR-branch starts with Never (survives Activate Group clearing 0x4000):
 vmEnv.mem.buf.writeUInt16LE(0xa040,500+4);
 vmEnv.mem.buf.writeUInt16LE(24,520);vmEnv.mem.buf.writeInt16LE(2,522);vmEnv.mem.buf.writeInt16LE(-42,524);
 vmEnv.mem.buf.writeUInt16LE(20,580);vmEnv.mem.buf.writeInt16LE(2,582);vmEnv.mem.buf.writeInt16LE(-32,584);
 vmEnv.ctx.sealStaticClientGroup({source_group:13245,offset:500,never_conditions:[{offset:520,size:24},{offset:580,size:20}]},'normal-boss-client:queen-shadow:13245');
 assert.equal(vmEnv.mem.buf.readUInt16LE(504)&0x4000,0x4000,'0x4000 set on OR rematch birth');
 assert.equal(vmEnv.mem.buf.readUInt16LE(520),24,'branch 1 condition size preserved');
 assert.equal(vmEnv.mem.buf.readInt16LE(522),-1,'branch 1 patched to Never type=-1');
 assert.equal(vmEnv.mem.buf.readInt16LE(524),-42,'branch 1 patched to Never opcode=-42');
 assert.equal(vmEnv.mem.buf.readUInt16LE(580),20,'branch 2 condition size preserved');
 assert.equal(vmEnv.mem.buf.readInt16LE(582),-1,'branch 2 patched to Never type=-1');
 assert.equal(vmEnv.mem.buf.readInt16LE(584),-42,'branch 2 patched to Never opcode=-42');

 // 2. Verify 4-branch OR dynamic seal (leave-room jump) patches AND restores all 4 branches:
 const origBytes=[];
 for(const [off,sz]of [[920,20],[960,16],[990,24],[1030,16]]){
  vmEnv.mem.buf.writeUInt16LE(sz,off);vmEnv.mem.buf.writeInt16LE(2,off+2);vmEnv.mem.buf.writeInt16LE(-17,off+4);
  origBytes.push([off,Buffer.from(vmEnv.mem.buf.subarray(off,off+16))]);
 }
 const row={
  id:'dynamic:boss:queen-shadow:native:13245:120:0',oi:3396,x:16700,y:1089,layer:6,hp:9000,flags:0x80000000,
  spawn:{kind:'normal_boss',parent_id:'queen-shadow',event_point:'native:13245:120',ordinal:0,generation:1},
  visual_pose:{x:16700,y:1082,animation:1,direction:0,frame:2,scale_x:1,scale_y:1,angle:0},
  boss_state:{gate_locked:true,config_av8:0,config_av13:2,form_flags:0,carrier_state:0,vis_effect:0,vis_effect_param:0,vis_visible:true},
 };
 vmEnv.ctx.setPeer({resource:14,character:{hp:100},enemies:[row]});
 vmEnv.ctx.syncNormalBosses(vmEnv.ctx.peer.enemies);
 for(const [off]of origBytes)assert.equal(vmEnv.mem.buf.readInt16LE(off+4),-42,'all 4 OR-branches sealed with Never at '+off);

 // 3. Simulate Client local AI moving 3396 AV[23]/AV[24] & 3397 to right wall (17250) before tickHook:
 const synced=vmEnv.ctx.normalBossRecords.get(row.id);
 const vis=vmEnv.tableObjects.get(60);
 synced.p._setPos(17250,1150);synced.p._values.set(23,17250);synced.p._values.set(24,1150);
 vis._setPos(17250,1143);
 vmEnv.flushedSprites.length=0;
 vmEnv.ctx.stepClientNormalBossPoses(false,false);
 assert.equal(synced.p._getX(),16700,'queen-shadow 3396 hoX snapped to Host');
 assert.equal(synced.p._values.get(23),16700,'queen-shadow 3396 AV[23] snapped to Host X');
 assert.equal(synced.p._values.get(24),1089,'queen-shadow 3396 AV[24] snapped to Host Y');
 assert.equal(vis._getX(),16700,'queen-shadow 3397 snapped to Host X');
 assert.equal(vis._getY(),1082,'queen-shadow 3397 snapped to Host Y');
 assert.equal(vis._getRcChanged(),0,'queen-shadow 3397 rcChanged cleared after GPU sprite flush');
 assert.ok(vmEnv.flushedSprites.some(s=>s.oi===3397&&s.x===16700&&s.y===1082),'updateActiveSprite flushed 3397 before f_Display');

 // Unseal on release restores all 4 OR-branch condition bytes cleanly:
 vmEnv.ctx.releaseLeaveRoomJumpSeals();
 for(const [off,raw]of origBytes)assert.deepEqual(Buffer.from(vmEnv.mem.buf.subarray(off,off+16)),raw,'OR-branch restored at '+off);
});

test('bloated-root seals room-wipe G22421 on Client before spawn and destructionHook never blacklists a living Client Boss',()=>{
 const rootBoss={
  boss_id:'bloated-root',resource:14,main_oi:3372,main_hfii:3585,visual_oi:1859,hp_carrier_oi:1865,
  config_oi:1878,initialization_av:12,companion_ois:[1859,1861,1865,1866],
  arena:{min_x:18560,max_x:20000,min_y:2272,max_y:3360},
  spawn_av_init:{},spawn_flag_init:{},
  combat_birth_groups:[{source_group:13210,action_offset:100,hfii:3585}],
  leave_room_jump_groups:[],
  room_wipe_destroy_groups:[{source_group:22421,offset:1200,flags:0x2000,never_conditions:[{offset:1220,size:20}]}],
 };
 const vmEnv=createBossVm('client',[rootBoss],null,{
  resource:14,localHp:100,
  onCreate(p,_slot,table){
   const bFixed=((p._creationId&0xffff)<<16)|(p._slot&0xffff);
   table.set(70,makeFakeObject(70,1859,p._getX(),p._getY(),{av4:bFixed}));
   table.set(71,makeFakeObject(71,1865,p._getX(),p._getY(),{av4:bFixed,hp:19000}));
  },
 });
 vmEnv.mem.buf.writeUInt16LE(0x2000,1204);
 vmEnv.mem.buf.writeUInt16LE(20,1220);vmEnv.mem.buf.writeInt16LE(2,1222);vmEnv.mem.buf.writeInt16LE(-25,1224);
 const row={
  id:'dynamic:boss:bloated-root:native:13210:100:0',oi:3372,x:19632,y:3088,layer:6,hp:19000,flags:0x80000000,
  spawn:{kind:'normal_boss',parent_id:'bloated-root',event_point:'native:13210:100',ordinal:0,generation:1},
  boss_state:{gate_locked:false,config_av8:19000,config_av13:0,form_flags:0,carrier_state:0,vis_effect:0,vis_effect_param:0,vis_visible:true},
 };
 vmEnv.ctx.setPeer({resource:14,character:{hp:100},enemies:[row]});
 vmEnv.ctx.syncNormalBosses(vmEnv.ctx.peer.enemies);
 assert.equal(vmEnv.mem.buf.readUInt16LE(1204)&0x4000,0x4000,'G22421 room-wipe sealed with 0x4000 while Bloated Root is alive');
 assert.equal(vmEnv.mem.buf.readInt16LE(1224),-42,'G22421 room-wipe sealed with Never while Bloated Root is alive');
 const firstRec=vmEnv.ctx.normalBossRecords.get(row.id);
 assert.ok(firstRec,'bloated-root spawned on Client');

 // Even if destructionHook fires natively on a living Client Boss (hp > 0, Flag 4 OFF),
 // normalBossRetiredIds must NOT blacklist r.id so syncNormalBosses cleanly re-spawns it:
 const dStart=ROLE_TRIAL_SOURCE.indexOf('const destructionHook='),dEnd=ROLE_TRIAL_SOURCE.indexOf('\nrpc.exports=',dStart);
 let onDestroy=null;
 const dCtx={
  CONFIG:{role:'client',body:{num:1,addr:0},visual:{num:2,addr:0},enemy_attack_replay:true},
  game:{base:{add:()=>0}},
  Interceptor:{attach:(_addr,cb)=>{onDestroy=cb.onEnter;return {detach(){}};}},
  initSafe:fn=>fn(),
  complete:false,started:true,current:()=>true,hostAttack:null,
  owned:[firstRec],
  inTable:r=>r===firstRec,
  encounterById:new Map(),encounterActors:new Map(),
  enemies:vmEnv.ctx.enemies,
  normalBossRecords:vmEnv.ctx.normalBossRecords,
  normalBossDefeated:vmEnv.ctx.normalBossDefeated,
  normalBossRetiredIds:vmEnv.ctx.normalBossRetiredIds,
  normalBossVisualMirrored:vmEnv.ctx.normalBossVisualMirrored,
  targets:vmEnv.ctx.targets,
  combatHP:r=>vmEnv.ctx.combatHP(r),
  getFlagBit:(p,bit)=>vmEnv.ctx.getFlagBit(p,bit),
  EncounterAttackCore:{naturalDestruction:()=>false},
  ptr:()=>({}),valid:()=>false,reinsert:()=>{},cleanup:()=>{},finish:()=>{},send:()=>{},
 };
 vm.createContext(dCtx);
 vm.runInContext(ROLE_TRIAL_SOURCE.slice(dStart,dEnd),dCtx);
 onDestroy.call({context:{ecx:{toInt32:()=>firstRec.num}}});
 assert.equal(firstRec.queued,true,'destroyed Boss marked queued');
 assert.equal(vmEnv.ctx.normalBossRecords.has(row.id),false,'destroyed Boss removed from active records');
 assert.equal(vmEnv.ctx.normalBossRetiredIds.has(row.id),false,'living Client Boss MUST NOT be blacklisted in normalBossRetiredIds');

 // Next syncNormalBosses immediately re-spawns Bloated Root on Client while Host Boss is still alive:
 firstRec.p._setQueued(true);
 vmEnv.ctx.syncNormalBosses(vmEnv.ctx.peer.enemies);
 const respawned=vmEnv.ctx.normalBossRecords.get(row.id);
 assert.ok(respawned&&respawned!==firstRec,'Client re-spawns Bloated Root when returning while Host Boss is alive');

 // Once defeated on Host, G22421 unseals cleanly:
 vmEnv.ctx.syncNormalBosses([{...row,hp:0,flags:0x80000010}]);
 assert.equal(vmEnv.mem.buf.readUInt16LE(1204)&0x4000,0,'G22421 unsealed after Bloated Root defeat');
 assert.equal(vmEnv.mem.buf.readInt16LE(1224),-25,'G22421 condition restored after Bloated Root defeat');
});

test('client applyBars spawns Boss HP bar on Host model.layer (e.g. layer 10) instead of buried template.layer (layer 6)',()=>{
 const start=ROLE_TRIAL_SOURCE.indexOf('function localBossBar('),end=ROLE_TRIAL_SOURCE.indexOf('\nfunction globals(',start);
 const spawned=[],retired=[];
 const ctx={
  CONFIG:{role:'client',width:25000,height:5000},
  rh:{add:off=>({readS32:()=>off===0xb0?16800:864})},
  CounterVisualCore:require('../tools/counter_visual_core.js'),
  counterPresentation:{apply:()=>{}},
  barTemplateById:new Map([[3379,{oi:3379,hfii:3394,layer:6}]]),
  remoteBars:new Map(),barOriginals:new Map(),barsHidden:true,barUpdates:0,
  hideBossOriginals:()=>{},
  inTable:r=>!r.queued,
  retire:r=>{r.queued=true;retired.push(r);},
  show:()=>{},
  spawnTemplate:(tpl,x,y)=>{
   const r={p:makeFakeObject(80+spawned.length,tpl.oi,x,y,{hfii:tpl.hfii,layer:tpl.layer}),layer:tpl.layer,queued:false};
   spawned.push(r);return r;
  },
 };
 vm.createContext(ctx);
 vm.runInContext(ROLE_TRIAL_SOURCE.slice(start,end),ctx);
 const bar={id:3379,kind:'counter',x:16832,y:1184,width:500,height:16,box_width:500,box_height:16,minimum:0,maximum:18000,minimum_double:0,maximum_double:18000,value:18000,color1:0xff0000,color2:0,layer:10};
 ctx.applyBars([bar],{cam_x:16800,cam_y:864});
 assert.equal(spawned.length,1);
 assert.equal(spawned[0].layer,10,'3379 spawned on Host model.layer=10 instead of template.layer=6');
 // Changing layer respawns on the new layer cleanly:
 ctx.applyBars([{...bar,layer:11}],{cam_x:16800,cam_y:864});
 assert.equal(retired.length,1,'stale layer bar retired');
 assert.equal(spawned[1].layer,11,'respawned on updated layer 11');
});

test('Boss red barrier uses Flag 1 on Host & Client, local hit flash is preserved, Host hit feedback propagates poise/flash, and main_oi stays force-hidden',()=>{
 const thief={
  boss_id:'thief',resource:11,main_oi:2487,main_hfii:7360,visual_oi:2481,hp_carrier_oi:2482,
  config_oi:2484,gate_oi:2290,initialization_av:12,pos_av_x:23,pos_av_y:24,
  companion_ois:[2481,2482,2483],
  arena:{min_x:9504,max_x:10240,min_y:800,max_y:1152},
  spawn_av_init:{'19':-30},spawn_flag_init:{'25':true},
  combat_birth_groups:[{source_group:13670,action_offset:3373372,hfii:7360}],
  leave_room_jump_groups:[],
 };
 // 1. Host captureNormalBossState reads Flag 1 (red combat barrier), NOT Flag 0 (pre-combat grey fog):
 const hostVm=createBossVm('host',[thief],null,{resource:11,localHp:100});
 const hBoss=makeFakeObject(10,2487,9872,1102,{hp:8000,av12:1,flags:0x80000000});
 const hFixed=((hBoss._creationId&0xffff)<<16)|(hBoss._slot&0xffff);
 const hVis=makeFakeObject(11,2481,9872,1102,{av4:hFixed});
 const hHc=makeFakeObject(12,2482,9872,1102,{av4:hFixed,hp:8000,flags:1<<5});
 const hGate=makeFakeObject(13,2290,9504,1024,{flags:1<<0}); // Flag 0 ON (pre-combat fog), Flag 1 OFF
 hostVm.tableObjects.set(10,hBoss);hostVm.tableObjects.set(11,hVis);
 hostVm.tableObjects.set(12,hHc);hostVm.tableObjects.set(13,hGate);
 const hRec=hostVm.ctx.record(hBoss);
 hRec.id='dynamic:boss:thief:native:13670:3373372:0';hRec.normal_boss=true;hRec.normal_boss_id='thief';
 hRec.normal_boss_profile=thief;hRec.visual_oi=2481;hRec.hp_carrier_oi=2482;hRec.spawn={kind:'normal_boss',parent_id:'thief'};
 assert.equal(hostVm.ctx.captureNormalBossState(hRec).gate_locked,false,'pre-combat Flag 0 alone does NOT report gate_locked');
 hGate._setFlags(1<<1); // Flag 1 ON (red solid combat barrier!), Flag 0 OFF
 assert.equal(hostVm.ctx.captureNormalBossState(hRec).gate_locked,true,'combat Flag 1 reports gate_locked=true');

 // 2. Host triggerCommittedHitFeedback writes poise AV[10], clears Flag 5, resets AV[5]=0, and sets Flag 3 on hc & vis:
 hostVm.ctx.triggerCommittedHitFeedback(hRec,142);
 assert.equal(hHc._values.get(10),142,'Host hc AV[10] records Client hit damage for poise accumulation');
 assert.equal((hHc._getFlags()>>>5)&1,0,'Host hc Flag 5 cleared so native G23270 counts Client poise');
 assert.equal(hHc._values.get(5),0,'Host hc AV[5] reset to 0 for 5-frame flash');
 assert.equal((hHc._getFlags()>>>3)&1,1,'Host hc Flag 3 ON triggers native Boss hit reaction');
 assert.equal((hVis._getFlags()>>>3)&1,1,'Host vis Flag 3 ON triggers immediate white hit flash on Host');

 // 3. Client: local white hit flash (effect=2 / Flag 3 ON) is NOT clobbered by Host normal opaque vis_effect,
 //    and main_oi (2487) is force-hidden even when re-shown or created with stale RSFLAG_HIDDEN:
 const cliVm=createBossVm('client',[thief],null,{
  resource:11,localHp:100,
  onCreate(p,_slot,table){
   p._setSprFlags(1); // simulate OCF2_VISIBLEATSTART=0 template with stale rsFlags bit 0 while sprite is visible
   const fixed=((p._creationId&0xffff)<<16)|(p._slot&0xffff);
   table.set(60,makeFakeObject(60,2481,9872,1102,{av4:fixed}));
   table.set(61,makeFakeObject(61,2482,9872,1102,{av4:fixed,hp:8000}));
   table.set(62,makeFakeObject(62,2483,9872,1102,{av4:fixed}));
  },
 });
 const cGate=makeFakeObject(20,2290,9504,1024,{flags:1<<0});
 cliVm.tableObjects.set(20,cGate);
 const row={
  id:'dynamic:boss:thief:native:13670:3373372:0',oi:2487,x:9872,y:1102,layer:6,hp:8000,flags:0x80000000,
  spawn:{kind:'normal_boss',parent_id:'thief',event_point:'native:13670:3373372',ordinal:0,generation:1},
  visual_pose:{x:9872,y:1095,animation:4,direction:16,frame:1,scale_x:1,scale_y:1,angle:0},
  boss_state:{gate_locked:true,config_av8:0,config_av13:0,config_flags:0,form_flags:0,carrier_state:0,vis_effect:0x10001000,vis_effect_param:0xffffffff,vis_visible:true},
 };
 cliVm.ctx.setPeer({resource:11,character:{hp:100},enemies:[row]});
 cliVm.ctx.syncNormalBosses(cliVm.ctx.peer.enemies);
 assert.equal(cGate._getFlags()&3,2,'Client boss扉 locks with Flag 1 ON, Flag 0 OFF (red barrier + 909 solid wall)');
 const cRec=cliVm.ctx.normalBossRecords.get(row.id);
 const cVis=cliVm.tableObjects.get(60);

 // Simulate Client hitting Thief: triggerClientNormalBossHitFlash sets vis Flag 3 ON, native G8980 sets effect=2:
 cliVm.ctx.triggerClientNormalBossHitFlash(cRec);
 assert.equal((cVis._getFlags()>>>3)&1,1,'Client triggerClientNormalBossHitFlash sets vis Flag 3 ON');
 cVis._setSpr(2,50);
 // Also simulate native event revealing main_oi 2487:
 cRec.p._setSprFlags(0);
 cliVm.ctx.stepClientNormalBossPoses(false,false);
 assert.equal(cVis._getSpr().effect,2,'Client active white hit flash (effect=2) preserved against Host normal opaque effect');
 assert.equal(cRec.p._getSprFlags()&1,1,'Client main_oi 2487 editor square re-hidden by stepClientNormalBossPoses');

 // Once G8981 clears hit flash (effect=0, Flag 3 OFF), Host fade effect applies normally:
 cVis._setFlags(0);cVis._setSpr(0,0);
 cliVm.ctx.setPeer({resource:11,character:{hp:100},enemies:[{...row,boss_state:{...row.boss_state,vis_effect:0x10001000,vis_effect_param:0x40ffffff}}]});
 cliVm.ctx.stepClientNormalBossPoses(false,false);
 assert.equal(cVis._getSpr().param,0x40ffffff,'Host semi-transparency applies normally when not in hit flash');
});

test('Boss melee contact hitbox sync preserves Client local damage debounce, Water Sword 2509 syncs exact pose/AV23/AV24, and cadence steps to 60Hz/30Hz',()=>{
 const EncounterAttackCore=require('../tools/encounter_attack_core.js');
 // 1. EncounterAttackCore.bindings accepts parent_oi=65535 (absolute creation without parent):
 const absBindings=EncounterAttackCore.bindings(
  {parent_oi:65535,actor_ois:[2466],created:[{oi:2509,hfii:99,action_offset:100}]},
  null,
  {dynamic:()=>false,dynamicRecords:()=>[],staticRecords:oi=>[{oi,num:7,creation_id:1}]},
 );
 assert.equal(absBindings.has(65535),false);
 assert.equal(absBindings.get(2466).length,1);

 // 2. RoleTrialCore.validate accepts boss_state.hitboxes, projectiles, companions, and dynamic Blood Knight boss_state:
 const RoleTrialCore=require('../tools/role_trial_core.js');
 const makeState=(enemies,resource=13)=>({
  schema:RoleTrialCore.SCHEMA,trial:'t',role:'host',epoch:1,combat_generation:1,sequence:1,resource,
  dat:'a'.repeat(64),
  pose:{x:100,y:200,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0},
  character:{weapon:1,category:0,hp:100,max_hp:100,mp:50,max_mp:50,level:10,currency:0,
   attributes:[5,5,5,5,5,5],equipment:new Array(14).fill(0),skill_rewards:new Array(14).fill(0),
   inventory:new Array(150).fill(0),item_state:new Array(50).fill(0)},
  enemies,effects:[],weapons:[],hits:[],ack:0,active_keys:[],attacks:[],receipts:[],
  target_pose:null,facts:null,bars:null,casts:[],absorption:null,
 });
 const wsEnemy={
  id:'dynamic:boss:water-spirit:native:15165:1:0',oi:3294,x:31200,y:980,layer:6,hp:4200,phase:1,flags:0x80000000,absorbed:0,state:'alive',
  spawn:{kind:'normal_boss',parent_id:'water-spirit',event_point:'native:15165:1',ordinal:0,generation:1},
  boss_state:{
   gate_locked:true,config_av8:0,config_av13:0,form_flags:0,
   hitboxes:[{oi:2507,disabled:false,dmg:38,poise:22,pose:{x:31210,y:975,animation:6,direction:16,frame:2,scale_x:1,scale_y:1,angle:0}}],
   projectiles:[{oi:2509,seq:7,x:31100,y:620,dir:24,angle:0}],
   companions:[{oi:1857,pose:{x:1000,y:900,animation:1,direction:0,frame:0,scale_x:1,scale_y:1,angle:0}}],
  },
 };
 const cfg13={trial:'t',frame_resource:13,dat_sha256:'a'.repeat(64),width:35000,height:5000,body:{layer:6},
  effect_templates:[],weapon_images:[],markers:[],encounters:[],wave_spawners:[],sync_mode:'coop',
  allow_death:true,enemy_lifecycle:true,epoch:1,
  normal_bosses:[{boss_id:'water-spirit',main_oi:3294,combat_birth_groups:[{source_group:15165,action_offset:1}]}]};
 assert.ok(RoleTrialCore.validate(makeState([wsEnemy],13),cfg13,'host',0));
 // Dynamic Blood Knight boss_state (hitboxes + projectiles) is accepted:
 const bkEnemy={
  id:'dynamic:dynamic:blood-knight:native:13107:1:0',oi:812,x:2100,y:1000,layer:6,hp:3000,phase:1,flags:0,absorbed:0,state:'alive',
  spawn:{kind:'dynamic',parent_id:'blood-knight',event_point:'native:13107:1',ordinal:0,generation:1},
  boss_state:{
   hitboxes:[{oi:792,disabled:false,dmg:40,poise:20,pose:{x:2110,y:990,animation:5,direction:0,frame:1,scale_x:1,scale_y:1,angle:0}}],
   projectiles:[{oi:1205,seq:3,x:2200,y:950,dir:0,angle:15}],
  },
 };
 const cfg10={...cfg13,frame_resource:10,normal_bosses:[],encounters:[{encounter_id:'blood-knight',owned_ois:[812],native_plan:{combat_ois:[812],lethal_ois:[812],applications:[{groups:[{source_group:13107,action_offset:1}]}]}}]};
 assert.ok(RoleTrialCore.validate(makeState([bkEnemy],10),cfg10,'host',0));
 // Reject malformed hitbox rows:
 assert.throws(()=>RoleTrialCore.validate(makeState([{
  ...wsEnemy,boss_state:{gate_locked:true,config_av8:0,config_av13:0,form_flags:0,hitboxes:[{oi:2507,disabled:'nope',dmg:0,poise:0,pose:{x:0,y:0,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0}}]}
 }],13),cfg13,'host',0));

 // 3. Host captures hitbox Flag[1]/AV[8]/AV[15] + tracked projectile 2509 & elevates cadence (60Hz on swing, 30Hz on projectile):
 const waterSpirit={
  boss_id:'water-spirit',resource:13,main_oi:3294,main_hfii:77,visual_oi:2506,hp_carrier_oi:2508,
  config_oi:2510,gate_oi:2290,initialization_av:12,pos_av_x:23,pos_av_y:24,
  companion_ois:[2506,2507,2508],
  attack_hitbox_ois:[2507],
  sync_projectile_ois:{'2509':{pos_av_x:23,pos_av_y:24}},
  arena:{min_x:30500,max_x:32000,min_y:400,max_y:1300},
  spawn_av_init:{'19':-30},spawn_flag_init:{'25':true},
  combat_birth_groups:[{source_group:15165,action_offset:100,hfii:77}],
  leave_room_jump_groups:[],
 };
 const hostVm=createBossVm('host',[waterSpirit],null,{resource:13,width:35000,localHp:100});
 const hBoss=makeFakeObject(10,3294,31200,980,{hp:4200,av12:1,flags:0x80000000});
 const hFixed=((hBoss._creationId&0xffff)<<16)|(hBoss._slot&0xffff);
 const hVis=makeFakeObject(11,2506,31200,980,{av4:hFixed});
 const hHc=makeFakeObject(12,2508,31200,980,{av4:hFixed,hp:4200});
 // Active tail hitbox (Flag 1 = OFF -> active, AV[8]=45 dmg, AV[15]=25 poise):
 const hBox=makeFakeObject(13,2507,31240,970,{av4:hFixed,flags:0,av8:45});
 hBox._values.set(15,25);
 hBox.add(0x140).writeS32(9); // anim 9 (tail whip)
 // Host Water Sword 2509 in mid-air (ceiling Y=540, dir=24):
 const hSword=makeFakeObject(14,2509,31120,540,{});
 hSword.add(0xec).writeS32(24);
 hostVm.tableObjects.set(10,hBoss);hostVm.tableObjects.set(11,hVis);hostVm.tableObjects.set(12,hHc);
 hostVm.tableObjects.set(13,hBox);hostVm.tableObjects.set(14,hSword);
 const hRec=hostVm.ctx.record(hBoss);
 hRec.id='dynamic:boss:water-spirit:native:15165:100:0';hRec.normal_boss=true;hRec.normal_boss_id='water-spirit';
 hRec.normal_boss_profile=waterSpirit;hRec.visual_oi=2506;hRec.hp_carrier_oi=2508;hRec.spawn={kind:'normal_boss',parent_id:'water-spirit'};
 const hSwordRec=hostVm.ctx.record(hSword);
 hRec._trackedProjectiles=[{seq:17,oi:2509,r:hSwordRec}];
 hostVm.ctx.normalBossRecords.set(hRec.id,hRec);
 const captured=hostVm.ctx.captureNormalBossState(hRec);
 assert.equal(captured.hitboxes.length,1);
 assert.equal(captured.hitboxes[0].oi,2507);
 assert.equal(captured.hitboxes[0].disabled,false,'Flag 1 OFF means hitbox is active');
 assert.equal(captured.hitboxes[0].dmg,45);
 assert.equal(captured.hitboxes[0].poise,25);
 assert.equal(captured.hitboxes[0].pose.animation,9);
 assert.equal(captured.projectiles.length,1);
 assert.equal(captured.projectiles[0].oi,2509);
 assert.equal(captured.projectiles[0].seq,17);
 assert.equal(captured.projectiles[0].y,540);
 assert.equal(captured.projectiles[0].dir,24);
 const cadenceActive=hostVm.ctx.hostBossUrgentCadence();
 assert.equal(cadenceActive.snapCap,1,'active melee hitbox steps Host snapshot cadence to 60Hz');
 assert.equal(cadenceActive.urgent,true,'hitbox activation transition triggers urgent snapshot');
 // When hitbox disables (Flag 1 ON) while Water Sword 2509 is still live, cadence stays 30Hz (snapCap=2):
 hBox._setFlags(1<<1);
 hostVm.ctx.hostBossUrgentCadence(); // transition tick
 const cadenceProj=hostVm.ctx.hostBossUrgentCadence();
 assert.equal(cadenceProj.snapCap,2,'live tracked projectile keeps Host cadence at 30Hz');

 // 4. Client applyBossHitboxState syncs Flag[1]/AV[8]/AV[15]/pose WITHOUT clobbering local Flag[2/15/17/18] or AV[41];
 //    Client applyBossProjectiles updates Water Sword 2509 pose + AV[23]/AV[24] to match Host:
 const cliVm=createBossVm('client',[waterSpirit],null,{resource:13,width:35000,localHp:100});
 const cBoss=makeFakeObject(20,3294,31200,980,{hp:4200,av12:1,flags:0x80000000});
 const cFixed=((cBoss._creationId&0xffff)<<16)|(cBoss._slot&0xffff);
 const cBox=makeFakeObject(21,2507,30000,1200,{av4:cFixed,flags:(1<<1)|(1<<2)|(1<<15)|(1<<17)|(1<<18)});
 cBox._values.set(41,28); // active Client local hit cooldown (AV[41])
 const cSword=makeFakeObject(22,2509,30900,990,{}); // drifted Client sword on floor
 cSword._values.set(23,30900);cSword._values.set(24,990);
 cliVm.tableObjects.set(20,cBoss);cliVm.tableObjects.set(21,cBox);cliVm.tableObjects.set(22,cSword);
 const cRec=cliVm.ctx.record(cBoss);
 cRec.id=hRec.id;cRec.normal_boss=true;cRec.normal_boss_id='water-spirit';cRec.normal_boss_profile=waterSpirit;
 const cBoxRec=cliVm.ctx.record(cBox);
 const cSwordRec=cliVm.ctx.record(cSword);
 cRec._clientProjectiles=new Map([[17,{r:cSwordRec,oi:2509,pos_av_x:23,pos_av_y:24}]]);

 const activeHbKeys=new Set();
 cliVm.ctx.applyBossHitboxState(cBoxRec,captured.hitboxes[0],cliVm.ctx.normalBossHitboxMirrored,activeHbKeys);
 assert.equal(cBox._getX(),31240,'Client tail hitbox X synced to Host');
 assert.equal(cBox._getY(),970,'Client tail hitbox Y synced to Host');
 assert.equal(cBox._getAnim().anim,10,'Client tail hitbox anim+1 forced to Host animation 9');
 assert.equal((cBox._getFlags()>>>1)&1,0,'Client hitbox Flag[1] cleared (enabled) for native contact damage');
 assert.equal((cBox._getFlags()>>>2)&1,1,'Client local Flag[2] untouched');
 assert.equal((cBox._getFlags()>>>15)&1,1,'Client local Flag[15] (damage debounce) untouched');
 assert.equal((cBox._getFlags()>>>17)&1,1,'Client local Flag[17] untouched');
 assert.equal((cBox._getFlags()>>>18)&1,1,'Client local Flag[18] untouched');
 assert.equal(cBox._values.get(41),28,'Client local AV[41] hit cooldown untouched');
 assert.equal(cBox._values.get(8),45,'Client hitbox damage AV[8] synced');
 assert.equal(cBox._values.get(15),25,'Client hitbox poise AV[15] synced');

 cliVm.ctx.applyBossProjectiles(cRec,captured.projectiles);
 assert.equal(cSword._getX(),31120,'Client Water Sword 2509 X locked to Host');
 assert.equal(cSword._getY(),540,'Client Water Sword 2509 Y locked to Host ceiling');
 assert.equal(cSword._values.get(23),31120,'Client Water Sword 2509 AV[23] synced');
 assert.equal(cSword._values.get(24),540,'Client Water Sword 2509 AV[24] synced');
});

test('cutscene lock release, intro milestone settling, post-intro lock gating, in_cutscene Boss state, and DAT-verified readSafeSpawn',()=>{
 const RoleTrialCore=require('../tools/role_trial_core.js');
 const yurisR13={
  boss_id:'yuris-r13',resource:13,main_oi:2383,main_hfii:2400,visual_oi:2384,hp_carrier_oi:2386,
  config_oi:2388,gate_oi:2932,initialization_av:12,pos_av_x:23,pos_av_y:24,
  intro_settled_global:[526,5],
  companion_ois:[2384,2386,2387],attack_hitbox_ois:[2387],articulated_visual_ois:[],sync_projectile_ois:{},
  arena:{min_x:13344,max_x:14432,min_y:-400,max_y:400},
  spawn_av_init:{},spawn_flag_init:{},
  combat_birth_groups:[{source_group:13254,action_offset:100,hfii:2400}],
  leave_room_jump_groups:[],
 };
 // 1. Host inside Yuris R13 intro cutscene (OI 26 Flag[22]=ON) exports boss_state.in_cutscene=true:
 const hostVm=createBossVm('host',[yurisR13],null,{resource:13,localHp:100});
 const hSys=makeFakeObject(30,26,0,0,{flags:1<<22});
 hSys._values.set(3,60);hSys._values.set(4,0);
 hostVm.tableObjects.set(30,hSys);
 const hBoss=makeFakeObject(10,2383,13800,200,{hp:5000,av12:1,flags:0x80000000});
 hostVm.tableObjects.set(10,hBoss);
 const hRec=hostVm.ctx.record(hBoss);
 hRec.id='dynamic:boss:yuris-r13:native:13254:100:0';hRec.normal_boss=true;hRec.normal_boss_id='yuris-r13';hRec.normal_boss_profile=yurisR13;
 assert.equal(hostVm.ctx.isLocalCutsceneActive(),true,'OI 26 Flag[22] detects Host intro cutscene');
 const bsIntro=hostVm.ctx.captureNormalBossState(hRec);
 assert.equal(bsIntro.in_cutscene,true,'captureNormalBossState flags in_cutscene during Host intro');
 // RoleTrialCore accepts optional boolean in_cutscene on normal_boss boss_state:
 const cfg={
  trial:'t-cs',frame_resource:13,dat_sha256:'a'.repeat(64),width:20000,height:5000,body:{layer:6},
  effect_templates:[],weapon_images:[],markers:[],encounters:[],wave_spawners:[],sync_mode:'coop',
  allow_death:true,enemy_lifecycle:true,epoch:1,normal_bosses:[yurisR13],
 };
 const samplePacket={
  schema:RoleTrialCore.SCHEMA,trial:'t-cs',role:'host',epoch:1,resource:13,sequence:1,combat_generation:1,
  dat:'a'.repeat(64),
  pose:{x:13700,y:200,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0},
  character:{weapon:0,category:0,hp:100,max_hp:100,mp:50,max_mp:50,level:1,currency:0,attributes:[1,1,1,1,1,1],equipment:new Array(14).fill(0),skill_rewards:new Array(14).fill(0),inventory:new Array(150).fill(0),item_state:new Array(50).fill(0)},
  enemies:[{id:hRec.id,oi:2383,x:13800,y:200,layer:6,hp:5000,phase:0,flags:0x80000000,absorbed:0,state:'alive',spawn:{kind:'normal_boss',parent_id:'yuris-r13',event_point:'native:13254:100',ordinal:0,generation:1},boss_state:bsIntro}],
  effects:[],weapons:[],hits:[],ack:0,active_keys:[],attacks:[],receipts:[],target_pose:null,facts:null,bars:null,casts:[],absorption:null,
 };
 RoleTrialCore.validate(samplePacket,cfg,'host',0);
 hSys._setFlags(0);
 assert.equal(hostVm.ctx.captureNormalBossState(hRec).in_cutscene,undefined,'in_cutscene omitted once intro ends');

 // 2. Client: stuck in シーン開始 (OI 26 Flag[22]/Flag[5]/AV[20]/AV[50], OI 8 Flag[31], OI 20 Flag[6])
 //    gets released cleanly by releaseCutsceneLock(), and normalBossLockedGlobals unlocks 526 until >=5:
 const cliVm=createBossVm('client',[yurisR13],null,{resource:13,localHp:100});
 const cSys=makeFakeObject(30,26,0,0,{flags:(1<<22)|(1<<5)|(1<<25)});
 cSys._values.set(3,60);cSys._values.set(4,0);cSys._values.set(20,13888);cSys._values.set(50,527);
 const cHurt=makeFakeObject(31,8,0,0,{flags:1<<31});
 const cCtrl=makeFakeObject(32,20,0,0,{flags:(1<<5)|(1<<6)|(1<<11)|(1<<12)});
 cCtrl._values.set(0,1);cCtrl._values.set(1,1);
 cliVm.tableObjects.set(30,cSys);cliVm.tableObjects.set(31,cHurt);cliVm.tableObjects.set(32,cCtrl);
 assert.equal(cliVm.ctx.isLocalCutsceneActive(),true);
 assert.equal(cliVm.ctx.releaseCutsceneLock(),true);
 assert.equal(cliVm.ctx.isLocalCutsceneActive(),false,'OI 26 Flag[22/25], AV[20/50] cleared');
 assert.equal((cSys._getFlags()>>>5)&1,0,'OI 26 Flag[5] cleared');
 assert.equal((cHurt._getFlags()>>>31)&1,0,'OI 8 Flag[31] input lock cleared');
 assert.equal((cCtrl._getFlags()>>>6)&1,0,'OI 20 Flag[6] cleared');
 assert.equal(cCtrl._values.get(0),0,'OI 20 AV[0] reset');
 assert.equal(cliVm.ctx.releaseCutsceneLock(),false,'no-op once already unlocked');

 // 3. normalBossLockedGlobals never locks Yuris R13 526 while <5, and locks it once >=5:
 let g526=0;
 cliVm.ctx.globals=()=>idx=>idx===526?g526:0;
 cliVm.ctx.normalBossRecords.set(hRec.id,{normal_boss_id:'yuris-r13'});
 assert.equal(cliVm.ctx.normalBossLockedGlobals().has(526),false,'526 unlocked below 5 so intro milestone can settle');
 assert.equal(cliVm.ctx.normalBossLockedGlobals().has(524),true,'defeat global 524 stays locked');
 g526=5;
 assert.equal(cliVm.ctx.normalBossLockedGlobals().has(526),true,'526 locked once >=5 so post-defeat cannot prematurely overwrite');

 // 4. DAT-verified readSafeSpawn checks AV[3]>=5, AV[4]==0, Flag[22/25]==OFF, AV[20/50]==0 (not broken AV[3]!==5):
 const safeSrcStart=ROLE_TRIAL_SOURCE.indexOf('readSafeSpawn(){');
 const safeSrcEnd=ROLE_TRIAL_SOURCE.indexOf('},cancel(){',safeSrcStart)+1;
 const bodyObj=makeFakeObject(1,122,1200,800,{});
 const pmoObj=makeFakeObject(2,99,0,0,{flags:1<<25}); // Flag[25]=grounded
 const sysObj=makeFakeObject(3,26,0,0,{flags:0});
 sysObj._values.set(3,120);sysObj._values.set(4,0); // normal live frame after 2 seconds (AV[3]=120 > 5!)
 const safeCtx={
  closing:false,complete:false,rescuePreludeLive:false,
  CONFIG:{body:{addr:bodyObj},platform_observer:{addr:pmoObj},sysflag_bank:{addr:sysObj}},
  ptr:x=>x,valid:()=>true,originalPlayerHp:()=>100,
  getFlagBit:(p,b)=>((p._getFlags()>>>b)&1)!==0,
  safeNumber:(p,i)=>p._values.get(i)||0,
  liveSysflagPtr:()=>sysObj,
  normalBossRecords:new Map(),inTable:()=>true,combatHP:()=>0,
 };
 vm.createContext(safeCtx);
 const api=vm.runInContext('({'+ROLE_TRIAL_SOURCE.slice(safeSrcStart,safeSrcEnd)+'})',safeCtx);
 const rNormal=api.readSafeSpawn();
 assert.equal(rNormal.in_cutscene,false,'AV[3]=120 (>=5), AV[4]=0, Flag[22]=OFF must NOT report in_cutscene');
 assert.equal(rNormal.safe,true,'grounded healthy Host in normal play is safe spawn');
 sysObj._setFlags(1<<22); // シーン開始
 assert.equal(api.readSafeSpawn().in_cutscene,true,'OI 26 Flag[22]=ON reports in_cutscene');
 assert.equal(api.readSafeSpawn().safe,false);
 sysObj._setFlags(0);sysObj._values.set(3,2); // frame fade-in (<5 ticks)
 assert.equal(api.readSafeSpawn().in_cutscene,true,'AV[3]<5 fade-in reports in_cutscene');
 sysObj._values.set(3,60);sysObj._values.set(4,4); // pause/menu
 assert.equal(api.readSafeSpawn().in_cutscene,true,'AV[4]!=0 pause reports in_cutscene');
});
