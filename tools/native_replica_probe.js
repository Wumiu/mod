/* Native presentation replica, restricted to the isolated test game.
 * Players and Active world models are host-driven; client compiled events stop.
 */
const game=Process.getModuleByName('Blood root.exe'),rh=ptr(CONFIG.runheader),frame=ptr(CONFIG.frame);
const native={abi:'fastcall',traps:'none'};
const create=new NativeFunction(game.base.add(0x26390),'int',['uint','uint','int','int','int','uint','int','int'],native);
const position=new NativeFunction(game.base.add(0x1adb0),'void',['pointer','int','int'],native);
const updateAnimation=new NativeFunction(game.base.add(0x4b4b0),'void',['pointer','int'],native);
const center=new NativeFunction(game.base.add(0x3c640),'void',['int','int','int','uint'],native);
const gotoFrame=new NativeFunction(game.base.add(0x3c560),'void',['pointer'],{abi:'mscdecl',traps:'none'});
const travelAction=Memory.alloc(34);
const hide=new NativeFunction(game.base.add(0xe6e0),'void',['pointer'],native);
const show=new NativeFunction(game.base.add(0xe730),'void',['pointer'],native);
const destroy=new NativeFunction(game.base.add(0x279b0),'int',['pointer','uint','int'],{abi:'stdcall',traps:'none'});
const objects=NativeDetachedObjects.create({rh,create});
const {owned,valid,inTable,spawn,spawnTemplate,reinsert,prune}=objects;
const players=[],world=new Map(),hud=new Map(),hiddenOriginals=new Map();
const presentation=NativeSpritePresentation.create({game,rh});
const counterPresentation=NativeCounterPresentation.create({game,position,inTable});
const stringPresentation=NativeStringPresentation.create({game,position,inTable});
const characterMenu=NativeCharacterMenu.create({game,rh,spawn,position,inTable,template:CONFIG.character_menu_template,layer:CONFIG.body.layer});
const healthDisplay=NativeReplicaHealthDisplay.create({game,spawn,position,inTable,
  numberTemplate:CONFIG.health_display,barTemplate:CONFIG.health_bar,layer:CONFIG.body.layer});
const guide=NativeReplicaGuide.create({game,rh,spawn,spawnTemplate,position,apply,
  template:CONFIG.guide_template,numberTemplate:CONFIG.health_display,inTable});
const buffer=new ReplicaCore.Buffer(CONFIG);
const progressAdapter=NativeProgress.create({game,rh,frame,config:CONFIG.progress});
const progress=progressAdapter?new ProgressCore.Mirror(progressAdapter,CONFIG.dat_sha256,CONFIG.frame_resource):null;
const program=ptr(CONFIG.program),savedFlags=Memory.alloc(CONFIG.groups.length*2);
let attempted=false,started=false,closing=false,complete=false,cancelled=false,busy=false;
let savedCount=0,updates=0,lastLoop=-1,startTime=Date.now(),reason=null,originalHidden=null,oldCamera=null;
let samples=[],lastHostTick=-1,lastWorldTick=-1,worldCreated=0,worldRemoved=0,hudCreated=0,hudRemoved=0;
let travelRequested=null;
const original=ptr(CONFIG.visual.addr);
function current(){return rh.add(0x1c).readPointer().equals(frame)&&game.base.add(0x9e5dc).readPointer().equals(rh);}
function begin(){
  attempted=true;
  if(!valid(original,CONFIG.visual))throw new Error('client visual template changed');
  oldCamera={x:rh.add(0xb0).readS32(),y:rh.add(0xb4).readS32()};
  for(let i=0;i<CONFIG.groups.length;i++){
    const flags=program.add(CONFIG.groups[i]+4),value=flags.readU16();
    savedFlags.add(i*2).writeU16(value);savedCount=i+1;flags.writeU16(value|0x4000);
  }
  const rs=original.add(original.add(0xbc).readU32());originalHidden=!!(rs.add(0x20).readU16()&1);
  hide(original);
  for(const id of ['p1','p2']){
    const p=buffer.render(Date.now()).poses[id];
    const record=spawn(CONFIG.visual,p.x,p.y);record.player=id;players.push(record);show(record.p);
  }
  healthDisplay.start();
  characterMenu.start();
  guide.start();
  started=true;
  send({kind:'replica_started',disabled_groups:savedCount,players:players.map(r=>({player:r.player,slot:r.num,generation:r.creation_id})),world_models:true});
}
function suppressWorldOriginals(){
  const table=rh.add(0x1278).readPointer(),capacity=rh.add(0x40).readU32(),privateSlots=new Set(owned.map(r=>r.num));
  for(let slot=0;slot<capacity;slot++){
    const p=table.add(slot*8).readPointer();if(p.isNull()||privateSlots.has(slot))continue;
    const oi=p.add(0x12).readU16();
    const row={oi,type:p.add(0x18).readS16(),layer:p.add(0x84).readU32(),
        flags:p.add(0x7c).readU16(),oe_flags:p.add(0x78).readU32()};
    const isHud=!!(CONFIG.hud_layer_max&&WorldVisualCore.hudCandidate(row,CONFIG.hud_layer_max));
    if(!isHud&&!WorldVisualCore.candidate(row,CONFIG.body.layer))continue;
    const size=p.add(4).readU32(),offset=p.add(0xbc).readU32();if(offset<0x130||offset+0x24>size)continue;
    const rs=p.add(offset);if((rs.add(0x20).readU16()&0x21)!==0x20)continue;
    const record={p,num:slot,oi,creation_id:p.add(0x1a).readU16()},key=slot+':'+record.creation_id;
    hiddenOriginals.set(key,record);hide(p);
  }
}
function retire(record){
  if(record.kind==='counter')counterPresentation.forget(record);
  if(record.kind==='string')stringPresentation.forget(record);
  if(inTable(record)&&!record.queued){hide(record.p);reinsert(record);destroy(record.p,0,0);record.queued=true;}
}
function updateWorld(rendered){
  prune();
  if(lastWorldTick!==rendered.host_tick){
    suppressWorldOriginals();
    lastWorldTick=rendered.host_tick;
  }
  // Short effects can end between wire snapshots, so retire them every render.
  const present=new Set(rendered.world.map(e=>e.id));
  for(const [id,r] of world)if(!present.has(id)){retire(r);world.delete(id);worldRemoved++;}
  const order=players.map(r=>({key:r.player,record:r,style:rendered.poses[r.player]}));
  for(const model of rendered.world){
    let r=world.get(model.id);
    if(r&&(!inTable(r)||r.queued||r.oi!==model.oi||r.kind!==(model.kind||'active')))throw new Error('world replica identity changed');
    if(r&&r.layer!==model.layer){retire(r);world.delete(model.id);r=null;worldRemoved++;}
    if(!r){
      // SDK COF_NOMOVEMENT: presentation instances never run a native projectile
      // movement independently of the host. No world events or damage run here.
      r=spawnTemplate(model,model.x,model.y,1);r.layer=model.layer;r.entity=model.id;r.kind=model.kind||'active';
      r.p.add(0x7c).writeU16(r.p.add(0x7c).readU16()|0x2000);world.set(model.id,r);show(r.p);worldCreated++;
    }
    if(r.kind==='counter')counterPresentation.apply(r,model);else if(r.kind==='string')stringPresentation.apply(r,model);else apply(r,model);
    presentation.style(r,model);order.push({key:'world'+model.id,record:r,style:model});
  }
  const hudModels=CONFIG.hud_layer_max?(rendered.hud||[]):[];
  const hudPresent=new Set(hudModels.map(e=>e.id));
  for(const [id,r] of hud)if(!hudPresent.has(id)){retire(r);hud.delete(id);hudRemoved++;}
  for(const model of hudModels){
    let r=hud.get(model.id);
    if(r&&(!inTable(r)||r.queued||r.oi!==model.oi||r.kind!==(model.kind||'active')))throw new Error('HUD replica identity changed');
    if(r&&r.layer!==model.layer){retire(r);hud.delete(model.id);r=null;hudRemoved++;}
    if(!r){
      r=spawnTemplate(model,model.x,model.y);r.layer=model.layer;r.entity=model.id;r.kind=model.kind||'active';
      r.p.add(0x7c).writeU16(r.p.add(0x7c).readU16()|0x2000);hud.set(model.id,r);show(r.p);hudCreated++;
    }
    if(r.kind==='counter')counterPresentation.apply(r,model);else if(r.kind==='string')stringPresentation.apply(r,model);else apply(r,model);
    presentation.style(r,model);order.push({key:'hud'+model.id,record:r,style:model});
  }
  presentation.order(order.concat(healthDisplay.order(),guide.order(),characterMenu.order()));
}
function cleanup(why){
  reason=reason||why;closing=true;
  if(!rh.add(0x1c).readPointer().equals(frame))throw new Error('replica frame changed before restoration');
  // Keep native world events suppressed through progress/HUD restoration and
  // actual private-object destruction. Re-enabling them while queued replicas
  // still exist could let original object-count/death events select a replica.
  if(progress)progress.cleanup();
  healthDisplay.cleanup();
  if(originalHidden===false&&valid(original,CONFIG.visual))show(original);
  for(const r of hiddenOriginals.values())if(inTable(r))show(r.p);
  hiddenOriginals.clear();
  if(oldCamera){center(oldCamera.x+Math.trunc(rh.add(0x19c).readS32()/2),
    oldCamera.y+Math.trunc(rh.add(0x1a0).readS32()/2),-1,3);oldCamera=null;}
  for(const r of owned)if(inTable(r)&&!r.queued){reinsert(r);destroy(r.p,0,0);r.queued=true;}
  hud.clear();
}
function finish(){
    if(!current()||!rh.add(0x88).readPointer().equals(program))throw new Error('replica program ownership changed before final restoration');
    if(owned.some(inTable))throw new Error('cannot restore original events over live replica objects');
    if(progress&&!progress.summary().restored)throw new Error('cannot restore original events before progress restoration');
    for(let i=0;i<savedCount;i++){
      const p=program.add(CONFIG.groups[i]+4),expected=savedFlags.add(i*2).readU16();
      p.writeU16(expected);if(p.readU16()!==expected)throw new Error('client event flags did not restore');
    }
    savedCount=0;
    if(travelRequested!==null){
      if(savedCount||owned.some(inTable))throw new Error('cannot travel with unrestored replica state');
      const expression=rh.add(0x530).readPointer(),depth=rh.add(0x52c).readS32();
      try{travelAction.writeByteArray(NativeEventCore.frameAction(travelRequested));gotoFrame(travelAction);}
      finally{rh.add(0x530).writePointer(expression);rh.add(0x52c).writeS32(depth);}
      if(rh.add(0x30).readS16()!==3||rh.add(0x38).readU32()!==(0x8000|travelRequested))
        throw new Error('native map transition did not acknowledge its destination');
    }
  complete=true;send({kind:'complete',reason,updates,last_host_tick:lastHostTick,
      travel_requested:travelRequested,
    restored_group_flags:savedCount===0,owned_remaining:owned.filter(inTable).length,samples,
    world:{created:worldCreated,removed:worldRemoved,active:world.size,...presentation.summary(),counters:counterPresentation.summary(),strings:stringPresentation.summary()},
    hud:{created:hudCreated,removed:hudRemoved,active:hud.size},
    health_display:healthDisplay.summary(),
    character_menu:characterMenu.summary(),
    teammate_guide:guide.summary(),
    progress:progress?{...progress.summary(),native:progressAdapter.summary()}:null,
    elapsed_ms:Date.now()-startTime,thread:Process.getCurrentThreadId()});
}
function apply(record,pose){
  if(!inTable(record)||!record.hidden||record.queued)throw new Error('replica instance identity changed');
  const p=record.p,animation=p.add(p.add(0xb8).readU32());
  // Native Force Animation/Direction/Frame fields; the engine chooses its own
  // image-bank handle. No host pointer or GPU/image resource is copied.
  animation.writeS32(pose.animation+1);animation.add(4).writeS32(pose.direction+1);
  animation.add(0x4c).writeS32(pose.frame+1);
  animation.add(0xc).writeS32(0);
  p.add(0xec).writeS32(pose.direction);p.add(0xe0).writeFloat(pose.scale_x);p.add(0xe4).writeFloat(pose.scale_y);
  p.add(0xe8).writeFloat(pose.angle);updateAnimation(p,0);position(p,pose.x,pose.y);
  animation.add(0xc).writeS32(1);
}
const tickHook=Interceptor.attach(game.base.add(0x27a50),{
  onEnter(){
    this.ours=false;if(busy||complete||!current())return;this.ours=true;busy=true;
    try{
      if(closing){cleanup(reason);return;}
      if(cancelled||(CONFIG.max_ms>0&&Date.now()-startTime>CONFIG.max_ms)||rh.add(0x30).readS16()!==0){
        cleanup(travelRequested!==null?'authoritative map transition':cancelled?'cancelled':'bounded replica finished');return;}
      const loop=rh.add(0xd0).readU32();if(loop===lastLoop)return;lastLoop=loop;
      const rendered=buffer.render(Date.now());if(!rendered)return;
      if(!attempted)begin();
      if(progress)progress.step();
      for(const r of players){apply(r,rendered.poses[r.player]);presentation.style(r,rendered.poses[r.player]);}
      healthDisplay.draw(rendered.poses.p2,rendered.vitals);
      guide.draw(rendered.poses);
      updateWorld(rendered);
      const focus=rendered.poses.p2;center(focus.x,focus.y-45,CONFIG.visual.layer,3);
      characterMenu.draw(rendered.character,rendered.vitals);
      updates++;lastHostTick=rendered.host_tick;
      if(updates%60===0){const row={update:updates,host_tick:lastHostTick,stale:rendered.stale,
        world_models:world.size,world_created:worldCreated,world_removed:worldRemoved,
        players:players.map(r=>({player:r.player,x:r.p.add(0x4c).readS32(),y:r.p.add(0x54).readS32(),
          image:r.p.add(0xdc).readU32()}))};samples.push(row);if(samples.length>300)samples.shift();send({kind:'replica_sample',...row});}
    }catch(error){send({kind:'probe_error',error:String(error),stack:error.stack||null});cancelled=true;
      try{cleanup('replica error');}catch(cleanError){send({kind:'cleanup_error',error:String(cleanError)});}}
    finally{busy=false;}
  },
  onLeave(){if(this.ours&&closing&&!complete&&!owned.some(inTable))finish();}
});
// Restore detached chains before native frame teardown reaches an owned object.
// Authoritative travel is issued only after this cleanup is acknowledged.
const destructionHook=Interceptor.attach(game.base.add(0x26bf0),{
  onEnter(){
    this.check=false;if(complete||!attempted||!current())return;
    const slot=this.context.ecx.toInt32(),record=owned.find(r=>r.num===slot&&inTable(r));
    const template=[CONFIG.body,CONFIG.visual].some(r=>r.num===slot&&valid(ptr(r.addr),r));
    if((!record||record.queued)&&!template)return;
    try{
      for(const r of owned)if(inTable(r))reinsert(r);
      if(record)record.queued=true;
      cleanup('native client destruction interrupted replica');this.check=true;
    }catch(error){send({kind:'cleanup_error',error:String(error)});}
  },
  onLeave(){if(this.check&&closing&&!complete&&!owned.some(inTable))finish();}
});
rpc.exports={
    menu(state){characterMenu.input(state);},
    state(packet){
      if(complete||closing)return false;
      if(packet&&packet.data&&packet.data.frame_resource!==CONFIG.frame_resource){
        const d=packet.data;
        if(!CONFIG.follow_maps||d.dat!==CONFIG.dat_sha256||!Number.isInteger(d.frame_resource)||d.frame_resource<9||d.frame_resource>14)
          throw new Error('unsupported authoritative map transition');
        travelRequested=d.frame_resource;cancelled=true;return false;
      }
      const accepted=buffer.accept(packet,Date.now());
      if(accepted&&progress&&packet.data.progress)progress.accept(packet.data.progress);
      return accepted;
    },
    cancel(why){
      if(why!==undefined&&!['cancelled','remote_end','transport_lost','adapter_error','duration_finished'].includes(why))
        throw new Error('invalid receiver cancellation reason');
      if(why)reason=reason||why;cancelled=true;
    },
  status(){return {attempted,started,closing,complete,updates,buffer_revision:buffer.revision};},
  stop(){if(!complete)throw new Error('replica game-thread cleanup pending');tickHook.detach();destructionHook.detach();return {hooks_detached:true};}
};
send({kind:'ready'});
