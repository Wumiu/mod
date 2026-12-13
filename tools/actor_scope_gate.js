(function(root) {
  'use strict';
  root.NativeActorGate = {create({game,rh,frame,program,groups,rootOi,inTable,families=[]}) {
    if (Process.arch!=='ia32'||Process.pointerSize!==4)throw new Error('actor gate requires the pinned x86 build');
    const bank=rh.add(0x58).readPointer(),bankCount=rh.add(0x54).readU32(),familyGroups=new Map(groups.map(offset=>[offset,rootOi]));
    if(bankCount<1||bankCount>4096||!Array.isArray(families)||families.length>15)throw new Error('invalid actor family bank');
    for(const family of families){
      if(!family||!Number.isInteger(family.oi)||family.oi<0||family.oi>=32768||!Array.isArray(family.groups))throw new Error('invalid actor family');
      for(const offset of family.groups){
        if(familyGroups.has(offset)&&familyGroups.get(offset)!==family.oi)throw new Error('ambiguous actor event family');
        familyGroups.set(offset,family.oi);
      }
    }
    if(familyGroups.size>65536)throw new Error('actor event-family bound exceeded');
    const rootTypes=new Set(familyGroups.values()),oils=new Map();
    for(let i=0;i<bankCount;i++){const oil=bank.add(i*0x92),oi=oil.readU16();if(rootTypes.has(oi)){if(oils.has(oi))throw new Error('duplicate actor family OIL');oils.set(oi,oil);}}
    if(oils.size!==rootTypes.size)throw new Error('missing actor family OIL');
    const state=Memory.alloc(148), groupData=Memory.alloc(Math.max(familyGroups.size*12,12));
    const bindings=Memory.alloc(16*16), roots=Memory.alloc(16*4);
    state.writeByteArray(new Uint8Array(148));
    let groupIndex=0;for(const [offset,oi]of familyGroups){
      if(!Number.isInteger(offset)||offset<0||offset>16*1024*1024)throw new Error('invalid actor event offset');
      const row=groupData.add(groupIndex++*12);row.writeU32(offset);row.add(4).writeU32(oi);row.add(8).writePointer(oils.get(oi));
    }
    const put=(word,value)=>state.add(word*4).writeU32(value);
    put(1,rh.toUInt32());put(2,frame.toUInt32());put(3,game.base.add(0x9e5dc).toUInt32());
    put(4,program);put(6,rootOi);put(7,familyGroups.size);put(8,groupData.toUInt32());
    put(10,bindings.toUInt32());put(12,roots.toUInt32());
    const module=new CModule(ACTOR_SCOPE_GATE_SOURCE,{gate:state},{toolchain:'internal'});
    if(new NativeFunction(module.gate_size,'uint',[],{abi:'mscdecl',traps:'none'})()!==148)
      throw new Error('unexpected native gate layout');
    const hooks=[
      Interceptor.attach(game.base.add(0x379b0),{onEnter:module.expression_enter,onLeave:module.actor_leave}),
      Interceptor.attach(game.base.add(0x37c90),{onEnter:module.action_enter,onLeave:module.actor_leave})];
    return {
      // C stores raw addresses; retain every allocation and the compiled module
      // explicitly until all listeners have detached and this script unloads.
      module, memory:{state,groupData,bindings,roots},
      update(actors,projectiles,rootOil) {
        if(state.add(31*4).readU32())throw new Error('cannot update actor gate during a damage transaction');
        put(0,0);
        const activeActors=[...actors.values()].filter(r=>inTable(r)&&r.hidden&&!r.queued);
        const activeRoots=projectiles.filter(r=>rootTypes.has(r.oi)&&inTable(r)&&!r.queued);
        if(activeActors.length>16||activeRoots.length>16)throw new Error('native gate actor/root bound exceeded');
        activeActors.forEach((r,i)=>{
          const p=bindings.add(i*16);p.writeU32(r.oi);p.add(4).writeU32(r.num);
          p.add(8).writeU32(r.creation_id);p.add(12).writeU32(r.p.toUInt32());
        });
        activeRoots.forEach((r,i)=>roots.add(i*4).writeU32((r.creation_id*65536+r.num)>>>0));
        put(5,rootOil.toUInt32());put(9,activeActors.length);put(11,activeRoots.length);
        put(17,Process.getCurrentThreadId());put(0,1);
      },
      disable(){put(0,0);},
      beginIncoming(source){
        if(!state.readU32()||state.add(31*4).readU32()||!inTable(source)||
            state.add(17*4).readU32()!==Process.getCurrentThreadId())throw new Error('invalid incoming damage scope');
        const oil=source.p.add(0x1c).readPointer();
        if(!Array.from({length:8},(_,i)=>oil.add(0x4a+i*2).readS16()).includes(31))
          throw new Error('incoming damage source lacks native qualifier 31');
        put(32,source.p.toUInt32());put(33,source.num);put(34,source.creation_id);put(35,source.oi);put(31,1);
      },
      endIncoming(){put(31,0);},
      stats(){return {expressionRoutes:state.add(13*4).readU32(),actionRoutes:state.add(14*4).readU32(),
        expressionCalls:state.add(15*4).readU32(),actionCalls:state.add(16*4).readU32(),
        expectedThread:state.add(17*4).readU32(),lastThread:state.add(18*4).readU32(),
        rejected:Array.from({length:12},(_,i)=>state.add((19+i)*4).readU32()),
        incomingSourceRoutes:state.add(36*4).readU32()};},
      stop(){put(0,0);for(const hook of hooks)hook.detach();void module;}
    };
  }};
})(globalThis);
