'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');
function fn(name,next){const start=source.indexOf('function '+name+'('),end=source.indexOf('\n'+next,start);assert(start>=0&&end>start);return source.slice(start,end);}
const applySource=fn('applyEncounterNative','/* The enemy');
const captureSource=fn('captureEncounterCreation','function trackEncounterAttack');
const spec={source_group:13107,offset:3214320,action_offset:3214484};
const app={source_group:13107,groups:[spec]};
function actor(num=5,generation=7){
 const p={address:num*1024+generation,equals(other){return this.address===other.address;},add(offset){return{readS32:()=>offset===0x4c?2223:352,readU32:()=>6,readU16:()=>100};}};
 return{p,num,creation_id:generation,oi:812};
}
function fixture(run){
 const owned=[],retired=[],ctx={encounterCapture:null,encounterReplayCapture:null,
  CONFIG:{encounter_creation_groups:[{...spec,created:[{oi:812,hfii:100}]}]},
  EncounterAttackCore:require('../tools/encounter_attack_core.js'),
  encounterBindings:()=>[],inTable:r=>!r.queued,
  ownNativeAttack:r=>{if(!owned.some(o=>o.num===r.num&&o.creation_id===r.creation_id))owned.push(r);},
  retireEncounterCreated:r=>{retired.push(r);r.queued=true;}};
 ctx.encounterDomain=application=>({run:()=>run(ctx,application)});
 vm.createContext(ctx);vm.runInContext(applySource,ctx);return{ctx,owned,retired};
}
test('actual native constructor accepts independent hook/table wrappers with exact source ordinal',()=>{
 const native=actor(),captured={...native,p:{...native.p}};
 const f=fixture(ctx=>{ctx.encounterCapture.rows.push({r:captured,source_group:13107});return[native];});
 const rows=f.ctx.applyEncounterNative([app],[]);
 assert.equal(rows.length,1);assert.equal(rows[0].source_group,13107);assert.equal(rows[0].action_offset,3214484);
 assert.equal(f.owned[0],native);assert.equal(f.retired.length,0);assert.equal(f.ctx.encounterCapture,null);
});
test('missing reentrant hooks still bind native Boss creation through the exact domain source manifest',()=>{
 const native=actor(),f=fixture(()=>[native]);
 const rows=f.ctx.applyEncounterNative([app],[]);
 assert.equal(rows[0].source_group,13107);assert.deepEqual(f.retired,[]);assert.equal(f.owned[0],native);
});
test('unexpected native creation count rolls back every discovered object',()=>{
 const a=actor(),b=actor(6),f=fixture(()=>[a,b]);
 assert.throws(()=>f.ctx.applyEncounterNative([app],[]),/creation count differs: expected 1, native 2/);
 assert.deepEqual(f.retired,[a,b]);assert.equal(f.ctx.encounterCapture,null);
});

test('actual gate executor validates multiplicity against the very same bindings used for native execution',()=>{
 const rows=Array.from({length:6},(_,i)=>actor(10+i)),parents=[actor(1),actor(2),actor(3)],bindings=new Map([[2136,parents]]);
 let calls=0;
 const f=fixture(()=>rows);
 f.ctx.encounterBindings=()=>{calls++;return bindings;};
 f.ctx.CONFIG.encounter_creation_groups[0].created=[{oi:812,hfii:100,parent_oi:2136},{oi:812,hfii:100,parent_oi:2136}];
 f.ctx.encounterDomain=()=>({run:given=>{assert.equal(given,bindings);return rows;}});
 assert.equal(f.ctx.applyEncounterNative([app],[]).length,6);
 assert.equal(calls,1);assert.equal(f.owned.length,6);assert.equal(f.retired.length,0);
});
test('native failure with error.created retires every partial creation and prior application',()=>{
 const a=actor(),b=actor(6),f=fixture((ctx,application)=>{
  if(application===app){ctx.encounterCapture.rows.push({r:a,source_group:13107});return[a];}
  const error=new Error('synthetic native failure');error.created=[b];throw error;
 });
 assert.throws(()=>f.ctx.applyEncounterNative([app,{...app}],[]),/synthetic native failure/);
 assert.deepEqual(f.retired,[a,b]);assert.equal(f.ctx.encounterCapture,null);
});
test('unknown source and duplicate capture reject without guessing and still roll back',()=>{
 for(const groups of [[99999],[13107,13107]]){
  const a=actor(),b=actor(6),f=fixture(ctx=>{for(const g of groups)ctx.encounterCapture.rows.push({r:a,source_group:g});return groups.length===1?[a]:[a,b];});
  if(groups.length===2)f.ctx.CONFIG.encounter_creation_groups[0].created.push({oi:812,hfii:100});
  assert.throws(()=>f.ctx.applyEncounterNative([app],[]),/provenance identity/);
  assert.equal(f.retired.length,groups.length===1?1:2);
 }
});
test('captured native object is retired even when native discovery fails',()=>{
 const a=actor(),f=fixture(ctx=>{ctx.encounterCapture.rows.push({r:a,source_group:13107});throw new Error('discovery failed');});
 assert.throws(()=>f.ctx.applyEncounterNative([app],[]),/discovery failed/);assert.deepEqual(f.retired,[a]);
});
test('capture maps private shadow offset to an ordinal for both encounter and attack replay',()=>{
 const a=actor(),ctx={encounterCapture:{application:app,rows:[]},encounterReplayCapture:null,record:()=>a,
  rh:{add:offset=>({readPointer:()=>offset===0xe0?{sub:base=>({toUInt32:()=>{assert.equal(base,'shadow');return spec.offset;}})}:'shadow'})}};
 vm.createContext(ctx);vm.runInContext(captureSource,ctx);assert.equal(ctx.captureEncounterCreation(a.p),true);
 assert.equal(ctx.encounterCapture.rows[0].source_group,13107);
 ctx.encounterCapture=null;ctx.encounterReplayCapture={spec,rows:[]};ctx.captureEncounterCreation(a.p);
 assert.equal(ctx.encounterReplayCapture.rows[0].sourceGroup,13107);
 ctx.encounterReplayCapture.spec={...spec,offset:1};ctx.captureEncounterCreation(a.p);
 assert.match(String(ctx.encounterReplayCapture.error),/authorized source/);assert.equal(ctx.encounterReplayCapture.rows[1].sourceGroup,null);
});
test('original Boss births resolve byte offsets through the source group table',()=>{
 const a=actor(),bound=[],ctx={record:()=>a,inTable:()=>true,program:{},
  rh:{add:()=>({readPointer:()=>({sub:()=>({toUInt32:()=>spec.offset})})})},
  encounterSourceGroups:new Map([[spec.offset,13107]]),encounterAttackGroups:[],encounterCompanionGroups:[],CONFIG:{role:'host'},
  encounterById:new Map([['boss',{native_plan:{combat_ois:[812]}}]]),
  encounterBirthSpec:(_p,_oi,sourceGroup)=>sourceGroup===13107?spec:null,
  bindEncounterEnemy:(r,p,s)=>bound.push(s.source_group)};
 const pointer={add:()=>({readU16:()=>0})};
 vm.createContext(ctx);vm.runInContext(fn('registerEncounterBirth','function registerEncounterCreated'),ctx);
 ctx.registerEncounterBirth(pointer);assert.deepEqual(bound,[13107]);
});

test('Boss body companions are retained as attached context, never as transient projectiles',()=>{
 const parent=actor(),helper={...actor(9),oi:791},actors=new Map(),owned=[];
 const ctx={record:()=>helper,inTable:()=>true,program:{},
  rh:{add:()=>({readPointer:()=>({sub:()=>({toUInt32:()=>300})})})},
  encounterSourceGroups:new Map([[300,13528]]),encounterAttackGroups:[],
  encounterCompanionGroups:[{source_group:13528,parent_oi:812,encounter_id:'blood-knight',created:[{oi:791,hfii:0}]}],
  selectedNative:()=>parent,enemies:new Map([[parent.num,parent]]),encounterActors:actors,
  ownNativeAttack:r=>owned.push(r)};
 const pointer={add:()=>({readU16:()=>0})};
 vm.createContext(ctx);vm.runInContext(fn('registerEncounterBirth','function registerEncounterCreated'),ctx);
 ctx.registerEncounterBirth(pointer);
 assert.equal(helper.encounter_companion,true);assert.equal(helper.encounter_attack,undefined);
 assert.equal(actors.get(9),helper);assert.equal(owned[0],helper);
});

test('private constructor enables native data lookup groups but only authorizes the constructor guards',()=>{
 const dependency={source_group:13107,loop_names:['項目取得','フィルター3'],actor_ois:[158,2162],groups:[{offset:500,flags:64}]};
 let domainEnv;const leaves=[],loop={begin(){},end(){}},domain={memory:{shadow:{}},bindThread(){}};
 const ctx={CONFIG:{encounter_dependencies:[dependency],group_table:[[spec.offset,0],[500,64]],program_length:9999},
  encounterDomains:new Map(),NativeLoopDomain:{create:args=>{assert.deepEqual(Array.from(args.names),dependency.loop_names);return loop;}},
  NativeEventDomain:{create:args=>{domainEnv=args;return domain;}},
  NativeAuthorizedLeaf:{prepare:args=>leaves.push(args.spec.source_group)},rh:{},frame:{},program:{},invokeEvent(){},destroyEventScope(){},current(){},inTable(){}};
 vm.createContext(ctx);vm.runInContext(fn('encounterDomain','function encounterBindings'),ctx);
 assert.equal(ctx.encounterDomain(app),domain);assert.deepEqual(Array.from(domainEnv.members),[spec.offset,500]);
 assert.equal(domainEnv.loops,loop);assert.deepEqual(leaves,[13107]);
});
test('rematch birth emits rematch_source_group and peaceful NPC birth does not fake a rematch fight',()=>{
 const rematchSpec={source_group:13147,offset:3225654,action_offset:3226242};
 const profile={encounter_id:'blood-knight',owned_ois:[812,2189],gate_ois:[909,1276],
  transitions:[{kind:'start',source_group:13107}],
  native_plan:{combat_ois:[812],applications:[{source_group:13107,groups:[spec]}],resume_groups:[]}};
 const sent=[],bound=[],actors=new Map(),enemiesMap=new Map(),owned=[];
 const boss=actor(10,1),npc=actor(11,1),helper={...actor(12,1),oi:791};
 let curOffset=rematchSpec.offset,curRecord=boss,selected=null;
 const ctx={record:()=>curRecord,inTable:()=>true,program:{},
  rh:{add:()=>({readPointer:()=>({sub:()=>({toUInt32:()=>curOffset})})})},
  encounterSourceGroups:new Map([[rematchSpec.offset,13147],[900,13139],[300,13528]]),
  encounterAttackGroups:[],
  encounterCompanionGroups:[{source_group:13528,parent_oi:812,encounter_id:'blood-knight',visual_oi:791,created:[{oi:791,hfii:0}]}],
  CONFIG:{role:'host',epoch:2,frame_resource:10,
   encounter_rematch_applications:[{encounter_id:'blood-knight',source_group:13147,groups:[rematchSpec],actor_ois:[1279]}]},
  encounterById:new Map([['blood-knight',profile]]),
  enemies:enemiesMap,encounterActors:actors,selectedNative:()=>selected,ownNativeAttack:r=>owned.push(r),
  bindEncounterEnemy:(r,p,s)=>{r.id='dynamic:dynamic:'+p.encounter_id+':native:'+s.source_group+':'+s.action_offset+':0';enemiesMap.set(r.num,r);actors.set(r.num,r);bound.push(s.source_group);},
  send:msg=>sent.push(msg)};
 const pointer={add:()=>({readU16:()=>0})};
 vm.createContext(ctx);
 vm.runInContext(fn('encounterBirthSpec','function bindEncounterEnemy')+'\n'+fn('registerEncounterBirth','function registerEncounterCreated'),ctx);
 // 1. Host rematch 13147 binds under 13147 and emits rematch_source_group: 13147
 ctx.registerEncounterBirth(pointer);
 assert.deepEqual(bound,[13147]);
 assert.equal(sent.length,1);
 assert.equal(sent[0].kind,'native_encounter_transition');
 assert.equal(sent[0].source_group,13107);
 assert.equal(sent[0].rematch_source_group,13147);
 // 2. Peaceful post-fight NPC G13139 is tracked passively (no rematch transition, no enemies entry)
 curOffset=900;curRecord=npc;
 ctx.registerEncounterBirth(pointer);
 assert.equal(sent.length,1);
 assert.equal(enemiesMap.has(npc.num),false);
 assert.equal(actors.get(npc.num),npc);
 // 3. G13528 companion 791 for peaceful NPC resolves its parent cleanly
 curOffset=300;curRecord=helper;selected=npc;
 ctx.registerEncounterBirth(pointer);
 assert.equal(helper.encounter_companion,true);
 assert.equal(helper.companion_parent,npc.id);
 // 4. Client unauthorized live 13147 still throws
 ctx.CONFIG.role='client';curOffset=rematchSpec.offset;curRecord=actor(13,1);
 assert.throws(()=>ctx.registerEncounterBirth(pointer),/outside host authorization/);
});
test('dead client mirrors host Boss visual companion pose and releases on revive or rescue',()=>{
 const writes={},animCalls=[],posCalls=[];
 const fakeMem=base=>({
  readU32:()=>base===0xb8?0x140:base===4?0x300:0,
  writeS32:v=>{writes[base]=v;},writeFloat:v=>{writes[base]=v;},
  add:off=>fakeMem(base+off)
 });
 const vis={p:fakeMem(0),num:9,creation_id:4,oi:791,queued:false,encounter_companion:true,companion_parent:'boss-1'};
 const boss={p:fakeMem(0),num:5,creation_id:2,oi:812,id:'boss-1',spawn:{kind:'dynamic',parent_id:'blood-knight'}};
 let hp=100;
 const hostPose={x:1920,y:281,animation:14,direction:16,frame:5,scale_x:1,scale_y:1,angle:0};
 const ctx={
  CONFIG:{role:'client',frame_resource:10},
  combatOpen:true,targets:new Set(['boss-1']),rescuePreludeLive:false,
  peer:{resource:10,enemies:[{id:'boss-1',visual_pose:hostPose}]},
  companionPoseMirrored:new Map(),
  encounterCompanionGroups:[{source_group:13528,parent_oi:812,visual_oi:791}],
  encounterActors:new Map([[9,vis]]),
  recordFor:id=>id==='boss-1'?boss:null,
  inTable:r=>!r.queued,
  originalPlayerHp:()=>hp,
  animate:(p,arg)=>animCalls.push(arg),
  position:(p,x,y)=>posCalls.push([x,y])
 };
 vm.createContext(ctx);
 vm.runInContext(fn('enemyVisualCompanion','function encounterBirthSpec'),ctx);
 // Alive client: never touches OI 791
 ctx.syncDeadCompanionPoses();
 assert.equal(animCalls.length,0);assert.equal(ctx.companionPoseMirrored.size,0);
 // Dead client: mirrors host visual_pose onto OI 791
 hp=0;ctx.syncDeadCompanionPoses();
 assert.equal(animCalls.length,1);
 assert.deepEqual(posCalls,[[1920,281]]);
 assert.equal(writes[0x140],15); // raAnimForced = animation + 1
 assert.equal(writes[0x144],17); // raAnimDirForced = direction + 1
 assert.equal(writes[0x18c],6);  // raAnimFrameForced = frame + 1
 assert.equal(writes[0x14c],1);  // raAnimStopped = 1
 assert.equal(writes[0xec],16);  // rcDir = direction
 assert.equal(ctx.companionPoseMirrored.size,1);
 // Rescue prelude released: zeroes forced animation fields immediately
 ctx.rescuePreludeLive=true;ctx.syncDeadCompanionPoses();
 assert.equal(writes[0x140],0);assert.equal(writes[0x144],0);
 assert.equal(writes[0x18c],0);assert.equal(writes[0x14c],0);
 assert.equal(ctx.companionPoseMirrored.size,0);
});
