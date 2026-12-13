const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function fixture(){
  const mem=Buffer.alloc(0x200000);let allocated=0x80000;const calls=[];
  class P{
    constructor(n){this.n=n;}add(n){return new P(this.n+n);}sub(p){return new P(this.n-p.n);}
    toUInt32(){return this.n>>>0;}equals(p){return this.n===p.n;}compare(p){return Math.sign(this.n-p.n);}
    isNull(){return this.n===0;}toString(){return '0x'+this.n.toString(16);}
    readPointer(){return new P(mem.readUInt32LE(this.n));}writePointer(p){mem.writeUInt32LE(p.n,this.n);}
    readU32(){return mem.readUInt32LE(this.n);}readS32(){return mem.readInt32LE(this.n);}
    writeU32(n){mem.writeUInt32LE(n>>>0,this.n);}writeS32(n){mem.writeInt32LE(n,this.n);}
    readU16(){return mem.readUInt16LE(this.n);}readS16(){return mem.readInt16LE(this.n);}
    writeU16(n){mem.writeUInt16LE(n,this.n);}writeS16(n){mem.writeInt16LE(n,this.n);}
    writeByteArray(b){Buffer.from(b).copy(mem,this.n);}
  }
  const rh=new P(0x10000),table=new P(0x20000),oil=new P(0x30000),p=new P(0x60000),obstacle=new P(0x61000),base=new P(0x100000);
  rh.add(0x54).writeU32(1);rh.add(0x58).writePointer(oil);rh.add(0x1278).writePointer(table);
  rh.add(0x40).writeU32(100);rh.add(0x3c).writeU32(2);rh.add(0x98).writePointer(new P(0x40000));rh.add(0x9c).writePointer(new P(0x50000));
  base.add(0x9e5dc).writePointer(rh);oil.writeU16(776);oil.add(6).writeS16(0);oil.add(0x10).writeS32(1);oil.add(0x4a).writeS16(80);
  table.writePointer(obstacle);obstacle.writeS16(0);obstacle.add(8).writePointer(rh);obstacle.add(0x12).writeU16(776);
  obstacle.add(0x1c).writePointer(oil);obstacle.add(0x16).writeS16(-32768);
  p.add(0x7c).writeU16(4);p.add(0xdc).writeU32(201);p.add(0xe0).writeU32(0x3f800000);p.add(0xe4).writeU32(0x3f800000);p.add(0xe8).writeU32(0x42bb0000);
  const query=(...args)=>{calls.push(args);return 0;};query.verify=()=>({angle:{matches:true},scaleX:{matches:true}});
  const context={Memory:{alloc(n){const p=new P(allocated);allocated+=n;return p;}},NULL:new P(0),NativeCollisionAbi:{entry:()=>query,ANGLE_OFFSET:24,SCALE_X_OFFSET:28}};
  vm.createContext(context);
  for(const file of ['collision_scope_core.js','native_collision_query.js'])vm.runInContext(fs.readFileSync(require.resolve('../tools/'+file),'utf8'),context);
  const collision=context.NativeCollisionQuery.create({game:{base},rh}),scope=collision.select([80],'terrain');
  return {collision,scope,p,calls,oil,rh,obstacle};
}
test('collision forwards all float bit patterns through the verified ABI without forcing box collisions',()=>{
  const f=fixture();f.collision.run(f.p,123,456,f.scope);assert.equal(f.calls.length,1);
  assert.equal(f.calls[0].length,9);assert.deepEqual(f.calls[0].slice(7),[0x42bb0000,0x3f800000]);
  assert.equal(f.p.add(0x7c).readU16(),4);assert.equal(f.collision.summary().abi.verified,true);
});
test('a transient broken chain stops the query without permanently dropping a terrain type',()=>{
  const f=fixture();f.oil.add(0x10).writeS32(2);assert.throws(()=>f.collision.run(f.p,0,0,f.scope),/invalid native collision chain/);
  assert.equal(f.calls.length,0);assert.equal(f.scope.rows.length,1);
  f.oil.add(0x10).writeS32(1);f.rh.add(0xd0).writeU32(1);f.collision.run(f.p,0,0,f.scope);assert.equal(f.calls.length,1);
});
test('a queued but still linked native object is left to the native destroyed-object filter',()=>{
  const f=fixture();f.obstacle.add(0x7c).writeU16(1);f.collision.run(f.p,0,0,f.scope);assert.equal(f.calls.length,1);
});
