/* Startup travel to the co-op sidecar map. No trial objects exist yet: the
 * game's own storyboard jump is invoked once, on its game thread, at an idle
 * tick of the bound frame — the same primitive the encounter rendezvous uses.
 * The engine acknowledges the destination itself; player positions stay with
 * the sidecar restoration that follows on the new map. */
const game=Process.getModuleByName('Blood root.exe'),rh=ptr(CONFIG.runheader),frame=ptr(CONFIG.frame);
const gotoFrame=new NativeFunction(game.base.add(0x3c560),'void',['pointer'],{abi:'mscdecl',traps:'none'});
const action=Memory.alloc(34);
let applied=false;
function current(){return game.base.add(0x9e5dc).readPointer().equals(rh)&&rh.add(0x1c).readPointer().equals(frame);}
function travel(){
 const expression=rh.add(0x530).readPointer(),depth=rh.add(0x52c).readS32();
 try{action.writeByteArray(NativeEventCore.frameAction(CONFIG.resource));gotoFrame(action);}
 finally{rh.add(0x530).writePointer(expression);rh.add(0x52c).writeS32(depth);}
 if(rh.add(0x30).readS16()!==3||rh.add(0x38).readU32()!==(0x8000|CONFIG.resource))
  throw new Error('startup travel was not acknowledged by the original engine');
}
Interceptor.attach(game.base.add(0x27a50),{onEnter(){this.ours=current();},onLeave(){
 /* A pending user-driven transition must not be doubled with our own. */
 if(applied||!this.ours||rh.add(0x30).readS16()!==0)return;
 applied=true;
 try{travel();send({kind:'startup_navigation_applied',role:CONFIG.role,resource:CONFIG.resource,from_resource:CONFIG.from_resource});}
 catch(error){send({kind:'startup_navigation_failed',role:CONFIG.role,resource:CONFIG.resource,error:String(error)});}
}});
rpc.exports={status(){return {applied,resource:CONFIG.resource};}};
