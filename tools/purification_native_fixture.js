/* Synthetic action/condition handlers plus the copied original iterator and
 * real private event domain. This verifies wrapper ownership, not GPU/gameplay. */
(function(){
  const keep=[];function alloc(n){const p=Memory.alloc(n);p.writeByteArray(new Uint8Array(n));keep.push(p);return p;}
  function assert(ok,why){if(!ok)throw new Error(why);}
  const rh=alloc(0x1400),frame=alloc(8),current=alloc(4),program=alloc(4096),bank=alloc(4*0x92),table=alloc(16*8),globals=alloc(64),hostMP=globals.add(48),privateMP=alloc(16);
  current.writePointer(rh);rh.add(0x1c).writePointer(frame);rh.add(0x88).writePointer(program);rh.add(0x58).writePointer(bank);
  rh.add(0x54).writeU32(4);rh.add(0x1278).writePointer(table);rh.add(0x40).writeU32(16);hostMP.add(8).writeS32(123);privateMP.writeU32(2);privateMP.add(8).writeDouble(100.25);
  const magic=p=>p.readU32()===0?p.add(8).readS32():p.add(8).readDouble();
  const types=[42,607,937,1408],actors=new Map();
  types.forEach((oi,i)=>{const oil=bank.add(i*0x92);oil.writeU16(oi);oil.add(2).writeS16(-32768);oil.add(6).writeS16(-32768);oil.add(0x44).writeU16(0xffff);});
  function actor(slot,oi,oil,hidden){
    const p=alloc(0x300),array=alloc(64*16);p.writeU16(slot);p.add(4).writeU32(0x300);p.add(8).writePointer(rh);
    p.add(0x12).writeU16(oi);p.add(0x1a).writeU16(100+slot);p.add(0x1c).writePointer(oil);p.add(0x14).writeS16(-32768);p.add(0x16).writeS16(-32768);p.add(2).writeS16(-32768);
    p.add(0x80).writeU32(0x100);p.add(0x100).writePointer(array);p.add(0x104).writeU32(64);table.add(slot*8).writePointer(p);
    return {p,num:slot,oi,creation_id:100+slot,hidden,queued:false};
  }
  const originals=types.slice(0,3).map((oi,i)=>{
    const oil=bank.add(i*0x92),r=actor(i,oi,oil,false);oil.add(6).writeU16(i);oil.add(0x10).writeU32(1);return r;
  });
  types.slice(0,3).forEach((oi,i)=>actors.set(oi,actor(i+3,oi,bank.add(i*0x92),true)));
  const protectedHeaders=originals.map(r=>Array.from(new Uint8Array(r.p.readByteArray(0x300))));
  const number=(p,i)=>p.add(0x100).readPointer().add(i*16+8).readS32();
  const setNumber=(p,i,n)=>{assert([...actors.values()].some(r=>r.p.equals(p)),'purification wrote foreign actor');p.add(0x100).readPointer().add(i*16+8).writeS32(n);};
  const inTable=r=>table.add(r.num*8).readPointer().equals(r.p)&&r.p.add(0x1a).readU16()===r.creation_id;
  let next=6;const registered=[],conditionErrors=[];
  const condition=new NativeCallback(()=>{
    const oils=rh.add(0x58).readPointer();
    for(let i=0;i<3;i++)if(oils.add(i*0x92+6).readS16()!==i+3)conditionErrors.push('P1 selected');
    return number(actors.get(607).p,16)>=75&&magic(hostMP)>=20?1:0;
  },'int',['pointer'],'mscdecl');
  const application=alloc(4),app=alloc(8);application.writePointer(app);
  const getter=new NativeCallback((owner,index)=>{assert(owner.equals(app)&&index===3,'unowned purification MP getter');return hostMP;},'pointer',['pointer','int'],'fastcall');
  const subtract=NativeEventCapsule.create(SUBTRACT_GLOBAL_CAPSULE,{application,global_getter:getter});
  const debit=alloc(44);debit.writeU16(44);debit.add(2).writeS16(-1);debit.add(4).writeS16(35);debit.add(12).writeU8(2);
  debit.add(14).writeU16(10);debit.add(16).writeU16(49);debit.add(18).writeU16(3);
  debit.add(24).writeU16(20);debit.add(26).writeU16(22);debit.add(30).writeS16(-1);debit.add(34).writeU16(10);debit.add(36).writeS32(20);
  const action=new NativeCallback(()=>{
    const oil=rh.add(0x58).readPointer().add(3*0x92),r=actor(next++,1408,oil,false);
    r.p.add(0x14).writeS16(-32765);oil.add(6).writeS16(r.num);oil.add(0x10).writeS32(1);oil.add(0x44).writeU16(4439);
    subtract.run(debit);setNumber(actors.get(607).p,16,15);
  },'void',['pointer'],'fastcall');
  const noop=new NativeCallback(()=>{},'void',[],'mscdecl'),dispatch=alloc(64);
  for(let i=0;i<16;i++)dispatch.add(i*4).writePointer(condition);
  const interpreter=NativeEventCapsule.create(CAPSULE,{current,conditions:dispatch.add(16),actions:action,or_save:noop,or_restore:noop});
  program.add(3).writeU8(1);program.add(16).writeU16(20);program.add(18).writeS16(0);program.add(20).writeS16(-1);
  program.add(36).writeU16(14);program.add(38).writeS16(0);program.add(40).writeS16(1);
  const CONFIG={combat:{program:program.toUInt32(),purification:{root:0,program_length:4096,groups:[{offset:0,flags:0}],members:[0],
    threshold:75,cost:20,reset:15,private_actors:[42,607,937],created:{oi:1408,hfii:4439}}}};globalThis.CONFIG=CONFIG;
  const game={base:{add(n){if(n===0x9e5dc)return current;if(n===0x35eb0)return interpreter.memory;if(n===0x339e0)return noop;throw new Error('unapproved purification helper address');}}};
  const character={cells:new Map([[3,privateMP]]),snapshot:()=>({mp:magic(privateMP)}),globalScope:()=>({array:hostMP,count:1,values:new Map()})};
  // The wrapper addresses global #3. Use a larger centered synthetic array.
  character.globalScope=()=>({array:globals,count:4,values:new Map()});
  const adapter=NativePurification.create({game,rh,frame,actors,inTable,number,setNumber,character,register:r=>registered.push(r)});
  adapter.start();for(let i=0;i<74;i++)adapter.step(true,true);assert(registered.length===0,'purification fired before source charge');
  adapter.step(true,true);assert(registered.length===1&&magic(privateMP)===80.25,'private purification birth/cost missing');
  assert(hostMP.add(8).readS32()===123,'purification changed P1 MP');
  assert(registered[0].p.add(0x1c).readPointer().equals(bank.add(3*0x92)),'new purification not adopted');
  for(let i=0;i<60;i++)adapter.step(true,true);assert(registered.length===2&&magic(privateMP)===60.25,'source cooldown not respected');
  adapter.step(false,true);for(let i=0;i<100;i++)adapter.step(true,false);assert(registered.length===2,'downed player cast');
  privateMP.add(8).writeDouble(19.25);for(let i=0;i<100;i++)adapter.step(true,true);assert(registered.length===2,'insufficient MP cast');
  originals.forEach((r,i)=>assert(JSON.stringify(Array.from(new Uint8Array(r.p.readByteArray(0x300))))===JSON.stringify(protectedHeaders[i]),'original purification role header changed'));
  assert(conditionErrors.length===0,'purification selected P1');
  send({kind:'purification_domain_verified',casts:2,source_charge_and_cooldown:true,private_mp:true,p1_mp_unchanged:true,
    downed_and_insufficient_magic_blocked:true,new_native_records_adopted:true,synthetic_handlers_only:true,
    copied_original_mp_subtraction:true,fractional_magic_preserved:true,external_native_game_calls:0});
})();
