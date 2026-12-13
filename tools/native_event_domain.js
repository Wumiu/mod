/* Reversible event-domain transaction. All entry points are game-thread only.
 * The caller supplies an audited finite event subtree and explicit actors.
 * World types not bound to this actor are absent from the private OIL bank.
 */
(function(root){
  'use strict';
  const CONTROL=[[0x58,4],[0x88,4],[0x98,4],[0xe0,4],[0x119,7],[0x140,12],
    [0x164,12],[0x1a6,1],[0x404,12],[0x414,8],[0x466,6],[0x470,16],[0x48c,8],[0x52c,8],[0x127c,8],[0x129c,8]];
  const LINKS=[[2,2],[0x14,4],[0x1c,4],[0x7e,1]];
  const DEFAULT_LIMITS={members:128,actors:128,depth:144};
  function normalizeLimits(value){
    const limits={...DEFAULT_LIMITS,...(value||{})};
    if(!Number.isInteger(limits.members)||limits.members<1||limits.members>1024)
      throw new Error('event domain member limit exceeds audited bound');
    if(!Number.isInteger(limits.actors)||limits.actors<1||limits.actors>256)
      throw new Error('event domain actor limit exceeds audited bound');
    if(!Number.isInteger(limits.depth)||limits.depth<16||limits.depth>1024)
      throw new Error('event domain stack depth exceeds audited bound');
    return limits;
  }
  const api={CONTROL,DEFAULT_LIMITS,normalizeLimits,create(env){
    const {rh,frame,program,programLength,groups,members,rootOffset,invoke,isCurrent,inTable}=env;
    const count=rh.add(0x54).readU32(),bank=rh.add(0x58).readPointer(),limits=normalizeLimits(env.limits);
    if(count<1||count>4096||programLength<16||programLength>16*1024*1024||members.length<1||members.length>limits.members)
      throw new Error('event domain exceeds audited bounds');
    const allowed=new Set(members),shadow=Memory.alloc(programLength),oils=Memory.alloc((count+1)*0x92);
    const orList=Memory.alloc((count+1)*128*4),stackCells=Memory.alloc(limits.depth*12),stack=Memory.alloc(12),list=Memory.alloc(16);
    shadow.writeByteArray(program.readByteArray(programLength));stackCells.writeByteArray(new Uint8Array(limits.depth*12));
    stack.writePointer(stackCells);stack.add(4).writePointer(stackCells);stack.add(8).writePointer(stackCells.add(limits.depth*12));
    let rootGroup=null;
    for(const g of groups){
      if(!Number.isInteger(g.offset)||g.offset<0||g.offset+16>programLength)throw new Error('invalid event domain group');
      const flags=shadow.add(g.offset+4),value=g.flags===undefined?flags.readU16():g.flags;
      if(!Number.isInteger(value)||value<0||value>65535)throw new Error('invalid audited event flags');
      if(!allowed.has(g.offset))flags.writeU16(value|0x4000);
      else if(value&0x1e)throw new Error('event domain requires unsupported iteration/timer state');
      else flags.writeU16(value&~0x4000);
      if(g.offset===rootOffset)rootGroup=g;
    }
    if(!rootGroup||!allowed.has(rootOffset))throw new Error('missing private event root');
    list.writeS32(rootOffset);list.add(4).writeS32(rootOffset+16);list.add(8).writeS32(-1);list.add(12).writeS32(-1);
    const index=new Map();for(let i=0;i<count;i++){
      const oi=bank.add(i*0x92).readU16();if(index.has(oi))throw new Error('duplicate native OIL type');index.set(oi,i);
    }
    let active=false,thread=null,runs=0,adopted=0,lastRestored=true;
    function numeric(p){const tag=p.readU32();return tag===0||(tag===2&&Number.isFinite(p.add(8).readDouble()));}
    function nativeRecord(p){return {p,num:p.readS16(),oi:p.add(0x12).readU16(),creation_id:p.add(0x1a).readU16(),queued:false};}
    function identities(){
      const table=rh.add(0x1278).readPointer(),capacity=rh.add(0x40).readU32(),out=new Map();
      if(capacity>32768)throw new Error('event domain object table exceeds bound');
      for(let n=0;n<capacity;n++){const p=table.add(n*8).readPointer();if(!p.isNull())out.set(n,p.toString()+':'+p.add(0x1a).readU16());}
      return out;
    }
    function discover(before){
      const table=rh.add(0x1278).readPointer(),capacity=rh.add(0x40).readU32(),out=[];
      if(capacity>32768)throw new Error('event domain object table grew beyond bound');
      for(let n=0;n<capacity;n++){
        const p=table.add(n*8).readPointer();if(p.isNull())continue;
        if(before.get(n)!==p.toString()+':'+p.add(0x1a).readU16())out.push(nativeRecord(p));
      }
      return out;
    }
    function adopt(record){
      const n=index.get(record.oi);if(n===undefined||!inTable(record))throw new Error('unavailable event-domain creation');
      const oil=bank.add(n*0x92),virtual=oils.add(n*0x92),p=record.p;
      if(!p.add(0x1c).readPointer().equals(virtual))throw new Error('event creation escaped the private OIL bank');
      const slot=oil.add(6).readS16(),table=rh.add(0x1278).readPointer();
      let first=null;
      if(slot>=0){
        first=nativeRecord(table.add(slot*8).readPointer());
        if(!inTable(first)||first.oi!==record.oi||!first.p.add(0x1c).readPointer().equals(oil))
          throw new Error('original creation chain changed during event replay');
      }else if(oil.add(0x10).readS32()!==0)throw new Error('original empty creation chain has a nonzero count');
      p.add(0x1c).writePointer(oil);p.add(0x14).writeS16(first?first.p.add(0x14).readS16():(n|0x8000)-65536);
      p.add(0x16).writeS16(first?slot:-32768);p.add(2).writeS16(-32768);
      if(first)first.p.add(0x14).writeS16(record.num);
      oil.add(6).writeS16(record.num);oil.add(0x10).writeS32(oil.add(0x10).readS32()+1);
      oil.add(2).writeS16(-32768);oil.add(0x28).writeS32(-1);oil.add(0x2c).writeS32(0);
      if(oil.add(0x44).readU16()===0xffff)oil.add(0x44).writeU16(virtual.add(0x44).readU16());
      adopted++;
    }
    function finishStack(){
      if(!stack.readPointer().equals(stackCells)||!stack.add(8).readPointer().equals(stackCells.add(limits.depth*12)))
        throw new Error('private parent-selection stack exceeded its preallocated capacity');
      let end=stack.add(4).readPointer();
      if(end.compare(stackCells)<0||end.compare(stackCells.add(limits.depth*12))>0||end.sub(stackCells).toUInt32()%12)
        throw new Error('invalid private parent-selection stack');
      while(!end.equals(stackCells)){
        if(!env.destroyScope)throw new Error('unbalanced private parent-selection stack');
        end=end.sub(12);env.destroyScope(end);stack.add(4).writePointer(end);
      }
    }
    return {memory:{shadow,oils,orList,stackCells,stack,list},
      bindThread(){thread=Process.getCurrentThreadId();},
      run(bindings,globals=[]){
        if(active||thread!==Process.getCurrentThreadId()||!isCurrent()||!rh.add(0x1c).readPointer().equals(frame)||
            !rh.add(0x58).readPointer().equals(bank)||!rh.add(0x88).readPointer().equals(program)||
            !rh.add(0xe0).readPointer().isNull()||rh.add(0x11a).readU8()!==0||rh.add(0x52c).readS32()!==0)
          throw new Error('native event replay requires an idle, current game-thread boundary');
        const seenSlots=new Set(),objects=[],controls=CONTROL.map(([offset,size])=>({offset,raw:rh.add(offset).readByteArray(size)}));
        const before=identities(),globalBackups=[];let created=[],error=null;
        oils.writeByteArray(bank.readByteArray(count*0x92));oils.add(count*0x92).writeU16(0xffff);
        for(let i=0;i<count;i++){
          const o=oils.add(i*0x92);o.add(2).writeS16(-32768);o.add(6).writeS16(-32768);o.add(0x10).writeS32(0);
          o.add(0x28).writeS32(-1);o.add(0x2c).writeS32(0);o.add(0x8a).writeS32(-1);
        }
        for(const [oi,records]of bindings){
          const n=index.get(oi);if(n===undefined||!Array.isArray(records)||records.length>limits.actors)throw new Error('invalid private OIL binding');
          const oil=oils.add(n*0x92);
          for(let j=0;j<records.length;j++){
            const r=records[j];if(r.oi!==oi||!inTable(r)||r.queued||seenSlots.has(r.num))throw new Error('private event actor identity changed');
            seenSlots.add(r.num);objects.push({r,links:LINKS.map(([offset,size])=>({offset,raw:r.p.add(offset).readByteArray(size)}))});
          }
        }
        const globalTargets=new Set();
        for(const g of globals){
          if(g.target.equals(g.privateValue)||globalTargets.has(g.target.toString()))throw new Error('aliased numeric actor globals');
          globalTargets.add(g.target.toString());
          if(!numeric(g.target)||!numeric(g.privateValue))throw new Error('owned/string/nonfinite global cannot enter a numeric actor domain');
          globalBackups.push({g,raw:g.target.readByteArray(16)});
        }
        active=true;lastRestored=false;
        try{
          for(const [oi,records]of bindings){
            const n=index.get(oi),oil=oils.add(n*0x92);
            records.forEach((r,j)=>{
              r.p.add(0x1c).writePointer(oil);r.p.add(0x14).writeS16(j?records[j-1].num:(n|0x8000)-65536);
              r.p.add(0x16).writeS16(j+1<records.length?records[j+1].num:-32768);r.p.add(2).writeS16(-32768);r.p.add(0x7e).writeU8(0);
            });
            oil.add(6).writeS16(records.length?records[0].num:-32768);oil.add(0x10).writeS32(records.length);
          }
          for(const b of globalBackups)b.g.target.writeByteArray(b.g.privateValue.readByteArray(16));
          rh.add(0x58).writePointer(oils);rh.add(0x88).writePointer(shadow);rh.add(0x127c).writePointer(orList);
          rh.add(0x1280).writePointer(NULL);rh.add(0x129c).writePointer(stack);rh.add(0x12a0).writePointer(NULL);
          if(env.loops)env.loops.begin();
          invoke(list);runs++;
        }catch(caught){error=caught;}
        finally{
          try{if(env.loops)env.loops.end();}catch(caught){error=error||caught;}
          try{finishStack();}catch(caught){error=error||caught;}
          try{created=discover(before);}catch(caught){error=error||caught;}
          if(!error)for(const b of globalBackups){
            if(!numeric(b.g.target)){error=new Error('event domain produced an owned/string/nonfinite global');break;}
          }
          if(!error)for(const b of globalBackups)b.g.privateValue.writeByteArray(b.g.target.readByteArray(16));
          for(const b of globalBackups)b.g.target.writeByteArray(b.raw);
          for(const {r,links}of objects){
            if(!inTable(r)){error=error||new Error('private bound actor was destroyed during constructor replay');continue;}
            for(const b of links)r.p.add(b.offset).writeByteArray(b.raw);
          }
          for(const b of controls)rh.add(b.offset).writeByteArray(b.raw);
          active=false;lastRestored=true;
          try{for(const record of created)adopt(record);}catch(caught){lastRestored=false;error=error||caught;}
        }
        if(error){error.created=created;throw error;}
        return created;
      },
      summary(){return {runs,adopted,restored:lastRestored,active,limits};}
    };
  }};
  root.NativeEventDomain=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
