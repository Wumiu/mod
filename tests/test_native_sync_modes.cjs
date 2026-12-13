const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const WorldFactsCore=require('../tools/world_facts_core.js');
const NativeEncounterAdapter=require('../tools/native_encounter_adapter.js');

function switchFixture({values=[0,1,2,3,4],chest=[1,3],persist=false}={}){
 const rh=1000,table=2000,p=3000,offset=0x88,v=p+offset,array=5000,size=4096;
 const mem=new Map();
 mem.set(rh+0x1278,table);mem.set(rh+0x40,16);mem.set(table+3*8,p);
 mem.set(p,3);mem.set(p+0x12,1806);mem.set(p+0x1a,1);mem.set(p+8,rh);mem.set(p+0x7c,0);
 mem.set(p+0x80,offset);mem.set(p+4,size);mem.set(v,array);mem.set(v+4,values.length);
 for(let i=0;i<values.length;i++){mem.set(array+i*16,0);mem.set(array+i*16+8,values[i]);}
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}equals(q){return this.n===q.n;}isNull(){return this.n===0;}
  readPointer(){return new P(mem.get(this.n)||0);}readU16(){return mem.get(this.n)||0;}readS16(){return mem.get(this.n)||0;}
  readU32(){return mem.get(this.n)||0;}readS32(){return mem.get(this.n)||0;}writeU32(n){mem.set(this.n,n);}writeS32(n){mem.set(this.n,n);}}
 const ctx={ptr:n=>new P(n),WorldFactsCore};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_switch_facts.js','utf8'),ctx);
 const api=ctx.NativeSwitchFacts.create({rh:new P(rh),inTable:()=>true,config:{record:{addr:p,num:3,oi:1806,creation_id:1},max_index:values.length-1,chest_switches:chest,persist}});
 return {api,mem,array,cellValue:i=>mem.get(array+i*16+8)};
}

function saveGuardFixture({role='client',syncMode='guest',initialGlobals={499:0,500:0,501:0,61:999},ownedIndex=null,switchFacts=null,storyGlobals=[499,500,501],abilityBankAvs=null}={}){
 const programBase=10000,gameBase=0x400000,ownerBase=20000,gArray=30000,maxG=1550;
 const mem=new Map();
 mem.set(ownerBase+0x264,maxG);
 mem.set(ownerBase+0x268,gArray);
 for(let i=0;i<maxG;i++){
  mem.set(gArray+i*16,ownedIndex===i?1:0);
  mem.set(gArray+i*16+8,Object.prototype.hasOwnProperty.call(initialGlobals,i)?initialGlobals[i]:0);
 }
 let abilityBank=null,abArray=70000;
 if(abilityBankAvs){
  const abObj=60000,abOff=0x88,abSize=4096;
  abilityBank={addr:abObj,num:9,oi:152,creation_id:1};
  mem.set(abObj+4,abSize);mem.set(abObj+0x80,abOff);
  mem.set(abObj+abOff,abArray);mem.set(abObj+abOff+4,64);
  for(let i=0;i<64;i++){
   mem.set(abArray+i*16,0);
   mem.set(abArray+i*16+8,Object.prototype.hasOwnProperty.call(abilityBankAvs,i)?abilityBankAvs[i]:0);
  }
 }
 class P{
  constructor(n){this.n=n;}
  add(n){return new P(this.n+n);}
  sub(q){return new P(this.n-q.n);}
  toUInt32(){return this.n>>>0;}
  equals(q){return this.n===q.n;}
  isNull(){return this.n===0;}
  readPointer(){return new P(mem.get(this.n)||0);}
  readU32(){return mem.get(this.n)||0;}
  readS32(){return mem.get(this.n)||0;}
  writeU32(n){mem.set(this.n,n);}
  writeS32(n){mem.set(this.n,n);}
 }
 let attached=null,detached=false;
 const events=[];
 const ctx={
  ptr:n=>(n instanceof P)?n:new P(n),
  Interceptor:{attach(addr,cb){attached={addr:addr.n,cb};return {detach(){detached=true;}};}}
 };
 vm.createContext(ctx);
 vm.runInContext(fs.readFileSync('tools/native_save_guard.js','utf8'),ctx);
 const profile={schema:'bloodroot.save_guard.v1',resource:9,entry:0x40ab0,save_loop_offsets:[178332,178748],story_globals:storyGlobals};
 const guard=ctx.NativeSaveGuard.create({
  game:{base:new P(gameBase)},
  program:new P(programBase),
  current:()=>true,
  profile,
  role,
  syncMode,
  globalOwner:new P(ownerBase),
  switchFacts,
  resource:9,
  epoch:()=>1,
  emit:e=>events.push(e),
  abilityBank,
  valid:()=>true
 });
 return {guard,mem,gArray,abArray,programBase,gameBase,events,attached:()=>attached,detached:()=>detached,
  gRead:i=>mem.get(gArray+i*16+8),gWrite:(i,v)=>mem.set(gArray+i*16+8,v),
  avRead:i=>mem.get(abArray+i*16+8),avWrite:(i,v)=>mem.set(abArray+i*16+8,v)};
}

test('WorldFactsCore accepts optional bounded story_globals and rejects malformed ones',()=>{
 const base={tick:1,values:[0,1,2]};
 assert.equal(WorldFactsCore.validate({...base,story_globals:{'499':4,'500':1}},2).story_globals['499'],4);
 for(const bad of [[499],'bad',{'not_int':1},{'8192':1},{'499':1.5},{'499':undefined}]){
  assert.throws(()=>WorldFactsCore.validate({...base,story_globals:bad},2));
 }
});

test('NativeSwitchFacts suspendForSave/resumeAfterSave protects guest saves while persist keeps shared switches',()=>{
 const guest=switchFixture({values:[0,0,0,0,0],chest:[1,3],persist:false});
 guest.api.apply({tick:1,values:[9,9,9,9,9]});
 guest.mem.set(guest.array+1*16+8,1); // client opens its own chest 1
 assert.deepEqual([0,1,2,3,4].map(i=>guest.cellValue(i)),[9,1,9,0,9]);
 // Before saving: mirrored story switches suspend to 0; client chest stays 1.
 assert.equal(guest.api.suspendForSave(),true);
 assert.deepEqual([0,1,2,3,4].map(i=>guest.cellValue(i)),[0,1,0,0,0]);
 // After saving: mirrored story switches resume; chest stays 1.
 assert.equal(guest.api.resumeAfterSave(),true);
 assert.deepEqual([0,1,2,3,4].map(i=>guest.cellValue(i)),[9,1,9,0,9]);
 // Cleanup restores client story switches and preserves client chests.
 assert.equal(guest.api.restore(),true);
 assert.deepEqual([0,1,2,3,4].map(i=>guest.cellValue(i)),[0,1,0,0,0]);

 // Shared mode: persist=true means restore() leaves mirrored world switches intact.
 const shared=switchFixture({values:[0,0,0,0,0],chest:[1],persist:true});
 shared.api.apply({tick:1,values:[8,8,8,8,8]});
 assert.equal(shared.api.restore(),false);
 assert.deepEqual([0,1,2,3,4].map(i=>shared.cellValue(i)),[8,0,8,8,8]);
});

test('NativeSaveGuard guest mode reverts switches and story globals during native save and cleanup, ignores non-save loops',()=>{
 const sw=switchFixture({values:[0,0,0,0,0],chest:[1],persist:false});
 sw.api.apply({tick:1,values:[7,7,7,7,7]});
 sw.mem.set(sw.array+1*16+8,1); // client chest opened
 const f=saveGuardFixture({role:'client',syncMode:'guest',initialGlobals:{499:1,500:0,501:2,61:5000},switchFacts:sw.api});
 assert.equal(f.attached().addr,f.gameBase+0x40ab0);
 // Simulated co-op progression during session
 f.gWrite(499,4);f.gWrite(500,1);f.gWrite(61,7777); // 61 is currency (personal, untouched by guard)

 // Unrelated fastloop offset must not trigger guard
 const unrelatedCtx={};
 const mkArg=off=>({sub:p=>({toUInt32:()=>f.programBase+off-p.n})});
 f.attached().cb.onEnter.call(unrelatedCtx,[mkArg(999)]);
 assert.equal(unrelatedCtx.guarded,false);
 assert.equal(f.gRead(499),4);
 assert.equal(sw.cellValue(0),7);

 // Native リストセーブ offset (178748) temporarily reverts story globals & mirrored switches
 const saveCtx={};
 f.attached().cb.onEnter.call(saveCtx,[mkArg(178748)]);
 assert.equal(f.gRead(499),1);
 assert.equal(f.gRead(500),0);
 assert.equal(f.gRead(61),7777); // currency preserved!
 assert.equal(sw.cellValue(0),0);
 assert.equal(sw.cellValue(1),1); // chest preserved!
 // After save loop finishes, live host co-op state resumes cleanly
 f.attached().cb.onLeave.call(saveCtx);
 assert.equal(f.gRead(499),4);
 assert.equal(f.gRead(500),1);
 assert.equal(sw.cellValue(0),7);
 assert.equal(f.events.length,1);
 assert.equal(f.events[0].kind,'guest_save_protected');
 assert.equal(f.guard.summary().saves_guarded,1);

 // Cleanup restores client story globals
 assert.equal(f.guard.restore(),true);
 assert.equal(f.gRead(499),1);
 assert.equal(f.gRead(500),0);
 f.guard.stop();
 assert.equal(f.detached(),true);
});

test('NativeSaveGuard shared mode captures on host, syncs on client respecting locked globals and Boss skill guard',()=>{
 const host=saveGuardFixture({role:'host',syncMode:'shared',initialGlobals:{499:4,500:1,501:1},ownedIndex:500});
 assert.equal(host.attached(),null);
 const captured=JSON.parse(JSON.stringify(host.guard.captureStoryGlobals()));
 // Owned/string cell 500 is safely skipped instead of crashing or corrupting
 assert.deepEqual(captured,{'499':4,'501':1});

 // Client starting fresh (499=0) adopts 499=4 cleanly, skipping locked globals
 const clientFresh=saveGuardFixture({role:'client',syncMode:'shared',initialGlobals:{499:0,500:0,501:0}});
 assert.equal(clientFresh.attached(),null);
 const wrote=clientFresh.guard.applyStoryGlobals({'499':4,'500':1,'501':1},new Set([501]));
 assert.equal(wrote,2);
 assert.equal(clientFresh.gRead(499),4);
 assert.equal(clientFresh.gRead(500),1);
 assert.equal(clientFresh.gRead(501),0); // locked
 assert.equal(clientFresh.guard.restore(),false); // never reverts in shared mode

 // Boss skill dialogue guard: client at 499=3 (mid-talk for Boss skill) will NOT jump to 499=4
 const clientTalking=saveGuardFixture({role:'client',syncMode:'shared',initialGlobals:{499:3,500:0,501:1}});
 const wroteTalking=clientTalking.guard.applyStoryGlobals({'499':4,'500':1,'501':1},null);
 assert.equal(wroteTalking,1); // only 500 written
 assert.equal(clientTalking.gRead(499),3);
 assert.equal(clientTalking.gRead(500),1);
});

test('R9 shortcut shares the lower unlock but keeps the platforms local',()=>{
 const make=(role,value,syncMode='shared')=>saveGuardFixture({role,syncMode,initialGlobals:{400:0,401:value}});
 const h=make('host',0),c=make('client',0);
 assert.equal(c.guard.offerLowerLever(),false);
 c.gWrite(400,1);c.gWrite(401,1);
 assert.equal(c.guard.offerLowerLever(),true);
 assert.equal(h.guard.unlockLowerLever(),true);assert.equal(h.guard.unlockLowerLever(),false);
 assert.equal(h.gRead(401),1);assert.equal(h.gRead(400),0);assert.equal(h.guard.offerLowerLever(),true);
 assert.equal(make('client',1).guard.offerLowerLever(),false);
 assert.equal(make('host',1).guard.offerLowerLever(),true);
 const receiving=make('client',0);
 assert.equal(receiving.guard.unlockLowerLever(),true);assert.equal(receiving.guard.offerLowerLever(),false);
 for(const side of ['host','client']){
  const guest=make(side,0,'guest');
  assert.equal(guest.guard.unlockLowerLever(),false);assert.equal(guest.gRead(401),0);
  guest.gWrite(401,1);assert.equal(guest.guard.offerLowerLever(),false);
 }
 c.guard.stop();assert.equal(c.guard.offerLowerLever(),false);
});
test('NativeSaveGuard shared mode protects all Boss post-defeat skill and reward dialogue chains',()=>{
 const globalsList=[499,504,509,519,535,599];
 // Client actively in post-defeat dialogue for Rapier (509=3, plunge skill at 8),
 // Reaper (519=4, dream skill at 5), Succubus (504=5, drop at 6), Mage (535=2, drop at 3),
 // Blood Knight (499=2, skill at 3->4): host advancing further must not skip client past pickups.
 const midDialogue=saveGuardFixture({
  role:'client',syncMode:'shared',storyGlobals:globalsList,
  initialGlobals:{499:2,504:5,509:3,519:4,535:2,599:0}
 });
 const wroteMid=midDialogue.guard.applyStoryGlobals({'499':4,'504':6,'509':8,'519':6,'535':4,'599':5},null);
 assert.equal(wroteMid,1); // only 599 advances; all 5 in-progress Boss reward chains stay protected
 assert.equal(midDialogue.gRead(499),2);
 assert.equal(midDialogue.gRead(504),5);
 assert.equal(midDialogue.gRead(509),3);
 assert.equal(midDialogue.gRead(519),4);
 assert.equal(midDialogue.gRead(535),2);
 assert.equal(midDialogue.gRead(599),5);

 // Fresh client (0 on all Bosses) joining an already-progressed shared world still catches up cleanly.
 const fresh=saveGuardFixture({
  role:'client',syncMode:'shared',storyGlobals:globalsList,
  initialGlobals:{499:0,504:0,509:0,519:0,535:0,599:0}
 });
 const wroteFresh=fresh.guard.applyStoryGlobals({'499':4,'504':6,'509':8,'519':6,'535':4,'599':5},null);
 assert.equal(wroteFresh,6);
 assert.equal(fresh.gRead(509),8);
 assert.equal(fresh.gRead(519),6);
});

test('NativeEncounterAdapter lockedGlobals exposes write indexes only while combat/aftermath is active',()=>{
 const profiles=[{
  encounter_id:'blood-knight',resource:10,native_adapted:true,owned_ois:[812,2189],gate_ois:[],
  transitions:[
   {kind:'start',source_group:13107,from_phase:'dormant',to_phase:'combat',writes:[{index:499,value:1}]},
   {kind:'boss_defeated',source_group:13128,from_phase:'combat',to_phase:'aftermath',writes:[{index:499,value:3}]},
   {kind:'dialogue_completed',source_group:13138,from_phase:'aftermath',to_phase:'completed',writes:[{index:499,value:4},{index:500,value:1}]}
  ],
  native_plan:{
   combat_ois:[812],lethal_ois:[812],start_gate_groups:[],entry:{body_oi:122,min_x_exclusive:0,max_x_exclusive:100},
   applications:[
    {source_group:13107,groups:[{source_group:13107,offset:100,action_offset:120}],actor_ois:[]},
    {source_group:13128,groups:[{source_group:13128,offset:200,action_offset:220}],actor_ois:[]},
    {source_group:13138,groups:[{source_group:13138,offset:300,action_offset:320}],actor_ois:[]}
   ]
  }
 }];
 const globals=new Map([[499,0],[500,0]]);
 const adapter=NativeEncounterAdapter.create({
  profiles,role:'client',sessionId:'s1',resource:10,hostEpoch:()=>1,clientEpoch:()=>1,current:()=>true,emit:()=>{},
  bodyPosition:()=>({x:10,y:10}),readGlobal:i=>globals.get(i),writeGlobal:(i,v)=>globals.set(i,v),
  applyNative:(apps)=>{const last=apps[0].groups[0].source_group;if(last===13107)globals.set(499,1);if(last===13128)globals.set(499,3);return [];},
  retireCreated:()=>{},onCreated:()=>{}
 });
 assert.equal(adapter.lockedGlobals().size,0);
 adapter.apply({session_id:'s1',resource:10,host_epoch:1,client_epoch:1,generation:1,command_id:'c1',encounter_id:'blood-knight',transition:'start'});
 assert.deepEqual([...adapter.lockedGlobals()].sort((a,b)=>a-b),[499,500]);
 adapter.apply({session_id:'s1',resource:10,host_epoch:1,client_epoch:1,generation:2,command_id:'c2',encounter_id:'blood-knight',transition:'boss_defeated'});
 assert.deepEqual([...adapter.lockedGlobals()].sort((a,b)=>a-b),[499,500]);
 adapter.apply({session_id:'s1',resource:10,host_epoch:1,client_epoch:1,generation:3,command_id:'c3',encounter_id:'blood-knight',transition:'dialogue_completed'});
 assert.equal(adapter.lockedGlobals().size,0);
});

test('NativeSaveGuard coop mode mirrors Host world, emits deferred host_game_saved, and protects Client own save',()=>{
 // 1. Host side: hooks 0x40ab0 read-only, captures story globals, shares R9 lever, emits host_game_saved on poll():
 const host=saveGuardFixture({role:'host',syncMode:'coop',initialGlobals:{401:1,499:4,500:1,501:2}});
 assert.equal(host.attached().addr,host.gameBase+0x40ab0);
 assert.equal(host.guard.offerLowerLever(),true);
 assert.deepEqual(JSON.parse(JSON.stringify(host.guard.captureStoryGlobals())),{'499':4,'500':1,'501':2});
 const mkArg=(base,off)=>({sub:p=>({toUInt32:()=>base+off-p.n})});
 const hSaveCtx={};
 host.attached().cb.onEnter.call(hSaveCtx,[mkArg(host.programBase,178748)]);
 assert.equal(hSaveCtx.observed,true);
 // Host globals are untouched during save:
 assert.equal(host.gRead(499),4);
 host.attached().cb.onLeave.call(hSaveCtx);
 // Event is deferred until poll() so DataGrid/Cypher finish flushing .sav:
 assert.equal(host.events.length,0);
 assert.equal(host.guard.poll(),true);
 assert.equal(host.events.length,1);
 assert.equal(host.events[0].kind,'host_game_saved');
 assert.equal(host.guard.summary().host_saves,1);
 assert.equal(host.guard.poll(),false);

 // 2. Client side: mirrors Host story globals in RAM, protects Client .sav on save (emitting client_game_saved), and restores on cleanup:
 const sw=switchFixture({values:[0,0,0,0,0],chest:[1],persist:false});
 sw.api.apply({tick:1,values:[6,6,6,6,6]});
 sw.mem.set(sw.array+1*16+8,1);
 const cli=saveGuardFixture({role:'client',syncMode:'coop',initialGlobals:{401:0,499:0,500:0,501:0,61:3200},switchFacts:sw.api});
 assert.equal(cli.attached().addr,cli.gameBase+0x40ab0);
 assert.equal(cli.guard.applyStoryGlobals({'499':4,'500':1,'501':2},null),3);
 assert.equal(cli.gRead(499),4);
 assert.equal(cli.guard.unlockLowerLever(),true);
 assert.equal(cli.gRead(401),1);
 // Client saves in-game -> reverts story globals & switches during save loop, preserves Client currency (61) & chest (1):
 const cSaveCtx={};
 cli.attached().cb.onEnter.call(cSaveCtx,[mkArg(cli.programBase,178748)]);
 assert.equal(cli.gRead(499),0);
 assert.equal(cli.gRead(500),0);
 assert.equal(cli.gRead(61),3200);
 assert.equal(sw.cellValue(0),0);
 assert.equal(sw.cellValue(1),1);
 cli.attached().cb.onLeave.call(cSaveCtx);
 // Live Host world resumes after Client save finishes:
 assert.equal(cli.gRead(499),4);
 assert.equal(sw.cellValue(0),6);
 assert.equal(cli.events.some(e=>e.kind==='client_game_saved'),true);
 assert.equal(cli.guard.summary().saves_guarded,1);
 // Cleanup restores Client original story globals:
 assert.equal(cli.guard.restore(),true);
 assert.equal(cli.gRead(499),0);
 cli.guard.stop();
 assert.equal(cli.detached(),true);
});

test('WorldFactsCore accepts allowlisted ability_sync and rejects unknown movement indexes',()=>{
 const base={tick:1,values:[0,1,2]};
 const ok=WorldFactsCore.validate({...base,ability_sync:{av:{'4':1,'19':1,'32':1},g:{'929':2,'1450':1}}},2);
 assert.equal(ok.ability_sync.av['19'],1);
 assert.equal(ok.ability_sync.g['929'],2);
 for(const bad of ['bad',[],{av:{'99':1}},{av:{'4':-1}},{av:{'4':100}},{g:{'61':999}},{extra:{}}]){
  assert.throws(()=>WorldFactsCore.validate({...base,ability_sync:bad},2));
 }
});

test('NativeSaveGuard coop mode borrows Host traversal abilities temporarily, protects Client saves and snapshots, and reverts on restore',()=>{
 const host=saveGuardFixture({
  role:'host',syncMode:'coop',
  initialGlobals:{803:1,818:1,929:2,1450:1},
  abilityBankAvs:{4:1,19:1,32:1}
 });
 const captured=JSON.parse(JSON.stringify(host.guard.captureMovementAbilities()));
 assert.equal(captured.av['4'],1);
 assert.equal(captured.av['19'],1);
 assert.equal(captured.av['32'],1);
 assert.equal(captured.g['929'],2);
 assert.equal(captured.g['1450'],1);

 // New Client already has Roll (AV[4]=1), lacks Glide (AV[19]=0), Swim (AV[32]=0), Wings (G[929]=0), Plunge (G[1450]=0)
 const cli=saveGuardFixture({
  role:'client',syncMode:'coop',
  initialGlobals:{803:1,818:0,831:0,929:0,1450:0},
  abilityBankAvs:{4:1,19:0,32:0}
 });
 const borrowed=cli.guard.applyMovementAbilities(captured);
 assert.equal(borrowed,6); // AV[19]+G[818], AV[32]+G[831], G[929], G[1450] written; AV[4] already owned
 assert.equal(cli.guard.summary().borrowed_abilities,4); // 2 AVs + 2 direct globals
 assert.equal(cli.avRead(4),1);
 assert.equal(cli.avRead(19),1);
 assert.equal(cli.gRead(818),1); // 799 + 19
 assert.equal(cli.avRead(32),1);
 assert.equal(cli.gRead(929),2);
 assert.equal(cli.gRead(1450),1);
 // Snapshot masking returns Client's OWN value (0) for borrowed G[1450], never baking temporary grant into co-op save!
 assert.equal(cli.guard.ownGlobalValue(1450,1),0);
 assert.equal(cli.guard.ownGlobalValue(61,500),500);

 // Client native save suspends borrowed abilities BEFORE writing .sav, keeping Client's own Roll (AV[4]=1)
 const mkArg=(base,off)=>({sub:p=>({toUInt32:()=>base+off-p.n})});
 const saveCtx={};
 cli.attached().cb.onEnter.call(saveCtx,[mkArg(cli.programBase,178748)]);
 assert.equal(cli.avRead(4),1);
 assert.equal(cli.avRead(19),0);
 assert.equal(cli.gRead(818),0);
 assert.equal(cli.gRead(929),0);
 assert.equal(cli.gRead(1450),0);
 // After save finishes, temporary borrowing resumes cleanly during session
 cli.attached().cb.onLeave.call(saveCtx);
 assert.equal(cli.avRead(19),1);
 assert.equal(cli.gRead(929),2);
 assert.equal(cli.gRead(1450),1);

 // On disconnect/exit/travel, restore() permanently revokes all borrowed abilities while preserving Client's own Roll
 assert.equal(cli.guard.restore(),true);
 assert.equal(cli.avRead(4),1);
 assert.equal(cli.avRead(19),0);
 assert.equal(cli.gRead(818),0);
 assert.equal(cli.avRead(32),0);
 assert.equal(cli.gRead(929),0);
 assert.equal(cli.gRead(1450),0);
 assert.equal(cli.guard.summary().borrowed_abilities,0);
});

test('RoleTrialCore enemy HP scale switches cleanly between 2x (default) and 1x (vanilla)',()=>{
 const RoleTrialCore=require('../tools/role_trial_core.js');
 // 2x HP (default): 20 raw damage -> 10 applied (100 -> 90)
 assert.equal(RoleTrialCore.normalize(100,80,true,2).hp,90);
 assert.equal(RoleTrialCore.normalize(100,80,true).hp,90);
 // 1x HP (vanilla): 20 raw damage -> full 20 applied (100 -> 80)
 assert.equal(RoleTrialCore.normalize(100,80,true,1).hp,80);
 assert.equal(RoleTrialCore.normalize(100,99,true,1).hp,99);
 assert.throws(()=>RoleTrialCore.normalize(100,80,true,3));

 const enc2=new RoleTrialCore.EncounterAuthority(true,2);
 enc2.arm('e1');
 assert.equal(enc2.apply({sequence:1,target:'e1',damage:20},100).hp,90);

 const enc1=new RoleTrialCore.EncounterAuthority(true,1);
 enc1.arm('e1');
 assert.equal(enc1.apply({sequence:1,target:'e1',damage:20},100).hp,80);
});

test('NativeSaveGuard blocks intermediate cutscene & mini-boss steps on Host & Client and protects local cutscenes',()=>{
 const globalsList=[509,512,526,532,536,540,579,599];
 const hostMid=saveGuardFixture({
  role:'host',syncMode:'coop',storyGlobals:globalsList,
  initialGlobals:{509:6,512:4,526:2,532:12,536:3,540:1,579:1,599:2}
 });
 assert.equal(hostMid.guard.captureStoryGlobals(),null,'all unsettled cutscene/arena steps omitted on Host');

 const hostSettled=saveGuardFixture({
  role:'host',syncMode:'coop',storyGlobals:globalsList,
  initialGlobals:{509:8,512:8,526:5,532:7,536:10,540:2,579:2,599:5}
 });
 assert.deepEqual(JSON.parse(JSON.stringify(hostSettled.guard.captureStoryGlobals())),{
  '509':8,'512':8,'526':5,'532':7,'536':10,'540':2,'579':2,'599':5
 });

 const cli=saveGuardFixture({
  role:'client',syncMode:'coop',storyGlobals:globalsList,
  initialGlobals:{509:0,512:0,526:0,532:0,536:0,540:0,579:0,599:0}
 });
 assert.equal(cli.guard.applyStoryGlobals({'509':6,'512':3,'526':8,'532':20,'536':4,'540':1,'579':1,'599':3},null,false),0);
 for(const idx of globalsList)assert.equal(cli.gRead(idx),0,'unsettled global '+idx+' rejected');

 // While Client is actively watching a local cutscene (inLocalCutscene=true), Host settled cutscene
 // globals never clobber Client mid-scene (non-cutscene mini-boss 579=2 still syncs cleanly):
 assert.equal(cli.guard.applyStoryGlobals({'512':8,'526':11,'532':50,'536':10,'540':2,'579':2,'599':5},null,true),1);
 assert.equal(cli.gRead(579),2);
 assert.equal(cli.gRead(512),0);
 assert.equal(cli.gRead(526),0);
 assert.equal(cli.gRead(599),0);

 // ensureStoryMilestone advances intro milestone cleanly and still reverts on restore():
 assert.equal(cli.guard.ensureStoryMilestone(536,10),true);
 assert.equal(cli.guard.ensureStoryMilestone(536,10),false);
 assert.equal(cli.gRead(536),10);
 assert.equal(cli.guard.ensureStoryMilestone(536,4),false,'never writes blocked cutscene step');
 cli.guard.restore();
 assert.equal(cli.gRead(536),0,'originalGlobals still protected on restore');
});

test('NativeSaveGuard fresh-save session clamps post-defeat reward globals to defeatFloor even from 0',()=>{
 const globalsList=[499,504,509,519,534,535];
 const cli=saveGuardFixture({
  role:'client',syncMode:'coop',storyGlobals:globalsList,
  initialGlobals:{499:0,504:0,509:0,519:0,534:0,535:0}
 });
 // Packet 1: Host starts fresh (all 0) -> Client records fresh session baseline:
 assert.equal(cli.guard.applyStoryGlobals({'499':0,'504':0,'509':0,'519':0,'534':0,'535':0},null,false),0);
 // Packet 2: Host kills Bosses and speed-talks past every reward:
 cli.guard.applyStoryGlobals({'499':4,'504':6,'509':8,'519':6,'534':1,'535':4},null,false);
 assert.equal(cli.gRead(499),2,'Blood Knight clamped to defeatFloor=2');
 assert.equal(cli.gRead(504),1,'Succubus clamped to defeatFloor=1');
 assert.equal(cli.gRead(509),1,'Rapier clamped to defeatFloor=1 so G13284 spawns talkable NPC + Plunge Attack');
 assert.equal(cli.gRead(519),1,'Reaper clamped to defeatFloor=1 so Dream Skill stays obtainable');
 assert.equal(cli.gRead(534),1,'Mage defeat flag syncs to 1');
 assert.equal(cli.gRead(535),0,'Mage post-defeat talk stays at 0 so Client gets item 1494');
 assert.equal(cli.guard.applyStoryGlobals({'499':4,'504':6,'509':8,'519':6,'534':1,'535':4},null,false),0);
});

test('NativeSaveGuard promotes legitimately earned borrowed abilities and preserves menu acknowledgement',()=>{
 const host=saveGuardFixture({
  role:'host',syncMode:'coop',
  initialGlobals:{802:11,833:11,929:1,1450:1},
  abilityBankAvs:{3:11,34:11}
 });
 const cap=JSON.parse(JSON.stringify(host.guard.captureMovementAbilities()));
 assert.equal(cap.av['3'],11,'Plunge Attack AV[3] captured');
 assert.equal(cap.av['34'],11,'Double Jump AV[34] captured');
 assert.equal(WorldFactsCore.validate({tick:1,values:[0,1],ability_sync:cap},1).ability_sync.av['34'],11);

 const cli=saveGuardFixture({
  role:'client',syncMode:'coop',
  initialGlobals:{802:0,833:0,929:0,1450:0},
  abilityBankAvs:{3:0,34:0}
 });
 cli.guard.applyMovementAbilities(cap);
 assert.equal(cli.avRead(3),11);
 assert.equal(cli.avRead(34),11);
 assert.equal(cli.gRead(1450),1);

 // Viewing borrowed skill in menu sets AV[34] from 11 ("NEW") -> 1; re-applying must NOT clobber 1 back to 11:
 cli.avWrite(34,1);
 assert.equal(cli.guard.applyMovementAbilities(cap),0);
 assert.equal(cli.avRead(34),1);

 // Client picks up their own OI 623 (Plunge Attack AV[3]) and G[1450] -> promoted permanently!
 assert.equal(cli.guard.markAbilityEarned(3),true);
 assert.equal(cli.guard.markAbilityEarned(3),false);
 assert.equal(cli.guard.markMovementGlobalEarned(1450),true);
 assert.equal(cli.guard.ownGlobalValue(1450,1),1,'earned global no longer masked to 0');
 assert.equal(cli.guard.ownGlobalValue(929,1),0,'still-borrowed G[929] remains masked');

 // Client statue save & disconnect restore KEEP earned Plunge (AV[3], G[802], G[1450]) while revoking borrowed Double Jump (AV[34]) & Wings (G[929]):
 cli.guard.restore();
 assert.equal(cli.avRead(3),11,'earned Plunge Attack preserved on restore');
 assert.equal(cli.gRead(802),11,'earned Plunge global preserved on restore');
 assert.equal(cli.gRead(1450),1,'earned G[1450] preserved on restore');
 assert.equal(cli.avRead(34),0,'still-borrowed Double Jump revoked on restore');
 assert.equal(cli.gRead(833),0,'still-borrowed Double Jump global revoked');
 assert.equal(cli.gRead(929),0,'still-borrowed Wings revoked on restore');
});
