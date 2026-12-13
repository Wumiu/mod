const {test}=require('node:test'),assert=require('node:assert/strict');

// Minimal NativePointer shim: 64-bit two's complement like the real Frida type.
const MASK64=(1n<<64n)-1n;
class P{
  constructor(value){this.v=BigInt(value)&MASK64;}
  add(n){return new P(this.v+BigInt(n));}
  sub(o){return new P(this.v-(o instanceof P?o.v:BigInt(o)));}
  toInt32(){const low=this.v&0xffffffffn;return low>0x7fffffffn?Number(low-0x100000000n):Number(low);}
  equals(o){return this.v===(o instanceof P?o.v:BigInt(o)&MASK64);}
  isNull(){return this.v===0n;}
  toString(){return '0x'+this.v.toString(16);}
}
globalThis.ptr=(v)=>new P(v);

const abi=require('../tools/native_collision_abi.js');

test('stub loads the two implicit float arguments and tail-jumps to the native entry',()=>{
  // Same addresses as the offline capstone verification.
  const bytes=abi.stubBytes(ptr(0x1000),ptr(0x00984f50));
  assert.equal(Buffer.from(bytes).toString('hex'),'f30f10542418f30f105c241ce93f3f9800');
  assert.equal(bytes.length,17);
});

test('stub layout follows the nine-argument fastcall signature',()=>{
  assert.deepEqual(abi.SIGNATURE,
    ['pointer','uint','uint','int','int','pointer','pointer','uint','uint']);
  assert.equal(abi.SIGNATURE.length,9);
  // Stack slots: 3=scaleY(0x04) 4=x 5=y 6=out 7=list 8=angle(0x18) 9=scaleX(0x1c).
  assert.equal(abi.ANGLE_OFFSET,0x18);
  assert.equal(abi.SCALE_X_OFFSET,0x1c);
  assert.equal(abi.RESULT,'int');
  assert.equal(abi.ABI.abi,'fastcall');
});

test('marshalling probe reads the seventh argument and returns its bit pattern',()=>{
  assert.equal(Buffer.from(abi.probeBytes(0x18)).toString('hex'),'f30f10442418660f7ec0c3');
  assert.equal(abi.floatBits(1.5),0x3fc00000);
  assert.equal(abi.floatBits(-2.5),0xc0200000);
  assert.equal(abi.floatBits(1),0x3f800000);
  assert.equal(abi.floatBits(0),0);
});

test('a jump that cannot be encoded as rel32 is rejected instead of mis-encoded',()=>{
  assert.throws(()=>abi.tailJumpBytes(ptr(0x1000),ptr(0x90000000)),/rel32/);
  // Backward jumps inside the 32-bit user space stay encodable.
  const backward=abi.tailJumpBytes(ptr(0x70000000),ptr(0x00984f50));
  assert.equal(backward[0],0xe9);
});

test('displacement and register guards reject unsupported encodings',()=>{
  assert.throws(()=>abi.movssXmmEsp(1,0x18),/xmm0\/xmm2\/xmm3/);
  assert.throws(()=>abi.movssXmmEsp(2,0x180),/disp8/);
  assert.throws(()=>abi.movssXmmEsp(2,-1),/disp8/);
});

test('the Frida-only entry refuses to build without a runtime or a target',()=>{
  assert.throws(()=>abi.entry(ptr(0x434f50)),/Frida runtime/);
  assert.throws(()=>abi.verifyMarshalling(),/Frida runtime/);
});
