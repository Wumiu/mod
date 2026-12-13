const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function fixture(){
  const memory=Buffer.alloc(0x10000),health=new Map(),writes=[];
  class P{
    constructor(n){this.n=n;}add(n){return new P(this.n+n);}isNull(){return this.n===0;}equals(p){return this.n===p.n;}
    readPointer(){return new P(memory.readUInt32LE(this.n));}writePointer(p){memory.writeUInt32LE(p.n,this.n);}
    readU32(){return memory.readUInt32LE(this.n);}writeU32(n){memory.writeUInt32LE(n,this.n);}
    readU16(){return memory.readUInt16LE(this.n);}writeU16(n){memory.writeUInt16LE(n,this.n);}
    readS16(){return memory.readInt16LE(this.n);}writeS16(n){memory.writeInt16LE(n,this.n);}
    toString(){return '0x'+this.n.toString(16);}
  }
  const rh=new P(0x1000),table=new P(0x3000),bank=new P(0x4000),program=new P(0x8000),enemies=[new P(0x5000),new P(0x6000)];
  rh.add(0x58).writePointer(bank);rh.add(0x54).writeU32(2);rh.add(0x1278).writePointer(table);rh.add(0x40).writeU32(100);
  for(let i=0;i<2;i++){
    const p=enemies[i],oil=bank.add(i*0x92);oil.add(0x4a).writeS16(3);oil.add(6).writeS16(i);
    p.writeS16(i);p.add(8).writePointer(rh);p.add(0x1c).writePointer(oil);p.add(0x16).writeS16(-32768);
    p.add(0x12).writeU16(781+i);p.add(0x1a).writeU16(10+i);table.add(i*8).writePointer(p);health.set(p.n,i?100:68);
  }
  const context={send(){}};vm.createContext(context);
  for(const file of ['enemy_durability_core.js','native_enemy_durability.js'])vm.runInContext(fs.readFileSync(require.resolve('../tools/'+file),'utf8'),context);
  const inTable=r=>table.add(r.num*8).readPointer().equals(r.p)&&r.p.add(0x1a).readU16()===r.creation_id;
  const d=context.NativeEnemyDurability.create({rh,program,actionOffsets:[16,32,48],number:p=>health.get(p.n),
    setNumber(p,index,n){writes.push({index,n});health.set(p.n,n);},inTable});
  return {d,program,enemies,health,writes};
}
test('only an approved combat action restores normalized HP for its actually damaged target',()=>{
  const f=fixture();f.d.population(2);const pending=f.d.begin(f.program.add(16));
  f.health.set(f.enemies[0].n,26);f.d.finish(pending);
  assert.equal(f.health.get(f.enemies[0].n),47);assert.equal(f.health.get(f.enemies[1].n),100);
  assert.equal(f.writes.length,1);assert.equal(f.writes[0].index,7);
});
test('single-player damage and unapproved scripted death/reset actions remain native',()=>{
  const f=fixture();assert.equal(f.d.begin(f.program.add(16)),null);f.d.population(2);
  const pending=f.d.begin(f.program.add(20));assert.equal(pending,null);
  f.health.set(f.enemies[0].n,0);f.d.finish(pending);assert.equal(f.health.get(f.enemies[0].n),0);assert.equal(f.writes.length,0);
});
test('slot reuse or a native queued destroy cannot apply a damage adjustment to a new/dead object',()=>{
  const f=fixture();f.d.population(2);let pending=f.d.begin(f.program.add(16));
  f.enemies[0].add(0x1a).writeU16(99);f.health.set(f.enemies[0].n,999);f.d.finish(pending);
  assert.equal(f.health.get(f.enemies[0].n),999);
  pending=f.d.begin(f.program.add(16));f.health.set(f.enemies[0].n,0);f.enemies[0].add(0x7c).writeU16(1);f.d.finish(pending);
  assert.equal(f.health.get(f.enemies[0].n),0);assert.equal(f.writes.length,0);
});
