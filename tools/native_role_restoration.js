/* Restore an existing original role through the source-derived character tree.
 * The plan is bound to one native epoch. No private/puppet actors are used. */
(function(root){'use strict';
root.NativeRoleRestoration={create(e){
 const {rh,frame,current,valid,valueCell,numericCell,position}=e,cfg=CONFIG.role_restore;
 const plan=cfg.plan,profile=cfg.profile,operations=plan.operations;
 let completed=false;
 function numeric(cell){return numericCell(cell);}
 function write(cell,n){
  if(!Number.isFinite(n))throw new Error('restored numeric value is not finite');
  cell.writeByteArray(new Uint8Array(16));
  if(Number.isInteger(n)&&n>=-2147483648&&n<=2147483647)cell.add(8).writeS32(n);
  else{cell.writeU32(2);cell.add(8).writeDouble(n);}
 }
 function globalCell(index){
  if(!Number.isInteger(index)||index<0||index>=8192)throw new Error('restoration global index bound');
  const owner=ptr(CONFIG.global_owner),count=owner.add(0x264).readU32();
  if(count<1500||count>8192||index>=count)throw new Error('restoration global ownership differs');
  return owner.add(0x268).readPointer().add(index*16);
 }
 function actor(record){
  const p=ptr(record.addr);if(!valid(p,record))throw new Error('restoration actor identity differs: '+record.oi);return p;
 }
 function readActor(record){
  const p=actor(record),offset=p.add(0x80).readU32(),size=p.add(4).readU32();
  if(offset<0x88||offset+0x6c>size)throw new Error('restoration actor numeric layout differs');
  const values=p.add(offset),count=values.add(4).readU32(),array=values.readPointer();
  if(count>4096)throw new Error('restoration actor values exceed bound');
  const rows=[];for(let i=0;i<count;i++)rows.push(numeric(array.add(i*16)));
  return {p,values:rows,flags:values.add(0x68).readU32(),array,count};
 }
 function restore(){
  if(completed)throw new Error('native restoration was already applied');
  if(!current()||rh.add(0x30).readS16()!==0)throw new Error('native restoration requires an idle current frame');
  const backups={globals:new Map(),actors:[],flags:[],lives:null,bar:null,poses:[]},readback={};
  const globalOperations=operations.filter(o=>o.kind==='global');
  const hp=operations.find(o=>o.kind==='vitals'&&o.field==='hp');
  const maximum=operations.find(o=>o.kind==='vitals'&&o.field==='max_hp');
  const poseOperation=operations.find(o=>o.kind==='native_pose');
  const globalIndices=new Set(profile.global_writes);for(const row of globalOperations)globalIndices.add(row.index);
  let committed=false;
  try{
   const owner=ptr(CONFIG.global_owner),count=owner.add(0x264).readU32();
   if(count<1500||count>8192)throw new Error('restoration global count differs');
   const globals=Array.from({length:count},(_,i)=>numeric(globalCell(i)));
   const values={},flags={},liveActors=new Map();
   for(const record of cfg.actors){const row=readActor(record);liveActors.set(record.oi,row);values[record.oi]=row.values;flags[record.oi]=row.flags;}
   // The rebuild tree may only update cells that already belong to this native
   // actor. Growing an AV array needs a separate source-audited allocator path;
   // reading or writing the next cell here would corrupt an adjacent allocation.
   for(const [oiText,indices]of Object.entries(profile.actor_writes)){
    const row=liveActors.get(Number(oiText));if(!row)throw new Error('rebuild target actor is unbound');
    for(const index of indices){
     if(!Number.isInteger(index)||index<0)throw new Error('restoration actor write has an invalid AV index: '+oiText+':'+index);
     if(index>=row.count)throw new Error('restoration actor write exceeds native AV storage: '+oiText+':'+index+'/'+row.count);
    }
   }
   for(const row of globalOperations)globals[row.index]=row.value;
   const health=ptr(CONFIG.player_health_bar.addr);if(!valid(health,CONFIG.player_health_bar))throw new Error('restoration health counter expired');
   const state={globals,values,flags,maximum_hp:health.add(0x2ac).readS32(),revision:plan.character_revision};
   CharacterCore.recalculate(profile,state);
   // Reapply persisted independent resources/equipment after derived writes, then
   // validate the complete result before the first original object is changed.
   for(const row of globalOperations)state.globals[row.index]=row.value;
   CharacterCore.validate(profile,state);
   if(maximum&&state.maximum_hp!==maximum.value)throw new Error('rebuilt maximum HP differs from the sidecar');
   if(hp&&(!Number.isInteger(hp.value)||hp.value<0||hp.value>state.maximum_hp))throw new Error('restored original Lives value is invalid');
   if(poseOperation){
    const p=poseOperation.value;if(p.map_id!==cfg.map_id||p.x<0||p.y<0||p.x>CONFIG.width||p.y>CONFIG.height)throw new Error('restored pose belongs to another map or is outside it');
   }
   // Capture rollback state only after every preflight and rebuild has succeeded.
   for(const index of globalIndices)backups.globals.set(index,numeric(globalCell(index)));
   for(const [oiText,indices]of Object.entries(profile.actor_writes)){
    const oi=Number(oiText),row=liveActors.get(oi);if(!row)throw new Error('rebuild target actor is unbound');
    for(const index of indices)backups.actors.push({oi,index,p:row.p,cell:row.array.add(index*16),before:numeric(row.array.add(index*16))});
   }
   for(const [oiText,value]of Object.entries(state.flags)){
    const oi=Number(oiText),row=liveActors.get(oi);if(!row)continue;
    backups.flags.push({oi,p:row.p,before:row.flags,after:value});
   }
   backups.bar={p:health,max:health.add(0x2ac).readS32(),max_double:health.add(0x2d0).readDouble()};
   const lives=rh.add(0x18).readPointer().add(0x258).readPointer();backups.lives={p:lives,before:lives.readS32()};
   if(poseOperation)for(const record of [CONFIG.body,CONFIG.visual]){
    const p=ptr(record.addr);if(!valid(p,record))throw new Error('restoration pose object expired');
    backups.poses.push({p,record,x:p.add(0x4c).readS32(),y:p.add(0x54).readS32()});
   }
   // Persisted pose is the visual hotspot emitted by snapshot(). The native
   // collision body has a different anchor. Preserve the original relation
   // instead of placing both actors on the saved visual coordinates.
   if(poseOperation){
    const [bodyPose,visualPose]=backups.poses,saved=poseOperation.value;
    visualPose.targetX=saved.x;visualPose.targetY=saved.y;
    bodyPose.targetX=saved.x-(visualPose.x-bodyPose.x);
    bodyPose.targetY=saved.y-(visualPose.y-bodyPose.y);
    if(!Number.isInteger(bodyPose.targetX)||!Number.isInteger(bodyPose.targetY)||
       bodyPose.targetX< -4096||bodyPose.targetX>CONFIG.width+4096||bodyPose.targetY< -4096||bodyPose.targetY>CONFIG.height+4096)
     throw new Error('restored body anchor is outside the native map bounds');
   }
   committed=true;
   for(const row of backups.actors)write(row.cell,state.values[row.oi][row.index]);
   for(const row of backups.flags)row.p.add(row.p.add(0x80).readU32()+0x68).writeU32(row.after);
   for(const index of profile.global_writes)write(globalCell(index),state.globals[index]);
   for(const row of globalOperations)write(globalCell(row.index),row.value);
   health.add(0x2ac).writeS32(state.maximum_hp);health.add(0x2d0).writeDouble(state.maximum_hp);
   if(hp)lives.writeS32(~hp.value);
   if(poseOperation)for(const row of backups.poses)position(row.p,row.targetX,row.targetY);
   if(poseOperation)for(const row of backups.poses)if(row.p.add(0x4c).readS32()!==row.targetX||row.p.add(0x54).readS32()!==row.targetY)
    throw new Error('native body/visual pose readback differs');
   // Read back every plan field from the actual native destinations.
   for(const row of operations){
    if(row.kind==='global')readback[row.key]=numeric(globalCell(row.index));
    else if(row.field==='hp')readback[row.key]=~lives.readS32();
    else if(row.field==='max_hp')readback[row.key]=health.add(0x2ac).readS32();
    else if(row.kind==='native_pose')readback[row.key]={map_id:cfg.map_id,x:backups.poses[1].p.add(0x4c).readS32(),y:backups.poses[1].p.add(0x54).readS32()};
   }
   for(const row of operations)if(JSON.stringify(readback[row.key])!==JSON.stringify(row.value))throw new Error('native restoration readback differs: '+row.key);
   completed=true;
   send({kind:'native_role_restored',role:CONFIG.role,restore_id:plan.restore_id,native_epoch:CONFIG.epoch,
    completed:[...plan.required_rebuild],source_groups:[...profile.source_groups],readback});
   return true;
  }catch(error){
   if(committed){
    const rollback=[];for(const row of backups.actors)try{write(row.cell,row.before);}catch(x){rollback.push(String(x));}
    for(const row of backups.flags)try{row.p.add(row.p.add(0x80).readU32()+0x68).writeU32(row.before);}catch(x){rollback.push(String(x));}
    for(const [index,before]of backups.globals)try{write(globalCell(index),before);}catch(x){rollback.push(String(x));}
    if(backups.bar)try{backups.bar.p.add(0x2ac).writeS32(backups.bar.max);backups.bar.p.add(0x2d0).writeDouble(backups.bar.max_double);}catch(x){rollback.push(String(x));}
    if(backups.lives)try{backups.lives.p.writeS32(backups.lives.before);}catch(x){rollback.push(String(x));}
    for(const row of backups.poses)try{position(row.p,row.x,row.y);}catch(x){rollback.push(String(x));}
    if(rollback.length)throw new Error('native restoration failed and rollback was incomplete: '+String(error)+'; '+rollback.join('; '));
   }
   send({kind:'native_role_restore_failed',role:CONFIG.role,restore_id:plan.restore_id,native_epoch:CONFIG.epoch,error:String(error)});
   return false;
  }
 }
 return {restore,summary(){return {completed,restore_id:plan.restore_id};}};
}};
})(globalThis);
