/* Memory model of the REA-confirmed native same-type list contract. */
const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function fixture(originalCount=0,index=1){
  const memory=Buffer.alloc(0x40000);
  class Pointer{
    constructor(n){this.n=Number(n);}add(n){return new Pointer(this.n+n);}equals(p){return this.n===p.n;}
    isNull(){return this.n===0;}readPointer(){return new Pointer(memory.readUInt32LE(this.n));}
    writePointer(p){memory.writeUInt32LE(p.n,this.n);}readS16(){return memory.readInt16LE(this.n);}
    readU16(){return memory.readUInt16LE(this.n);}writeS16(n){memory.writeInt16LE(n,this.n);}
    writeU16(n){memory.writeUInt16LE(n,this.n);}readS32(){return memory.readInt32LE(this.n);}
    readU32(){return memory.readUInt32LE(this.n);}writeS32(n){memory.writeInt32LE(n,this.n);}
    writeU32(n){memory.writeUInt32LE(n,this.n);}readByteArray(n){return Buffer.from(memory.subarray(this.n,this.n+n));}
    writeByteArray(b){Buffer.from(b).copy(memory,this.n);}toString(){return String(this.n);}
  }
  const ptr=n=>new Pointer(n),rh=ptr(0x1000),table=ptr(0x3000),bank=ptr(0x4000),oil=bank.add(index*0x92),sentinel=index-32768;
  rh.add(0x1278).writePointer(table);rh.add(0x58).writePointer(bank);rh.add(0x54).writeU32(index+1);
  oil.writeU16(1631);oil.add(2).writeS16(-32768);oil.add(6).writeS16(sentinel);oil.add(0x10).writeS32(0);
  let nextSlot=0,generation=100;
  function create(hfii,oi,x,y,direction,flags,layer,requested){
    const slot=nextSlot++,p=ptr(0x8000+slot*0x400),head=oil.add(6).readS16();
    p.writeS16(slot);p.add(8).writePointer(rh);p.add(0x10).writeU16(hfii);p.add(0x12).writeU16(oi);
    p.add(0x1a).writeU16(generation++);p.add(0x1c).writePointer(oil);p.add(0x84).writeU32(layer);
    p.add(2).writeS16(head);p.add(0x16).writeS16(head);
    if(head>=0){const first=table.add(head*8).readPointer();p.add(0x14).writeS16(first.add(0x14).readS16());first.add(0x14).writeS16(slot);}
    else p.add(0x14).writeS16(sentinel);
    oil.add(6).writeS16(slot);oil.add(2).writeS16(slot);oil.add(0x10).writeS32(oil.add(0x10).readS32()+1);
    table.add(slot*8).writePointer(p);return slot;
  }
  for(let i=0;i<originalCount;i++)create(6136,1631,0,0,-1,0,6,-1);
  const context={ptr,send(){}};vm.createContext(context);
  vm.runInContext(fs.readFileSync(require.resolve('../tools/native_detached_objects.js'),'utf8'),context);
  const objects=context.NativeDetachedObjects.create({rh,create});
  function remove(r){
    const prev=r.p.add(0x14).readS16(),next=r.p.add(0x16).readS16();
    if(prev<0){assert.equal(prev,sentinel);assert.equal(oil.add(6).readS16(),r.num);oil.add(6).writeS16(next);}
    else table.add(prev*8).readPointer().add(0x16).writeS16(next);
    if(next>=0)table.add(next*8).readPointer().add(0x14).writeS16(prev);
    oil.add(0x10).writeS32(oil.add(0x10).readS32()-1);table.add(r.num*8).writePointer(ptr(0));r.queued=true;
  }
  function chain(){const result=[];let n=oil.add(6).readS16();while(n>=0){assert.ok(result.length<100);result.push(n);n=table.add(n*8).readPointer().add(0x16).readS16();}return result;}
  return {objects,oil,chain,remove,table};
}
test('render-only creation handles zero, one and multiple original instances and restores selection bytes',()=>{
  for(const count of [0,1,4]){
    const f=fixture(count),before=f.chain(),saved=f.oil.add(0xc).readByteArray(0x24),selected=f.oil.add(2).readS16();
    const a=f.objects.spawnTemplate({oi:1631,hfii:6136,layer:6},100,200,1);
    const b=f.objects.spawnTemplate({oi:1631,hfii:6136,layer:6},130,200,1);
    assert.deepEqual(f.chain(),before);assert.equal(f.oil.add(2).readS16(),selected);
    assert.deepEqual(f.oil.add(0xc).readByteArray(0x24),saved);
    for(const r of [a,b]){assert.equal(r.hidden,true);f.objects.reinsert(r);f.remove(r);}
    assert.deepEqual(f.chain(),before);assert.equal(f.oil.add(0x10).readS32(),count);f.objects.prune();assert.equal(f.objects.owned.length,0);
  }
});
test('batch cleanup and empty-type reinsertion preserve native OIL-index sentinel',()=>{
  const f=fixture(0,3),records=Array.from({length:20},()=>f.objects.spawnTemplate({oi:1631,hfii:6136,layer:6},0,0,1));
  for(const r of records)f.objects.reinsert(r);assert.equal(f.chain().length,20);
  for(const r of records)f.remove(r);assert.equal(f.chain().length,0);assert.equal(f.oil.add(0x10).readS32(),0);
  f.objects.prune();assert.equal(f.objects.owned.length,0);
});
test('cleanup cannot mutate a recycled native slot',()=>{
  const f=fixture(),r=f.objects.spawnTemplate({oi:1631,hfii:6136,layer:6},0,0,1);
  r.p.add(0x1a).writeU16(r.creation_id+1);assert.equal(f.objects.inTable(r),false);
  assert.throws(()=>f.objects.reinsert(r));assert.equal(f.oil.add(0x10).readS32(),0);
});
