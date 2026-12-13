const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
function fixture(){
  const memory=Buffer.alloc(0x10000);
  class P{
    constructor(n){this.n=n;}add(n){return new P(this.n+n);}equals(p){return this.n===p.n;}
    readPointer(){return new P(memory.readUInt32LE(this.n));}readU32(){return memory.readUInt32LE(this.n);}
    readU16(){return memory.readUInt16LE(this.n);}readS16(){return memory.readInt16LE(this.n);}
    readS32(){return memory.readInt32LE(this.n);}readDouble(){return memory.readDoubleLE(this.n);}
  }
  const rh=new P(0x1000),p=new P(0x5000);memory.writeUInt32LE(0x3000,rh.n+0x1278);memory.writeUInt32LE(p.n,0x3000+5*8);
  memory.writeInt16LE(5,p.n);memory.writeUInt32LE(0x200,p.n+4);memory.writeUInt32LE(rh.n,p.n+8);
  memory.writeUInt16LE(741,p.n+0x12);memory.writeUInt16LE(19,p.n+0x1a);memory.writeUInt32LE(0x100,p.n+0x80);
  memory.writeUInt32LE(0x6000,p.n+0x100);memory.writeUInt32LE(30,p.n+0x104);
  function value(i,n,tag=0){memory.writeUInt32LE(tag,0x6000+i*16);if(tag===0)memory.writeInt32LE(n,0x6008+i*16);else memory.writeDoubleLE(n,0x6008+i*16);}
  value(9,45);value(10,969);
  const context={ptr:n=>new P(n)};vm.createContext(context);vm.runInContext(fs.readFileSync(require.resolve('../tools/native_locomotion_profile.js'),'utf8'),context);
  const profile=context.NativeLocomotionProfile.create({rh,record:{addr:p.n,num:5,creation_id:19},fields:{gravity:9,jump_strength:10},units_per_pixel:100});
  return {profile,memory,value,p};
}
test('ordinary P2 motion uses event-controller units and remains independent of later P1 changes',()=>{
  const f=fixture(),before=Buffer.from(f.memory),first=f.profile.read();
  assert.equal(first.gravity,.45);assert.equal(first.jumpSpeed,9.69);assert.deepEqual(f.memory,before);
  f.value(9,0);f.value(10,1500);assert.equal(f.profile.read().jumpSpeed,9.69);assert.equal(f.profile.read().gravity,.45);
});
test('controller slot reuse and invalid values are rejected before capture',()=>{
  const f=fixture();f.memory.writeUInt16LE(20,f.p.n+0x1a);assert.throws(()=>f.profile.read());
  for(const [n,tag]of [[NaN,2],[Infinity,2],[0,0],[8000,0],[1,1]]){
    const g=fixture();g.value(10,n,tag);assert.throws(()=>g.profile.read());
  }
});
