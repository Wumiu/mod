/* Copied native fast-loop handler; all expression/condition/action callbacks and
 * every runtime structure belong to our hidden system helper, never the game.
 */
{
  const loopRh=Memory.alloc(0x1300),loopCurrent=Memory.alloc(4),loopProgram=Memory.alloc(1024),loopFrame=Memory.alloc(0x80);
  loopRh.writeByteArray(new Uint8Array(0x1300));loopFrame.writeByteArray(new Uint8Array(0x80));
  loopProgram.writeByteArray(new Uint8Array(1024));loopCurrent.writePointer(loopRh);loopRh.add(0x88).writePointer(loopProgram);
  loopRh.add(0x60).writePointer(loopFrame);loopFrame.add(0x40).writeU32(16);loopRh.add(0x7c).writePointer(loopProgram);
  const outerName=Memory.allocUtf16String('x移動'),innerName=Memory.allocUtf16String('壁戻し上2');
  const oldName=Memory.allocUtf16String('host-active-loop'),sourceRecords=Memory.alloc(10),cacheHeader=Memory.alloc(12);
  sourceRecords.writePointer(outerName);sourceRecords.add(4).writeU16(1);sourceRecords.add(6).writeS32(31);
  const cachePointers=Memory.alloc(8),cacheItems=Memory.alloc(48),outerList=Memory.alloc(16),innerList=Memory.alloc(16);
  cacheItems.writeByteArray(new Uint8Array(48));cacheHeader.writeU32(2);cacheHeader.add(4).writeU32(2);cacheHeader.add(8).writePointer(cachePointers);
  for(const [i,name,list,offset]of [[0,outerName,outerList,0],[1,innerName,innerList,256]]){
    list.writeS32(offset);list.add(4).writeS32(offset+16);list.add(8).writeS32(-1);list.add(12).writeS32(-1);
    const item=cacheItems.add(i*24);item.writePointer(list);item.add(12).writePointer(name);item.add(20).writeS32(i? -1:0);
    cachePointers.add(i*4).writePointer(item);
    const g=loopProgram.add(offset);g.add(3).writeU8(1);
    const first=g.add(16);first.writeU16(16);first.add(4).writeS16(-1);
    const second=g.add(32);second.writeU16(20);second.add(2).writeS16(0);second.add(4).writeS16(-1);second.add(16).writeS32(1);
    const action=g.add(52);action.writeU16(18);action.add(4).writeS16(1);action.add(14).writeS32(i);
  }
  loopRh.add(0x48c).writePointer(sourceRecords);loopRh.add(0x490).writeU32(1);loopRh.add(0x466).writePointer(cacheHeader);
  loopRh.add(0x40c).writePointer(oldName);loopRh.add(0x144).writeU32(12345);loopRh.add(0xe0).writeU32(23456);
  const aOuter=Memory.alloc(64),aInner=Memory.alloc(64),cv=Memory.alloc(16),allocations=[cv];
  for(const [a,i]of [[aOuter,0],[aInner,1]]){a.writeByteArray(new Uint8Array(64));a.add(14).writeU16(8);a.add(18).writeU16(i+1);}
  const counts=new Map([[aOuter.toString(),3],[aInner.toString(),2]]);
  let flushes=0,registrations=0,conditionPass=true,nested=false,stopAfter=Infinity,outerHits=0,innerHits=0,triggers=0;
  function loopRecord(name){
    const records=loopRh.add(0x48c).readPointer(),count=loopRh.add(0x490).readU32();
    for(let i=0;i<count;i++){const p=records.add(i*10);if(p.readPointer().readUtf16String()===name)return p;}
    throw new Error('fixture loop was not pre-registered');
  }
  const flush=new NativeCallback(()=>{flushes++;},'void',['pointer'],'fastcall');
  const evaluate=new NativeCallback(()=>{
    const expression=loopRh.add(0x530).readPointer();let action=null;
    for(const a of [aOuter,aInner])if(expression.equals(a.add(20))||expression.equals(a.add(28)))action=a;
    if(!action)throw new Error('unapproved fixture loop expression');
    cv.writeByteArray(new Uint8Array(16));
    if(expression.equals(action.add(20))){cv.writeU32(1);cv.add(8).writePointer(action.equals(aOuter)?outerName:innerName);}
    else cv.add(8).writeS32(counts.get(action.toString()));
    return cv;
  },'pointer',['pointer'],'fastcall');
  const compare=new NativeCallback((a,b)=>a.readUtf16String().toLowerCase()===b.readUtf16String().toLowerCase()?0:1,
    'int',['pointer','pointer'],'mscdecl');
  const registered=new NativeCallback(name=>{registrations++;return loopRecord(name.readUtf16String());},'pointer',['pointer','pointer'],'fastcall');
  const condition=new NativeCallback(()=>conditionPass?1:0,'int',['pointer'],'mscdecl');
  let fastLoop=null;
  function hit(inner){
    if(inner){innerHits++;return;}
    outerHits++;if(nested)fastLoop.run(aInner);
    if(outerHits>=stopAfter){const p=loopRecord('x移動');p.add(4).writeU16(p.add(4).readU16()|1);}
  }
  const action=new NativeCallback(e=>hit(e.add(14).readS32()===1),'void',['pointer'],'fastcall');
  const trigger=new NativeCallback((list,skip)=>{
    if(!list.equals(loopProgram.add(16))||skip!==1)throw new Error('unexpected fallback event dispatch');
    triggers++;if(conditionPass)hit(loopRh.add(0x40c).readPointer().readUtf16String()==='壁戻し上2');
  },'void',['pointer','int'],'fastcall');
  const conditions=Memory.alloc(32);for(let i=0;i<8;i++)conditions.add(i*4).writePointer(condition);
  fastLoop=NativeEventCapsule.create(LOOP_CAPSULE,{current:loopCurrent,conditions:conditions.add(4),flush,
    evaluate,compare,registered_loop:registered,actions:action,trigger});
  const loops=NativeLoopDomain.create({rh:loopRh,names:['x移動','壁戻し上2']});let loopCases=0;
  const oldRecords=Array.from(new Uint8Array(sourceRecords.readByteArray(10))),oldCache=Array.from(new Uint8Array(cacheItems.readByteArray(48)));
  function execute(mode,count,{nest=false,stop=Infinity,pass=true}={}){
    loopRh.add(0x46a).writeU16(mode);loopRh.add(0x11a).writeU8(0);outerHits=0;innerHits=0;triggers=0;
    nested=nest;stopAfter=stop;conditionPass=pass;counts.set(aOuter.toString(),count);
    const control=loopRh.add(0x404).readByteArray(12);loops.begin();
    try{fastLoop.run(aOuter);}
    finally{loops.end();loopRh.add(0x404).writeByteArray(control);}
    same(Array.from(new Uint8Array(sourceRecords.readByteArray(10))),oldRecords);
    same(Array.from(new Uint8Array(cacheItems.readByteArray(48))),oldCache);
    if(!loopRh.add(0x48c).readPointer().equals(sourceRecords)||loopRh.add(0x490).readU32()!==1||
        !loopRh.add(0x466).readPointer().equals(cacheHeader)||!loopRh.add(0x40c).readPointer().equals(oldName))
      throw new Error('private loop storage did not restore');
    loopCases++;return {outerHits,innerHits};
  }
  for(let i=0;i<100;i++)for(const mode of [0,1]){
    same(execute(mode,3),{outerHits:3,innerHits:0});
    same(execute(mode,3,{nest:true}),{outerHits:3,innerHits:6});
    same(execute(mode,100,{stop:4}),{outerHits:4,innerHits:0});
    same(execute(mode,-1,{stop:5}),{outerHits:5,innerHits:0});
    same(execute(mode,0),{outerHits:0,innerHits:0});
    same(execute(mode,3,{pass:false}),{outerHits:0,innerHits:0});
  }
  loops.begin();try{loops.begin();throw new Error('private loops reentered');}
  catch(error){if(!String(error).includes('reentered'))throw error;}finally{loops.end();}loopCases++;
  sourceRecords.add(6).writeS32(88);loops.begin();loops.end();
  if(sourceRecords.add(6).readS32()!==88)throw new Error('private loop cleanup overwrote newer host state');loopCases++;
  send({kind:'loop_domain_verified',cases:loopCases,flushes,registrations,optimized_and_fallback:true,
    nested_and_stop:true,missing_native_registration_preseeded:true,original_indices_and_cache_unchanged:true,
    game_process_attached:false,game_launched:false,external_native_game_calls:0,summary:loops.summary()});
}
