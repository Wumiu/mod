const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function fixture(timer=0,ids=['a'],allocation='ready',role='client',enemyLifecycle=false,switchSetup='ready'){
 const reward=2000+351*16+8,mem=new Map([[reward,7],[5008,0],[2000,781],[2002,0],[2040,1],[2044,1],[8084,1],[8284,1]]),events=[];
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}equals(p){return this.n===p.n;}readPointer(){return new P(2000);}readU16(){return mem.get(this.n)||0;}readS16(){return mem.get(this.n)||0;}readU32(){return mem.get(this.n)||0;}readS32(){return mem.get(this.n)||0;}writeU32(n){mem.set(this.n,n);}writeS32(n){mem.set(this.n,n);}}
 let corpses=ids.map((id,index)=>({id,num:index,oi:781,p:new P(6000+index*16)})),hook;
 for(let index=0;index<ids.length;index++)mem.set(4008+index*16,timer);
 const ctx={CONFIG:{role,global_owner:100,absorption_switch:{addr:3000},death_config:{absorption_action:100},frame_resource:9,epoch:1,enemy_lifecycle:enemyLifecycle},
  game:{base:new P(10000)},program:new P(9000),rh:new P(8000),current:()=>true,
  Interceptor:{attach:(p,callbacks)=>{hook=callbacks;return{detach(){}};}},ptr:n=>new P(n),send:e=>events.push(e)};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_absorption_trial.js','utf8'),ctx);
 // Each corpse owns its own native timer cell (AV43); the reward cell is shared.
 let allocated=allocation==='ready',resizes=0,switchAllocated=switchSetup==='ready',switchResizes=0;
 const cell=(p,i,allowUnallocated=false)=>{
  if(i===43&&!allocated)throw new Error('unallocated native AV43');
  if(i!==43&&!switchAllocated){
   if(allowUnallocated)return null;
   throw new Error('unallocated native absorption switch');
  }
  return new P(i===43?4000+p.n-6000:5000);
 };
 const api=ctx.NativeAbsorptionTrial.create({game:ctx.game,rh:ctx.rh,program:ctx.program,current:ctx.current,valid:()=>true,valueCell:cell,
  ensureValueCell(p,i){
   if(i===43&&!allocated){if(allocation==='fail')throw new Error('native allocation failed');allocated=true;resizes++;}
   if(i!==43&&!switchAllocated){switchAllocated=true;switchResizes++;}
   return cell(p,i);
  },
  numericCell:p=>p.add(8).readS32(),number:()=>0,armedRecords:()=>corpses});
 return {api,events,mem,get resizes(){return resizes;},get switchResizes(){return switchResizes;},drop:id=>{corpses=corpses.filter(c=>c.id!==id);},nativeAbsorb(id='a'){
  const r=corpses.find(c=>c.id===id);assert.ok(r);mem.set(2002,r.num);
  const invocation={hit:null};hook.onEnter.call(invocation,[new P(9100)]);
  if(invocation.hit){mem.set(reward,mem.get(reward)+20);mem.set(5008,1);mem.set(r.p.n-1992,1);}
  hook.onLeave.call(invocation);
 }};
}
test('absorption repeated snapshots grant once and report removal once',()=>{
 const f=fixture(),peer={absorption:[{target:'a',sequence:1,amount:20}]};
 f.api.step(peer);f.api.step(peer);
 assert.equal(f.mem.get(2000+351*16+8),27);assert.equal(f.mem.get(4008),1);assert.equal(f.mem.get(5008),1);
 f.drop('a');f.api.step(peer);f.api.step(peer);
 assert.equal(f.events.filter(e=>e.kind==='trial_absorption_applied').length,1);
 assert.equal(f.events.filter(e=>e.kind==='trial_absorbed_corpse_removed').length,1);
});
test('every corpse of one encounter is granted once and tracked separately',()=>{
 const f=fixture(0,['a','b']),peer={absorption:[{target:'a',sequence:1,amount:20},{target:'b',sequence:1,amount:20}]};
 f.api.step(peer);f.api.step(peer);f.api.step(peer);
 assert.equal(f.mem.get(2000+351*16+8),47);assert.equal(f.mem.get(4008),1);assert.equal(f.mem.get(4024),1);
 assert.equal(f.events.filter(e=>e.kind==='trial_absorption_applied').length,2);
 f.drop('a');f.api.step(peer);
 assert.deepEqual(f.events.filter(e=>e.kind==='trial_absorbed_corpse_removed').map(e=>e.target),['a']);
 f.drop('b');f.api.step(peer);
 assert.deepEqual(f.events.filter(e=>e.kind==='trial_absorbed_corpse_removed').map(e=>e.target),['a','b']);
});
test('consumed, foreign or malformed corpse requests are rejected before reward writes',()=>{
 for(const role of ['client','host'])for(const [timer,target,amount]of [[1,'a',20],[0,'b',20],[0,'a',40]]){
  const f=fixture(timer,['a'],'ready',role);assert.throws(()=>f.api.step({absorption:[{target,sequence:1,amount}]}));assert.equal(f.mem.get(2000+351*16+8),7);
 }
});
test('fresh corpse lazily allocates its timer once and retransmission cannot grant twice',()=>{
 for(const role of ['client','host']){
  const f=fixture(0,['a'],'needed',role),peer={absorption:[{target:'a',sequence:1,amount:20}]};
  f.api.step(peer);f.api.step(peer);assert.equal(f.resizes,1);assert.equal(f.mem.get(2000+351*16+8),27);assert.equal(f.mem.get(4008),1);
 }
});
test('fresh switch storage stays unallocated until absorption settles on either role',()=>{
 for(const role of ['client','host']){
  const f=fixture(0,['a'],'ready',role,false,'needed');
  const peer={absorption:[{target:'a',sequence:1,amount:20}]};
  assert.equal(f.switchResizes,0);
  f.api.step(peer);
  f.api.step(peer);
  assert.equal(f.switchResizes,1);
  assert.equal(f.mem.get(5008),1);
  assert.equal(f.mem.get(2000+351*16+8),27);
 }
});
test('native allocation failure leaves reward and world switch unchanged',()=>{
 for(const role of ['client','host']){
  const f=fixture(0,['a'],'fail',role);assert.throws(()=>f.api.step({absorption:[{target:'a',sequence:1,amount:20}]}));
  assert.equal(f.mem.get(2000+351*16+8),7);assert.equal(f.mem.get(5008),0);assert.equal(f.mem.get(4008),0);
 }
});
test('P2 native absorption rolls back locally and one host commit settles both sides once',()=>{
 const client=fixture(),host=fixture(0,['a'],'ready','host');
 client.nativeAbsorb();client.nativeAbsorb();
 assert.equal(client.mem.get(2000+351*16+8),7);assert.equal(client.mem.get(5008),0);assert.equal(client.mem.get(4008),0);
 assert.equal(client.events.filter(e=>e.kind==='trial_absorption_requested').length,1);
 const requests=client.api.snapshot();assert.equal(requests.length,1);assert.equal(requests[0].target,'a');
 host.api.step({absorption:requests});host.api.step({absorption:requests});
 assert.equal(host.mem.get(2000+351*16+8),27);assert.equal(host.events.filter(e=>e.kind==='trial_absorption_committed').length,1);
 const commits=host.api.snapshot();client.api.step({absorption:commits});client.api.step({absorption:commits});
 assert.equal(client.mem.get(2000+351*16+8),27);assert.equal(client.mem.get(5008),1);assert.equal(client.mem.get(4008),1);
 assert.equal(client.events.filter(e=>e.kind==='trial_absorption_applied').length,1);assert.equal(client.api.snapshot(),null);
});
test('host-first absorption wins and a late P2 request cannot grant a second reward',()=>{
 const host=fixture(0,['a'],'ready','host'),client=fixture();host.nativeAbsorb();
 assert.equal(host.mem.get(2000+351*16+8),27);
 client.nativeAbsorb();host.api.step({absorption:client.api.snapshot()});host.api.step({absorption:client.api.snapshot()});
 assert.equal(host.mem.get(2000+351*16+8),27);assert.equal(host.api.snapshot().length,1);
 assert.equal(host.events.filter(e=>e.kind==='trial_absorption_committed').length,1);
 client.api.step({absorption:host.api.snapshot()});client.api.step({absorption:host.api.snapshot()});
 assert.equal(client.mem.get(2000+351*16+8),27);assert.equal(client.events.filter(e=>e.kind==='trial_absorption_applied').length,1);
});
test('enemy-lifecycle mirror writing AV43 before the commit still grants exactly once',()=>{
 const client=fixture(0,['a'],'ready','client',true),host=fixture(0,['a'],'ready','host');
 client.nativeAbsorb();
 host.api.step({absorption:client.api.snapshot()});
 const commits=host.api.snapshot();
 // In one tick the client applies the host world snapshot (absorbed=1) before
 // absorption.step processes the commit rows; only AV43 is mirrored, never the reward.
 client.mem.set(4008,1);
 client.api.step({absorption:commits});client.api.step({absorption:commits});
 assert.equal(client.mem.get(2000+351*16+8),27);assert.equal(client.mem.get(4008),1);assert.equal(client.mem.get(5008),1);
 assert.equal(client.events.filter(e=>e.kind==='trial_absorption_applied').length,1);
});
test('without the lifecycle mirror a consumed corpse is still rejected on both roles',()=>{
 for(const role of ['client','host']){
  const f=fixture(1,['a'],'ready',role,false);
  assert.throws(()=>f.api.step({absorption:[{target:'a',sequence:1,amount:20}]}));
  assert.equal(f.mem.get(2000+351*16+8),7);
 }
});
test('the host keeps rejecting a consumed corpse even with the lifecycle mirror enabled',()=>{
 const f=fixture(1,['a'],'ready','host',true);
 assert.throws(()=>f.api.step({absorption:[{target:'a',sequence:1,amount:20}]}));
 assert.equal(f.mem.get(2000+351*16+8),7);
});
test('a lifecycle timer already above 1 still grants the client once',()=>{
 const f=fixture(2,['a'],'ready','client',true),peer={absorption:[{target:'a',sequence:1,amount:20}]};
 f.api.step(peer);f.api.step(peer);
 assert.equal(f.mem.get(2000+351*16+8),27);assert.equal(f.mem.get(4008),1);
 assert.equal(f.events.filter(e=>e.kind==='trial_absorption_applied').length,1);
});
test('without the lifecycle mirror a timer above 1 is still rejected on the client',()=>{
 const f=fixture(2,['a'],'ready','client',false);
 assert.throws(()=>f.api.step({absorption:[{target:'a',sequence:1,amount:20}]}));
 assert.equal(f.mem.get(2000+351*16+8),7);
});

/* Root-carrier family: the grant action runs on root 1149 while the shared
 * target is carrier 1154. Every native timer write must land on the root. */
function rootFixture(role='client',timer=0,extraFamily=false,staticPlacement=false){
 const reward=2000+351*16+8,mem=new Map([[reward,7],[5008,0],[4208,timer],[4008,0],
  [2000,1149],[2002,5],[2040,1],[2044,1],[8084,1],[8088,2000],[8064,16],[8284,1],[12728,9000],[9040,7000],
  [716,2000],[7000,5],[7018,1149],[7026,0]]),events=[];
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}equals(p){return this.n===p.n;}isNull(){return this.n===0;}readPointer(){return new P(mem.get(this.n)||0);}readU16(){return mem.get(this.n)||0;}readS16(){return mem.get(this.n)||0;}readU32(){return mem.get(this.n)||0;}readS32(){return mem.get(this.n)||0;}writeU32(n){mem.set(this.n,n);}writeS32(n){mem.set(this.n,n);}}
 const carrier={id:'a',num:0,oi:1154,creation_id:0,p:new P(6000)};
 const rootRow={entity_id:'e-root',parent_key:null,num:5,oi:1149,creation_id:0,p:new P(7000)};
 const carrierRow={entity_id:'e-carrier',parent_key:'5:0',num:0,oi:1154,creation_id:0,p:new P(6000)};
 const registry=staticPlacement?{rows:new Map(),get(){return null;}}:{rows:new Map([['5:0',rootRow],['0:0',carrierRow]]),get(r){const row=this.rows.get(r.num+':'+r.creation_id);return row&&row.oi===r.oi?row:null;}};
 let hook;
 const families=[{enemy_oi:1149,reward_index:351,reward_amount:20,timer_index:43,switch_index:1028,action_offset:100}];
 if(extraFamily)families.push({enemy_oi:1340,reward_index:351,reward_amount:20,timer_index:43,switch_index:1028,action_offset:200});
 const ctx={CONFIG:{role,global_owner:100,absorption_switch:{addr:3000},frame_resource:9,epoch:1,
  markers:[{id:'a',enemy_oi:1154,source_root_oi:1149}],
  death_config:{families,absorption_actions:families.map(f=>f.action_offset)}},
  game:{base:new P(10000)},program:new P(9000),rh:new P(8000),current:()=>true,
  Interceptor:{attach:(p,callbacks)=>{hook=callbacks;return{detach(){}};}},ptr:n=>new P(n),send:e=>events.push(e)};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_absorption_trial.js','utf8'),ctx);
 const cell=(p,i)=>new P(i===43?(p.n===7000?4200:4000):5000);
 const api=ctx.NativeAbsorptionTrial.create({game:ctx.game,rh:ctx.rh,program:ctx.program,current:ctx.current,valid:()=>true,valueCell:cell,
  ensureValueCell:cell,numericCell:p=>p.add(8).readS32(),number:()=>0,armedRecords:()=>[carrier],
  registry,record:p=>({p,num:p.readS16(),oi:p.add(0x12).readU16(),creation_id:p.add(0x1a).readU16()}),inTable:()=>true});
 return {api,events,mem,nativeAbsorb(action=100){
  const invocation={hit:null};hook.onEnter.call(invocation,[new P(9000+action)]);
  // The native grant only fires while the root corpse timer is still zero.
  if(invocation.hit&&mem.get(4208)===0){mem.set(reward,mem.get(reward)+20);mem.set(5008,1);mem.set(4208,1);}
  hook.onLeave.call(invocation);return !!invocation.hit;
 }};
}
test('root-carrier native absorption proposes the carrier and rolls back the root timer',()=>{
 const f=rootFixture('client');
 assert.equal(f.nativeAbsorb(),true);assert.equal(f.nativeAbsorb(),true);
 assert.equal(f.mem.get(2000+351*16+8),7);assert.equal(f.mem.get(5008),0);
 assert.equal(f.mem.get(4208),0);assert.equal(f.mem.get(4008),0);
 const requests=f.events.filter(e=>e.kind==='trial_absorption_requested');
 assert.equal(requests.length,1);assert.equal(requests[0].target,'a');
});
test('root-carrier host commit writes the root timer, never the carrier timer',()=>{
 const client=rootFixture('client'),host=rootFixture('host');
 client.nativeAbsorb();
 const requests=client.api.snapshot();assert.equal(requests.length,1);
 host.api.step({absorption:requests});host.api.step({absorption:requests});
 assert.equal(host.mem.get(2000+351*16+8),27);assert.equal(host.mem.get(4208),1);assert.equal(host.mem.get(4008),0);
 assert.equal(host.events.filter(e=>e.kind==='trial_absorption_committed').length,1);
 const commits=host.api.snapshot();client.api.step({absorption:commits});client.api.step({absorption:commits});
 assert.equal(client.mem.get(2000+351*16+8),27);assert.equal(client.mem.get(4208),1);assert.equal(client.mem.get(4008),0);
 assert.equal(client.events.filter(e=>e.kind==='trial_absorption_applied').length,1);
});
test('root-carrier host native absorption grants once and rejects a duplicate',()=>{
 const f=rootFixture('host');
 assert.equal(f.nativeAbsorb(),true);
 assert.equal(f.mem.get(2000+351*16+8),27);assert.equal(f.mem.get(4208),1);
 f.nativeAbsorb();
 assert.throws(()=>f.api.step(),/duplicate native absorption grant/);
 assert.equal(f.mem.get(2000+351*16+8),27);
 assert.equal(f.events.filter(e=>e.kind==='trial_absorption_committed').length,1);
});
test('a consumed root corpse is rejected on both roles before any reward write',()=>{
 for(const role of ['client','host']){
  const f=rootFixture(role,1);
  assert.throws(()=>f.api.step({absorption:[{target:'a',sequence:1,amount:20}]}));
  assert.equal(f.mem.get(2000+351*16+8),7);assert.equal(f.mem.get(5008),0);
 }
});
test('a root action from another family never resolves to this carrier',()=>{
 const f=rootFixture('client',0,true);
 // The qualified root stays 1149, but the fired action belongs to family 1340:
 // the per-profile action offset gate must refuse the mismatch.
 assert.equal(f.nativeAbsorb(200),false);
 assert.equal(f.mem.get(2000+351*16+8),7);assert.equal(f.mem.get(4208),0);
 assert.equal(f.events.filter(e=>e.kind==='trial_absorption_requested').length,0);
 assert.equal(f.nativeAbsorb(100),true);
});

/* Static root-carrier pair: the map places both bodies directly, so neither has
 * a birth registry row. The grant still runs on root 1149; the carrier is linked
 * by its marker's source root and the root corpse is resolved from the OIL bank. */
test('static root-carrier native absorption proposes the carrier and rolls back the root timer',()=>{
 const f=rootFixture('client',0,false,true);
 assert.equal(f.nativeAbsorb(),true);assert.equal(f.nativeAbsorb(),true);
 assert.equal(f.mem.get(2000+351*16+8),7);assert.equal(f.mem.get(5008),0);
 assert.equal(f.mem.get(4208),0);assert.equal(f.mem.get(4008),0);
 const requests=f.events.filter(e=>e.kind==='trial_absorption_requested');
 assert.equal(requests.length,1);assert.equal(requests[0].target,'a');
});
test('static root-carrier host commit writes the root timer, never the carrier timer',()=>{
 const client=rootFixture('client',0,false,true),host=rootFixture('host',0,false,true);
 client.nativeAbsorb();
 const requests=client.api.snapshot();assert.equal(requests.length,1);
 host.api.step({absorption:requests});host.api.step({absorption:requests});
 assert.equal(host.mem.get(2000+351*16+8),27);assert.equal(host.mem.get(4208),1);assert.equal(host.mem.get(4008),0);
 assert.equal(host.events.filter(e=>e.kind==='trial_absorption_committed').length,1);
 const commits=host.api.snapshot();client.api.step({absorption:commits});client.api.step({absorption:commits});
 assert.equal(client.mem.get(2000+351*16+8),27);assert.equal(client.mem.get(4208),1);assert.equal(client.mem.get(4008),0);
 assert.equal(client.events.filter(e=>e.kind==='trial_absorption_applied').length,1);
});
test('static root-carrier host native absorption grants once and rejects a duplicate',()=>{
 const f=rootFixture('host',0,false,true);
 assert.equal(f.nativeAbsorb(),true);
 assert.equal(f.mem.get(2000+351*16+8),27);assert.equal(f.mem.get(4208),1);
 f.nativeAbsorb();
 assert.throws(()=>f.api.step(),/duplicate native absorption grant/);
 assert.equal(f.mem.get(2000+351*16+8),27);
 assert.equal(f.events.filter(e=>e.kind==='trial_absorption_committed').length,1);
});
test('a consumed static root corpse is rejected on both roles before any reward write',()=>{
 for(const role of ['client','host']){
  const f=rootFixture(role,1,false,true);
  assert.throws(()=>f.api.step({absorption:[{target:'a',sequence:1,amount:20}]}));
  assert.equal(f.mem.get(2000+351*16+8),7);assert.equal(f.mem.get(5008),0);
 }
});
