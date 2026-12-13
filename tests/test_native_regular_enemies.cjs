const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const ROOT=path.resolve(__dirname,'..');
const ROLE_TRIAL_SOURCE=fs.readFileSync(path.join(ROOT,'tools/native_role_trial.js'),'utf8');
const ROLE_TRIAL_CORE=require('../tools/role_trial_core.js');

function fnSlice(startMarker,endMarker){
 const start=ROLE_TRIAL_SOURCE.indexOf(startMarker);
 assert.notEqual(start,-1,'missing start marker: '+startMarker);
 const end=ROLE_TRIAL_SOURCE.indexOf(endMarker,start);
 assert.notEqual(end,-1,'missing end marker: '+endMarker);
 return ROLE_TRIAL_SOURCE.slice(start,end);
}

function makeFakeObject(slot,oi,x=100,y=200,{hfii=1,creationId=1,layer=6,hp=68,av4=0,flags=0,dir=0,objFlags=0,anim=0,animDir=0,frame=0}={}){
 const values=new Map([[2,0],[4,av4],[7,hp]]);
 let curX=x,curY=y,curDir=dir,curFlags=flags>>>0,curObjFlags=objFlags>>>0;
 let curAnim=anim,curAnimDir=animDir,curFrame=frame,animForced=0,dirForced=0,frameForced=0,animStopped=0;
 let scaleX=1,scaleY=1,angle=0;
 const cell=index=>({
  readU32:()=>0,
  add(off){
   if(off!==8)throw new Error('unexpected cell off '+off);
   return {
    readS32:()=>values.get(index)||0,
    writeS32:v=>{values.set(index,v|0);},
    readDouble:()=>values.get(index)||0,
    writeDouble:v=>{values.set(index,v);},
   };
  },
  writeU32:()=>{},
 });
 const animBlock={
  writeS32:v=>{animForced=v|0;},
  add(d){
   if(d===4)return {writeS32:v=>{dirForced=v|0;}};
   if(d===0xc)return {writeS32:v=>{animStopped=v|0;}};
   if(d===0x10)return {readS32:()=>curAnim};
   if(d===0x18)return {readS32:()=>curAnimDir};
   if(d===0x44)return {readS32:()=>curFrame};
   if(d===0x4c)return {writeS32:v=>{frameForced=v|0;}};
   throw new Error('unexpected anim offset 0x'+d.toString(16));
  },
 };
 const p={
  _slot:slot,_oi:oi,_hfii:hfii,_creationId:creationId,_layer:layer,_values:values,
  get _x(){return curX;},set _x(v){curX=v|0;},
  get _y(){return curY;},set _y(v){curY=v|0;},
  get _dir(){return curDir;},set _dir(v){curDir=v|0;},
  get _flags(){return curFlags;},set _flags(v){curFlags=v>>>0;},
  get _objFlags(){return curObjFlags;},set _objFlags(v){curObjFlags=v>>>0;},
  get _anim(){return curAnim;},set _anim(v){curAnim=v|0;},
  get _animDir(){return curAnimDir;},set _animDir(v){curAnimDir=v|0;},
  get _frame(){return curFrame;},set _frame(v){curFrame=v|0;},
  get _animForced(){return animForced;},get _dirForced(){return dirForced;},
  get _frameForced(){return frameForced;},get _animStopped(){return animStopped;},
  _applyAnimate(){
   if(animForced>0)curAnim=animForced-1;
   if(dirForced>0)curAnimDir=dirForced-1;
   if(frameForced>0)curFrame=frameForced-1;
  },
  isNull:()=>false,
  equals(other){return !!other&&other._slot===slot&&other._creationId===creationId;},
  readS16:()=>slot,
  add(off){
   if(off===4)return {readU32:()=>0x200};
   if(off===0x10)return {readU16:()=>hfii};
   if(off===0x12)return {readU16:()=>oi};
   if(off===0x1a)return {readU16:()=>creationId};
   if(off===0x4c)return {readS32:()=>curX,writeS32:v=>{curX=v|0;}};
   if(off===0x54)return {readS32:()=>curY,writeS32:v=>{curY=v|0;}};
   if(off===0x7c)return {readU16:()=>curObjFlags,writeU16:v=>{curObjFlags=v&0xffff;}};
   if(off===0x80)return {readU32:()=>0x100};
   if(off===0x84)return {readU32:()=>layer};
   if(off===0xb8)return {readU32:()=>0x140};
   if(off===0xe0)return {readFloat:()=>scaleX,writeFloat:v=>{scaleX=v;}};
   if(off===0xe4)return {readFloat:()=>scaleY,writeFloat:v=>{scaleY=v;}};
   if(off===0xe8)return {readFloat:()=>angle,writeFloat:v=>{angle=v;}};
   if(off===0xec)return {readS32:()=>curDir,writeS32:v=>{curDir=v|0;}};
   if(off===0x100)return {readPointer:()=>({add:bOff=>cell((bOff/16)|0)}),add:d=>{if(d===4)return {readU32:()=>64};throw new Error('bad v+'+d);}};
   if(off===0x140)return animBlock;
   if(off===0x168)return {readU32:()=>curFlags,writeU32:v=>{curFlags=v>>>0;}};
   throw new Error('unexpected object offset 0x'+off.toString(16));
  },
 };
 return p;
}

function makeHarness(role='client',opts={}){
 const tableMap=new Map();
 const ptrByAddr=new Map();
 let nextAddr=0x10000;
 function putObj(p){
  const addr=nextAddr;nextAddr+=0x100;
  p._addr=addr;
  tableMap.set(p._slot,p);
  ptrByAddr.set(addr,p);
  return {p,num:p._slot,oi:p._oi,creation_id:p._creationId,queued:false};
 }
 const tableMem={
  readByteArray(n){
   const buf=new ArrayBuffer(n),v=new DataView(buf);
   for(const [slot,p]of tableMap)if(slot*8+4<=n)v.setUint32(slot*8,p._addr,true);
   return buf;
  },
 };
 let camX=opts.camX||0,camY=opts.camY||0;
 const rh={
  add(off){
   if(off===0xb0)return {readS32:()=>camX};
   if(off===0xb4)return {readS32:()=>camY};
   if(off===0x19c)return {readS32:()=>640};
   if(off===0x1a0)return {readS32:()=>352};
   if(off===0x40)return {readU32:()=>64};
   if(off===0x1278)return {readPointer:()=>tableMem};
   throw new Error('unexpected rh offset 0x'+off.toString(16));
  },
 };
 const destroyed=[],sealedOps=[],unsealedOps=[],spawnReplays=[];
 const markers=opts.markers||[
  {id:'m:single',oi:1282,enemy_oi:781,source_root_oi:781,source_placement_id:'m:single',hfii:101,x:300,y:200,layer:6,coop_enabled:true,lethal_enabled:true,capabilities:{phases:true},requires_source_parent:false},
  {id:'m:multi/hp:1616',oi:1430,enemy_oi:1616,source_root_oi:1429,source_placement_id:'m:multi',hfii:202,x:800,y:150,layer:6,coop_enabled:true,lethal_enabled:true,capabilities:{phases:true},requires_source_parent:true},
 ];
 const spawnGroups=opts.regularSpawnGroups||[
  {source_group:14886,offset:1000,size:64,flags:0,action_offset:1048,parent_oi:1282,created_oi:781,hfii:500,conditions:[{offset:1016,size:32}]},
  {source_group:16217,offset:2000,size:64,flags:0,action_offset:2048,parent_oi:1430,created_oi:1429,hfii:600,conditions:[{offset:2016,size:32}]},
  {source_group:16218,offset:2100,size:64,flags:0,action_offset:2148,parent_oi:1430,created_oi:1429,hfii:600,conditions:[{offset:2116,size:32}]},
 ];
 const wipeGroups=opts.regularRoomWipeGroups||[
  {source_group:10625,offset:3000,size:48,flags:0,destroys:[781,782],conditions:[{offset:3016,size:16}]},
  {source_group:11390,offset:3100,size:48,flags:0,destroys:[1429,1616,1427],conditions:[{offset:3116,size:16}]},
 ];
 const resetGroups=opts.regularSpawnResetGroups||[
  {source_group:13164,offset:4000,size:48,flags:0,conditions:[{offset:4016,size:16}]},
 ];
 const companions=opts.regularFamilyCompanions||{'781':[782],'1429':[1616,1427],'1479':[1474,1476,1477]};
 const visualByRoot=opts.regularVisualByRoot||{'781':782,'1429':1427,'1479':1474};
 const provRows=new Map(),provRoots=new Map(),provPlacements=new Map([['1282:101',{id:'m:single'}],['1430:202',{id:'m:multi'}]]);
 const enemyProvenance={
  registry:{
   rows:provRows,roots:provRoots,placements:provPlacements,
   profile:{roots:[
    {group:14886,oi:781,hfii:500,parent_oi:1282,family_id:'f781'},
    {group:16217,oi:1429,hfii:600,parent_oi:1430,family_id:'f1429'},
    {group:16218,oi:1429,hfii:600,parent_oi:1430,family_id:'f1429'},
   ]},
   get(r){return provRows.get(r.num+':'+r.creation_id)||null;},
   born(r,spec,parent){
    const pl=provPlacements.get(parent.oi+':'+parent.hfii);
    if(!pl)return null;
    const row={...r,placement_id:pl.id,family_id:spec.family_id,depth:0,parent_key:null,source_group:spec.group};
    provRows.set(r.num+':'+r.creation_id,row);
    provRoots.set(r.num+':'+r.creation_id,row);
    return row;
   },
  },
 };
 const enemies=new Map();
 const targets=new Set();
 const armed=[];
 const ctx={
  CONFIG:{role,frame_resource:13,width:6000,height:3000,markers,regular_spawn_groups:spawnGroups,regular_spawn_reset_groups:resetGroups,
   regular_room_wipe_groups:wipeGroups,regular_family_companions:companions,regular_visual_by_root:visualByRoot},
  rh,ptr:addr=>ptrByAddr.get(addr),
  enemies,targets,authority:{arm:id=>armed.push(id)},
  hostAttack:null,combatOpen:true,peerVisible:true,closing:false,rescuePreludeLive:false,peer:null,lastLoop:10,
  markerById:new Map(markers.map(m=>[m.id,m])),
  enemyProvenance,
  regularSpawnGroups:spawnGroups,regularSpawnResetGroups:resetGroups,regularRoomWipeGroups:wipeGroups,
  regularFamilyCompanions:companions,regularVisualByRoot:visualByRoot,
  regularSpawnGroupById:new Map(spawnGroups.map(g=>[g.source_group,g])),
  regularSpawnGroupsByPair:new Map(spawnGroups.map(g=>[g.parent_oi+':'+g.created_oi,g])),
  activeRegularMarkerOis:[...new Set(spawnGroups.map(g=>g.parent_oi))],
  regularSeals:[],clientRegularPending:new Map(),clientRegularMissing:new Map(),clientRegularOrphanTicks:new Map(),
  regularVisualMirrored:new Map(),retiredNativeKeys:new Set(),
  regularSpawnDomainCache:null,lastHostCam:null,lastPeerCam:null,regularRestResetPending:false,
  animate:p=>{p._applyAnimate();},
  releaseCompanionPose:vis=>{
   const a=vis.p.add(0x140);a.writeS32(0);a.add(4).writeS32(0);a.add(0x4c).writeS32(0);a.add(0xc).writeS32(0);
  },
  ownedSlots:()=>new Set(),
  inTable:r=>!!r&&tableMap.get(r.num)===r.p&&r.p._creationId===r.creation_id&&!(r.p._objFlags&1),
  record:p=>({p,num:p._slot,oi:p._oi,creation_id:p._creationId,queued:false}),
  fixed:r=>((r.creation_id<<16)|r.num)>>>0,
  position:(p,x,y)=>{p._x=x;p._y=y;},
  reinsert:()=>{},
  destroy:p=>{p._objFlags|=1;destroyed.push({slot:p._slot,oi:p._oi});},
  combatHP:r=>r.p._values.get(7)||0,
  numericCell:c=>c.add(8).readS32(),
  coopFor:()=>true,
  ensureWaveCombatTargets:()=>{},
  rememberHealth:()=>{},
  registerEnemy:p=>{
   const r={p,num:p._slot,oi:p._oi,creation_id:p._creationId,queued:false};
   const origin=enemyProvenance.registry.get(r);
   const mk=markers.find(m=>(m.source_placement_id||m.id)===(origin&&origin.placement_id)&&m.enemy_oi===r.oi);
   if(mk){r.id=mk.id;enemies.set(r.num,r);}
  },
  sealDynamicGroup:(spec,src)=>{const seal={offset:spec.offset,source_group:spec.source_group,src};sealedOps.push(seal);return seal;},
  unsealDynamicGroup:seal=>{unsealedOps.push(seal);},
  NativeEventDomain:{create:()=>({memory:{shadow:null,list:null},bindThread(){},run(){throw new Error('should be stubbed');}})},
 };
 const slice=
  fnSlice('function safeNumber(p,index){','function setWaveAV(')+'\n'+
  fnSlice('function recordFor(id){','function selectedNative(')+'\n'+
  fnSlice('function getFlagBit(p,bit){','function readFlagsU32(')+'\n'+
  fnSlice('function findLiveObjectsByOi(oi){','function findArenaObjectsByOi(')+'\n'+
  fnSlice('function regularEnemySyncEnabled(){','function syncWorldInterest(');
 vm.createContext(ctx);
 vm.runInContext(slice,ctx);
 // Override runRegularSpawnGroup with a deterministic fake native creator for unit testing
 ctx.runRegularSpawnGroup=(spec,markerRec)=>{
  spawnReplays.push({group:spec.source_group,parent_oi:spec.parent_oi,marker_hfii:markerRec.p._hfii});
  const slot=30+spawnReplays.length;
  const p=makeFakeObject(slot,spec.created_oi,markerRec.p._x,markerRec.p._y,{hfii:spec.hfii,creationId:10+spawnReplays.length,hp:68});
  const rec=putObj(p);
  return [rec];
 };
 return {ctx,putObj,tableMap,destroyed,sealedOps,unsealedOps,spawnReplays,armed,
  setCam:(x,y)=>{camX=x;camY=y;}};
}

test('RoleTrialCore validates optional cam_x/cam_y on target_pose and host-only root_sync on regular enemies',()=>{
 const cfg={role:'client',trial:'t',dat_sha256:'d',frame_resource:12,epoch:1,width:4000,height:2000,body:{layer:6},
  markers:[{id:'m1',enemy_oi:1616,coop_enabled:true,lethal_enabled:true,capabilities:{phases:true}}],
  effect_templates:[],weapon_images:[],bar_templates:[],enemy_lifecycle:true,allow_death:true};
 const basePacket={schema:ROLE_TRIAL_CORE.SCHEMA,trial:'t',role:'host',epoch:1,combat_generation:1,sequence:1,ack:0,
  resource:12,dat:'d',pose:{x:100,y:100,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0},
  target_pose:{body_x:100,body_y:100,proxy_x:100,proxy_y:100,cam_x:640,cam_y:352},
  character:{weapon:1,category:0,hp:100,max_hp:100,mp:50,max_mp:50,level:1,currency:0,
   attributes:[1,1,1,1,1,1],equipment:Array(14).fill(0),skill_rewards:Array(14).fill(0),inventory:Array(150).fill(0),item_state:Array(50).fill(0)},
  enemies:[{id:'m1',oi:1616,x:810,y:190,layer:6,hp:120,phase:1,flags:0,absorbed:0,state:'alive',
   root_sync:{x:800,y:150,dir:16,group:16217}}],
  effects:[],weapons:[],hits:[],active_keys:['m1'],attacks:[],receipts:[],facts:null,bars:null,casts:[],absorption:null};
 assert.equal(ROLE_TRIAL_CORE.validate(basePacket,cfg,'host'),basePacket);
 // Backward compatible 4-key target_pose + enemy without root_sync:
 const legacy=JSON.parse(JSON.stringify(basePacket));
 delete legacy.target_pose.cam_x;delete legacy.target_pose.cam_y;delete legacy.enemies[0].root_sync;
 assert.equal(ROLE_TRIAL_CORE.validate(legacy,cfg,'host'),legacy);
 // Client must NEVER export root_sync:
 const badClient=JSON.parse(JSON.stringify(basePacket));badClient.role='client';
 assert.throws(()=>ROLE_TRIAL_CORE.validate(badClient,{...cfg,role:'host'},'client'),/client cannot export enemy root sync/);
 // Invalid direction or out-of-bounds cam_x rejected:
 const badDir=JSON.parse(JSON.stringify(basePacket));badDir.enemies[0].root_sync.dir=99;
 assert.throws(()=>ROLE_TRIAL_CORE.validate(badDir,cfg,'host'),/invalid enemy root sync/);
 const badCam=JSON.parse(JSON.stringify(basePacket));badCam.target_pose.cam_x=99999;
 assert.throws(()=>ROLE_TRIAL_CORE.validate(badCam,cfg,'host'),/invalid original targeting coordinates/);
});

test('Client syncRegularEnemies seals native spawn/wipe groups, replays exact Host 敵生成, arms, and unseals cleanly',()=>{
 const h=makeHarness('client');
 // Place both markers live on Client
 h.putObj(makeFakeObject(1,1282,300,200,{hfii:101}));
 h.putObj(makeFakeObject(2,1430,800,150,{hfii:202}));
 const hostEnemies=[
  {id:'m:single',oi:781,x:360,y:210,hp:50,root_sync:{x:360,y:210,dir:16,group:14886}},
  {id:'m:multi/hp:1616',oi:1616,x:830,y:190,hp:120,root_sync:{x:800,y:150,dir:0,group:16218}},
 ];
 h.ctx.syncRegularEnemies(hostEnemies);
 // All 2 wipe + 3 spawn + 1 reset = 6 groups sealed on Client
 assert.equal(h.sealedOps.length,6);
 // Both exact Host spawn groups replayed (14886 and specifically variant 16218!)
 assert.deepEqual(h.spawnReplays,[
  {group:14886,parent_oi:1282,marker_hfii:101},
  {group:16218,parent_oi:1430,marker_hfii:202},
 ]);
 // Single-part enemy immediately bound, positioned, faced, and armed:
 const single=h.ctx.recordFor('m:single');
 assert.ok(single);
 assert.equal(single.p._x,360);assert.equal(single.p._y,210);assert.equal(single.p._dir,16);
 assert.equal(h.ctx.targets.has('m:single'),true);
 // Multi-part enemy root created, registered in provenance, and tracked in pending (no double-spawn on next tick!):
 assert.equal(h.ctx.clientRegularPending.has('m:multi'),true);
 h.ctx.syncRegularEnemies(hostEnemies);
 assert.equal(h.spawnReplays.length,2,'must not double-spawn multi-part enemy while hp_carrier initializes');
 // Release seals restores every single seal:
 h.ctx.releaseRegularEnemySeals();
 assert.equal(h.unsealedOps.length,6);
 assert.equal(h.ctx.regularSeals.length,0);
});

test('Client syncRegularEnemies retires missing regular enemies with companions and replaces stale corpses on respawn',()=>{
 const h=makeHarness('client');
 h.putObj(makeFakeObject(1,1282,300,200,{hfii:101}));
 const rootP=makeFakeObject(10,781,300,200,{hfii:500,creationId:7,hp:68});
 const rootRec=h.putObj(rootP);
 rootRec.id='m:single';h.ctx.enemies.set(10,rootRec);
 const rootFixed=((7<<16)|10)>>>0;
 const graphicP=makeFakeObject(11,782,300,200,{creationId:8,av4:rootFixed});
 h.putObj(graphicP);
 // Missing for 4 packets -> still alive (hysteresis protects against transient drops)
 for(let i=0;i<4;i++)h.ctx.syncRegularEnemies([]);
 assert.equal(h.destroyed.length,0);
 // 5th missing packet -> retires root AND linked 782 graphic cleanly
 h.ctx.syncRegularEnemies([]);
 assert.deepEqual(h.destroyed.map(d=>d.oi).sort((a,b)=>a-b),[781,782]);
 assert.equal(h.ctx.recordFor('m:single'),undefined);

 // Now test stale dead corpse replaced when Host respawns a fresh enemy at the same marker:
 const corpseP=makeFakeObject(12,781,300,200,{hfii:500,creationId:9,hp:0});
 const corpseRec=h.putObj(corpseP);
 corpseRec.id='m:single';h.ctx.enemies.set(12,corpseRec);
 h.ctx.syncRegularEnemies([{id:'m:single',oi:781,x:320,y:200,hp:68,root_sync:{x:320,y:200,dir:0,group:14886}}]);
 assert.ok(h.destroyed.some(d=>d.slot===12),'stale corpse must be retired');
 assert.equal(h.spawnReplays.length,1,'fresh enemy must be spawned');
 const fresh=h.ctx.recordFor('m:single');
 assert.ok(fresh&&fresh.num!==12&&fresh.p._values.get(7)===68);
});

test('syncLinkedSourceRoot uses true root_sync coords and direction without clobbering offset hp_carrier positions',()=>{
 const h=makeHarness('client');
 const rootP=makeFakeObject(15,1429,800,150,{creationId:3,av4:0x0003000f,dir:0});
 const rootRec=h.putObj(rootP);
 const hpP=makeFakeObject(16,1616,845,210,{creationId:4,av4:0x0003000f});
 const hpRec=h.putObj(hpP);
 hpRec.id='m:multi/hp:1616';h.ctx.enemies.set(16,hpRec);
 // Move hp_carrier to offset (845, 210), while true root_sync is at (800, 150) facing dir 16
 h.ctx.syncLinkedSourceRoot('m:multi/hp:1616',hpRec,{x:845,y:210,root_sync:{x:800,y:150,dir:16,group:16217}});
 assert.equal(rootP._x,800);assert.equal(rootP._y,150);assert.equal(rootP._dir,16);
 assert.equal(hpP._x,845);assert.equal(hpP._y,210);
});

test('Host stepHostRegularEnemies preserves Client room on Host jump, keeps unvisited rooms ARMED (Flag 0 ON), re-arms abandoned rooms, and re-arms on rest',()=>{
 const h=makeHarness('host',{camX:0,camY:0});
 // In Blood root.dat (R9..R14), 0x802e marker Flag 0 ON (1) = armed/ready to spawn,
 // and Flag 0 OFF (0) = already spawned/disarmed.
 // Room 1 (x=300, y=200): enemy ALREADY spawned -> marker Flag 0 is OFF (0):
 const m1=makeFakeObject(1,1282,300,200,{hfii:101,flags:0});h.putObj(m1);
 const e1P=makeFakeObject(10,781,300,200,{hfii:500,creationId:1,hp:68});
 const e1=h.putObj(e1P);e1.id='m:single';h.ctx.enemies.set(10,e1);
 // Unvisited Room 3 (x=2700, y=200): NEVER spawned yet -> marker Flag 0 is ON (1):
 const mUnvisited=makeFakeObject(2,1430,2700,200,{hfii:202,flags:1});h.putObj(mUnvisited);

 // Tick 1: both Host and Client in Room 1 (cam 0,0)
 h.ctx.peer={resource:13,target_pose:{cam_x:0,cam_y:0},pose:{x:200,y:200}};
 h.ctx.stepHostRegularEnemies();
 assert.equal(h.sealedOps.length,2,'Host seals only wipe groups, never spawn groups');
 assert.equal(h.destroyed.length,0);
 assert.equal(m1._flags&1,0,'already-spawned Room 1 marker stays OFF while players are inside');
 assert.equal(mUnvisited._flags&1,1,'unvisited Room 3 marker stays ARMED (ON)');

 // Tick 2: Host jumps to Room 2 (cam 1000,0), Client STILL in Room 1 (cam 0,0) -> Room 1 stays alive AND unvisited Room 3 MUST remain ARMED!
 h.setCam(1000,0);
 h.ctx.stepHostRegularEnemies();
 assert.equal(h.destroyed.length,0,'Client still in Room 1 -> enemy must not be wiped');
 assert.equal(m1._flags&1,0,'Client still in Room 1 -> marker Flag 0 stays OFF (no duplicate spawn)');
 assert.equal(mUnvisited._flags&1,1,'unvisited Room 3 marker MUST stay ARMED (ON) so solo Client entering it spawns monsters');

 // Tick 3: Client ALSO jumps to Room 2 (cam 1000,0) -> Room 1 is now abandoned -> enemy retired & marker RE-ARMED to ON!
 h.ctx.peer={resource:13,target_pose:{cam_x:1000,cam_y:0},pose:{x:1200,y:200}};
 h.ctx.stepHostRegularEnemies();
 assert.ok(h.destroyed.some(d=>d.slot===10),'abandoned enemy retired when both leave Room 1');
 assert.equal(h.ctx.retiredNativeKeys.has('10:1'),true,'destroyed actor recorded to prevent same-tick rebind');
 assert.equal(m1._flags&1,1,'abandoned marker Flag 0 RE-ARMED to ON for clean respawn on next visit');
 assert.equal(mUnvisited._flags&1,1,'unvisited Room 3 marker STILL ARMED (ON)');

 // Tick 4: Statue rest retires living regular enemies & RE-ARMS all markers to ON immediately:
 const e2P=makeFakeObject(12,781,1200,200,{hfii:500,creationId:2,hp:68});
 const e2=h.putObj(e2P);e2.id='m:single';h.ctx.enemies.set(12,e2);
 m1._flags=0;mUnvisited._flags=0;
 h.ctx.regularRestResetPending=true;
 h.ctx.stepHostRegularEnemies();
 assert.ok(h.destroyed.some(d=>d.slot===12),'rest retires living regular enemy');
 assert.equal(m1._flags&1,1,'rest re-arms Room 1 marker Flag 0 to ON');
 assert.equal(mUnvisited._flags&1,1,'rest re-arms Room 3 marker Flag 0 to ON');
});

test('Client stepClientRegularPoses mirrors visual animation/direction/frame at 60fps without freezing playback and releases on death',()=>{
 const cannonMarker={id:'m:cannon/hp:1477',oi:1480,enemy_oi:1477,source_root_oi:1479,source_placement_id:'m:cannon',hfii:303,x:12720,y:736,layer:6,coop_enabled:true,lethal_enabled:true,capabilities:{phases:true},requires_source_parent:true};
 const h=makeHarness('client',{markers:[cannonMarker]});
 const rootP=makeFakeObject(20,1479,12700,736,{creationId:5,av4:0x00050014,dir:16});
 h.putObj(rootP);
 const visP=makeFakeObject(21,1474,12700,736,{creationId:6,av4:0x00050014,anim:1,animDir:16,frame:4});
 h.putObj(visP);
 const atkP=makeFakeObject(22,1476,12700,736,{creationId:7,av4:0x00050014,dir:16});
 h.putObj(atkP);
 const hpP=makeFakeObject(23,1477,12700,736,{creationId:8,av4:0x00050014,hp:200,dir:16});
 const hpRec=h.putObj(hpP);hpRec.id='m:cannon/hp:1477';h.ctx.enemies.set(23,hpRec);

 // Host packet: Cannon aiming right (anim=14, dir=0, frame=2) at x=12740, y=736
 h.ctx.peer={resource:13,enemies:[{
  id:'m:cannon/hp:1477',oi:1477,x:12740,y:736,hp:200,
  root_sync:{x:12740,y:736,dir:0,group:26930},
  visual_pose:{x:12740,y:736,animation:14,direction:0,frame:2,scale_x:1,scale_y:1,angle:0},
 }]};
 h.ctx.stepClientRegularPoses(true);
 assert.equal(visP._anim,14);assert.equal(visP._animDir,0);assert.equal(visP._frame,2);
 assert.equal(visP._animForced,15,'anim stays forced to Host anim');
 assert.equal(visP._dirForced,1,'dir stays forced to Host dir');
 assert.equal(visP._frameForced,0,'frame force released immediately so native playback & attack frames run');
 assert.equal(visP._animStopped,0,'animation never paused');
 assert.equal(rootP._x,12740);assert.equal(rootP._dir,0);assert.equal(atkP._dir,0);assert.equal(hpP._dir,0);

 // In-between tick (60fps): native animation advances to frame 3; stepClientRegularPoses(false) must NOT rewind frame!
 visP._frame=3;
 h.ctx.stepClientRegularPoses(false);
 assert.equal(visP._frame,3,'smooth native frame progression preserved between Host packets');

 // If local RNG flips Client visP to Walk (anim=1) mid-frame, next 60fps tick snaps it right back to Host anim=14:
 visP._anim=1;
 h.ctx.stepClientRegularPoses(false);
 assert.equal(visP._anim,14,'rogue local animation flip snapped back immediately');

 // When Host enemy dies (hp=0), visual pose lock is released so native death/corpse animation plays cleanly:
 h.ctx.peer.enemies[0].hp=0;
 h.ctx.stepClientRegularPoses(true);
 assert.equal(visP._animForced,0);assert.equal(visP._dirForced,0);assert.equal(h.ctx.regularVisualMirrored.size,0);
});

test('RoleTrialCore allows host-only visual_pose on regular marker rows and rejects it from client',()=>{
 const cfg={role:'client',trial:'t',dat_sha256:'d',frame_resource:13,epoch:1,width:20000,height:4000,body:{layer:6},
  markers:[{id:'m1',enemy_oi:1477,coop_enabled:true,lethal_enabled:true,capabilities:{phases:true}}],
  effect_templates:[],weapon_images:[],bar_templates:[],enemy_lifecycle:true,allow_death:true};
 const pkt={schema:ROLE_TRIAL_CORE.SCHEMA,trial:'t',role:'host',epoch:1,combat_generation:1,sequence:1,ack:0,
  resource:13,dat:'d',pose:{x:100,y:100,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0},
  target_pose:{body_x:100,body_y:100,proxy_x:100,proxy_y:100,cam_x:0,cam_y:0},
  character:{weapon:1,category:0,hp:100,max_hp:100,mp:50,max_mp:50,level:1,currency:0,
   attributes:[1,1,1,1,1,1],equipment:Array(14).fill(0),skill_rewards:Array(14).fill(0),inventory:Array(150).fill(0),item_state:Array(50).fill(0)},
  enemies:[{id:'m1',oi:1477,x:12740,y:736,layer:6,hp:200,phase:1,flags:0,absorbed:0,state:'alive',
   root_sync:{x:12740,y:736,dir:0,group:26930},
   visual_pose:{x:12740,y:736,animation:14,direction:0,frame:2,scale_x:1,scale_y:1,angle:0}}],
  effects:[],weapons:[],hits:[],active_keys:['m1'],attacks:[],receipts:[],facts:null,bars:null,casts:[],absorption:null};
 assert.equal(ROLE_TRIAL_CORE.validate(pkt,cfg,'host'),pkt);
 const bad=JSON.parse(JSON.stringify(pkt));bad.role='client';delete bad.enemies[0].root_sync;
 assert.throws(()=>ROLE_TRIAL_CORE.validate(bad,{...cfg,role:'host'},'client'),/client cannot export enemy visual pose/);
});
