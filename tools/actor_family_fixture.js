/* Owned helper proof: stale selections and another ability family cannot
 * authorize reads/writes to P2's private role objects. */
(function(){
  const keep=[];function alloc(n){const p=Memory.alloc(n);p.writeByteArray(new Uint8Array(n));keep.push(p);return p;}
  const rh=alloc(0x1400),frame=alloc(8),current=alloc(4),bank=alloc(4*0x92),table=alloc(8*8),program=alloc(128);
  current.writePointer(rh);rh.add(0x1c).writePointer(frame);rh.add(0x58).writePointer(bank);rh.add(0x54).writeU32(4);
  rh.add(0x1278).writePointer(table);rh.add(0x40).writeU32(8);rh.add(0x11c).writeU32(42);
  [1631,1408,122,678].forEach((oi,i)=>{const oil=bank.add(i*0x92);oil.writeU16(oi);oil.add(2).writeS16(-32768);});
  function actor(slot,oi,oilIndex,hidden){
    const p=alloc(0x200);p.writeU16(slot);p.add(8).writePointer(rh);p.add(0x12).writeU16(oi);p.add(0x1a).writeU16(100+slot);
    p.add(0x1c).writePointer(bank.add(oilIndex*0x92));table.add(slot*8).writePointer(p);
    return {p,num:slot,oi,creation_id:100+slot,hidden,queued:false};
  }
  const a=actor(0,1631,0,false),b=actor(1,1408,1,false),foreign=actor(2,1408,1,false),body=actor(3,122,2,true),stats=actor(4,678,3,true);
  const original=alloc(Process.pageSize);Memory.protect(original,Process.pageSize,'rwx');original.writeByteArray([0xb8,0,0,0,0,0xc3]);
  const game={base:{add(n){if(n===0x9e5dc)return current;if(n===0x379b0)return original;if(n===0x37c90)return original.add(16);throw new Error('unapproved family helper address');}}};
  original.add(16).writeByteArray([0xb8,0,0,0,0,0xc3]);
  const inTable=r=>table.add(r.num*8).readPointer().equals(r.p)&&r.p.add(0x1a).readU16()===r.creation_id;
  const gate=NativeActorGate.create({game,rh,frame,program:program.toUInt32(),groups:[16],rootOi:1631,
    families:[{oi:1408,groups:[32]}],inTable});
  gate.update(new Map([[122,body],[678,stats]]),[a,b],bank);
  const lookup=new NativeFunction(gate.module.actor_lookup,'pointer',['uint','uint'],{abi:'mscdecl',traps:'none'}),thread=Process.getCurrentThreadId();
  let cases=0;
  function expect(expected,t=thread){cases++;if(!lookup(678,t).equals(expected))throw new Error('actor family proof failed '+cases);}
  function select(index,r,count=1){const oil=bank.add(index*0x92);oil.add(2).writeU16(r.num);oil.add(0x28).writeU32(42);oil.add(0x2c).writeU32(count);}
  select(0,a);select(1,foreign);rh.add(0xe0).writePointer(program.add(16));expect(stats.p);
  rh.add(0xe0).writePointer(program.add(32));expect(NULL); // Stale owned A cannot authorize P1's B.
  select(1,b);expect(stats.p);expect(NULL,thread+1);
  rh.add(0xe0).writePointer(program.add(48));expect(NULL);
  rh.add(0xe0).writePointer(program.add(32));select(1,b,2);expect(NULL);select(1,b);
  b.p.add(0x1a).writeU16(1000);expect(NULL);b.p.add(0x1a).writeU16(b.creation_id);
  stats.p.add(0x1a).writeU16(1000);expect(NULL);stats.p.add(0x1a).writeU16(stats.creation_id);
  bank.add(0x92+0x28).writeU32(41);expect(NULL);select(1,b);
  current.writePointer(NULL);expect(NULL);current.writePointer(rh);
  expect(stats.p);gate.disable();expect(NULL);gate.stop();
  send({kind:'actor_families_verified',cases,families:2,stale_other_family_rejected:true,
    foreign_root_rejected:true,generation_reuse_rejected:true,game_calls:0});
})();
