/* Sandbox-only test warp helper: applies Boss story globals, jumps to the
 * Boss gameplay resource via native GOLEVEL, or places the local player body
 * and visual sprite right outside the selected Boss arena door.
 */
'use strict';
const game=Process.getModuleByName('Blood root.exe'),rh=ptr(CONFIG.runheader),frame=ptr(CONFIG.frame);
const gotoFrame=new NativeFunction(game.base.add(0x3c560),'void',['pointer'],{abi:'mscdecl',traps:'none'});
const position=new NativeFunction(game.base.add(0x1adb0),'void',['pointer','int','int'],{abi:'fastcall',traps:'none'});
const action=Memory.alloc(34);
let applied=false;

function current(){
 return game.base.add(0x9e5dc).readPointer().equals(rh)&&rh.add(0x1c).readPointer().equals(frame);
}

function valid(p,row){
 if(!row||!p||p.isNull())return false;
 const table=rh.add(0x1278).readPointer(),cap=rh.add(0x40).readU32();
 return row.num>=0&&row.num<cap&&table.add(row.num*8).readPointer().equals(p)&&
  p.readS16()===row.num&&p.add(0x1a).readU16()===row.creation_id&&
  p.add(0x12).readU16()===row.oi&&p.add(8).readPointer().equals(rh)&&!(p.add(0x7c).readU16()&1);
}

function writeGlobals(){
 const owner=ptr(CONFIG.global_owner),count=owner.add(0x264).readU32(),cells=owner.add(0x268).readPointer();
 if(cells.isNull())throw new Error('global value storage pointer is null');
 for(const [key,val] of Object.entries(CONFIG.globals||{})){
  const idx=Number(key);
  if(!Number.isInteger(idx)||idx<0||idx>=count)throw new Error('global index out of range: '+key);
  const cell=cells.add(idx*16),tag=cell.readU32();
  if(tag!==0&&tag!==2)throw new Error('global cell '+idx+' is not numeric');
  cell.writeU32(0);cell.add(8).writeS32(val);
 }
}

function runPhase(){
 writeGlobals();
 if(CONFIG.phase==='jump'){
  const expression=rh.add(0x530).readPointer(),depth=rh.add(0x52c).readS32();
  try{action.writeByteArray(NativeEventCore.frameAction(CONFIG.resource));gotoFrame(action);}
  finally{rh.add(0x530).writePointer(expression);rh.add(0x52c).writeS32(depth);}
  if(rh.add(0x30).readS16()!==3||rh.add(0x38).readU32()!==(0x8000|CONFIG.resource)){
   throw new Error('boss warp frame travel was not acknowledged by engine');
  }
  send({kind:'boss_warp_jumped',boss_id:CONFIG.boss_id,mode:CONFIG.mode,resource:CONFIG.resource});
  return;
 }
 if(CONFIG.phase==='place'){
  const body=ptr(CONFIG.body.addr),visual=ptr(CONFIG.visual.addr);
  if(!valid(body,CONFIG.body)||!valid(visual,CONFIG.visual))throw new Error('player body/visual expired before door placement');
  const dx=visual.add(0x4c).readS32()-body.add(0x4c).readS32();
  const dy=visual.add(0x54).readS32()-body.add(0x54).readS32();
  position(body,CONFIG.door_x,CONFIG.door_y);
  position(visual,CONFIG.door_x+dx,CONFIG.door_y+dy);
  send({kind:'boss_warp_placed',boss_id:CONFIG.boss_id,mode:CONFIG.mode,resource:CONFIG.resource,x:CONFIG.door_x,y:CONFIG.door_y});
  return;
 }
 throw new Error('unknown boss warp phase: '+CONFIG.phase);
}

Interceptor.attach(game.base.add(0x27a50),{
 onEnter(){this.ours=current();},
 onLeave(){
  if(applied||!this.ours||rh.add(0x30).readS16()!==0)return;
  applied=true;
  try{runPhase();}
  catch(error){send({kind:'boss_warp_failed',boss_id:CONFIG.boss_id,mode:CONFIG.mode,phase:CONFIG.phase,error:String(error)});}
 }
});
rpc.exports={status(){return {applied,phase:CONFIG.phase,boss_id:CONFIG.boss_id};}};
