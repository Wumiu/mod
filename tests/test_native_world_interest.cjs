const{test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');

test('two-view native adapter keeps caster graphics and real shots awake, restores flags and ignores recycled slots',()=>{
 const mem=new Map(),hooks=[],records=new Map();let allocation=0x10000;
 class P{
  constructor(n){this.n=n;}add(n){return new P(this.n+n);}toUInt32(){return this.n;}isNull(){return !this.n;}
  equals(p){return this.n===p.n;}readU32(){return(mem.get(this.n)||0)>>>0;}readU16(){return this.readU32()&65535;}
  readS16(){return(this.readU16()<<16)>>16;}readS32(){return this.readU32()|0;}readPointer(){return new P(this.readU32());}
  writeU32(n){mem.set(this.n,n>>>0);}writeS32(n){mem.set(this.n,n>>>0);}writeByteArray(){}
 }
 const p=n=>new P(n),rh=p(1000),frame=p(2000),base=p(1000000),table=p(3000);
 mem.set(base.n+0x9e5dc,rh.n);mem.set(rh.n+0x1c,frame.n);mem.set(rh.n+0x1278,table.n);mem.set(rh.n+0x40,5);
 function actor(slot,oi,flags){
  const a=p(4000+slot*500);a.writeU32(slot);a.add(0x18).writeU32(2);a.add(0x12).writeU32(oi);a.add(0x1a).writeU32(10+slot);
  a.add(0x78).writeU32(flags);a.add(0x4c).writeU32(9000);a.add(0x54).writeU32(9000);table.add(slot*8).writeU32(a.n);
  const r={p:a,num:slot,oi,creation_id:10+slot};records.set(slot,r);return r;
 }
 const body=actor(0,122,4),graphic=actor(1,782,0x204),shot=actor(2,899,0x24),unrelated=actor(3,937,4);
 const ctx={CONFIG:{},INTEREST_GATE_SOURCE:'fixture',Memory:{alloc(n){const a=p(allocation);allocation+=n+32;return a;}},
  CModule:function(){this.interest_size=p(99);},NativeFunction:function(){return()=>68;},Process:{getCurrentThreadId:()=>123},
  Interceptor:{attach(address,callbacks){const h={address,callbacks,detached:false,detach(){this.detached=true;}};hooks.push(h);return h;}}};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_world_interest.js','utf8'),ctx);
 const live=r=>records.get(r.num)?.p.n===r.p.n&&records.get(r.num)?.creation_id===r.creation_id;
 const peerState={x:0,y:0,cam_x:640,cam_y:352};
 const api=ctx.NativeWorldInterest.create({game:{base},rh,frame,config:{program:500,conditions:[16],awake_types:[781,782,899,900]},inTable:live,getState:()=>peerState});
 api.start(body);
 assert.equal(api.memory.state.add(14*4).readU32(),1);
 assert.equal(api.memory.state.add(15*4).readS32(),640);
 assert.equal(api.memory.state.add(16*4).readS32(),352);
 assert.equal(graphic.p.add(0x78).readU32(),0x6204);assert.equal(shot.p.add(0x78).readU32(),0x6024);
 assert.equal(unrelated.p.add(0x78).readU32(),4);
 const replacement=actor(2,937,0x104);replacement.creation_id=999;replacement.p.add(0x1a).writeU32(999);
 peerState.cam_x=1280;peerState.cam_y=704;
 api.step();
 assert.equal(api.memory.state.add(15*4).readS32(),1280);
 assert.equal(api.memory.state.add(16*4).readS32(),704);
 api.pause();assert.equal(api.active(),false);
 assert.equal(api.memory.state.add(14*4).readU32(),0);
 assert.equal(graphic.p.add(0x78).readU32(),0x204);
 api.start(body);assert.equal(api.active(),true);assert.equal(graphic.p.add(0x78).readU32(),0x6204);
 api.stop();
 assert.equal(graphic.p.add(0x78).readU32(),0x204);assert.equal(replacement.p.add(0x78).readU32(),0x104);
 assert.equal(api.summary().tracked,0);assert.equal(api.summary().restored_flags,true);
 assert(hooks.every(h=>h.detached));
});
test('world interest step skips redundant 0x78 rewrites for already-awake enemy types and supports shared onCreate',()=>{
 const mem=new Map(),writes=[],records=new Map(),listeners=[];let allocation=0x20000;
 class P{
  constructor(n){this.n=n;}add(n){return new P(this.n+n);}toUInt32(){return this.n;}isNull(){return !this.n;}
  equals(p){return this.n===p.n;}readU32(){return(mem.get(this.n)||0)>>>0;}readU16(){return this.readU32()&65535;}
  readS16(){return(this.readU16()<<16)>>16;}readS32(){return this.readU32()|0;}readPointer(){return new P(this.readU32());}
  writeU32(n){writes.push(this.n);mem.set(this.n,n>>>0);}writeS32(n){mem.set(this.n,n>>>0);}writeByteArray(){}
 }
 const p=n=>new P(n),rh=p(1000),frame=p(2000),base=p(1000000),table=p(3000);
 mem.set(base.n+0x9e5dc,rh.n);mem.set(rh.n+0x1c,frame.n);mem.set(rh.n+0x1278,table.n);mem.set(rh.n+0x40,4);
 function actor(slot,oi,flags){
  const a=p(4000+slot*500);a.writeU32(slot);a.add(0x18).writeU32(2);a.add(0x12).writeU32(oi);a.add(0x1a).writeU32(10+slot);
  a.add(0x78).writeU32(flags);a.add(0x4c).writeU32(100);a.add(0x54).writeU32(100);table.add(slot*8).writeU32(a.n);
  const r={p:a,num:slot,oi,creation_id:10+slot};records.set(slot,r);return r;
 }
 const body=actor(0,122,4),mob=actor(1,781,4);
 const ctx={CONFIG:{},INTEREST_GATE_SOURCE:'fixture',Memory:{alloc(n){const a=p(allocation);allocation+=n+32;return a;}},
  CModule:function(){this.interest_size=p(99);},NativeFunction:function(){return()=>68;},Process:{getCurrentThreadId:()=>123},
  Interceptor:{attach(){return{detach(){}};}}};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_world_interest.js','utf8'),ctx);
 const live=r=>records.get(r.num)?.p.n===r.p.n&&records.get(r.num)?.creation_id===r.creation_id;
 const api=ctx.NativeWorldInterest.create({game:{base},rh,frame,config:{program:500,conditions:[16],awake_types:[781]},
  inTable:live,getState:()=>({x:0,y:0,cam_x:640,cam_y:352}),
  onCreate(spec){listeners.push(spec);return{detach(){spec.detached=true;}};}});
 api.start(body);
 assert.equal(mob.p.add(0x78).readU32(),0x6004);
 writes.length=0;
 for(let i=0;i<10;i++)api.step();
 // Only state[14] (peer_cam_valid) writes occur in step(); mob 0x78 is NOT rewritten repeatedly.
 assert.equal(writes.includes(mob.p.add(0x78).n),false);
 const newborn=actor(2,781,0x200);
 listeners[0].onLeave(2,newborn.p);
 assert.equal(newborn.p.add(0x78).readU32(),0x6200);
 api.stop();
 assert.equal(listeners[0].detached,true);
 assert.equal(mob.p.add(0x78).readU32(),4);
 assert.equal(newborn.p.add(0x78).readU32(),0x200);
});
