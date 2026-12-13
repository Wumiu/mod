const{test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function fixture(){
 const original=Buffer.alloc(512,0xaa),shadow=Buffer.from(original);
 class P{
  constructor(buf,n=0){this.buf=buf;this.n=n;}add(n){return new P(this.buf,this.n+n);}
  readU16(){return this.buf.readUInt16LE(this.n);}readS16(){return this.buf.readInt16LE(this.n);}readU8(){return this.buf[this.n];}
  readByteArray(n){return Buffer.from(this.buf.subarray(this.n,this.n+n));}
  writeByteArray(bytes){Buffer.from(bytes).copy(this.buf,this.n);}writeU16(n){this.buf.writeUInt16LE(n,this.n);}
 }
 original.writeUInt16LE(16,0);original.writeInt16LE(-1,2);original.writeInt16LE(-1,4);original.fill(0,6,16);original[10]=32;
 for(const[offset,size]of [[116,36],[152,26],[178,36]]){original.writeUInt16LE(size,offset);shadow.writeUInt16LE(size,offset);}
 const spec={offset:100,size:300,action_offset:214,conditions:[{offset:116,size:36},{offset:152,size:26},{offset:178,size:36}]};
 const ctx={};vm.createContext(ctx);vm.runInContext(fs.readFileSync('tools/native_authorized_leaf.js','utf8'),ctx);
 return{api:ctx.NativeAuthorizedLeaf,original,shadow,env:{shadow:new P(shadow),program:new P(original),alwaysOffset:0,spec,programLength:512}};
}
test('host authorization changes only private condition headers; native actions, sizes and real program stay unchanged',()=>{
 const f=fixture(),real=Buffer.from(f.original),actions=Buffer.from(f.shadow.subarray(214));
 f.api.prepare(f.env);
 assert.deepEqual(f.original,real);assert.deepEqual(f.shadow.subarray(214),actions);
 for(const c of f.env.spec.conditions){assert.equal(f.shadow.readUInt16LE(c.offset),c.size);assert.equal(f.shadow.readInt16LE(c.offset+2),-1);assert.equal(f.shadow.readInt16LE(c.offset+4),-1);assert.equal(f.shadow[c.offset+12],0);}
});
test('condition outside the source program or mismatched header is rejected before replay',()=>{
 const f=fixture();assert.throws(()=>f.api.prepare({...f.env,spec:{offset:100,conditions:[{offset:500,size:36}]}}));
 f.original.writeInt16LE(-43,4);assert.throws(()=>f.api.prepare(f.env));
});
