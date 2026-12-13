const{test}=require('node:test'),assert=require('node:assert/strict');
require('../tools/world_facts_core.js');require('../tools/counter_visual_core.js');
const{validate,SCHEMA}=require('../tools/role_trial_core.js');
const capabilities={binding:true,movement:true,damage:true,attacks:true,death:true,corpse:true,absorption:true,rewards:true,phases:true,snapshot_restore:true};
const marker=(id,enemy_oi)=>({id,enemy_oi,coop_enabled:true,lethal_enabled:true,capabilities});
const cfg={trial:'run',dat_sha256:'dat',frame_resource:9,epoch:1,width:1000,height:1000,body:{layer:6},markers:[marker('spawn-a',781)],effect_templates:[],enemy_lifecycle:true,allow_death:true};
function packet(){return{schema:SCHEMA,trial:'run',role:'host',dat:'dat',resource:9,epoch:1,sequence:1,ack:0,active_keys:['spawn-a'],attacks:[],absorption:null,bars:null,casts:[],receipts:[],facts:null,target_pose:null,
 pose:{x:10,y:20,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0},
 character:{weapon:106,category:-6,hp:311,max_hp:311,mp:100,max_mp:120,level:2,currency:0,attributes:[2,1,1,1,1,1],equipment:Array(14).fill(0),skill_rewards:Array(7).fill(0),inventory:Array(150).fill(0),item_state:Array(50).fill(0)},
 enemies:[{id:'spawn-a',oi:781,x:10,y:20,layer:0,hp:136,phase:0,flags:0,absorbed:0,state:'alive'}],
 effects:[],weapons:[],hits:[]};}
test('optional enemy lifecycle rows carry phase, corpse and absorption state without pointers',()=>{
 const p=packet();assert.equal(validate(p,cfg,'host'),p);
 for(const enemy of [
  {...p.enemies[0],state:'dead',hp:0},
  {...p.enemies[0],state:'corpse',hp:0,flags:16},
  {...p.enemies[0],state:'absorbed',hp:0,absorbed:1},
  {...p.enemies[0],phase:3,state:'dead',hp:0}])assert.equal(validate({...p,enemies:[enemy]},cfg,'host').enemies[0].state,enemy.state);
});
test('an enemy row cannot claim a different OI than its spawn marker',()=>{
 const p=packet(),cfg795={...cfg,markers:[marker('spawn-a',793)]};
 assert.throws(()=>validate(p,cfg795,'host'));
 const ok={...p,enemies:[{...p.enemies[0],oi:793}]};
 assert.equal(validate(ok,cfg795,'host').enemies[0].oi,793);
});
test('world facts are host-only bounded switch values',()=>{
 const config={...cfg,world_facts:true,fact_max_index:3};
 const p={...packet(),facts:{tick:1,values:[0,1,2,3]}};
 assert.equal(validate(p,config,'host').facts.values[3],3);
 assert.throws(()=>validate({...p,role:'client',facts:{tick:1,values:[0,1,2,3]}},config,'client'));
 assert.equal(validate({...p,role:'client',facts:null},config,'client').facts,null);
 for(const facts of [{tick:1,values:[0,1,2]},{tick:1,values:[0,1,2,3,4]},
                      {tick:-1,values:[0,1,2,3]},{tick:1,values:[0,1,-1,3]},
                      {tick:1,values:[0,1,2,2147483648]}]){
   assert.throws(()=>validate({...p,facts},config,'host'));
 }
});
test('Boss bar snapshots are host-only Counter models',()=>{
 const config={...cfg,boss_bars:true,bar_templates:[{oi:1018,hfii:1795,layer:10}]};
 const bar={id:1018,kind:'counter',x:672,y:-96,value:100,width:100,height:20,box_width:100,box_height:20,
   minimum:0,maximum:136,minimum_double:0,maximum_double:136,color1:0,color2:0,layer:10};
 const p={...packet(),bars:[bar]};
 assert.equal(validate(p,config,'host').bars[0].maximum,136);
 assert.throws(()=>validate({...p,role:'client',bars:[bar]},config,'client'));
 assert.equal(validate({...p,role:'client',bars:null},config,'client').bars,null);
 for(const change of [{id:9999},{id:1018,layer:32},{id:1018,maximum_double:1},{id:1018,value:999}]){
   assert.throws(()=>validate({...p,bars:[{...bar,...change}]},config,'host'));
 }
 assert.throws(()=>validate({...p,bars:[bar,bar]},config,'host'));
});
test('lifecycle, world facts and Boss bars can share one host packet',()=>{
 const config={...cfg,world_facts:true,fact_max_index:3,boss_bars:true,bar_templates:[{oi:1018,hfii:1795,layer:10}]};
 const bar={id:1018,kind:'counter',x:672,y:-96,value:100,width:100,height:20,box_width:100,box_height:20,
   minimum:0,maximum:136,minimum_double:0,maximum_double:136,color1:0,color2:0,layer:10};
 const p={...packet(),facts:{tick:1,values:[0,1,2,3]},bars:[bar]};
 assert.equal(validate(p,config,'host').bars[0].id,1018);
 const client={...p,role:'client',facts:null,bars:null};
 assert.equal(validate(client,config,'client').facts,null);
 assert.throws(()=>validate({...client,facts:{tick:1,values:[0,1,2,3]}},config,'client'));
});
test('invalid lifecycle combinations are rejected at the protocol boundary',()=>{
 const p=packet();
 for(const enemy of [
  {...p.enemies[0],state:'unknown'},
  {...p.enemies[0],state:'dead'},
  {...p.enemies[0],phase:-1},
  {...p.enemies[0],phase:1.5},
  {...p.enemies[0],flags:-1},
  {...p.enemies[0],absorbed:2},
  {...p.enemies[0],address:123}])assert.throws(()=>validate({...p,enemies:[enemy]},cfg,'host'));
});
test('resource 9 and 10 accept one stable packet shape in both directions',()=>{
 const target_pose={body_x:10,body_y:20,proxy_x:11,proxy_y:21};
 const host9={...packet(),absorption:[{target:'spawn-a',sequence:1,amount:20}],target_pose,
  facts:{tick:1,values:[0]},bars:[],epoch:2};
 const client9={...packet(),role:'client',absorption:null,receipts:[],target_pose,epoch:3};
 const host10={...packet(),resource:10,absorption:null,target_pose:null,epoch:4};
 const client10={...packet(),role:'client',resource:10,absorption:null,receipts:[],epoch:5};
 const cfg9={...cfg,absorption_proof:true,dual_target_positions:true};
 const cfg10={...cfg,frame_resource:10};
 assert.equal(validate(host9,cfg10,'host'),host9);
 assert.equal(validate(client9,cfg10,'client'),client9);
 assert.equal(validate(host10,cfg9,'host'),host10);
 assert.equal(validate(client10,cfg9,'client'),client10);
 assert.throws(()=>validate({...host9,absorption:undefined},cfg10,'host'));
 assert.throws(()=>validate({...client9,target_pose:undefined},cfg10,'client'));
});
