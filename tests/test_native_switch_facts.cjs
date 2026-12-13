const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const WorldFactsCore=require('../tools/world_facts_core.js');
// The host reads its イベントスイッチ用 bank and the client mirrors the same
// integer cells, restoring its own values on cleanup. This locks the mirror
// adapter that door/progress convergence relies on during co-located shared play.
function fixture({maxIndex=4,count=5,oi=1806,num=3,creation=1,values=[0,1,2,3,4],ownedIndex=null,chest=[]}={}){
 const rh=1000,table=2000,p=3000,offset=0x88,v=p+offset,array=5000,size=4096;
 const mem=new Map();
 mem.set(rh+0x1278,table);mem.set(rh+0x40,16);
 mem.set(table+num*8,p);
 mem.set(p,num);mem.set(p+0x12,oi);mem.set(p+0x1a,creation);mem.set(p+8,rh);mem.set(p+0x7c,0);
 mem.set(p+0x80,offset);mem.set(p+4,size);
 mem.set(v,array);mem.set(v+4,count);
 for(let i=0;i<count;i++){mem.set(array+i*16,ownedIndex===i?1:0);mem.set(array+i*16+8,values[i]??0);}
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}equals(q){return this.n===q.n;}isNull(){return this.n===0;}
  readPointer(){return new P(mem.get(this.n)||0);}readU16(){return mem.get(this.n)||0;}readS16(){return mem.get(this.n)||0;}
  readU32(){return mem.get(this.n)||0;}readS32(){return mem.get(this.n)||0;}writeU32(n){mem.set(this.n,n);}writeS32(n){mem.set(this.n,n);}}
 const ctx={ptr:n=>new P(n),WorldFactsCore};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_switch_facts.js','utf8'),ctx);
 const api=ctx.NativeSwitchFacts.create({rh:new P(rh),inTable:()=>true,config:{record:{addr:p,num,oi,creation_id:creation},max_index:maxIndex,chest_switches:chest}});
 return {api,mem,array,p,oi,num,creation,cellValue:i=>mem.get(array+i*16+8),
  breakIdentity:()=>mem.set(p+0x12,oi+1),setCount:n=>mem.set(v+4,n)};
}
test('host capture reads exactly the bounded integer bank',()=>{
 const f=fixture({values:[0,1,2,3,4]});
 const model=f.api.capture(7);
 assert.equal(model.tick,7);assert.deepEqual(Array.from(model.values),[0,1,2,3,4]);
 assert.equal(f.api.summary().captures,1);assert.equal(f.api.summary().owned_strings_copied,0);
});
test('client apply mirrors the host cells and verifies readback',()=>{
 const f=fixture({values:[0,1,2,3,4]});
 const next=f.api.apply({tick:1,values:[10,11,12,13,14]});
 assert.deepEqual(next.values,[10,11,12,13,14]);
 assert.deepEqual([0,1,2,3,4].map(i=>f.cellValue(i)),[10,11,12,13,14]);
 assert.equal(f.api.summary().writes,1);assert.equal(f.api.summary().backed_up,true);
});
test('restore returns the client original values exactly once',()=>{
 const f=fixture({values:[0,1,2,3,4]});
 f.api.apply({tick:1,values:[9,9,9,9,9]});
 assert.equal(f.api.restore(),true);
 assert.deepEqual([0,1,2,3,4].map(i=>f.cellValue(i)),[0,1,2,3,4]);
 assert.equal(f.api.restore(),false);
 assert.equal(f.api.summary().backed_up,false);
});
test('a changed bank identity is rejected before any read or write',()=>{
 const f=fixture();f.breakIdentity();
 assert.throws(()=>f.api.capture(1),/identity changed/);
 assert.throws(()=>f.api.apply({tick:1,values:[0,0,0,0,0]}),/identity changed/);
});
test('an owned or string cell is never copied as a world fact',()=>{
 const f=fixture({ownedIndex:1});
 assert.throws(()=>f.api.capture(1),/owned\/string value/);
});
test('a shorter live bank omits facts instead of killing the session',()=>{
 const f=fixture({count:4});
 assert.equal(f.api.capture(1),null);
 assert.equal(f.api.apply({tick:1,values:[0,0,0,0,0]}),null);
 assert.equal(f.api.summary().writes,0);
});
test('a malformed or out-of-range fact model is rejected',()=>{
 const f=fixture();
 assert.throws(()=>f.api.apply({tick:1,values:[0,0,0,0]}),/array length differs/);
 assert.throws(()=>f.api.apply({tick:1,values:[0,0,0,0,-1]}),/invalid world-fact value/);
 assert.throws(()=>f.api.apply({tick:-1,values:[0,0,0,0,0]}),/invalid world-fact tick/);
});
test('a second apply keeps the first backup so restore stays faithful',()=>{
 const f=fixture({values:[0,1,2,3,4]});
 f.api.apply({tick:1,values:[5,5,5,5,5]});
 f.api.apply({tick:2,values:[6,6,6,6,6]});
 f.api.restore();
 assert.deepEqual([0,1,2,3,4].map(i=>f.cellValue(i)),[0,1,2,3,4]);
});
test('chest switches are not mirrored: the client keeps its own container state',()=>{
 const f=fixture({values:[0,1,2,3,4],chest:[1,3]});
 f.api.apply({tick:1,values:[10,11,12,13,14]});
 // Story cells (0,2,4) mirror the host; chest cells (1,3) keep the client value.
 assert.deepEqual([0,1,2,3,4].map(i=>f.cellValue(i)),[10,1,12,3,14]);
});
test('the client opening its own chest survives the mirror and cleanup restore',()=>{
 const f=fixture({values:[0,0,0,0,0],chest:[1,3]});
 f.api.apply({tick:1,values:[7,7,7,7,7]}); // host mirrors story; chest stays 0
 assert.deepEqual([0,1,2,3,4].map(i=>f.cellValue(i)),[7,0,7,0,7]);
 // The client opens its own chest natively (cell 1 -> 1); the mirror must not reset it.
 f.mem.set(f.array+1*16+8,1);
 f.api.apply({tick:2,values:[8,8,8,8,8]});
 assert.equal(f.cellValue(1),1);
 // Cleanup restores story cells but preserves the client's own chest progress.
 f.api.restore();
 assert.deepEqual([0,1,2,3,4].map(i=>f.cellValue(i)),[0,1,0,0,0]);
});
test('an unsorted, duplicate or out-of-range chest exclusion list is rejected',()=>{
 for(const chest of [[3,1],[1,1],[-1],[5],[1.5]]){
  assert.throws(()=>fixture({chest}),/chest switch exclusion/);
 }
});
test('a host-discovered dynamic chest switch is excluded and the client value restored',()=>{
 const f=fixture({values:[0,0,0,0,0],chest:[1]});
 f.api.apply({tick:1,values:[5,5,5,5,5]});
 assert.equal(f.cellValue(3),5); // not yet known as a chest -> mirrored
 assert.equal(f.api.learn([3]),1); // host discovers a map chest at index 3
 assert.equal(f.cellValue(3),0); // client's own pre-mirror value restored
 f.mem.set(f.array+3*16+8,1); // client opens its own map chest
 f.api.apply({tick:2,values:[6,6,6,6,6]});
 assert.equal(f.cellValue(3),1); // mirror now skips it
 assert.equal(f.api.learn([3]),0); // idempotent
 assert.equal(f.api.summary().chest_learned,1);
 f.api.restore();
 assert.equal(f.cellValue(3),1); // client chest progress preserved
 assert.equal(f.cellValue(0),0); // story switch restored
});
test('learn ignores invalid indexes and never touches story switches',()=>{
 const f=fixture({values:[0,0,0,0,0],chest:[]});
 f.api.apply({tick:1,values:[5,5,5,5,5]});
 assert.equal(f.api.learn([99,-1,2.5]),0);
 assert.equal(f.cellValue(2),5);
 assert.equal(f.api.learn([2]),1);
 assert.equal(f.cellValue(2),0);
});
test('host learns the exact switch a dynamic chest group writes via bank diff',()=>{
 const rh=1000,table=2000,p=3000,offset=0x88,v=p+offset,array=5000;
 const programBase=9000,groupOffset=97396,dropSlot=5,dropObj=8000;
 const mem=new Map();
 mem.set(rh+0x1278,table);mem.set(rh+0x40,16);mem.set(table+3*8,p);
 mem.set(p,3);mem.set(p+0x12,1806);mem.set(p+0x1a,1);mem.set(p+8,rh);mem.set(p+0x7c,0);
 mem.set(p+0x80,offset);mem.set(p+4,4096);mem.set(v,array);mem.set(v+4,5);
 for(let i=0;i<5;i++){mem.set(array+i*16,0);mem.set(array+i*16+8,0);}
 mem.set(table+dropSlot*8,dropObj);mem.set(dropObj+0x12,1132);
 mem.set(rh+0xe0,programBase+groupOffset);
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}sub(q){return new P(this.n-q.n);}
  toUInt32(){return this.n>>>0;}equals(q){return this.n===q.n;}isNull(){return this.n===0;}
  readPointer(){return new P(mem.get(this.n)||0);}readU16(){return mem.get(this.n)||0;}readS16(){return mem.get(this.n)||0;}
  readU32(){return mem.get(this.n)||0;}readS32(){return mem.get(this.n)||0;}writeU32(n){mem.set(this.n,n);}writeS32(n){mem.set(this.n,n);}}
 let hook=null;const events=[];
 const ctx={ptr:n=>new P(n),WorldFactsCore,Interceptor:{attach:(addr,cb)=>{hook=cb;return{detach(){}};}},send:e=>events.push(e)};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_switch_facts.js','utf8'),ctx);
 const api=ctx.NativeSwitchFacts.create({rh:new P(rh),inTable:()=>true,config:{record:{addr:p,num:3,oi:1806,creation_id:1},max_index:4,role:'host',resource:9,
  discovery:{role:'host',game:{base:{add:()=>new P(0x26390)}},program:new P(programBase),groups:[groupOffset],resource:9,epoch:()=>1,emit:e=>events.push(e)}}});
 // a non-chest group creating the drop item does not arm discovery
 mem.set(rh+0xe0,programBase+123);
 hook.onLeave({toInt32:()=>dropSlot});
 api.capture(1);
 assert.equal(events.length,0);
 // the dynamic chest group creates the drop item -> snapshot the bank
 mem.set(rh+0xe0,programBase+groupOffset);
 hook.onLeave({toInt32:()=>dropSlot});
 // the group then writes switch 3 (the real chest switch); capture diffs it
 mem.set(array+3*16+8,1);
 api.capture(2);
 assert.equal(events.length,1);
 assert.deepEqual(JSON.parse(JSON.stringify(events[0])),{kind:'trial_chest_switches',role:'host',resource:9,epoch:1,indexes:[3]});
 assert.equal(api.summary().chest_learned,1);
 api.stop();
});
test('bulk readByteArray capture and diff-only apply skip unchanged cell writes',()=>{
 const rh=1000,table=2000,p=3000,offset=0x88,v=p+offset,array=5000,count=5;
 const buf=new ArrayBuffer(count*16),view=new DataView(buf);
 for(let i=0;i<count;i++){view.setUint32(i*16,0,true);view.setInt32(i*16+8,i,true);}
 const mem=new Map([[rh+0x1278,table],[rh+0x40,16],[table+3*8,p],[p,3],[p+0x12,1806],[p+0x1a,1],[p+8,rh],[p+0x7c,0],[p+0x80,offset],[p+4,4096],[v,array],[v+4,count]]);
 let bulkReads=0,cellWrites=0;
 class P{constructor(n){this.n=n;}add(n){return new P(this.n+n);}equals(q){return this.n===q.n;}isNull(){return this.n===0;}
  readPointer(){return new P(mem.get(this.n)||0);}readU16(){return mem.get(this.n)||0;}readS16(){return mem.get(this.n)||0;}
  readU32(){if(this.n>=array&&this.n<array+count*16)return view.getUint32(this.n-array,true);return mem.get(this.n)||0;}
  readS32(){if(this.n>=array&&this.n<array+count*16)return view.getInt32(this.n-array,true);return mem.get(this.n)||0;}
  writeU32(val){if(this.n>=array&&this.n<array+count*16){cellWrites++;view.setUint32(this.n-array,val,true);}else mem.set(this.n,val);}
  writeS32(val){if(this.n>=array&&this.n<array+count*16){cellWrites++;view.setInt32(this.n-array,val,true);}else mem.set(this.n,val);}
  readByteArray(len){if(this.n===array){bulkReads++;return buf.slice(0,len);}return null;}}
 const ctx={ptr:n=>new P(n),WorldFactsCore};
 vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_switch_facts.js','utf8'),ctx);
 const api=ctx.NativeSwitchFacts.create({rh:new P(rh),inTable:()=>true,config:{record:{addr:p,num:3,oi:1806,creation_id:1},max_index:4,chest_switches:[]}});
 const cap=api.capture(1);
 assert.deepEqual(Array.from(cap.values),[0,1,2,3,4]);
 assert.equal(bulkReads,1);
 api.apply({tick:2,values:[0,1,99,3,4]});
 assert.equal(cellWrites,2); // only index 2 changed (tag+value = 2 writes)
 cellWrites=0;
 api.apply({tick:3,values:[0,1,99,3,4]});
 assert.equal(cellWrites,0); // unchanged frame performs 0 native writes
});