/* Actual pinned numeric setter instructions, with a synthetic redraw callback.
 * No renderer, module, resource bank, native game action or save is loaded.
 */
const normalized=NativeEventCapsule.create(COUNTER_CAPSULES.normalize,{}),written=NativeEventCapsule.create(COUNTER_CAPSULES.set,{});
const p=Memory.alloc(0x2fc);p.writeByteArray(new Uint8Array(0x2fc));p.add(4).writeU32(0x2fc);p.add(0x18).writeS16(7);
p.add(0x2b8).writeS32(~0);
let redraws=0,positions=0;
const redraw=new NativeCallback(which=>{if(!which.equals(p))throw new Error('Counter redraw escaped its private instance');redraws++;},'void',['pointer'],'stdcall');
p.add(0x8c).writePointer(redraw);
const game={base:{add(rva){if(rva===0x13850)return normalized.memory;if(rva===0x138f0)return written.memory;throw new Error('unapproved fixture native function');}}};
const presentation=NativeCounterPresentation.create({game,inTable:r=>r.p.equals(p)&&r.num===1&&r.creation_id===10,position(which,x,y){
  if(!which.equals(p))throw new Error('Counter position escaped its private instance');p.add(0x4c).writeS32(x);p.add(0x54).writeS32(y);positions++;
}});
const record={p,num:1,creation_id:10,hidden:true,queued:false},base={kind:'counter',x:100,y:200,width:140,height:5,box_width:140,box_height:5,
  minimum:-100,maximum:2147483647,minimum_double:-100,maximum_double:1e11,color1:0xabcdef,color2:0x123456};
let counterCases=0;
for(let i=0;i<1000;i++){
  const value=[-20,0,37.5,1e10,311,500][i%6],model={...base,value};presentation.apply(record,model);
  if(presentation.read(p).value!==value||p.add(0x60).readS32()!==140||p.add(0x2c4).readS32()!==5||
      p.add(0x2e8).readU32()!==base.color1||p.add(0x2ec).readU32()!==base.color2)
    throw new Error('copied native Counter setter did not preserve numeric presentation');counterCases++;
}
const last=redraws;presentation.apply(record,{...base,value:1e10});presentation.apply(record,{...base,value:1e10});
if(redraws!==last)throw new Error('unchanged Counter caused repeated native redraw');counterCases++;
for(const change of [{value:NaN},{width:-1,value:1},{maximum_double:0,value:2}]){
  const before=Array.from(new Uint8Array(p.readByteArray(0x2fc)));
  try{presentation.apply(record,{...base,...change});throw new Error('invalid Counter accepted');}
  catch(error){if(String(error).includes('accepted'))throw error;}
  same(Array.from(new Uint8Array(p.readByteArray(0x2fc))),before);counterCases++;
}
presentation.forget(record);if(presentation.summary().tracked!==0)throw new Error('Counter identity cache leaked after removal');counterCases++;
for(const change of [{hidden:false},{queued:true},{creation_id:99}]){
  const before=Array.from(new Uint8Array(p.readByteArray(0x2fc)));
  try{presentation.apply({...record,...change},{...base,value:10});throw new Error('foreign Counter accepted');}
  catch(error){if(!String(error).includes('live private'))throw error;}
  same(Array.from(new Uint8Array(p.readByteArray(0x2fc))),before);counterCases++;
}
send({kind:'counter_presentation_verified',cases:counterCases,positions,redraws,copied_numeric_setters:true,
  integer_double_promotion:true,invalid_models_do_not_write:true,game_process_attached:false,game_launched:false,
  external_native_game_calls:0,summary:presentation.summary()});
