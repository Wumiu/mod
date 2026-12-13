/* Execute the actual native snapshot producer with synthetic read-only memory,
 * then pass its result to the actual protocol validator. No hand-made packet. */
const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync('tools/native_role_trial.js','utf8');
const start=source.indexOf('function snapshot(){'),end=source.indexOf('\nfunction cleanup(',start);
const helperStart=source.indexOf('let pinnedLives=null,rescuePreludeCommand=null,rescuePreludeLive=false;');
const helperEnd=source.indexOf('\nconst allowDeath=',helperStart);
assert(start>=0&&end>start&&helperStart>=0&&helperEnd>helperStart);
function fixture(role,flags){
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}readPointer(){return this;}isNull(){return false;}equals(other){return !!other&&other.n===this.n;}readU32(){return this.n===0x1040?0:10;}readS32(){return this.n===0x2b0?311:~311;}readDouble(){return 311;}}
 const cfg={role,trial:'test',dat_sha256:'dat',frame_resource:9,epoch:1,width:1000,height:1000,body:{addr:1,layer:6},visual:{addr:2},target_proxy:{addr:3},player_health_bar:{addr:4},markers:[],effect_templates:[],fact_max_index:1,bar_templates:[],...flags};
 const p={x:10,y:20,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0};
 const ctx={CONFIG:cfg,ptr:n=>new P(n),rh:new P(0x1000),valid:()=>true,pose:()=>({...p}),globals:()=>i=>i===34?106:i===6?-6:i===3?100:i===4?120:i===62?2:i===61?123456:i>=63&&i<=68?i-62:[351,353,354,355,356,357,358,362,363,364,365,366,367,368].includes(i)?i-300:i>=1399&&i<=1548?(i-1399)*7%65536:0,
  enemies:new Map(),owned:[],ownedSlots:()=>new Set(),effectIds:new Map(),pendingHits:[],targets:null,authority:null,localSequence:0,attackOutbox:[],hitReceipts:[],attackReceipts:[],lastAttackApplied:0,combatGeneration:1,combatOpen:false,enemyLifecycle:!!flags.enemy_lifecycle,
  number(){return 0;},combatHP(r){return ctx.number(r.p,7);},
  nativeMetrics:{snapshot_table_scans:0,snapshot_slots_scanned:0,effect_template_lookups:0},effectTemplateKeys:new Set(cfg.effect_templates.map(t=>t.oi+':'+t.hfii)),
  hostAttack:flags.attack_replay?{snapshot:()=>({ack:0,casts:[]})}:null,
  absorption:flags.absorption_proof?{snapshot:()=>role==='host'?[]:null}:null,
  switchFacts:flags.world_facts?{capture:tick=>({tick,values:[0,1]})}:null,readBars:()=>[]};
 vm.createContext(ctx);
 for(const name of ['world_facts_core.js','counter_visual_core.js','role_trial_core.js'])vm.runInContext(fs.readFileSync('tools/'+name,'utf8'),ctx);
 vm.runInContext(source.slice(helperStart,helperEnd)+'\n'+source.slice(start,end),ctx);
 return{ctx,cfg,packet:ctx.snapshot()};
}
test('real native snapshot matches its validator for both roles and all optional field combinations',()=>{
 for(const role of ['host','client'])for(let mask=0;mask<128;mask++){
  const flags=Object.fromEntries(['absorption_proof','attack_replay','world_facts','boss_bars','enemy_lifecycle','enemy_attack_replay','dual_target_positions'].map((k,i)=>[k,!!(mask&(1<<i))]));
  const f=fixture(role,flags);
  assert.equal(f.ctx.RoleTrialCore.validate(f.packet,f.cfg,role),f.packet,role+' flags '+mask);
  for(const key of ['facts','bars','casts','absorption','receipts','target_pose'])
   assert.equal(Object.hasOwn(f.packet,key),true,role+' stable '+key);
  assert.equal(f.packet.character.currency,123456);
  assert.deepEqual(Array.from(f.packet.character.skill_rewards),[51,53,54,55,56,57,58,62,63,64,65,66,67,68]);
  assert.deepEqual(Array.from(f.packet.character.inventory),Array.from({length:150},(_,i)=>i*7));
  assert.deepEqual(Array.from(f.packet.character.item_state),Array.from({length:50},(_,i)=>(i+100)*7));
  assert.throws(()=>f.ctx.RoleTrialCore.validate({...f.packet,address:123},f.cfg,role));
 }
});
test('the native producer only publishes a lower lever unlock during a shared R9 session',()=>{
 for(const role of ['host','client']){
  const f=fixture(role,{sync_mode:'shared'});
  f.ctx.saveGuard={offerLowerLever:()=>true};
  assert.equal(Object.hasOwn(f.ctx.snapshot(),'r9_lower_lever'),false);
  f.ctx.combatOpen=true;
  const opened=f.ctx.snapshot();
  assert.equal(opened.r9_lower_lever,true);
  assert.equal(f.ctx.RoleTrialCore.validate(opened,f.cfg,role),opened);
  f.cfg.sync_mode='guest';
  assert.equal(Object.hasOwn(f.ctx.snapshot(),'r9_lower_lever'),false);
  f.cfg.sync_mode='shared';f.cfg.frame_resource=10;
  assert.equal(Object.hasOwn(f.ctx.snapshot(),'r9_lower_lever'),false);
 }
});
test('R10 rescue resumes after the local heal and settlement without replaying duplicate commands',()=>{
 const from=source.indexOf('function applyRescuePrelude(');
 const until=source.indexOf('\nif(!staleAtLoad&&!loadError){',from);
 assert.ok(from>=0&&until>from);
 for(const role of ['host','client']){
  let hp=0,stage=1;
  const log=[],command={session_id:'run',resource:10,host_epoch:1,client_epoch:1,
   command_id:'rescue-prelude:1',encounter_id:'blood-knight',generation:1};
  const ctx={CONFIG:{role,trial:'run',frame_resource:10,epoch:1},peerEpoch:1,send:e=>log.push(e),
   globals:()=>i=>{assert.equal(i,499);return stage;},originalPlayerHp:()=>hp,dualTarget:null,
   rescuePreludeLive:false,rescuePreludeCommand:null,encounterById:new Map([['blood-knight',{}]]),
   rescueSeals:[{encounter_id:'blood-knight',group:13605,condition:{p:{writeByteArray(){}}}}]};
  vm.runInNewContext(source.slice(from,until),ctx);
  ctx.applyRescuePrelude(command);
  hp=300;ctx.finishRescuePrelude();assert.equal(ctx.rescuePreludeLive,true);
  hp=0;stage=2;ctx.finishRescuePrelude();assert.equal(ctx.rescuePreludeLive,true);
  hp=300;ctx.finishRescuePrelude();assert.equal(ctx.rescuePreludeLive,false);
  ctx.applyRescuePrelude(command);ctx.finishRescuePrelude();assert.equal(ctx.rescuePreludeLive,false);
  assert.equal(log.at(-1).duplicate,true);
  assert.equal(log.filter(e=>e.kind==='rescue_prelude_finished').length,1);
 }
});
test('new-game inventory packs missing trailing globals as zero without reading outside native storage',()=>{
 const count=1540,buffer=new ArrayBuffer(count*16),view=new DataView(buffer),reads=[];
 view.setInt32(1539*16+8,17,true);
 const array={isNull:()=>false,readByteArray(){throw new Error('expected an offset view');},add(offset){
  return {readByteArray(length){
   assert.ok(offset+length<=buffer.byteLength,'read beyond the allocated native globals');
   reads.push([offset,length]);
   return buffer.slice(offset,offset+length);
  }};
 }};
 const owner={add(offset){return offset===0x264?{readU32:()=>count}:{readPointer:()=>array};}};
 const from=source.indexOf('function globals(){'),to=source.indexOf('\nfunction pose(',from);
 const get=vm.runInNewContext(source.slice(from,to)+'\nglobals()',{
  CONFIG:{global_owner:1},ptr:()=>owner,numericCell(){throw new Error('unexpected scalar read');}
 });
 const bag=Array.from(get.range(1399,150,true));
 assert.deepEqual(reads,[[1399*16,141*16]]);
 assert.equal(bag.length,150);
 assert.equal(bag[140],17);
 assert.deepEqual(bag.slice(141),new Array(9).fill(0));
 assert.throws(()=>get.range(1539,2),/global range/);
 view.setUint32(1539*16,1,true);
 assert.throws(()=>get.range(1539,2,true),/owned\/string/);
});
test('native snapshot reads the object table in one bulk memory read',()=>{
 const f=fixture('host',{});
 const raw=new ArrayBuffer(80),view=new DataView(raw);
 view.setUint32(3*8,0x5000,true);view.setUint32(8*8,0x6000,true);
 const bulk=[],seen=[];
 const tableStub={readByteArray(n){bulk.push(n);return raw.slice(0,n);}};
 f.ctx.ptr=address=>{seen.push(address);
  return{add(n){return{readU16:()=>0,readS16:()=>0,readS32:()=>n===0x2ac?311:~311,readU32:()=>0,readFloat:()=>1,readDouble:()=>311};}};
 };
 f.ctx.rh={add(offset){
  if(offset===0x40)return{readU32:()=>10};
  if(offset===0x1278)return{readPointer:()=>tableStub};
  if(offset===0x18)return{readPointer:()=>({add:()=>({readPointer:()=>({isNull:()=>false,equals:()=>true,readS32:()=>~311})})})};
  throw new Error('unexpected rh offset '+offset);
 }};
 f.ctx.enemyMarkerOis=new Set();f.ctx.effectTypes=new Set();const packet=f.ctx.snapshot();
 assert.deepEqual(bulk,[80]);
 assert.deepEqual(seen,[1,2,0x5000,0x6000,4]);
 assert.equal(f.ctx.nativeMetrics.snapshot_table_scans,2);
 assert.equal(f.ctx.nativeMetrics.snapshot_slots_scanned,10);
 assert.equal(f.ctx.RoleTrialCore.validate(packet,f.cfg,'host'),packet);
});
test('an escaped R9 bat cannot break the other enemies or manufacture a death',()=>{
 for(const role of ['host','client']){
  const f=fixture(role,{markers:[{id:'bat',enemy_oi:1613},{id:'mage',enemy_oi:781}]});
  const bat={x:-4091,y:1167},mage={x:890,y:650};
  const ptr=o=>({add:n=>({readS32:()=>n===0x4c?o.x:o.y,readU32:()=>6})});
  f.ctx.inTable=()=>true;f.ctx.number=()=>6;
  f.ctx.enemies.set(4,{id:'bat',oi:1613,num:4,creation_id:9,p:ptr(bat)});
  f.ctx.enemies.set(5,{id:'mage',oi:781,num:5,creation_id:2,p:ptr(mage)});
  for(const [x,y,visible] of [[-4091,1167,true],[-4096,1167,true],[-4097,1167,false],
                            [5097,32,false],[0,-4097,false],[0,5097,false],[5,128,true]]){
   Object.assign(bat,{x,y});
   const pkt=f.ctx.snapshot();
   assert.deepEqual(Array.from(pkt.enemies,e=>e.id),visible?['bat','mage']:['mage']);
   assert.equal(f.ctx.RoleTrialCore.validate(pkt,f.cfg,role),pkt);
   assert.equal(f.ctx.enemies.size,2);
   if(!visible)assert.throws(()=>f.ctx.RoleTrialCore.validate({...pkt,enemies:[{...pkt.enemies[0],x,y}]},f.cfg,role),/invalid trial enemy/);
  }
 }
});
test('actual native snapshot exports dynamic Boss provenance into the world ledger wire',()=>{
 const f=fixture('host',{}),spawn={kind:'dynamic',parent_id:'blood-knight',event_point:'native:13107:16',ordinal:0,generation:1};
 const id='dynamic:dynamic:blood-knight:native:13107:16:0',p={add:n=>({readS32:()=>n===0x4c?100:200,readU32:()=>6})};
 f.cfg.encounters=[{encounter_id:'blood-knight',native_plan:{combat_ois:[812],lethal_ois:[812],applications:[{groups:[{source_group:13107,action_offset:16}]}]}}];
 f.ctx.inTable=()=>true;f.ctx.number=()=>200;f.ctx.enemies.set(4,{id,oi:812,num:4,creation_id:9,p,spawn});f.ctx.targets=new Set([id]);
 const packet=f.ctx.snapshot();assert.deepEqual(JSON.parse(JSON.stringify(packet.enemies[0].spawn)),spawn);assert.deepEqual(Array.from(packet.active_keys),[id]);
 assert.equal(f.ctx.RoleTrialCore.validate(packet,f.cfg,'host'),packet);
});

test('a Boss constructor zero default cannot become a persistent death before native initialization',()=>{
 const f=fixture('host',{}),p={add:n=>({readS32:()=>n===0x4c?100:200,readU32:()=>6})};
 const r={id:'boss',oi:812,num:4,creation_id:9,p,pending_initialization:true};
 f.ctx.inTable=()=>true;f.ctx.number=()=>0;f.ctx.enemies.set(4,r);
 assert.equal(f.ctx.snapshot().enemies.length,0);
 f.ctx.number=()=>3200;assert.equal(f.ctx.snapshot().enemies[0].hp,3200);assert.equal(r.pending_initialization,false);
 f.ctx.number=()=>0;assert.equal(f.ctx.snapshot().enemies[0].hp,0,'initialized Boss death must remain visible');
});
test('native enemy attack snapshots retain commands until a full-key receipt',()=>{
 const f=fixture('host',{enemy_attack_replay:true});
 f.cfg.markers=[{id:'spawn'}];f.ctx.targets=new Set(['spawn']);
 f.ctx.attackOutbox.push({session_id:'test',resource:9,host_epoch:1,client_epoch:1,combat_generation:1,channel:'attack',sequence:1,target:'spawn',oi:899,hfii:251,group:100,layer:6,x:10,y:20});
 const a=f.ctx.snapshot(),b=f.ctx.snapshot();
 assert.equal(a.attacks.length,1);assert.equal(b.attacks.length,1);assert.equal(f.ctx.attackOutbox.length,1);
 assert.equal(f.ctx.RoleTrialCore.validate(b,f.cfg,'host'),b);
 assert.throws(()=>f.ctx.RoleTrialCore.validate({...b,attacks:[{...b.attacks[0],host_epoch:2}]},f.cfg,'host'));
 assert.throws(()=>f.ctx.RoleTrialCore.validate({...b,role:'client',attacks:[],receipts:[{sequence:1}]},f.cfg,'client'));
});

test('retired Boss attacks stay in the FIFO as non-executable cancellations until acknowledged',()=>{
 const f=fixture('host',{enemy_attack_replay:true,markers:[{id:'spawn'}],
  normal_bosses:[{boss_id:'succubus',main_oi:2115,combat_birth_groups:[{source_group:13150,action_offset:3227566}]}]});
 const {ctx,cfg}=f,core=ctx.RoleTrialCore,target='dynamic:boss:succubus:native:13150:3227566:0';
 const boss={...core.operationKey(cfg,'attack',1,1,1),target,oi:899,hfii:251,group:100,layer:6,x:10,y:20};
 const live={...boss,sequence:2,target:'spawn'};
 ctx.targets=new Set([target,'spawn']);ctx.attackOutbox.push(boss,live);
 ctx.peerEpoch=1;ctx.operationJournal=new core.OperationJournal('test');ctx.reconciledAttacks=[];
 ctx.operationJournal.register(boss);ctx.operationJournal.register(live);
 vm.runInContext(source.slice(source.indexOf('function resolutionRow('),source.indexOf('function closeOperations(')),ctx);
 const pkt=ctx.snapshot(),cancel={...core.keyOf(boss),target,cancelled:true};
 assert.deepEqual(Array.from(pkt.active_keys),['spawn']);
 assert.deepEqual(JSON.parse(JSON.stringify(pkt.attacks)),[cancel,live]);
 assert.equal(core.validate(pkt,cfg,'host',1),pkt);
 assert.equal(core.validate(pkt,{...cfg,role:'client'},'host'),pkt);
 assert.deepEqual(ctx.snapshot().attacks,pkt.attacks);
 for(const bad of [boss,{...boss,cancelled:true},{...cancel,cancelled:false},{...cancel,target:'spawn'},
    {...cancel,target:target.replace('13150','13151')},{...cancel,client_epoch:2},{...cancel,sequence:0}]){
  assert.throws(()=>core.validate({...pkt,attacks:[bad]},cfg,'host',1));
 }
 ctx.consumeReceipts([core.makeReceipt(cancel,'cancelled','retired','caster retired')]);
 assert.deepEqual(JSON.parse(JSON.stringify(ctx.snapshot().attacks)),[live]);
 ctx.consumeReceipts([core.makeReceipt(live,'committed','played','caster alive')]);
 assert.equal(ctx.attackOutbox.length,0);assert.equal(ctx.operationJournal.summary().complete,true);
 assert.equal(ctx.operationJournal.summary().counts.cancelled,1);assert.equal(ctx.operationJournal.summary().counts.committed,1);
});
test('a Boss default positive HP does not bypass its original companion initialization',()=>{
 const f=fixture('host',{}),p={add:n=>({readS32:()=>n===0x4c?100:200,readU32:()=>6})};
 let initialized=false;
 const r={id:'boss',oi:812,num:4,creation_id:9,p,pending_initialization:true,initialization_av:12};
 f.ctx.inTable=()=>true;f.ctx.number=(_p,index)=>index===12?(initialized?1:0):(initialized?2000:9999);f.ctx.enemies.set(4,r);
 assert.equal(f.ctx.snapshot().enemies.length,0);assert.equal(r.pending_initialization,true);
 initialized=true;assert.equal(f.ctx.snapshot().enemies[0].hp,2000);assert.equal(r.pending_initialization,false);
});
test('the visible equipped weapon sprite is exported and the hidden pose is not',()=>{
 const f=fixture('host',{});
 f.cfg.weapon_images=[{oi:493,hfii:1548,layer:6},{oi:1229,hfii:1547,layer:6}];
 const raw=new ArrayBuffer(16),view=new DataView(raw);
 view.setUint32(0,0x7100,true);view.setUint32(8,0x7200,true);
 const table={readByteArray(n){return raw.slice(0,n);}};
 const old=f.ctx.ptr;
 f.ctx.ptr=address=>{
  if(address!==0x7100&&address!==0x7200)return old(address);
  const hidden=address===0x7200,oi=hidden?1229:493,hfii=hidden?1547:1548;
  return {add(n){return {readU16:()=>n===0x12?oi:n===0x10?hfii:n===0x7c?(hidden?1:0):n===0x220?0x20:0,
   readS16:()=>n===0x18?2:0,readU32:()=>n===0xbc?0x200:n===0x84?6:n===4?0x400:0,
   readS32:()=>0,readFloat:()=>1,readDouble:()=>1};}};
 };
 f.ctx.rh={add(offset){
  if(offset===0x40)return{readU32:()=>2};
  if(offset===0x1278)return{readPointer:()=>table};
  if(offset===0x18)return{readPointer:()=>({add:()=>({readPointer:()=>({isNull:()=>false,equals:()=>true,readS32:()=>~311})})})};
  throw new Error('unexpected rh offset '+offset);
 }};
 f.ctx.enemyMarkerOis=new Set();f.ctx.effectTypes=new Set();const packet=f.ctx.snapshot();
 assert.equal(packet.weapons.length,1);
 assert.equal(packet.weapons[0].oi,493);
 assert.equal(packet.weapons[0].hfii,1548);
 assert.equal(packet.weapons[0].animation,0);
 assert.equal(f.ctx.RoleTrialCore.validate(packet,f.cfg,'host'),packet);
});
test('expired dynamic and wave targets are pruned before active_keys emission',()=>{
 const f=fixture('client',{markers:[{id:'static-a',oi:781,enemy_oi:781,coop_enabled:true}]});
 const staleDyn='dynamic:dynamic:blood-knight:native:13107:1310716:0';
 const staleWave='dynamic:wave:wave-walking-parasite:native:9803:2509388:0';
 f.ctx.targets=new Set(['static-a',staleDyn,staleWave]);
 const pkt=f.ctx.snapshot();
 assert.deepEqual(Array.from(pkt.active_keys),['static-a']);
 assert.deepEqual(Array.from(f.ctx.targets),['static-a']);
 assert.equal(f.ctx.RoleTrialCore.validate(pkt,f.cfg,'client'),pkt);
});
test('OIL-indexed snapshot fast path walks only live watched OIs without bulk-scanning 20k slots',()=>{
 const oilStart=source.indexOf('function oilEntryByOi(oi){'),oilEnd=source.indexOf('\nfunction countLiveByOi(',oilStart);
 assert(oilStart>=0&&oilEnd>oilStart);
 const f=fixture('host',{});
 f.cfg.weapon_images=[{oi:493,hfii:1548,layer:6}];
 f.ctx.enemyMarkerOis=new Set([781]);f.ctx.effectTypes=new Set([925]);
 let bulkReads=0,registered=0;
 f.ctx.registerEnemy=()=>{registered++;};
 const makeObj=(slot,oi,hfii,nextSlot)=>({
  isNull:()=>false,
  add(n){return{
   readU16:()=>n===0x12?oi:n===0x10?hfii:n===0x7c?0:n===0x220?0x20:0,
   readS16:()=>n===0x16?nextSlot:n===0x18?2:0,
   readU32:()=>n===0xbc?0x200:n===0x84?6:n===4?0x400:0,
   readS32:()=>0,readFloat:()=>1,readDouble:()=>1
  };}
 });
 const objects=new Map([[7,makeObj(7,781,100,-1)],[42,makeObj(42,493,1548,-1)]]);
 const oils=[{oi:781,count:1,head:7},{oi:493,count:1,head:42},{oi:925,count:0,head:-1}];
 const bankPtr={
  isNull:()=>false,equals:other=>other===bankPtr,
  add(off){const entry=oils[(off/0x92)|0];return{readU16:()=>entry.oi,add(sub){return{readS16:()=>sub===6?entry.head:-1,readS32:()=>sub===0x10?entry.count:0};}};}
 };
 const tableStub={
  add(off){return{readPointer:()=>objects.get(off/8)||{isNull:()=>true}};},
  readByteArray(){bulkReads++;throw new Error('should not bulk-scan 20k table when OIL cache is active');}
 };
 f.ctx.rh={add(offset){
  if(offset===0x40)return{readU32:()=>20000};
  if(offset===0x54)return{readU32:()=>oils.length};
  if(offset===0x58)return{readPointer:()=>bankPtr};
  if(offset===0x1278)return{readPointer:()=>tableStub};
  if(offset===0x18)return{readPointer:()=>({add:()=>({readPointer:()=>({isNull:()=>false,equals:()=>true,readS32:()=>~311})})})};
  throw new Error('unexpected rh offset '+offset);
 }};
 vm.runInContext(source.slice(oilStart,oilEnd),f.ctx);
 f.ctx.nativeMetrics.snapshot_slots_scanned=0;
 const packet=f.ctx.snapshot();
 assert.equal(bulkReads,0);
 assert.equal(registered,1);
 assert.equal(packet.weapons.length,1);
 assert.equal(packet.weapons[0].oi,493);
 assert.equal(f.ctx.nativeMetrics.snapshot_slots_scanned,2);
 assert.equal(f.ctx.RoleTrialCore.validate(packet,f.cfg,'host'),packet);
});
