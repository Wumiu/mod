/* Build-295 ABI for the scoped collision entry at RVA 0x34f50.
 *
 * The engine calls this function with two float arguments in XMM registers that
 * Frida's NativeFunction marshaller cannot produce:
 *
 *   ECX  = headerObject* body
 *   EDX  = int   image        (body + 0xDC, rcImage)
 *   XMM2 = float angle        (body + 0xE8, rcAngle)   <- implicit register arg
 *   XMM3 = float scaleX       (body + 0xE0, rcScaleX)  <- implicit register arg
 *   [esp+0x04] = float scaleY (body + 0xE4, rcScaleY)
 *   [esp+0x08] = int x          [esp+0x0C] = int y
 *   [esp+0x10] = int** outEnd (may be NULL)
 *   [esp+0x14] = short* typeList ({OI,OIL index} pairs, -1 terminated, NULL = all)
 *   caller cleans 0x14 bytes
 *
 * Evidence: FUN_00435460 call site 0x4358ec..0x435922 loads XMM0/XMM3/XMM2 from
 * +0xE4/+0xE0/+0xE8 immediately before `call 0x434f50`; inside 0x434f50 the
 * sequence at 0x43503f..0x43507c repacks XMM2/XMM3 and the scaleY stack slot
 * into the ten-argument mmfs2.dll Ordinal_72 sprite-mask test
 * (Modules/mmfs2.dll RVA 0x246b0, flags arg 0x20 = use the provided list).
 * Retained REA evidence: _dev/qoder/rea/collision-query-asm.json,
 * collision-caller-asm.json, collision-callers-2.json, mmfs2-ordinal72.json.
 *
 * Calling the entry without setting XMM2/XMM3 hands Ordinal_72 whatever floats
 * the interrupted code left in those registers. Ordinal_72 returns zero hits
 * when scaleX or scaleY is 0.0 (silently wrong terrain) and otherwise converts
 * the floats to integer offsets, so a stray large value produces a wild pointer
 * and an access violation at an address unrelated to any game object.
 *
 * The fix is a 17-byte tail jump in our own allocation: it loads the two floats
 * from two trailing arguments and jumps to the real entry, leaving ECX/EDX and
 * the five engine stack slots exactly where the marshaller placed them.
 * Encoding verified offline with capstone:
 * _dev/qoder/collision-abi-stub-verification.json.
 */
(function(root){
  'use strict';

  // body, image, scaleY bits, x, y, outEnd, typeList, angle bits, scaleX bits.
  // The three float arguments are declared 'uint' and passed as readU32() bit
  // patterns so the native entry receives exactly the bytes the engine would,
  // including NaN payloads; a 'float' declaration would re-encode the value.
  const SIGNATURE=['pointer','uint','uint','int','int','pointer','pointer','uint','uint'];
  const RESULT='int';
  const ABI={abi:'fastcall',traps:'none'};
  const ANGLE_OFFSET=0x18,SCALE_X_OFFSET=0x1c;
  const MODRM={0:0x44,2:0x54,3:0x5c};

  function movssXmmEsp(reg,disp){
    const modrm=MODRM[reg];
    if(modrm===undefined)throw new Error('stub encodes xmm0/xmm2/xmm3 loads only');
    if(!Number.isInteger(disp)||disp<0||disp>0x7f)throw new Error('stub displacement needs disp8');
    return [0xf3,0x0f,0x10,modrm,0x24,disp];
  }

  // jmp rel32 is relative to the first byte after the jump instruction.
  function tailJumpBytes(jmpAddress,target){
    const next=jmpAddress.add(5);
    const delta=target.sub(next).toInt32();
    if(!next.add(delta).equals(target))
      throw new Error('collision stub tail jump exceeds rel32 range');
    return [0xe9].concat(Array.from({length:4},(_,i)=>(delta>>>(8*i))&0xff));
  }

  function stubBytes(stubAddress,target){
    const loads=movssXmmEsp(2,ANGLE_OFFSET).concat(movssXmmEsp(3,SCALE_X_OFFSET));
    return loads.concat(tailJumpBytes(stubAddress.add(loads.length),target));
  }

  function probeBytes(disp){
    // Returns the bit pattern of the marshalled float at [esp+disp].
    return movssXmmEsp(0,disp).concat([0x66,0x0f,0x7e,0xc0,0xc3]);
  }

  function floatBits(value){
    const buffer=new ArrayBuffer(4);
    new DataView(buffer).setFloat32(0,value,true);
    return new DataView(buffer).getUint32(0,true);
  }

  function allocate(bytes){
    const memory=Memory.alloc(bytes.length);
    Memory.protect(memory,bytes.length,'rwx');
    memory.writeByteArray(bytes);
    return memory;
  }

  const api={
    SIGNATURE,RESULT,ABI,ANGLE_OFFSET,SCALE_X_OFFSET,
    movssXmmEsp,tailJumpBytes,stubBytes,probeBytes,floatBits,
    /* Build the callable entry. The stub allocation stays reachable from the
     * returned function so the marshaller never jumps into freed memory. */
    entry(target){
      if(typeof Memory==='undefined'||typeof NativeFunction==='undefined')
        throw new Error('collision ABI entry requires the Frida runtime');
      if(!target||target.isNull())throw new Error('collision entry address required');
      const stub=Memory.alloc(32);
      Memory.protect(stub,32,'rwx');
      const bytes=stubBytes(stub,target);
      stub.writeByteArray(bytes);
      const query=new NativeFunction(stub,RESULT,SIGNATURE,ABI);
      query.stub=stub;
      query.stubBytes=bytes;
      query.verify=api.verifyMarshalling;
      return query;
    },
    /* Prove the marshaller put the two floats where the stub reads them.
     * Runs entirely inside our own allocation; no game memory is touched. */
    verifyMarshalling(){
      if(typeof Memory==='undefined'||typeof NativeFunction==='undefined')
        throw new Error('collision ABI verification requires the Frida runtime');
      const results={};
      for(const [name,disp,sample] of [['angle',ANGLE_OFFSET,1.5],['scaleX',SCALE_X_OFFSET,-2.5]]){
        const probe=allocate(probeBytes(disp));
        const call=new NativeFunction(probe,'uint32',SIGNATURE,ABI);
        const expected=floatBits(sample);
        const angle=name==='angle'?expected:0,scaleX=name==='scaleX'?expected:0;
        const observed=call(NULL,0,0,0,0,NULL,NULL,angle,scaleX);
        results[name]={displacement:disp,expected,observed,matches:observed===expected,probe};
        if(observed!==expected)
          throw new Error('collision ABI marshalling mismatch for '+name+
            ': expected '+expected+' observed '+observed);
      }
      return results;
    }
  };

  root.NativeCollisionAbi=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
