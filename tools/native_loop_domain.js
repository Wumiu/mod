/* Private fast-loop records and compiled-name cache for a finite audited actor
 * program. Source strings and lists of relative event offsets stay read-only.
 * Every action in the enabled program must have a static, declared loop name.
 */
(function(root){
  'use strict';
  root.NativeLoopDomain={create({rh,names}){
    if(!Array.isArray(names)||!names.length||names.length>128||new Set(names).size!==names.length||
        names.some(n=>typeof n!=='string'||!n.length||n.length>128))throw new Error('invalid private loop names');
    const source=rh.add(0x48c).readPointer(),sourceCount=rh.add(0x490).readU32(),sourceCache=rh.add(0x466).readPointer();
    if(sourceCount>4096||(sourceCount&&source.isNull())||sourceCache.isNull())throw new Error('unsupported original fast-loop storage');
    const count=sourceCache.readU32(),capacity=sourceCache.add(4).readU32(),data=sourceCache.add(8).readPointer();
    if(count>4096||capacity<count||capacity>8192||(count&&data.isNull()))throw new Error('invalid compiled loop-name cache');
    const key=n=>n.toLowerCase(),registered=new Map(),keep=[];
    function string(p){
      if(p.isNull())throw new Error('null original loop name');
      // A bounded character scan avoids assuming a whole 258-byte readable page.
      let out='';for(let n=0;n<=128;n++){const c=p.add(n*2).readU16();if(!c)return out;out+=String.fromCharCode(c);}
      throw new Error('original loop name exceeds bound');
    }
    for(let i=0;i<sourceCount;i++){
      const name=string(source.add(i*10).readPointer()),k=key(name);
      if(registered.has(k))throw new Error('duplicate original registered loop name');registered.set(k,i);
    }
    let total=sourceCount;
    for(const name of names)if(!registered.has(key(name)))registered.set(key(name),total++);
    if(total>4096)throw new Error('private loop registration exceeds bound');
    const records=Memory.alloc(Math.max(10,total*10));records.writeByteArray(new Uint8Array(Math.max(10,total*10)));
    if(sourceCount)records.writeByteArray(source.readByteArray(sourceCount*10));
    for(let i=0;i<total;i++){records.add(i*10+4).writeU16(0);records.add(i*10+6).writeS32(0);}
    for(const name of names){
      const i=registered.get(key(name));if(i<sourceCount)continue;
      const text=Memory.allocUtf16String(name);keep.push(text);records.add(i*10).writePointer(text);
    }
    const cache=Memory.alloc(12),pointers=Memory.alloc(Math.max(4,count*4)),items=Memory.alloc(Math.max(24,count*24));
    cache.writeU32(count);cache.add(4).writeU32(count);cache.add(8).writePointer(pointers);
    const seen=new Map();
    for(let i=0;i<count;i++){
      const original=data.add(i*4).readPointer(),copy=items.add(i*24);
      if(original.isNull())throw new Error('null compiled loop cache entry');copy.writeByteArray(original.readByteArray(24));
      const name=string(copy.add(12).readPointer()),k=key(name);
      if(seen.has(k))throw new Error('ambiguous compiled loop-name cache');seen.set(k,i);
      const index=registered.get(k);
      // A pre-registered static name prevents the native handler from trying
      // to grow or free our Frida-owned record array through its C allocator.
      if(index!==undefined)copy.add(20).writeS32(index);
      pointers.add(i*4).writePointer(copy);
    }
    for(const name of names)if(!seen.has(key(name)))throw new Error('audited loop is absent from compiled-name cache: '+name);
    let active=false,backup=null,runs=0;
    return {memory:{records,cache,pointers,items,keep},
      begin(){
        if(active||!rh.add(0x48c).readPointer().equals(source)||rh.add(0x490).readU32()!==sourceCount||
            !rh.add(0x466).readPointer().equals(sourceCache)||sourceCache.readU32()!==count||
            !sourceCache.add(8).readPointer().equals(data))throw new Error('original loop storage changed or private loop scope reentered');
        backup={name:rh.add(0x40c).readPointer(),mode:rh.add(0x46a).readU16()};active=true;
        rh.add(0x48c).writePointer(records);rh.add(0x490).writeU32(total);rh.add(0x466).writePointer(cache);
      },
      end(){
        if(!active)return;
        const escaped=!rh.add(0x48c).readPointer().equals(records)||rh.add(0x490).readU32()!==total||
          !rh.add(0x466).readPointer().equals(cache);
        rh.add(0x48c).writePointer(source);rh.add(0x490).writeU32(sourceCount);rh.add(0x466).writePointer(sourceCache);
        rh.add(0x46a).writeU16(backup.mode);rh.add(0x40c).writePointer(backup.name);active=false;runs++;
        if(escaped)throw new Error('private fast-loop storage was unexpectedly replaced');
      },summary(){return {runs,active,registered:total,declared:names.length};}};
  }};
})(globalThis);
