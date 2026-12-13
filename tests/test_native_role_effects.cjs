const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function fixture(){
 const mem=new Map(),hooks=[],events=[],errors=[];let enabled=true,detached=false;
 class P{
  constructor(n){this.n=n;}add(n){return new P(this.n+n);}sub(p){return new P(this.n-p.n);}toInt32(){return this.n|0;}
  equals(p){return this.n===p.n;}isNull(){return !this.n;}readPointer(){return new P(mem.get(this.n)||0);}
  readU32(){return (mem.get(this.n)||0)>>>0;}readS32(){return (mem.get(this.n)||0)|0;}
  readU16(){return (mem.get(this.n)||0)&65535;}readS16(){return (this.readU16()<<16)>>16;}writeU16(n){mem.set(this.n,n&65535);}
 }
 const p=n=>new P(n),rh=p(10000),program=p(20000),table=30000,bank=40000;
 mem.set(rh.n+0x1278,table);mem.set(rh.n+0x40,64);mem.set(rh.n+0x58,bank);mem.set(rh.n+0x54,4);mem.set(rh.n+0x11c,7);
 for(const[i,oi]of [937,782,1410,778].entries()){const o=bank+i*0x92;mem.set(o,oi);mem.set(o+0x28,7);mem.set(o+0x2c,1);mem.set(o+2,oi===937?1:-1);}
 const cfg={role:'client',epoch:4,body:{layer:0},player_effects:{root_oi:782,root_flag:30,root_ois:[937,778],interactive_ois:[1002,1003,1347,1348],types:[782,903,1408,1410,1411,1552,1002],templates:[{oi:782,hfii:606},{oi:903,hfii:329},{oi:1408,hfii:4439}],births:[
  {group_offset:100,parent_oi:937,oi:782,hfii:606,source_group:5498},
  {group_offset:500,parent_oi:937,oi:1408,hfii:4439,source_group:9682},
  {group_offset:200,parent_oi:782,oi:1410,hfii:4446,source_group:5871},
  {group_offset:300,parent_oi:1410,oi:1411,hfii:4445,source_group:5876},
  {group_offset:400,parent_oi:937,oi:903,hfii:329,source_group:14270},
  {group_offset:600,parent_oi:778,oi:1552,hfii:6138,source_group:4342},
  {group_offset:700,parent_oi:937,oi:1002,hfii:1754,source_group:8214}]}};
 function object(slot,oi,hfii,generation=1,flag=0){
  const addr=50000+slot*4096;for(const[offset,val]of [[0,slot],[4,2048],[0x12,oi],[0x10,hfii],[0x1a,generation],[0x80,0x180],[0x1e8,flag]])mem.set(addr+offset,val);
  mem.set(table+slot*8,addr);return p(addr);
 }
 function record(q){return{p:q,num:q.readS16(),oi:q.add(0x12).readU16(),creation_id:q.add(0x1a).readU16(),queued:false};}
 function inTable(r){return mem.get(table+r.num*8)===r.p.n&&r.p.add(0x1a).readU16()===r.creation_id&&r.p.add(0x12).readU16()===r.oi;}
 const original=object(1,937,1),ctx={CONFIG:cfg,send:x=>events.push(x),Interceptor:{attach(a,h){hooks.push(h);return{detach(){detached=true;}};}}};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_role_effects.js','utf8'),ctx);
 const api=ctx.NativeRoleEffects.create({game:{base:p(0)},rh,program,inTable,record,current:()=>true,localVisual:()=>original,allowBirth:()=>enabled,onError:e=>errors.push(String(e))});
 function birth(group,slot,oi,hfii,edx=oi){mem.set(rh.n+0xe0,program.n+group);const call={context:{edx:p(edx)}};hooks[0].onEnter.call(call);const q=object(slot,oi,hfii);hooks[0].onLeave.call(call,p(slot));return q;}
 return{api,mem,p,object,record,events,errors,birth,selected(oi,slot){const i=[937,782,1410,778].indexOf(oi);mem.set(bank+i*0x92+2,slot);},disable(){enabled=false;},get detached(){return detached;}};
}
test('only player birth can own shared NPC graphic, then children inherit selected ownership',()=>{
 const f=fixture(),enemy=f.birth(999,2,782,606);assert.equal(f.api.observe(enemy),false);
 const familiar=f.birth(100,3,782,606);assert.equal(f.api.owns(f.record(familiar)),true);
 f.selected(782,2);const foreign=f.birth(200,4,1410,4446);assert.equal(f.api.observe(foreign),false);
 f.selected(782,3);const projectile=f.birth(200,5,1410,4446);assert.equal(f.api.owns(f.record(projectile)),true);
 f.selected(1410,5);const hit=f.birth(300,6,1411,4445);assert.equal(f.api.owns(f.record(hit)),true);assert.equal(f.errors.length,0);
});
test('template copies do not echo and recycled object slots lose previous ownership',()=>{
 const f=fixture();f.birth(100,3,782,606);const reused=f.object(3,782,606,2);assert.equal(f.api.observe(reused),false);f.api.prune();
 f.disable();const remote=f.birth(100,4,782,606);assert.equal(f.api.observe(remote),false);
 f.api.stop();assert.equal(f.detached,true);assert.equal(f.api.summary().live,0);
});
test('attachment adopts only familiar flag on original gameplay template, never unproven children',()=>{
 const f=fixture();assert.equal(f.api.observe(f.object(2,782,606,1,1<<30)),true);
 assert.equal(f.api.observe(f.object(3,782,247,1,1<<30)),false);
 assert.equal(f.api.observe(f.object(4,1410,4446)),false);
 assert.equal(f.api.summary().seeded,1);
});
test('x86 WORD object argument ignores uninitialized upper half of EDX',()=>{
 const f=fixture(),familiar=f.birth(100,3,782,606,0xdead030e);
 assert.equal(f.api.owns(f.record(familiar)),true);f.selected(782,3);
 const child=f.birth(200,4,1410,4446,0xbeef0582);assert.equal(f.api.owns(f.record(child)),true);
 assert.equal(f.errors.length,0);
});
test('player hit effect follows the original local player and world projectile graphics never enter the family',()=>{
 const f=fixture(),hitEffect=f.birth(400,7,903,329,0xdead0387);
 assert.equal(f.api.owns(f.record(hitEffect)),true);
 assert.equal(f.api.hasType(900),false);assert.equal(f.api.hasType(899),false);
 f.disable();const remote=f.birth(400,8,903,329);
 assert.equal(f.api.observe(remote),false);assert.equal(f.errors.length,0);
});
test('orb and child attacks carry caster, cast, parent and destruction lifecycle',()=>{
 const f=fixture(),orb=f.birth(500,8,1408,4439),orbRecord=f.record(orb),orbMeta=f.api.metadata(orbRecord);
 assert.deepEqual({...orbMeta},{caster:'client',cast_id:'4:1',object_key:'8:1',parent_key:null,source_group:9682});
 const familiar=f.birth(100,3,782,606);f.selected(782,3);const child=f.birth(200,5,1410,4446),childRecord=f.record(child),meta=f.api.metadata(childRecord);
 assert.equal(meta.cast_id,'4:2');assert.equal(meta.parent_key,'3:1');assert.equal(meta.source_group,5871);
 f.mem.set(30000+5*8,0);f.api.prune();assert.equal(f.api.metadata(childRecord),null);
 const destroyed=f.events.find(e=>e.kind==='trial_local_skill_destroyed');assert.equal(destroyed.skill.object_key,'5:1');
 assert.equal(f.errors.length,0);
});
test('ordinary weapon singleton births are owned and amplification orbs are the only interactive family',()=>{
 const f=fixture();f.object(3,778,2);f.selected(778,3);const shot=f.birth(600,9,1552,6138);
 assert.equal(f.api.owns(f.record(shot)),true);assert.equal(f.api.metadata(f.record(shot)).source_group,4342);
 for(const oi of [1002,1003,1347,1348])assert.equal(f.api.interactive(oi),true);
 for(const oi of [1552,1408,903,937])assert.equal(f.api.interactive(oi),false);
 const orb=f.birth(700,10,1002,1754);assert.equal(f.api.owns(f.record(orb)),true);
 assert.equal(f.errors.length,0);
});
test('remote ordinary attacks are presentation-only, shared light orb stays interactive & hidden, and dark aura dedupes',()=>{
 const source=fs.readFileSync('tools/native_role_trial.js','utf8');
 assert.match(source,/e\.skill&&family&&\(family==='light'\|\|!localOrbFamilies\.has\(family\)\)/);
 assert.match(source,/const isHiddenLightOrb=isSkill&&oi===1002&&skillEffects\.interactive\(oi\);/);
 assert.match(source,/if\(isLightHitbox\)\{\s*reinsert\(r\);r\.interactive_orb=true;r\.remote_effect_id=e\.id;\s*forceHideSprite\(r\.p\);/);
 assert.match(source,/if\(r&&r\.interactive_orb&&!r\.hidden\)/);
 const f=fixture();assert.equal(f.api.interactiveFamily(1002),'light');assert.equal(f.api.interactiveFamily(1003),'light');
 assert.equal(f.api.interactiveFamily(1347),'dark');assert.equal(f.api.interactiveFamily(1348),'dark');
 for(const oi of [1552,1408,903])assert.equal(f.api.interactiveFamily(oi),null);
 const localFamilies=new Set(['light']);for(const[slot,oi]of [1552,1002,1003,1347,1348].entries()){
  const family=f.api.interactiveFamily(oi),interactive=!!(family&&(family==='light'||!localFamilies.has(family))),r=f.object(11+slot,oi,1);
  r.add(0x7c).writeU16(interactive?(r.add(0x7c).readU16()&~0x2000):(r.add(0x7c).readU16()|0x2000));
  assert.equal(!!(r.add(0x7c).readU16()&0x2000),!interactive);
 }
 const darkLocal=new Set(['dark']);
 for(const [oi,want] of [[1002,true],[1347,false]]){
  const fam=f.api.interactiveFamily(oi);
  assert.equal(!!(fam&&(fam==='light'||!darkLocal.has(fam))),want);
 }
});

test('body(122) and weapon(493/1229) roots check local ownership and multi-selected owned children are authorized',()=>{
 const mem=new Map(),hooks=[],events=[],errors=[];
 class P{
  constructor(n){this.n=n;}add(n){return new P(this.n+n);}sub(p){return new P(this.n-p.n);}toInt32(){return this.n|0;}
  equals(p){return this.n===p.n;}isNull(){return !this.n;}readPointer(){return new P(mem.get(this.n)||0);}
  readU32(){return (mem.get(this.n)||0)>>>0;}readS32(){return (mem.get(this.n)||0)|0;}
  readU16(){return (mem.get(this.n)||0)&65535;}readS16(){return (this.readU16()<<16)>>16;}writeU16(n){mem.set(this.n,n&65535);}
 }
 const p=n=>new P(n),rh=p(10000),program=p(20000),table=30000,bank=40000;
 mem.set(rh.n+0x1278,table);mem.set(rh.n+0x40,64);mem.set(rh.n+0x58,bank);mem.set(rh.n+0x54,5);mem.set(rh.n+0x11c,7);
 const ois=[937,122,493,3373,1658];
 for(const[i,oi]of ois.entries()){const o=bank+i*0x92;mem.set(o,oi);mem.set(o+0x28,7);mem.set(o+0x2c,1);mem.set(o+0x10,1);mem.set(o+2,-1);mem.set(o+6,-1);}
 const cfg={role:'client',epoch:5,body:{layer:6},player_effects:{root_oi:782,root_flag:30,root_ois:[937,493,122],interactive_ois:[],
  types:[3373,1658,1625],templates:[{oi:3373,hfii:1207},{oi:1658,hfii:892},{oi:1625,hfii:1331}],
  births:[
   {group_offset:100,parent_oi:122,oi:3373,hfii:1207,source_group:5670},
   {group_offset:200,parent_oi:493,oi:1625,hfii:1331,source_group:5539},
   {group_offset:300,parent_oi:3373,oi:1658,hfii:892,source_group:23667},
  ]}};
 function object(slot,oi,hfii,generation=1,objFlags=0,nextSel=-1){
  const addr=50000+slot*4096;
  for(const[off,val]of [[0,slot],[2,nextSel&0xffff],[4,2048],[0x12,oi],[0x10,hfii],[0x1a,generation],[0x7c,objFlags],[0x80,0x180]])mem.set(addr+off,val);
  mem.set(table+slot*8,addr);return p(addr);
 }
 function record(q){return{p:q,num:q.readS16(),oi:q.add(0x12).readU16(),creation_id:q.add(0x1a).readU16(),queued:false};}
 function inTable(r){return mem.get(table+r.num*8)===r.p.n&&r.p.add(0x1a).readU16()===r.creation_id&&r.p.add(0x12).readU16()===r.oi;}
 const vis=object(1,937,1),body=object(2,122,2),foreignBody=object(3,122,2),localWep=object(4,493,3,1,0),remoteWep=object(5,493,3,1,0x2000);
 const ctx={CONFIG:cfg,send:x=>events.push(x),Interceptor:{attach(a,h){hooks.push(h);return{detach(){}};}}};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_role_effects.js','utf8'),ctx);
 const api=ctx.NativeRoleEffects.create({game:{base:p(0)},rh,program,inTable,record,current:()=>true,localVisual:()=>vis,localBody:()=>body,allowBirth:()=>true,onError:e=>errors.push(String(e))});
 function setOil(oi,slot,total=1,selected=true){
  const o=bank+ois.indexOf(oi)*0x92;
  mem.set(o+0x28,selected?7:0);mem.set(o+0x2c,total);mem.set(o+0x10,total);mem.set(o+2,slot);mem.set(o+6,slot);
 }
 function birth(group,slot,oi,hfii){
  mem.set(rh.n+0xe0,program.n+group);const call={context:{edx:p(oi)}};hooks[0].onEnter.call(call);
  const q=object(slot,oi,hfii);hooks[0].onLeave.call(call,p(slot));return q;
 }
 // Foreign OI 122 rejected; local body OI 122 accepted (even when unselected, e.g. G5672 Always):
 setOil(122,3,1,false);const badSw=birth(100,10,3373,1207);assert.equal(api.owns(record(badSw)),false);
 setOil(122,2,1,false);
 const sw1=birth(100,11,3373,1207),sw2=birth(100,12,3373,1207),sw3=birth(100,13,3373,1207);
 assert.equal(api.owns(record(sw1)),true);assert.equal(api.owns(record(sw2)),true);assert.equal(api.owns(record(sw3)),true);
 // Remote weapon sprite (0x2000) rejected; local weapon sprite accepted:
 setOil(493,5,1,true);const badShot=birth(200,14,1625,1331);assert.equal(api.owns(record(badShot)),false);
 setOil(493,4,1,true);const goodShot=birth(200,15,1625,1331);assert.equal(api.owns(record(goodShot)),true);
 // Multi-selected owned 3373 swords (total=3: slots 11 -> 12 -> 13) authorize child 1658:
 mem.set(sw1.n+2,12);mem.set(sw2.n+2,13);mem.set(sw3.n+2,0xffff);
 setOil(3373,11,3,true);
 const trail=birth(300,16,1658,892);assert.equal(api.owns(record(trail)),true);
 // Unselected multi-instance owned 3373 swords (oilObject +0x16: slots 11 -> 12 -> 13) also authorize:
 mem.set(sw1.n+0x16,12);mem.set(sw2.n+0x16,13);mem.set(sw3.n+0x16,0xffff);
 setOil(3373,11,3,false);
 const unselTrail=birth(300,18,1658,892);assert.equal(api.owns(record(unselTrail)),true);
 // If ANY selected or unselected 3373 is unowned (slot 10), multi-instance parent is rejected:
 mem.set(sw2.n+2,10);setOil(3373,11,3,true);
 const mixed=birth(300,17,1658,892);assert.equal(api.owns(record(mixed)),false);
 mem.set(sw2.n+0x16,10);setOil(3373,11,3,false);
 const mixedUnsel=birth(300,19,1658,892);assert.equal(api.owns(record(mixedUnsel)),false);
 assert.equal(errors.length,0);
});

test('LightOrbSync shares the vanilla 10-point usage budget across Caster and Peer with zero echo and immediate shatter',()=>{
 const RoleTrialCore=require('../tools/role_trial_core.js');
 const caster=new RoleTrialCore.LightOrbSync();
 const peer=new RoleTrialCore.LightOrbSync();

 // Scenario 1: Caster casts orb id=10 (AV[1]=0); Peer hits twice (+5, +5) -> shatters on BOTH sides!
 let casterAv1=0,casterF30=false,peerAv1=0,peerF30=false;
 assert.equal(peer.syncFromCaster(10,casterAv1,peerAv1,true),null);
 // Hit 1 by Peer (+5)
 peerAv1+=5;
 let obs=peer.observeRemote(10,peerAv1,peerF30,false);
 assert.equal(obs.shatterNow,false);
 assert.deepEqual(peer.exportPeerUses(),[{id:10,use:5,shatter:false}]);
 // Caster applies Peer's report -> casterAv1 becomes 5 (triggers G15030 sparkle on 1003!)
 let rep=peer.exportPeerUses()[0];
 let app=caster.applyPeerReport(rep.id,rep.use,rep.shatter,casterAv1,casterF30);
 assert.equal(app.delta,5);assert.equal(app.newAv1,5);assert.equal(app.shatter,false);
 casterAv1=app.newAv1;
 // Caster broadcasts orb_use=5 back to Peer -> ZERO echo!
 assert.equal(peer.syncFromCaster(10,casterAv1,peerAv1,false),null);
 assert.deepEqual(peer.exportPeerUses(),[{id:10,use:5,shatter:false}]);
 // Hit 2 by Peer (+5 -> 10 >= LIGHT_ORB_MAX_USE)
 peerAv1+=5;
 obs=peer.observeRemote(10,peerAv1,peerF30,false);
 assert.equal(obs.shatterNow,true);
 assert.deepEqual(peer.exportPeerUses(),[{id:10,use:10,shatter:true}]);
 // Caster applies -> casterAv1=10 and shatter=true -> Flag[30]=ON destroys 1002 + 1003 on Caster!
 rep=peer.exportPeerUses()[0];
 app=caster.applyPeerReport(rep.id,rep.use,rep.shatter,casterAv1,casterF30);
 assert.equal(app.delta,5);assert.equal(app.newAv1,10);assert.equal(app.shatter,true);
 casterAv1=app.newAv1;casterF30=true;
 // Re-delivering the same report is a safe idempotent no-op
 const dup=caster.applyPeerReport(rep.id,rep.use,rep.shatter,casterAv1,casterF30);
 assert.equal(dup.delta,0);assert.equal(dup.shatter,false);

 // Scenario 2: Shared pool — Caster hits once (+5), Peer hits once (+5) -> shatters at 2 total hits!
 casterAv1=5;casterF30=false;peerAv1=0;peerF30=false;
 const initWrite=peer.syncFromCaster(20,casterAv1,peerAv1,true);
 assert.equal(initWrite,5);peerAv1=initWrite;
 assert.deepEqual(peer.exportPeerUses().filter(r=>r.id===20),[]);
 peerAv1+=5;
 obs=peer.observeRemote(20,peerAv1,peerF30,false);
 assert.equal(obs.shatterNow,true);
 rep=peer.exportPeerUses().find(r=>r.id===20);
 assert.deepEqual(rep,{id:20,use:5,shatter:true});
 app=caster.applyPeerReport(rep.id,rep.use,rep.shatter,casterAv1,casterF30);
 assert.equal(app.delta,5);assert.equal(app.newAv1,10);assert.equal(app.shatter,true);

 // Scenario 3: Simultaneous same-tick hits (Caster +3.5, Peer +3.5) converge cleanly to 7.0 with zero double-count
 casterAv1=3.5;casterF30=false;peerAv1=0;peerF30=false;
 peer.syncFromCaster(30,0,0,true);
 peerAv1=3.5;
 peer.observeRemote(30,peerAv1,false,false);
 rep=peer.exportPeerUses().find(r=>r.id===30);
 app=caster.applyPeerReport(rep.id,rep.use,rep.shatter,casterAv1,casterF30);
 assert.equal(app.delta,3.5);assert.equal(app.newAv1,7);assert.equal(app.shatter,false);
 casterAv1=app.newAv1;
 const synced=peer.syncFromCaster(30,casterAv1,peerAv1,false);
 assert.equal(synced,7);peerAv1=synced;
 assert.deepEqual(peer.exportPeerUses().find(r=>r.id===30),{id:30,use:3.5,shatter:false});

 // Scenario 4: Weapon-art instant shatter (Flag[30]=ON with AV[1]=0) shatters Caster immediately
 casterAv1=0;casterF30=false;
 peer.syncFromCaster(40,0,0,true);
 obs=peer.observeRemote(40,0,true,true);
 assert.equal(obs.shatterNow,true);
 rep=peer.exportPeerUses().find(r=>r.id===40);
 assert.deepEqual(rep,{id:40,use:0,shatter:true});
 app=caster.applyPeerReport(rep.id,rep.use,rep.shatter,casterAv1,casterF30);
 assert.equal(app.shatter,true);

 // Scenario 5: Transient combat barrier respawn (isNew=true) restores prior usage instead of resetting to 0
 const restored=peer.syncFromCaster(30,7,0,true);
 assert.equal(restored,7);
});

test('RoleTrialCore validates orb_use on 1002 effects and optional orb_uses on packets, and native_role_trial wires sync',()=>{
 const RoleTrialCore=require('../tools/role_trial_core.js');
 const cfg={trial:'t1',role:'host',epoch:1,frame_resource:9,dat_sha256:'d'.repeat(64),width:19200,height:5120,
  sync_mode:'coop',body:{layer:6},markers:[],encounters:[],wave_spawners:[],normal_bosses:[],
  weapon_images:[],effect_templates:[{oi:1002,hfii:1754},{oi:1003,hfii:1753}],bar_templates:[],
  player_effects:{root_oi:782,births:[{source_group:8340,oi:1002,hfii:1754},{source_group:8340,oi:1003,hfii:1753}]}};
 const basePacket={schema:RoleTrialCore.SCHEMA,trial:'t1',role:'host',epoch:1,combat_generation:1,sequence:1,resource:9,
  dat:'d'.repeat(64),pose:{x:100,y:100,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0},
  character:{weapon:0,category:0,hp:100,max_hp:100,mp:50,max_mp:50,level:1,currency:0,attributes:[1,1,1,1,1,1],
   equipment:[0,0,0,0,0,0,0,0,0,0,0,0,0,0],skill_rewards:[0,0,0,0,0,0,0,0,0,0,0,0,0,0],
   inventory:Array(150).fill(0),item_state:Array(50).fill(0)},
  enemies:[],effects:[{id:10,oi:1002,hfii:1754,layer:0,x:200,y:200,animation:0,direction:0,frame:0,scale_x:1,scale_y:1,angle:0,
   skill:{caster:'host',cast_id:'1:1',object_key:'5:1',parent_key:null,source_group:8340},orb_use:4.5}],
  weapons:[],hits:[],ack:0,active_keys:[],attacks:[],receipts:[],target_pose:null,facts:null,bars:null,casts:[],absorption:null};
 // Valid packet with orb_use on OI 1002 + top-level orb_uses + r9_lower_lever
 RoleTrialCore.validate({...basePacket,orb_uses:[{id:10,use:4.5,shatter:false}]},cfg,'host',1);
 RoleTrialCore.validate({...basePacket,r9_lower_lever:true,orb_uses:[{id:10,use:0,shatter:true}]},cfg,'host',1);
 // Invalid orb_use on non-1002 effect rejected
 assert.throws(()=>RoleTrialCore.validate({...basePacket,effects:[{...basePacket.effects[0],oi:1003,hfii:1753,orb_use:1}]},cfg,'host',1));
 // Invalid orb_uses entries rejected (no-op entry, duplicate id, extra key)
 assert.throws(()=>RoleTrialCore.validate({...basePacket,orb_uses:[{id:10,use:0,shatter:false}]},cfg,'host',1));
 assert.throws(()=>RoleTrialCore.validate({...basePacket,orb_uses:[{id:10,use:5,shatter:false},{id:10,use:6,shatter:true}]},cfg,'host',1));
 assert.throws(()=>RoleTrialCore.validate({...basePacket,orb_uses:[{id:10,use:5,shatter:false,extra:1}]},cfg,'host',1));

 const source=fs.readFileSync('tools/native_role_trial.js','utf8');
 assert.match(source,/function setOrbUseAV\(/);
 assert.match(source,/function sampleRemoteLightOrbs\(/);
 assert.match(source,/lightOrbSync\.applyPeerReport\(/);
 assert.match(source,/lightOrbSync\.exportPeerUses\(/);
});
