/* Original UTF-16 copying/reallocation instructions with helper-owned storage. */
const allocated=new Map(),retained=[],p=Memory.alloc(0x2fc);p.writeByteArray(new Uint8Array(0x2fc));
p.add(4).writeU32(0x2fc);p.add(0x18).writeS16(3);p.add(0x2e4).writeU32(0x12345678);
let allocations=0,resizes=0,redraws=0,allocationFailure=false;
const allocate=new NativeCallback(size=>{
  if(allocationFailure)return NULL;
  const buffer=Memory.alloc(size);retained.push(buffer);allocated.set(buffer.toString(),size);allocations++;return buffer;
},'pointer',['uint'],'mscdecl');
const resize=new NativeCallback((old,size)=>{
  if(allocationFailure)return NULL;
  if(!allocated.has(old.toString()))throw new Error('native text attempted to resize a foreign buffer');
  const buffer=Memory.alloc(size);retained.push(buffer);buffer.writeByteArray(old.readByteArray(Math.min(size,allocated.get(old.toString()))));
  allocated.delete(old.toString());allocated.set(buffer.toString(),size);resizes++;return buffer;
},'pointer',['pointer','uint'],'mscdecl');
const setter=NativeEventCapsule.create(STRING_CAPSULE,{allocate,resize});
const redraw=new NativeCallback(which=>{if(!which.equals(p))throw new Error('text redraw escaped its instance');redraws++;},'void',['pointer'],'stdcall');
p.add(0x8c).writePointer(redraw);
const game={base:{add(rva){if(rva!==0x3f950)throw new Error('unapproved string function');return setter.memory;}}};
const presentation=NativeStringPresentation.create({game,inTable:r=>r.p.equals(p)&&r.num===2&&r.creation_id===17,position(which,x,y){
  if(!which.equals(p))throw new Error('text position escaped its instance');p.add(0x4c).writeS32(x);p.add(0x54).writeS32(y);
}});
const record={p,num:2,creation_id:17,hidden:true,queued:false},base={kind:'string',x:100,y:200,width:256,height:32,box_width:256,box_height:32,color:0xfedcba};
let stringCases=0;
for(let i=0;i<1000;i++){
  const text=['紫焰栗','Two players','二号🙂','x'.repeat(900),''][i%5],model={...base,text};presentation.apply(record,model);
  if(presentation.read(p).text!==text||p.add(0x2e4).readU32()!==0x12345678||p.add(0x2a8).readS32()!==-1||
      !allocated.has(p.add(0x2dc).readPointer().toString())||p.add(0x2e8).readU32()!==base.color)
    throw new Error('original String buffer did not preserve portable text/color/local font');stringCases++;
}
const redrawsBefore=redraws;presentation.apply(record,{...base,text:''});if(redraws!==redrawsBefore)throw new Error('unchanged String redrew');stringCases++;
for(const text of ['a\0b','x'.repeat(1025)]){
  const before=Array.from(new Uint8Array(p.readByteArray(0x2fc)));
  try{presentation.apply(record,{...base,text});throw new Error('invalid text accepted');}
  catch(error){if(String(error).includes('accepted'))throw error;}
  same(Array.from(new Uint8Array(p.readByteArray(0x2fc))),before);stringCases++;
}
allocationFailure=true;
try{presentation.apply(record,{...base,text:'a longer replacement that requires reallocation'});throw new Error('allocation failure ignored');}
catch(error){if(!String(error).includes('allocation/copy failed'))throw error;}
if(presentation.read(p).text!=='')throw new Error('failed realloc corrupted the existing text');stringCases++;
presentation.forget(record);if(presentation.summary().tracked!==0)throw new Error('String identity cache leaked');stringCases++;
for(const change of [{hidden:false},{queued:true},{creation_id:99}]){
  const before=Array.from(new Uint8Array(p.readByteArray(0x2fc)));
  try{presentation.apply({...record,...change},{...base,text:'another role'});throw new Error('foreign String accepted');}
  catch(error){if(!String(error).includes('live private'))throw error;}
  same(Array.from(new Uint8Array(p.readByteArray(0x2fc))),before);stringCases++;
}
send({kind:'string_presentation_verified',cases:stringCases,allocations,resizes,redraws,copied_owned_buffer_setter:true,
  unicode_and_reallocation:true,allocation_failure_preserves_original_buffer:true,local_font_unchanged:true,
  game_process_attached:false,game_launched:false,external_native_game_calls:0,summary:presentation.summary()});
