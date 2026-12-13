/* Host observes unique pickup writes and permanent map rights.
 * Map rights are observed/applied only in game-thread step(), not pickup hooks.
 * Unavailable map cells stay pending; ordinary pickup skip/ack semantics remain. */
(function(root){'use strict';
root.NativeSharedGrant={create(e){
 const {game, program, current, profile, role, trial, resource, epoch, onGrantApplied}=e;
 if(!profile||profile.schema!=='bloodroot.shared_grant.v1'||profile.resource!==resource)throw new Error('invalid shared grant profile');
 const denied=new Set(profile.denied||[]), allow=Array.isArray(profile.allow)?profile.allow:[];
 const mapIndices=profile.map_indices;
 if(!Array.isArray(mapIndices)||!mapIndices.length||mapIndices.length>64||mapIndices.some((index,i)=>
  !Number.isInteger(index)||index<0||index>8191||denied.has(index)||allow.includes(index)||(i>0&&index<=mapIndices[i-1])))throw new Error('invalid shared grant map indices');
 const maps=new Set(mapIndices), sentMaps=new Set();
 const MAP_SCAN_STEPS=30;
 let mapWait=0;
 const byOffset=new Map();
 for(const row of profile.actions||[]){
  if(!row||!Number.isInteger(row.offset)||!Number.isInteger(row.entry)||(row.operation!=='add'&&row.operation!=='set'))throw new Error('invalid shared grant action');
  if(row.index!==null&&row.index!==undefined&&(!Number.isInteger(row.index)||denied.has(row.index)||row.index<0))throw new Error('shared grant action index is denied');
  byOffset.set(row.offset, row);
 }
 const entries=[...new Set((profile.actions||[]).map(row=>row.entry))];
 let serial=0, closed=false;
 const pending=[], applied=new Set(), hooks=[];
 function owner(){
  const base=ptr(CONFIG.global_owner), count=base.add(0x264).readU32(), array=base.add(0x268).readPointer();
  if(count>8192||array.isNull())return null;
  return {count, array};
 }
 function readAt(store, index){
  if(!store||!Number.isInteger(index)||index<0||index>=store.count||denied.has(index))return undefined;
  const cell=store.array.add(index*16);
  if(cell.readU32()!==0)return undefined;
  const value=cell.add(8).readS32();
  return Number.isSafeInteger(value)?value:undefined;
 }
 function writeAt(store, index, value){
  const cell=store.array.add(index*16);
  if(cell.readU32()!==0)return false;
  cell.writeU32(0);cell.add(8).writeS32(value);return true;
 }
 function emit(operation, index, before, after, sourceGroup){
  if(closed||denied.has(index)||maps.has(index)||serial>=4096)return;
  const delta=after-before;
  if(!Number.isSafeInteger(before)||!Number.isSafeInteger(after)||!Number.isSafeInteger(delta)||delta<1||before<0||after>2147483647)return;
  send({kind:'trial_shared_grant', role:'host', session_id:trial, resource:resource, epoch:epoch(),
   command_id:'grant:'+resource+':'+epoch()+':'+String(++serial), index:index, operation:operation, before:before, after:after, delta:delta, source_group:sourceGroup});
 }
 if(role==='host'){
  for(const entry of entries){
   hooks.push(Interceptor.attach(game.base.add(entry), {onEnter(args){
    this.hit=null;if(closed||!current())return;
    try{
     const row=byOffset.get(args[0].sub(program).toUInt32());if(!row)return;
     const store=owner();if(!store)return;
     if(Number.isInteger(row.index)){
      const before=readAt(store, row.index);if(before===undefined)return;
      this.hit={operation:row.operation, index:row.index, before:before, source_group:row.source_group};
     }else{
      const before={};
      for(const index of allow){const value=readAt(store, index);if(value!==undefined)before[index]=value;}
      this.hit={operation:row.operation, index:null, before:before, source_group:row.source_group};
     }
    }catch(error){this.hit=null;}
   }, onLeave(){if(!this.hit||closed)return;try{
    const store=owner();if(!store)return;const hit=this.hit;
    if(hit.index!==null){
     const after=readAt(store, hit.index);if(after===undefined||after<=hit.before)return;
     emit(hit.operation, hit.index, hit.before, after, hit.source_group);
    }else{
     for(const index of allow){
      if(!Object.prototype.hasOwnProperty.call(hit.before, index))continue;
      const after=readAt(store, index);if(after===undefined||after<=hit.before[index])continue;
      emit(hit.operation, index, hit.before[index], after, hit.source_group);
     }
    }
   }catch(error){}}}));
  }
 }
 function scanMaps(){
  if(sentMaps.size===maps.size)return;
  if(mapWait>0){mapWait--;return;}
  mapWait=MAP_SCAN_STEPS-1;
  try{
   const store=owner();if(!store)return;
   for(const index of maps){
    if(sentMaps.has(index))continue;
    const value=readAt(store,index);if(value===undefined||value<1)continue;
    // Stable across resources/host epochs: this is ownership, never quantity.
    send({kind:'trial_shared_grant',role:'host',session_id:trial,resource:resource,epoch:epoch(),
     command_id:'grant:map:'+index,index:index,operation:'set',before:0,after:1,delta:1,source_group:null});
    sentMaps.add(index);
   }
  }catch(error){}
 }
 function accept(command){
  if(closed||role!=='client'||!command)return false;
  const id=command.command_id;
  if(typeof id!=='string'||!id.startsWith('grant:')||id.length>160)return false;
  const isMap=maps.has(command.index);
  if(id.startsWith('grant:map:')||isMap){
   if(!isMap||id!=='grant:map:'+command.index||command.operation!=='set'||command.before!==0||command.after!==1||command.delta!==1||command.source_group!==null)return false;
  }else if(applied.has(id)||pending.some(row=>row.command_id===id))return true;
  if(command.session_id!==trial||command.client_epoch!==epoch())return false;
  if(!Number.isInteger(command.resource)||command.resource<9||command.resource>14)return false;
  if(command.operation!=='add'&&command.operation!=='set')return false;
  if(!Number.isInteger(command.index)||command.index<0||command.index>8191||denied.has(command.index))return false;
  if(!Number.isInteger(command.before)||!Number.isInteger(command.after)||!Number.isInteger(command.delta))return false;
  if(command.delta<1||command.before<0||command.after!==command.before+command.delta||command.after>2147483647)return false;
  if(isMap&&(applied.has(id)||pending.some(row=>row.command_id===id)))return true;
  if(pending.length>=128)return false;
  pending.push({command_id:id, index:command.index, operation:command.operation, before:command.before, after:command.after, delta:command.delta, map:isMap});
  return true;
 }
 function acknowledge(command, wrote, value, reason){
  applied.add(command.command_id);
  send({kind:'trial_shared_grant_applied', role:'client', session_id:trial, epoch:epoch(), resource:resource,
   command_id:command.command_id, index:command.index, operation:command.operation, wrote:wrote===true, value:value, reason:reason});
 }
 return {accept, step(){
  if(closed||!current())return;
  if(role==='host'){scanMaps();return;}
  if(role!=='client'||!pending.length)return;
  const batch=pending.splice(0, pending.length);
  let store=null;try{store=owner();}catch(error){store=null;}
  if(!store){pending.unshift(...batch);return;}
  for(const command of batch){
   if(applied.has(command.command_id))continue;
   try{
    const currentValue=readAt(store, command.index);
    if(command.map){
     if(currentValue===undefined){pending.push(command);continue;}
     const value=Math.max(currentValue,1);
     if(value===currentValue){acknowledge(command,false,currentValue,'held');continue;}
     if(!writeAt(store,command.index,value)){pending.push(command);continue;}
     acknowledge(command,true,value,'write');continue;
    }
    if(currentValue===undefined){acknowledge(command, false, null, 'skip');continue;}
    const next=SharedGrantCore.nextValue(currentValue, command);
    if(!next.write){acknowledge(command, false, currentValue, next.reason);continue;}
    const wrote=writeAt(store, command.index, next.value);
    if(wrote&&typeof onGrantApplied==='function'){try{onGrantApplied(command.index,next.value);}catch(error){}}
    acknowledge(command, wrote, wrote?next.value:currentValue, wrote?'write':'skip');
   }catch(error){if(command.map)pending.push(command);else acknowledge(command, false, null, 'skip');}
  }
 }, summary(){return {pending:pending.length, applied:applied.size, hooked:hooks.length, maps_sent:sentMaps.size};},
 stop(){closed=true;pending.length=0;for(const hook of hooks)hook.detach();hooks.length=0;}};
}};
})(globalThis);
