/* Synthetic memory fixture used only by verify_event_interpreter.py. */
const domainFrame=Memory.alloc(16),objectTable=Memory.alloc(16*8),oilBank=Memory.alloc(4*0x92),roleGlobal=Memory.alloc(16),hostGlobal=Memory.alloc(16);
objectTable.writeByteArray(new Uint8Array(16*8));oilBank.writeByteArray(new Uint8Array(4*0x92));
roleGlobal.writeByteArray(new Uint8Array(16));hostGlobal.writeByteArray(new Uint8Array(16));
roleGlobal.add(8).writeS32(349);hostGlobal.add(8).writeS32(110);
rh.add(0x1c).writePointer(domainFrame);rh.add(0x1278).writePointer(objectTable);rh.add(0x40).writeU32(16);
rh.add(0x58).writePointer(oilBank);rh.add(0x54).writeU32(3);rh.add(0x52c).writeS32(0);rh.add(0x11a).writeU8(0);
rh.add(0x404).writeU32(0x12345678);rh.add(0x470).writeU32(0x12345678);
for(let i=0;i<3;i++){
  const o=oilBank.add(i*0x92);o.writeU16([122,1631,781][i]);o.add(2).writeS16(-32768);o.add(6).writeS16(-32768);
  o.add(0x28).writeS32(-1);o.add(0x44).writeU16(0xffff);
}
oilBank.add(3*0x92).writeU16(0xffff);
const domainKeep=[];
function domainActor(slot,oi,generation,oil){
  const p=Memory.alloc(0x200);domainKeep.push(p);p.writeByteArray(new Uint8Array(0x200));p.writeS16(slot);
  p.add(4).writeU32(0x200);p.add(8).writePointer(rh);p.add(0x12).writeU16(oi);p.add(0x1a).writeU16(generation);p.add(0x1c).writePointer(oil);
  p.add(2).writeS16(-32768);p.add(0x14).writeS16(-32768);p.add(0x16).writeS16(-32768);objectTable.add(slot*8).writePointer(p);
  return {p,num:slot,oi,creation_id:generation,queued:false};
}
const hostActor=domainActor(0,122,10,oilBank),privateActor=domainActor(1,122,11,oilBank),worldActor=domainActor(2,781,12,oilBank.add(2*0x92));
hostActor.p.add(0x4c).writeS32(100);privateActor.p.add(0x4c).writeS32(600);
oilBank.add(6).writeS16(0);oilBank.add(0x10).writeS32(1);oilBank.add(2*0x92+6).writeS16(2);oilBank.add(2*0x92+0x10).writeS32(1);
const protectedActor=Array.from(new Uint8Array(hostActor.p.readByteArray(0x200))),protectedWorld=Array.from(new Uint8Array(oilBank.add(2*0x92).readByteArray(0x92)));
const domainErrors=[];let domainNext=3,throwAfter=false,domainSeen=0,domainCreationMultiplicity=1;
function domainInTable(r){return r.num>=0&&r.num<16&&objectTable.add(r.num*8).readPointer().equals(r.p)&&
  r.p.readS16()===r.num&&r.p.add(0x12).readU16()===r.oi&&r.p.add(0x1a).readU16()===r.creation_id&&r.p.add(8).readPointer().equals(rh);}
const domainCondition=new NativeCallback(e=>{
  const virtual=rh.add(0x58).readPointer();domainSeen++;
  if(virtual.equals(oilBank)||virtual.add(6).readS16()!==1||virtual.add(0x10).readS32()!==1||
      virtual.add(2*0x92+0x10).readS32()!==0||!privateActor.p.add(0x1c).readPointer().equals(virtual)||
      !hostActor.p.add(0x1c).readPointer().equals(oilBank)||hostGlobal.add(8).readS32()!==349+domainSeen-1)
    domainErrors.push('private condition saw another actor/world/global');
  return 1;
},'int',['pointer'],'mscdecl');
const domainAction=new NativeCallback(e=>{
 for(let index=0;index<domainCreationMultiplicity;index++){
  const oil=rh.add(0x58).readPointer().add(0x92),slot=domainNext++,r=domainActor(slot,1631,30+slot,oil),old=oil.add(6).readS16();
  if(old>=0){r.p.add(0x16).writeS16(old);objectTable.add(old*8).readPointer().add(0x14).writeS16(slot);}
  else r.p.add(0x14).writeS16(-32767);
  oil.add(6).writeS16(slot);oil.add(0x10).writeS32(oil.add(0x10).readS32()+1);oil.add(0x44).writeU16(6136);
  rh.add(0x3c).writeS32(rh.add(0x3c).readS32()+1);rh.add(0x404).writeU32(0xabcdef);rh.add(0x470).writeU32(0xabcdef);
 }
  privateActor.p.add(0x4c).writeS32(privateActor.p.add(0x4c).readS32()+1);hostGlobal.add(8).writeS32(hostGlobal.add(8).readS32()+1);
},'void',['pointer'],'fastcall');
const domainDispatch=Memory.alloc(64);for(let i=0;i<16;i++)domainDispatch.add(i*4).writePointer(domainCondition);
const domainInterpreter=NativeEventCapsule.create(CAPSULE,{current,conditions:domainDispatch.add(16),actions:domainAction,or_save:save,or_restore:restore});
group(0,0,[[1]],90);group(256,0,[[1]],91);
const domain=NativeEventDomain.create({rh,frame:domainFrame,program,programLength:4096,
  groups:[{offset:0},{offset:256}],members:[0],rootOffset:0,
  invoke(list){domainInterpreter.run(list);if(throwAfter)throw new Error('synthetic constructor failure');},
  isCurrent:()=>current.readPointer().equals(rh),inTable:domainInTable});
domain.bindThread();let domainCases=0;
const controlBefore=NativeEventDomain.CONTROL.map(([o,n])=>Array.from(new Uint8Array(rh.add(o).readByteArray(n))));
const bindings=new Map([[122,[privateActor]],[1631,[]]]),globalBinding=[{target:hostGlobal,privateValue:roleGlobal}];
const firstCreated=domain.run(bindings,globalBinding);domainCases++;
if(firstCreated.length!==1||firstCreated[0].num!==3||!firstCreated[0].p.add(0x1c).readPointer().equals(oilBank.add(0x92))||
    oilBank.add(0x92+6).readS16()!==3||oilBank.add(0x92+0x10).readS32()!==1||oilBank.add(0x92+0x44).readU16()!==6136)
  throw new Error('first private native creation was not adopted');
same(Array.from(new Uint8Array(hostActor.p.readByteArray(0x200))),protectedActor);domainCases++;
same(Array.from(new Uint8Array(oilBank.add(2*0x92).readByteArray(0x92))),protectedWorld);domainCases++;
same(NativeEventDomain.CONTROL.map(([o,n])=>Array.from(new Uint8Array(rh.add(o).readByteArray(n)))),controlBefore);domainCases++;
if(hostGlobal.add(8).readS32()!==110||roleGlobal.add(8).readS32()!==350||privateActor.p.add(0x4c).readS32()!==601)
  throw new Error('private state did not persist while the host state restored');domainCases++;
bindings.set(1631,firstCreated);const secondCreated=domain.run(bindings,globalBinding);domainCases++;
if(secondCreated[0].num!==4||oilBank.add(0x92+6).readS16()!==4||secondCreated[0].p.add(0x16).readS16()!==3||
    firstCreated[0].p.add(0x14).readS16()!==4||oilBank.add(0x92+0x10).readS32()!==2)
  throw new Error('private existing projectiles corrupted the original same-type chain');domainCases++;
bindings.set(1631,[secondCreated[0],firstCreated[0]]);throwAfter=true;
try{domain.run(bindings,globalBinding);throw new Error('domain ignored constructor failure');}
catch(error){if(!error.created||error.created.length!==1||error.created[0].num!==5||
    !error.created[0].p.add(0x1c).readPointer().equals(oilBank.add(0x92)))throw error;}domainCases++;
if(hostGlobal.add(8).readS32()!==110||roleGlobal.add(8).readS32()!==351||!domain.summary().restored)
  throw new Error('failed replay did not restore host globals or exposed uncommitted role state');domainCases++;
same(NativeEventDomain.CONTROL.map(([o,n])=>Array.from(new Uint8Array(rh.add(o).readByteArray(n)))),controlBefore);domainCases++;
same(Array.from(new Uint8Array(hostActor.p.readByteArray(0x200))),protectedActor);domainCases++;
same(domainErrors,[]);domainCases++;
for(const globals of [[{target:hostGlobal,privateValue:hostGlobal}],globalBinding.concat(globalBinding)]){
  try{domain.run(bindings,globals);throw new Error('aliased globals accepted');}
  catch(error){if(!String(error).includes('aliased'))throw error;}
  if(hostGlobal.add(8).readS32()!==110)throw new Error('preflight changed host globals');domainCases++;
}
send({kind:'event_domain_verified',cases:domainCases,original_actor_unchanged:true,unbound_world_absent:true,
  controls_restored_on_success_and_failure:true,new_objects_adopted:true,role_globals_independent:true,
  game_process_attached:false,game_launched:false,external_native_game_calls:0,summary:domain.summary()});
