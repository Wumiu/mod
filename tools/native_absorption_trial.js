/* Either player may initiate absorption; only the host commits its reward.
 * A client rolls back its native side effects and requests the host commit, so
 * simultaneous attempts and retransmissions still grant once per corpse. */
(function(root){'use strict';
root.NativeAbsorptionTrial={create(e){
 const {game,rh,program,current,armedRecords,number,valueCell,ensureValueCell=valueCell,numericCell,valid,registry,record,inTable}=e;
 const commits=new Map(),pending=new Map(),applied=new Map(),removed=new Set();
 let failure=null,closed=false;
 const switchRecord=CONFIG.absorption_switch,death=CONFIG.death_config;
 /* One profile per enemy family: every family grants its own global from its
  * own native action, so writes are resolved per corpse instead of assuming a
  * single hard-coded enemy. Legacy scalar profiles still resolve to one row. */
 const DEFAULT_ENEMY_OI=death.enemy_oi===undefined?781:death.enemy_oi;
 const families=new Map();
 function validate(row,label){
  if(!row||!Number.isInteger(row.enemy_oi)||!Number.isInteger(row.reward_index)||
     !Number.isInteger(row.reward_amount)||row.reward_amount<1||
     !Number.isInteger(row.timer_index)||!Number.isInteger(row.switch_index))
   throw new Error('invalid absorption profile: '+label);
  return row;
 }
 for(const row of (death.families||[])){validate(row,'family');families.set(row.enemy_oi,row);}
 if(!families.size)
  families.set(DEFAULT_ENEMY_OI,validate({enemy_oi:DEFAULT_ENEMY_OI,
   reward_index:death.reward_index===undefined?351:death.reward_index,
   reward_amount:death.reward_amount===undefined?20:death.reward_amount,
   timer_index:43,switch_index:death.switch_index===undefined?1028:death.switch_index},'legacy'));
 function profileFor(oi){
  return families.get(oi===undefined?DEFAULT_ENEMY_OI:oi)||
         families.get(DEFAULT_ENEMY_OI)||null;
 }
 /* A carrier marker is proven by its source root's chain: the grant runs on the
  * root's corpse while the shared encounter target stays the carrier. */
 const markerRoots=new Map((CONFIG.markers||[]).map(m=>[m.id,m.source_root_oi===undefined?m.enemy_oi:m.source_root_oi]));
 function profileForTarget(target,oi){
  const direct=families.get(oi);if(direct)return direct;
  const root=markerRoots.get(target);return root===undefined?null:families.get(root)||null;
 }
 function rootOf(row){
  let cur=row;
  for(let depth=0;cur&&cur.parent_key&&depth<16;depth++)cur=registry.rows.get(cur.parent_key);
  return cur||null;
 }
 function globalCell(i){return ptr(CONFIG.global_owner).add(0x268).readPointer().add(i*16);}
 function put(c,n){numericCell(c);if(!Number.isSafeInteger(n)||n<0||n>2147483647)throw new Error('absorption numeric bound');c.writeU32(0);c.add(8).writeS32(n);}
 function switchObject(){
  const p=ptr(switchRecord.addr);
  if(!valid(p,switchRecord))throw new Error('absorption switch expired');
  return p;
 }
 function switchCell(profile){return ensureValueCell(switchObject(),profile.switch_index);}
 // New games allocate high switch indexes only when the native event first writes them.
 const bank=switchObject();
 for(const profile of families.values()){
  const cell=valueCell(bank,profile.switch_index,true);
  if(cell!==null)numericCell(cell);
  numericCell(globalCell(profile.reward_index));
 }
 function selected(r){const bank=rh.add(0x58).readPointer(),count=rh.add(0x54).readU32();
  if(count>32767)throw new Error('absorption OIL bound');
  const profile=profileFor(r.oi);if(!profile)return false;const oi=profile.enemy_oi;
  for(let i=0;i<count;i++){const o=bank.add(i*0x92);if(o.readU16()===oi)return o.add(0x28).readS32()===rh.add(0x11c).readS32()&&o.add(0x2c).readS32()===1&&o.add(2).readS16()===r.num;}return false;
 }
 /* A static root-carrier pair is placed directly by the map and has no birth
  * registry row. Its root is still the qualified OIL object the grant runs on,
  * so resolve that live root by OI when the registry has no parent chain. */
 function qualifiedRoot(oi){
  const bank=rh.add(0x58).readPointer(),count=rh.add(0x54).readU32();
  if(count>32767)throw new Error('absorption OIL bound');
  for(let i=0;i<count;i++){
   const o=bank.add(i*0x92);if(o.readU16()!==oi)continue;
   if(o.add(0x28).readS32()!==rh.add(0x11c).readS32()||o.add(0x2c).readS32()!==1)continue;
   const slot=o.add(2).readS16();if(slot<0||slot>=rh.add(0x40).readU32())continue;
   const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();if(p.isNull())continue;
   const r=record(p);if(r.oi===oi&&inTable(r))return r;
  }
  return null;
 }
 /* The native grant action runs on the root object, which is not itself an
  * armed record. Resolve the qualified root through the birth registry back to
  * its carrier so commits stay keyed by the shared target identity. */
 function resolveRoot(action){
  if(!registry)return null;
  const bank=rh.add(0x58).readPointer(),count=rh.add(0x54).readU32();
  if(count>32767)throw new Error('absorption OIL bound');
  for(let i=0;i<count;i++){
   const o=bank.add(i*0x92),oi=o.readU16(),profile=families.get(oi);
   if(!profile)continue;
   if(profile.action_offset!==undefined&&!program.add(profile.action_offset).equals(action))continue;
   if(o.add(0x28).readS32()!==rh.add(0x11c).readS32()||o.add(0x2c).readS32()!==1)continue;
   const slot=o.add(2).readS16();if(slot<0||slot>=rh.add(0x40).readU32())continue;
   const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();if(p.isNull())continue;
   const root=record(p);if(root.oi!==oi||!inTable(root))continue;
   const row=registry.get(root);
   // A born root pairs to its carrier by registry entity identity. A static root
   // has no row, so its single unambiguous carrier is linked by the marker's
   // source root instead; the carrier must itself be static (no birth row).
   const carrier=row?armedRecords().find(c=>{
    if(number(c.p,7)>0)return false;
    const cr=registry.get(c);if(!cr)return false;
    const top=rootOf(cr);return !!top&&top.entity_id===row.entity_id&&profileForTarget(c.id,c.oi)===profile;
   }):armedRecords().find(c=>number(c.p,7)<=0&&!registry.get(c)&&markerRoots.get(c.id)===oi&&profileForTarget(c.id,c.oi)===profile);
   if(carrier)return {target:carrier.id,corpse:root,profile};
  }
  return null;
 }
 function resolve(action){
  const r=armedRecords().find(c=>number(c.p,7)<=0&&selected(c));
  if(r){const profile=profileForTarget(r.id,r.oi);if(profile)return {target:r.id,corpse:r,profile};}
  return resolveRoot(action);
 }
 function corpseFor(target,profile){
  const r=armedRecords().find(x=>x.id===target);
  if(!r||number(r.p,7)>0)throw new Error('absorption corpse unavailable');
  if(r.oi===profile.enemy_oi)return r;
  const row=registry&&registry.get(r),root=row&&rootOf(row);
  if(root&&root.oi===profile.enemy_oi&&inTable(root))return root;
  const staticRoot=qualifiedRoot(profile.enemy_oi);
  if(staticRoot)return staticRoot;
  throw new Error('absorption root corpse unavailable');
 }
 function commit(target,before,after,profile){
  const row={target,sequence:1,amount:profile.reward_amount};commits.set(target,row);
  send({kind:'trial_absorption_committed',role:CONFIG.role,resource:CONFIG.frame_resource,epoch:CONFIG.epoch,...row,before,after});
 }
 function acceptRequest(c){
  if(!c||c.sequence!==1)throw new Error('invalid absorption request');
  // A late request for an already committed corpse is acknowledged by the
  // existing commit snapshot; it must never produce a second reward.
  if(commits.has(c.target))return;
  const r=armedRecords().find(x=>x.id===c.target);
  if(!r||number(r.p,7)>0)throw new Error('absorption corpse unavailable');
  const profile=profileForTarget(c.target,r.oi);
  if(!profile||c.amount!==profile.reward_amount)throw new Error('invalid absorption request');
  const amount=profile.reward_amount;
  const corpse=corpseFor(c.target,profile);
  const timer=ensureValueCell(corpse.p,profile.timer_index),reward=globalCell(profile.reward_index),sw=switchCell(profile),before=numericCell(reward);
  if(numericCell(timer)!==0)throw new Error('host corpse already consumed');
  numericCell(sw);if(!Number.isSafeInteger(before)||before<0||before>2147483647-amount)throw new Error('absorption reward bound');
  put(reward,before+amount);put(sw,1);put(timer,1);commit(c.target,before,before+amount,profile);
 }
 /* Each family grants from its own action, so the hook watches every family's
  * action offset and resolves the writes from that corpse's own profile. */
 const absorptionActions=new Set();
 for(const offset of (death.absorption_actions||[]))if(Number.isInteger(offset))absorptionActions.add(program.add(offset).toString());
 if(!absorptionActions.size&&Number.isInteger(death.absorption_action))
  absorptionActions.add(program.add(death.absorption_action).toString());
 const hook=Interceptor.attach(game.base.add(0x424e0),{onEnter(args){
  this.hit=null;if(closed||!current()||!absorptionActions.has(args[0].toString()))return;
  try{
   // The native action absorbs whichever defeated encounter corpse the original
   // player is standing on, so the target is resolved from the live OIL bank.
   const hit=resolve(args[0]);
   if(!hit)return;
   const {target,corpse,profile}=hit;
   if(CONFIG.role==='host'&&commits.has(target))throw new Error('duplicate native absorption grant');
   const reward=globalCell(profile.reward_index),sw=switchCell(profile),timer=ensureValueCell(corpse.p,profile.timer_index);
   this.hit={target,reward,sw,timer,profile,before:numericCell(reward),switch_before:numericCell(sw),timer_before:numericCell(timer)};
  }catch(x){failure=String(x);}
 },onLeave(){if(!this.hit)return;try{
  const h=this.hit,amount=h.profile.reward_amount,after=numericCell(h.reward);
  if(after-h.before!==amount)throw new Error('native absorption delta differs');
  if(CONFIG.role==='host')commit(h.target,h.before,after,h.profile);
  else{
   // P2 keeps the original input/animation, but its local reward is only a
   // proposal. Restore every observed native side effect before exporting it.
   put(h.reward,h.before);put(h.sw,h.switch_before);put(h.timer,h.timer_before);
   if(!applied.has(h.target)&&!pending.has(h.target)){
    const request={target:h.target,sequence:1,amount};pending.set(h.target,request);
    send({kind:'trial_absorption_requested',role:CONFIG.role,resource:CONFIG.frame_resource,epoch:CONFIG.epoch,...request,before:h.before,native_after:after,after:h.before});
   }
  }
 }catch(x){failure=String(x);}}});
 return {snapshot(activeTargets){const rows=CONFIG.role==='host'?commits:pending;if(!rows.size)return null;const out=[];for(const entry of rows.values()){if(activeTargets!==undefined&&(!activeTargets||!activeTargets.has(entry.target)))continue;out.push(entry);}return out.length?out.sort((a,b)=>a.target<b.target?-1:1):null;},clearPending(){pending.clear();},step(peer){
  if(failure)throw new Error(failure);if(closed)return;
  if(CONFIG.role==='host'&&peer&&Array.isArray(peer.absorption))for(const c of peer.absorption)acceptRequest(c);
  if(CONFIG.role==='client'&&peer&&Array.isArray(peer.absorption))for(const c of peer.absorption){
   if(!c||c.sequence!==1)throw new Error('invalid absorption commit');
   if(applied.has(c.target))continue;
   const r=armedRecords().find(x=>x.id===c.target);
   if(!r||number(r.p,7)>0)throw new Error('absorption corpse unavailable');
   const profile=profileForTarget(c.target,r.oi);
   if(!profile||c.amount!==profile.reward_amount)throw new Error('invalid absorption commit');
   const amount=profile.reward_amount;
   // The original setter allocates the corpse timer AV lazily. A client that
   // never ran this native absorption group may still lack that index.
   const corpse=corpseFor(c.target,profile);
   const timer=ensureValueCell(corpse.p,profile.timer_index),reward=globalCell(profile.reward_index),sw=switchCell(profile),before=numericCell(reward);
   const consumed=numericCell(timer);
   /* AV43 is the corpse timer, not a boolean. Lifecycle mirroring and the
    * original countdown both leave it above 1 while the corpse is still
    * absorbable. The applied set is what keeps the reward exactly once. */
   if(consumed!==0&&!(CONFIG.role==='client'&&CONFIG.enemy_lifecycle===true&&consumed>=1))throw new Error('client corpse already consumed');
   numericCell(sw);if(!Number.isSafeInteger(before)||before<0||before>2147483647-amount)throw new Error('absorption reward bound');
   put(reward,before+amount);put(sw,1);put(timer,1);applied.set(c.target,c);pending.delete(c.target);
   send({kind:'trial_absorption_applied',role:CONFIG.role,resource:CONFIG.frame_resource,epoch:CONFIG.epoch,...c,before,after:before+amount});
  }
  /* A corpse leaves the encounter table once the original game retires it; that
   * is the only native signal this bounded trial can report as "removed". */
  for(const id of applied.keys()){
   if(removed.has(id)||armedRecords().some(x=>x.id===id))continue;
   removed.add(id);send({kind:'trial_absorbed_corpse_removed',role:CONFIG.role,target:id});
  }
 },summary(){return {commits:[...commits.values()],requests:[...pending.keys()],applied:[...applied.keys()],removed:[...removed],error:failure};},stop(){closed=true;hook.detach();}};
}};
})(globalThis);
