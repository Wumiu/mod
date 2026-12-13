/* Development fixture only. No game lookup, game function or disk operation. */
(function(root){
  'use strict';
  root.NativeEventCapsule={create(config,bindings){
    if(Process.arch!=='ia32'||Process.pointerSize!==4)throw new Error('interpreter fixture requires x86');
    if(config.length!==config.bytes.length||config.length>4096)throw new Error('invalid interpreter fixture size');
    const memory=Memory.alloc(Process.pageSize);Memory.protect(memory,Process.pageSize,'rwx');
    memory.writeByteArray(config.bytes);const used=new Set();
    for(const p of config.patches){
      if(!Number.isInteger(p.offset)||p.offset<0||p.offset+4>config.length||!bindings[p.key])
        throw new Error('invalid interpreter fixture binding');
      for(let i=0;i<4;i++){if(used.has(p.offset+i))throw new Error('overlapping interpreter fixture patches');used.add(p.offset+i);}
      const address=bindings[p.key];
      if(p.kind==='absolute')memory.add(p.offset).writePointer(address);
      else if(p.kind==='relative')memory.add(p.offset).writeU32(address.sub(memory.add(p.offset+4)).toUInt32());
      else throw new Error('unapproved interpreter fixture relocation');
    }
    if(config.abi!==undefined&&!['fastcall','mscdecl'].includes(config.abi))throw new Error('unapproved capsule ABI');
    const args=config.arguments||['pointer'];
    if(!Array.isArray(args)||args.length<1||args.length>2||args.some(a=>a!=='pointer'))throw new Error('unapproved capsule arguments');
    return {memory,run:new NativeFunction(memory,'void',args,{abi:config.abi||'fastcall',traps:'none'})};
  }};
})(globalThis);
