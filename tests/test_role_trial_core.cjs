const{test}=require('node:test'),assert=require('node:assert/strict');
const{Authority,EncounterAuthority,normalize,validate,SCHEMA}=require('../tools/role_trial_core.js');
const capabilities={binding:true,movement:true,damage:true,attacks:true,death:true,corpse:true,absorption:true,rewards:true,phases:true,snapshot_restore:true};
const cfg={trial:'run',dat_sha256:'dat',frame_resource:9,epoch:1,width:1000,height:1000,body:{layer:6},markers:['spawn-a','spawn-b','spawn-c'].map(id=>({id,coop_enabled:true,lethal_enabled:true,capabilities})),effect_templates:[]};
function packet(){return{schema:SCHEMA,trial:'run',role:'client',dat:'dat',resource:9,epoch:1,sequence:1,ack:0,active_keys:[],attacks:[],absorption:null,bars:null,casts:[],receipts:[],facts:null,target_pose:null,
 pose:{x:10,y:20,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0},
 character:{weapon:106,category:-6,hp:311,max_hp:323,mp:100,max_mp:120,level:2,currency:0,attributes:[2,1,1,1,1,1],equipment:Array(14).fill(0),skill_rewards:Array(7).fill(0),inventory:Array(150).fill(0),item_state:Array(50).fill(0)},enemies:[],effects:[],weapons:[],hits:[]};}
test('only a shared R9 packet can announce a lower lever unlock',()=>{
 const shared={...cfg,sync_mode:'shared'};
 for(const role of ['client','host']){
  const p={...packet(),role,r9_lower_lever:true};
  assert.equal(validate(p,shared,role),p);
  assert.throws(()=>validate(p,{...cfg,sync_mode:'guest'},role));
  for(const change of [{resource:10},{r9_lower_lever:1},{r9_lower_lever:false},{r9_lower_lever:{}},{r9_platform:true}])
   assert.throws(()=>validate({...p,...change},shared,role));
 }
});
test('late-game skill observations preserve the seven-field legacy prefix',()=>{
 for(const n of [7,14]){const p=packet();p.character.skill_rewards=Array(n).fill(0);assert.doesNotThrow(()=>validate(p,cfg,'client'));}
 for(const n of [0,8,13,15]){const p=packet();p.character.skill_rewards=Array(n).fill(0);assert.throws(()=>validate(p,cfg,'client'));}
});
test('a maxed graduation-save character is accepted and bad fields are named',()=>{
 const p=packet();p.character.currency=1500000000;p.character.level=127;p.character.attributes=[99,99,99,99,99,99];
 p.character.hp=10000000;p.character.max_hp=10000000;
 assert.doesNotThrow(()=>validate(p,cfg,'client'));
 // Level cap is the audited attribute-derived maximum: 6*99-5 = 589.
 const maxed=packet();maxed.character.level=589;assert.doesNotThrow(()=>validate(maxed,cfg,'client'));
 const bad=packet();bad.character.currency=2147483648;
 assert.throws(()=>validate(bad,cfg,'client'),/currency=2147483648/);
 const bad2=packet();bad2.character.attributes=[2,1,1,1,1,100];
 assert.throws(()=>validate(bad2,cfg,'client'),/attributes\[5\]=100/);
 const bad3=packet();bad3.character.level=590;
 assert.throws(()=>validate(bad3,cfg,'client'),/level=590/);
});
test('native hit commits use host HP and double durability without killing the test NPC',()=>{
 const a=new Authority('spawn-a'),h={sequence:1,target:'spawn-a',damage:20};
 assert.equal(a.apply(h,68).hp,58);assert.equal(a.apply(h,58).duplicate,true);assert.equal(a.commits,1);
 assert.equal(a.apply({...h,sequence:2,damage:200},58).hp,1);
 assert.throws(()=>a.apply({...h,sequence:4},20));assert.throws(()=>a.apply({...h,sequence:3,target:'other'},20));
 assert.equal(normalize(10,-10).hp,1);assert.throws(()=>normalize(10,11));
});
test('encounter authority keeps one global sequence across several armed enemies',()=>{
 const a=new EncounterAuthority();assert.equal(a.arm('spawn-a'),1);assert.equal(a.arm('spawn-b'),2);
 const first={sequence:1,target:'spawn-a',damage:20},second={sequence:2,target:'spawn-b',damage:20};
 assert.equal(a.apply(first,68).hp,58);assert.equal(a.apply(second,68).hp,58);
 assert.equal(a.ack,2);assert.equal(a.commits,2);
 assert.equal(a.apply(first,58).duplicate,true);assert.equal(a.commits,2);
 assert.deepEqual(a.stats('spawn-a'),{target:'spawn-a',commits:1,duplicates:1,ignored:0,rejects:0});
 assert.deepEqual(a.stats('spawn-b'),{target:'spawn-b',commits:1,duplicates:0,ignored:0,rejects:0});
 assert.equal(a.apply({sequence:3,target:'spawn-a',damage:10},58).hp,53);
 assert.equal(a.summary().armed,2);assert.deepEqual(a.summary().targets,['spawn-a','spawn-b']);
});
test('an enemy outside the encounter can never take damage but still advances the ack',()=>{
 const a=new EncounterAuthority();a.arm('spawn-a');
 assert.throws(()=>a.apply({sequence:1,target:'spawn-c',damage:10},68),/unarmed/);
 assert.equal(a.commits,0);assert.equal(a.ack,0);
 assert.deepEqual(a.reject({sequence:1,target:'spawn-c',damage:10}),{rejected:true,duplicate:false,target:'spawn-c'});
 assert.equal(a.ack,1);assert.equal(a.commits,0);assert.equal(a.rejects,1);
 // A duplicate intent after the reject is still caught by the same ack.
 assert.equal(a.reject({sequence:1,target:'spawn-c',damage:10}).duplicate,true);
 assert.throws(()=>a.apply({sequence:3,target:'spawn-a',damage:10},68),/sequence/);
 assert.equal(a.apply({sequence:2,target:'spawn-a',damage:10},58).hp,53);
});
test('each armed enemy dies once and late hits on its corpse are consumed without damage',()=>{
 const a=new EncounterAuthority(true);a.arm('spawn-a');a.arm('spawn-b');
 assert.equal(a.apply({sequence:1,target:'spawn-a',damage:40},10).hp,0);
 assert.equal(a.apply({sequence:2,target:'spawn-a',damage:40},0).ignored_dead,true);
 assert.equal(a.apply({sequence:3,target:'spawn-b',damage:200},68,false).hp,1);
 assert.equal(a.commits,2);assert.equal(a.stats('spawn-a').ignored,1);
 assert.throws(()=>new EncounterAuthority(false).apply({sequence:1,target:'spawn-a',damage:1},10,true),/unarmed/);
 const restricted=new EncounterAuthority(false);restricted.arm('spawn-a');
 assert.throws(()=>restricted.apply({sequence:1,target:'spawn-a',damage:1},10,true),/lethal policy/);
 assert.equal(normalize(0.5,-0.5,true).hp,0);assert.equal(normalize(0.5,0,true).hp,0.25);
});
test('role snapshots cannot contain pointers, foreign sessions or arbitrary NPC targets',()=>{
 const p=packet();assert.equal(validate(p,cfg,'client'),p);
 for(const change of [{address:123},{trial:'other'},{role:'host'},{resource:4096},{active_keys:['other']},
  {active_keys:['spawn-a','spawn-a']},{active_keys:['spawn-a','spawn-b','spawn-c','spawn-d']},{pose:{...p.pose,scale_x:NaN}},
  {hits:[{sequence:1,target:'other',damage:10,weapon:106}]}])assert.throws(()=>validate({...p,...change},cfg,'client'));
 const armed={...p,active_keys:['spawn-a','spawn-b']};
 assert.equal(validate(armed,cfg,'client'),armed);
});
test('every compiled placement can be armed beyond the former 64-target cap',()=>{
 const markers=Array.from({length:130},(_,n)=>({id:'spawn-'+n,coop_enabled:true,lethal_enabled:true,capabilities}));
 const config={...cfg,markers},p={...packet(),active_keys:markers.map(row=>row.id)};
 assert.equal(validate(p,config,'client'),p);
 assert.throws(()=>validate({...p,active_keys:[...p.active_keys,'not-a-placement']},config,'client'));
});
test('enemy attack intents are host-only, ordered and bound to the armed encounter',()=>{
 const attack={session_id:'run',resource:9,host_epoch:1,client_epoch:1,combat_generation:1,channel:'attack',sequence:1,target:'spawn-a',group:1024,oi:899,hfii:253,layer:0,x:944,y:767};
 const host={...packet(),role:'host',combat_generation:1,active_keys:['spawn-a'],attacks:[attack]};
 assert.equal(validate(host,cfg,'host'),host);
 // Only the host may ask the peer to replay an attack.
 assert.throws(()=>validate({...packet(),attacks:[attack]},cfg,'client'),/client cannot export/);
 // The intent must belong to an armed enemy, be ordered and stay in bounds.
 assert.throws(()=>validate({...host,active_keys:[]},cfg,'host'));
 assert.throws(()=>validate({...host,attacks:[{...attack,target:'spawn-c'}]},cfg,'host'));
 assert.throws(()=>validate({...host,attacks:[{...attack,sequence:0}]},cfg,'host'));
 assert.throws(()=>validate({...host,attacks:[{...attack,layer:32}]},cfg,'host'));
 assert.throws(()=>validate({...host,attacks:[{...attack,sequence:2},{...attack,sequence:1}]},cfg,'host'));
 const two={...host,attacks:[attack,{...attack,sequence:2}]};
 assert.equal(validate(two,cfg,'host'),two);
});

test('operation receipts come from the side that executed the peer operation',()=>{
 const base={session_id:'run',resource:9,host_epoch:1,client_epoch:1,combat_generation:1,sequence:1,
  outcome:'committed',receipt:'native:1',reason:''};
 const attack={...base,channel:'attack'},hit={...base,channel:'hit'};
 const client={...packet(),receipts:[attack]},host={...packet(),role:'host',receipts:[hit]};
 assert.equal(validate(client,cfg,'client'),client);
 assert.equal(validate(host,cfg,'host'),host);
 assert.throws(()=>validate({...packet(),receipts:[hit]},cfg,'client'),/wrong role exported operation receipt/);
 assert.throws(()=>validate({...packet(),role:'host',receipts:[attack]},cfg,'host'),/wrong role exported operation receipt/);
});

test('absorption wire carries one request or host commit per corpse of the shared encounter',()=>{
 const config={...cfg,absorption_proof:true};
 const p={...packet(),role:'host',active_keys:['spawn-a','spawn-b'],
  absorption:[{target:'spawn-a',sequence:1,amount:20},{target:'spawn-b',sequence:1,amount:20}]};
 assert.equal(validate(p,config,'host'),p);
 const request={...p,role:'client'};assert.equal(validate(request,config,'client'),request);
 for(const bad of [
   {target:'spawn-a',sequence:2,amount:20},
   {target:'other',sequence:1,amount:20},
   {target:'spawn-a',sequence:1,amount:40},
   {target:'spawn-c',sequence:1,amount:20}])
  assert.throws(()=>validate({...p,absorption:[bad]},config,'host'));
 // The same corpse may be requested or committed once, never twice.
 assert.throws(()=>validate({...p,absorption:[{target:'spawn-a',sequence:1,amount:20},{target:'spawn-a',sequence:1,amount:20}]},config,'host'));
 // A corpse outside the armed set is not deliverable at all.
 assert.throws(()=>validate({...p,active_keys:['spawn-a']},config,'host'));
});
test('equipped weapon sprites are a two-image presentation list',()=>{
 const images=[{oi:493,hfii:1548,layer:6},{oi:1229,hfii:1547,layer:6}];
 const config={...cfg,weapon_images:images};
 const standing={...packet().pose,oi:493,hfii:1548,layer:6};
 const crouch={...packet().pose,oi:1229,hfii:1547,layer:6};
 const p={...packet(),weapons:[standing]};
 assert.equal(validate(p,config,'client'),p);
 assert.equal(validate({...p,weapons:[standing,crouch]},config,'client').weapons.length,2);
 assert.throws(()=>validate({...p,weapons:[standing,{...crouch,hfii:1}]},config,'client'),/invalid weapon image/);
 assert.throws(()=>validate({...p,weapons:[standing,standing]},config,'client'),/invalid weapon image/);
 assert.throws(()=>validate({...p,weapons:[standing,crouch,standing]},config,'client'),/invalid weapon image list/);
 assert.equal(validate({...packet(),resource:10,weapons:[{oi:493,hfii:999,layer:4}]},cfg,'client').resource,10);
});
test('skill presentation accepts audited native templates but rejects editor and enemy aliases',()=>{
 const config={...cfg,effect_templates:[{oi:782,hfii:606,layer:0},{oi:1410,hfii:4446,layer:0},{oi:1411,hfii:4445,layer:0}]};
 const p=packet(),model={...p.pose,id:1,oi:1410,hfii:4446,layer:6};
 p.effects=[model];assert.equal(validate(p,config,'client'),p);
 for(const bad of [{...model,hfii:4447},{...model,oi:782,hfii:247},{...model,oi:1411,hfii:4446},{...model,layer:7}])
  assert.throws(()=>validate({...p,effects:[bad]},config,'client'));
});
test('skill wire lifecycle is bound to the epoch and an audited native birth',()=>{
 const birth={source_group:9682,parent_oi:937,oi:1408,hfii:4439};
 const config={...cfg,effect_templates:[{oi:1408,hfii:4439,layer:0}],player_effects:{root_oi:782,births:[birth]}};
 const p=packet(),model={...p.pose,id:1,oi:1408,hfii:4439,layer:0,
  skill:{caster:'client',cast_id:'1:1',object_key:'8:1',parent_key:null,source_group:9682}};
 assert.equal(validate({...p,effects:[model]},config,'client').effects[0],model);
 for(const skill of [{...model.skill,caster:'host'},{...model.skill,cast_id:'2:1'},
  {...model.skill,source_group:9999},{...model.skill,source_group:null},
  {...model.skill,parent_key:'8:1'}])
  assert.throws(()=>validate({...p,effects:[{...model,skill}]},config,'client'));
 const duplicate={...model,id:2,skill:{...model.skill,cast_id:'1:2'}};
 assert.throws(()=>validate({...p,effects:[model,duplicate]},config,'client'),/lifecycle/);
});
function dynamicFixture(){
 const encounter={encounter_id:'blood-knight',owned_ois:[812],native_plan:{combat_ois:[812],lethal_ois:[812],applications:[{source_group:13107,groups:[{source_group:13107,action_offset:1310716}]}]}};
 const spawn={kind:'dynamic',parent_id:'blood-knight',event_point:'native:13107:1310716',ordinal:0,generation:1};
 const id='dynamic:dynamic:blood-knight:native:13107:1310716:0';
 return {config:{...cfg,encounters:[encounter]},spawn,id,enemy:{id,oi:812,x:100,y:100,layer:6,hp:200,spawn}};
}
test('source-created Boss rows share hit/attack identity without opening static lethal mode',()=>{
 const {config,spawn,id,enemy}=dynamicFixture(),host={...packet(),role:'host',combat_generation:1,enemies:[enemy],active_keys:[id]};
 assert.equal(validate(host,config,'host'),host);
 const hit={session_id:'run',resource:9,host_epoch:1,client_epoch:1,combat_generation:1,channel:'hit',sequence:1,target:id,damage:20,weapon:106};
 const client={...host,role:'client',hits:[hit]};assert.equal(validate(client,config,'client'),client);
 const {damage,weapon,...attackBase}=hit,attack={...attackBase,channel:'attack',group:13107,oi:899,hfii:1,layer:6,x:100,y:100};
 const hostAttack={...host,attacks:[attack]};assert.equal(validate(hostAttack,config,'host'),hostAttack);
 // The source-bound Boss may reach zero even when generic allow_death is off.
 const defeated={...host,enemies:[{...enemy,hp:0}]};assert.equal(validate(defeated,config,'host'),defeated);
 assert.throws(()=>validate({...packet(),role:'host',enemies:[{id:'spawn-a',oi:781,x:0,y:0,layer:0,hp:0}]},cfg,'host'),/lethal/);
});
test('dynamic entity validation rejects aliases, foreign generations and undeclared sources',()=>{
 const {config,spawn,id,enemy}=dynamicFixture(),p={...packet(),role:'host',enemies:[enemy],active_keys:[id]};
 for(const row of [{...enemy,id:'dynamic:coordinate-alias'},{...enemy,oi:781},{...enemy,spawn:{...spawn,generation:2}},
   {...enemy,spawn:{...spawn,event_point:'native:999:1310716'}},{...enemy,spawn:{...spawn,ordinal:1}},
   {...enemy,spawn:{...spawn,parent_id:'other'}}])assert.throws(()=>validate({...p,enemies:[row]},config,'host'));
 assert.throws(()=>validate({...packet(),active_keys:[id]},config,'client'),/unbound/);
});
test('dynamic rematch event points and host-only enemy visual_pose are validated strictly',()=>{
 const {config,enemy}=dynamicFixture();
 const rematchApps=[{encounter_id:'blood-knight',source_group:13147,
   groups:[{source_group:13147,offset:3225654,size:400,action_offset:3226242,flags:0x2040,conditions:[]}],actor_ois:[1279]}];
 const rSpawn={kind:'dynamic',parent_id:'blood-knight',event_point:'native:13147:3226242',ordinal:0,generation:1};
 const rId='dynamic:dynamic:blood-knight:native:13147:3226242:0';
 const vPose={x:2317,y:281,animation:14,direction:16,frame:3,scale_x:1,scale_y:1,angle:0};
 const rEnemy={id:rId,oi:812,x:2317,y:297,layer:6,hp:1950,spawn:rSpawn,visual_pose:vPose};
 const cfgWithRematch={...config,encounter_rematch_applications:rematchApps};
 const hostPkt={...packet(),role:'host',combat_generation:1,enemies:[rEnemy],active_keys:[rId]};
 assert.equal(validate(hostPkt,cfgWithRematch,'host'),hostPkt);
 assert.throws(()=>validate(hostPkt,config,'host'),/not source-bound/);
 assert.throws(()=>validate({...hostPkt,role:'client'},cfgWithRematch,'client'),/client cannot export enemy visual pose/);
 assert.throws(()=>validate({...hostPkt,enemies:[{...rEnemy,visual_pose:{...vPose,scale_x:0}}]},cfgWithRematch,'host'),/invalid original-role pose/);
 assert.throws(()=>validate({...hostPkt,enemies:[{...rEnemy,visual_pose:{...vPose,extra:1}}]},cfgWithRematch,'host'),/invalid enemy visual pose/);
 // Regular marker enemies also support Host-only visual_pose for 60fps animation sync,
 // while still rejecting client visual_pose and malformed poses.
 const staticVisualPkt={...packet(),role:'host',enemies:[{id:'spawn-a',oi:781,x:0,y:0,layer:0,hp:100,visual_pose:vPose}]};
 assert.equal(validate(staticVisualPkt,cfg,'host'),staticVisualPkt);
 assert.throws(()=>validate({...staticVisualPkt,role:'client'},cfg,'client'),/client cannot export enemy visual pose/);
 assert.throws(()=>validate({...staticVisualPkt,enemies:[{id:'spawn-a',oi:781,x:0,y:0,layer:0,hp:100,visual_pose:{...vPose,extra:1}}]},cfg,'host'),/invalid enemy visual pose/);
});
test('a queued wave hit survives despawn without authorizing a new active target',()=>{
 const config={...cfg,markers:[],wave_spawners:[{spawner_id:'wave-walking-parasite',enemy_oi:1158,
   spawn_actions:[{source_group:9803,action_offset:2509388}]}]};
 const target='dynamic:wave:wave-walking-parasite:native:9803:2509388:18';
 const hit={session_id:'run',resource:9,host_epoch:1,client_epoch:2,combat_generation:2,channel:'hit',sequence:5,target,damage:29,weapon:100};
 const p={...packet(),role:'client',epoch:2,combat_generation:2,enemies:[],active_keys:[],hits:[hit]};
 assert.equal(validate(p,{...config,role:'client',epoch:2},'client',1),p);
 assert.equal(validate(p,{...config,role:'host',epoch:1},'client'),p);
 assert.throws(()=>validate({...p,active_keys:[target]},config,'client'),/unbound/);
 for(const bad of [target.replace('9803','9804'),target.replace('2509388','1'),target.replace('walking','running'),
   target+'x',target+'\n',target.replace(':18',':018'),target.replace(':18',':1000001'),target.replace('wave:', 'boss:')]){
  assert.throws(()=>validate({...p,hits:[{...hit,target:bad}]},config,'client'),/invalid native hit intent/);
 }
 assert.throws(()=>validate({...p,hits:[{...hit,client_epoch:1}]},config,'client'),/stale hit/);
 assert.throws(()=>validate({...p,hits:[{...hit,damage:0}]},config,'client'),/invalid native hit intent/);
});
test('late Boss hits stay ordered alongside live hits without minting an active enemy',()=>{
 const {config,id}=dynamicFixture();
 config.normal_bosses=[{boss_id:'succubus',main_oi:2115,combat_birth_groups:[{source_group:13150,action_offset:3227566}]}];
 config.encounter_rematch_applications=[{encounter_id:'blood-knight',groups:[{source_group:13147,action_offset:3226242}]}];
 const boss='dynamic:boss:succubus:native:13150:3227566:0',rematch='dynamic:dynamic:blood-knight:native:13147:3226242:127';
 const hit={session_id:'run',resource:9,host_epoch:1,client_epoch:2,combat_generation:2,channel:'hit',damage:29,weapon:100};
 const hits=[boss,id,rematch,'spawn-a'].map((target,i)=>({...hit,sequence:i+1,target}));
 const p={...packet(),epoch:2,combat_generation:2,active_keys:['spawn-a'],hits};
 assert.equal(validate(p,{...config,role:'client',epoch:2},'client',1),p);
 assert.equal(validate(p,{...config,role:'host'},'client'),p);
 for(const target of [boss,id,rematch])assert.throws(()=>validate({...p,active_keys:[target]},config,'client'),/unbound/);
 for(const target of [boss.replace('13150','13151'),boss.replace('3227566','1'),boss+'00',boss+'1000001',
   boss.replace('succubus','other'),id.replace('13107','13147'),rematch.replace(':127',':128'),
   id.replace('dynamic:dynamic:','dynamic:boss:'),rematch.replace('blood-knight','other')]){
  assert.throws(()=>validate({...p,hits:[{...hits[0],target}]},config,'client'),/invalid native hit intent/);
 }
 assert.throws(()=>validate({...p,hits:[hits[1],hits[0]]},config,'client'),/invalid native hit intent/);
 assert.throws(()=>validate({...p,hits:[{...hits[0],host_epoch:2}]},config,'client'),/stale hit key/);
});
test('wave enemy provenance and bounds are source-bound and allow lethal state',()=>{
 const spawners=[{spawner_id:'wave-walking-parasite',spawner_oi:1160,enemy_oi:1158,hp_carrier_oi:null,
   companion_ois:[1159,1615],hfii:736,initialization_av:12,despawn_flag:4,layer_from_player:true,copy_y_to_av:24,
   spawn_av_init:{},spawn_actions:[{source_group:9803,offset:2508920,action_offset:2509388}],
   client_mask_groups:[{source_group:9803,offset:2508920}]}];
 const config={...cfg,allow_death:false,markers:[],wave_spawners:spawners};
 const spawn={kind:'wave',parent_id:'wave-walking-parasite',event_point:'native:9803:2509388',ordinal:0,generation:1};
 const id='dynamic:wave:wave-walking-parasite:native:9803:2509388:0';
 const enemy={id,oi:1158,x:2400,y:1200,layer:6,hp:100,spawn};
 const hostPkt={...packet(),role:'host',enemies:[enemy],active_keys:[id]};
 assert.equal(validate(hostPkt,config,'host'),hostPkt);
 const lethalPkt={...hostPkt,enemies:[{...enemy,hp:0}]};
 assert.equal(validate(lethalPkt,config,'host'),lethalPkt);
 assert.throws(()=>validate({...hostPkt,enemies:[{...enemy,visual_pose:{x:1,y:1,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0}}]},config,'host'),/wave enemy cannot export visual pose/);
 assert.throws(()=>validate({...hostPkt,enemies:[{...enemy,oi:781}]},config,'host'),/wave enemy family is not declared/);
 assert.throws(()=>validate({...hostPkt,enemies:[{...enemy,spawn:{...spawn,parent_id:'missing'}}]},config,'host'),/wave enemy family is not declared/);
 assert.throws(()=>validate({...hostPkt,enemies:[{...enemy,spawn:{...spawn,event_point:'native:9803:1'}}]},config,'host'),/not source-bound/);
 const badId='dynamic:wave:wave-walking-parasite:native:9803:2509388:1';
 assert.throws(()=>validate({...hostPkt,active_keys:[badId],enemies:[{...enemy,id:badId}]},config,'host'),/identity differs/);
 const tooMany=Array.from({length:33},(_,i)=>({...enemy,id:'dynamic:wave:wave-walking-parasite:native:9803:2509388:'+i,spawn:{...spawn,ordinal:i}}));
 assert.throws(()=>validate({...packet(),role:'host',enemies:tooMany,active_keys:tooMany.map(e=>e.id)},config,'host'),/exceeded|bound/);
});
test('split-map statue travel accepts wide/tall coordinates from another resource while enforcing same-map bounds',()=>{
 // Exact regression: Host warps via statue to R13 flooded room (width=38400, x=31056, y=1337)
 // while Client is still on R9 (width=19200, height=5120).
 const r9ClientCfg={...cfg,frame_resource:9,width:19200,height:5120};
 const r13HostCfg={...cfg,frame_resource:13,width:38400,height:2560};
 const hostOnR13={...packet(),role:'host',resource:13,
  pose:{...packet().pose,x:31056,y:1337},
  target_pose:{body_x:31046,body_y:1376,proxy_x:31046,proxy_y:1376}};
 assert.equal(validate(hostOnR13,r9ClientCfg,'host'),hostOnR13);
 // Reverse split-map direction: Client on R14 clock tower (y=9800) while Host is on R13 (height=2560).
 const clientOnR14={...packet(),role:'client',resource:14,
  pose:{...packet().pose,x:29000,y:9800},
  target_pose:{body_x:28990,body_y:9839,proxy_x:28990,proxy_y:9839}};
 assert.equal(validate(clientOnR14,r13HostCfg,'client'),clientOnR14);
 // Same-resource packets still enforce exact local frame bounds.
 assert.throws(()=>validate({...hostOnR13,resource:9},r9ClientCfg,'host'),/invalid original-role pose/);
 assert.throws(()=>validate({...clientOnR14,resource:13},r13HostCfg,'client'),/invalid original-role pose/);
});
test('asymmetric map-travel epochs (host_epoch !== client_epoch) pass both self-validation and peer-validation for hits and attacks',()=>{
 // Exact regression: Host at epoch 2, Client at epoch 3 on R14; Client hits spawn-a (or Elemental 7028).
 const hostCfg={...cfg,role:'host',frame_resource:14,epoch:2,max_pending_hits:256,max_attack_outbox:64};
 const clientCfg={...cfg,role:'client',frame_resource:14,epoch:3,max_pending_hits:256,max_attack_outbox:64};
 const hit={session_id:'run',resource:14,host_epoch:2,client_epoch:3,combat_generation:4,channel:'hit',sequence:1,target:'spawn-a',damage:245,weapon:400};
 const clientSnap={...packet(),role:'client',resource:14,epoch:3,combat_generation:4,active_keys:['spawn-a'],hits:[hit]};
 // 1. Client tickHook self-validation (passes peerEpoch=2)
 assert.equal(validate(clientSnap,clientCfg,'client',2),clientSnap);
 // 2. Host accept() peer-validation
 assert.equal(validate(clientSnap,hostCfg,'client'),clientSnap);
 // 3. Genuinely stale hit epoch is still rejected on both sides
 assert.throws(()=>validate({...clientSnap,hits:[{...hit,host_epoch:1}]},clientCfg,'client',2),/stale hit key/);
 assert.throws(()=>validate({...clientSnap,hits:[{...hit,host_epoch:1}]},hostCfg,'client'),/stale hit key/);
 // 4. Symmetric Host enemy-attack self-validation & Client peer-validation when host_epoch=2, client_epoch=3
 const atk={session_id:'run',resource:14,host_epoch:2,client_epoch:3,combat_generation:4,channel:'attack',sequence:1,target:'spawn-a',group:1024,oi:899,hfii:253,layer:0,x:500,y:500};
 const hostSnap={...packet(),role:'host',resource:14,epoch:2,combat_generation:4,active_keys:['spawn-a'],attacks:[atk]};
 assert.equal(validate(hostSnap,hostCfg,'host',3),hostSnap);
 assert.equal(validate(hostSnap,clientCfg,'host'),hostSnap);
 assert.throws(()=>validate({...hostSnap,attacks:[{...atk,client_epoch:1}]},hostCfg,'host',3),/stale attack key/);
});
