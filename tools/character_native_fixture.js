/* Owned x86 helper only. Synthetic actors, globals and notifications; the
 * copied SetLives instructions never resolve a game address or a game DLL. */
(function(){
  'use strict';
  function assert(ok,message){if(!ok)throw new Error(message);}
  const allocations=[];
  function alloc(n){const p=Memory.alloc(n);p.writeByteArray(new Uint8Array(n));allocations.push(p);return p;}
  function cell(p,n){
    p.writeByteArray(new Uint8Array(16));
    if(Number.isInteger(n)&&n>=-2147483648&&n<=2147483647)p.add(8).writeS32(n);
    else{p.writeU32(2);p.add(8).writeDouble(n);}
  }
  function number(p,index){const a=p.add(0x100).readPointer().add(index*16);return a.readU32()===0?a.add(8).readS32():a.add(8).readDouble();}
  const state=CharacterCore.restore(PROFILE,CHECKPOINT).state;
  state.values[607]=Array(128).fill(0);state.flags[607]=0;
  const rh=alloc(0x1400),frame=alloc(16),current=alloc(4),app=alloc(0x300),lives=alloc(16),table=alloc(128*8),globals=alloc(state.globals.length*16);
  current.writePointer(rh);rh.add(0x1c).writePointer(frame);rh.add(0x18).writePointer(app);rh.add(0x1278).writePointer(table);
  app.add(0x258).writePointer(lives);app.add(0x264).writeU32(state.globals.length);app.add(0x268).writePointer(globals);
  lives.writeS32(~311);lives.add(4).writeS32(~311);
  state.globals.forEach((n,i)=>cell(globals.add(i*16),n));
  const actors=new Map(),originals=[];let nextSlot=0;
  function actor(oi,isPrivate){
    const p=alloc(0x300),values=alloc(Math.max(state.values[oi].length,128)*16),num=nextSlot++;
    p.writeU16(num);p.add(4).writeU32(0x300);p.add(8).writePointer(rh);p.add(0x12).writeU16(oi);p.add(0x1a).writeU16(20+num);
    p.add(0x80).writeU32(0x100);p.add(0x100).writePointer(values);p.add(0x104).writeU32(Math.max(state.values[oi].length,128));
    state.values[oi].forEach((n,i)=>cell(values.add(i*16),n));p.add(0x168).writeU32(state.flags[oi]);table.add(num*8).writePointer(p);
    const r={addr:p.toUInt32(),p,num,creation_id:20+num,oi,hidden:isPrivate,queued:false};
    if(isPrivate)actors.set(oi,r);return r;
  }
  for(const oi of PROFILE.actors)originals.push(actor(oi,false));
  for(const oi of [8,490,629,678,893,607])actor(oi,true);
  const sourceBytes=originals.map(r=>({header:r.p.readByteArray(0x300),values:r.p.add(0x100).readPointer().readByteArray(r.p.add(0x104).readU32()*16)}));
  const globalBytes=globals.readByteArray(state.globals.length*16),bar=alloc(0x300),program=alloc(128);
  bar.add(0x2ac).writeS32(311);
  const CONFIG={combat:{program:program.toUInt32(),character:{profile:PROFILE,actors:originals.map(({p,...r})=>r),
    global_owner:app.toUInt32(),global_count:state.globals.length,reward_entry:0x425f0,reward_actions:[16],
    skill_reward_entry:0x424e0,skill_rewards:[{offset:48,index:351,amount:20}],magic_regeneration:PURIFICATION_PROFILE.magic_regeneration}},
    health_bar:{addr:bar.toUInt32()}};
  // NativeCharacter resolves CONFIG lexically through the injected global.
  globalThis.CONFIG=CONFIG;
  function inTable(r){return !r.queued&&table.add(r.num*8).readPointer().equals(r.p)&&r.p.add(0x1a).readU16()===r.creation_id;}
  let writes=0;
  function setNumber(p,i,n){
    assert([...actors.values()].some(r=>r.p.equals(p)&&inTable(r)),'write to non-private actor');
    assert(i<p.add(0x104).readU32(),'fixture numeric resize unapproved');cell(p.add(0x100).readPointer().add(i*16),n);writes++;
  }
  const evalValue=alloc(16),evaluate=new NativeCallback(r=>{cell(evalValue,r.add(0x530).readPointer().add(6).readS32());return evalValue;},'pointer',['pointer'],'fastcall');
  // These original call sites use ECX/EDX plus caller-cleaned stack arguments.
  // A plain RET is deliberate: a callee-cleaned fastcall callback corrupts ESP.
  const noop=alloc(Process.pageSize);Memory.protect(noop,Process.pageSize,'rwx');noop.writeU8(0xc3);
  const capsule=NativeEventCapsule.create(LIVES_CAPSULE,{current,evaluate,death:noop,notify:noop,death_callback:noop});
  const globalGetter=new NativeCallback((owner,index)=>{
    assert(owner.equals(app)&&index>=0&&index<state.globals.length,'unowned absorption getter');return globals.add(index*16);
  },'pointer',['pointer','int'],'fastcall');
  const skillCapsule=NativeEventCapsule.create(SKILL_CAPSULE,{current,evaluate,global_getter:globalGetter});
  const action=alloc(34);
  function setLives(amount){
    action.writeByteArray(NativeEventCore.livesAction(1,amount,'set'));
    const saved=rh.add(0x530).readPointer();try{capsule.run(action);}finally{rh.add(0x530).writePointer(saved);}
    assert((~lives.readS32())===311,'P1 life changed');assert((~lives.add(4).readS32())===amount,'P2 native life mismatch');
  }
  const reward=alloc(Process.pageSize),rewardCell=globals.add(61*16+8).toUInt32();Memory.protect(reward,Process.pageSize,'rwx');
  reward.writeByteArray([0x83,0x05,...Array.from({length:4},(_,i)=>(rewardCell>>>(8*i))&255),0x07,0xc3]);
  const game={base:{add(n){if(n===0x9e5dc)return current;if(n===0x425f0)return reward;if(n===0x424e0)return skillCapsule.memory;throw new Error('unexpected game fixture address');}}};
  let permitted=false,maximum=311;
  const vitals={alive:()=>true,setMaximum(n,full){assert(full,'upgrade must refill private health');setLives(n);maximum=n;}};
  const character=NativeCharacter.create({game,rh,frame,actors,inTable,number,setNumber,getVitals:()=>vitals,eligible:()=>permitted});
  character.start();Interceptor.flush();
  const before=character.export(),command={id:'once',type:'upgrade',attribute:'vitality',points:1};
  character.enqueue([command]);character.step();assert(character.snapshot().last_result.reason==='requires_statue','statue gate bypassed');assert(writes===0,'rejected upgrade wrote actors');
  permitted=true;const accepted={...command,id:'accepted'};character.enqueue([accepted]);character.step();
  assert(maximum===323&&character.snapshot().level===3,'original upgrade calculation not committed');
  assert(character.snapshot().blood===before.state.globals[61]-104,'private upgrade price wrong');
  const afterWrites=writes;character.enqueue([accepted]);character.step();assert(writes===afterWrites,'duplicate upgrade committed twice');
  const award=new NativeFunction(reward,'void',['pointer'],{abi:'mscdecl',traps:'all'}),blood=character.snapshot().blood;
  award(program.add(32));assert(character.snapshot().blood===blood,'unapproved source awarded P2');
  award(program.add(16));assert(character.snapshot().blood===blood+7,'verified original reward did not reach P2');
  const absorption=program.add(48),data=new Uint8Array(54),view=new DataView(data.buffer);
  view.setUint16(0,54,true);view.setInt16(2,-1,true);view.setInt16(4,32,true);view.setUint8(12,2);
  for(const [offset,code,value]of [[14,52,352],[34,22,20]]){
    view.setUint16(offset,20,true);view.setUint16(offset+2,code,true);view.setInt16(offset+6,-1,true);
    view.setUint16(offset+10,10,true);view.setInt32(offset+12,value,true);
  }
  absorption.writeByteArray(data);
  const absorb=new NativeFunction(skillCapsule.memory,'void',['pointer'],{abi:'mscdecl',traps:'all'});
  const skillBefore=character.export().state.globals[351];absorb(absorption);
  assert(character.export().state.globals[351]===skillBefore+20,'original absorption grant did not reach P2');
  assert(globals.add(351*16+8).readS32()===state.globals[351]+20,'shared absorption did not preserve P1 grant');
  // Restore only the synthetic game's own reward effects before checking bytes.
  globals.add(61*16).writeByteArray(new Uint8Array(globalBytes).slice(61*16,62*16));
  globals.add(351*16).writeByteArray(new Uint8Array(globalBytes).slice(351*16,352*16));
  function equalBytes(a,b){return JSON.stringify(Array.from(new Uint8Array(a)))===JSON.stringify(Array.from(new Uint8Array(b)));}
  assert(equalBytes(globals.readByteArray(state.globals.length*16),globalBytes),'character changed P1 globals');
  originals.forEach((r,i)=>{assert(equalBytes(r.p.readByteArray(0x300),sourceBytes[i].header),'character changed original actor header');
    assert(equalBytes(r.p.add(0x100).readPointer().readByteArray(r.p.add(0x104).readU32()*16),sourceBytes[i].values),'character changed original actor values');});
  const saved=JSON.parse(JSON.stringify(character.export())),restored=CharacterCore.restore(PROFILE,saved);
  assert(restored.state.maximum_hp===323&&restored.state.globals[63]===3,'native continuation lost upgrades');
  cell(character.cells.get(3),24);character.regenerateMagic(true);assert(Math.abs(character.snapshot().mp-24.06)<1e-8,'source magic regeneration differs');
  actors.get(607).p.add(0x168).writeU32(1<<2);character.regenerateMagic(true);assert(Math.abs(character.snapshot().mp-24.06)<1e-8,'magic suppression flag ignored');
  actors.get(607).p.add(0x168).writeU32(0);character.restoreMagic();assert(character.snapshot().mp===character.snapshot().max_mp,'private statue magic recovery failed');
  setLives(0);setLives(323); // Cover copied original zero/death and restore paths.
  character.cleanup();character.stop();
  const originalCategory=state.globals[6],originalWeapon=state.globals[34];
  cell(globals.add(6*16),-3);cell(globals.add(34*16),110);CONFIG.resume={character:saved};
  const continued=NativeCharacter.create({game,rh,frame,actors,inTable,number,setNumber,getVitals:()=>vitals,eligible:()=>true});
  continued.start();
  assert(continued.export().state.globals[6]===saved.state.globals[6]&&continued.snapshot().weapon===saved.state.globals[34],
    'continuation borrowed P1 weapon category');
  assert(globals.add(6*16+8).readS32()===-3&&globals.add(34*16+8).readS32()===110,'continuation changed P1 equipment');
  continued.cleanup();continued.stop();cell(globals.add(6*16),originalCategory);cell(globals.add(34*16),originalWeapon);
  send({kind:'native_character_verified',maximum_hp:maximum,private_numeric_writes:writes,original_actors_unchanged:originals.length,
    original_globals_unchanged:true,original_p1_lives_unchanged:true,duplicate_commit_prevented:true,source_filtered_rewards:true,
    native_lives_zero_path:true,native_absorption_grant_shared:true,original_magic_regeneration:true,continuation:true,
    resumed_weapon_category_independent:true,game_process_attached:false,game_launched:false,external_native_game_calls:0});
})();
