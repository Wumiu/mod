/* Original-role proof: never drive the local player or suppress its event tree.
 * Optional shared phase intercepts just audited NPC HP decrements and six NPC
 * shooting groups. No native save, load, menu or keyboard action is invoked. */
const game=Process.getModuleByName('Blood root.exe'),rh=ptr(CONFIG.runheader),frame=ptr(CONFIG.frame),program=ptr(CONFIG.program);
function current(){
 try{
  const curRh=game.base.add(0x9e5dc).readPointer();
  return Boolean(curRh&&curRh.equals(rh)&&rh.add(0x1c).readPointer().equals(frame));
 }catch(error){return false;}
}
function rhRegistered(){
 try{
  const curRh=game.base.add(0x9e5dc).readPointer();
  if(curRh&&curRh.equals(rh))return true;
  // Between sub-application ticks, 0x9e5dc points to the outer container
  // CRunApp rather than the gameplay sub-app. Walk the engine's CRunApp
  // registry (0x9e5f0..0x9e5f8 -> m_Frame +0x1d8 -> m_rhPtr +0x7c) just like
  // bind_current_runheader so a live sub-app is never misclassified as stale.
  const count=game.base.add(0x9e5f0).readS32();
  const cap=game.base.add(0x9e5f4).readS32();
  const arr=game.base.add(0x9e5f8).readPointer();
  if(count>=1&&count<=cap&&cap<=64&&arr&&!arr.isNull()){
   for(let i=0;i<count;i++){
    const app=arr.add(i*4).readPointer();
    if(!app||app.isNull())continue;
    const appFrame=app.add(0x1d8).readPointer();
    if(!appFrame||appFrame.isNull())continue;
    const appRh=appFrame.add(0x7c).readPointer();
    if(appRh&&appRh.equals(rh)&&appFrame.equals(frame))return true;
   }
  }
  return false;
 }catch(error){return false;}
}
function ownsEventProgram(){
 try{
  if(!rhRegistered())return false;
  if(!rh.add(0x1c).readPointer().equals(frame))return false;
  const liveProg=rh.add(0x88).readPointer();
  return Boolean(liveProg&&!liveProg.isNull()&&liveProg.equals(program));
 }catch(error){return false;}
}
function frameActive(){
 try{return ownsEventProgram()&&rh.add(0x30).readS16()===0;}
 catch(error){return false;}
}
const initialFrameActive=frameActive();
let staleAtLoad=!initialFrameActive,loadError=null;
function initSafe(fn){
 if(staleAtLoad||loadError)return null;
 if(!frameActive()){staleAtLoad=true;return null;}
 try{return fn();}
 catch(error){
  if(!frameActive()){staleAtLoad=true;return null;}
  loadError=String(error);return null;
 }
}
const native={abi:'fastcall',traps:'none'};
const create=new NativeFunction(game.base.add(0x26390),'int',['uint','uint','int','int','int','uint','int','int'],native);
const position=new NativeFunction(game.base.add(0x1adb0),'void',['pointer','int','int'],native);
const animate=new NativeFunction(game.base.add(0x4b4b0),'void',['pointer','int'],native);
const show=new NativeFunction(game.base.add(0xe730),'void',['pointer'],native);
const hide=new NativeFunction(game.base.add(0xe6e0),'void',['pointer'],native);
const resizeValues=new NativeFunction(game.base.add(0xe9a0),'uint8',['pointer','int'],native);
const destroy=new NativeFunction(game.base.add(0x279b0),'int',['pointer','uint','int'],{abi:'stdcall',traps:'none'});
const updateActiveSprite=new NativeFunction(game.base.add(0xe560),'void',['pointer'],{abi:'stdcall',traps:'none'});
const modifSpriteEffect=new NativeFunction(game.base.add(0x5fe85),'pointer',['pointer','pointer','uint','uint'],{abi:'stdcall',traps:'none'});
const gotoFrame=CONFIG.encounter_rendezvous?new NativeFunction(game.base.add(0x3c560),'void',['pointer'],{abi:'mscdecl',traps:'none'}):null;
const rendezvousAction=CONFIG.encounter_rendezvous?Memory.alloc(34):null;
const objects=NativeDetachedObjects.create({rh,create}),{owned,valid,inTable,spawn,spawnTemplate,reinsert,prune}=objects;
const enemies=new Map(),effectIds=new Map(),localLightOrbs=new Map(),remoteEffects=new Map(),consumedRemoteOrbs=new Set(),lightOrbSync=new RoleTrialCore.LightOrbSync(),remoteWeapons=new Map(),pendingHits=[],masked=[],healthBackups=new Map(),phaseBackups=new Map();
const conditionBackups=[],dynamicOrdinals=new Map(),encounterActors=new Map(),companionPoseMirrored=new Map();
const waveSpawners=Array.isArray(CONFIG.wave_spawners)?CONFIG.wave_spawners:[];
const waveSpawnerById=new Map(waveSpawners.map(w=>[w.spawner_id,w]));
const waveEnemies=new Map(),waveRetiredIds=new Set(),waveRetiring=[],wavePeerState=new Map();
let npcMasked=false,spawningHostPeerWave=false;
const effectTypes=new Set(CONFIG.effect_templates.map(t=>t.oi));
const effectTemplateKeys=new Set(CONFIG.effect_templates.map(t=>t.oi+':'+t.hfii));
const nativeMetrics={snapshot_table_scans:0,snapshot_slots_scanned:0,effect_template_lookups:0,effect_skill_drop_observe:0,effect_skill_drop_layer:0,effect_skill_drop_template:0,effect_skill_drop_pose:0,effect_skill_exported:0};
// Spawn-loop families and the Boss bodies the map places directly. Both are
// ordinary bindable enemies here; only the Boss additionally owns an entry
// event that the host must replay for the replica.
const enemyMarkerOis=new Set([...CONFIG.markers,...(CONFIG.boss_markers||[])].map(m=>m.enemy_oi===undefined?781:m.enemy_oi));
const markerById=new Map(CONFIG.markers.map(m=>[m.id,m]));
const encounterById=new Map((CONFIG.encounters||[]).map(p=>[p.encounter_id,p]));
const encounterSourceGroups=new Map((CONFIG.group_table||[]).map(([offset],index)=>[offset,index]));
const encounterAttackGroups=CONFIG.encounter_events?(CONFIG.encounter_attack_groups||[...encounterById.values()].flatMap(p=>p.native_plan.attack_groups)):[];
const encounterBossSync=CONFIG.encounter_events?(CONFIG.encounter_boss_sync||[]):[];
const encounterBossSyncById=new Map(encounterBossSync.map(b=>[b.encounter_id,b]));
const encounterCompanionGroups=CONFIG.encounter_events?(CONFIG.encounter_companion_groups||[]):[];
const encounterRematchApplications=CONFIG.encounter_events?(CONFIG.encounter_rematch_applications||[]):[];
const normalBosses=CONFIG.normal_boss_events===false?[]:(CONFIG.normal_bosses||[]);
const normalBossById=new Map(normalBosses.map(b=>[b.boss_id,b]));
const normalBossAttackGroups=CONFIG.normal_boss_events===false?[]:(CONFIG.normal_boss_attack_groups||normalBosses.flatMap(b=>b.attack_groups||[]));
const normalBossRecords=new Map(),normalBossRetiredIds=new Set(),normalBossRetiring=[],normalBossVisualMirrored=new Map(),normalBossHitboxMirrored=new Map(),encounterVisualMirrored=new Map(),normalBossDefeated=new Map(),hostDefeatedBossBroadcast=new Map();
let lastBossHitboxSig='';
const bossDownPolicy=CONFIG.boss_down_policy||null;
const staticClientMaskOffsets=new Set();
const bossDownStopSeals=new Map(),leaveRoomJumpSeals=new Map();
let returnStatueSeal=null,charStatsFlag4Backup=null,normalBossScanTicks=0;
const regularSpawnGroups=Array.isArray(CONFIG.regular_spawn_groups)?CONFIG.regular_spawn_groups:[];
const regularSpawnResetGroups=Array.isArray(CONFIG.regular_spawn_reset_groups)?CONFIG.regular_spawn_reset_groups:[];
const regularRoomWipeGroups=Array.isArray(CONFIG.regular_room_wipe_groups)?CONFIG.regular_room_wipe_groups:[];
const regularFamilyCompanions=CONFIG.regular_family_companions&&typeof CONFIG.regular_family_companions==='object'?CONFIG.regular_family_companions:{};
const regularVisualByRoot=CONFIG.regular_visual_by_root&&typeof CONFIG.regular_visual_by_root==='object'?CONFIG.regular_visual_by_root:{};
const regularHitboxesByRoot=CONFIG.regular_hitboxes_by_root&&typeof CONFIG.regular_hitboxes_by_root==='object'?CONFIG.regular_hitboxes_by_root:{};
const regularAvPosByRoot=CONFIG.regular_av_pos_by_root&&typeof CONFIG.regular_av_pos_by_root==='object'?CONFIG.regular_av_pos_by_root:{};
const regularSpawnGroupById=new Map(regularSpawnGroups.map(g=>[g.source_group,g]));
const regularSpawnGroupsByPair=new Map();
for(const g of regularSpawnGroups){
 const k=g.parent_oi+':'+g.created_oi;
 if(!regularSpawnGroupsByPair.has(k))regularSpawnGroupsByPair.set(k,g);
}
const activeRegularMarkerOis=[...new Set(regularSpawnGroups.map(g=>g.parent_oi))];
const regularSeals=[],clientRegularPending=new Map(),clientRegularMissing=new Map(),clientRegularOrphanTicks=new Map();
const regularVisualMirrored=new Map(),retiredNativeKeys=new Set();
let regularSpawnDomainCache=null,lastHostCam=null,lastPeerCam=null,regularRestResetPending=false;
const allAttackGroups=[...CONFIG.npc_attack_groups,...encounterAttackGroups,...normalBossAttackGroups];
const dynamicActorOis=new Set([...encounterById.values()].flatMap(p=>[...p.owned_ois,...p.gate_ois]).concat([...encounterAttackGroups,...encounterCompanionGroups].flatMap(g=>g.created.map(c=>c.oi))));
function dynamicProfile(r){return r&&r.spawn?encounterById.get(r.spawn.parent_id)||null:null;}
function dynamicProfileForId(id){for(const p of encounterById.values())if(id.startsWith('dynamic:dynamic:'+p.encounter_id+':native:'))return p;return null;}
function lethalFor(r){
 if(r&&(r.wave_enemy||r.normal_boss))return true;
 const dynamic=dynamicProfile(r);if(dynamic)return dynamic.native_plan.lethal_ois.includes(r.oi);
 const marker=markerById.get(r&&r.id);return allowDeath&&marker&&marker.lethal_enabled===true;
}
function lethalForId(id){if(typeof id==='string'&&(id.startsWith('dynamic:wave:')||id.startsWith('dynamic:boss:')))return true;const r=recordFor(id);if(r)return lethalFor(r);const marker=markerById.get(id);if(marker)return allowDeath&&marker.lethal_enabled===true;const p=dynamicProfileForId(id);return !!p&&p.native_plan.lethal_ois.length>0;}
function coopFor(r){
 if(r&&(r.wave_enemy||r.normal_boss))return true;
 const dynamic=dynamicProfile(r);if(dynamic)return dynamic.native_plan.combat_ois.includes(r.oi);
 const marker=markerById.get(r&&r.id);return marker&&marker.coop_enabled===true&&(!enemyLifecycle||marker.capabilities.phases===true);
}
const attackOis=new Set(CONFIG.attack_ois||[]),attackOutbox=[],reconciledHits=[],reconciledAttacks=[],hitReceipts=[],attackReceipts=[];
const operationJournal=new RoleTrialCore.OperationJournal(CONFIG.trial);
const allowedActions=new Set(CONFIG.damage_actions.map(n=>program.add(n).toString()));
let peer=null,peerAuthorized=false,peerKnown=false,peerVisible=false,combatOpen=false,combatGeneration=0,peerSequence=-1,peerEpoch=0,lastPeerEpochApplied=0,localSequence=0,effectSequence=0,hitSequence=0,received=0,applied=0,localHits=0,hostCommits=0,attackSequence=0,lastAttackApplied=0,attacksReplayed=0,attackReplayGaveUp=false,attackSnapshotRequired=false;
let ghost=null,lastLoop=-1,lastPeerApplied=-1,busy=false,started=false,closing=false,complete=false,cancelled=false,presencePending=null;
let snapshotApplied=null,pendingSnapshot=null,snapshotGeneration=0,populationEpoch=0;
const snapshotBatches=new Map(),SNAPSHOT_CHUNK_SIZE=32,MAX_SNAPSHOT_ENTITIES=4096;
const deferredSnapshotEntities=new Map(),lockedNormalBossGates=new Set();
let targets=null,targetsPending=null,authority=null,cleanReason=null,lastSnapshot=null,worldFactsMasked=false;
const pendingEncounterCommands=[],pendingLiveOutcomes=[];let pendingRendezvous=null,lastRendezvous=null,pendingRescuePrelude=null;
let pendingCoopRest=false,pendingBossWarp=null,lastBossWarpId=null;
let pinnedLives=null,rescuePreludeCommand=null,rescuePreludeLive=false;
const rescueSeals=[];
function originalLivesPointer(){
 // Player zero lives live at app+0x258. The dual-target gate keeps a separate
 // 8-byte stand-in and must never become this pointer. A changed pointer is
 // refused instead of being sampled as a knockout.
 const live=rh.add(0x18).readPointer().add(0x258).readPointer();
 if(live.isNull())throw new Error('player lives pointer is null');
 if(!pinnedLives)pinnedLives=live;
 else if(!live.equals(pinnedLives))throw new Error('player lives pointer left the original object');
 return pinnedLives;
}
function originalPlayerHp(){
 const hp=~originalLivesPointer().readS32();
 if(!Number.isInteger(hp))throw new Error('player lives sample is not an integer');
 return hp;
}
const allowDeath=CONFIG.allow_death===true,enemyLifecycle=CONFIG.enemy_lifecycle===true,enemyHpScale=CONFIG.enemy_hp_scale===1?1:2,deathObserved=new Set(),corpseObserved=new Set();
const lifecycleBackups=new Map(),restObserver=CONFIG.rest_config?initSafe(()=>NativeRestObserver.create({game,rh,frame,program:CONFIG.rest_config.program,actions:CONFIG.rest_config.rest_actions,record:CONFIG.rest_config.flags,inTable})):null;
let rewardBaseline=null,deathMasked=false;
const began=Date.now();
const guide=(CONFIG.guide_template&&CONFIG.guide_counter)?initSafe(()=>NativeReplicaGuide.create({game,rh,spawn,spawnTemplate,position,apply:applyPose,
 template:CONFIG.guide_template,numberTemplate:CONFIG.guide_counter,numberLayer:CONFIG.guide_counter.layer,
 arrowLayer:CONFIG.guide_counter.layer,target:'peer',focus:'local',inTable})):null;
let guideStarted=false,guideWarned=false;
const createListeners=[];
function registerCreateHook(spec){
 const entry={ois:spec.ois||null,onEnter:spec.onEnter||null,onLeave:spec.onLeave||null,active:true};
 createListeners.push(entry);
 return {detach(){entry.active=false;const idx=createListeners.indexOf(entry);if(idx>=0)createListeners.splice(idx,1);}};
}
const skillEffects=initSafe(()=>NativeRoleEffects.create({game,rh,program,inTable,record,current,localVisual:()=>ptr(CONFIG.visual.addr),localBody:()=>ptr(CONFIG.body.addr),allowBirth:()=>!busy&&!closing,onCreate:registerCreateHook,oilEntryByOi,
 onError(error){send({kind:'probe_error',role:CONFIG.role,error:'skill ownership: '+String(error)});cancelled=true;}}));
const roleRestoration=CONFIG.role_restore?initSafe(()=>NativeRoleRestoration.create({rh,frame,current,valid,valueCell,numericCell,position})):null;
const enemyProvenance=CONFIG.enemy_provenance?initSafe(()=>NativeEnemyProvenance.create({game,rh,program,profile:CONFIG.enemy_provenance,current,
 record,inTable,selected:selectedNative,allowBirth:()=>!busy&&!closing,onCreate:registerCreateHook,emit:event=>send({role:CONFIG.role,resource:CONFIG.frame_resource,epoch:CONFIG.epoch,...event})})):null;
const hostAttack=CONFIG.attack_replay?initSafe(()=>NativeHostAttackTrial.create({game,rh,frame,program,owned,inTable,spawn,position,show,number,valueCell,numericCell,valid})):null;
const dualTarget=CONFIG.dual_target?initSafe(()=>NativeDualTarget.create({game,rh,frame,program,config:CONFIG.target_config,inTable,spawnTemplate,position,hide,owned,originalLives:originalLivesPointer})):null;
const bossAggro=(CONFIG.role==='host'&&typeof BossAggroCore!=='undefined')?BossAggroCore.create():null;
let interestBody=null;
const worldInterest=CONFIG.enemy_attack_replay?initSafe(()=>NativeWorldInterest.create({game,rh,frame,
 config:{...CONFIG.world_interest,program:CONFIG.program},inTable,onCreate:registerCreateHook,oilEntryByOi,
 getState:()=>peer?{x:peer.pose.x,y:peer.pose.y,
  ...(peer.target_pose&&Number.isInteger(peer.target_pose.cam_x)&&Number.isInteger(peer.target_pose.cam_y)?{cam_x:peer.target_pose.cam_x,cam_y:peer.target_pose.cam_y}:{})}:null})):null;
const syncMode=CONFIG.sync_mode==='coop'?'coop':CONFIG.sync_mode==='shared'?'shared':'guest';
const switchFacts=CONFIG.world_facts?initSafe(()=>NativeSwitchFacts.create({rh,inTable,config:{record:CONFIG.switch_bank,max_index:CONFIG.fact_max_index,chest_switches:CONFIG.chest_switches||[],role:CONFIG.role,resource:CONFIG.frame_resource,persist:syncMode==='shared',emit:send,discovery:(CONFIG.chest_dynamic_groups&&CONFIG.chest_dynamic_groups.length)?{role:CONFIG.role,game,program,sysflag:CONFIG.sysflag_chest,groups:CONFIG.chest_dynamic_groups,resource:CONFIG.frame_resource,epoch:()=>CONFIG.epoch,emit:send,onCreate:registerCreateHook}:null}})):null;
const saveGuard=(typeof NativeSaveGuard!=='undefined'&&CONFIG.save_guard)?initSafe(()=>NativeSaveGuard.create({game,program,current,profile:CONFIG.save_guard,role:CONFIG.role,syncMode,globalOwner:ptr(CONFIG.global_owner),switchFacts,resource:CONFIG.frame_resource,epoch:()=>CONFIG.epoch,emit:send,abilityBank:CONFIG.ability_bank||null,valid})):null;
const counterPresentation=CONFIG.boss_bars?initSafe(()=>NativeCounterPresentation.create({game,position,inTable})):null;
const encounterObserver=CONFIG.encounter_events&&CONFIG.role==='host'?initSafe(()=>NativeEncounterObserver.create({game,rh,frame,program,
 profiles:CONFIG.encounters,readGlobal:index=>globals()(index),current:()=>current()&&!busy,emit:event=>send(event),role:CONFIG.role,epoch:CONFIG.epoch})):null;
const encounterAdapter=CONFIG.encounter_events?initSafe(()=>NativeEncounterAdapter.create({profiles:CONFIG.encounters,rematchApplications:encounterRematchApplications,role:CONFIG.role,
 sessionId:CONFIG.trial,resource:CONFIG.frame_resource,hostEpoch:()=>CONFIG.role==='host'?CONFIG.epoch:peerEpoch,
 clientEpoch:()=>CONFIG.role==='client'?CONFIG.epoch:peerEpoch,current,emit:event=>send(event),
 bodyPosition:()=>{const p=ptr(CONFIG.body.addr);if(!valid(p,CONFIG.body))throw new Error('encounter entry body expired');return {x:p.add(0x4c).readS32(),y:p.add(0x54).readS32()};},
 entryAllowed:(plan,id)=>{const guard=(CONFIG.encounter_entry_guards||[]).find(g=>g.encounter_id===id);if(!guard)return true;
  const row=(CONFIG.encounter_entry_cameras||[]).find(r=>r.oi===guard.oi);
  if(!row||!valid(ptr(row.addr),row))throw new Error('encounter entry camera expired');return ptr(row.addr).add(0x54).readS32()<guard.max_y_exclusive;},
 readGlobal:index=>globals()(index),writeGlobal:(index,value)=>{const owner=ptr(CONFIG.global_owner),cell=owner.add(0x268).readPointer().add(index*16);numericCell(cell);cell.writeU32(0);cell.add(8).writeS32(value);},
 applyNative:applyEncounterNative,retireCreated:retireEncounterCreated,onCreated:registerEncounterCreated})):null;
const introHolds=[];
function playerX(){const body=ptr(CONFIG.body.addr);if(!valid(body,CONFIG.body))return null;return body.add(0x4c).readS32();}
function holdIntroIfAlreadyInside(){
 const x=playerX();if(x===null)return;
 for(const profile of CONFIG.encounters||[]){
  const entry=profile.native_plan&&profile.native_plan.entry,start=(profile.transitions||[]).find(t=>t.kind==='start');
  if(!entry||!start||!(x>entry.min_x_exclusive&&x<entry.max_x_exclusive))continue;
  const application=(profile.native_plan.applications||[]).find(a=>a.source_group===start.source_group);
  const specs=[application&&application.groups[0],...(profile.native_plan.resume_groups||[])].filter(Boolean);
  for(const spec of specs){
   const p=program.add(spec.offset+4);
   if(introHolds.some(h=>h.p.equals(p)))continue;
   const value=p.readU16(),row={p,value,entry};
   masked.push(row);p.writeU16(value|0x4000);introHolds.push(row);
  }
 }
}
function releaseIntroHold(){
 if(!introHolds.length)return;
 const x=playerX();if(x===null)return;
 for(let i=introHolds.length-1;i>=0;i--){
  const row=introHolds[i];
  if(x>row.entry.min_x_exclusive&&x<row.entry.max_x_exclusive)continue;
  row.p.writeU16((row.p.readU16()&~0x4000)|(row.value&0x4000));
  introHolds.splice(i,1);
 }
}
function maskLiveGroup(spec,source){
 if(!spec||!Number.isInteger(spec.offset))return null;
 if(typeof frameActive==='function'&&!frameActive())return null;
 if(typeof CONFIG!=='undefined'&&CONFIG&&Number.isInteger(CONFIG.program_length)&&(spec.offset<0||spec.offset+6>CONFIG.program_length))return null;
 const p=program.add(spec.offset+4);
 if(masked.some(row=>row.p.equals(p)))return null;
 const value=p.readU16(),row={p,value,source};
 masked.push(row);p.writeU16(value|0x4000);return row;
}
function sealStaticClientGroup(spec,source){
 const row=maskLiveGroup(spec,source);
 if(!spec||!Number.isInteger(CONFIG.attack_never_condition))return row;
 if(typeof frameActive==='function'&&!frameActive())return row;
 const targetsList=neverConditionTargets(spec);
 if(!targetsList.length)return row;
 const never=program.add(CONFIG.attack_never_condition);
 if(never.readU16()!==16||never.add(2).readS16()!==-1||never.add(4).readS16()!==-42)return row;
 const neverBytes=never.readByteArray(16);
 for(const c of targetsList){
  if(!c||!Number.isInteger(c.offset)||!Number.isInteger(c.size)||c.size<16)continue;
  if(Number.isInteger(CONFIG.program_length)&&(c.offset<0||c.offset+c.size>CONFIG.program_length))continue;
  const at=program.add(c.offset);
  if(conditionBackups.some(b=>b.p.equals(at)))continue;
  conditionBackups.push({p:at,raw:at.readByteArray(16)});
  at.writeByteArray(neverBytes);at.writeU16(c.size);
 }
 return row;
}
function sealRescueGroup(spec,source,encounterId){
 // 0x4000 stops the normal event loop. 13605 is a child of the approach
 // parent, so its first condition is also replaced with the original Never
 // condition. Release restores both. Nothing rewrites the conditions to Always.
 if(!spec||!Number.isInteger(spec.offset))throw new Error('rescue group boundary differs');
 let row=maskLiveGroup(spec,source);
 if(!row){const p=program.add(spec.offset+4);row=masked.find(item=>item.p.equals(p))||null;}
 if(!spec.conditions||!spec.conditions.length)throw new Error('rescue group has no condition');
 if(!Number.isInteger(CONFIG.attack_never_condition))throw new Error('rescue hold needs the original Never condition');
 const never=program.add(CONFIG.attack_never_condition);
 if(never.readU16()!==16||never.add(2).readS16()!==-1||never.add(4).readS16()!==-42)throw new Error('original Never condition differs');
 const c=spec.conditions[0];
 if(!Number.isInteger(c.offset)||!Number.isInteger(c.size)||c.size<16)throw new Error('rescue condition boundary differs');
 const at=program.add(c.offset);
 let backup=conditionBackups.find(b=>b.p.equals(at));
 if(!backup){
  backup={p:at,raw:at.readByteArray(16)};
  conditionBackups.push(backup);
  at.writeByteArray(never.readByteArray(16));at.writeU16(c.size);
 }
 if(!rescueSeals.some(seal=>seal.encounter_id===encounterId&&seal.group===spec.source_group))
  rescueSeals.push({encounter_id:encounterId,group:spec.source_group,mask:row,condition:backup});
}
function applyRescuePrelude(command){
 const fields='client_epoch,command_id,encounter_id,generation,host_epoch,resource,session_id';
 if(!command||Object.keys(command).sort().join(',')!==fields||command.session_id!==CONFIG.trial||command.resource!==CONFIG.frame_resource)throw new Error('invalid rescue prelude command');
 if(typeof command.command_id!=='string'||!command.command_id.startsWith('rescue-prelude:')||command.command_id.length>512)throw new Error('invalid rescue prelude command');
 if(typeof command.encounter_id!=='string'||!command.encounter_id||!Number.isSafeInteger(command.generation)||command.generation<1)throw new Error('invalid rescue prelude command');
 if('transition' in command)throw new Error('rescue prelude cannot carry a settlement transition');
 const hostEpoch=CONFIG.role==='host'?CONFIG.epoch:peerEpoch,clientEpoch=CONFIG.role==='client'?CONFIG.epoch:peerEpoch;
 if(command.host_epoch!==hostEpoch||command.client_epoch!==clientEpoch)throw new Error('stale rescue prelude command');
 if(rescuePreludeCommand&&rescuePreludeCommand.command_id===command.command_id){
  send({kind:'rescue_prelude_released',role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource,
   encounter_id:command.encounter_id,command_id:command.command_id,generation:command.generation,duplicate:true,
   groups:rescueSeals.filter(seal=>seal.encounter_id===command.encounter_id).map(seal=>seal.group)});
  return;
 }
 if(rescuePreludeCommand)throw new Error('rescue prelude command was reused');
 if(!encounterById.has(command.encounter_id))throw new Error('unknown rescue prelude');
 const mine=rescueSeals.filter(seal=>seal.encounter_id===command.encounter_id);
 if(!mine.length)throw new Error('rescue prelude has no held groups');
 for(const seal of mine){
  if(seal.mask)seal.mask.p.writeU16((seal.mask.p.readU16()&~0x4000)|(seal.mask.value&0x4000));
  seal.condition.p.writeByteArray(seal.condition.raw);
  seal.released=true;
 }
 rescuePreludeCommand=command;rescuePreludeLive=true;
 if(typeof releaseEncounterBossPoses==='function')releaseEncounterBossPoses();
 if(dualTarget)dualTarget.pause();
 send({kind:'rescue_prelude_released',role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource,
  encounter_id:command.encounter_id,command_id:command.command_id,generation:command.generation,
  groups:mine.map(seal=>seal.group)});
}
// The original R10 event 13605 heals the local player and advances
// G499 to 2. Keep the command id for deduplication even after combat
// resumes. A peer's earlier settlement cannot stand in for this one.
function finishRescuePrelude(){
 if(!rescuePreludeLive||!rescuePreludeCommand||rescuePreludeCommand.encounter_id!=='blood-knight'||CONFIG.frame_resource!==10)return;
 if(originalPlayerHp()<=0||globals()(499)<2)return;
 rescuePreludeLive=false;
 send({kind:'rescue_prelude_finished',role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource,
  encounter_id:rescuePreludeCommand.encounter_id,command_id:rescuePreludeCommand.command_id});
}
if(!staleAtLoad&&!loadError){
 try{
  if(!frameActive()){staleAtLoad=true;}
  else{
   if(encounterAdapter){
    // The host plays the original intro. The client must not: those same groups
    // birth the boss, the bar and the gates, and the birth hook then drops the
    // session. The private replay still runs them from the unmasked shadow.
    // One local knockout keeps the approach and the heal settlement sealed.
    // Both original lives at 0 release them. The boss then runs the original
    // approach, and 13605 settles only when its own conditions are true.
    for(const profile of CONFIG.encounters||[]){
     if(!frameActive()){staleAtLoad=true;break;}
     for(const transition of profile.transitions||[]){
      if(transition.kind!=='players_defeated')continue;
      const application=(profile.native_plan.applications||[]).find(a=>a.source_group===transition.source_group);
      if(application)for(const spec of application.groups)sealRescueGroup(spec,'encounter-rescue:'+spec.source_group,profile.encounter_id);
     }
     for(const spec of (profile.native_plan&&profile.native_plan.rescue_hold_groups)||[])sealRescueGroup(spec,'encounter-rescue-hold:'+spec.source_group,profile.encounter_id);
    }
    if(!staleAtLoad){
     if(CONFIG.role==='client'){
      for(const spec of encounterAttackGroups)sealStaticClientGroup(spec,'encounter_attack:'+spec.source_group);
      for(const profile of CONFIG.encounters||[]){
       for(const spec of NativeEncounterAdapter.suppressedLiveGroups(profile,encounterRematchApplications))maskLiveGroup(spec,'encounter-client:'+spec.source_group);
       for(const transition of profile.transitions||[]){
        if(transition.kind!=='boss_defeated')continue;
        const application=(profile.native_plan.applications||[]).find(a=>a.source_group===transition.source_group);
        if(application)for(const spec of application.groups)maskLiveGroup(spec,'encounter-client-outcome:'+spec.source_group);
       }
      }
     }else holdIntroIfAlreadyInside();
    }
   }
   if(!staleAtLoad&&CONFIG.role==='client'){
    for(const spawner of waveSpawners){
     if(!frameActive()){staleAtLoad=true;break;}
     for(const spec of spawner.client_mask_groups||[]){staticClientMaskOffsets.add(spec.offset);sealStaticClientGroup(spec,'wave-spawner-client:'+spawner.spawner_id+':'+spec.source_group);}
    }
    if(!staleAtLoad)for(const boss of normalBosses){
     if(!frameActive()){staleAtLoad=true;break;}
     for(const spec of boss.client_mask_groups||[]){staticClientMaskOffsets.add(spec.offset);sealStaticClientGroup(spec,'normal-boss-client:'+boss.boss_id+':'+spec.source_group);}
    }
   }
   if(!staleAtLoad&&CONFIG.player_effects&&Array.isArray(CONFIG.player_effects.light_orb_magic_gates)&&CONFIG.player_effects.light_orb_magic_gates.length&&Number.isInteger(CONFIG.attack_always_condition)){
    const always=program.add(CONFIG.attack_always_condition);
    if(always.readU16()===16&&always.add(2).readS16()===-1&&always.add(4).readS16()===-1&&always.add(12).readU8()===0){
     const alwaysBytes=always.readByteArray(16);
     for(const c of CONFIG.player_effects.light_orb_magic_gates){
      if(!frameActive()){staleAtLoad=true;break;}
      if(!c||!Number.isInteger(c.offset)||!Number.isInteger(c.size)||c.size<16)continue;
      if(Number.isInteger(CONFIG.program_length)&&(c.offset<0||c.offset+c.size>CONFIG.program_length))continue;
      const at=program.add(c.offset);
      if(conditionBackups.some(b=>b.p.equals(at)))continue;
      conditionBackups.push({p:at,raw:at.readByteArray(16)});
      at.writeByteArray(alwaysBytes);at.writeU16(c.size);
     }
    }
   }
  }
 }catch(error){
  if(!frameActive())staleAtLoad=true;
  else loadError=String(error);
 }
}
const barTemplateById=new Map((CONFIG.bar_templates||[]).map(t=>[t.oi,t]));
const remoteBars=new Map(),barOriginals=new Map();
let barsHidden=false,barUpdates=0;
const absorption=CONFIG.absorption_proof?initSafe(()=>NativeAbsorptionTrial.create({game,rh,program,current,armedRecords,number,valueCell,ensureValueCell,numericCell,valid,registry:enemyProvenance?enemyProvenance.registry:null,record,inTable})):null;
const sharedGrants=CONFIG.shared_grants?initSafe(()=>NativeSharedGrant.create({game,program,current,profile:CONFIG.shared_grants,role:CONFIG.role,trial:CONFIG.trial,resource:CONFIG.frame_resource,epoch:()=>CONFIG.epoch,onGrantApplied(index){if(typeof saveGuard!=='undefined'&&saveGuard&&typeof saveGuard.markMovementGlobalEarned==='function')saveGuard.markMovementGlobalEarned(index);}})):null;
function rollbackLoadPatches(){
 if(!ownsEventProgram()){
  masked.length=0;conditionBackups.length=0;return;
 }
 for(const m of masked){try{m.p.writeU16((m.p.readU16()&~0x4000)|(m.value&0x4000));}catch(error){}}
 for(const b of conditionBackups){try{b.p.writeByteArray(b.raw);}catch(error){}}
}
if(staleAtLoad||loadError)rollbackLoadPatches();
function record(p){return {p,num:p.readS16(),oi:p.add(0x12).readU16(),creation_id:p.add(0x1a).readU16(),queued:false};}
function numericCell(cell){const tag=cell.readU32();if(tag===0)return cell.add(8).readS32();if(tag===2)return cell.add(8).readDouble();throw new Error('trial refuses owned/string numeric data');}
function valueCell(p,index,allowUnallocated=false){
 if(!Number.isInteger(index)||index<0||index>=4096)throw new Error('trial numeric index outside live storage');
 const offset=p.add(0x80).readU32(),size=p.add(4).readU32();
 if(offset<0x88||offset+0x6c>size)throw new Error('trial numeric structure differs');
 const v=p.add(offset),n=v.add(4).readU32();
 if(n>4096)throw new Error('trial numeric allocation count bound');
 if(index>=n){
  if(allowUnallocated)return null;
  throw new Error('trial numeric index outside live storage');
 }
 return v.readPointer().add(index*16);
}
function number(p,index){return numericCell(valueCell(p,index));}
function ensureValueCell(p,index){
 if(!Number.isInteger(index)||index<0||index>=4096)throw new Error('trial numeric allocation index bound');
 const offset=p.add(0x80).readU32(),size=p.add(4).readU32();
 if(offset<0x88||offset+0x6c>size)throw new Error('trial numeric allocation structure differs');
 const values=p.add(offset),count=values.add(4).readU32();if(count>4096)throw new Error('trial numeric allocation count bound');
 if(index>=count&&!resizeValues(values,index+1))throw new Error('original native value allocation failed');
 return valueCell(p,index);
}
function safeNumber(p,index){
 try{
  const offset=p.add(0x80).readU32(),size=p.add(4).readU32();
  if(offset<0x88||offset+0x6c>size)return 0;
  const v=p.add(offset),n=v.add(4).readU32();
  if(n>4096||index<0||index>=n)return 0;
  return numericCell(v.readPointer().add(index*16));
 }catch(error){return 0;}
}
function setWaveAV(p,index,value){
 if(!Number.isInteger(value)||value<-0x80000000||value>0x7fffffff)throw new Error('wave AV integer out of bounds');
 const c=ensureValueCell(p,index);numericCell(c);c.writeU32(0);c.add(8).writeS32(value);
}
function setOrbUseAV(p,value){
 if(typeof value!=='number'||!Number.isFinite(value)||value<0||value>1000)throw new Error('light orb AV out of bounds');
 const c=ensureValueCell(p,1);numericCell(c);
 if(Number.isInteger(value)){c.writeU32(0);c.add(8).writeS32(value);}
 else{c.writeU32(2);c.add(8).writeDouble(value);}
}
function sampleRemoteLightOrbs(){
 for(const [id,r]of [...remoteEffects]){
  if(!r||!r.interactive_orb)continue;
  const alive=inTable(r)&&!r.queued&&!(r.p.add(0x7c).readU16()&1);
  if(!alive){
   const av1=inTable(r)?safeNumber(r.p,1):0,f30=inTable(r)?getFlagBit(r.p,30):true;
   const res=lightOrbSync.observeRemote(id,av1,f30,true);
   if(res.shatterNow)consumedRemoteOrbs.add(id);
   continue;
  }
  const liveAv1=safeNumber(r.p,1),liveF30=getFlagBit(r.p,30);
  const res=lightOrbSync.observeRemote(id,liveAv1,liveF30,false);
  if(res.shatterNow){
   if(!liveF30)setFlagBit(r.p,30,true);
   consumedRemoteOrbs.add(id);
  }
 }
}
function findWaveLinked(r,targetOis){
 const wanted=Array.isArray(targetOis)?new Set(targetOis):new Set([targetOis]);
 if(!wanted.size)return [];
 const ownerFixed=fixed(r),table=rh.add(0x1278).readPointer(),cap=rh.add(0x40).readU32(),matches=[];
 if(cap>32768)throw new Error('trial object table exceeds bound');
 if(typeof oilEntryByOi==='function'){
  let usedOil=false;
  for(const oi of wanted){
   const oil=oilEntryByOi(oi);
   if(oil===undefined||!oilEntryByOi._cache){usedOil=false;matches.length=0;break;}
   usedOil=true;
   if(!oil||oil.add(0x10).readS32()<=0)continue;
   let slot=oil.add(6).readS16(),hops=0;
   while(slot>=0&&slot<cap&&++hops<=32768){
    const p=table.add(slot*8).readPointer();
    if(p.isNull()||p.add(0x12).readU16()!==oi)break;
    const nextSlot=p.add(0x16).readS16();
    if(!(p.add(0x7c).readU16()&1)&&(safeNumber(p,4)>>>0)===ownerFixed){
     const rec=record(p);if(inTable(rec)&&!rec.queued)matches.push(rec);
    }
    slot=nextSlot;
   }
  }
  if(usedOil)return matches;
 }
 const view=cap>0?new DataView(table.readByteArray(cap*8)):null;
 for(let slot=0;slot<cap;slot++){
  const address=view.getUint32(slot*8,true);if(!address)continue;
  const p=ptr(address),oi=p.add(0x12).readU16();
  if(!wanted.has(oi)||(p.add(0x7c).readU16()&1))continue;
  if((safeNumber(p,4)>>>0)!==ownerFixed)continue;
  const rec=record(p);if(inTable(rec)&&!rec.queued)matches.push(rec);
 }
 return matches;
}
function ownedSlots(){return owned.length?new Set(owned.filter(inTable).map(r=>r.num)):new Set();}
function setNumber(p,index,value){
 if(!Number.isInteger(value)||value<0||value>0x7fffffff)throw new Error('trial integer write out of bounds');
 const c=valueCell(p,index);numericCell(c);c.writeU32(0);c.add(8).writeS32(value);
}
function setHP(r,hp){
 if(!inTable(r)||r.queued||!Number.isFinite(hp)||hp<(lethalFor(r)?0:1)||hp>10000000)throw new Error('trial HP target/bound changed');
 if(r.wave_enemy&&Number.isInteger(r.hp_carrier_oi)){
  const h=healthRecord(r);if(!h||h.queued||!inTable(h))return;
  const c=valueCell(h.p,7);numericCell(c);
  if(Number.isInteger(hp)){c.writeU32(0);c.add(8).writeS32(hp);}else{c.writeU32(2);c.add(8).writeDouble(hp);}
  return;
 }
 for(const target of new Set([r,healthRecord(r)])){
  const c=valueCell(target.p,7);numericCell(c);
  if(Number.isInteger(hp)){c.writeU32(0);c.add(8).writeS32(hp);}else{c.writeU32(2);c.add(8).writeDouble(hp);}
 }
}
function healthRecord(r){
 if(!Number.isInteger(r.hp_carrier_oi))return r;
 if(r.wave_enemy){
  if(r.wave_hp_record&&inTable(r.wave_hp_record)&&!r.wave_hp_record.queued)return r.wave_hp_record;
  const matches=findWaveLinked(r,r.hp_carrier_oi);
  if(matches.length>1)throw new Error('wave HP carrier is ambiguous');
  r.wave_hp_record=matches[0]||null;
  return r.wave_hp_record;
 }
 if(r.normal_boss){
  if(r.wave_hp_record&&inTable(r.wave_hp_record)&&!r.wave_hp_record.queued)return r.wave_hp_record;
  const matches=findWaveLinked(r,r.hp_carrier_oi);
  if(matches.length>1)throw new Error('normal boss HP carrier is ambiguous');
  r.wave_hp_record=matches[0]||null;
  return r.wave_hp_record||r;
 }
 const matches=[...encounterActors.values()].filter(h=>h.encounter_companion&&h.oi===r.hp_carrier_oi&&
  h.companion_parent===r.id&&!h.queued&&inTable(h));
 if(matches.length>1)throw new Error('encounter HP carrier is ambiguous');
 return matches[0]||r;
}
function combatHP(r){
 if(r&&r.wave_enemy&&Number.isInteger(r.hp_carrier_oi)){const h=healthRecord(r);return h?number(h.p,7):0;}
 return number(healthRecord(r).p,7);
}
function readBars(){
 if(!counterPresentation||!barTemplateById.size)return counterPresentation?[]:null;
 const table=rh.add(0x1278).readPointer(),cap=rh.add(0x40).readU32();
 if(cap>32768)throw new Error('Boss bar table exceeds bound');
 const privateSlots=ownedSlots(),found=new Map(),rows=[];
 let usedOil=false;
 if(typeof oilEntryByOi==='function'){
  for(const oi of barTemplateById.keys()){
   const oil=oilEntryByOi(oi);
   if(oil===undefined){usedOil=false;found.clear();break;}
   usedOil=true;
   if(!oil||oil.add(0x10).readS32()<=0)continue;
   let slot=oil.add(6).readS16(),hops=0;
   while(slot>=0&&slot<cap&&++hops<=32768){
    const p=table.add(slot*8).readPointer();
    if(p.isNull()||p.add(0x12).readU16()!==oi)break;
    const nextSlot=p.add(0x16).readS16();
    if(!privateSlots.has(slot)&&p.add(0x18).readS16()===7&&!(p.add(0x7c).readU16()&1)){found.set(oi,p);break;}
    slot=nextSlot;
   }
  }
 }
 if(!usedOil){
  const view=new DataView(table.readByteArray(cap*8));
  for(let slot=0;slot<cap;slot++){
   const address=view.getUint32(slot*8,true);if(!address||privateSlots.has(slot))continue;
   const p=ptr(address),oi=p.add(0x12).readU16();
   if(!barTemplateById.has(oi)||found.has(oi)||p.add(0x18).readS16()!==7||(p.add(0x7c).readU16()&1))continue;
   found.set(oi,p);
  }
 }
 for(const [oi,p] of found){
  try{const model=counterPresentation.read(p);if(model.maximum>0)rows.push({...model,id:oi,layer:p.add(0x84).readU32()});}catch(error){}
 }
 return rows;
}
function hideBossOriginals(){
 if(barsHidden||CONFIG.role!=='client')return;barsHidden=true;
 const table=rh.add(0x1278).readPointer(),cap=rh.add(0x40).readU32(),privateSlots=ownedSlots();
 if(cap>32768)throw new Error('Boss bar originals exceed bound');
 for(let slot=0;slot<cap;slot++){
  const p=table.add(slot*8).readPointer();if(p.isNull()||privateSlots.has(slot))continue;
  if(!barTemplateById.has(p.add(0x12).readU16()))continue;
  const offset=p.add(0xbc).readU32(),size=p.add(4).readU32();
  if(offset<0x130||offset+0x24>size)continue;
  const visible=(p.add(offset+0x20).readU16()&0x21)===0x20;
  const key=slot+':'+p.add(0x1a).readU16();barOriginals.set(key,{p,visible});if(visible)hide(p);
 }
}
function localBossBar(model,hostCamera){
 const local={cam_x:rh.add(0xb0).readS32(),cam_y:rh.add(0xb4).readS32()};
 return CounterVisualCore.atCamera(model,hostCamera,local,CONFIG.width,CONFIG.height);
}
function applyBars(bars,hostCamera){
 if(!counterPresentation||!Array.isArray(bars)||bars.length>13)throw new Error('invalid Boss bar list');
 if(bars.length)hideBossOriginals();
 const present=new Set(bars.map(b=>b.id));
 for(const [id,r] of remoteBars)if(!present.has(id)){retire(r);remoteBars.delete(id);}
 for(const remote of bars){
  const model=localBossBar(remote,hostCamera);
  const template=barTemplateById.get(model.id);if(!template)continue;
  const targetLayer=Number.isInteger(model.layer)&&model.layer>=0&&model.layer<=31?model.layer:template.layer;
  let r=remoteBars.get(model.id);
  if(r&&(!inTable(r)||r.queued||r.p.add(0x84).readU32()!==targetLayer)){retire(r);remoteBars.delete(model.id);r=null;}
  if(!r){r=spawnTemplate({...template,layer:targetLayer},model.x,model.y);r.kind='counter';show(r.p);remoteBars.set(model.id,r);}
  counterPresentation.apply(r,model);barUpdates++;
 }
}
function globals(){
 const owner=ptr(CONFIG.global_owner),n=owner.add(0x264).readU32(),array=owner.add(0x268).readPointer();
 if(n<1500||n>8192||array.isNull())throw new Error('trial global storage differs');
 const fn=index=>{
  if(!Number.isInteger(index)||index<0||index>=n)throw new Error('trial global index outside live storage');
  return numericCell(array.add(index*16));
 };
 fn.range=(start,count,padUnallocated=false)=>{
  if(!Number.isInteger(start)||!Number.isInteger(count)||start<0||count<0||start+count>8192)
   throw new Error('invalid trial global range');
  const available=Math.min(count,Math.max(0,n-start));
  if(available<count&&!padUnallocated)throw new Error('trial global range outside live storage');
  const out=new Array(count).fill(0);
  if(available===0)return out;
  if(typeof array.readByteArray==='function'){
   const raw=array.add(start*16).readByteArray(available*16);
   if(raw&&raw.byteLength===available*16){
    const view=new DataView(raw);
    for(let i=0;i<available;i++){
     const off=i*16,tag=view.getUint32(off,true);
     if(tag===0)out[i]=view.getInt32(off+8,true);
     else if(tag===2)out[i]=view.getFloat64(off+8,true);
     else throw new Error('trial refuses owned/string numeric data');
    }
    return out;
   }
  }
  for(let i=0;i<available;i++)out[i]=fn(start+i);
  return out;
 };
 return fn;
}
function pose(p){
 const offset=p.add(0xb8).readU32(),size=p.add(4).readU32();if(offset<0x130||offset+0x50>size)throw new Error('trial animation structure differs');
 const a=p.add(offset);return {x:p.add(0x4c).readS32(),y:p.add(0x54).readS32(),animation:a.add(0x10).readS32(),direction:a.add(0x18).readS32(),
  frame:a.add(0x44).readS32(),scale_x:p.add(0xe0).readFloat(),scale_y:p.add(0xe4).readFloat(),angle:p.add(0xe8).readFloat()};
}
function applyPose(r,p){
 if(!inTable(r)||!r.hidden||r.queued)throw new Error('trial remote visual lost ownership');
 const a=r.p.add(r.p.add(0xb8).readU32());a.writeS32(p.animation+1);a.add(4).writeS32(p.direction+1);a.add(0x4c).writeS32(p.frame+1);a.add(0xc).writeS32(0);
 r.p.add(0xec).writeS32(p.direction);r.p.add(0xe0).writeFloat(p.scale_x);r.p.add(0xe4).writeFloat(p.scale_y);r.p.add(0xe8).writeFloat(p.angle);
 animate(r.p,0);position(r.p,p.x,p.y);a.add(0xc).writeS32(1);
}
function applyInteractiveOrbPose(r,p){
 if(!inTable(r)||r.queued)return;
 const a=r.p.add(r.p.add(0xb8).readU32());a.writeS32(p.animation+1);a.add(4).writeS32(p.direction+1);a.add(0x4c).writeS32(p.frame+1);a.add(0xc).writeS32(0);
 r.p.add(0xec).writeS32(p.direction);r.p.add(0xe0).writeFloat(p.scale_x);r.p.add(0xe4).writeFloat(p.scale_y);r.p.add(0xe8).writeFloat(p.angle);
 animate(r.p,0);position(r.p,p.x,p.y);a.add(0xc).writeS32(1);
}
function enemyVisualCompanion(enemy){
 if(!enemy||!enemy.spawn)return null;
 if(enemy.normal_boss&&Number.isInteger(enemy.visual_oi)){
  const boss=enemy.normal_boss_profile||(typeof normalBossById!=='undefined'&&normalBossById?normalBossById.get(enemy.normal_boss_id):null);
  let targetOi=enemy.visual_oi;
  if(boss&&Number.isInteger(boss.alt_visual_oi)&&Number.isInteger(boss.form_oi)&&Number.isInteger(boss.form_flag)&&typeof findLiveObjectsByOi==='function'&&typeof getFlagBit==='function'){
   let formObj=enemy._bossFormObj;
   if(!formObj||formObj.queued||!inTable(formObj)||(formObj.p.add(0x7c).readU16()&1)){
    const forms=findLiveObjectsByOi(boss.form_oi);
    formObj=forms.length?forms[0]:null;enemy._bossFormObj=formObj;
   }
   if(formObj&&getFlagBit(formObj.p,boss.form_flag))targetOi=boss.alt_visual_oi;
  }
  if(enemy._visCompanion&&enemy._visCompanion.oi===targetOi&&!enemy._visCompanion.queued&&inTable(enemy._visCompanion)&&!(enemy._visCompanion.p.add(0x7c).readU16()&1))return enemy._visCompanion;
  let matches=findWaveLinked(enemy,targetOi);
  if(matches.length===1){enemy._visCompanion=matches[0];return enemy._visCompanion;}
  if(targetOi!==enemy.visual_oi){
   matches=findWaveLinked(enemy,enemy.visual_oi);
   if(matches.length===1)return matches[0];
  }
  enemy._visCompanion=null;
  return null;
 }
 if(enemy._visCompanion&&!enemy._visCompanion.queued&&inTable(enemy._visCompanion)&&!(enemy._visCompanion.p.add(0x7c).readU16()&1))return enemy._visCompanion;
 const spec=encounterCompanionGroups.find(g=>g.parent_oi===enemy.oi&&Number.isInteger(g.visual_oi));
 if(!spec)return null;
 const matches=[...encounterActors.values()].filter(a=>a.encounter_companion&&a.oi===spec.visual_oi&&
  a.companion_parent===enemy.id&&!a.queued&&inTable(a));
 enemy._visCompanion=matches.length===1?matches[0]:null;
 return enemy._visCompanion;
}
function applyCompanionPose(vis,p){
 if(!inTable(vis)||vis.queued)return;
 const offset=vis.p.add(0xb8).readU32(),size=vis.p.add(4).readU32();
 if(offset<0x130||offset+0x50>size)throw new Error('trial companion animation structure differs');
 const a=vis.p.add(offset);
 a.writeS32(p.animation+1);a.add(4).writeS32(p.direction+1);a.add(0x4c).writeS32(p.frame+1);a.add(0xc).writeS32(0);
 vis.p.add(0xec).writeS32(p.direction);vis.p.add(0xe0).writeFloat(p.scale_x);vis.p.add(0xe4).writeFloat(p.scale_y);vis.p.add(0xe8).writeFloat(p.angle);
 animate(vis.p,0);position(vis.p,p.x,p.y);a.add(0xc).writeS32(1);
 companionPoseMirrored.set(vis.num+':'+vis.creation_id,vis);
}
function releaseCompanionPose(vis){
 if(!vis||vis.queued||!inTable(vis))return;
 try{
  const offset=vis.p.add(0xb8).readU32(),size=vis.p.add(4).readU32();
  if(offset<0x130||offset+0x50>size)return;
  const a=vis.p.add(offset);
  a.writeS32(0);a.add(4).writeS32(0);a.add(0x4c).writeS32(0);a.add(0xc).writeS32(0);
 }catch(error){}
}
function releaseCompanionPoses(){
 for(const vis of companionPoseMirrored.values())releaseCompanionPose(vis);
 companionPoseMirrored.clear();
}
function syncDeadCompanionPoses(){
 // When the client is down while the host is still fighting, the client's
 // native player-down AI deactivates boss attack groups (e.g. G13551/G13552),
 // freezing the visual sprite OI 791 in a single sliding pose. Mirror the
 // host's visual companion pose only while down (never while alive, so melee
 // hitbox animation checks on OI 792 stay native) and release on rescue/revive.
 if(CONFIG.role!=='client'||!combatOpen||!targets||rescuePreludeLive||!peer||peer.resource!==CONFIG.frame_resource||originalPlayerHp()>0){
  releaseCompanionPoses();return;
 }
 const activeKeys=new Set();
 for(const id of targets){
  const r=recordFor(id),state=peer.enemies.find(e=>e.id===id);
  if(!r||!state||!state.visual_pose)continue;
  const vis=enemyVisualCompanion(r);
  if(!vis)continue;
  try{applyCompanionPose(vis,state.visual_pose);activeKeys.add(vis.num+':'+vis.creation_id);}catch(error){}
 }
 for(const [key,vis]of companionPoseMirrored){
  if(!activeKeys.has(key)){releaseCompanionPose(vis);companionPoseMirrored.delete(key);}
 }
}
function encounterBirthSpec(profile,oi,sourceGroup){
 if(![...profile.owned_ois,...profile.gate_ois].includes(oi))return null;
 for(const application of profile.native_plan.applications){const spec=application.groups.find(g=>g.source_group===sourceGroup);if(spec)return spec;}
 for(const application of CONFIG.encounter_rematch_applications||[]){
  if(application.encounter_id!==profile.encounter_id)continue;
  const spec=application.groups.find(g=>g.source_group===sourceGroup);if(spec)return spec;
 }
 // A rematch/resume recreates the Boss through the resume group (progress already
 // advanced), not the start application. Enroll that Boss too, otherwise its
 // companions find no source-selected parent in the shared registry.
 const resume=(profile.native_plan.resume_groups||[]).find(g=>g.source_group===sourceGroup);
 if(resume)return resume;
 return null;
}
function bindEncounterEnemy(r,profile,spec,created){
 const old=enemies.get(r.num);if(old&&old.creation_id===r.creation_id)return old;
 const point='native:'+spec.source_group+':'+spec.action_offset,key=profile.encounter_id+':'+point;
 const ordinal=created?created.spawn.ordinal:(dynamicOrdinals.get(key)||0);dynamicOrdinals.set(key,ordinal+1);
 const id='dynamic:dynamic:'+profile.encounter_id+':'+point+':'+ordinal;
 if([...enemies.values()].some(e=>e.id===id&&inTable(e)&&(e.num!==r.num||e.creation_id!==r.creation_id)))throw new Error('duplicate dynamic encounter identity');
 if([...enemies.values()].filter(e=>e.spawn&&e.spawn.parent_id===profile.encounter_id).length>=128)throw new Error('dynamic encounter entity bound exceeded');
 r.id=id;r.spawn=created?{...created.spawn}:{kind:'dynamic',parent_id:profile.encounter_id,event_point:point,ordinal,generation:1};
 const initialization=encounterCompanionGroups.find(g=>g.parent_oi===r.oi);
 if(initialization){r.initialization_av=initialization.initialization_av;r.hp_carrier_oi=initialization.hp_carrier_oi;}
 r.pending_initialization=combatHP(r)<=0||r.initialization_av!==undefined&&number(r.p,r.initialization_av)===0;
 enemies.set(r.num,r);encounterActors.set(r.num,r);
 const x=r.p.add(0x4c).readS32(),y=r.p.add(0x54).readS32();send({kind:'trial_enemy_bound',id,role:CONFIG.role,oi:r.oi,x,y,spawn:{...r.spawn}});return r;
}
function trackEncounterVisual(r,profile,spec,created){
 const point='native:'+spec.source_group+':'+spec.action_offset,key=profile.encounter_id+':'+point;
 const ordinal=created?created.spawn.ordinal:(dynamicOrdinals.get(key)||0);dynamicOrdinals.set(key,ordinal+1);
 r.id='dynamic:dynamic:'+profile.encounter_id+':'+point+':'+ordinal;
 r.spawn=created?{...created.spawn}:{kind:'dynamic',parent_id:profile.encounter_id,event_point:point,ordinal,generation:1};encounterActors.set(r.num,r);return r;
}
let encounterReplayCapture=null;
function captureEncounterCreation(p){
 const capture=encounterCapture||encounterReplayCapture;if(!capture)return false;
 const offset=rh.add(0xe0).readPointer().sub(rh.add(0x88).readPointer()).toUInt32();
 const groups=encounterCapture?capture.application.groups:[capture.spec],spec=groups.find(g=>g.offset===offset);
 // Keep the exact native identity even if provenance fails: rollback still
 // owns this creation, but no source group may be guessed from the OI.
 const r=record(p);
 if(!spec)capture.error=new Error('encounter creation escaped its authorized source group');
 capture.rows.push({r,source_group:spec?spec.source_group:null,sourceGroup:spec?spec.source_group:null});
 return true;
}
function trackEncounterAttack(r,spec,created,sequence){
 ownNativeAttack(r);r.encounter_attack=true;r.encounter_id=spec.encounter_id;r.attack_source_group=spec.source_group;r.attack_action_offset=created.action_offset;r.attack_sequence=sequence;
 encounterActors.set(r.num,r);return r;
}
function registerEncounterBirth(p){
 const r=record(p);if(!inTable(r)||(p.add(0x7c).readU16()&1))return;
 const sourceGroup=encounterSourceGroups.get(rh.add(0xe0).readPointer().sub(program).toUInt32()),hfii=p.add(0x10).readU16();
 if(sourceGroup===undefined)return;
 const companion=encounterCompanionGroups.find(g=>g.source_group===sourceGroup&&g.created.some(c=>c.oi===r.oi&&c.hfii===hfii));
 if(companion){
  const parent=selectedNative(companion.parent_oi),owner=parent&&[...enemies.values(),...encounterActors.values()].find(e=>e.num===parent.num&&e.creation_id===parent.creation_id&&inTable(e));
  if(!owner)throw new Error('encounter companion has no source-selected Boss parent');
  ownNativeAttack(r);r.encounter_companion=true;r.encounter_id=companion.encounter_id;r.companion_parent=owner.id;
  encounterActors.set(r.num,r);return;
 }
 const attack=encounterAttackGroups.find(g=>g.source_group===sourceGroup&&g.created.some(c=>c.oi===r.oi&&c.hfii===hfii));
 if(attack){
  if(CONFIG.role!=='host'){ownNativeAttack(r);throw new Error('client created an encounter attack outside host authorization');}
  const created=attack.created.find(c=>c.oi===r.oi&&c.hfii===hfii);trackEncounterAttack(r,attack,created,attackSequence);return;
 }
 for(const profile of encounterById.values()){
  const spec=encounterBirthSpec(profile,r.oi,sourceGroup);
  if(!spec){
   // Non-combat stand-in spawns (e.g. post-fight peaceful dialogue NPC G13139)
   // still create visual/hitbox companions via G13528. Track passively so those
   // companions resolve their parent without starting a fake boss fight.
   if(profile.native_plan.combat_ois.includes(r.oi)){
    r.id='npc:'+profile.encounter_id+':'+sourceGroup+':'+r.num;
    encounterActors.set(r.num,r);return;
   }
   continue;
  }
  if(CONFIG.role!=='host'){ownNativeAttack(r);throw new Error('client created an encounter actor outside host authorization');}
  if(profile.native_plan.combat_ois.includes(r.oi)){
   bindEncounterEnemy(r,profile,spec,null);
   const rematchApp=(CONFIG.encounter_rematch_applications||[]).find(a=>a.encounter_id===profile.encounter_id&&a.source_group===sourceGroup);
   if(rematchApp){
    // Audited rematch groups (e.g. 13144/13147) write no watched story global.
    // Announce start with the exact rematch source group so the client replays
    // that rematch group directly instead of the first-encounter story group.
    const start=(profile.transitions||[]).find(t=>t.kind==='start');
    if(start){
     send({kind:'native_encounter_transition',role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource,
      transition:'start',map_incarnation:CONFIG.epoch,encounter_id:profile.encounter_id,
      source_group:start.source_group,rematch_source_group:rematchApp.source_group,
      event_id:CONFIG.role+':'+CONFIG.epoch+':rematch:'+rematchApp.source_group+':'+r.id,writes:{}});
    }
   }
  }else trackEncounterVisual(r,profile,spec,null);
  return;
 }
}
function registerEncounterCreated(rows){
 for(const created of rows){
  const profile=encounterById.get(created.spawn.parent_id),r=owned.find(r=>r.num===created.num&&r.creation_id===created.creation_id&&r.oi===created.oi);
  if(!profile||!r||!inTable(r))throw new Error('authorized encounter creation lost native ownership');
  const spec=encounterBirthSpec(profile,created.oi,created.source_group);if(!spec)continue;
  if(profile.native_plan.combat_ois.includes(r.oi))bindEncounterEnemy(r,profile,spec,created);else trackEncounterVisual(r,profile,spec,created);
 }
}
function encounterActorRecords(oi){
 return [...encounterActors.values()].filter(r=>r.oi===oi&&inTable(r)&&!r.queued).sort((a,b)=>(b.attack_sequence||0)-(a.attack_sequence||0));
}
function registerEnemy(p){
 const r=record(p);if(!enemyMarkerOis.has(r.oi)||!inTable(r)||(p.add(0x7c).readU16()&1))return;
 if(typeof retiredNativeKeys!=='undefined'&&retiredNativeKeys.has(r.num+':'+r.creation_id))return;
 const old=enemies.get(r.num);if(old&&old.creation_id===r.creation_id)return;
 if(!old&&[...enemies.values()].filter(e=>!e.spawn&&inTable(e)).length>=CONFIG.markers.length)throw new Error('live enemies exceed compiled placement identities');
 const x=p.add(0x4c).readS32(),y=p.add(0x54).readS32(),layer=p.add(0x84).readU32();
 const origin=enemyProvenance&&enemyProvenance.registry.get(r);
 const marker=(origin&&CONFIG.markers.find(m=>(m.source_placement_id||m.id)===origin.placement_id&&m.enemy_oi===r.oi))||
  EnemyBindingCore.match({oi:r.oi,x,y,layer},CONFIG.markers.filter(m=>!m.requires_source_parent));
 if(!marker)return;
 const holders=[];
 for(const [slot,e] of enemies){
  if(e.id!==marker.id||e.num===r.num)continue;
  let living=false,inactive=true,listed=false;
  try{listed=inTable(e);}catch(error){listed=false;}
  if(listed){
   try{inactive=!!(e.p.add(0x7c).readU16()&1);}catch(error){inactive=true;}
   try{living=combatHP(e)>0;}catch(error){living=false;}
  }
  holders.push({slot, state:{inTable:listed, queued:!!e.queued, inactive, living}});
 }
 const decision=EnemyBindingCore.keepStationary(holders.map(holder=>holder.state));
 for(const holder of holders){
  if(decision==='bind'||!holder.state.living||holder.state.queued||holder.state.inactive||!holder.state.inTable)enemies.delete(holder.slot);
 }
 if(decision==='keep')return;
 r.id=marker.id;enemies.set(r.num,r);
 try{if(combatHP(r)>0){deathObserved.delete(r.id);corpseObserved.delete(r.id);}}catch(error){}
 send({kind:'trial_enemy_bound',id:r.id,role:CONFIG.role,oi:r.oi,x,y});
}
function recordFor(id){return [...enemies.values()].find(r=>r.id===id&&inTable(r)&&!(r.p.add(0x7c).readU16()&1)&&
 (!r.pending_initialization||combatHP(r)>0&&(r.initialization_av===undefined||(typeof safeNumber==='function'?safeNumber(r.p,r.initialization_av):number(r.p,r.initialization_av))>0)));}
function selectedNative(oi){
 if(typeof oilEntryByOi==='function'){
  const o=oilEntryByOi(oi);
  if(o!==undefined){
   if(!o||o.add(0x28).readS32()!==rh.add(0x11c).readS32()||o.add(0x2c).readS32()!==1)return null;
   const slot=o.add(2).readS16();if(slot<0||slot>=rh.add(0x40).readU32())return null;
   const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();if(p.isNull())return null;
   const r=record(p);return r.oi===oi&&inTable(r)?r:null;
  }
 }
 const bank=rh.add(0x58).readPointer(),count=rh.add(0x54).readU32();if(count>32767)return null;
 for(let i=0;i<count;i++){
  const o=bank.add(i*0x92);if(o.readU16()!==oi)continue;
  if(o.add(0x28).readS32()!==rh.add(0x11c).readS32()||o.add(0x2c).readS32()!==1)return null;
  const slot=o.add(2).readS16();if(slot<0||slot>=rh.add(0x40).readU32())return null;
  const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();if(p.isNull())return null;
  const r=record(p);return r.oi===oi&&inTable(r)?r:null;
 }return null;
}
/* Armed = the host selected this enemy for the shared encounter and it is still
 * the same live instance. HP filtering is left to the caller: the damage path
 * wants living enemies, the death/absorption path wants the defeated ones. */
function armedRecords(){return targets?[...targets].map(recordFor).filter(Boolean):[];}
function ensureWaveCombatTargets(){
 const dynamicLethal=[...encounterById.values()].some(p=>p.native_plan.lethal_ois.length>0)||(typeof waveSpawners!=='undefined'&&waveSpawners.length>0)||(typeof normalBosses!=='undefined'&&normalBosses.length>0);
 if(!targets){
  targets=new Set();
  authority=CONFIG.role==='host'?new RoleTrialCore.EncounterAuthority(allowDeath||dynamicLethal,typeof enemyHpScale!=='undefined'?enemyHpScale:2):null;
  if(authority)authority.ack=CONFIG.initial_hit_ack||0;
  if(typeof maskNPC==='function')maskNPC();
  if(typeof maskWorldFacts==='function')maskWorldFacts();
  if(typeof maskDeathSideEffects==='function')maskDeathSideEffects();
 }
}
function armWaveTarget(r){
 if(!r||!(r.wave_enemy||r.normal_boss)||!combatOpen||hostAttack)return;
 ensureWaveCombatTargets();
 if(!targets.has(r.id)){
  targets.add(r.id);
  if(authority)authority.arm(r.id);
  if(typeof rememberHealth==='function')rememberHealth(r);
 }
}
function bindHostWaveRecord(r,spawner,spawnAction){
 const existing=enemies.get(r.num);
 if(existing&&existing.creation_id===r.creation_id)return existing;
 const point='native:'+spawnAction.source_group+':'+spawnAction.action_offset;
 const key='wave:'+spawner.spawner_id+':'+point;
 const ordinal=dynamicOrdinals.get(key)||0;dynamicOrdinals.set(key,ordinal+1);
 r.id='dynamic:wave:'+spawner.spawner_id+':'+point+':'+ordinal;
 r.spawn={kind:'wave',parent_id:spawner.spawner_id,event_point:point,ordinal,generation:1};
 r.wave_enemy=true;r.wave_spawner=spawner;
 r.initialization_av=spawner.initialization_av;
 if(Number.isInteger(spawner.hp_carrier_oi))r.hp_carrier_oi=spawner.hp_carrier_oi;
 r.pending_initialization=true;
 enemies.set(r.num,r);waveEnemies.set(r.id,r);
 const x=r.p.add(0x4c).readS32(),y=r.p.add(0x54).readS32();
 send({kind:'trial_enemy_bound',id:r.id,role:CONFIG.role,oi:r.oi,x,y,spawn:{...r.spawn}});
 return r;
}
function registerWaveBirth(p){
 if(CONFIG.role!=='host'||!waveSpawners.length||spawningHostPeerWave)return false;
 const r=record(p);if(!inTable(r)||(p.add(0x7c).readU16()&1))return false;
 const groupOffset=rh.add(0xe0).readPointer().sub(program).toUInt32();
 let spawner=null,spawnAction=null;
 for(const candidate of waveSpawners){
  if(candidate.enemy_oi!==r.oi)continue;
  const sa=(candidate.spawn_actions||[]).find(a=>a.offset===groupOffset);
  if(sa){spawner=candidate;spawnAction=sa;break;}
 }
 if(!spawner)return false;
 const bound=bindHostWaveRecord(r,spawner,spawnAction);
 if(bound&&spawner.peer_trigger&&spawner.peer_trigger.kind==='proximity'){
  bound.wave_zone=findProximityZone(proximityZones(spawner.peer_trigger),bound.p.add(0x4c).readS32(),bound.p.add(0x54).readS32(),160);
 }
 return true;
}
function oilEntryByOi(oi){
 try{
  const bank=rh.add(0x58).readPointer(),count=rh.add(0x54).readU32();
  if(!bank||count===0||count>32767)return undefined;
  if(typeof bank.isNull==='function'&&typeof bank.equals==='function'){
   if(bank.isNull())return undefined;
   let cache=oilEntryByOi._cache;
   if(!cache||!cache.bank.equals(bank)||cache.count!==count){
    const map=new Map();
    for(let i=0;i<count;i++){
     const oil=bank.add(i*0x92),key=oil.readU16();
     if(!map.has(key))map.set(key,oil);
    }
    cache={bank,count,map};oilEntryByOi._cache=cache;
   }
   return cache.map.get(oi)||null;
  }
  for(let i=0;i<count;i++){
   const oil=bank.add(i*0x92);
   if(oil.readU16()===oi)return oil;
  }
  return null;
 }catch(error){return undefined;}
}
function countLiveByOi(oi){
 const oil=oilEntryByOi(oi);
 if(!oil)return 0;
 const n=oil.add(0x10).readS32();
 return n>0?n:0;
}
function findFirstByOi(oi){
 const oil=oilEntryByOi(oi);
 if(!oil)return null;
 const cap=rh.add(0x40).readU32(),table=rh.add(0x1278).readPointer();
 let slot=oil.add(6).readS16(),hops=0;
 while(slot>=0&&slot<cap&&++hops<=32768){
  const p=table.add(slot*8).readPointer();
  if(p.isNull()||p.add(0x12).readU16()!==oi)break;
  if(!(p.add(0x7c).readU16()&1))return p;
  slot=p.add(0x16).readS16();
 }
 return null;
}
function hostPlayerPos(){
 try{
  if(CONFIG.target_proxy){
   const proxy=ptr(CONFIG.target_proxy.addr);
   if(valid(proxy,CONFIG.target_proxy))return {x:proxy.add(0x4c).readS32(),y:proxy.add(0x54).readS32()};
  }
  const body=ptr(CONFIG.body.addr);
  if(valid(body,CONFIG.body))return {x:body.add(0x4c).readS32(),y:body.add(0x54).readS32()};
 }catch(error){}
 return null;
}
function peerPlayerPos(){
 if(!peer)return null;
 if(peer.target_pose&&Number.isInteger(peer.target_pose.proxy_x)&&Number.isInteger(peer.target_pose.proxy_y)){
  return {x:peer.target_pose.proxy_x,y:peer.target_pose.proxy_y};
 }
 if(peer.pose&&Number.isFinite(peer.pose.x)&&Number.isFinite(peer.pose.y)){
  return {x:Math.round(peer.pose.x),y:Math.round(peer.pose.y)};
 }
 return null;
}
function proximityZones(pt){
 const byY=new Map();
 for(const t of pt.triggers||[]){
  let list=byY.get(t.y);
  if(!list){list=[];byY.set(t.y,list);}
  list.push(t);
 }
 const zones=[];
 for(const list of byY.values()){
  list.sort((a,b)=>a.x-b.x);
  const clusters=[];
  for(const t of list){
   if(clusters.length&&t.x-clusters[clusters.length-1][clusters[clusters.length-1].length-1].x<=pt.range_x*2){
    clusters[clusters.length-1].push(t);
   }else clusters.push([t]);
  }
  for(const cl of clusters){
   zones.push({y:cl[0].y,cam_min_x:cl[0].x,cam_max_x:cl[cl.length-1].x,min_x:cl[0].x-pt.range_x,max_x:cl[cl.length-1].x+pt.range_x,range_y:pt.range_y,triggers:cl});
  }
 }
 return zones;
}
function findProximityZone(zones,x,y,padX=64){
 let best=null,bestScore=Infinity;
 for(const z of zones){
  if(Math.abs(y-z.y)>z.range_y||x<z.min_x-padX||x>z.max_x+padX)continue;
  const cxDist=x<z.cam_min_x?z.cam_min_x-x:x>z.cam_max_x?x-z.cam_max_x:0;
  const score=Math.abs(y-z.y)+cxDist;
  if(score<bestScore){best=z;bestScore=score;}
 }
 return best;
}
function inProximityZone(pos,z,padX=32){
 return Boolean(pos&&z&&pos.x>=z.min_x-padX&&pos.x<=z.max_x+padX&&Math.abs(pos.y-z.y)<=z.range_y);
}
function drainWaveRetiring(){
 for(let i=waveRetiring.length-1;i>=0;i--){
  const entry=waveRetiring[i];
  if(!entry.r||!inTable(entry.r)||entry.r.queued){waveRetiring.splice(i,1);continue;}
  if(++entry.ticks>=entry.limit){retireWaveCompanionAndRoot(entry.r);waveRetiring.splice(i,1);}
 }
}
function spawnHostPeerWaveEnemy(spawner,spawnAction,spawnX,spawnY,layer,copyY,zone=null){
 const clampedX=Math.max(0,Math.min(Number.isInteger(CONFIG.width)?CONFIG.width:spawnX,Math.round(spawnX)));
 let slot=-1;
 spawningHostPeerWave=true;
 try{slot=create(spawner.hfii,spawner.enemy_oi,clampedX,spawnY,-1,0,layer,-1);}
 finally{spawningHostPeerWave=false;}
 if(slot<0)return null;
 const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();
 if(p.isNull())return null;
 const r=record(p);ownNativeAttack(r);r.wave_owned=true;r.wave_peer_triggered=true;
 if(zone)r.wave_zone=zone;
 if(Number.isInteger(spawner.copy_y_to_av))setWaveAV(r.p,spawner.copy_y_to_av,copyY);
 for(const [avIndex,avValue]of Object.entries(spawner.spawn_av_init||{}))setWaveAV(r.p,Number(avIndex),avValue);
 if(spawner.show_on_spawn&&typeof show==='function')show(r.p);
 return bindHostWaveRecord(r,spawner,spawnAction);
}
function stepHostWaveSpawners(){
 if(CONFIG.role!=='host'||!combatOpen||hostAttack||!waveSpawners.length)return;
 drainWaveRetiring();
 const hostAlive=typeof originalPlayerHp==='function'?originalPlayerHp()>0:true;
 const hostPos=hostPlayerPos(),aliveHostPos=hostAlive?hostPos:null;
 const peerSameResource=Boolean(peer&&peer.resource===CONFIG.frame_resource);
 const peerAlive=Boolean(peerSameResource&&(!peer.character||peer.character.hp>0));
 const alivePeerPos=peerAlive?peerPlayerPos():null;
 for(const spawner of waveSpawners){
  const pt=spawner.peer_trigger;
  if(!pt)continue;
  if(pt.kind==='proximity'){
   let st=wavePeerState.get(spawner.spawner_id);
   if(!st){st={timers:new Map(),cooldown:0,zones:proximityZones(pt),lastPeerPos:null};wavePeerState.set(spawner.spawner_id,st);}
   else if(!st.zones)st.zones=proximityZones(pt);
   if(!alivePeerPos){
    st.timers.clear();
    st.lastPeerPos=null;
   }else{
    if(st.lastPeerPos&&(Math.abs(alivePeerPos.x-st.lastPeerPos.x)>=351||Math.abs(alivePeerPos.y-st.lastPeerPos.y)>=351)){
     st.timers.clear();
    }
    st.lastPeerPos={x:alivePeerPos.x,y:alivePeerPos.y};
   }
   for(const r of [...waveEnemies.values()]){
    if(!r.wave_spawner||r.wave_spawner.spawner_id!==spawner.spawner_id)continue;
    if(!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1))continue;
    const mx=r.p.add(0x4c).readS32(),my=r.p.add(0x54).readS32();
    const zone=r.wave_zone||(r.wave_zone=findProximityZone(st.zones,mx,my,160));
    const minDx=Math.min(aliveHostPos?Math.abs(mx-aliveHostPos.x):Infinity,alivePeerPos?Math.abs(mx-alivePeerPos.x):Infinity);
    const minDy=Math.min(aliveHostPos?Math.abs(my-aliveHostPos.y):Infinity,alivePeerPos?Math.abs(my-alivePeerPos.y):Infinity);
    const noLivingPlayer=!aliveHostPos&&!alivePeerPos;
    const leftZone=Boolean(zone&&(mx<zone.min_x-32||mx>zone.max_x+32||Math.abs(my-zone.y)>zone.range_y));
    const zoneEmpty=Boolean(zone&&!inProximityZone(aliveHostPos,zone,32)&&!inProximityZone(alivePeerPos,zone,32));
    const tooFar=minDx>640||minDy>352;
    if(noLivingPlayer||leftZone||zoneEmpty||tooFar){
     retireWaveRecord(r.id,r,Boolean(r.pending_initialization));
    }
   }
   if(!alivePeerPos)continue;
   const cdObj=Number.isInteger(pt.cooldown_oi)?findFirstByOi(pt.cooldown_oi):null;
   const liveCd=cdObj?safeNumber(cdObj,0):st.cooldown;
   if(!cdObj&&st.cooldown>0)st.cooldown--;
   const liveCount=countLiveByOi(spawner.enemy_oi);
   if(liveCount>=pt.max_live||liveCd>0){st.timers.clear();continue;}
   let didSpawn=false;
   for(const zone of st.zones){
    for(const trigger of zone.triggers){
     if(aliveHostPos&&Math.abs(aliveHostPos.x-trigger.x)<=pt.range_x&&Math.abs(aliveHostPos.y-trigger.y)<=pt.range_y){
      st.timers.delete(trigger.handle);
      continue;
     }
     if(Math.abs(alivePeerPos.y-trigger.y)<=pt.range_y){
      let t=(st.timers.get(trigger.handle)||0)+1;
      if(Math.abs(alivePeerPos.x-trigger.x)>pt.range_x&&t>pt.precharge_cap)t=pt.precharge_cap;
      st.timers.set(trigger.handle,t);
      if(t>=pt.charge_ticks&&Math.abs(alivePeerPos.x-trigger.x)<=pt.range_x){
       st.timers.set(trigger.handle,0);
       const jitter=Math.floor(Math.random()*(pt.x_jitter*2+1))-pt.x_jitter;
       const virtualCamX=Math.max(zone.cam_min_x,Math.min(zone.cam_max_x,alivePeerPos.x));
       const layer=CONFIG.body&&Number.isInteger(CONFIG.body.layer)?CONFIG.body.layer:trigger.layer;
       const spawned=spawnHostPeerWaveEnemy(spawner,spawner.spawn_actions[0],virtualCamX+jitter,trigger.y,layer,trigger.y,zone);
       if(spawned){
        if(cdObj)setWaveAV(cdObj,0,liveCd+pt.cooldown_ticks);else st.cooldown=pt.cooldown_ticks;
        st.timers.clear();
        didSpawn=true;
        break;
       }
      }
     }else st.timers.delete(trigger.handle);
    }
    if(didSpawn)break;
   }
  }else if(pt.kind==='corridor'){
   let st=wavePeerState.get(spawner.spawner_id);
   if(!st){st={timer:0,dir:6};wavePeerState.set(spawner.spawner_id,st);}
   const spObj=findFirstByOi(spawner.spawner_oi);
   const maxX=spObj?safeNumber(spObj,pt.max_x_av):0;
   let interval=spObj?safeNumber(spObj,pt.interval_av):0;
   if(interval<=0)interval=120;
   let maxLive=spObj?safeNumber(spObj,pt.max_live_av):0;
   if(maxLive<=0)maxLive=1;
   const spawnY=spObj?spObj.add(0x54).readS32():pt.fallback_y;
   const layer=spObj?spObj.add(0x84).readU32():pt.fallback_layer;
   let liveWave=0;
   for(const r of [...waveEnemies.values()]){
    if(!r.wave_spawner||r.wave_spawner.spawner_id!==spawner.spawner_id)continue;
    if(!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1))continue;
    let alive=r.pending_initialization;
    if(!alive)try{alive=combatHP(r)>0;}catch(error){alive=false;}
    if(!alive)continue;
    liveWave++;
    if(r.wave_peer_triggered&&(!r.pending_initialization||(!aliveHostPos&&!alivePeerPos))){
     const mx=r.p.add(0x4c).readS32(),my=r.p.add(0x54).readS32();
     const dxPeer=alivePeerPos?Math.abs(mx-alivePeerPos.x):Infinity,dxHost=aliveHostPos?Math.abs(mx-aliveHostPos.x):Infinity;
     const dyPeer=alivePeerPos?Math.abs(my-alivePeerPos.y):Infinity,dyHost=aliveHostPos?Math.abs(my-aliveHostPos.y):Infinity;
     const outOfCorridor=maxX>pt.min_x&&(mx<pt.min_x-200||mx>maxX+200||my>pt.max_y+300);
     if((!aliveHostPos&&!alivePeerPos)||outOfCorridor||Math.min(dxPeer,dxHost)>700||Math.min(dyPeer,dyHost)>420){
      retireWaveRecord(r.id,r,true);
      liveWave--;
     }
    }
   }
   if(!alivePeerPos||maxX<=pt.min_x){st.timer=0;continue;}
   if(alivePeerPos.x<=pt.min_x&&alivePeerPos.y<pt.max_y)st.dir=6;
   else if(alivePeerPos.x>=maxX)st.dir=4;
   const liveAv3=spObj?safeNumber(spObj,pt.live_count_av):0;
   const liveCount=Math.max(liveWave,liveAv3);
   const peerInside=alivePeerPos.x>=pt.min_x&&alivePeerPos.x<maxX&&alivePeerPos.y<pt.max_y;
   const hostInsideNearby=aliveHostPos&&aliveHostPos.x>=pt.min_x&&aliveHostPos.x<maxX&&aliveHostPos.y<pt.max_y&&Math.abs(aliveHostPos.x-alivePeerPos.x)<=400;
   if(peerInside&&!hostInsideNearby&&liveCount<maxLive){
    st.timer+=1;
    if(st.timer>=interval){
     st.timer=0;
     const sa=(spawner.spawn_actions||[]).find(a=>a.direction===st.dir)||spawner.spawn_actions[0];
     const xMin=Number.isInteger(sa.x_min)?sa.x_min:-80,xMax=Number.isInteger(sa.x_max)?sa.x_max:280;
     const camLo=Math.min(maxX,pt.min_x+320),camHi=Math.max(pt.min_x,maxX-320);
     const virtualCamX=camLo<=camHi?Math.max(camLo,Math.min(camHi,alivePeerPos.x)):alivePeerPos.x;
     const rawSpawnX=virtualCamX+xMin+Math.floor(Math.random()*(xMax-xMin+1));
     const spawnX=Math.max(pt.min_x,Math.min(maxX,rawSpawnX));
     spawnHostPeerWaveEnemy(spawner,sa,spawnX,spawnY,layer,spawnY);
    }
   }else st.timer=0;
  }
 }
}
function retireWaveCompanionAndRoot(r){
 if(!r||r.queued||!inTable(r))return;
 const spawner=r.wave_spawner;
 const linked=spawner?findWaveLinked(r,spawner.companion_ois):[];
 if(spawner&&spawner.unregister&&(typeof current!=='function'||current())){
  // Forced removal can run before the native flag-4 event gets a turn.
  // Remove the exact live identities from ForEach before their slots are freed.
  // Skip/catch during frame teardown so cleanup() can never abort before restoring masks.
  try{
   const spec=spawner.unregister;
   const bindings=new Map([[738,[eventRegistrar()]]]);
   for(const oi of spec.registered_ois){
    bindings.set(oi,r.oi===oi?[r]:linked.filter(c=>c.oi===oi));
   }
   attackDomain(spec.offset).run(bindings);
   send({kind:'trial_wave_unregistered',role:CONFIG.role,id:r.id,oi:r.oi,source_group:spec.source_group});
  }catch(error){
   if(!closing)throw error;
  }
 }
 for(const c of linked){ownNativeAttack(c);c.wave_companion=true;retire(c);}
 retire(r);
}
function retireWaveRecord(id,r,immediate){
 waveRetiredIds.add(id);waveEnemies.delete(id);
 if(r&&enemies.get(r.num)===r)enemies.delete(r.num);
 if(targets)targets.delete(id);
 if(!r||!inTable(r)||r.queued)return;
 if(immediate){retireWaveCompanionAndRoot(r);return;}
 if(r.wave_spawner&&Number.isInteger(r.wave_spawner.despawn_flag)){
  try{
   const offset=r.p.add(0x80).readU32(),size=r.p.add(4).readU32();
   if(offset>=0x88&&offset+0x6c<=size){
    const fc=r.p.add(offset+0x68);
    fc.writeU32((fc.readU32()|(1<<r.wave_spawner.despawn_flag))>>>0);
    waveRetiring.push({r,ticks:0,limit:6});
    return;
   }
  }catch(error){}
 }
 let dead=false;
 try{dead=combatHP(r)<=0;}catch(error){}
 if(dead){if(typeof noteLethalDeath==='function')noteLethalDeath(r);waveRetiring.push({r,ticks:0,limit:60});return;}
 retireWaveCompanionAndRoot(r);
}
function retireAllClientWaveEnemies(forceOwned=false){
 if(typeof wavePeerState!=='undefined')wavePeerState.clear();
 if(CONFIG.role==='host'){
  if(!forceOwned)return;
  for(const [id,r]of [...waveEnemies])if(r&&r.wave_owned)retireWaveRecord(id,r,true);
  for(const entry of waveRetiring.splice(0))if(entry.r&&entry.r.wave_owned&&inTable(entry.r)&&!entry.r.queued)retireWaveCompanionAndRoot(entry.r);
  return;
 }
 for(const [id,r]of [...waveEnemies])retireWaveRecord(id,r,true);
 for(const entry of waveRetiring.splice(0))if(entry.r&&inTable(entry.r)&&!entry.r.queued)retireWaveCompanionAndRoot(entry.r);
 waveRetiredIds.clear();
}
function syncWaveEnemies(peerEnemies){
 drainWaveRetiring();
 const hostRows=Array.isArray(peerEnemies)?peerEnemies.filter(e=>e&&e.spawn&&e.spawn.kind==='wave'):[];
 const presentIds=new Set(hostRows.map(e=>e.id));
 for(const [id,r]of [...waveEnemies]){
  if(!inTable(r)){waveEnemies.delete(id);if(enemies.get(r.num)===r)enemies.delete(r.num);if(targets)targets.delete(id);continue;}
  if(!presentIds.has(id))retireWaveRecord(id,r,false);
 }
 for(const state of hostRows){
  if(waveEnemies.has(state.id)||waveRetiredIds.has(state.id)||state.hp<=0)continue;
  const spawner=waveSpawnerById.get(state.spawn.parent_id);
  if(!spawner||spawner.enemy_oi!==state.oi)continue;
  const layer=Number.isInteger(state.layer)&&state.layer>=0&&state.layer<=31?state.layer:CONFIG.body.layer;
  const slot=create(spawner.hfii,spawner.enemy_oi,state.x,state.y,-1,0,layer,-1);
  if(slot<0)continue;
  const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();
  if(p.isNull())continue;
  const r=record(p);ownNativeAttack(r);r.wave_owned=true;
  if(Number.isInteger(spawner.copy_y_to_av))setWaveAV(r.p,spawner.copy_y_to_av,state.y);
  for(const [avIndex,avValue]of Object.entries(spawner.spawn_av_init||{}))setWaveAV(r.p,Number(avIndex),avValue);
  if(spawner.show_on_spawn&&typeof show==='function')show(r.p);
  r.id=state.id;r.spawn={...state.spawn};r.wave_enemy=true;r.wave_spawner=spawner;
  r.initialization_av=spawner.initialization_av;
  if(Number.isInteger(spawner.hp_carrier_oi))r.hp_carrier_oi=spawner.hp_carrier_oi;
  r.pending_initialization=true;
  enemies.set(r.num,r);waveEnemies.set(r.id,r);
  send({kind:'trial_enemy_bound',id:r.id,role:CONFIG.role,oi:r.oi,x:state.x,y:state.y,spawn:{...r.spawn}});
 }
 for(const r of waveEnemies.values()){
  if(!inTable(r)||r.queued)continue;
  if(r.pending_initialization){
   if(combatHP(r)<=0||(r.initialization_av!==undefined&&safeNumber(r.p,r.initialization_av)<=0))continue;
   r.pending_initialization=false;
  }
  armWaveTarget(r);
 }
 for(const id of waveRetiredIds)if(!presentIds.has(id))waveRetiredIds.delete(id);
}
function getFlagBit(p,bit){
 try{
  const shift=bit&31,offset=p.add(0x80).readU32(),size=p.add(4).readU32();
  if(offset<0x88||offset+0x6c>size)return false;
  return ((p.add(offset+0x68).readU32()>>>shift)&1)!==0;
 }catch(error){return false;}
}
function setFlagBit(p,bit,on){
 try{
  const shift=bit&31,offset=p.add(0x80).readU32(),size=p.add(4).readU32();
  if(offset<0x88||offset+0x6c>size)return null;
  const cell=p.add(offset+0x68),cur=cell.readU32(),prev=((cur>>>shift)&1)!==0;
  const next=on?((cur|(1<<shift))>>>0):((cur&~(1<<shift))>>>0);
  cell.writeU32(next);return prev;
 }catch(error){return null;}
}
function readFlagsU32(p){
 try{
  const offset=p.add(0x80).readU32(),size=p.add(4).readU32();
  if(offset<0x88||offset+0x6c>size)return 0;
  return p.add(offset+0x68).readU32()>>>0;
 }catch(error){return 0;}
}
function writeFlagsU32(p,flags){
 try{
  const offset=p.add(0x80).readU32(),size=p.add(4).readU32();
  if(offset<0x88||offset+0x6c>size)return false;
  p.add(offset+0x68).writeU32(flags>>>0);return true;
 }catch(error){return false;}
}
function writeBossCellHP(target,hp){
 if(!target||!inTable(target)||target.queued||!Number.isFinite(hp)||hp<0||hp>10000000)return;
 const c=ensureValueCell(target.p,7);numericCell(c);
 if(Number.isInteger(hp)){c.writeU32(0);c.add(8).writeS32(hp);}else{c.writeU32(2);c.add(8).writeDouble(hp);}
}
function findLiveObjectsByOi(oi){
 const table=rh.add(0x1278).readPointer(),cap=rh.add(0x40).readU32(),rows=[];
 if(cap>32768)throw new Error('trial object table exceeds bound');
 const privateSlots=ownedSlots();
 if(typeof oilEntryByOi==='function'){
  const oil=oilEntryByOi(oi);
  if(oil!==undefined&&oilEntryByOi._cache){
   if(!oil||oil.add(0x10).readS32()<=0)return rows;
   let slot=oil.add(6).readS16(),hops=0;
   while(slot>=0&&slot<cap&&++hops<=32768){
    const p=table.add(slot*8).readPointer();
    if(p.isNull()||p.add(0x12).readU16()!==oi)break;
    const nextSlot=p.add(0x16).readS16();
    if(!privateSlots.has(slot)&&!(p.add(0x7c).readU16()&1)){
     const r=record(p);if(inTable(r)&&!r.queued)rows.push(r);
    }
    slot=nextSlot;
   }
   return rows;
  }
 }
 const view=cap>0?new DataView(table.readByteArray(cap*8)):null;
 for(let slot=0;slot<cap;slot++){
  const address=view.getUint32(slot*8,true);if(!address||privateSlots.has(slot))continue;
  const p=ptr(address);
  if(p.add(0x12).readU16()!==oi||(p.add(0x7c).readU16()&1))continue;
  const r=record(p);if(inTable(r)&&!r.queued)rows.push(r);
 }
 return rows;
}
function findArenaObjectsByOi(oi,arena,pad=320){
 const rows=findLiveObjectsByOi(oi);
 if(!arena)return rows;
 return rows.filter(r=>{
  const x=r.p.add(0x4c).readS32(),y=r.p.add(0x54).readS32();
  return x>=arena.min_x-pad&&x<=arena.max_x+pad&&y>=arena.min_y-pad&&y<=arena.max_y+pad;
 });
}
function neverConditionTargets(spec){
 if(!spec)return [];
 if(Array.isArray(spec.never_conditions)&&spec.never_conditions.length)return spec.never_conditions;
 if(Array.isArray(spec.conditions)&&spec.conditions.length)return [spec.conditions[0]];
 return [];
}
function sealDynamicGroup(spec,source){
 if(!spec||!Number.isInteger(spec.offset)||staticClientMaskOffsets.has(spec.offset))return null;
 let maskRow=maskLiveGroup(spec,source),ownsMask=!!maskRow;
 if(!maskRow){const p=program.add(spec.offset+4);maskRow=masked.find(item=>item.p.equals(p))||null;}
 const condBackups=[];
 const condTargets=neverConditionTargets(spec);
 if(condTargets.length&&Number.isInteger(CONFIG.attack_never_condition)){
  const never=program.add(CONFIG.attack_never_condition);
  if(never.readU16()===16&&never.add(2).readS16()===-1&&never.add(4).readS16()===-42){
   const neverBytes=never.readByteArray(16);
   for(const c of condTargets){
    if(!c||!Number.isInteger(c.offset)||!Number.isInteger(c.size)||c.size<16)continue;
    if(Number.isInteger(CONFIG.program_length)&&(c.offset<0||c.offset+c.size>CONFIG.program_length))continue;
    const at=program.add(c.offset);
    let backup=conditionBackups.find(b=>b.p.equals(at))||null;
    if(!backup){
     backup={p:at,raw:at.readByteArray(16)};
     conditionBackups.push(backup);
     at.writeByteArray(neverBytes);at.writeU16(c.size);
     condBackups.push(backup);
    }
   }
  }
 }
 return {offset:spec.offset,source_group:spec.source_group,maskRow,ownsMask,condBackup:condBackups[0]||null,ownsCond:condBackups.length>0,condBackups};
}
function unsealDynamicGroup(seal){
 if(!seal)return;
 if(seal.ownsMask&&seal.maskRow){
  seal.maskRow.p.writeU16((seal.maskRow.p.readU16()&~0x4000)|(seal.maskRow.value&0x4000));
  const idx=masked.indexOf(seal.maskRow);if(idx>=0){masked.splice(idx,1);if(typeof maskJournalVersion==='number')maskJournalVersion++;}
 }
 const toRestore=Array.isArray(seal.condBackups)&&seal.condBackups.length?seal.condBackups:(seal.ownsCond&&seal.condBackup?[seal.condBackup]:[]);
 for(const backup of toRestore){
  backup.p.writeByteArray(backup.raw);
  const idx=conditionBackups.indexOf(backup);if(idx>=0){conditionBackups.splice(idx,1);if(typeof maskJournalVersion==='number')maskJournalVersion++;}
 }
}
function activeLivingBossIds(){
 const active=new Set();
 for(const r of normalBossRecords.values()){
  if(!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1)||r.pending_initialization)continue;
  if(combatHP(r)>0&&getFlagBit(r.p,31))active.add(r.normal_boss_id);
 }
 for(const r of enemies.values()){
  if(!r.spawn||r.spawn.kind!=='dynamic'||r.spawn.parent_id!=='blood-knight')continue;
  if(!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1)||r.pending_initialization)continue;
  if(combatHP(r)>0&&getFlagBit(r.p,31))active.add('blood-knight');
 }
 return active;
}
function releaseBossPlayerDownPolicy(){
 for(const list of bossDownStopSeals.values())for(const seal of list)unsealDynamicGroup(seal);
 bossDownStopSeals.clear();
 if(returnStatueSeal){unsealDynamicGroup(returnStatueSeal);returnStatueSeal=null;}
 if(charStatsFlag4Backup){
  const flag=bossDownPolicy&&Number.isInteger(bossDownPolicy.keep_fighting_flag)?bossDownPolicy.keep_fighting_flag:4;
  if(inTable(charStatsFlag4Backup.r)&&!charStatsFlag4Backup.r.queued)setFlagBit(charStatsFlag4Backup.r.p,flag,charStatsFlag4Backup.initial);
  charStatsFlag4Backup=null;
 }
}
function stepBossPlayerDownPolicy(){
 if(!bossDownPolicy)return;
 const peerAlive=Boolean(combatOpen&&peer&&peer.resource===CONFIG.frame_resource&&peer.character&&peer.character.hp>0);
 const activeIds=activeLivingBossIds();
 // Pre-arm while a living Boss is in combat AND the partner is alive, BEFORE
 // the local player dies: otherwise the native player-down stop group (e.g.
 // R12 G15937) fires inside the lethal frame before tickHook observes HP==0,
 // permanently deactivating the Boss AI group.
 const holdDown=activeIds.size>0&&peerAlive&&!rescuePreludeLive;
 if(!holdDown){releaseBossPlayerDownPolicy();return;}
 for(const bid of [...bossDownStopSeals.keys()])if(!activeIds.has(bid)){
  for(const seal of bossDownStopSeals.get(bid))unsealDynamicGroup(seal);
  bossDownStopSeals.delete(bid);
 }
 const stopsByBoss=bossDownPolicy.p1_down_stop_groups||{};
 for(const bid of activeIds){
  if(bossDownStopSeals.has(bid))continue;
  const list=[];
  for(const spec of stopsByBoss[bid]||[]){
   const seal=sealDynamicGroup(spec,'boss-down-stop:'+bid+':'+spec.source_group);
   if(seal)list.push(seal);
  }
  bossDownStopSeals.set(bid,list);
 }
 if(!returnStatueSeal&&bossDownPolicy.return_to_statue_group){
  returnStatueSeal=sealDynamicGroup(bossDownPolicy.return_to_statue_group,'boss-down-return-statue:'+bossDownPolicy.return_to_statue_group.source_group);
 }
 const statsOi=bossDownPolicy.char_stats_oi||678,flag=Number.isInteger(bossDownPolicy.keep_fighting_flag)?bossDownPolicy.keep_fighting_flag:4;
 let stats=(charStatsFlag4Backup&&inTable(charStatsFlag4Backup.r)&&!charStatsFlag4Backup.r.queued&&!(charStatsFlag4Backup.r.p.add(0x7c).readU16()&1))?charStatsFlag4Backup.r:null;
 if(!stats){const statsRows=findLiveObjectsByOi(statsOi);if(statsRows.length)stats=statsRows[0];}
 if(stats){
  if(!charStatsFlag4Backup||charStatsFlag4Backup.r.num!==stats.num||charStatsFlag4Backup.r.creation_id!==stats.creation_id){
   if(charStatsFlag4Backup&&inTable(charStatsFlag4Backup.r)&&!charStatsFlag4Backup.r.queued)setFlagBit(charStatsFlag4Backup.r.p,flag,charStatsFlag4Backup.initial);
   charStatsFlag4Backup={r:stats,initial:getFlagBit(stats.p,flag)};
  }
  setFlagBit(stats.p,flag,true);
 }
}
function releaseLeaveRoomJumpSeals(){
 for(const list of leaveRoomJumpSeals.values())for(const seal of list)unsealDynamicGroup(seal);
 leaveRoomJumpSeals.clear();
}
function syncLeaveRoomJumpSeals(activeIds){
 if(!combatOpen||!peer||peer.resource!==CONFIG.frame_resource||rescuePreludeLive){releaseLeaveRoomJumpSeals();return;}
 for(const bid of [...leaveRoomJumpSeals.keys()])if(!activeIds.has(bid)){
  for(const seal of leaveRoomJumpSeals.get(bid))unsealDynamicGroup(seal);
  leaveRoomJumpSeals.delete(bid);
 }
 for(const bid of activeIds){
  if(leaveRoomJumpSeals.has(bid))continue;
  const boss=normalBossById.get(bid);if(!boss)continue;
  const list=[];
  for(const spec of boss.leave_room_jump_groups||[]){
   const seal=sealDynamicGroup(spec,'normal-boss-jump:'+bid+':'+spec.source_group);
   if(seal)list.push(seal);
  }
  for(const spec of boss.room_wipe_destroy_groups||[]){
   const seal=sealDynamicGroup(spec,'normal-boss-room-wipe:'+bid+':'+spec.source_group);
   if(seal)list.push(seal);
  }
  if(CONFIG.role==='client'){
   for(const spec of boss.non_combat_birth_groups||[]){
    const seal=sealDynamicGroup(spec,'normal-boss-noncombat-birth:'+bid+':'+spec.source_group);
    if(seal)list.push(seal);
   }
  }
  leaveRoomJumpSeals.set(bid,list);
 }
}
function bindNormalBossRecord(r,boss,spec,created){
 const old=enemies.get(r.num);if(old&&old.creation_id===r.creation_id)return old;
 const point='native:'+spec.source_group+':'+spec.action_offset,key='boss:'+boss.boss_id+':'+point;
 const ordinal=created?created.spawn.ordinal:(dynamicOrdinals.get(key)||0);dynamicOrdinals.set(key,ordinal+1);
 const id='dynamic:boss:'+boss.boss_id+':'+point+':'+ordinal;
 if([...enemies.values()].some(e=>e.id===id&&inTable(e)&&(e.num!==r.num||e.creation_id!==r.creation_id)))throw new Error('duplicate normal boss identity');
 if([...normalBossRecords.values()].filter(e=>e.normal_boss_id===boss.boss_id).length>=8)throw new Error('normal boss entity bound exceeded');
 r.id=id;r.spawn=created?{...created.spawn}:{kind:'normal_boss',parent_id:boss.boss_id,event_point:point,ordinal,generation:1};
 r.normal_boss=true;r.normal_boss_id=boss.boss_id;r.normal_boss_profile=boss;
 r.initialization_av=boss.initialization_av;r.hp_carrier_oi=boss.hp_carrier_oi;r.visual_oi=boss.visual_oi;
 r.pending_initialization=combatHP(r)<=0||(r.initialization_av!==undefined&&safeNumber(r.p,r.initialization_av)<=0);
 enemies.set(r.num,r);normalBossRecords.set(r.id,r);
 const x=r.p.add(0x4c).readS32(),y=r.p.add(0x54).readS32();
 send({kind:'trial_enemy_bound',id:r.id,role:CONFIG.role,oi:r.oi,x,y,spawn:{...r.spawn}});
 return r;
}
function registerNormalBossBirth(p){
 if(CONFIG.role!=='host'||!normalBosses.length)return false;
 const r=record(p);if(!inTable(r)||(p.add(0x7c).readU16()&1))return false;
 const sourceGroup=encounterSourceGroups.get(rh.add(0xe0).readPointer().sub(program).toUInt32()),hfii=p.add(0x10).readU16();
 if(sourceGroup===undefined)return false;
 for(const boss of normalBosses){
  if(boss.main_oi!==r.oi)continue;
  const spec=(boss.combat_birth_groups||[]).find(g=>g.source_group===sourceGroup&&g.hfii===hfii);
  if(spec&&!getFlagBit(r.p,4)){bindNormalBossRecord(r,boss,spec,null);return true;}
 }
 return false;
}
function stepHostNormalBosses(){
 if(CONFIG.role!=='host'||!normalBosses.length)return;
 const defeatBroadcast=typeof hostDefeatedBossBroadcast!=='undefined'?hostDefeatedBossBroadcast:null;
 if(defeatBroadcast){
  for(const [id,entry]of [...defeatBroadcast]){
   if(!entry||!entry.r||!inTable(entry.r)||entry.r.queued||(entry.r.p.add(0x7c).readU16()&1)||++entry.ticks>=36){
    defeatBroadcast.delete(id);
   }
  }
 }
 for(const [id,r]of [...normalBossRecords]){
  if(!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1)||getFlagBit(r.p,4)){
   const defeated=inTable(r)&&!r.queued&&!(r.p.add(0x7c).readU16()&1)&&(combatHP(r)<=0||getFlagBit(r.p,4));
   if(defeated&&typeof noteLethalDeath==='function')noteLethalDeath(r);
   if(defeated&&defeatBroadcast)defeatBroadcast.set(id,{r,ticks:0});
   normalBossRecords.delete(id);
   if(enemies.get(r.num)===r)enemies.delete(r.num);
   if(targets)targets.delete(id);
  }
 }
 normalBossScanTicks=(normalBossScanTicks+1)%15;
 if(normalBossScanTicks===1){
  for(const boss of normalBosses){
   const spec=boss.combat_birth_groups&&boss.combat_birth_groups[0];if(!spec)continue;
   for(const candidate of findArenaObjectsByOi(boss.main_oi,boss.arena,128)){
    if(enemies.has(candidate.num)||getFlagBit(candidate.p,4))continue;
    if(safeNumber(candidate.p,boss.initialization_av)<=0||combatHP(candidate)<=0)continue;
    bindNormalBossRecord(candidate,boss,spec,null);
   }
  }
 }
 for(const r of normalBossRecords.values()){
  if(!inTable(r)||r.queued)continue;
  if(r.pending_initialization){
   if(combatHP(r)<=0||(r.initialization_av!==undefined&&safeNumber(r.p,r.initialization_av)<=0))continue;
   r.pending_initialization=false;
  }
  armWaveTarget(r);
 }
 syncLeaveRoomJumpSeals(activeLivingBossIds());
}
const BLOOD_KNIGHT_ARENA={min_x:1450,max_x:3100,min_y:0,max_y:650};
function isBossTargetRecord(r){
 return !!(r&&(r.normal_boss||(r.spawn&&r.spawn.kind==='dynamic'&&r.spawn.parent_id==='blood-knight')));
}
function stepBossAggro(){
 if(CONFIG.role!=='host'||typeof bossAggro==='undefined'||!bossAggro||typeof dualTarget==='undefined'||!dualTarget)return;
 if(!combatOpen||rescuePreludeLive||!peer||peer.resource!==CONFIG.frame_resource){
  dualTarget.setBossTarget(0,0,0,0);
  bossAggro.reset();
  return;
 }
 const live=[];
 for(const r of normalBossRecords.values()){
  if(!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1)||r.pending_initialization)continue;
  const hp=combatHP(r);
  if(hp<=0||!getFlagBit(r.p,31))continue;
  const boss=r.normal_boss_profile||normalBossById.get(r.normal_boss_id);
  if(!boss)continue;
  live.push({r,boss_id:boss.boss_id,main_oi:boss.main_oi,visual_oi:boss.visual_oi,hp_oi:boss.hp_carrier_oi,arena:boss.arena,hp});
 }
 for(const r of enemies.values()){
  if(!r.spawn||r.spawn.kind!=='dynamic'||r.spawn.parent_id!=='blood-knight')continue;
  if(!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1)||r.pending_initialization)continue;
  const hp=combatHP(r);
  if(hp<=0||!getFlagBit(r.p,31))continue;
  live.push({r,boss_id:'blood-knight',main_oi:812,visual_oi:791,hp_oi:793,arena:BLOOD_KNIGHT_ARENA,hp});
 }
 bossAggro.prune(new Set(live.map(row=>row.r.id)));
 if(!live.length){dualTarget.setBossTarget(0,0,0,0);return;}
 const hostPos=typeof hostPlayerPos==='function'?hostPlayerPos():null;
 const peerPos=typeof peerPlayerPos==='function'?peerPlayerPos():null;
 const hostAlive=typeof originalPlayerHp==='function'?originalPlayerHp()>0:true;
 const clientAlive=Boolean(peer&&peer.resource===CONFIG.frame_resource&&(!peer.character||peer.character.hp>0));
 const chosen=live[0];
 const av19=safeNumber(chosen.r.p,19);
 const decision=bossAggro.step(
  {
   id:chosen.r.id,boss_id:chosen.boss_id,
   x:chosen.r.p.add(0x4c).readS32(),y:chosen.r.p.add(0x54).readS32(),
   hp:chosen.hp,in_attack:av19>=1&&av19<1000,arena:chosen.arena,
  },
  {alive:hostAlive,x:hostPos?hostPos.x:NaN,y:hostPos?hostPos.y:NaN},
  {alive:clientAlive,same_resource:peer.resource===CONFIG.frame_resource,x:peerPos?peerPos.x:NaN,y:peerPos?peerPos.y:NaN}
 );
 dualTarget.setBossTarget(decision.mode,chosen.main_oi,chosen.visual_oi,chosen.hp_oi);
}
function clampI16Range(n,lo,hi){return Math.max(lo,Math.min(hi,Math.trunc(Number(n)||0)));}
function readSpriteEffect(p){
 try{
  const off=p.add(0xbc).readU32(),sz=p.add(4).readU32();
  if(off<0x130||off+0x24>sz)return null;
  const rs=p.add(off),eff=rs.add(0x18).readU32()>>>0;
  if((eff&0xfff)===13)return {effect:0,param:-1};
  return {effect:eff,param:rs.add(0x1c).readU32()>>>0};
 }catch(error){return null;}
}
function applySpriteEffect(p,eff,param,preserveHitFlash=false){
 if(!Number.isInteger(eff)||!Number.isInteger(param)||param<0)return;
 try{
  const off=p.add(0xbc).readU32(),sz=p.add(4).readU32();
  if(off<0x130||off+0x24>sz)return;
  const rs=p.add(off),cur=rs.add(0x18).readU32()>>>0;
  if((cur&0xfff)===13||(eff&0xfff)===13)return;
  // Never clobber Client's active 5-frame native hit-flash (G8980 sets effect=2
  // Inverted while Flag 3 is ON) with Host's normal opaque effect.
  if(preserveHitFlash){
   const hostNormalOpaque=(eff&0xfff)===0&&!((eff&0x10000000)!==0&&((param>>>24)&0xff)<0xff);
   if(hostNormalOpaque&&((cur&0xfff)===2||(typeof getFlagBit==='function'&&getFlagBit(p,3))))return;
  }
  if(cur===eff&&(rs.add(0x1c).readU32()>>>0)===(param>>>0))return;
  rs.add(0x18).writeU32(eff>>>0);rs.add(0x1c).writeU32(param>>>0);p.add(0xfc).writeS32(1);
  if(typeof modifSpriteEffect==='function'){
   const sprite=p.add(0xd4).readPointer();
   if(sprite&&!sprite.isNull())modifSpriteEffect(rh.readPointer(),sprite,eff>>>0,param>>>0);
  }
 }catch(error){}
}
function forceHideSprite(p){
 if(!p||typeof hide!=='function')return;
 try{
  const off=p.add(0xbc).readU32(),sz=p.add(4).readU32();
  if(off>=0x130&&off+0x24<=sz){
   const flagsPtr=p.add(off+0x20),rsFlags=flagsPtr.readU16();
   // hide (0x40e6e0) early-returns if (rsFlags & 1) is already set, skipping
   // ShowSprite(rh, sprite, 0) when CreateObject(flags=0) created a visible D3D
   // sprite for an OCF2_VISIBLEATSTART=0 template.
   if(rsFlags&1){
    const sprite=p.add(0xd4).readPointer();
    if(sprite&&!sprite.isNull())flagsPtr.writeU16(rsFlags&~1);
   }
  }
  hide(p);
 }catch(error){}
}
function triggerClientNormalBossHitFlash(r){
 if(!r||!r.normal_boss||!inTable(r)||r.queued)return;
 try{
  const vis=typeof enemyVisualCompanion==='function'?enemyVisualCompanion(r):null;
  if(vis&&inTable(vis)&&!vis.queued&&!(vis.p.add(0x7c).readU16()&1)){
   setWaveAV(vis.p,5,0);setFlagBit(vis.p,3,true);
  }
  const boss=r.normal_boss_profile||(typeof normalBossById!=='undefined'&&normalBossById?normalBossById.get(r.normal_boss_id):null);
  if(boss&&boss.alt_visual_oi===2143){
   for(const comp of findWaveLinked(r,2143)){
    if(inTable(comp)&&!comp.queued&&!(comp.p.add(0x7c).readU16()&1)){setWaveAV(comp.p,5,0);setFlagBit(comp.p,3,true);}
   }
  }
 }catch(error){}
}
function triggerCommittedHitFeedback(r,damage){
 if(!r||!inTable(r)||r.queued||!(damage>0))return;
 try{
  const hc=typeof healthRecord==='function'?healthRecord(r):r;
  if(hc&&inTable(hc)&&!hc.queued&&!(hc.p.add(0x7c).readU16()&1)){
   setWaveAV(hc.p,10,Math.max(1,Math.round(damage)));
   setFlagBit(hc.p,5,false);
   setWaveAV(hc.p,5,0);
   setFlagBit(hc.p,3,true);
  }
  const vis=typeof enemyVisualCompanion==='function'?enemyVisualCompanion(r):null;
  if(vis&&vis!==hc&&inTable(vis)&&!vis.queued&&!(vis.p.add(0x7c).readU16()&1)){
   setWaveAV(vis.p,5,0);
   setFlagBit(vis.p,3,true);
  }
  const boss=r.normal_boss&&(r.normal_boss_profile||(typeof normalBossById!=='undefined'&&normalBossById?normalBossById.get(r.normal_boss_id):null));
  if(boss&&boss.alt_visual_oi===2143){
   for(const comp of findWaveLinked(r,2143)){
    if(inTable(comp)&&!comp.queued&&!(comp.p.add(0x7c).readU16()&1)){setWaveAV(comp.p,5,0);setFlagBit(comp.p,3,true);}
   }
  }
 }catch(error){}
}
function readSpriteVisible(p){
 try{
  const off=p.add(0xbc).readU32(),sz=p.add(4).readU32();
  if(off<0x130||off+0x24>sz)return true;
  return (p.add(off+0x20).readU16()&1)===0;
 }catch(error){return true;}
}
function applySpriteVisible(p,visible){
 if(typeof visible!=='boolean')return;
 try{
  const off=p.add(0xbc).readU32(),sz=p.add(4).readU32();
  if(off<0x130||off+0x24>sz)return;
  const currentlyVisible=(p.add(off+0x20).readU16()&1)===0;
  if(currentlyVisible===visible)return;
  if(visible){if(typeof show==='function')show(p);}
  else{if(typeof hide==='function')hide(p);}
 }catch(error){}
}
function clampBossNum(n){
 const v=Number(n);
 if(!Number.isFinite(v))return 0;
 return Math.max(-100000,Math.min(100000,v));
}
function setBossAVNum(p,index,value){
 if(!Number.isFinite(value)||value<-100000||value>100000)return;
 const c=ensureValueCell(p,index);numericCell(c);
 if(Number.isInteger(value)){c.writeU32(0);c.add(8).writeS32(value);}
 else{c.writeU32(2);c.add(8).writeDouble(value);}
}
function findBossCompanion(r,oi){
 if(!r||!Number.isInteger(oi))return null;
 if(r.normal_boss){
  let cached=r._bossCompCache&&r._bossCompCache.get(oi);
  if(cached&&!cached.queued&&inTable(cached)&&!(cached.p.add(0x7c).readU16()&1))return cached;
  const matches=findWaveLinked(r,oi);
  cached=matches.length===1?matches[0]:null;
  if(!r._bossCompCache)r._bossCompCache=new Map();
  r._bossCompCache.set(oi,cached);
  return cached;
 }
 if(typeof encounterActors!=='undefined'){
  let cached=r._bossCompCache&&r._bossCompCache.get(oi);
  if(cached&&!cached.queued&&inTable(cached)&&!(cached.p.add(0x7c).readU16()&1))return cached;
  const matches=[...encounterActors.values()].filter(a=>a.encounter_companion&&a.oi===oi&&a.companion_parent===r.id&&!a.queued&&inTable(a)&&!(a.p.add(0x7c).readU16()&1));
  cached=matches.length===1?matches[0]:null;
  if(!r._bossCompCache)r._bossCompCache=new Map();
  r._bossCompCache.set(oi,cached);
  return cached;
 }
 return null;
}
function bossSyncProjectileMeta(owner,oi){
 if(!owner||!Number.isInteger(oi))return null;
 const key=String(oi);
 if(owner.normal_boss){
  const boss=owner.normal_boss_profile||(typeof normalBossById!=='undefined'&&normalBossById?normalBossById.get(owner.normal_boss_id):null);
  return boss&&boss.sync_projectile_ois&&boss.sync_projectile_ois[key]?boss.sync_projectile_ois[key]:null;
 }
 if(owner.spawn&&owner.spawn.kind==='dynamic'&&typeof encounterBossSyncById!=='undefined'&&encounterBossSyncById){
  const sync=encounterBossSyncById.get(owner.spawn.parent_id);
  return sync&&sync.sync_projectile_ois&&sync.sync_projectile_ois[key]?sync.sync_projectile_ois[key]:null;
 }
 return null;
}
function captureBossHitboxes(r,hitboxOis){
 if(!r||!Array.isArray(hitboxOis)||!hitboxOis.length)return [];
 const rows=[];
 for(const oi of hitboxOis){
  if(rows.length>=8)break;
  const hb=findBossCompanion(r,oi);
  if(!hb)continue;
  try{
   const hpPose=pose(hb.p);RoleTrialCore.pose(hpPose,CONFIG);
   const disabled=getFlagBit(hb.p,1);
   const dmg=clampBossNum(safeNumber(hb.p,8));
   const poise=clampBossNum(safeNumber(hb.p,15));
   const av2=clampBossNum(safeNumber(hb.p,2));
   const av9=clampBossNum(safeNumber(hb.p,9));
   const av10=clampBossNum(safeNumber(hb.p,10));
   const av14=clampBossNum(safeNumber(hb.p,14));
   rows.push({
    oi,disabled,dmg,poise,pose:hpPose,
    ...(av2?{av2}:{}),...(av9?{av9}:{}),...(av10?{av10}:{}),...(av14?{av14}:{}),
   });
  }catch(error){}
 }
 return rows;
}
function captureBossCompanions(r,compOis){
 if(!r||!Array.isArray(compOis)||!compOis.length)return [];
 const rows=[];
 for(const oi of compOis){
  if(rows.length>=16)break;
  const comp=findBossCompanion(r,oi);
  if(!comp)continue;
  try{
   const cpPose=pose(comp.p);RoleTrialCore.pose(cpPose,CONFIG);
   rows.push({oi,pose:cpPose});
  }catch(error){}
 }
 return rows;
}
function captureBossProjectiles(r){
 if(!r||!Array.isArray(r._trackedProjectiles)||!r._trackedProjectiles.length)return [];
 const alive=[],rows=[];
 for(const item of r._trackedProjectiles){
  if(!item||!item.r||!inTable(item.r)||item.r.queued||(item.r.p.add(0x7c).readU16()&1))continue;
  alive.push(item);
  if(rows.length>=24)continue;
  try{
   const x=item.r.p.add(0x4c).readS32(),y=item.r.p.add(0x54).readS32();
   if(!Number.isSafeInteger(x)||!Number.isSafeInteger(y)||x<-4096||x>CONFIG.width+4096||y<-4096||y>CONFIG.height+4096)continue;
   let dir=0,angle=0;
   if(item.r.p.add(4).readU32()>=0xf0){
    const d=item.r.p.add(0xec).readS32();if(Number.isSafeInteger(d)&&d>=0&&d<=31)dir=d;
    const ang=item.r.p.add(0xe8).readFloat();if(Number.isFinite(ang)&&ang>=-36000&&ang<=36000)angle=ang;
   }
   rows.push({seq:item.seq,oi:item.oi,x,y,dir,angle});
  }catch(error){}
 }
 r._trackedProjectiles=alive;
 return rows;
}
function captureEncounterBossState(r){
 if(!r||!r.spawn||r.spawn.kind!=='dynamic'||typeof encounterBossSyncById==='undefined'||!encounterBossSyncById)return null;
 const sync=encounterBossSyncById.get(r.spawn.parent_id);
 if(!sync)return null;
 const hitboxes=captureBossHitboxes(r,sync.attack_hitbox_ois||[]);
 const projectiles=captureBossProjectiles(r);
 if(!hitboxes.length&&!projectiles.length)return null;
 return {...(hitboxes.length?{hitboxes}:{}),...(projectiles.length?{projectiles}:{})};
}
function hostBossUrgentCadence(){
 if(CONFIG.role!=='host'||!combatOpen)return {urgent:false,snapCap:3};
 let sig='',activeHitbox=false,hasProj=false;
 const inspect=(r,hbOis)=>{
  if(!r||!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1)||r.pending_initialization)return;
  let hp=0;try{hp=combatHP(r);}catch(error){hp=0;}
  if(hp<=0)return;
  for(const oi of hbOis||[]){
   const hb=findBossCompanion(r,oi);
   if(!hb)continue;
   const disabled=getFlagBit(hb.p,1);
   const dmg=Math.round(safeNumber(hb.p,8));
   let anim=0;
   try{const off=hb.p.add(0xb8).readU32();if(off>=0x130&&off+0x50<=hb.p.add(4).readU32())anim=hb.p.add(off+0x10).readS32();}catch(e){}
   if(!disabled)activeHitbox=true;
   sig+=r.id+':'+oi+':'+(disabled?1:0)+':'+dmg+':'+anim+'|';
  }
  if(Array.isArray(r._trackedProjectiles)&&r._trackedProjectiles.some(it=>it&&it.r&&inTable(it.r)&&!it.r.queued&&!(it.r.p.add(0x7c).readU16()&1)))hasProj=true;
 };
 if(typeof normalBossRecords!=='undefined'){
  for(const r of normalBossRecords.values()){
   const boss=r.normal_boss_profile||(typeof normalBossById!=='undefined'&&normalBossById?normalBossById.get(r.normal_boss_id):null);
   if(boss)inspect(r,boss.attack_hitbox_ois);
  }
 }
 if(typeof encounterBossSyncById!=='undefined'&&encounterBossSyncById&&encounterBossSyncById.size){
  for(const r of enemies.values()){
   if(!r.spawn||r.spawn.kind!=='dynamic')continue;
   const sync=encounterBossSyncById.get(r.spawn.parent_id);
   if(sync)inspect(r,sync.attack_hitbox_ois);
  }
 }
 const prev=typeof lastBossHitboxSig==='string'?lastBossHitboxSig:'';
 const urgent=sig!==prev&&(sig.length>0||prev.length>0);
 if(typeof lastBossHitboxSig==='string')lastBossHitboxSig=sig;
 return {urgent,snapCap:activeHitbox?1:hasProj?2:3};
}
const MOVEMENT_ARTIFACT_OI_TO_AV={623:3,624:9,637:21,1244:9,1245:6,1246:15,1247:13,1604:33,1710:5,1739:15,1774:34,1840:32,1985:7,2076:35,2424:20,2437:4,2732:0};
function liveSysflagPtr(){
 const sysRec=CONFIG&&CONFIG.sysflag_bank?CONFIG.sysflag_bank:null;
 if(sysRec&&sysRec.addr){
  try{
   const sys=ptr(sysRec.addr);
   if(valid(sys,sysRec))return sys;
  }catch(error){}
 }
 if(typeof findLiveObjectsByOi==='function'){
  const rows=findLiveObjectsByOi(26);
  if(rows&&rows.length)return rows[0].p;
 }
 return null;
}
function isLocalCutsceneActive(){
 try{
  const sys=liveSysflagPtr();
  if(!sys)return false;
  return !!(getFlagBit(sys,22)||getFlagBit(sys,25)||safeNumber(sys,20)!==0||safeNumber(sys,50)!==0);
 }catch(error){return false;}
}
function releaseCutsceneLock(){
 try{
  const sys=liveSysflagPtr();
  let stuck=false;
  if(sys&&(getFlagBit(sys,22)||getFlagBit(sys,25)||getFlagBit(sys,26)||safeNumber(sys,20)!==0||safeNumber(sys,50)!==0))stuck=true;
  const hurtboxes=typeof findLiveObjectsByOi==='function'?findLiveObjectsByOi(8):[];
  if(!stuck&&hurtboxes.some(h=>getFlagBit(h.p,31)))stuck=true;
  if(!stuck)return false;
  // Exact DAT-verified mirror of fastloop シーン終了 (G12908 on R9..R14):
  // release scene/input locks so Client is never frozen inside a Boss fight.
  if(sys){
   setFlagBit(sys,22,false);setFlagBit(sys,5,false);setFlagBit(sys,25,false);setFlagBit(sys,26,false);
   setWaveAV(sys,20,0);setWaveAV(sys,50,0);
  }
  for(const h of hurtboxes)setFlagBit(h.p,31,false);
  if(typeof findLiveObjectsByOi==='function'){
   for(const ctrl of findLiveObjectsByOi(20)){
    setWaveAV(ctrl.p,0,0);setWaveAV(ctrl.p,1,0);
    setFlagBit(ctrl.p,5,false);setFlagBit(ctrl.p,6,false);setFlagBit(ctrl.p,11,false);setFlagBit(ctrl.p,12,false);
   }
   for(const dlg of findLiveObjectsByOi(1278)){
    if(safeNumber(dlg.p,1)!==0)setWaveAV(dlg.p,1,0);
   }
  }
  try{
   const gOwner=ptr(CONFIG.global_owner),cnt=gOwner.add(0x264).readU32(),arr=gOwner.add(0x268).readPointer();
   if(cnt>15&&!arr.isNull()){
    const cell=arr.add(15*16);
    if(cell.readU32()===0&&cell.add(8).readS32()!==0)cell.add(8).writeS32(0);
   }
  }catch(error){}
  return true;
 }catch(error){return false;}
}
function ensureBossIntroSettled(boss){
 if(CONFIG.role!=='client'||!boss||!Array.isArray(boss.intro_settled_global)||boss.intro_settled_global.length!==2)return false;
 if(typeof saveGuard==='undefined'||!saveGuard||typeof saveGuard.ensureStoryMilestone!=='function')return false;
 return saveGuard.ensureStoryMilestone(boss.intro_settled_global[0],boss.intro_settled_global[1]);
}
function captureNormalBossState(r){
 const boss=r.normal_boss_profile||normalBossById.get(r.normal_boss_id);
 let gateLocked=false,av8=0,av13=0,cfgFlags=0,formFlags=0,formAv=undefined,carrierState=0,visEffect=0,visEffectParam=-1,visVisible=true;
 const inCutscene=isLocalCutsceneActive();
 let hitboxes=[],projectiles=[],companions=[];
 if(boss){
  if(Number.isInteger(boss.gate_oi)){
   // Across all R9..R14 boss扉 doors (1332/2136/2290/2932/3303), Flag 0 is
   // pre-combat grey entrance fog, while Flag 1 is the red solid combat barrier
   // (spawning red 1276/1277 + solid 909 walls in G15507..G15509).
   const gates=findArenaObjectsByOi(boss.gate_oi,boss.arena,320);
   gateLocked=gates.some(g=>getFlagBit(g.p,1));
  }
  if(Number.isInteger(boss.config_oi)){
   let cfgObj=r._bossConfigObj;
   if(!cfgObj||cfgObj.queued||!inTable(cfgObj)||(cfgObj.p.add(0x7c).readU16()&1)){
    const cfgs=findLiveObjectsByOi(boss.config_oi);
    cfgObj=cfgs.length?cfgs[0]:null;r._bossConfigObj=cfgObj;
   }
   if(cfgObj){
    av8=clampI16Range(safeNumber(cfgObj.p,8),-1000,1000);
    av13=clampI16Range(safeNumber(cfgObj.p,13),-1000,1000);
    cfgFlags=readFlagsU32(cfgObj.p);
    if(Number.isInteger(boss.form_av))formAv=clampI16Range(safeNumber(cfgObj.p,boss.form_av),-1000,1000);
   }
  }
  if(Number.isInteger(boss.form_oi)){
   let formObj=r._bossFormObj;
   if(!formObj||formObj.queued||!inTable(formObj)||(formObj.p.add(0x7c).readU16()&1)){
    const forms=findLiveObjectsByOi(boss.form_oi);
    formObj=forms.length?forms[0]:null;r._bossFormObj=formObj;
   }
   if(formObj)formFlags=readFlagsU32(formObj.p);
  }
  const hc=healthRecord(r);
  if(hc&&hc!==r&&inTable(hc)&&!hc.queued)carrierState=clampI16Range(safeNumber(hc.p,2),-1000,1000);
  const vis=typeof enemyVisualCompanion==='function'?enemyVisualCompanion(r):null;
  if(vis){
   const eff=readSpriteEffect(vis.p);
   if(eff){visEffect=eff.effect;visEffectParam=eff.param;}
   visVisible=readSpriteVisible(vis.p);
  }
  hitboxes=captureBossHitboxes(r,boss.attack_hitbox_ois);
  projectiles=captureBossProjectiles(r);
  companions=captureBossCompanions(r,boss.articulated_visual_ois);
 }
 return {
  gate_locked:gateLocked,config_av8:av8,config_av13:av13,config_flags:cfgFlags,form_flags:formFlags,
  ...(formAv!==undefined?{form_av:formAv}:{}),
  carrier_state:carrierState,vis_effect:visEffect,vis_effect_param:visEffectParam,vis_visible:visVisible,
  ...(inCutscene?{in_cutscene:true}:{}),
  ...(hitboxes.length?{hitboxes}:{}),
  ...(projectiles.length?{projectiles}:{}),
  ...(companions.length?{companions}:{}),
 };
}
function syncBossConfigAndForm(boss,state,isInitial=false){
 if(!boss||!state)return;
 const bs=state.boss_state;
 if(Number.isInteger(boss.config_oi)){
  for(const cfgObj of findLiveObjectsByOi(boss.config_oi)){
   if(boss.boss_id==='bloated-root'){
    if(state.hp>=1&&safeNumber(cfgObj.p,8)<=0)setWaveAV(cfgObj.p,8,Math.max(1,Math.round(state.hp)));
   }else if(state.hp>=1&&safeNumber(cfgObj.p,3)<=0){
    setWaveAV(cfgObj.p,3,Math.max(1,Math.round(state.hp)));
   }
   if(bs){
    if(boss.boss_id!=='bloated-root'&&safeNumber(cfgObj.p,8)!==bs.config_av8)setWaveAV(cfgObj.p,8,bs.config_av8);
    if(safeNumber(cfgObj.p,13)!==bs.config_av13)setWaveAV(cfgObj.p,13,bs.config_av13);
    if(Number.isInteger(boss.form_av)&&Number.isInteger(bs.form_av)&&safeNumber(cfgObj.p,boss.form_av)!==bs.form_av){
     setWaveAV(cfgObj.p,boss.form_av,bs.form_av);
    }
    // Reset stale combat flags on config_oi ONCE before spawn, NEVER every tick:
    // ephemeral per-attack flags (e.g. Reaper 2312 Flag 4/15/16) drive Client's
    // own AV[19] ghost-dash teardown; overwriting them mid-fight strands Client
    // in semi-transparent (94) & invincible (2310 AV[2]=3) state.
    if(isInitial){
     const keepMask=boss.boss_id==='yuris-r14'?((1<<20)|(1<<21)):0;
     const initFlags=Number.isInteger(bs.config_flags)?((bs.config_flags&keepMask)>>>0):0;
     writeFlagsU32(cfgObj.p,initFlags);
    }
   }
  }
 }
 if(bs&&Number.isInteger(boss.form_oi)&&Number.isInteger(boss.form_flag)){
  const formOn=((bs.form_flags>>>boss.form_flag)&1)!==0;
  for(const formObj of findLiveObjectsByOi(boss.form_oi))setFlagBit(formObj.p,boss.form_flag,formOn);
 }
}
function drainNormalBossRetiring(){
 for(let i=normalBossRetiring.length-1;i>=0;i--){
  const entry=normalBossRetiring[i];
  if(!entry.r||!inTable(entry.r)||entry.r.queued){normalBossRetiring.splice(i,1);continue;}
  if(++entry.ticks>=entry.limit){retireNormalBossCompanionAndRoot(entry.r);normalBossRetiring.splice(i,1);}
 }
}
function retireNormalBossCompanionAndRoot(r){
 const boss=r&&(r.normal_boss_profile||normalBossById.get(r.normal_boss_id));
 if(r&&boss&&Array.isArray(boss.companion_ois)&&inTable(r)){
  for(const c of findWaveLinked(r,boss.companion_ois)){ownNativeAttack(c);c.normal_boss_companion=true;retire(c);}
 }
 if(r&&inTable(r)&&!r.queued)retire(r);
}
function unlockNormalBossGate(bossId){
 const boss=typeof normalBossById!=='undefined'&&normalBossById?normalBossById.get(bossId):null;
 if(boss&&Number.isInteger(boss.gate_oi)){
  for(const gate of findArenaObjectsByOi(boss.gate_oi,boss.arena,320)){
   setFlagBit(gate.p,1,false);
   setFlagBit(gate.p,0,false);
  }
 }
 if(typeof lockedNormalBossGates!=='undefined')lockedNormalBossGates.delete(bossId);
}
function releaseNormalBossVisualFor(r,restoreVisible=false){
 const vis=typeof enemyVisualCompanion==='function'?enemyVisualCompanion(r):null;
 const boss=r&&(r.normal_boss_profile||(typeof normalBossById!=='undefined'&&normalBossById?normalBossById.get(r.normal_boss_id):null));
 const toRelease=[];
 if(vis)toRelease.push(vis);
 if(r&&boss&&Number.isInteger(boss.alt_visual_oi)){
  const extraOi=vis&&vis.oi===boss.alt_visual_oi?r.visual_oi:boss.alt_visual_oi;
  if(Number.isInteger(extraOi)&&extraOi!==(vis?vis.oi:-1)){
   for(const c of findWaveLinked(r,extraOi))toRelease.push(c);
  }
 }
 if(r&&boss&&Array.isArray(boss.attack_hitbox_ois)){
  for(const hbOi of boss.attack_hitbox_ois){
   for(const c of findWaveLinked(r,hbOi))toRelease.push(c);
  }
 }
 if(r&&boss&&Array.isArray(boss.articulated_visual_ois)){
  for(const aOi of boss.articulated_visual_ois){
   for(const c of findWaveLinked(r,aOi))toRelease.push(c);
  }
 }
 for(const item of toRelease){
  const key=item.num+':'+item.creation_id;
  if(typeof releaseCompanionPose==='function')releaseCompanionPose(item);
  if(typeof normalBossVisualMirrored!=='undefined')normalBossVisualMirrored.delete(key);
  if(typeof normalBossHitboxMirrored!=='undefined')normalBossHitboxMirrored.delete(key);
  if(typeof companionPoseMirrored!=='undefined')companionPoseMirrored.delete(key);
 }
 if(vis&&restoreVisible&&inTable(vis)&&!vis.queued&&!(vis.p.add(0x7c).readU16()&1)){
  if(typeof applySpriteVisible==='function')applySpriteVisible(vis.p,true);
  if(typeof readSpriteEffect==='function'&&typeof applySpriteEffect==='function'){
   const eff=readSpriteEffect(vis.p);
   if(eff&&((eff.effect&0xfff)===1||((eff.effect&0x10000000)!==0&&((eff.param>>>24)&0xff)<0xff))){
    applySpriteEffect(vis.p,0,0);
   }
  }
 }
}
function markNormalBossDefeated(id,r){
 normalBossRetiredIds.add(id);normalBossRecords.delete(id);
 if(r&&enemies.get(r.num)===r)enemies.delete(r.num);
 if(targets)targets.delete(id);
 if(!r||!inTable(r)||r.queued)return;
 releaseNormalBossVisualFor(r,true);
 try{
  if(combatHP(r)>0){rememberHealth(r);setHP(r,0);}
  // Never force Flag 4 ON on Client: all 9 humanoid normal Bosses require Flag 4 OFF
  // and Flag 31 ON for their native defeat sequence (e.g. R10 G15300 -> G15567 ->
  // G15586 -> G15592/15593 -> G15594 -> G15304 -> G15270) to finish and return to
  // their talkable post-defeat NPC pose.
  if(!getFlagBit(r.p,4)&&!getFlagBit(r.p,13)&&!getFlagBit(r.p,31))setFlagBit(r.p,31,true);
  if(typeof noteLethalDeath==='function')noteLethalDeath(r);
 }catch(error){}
 if(typeof normalBossDefeated!=='undefined'&&r.normal_boss_id){
  const prev=normalBossDefeated.get(r.normal_boss_id);
  if(prev&&prev!==r&&inTable(prev)&&!prev.queued)retireNormalBossCompanionAndRoot(prev);
  normalBossDefeated.set(r.normal_boss_id,r);
 }
}
function retireNormalBossRecord(id,r,immediate){
 if(!immediate){markNormalBossDefeated(id,r);return;}
 normalBossRetiredIds.add(id);normalBossRecords.delete(id);
 if(r&&enemies.get(r.num)===r)enemies.delete(r.num);
 if(targets)targets.delete(id);
 if(!r||!inTable(r)||r.queued)return;
 releaseNormalBossVisualFor(r,false);
 retireNormalBossCompanionAndRoot(r);
}
function retireAllClientNormalBosses(forceOwned=false,includeDefeated=true){
 if(CONFIG.role==='host'){
  if(!forceOwned)return;
  if(typeof hostDefeatedBossBroadcast!=='undefined')hostDefeatedBossBroadcast.clear();
  for(const [id,r]of [...normalBossRecords])if(r&&r.normal_boss_owned)retireNormalBossRecord(id,r,true);
  for(const entry of normalBossRetiring.splice(0))if(entry.r&&entry.r.normal_boss_owned&&inTable(entry.r)&&!entry.r.queued)retireNormalBossCompanionAndRoot(entry.r);
  return;
 }
 if(typeof releaseNormalBossVisualPoses==='function')releaseNormalBossVisualPoses();
 if(typeof lockedNormalBossGates!=='undefined'){
  for(const bossId of [...lockedNormalBossGates])unlockNormalBossGate(bossId);
 }
 for(const [id,r]of [...normalBossRecords])retireNormalBossRecord(id,r,true);
 for(const entry of normalBossRetiring.splice(0))if(entry.r&&inTable(entry.r)&&!entry.r.queued)retireNormalBossCompanionAndRoot(entry.r);
 if(includeDefeated&&typeof normalBossDefeated!=='undefined'){
  for(const r of normalBossDefeated.values())if(r&&inTable(r)&&!r.queued)retireNormalBossCompanionAndRoot(r);
  normalBossDefeated.clear();
 }
 normalBossRetiredIds.clear();
}
function syncNormalBosses(peerEnemies){
 drainNormalBossRetiring();
 const hostRows=Array.isArray(peerEnemies)?peerEnemies.filter(e=>e&&e.spawn&&e.spawn.kind==='normal_boss'):[];
 const presentIds=new Set(hostRows.map(e=>e.id));
 const activeHostBossIds=new Set(hostRows.filter(e=>e.hp>0&&(!Number.isInteger(e.flags)||(e.flags&16)===0)).map(e=>e.spawn&&e.spawn.parent_id).filter(Boolean));
 const retiringNums=new Set(normalBossRetiring.map(e=>e.r&&e.r.num));
 for(const boss of normalBosses){
  if(activeHostBossIds.has(boss.boss_id)){
   ensureBossIntroSettled(boss);
   if(typeof normalBossDefeated!=='undefined'){
    const oldDefeated=normalBossDefeated.get(boss.boss_id);
    if(oldDefeated){
     normalBossDefeated.delete(boss.boss_id);
     if(inTable(oldDefeated)&&!oldDefeated.queued)retireNormalBossCompanionAndRoot(oldDefeated);
    }
   }
   for(const stray of findArenaObjectsByOi(boss.main_oi,boss.arena,320)){
    if(enemies.has(stray.num)||retiringNums.has(stray.num))continue;
    ownNativeAttack(stray);stray.normal_boss=true;stray.normal_boss_id=boss.boss_id;stray.normal_boss_profile=boss;
    retireNormalBossCompanionAndRoot(stray);
   }
   continue;
  }
  const defeatedRec=typeof normalBossDefeated!=='undefined'?normalBossDefeated.get(boss.boss_id):null;
  for(const stray of findArenaObjectsByOi(boss.main_oi,boss.arena,128)){
   if(enemies.has(stray.num)||getFlagBit(stray.p,4)||getFlagBit(stray.p,13))continue;
   if(defeatedRec&&defeatedRec.num===stray.num&&defeatedRec.creation_id===stray.creation_id)continue;
   try{if(combatHP(stray)<=0)continue;}catch(error){}
   if(getFlagBit(stray.p,31))setFlagBit(stray.p,31,false);
  }
 }
 for(const [id,r]of [...normalBossRecords]){
  if(!inTable(r)){normalBossRecords.delete(id);if(enemies.get(r.num)===r)enemies.delete(r.num);if(targets)targets.delete(id);continue;}
  if(!presentIds.has(id)){
   let defeated=false;
   try{defeated=combatHP(r)<=0||getFlagBit(r.p,4)||getFlagBit(r.p,13);}catch(error){}
   if(defeated)markNormalBossDefeated(id,r);
   else retireNormalBossRecord(id,r,true);
  }
 }
 // Seal leave-room jumps and camera room-wipe destroy groups (e.g. R14 Bloated Root G22421)
 // BEFORE spawning so a Client returning from a statue revive cannot immediately re-wipe on birth.
 if(activeHostBossIds.size){
  syncLeaveRoomJumpSeals(new Set([...activeLivingBossIds(),...activeHostBossIds]));
  // If any active Host Boss is in live combat (Flag 31 ON or gate locked, NOT in Host intro),
  // ensure Client is not trapped inside a stale local cutscene lock (シーン開始).
  const hostInLiveCombat=hostRows.some(e=>e.hp>0&&(!Number.isInteger(e.flags)||(e.flags&16)===0)&&!(e.boss_state&&e.boss_state.in_cutscene)&&(((e.flags||0)&0x80000000)!==0||(e.boss_state&&e.boss_state.gate_locked)));
  if(hostInLiveCombat&&isLocalCutsceneActive())releaseCutsceneLock();
 }
 for(const state of hostRows){
  if(normalBossRecords.has(state.id)||normalBossRetiredIds.has(state.id)||state.hp<=0||(Number.isInteger(state.flags)&&(state.flags&16)!==0))continue;
  const boss=normalBossById.get(state.spawn.parent_id);
  if(!boss||boss.main_oi!==state.oi)continue;
  // Sync config/form BEFORE creation so Frame-1 companion_init_groups read Host's exact config_oi state.
  syncBossConfigAndForm(boss,state,true);
  const layer=Number.isInteger(state.layer)&&state.layer>=0&&state.layer<=31?state.layer:CONFIG.body.layer;
  const slot=create(boss.main_hfii,boss.main_oi,state.x,state.y,-1,0,layer,-1);
  if(slot<0)continue;
  const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();
  if(p.isNull())continue;
  const r=record(p);ownNativeAttack(r);r.normal_boss_owned=true;
  // All normal-Boss main_oi logic boxes have OCF2_VISIBLEATSTART=0; native
  // CreateObject(flags=0) defaults to visible, so force-hide the editor placeholder icon.
  forceHideSprite(r.p);
  for(const [avIndex,avValue]of Object.entries(boss.spawn_av_init||{}))setWaveAV(r.p,Number(avIndex),avValue);
  for(const [flagIdx,flagOn]of Object.entries(boss.spawn_flag_init||{}))setFlagBit(r.p,Number(flagIdx),!!flagOn);
  writeBossCellHP(r,state.hp);
  setFlagBit(r.p,4,false);
  if(Number.isInteger(state.flags))setFlagBit(r.p,31,(state.flags&0x80000000)!==0);
  r.id=state.id;r.spawn={...state.spawn};r.normal_boss=true;r.normal_boss_id=boss.boss_id;r.normal_boss_profile=boss;
  r.initialization_av=boss.initialization_av;r.hp_carrier_oi=boss.hp_carrier_oi;r.visual_oi=boss.visual_oi;
  r.pending_initialization=true;
  enemies.set(r.num,r);normalBossRecords.set(r.id,r);
  send({kind:'trial_enemy_bound',id:r.id,role:CONFIG.role,oi:r.oi,x:state.x,y:state.y,spawn:{...r.spawn}});
 }
 const lockedNow=new Set();
 for(const state of hostRows){
  const r=normalBossRecords.get(state.id);
  if(!r||!inTable(r)||r.queued)continue;
  const boss=r.normal_boss_profile||normalBossById.get(r.normal_boss_id);if(!boss)continue;
  if(state.hp<=0||(Number.isInteger(state.flags)&&(state.flags&16)!==0)){
   if(state.boss_state&&Number.isInteger(boss.gate_oi)&&!state.boss_state.gate_locked)unlockNormalBossGate(boss.boss_id);
   markNormalBossDefeated(state.id,r);
   continue;
  }
  if(state.hp>0&&(!Number.isInteger(state.flags)||(state.flags&16)===0))setFlagBit(r.p,4,false);
  if(Number.isInteger(state.flags))setFlagBit(r.p,31,(state.flags&0x80000000)!==0);
  syncBossConfigAndForm(boss,state);
  if(state.boss_state&&Number.isInteger(boss.gate_oi)){
   const locked=!!state.boss_state.gate_locked;
   if(locked){lockedNow.add(boss.boss_id);if(typeof lockedNormalBossGates!=='undefined')lockedNormalBossGates.add(boss.boss_id);}
   for(const gate of findArenaObjectsByOi(boss.gate_oi,boss.arena,320)){
    if(locked){
     setFlagBit(gate.p,0,false);
     setFlagBit(gate.p,1,true);
    }else{
     setFlagBit(gate.p,1,false);
     if(typeof lockedNormalBossGates!=='undefined'&&lockedNormalBossGates.has(boss.boss_id))setFlagBit(gate.p,0,false);
    }
   }
  }
  if(r.pending_initialization){
   const initReady=r.initialization_av===undefined||safeNumber(r.p,r.initialization_av)>0;
   const carrierMatches=Number.isInteger(r.hp_carrier_oi)?findWaveLinked(r,r.hp_carrier_oi):null;
   const carrierReady=!carrierMatches||carrierMatches.length===1;
   if(!initReady||!carrierReady)continue;
   if(state.hp>0&&combatHP(r)<=0){
    writeBossCellHP(r,state.hp);
    if(carrierMatches&&carrierMatches[0])writeBossCellHP(carrierMatches[0],state.hp);
   }
   if(combatHP(r)<=0)continue;
   r.pending_initialization=false;
  }
  if(state.hp>0&&(!Number.isInteger(state.flags)||(state.flags&0x80000000)!==0)&&state.visual_pose&&state.visual_pose.animation!==31){
   const vis=enemyVisualCompanion(r);
   if(vis){
    try{
     if(pose(vis.p).animation===31){
      const key=vis.num+':'+vis.creation_id,hadMirror=companionPoseMirrored.has(key);
      applyCompanionPose(vis,state.visual_pose);
      if(!hadMirror){releaseCompanionPose(vis);companionPoseMirrored.delete(key);}
     }
    }catch(error){}
   }
  }
  if(state.boss_state){
   if(Number.isInteger(state.boss_state.carrier_state)){
    const hc=healthRecord(r);
    if(hc&&hc!==r&&inTable(hc)&&!hc.queued&&safeNumber(hc.p,2)!==state.boss_state.carrier_state){
     setWaveAV(hc.p,2,state.boss_state.carrier_state);
    }
   }
   if(Number.isInteger(state.boss_state.vis_effect)&&Number.isInteger(state.boss_state.vis_effect_param)&&state.boss_state.vis_effect_param>=0){
    const vis=enemyVisualCompanion(r);
    if(vis)applySpriteEffect(vis.p,state.boss_state.vis_effect,state.boss_state.vis_effect_param,true);
   }
   if(typeof state.boss_state.vis_visible==='boolean'){
    const vis=enemyVisualCompanion(r);
    if(vis)applySpriteVisible(vis.p,state.boss_state.vis_visible);
   }
  }
  armWaveTarget(r);
 }
 if(typeof lockedNormalBossGates!=='undefined'){
  for(const bossId of [...lockedNormalBossGates])if(!lockedNow.has(bossId))unlockNormalBossGate(bossId);
 }
 syncLeaveRoomJumpSeals(new Set([...activeLivingBossIds(),...activeHostBossIds]));
 for(const id of normalBossRetiredIds)if(!presentIds.has(id))normalBossRetiredIds.delete(id);
}
// Lock defeat/reward globals during combat & post-defeat so Client's native defeat
// events (and skill/item spawns) complete cleanly. Never lock intro-only globals
// (512, 536, 540) at 0 during combat: those must settle to fight-ready milestones
// (8, 10, 2) via ensureBossIntroSettled(). Dual-purpose globals 526 (Yuris R13)
// and 532 (Yuris R14) are locked only once past their intro milestone (5 / 7).
const NORMAL_BOSS_LOCK_GLOBALS={
 rapier:[509,511],mage:[534,535,537],succubus:[504],thief:[559,560],
 reaper:[519,520,521],'yuris-r13':[524,527],'water-spirit':[564,565],
 'yuris-r14':[529,533],'queen-shadow':[539,541],'bloated-root':[569]
};
const NORMAL_BOSS_POST_INTRO_LOCK={'yuris-r13':[526,5],'yuris-r14':[532,7]};
function normalBossLockedGlobals(){
 const locked=new Set();
 const addForBoss=bossId=>{
  const list=NORMAL_BOSS_LOCK_GLOBALS[bossId];
  if(list)for(const idx of list)locked.add(idx);
  const post=NORMAL_BOSS_POST_INTRO_LOCK[bossId];
  if(post){
   try{if(globals()(post[0])>=post[1])locked.add(post[0]);}catch(error){}
  }
 };
 if(typeof normalBossRecords!=='undefined'){
  for(const r of normalBossRecords.values()){
   if(r&&r.normal_boss_id)addForBoss(r.normal_boss_id);
  }
 }
 if(typeof normalBossDefeated!=='undefined'){
  for(const bossId of normalBossDefeated.keys())addForBoss(bossId);
 }
 return locked;
}
function releaseNormalBossVisualPoses(){
 if(typeof normalBossVisualMirrored!=='undefined'){
  for(const vis of normalBossVisualMirrored.values())if(typeof releaseCompanionPose==='function')releaseCompanionPose(vis);
  normalBossVisualMirrored.clear();
 }
 if(typeof normalBossHitboxMirrored!=='undefined'){
  for(const hb of normalBossHitboxMirrored.values())if(typeof releaseCompanionPose==='function')releaseCompanionPose(hb);
  normalBossHitboxMirrored.clear();
 }
}
function releaseEncounterBossPoses(){
 if(typeof encounterVisualMirrored!=='undefined'){
  for(const item of encounterVisualMirrored.values())if(typeof releaseCompanionPose==='function')releaseCompanionPose(item);
  encounterVisualMirrored.clear();
 }
}
function applyBossHitboxState(hb,hbState,activeMap,activeKeys){
 if(!hb||!hbState||!inTable(hb)||hb.queued||(hb.p.add(0x7c).readU16()&1))return;
 const offset=hb.p.add(0xb8).readU32(),size=hb.p.add(4).readU32();
 if(offset>=0x130&&offset+0x50<=size&&hbState.pose){
  const vp=hbState.pose,a=hb.p.add(offset);
  a.writeS32(vp.animation+1);a.add(4).writeS32(vp.direction+1);a.add(0x4c).writeS32(vp.frame+1);a.add(0xc).writeS32(0);
  hb.p.add(0xec).writeS32(vp.direction);hb.p.add(0xe0).writeFloat(vp.scale_x);hb.p.add(0xe4).writeFloat(vp.scale_y);hb.p.add(0xe8).writeFloat(vp.angle);
  animate(hb.p,0);
  position(hb.p,vp.x,vp.y);
  flushActiveSprite(hb.p);
 }
 // Sync Flag[1] ONLY (bit 1 == 0 means ACTIVE hitbox, bit 1 == 1 means DISABLED).
 // Never touch local per-player debounce/hit flags (Flag[2/15/17/18]) or AV[41].
 setFlagBit(hb.p,1,!!hbState.disabled);
 if(safeNumber(hb.p,8)!==hbState.dmg)setBossAVNum(hb.p,8,hbState.dmg);
 if(safeNumber(hb.p,15)!==hbState.poise)setBossAVNum(hb.p,15,hbState.poise);
 const av2=hbState.av2!==undefined?hbState.av2:0;
 const av9=hbState.av9!==undefined?hbState.av9:0;
 const av10=hbState.av10!==undefined?hbState.av10:0;
 const av14=hbState.av14!==undefined?hbState.av14:0;
 if(safeNumber(hb.p,2)!==av2)setBossAVNum(hb.p,2,av2);
 if(safeNumber(hb.p,9)!==av9)setBossAVNum(hb.p,9,av9);
 if(safeNumber(hb.p,10)!==av10)setBossAVNum(hb.p,10,av10);
 if(safeNumber(hb.p,14)!==av14)setBossAVNum(hb.p,14,av14);
 const key=hb.num+':'+hb.creation_id;
 if(activeMap)activeMap.set(key,hb);
 if(activeKeys)activeKeys.add(key);
}
function applyBossProjectiles(r,projList){
 if(!r||!r._clientProjectiles||!r._clientProjectiles.size)return;
 for(const [seq,entry]of [...r._clientProjectiles]){
  if(!entry||!entry.r||!inTable(entry.r)||entry.r.queued||(entry.r.p.add(0x7c).readU16()&1))r._clientProjectiles.delete(seq);
 }
 if(!Array.isArray(projList)||!projList.length)return;
 for(const ps of projList){
  const entry=r._clientProjectiles.get(ps.seq);
  if(!entry||!entry.r||!inTable(entry.r)||entry.r.queued||(entry.r.p.add(0x7c).readU16()&1))continue;
  const p=entry.r.p;
  position(p,ps.x,ps.y);
  if(p.add(4).readU32()>=0xf0){
   p.add(0xec).writeS32(ps.dir);
   p.add(0xe8).writeFloat(ps.angle);
  }
  if(Number.isInteger(entry.pos_av_x))try{setWaveAV(p,entry.pos_av_x,ps.x);}catch(e){}
  if(Number.isInteger(entry.pos_av_y))try{setWaveAV(p,entry.pos_av_y,ps.y);}catch(e){}
  flushActiveSprite(p);
 }
}
function flushActiveSprite(p){
 if(!p||typeof updateActiveSprite!=='function')return;
 try{
  if(p.add(0x18).readS16()!==2||(p.add(0x7c).readU16()&1))return;
  if(p.add(0xfc).readS32()===0)return;
  const sprite=p.add(0xd4).readPointer();
  if(sprite&&!sprite.isNull())updateActiveSprite(p);
  p.add(0xfc).writeS32(0);
 }catch(error){}
}
function applyNormalBossVisualPose(vis,vp,fromPacket){
 if(!vis||!inTable(vis)||vis.queued||(vis.p.add(0x7c).readU16()&1))return;
 const offset=vis.p.add(0xb8).readU32(),size=vis.p.add(4).readU32();
 if(offset<0x130||offset+0x50>size)return;
 const a=vis.p.add(offset);
 const curAnim=a.add(0x10).readS32(),curDir=a.add(0x18).readS32(),curFrame=a.add(0x44).readS32();
 const animDiff=curAnim!==vp.animation||curDir!==vp.direction;
 const frameDiff=Boolean(fromPacket&&Math.abs(curFrame-vp.frame)>2);
 if(animDiff||frameDiff){
  a.writeS32(vp.animation+1);a.add(4).writeS32(vp.direction+1);a.add(0x4c).writeS32(vp.frame+1);a.add(0xc).writeS32(0);
  vis.p.add(0xec).writeS32(vp.direction);vis.p.add(0xe0).writeFloat(vp.scale_x);vis.p.add(0xe4).writeFloat(vp.scale_y);vis.p.add(0xe8).writeFloat(vp.angle);
  animate(vis.p,0);
  // Release frame-force immediately so native frame progression advances smoothly between packets.
  a.add(0x4c).writeS32(0);a.add(0xc).writeS32(0);
 }else{
  a.writeS32(vp.animation+1);a.add(4).writeS32(vp.direction+1);a.add(0x4c).writeS32(0);a.add(0xc).writeS32(0);
  vis.p.add(0xec).writeS32(vp.direction);vis.p.add(0xe0).writeFloat(vp.scale_x);vis.p.add(0xe4).writeFloat(vp.scale_y);vis.p.add(0xe8).writeFloat(vp.angle);
 }
 position(vis.p,vp.x,vp.y);
 flushActiveSprite(vis.p);
 if(typeof normalBossVisualMirrored!=='undefined')normalBossVisualMirrored.set(vis.num+':'+vis.creation_id,vis);
}
function stepClientNormalBossPoses(fromPacket=false,postEvent=false){
 if(CONFIG.role!=='client'||!combatOpen||rescuePreludeLive||hostAttack||!peer||peer.resource!==CONFIG.frame_resource||!Array.isArray(peer.enemies)||!normalBossRecords.size){
  releaseNormalBossVisualPoses();return;
 }
 const activeVisKeys=new Set(),activeHbKeys=new Set();
 const hbMap=typeof normalBossHitboxMirrored!=='undefined'?normalBossHitboxMirrored:null;
 for(const state of peer.enemies){
  if(!state||!state.spawn||state.spawn.kind!=='normal_boss')continue;
  const r=normalBossRecords.get(state.id);
  if(!r||!inTable(r)||r.queued||r.pending_initialization)continue;
  let liveHp=0;try{liveHp=combatHP(r);}catch(error){liveHp=0;}
  if(state.hp<=0||liveHp<=0)continue;
  const boss=r.normal_boss_profile||normalBossById.get(r.normal_boss_id);
  const vp=state.visual_pose||null;
  const bs=state.boss_state||null;
  position(r.p,state.x,state.y);
  // Keep normal-Boss main_oi editor placeholder permanently hidden on Client
  // (CreateObject(flags=0) and native show events can reveal the square portrait).
  if(Number.isInteger(r.visual_oi)&&r.visual_oi!==r.oi){
   if(!r._mainHiddenVerified){
    try{
     const spr=r.p.add(0xd4).readPointer();
     if(spr&&!spr.isNull()){forceHideSprite(r.p);r._mainHiddenVerified=true;}
     else applySpriteVisible(r.p,false);
    }catch(error){applySpriteVisible(r.p,false);}
   }else applySpriteVisible(r.p,false);
  }
  // All 9 humanoid Bosses overwrite hoX/hoY every event tick from subpixel AV[23]/AV[24]
  // (e.g. R14 Yuris G20462/G20466, Queen Shadow G27793/G27797). Sync both AVs so Client's
  // native events never snap the Boss back to a stale local AI position on the next frame.
  if(boss){
   try{
    if(Number.isInteger(boss.pos_av_x))setWaveAV(r.p,boss.pos_av_x,state.x);
    if(Number.isInteger(boss.pos_av_y))setWaveAV(r.p,boss.pos_av_y,state.y);
   }catch(error){}
  }
  if(vp&&r.p.add(4).readU32()>=0xf0)r.p.add(0xec).writeS32(vp.direction);
  const vis=typeof enemyVisualCompanion==='function'?enemyVisualCompanion(r):null;
  if(vis){
   if(vp){
    try{applyNormalBossVisualPose(vis,vp,fromPacket);activeVisKeys.add(vis.num+':'+vis.creation_id);}catch(error){}
   }
   if(bs){
    if(Number.isInteger(bs.vis_effect)&&Number.isInteger(bs.vis_effect_param)&&bs.vis_effect_param>=0){
     applySpriteEffect(vis.p,bs.vis_effect,bs.vis_effect_param,true);
    }
    if(typeof bs.vis_visible==='boolean')applySpriteVisible(vis.p,bs.vis_visible);
   }
  }
  const hc=healthRecord(r);
  if(hc&&hc!==r&&inTable(hc)&&!hc.queued){
   if(vp){
    position(hc.p,vp.x,vp.y);
    if(hc.p.add(4).readU32()>=0xf0)hc.p.add(0xec).writeS32(vp.direction);
   }else{
    position(hc.p,state.x,state.y);
   }
   if(bs&&Number.isInteger(bs.carrier_state)&&safeNumber(hc.p,2)!==bs.carrier_state){
    setWaveAV(hc.p,2,bs.carrier_state);
   }
  }
  const syncedHbOis=new Set();
  if(bs&&Array.isArray(bs.hitboxes)){
   for(const hbState of bs.hitboxes){
    const hb=findBossCompanion(r,hbState.oi);
    if(!hb)continue;
    try{applyBossHitboxState(hb,hbState,hbMap,activeHbKeys);syncedHbOis.add(hbState.oi);}catch(error){}
   }
  }
  if(bs&&Array.isArray(bs.companions)){
   for(const cpState of bs.companions){
    const comp=findBossCompanion(r,cpState.oi);
    if(!comp)continue;
    try{applyNormalBossVisualPose(comp,cpState.pose,fromPacket);activeVisKeys.add(comp.num+':'+comp.creation_id);}catch(error){}
   }
  }
  if(bs&&Array.isArray(bs.projectiles)){
   try{applyBossProjectiles(r,bs.projectiles);}catch(error){}
  }
  if(vp&&boss&&Array.isArray(boss.companion_ois)&&boss.boss_id!=='bloated-root'){
   const visOi=vis?vis.oi:r.visual_oi;
   for(const oi of boss.companion_ois){
    if(oi===r.oi||oi===visOi||oi===r.hp_carrier_oi||syncedHbOis.has(oi))continue;
    let comp=r._bossAuxComp&&r._bossAuxComp.get(oi);
    if(!comp||comp.queued||!inTable(comp)||(comp.p.add(0x7c).readU16()&1)){
     const matches=findWaveLinked(r,oi);
     comp=matches.length===1?matches[0]:null;
     if(!r._bossAuxComp)r._bossAuxComp=new Map();
     r._bossAuxComp.set(oi,comp);
    }
    if(!comp)continue;
    if(oi===2143){
     // R10 Succubus Phase-2 alt visual (G15779 mirrors 2117 pos/anim/dir/frame directly).
     try{applyNormalBossVisualPose(comp,vp,fromPacket);activeVisKeys.add(comp.num+':'+comp.creation_id);}catch(error){}
     if(bs&&Number.isInteger(bs.vis_effect)&&Number.isInteger(bs.vis_effect_param)&&bs.vis_effect_param>=0){
      applySpriteEffect(comp.p,bs.vis_effect,bs.vis_effect_param,true);
     }
    }else if(oi===r.visual_oi||oi===boss.alt_visual_oi||oi===3099){
     // Secondary / swapped visual sprite (e.g. hidden 2384 while 3387 is active on yuris-r14,
     // or 3099 aura overlay on water-spirit): keep aligned and flushed to GPU.
     position(comp.p,vp.x,vp.y);
     if(comp.p.add(4).readU32()>=0xf0)comp.p.add(0xec).writeS32(vp.direction);
     if(oi===r.visual_oi&&vis&&vis.oi===boss.alt_visual_oi)applySpriteVisible(comp.p,false);
     flushActiveSprite(comp.p);
    }else{
     position(comp.p,vp.x,vp.y);
     if(comp.p.add(4).readU32()>=0xf0)comp.p.add(0xec).writeS32(vp.direction);
    }
   }
  }
 }
 if(typeof normalBossVisualMirrored!=='undefined'){
  for(const [k,vis]of normalBossVisualMirrored){
   if(!activeVisKeys.has(k)){if(typeof releaseCompanionPose==='function')releaseCompanionPose(vis);normalBossVisualMirrored.delete(k);}
  }
 }
 if(hbMap){
  for(const [k,hb]of hbMap){
   if(!activeHbKeys.has(k)){if(typeof releaseCompanionPose==='function')releaseCompanionPose(hb);hbMap.delete(k);}
  }
 }
}
function stepClientEncounterBosses(fromPacket=false){
 if(typeof encounterBossSyncById==='undefined'||!encounterBossSyncById||!encounterBossSyncById.size)return;
 if(CONFIG.role!=='client'||!combatOpen||rescuePreludeLive||hostAttack||!peer||peer.resource!==CONFIG.frame_resource||!Array.isArray(peer.enemies)){
  releaseEncounterBossPoses();return;
 }
 const activeKeys=new Set();
 const encMap=typeof encounterVisualMirrored!=='undefined'?encounterVisualMirrored:null;
 for(const state of peer.enemies){
  if(!state||!state.spawn||state.spawn.kind!=='dynamic'||!encounterBossSyncById.has(state.spawn.parent_id))continue;
  const r=recordFor(state.id);
  if(!r||!inTable(r)||r.queued||r.pending_initialization)continue;
  let liveHp=0;try{liveHp=combatHP(r);}catch(error){liveHp=0;}
  if(state.hp<=0||liveHp<=0)continue;
  position(r.p,state.x,state.y);
  const vp=state.visual_pose||null;
  if(vp){
   if(r.p.add(4).readU32()>=0xf0)r.p.add(0xec).writeS32(vp.direction);
   const vis=typeof enemyVisualCompanion==='function'?enemyVisualCompanion(r):null;
   if(vis){
    try{
     const offset=vis.p.add(0xb8).readU32(),size=vis.p.add(4).readU32();
     if(offset>=0x130&&offset+0x50<=size){
      const a=vis.p.add(offset);
      const curAnim=a.add(0x10).readS32(),curDir=a.add(0x18).readS32(),curFrame=a.add(0x44).readS32();
      if(curAnim!==vp.animation||curDir!==vp.direction||(fromPacket&&Math.abs(curFrame-vp.frame)>2)){
       a.writeS32(vp.animation+1);a.add(4).writeS32(vp.direction+1);a.add(0x4c).writeS32(vp.frame+1);a.add(0xc).writeS32(0);
       vis.p.add(0xec).writeS32(vp.direction);vis.p.add(0xe0).writeFloat(vp.scale_x);vis.p.add(0xe4).writeFloat(vp.scale_y);vis.p.add(0xe8).writeFloat(vp.angle);
       animate(vis.p,0);
       a.add(0x4c).writeS32(0);a.add(0xc).writeS32(0);
      }else{
       a.writeS32(vp.animation+1);a.add(4).writeS32(vp.direction+1);a.add(0x4c).writeS32(0);a.add(0xc).writeS32(0);
       vis.p.add(0xec).writeS32(vp.direction);vis.p.add(0xe0).writeFloat(vp.scale_x);vis.p.add(0xe4).writeFloat(vp.scale_y);vis.p.add(0xe8).writeFloat(vp.angle);
      }
      position(vis.p,vp.x,vp.y);
      flushActiveSprite(vis.p);
      const key=vis.num+':'+vis.creation_id;
      if(encMap)encMap.set(key,vis);
      activeKeys.add(key);
     }
    }catch(error){}
   }
  }
  const bs=state.boss_state||null;
  if(bs&&Array.isArray(bs.hitboxes)){
   for(const hbState of bs.hitboxes){
    const hb=findBossCompanion(r,hbState.oi);
    if(!hb)continue;
    try{applyBossHitboxState(hb,hbState,encMap,activeKeys);}catch(error){}
   }
  }
  if(bs&&Array.isArray(bs.projectiles)){
   try{applyBossProjectiles(r,bs.projectiles);}catch(error){}
  }
 }
 if(encMap){
  for(const [k,item]of encMap){
   if(!activeKeys.has(k)){if(typeof releaseCompanionPose==='function')releaseCompanionPose(item);encMap.delete(k);}
  }
 }
}
function operation(channel,sequence,body){
 const row={...RoleTrialCore.operationKey(CONFIG,channel,sequence,peerEpoch,combatGeneration),...body};
 operationJournal.register(row);return row;
}
function resolutionRow(op,receipt){return {...RoleTrialCore.keyOf(op),target:op.target,outcome:receipt.outcome,receipt:receipt.receipt,reason:receipt.reason};}
function recordReceipt(op,receipt,resolved){
 if(operationJournal.rows.has(RoleTrialCore.identity(op)))operationJournal.resolve(receipt);
 resolved.push(resolutionRow(op,receipt));
}
function emitReceipt(list,op,outcome,reason){
 const receipt=RoleTrialCore.makeReceipt(op,outcome,RoleTrialCore.identity(op)+':'+outcome,reason);
 const old=list.find(r=>RoleTrialCore.identity(r)===RoleTrialCore.identity(receipt));
 if(old){if(old.outcome!==receipt.outcome||old.receipt!==receipt.receipt)throw new Error('conflicting operation receipt');return old;}
 list.push(receipt);return receipt;
}
function consumeReceipts(receipts){
 for(const receipt of receipts){
  const channel=CONFIG.role==='client'?'hit':'attack';RoleTrialCore.validateReceipt(receipt,CONFIG,peerEpoch,combatGeneration,channel);
  const queue=channel==='hit'?pendingHits:attackOutbox,resolved=channel==='hit'?reconciledHits:reconciledAttacks;
  const index=queue.findIndex(op=>RoleTrialCore.identity(op)===RoleTrialCore.identity(receipt));
  if(index<0)continue;const op=queue[index];recordReceipt(op,receipt,resolved);queue.splice(index,1);
 }
}
function closeOperations(reason){
 operationJournal.closeGeneration(combatGeneration,reason);
 for(const h of pendingHits)reconciledHits.push({...h,outcome:'awaiting_reconciliation',reason});
 for(const a of attackOutbox)reconciledAttacks.push({...a,outcome:'cancelled',reason});
 const result={hits:pendingHits.length,attacks:attackOutbox.length};pendingHits.length=0;attackOutbox.length=0;if(absorption&&typeof absorption.clearPending==='function')absorption.clearPending();return result;
}
/* Enemy attacks are created by the enemy's own events next to its own body, so
 * the owning enemy is resolved by position. Queue saturation is a consistency
 * failure: stop incremental replay and rendezvous on an authoritative snapshot. */
function attackReplicationReady(){
 return CONFIG.role==='host'&&(CONFIG.enemy_attack_replay||encounterAttackGroups.length>0||normalBossAttackGroups.length>0)&&combatOpen&&!attackSnapshotRequired&&peerKnown&&peerVisible&&!!targets&&!!peer&&peer.resource===CONFIG.frame_resource;
}
function queueAttack(intent){
 if(!attackReplicationReady())return 0;
 const maxAttackOutbox=(CONFIG&&CONFIG.max_attack_outbox)||8;
 if(attackOutbox.length>=maxAttackOutbox){
  attackSnapshotRequired=true;combatOpen=false;const closed=closeOperations('attack receipt queue full');
  if(CONFIG.enemy_attack_replay)discardLocalEnemyShots();retireEncounterAttacks();
  send({kind:'trial_enemy_attack_snapshot_required',role:CONFIG.role,target:intent.target,oi:intent.oi,
   generation:combatGeneration,resource:CONFIG.frame_resource,reason:'receipt queue full; incremental replication stopped',...closed});return 0;
 }
 const sequence=++attackSequence,row=operation('attack',sequence,intent);attackOutbox.push(row);return sequence;
}
function captureAttack(p,oi){
 if(!attackOis.has(oi)||!attackReplicationReady())return;
 const x=p.add(0x4c).readS32(),y=p.add(0x54).readS32(),layer=p.add(0x84).readU32(),hfii=p.add(0x10).readU16();
 const group=rh.add(0xe0).readPointer().sub(program).toUInt32(),spec=allAttackGroups.find(g=>g.offset===group);
 if(!spec)return;
 const encounter=!!spec.encounter_id,normalBoss=!!spec.normal_boss_id,trigger=(encounter||normalBoss)?spec.trigger:spec.created;
 if(trigger.oi!==oi||trigger.hfii!==hfii)return; // one intent per whole source group
 const armed=armedRecords();let owner=null,ownerSource='selected_enemy';
 if(normalBoss){
  const candidates=armed.filter(r=>r.normal_boss&&r.normal_boss_id===spec.normal_boss_id);
  const selected=(candidates[0]&&spec.parent_oi===candidates[0].oi)?selectedNative(spec.parent_oi):null;
  owner=selected?candidates.find(r=>r.num===selected.num&&r.creation_id===selected.creation_id):null;
  if(!owner&&candidates.length===1){owner=candidates[0];ownerSource='unique_normal_boss_parent';}
 }else if(encounter){
  const selected=selectedNative(spec.parent_oi),candidates=armed.filter(r=>r.oi===spec.parent_oi||(r.spawn&&r.spawn.parent_id===spec.encounter_id));
  owner=selected?candidates.find(r=>r.num===selected.num&&r.creation_id===selected.creation_id):null;
  if(!owner&&candidates.length===1){owner=candidates[0];ownerSource='unique_source_parent';}
 }else{
  const selected=selectedNative(781),graphic=selectedNative(782);
  owner=selected?armed.find(r=>r.num===selected.num&&r.creation_id===selected.creation_id):null;
  if(!owner&&graphic){const link=number(graphic.p,4)>>>0;owner=armed.find(r=>fixed(r)===link);ownerSource='graphic_link';}
  let best=256*256;
  for(const r of owner?[]:armed.length===1?armed:[]){
   const dx=r.p.add(0x4c).readS32()-x,dy=r.p.add(0x54).readS32()-y,distance=dx*dx+dy*dy;
   if(distance<=best){best=distance;owner=r;ownerSource='single_target_proximity';}
  }
 }
 if(!owner)return;
 const intent={target:owner.id,oi,hfii,layer,x,y,group,combat_generation:combatGeneration};
 const sequence=queueAttack(intent);if(!sequence)return;
 const tracked=owned.find(r=>r.num===p.readS16()&&r.creation_id===p.add(0x1a).readU16()&&r.encounter_attack);if(tracked)tracked.attack_sequence=sequence;
 const projMeta=typeof bossSyncProjectileMeta==='function'?bossSyncProjectileMeta(owner,oi):null;
 if(projMeta&&typeof record==='function'){
  if(!owner._trackedProjectiles)owner._trackedProjectiles=[];
  owner._trackedProjectiles.push({r:tracked||record(p),oi,seq:sequence,pos_av_x:projMeta.pos_av_x,pos_av_y:projMeta.pos_av_y});
  if(owner._trackedProjectiles.length>32)owner._trackedProjectiles.shift();
 }
 send({kind:'trial_enemy_attack_captured',role:CONFIG.role,sequence,target:owner.id,oi,group,owner_source:ownerSource,encounter:spec.encounter_id||spec.normal_boss_id||null,created_count:(encounter||normalBoss)?spec.created.length:1});
}
/* Enemy attack replay runs the ORIGINAL constructor group on this machine with
 * our own enemy body as actor, exactly like NativeHostAttackTrial replays a
 * weapon-349 constructor. A raw native create cannot work here: the audited
 * groups build their object relative to the parent 782, so a parentless object
 * lands on a wrong trajectory and its hit test never matches. */
// Private invocations also validate the domain's native table difference
// against source creation manifests; nested JavaScript hooks cannot re-enter.
const invokeEvent=new NativeFunction(game.base.add(0x35eb0),'void',['pointer'],{abi:'fastcall',traps:'default'});
const destroyEventScope=new NativeFunction(game.base.add(0x339e0),'void',['pointer'],native);
const attackDomains=new Map(),attackActors=new Map();
let lastCombatState=null;
function attackDomain(offset){
 let domain=attackDomains.get(offset);
 if(domain)return domain;
 const cleanupGroups=waveSpawners.map(s=>s.unregister).filter(Boolean);
 const groups=[...allAttackGroups,...cleanupGroups,CONFIG.npc_attack_cleanup].filter(Boolean);
 const spec=groups.find(g=>g.offset===offset);
 if(!spec)throw new Error('enemy attack group is not audited');
 /* Only the audited attack groups are handed to the domain: NativeHostAttackTrial
  * passes a filtered group list too, and writing a mask flag at every one of the
  * 26k group offsets can land outside the copied program region. */
 domain=NativeEventDomain.create({rh,frame,program,programLength:CONFIG.program_length,
  groups:groups.map(g=>({offset:g.offset,flags:g.flags})),
  members:[offset],rootOffset:offset,invoke:invokeEvent,destroyScope:destroyEventScope,isCurrent:current,inTable});
 NativeAuthorizedLeaf.prepare({shadow:domain.memory.shadow,program,alwaysOffset:CONFIG.attack_always_condition,spec,programLength:CONFIG.program_length});
 // Limit cleanup to the source-verified unregister actions. Destruction
 // follows after the private selection transaction restores the real links.
 if(spec===CONFIG.npc_attack_cleanup)domain.memory.shadow.add(offset+3).writeU8(1);
 if(cleanupGroups.includes(spec))domain.memory.shadow.add(offset+3).writeU8(spec.registered_ois.length);
 domain.bindThread();attackDomains.set(offset,domain);return domain;
}
const encounterDomains=new Map();let encounterCapture=null;
function encounterDomain(application){
 const root=application.source_group;let domain=encounterDomains.get(root);if(domain)return domain;
 const dependencies=(CONFIG.encounter_dependencies||[]).find(d=>d.source_group===root);
 const loops=dependencies?NativeLoopDomain.create({rh,names:dependencies.loop_names}):null;
 domain=NativeEventDomain.create({rh,frame,program,programLength:CONFIG.program_length,
  groups:CONFIG.group_table.map(([offset,flags])=>({offset,flags})),members:[...application.groups,...(dependencies?dependencies.groups:[])].map(g=>g.offset),
  rootOffset:application.groups[0].offset,invoke:invokeEvent,destroyScope:destroyEventScope,isCurrent:current,inTable,loops});
 for(const spec of application.groups)NativeAuthorizedLeaf.prepare({shadow:domain.memory.shadow,program,
  alwaysOffset:CONFIG.attack_always_condition,spec,programLength:CONFIG.program_length});
 domain.bindThread();encounterDomains.set(root,domain);return domain;
}
function encounterBindings(application,tracked){
 const dynamic=new Set(CONFIG.encounters.flatMap(p=>[...p.owned_ois,...p.gate_ois]).concat((CONFIG.encounter_companion_groups||[]).flatMap(g=>g.created.map(c=>c.oi)))),table=rh.add(0x1278).readPointer(),cap=rh.add(0x40).readU32(),privateSlots=ownedSlots(),bindings=[];
 const dependencies=(CONFIG.encounter_dependencies||[]).find(d=>d.source_group===application.source_group);
 const profile=CONFIG.encounters.find(p=>p.native_plan.applications.some(a=>a.source_group===application.source_group)||
  (CONFIG.encounter_rematch_applications||[]).some(a=>a.encounter_id===p.encounter_id&&a.source_group===application.source_group));
 for(const oi of new Set([...application.actor_ois,...(dependencies?dependencies.actor_ois:[])])){
  let records=[];
  if(dynamic.has(oi)){
   records=tracked.map(t=>owned.find(r=>r.oi===oi&&r.num===t.num&&r.creation_id===t.creation_id)).filter(r=>r&&inTable(r)&&!r.queued);
   // Initialization helpers are born later in ordinary native events. They
   // are not part of the start receipt, but rescue needs these exact actors.
   if(profile)for(const r of encounterActorRecords(oi))if(r.encounter_companion&&r.encounter_id===profile.encounter_id&&
    !records.some(old=>old.num===r.num&&old.creation_id===r.creation_id))records.push(r);
  }
  else for(let slot=0;slot<cap;slot++){
   const p=table.add(slot*8).readPointer();if(p.isNull()||privateSlots.has(slot)||p.add(0x12).readU16()!==oi||(p.add(0x7c).readU16()&1))continue;
   records.push(record(p));
  }
  bindings.push([oi,records]);
 }
 return bindings;
}
function retireEncounterCreated(row){
 const r=owned.find(r=>r.num===row.num&&r.creation_id===row.creation_id&&r.oi===row.oi);
 if(r){if(enemies.get(r.num)===r)enemies.delete(r.num);if(encounterActors.get(r.num)===r)encounterActors.delete(r.num);retire(r);}
}
function applyEncounterNative(applications,tracked){
 const created=[],made=new Map();let applicationGroup=null;
 function remember(records){for(const r of records){
  const key=r.num+':'+r.creation_id+':'+r.oi;if(!made.has(key))made.set(key,r);
 }}
 try{
  for(const application of applications){
   applicationGroup=application.source_group;
   const manifest=application.groups.map(spec=>{
    const row=(CONFIG.encounter_creation_groups||[]).find(g=>g.source_group===spec.source_group&&g.offset===spec.offset);
    if(!row)throw new Error('encounter constructor creation manifest is missing: '+spec.source_group);return row;
   });
   const bindings=encounterBindings(application,tracked);
   const capture={application,rows:[],error:null};encounterCapture=capture;let nativeCreated;
   try{nativeCreated=encounterDomain(application).run(bindings);remember(nativeCreated);}
   catch(error){remember(error.created||[]);throw error;}
   finally{remember(capture.rows.map(row=>row.r));encounterCapture=null;}
   for(const r of made.values())if(inTable(r))ownNativeAttack(r);
   if(capture.error)throw capture.error;
   for(const row of EncounterAttackCore.matchConstructor(manifest,nativeCreated,capture.rows,bindings)){
    const r=row.r;
    const spec=application.groups.find(g=>g.source_group===row.source_group);
    if(!spec||!r||!r.p.equals(row.r.p)||!inTable(r))throw new Error('encounter creation provenance identity differs');
    created.push({num:r.num,creation_id:r.creation_id,oi:r.oi,source_group:spec.source_group,
     action_offset:spec.action_offset,x:r.p.add(0x4c).readS32(),y:r.p.add(0x54).readS32(),layer:r.p.add(0x84).readU32()});
   }
  }
  return created;
 }catch(error){
  error.message='encounter source group '+applicationGroup+': '+error.message;
  const rollbackErrors=[];
  for(const r of made.values())try{if(inTable(r)){ownNativeAttack(r);retireEncounterCreated(r);}}catch(caught){rollbackErrors.push(String(caught));}
  if(rollbackErrors.length)error.message+='; encounter rollback: '+rollbackErrors.join('; ');
  throw error;
 }
}
/* The enemy's own 782 is what the audited groups parent their attack to, so it
 * is resolved locally from the enemy's body position instead of being copied. */
function enemyGraphic(r){
 const live=findLiveObjectsByOi(782);
 const key=typeof fixed==='function'?fixed(r):0;
 if(key){
  for(const cand of live){
   try{if((safeNumber(cand.p,4)>>>0)===key)return cand;}catch(error){}
  }
 }
 const x=r.p.add(0x4c).readS32(),y=r.p.add(0x54).readS32();
 let best=null,distance=96*96;
 for(const cand of live){
  const dx=cand.p.add(0x4c).readS32()-x,dy=cand.p.add(0x54).readS32()-y,score=dx*dx+dy*dy;
  if(score<=distance){distance=score;best=cand;}
 }
 return best;
}
function eventRegistrar(){
 const source=CONFIG.enemy_event_registrar,p=ptr(source.addr);
 if(!valid(p,source))throw new Error('native ForEach registrar expired');return record(p);
}
function ownNativeAttack(r){
 if(owned.some(o=>o.num===r.num&&o.creation_id===r.creation_id))return;
 r.hidden=false;r.oil=r.p.add(0x1c).readPointer();owned.push(r);
}
function selectedAttackParent(){
 const parent=selectedNative(899);return parent?owned.find(r=>r.oi===899&&r.num===parent.num&&r.creation_id===parent.creation_id&&!r.queued&&inTable(r))||null:null;
}
function staticEncounterRecords(oi){
 return findLiveObjectsByOi(oi);
}
function retireEncounterAttacks(){
 let count=0;for(const r of owned.filter(r=>r.encounter_attack)){
  if(encounterActors.get(r.num)===r)encounterActors.delete(r.num);
  if(inTable(r)&&!r.queued){retire(r);count++;}
 }
 return count;
}
function resolveNormalBossAttackParent(enemy,spec){
 if(spec.parent_oi===65535)return null;
 if(enemy.oi===spec.parent_oi)return enemy;
 const boss=enemy.normal_boss_profile||normalBossById.get(enemy.normal_boss_id);
 if(boss&&Number.isInteger(boss.config_oi)&&spec.parent_oi===boss.config_oi){
  return staticEncounterRecords(spec.parent_oi)[0]||null;
 }
 const matches=findWaveLinked(enemy,spec.parent_oi);
 if(matches.length===1)return matches[0];
 const st=staticEncounterRecords(spec.parent_oi);
 return st.length?st[0]:null;
}
function resolveEncounterAttackParent(enemy,spec){
 if(spec.parent_oi===65535)return null;
 if(enemy.oi===spec.parent_oi)return enemy;
 if(dynamicActorOis.has(spec.parent_oi)){
  const dyn=encounterActorRecords(spec.parent_oi);
  const ownedBy=dyn.find(a=>a.companion_parent===enemy.id);
  return ownedBy||(dyn.length===1?dyn[0]:null);
 }
 const st=staticEncounterRecords(spec.parent_oi);
 return st.length?st[0]:null;
}
function replayEncounterAttack(a,spec,enemy){
 const isNormalBoss=!!spec.normal_boss_id;
 const parent=isNormalBoss?resolveNormalBossAttackParent(enemy,spec):resolveEncounterAttackParent(enemy,spec);
 if(spec.parent_oi!==65535&&!parent){
  lastAttackApplied=a.sequence;
  emitReceipt(attackReceipts,a,'cancelled',(isNormalBoss?'normal boss':'encounter')+' attack parent unavailable');
  send({kind:'trial_enemy_attack_skipped',role:CONFIG.role,target:a.target,sequence:a.sequence,reason:(isNormalBoss?'normal boss':'encounter')+' attack parent unavailable'});
  return;
 }
 const bossCompanions=isNormalBoss?new Set([enemy.oi,...((enemy.normal_boss_profile&&enemy.normal_boss_profile.companion_ois)||[])]):null;
 const sources=isNormalBoss?{
  dynamic:oi=>bossCompanions.has(oi),
  dynamicRecords:oi=>oi===enemy.oi?[enemy]:findWaveLinked(enemy,oi),
  registrar:eventRegistrar,staticRecords:staticEncounterRecords
 }:{
  dynamic:oi=>dynamicActorOis.has(oi),dynamicRecords:encounterActorRecords,
  registrar:eventRegistrar,staticRecords:staticEncounterRecords
 };
 let domain=null,made=[],captured=[];
 try{
  const bindings=EncounterAttackCore.bindings(spec,parent,sources);
  domain=attackDomain(a.group);
  encounterReplayCapture={spec,rows:[]};
  try{made=domain.run(bindings,[]);}catch(error){made=error.created||[];throw error;}
  captured=encounterReplayCapture.rows;
  const matched=EncounterAttackCore.matchCreation(spec,captured,made);
  for(const row of matched)trackEncounterAttack(row.r,spec,row.created,a.sequence);
  const trigger=matched.find(row=>row.created.oi===spec.trigger.oi&&row.created.hfii===spec.trigger.hfii&&row.created.action_offset===spec.trigger.action_offset);
  if(!trigger)throw new Error('encounter attack trigger is missing after replay');
  const curX=trigger.r.p.add(0x4c).readS32(),curY=trigger.r.p.add(0x54).readS32();
  const targetX=spec.keep_group_x?curX:a.x,targetY=spec.keep_group_y?curY:a.y;
  if(targetX!==curX||targetY!==curY)position(trigger.r.p,targetX,targetY);
  const projMeta=typeof bossSyncProjectileMeta==='function'?bossSyncProjectileMeta(enemy,trigger.r.oi):null;
  if(projMeta){
   if(Number.isInteger(projMeta.pos_av_x))try{setWaveAV(trigger.r.p,projMeta.pos_av_x,targetX);}catch(e){}
   if(Number.isInteger(projMeta.pos_av_y))try{setWaveAV(trigger.r.p,projMeta.pos_av_y,targetY);}catch(e){}
   if(!enemy._clientProjectiles)enemy._clientProjectiles=new Map();
   enemy._clientProjectiles.set(a.sequence,{r:trigger.r,oi:trigger.r.oi,pos_av_x:projMeta.pos_av_x,pos_av_y:projMeta.pos_av_y});
   if(enemy._clientProjectiles.size>32){const oldest=enemy._clientProjectiles.keys().next().value;enemy._clientProjectiles.delete(oldest);}
  }
  lastAttackApplied=a.sequence;attacksReplayed++;
  emitReceipt(attackReceipts,a,'committed','native encounter attack group replayed');
  send({kind:'trial_enemy_attack_replayed',role:CONFIG.role,target:a.target,oi:a.oi,group:a.group,encounter:spec.encounter_id||spec.normal_boss_id,
   created:made.map(r=>({oi:r.oi,slot:r.num,generation:r.creation_id})),bound:[...bindings.keys()],domain:domain.summary()});
 }catch(error){
  const rows=[...made,...captured.map(row=>row.r)],seen=new Set();
  for(const r of rows){const key=r.num+':'+r.creation_id;if(seen.has(key)||!inTable(r))continue;seen.add(key);ownNativeAttack(r);retire(r);if(encounterActors.get(r.num)===r)encounterActors.delete(r.num);}
  lastAttackApplied=a.sequence;
  emitReceipt(attackReceipts,a,'cancelled',String(error));
  send({kind:'trial_enemy_attack_skipped',role:CONFIG.role,target:a.target,sequence:a.sequence,reason:String(error)});
  return;
 }finally{encounterReplayCapture=null;}
}
function replayAttacks(list){
 for(const a of list){
  if(a.sequence<=lastAttackApplied)continue;
  if(attackReplayGaveUp){emitReceipt(attackReceipts,a,'rejected','replay retired');continue;}
  try{
   if(a.sequence!==lastAttackApplied+1)throw new Error('native enemy attack sequence has a gap');
   if(a.cancelled===true){
    lastAttackApplied=a.sequence;
    emitReceipt(attackReceipts,a,'cancelled','caster retired');
    continue;
   }
   const spec=allAttackGroups.find(g=>g.offset===a.group);
   const trigger=spec&&((spec.encounter_id||spec.normal_boss_id)?spec.trigger:spec.created);
   if(!spec||trigger.oi!==a.oi||trigger.hfii!==a.hfii)throw new Error('enemy attack template is not source-authorized');
   const enemy=recordFor(a.target);
   if(!enemy){lastAttackApplied=a.sequence;emitReceipt(attackReceipts,a,'cancelled','caster no longer present');send({kind:'trial_enemy_attack_skipped',role:CONFIG.role,target:a.target,sequence:a.sequence,reason:'caster no longer present'});continue;}
   if(spec.encounter_id||spec.normal_boss_id){replayEncounterAttack(a,spec,enemy);continue;}
   const graphic=enemyGraphic(enemy);
   if(!graphic){lastAttackApplied=a.sequence;emitReceipt(attackReceipts,a,'cancelled','enemy graphic unavailable');send({kind:'trial_enemy_attack_skipped',role:CONFIG.role,target:a.target,sequence:a.sequence,reason:'enemy graphic unavailable'});continue;}
   /* The audited groups only READ 782 (both conditions target it) and only WRITE
    * 781/899, so the real graphic is bound to keep the condition state exact while
    * a private 781 copy absorbs the actor writes. */
   let body=attackActors.get(a.target);
   if(!body||!inTable(body)){
    body=spawnTemplate({oi:781,hfii:enemy.p.add(0x10).readU16(),layer:enemy.p.add(0x84).readU32()},
     enemy.p.add(0x4c).readS32(),enemy.p.add(0x54).readS32());hide(body.p);attackActors.set(a.target,body);
   }
   const domain=attackDomain(a.group);
   const bindings=new Map([[781,[body]],[782,[graphic]],[738,[eventRegistrar()]]]);
   for(const row of [CONFIG.body,CONFIG.visual]){
    try{const p=ptr(row.addr);if(p.isNull())continue;const r=record(p);if(r.oi===row.oi)bindings.set(r.oi,[r]);}catch(error){}
   }
   try{
    const table=rh.add(0x1278).readPointer(),cap=rh.add(0x40).readU32(),privateSlots=ownedSlots();
    for(let slot=0;slot<cap&&!bindings.has(748);slot++){
     const p=table.add(slot*8).readPointer();if(p.isNull()||privateSlots.has(slot)||p.add(0x12).readU16()!==748)continue;
     if(p.add(0x7c).readU16()&1)continue;bindings.set(748,[record(p)]);
    }
   }catch(error){}
   try{
    const made=domain.run(bindings,[]);for(const r of made)ownNativeAttack(r);
    if(made.length!==1||made[0].oi!==a.oi)throw new Error('enemy constructor did not create exactly one original projectile');
    position(made[0].p,a.x,a.y);lastAttackApplied=a.sequence;attacksReplayed++;
    emitReceipt(attackReceipts,a,'committed','native attack replayed');
    send({kind:'trial_enemy_attack_replayed',role:CONFIG.role,target:a.target,oi:a.oi,group:a.group,graphic:graphic.num,actor:body.num,
     created:made.map(r=>({oi:r.oi,slot:r.num,generation:r.creation_id})),bound:[...bindings.keys()],domain:domain.summary()});
   }catch(error){
    for(const r of error.created||[])if(inTable(r))ownNativeAttack(r);
    attackReplayGaveUp=true;emitReceipt(attackReceipts,a,'rejected',String(error));
    send({kind:'trial_enemy_attack_failed',role:CONFIG.role,target:a.target,oi:a.oi,group:a.group,error:String(error),
     bound:[...bindings.keys()],graphic:graphic.num,actor:body.num,replay_retired:true});
    cancelled=true;send({kind:'probe_error',role:CONFIG.role,error:'native enemy attack replay failed: '+String(error)});
   }
  }catch(error){
   attackReplayGaveUp=true;emitReceipt(attackReceipts,a,'rejected',String(error));
   send({kind:'trial_enemy_attack_failed',role:CONFIG.role,target:a.target,oi:a.oi,group:a.group,error:String(error),replay_retired:true});
   cancelled=true;send({kind:'probe_error',role:CONFIG.role,error:'native enemy attack replay failed: '+String(error)});
  }
 }
}
function fixed(r){return ((r.creation_id<<16)|(r.num&0xffff))>>>0;}
function unregisterAttack(r){
 attackDomain(CONFIG.npc_attack_cleanup.offset).run(new Map([[899,[r]],[738,[eventRegistrar()]]]),[]);
}
function discardLocalEnemyShots(){
 const owners=new Set(armedRecords().map(fixed)),table=rh.add(0x1278).readPointer(),cap=rh.add(0x40).readU32(),roots=[];
 if(cap>32768)throw new Error('preexisting enemy projectile table bound');
 for(let i=0;i<cap;i++){
  const p=table.add(i*8).readPointer();if(p.isNull()||p.add(0x12).readU16()!==899||(p.add(0x7c).readU16()&1))continue;
  const r=record(p);if(owned.some(o=>o.num===r.num&&o.creation_id===r.creation_id))continue;
  if(owners.has(number(p,4)>>>0))roots.push(r);
 }
 const identities=new Set(roots.map(fixed)),graphics=[];
 for(let i=0;i<cap;i++){
  const p=table.add(i*8).readPointer();if(p.isNull()||p.add(0x12).readU16()!==900||(p.add(0x7c).readU16()&1))continue;
  if(identities.has(number(p,4)>>>0))graphics.push(record(p));
 }
 for(const r of roots){ownNativeAttack(r);unregisterAttack(r);retire(r);}
 for(const r of graphics){ownNativeAttack(r);retire(r);}
 send({kind:'trial_local_enemy_shots_discarded',role:CONFIG.role,roots:roots.length,graphics:graphics.length});
}
function observeOriginalPlayer(){
 if(!CONFIG.enemy_attack_replay)return;
 const config=CONFIG.player_combat_observer,v=ptr(config.variables.addr),p=ptr(config.platform.addr);
 if(!valid(v,config.variables)||!valid(p,config.platform))throw new Error('original player combat observer expired');
 const offset=p.add(0x80).readU32();if(offset<0x88||offset+0x6c>p.add(4).readU32())throw new Error('original player flags bound');
 const hp=originalPlayerHp(),action=number(v,13),bound=!!(p.add(offset+0x68).readU32()&(1<<17));
 if(!lastCombatState||hp!==lastCombatState.hp||action!==lastCombatState.action||bound!==lastCombatState.bound){
  const state={hp,action,bound};
  const impacted=lastCombatState&&(state.hp<lastCombatState.hp||state.bound&&!lastCombatState.bound);
  send({kind:impacted?'trial_original_player_impacted':'trial_original_player_state',role:CONFIG.role,...state,enemy_replays:attacksReplayed});
  lastCombatState=state;
 }
}
function rememberHealth(r){if(!healthBackups.has(r.num+':'+r.creation_id))healthBackups.set(r.num+':'+r.creation_id,{r,hp:combatHP(r)});}
function retire(r){if(inTable(r)&&!r.queued){reinsert(r);destroy(r.p,0,0);r.queued=true;}}
function maskNPC(){
 /* The client's own NPCs must not keep their own combat initiative: every shot
  * they fire is world state the host never ordered, so they stay masked by
  * default. That also means the client's enemies cannot damage the second
  * player at all, which is why the shared phase needs CONFIG.client_npc_attacks
  * to opt back in: the enemy side of the fight then stays local (it hits the
  * client's own original 122 body) while enemy HP stays host-owned. */
 if(CONFIG.role!=='client'||npcMasked||CONFIG.client_npc_attacks)return;
 npcMasked=true;
 for(const g of CONFIG.npc_attack_groups){const p=program.add(g.offset+4),value=p.readU16();masked.push({p,value,source:g.source_group});p.writeU16(value|0x4000);
  if(CONFIG.enemy_attack_replay){
   const never=program.add(CONFIG.attack_never_condition);
   if(never.readU16()!==16||never.add(2).readS16()!==-1||never.add(4).readS16()!==-42)throw new Error('original Never condition differs');
   const c=g.conditions[0],at=program.add(c.offset);conditionBackups.push({p:at,raw:at.readByteArray(16)});
   at.writeByteArray(never.readByteArray(16));at.writeU16(c.size);
  }
 }
}
function maskWorldFacts(){
 /* Chests are per-player: the client opens its own containers and keeps its own
  * loot, so its world-unique grant groups are NOT masked. Only the story switch
  * bank is host-mirrored (switchFacts). A guard is present only if a future
  * shared-chest mode rebuilds it; absent means nothing to mask. */
 if(CONFIG.role!=='client'||!CONFIG.world_facts||worldFactsMasked)return;
 const guard=CONFIG.world_fact_guard;
 if(!guard||!Array.isArray(guard.groups)||!guard.groups.length)return;
 for(const g of guard.groups){const p=program.add(g.offset+4),value=p.readU16();masked.push({p,value,source:'world_unique:'+g.source_group});p.writeU16(value|0x4000);}
 worldFactsMasked=true;
 send({kind:'trial_world_fact_guard_ready',role:CONFIG.role,groups:guard.groups.map(g=>g.source_group)});
}
function maskDeathSideEffects(){
 if(!allowDeath||deathMasked)return;deathMasked=true;
 // Keep the original drop and tree-blood pair enabled on both peers.
 // The local death event grants G61 and consumes the enemy's AV16. Mirroring
 // AV7 again does not refill AV16. Boss outcomes have separate encounter masks.
 // Only absorption needs the request/commit guard here.
 const grants=new Set(CONFIG.death_config.absorption_grant_groups||[]);
 const groups=CONFIG.death_config.absorption_groups.filter(g=>!(absorption&&grants.has(g.source_group)));
 for(const g of groups){const p=program.add(g.offset+4),value=p.readU16();masked.push({p,value,source:g.source_group});p.writeU16(value|0x4000);}
 rewardBaseline=globals()(61);
 send({kind:'trial_death_guard_ready',role:CONFIG.role,blocked_groups:groups.map(g=>g.source_group),reward_baseline:rewardBaseline,absorption_enabled:!!absorption});
}
let maskJournalKey='',maskJournalVersion=0,maskJournalSig='';
function publishMaskJournal(){
 /* Cumulative snapshot of every leaked-on-crash disable: the 0x4000 mask bits and
  * the original Never-condition rewrites. Offsets are program-relative so the
  * coordinator can prove addresses against the live program base before any
  * startup restore. Deduped by content; only sends when the set changes. */
 const sig=masked.length+':'+conditionBackups.length+':'+maskJournalVersion;
 if(sig===maskJournalSig)return;
 maskJournalSig=sig;
 const snapshot={masks:masked.map(m=>({offset:m.p.sub(program).toInt32()-4,value:m.value,source:m.source===undefined?null:m.source})),
  conditions:conditionBackups.map(c=>({offset:c.p.sub(program).toInt32(),raw:Array.from(new Uint8Array(c.raw))}))};
 const key=JSON.stringify(snapshot);if(key===maskJournalKey)return;maskJournalKey=key;
 send({kind:'mask_journal',role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource,dat:CONFIG.dat_sha256,program:CONFIG.program,snapshot});
}
function noteLethalDeath(r){
 if(!r||!r.id||!lethalFor(r)||deathObserved.has(r.id))return;
 deathObserved.add(r.id);
 try{
  const hp=inTable(r)?combatHP(r):0,offset=inTable(r)?r.p.add(0x80).readU32():0;
  const flags=inTable(r)&&offset>=0x88&&offset+0x6c<=r.p.add(4).readU32()?r.p.add(offset+0x68).readU32():0;
  send({kind:'trial_death_observed',role:CONFIG.role,target:r.id,hp,flags,tree_blood:globals()(61),source_bound:!!r.spawn});
 }catch(error){}
}
function observeDeath(){
 if(!targets)return;
 const g=globals();
 for(const r of armedRecords()){
  if(!lethalFor(r))continue;
  const hp=combatHP(r),offset=r.p.add(0x80).readU32(),flags=r.p.add(offset+0x68).readU32();
  if(hp<=0&&!deathObserved.has(r.id)){deathObserved.add(r.id);send({kind:'trial_death_observed',role:CONFIG.role,target:r.id,hp,flags,tree_blood:g(61),source_bound:!!r.spawn});}
  if(hp<=0&&(flags&16)&&!corpseObserved.has(r.id)){corpseObserved.add(r.id);send({kind:'trial_corpse_observed',role:CONFIG.role,target:r.id,hp,flags,state:number(r.p,2),tree_blood:g(61),reward_delta:rewardBaseline===null?null:g(61)-rewardBaseline});}
 }
}
function activate(){
 if(!targetsPending)return;
 /* Arm only source-authorized families; observation of another family never
  * implicitly promotes it to shared combat or lethal settlement. */
 const ready=targetsPending.filter(id=>{const r=recordFor(id);return r&&coopFor(r)&&combatHP(r)>0;});
 if(!ready.length){send({kind:'trial_targets_rejected',role:CONFIG.role,targets:targetsPending,reason:'family is not authorized for shared combat'});targetsPending=null;return;}
 const dynamicLethal=[...encounterById.values()].some(p=>p.native_plan.lethal_ois.length>0)||(typeof waveSpawners!=='undefined'&&waveSpawners.length>0)||(typeof normalBosses!=='undefined'&&normalBosses.length>0);
 if(!targets){targets=new Set();authority=CONFIG.role==='host'?new RoleTrialCore.EncounterAuthority(allowDeath||dynamicLethal,typeof enemyHpScale!=='undefined'?enemyHpScale:2):null;if(authority)authority.ack=CONFIG.initial_hit_ack||0;}
 for(const id of ready){targets.add(id);if(authority)authority.arm(id);}
 const skipped=targetsPending.filter(id=>!ready.includes(id));
 targetsPending=null;
 for(const id of ready)rememberHealth(recordFor(id));
 maskNPC();maskWorldFacts();maskDeathSideEffects();
 if(CONFIG.enemy_attack_replay&&CONFIG.role==='client')discardLocalEnemyShots();
 send({kind:'trial_shared_started',role:CONFIG.role,targets:ready,skipped,
  hp:ready.map(id=>combatHP(recordFor(id))),npc_groups_disabled:masked.length,minimum_hp:ready.map(id=>lethalFor(recordFor(id))?0:1)});
}
function updateGuide(){
 if(!guide)return;
 if(!peerVisible||!peer||peer.resource!==CONFIG.frame_resource||!peer.pose){
  try{guide.hide();}catch(ignored){}
  return;
 }
 try{
  const local=pose(ptr(CONFIG.body.addr));
  if(!Number.isFinite(peer.pose.x)||!Number.isFinite(peer.pose.y)||
     !Number.isFinite(local.x)||!Number.isFinite(local.y)){
   guide.hide();
   if(!guideWarned){guideWarned=true;send({kind:'trial_guide_error',role:CONFIG.role,error:'non-finite pose',peer:peer&&peer.pose,local});}
   return;
  }
  /* Keys must match create({target:'peer',focus:'local'}), not the argument labels. */
  guide.draw({peer:peer.pose,local});
 }catch(error){
  try{guide.hide();}catch(ignored){}
  if(!guideWarned){guideWarned=true;send({kind:'trial_guide_error',role:CONFIG.role,error:String(error)});}
 }
}
function applyWorldSnapshot(snapshot){
 try{
  const entities=snapshot.entities;if(!Array.isArray(entities)||entities.length>MAX_SNAPSHOT_ENTITIES)throw new Error('snapshot entities differ');
  const bindings=[],missing=[],deferredRows=[],seen=new Set();
  /* Bind and validate the complete set before the first native write. */
  for(const row of entities){
   if(!row||typeof row.id!=='string'||seen.has(row.id)||!Number.isFinite(row.hp)||row.hp<0)throw new Error('invalid snapshot entity');
   seen.add(row.id);const r=recordFor(row.id);
   if(!Number.isInteger(row.x)||!Number.isInteger(row.y)||!Number.isInteger(row.phase)||row.phase<0||row.phase>0x7fffffff)throw new Error('invalid snapshot pose/phase');
   if(row.dead!==undefined){
    if(typeof row.dead!=='boolean'||typeof row.corpse!=='boolean'||typeof row.absorbed!=='boolean'||row.dead!==(row.hp<=0)||row.corpse&&!row.dead||row.absorbed&&!row.corpse)throw new Error('invalid snapshot lifecycle');
    if((row.corpse||row.absorbed)&&!enemyLifecycle)throw new Error('lifecycle restore is not enabled');
   }
   if(!r){
    const staticMarker=(typeof markerById!=='undefined'&&markerById&&markerById.has(row.id))||(Array.isArray(CONFIG&&CONFIG.boss_markers)&&CONFIG.boss_markers.some(m=>m.id===row.id));
    if(staticMarker){
     // Regular 敵生成 mobs respawn natively on room/map re-entry; never arm a
     // deferred hp=0 landmine that would insta-kill the next fresh spawn.
     if(typeof regularEnemySyncEnabled==='function'&&regularEnemySyncEnabled()&&row.hp<=0&&!row.id.startsWith('boss:')&&!row.id.startsWith('static:'))continue;
     deferredRows.push({...row});continue;
    }
    if(typeof row.id==='string'&&row.id.startsWith('dynamic:boss:'))continue;
    missing.push(row.id);continue;
   }
   if(!coopFor(r))continue; // observed-only family, not a shared combat entity
   // Every destination is checked before the first entity changes. A malformed
   // later row must not leave earlier enemies with partially applied HP/poses.
   numericCell(valueCell(r.p,7));numericCell(valueCell(r.p,2));
   if(row.hp<=0&&!lethalFor(r))throw new Error('family is not authorized for lethal restore');
   bindings.push({row,r});
  }
  if(missing.length){send({kind:'trial_snapshot_failed',role:CONFIG.role,generation:snapshot.generation,missing,checksum:snapshot.checksum});return false;}
  if(!Array.isArray(snapshot.attacks)||snapshot.attacks.length)throw new Error('only an explicitly empty, cancelled attack snapshot is currently supported');
  if(typeof deferredSnapshotEntities!=='undefined'){
   deferredSnapshotEntities.clear();
   for(const d of deferredRows)deferredSnapshotEntities.set(d.id,d);
  }
  const bound=[];
  for(const {row,r}of bindings){
   setHP(r,row.hp);
   position(r.p,row.x,row.y);setNumber(r.p,2,row.phase);
   if(enemyLifecycle&&row.dead!==undefined){
    const offset=r.p.add(0x80).readU32();if(offset<0x88||offset+0x6c>r.p.add(4).readU32())throw new Error('snapshot lifecycle layout differs');
    const flagCell=r.p.add(offset+0x68),timer=ensureValueCell(r.p,43),key=r.num+':'+r.creation_id;
    if(!lifecycleBackups.has(key))lifecycleBackups.set(key,{r,flags:flagCell.readU32(),absorbed:numericCell(timer)});
    // JS bitwise results are signed; bosses use flag31. Frida writeU32
    // rejects the negative result unless it is converted back to uint32.
    flagCell.writeU32(((flagCell.readU32()&~16)|(row.corpse?16:0))>>>0);numericCell(timer);timer.writeU32(0);timer.add(8).writeS32(row.absorbed?1:0);
   }
   bound.push({id:row.id,slot:r.num,creation_id:r.creation_id});
  }
  if(CONFIG.enemy_attack_replay&&CONFIG.role==='host')discardLocalEnemyShots();
  if(CONFIG.enemy_attack_replay)for(const r of owned.filter(r=>(r.oi===899||r.oi===900)&&inTable(r)&&!r.queued))retire(r);
  retireEncounterAttacks();
  const committed=(snapshot.receipts||[]).filter(r=>r.outcome==='committed');
  operationJournal.applySnapshot('snapshot:'+snapshot.generation+':'+snapshot.checksum,snapshot.checksum,committed);
  for(const rows of [reconciledHits,reconciledAttacks])for(const row of rows){
   const saved=operationJournal.rows.get(RoleTrialCore.identity(row));if(saved){row.outcome=saved.outcome;row.receipt=saved.receipt;row.reason=saved.reason;row.snapshot_id=saved.snapshot_id;}
  }
  attackSnapshotRequired=false;
  snapshotApplied={session_id:snapshot.session_id,host_epoch:snapshot.host_epoch,client_epoch:snapshot.client_epoch,checksum:snapshot.checksum,world_revision:snapshot.world_revision,generation:snapshot.generation,resource:snapshot.resource,population_epoch:snapshot.population_epoch};
  send({kind:'trial_snapshot_applied',role:CONFIG.role,...snapshotApplied,bound});
  return true;
 }catch(error){
  send({kind:'trial_snapshot_failed',role:CONFIG.role,generation:snapshot.generation,error:String(error),checksum:snapshot.checksum});
  return false;
 }
}
function dropRemotePresentation(){
 if(typeof releaseBossPlayerDownPolicy==='function')releaseBossPlayerDownPolicy();
 if(typeof releaseLeaveRoomJumpSeals==='function')releaseLeaveRoomJumpSeals();
 if(typeof releaseRegularEnemySeals==='function')releaseRegularEnemySeals();
 if(typeof releaseNormalBossVisualPoses==='function')releaseNormalBossVisualPoses();
 if(typeof releaseEncounterBossPoses==='function')releaseEncounterBossPoses();
 if(typeof releaseCompanionPoses==='function')releaseCompanionPoses();
 if(typeof retireAllClientWaveEnemies==='function')retireAllClientWaveEnemies(true);
 if(typeof retireAllClientNormalBosses==='function')retireAllClientNormalBosses(true);
 for(const r of remoteEffects.values())retire(r);remoteEffects.clear();if(typeof consumedRemoteOrbs!=='undefined')consumedRemoteOrbs.clear();if(typeof lightOrbSync!=='undefined')lightOrbSync.clearRemote();
 for(const r of remoteWeapons.values())retire(r);remoteWeapons.clear();
 for(const r of remoteBars.values())retire(r);remoteBars.clear();
 for(const b of barOriginals.values())if(b.visible&&inTable(b.p))show(b.p);barOriginals.clear();barsHidden=false;
 if(ghost){retire(ghost);ghost=null;}
 if(guide)guide.hide();
 if(dualTarget)dualTarget.pause();
 if(worldInterest)worldInterest.pause();
 if(typeof deferredSnapshotEntities!=='undefined')deferredSnapshotEntities.clear();
 targets=null;targetsPending=null;authority=null;
}
function applyDeferredSnapshots(){
 if(typeof deferredSnapshotEntities==='undefined'||!deferredSnapshotEntities.size)return;
 for(const [id,row]of [...deferredSnapshotEntities]){
  const r=recordFor(id);if(!r)continue;
  deferredSnapshotEntities.delete(id);
  if(!coopFor(r)||(row.hp<=0&&!lethalFor(r)))continue;
  try{
   rememberHealth(r);setHP(r,row.hp);position(r.p,row.x,row.y);setNumber(r.p,2,row.phase);
   if(enemyLifecycle&&row.dead!==undefined){
    const offset=r.p.add(0x80).readU32();
    if(offset>=0x88&&offset+0x6c<=r.p.add(4).readU32()){
     const flagCell=r.p.add(offset+0x68),timer=ensureValueCell(r.p,43),key=r.num+':'+r.creation_id;
     if(!lifecycleBackups.has(key))lifecycleBackups.set(key,{r,flags:flagCell.readU32(),absorbed:numericCell(timer)});
     flagCell.writeU32(((flagCell.readU32()&~16)|(row.corpse?16:0))>>>0);numericCell(timer);timer.writeU32(0);timer.add(8).writeS32(row.absorbed?1:0);
    }
   }
  }catch(error){}
 }
}
function regularEnemySyncEnabled(){
 return Boolean(!hostAttack&&typeof regularSpawnGroups!=='undefined'&&regularSpawnGroups.length>0&&typeof regularRoomWipeGroups!=='undefined'&&regularRoomWipeGroups.length>0);
}
function destroyNativeActor(r){
 if(!r||r.queued||!inTable(r)||(r.p.add(0x7c).readU16()&1))return;
 if(typeof retiredNativeKeys!=='undefined')retiredNativeKeys.add(r.num+':'+r.creation_id);
 if(r.hidden&&r.oil)reinsert(r);
 destroy(r.p,0,0);r.queued=true;
}
function armRegularTarget(r){
 if(!r||r.spawn||!combatOpen||hostAttack||!regularEnemySyncEnabled()||!coopFor(r))return;
 if(!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1))return;
 let hp=0;try{hp=combatHP(r);}catch(error){return;}
 if(hp<=0)return;
 ensureWaveCombatTargets();
 if(!targets.has(r.id)){
  targets.add(r.id);
  if(authority)authority.arm(r.id);
 }
 if(typeof rememberHealth==='function')rememberHealth(r);
}
function resolveRegularSourceRoot(id,r){
 if(r&&r._regRoot&&!r._regRoot.queued&&inTable(r._regRoot)&&!(r._regRoot.p.add(0x7c).readU16()&1)){
  return {root:r._regRoot,sourceGroup:r._regRootGroup||0};
 }
 if(typeof markerById==='undefined'||!markerById)return {root:r,sourceGroup:0};
 const mk=markerById.get(id);
 if(!mk)return {root:r,sourceGroup:0};
 const rootOi=Number.isInteger(mk.source_root_oi)?mk.source_root_oi:r.oi;
 const defaultSpec=regularSpawnGroupsByPair.get(mk.oi+':'+rootOi)||null;
 const defaultGroup=defaultSpec?defaultSpec.source_group:0;
 if(enemyProvenance){
  let prov=enemyProvenance.registry.get(r);
  let hops=0;
  while(prov&&prov.parent_key&&++hops<=16){
   const par=enemyProvenance.registry.rows.get(prov.parent_key);
   if(!par)break;
   prov=par;
  }
  if(prov&&prov.depth===0&&inTable(prov)&&!(prov.p.add(0x7c).readU16()&1)){
   const sg=Number.isInteger(prov.source_group)?prov.source_group:defaultGroup;
   r._regRoot=prov;r._regRootGroup=sg;
   return {root:prov,sourceGroup:sg};
  }
 }
 if(rootOi===r.oi){r._regRoot=r;r._regRootGroup=defaultGroup;return {root:r,sourceGroup:defaultGroup};}
 const linkKey=safeNumber(r.p,4)>>>0;
 if(linkKey){
  for(const cand of findLiveObjectsByOi(rootOi)){
   if((safeNumber(cand.p,4)>>>0)===linkKey||fixed(cand)===linkKey){
    const prov=enemyProvenance?enemyProvenance.registry.get(cand):null;
    const sg=prov&&Number.isInteger(prov.source_group)?prov.source_group:defaultGroup;
    r._regRoot=cand;r._regRootGroup=sg;
    return {root:cand,sourceGroup:sg};
   }
  }
 }
 return {root:null,sourceGroup:defaultGroup};
}
function captureRegularRootSync(r){
 if(CONFIG.role!=='host'||!r||r.spawn)return null;
 const {root,sourceGroup}=resolveRegularSourceRoot(r.id,r);
 const target=(root&&inTable(root)&&!root.queued&&!(root.p.add(0x7c).readU16()&1))?root:r;
 if(!inTable(target)||target.queued)return null;
 const x=target.p.add(0x4c).readS32(),y=target.p.add(0x54).readS32();
 if(x<-4096||x>CONFIG.width+4096||y<-4096||y>CONFIG.height+4096)return null;
 let dir=0;
 try{if(target.p.add(4).readU32()>=0xf0){const d=target.p.add(0xec).readS32();if(Number.isInteger(d)&&d>=0&&d<=31)dir=d;}}catch(error){}
 return {x,y,dir,group:Number.isInteger(sourceGroup)&&sourceGroup>=0?sourceGroup:0};
}
function findRegularVisualCompanion(root,r){
 if(!root||!inTable(root)||root.queued||(root.p.add(0x7c).readU16()&1))return null;
 const visOi=typeof regularVisualByRoot!=='undefined'?regularVisualByRoot[String(root.oi)]:undefined;
 if(!Number.isInteger(visOi))return null;
 if(r&&r.oi===visOi&&inTable(r)&&!r.queued&&!(r.p.add(0x7c).readU16()&1))return r;
 if(root.oi===visOi)return root;
 if(root._regVisual&&root._regVisual.oi===visOi&&!root._regVisual.queued&&inTable(root._regVisual)&&!(root._regVisual.p.add(0x7c).readU16()&1))return root._regVisual;
 const rootFixed=fixed(root),rootLink=safeNumber(root.p,4)>>>0;
 for(const cand of findLiveObjectsByOi(visOi)){
  const av4=safeNumber(cand.p,4)>>>0;
  if(av4&&(av4===rootFixed||(rootLink&&av4===rootLink))){root._regVisual=cand;return cand;}
 }
 if(enemyProvenance){
  const rootKey=root.num+':'+root.creation_id;
  for(const row of enemyProvenance.registry.rows.values()){
   if(row.oi!==visOi||!inTable(row)||(row.p.add(0x7c).readU16()&1))continue;
   let cur=row,hops=0;
   while(cur&&cur.parent_key&&++hops<=16){
    if(cur.parent_key===rootKey){root._regVisual=row;return row;}
    cur=enemyProvenance.registry.rows.get(cur.parent_key);
   }
  }
 }
 return null;
}
function captureRegularVisualPose(r){
 if(CONFIG.role!=='host'||!r||r.spawn)return null;
 const {root}=resolveRegularSourceRoot(r.id,r);
 const vis=findRegularVisualCompanion(root||r,r);
 if(!vis)return null;
 try{const vp=pose(vis.p);RoleTrialCore.pose(vp,CONFIG);return vp;}catch(error){return null;}
}
function findRegularCompanionByOi(root,r,oi){
 if(!Number.isInteger(oi))return null;
 if(root&&root.oi===oi&&inTable(root)&&!root.queued&&!(root.p.add(0x7c).readU16()&1))return root;
 if(r&&r.oi===oi&&inTable(r)&&!r.queued&&!(r.p.add(0x7c).readU16()&1))return r;
 const anchor=(root&&inTable(root)&&!root.queued)?root:r;
 if(!anchor||!inTable(anchor))return null;
 const rootFixed=fixed(anchor),rootLink=safeNumber(anchor.p,4)>>>0;
 for(const cand of findLiveObjectsByOi(oi)){
  const av4=safeNumber(cand.p,4)>>>0;
  if(av4&&(av4===rootFixed||(rootLink&&av4===rootLink)))return cand;
 }
 if(enemyProvenance){
  const rootKey=anchor.num+':'+anchor.creation_id;
  for(const row of enemyProvenance.registry.rows.values()){
   if(row.oi!==oi||!inTable(row)||(row.p.add(0x7c).readU16()&1))continue;
   let cur=row,hops=0;
   while(cur&&cur.parent_key&&++hops<=16){
    if(cur.parent_key===rootKey)return row;
    cur=enemyProvenance.registry.rows.get(cur.parent_key);
   }
  }
 }
 return null;
}
function captureRegularHitboxes(r){
 if(CONFIG.role!=='host'||!r||r.spawn)return null;
 const {root}=resolveRegularSourceRoot(r.id,r);
 const anchor=(root&&inTable(root)&&!root.queued&&!(root.p.add(0x7c).readU16()&1))?root:r;
 if(!anchor||!inTable(anchor))return null;
 const hbMap=typeof regularHitboxesByRoot!=='undefined'&&regularHitboxesByRoot?regularHitboxesByRoot:{};
 const hbOis=hbMap[String(anchor.oi)]||hbMap[String(r.oi)];
 if(!Array.isArray(hbOis)||!hbOis.length)return null;
 const out=[];
 for(let i=0;i<hbOis.length&&out.length<4;i++){
  const oi=hbOis[i];
  const hb=findRegularCompanionByOi(anchor,r,oi);
  if(!hb)continue;
  try{
   const p=hb.p;
   const x=p.add(0x4c).readS32(),y=p.add(0x54).readS32();
   if(x<-4096||x>CONFIG.width+4096||y<-4096||y>CONFIG.height+4096)continue;
   let dir=0;
   if(p.add(4).readU32()>=0xf0){const d=p.add(0xec).readS32();if(Number.isInteger(d)&&d>=0&&d<=31)dir=d;}
   let anim=-1,frame=-1;
   const aOff=p.add(0xb8).readU32(),size=p.add(4).readU32();
   if(aOff>=0x130&&aOff+0x50<=size){
    const a=p.add(aOff),ca=a.add(0x10).readS32(),cf=a.add(0x44).readS32();
    if(Number.isInteger(ca)&&ca>=0&&ca<=4095)anim=ca;
    if(Number.isInteger(cf)&&cf>=0&&cf<=65535)frame=cf;
   }
   const active=!getFlagBit(p,1);
   let dmg=safeNumber(p,8),poise=safeNumber(p,15);
   if(!Number.isFinite(dmg)||dmg<-100000||dmg>100000)dmg=0;
   if(!Number.isFinite(poise)||poise<-100000||poise>100000)poise=0;
   out.push({oi,x,y,dir,active,anim,frame,dmg,poise});
  }catch(error){}
 }
 return out.length?out:null;
}
function syncRegularAvPos(rec,x,y){
 if(!rec||!inTable(rec)||rec.queued)return;
 const avMap=typeof regularAvPosByRoot!=='undefined'&&regularAvPosByRoot?regularAvPosByRoot:{};
 const pair=avMap[String(rec.oi)];
 if(!Array.isArray(pair)||pair.length!==2)return;
 try{setWaveAV(rec.p,pair[0],x);setWaveAV(rec.p,pair[1],y);}catch(error){}
}
function applyRegularHitboxes(root,r,hitboxes,vis,fromPacket){
 if(!Array.isArray(hitboxes)||!hitboxes.length)return;
 for(const hb of hitboxes){
  const rec=findRegularCompanionByOi(root,r,hb.oi);
  if(!rec)continue;
  try{
   const p=rec.p;
   position(p,hb.x,hb.y);
   syncRegularAvPos(rec,hb.x,hb.y);
   if(p.add(4).readU32()>=0xf0)p.add(0xec).writeS32(hb.dir);
   if(hb.anim>=0&&hb.frame>=0&&(!vis||rec!==vis)){
    const aOff=p.add(0xb8).readU32(),size=p.add(4).readU32();
    if(aOff>=0x130&&aOff+0x50<=size){
     const a=p.add(aOff),curAnim=a.add(0x10).readS32(),curDir=a.add(0x18).readS32(),curFrame=a.add(0x44).readS32();
     if(curAnim!==hb.anim||curDir!==hb.dir||(fromPacket&&Math.abs(curFrame-hb.frame)>2)){
      a.writeS32(hb.anim+1);a.add(4).writeS32(hb.dir+1);a.add(0x4c).writeS32(hb.frame+1);a.add(0xc).writeS32(0);
      animate(p,0);
      a.add(0x4c).writeS32(0);a.add(0xc).writeS32(0);
     }
    }
   }
   setFlagBit(p,1,!hb.active);
   if(hb.active){
    setFlagBit(p,17,false);
    if(hb.dmg>0)setWaveAV(p,8,hb.dmg);
    if(hb.poise>0)setWaveAV(p,15,hb.poise);
   }
   if(typeof flushActiveSprite==='function')flushActiveSprite(p);
  }catch(error){}
 }
}
function releaseRegularVisualPoses(){
 if(typeof regularVisualMirrored==='undefined')return;
 for(const vis of regularVisualMirrored.values())if(typeof releaseCompanionPose==='function')releaseCompanionPose(vis);
 regularVisualMirrored.clear();
}
function applyRegularVisualPose(vis,vp,fromPacket){
 if(!vis||!inTable(vis)||vis.queued||(vis.p.add(0x7c).readU16()&1))return;
 const offset=vis.p.add(0xb8).readU32(),size=vis.p.add(4).readU32();
 if(offset<0x130||offset+0x50>size)return;
 const a=vis.p.add(offset);
 const curAnim=a.add(0x10).readS32(),curDir=a.add(0x18).readS32(),curFrame=a.add(0x44).readS32();
 const animDiff=curAnim!==vp.animation||curDir!==vp.direction;
 const frameDiff=Boolean(fromPacket&&Math.abs(curFrame-vp.frame)>2);
 if(animDiff||frameDiff){
  a.writeS32(vp.animation+1);a.add(4).writeS32(vp.direction+1);a.add(0x4c).writeS32(vp.frame+1);a.add(0xc).writeS32(0);
  vis.p.add(0xec).writeS32(vp.direction);vis.p.add(0xe0).writeFloat(vp.scale_x);vis.p.add(0xe4).writeFloat(vp.scale_y);vis.p.add(0xe8).writeFloat(vp.angle);
  animate(vis.p,0);
  // Release frame-force immediately so native frame progression and frame-triggered attacks run smoothly.
  a.add(0x4c).writeS32(0);a.add(0xc).writeS32(0);
 }else{
  a.writeS32(vp.animation+1);a.add(4).writeS32(vp.direction+1);a.add(0x4c).writeS32(0);a.add(0xc).writeS32(0);
  vis.p.add(0xec).writeS32(vp.direction);vis.p.add(0xe0).writeFloat(vp.scale_x);vis.p.add(0xe4).writeFloat(vp.scale_y);vis.p.add(0xe8).writeFloat(vp.angle);
 }
 position(vis.p,vp.x,vp.y);
 if(typeof flushActiveSprite==='function')flushActiveSprite(vis.p);
 if(typeof regularVisualMirrored!=='undefined')regularVisualMirrored.set(vis.num+':'+vis.creation_id,vis);
}
function stepClientRegularPoses(fromPacket=false){
 if(CONFIG.role!=='client'||!combatOpen||rescuePreludeLive||hostAttack||!peer||peer.resource!==CONFIG.frame_resource||!Array.isArray(peer.enemies)){
  releaseRegularVisualPoses();return;
 }
 const activeVisKeys=new Set();
 for(const state of peer.enemies){
  if(!state||state.spawn||!markerById.has(state.id))continue;
  const r=recordFor(state.id);
  if(!r)continue;
  let liveHp=0;try{liveHp=combatHP(r);}catch(error){liveHp=0;}
  if(state.hp<=0||liveHp<=0)continue;
  position(r.p,state.x,state.y);
  if(typeof flushActiveSprite==='function')flushActiveSprite(r.p);
  const {root}=resolveRegularSourceRoot(state.id,r);
  const dir=state.visual_pose?state.visual_pose.direction:(state.root_sync?state.root_sync.dir:null);
  let vis=null;
  if(root&&inTable(root)&&!root.queued&&!(root.p.add(0x7c).readU16()&1)){
   if(state.root_sync&&root!==r){
    position(root.p,state.root_sync.x,state.root_sync.y);
    syncRegularAvPos(root,state.root_sync.x,state.root_sync.y);
   }else if(state.root_sync){
    syncRegularAvPos(root,state.root_sync.x,state.root_sync.y);
   }
   if(Number.isInteger(dir)&&root.p.add(4).readU32()>=0xf0)root.p.add(0xec).writeS32(dir);
   if(Number.isInteger(dir)&&r.p.add(4).readU32()>=0xf0)r.p.add(0xec).writeS32(dir);
   if(typeof flushActiveSprite==='function')flushActiveSprite(root.p);
   if(state.visual_pose){
    vis=findRegularVisualCompanion(root,r);
    if(vis){
     try{applyRegularVisualPose(vis,state.visual_pose,fromPacket);activeVisKeys.add(vis.num+':'+vis.creation_id);}catch(error){}
    }
    const compOis=regularFamilyCompanions[String(root.oi)]||[];
    if(compOis.length&&Number.isInteger(dir)){
     const rootFixed=fixed(root),rootLink=safeNumber(root.p,4)>>>0;
     for(const oi of compOis){
      if(vis&&oi===vis.oi)continue;
      if(oi===r.oi||oi===root.oi)continue;
      for(const cand of findLiveObjectsByOi(oi)){
       const av4=safeNumber(cand.p,4)>>>0;
       if(av4&&(av4===rootFixed||(rootLink&&av4===rootLink))&&cand.p.add(4).readU32()>=0xf0)cand.p.add(0xec).writeS32(dir);
      }
     }
    }
   }
   if(Array.isArray(state.reg_hitboxes))applyRegularHitboxes(root,r,state.reg_hitboxes,vis,fromPacket);
  }else if(Array.isArray(state.reg_hitboxes)){
   applyRegularHitboxes(r,r,state.reg_hitboxes,null,fromPacket);
  }
 }
 if(typeof regularVisualMirrored!=='undefined'){
  for(const [k,vis]of regularVisualMirrored){
   if(!activeVisKeys.has(k)){if(typeof releaseCompanionPose==='function')releaseCompanionPose(vis);regularVisualMirrored.delete(k);}
  }
 }
}
function releaseRegularEnemySeals(){
 releaseRegularVisualPoses();
 for(const seal of regularSeals.splice(0))unsealDynamicGroup(seal);
 clientRegularPending.clear();
 clientRegularMissing.clear();
 clientRegularOrphanTicks.clear();
 if(typeof retiredNativeKeys!=='undefined')retiredNativeKeys.clear();
 lastHostCam=null;lastPeerCam=null;
}
function syncRegularEnemySeals(){
 const sameMapPeer=Boolean(peerVisible&&(!peer||peer.resource===CONFIG.frame_resource));
 const wantSeals=CONFIG.role==='client'?sameMapPeer:(combatOpen&&sameMapPeer);
 if(!regularEnemySyncEnabled()||!wantSeals||closing){releaseRegularEnemySeals();return;}
 if(regularSeals.length)return;
 for(const spec of regularRoomWipeGroups){
  const seal=sealDynamicGroup(spec,'regular-room-wipe:'+spec.source_group);
  if(seal)regularSeals.push(seal);
 }
 if(CONFIG.role==='client'){
  for(const spec of regularSpawnGroups){
   const seal=sealDynamicGroup(spec,'regular-client-spawn:'+spec.source_group);
   if(seal)regularSeals.push(seal);
  }
  for(const spec of regularSpawnResetGroups){
   const seal=sealDynamicGroup(spec,'regular-client-spawn-reset:'+spec.source_group);
   if(seal)regularSeals.push(seal);
  }
 }
}
function retireRegularEnemyInstance(root,hpRecord,markerId){
 const toDestroy=new Map();
 const addActor=a=>{
  if(!a||a.queued||!inTable(a)||(a.p.add(0x7c).readU16()&1))return;
  const k=a.num+':'+a.creation_id;
  if(!toDestroy.has(k))toDestroy.set(k,a);
 };
 if(root&&inTable(root)&&!root.queued){
  const rootKey=root.num+':'+root.creation_id;
  if(enemyProvenance){
   for(const row of enemyProvenance.registry.rows.values()){
    if(!inTable(row)||(row.p.add(0x7c).readU16()&1))continue;
    let cur=row,hops=0;
    while(cur&&cur.parent_key&&++hops<=16){
     if(cur.parent_key===rootKey){addActor(row);break;}
     cur=enemyProvenance.registry.rows.get(cur.parent_key);
    }
   }
  }
  const compOis=regularFamilyCompanions[String(root.oi)]||[];
  if(compOis.length){
   const rootFixed=fixed(root),rootLink=safeNumber(root.p,4)>>>0;
   for(const oi of compOis){
    for(const cand of findLiveObjectsByOi(oi)){
     const av4=safeNumber(cand.p,4)>>>0;
     if(av4&&(av4===rootFixed||(rootLink&&av4===rootLink)))addActor(cand);
    }
   }
  }
 }
 if(hpRecord)addActor(hpRecord);
 if(root)addActor(root);
 for(const a of toDestroy.values()){
  if(enemies.get(a.num)===a||(enemies.has(a.num)&&enemies.get(a.num).creation_id===a.creation_id))enemies.delete(a.num);
 }
 if(hpRecord&&enemies.get(hpRecord.num)===hpRecord)enemies.delete(hpRecord.num);
 for(const a of toDestroy.values())destroyNativeActor(a);
 if(markerId)clientRegularMissing.delete(markerId);
}
function resetAllHostRegularEnemies(){
 if(CONFIG.role!=='host'||!regularEnemySyncEnabled())return;
 const handledRoots=new Set();
 for(const r of [...enemies.values()]){
  if(r.spawn||!markerById.has(r.id))continue;
  const {root}=resolveRegularSourceRoot(r.id,r);
  if(root)handledRoots.add(root.num+':'+root.creation_id);
  retireRegularEnemyInstance(root||r,r,r.id);
 }
 if(enemyProvenance){
  for(const [k,root]of [...enemyProvenance.registry.roots]){
   if(handledRoots.has(k)||!inTable(root)||(root.p.add(0x7c).readU16()&1))continue;
   retireRegularEnemyInstance(root,null,null);
  }
 }
 // In Blood root.dat (R9..R14), 0x802e marker Flag 0 ON (true) = armed/ready to
 // spawn via ForEach "敵生成", and OFF (false) = already spawned/disarmed.
 for(const oi of activeRegularMarkerOis){
  for(const mRec of findLiveObjectsByOi(oi))setFlagBit(mRec.p,0,true);
 }
}
function ensureRegularSpawnDomain(){
 if(regularSpawnDomainCache)return regularSpawnDomainCache;
 const domain=NativeEventDomain.create({rh,frame,program,programLength:CONFIG.program_length,
  groups:regularSpawnGroups.map(g=>({offset:g.offset,flags:g.flags})),
  members:regularSpawnGroups.map(g=>g.offset),rootOffset:regularSpawnGroups[0].offset,
  invoke:invokeEvent,destroyScope:destroyEventScope,isCurrent:current,inTable});
 for(const spec of regularSpawnGroups){
  NativeAuthorizedLeaf.prepare({shadow:domain.memory.shadow,program,alwaysOffset:CONFIG.attack_always_condition,spec,programLength:CONFIG.program_length});
  domain.memory.shadow.add(spec.offset+4).writeU16(spec.flags|0x4000);
 }
 domain.bindThread();
 regularSpawnDomainCache=domain;
 return domain;
}
function runRegularSpawnGroup(spec,markerRec){
 const domain=ensureRegularSpawnDomain();
 const shadow=domain.memory.shadow,list=domain.memory.list;
 shadow.add(spec.offset+4).writeU16(spec.flags&~0x4000);
 list.writeS32(spec.offset);list.add(4).writeS32(spec.offset+16);
 try{return domain.run([[spec.parent_oi,[markerRec]]]);}
 finally{shadow.add(spec.offset+4).writeU16(spec.flags|0x4000);}
}
function stepHostRegularEnemies(){
 if(CONFIG.role!=='host'||!regularEnemySyncEnabled())return;
 if(!combatOpen||!peerVisible||closing){releaseRegularEnemySeals();return;}
 syncRegularEnemySeals();
 if(regularRestResetPending){
  regularRestResetPending=false;
  resetAllHostRegularEnemies();
  lastHostCam=null;lastPeerCam=null;
  return;
 }
 const w=rh.add(0x19c).readS32()||640,h=rh.add(0x1a0).readS32()||352;
 const hostCam={x:rh.add(0xb0).readS32(),y:rh.add(0xb4).readS32(),w,h};
 let peerCam=null;
 if(peer&&peer.resource===CONFIG.frame_resource){
  if(peer.target_pose&&Number.isInteger(peer.target_pose.cam_x)&&Number.isInteger(peer.target_pose.cam_y)){
   peerCam={x:peer.target_pose.cam_x,y:peer.target_pose.cam_y,w,h};
  }else if(peer.pose&&Number.isFinite(peer.pose.x)&&Number.isFinite(peer.pose.y)){
   const mw=Math.max(w,CONFIG.width||w),mh=Math.max(h,CONFIG.height||h);
   peerCam={x:Math.max(0,Math.min(mw-w,Math.round(peer.pose.x-w/2))),y:Math.max(0,Math.min(mh-h,Math.round(peer.pose.y-45-h/2))),w,h};
  }
 }
 const hostJumped=Boolean(lastHostCam&&(Math.abs(hostCam.x-lastHostCam.x)>=351||Math.abs(hostCam.y-lastHostCam.y)>=351));
 const peerJumped=Boolean(lastPeerCam&&peerCam&&(Math.abs(peerCam.x-lastPeerCam.x)>=351||Math.abs(peerCam.y-lastPeerCam.y)>=351));
 if(hostJumped||peerJumped){
  const oldCams=[];
  if(hostJumped)oldCams.push(lastHostCam);
  if(peerJumped)oldCams.push(lastPeerCam);
  const inCam=(x,y,cam,pad=0)=>Boolean(cam&&x>=cam.x-pad&&x<=cam.x+cam.w+pad&&y>=cam.y-pad&&y<=cam.y+cam.h+pad);
  const abandoned=(x,y,mx,my)=>{
   if(inCam(x,y,hostCam,32)||inCam(x,y,peerCam,32)||inCam(mx,my,hostCam,0)||inCam(mx,my,peerCam,0))return false;
   if(oldCams.some(oc=>inCam(x,y,oc,640)||inCam(mx,my,oc,640)))return true;
   return !inCam(x,y,hostCam,1280)&&!inCam(x,y,peerCam,1280);
  };
  const livePlacementIds=new Set(),handledRoots=new Set();
  for(const r of [...enemies.values()]){
   if(r.spawn||!markerById.has(r.id))continue;
   const mk=markerById.get(r.id);
   if(!mk||mk.id.startsWith('static:'))continue;
   if(!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1))continue;
   const {root}=resolveRegularSourceRoot(r.id,r);
   const anchor=(root&&inTable(root)&&!root.queued)?root:r;
   const ax=anchor.p.add(0x4c).readS32(),ay=anchor.p.add(0x54).readS32();
   if(root)handledRoots.add(root.num+':'+root.creation_id);
   if(abandoned(ax,ay,mk.x,mk.y)){
    retireRegularEnemyInstance(root||r,r,r.id);
   }else{
    livePlacementIds.add(mk.source_placement_id||mk.id);
   }
  }
  if(enemyProvenance){
   for(const [k,root]of [...enemyProvenance.registry.roots]){
    if(handledRoots.has(k)||!inTable(root)||root.queued||(root.p.add(0x7c).readU16()&1))continue;
    const rx=root.p.add(0x4c).readS32(),ry=root.p.add(0x54).readS32();
    if(abandoned(rx,ry,rx,ry)){
     retireRegularEnemyInstance(root,null,null);
    }else if(root.placement_id){
     livePlacementIds.add(root.placement_id);
    }
   }
  }
  for(const oi of activeRegularMarkerOis){
   for(const mRec of findLiveObjectsByOi(oi)){
    if(getFlagBit(mRec.p,0))continue;
    const mx=mRec.p.add(0x4c).readS32(),my=mRec.p.add(0x54).readS32();
    if(inCam(mx,my,hostCam,0)||inCam(mx,my,peerCam,0))continue;
    const placement=enemyProvenance?enemyProvenance.registry.placements.get(oi+':'+mRec.p.add(0x10).readU16()):null;
    if(placement&&livePlacementIds.has(placement.id))continue;
    if(oldCams.some(oc=>inCam(mx,my,oc,640))||(!inCam(mx,my,hostCam,1280)&&!inCam(mx,my,peerCam,1280))){
     setFlagBit(mRec.p,0,true);
    }
   }
  }
 }
 lastHostCam=hostCam;lastPeerCam=peerCam;
}
function syncRegularEnemies(peerEnemies){
 if(CONFIG.role!=='client'||!regularEnemySyncEnabled())return;
 if(!combatOpen||!peerVisible||closing){releaseRegularEnemySeals();return;}
 syncRegularEnemySeals();
 const hostRows=Array.isArray(peerEnemies)?peerEnemies.filter(e=>e&&!e.spawn&&markerById.has(e.id)):[];
 const hostById=new Map(hostRows.map(e=>[e.id,e]));
 const hostPlacementIds=new Set();
 for(const e of hostRows){
  const mk=markerById.get(e.id);
  if(mk)hostPlacementIds.add(mk.source_placement_id||mk.id);
 }
 // Phase A: retire Client regular enemies gone from Host (3-packet hysteresis)
 for(const r of [...enemies.values()]){
  if(r.spawn||!markerById.has(r.id))continue;
  if(!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1)){enemies.delete(r.num);clientRegularMissing.delete(r.id);continue;}
  if(r.id.startsWith('static:'))continue;
  if(hostById.has(r.id)){
   clientRegularMissing.delete(r.id);
   continue;
  }
  const misses=(clientRegularMissing.get(r.id)||0)+1;
  clientRegularMissing.set(r.id,misses);
  let dead=false;try{dead=combatHP(r)<=0;}catch(error){}
  if(misses>=(dead?15:5)){
   const {root}=resolveRegularSourceRoot(r.id,r);
   retireRegularEnemyInstance(root||r,r,r.id);
  }
 }
 if(enemyProvenance){
  for(const [k,root]of [...enemyProvenance.registry.roots]){
   if(!inTable(root)||root.queued||(root.p.add(0x7c).readU16()&1)){clientRegularOrphanTicks.delete(k);continue;}
   const pid=root.placement_id;
   if(hostPlacementIds.has(pid)||clientRegularPending.has(pid)){clientRegularOrphanTicks.delete(k);continue;}
   const ticks=(clientRegularOrphanTicks.get(k)||0)+1;
   clientRegularOrphanTicks.set(k,ticks);
   if(ticks>=6){clientRegularOrphanTicks.delete(k);retireRegularEnemyInstance(root,null,null);}
  }
 }
 // Phase B: mirror missing Host regular enemies via exact native 敵生成 replay
 for(const state of hostRows){
  const mk=markerById.get(state.id);
  if(!mk)continue;
  const sourcePlacementId=mk.source_placement_id||mk.id;
  let existing=recordFor(state.id);
  if(existing){
   if(state.hp>0&&combatHP(existing)<=0){
    // Host respawned a fresh enemy at this marker while Client still holds an old corpse.
    const {root}=resolveRegularSourceRoot(state.id,existing);
    retireRegularEnemyInstance(root||existing,existing,state.id);
    existing=null;
   }else{
    clientRegularPending.delete(sourcePlacementId);
    if(state.hp>0)armRegularTarget(existing);
    continue;
   }
  }
  if(state.hp<=0||mk.id.startsWith('static:'))continue;
  const pending=clientRegularPending.get(sourcePlacementId);
  if(pending){
   const live=pending.root&&inTable(pending.root)&&!pending.root.queued&&!(pending.root.p.add(0x7c).readU16()&1);
   if(live&&(lastLoop-pending.spawnTick)<30){
    if(state.root_sync){
     position(pending.root.p,state.root_sync.x,state.root_sync.y);
     if(pending.root.p.add(4).readU32()>=0xf0)pending.root.p.add(0xec).writeS32(state.root_sync.dir);
    }
    continue;
   }
   clientRegularPending.delete(sourcePlacementId);
  }
  if(enemyProvenance){
   let preExistingRoot=null;
   for(const root of enemyProvenance.registry.roots.values()){
    if(root.placement_id===sourcePlacementId&&inTable(root)&&!root.queued&&!(root.p.add(0x7c).readU16()&1)){preExistingRoot=root;break;}
   }
   if(preExistingRoot){
    clientRegularPending.set(sourcePlacementId,{root:preExistingRoot,markerId:state.id,spawnTick:lastLoop});
    if(state.root_sync){
     position(preExistingRoot.p,state.root_sync.x,state.root_sync.y);
     if(preExistingRoot.p.add(4).readU32()>=0xf0)preExistingRoot.p.add(0xec).writeS32(state.root_sync.dir);
    }
    continue;
   }
  }
  const rootOi=Number.isInteger(mk.source_root_oi)?mk.source_root_oi:mk.enemy_oi;
  let spec=(state.root_sync&&Number.isInteger(state.root_sync.group))?regularSpawnGroupById.get(state.root_sync.group):null;
  if(!spec||spec.parent_oi!==mk.oi||spec.created_oi!==rootOi)spec=regularSpawnGroupsByPair.get(mk.oi+':'+rootOi)||null;
  if(!spec)continue;
  const markerRec=findLiveObjectsByOi(mk.oi).find(m=>m.p.add(0x10).readU16()===mk.hfii);
  if(!markerRec)continue;
  let created=[];
  try{created=runRegularSpawnGroup(spec,markerRec);}catch(error){continue;}
  const createdRoot=created.find(c=>c.oi===spec.created_oi);
  if(!createdRoot||!inTable(createdRoot))continue;
  if(enemyProvenance){
   createdRoot.hfii=createdRoot.p.add(0x10).readU16();
   markerRec.hfii=markerRec.p.add(0x10).readU16();
   const provSpec=enemyProvenance.registry.profile.roots.find(rt=>rt.group===spec.source_group&&rt.oi===createdRoot.oi&&rt.hfii===createdRoot.hfii&&rt.parent_oi===markerRec.oi);
   if(provSpec)enemyProvenance.registry.born(createdRoot,provSpec,markerRec);
  }
  if(createdRoot.oi===mk.enemy_oi){
   registerEnemy(createdRoot.p);
  }
  const rx=state.root_sync?state.root_sync.x:state.x,ry=state.root_sync?state.root_sync.y:state.y;
  position(createdRoot.p,rx,ry);
  if(state.root_sync&&createdRoot.p.add(4).readU32()>=0xf0)createdRoot.p.add(0xec).writeS32(state.root_sync.dir);
  if(createdRoot.oi===mk.enemy_oi){
   const bound=recordFor(state.id);
   if(bound)armRegularTarget(bound);
  }else{
   clientRegularPending.set(sourcePlacementId,{root:createdRoot,markerId:state.id,spawnTick:lastLoop});
  }
 }
}
function syncLinkedSourceRoot(id,r,stateOrX,legacyY){
 if(typeof markerById==='undefined'||!markerById)return;
 const mk=markerById.get(id);
 if(!mk)return;
 if(stateOrX&&typeof stateOrX==='object'){
  const rs=stateOrX.root_sync;
  if(!rs)return;
  const {root}=resolveRegularSourceRoot(id,r);
  if(!root||!inTable(root)||root.queued||(root.p.add(0x7c).readU16()&1))return;
  if(root!==r)position(root.p,rs.x,rs.y);
  if(root.p.add(4).readU32()>=0xf0)root.p.add(0xec).writeS32(rs.dir);
  return;
 }
 if(!Number.isInteger(mk.source_root_oi)||mk.source_root_oi===r.oi)return;
 const linkKey=safeNumber(r.p,4)>>>0;if(!linkKey)return;
 for(const cand of findLiveObjectsByOi(mk.source_root_oi)){
  if((safeNumber(cand.p,4)>>>0)===linkKey){position(cand.p,stateOrX,legacyY);break;}
 }
}
function syncWorldInterest(){
 if(!worldInterest||!peer||!peerAuthorized||peer.resource!==CONFIG.frame_resource)return;
 const x=peer.target_pose?peer.target_pose.body_x:peer.pose.x-10,y=peer.target_pose?peer.target_pose.body_y:peer.pose.y+39;
 if(!interestBody){interestBody=spawnTemplate({oi:122,hfii:CONFIG.body.hfii,layer:CONFIG.body.layer},x,y);hide(interestBody.p);}
 if(!inTable(interestBody))throw new Error('two-view interest proxy expired');
 position(interestBody.p,x,y);if(!worldInterest.active())worldInterest.start(interestBody);else worldInterest.step();
}
function syncPeer(){
 if(!peer)return;
 if(peer.sequence===lastPeerApplied&&peer.epoch===lastPeerEpochApplied){
  // Local camera motion can occur between two host packets.
  if(combatOpen&&peer.resource===CONFIG.frame_resource&&counterPresentation&&remoteBars.size&&peer.bars){
   for(const bar of peer.bars){
    const r=remoteBars.get(bar.id);
    if(!r||r.queued||!inTable(r))continue;
    const hud=localBossBar(bar,peer.target_pose);
    position(r.p,hud.x,hud.y);
   }
  }
  return;
 }
 if(combatOpen&&peer.combat_generation!==combatGeneration)return;
 peerKnown=true;peerVisible=peer.resource===CONFIG.frame_resource;
 const epochChanged=peer.epoch!==lastPeerEpochApplied;
 if(epochChanged){
  /* New native objects invalidate the old combat key. Keep TCP and the ghost,
   * but require a fresh snapshot before any old operation can execute again. */
  for(const r of remoteEffects.values())retire(r);remoteEffects.clear();if(typeof consumedRemoteOrbs!=='undefined')consumedRemoteOrbs.clear();if(typeof lightOrbSync!=='undefined')lightOrbSync.clearRemote();
  for(const r of remoteWeapons.values())retire(r);remoteWeapons.clear();
  for(const r of remoteBars.values())retire(r);remoteBars.clear();
  for(const b of barOriginals.values())if(b.visible&&inTable(b.p))show(b.p);barOriginals.clear();barsHidden=false;
  if(typeof retireAllClientWaveEnemies==='function')retireAllClientWaveEnemies(true);
  if(combatOpen||pendingHits.length||attackOutbox.length){
   const closed=closeOperations('peer lifetime changed');combatOpen=false;
   send({kind:'trial_combat_snapshot_required',role:CONFIG.role,generation:combatGeneration,resource:CONFIG.frame_resource,...closed});
  }
 }
 /* Different gameplay resources: retain the authenticated peer but no avatar or
  * combat presentation. On the first same-resource packet, create the ghost
  * immediately below instead of waiting for a new TCP pairing or encounter. */
 if(peer.resource!==CONFIG.frame_resource){
  if(typeof releaseRegularEnemySeals==='function')releaseRegularEnemySeals();
  if(worldInterest)worldInterest.pause();
  if(ghost){retire(ghost);ghost=null;}if(guide)guide.hide();
  for(const r of remoteEffects.values())retire(r);remoteEffects.clear();if(typeof consumedRemoteOrbs!=='undefined')consumedRemoteOrbs.clear();if(typeof lightOrbSync!=='undefined')lightOrbSync.clearRemote();
  for(const r of remoteWeapons.values())retire(r);remoteWeapons.clear();
  for(const r of remoteBars.values())retire(r);remoteBars.clear();
  if(typeof retireAllClientWaveEnemies==='function')retireAllClientWaveEnemies(true);
  lastPeerApplied=peer.sequence;lastPeerEpochApplied=peer.epoch;applied++;return;
 }
 const proxyCreated=!ghost;
 if(!ghost){ghost=spawn(CONFIG.visual,peer.pose.x,peer.pose.y);show(ghost.p);send({kind:'trial_peer_present',role:CONFIG.role,resource:peer.resource,peer_epoch:peer.epoch,peer_sequence:peer.sequence});}
 applyPose(ghost,peer.pose);
 /* 493/1229 are the only equipped weapon sprites. Copies stay off the same-type
  * list, so the local singleton keeps following the real 937. */
 const weaponRows=Array.isArray(peer.weapons)?peer.weapons:[],weaponTemplates=new Map((CONFIG.weapon_images||[]).map(t=>[t.oi,t])),shownWeapons=new Set();
 if(weaponRows.length>2)throw new Error('invalid peer weapon images');
 for(const model of weaponRows){
  const template=weaponTemplates.get(model.oi);
  if(!template||template.hfii!==model.hfii||template.layer!==model.layer)throw new Error('peer weapon image is not on this frame');
  shownWeapons.add(model.oi);
  let r=remoteWeapons.get(model.oi);
  if(!r){r=spawnTemplate(template,model.x,model.y);remoteWeapons.set(model.oi,r);show(r.p);
   const flags=r.p.add(0x7c);flags.writeU16(flags.readU16()|0x2000);}
  applyPose(r,model);
 }
 for(const [oi,r] of remoteWeapons)if(!shownWeapons.has(oi)){retire(r);remoteWeapons.delete(oi);}
 if(proxyCreated||epochChanged)send({kind:'peer_proxy_applied',role:CONFIG.role,resource:peer.resource,peer_epoch:peer.epoch,peer_sequence:peer.sequence,proxy_created:proxyCreated});
 updateGuide();
 // Interest is a prerequisite of the world-snapshot binding barrier. Waiting
 // for combat_open here deadlocks a client that has never loaded the caster.
 if(worldInterest)syncWorldInterest();
 if(!combatOpen){
  if(typeof releaseBossPlayerDownPolicy==='function')releaseBossPlayerDownPolicy();
  if(typeof releaseLeaveRoomJumpSeals==='function')releaseLeaveRoomJumpSeals();
  if(typeof releaseRegularVisualPoses==='function')releaseRegularVisualPoses();
  if(typeof releaseNormalBossVisualPoses==='function')releaseNormalBossVisualPoses();
  if(CONFIG.role==='client'&&typeof syncRegularEnemySeals==='function')syncRegularEnemySeals();
  else if(typeof releaseRegularEnemySeals==='function')releaseRegularEnemySeals();
  // Keep consumedRemoteOrbs and lightOrbSync.remote across transient same-epoch
  // combat barrier pauses so a shattered/partially-used orb cannot reset to 0.
  for(const r of remoteEffects.values())retire(r);remoteEffects.clear();
  for(const r of remoteBars.values())retire(r);remoteBars.clear();
  for(const b of barOriginals.values())if(b.visible&&inTable(b.p))show(b.p);barOriginals.clear();barsHidden=false;
  if(typeof retireAllClientWaveEnemies==='function')retireAllClientWaveEnemies(true);
  if(typeof retireAllClientNormalBosses==='function')retireAllClientNormalBosses(true,false);
  if(dualTarget)dualTarget.pause();
  lastPeerApplied=peer.sequence;lastPeerEpochApplied=peer.epoch;applied++;return;
 }
 consumeReceipts(peer.receipts);
 if(peer.r9_lower_lever===true&&CONFIG.frame_resource===9&&(CONFIG.sync_mode==='shared'||CONFIG.sync_mode==='coop')&&saveGuard){
  saveGuard.unlockLowerLever();
 }
 /* A receipt only needs to outlive the operation it resolves. Once the peer
  * stops retransmitting that exact full-key operation, its receipt was seen. */
 const exported=CONFIG.role==='host'?hitReceipts:attackReceipts,peerOperations=CONFIG.role==='host'?peer.hits:peer.attacks;
 const outstanding=new Set(peerOperations.map(RoleTrialCore.identity));
 for(let i=exported.length-1;i>=0;i--)if(!outstanding.has(RoleTrialCore.identity(exported[i])))exported.splice(i,1);
 // peer.character.hp fills the targeting stand-in only. It is not this machine's lives.
 if(dualTarget&&peer.target_pose&&(targets||(typeof regularEnemySyncEnabled==='function'&&regularEnemySyncEnabled())||(typeof waveEnemies!=='undefined'&&waveEnemies.size>0)||(typeof normalBossRecords!=='undefined'&&normalBossRecords.size>0))&&!rescuePreludeLive)dualTarget.step(peer.target_pose,ghost,peer.character.hp);
 if(switchFacts&&peer.facts)switchFacts.apply(peer.facts);
 if(CONFIG.role==='client'&&(syncMode==='shared'||syncMode==='coop')&&typeof saveGuard!=='undefined'&&saveGuard&&peer.facts){
  if(peer.facts.story_globals){
   const locked=encounterAdapter&&typeof encounterAdapter.lockedGlobals==='function'?encounterAdapter.lockedGlobals():new Set();
   if(rescuePreludeLive&&CONFIG.frame_resource===10){locked.add(499);locked.add(500);}
   if(typeof normalBossLockedGlobals==='function'){for(const idx of normalBossLockedGlobals())locked.add(idx);}
   const inCutscene=typeof isLocalCutsceneActive==='function'?isLocalCutsceneActive():false;
   saveGuard.applyStoryGlobals(peer.facts.story_globals,locked,inCutscene);
  }
  if(syncMode==='coop'&&peer.facts.ability_sync&&typeof saveGuard.applyMovementAbilities==='function'){
   saveGuard.applyMovementAbilities(peer.facts.ability_sync);
  }
 }
 if(counterPresentation&&peer.bars)applyBars(peer.bars,peer.target_pose);
 if(typeof localLightOrbs!=='undefined'&&typeof lightOrbSync!=='undefined'&&Array.isArray(peer.orb_uses)&&peer.orb_uses.length){
  for(const row of peer.orb_uses){
   const localOrb=localLightOrbs.get(row.id);
   if(!localOrb||!inTable(localOrb)||(localOrb.p.add(0x7c).readU16()&1))continue;
   const curAv1=safeNumber(localOrb.p,1),curF30=getFlagBit(localOrb.p,30);
   const appliedOrb=lightOrbSync.applyPeerReport(row.id,row.use,row.shatter,curAv1,curF30);
   if(appliedOrb.delta>0)try{setOrbUseAV(localOrb.p,appliedOrb.newAv1);}catch(error){}
   if(appliedOrb.shatter)setFlagBit(localOrb.p,30,true);
  }
 }
 const present=new Set(peer.effects.map(e=>e.id)),localOrbFamilies=new Set((lastSnapshot?lastSnapshot.effects:[]).filter(e=>e.skill&&skillEffects.interactive(e.oi)).map(e=>skillEffects.interactiveFamily(e.oi)));
 if(typeof consumedRemoteOrbs!=='undefined')for(const id of [...consumedRemoteOrbs])if(!present.has(id))consumedRemoteOrbs.delete(id);
 if(typeof lightOrbSync!=='undefined')lightOrbSync.pruneRemote(present);
 for(const [id,r]of remoteEffects)if(!present.has(id)){if(r.skill)send({kind:'trial_remote_skill_destroyed',role:CONFIG.role,id,skill:{...r.skill}});retire(r);remoteEffects.delete(id);}
 for(const e of peer.effects){
  if(typeof consumedRemoteOrbs!=='undefined'&&consumedRemoteOrbs.has(e.id))continue;
  let r=remoteEffects.get(e.id),family=skillEffects.interactiveFamily(e.oi);
  // Light amplification orb (1002) is spatial overlap: both players' orbs stay
  // interactive simultaneously. Dark amplification (1347) is a passive count>=1
  // aura, so only one dark orb family stays interactive per map.
  const interactive=!!(e.skill&&family&&(family==='light'||!localOrbFamilies.has(family)));
  const isLightHitbox=e.oi===1002&&interactive;
  if(isLightHitbox&&(e.orb_use||0)>=RoleTrialCore.LIGHT_ORB_MAX_USE){
   if(r){retire(r);remoteEffects.delete(e.id);}
   if(typeof consumedRemoteOrbs!=='undefined')consumedRemoteOrbs.add(e.id);
   continue;
  }
  if(r&&(!inTable(r)||r.queued)){
   if(typeof lightOrbSync!=='undefined')lightOrbSync.observeRemote(e.id,0,true,true);
   r.queued=true;remoteEffects.delete(e.id);if(typeof consumedRemoteOrbs!=='undefined')consumedRemoteOrbs.add(e.id);
   if(r.skill)send({kind:'trial_remote_skill_destroyed',role:CONFIG.role,id:e.id,skill:{...r.skill}});
   continue;
  }
  const wasNew=!r;
  if(!r){r=spawnTemplate(e,e.x,e.y,1);
   if(isLightHitbox){
    reinsert(r);r.interactive_orb=true;r.remote_effect_id=e.id;
    forceHideSprite(r.p);
   }else if(e.oi===1002||e.oi===1347){
    forceHideSprite(r.p);
   }else{
    show(r.p);
   }
   remoteEffects.set(e.id,r);
   if(skillEffects.hasType(e.oi))send({kind:'trial_remote_skill_created',role:CONFIG.role,id:e.id,oi:e.oi,slot:r.num,generation:r.creation_id,interactive,skill:e.skill?{...e.skill}:null});}
  const flags=r.p.add(0x7c);flags.writeU16(interactive?(flags.readU16()&~0x2000):(flags.readU16()|0x2000));
  r.skill=e.skill?{...e.skill}:null;
  if(r.interactive_orb){
   applyInteractiveOrbPose(r,e);
   try{
    setWaveAV(r.p,19,-1000);setWaveAV(r.p,5,999);applySpriteVisible(r.p,false);
    if(typeof lightOrbSync!=='undefined'){
     const targetUse=lightOrbSync.syncFromCaster(e.id,e.orb_use||0,safeNumber(r.p,1),wasNew);
     if(targetUse!==null)setOrbUseAV(r.p,targetUse);
    }
   }catch(error){}
  }else{
   applyPose(r,e);
  }
 }
 if(CONFIG.role==='client'&&!hostAttack&&typeof syncWaveEnemies==='function')syncWaveEnemies(peer.enemies);
 if(CONFIG.role==='client'&&!hostAttack&&typeof syncNormalBosses==='function')syncNormalBosses(peer.enemies);
 if(CONFIG.role==='client'&&!hostAttack&&typeof stepClientNormalBossPoses==='function')stepClientNormalBossPoses(true,false);
 if(CONFIG.role==='client'&&!hostAttack&&typeof stepClientEncounterBosses==='function')stepClientEncounterBosses(true);
 if(CONFIG.role==='client'&&!hostAttack&&typeof syncRegularEnemies==='function')syncRegularEnemies(peer.enemies);
 if(CONFIG.role==='client'&&!hostAttack&&typeof stepClientRegularPoses==='function')stepClientRegularPoses(true);
 /* The peer plays the host's attack timing instead of running its own AI, so the
  * two players always face the same attack. Requires the client NPC groups to
  * stay masked, otherwise the same enemy would fire twice. */
 if(!rescuePreludeLive&&CONFIG.role==='client'&&(CONFIG.enemy_attack_replay||encounterAttackGroups.length>0||normalBossAttackGroups.length>0)&&peer.attacks.length)replayAttacks(peer.attacks);
 if(targets&&!hostAttack){
  if(CONFIG.role==='host'){
   /* FIFO still detects gaps, but completion is a full-key receipt rather than
    * a reusable integer acknowledgement. Every consumed hit has an outcome. */
   for(const h of peer.hits){
    if(!authority.has(h.target)){
     const rejected=authority.reject(h);
     if(!rejected.duplicate){emitReceipt(hitReceipts,h,'rejected','target outside shared encounter');send({kind:'trial_hit_rejected',role:CONFIG.role,target:h.target,sequence:h.sequence,reason:'target outside shared encounter'});}
     continue;
    }
    const r=recordFor(h.target),lethal=lethalForId(h.target),before=r?combatHP(r):(lethal?0:1);
    const result=authority.apply(h,before,lethal);
    if(result.duplicate)continue;
    if(result.ignored_dead){emitReceipt(hitReceipts,h,'rejected','target already dead');send({kind:'trial_late_hit_ignored',target:h.target,sequence:h.sequence});continue;}
    if(!r){emitReceipt(hitReceipts,h,'rejected','target binding unavailable');send({kind:'trial_hit_without_live_target',role:CONFIG.role,target:h.target,sequence:h.sequence});continue;}
    rememberHealth(r);setHP(r,result.hp);if(result.hp<=0&&lethalFor(r))noteLethalDeath(r);if(result.hp>0&&h.damage>0)triggerCommittedHitFeedback(r,h.damage);if(bossAggro&&isBossTargetRecord(r)&&h.damage>0)bossAggro.recordDamage(r.id,'client',h.damage);hostCommits++;emitReceipt(hitReceipts,h,'committed','host HP committed');
    send({kind:'trial_client_hit_committed',target:h.target,sequence:h.sequence,weapon:h.weapon,raw_damage:h.damage,before,after:result.hp,would_kill:result.would_kill});
   }
  }else{
   for(const id of targets){
    const r=recordFor(id),state=peer.enemies.find(e=>e.id===id);
    if(r&&state){
     if(state.hp>=(lethalFor(r)?0:1)){rememberHealth(r);setHP(r,state.hp);if(state.hp<=0&&lethalFor(r))noteLethalDeath(r);}
     else if(enemyLifecycle&&lethalFor(r)&&state.state&&state.state!=='alive'){rememberHealth(r);setHP(r,0);noteLethalDeath(r);}
     // Each released boss has to walk to its own downed body. Copying the
     // host pose or animation phase here would skip that approach.
     if(!rescuePreludeLive){
     position(r.p,state.x,state.y);
     if(typeof syncLinkedSourceRoot==='function')syncLinkedSourceRoot(id,r,state);
     if(enemyLifecycle&&Number.isInteger(state.phase)){
      try{
       if(number(r.p,2)!==state.phase){
        const key=r.num+':'+r.creation_id;if(!phaseBackups.has(key))phaseBackups.set(key,{r,phase:number(r.p,2)});
        setNumber(r.p,2,state.phase);
       }
      }catch(error){}
     }
     }
    }
   }
  }
 }
 lastPeerApplied=peer.sequence;lastPeerEpochApplied=peer.epoch;applied++;
}
function snapshot(){
 const g=globals(),body=ptr(CONFIG.body.addr),visual=ptr(CONFIG.visual.addr);
 if(!valid(body,CONFIG.body)||!valid(visual,CONFIG.visual))throw new Error('trial local original identity changed');
 const enemyRows=[];for(const [slot,r]of enemies){
  if(!inTable(r)){if(r.wave_enemy&&typeof waveEnemies!=='undefined'&&waveEnemies.get(r.id)===r)waveEnemies.delete(r.id);if(r.normal_boss&&typeof normalBossRecords!=='undefined'&&normalBossRecords.get(r.id)===r)normalBossRecords.delete(r.id);enemies.delete(slot);continue;}const hp=combatHP(r);
  // Original class initialization happens after its constructor event. An
  // untouched zero default is not an authoritative death before the first HP
  // assignment; genuine later zero HP is still exported normally.
  if(r.pending_initialization){if(hp<=0||r.initialization_av!==undefined&&(typeof safeNumber==='function'?safeNumber(r.p,r.initialization_av):number(r.p,r.initialization_av))<=0)continue;r.pending_initialization=false;}
  if((r.wave_enemy||r.normal_boss)&&typeof armWaveTarget==='function')armWaveTarget(r);
  if(!r.spawn&&hp>0&&typeof armRegularTarget==='function')armRegularTarget(r);
  const row={id:r.id,oi:r.oi,x:r.p.add(0x4c).readS32(),y:r.p.add(0x54).readS32(),layer:r.p.add(0x84).readU32(),hp};
  // A moving regular enemy (e.g. the R9 bat) may keep flying outside
  // the map. Omit its pose without changing its native life or HP. As
  // soon as it comes back in range the same placement is visible again.
  if(!r.spawn&&(row.x < -4096||row.x > CONFIG.width+4096||row.y < -4096||row.y > CONFIG.height+4096)){
   if(!r.offMapReported&&typeof send==='function'){
    send({kind:'trial_enemy_out_of_bounds',role:CONFIG.role,id:r.id,oi:r.oi,x:row.x,y:row.y});
    r.offMapReported=true;
   }
   continue;
  }
  if(r.offMapReported)r.offMapReported=false;
  if(!r.spawn&&CONFIG.role==='host'&&typeof captureRegularRootSync==='function'){
   const rs=captureRegularRootSync(r);if(rs)row.root_sync=rs;
  }
  if(!r.spawn&&CONFIG.role==='host'&&typeof captureRegularHitboxes==='function'){
   const rhb=captureRegularHitboxes(r);if(rhb)row.reg_hitboxes=rhb;
  }
  if(!r.spawn&&CONFIG.role==='host'&&typeof captureRegularVisualPose==='function'){
   const vp=captureRegularVisualPose(r);if(vp)row.visual_pose=vp;
  }
  if(r.spawn){
   row.spawn={...r.spawn};
   if(CONFIG.role==='host'&&typeof enemyVisualCompanion==='function'){
    const vis=enemyVisualCompanion(r);
    if(vis){try{const vp=pose(vis.p);RoleTrialCore.pose(vp,CONFIG);row.visual_pose=vp;}catch(error){}}
   }
   if(CONFIG.role==='host'&&r.normal_boss&&typeof captureNormalBossState==='function'){
    row.boss_state=captureNormalBossState(r);
   }else if(CONFIG.role==='host'&&r.spawn.kind==='dynamic'&&typeof captureEncounterBossState==='function'){
    const ebs=captureEncounterBossState(r);
    if(ebs)row.boss_state=ebs;
   }
  }
  if(enemyLifecycle){
   let phase=0,flags=0,absorbed=0;
   try{
    phase=number(r.p,2);
    const offset=r.p.add(0x80).readU32();
    flags=r.p.add(offset+0x68).readU32();
    absorbed=numericCell(valueCell(r.p,43))!==0?1:0;
   }catch(error){}
   row.phase=phase;row.flags=flags;row.absorbed=absorbed;
   row.state=absorbed?'absorbed':hp>0?'alive':(flags&16)?'corpse':'dead';
  }
  enemyRows.push(row);
 }
 if(CONFIG.role==='host'&&typeof hostDefeatedBossBroadcast!=='undefined'&&hostDefeatedBossBroadcast.size){
  const exportedIds=new Set(enemyRows.map(e=>e.id));
  for(const [id,entry]of hostDefeatedBossBroadcast){
   const r=entry&&entry.r;
   if(!r||exportedIds.has(id)||!inTable(r)||r.queued||(r.p.add(0x7c).readU16()&1))continue;
   const row={id:r.id,oi:r.oi,x:r.p.add(0x4c).readS32(),y:r.p.add(0x54).readS32(),layer:r.p.add(0x84).readU32(),hp:0,spawn:{...r.spawn}};
   if(typeof enemyVisualCompanion==='function'){
    const vis=enemyVisualCompanion(r);
    if(vis){try{const vp=pose(vis.p);RoleTrialCore.pose(vp,CONFIG);row.visual_pose=vp;}catch(error){}}
   }
   if(typeof captureNormalBossState==='function')row.boss_state=captureNormalBossState(r);
   if(enemyLifecycle){
    let phase=0,flags=16,absorbed=0;
    try{
     phase=number(r.p,2);
     const offset=r.p.add(0x80).readU32();
     flags=r.p.add(offset+0x68).readU32();
     absorbed=numericCell(valueCell(r.p,43))!==0?1:0;
    }catch(error){}
    row.phase=phase;row.flags=flags;row.absorbed=absorbed;
    row.state=absorbed?'absorbed':(flags&16)?'corpse':'dead';
   }
   enemyRows.push(row);
  }
 }
 const effects=[],weapons=[],seenWeapons=new Set(),weaponTemplates=new Map((CONFIG.weapon_images||[]).map(t=>[t.oi,t])),liveKeys=new Set(),table=rh.add(0x1278).readPointer(),cap=rh.add(0x40).readU32();if(cap>32768)throw new Error('trial object table exceeds bound');
 const privateSlots=ownedSlots();nativeMetrics.snapshot_table_scans++;
 function inspectSlot(slot,p){
  const oi=p.add(0x12).readU16();if(enemyMarkerOis.has(oi))registerEnemy(p);
  const weaponTemplate=weaponTemplates.get(oi);
  if(weaponTemplate){
   if(p.add(0x18).readS16()===2&&!(p.add(0x7c).readU16()&1)){
    const wOffset=p.add(0xbc).readU32();
    if(wOffset>=0x130&&wOffset+0x24<=p.add(4).readU32()&&(p.add(wOffset+0x20).readU16()&0x21)===0x20){
     const hfii=p.add(0x10).readU16(),layer=p.add(0x84).readU32();
     if(hfii===weaponTemplate.hfii&&layer===weaponTemplate.layer&&!seenWeapons.has(oi)){
      const model={oi,hfii,layer,...pose(p)};
      try{RoleTrialCore.pose(model,CONFIG);seenWeapons.add(oi);weapons.push(model);}catch(error){}
     }
    }
   }
   return;
  }
  if(!effectTypes.has(oi)||p.add(0x18).readS16()!==2||(p.add(0x7c).readU16()&1))return;
  const isSkill=skillEffects.hasType(oi);
  if(isSkill&&!skillEffects.observe(p)){nativeMetrics.effect_skill_drop_observe++;return;}
  const offset=p.add(0xbc).readU32();
  const isHiddenLightOrb=isSkill&&oi===1002&&skillEffects.interactive(oi);
  if(offset<0x130||offset+0x24>p.add(4).readU32())return;
  if(isHiddenLightOrb){if(typeof getFlagBit==='function'&&getFlagBit(p,30))return;}
  else if((p.add(offset+0x20).readU16()&0x21)!==0x20)return;
  const hfii=p.add(0x10).readU16(),layer=p.add(0x84).readU32();nativeMetrics.effect_template_lookups++;
  if(!effectTemplateKeys.has(oi+':'+hfii)){if(isSkill)nativeMetrics.effect_skill_drop_template++;return;}
  if(layer>CONFIG.body.layer){if(isSkill)nativeMetrics.effect_skill_drop_layer++;return;}
  const key=slot+':'+p.add(0x1a).readU16();liveKeys.add(key);if(!effectIds.has(key))effectIds.set(key,++effectSequence);
  const effectId=effectIds.get(key);
  const model={id:effectId,oi,hfii,layer,...pose(p)};try{RoleTrialCore.pose(model,CONFIG);}catch(error){if(isSkill)nativeMetrics.effect_skill_drop_pose++;return;}
  const skill=skillEffects.metadata(record(p));if(skill)model.skill=skill;
  if(isHiddenLightOrb&&skill){
   const rawUse=typeof safeNumber==='function'?safeNumber(p,1):0;
   model.orb_use=Math.round(Math.max(0,Math.min(1000,Number.isFinite(rawUse)?rawUse:0))*1000)/1000;
   if(typeof localLightOrbs!=='undefined')localLightOrbs.set(effectId,record(p));
  }
  if(effects.length>=1024)return;
  effects.push(model);if(isSkill){nativeMetrics.effect_skill_exported++;skillEffects.exported(oi);}
 }
 let usedOilScan=false;
 if(typeof oilEntryByOi==='function'){
  let watchOis=snapshot._watchOis;
  const watchSig=enemyMarkerOis.size+':'+weaponTemplates.size+':'+effectTypes.size;
  if(!watchOis||snapshot._watchSig!==watchSig){
   watchOis=[...new Set([...enemyMarkerOis,...weaponTemplates.keys(),...effectTypes])];
   snapshot._watchOis=watchOis;snapshot._watchSig=watchSig;
  }
  if(watchOis.length){
   const probe=oilEntryByOi(watchOis[0]);
   if(probe!==undefined){
    usedOilScan=true;
    for(let i=0;i<watchOis.length;i++){
     const oi=watchOis[i],oil=i===0?probe:oilEntryByOi(oi);
     if(!oil||oil.add(0x10).readS32()<=0)continue;
     let slot=oil.add(6).readS16(),hops=0;
     while(slot>=0&&slot<cap&&++hops<=32768){
      nativeMetrics.snapshot_slots_scanned++;
      const p=table.add(slot*8).readPointer();
      if(p.isNull()||p.add(0x12).readU16()!==oi)break;
      const nextSlot=p.add(0x16).readS16();
      if(!privateSlots.has(slot))inspectSlot(slot,p);
      slot=nextSlot;
     }
    }
   }
  }
 }
 if(!usedOilScan){
  /* The pinned x86 build stores one object pointer in each 8-byte table
   * entry. One bulk read beats ~20k per-slot readPointer() bridge round
   * trips on the game thread; live entries are dereferenced as before. */
  const view=cap>0?new DataView(table.readByteArray(cap*8)):null;
  for(let slot=0;slot<cap;slot++){
   nativeMetrics.snapshot_slots_scanned++;
   const address=view.getUint32(slot*8,true);
   if(address===0||privateSlots.has(slot))continue;
   inspectSlot(slot,ptr(address));
  }
 }
 for(const key of effectIds.keys())if(!liveKeys.has(key))effectIds.delete(key);
 if(typeof localLightOrbs!=='undefined'||typeof lightOrbSync!=='undefined'){
  const liveEffectIdSet=new Set(effectIds.values());
  if(typeof localLightOrbs!=='undefined')for(const id of [...localLightOrbs.keys()])if(!liveEffectIdSet.has(id))localLightOrbs.delete(id);
  if(typeof lightOrbSync!=='undefined')lightOrbSync.pruneLocal(liveEffectIdSet);
 }
 weapons.sort((a,b)=>a.oi-b.oi);
 let targetingPose=null;
 if(CONFIG.dual_target_positions){const proxy=ptr(CONFIG.target_proxy.addr);if(!valid(proxy,CONFIG.target_proxy))throw new Error('original targeting proxy expired');
  targetingPose={body_x:body.add(0x4c).readS32(),body_y:body.add(0x54).readS32(),proxy_x:proxy.add(0x4c).readS32(),proxy_y:proxy.add(0x54).readS32()};
  try{
   const cx=rh.add(0xb0).readS32(),cy=rh.add(0xb4).readS32();
   if(Number.isInteger(cx)&&Number.isInteger(cy)&&cx>=-4096&&cx<=CONFIG.width+4096&&cy>=-4096&&cy<=CONFIG.height+4096){targetingPose.cam_x=cx;targetingPose.cam_y=cy;}
  }catch(error){}
 }
 const healthBar=ptr(CONFIG.player_health_bar.addr);if(!valid(healthBar,CONFIG.player_health_bar))throw new Error('original player HP counter expired');
 let maxHp=healthBar.add(0x2ac).readS32();
 if(!Number.isInteger(maxHp)||maxHp<1||maxHp>10000000||healthBar.add(0x2d0).readDouble()!==maxHp){
  if(lastSnapshot&&lastSnapshot.character&&Number.isInteger(lastSnapshot.character.max_hp)&&lastSnapshot.character.max_hp>=1){
   maxHp=lastSnapshot.character.max_hp;
  }else if(Number.isInteger(maxHp)&&maxHp>=1&&maxHp<=10000000){
   // Transient int/double update tick (e.g. ring swap or level-up).
  }else{
   throw new Error('original maximum HP counter range differs');
  }
 }
 if(targets){
  const liveRowIds=new Set(enemyRows.map(e=>e.id));
  const hasMarker=id=>typeof markerById!=='undefined'?markerById.has(id):Array.isArray(CONFIG.markers)&&CONFIG.markers.some(m=>m.id===id);
  for(const id of [...targets])if(!hasMarker(id)&&!liveRowIds.has(id))targets.delete(id);
 }
 let facts=null;
 if(CONFIG.role==='host'&&switchFacts){
  const captured=switchFacts.capture(rh.add(0xd0).readU32());
  if(captured){
   let sg=null,sgJson='',ab=null,abJson='';
   if(typeof syncMode!=='undefined'&&(syncMode==='shared'||syncMode==='coop')&&typeof saveGuard!=='undefined'&&saveGuard){
    sg=saveGuard.captureStoryGlobals();
    if(sg)sgJson=JSON.stringify(sg);
    if(syncMode==='coop'&&typeof saveGuard.captureMovementAbilities==='function'){
     ab=saveGuard.captureMovementAbilities();
     if(ab)abJson=JSON.stringify(ab);
    }
   }
   const fs=snapshot._factsState||(snapshot._factsState={values:null,storyJson:'',abilityJson:'',loop:-1000,peerEpoch:-1,combatGen:-1});
   const curLoop=typeof lastLoop==='number'?lastLoop:0;
   const curPeerEpoch=typeof peerEpoch==='number'?peerEpoch:0;
   const curCombatGen=typeof combatGeneration==='number'?combatGeneration:0;
   let changed=(fs.values===null||curPeerEpoch!==fs.peerEpoch||curCombatGen!==fs.combatGen||sgJson!==fs.storyJson||abJson!==fs.abilityJson||(curLoop-fs.loop)>=60);
   if(!changed&&captured.values.length===fs.values.length){
    for(let i=0;i<captured.values.length;i++){if(captured.values[i]!==fs.values[i]){changed=true;break;}}
   }else if(!changed){changed=true;}
   if(changed){
    facts={...captured,...(sg?{story_globals:sg}:{}),...(ab?{ability_sync:ab}:{})};
    fs.values=captured.values.slice();
    fs.storyJson=sgJson;
    fs.abilityJson=abJson;
    fs.loop=curLoop;
    fs.peerEpoch=curPeerEpoch;
    fs.combatGen=curCombatGen;
   }
  }
 }
 const clampInt=(v,lo,hi)=>{const n=Number.isFinite(v)?Math.trunc(v):lo;return n<lo?lo:n>hi?hi:n;};
 const rawAttrs=g.range?g.range(63,6):Array.from({length:6},(_,i)=>g(63+i));
 const attrs=rawAttrs.map(v=>clampInt(v,1,99));
 const rawEquip=g.range?[...g.range(24,9),...g.range(98,5)]:[...Array.from({length:9},(_,i)=>g(24+i)),...Array.from({length:5},(_,i)=>g(98+i))];
 const equip=rawEquip.map(v=>clampInt(v,0,65535));
 const rawInv=g.range?g.range(1399,150,true):Array.from({length:150},(_,i)=>g(1399+i));
 if(CONFIG.role==='client'&&typeof saveGuard!=='undefined'&&saveGuard&&typeof saveGuard.ownGlobalValue==='function'){
  rawInv[1450-1399]=saveGuard.ownGlobalValue(1450,rawInv[1450-1399]);
 }
 const inv=rawInv.map(v=>clampInt(v,0,65535));
 const ist=(g.range?g.range(1499,50,true):Array.from({length:50},(_,i)=>g(1499+i))).map(v=>clampInt(v,0,65535));
 const skillRewards=[351,353,354,355,356,357,358,362,363,364,365,366,367,368].map(i=>clampInt(g(i),0,65535));
 const rawHp=originalPlayerHp(),safeHp=Number.isFinite(rawHp)?Math.max(-2147483648,Math.min(maxHp,rawHp)):Math.min(1,maxHp);
 const rawMaxMp=g(4),safeMaxMp=Number.isFinite(rawMaxMp)?Math.max(0,Math.min(10000000,rawMaxMp)):0;
 const rawMp=g(3),safeMp=Number.isFinite(rawMp)?Math.max(-100000,Math.min(safeMaxMp,rawMp)):0;
 const rawCurrency=g(61),safeCurrency=Number.isFinite(rawCurrency)?Math.max(0,Math.min(2147483647,rawCurrency)):0;
 const safeLevel=clampInt(g(62),1,589);
 const safeWeapon=clampInt(g(34),0,65535),safeCategory=clampInt(g(6),0,65535);
 let localPose=pose(visual);
 try{RoleTrialCore.pose(localPose,CONFIG);snapshot._lastValidPose=localPose;}
 catch(error){if(snapshot._lastValidPose)localPose={...snapshot._lastValidPose};else throw error;}
 const orbUses=(combatOpen&&typeof lightOrbSync!=='undefined')?lightOrbSync.exportPeerUses():[];
 return {schema:RoleTrialCore.SCHEMA,trial:CONFIG.trial,role:CONFIG.role,epoch:CONFIG.epoch,combat_generation:combatGeneration,sequence:localSequence++,resource:CONFIG.frame_resource,dat:CONFIG.dat_sha256,
  ...(CONFIG.frame_resource===9&&(CONFIG.sync_mode==='shared'||CONFIG.sync_mode==='coop')&&combatOpen&&saveGuard&&saveGuard.offerLowerLever()?{r9_lower_lever:true}:{}),
  ...(orbUses.length?{orb_uses:orbUses}:{}),
  pose:localPose,character:{weapon:safeWeapon,category:safeCategory,hp:safeHp,max_hp:maxHp,mp:safeMp,max_mp:safeMaxMp,level:safeLevel,currency:safeCurrency,
   attributes:attrs,equipment:equip,
   skill_rewards:skillRewards,inventory:inv,item_state:ist},
  enemies:enemyRows,effects,weapons,hits:pendingHits.map(h=>({...h})),ack:hostAttack?hostAttack.snapshot().ack:0,
  active_keys:targets?[...targets].sort():[],attacks:CONFIG.role==='host'?attackOutbox.map(a=>
   a.target.startsWith('dynamic:')&&(!targets||!targets.has(a.target))
    ?{...RoleTrialCore.keyOf(a),target:a.target,cancelled:true}:{...a}):[],
  receipts:(CONFIG.role==='host'?hitReceipts:attackReceipts).map(r=>({...r})),target_pose:targetingPose,
  facts,
  bars:CONFIG.role==='host'&&CONFIG.boss_bars?readBars():null,casts:hostAttack?hostAttack.snapshot().casts:[],
  absorption:(absorption&&combatOpen&&targets&&targets.size)?absorption.snapshot(targets):null};
}
function applyRendezvous(command){
 if(command.resource!==CONFIG.frame_resource){cleanup('encounter rendezvous');return;}
 if(lastRendezvous===command.command_id)return;
 const body=ptr(CONFIG.body.addr),visual=ptr(CONFIG.visual.addr);
 if(!valid(body,CONFIG.body)||!valid(visual,CONFIG.visual))throw new Error('rendezvous original player expired');
 if(command.encounter_id&&command.encounter_id!=='initial-join'){
  const boss=typeof normalBossById!=='undefined'&&normalBossById?normalBossById.get(command.encounter_id):null;
  if(boss&&typeof ensureBossIntroSettled==='function')ensureBossIntroSettled(boss);
  if(typeof releaseCutsceneLock==='function')releaseCutsceneLock();
 }
 const dx=visual.add(0x4c).readS32()-body.add(0x4c).readS32(),dy=visual.add(0x54).readS32()-body.add(0x54).readS32();
 position(body,command.x,command.y);position(visual,command.x+dx,command.y+dy);lastRendezvous=command.command_id;
 send({kind:'native_encounter_rendezvous_applied',role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource,
  encounter_id:command.encounter_id,command_id:command.command_id,x:command.x,y:command.y});
}
function cleanup(why){
 if(closing)return;closing=true;cleanReason=why;
 if(typeof releaseBossPlayerDownPolicy==='function')releaseBossPlayerDownPolicy();
 if(typeof releaseLeaveRoomJumpSeals==='function')releaseLeaveRoomJumpSeals();
 if(typeof releaseRegularEnemySeals==='function')releaseRegularEnemySeals();
 if(typeof releaseNormalBossVisualPoses==='function')releaseNormalBossVisualPoses();
 if(typeof releaseEncounterBossPoses==='function')releaseEncounterBossPoses();
 if(typeof releaseCompanionPoses==='function')releaseCompanionPoses();
 if(guide)guide.hide();
 if(hostAttack)hostAttack.cleanup();
 if(dualTarget)dualTarget.stop();
 if(bossAggro)bossAggro.reset();
 if(worldInterest)worldInterest.stop();
 if(switchFacts){switchFacts.restore();switchFacts.stop();}
 if(typeof saveGuard!=='undefined'&&saveGuard){saveGuard.restore();saveGuard.stop();}
 if(CONFIG.enemy_attack_replay&&CONFIG.role==='client'){
  for(const r of owned.filter(r=>r.oi===899&&inTable(r)&&!r.queued&&!(r.p.add(0x7c).readU16()&1))){
   unregisterAttack(r);
  }
 }
 for(const r of remoteBars.values())retire(r);remoteBars.clear();
 for(const r of remoteWeapons.values())retire(r);remoteWeapons.clear();
 for(const b of barOriginals.values())if(b.visible&&inTable(b.p))show(b.p);barOriginals.clear();
 if(typeof retireAllClientWaveEnemies==='function')retireAllClientWaveEnemies(true);
 if(typeof retireAllClientNormalBosses==='function')retireAllClientNormalBosses(true,true);
 if(skillEffects)skillEffects.stop();
 if(enemyProvenance)enemyProvenance.stop();
 if(absorption)absorption.stop();
 if(sharedGrants)sharedGrants.stop();
 if(restObserver)restObserver.stop();
 if(encounterObserver)encounterObserver.stop();
 pendingEncounterCommands.length=0;pendingLiveOutcomes.length=0;pendingRescuePrelude=null;
 for(const m of masked){m.p.writeU16((m.p.readU16()&~0x4000)|(m.value&0x4000));}
 for(const b of conditionBackups)b.p.writeByteArray(b.raw);
 send({kind:'mask_journal_cleared',role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource});
 try{observeDeath();}catch(error){}
 for(const {r,hp}of healthBackups.values())if(!r.queued&&inTable(r)&&hp>=1&&!(lethalFor(r)&&combatHP(r)<=0&&deathObserved.has(r.id))){try{setHP(r,hp);}catch(error){}}
 for(const {r,flags,absorbed}of lifecycleBackups.values())if(!r.queued&&inTable(r)&&combatHP(r)>0){
  const offset=r.p.add(0x80).readU32();r.p.add(offset+0x68).writeU32(flags);const timer=ensureValueCell(r.p,43);numericCell(timer);timer.writeU32(0);timer.add(8).writeS32(absorbed);
 }
 for(const {r,phase}of phaseBackups.values())if(!r.queued&&inTable(r)&&!(lethalFor(r)&&combatHP(r)<=0))try{setNumber(r.p,2,phase);}catch(error){}
 // Restore any live originals before stop() queues the encounter-owned actors
 // for destruction. A queued actor is no longer an HP write destination.
 if(encounterAdapter)encounterAdapter.stop();
 for(const r of owned)retire(r);
 send({kind:'trial_cleanup_requested',role:CONFIG.role,reason:why,restored_npc_groups:masked.length,restored_health:healthBackups.size,restored_phase:phaseBackups.size});
}
function finish(){
 if(complete||owned.some(inTable))return;
 let rendezvousDestination=null;
 if(cleanReason==='encounter rendezvous'&&pendingRendezvous&&pendingRendezvous.resource!==CONFIG.frame_resource){
  rendezvousDestination=pendingRendezvous.resource;
  const expression=rh.add(0x530).readPointer(),depth=rh.add(0x52c).readS32();
  try{rendezvousAction.writeByteArray(NativeEventCore.frameAction(rendezvousDestination));gotoFrame(rendezvousAction);}
  finally{rh.add(0x530).writePointer(expression);rh.add(0x52c).writeS32(depth);}
  if(rh.add(0x30).readS16()!==3||rh.add(0x38).readU32()!==(0x8000|rendezvousDestination))throw new Error('encounter rendezvous travel was not acknowledged');
 }
 complete=true;
 const healthOutcomes=[...healthBackups.values()].map(b=>{
  const carrier=typeof healthRecord==='function'?healthRecord(b.r):b.r;
  const alive=!b.r.queued&&inTable(b.r)&&(!carrier||(!carrier.queued&&inTable(carrier)));
  const hp=alive?combatHP(b.r):null;
  const disposition=!alive?'expired':hp===b.hp?'restored':lethalFor(b.r)&&hp<=0&&deathObserved.has(b.r.id)?'preserved_dead':'mismatch';
  return {target:b.r.id,initial:b.hp,current:hp,disposition};
 });
 send({kind:'complete',role:CONFIG.role,reason:cleanReason,owned_remaining:0,received,applied,local_hits:localHits,host_commits:hostCommits,
  epoch:CONFIG.epoch,hit_sequence:hitSequence,attack_sequence:attackSequence,combat_generation:combatGeneration,combat_open:combatOpen,
  operation_journal:operationJournal.summary(),reconciliation_unresolved:operationJournal.summary().counts.awaiting_reconciliation,
  reconciled_hits:reconciledHits.map(h=>({...RoleTrialCore.keyOf(h),target:h.target,outcome:h.outcome,receipt:h.receipt,reason:h.reason})),
  reconciled_attacks:reconciledAttacks.map(a=>({...RoleTrialCore.keyOf(a),target:a.target,outcome:a.outcome,receipt:a.receipt,reason:a.reason})),
  all_client_events_disabled:false,local_player_controller:'original',restored_groups:masked.every(m=>(m.p.readU16()&0x4000)===(m.value&0x4000)),
  restored_conditions:conditionBackups.every(b=>{const old=new Uint8Array(b.raw),now=new Uint8Array(b.p.readByteArray(16));return old.every((v,i)=>v===now[i]);}),
  ...(worldInterest?{restored_interest:worldInterest.summary().restored_flags&&worldInterest.summary().viewport_depth===0,
    world_interest:worldInterest.summary()}:{}),
  restored_health:healthOutcomes.every(o=>o.disposition!=='mismatch'),health_outcomes:healthOutcomes,
  restored_phase:[...phaseBackups.values()].every(b=>b.r.queued||!inTable(b.r)||(lethalFor(b.r)&&combatHP(b.r)<=0)||number(b.r.p,2)===b.phase),
  dual_target:dualTarget?{...dualTarget.summary(),boss_aggro:bossAggro?bossAggro.summary():null}:null,
  world_facts:switchFacts?switchFacts.summary():null,
  sync_mode:typeof syncMode==='undefined'?null:syncMode,save_guard:(typeof saveGuard!=='undefined'&&saveGuard)?saveGuard.summary():null,
  boss_bars:counterPresentation?{...counterPresentation.summary(),remote:remoteBars.size,hidden:barOriginals.size,updates:barUpdates}:null,
  encounter_observer:encounterObserver?encounterObserver.summary():null,
  encounter_adapter:encounterAdapter?encounterAdapter.summary():null,
  guide:typeof guide==='undefined'?null:guide?guide.summary():null,
  preserved_dead:[...healthBackups.values()].filter(b=>inTable(b.r)&&lethalFor(b.r)&&combatHP(b.r)<=0).map(b=>b.r.id),
  targets:targets?[...targets].sort():[],encounter:authority?authority.summary():null,enemy_attacks_replayed:attacksReplayed,
  death_observed:[...deathObserved],corpse_observed:[...corpseObserved],skill_effects:skillEffects?skillEffects.summary():null,absorption:absorption?absorption.summary():null,host_attack:hostAttack?hostAttack.summary():null,
  enemy_provenance:enemyProvenance?enemyProvenance.summary():null,performance:{...nativeMetrics}});
}
const birthHook=initSafe(()=>{
 const birthRelevantOis=new Set([
  ...enemyMarkerOis,...attackOis,...dynamicActorOis,
  ...[...encounterById.values()].flatMap(p=>(p.native_plan&&p.native_plan.combat_ois)||[]),
  ...waveSpawners.map(w=>w.enemy_oi),
  ...normalBosses.map(b=>b.main_oi),
  ...normalBossAttackGroups.flatMap(g=>[...(g.created||[]).map(c=>c.oi),...(g.trigger?[g.trigger.oi]:[])]),
 ]);
 if(CONFIG.enemy_attack_replay){birthRelevantOis.add(899);birthRelevantOis.add(900);}
 return Interceptor.attach(game.base.add(0x26390),{onEnter(){
  this.active=false;this.birthWatch=false;this.listenerHits=null;
  if(closing||complete||!current())return;
  const oi=this.context.edx.toInt32()&0xffff,hfii=this.context.ecx.toInt32()&0xffff;
  let hits=null;
  for(let i=0;i<createListeners.length;i++){
   const L=createListeners[i];
   if(!L.active||(L.ois&&!L.ois.has(oi)))continue;
   const state=L.onEnter?L.onEnter(oi,hfii):null;
   if(L.onLeave&&(state!==null||!L.onEnter)){
    if(!hits)hits=[];
    hits.push({L,state});
   }
  }
  const watch=birthRelevantOis.has(oi)||!!encounterCapture||!!encounterReplayCapture;
  if(!hits&&!watch)return;
  this.active=true;this.birthWatch=watch;this.listenerHits=hits;
 },onLeave(result){
  if(!this.active||closing||complete)return;
  const slot=result.toInt32();if(slot<0||slot>=rh.add(0x40).readU32())return;
  try{const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();if(p.isNull())return;
   const hits=this.listenerHits;
   if(hits)for(let i=0;i<hits.length;i++)if(hits[i].L.active)hits[i].L.onLeave(slot,p,hits[i].state);
   if(!this.birthWatch)return;
   const oi=p.add(0x12).readU16();
   if(captureEncounterCreation(p))return;
   if(CONFIG.enemy_attack_replay&&CONFIG.role==='client'&&targets&&oi===899&&!busy){
    const stray=record(p);ownNativeAttack(stray);retire(stray);
    send({kind:'trial_client_stray_attack_suppressed',role:CONFIG.role,group:rh.add(0xe0).readPointer().sub(program).toUInt32()});
    return;
   }
   if(CONFIG.enemy_attack_replay&&CONFIG.role==='client'&&oi===900&&CONFIG.npc_attack_child_groups.includes(rh.add(0xe0).readPointer().sub(program).toUInt32())&&selectedAttackParent()){
    ownNativeAttack(record(p));send({kind:'trial_enemy_attack_graphic_owned',role:CONFIG.role,slot:p.readS16(),generation:p.add(0x1a).readU16()});
   }
   registerEncounterBirth(p);
   if(typeof registerWaveBirth==='function'&&!busy&&registerWaveBirth(p))return;
   if(typeof registerNormalBossBirth==='function'&&!busy&&registerNormalBossBirth(p))return;
   if(enemyMarkerOis.has(oi)){if(!busy)registerEnemy(p);}else captureAttack(p,oi);}
  catch(error){send({kind:'probe_error',role:CONFIG.role,error:String(error)});cancelled=true;}
 }});
});
const damageHook=initSafe(()=>Interceptor.attach(game.base.add(0x1e1a0),{onEnter(args){
 this.observation=null;this.observations=null;if(!current()||closing||!combatOpen||!targets||!allowedActions.has(args[0].toString()))return;
 if(hostAttack){this.attackSource=hostAttack.source();this.observations=[];for(const r of enemies.values())if(inTable(r)&&combatHP(r)>0){rememberHealth(r);this.observations.push({r,before:combatHP(r)});}return;}
 /* One native subtract entry can land on several armed enemies (an area or a
  * multi-hit skill), so the whole armed living set is observed, not one record. */
 this.observations=[];for(const r of armedRecords()){const before=combatHP(r);if(before>0){rememberHealth(r);this.observations.push({r,before});}}
},onLeave(){
 if(hostAttack&&this.observations&&!closing){for(const {r,before}of this.observations){if(!inTable(r))continue;const after=combatHP(r);if(after>=before)continue;const lethal=lethalFor(r),result=RoleTrialCore.normalize(before,after,lethal,enemyHpScale);setHP(r,CONFIG.role==='client'?before:result.hp);localHits++;send({kind:'host_attack_native_hit',role:CONFIG.role,owner:CONFIG.role==='client'?'client_local_not_authority':this.attackSource?'p2':'p1',target:r.id,before,native_after:after,after:CONFIG.role==='client'?before:result.hp,raw_damage:result.damage,source:this.attackSource?{oi:this.attackSource.oi,slot:this.attackSource.num,generation:this.attackSource.creation_id}:null,minimum_hp:lethal?0:1});}return;}
 if(!this.observations||closing)return;
 try{
  for(const {r,before}of this.observations){
   if(!inTable(r))continue;const after=combatHP(r);if(after>=before)continue;
   const result=RoleTrialCore.normalize(before,after,lethalFor(r),enemyHpScale),weapon=globals()(34);localHits++;
   if(CONFIG.role==='host'){setHP(r,result.hp);if(result.hp<=0&&lethalFor(r))noteLethalDeath(r);if(bossAggro&&isBossTargetRecord(r)&&result.damage>0)bossAggro.recordDamage(r.id,'host',result.damage);send({kind:'trial_host_hit_committed',target:r.id,weapon,before,after:result.hp,raw_damage:result.damage,would_kill:result.would_kill});}
   else{setHP(r,before);if(r.normal_boss)triggerClientNormalBossHitFlash(r);if(pendingHits.length>=((CONFIG&&CONFIG.max_pending_hits)||64)){combatOpen=false;const closed=closeOperations('hit receipt queue full');
    send({kind:'trial_hit_snapshot_required',role:CONFIG.role,target:r.id,generation:combatGeneration,resource:CONFIG.frame_resource,...closed});break;}
    const h=operation('hit',++hitSequence,{target:r.id,damage:result.damage,weapon});pendingHits.push(h);send({kind:'trial_hit_proposed',...h,client_hp_restored:before});}
  }
 }catch(error){send({kind:'probe_error',role:CONFIG.role,error:String(error)});cancelled=true;}
}}));
const tickHook=initSafe(()=>Interceptor.attach(game.base.add(0x27a50),{onEnter(){
 this.ours=false;if(busy||complete||!current())return;this.ours=true;busy=true;
 try{
  if(closing)return;
  if(cancelled){cleanup('cancelled');return;}
   if(presencePending){const p=presencePending;presencePending=null;if(!p.present){pendingSnapshot=null;dropRemotePresentation();}}
   if(pendingBossWarp){
    const bw=pendingBossWarp;pendingBossWarp=null;
    const owner=ptr(CONFIG.global_owner),arr=owner.add(0x268).readPointer();
    for(const [idx,val]of (bw.globals||[])){const cell=arr.add(idx*16);numericCell(cell);cell.writeU32(0);cell.add(8).writeS32(val);}
    if(bw.resource!==CONFIG.frame_resource||bw.reload_same_frame){
     pendingRendezvous={command_id:bw.command_id,encounter_id:'boss-warp',resource:bw.resource,session_id:CONFIG.trial,target_role:CONFIG.role,x:bw.x,y:bw.y};
     if(bw.resource===CONFIG.frame_resource){
      const expression=rh.add(0x530).readPointer(),depth=rh.add(0x52c).readS32();
      try{rendezvousAction.writeByteArray(NativeEventCore.frameAction(bw.resource));gotoFrame(rendezvousAction);}
      finally{rh.add(0x530).writePointer(expression);rh.add(0x52c).writeS32(depth);}
      pendingRendezvous=null;cleanup('native travel');return;
     }
    }else if(lastBossWarpId!==bw.command_id){
     lastBossWarpId=bw.command_id;
     const body=ptr(CONFIG.body.addr),visual=ptr(CONFIG.visual.addr);
     if(valid(body,CONFIG.body)&&valid(visual,CONFIG.visual)){
      const dx=visual.add(0x4c).readS32()-body.add(0x4c).readS32(),dy=visual.add(0x54).readS32()-body.add(0x54).readS32();
      position(body,bw.x,bw.y);position(visual,bw.x+dx,bw.y+dy);
      send({kind:'native_boss_warp_landed',role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource,command_id:bw.command_id,x:bw.x,y:bw.y});
     }
    }
   }
   if(pendingRendezvous){applyRendezvous(pendingRendezvous);if(closing)return;pendingRendezvous=null;}
   if(pendingSnapshot){const s=pendingSnapshot;pendingSnapshot=null;applyWorldSnapshot(s);}
   if(pendingCoopRest){
    pendingCoopRest=false;
    if(CONFIG.role==='host')regularRestResetPending=true;
    try{
     const healthBar=ptr(CONFIG.player_health_bar.addr);
     if(valid(healthBar,CONFIG.player_health_bar)&&originalPlayerHp()>0){
      const maxHp=healthBar.add(0x2ac).readS32();
      if(Number.isInteger(maxHp)&&maxHp>0)originalLivesPointer().writeS32(~maxHp);
     }
     const owner=ptr(CONFIG.global_owner),arr=owner.add(0x268).readPointer(),maxMp=globals()(4);
     if(Number.isInteger(maxMp)&&maxMp>=0){const mpCell=arr.add(3*16);numericCell(mpCell);mpCell.writeU32(0);mpCell.add(8).writeS32(maxMp);}
     if(CONFIG.rest_config&&CONFIG.rest_config.flags){
      const st=ptr(CONFIG.rest_config.flags.addr);
      if(valid(st,CONFIG.rest_config.flags)&&safeNumber(st,14)<=0)setWaveAV(st,14,60);
     }
     send({kind:'cooperate_rest_applied',role:CONFIG.role,resource:CONFIG.frame_resource,epoch:CONFIG.epoch,hp:originalPlayerHp(),mp:globals()(3)});
    }catch(error){send({kind:'cooperate_rest_failed',role:CONFIG.role,resource:CONFIG.frame_resource,epoch:CONFIG.epoch,error:String(error)});}
   }
   applyDeferredSnapshots();
  if(CONFIG.max_ms>0&&Date.now()-began>CONFIG.max_ms){cleanup('duration elapsed');return;}
  if(rh.add(0x30).readS16()!==0){cleanup('native travel');return;}
  const loop=rh.add(0xd0).readU32();if(loop===lastLoop)return;lastLoop=loop;prune();if(skillEffects)skillEffects.prune();if(enemyProvenance)enemyProvenance.prune();
  if(!started){
   if(roleRestoration){try{if(!roleRestoration.restore()){cancelled=true;cleanup('native role restoration failed');return;}}catch(error){send({kind:'native_role_restore_failed',role:CONFIG.role,restore_id:CONFIG.role_restore.plan.restore_id,native_epoch:CONFIG.epoch,error:String(error)});cancelled=true;cleanup('native role restoration failed');return;}}
   // Restore teleports the host inside an encounter after the init hold ran outside it; re-hold so the original intro cannot fire and reject the restored combat phase.
   if(encounterAdapter&&roleRestoration&&CONFIG.role==='host')holdIntroIfAlreadyInside();
   started=true;if(guide&&!guideStarted){guide.start();guideStarted=true;}send({kind:'trial_started',role:CONFIG.role,all_client_events_disabled:false,local_player_controller:'original'});
  }
  if(encounterAdapter){
   encounterAdapter.poll();
   const notes=pendingLiveOutcomes.splice(0);
   for(const command of notes){
    try{encounterAdapter.noteLive(command);}
    catch(encErr){send({kind:'native_encounter_command_skipped',role:CONFIG.role,phase:'noteLive',command_id:command&&command.command_id,error:String(encErr)});}
   }
   const commands=pendingEncounterCommands.splice(0);
   for(const command of commands){
    try{
     const rec=encounterAdapter.apply(command);
     if(CONFIG.role==='client'&&rec&&rec.outcome==='applied'&&rec.phase==='combat'&&typeof releaseCutsceneLock==='function')releaseCutsceneLock();
    }catch(encErr){send({kind:'native_encounter_command_skipped',role:CONFIG.role,phase:'apply',command_id:command&&command.command_id,error:String(encErr)});}
   }
   releaseIntroHold();
  }
  if(pendingRescuePrelude){const command=pendingRescuePrelude;pendingRescuePrelude=null;applyRescuePrelude(command);}
  if(rescuePreludeLive)finishRescuePrelude();
  if(sharedGrants)sharedGrants.step();
  if(typeof saveGuard!=='undefined'&&saveGuard&&typeof saveGuard.poll==='function')saveGuard.poll();
  /* Acceptance itself is the only verified rest transition. AV14 is checked at
   * the accepted write, not assumed to be a countdown with an end event. */
  const restAccepted=restObserver?restObserver.poll():null;
  if(CONFIG.role==='host'&&restAccepted)regularRestResetPending=true;
  if(hostAttack)hostAttack.step(peer);else activate();
  publishMaskJournal();
  try{syncPeer();}catch(syncErr){send({kind:'trial_sync_peer_warning',role:CONFIG.role,error:String(syncErr)});}
  updateGuide();
  sampleRemoteLightOrbs();if(typeof stepClientNormalBossPoses==='function')stepClientNormalBossPoses(false,false);if(typeof stepClientEncounterBosses==='function')stepClientEncounterBosses(false);if(typeof stepClientRegularPoses==='function')stepClientRegularPoses(false);if(typeof stepHostRegularEnemies==='function')stepHostRegularEnemies();if(typeof stepHostWaveSpawners==='function')stepHostWaveSpawners();if(typeof stepHostNormalBosses==='function')stepHostNormalBosses();if(typeof stepBossPlayerDownPolicy==='function')stepBossPlayerDownPolicy();if(typeof stepBossAggro==='function')stepBossAggro();syncDeadCompanionPoses();observeOriginalPlayer();observeDeath();if(absorption&&combatOpen)absorption.step(peer);if(retiredNativeKeys.size>64&&loop%60===0)retiredNativeKeys.clear();const bossCadence=typeof hostBossUrgentCadence==='function'?hostBossUrgentCadence():{urgent:false,snapCap:3};const hasOrbUsePending=combatOpen&&lightOrbSync.exportPeerUses().length>0;const snapStep=Math.min((pendingHits.length>0||attackOutbox.length>0||hasOrbUsePending)?2:3,bossCadence.snapCap);if(!lastSnapshot||lastSnapshot.combat_generation!==combatGeneration||bossCadence.urgent||loop%snapStep===0){try{const nextSnap=snapshot();RoleTrialCore.validate(nextSnap,CONFIG,CONFIG.role,peerEpoch);lastSnapshot=nextSnap;snapshot._validateFailures=0;send({kind:'trial_state',state:lastSnapshot});}catch(snapErr){snapshot._validateFailures=(snapshot._validateFailures||0)+1;send({kind:'trial_snapshot_skipped',role:CONFIG.role,consecutive:snapshot._validateFailures,error:String(snapErr)});if(snapshot._validateFailures>=10)throw snapErr;}}
  if(dualTarget&&loop%120===0)send({kind:'trial_targeting_state',role:CONFIG.role,...dualTarget.summary(),boss_aggro:bossAggro?bossAggro.summary():null});
  if(worldInterest&&loop%120===0)send({kind:'trial_interest_state',role:CONFIG.role,...worldInterest.summary()});
 }catch(error){send({kind:'probe_error',role:CONFIG.role,error:String(error),stack:error.stack||''});cancelled=true;try{cleanup('adapter error');}catch(e){send({kind:'cleanup_error',role:CONFIG.role,error:String(e)});}}
 finally{busy=false;}
},onLeave(){if(this.ours&&closing)try{finish();}catch(error){send({kind:'cleanup_error',role:CONFIG.role,error:String(error)});}}}));
const destructionHook=(typeof initSafe==='function'?initSafe:fn=>fn())(()=>Interceptor.attach(game.base.add(0x26bf0),{onEnter(){
 this.ours=false;if(complete||!started||!current())return;const slot=this.context.ecx.toInt32(),r=owned.find(r=>r.num===slot&&inTable(r));
 // Client fresh-save protection: when a traversal/movement artifact (e.g. OI 623
 // Plunge Attack, OI 1774 Double Jump, OI 1840 Dive) is picked up and destroyed
 // near Client, promote it from temporarily borrowed -> permanently owned so
 // Client's statue save & disconnect restore never erase a legitimately earned skill.
 if(!(typeof closing!=='undefined'&&closing)&&CONFIG.role==='client'&&typeof saveGuard!=='undefined'&&saveGuard&&typeof saveGuard.markAbilityEarned==='function'&&typeof MOVEMENT_ARTIFACT_OI_TO_AV!=='undefined'){
  try{
   const cap=rh.add(0x40).readU32();
   if(slot>=0&&slot<cap){
    const obj=rh.add(0x1278).readPointer().add(slot*8).readPointer();
    if(obj&&!obj.isNull()){
     const objOi=obj.add(0x12).readU16();
     const abilityAv=MOVEMENT_ARTIFACT_OI_TO_AV[objOi];
     if(Number.isInteger(abilityAv)){
      const body=ptr(CONFIG.body.addr);
      if(valid(body,CONFIG.body)){
       const dx=Math.abs(obj.add(0x4c).readS32()-body.add(0x4c).readS32());
       const dy=Math.abs(obj.add(0x54).readS32()-body.add(0x54).readS32());
       if(dx<=180&&dy<=180)saveGuard.markAbilityEarned(abilityAv);
      }
     }
    }
   }
  }catch(error){}
 }
 // Native attack objects retire normally after contact/expiry. Only a private
 // detached context or the original player disappearing ends this session.
 if(hostAttack&&r&&!r.hidden&&(r.oi===1631||r.oi===1629)){r.queued=true;return;}
 if(CONFIG.enemy_attack_replay&&r&&!r.hidden&&(r.oi===899||r.oi===900)){r.queued=true;return;}
 if(r&&r.interactive_orb&&!r.hidden){
  if(typeof lightOrbSync!=='undefined'&&r.remote_effect_id!==undefined){
   try{lightOrbSync.observeRemote(r.remote_effect_id,safeNumber(r.p,1),getFlagBit(r.p,30),true);}catch(error){}
  }
  r.queued=true;
  if(typeof consumedRemoteOrbs!=='undefined'&&r.remote_effect_id!==undefined){
   consumedRemoteOrbs.add(r.remote_effect_id);
   if(remoteEffects.get(r.remote_effect_id)===r){
    remoteEffects.delete(r.remote_effect_id);
    if(r.skill)send({kind:'trial_remote_skill_destroyed',role:CONFIG.role,id:r.remote_effect_id,skill:{...r.skill}});
   }
  }
  return;
 }
 if(r&&r.encounter_attack&&EncounterAttackCore.naturalDestruction(r)){r.queued=true;if(encounterActors.get(r.num)===r)encounterActors.delete(r.num);return;}
 if(r&&r.encounter_companion&&!r.hidden){r.queued=true;if(typeof companionPoseMirrored!=='undefined')companionPoseMirrored.delete(r.num+':'+r.creation_id);if(typeof encounterVisualMirrored!=='undefined')encounterVisualMirrored.delete(r.num+':'+r.creation_id);if(encounterActors.get(r.num)===r)encounterActors.delete(r.num);return;}
 // Boss bodies and encounter gates are ordinary attached world actors. Their
 // source-driven expiry/death does not mean a private player context was lost.
 if(r&&!r.hidden&&r.spawn&&encounterById.has(r.spawn.parent_id)){
  r.queued=true;if(encounterActors.get(r.num)===r)encounterActors.delete(r.num);return;
 }
 if(r&&(r.wave_enemy||r.wave_companion)&&!r.hidden){
  r.queued=true;
  if(r.wave_enemy){
   if(enemies.get(r.num)===r)enemies.delete(r.num);
   if(typeof waveEnemies!=='undefined'&&waveEnemies.get(r.id)===r)waveEnemies.delete(r.id);
   if(typeof waveRetiredIds!=='undefined')waveRetiredIds.add(r.id);
   if(targets)targets.delete(r.id);
  }
  return;
 }
 if(r&&(r.normal_boss||r.normal_boss_companion)&&!r.hidden){
  r.queued=true;
  if(typeof normalBossVisualMirrored!=='undefined')normalBossVisualMirrored.delete(r.num+':'+r.creation_id);
  if(typeof normalBossHitboxMirrored!=='undefined')normalBossHitboxMirrored.delete(r.num+':'+r.creation_id);
  if(r.normal_boss){
   if(enemies.get(r.num)===r)enemies.delete(r.num);
   if(typeof normalBossRecords!=='undefined'&&normalBossRecords.get(r.id)===r)normalBossRecords.delete(r.id);
   if(typeof normalBossDefeated!=='undefined'&&normalBossDefeated.get(r.normal_boss_id)===r)normalBossDefeated.delete(r.normal_boss_id);
   if(typeof normalBossRetiredIds!=='undefined'){
    // On Client, a living normal Boss destroyed natively (e.g. R14 Bloated Root
    // G22421 room-wipe when Client revives away from the room) must NOT be
    // permanently blacklisted: syncNormalBosses must re-spawn it if Host's Boss
    // is still alive.
    let nativeDefeated=false;
    try{nativeDefeated=(typeof combatHP==='function'&&combatHP(r)<=0)||(typeof getFlagBit==='function'&&(getFlagBit(r.p,4)||getFlagBit(r.p,13)));}catch(error){}
    if(CONFIG.role!=='client'||nativeDefeated)normalBossRetiredIds.add(r.id);
   }
   if(targets)targets.delete(r.id);
  }
  return;
 }
 const local=[CONFIG.body,CONFIG.visual].some(e=>e.num===slot&&valid(ptr(e.addr),e));if((!r||r.queued)&&!local)return;
 try{for(const item of owned)if(inTable(item))reinsert(item);if(r)r.queued=true;cleanup('native frame destruction');this.ours=true;}
 catch(error){send({kind:'cleanup_error',role:CONFIG.role,error:String(error)});}
},onLeave(){if(this.ours)finish();}}));
rpc.exports={accept(data){
 if(closing||complete||!peerAuthorized)return false;RoleTrialCore.validate(data,CONFIG,CONFIG.role==='host'?'client':'host');
 /* Sequence numbers restart with native objects; epoch and combat acknowledgements
  * do not. Late packets from an older lifetime are harmless no-ops. */
 if(data.epoch<peerEpoch||data.epoch===peerEpoch&&data.sequence<=peerSequence)return false;
 if(combatOpen&&data.combat_generation!==combatGeneration)return false;
 peer=data;peerSequence=data.sequence;peerEpoch=data.epoch;peerKnown=true;peerVisible=data.resource===CONFIG.frame_resource;received++;return true;
},control(command){
 if(!command||Object.keys(command).sort().join(',')!=='targets'||!Array.isArray(command.targets))throw new Error('invalid trial target control');
 const list=command.targets;
 if(!list.length||list.length>64||new Set(list).size!==list.length||list.some(id=>typeof id!=='string'||!markerById.has(id)&&!recordFor(id)))throw new Error('invalid trial target list');
 if(list.some(id=>{const r=recordFor(id);if(r&&r.spawn)return !coopFor(r);const m=markerById.get(id);return !m||!m.coop_enabled||enemyLifecycle&&!m.capabilities.phases;}))throw new Error('family is not authorized for shared combat');
 if(hostAttack&&list.some(id=>recordFor(id)&&recordFor(id).spawn))throw new Error('legacy attack replay does not bind dynamic encounter actors');
 if(targets&&hostAttack)throw new Error('attack replay targets cannot change');
 if(hostAttack){targets=new Set(list);hostAttack.arm();return true;}
 const nextTargets=[...new Set([...(targetsPending||[]),...list.filter(id=>!targets||!targets.has(id))])];
 if(nextTargets.length)targetsPending=nextTargets;
 return true;
},presence(command){
  if((typeof closing!=='undefined'&&closing)||(typeof complete!=='undefined'&&complete))return false;
  if(!command||typeof command.present!=='boolean'||Object.keys(command).some(k=>!['present','role','resource','epoch','peer_state'].includes(k)))throw new Error('invalid presence command');
  if(command.role!==undefined&&command.role!==(CONFIG.role==='host'?'client':'host'))throw new Error('presence role differs');
  if(!command.present){
   const closed=closeOperations('presence lost');
   peerAuthorized=false;peerKnown=false;peerVisible=false;combatOpen=false;snapshotApplied=null;pendingSnapshot=null;snapshotBatches.clear();peer=null;targets=null;targetsPending=null;authority=null;
   hitSequence=0;attackSequence=0;hitReceipts.length=0;attackReceipts.length=0;
   presencePending={present:false};
   send({kind:'trial_peer_absent',role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource,
    unreconciled_hits:closed.hits,cancelled_attacks:closed.attacks,kinds:reconciledHits.map(h=>h.outcome)});
   return true;
  }
  const warm=command.peer_state!==undefined&&command.peer_state!==null?command.peer_state:null;
  if(warm)RoleTrialCore.validate(warm,CONFIG,CONFIG.role==='host'?'client':'host');
  peerAuthorized=true;peerKnown=true;peerVisible=command.resource===CONFIG.frame_resource;combatOpen=false;
  if(warm){
   if(!peer||warm.epoch>peerEpoch||(warm.epoch===peerEpoch&&warm.sequence>peerSequence)){
    peer={...warm,sequence:-1};peerEpoch=warm.epoch;peerSequence=-1;lastPeerApplied=-2;
   }
  }
  send({kind:'trial_peer_ready',role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource,peer_epoch:peer?peer.epoch:null,peer_sequence:peer?peer.sequence:null});
  return true;
 },encounter(command){
  if(!encounterAdapter||!command||pendingEncounterCommands.length>=64)throw new Error('invalid encounter command queue');
  if(command.transition==='players_defeated')throw new Error('heal settlement cannot be applied directly');
  pendingEncounterCommands.push(command);return true;
 },liveOutcome(command){
  if(!encounterAdapter||!command||pendingLiveOutcomes.length>=64)throw new Error('invalid live outcome command');
  if(command.transition!=='players_defeated')throw new Error('live outcome is only the rescue settlement');
  pendingLiveOutcomes.push(command);return true;
 },sharedGrant(command){return sharedGrants?sharedGrants.accept(command):false;},chestSwitches(command){
  if(switchFacts&&command&&Array.isArray(command.indexes))switchFacts.learn(command.indexes);return true;
 },rescuePrelude(command){
  if(!encounterAdapter||!command)throw new Error('invalid rescue prelude command');
  if(pendingRescuePrelude&&pendingRescuePrelude.command_id!==command.command_id)throw new Error('another rescue prelude is already pending');
  pendingRescuePrelude=command;return true;
 },rendezvous(command){
  const fields='command_id,encounter_id,resource,session_id,target_role,x,y';
  if(!CONFIG.encounter_rendezvous||!command||Object.keys(command).sort().join(',')!==fields||command.session_id!==CONFIG.trial||
   command.target_role!==CONFIG.role||typeof command.command_id!=='string'||!command.command_id||command.command_id.length>512||
   typeof command.encounter_id!=='string'||!command.encounter_id||!Number.isSafeInteger(command.resource)||command.resource<9||command.resource>14||
   !Number.isSafeInteger(command.x)||!Number.isSafeInteger(command.y)||Math.abs(command.x)>65535||Math.abs(command.y)>65535)throw new Error('invalid encounter rendezvous command');
  if(pendingRendezvous&&pendingRendezvous.command_id!==command.command_id)throw new Error('another encounter rendezvous is already pending');
  pendingRendezvous={...command};return true;
 },cooperateRest(command){
  if(closing||complete||!command||command.resource!==CONFIG.frame_resource||command.epoch!==CONFIG.epoch)return false;
  pendingCoopRest=true;return true;
 },bossWarp(command){
  if(!CONFIG.encounter_rendezvous||!command||command.session_id!==CONFIG.trial||!Number.isSafeInteger(command.resource)||command.resource<9||command.resource>14||
   !Number.isSafeInteger(command.x)||!Number.isSafeInteger(command.y)||Math.abs(command.x)>65535||Math.abs(command.y)>65535||!Array.isArray(command.globals))throw new Error('invalid boss warp command');
  pendingBossWarp={...command,globals:command.globals.map(row=>[Number(row[0]),Number(row[1])])};return true;
 },worldSnapshot(command){
  const baseNames=['session_id','host_epoch','client_epoch','resource','world_revision','population_epoch','generation','entities','attacks','receipts'];
  const fields=[...baseNames,'checksum','chunk_index','chunk_count','total_entities'].sort().join(',');
  if(!command||Object.keys(command).sort().join(',')!==fields||
     command.session_id!==CONFIG.trial||command.host_epoch!==(CONFIG.role==='host'?CONFIG.epoch:peerEpoch)||command.client_epoch!==(CONFIG.role==='client'?CONFIG.epoch:peerEpoch)||
     !Number.isSafeInteger(command.population_epoch)||command.population_epoch<1||command.population_epoch<populationEpoch||
     typeof command.checksum!=='string'||!command.checksum||!Array.isArray(command.entities)||
     !Array.isArray(command.attacks)||command.attacks.length!==0||!Array.isArray(command.receipts)||command.receipts.length>256||
     !Number.isSafeInteger(command.generation)||command.generation<=snapshotGeneration||!Number.isSafeInteger(command.world_revision)||command.world_revision<0||
     !Number.isSafeInteger(command.resource)||command.resource!==CONFIG.frame_resource||
     !Number.isSafeInteger(command.total_entities)||command.total_entities<0||command.total_entities>MAX_SNAPSHOT_ENTITIES||
     !Number.isSafeInteger(command.chunk_count)||command.chunk_count!==Math.max(1,Math.ceil(command.total_entities/SNAPSHOT_CHUNK_SIZE))||
     !Number.isSafeInteger(command.chunk_index)||command.chunk_index<0||command.chunk_index>=command.chunk_count)throw new Error('invalid/stale world snapshot command');
  const expectedPage=command.chunk_index===command.chunk_count-1?command.total_entities-command.chunk_index*SNAPSHOT_CHUNK_SIZE:SNAPSHOT_CHUNK_SIZE;
  if(command.entities.length!==expectedPage)throw new Error('incomplete world snapshot page');
  for(const receipt of command.receipts)RoleTrialCore.validateReceipt(receipt);
  if(combatOpen)throw new Error('world snapshot cannot apply during open combat');
  const key=String(command.generation),identityNames=baseNames.filter(name=>name!=='entities');
  let batch=snapshotBatches.get(key);
  if(!batch){batch={pages:new Array(command.chunk_count),received:0,command};snapshotBatches.set(key,batch);}
  if(batch.command.checksum!==command.checksum||batch.command.chunk_count!==command.chunk_count||batch.command.total_entities!==command.total_entities||
     identityNames.some(name=>JSON.stringify(batch.command[name])!==JSON.stringify(command[name])))throw new Error('mixed world snapshot batch');
  if(batch.pages[command.chunk_index]!==undefined)throw new Error('duplicate world snapshot page');
  batch.pages[command.chunk_index]=command.entities.map(e=>({...e}));batch.received++;
  send({kind:'trial_snapshot_received',role:CONFIG.role,generation:command.generation,resource:command.resource,world_revision:command.world_revision,population_epoch:command.population_epoch,checksum:command.checksum,entities:command.entities.length,chunk_index:command.chunk_index,chunk_count:command.chunk_count,total_entities:command.total_entities,complete:batch.received===command.chunk_count});
  if(batch.received!==command.chunk_count)return true;
  const entities=[];for(const page of batch.pages)entities.push(...page);
  if(entities.length!==command.total_entities)throw new Error('world snapshot total differs');
  snapshotBatches.delete(key);snapshotGeneration=command.generation;populationEpoch=command.population_epoch;
  const complete={};for(const name of baseNames)complete[name]=command[name];
  complete.entities=entities;complete.checksum=command.checksum;
  pendingSnapshot={...complete,entities:entities.map(e=>({...e})),receipts:command.receipts.map(r=>({...r}))};
  return true;
 },combat(command){
  const identity=command&&{session_id:command.session_id,host_epoch:command.host_epoch,client_epoch:command.client_epoch};
  if(!command||typeof command.open!=='boolean'||!Number.isSafeInteger(command.generation)||
     !Number.isSafeInteger(command.resource)||!Number.isSafeInteger(command.world_revision)||command.world_revision<0||
     command.session_id!==CONFIG.trial||command.host_epoch!==(CONFIG.role==='host'?CONFIG.epoch:peerEpoch)||command.client_epoch!==(CONFIG.role==='client'?CONFIG.epoch:peerEpoch))throw new Error('invalid combat generation command');
  if(command.resource!==CONFIG.frame_resource)throw new Error('combat resource differs');
  if(command.open){
   if(!peerKnown||!peerVisible||!peer)throw new Error('combat cannot open before peer/barrier');
   if(command.generation<=combatGeneration)throw new Error('combat generation must increase');
   if(!snapshotApplied||Object.entries(identity).some(([key,value])=>snapshotApplied[key]!==value)||snapshotApplied.generation!==command.generation||snapshotApplied.world_revision!==command.world_revision)throw new Error('snapshot barrier incomplete');
   closeOperations('previous generation closed');
   combatGeneration=command.generation;combatOpen=true;hitSequence=0;attackSequence=0;lastAttackApplied=0;hitReceipts.length=0;attackReceipts.length=0;
   send({kind:'trial_combat_open',role:CONFIG.role,generation:combatGeneration,resource:CONFIG.frame_resource,world_revision:command.world_revision});
   return true;
  }
  combatOpen=false;targets=null;targetsPending=null;authority=null;snapshotApplied=null;pendingSnapshot=null;snapshotBatches.clear();
  const closed=closeOperations('combat generation closed');
  send({kind:'trial_combat_closed',role:CONFIG.role,generation:combatGeneration,resource:CONFIG.frame_resource,world_revision:command.world_revision,
   unreconciled_hits:closed.hits,cancelled_attacks:closed.attacks});
  return true;
 },readCharacterExtras(){if(closing||complete)return null;const g=globals();return {base_max_hp:g(2),weapon:g(34),category:g(6)};},readSafeSpawn(){
  if(closing||complete)return null;
  try{
   const body=ptr(CONFIG.body.addr);if(!valid(body,CONFIG.body))return null;
   const x=body.add(0x4c).readS32(),y=body.add(0x54).readS32(),hp=originalPlayerHp();
   let grounded=true,inCutscene=false,inBossFight=false;
   const pmoRec=CONFIG.platform_observer||(CONFIG.player_combat_observer&&CONFIG.player_combat_observer.platform)||null;
   if(pmoRec&&pmoRec.addr){
    const pmo=ptr(pmoRec.addr);
    if(valid(pmo,pmoRec))grounded=getFlagBit(pmo,25);
   }
   const sys=typeof liveSysflagPtr==='function'?liveSysflagPtr():null;
   if(sys){
    // DAT-verified OI 26 (0システムフラグ): AV[3] is frame-load tick counter (>=5 ready,
    // G128/G133/G1392), AV[4] is menu/pause cooldown (0 ready, G132/G1120/G1392),
    // Flag[22] is シーン開始/シーン終了 cutscene active flag (G12905/G12908),
    // Flag[25] is hub/ending scene lock, AV[20] is auto-walk X, AV[50] is scene dialogue ID.
    const loadTicks=safeNumber(sys,3),menuWait=safeNumber(sys,4);
    inCutscene=(loadTicks<5||menuWait!==0||getFlagBit(sys,22)||getFlagBit(sys,25)||safeNumber(sys,20)!==0||safeNumber(sys,50)!==0);
   }
   if(rescuePreludeLive)inBossFight=true;
   else if(typeof normalBossRecords!=='undefined'){
    for(const r of normalBossRecords.values()){
     if(r&&inTable(r)&&!r.queued&&getFlagBit(r.p,31)){
      try{if(combatHP(r)>0){inBossFight=true;break;}}catch(e){}
     }
    }
   }
   return {x,y,hp,grounded,in_cutscene:inCutscene,in_boss_fight:inBossFight,safe:hp>0&&grounded&&!inCutscene};
  }catch(error){return null;}
 },cancel(){cancelled=true;if(complete)return;if(!started&&!owned.length){cleanup('cancelled before first frame');finish();}},status(){return {started,closing,complete,received,applied,targets:targets?[...targets].sort():[],owned_remaining:owned.filter(inTable).length,last_state:lastSnapshot};},
stop(){if(!complete)throw new Error('trial game-thread cleanup pending; return both games to their maps');
 if(hostAttack)hostAttack.stop();
 for(const h of [birthHook,damageHook,tickHook,destructionHook])if(h)h.detach();return {hooks_detached:true};}};
send({kind:'ready',role:CONFIG.role,all_client_events_disabled:false,stale_load:staleAtLoad});
if(staleAtLoad||loadError)rollbackLoadPatches();
if(staleAtLoad){cleanup('native travel');finish();}
else if(loadError){send({kind:'probe_error',role:CONFIG.role,error:'native load init: '+loadError});cancelled=true;cleanup('adapter error');finish();}
