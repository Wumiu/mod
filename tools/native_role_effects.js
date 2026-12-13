/* Track original local skill births. Remote copies stay presentation-only. */
(function(root){'use strict';
root.NativeRoleEffects={create(e){
 const {game,rh,program,inTable,record,current,localVisual,localBody,allowBirth,onError,onCreate,oilEntryByOi}=e;
 const cfg=CONFIG.player_effects,tracked=new Map(),types=new Set(cfg.types),captured={},exported={};
 const birthByKey=new Map();
 for(const b of cfg.births||[]){const k=b.oi+':'+b.group_offset;if(!birthByKey.has(k))birthByKey.set(k,b);}
 let closed=false,seeded=0,unowned=0,parentState=null,casts=0,busySkipped=0;
 const key=r=>r.num+':'+r.creation_id;
 function ours(r){const old=tracked.get(key(r));return !!old&&old.p.equals(r.p)&&old.oi===r.oi&&inTable(old)&&!old.queued;}
 function remember(r,source,parent=null,sourceGroup=null){
  if(ours(r))return;
  const inherited=parent&&parent.skill;
  r.skill={caster:CONFIG.role,cast_id:String(CONFIG.epoch||1)+':'+(inherited?inherited.cast_id.split(':').pop():++casts),
   object_key:key(r),parent_key:inherited?key(parent):null,source_group:sourceGroup};
  if(inherited)r.skill.cast_id=inherited.cast_id;
  tracked.set(key(r),r);captured[r.oi]=(captured[r.oi]||0)+1;
  send({kind:'trial_local_skill_object',role:CONFIG.role,oi:r.oi,slot:r.num,generation:r.creation_id,source,skill:{...r.skill}});
 }
 function readParentFromOil(o,oi){
  const selected=o.add(0x28).readS32()===rh.add(0x11c).readS32();
  const total=o.add(selected?0x2c:0x10).readS32(),slot=o.add(selected?2:6).readS16();
  parentState={oi,selected,total,slot};
  const cap=rh.add(0x40).readU32(),table=rh.add(0x1278).readPointer();
  const isRoot=(cfg.root_ois||[937]).includes(oi);
  if(total===1){
   if(slot<0||slot>=cap)return null;
   const p=table.add(slot*8).readPointer();if(p.isNull())return null;
   const r=record(p);if(r.oi!==oi||!inTable(r)||(p.add(0x7c).readU16()&1))return null;
   if(oi===937)return r.p.equals(localVisual())?r:null;
   if(oi===122)return typeof localBody==='function'?(r.p.equals(localBody())?r:null):r;
   if(oi===493||oi===1229)return (p.add(0x7c).readU16()&0x2000)?null:r;
   if(isRoot)return r;
   return ours(r)?tracked.get(key(r)):null;
  }
  // Multi-projectile skills (e.g. 3 simultaneous Light Small-Swords spawning
  // child trails on the same tick) can have >1 owned parent instances at once,
  // either filtered in oilListSelected (+0x02) or unfiltered in oilObject (+0x16).
  // Authorize only when EVERY instance in that OIL list is ours().
  if(isRoot||total<2||total>64||slot<0||slot>=cap)return null;
  const nextOff=selected?2:0x16;
  let cur=slot,first=null;
  for(let hops=0;hops<total;hops++){
   if(cur<0||cur>=cap)return null;
   const p=table.add(cur*8).readPointer();if(p.isNull())return null;
   const r=record(p);if(r.oi!==oi||!inTable(r)||(p.add(0x7c).readU16()&1)||!ours(r))return null;
   if(!first)first=tracked.get(key(r));
   cur=p.add(nextOff).readS16();
  }
  return first;
 }
 function parentFor(oi){
  parentState={oi};
  if(typeof oilEntryByOi==='function'){
   const o=oilEntryByOi(oi);
   if(o!==undefined)return o?readParentFromOil(o,oi):null;
  }
  const bank=rh.add(0x58).readPointer(),count=rh.add(0x54).readU32();if(count>32767)throw new Error('skill OIL bound');
  for(let i=0;i<count;i++){
   const o=bank.add(i*0x92);if(o.readU16()!==oi)continue;
   return readParentFromOil(o,oi);
  }return null;
 }
 function handleEnter(oi){
  try{if(closed||!current())return null;
  if(!allowBirth()){if(types.has(oi))busySkipped++;return null;}
  if(!types.has(oi))return null;
  const group=rh.add(0xe0).readPointer();if(group.isNull())return null;
  const offset=group.sub(program).toInt32();
  const b=birthByKey.get(oi+':'+offset);if(!b)return null;
  const parent=parentFor(b.parent_oi);if(parent)return {spec:b,parent};
  unowned++;if(unowned<=8)send({kind:'trial_skill_birth_unowned',role:CONFIG.role,oi,source:b.source_group,parent:parentState});
  return null;
  }catch(error){onError(error);return null;}
 }
 function handleLeave(birth,slot,p){
  try{if(!birth||closed||slot<0)return;
  if(!p||p.isNull())throw new Error('skill birth unavailable');
  const r=record(p),b=birth.spec;
  if(!inTable(r)||r.oi!==b.oi||p.add(0x10).readU16()!==b.hfii)throw new Error('skill birth template differs');
  remember(r,b.source_group,birth.parent,b.source_group);
  }catch(error){onError(error);}
 }
 const hook=typeof onCreate==='function'
  ?onCreate({ois:types,onEnter(oi){return handleEnter(oi);},onLeave(slot,p,birth){handleLeave(birth,slot,p);}})
  :Interceptor.attach(game.base.add(0x26390),{onEnter(){
   // The original x86 caller may only initialize DX for this WORD argument.
   this.birth=handleEnter(this.context.edx.toInt32()&0xffff);
  },onLeave(result){
   try{if(!this.birth||closed||result.toInt32()<0)return;
   const slot=result.toInt32();if(slot>=rh.add(0x40).readU32())throw new Error('skill birth slot bound');
   handleLeave(this.birth,slot,rh.add(0x1278).readPointer().add(slot*8).readPointer());
   }catch(error){onError(error);}
  }});
 return {hasType:oi=>types.has(oi),interactive:oi=>(cfg.interactive_ois||[]).includes(oi),
  interactiveFamily(oi){return [1002,1003].includes(oi)?'light':[1347,1348].includes(oi)?'dark':null;},owns:ours,observe(p){
  if(closed)return false;const r=record(p);if(!inTable(r))return false;
  // Allow a still-running local familiar at attachment. Descendants are never
  // adopted by type alone. A fresh cast provides their exact birth ownership.
  if(r.oi===cfg.root_oi&&!ours(r)&&p.add(0x84).readU32()<=CONFIG.body.layer&&
     cfg.templates.some(t=>t.oi===r.oi&&t.hfii===p.add(0x10).readU16())){
   const offset=p.add(0x80).readU32(),size=p.add(4).readU32();
   if(offset>=0x88&&offset+0x6c<=size&&(p.add(offset+0x68).readU32()&(1<<cfg.root_flag))){remember(r,'existing_familiar_flag');seeded++;}
  }return ours(r);
 },metadata(r){const old=tracked.get(key(r));return old&&old.skill?{...old.skill}:null;},
 exported(oi){exported[oi]=(exported[oi]||0)+1;},prune(){for(const[k,r]of tracked)if(!inTable(r)||r.queued){
  if(r.skill)send({kind:'trial_local_skill_destroyed',role:CONFIG.role,skill:{...r.skill}});tracked.delete(k);}},
 summary(){return {captured,exported,seeded,unowned,busy_skipped:busySkipped,casts,live:tracked.size};},stop(){if(closed)return;closed=true;hook.detach();tracked.clear();}};
}};
})(globalThis);
