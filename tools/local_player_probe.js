/* Experimental native P2 body with separate logical input and terrain queries.
 * Only the game thread creates/moves/unlinks/relinks/destroys owned instances.
 * Paused games must resume before native cleanup can run. Never unload early.
 */
const core = LocalPlayerControl;
const game = Process.getModuleByName('Blood root.exe');
const rh = ptr(CONFIG.runheader), frame = ptr(CONFIG.frame);
const original = ptr(CONFIG.body.addr);
const nativeOptions = {abi: 'fastcall', traps: 'none'};
const create = new NativeFunction(game.base.add(0x26390), 'int',
  ['uint', 'uint', 'int', 'int', 'int', 'uint', 'int', 'int'], nativeOptions);
const position = new NativeFunction(game.base.add(0x1adb0), 'void',
  ['pointer', 'int', 'int'], nativeOptions);
const collision=NativeCollisionQuery.create({game,rh});
const terrainScope=collision.select([80,78,28],'terrain');
const flatPlatforms=NativeFlatPlatforms.create({rh,scope:collision.select([78,28],'one_way_floor_markers'),
  maxLayer:CONFIG.body.layer});
if (!rh.add(0x3f8).readPointer().equals(game.base.add(0x46d90)) ||
    !rh.add(0x35c + 13 * 4).readPointer().equals(game.base.add(0x279b0)))
  throw new Error('native callbacks differ from the pinned profile');
const rectangleFree = new NativeFunction(game.base.add(0x46d90), 'uint8',
  ['pointer', 'int', 'int', 'int', 'int', 'int', 'int'], {abi: 'mscdecl', traps: 'none'});
const destroy = new NativeFunction(game.base.add(0x279b0), 'int',
  ['pointer', 'uint', 'int'], {abi: 'stdcall', traps: 'none'});

const {owned,valid,inTable,spawn,spawnTemplate,reinsert}=NativeDetachedObjects.create({rh,create});
const platformProfile=NativePlatformProfile.create({rh,...CONFIG.platform});
const locomotionProfile=NativeLocomotionProfile.create({rh,...CONFIG.locomotion});
const worldVisuals=CONFIG.network_snapshots?NativeWorldVisuals.create({game,rh,frame,
  templates:CONFIG.world_templates,maxLayer:CONFIG.body.layer,hudLayerMax:CONFIG.hud_layer_max||0,isPrivate:p=>owned.some(r=>r.p.equals(p))}):null;
const progress=CONFIG.network_snapshots?NativeProgress.create({game,rh,frame,config:CONFIG.progress}):null;
const teammateGuide=NativeReplicaGuide.create({game,rh,spawn,spawnTemplate,position,inTable,
  template:CONFIG.guide_template,numberTemplate:CONFIG.health_display,target:'p2',focus:'p1'});
const mailbox = new core.InputMailbox();
let state = null, begin = null, startedAt = 0, lastLoop = -1;
let cancelled = false, complete = false, attempted = false, busy = false;
let cleanRequested = false, reason = null;
let populationPending=null,populationSequence=-1;
let collisionQueries = 0, backgroundBlocks = 0, activeBlocks = 0, interferences = 0, staleOverlapEntries = 0;
let bounds = null;
const combat = CONFIG.combat ? NativeActorCombat.create({game,rh,frame,spawn,inTable,collision,position,getState:()=>state}) : null;
const vitals = CONFIG.vitals ? NativePlayerVitals.create({game,rh,spawn,position,inTable,getState:()=>state,
  getDisplay:()=>owned[1],getMaximum:()=>combat?combat.characterMaximum():null,
  onStatue:()=>{if(combat)combat.statueResources();}}) : null;
if(combat)combat.bindVitals(vitals);
function anyRemaining() {return owned.some(inTable) || !!(combat && combat.remaining());}
function sameContext() { return rh.add(0x1c).readPointer().equals(frame); }
function p1() {
  if (!valid(original, CONFIG.body)) throw new Error('original identity changed');
  return {x: original.add(0x4c).readS32(), y: original.add(0x54).readS32(),
    hp: ~rh.add(0x18).readPointer().add(0x258).readPointer().readS32()};
}
function visualState(p){
  const animation=p.add(p.add(0xb8).readU32());
  return {x:p.add(0x4c).readS32(),y:p.add(0x54).readS32(),
    animation:animation.add(0x10).readS32(),direction:animation.add(0x18).readS32(),
    frame:animation.add(0x44).readS32(),scale_x:p.add(0xe0).readFloat(),scale_y:p.add(0xe4).readFloat(),
    angle:p.add(0xe8).readFloat()};
}
function requestCleanup(why) {
  reason = reason || why;
  cleanRequested = true;
  if (combat) combat.cleanup();
  if (vitals) vitals.cleanup();
  for (const record of owned) {
    if (!inTable(record) || record.queued) continue;
    reinsert(record);
    destroy(record.p, 0, 0);
    record.queued = true;
    send({kind: 'destroy_queued', slot: record.num, oi: record.oi});
  }
}
function finish(why) {
  let end = null, endError = null;
  try {if (sameContext()) end = p1();} catch (error) {endError = String(error);}
  const remaining = owned.filter(inTable).length + (combat ? combat.remaining() : 0);
  complete = true;
  send({kind: 'complete', reason: why, begin, end, endError,
    native_exit:sameContext()?{code:rh.add(0x30).readS16(),parameter:rh.add(0x38).readU32()}:null,
    state, bounds, collisionQueries, backgroundBlocks, activeBlocks, interferences,staleOverlapEntries,
    owned_remaining: remaining, combat:combat ? combat.summary() : null,
    vitals:vitals?vitals.summary():null,
    world_visuals:worldVisuals?worldVisuals.summary():null,flat_platforms:flatPlatforms.summary(),
    original_platform:platformProfile.summary(),
    original_locomotion:locomotionProfile.summary(),
    teammate_guide:teammateGuide.summary(),
    progress:progress?progress.summary():null,
    scoped_collision:collision.summary(),elapsed_ms:Date.now()-startedAt,thread: Process.getCurrentThreadId()});
}
function freeBackground(p, x, y) {
  collisionQueries++;
  return rectangleFree(p, x - p.add(0x58).readS32(), y - p.add(0x5c).readS32(),
    p.add(0x60).readS32(), p.add(0x64).readS32(), p.add(0x84).readU32(), 0) !== 0;
}
function blocked(x, y, motion) {
  const p = owned[0].p;
  if (x < 0 || y < 0 || x + p.add(0x60).readS32() > CONFIG.width || y > CONFIG.height)
    return true;
  if(flatPlatforms.blocked(x,y,motion)){activeBlocks++;return true;}
  if (!freeBackground(p, x, y)) {backgroundBlocks++; return true;}
  collisionQueries++;
  const {count,list}=collision.run(p,x,y,terrainScope);
  for (let i = 0; i < count; i++) {
    const other = list.add(i * 8 + 4).readPointer();
    // The overlap scratch list can retain a removed sprite. Confirm a native
    // object-table member before following its OIL pointer, as for incoming hits.
    let live=false;
    try{
      const slot=other.readS16();
      live=slot>=0&&slot<rh.add(0x40).readU32()&&
        rh.add(0x1278).readPointer().add(slot*8).readPointer().equals(other)&&
        other.add(8).readPointer().equals(rh)&&!(other.add(0x7c).readU16()&1);
    }catch(error){live=false;}
    if(!live){staleOverlapEntries++;continue;}
    if (owned.some(o => o.p.equals(other))) continue;
    const oil = other.add(0x1c).readPointer();
    const qualifiers = Array.from({length: 8}, (_,j) => oil.add(0x4a + 2*j).readS16());
    if (qualifiers.includes(80)) {activeBlocks++; return true;}
    const top = other.add(0x54).readS32() - other.add(0x5c).readS32();
    const bottomOffset = p.add(0x64).readS32() - p.add(0x5c).readS32();
    if ((qualifiers.includes(78) || qualifiers.includes(28)) && motion.axis === 'y' &&
        motion.direction > 0 && motion.previousY + bottomOffset <= top && y + bottomOffset > top) {
      activeBlocks++; return true;
    }
  }
  return false;
}
function scriptedInput(tick) {
  if (CONFIG.combat) return {axis:tick<(CONFIG.combat.script_jump?120:60)?CONFIG.combat.script_axis:0,
    jump:!!CONFIG.combat.script_jump&&tick%120>=90&&tick%120<100};
  return {axis: tick >= 30 && tick < 75 ? 1 : tick >= 75 && tick < 120 ? -1 : 0,
    jump: tick >= 135 && tick < 145};
}

// The engine calls this once after frame events and before processing its
// destruction queue. It also lets us clean up when this frame requests exit.
const tickHook = Interceptor.attach(game.base.add(0x27a50), {onEnter() {
  this.ourFrame = false;
  if (busy || complete || !game.base.add(0x9e5dc).readPointer().equals(rh)) return;
  this.ourFrame = true;
  busy = true;
  try {
    if (!sameContext()) {
      // Old pointers may already have been released by a frame teardown.
      // Do not call native functions or restore a list in the new frame.
      if (anyRemaining()) throw new Error('frame changed with owned instances still present');
      return finish('frame ended; native instances no longer present');
    }
    if (cleanRequested) {
      requestCleanup(reason);
      if (!anyRemaining()) finish(reason);
      return;
    }
    if (rh.add(0x30).readS16() !== 0) {
      requestCleanup('native frame exit requested');
      if (!owned.length) finish(reason);
      return;
    }
    if (cancelled) {requestCleanup('cancelled'); if (!owned.length) finish(reason); return;}
    const loop = rh.add(0xd0).readU32();
    if (loop === lastLoop) return;
    lastLoop = loop;
    if(combat&&populationPending){combat.population(populationPending.players);populationPending=null;}
    if (!attempted) {
      attempted = true; begin = p1(); startedAt = Date.now();
      const spawnX = [begin.x + 80, begin.x - 80].find(x =>
        x >= 0 && x < CONFIG.width - 20 && freeBackground(original, x, begin.y));
      if (spawnX === undefined) throw new Error('no clear nearby spawn point');
      const body = spawn(CONFIG.body, spawnX, begin.y);
      for (const offset of [0x58, 0x5c, 0x60, 0x64])
        if (body.p.add(offset).readS32() !== original.add(offset).readS32())
          throw new Error('body collision geometry differs from the original');
      let initialX=spawnX,initialY=begin.y;
      const resume=CONFIG.resume;
      if(resume&&resume.resume_position!==false&&resume.map_id===CONFIG.map_id&&resume.x>=0&&resume.x<CONFIG.width-20&&resume.y>=0&&resume.y<CONFIG.height&&
          !blocked(resume.x,resume.y,{axis:'y',direction:1,previousX:resume.x,previousY:resume.y-1})){
        initialX=resume.x;initialY=resume.y;position(body.p,initialX,initialY);
      }
      const visual = ptr(CONFIG.visual.addr);
      const dx = visual.add(0x4c).readS32() - begin.x;
      const dy = visual.add(0x54).readS32() - begin.y;
      const display = spawn(CONFIG.visual, initialX + dx, initialY + dy);
      display.dx = dx; display.dy = dy;
      state = core.initial(initialX, initialY);
      bounds = {minX: initialX, maxX: initialX, minY: initialY, maxY: initialY};
      if (combat) combat.start(body,display);
      if (vitals) vitals.start();
      teammateGuide.start();
    }
    if (!owned.every(o => inTable(o) && o.hidden && !o.queued)) throw new Error('owned instance changed');
    if (owned[0].p.add(0x4c).readS32() !== state.x || owned[0].p.add(0x54).readS32() !== state.y) {
      interferences++; throw new Error('another controller moved the detached body');
    }
    if ((CONFIG.max_ms>0&&Date.now() - startedAt > CONFIG.max_ms) || (CONFIG.ticks>0&&state.tick >= CONFIG.ticks)) {
      requestCleanup('bounded experiment finished'); return;
    }
    if(vitals)vitals.step(state.tick);
    const input = (vitals&&!vitals.alive())||(combat&&combat.menuOpen())?{axis:0,jump:false}:
      CONFIG.mode === 'scripted' ? scriptedInput(state.tick) : mailbox.read(Date.now());
    if(vitals&&!vitals.alive())state.vx=0;
    flatPlatforms.capture(owned[0].p);
    // The MFX is a flag/variable bank, not the original velocity driver.
    // Its stair limits remain an explicit collision-adapter policy. Jump and
    // gravity come from the game's actual controller, captured independently.
    const geometry=platformProfile.read();
    state = core.step(state, input, blocked,{...core.DEFAULTS,
      stepHeight:geometry.stepHeight,stepDownHeight:geometry.stepDownHeight,...locomotionProfile.read(),
      ...(combat&&combat.characterMovement()||{})});
    position(owned[0].p, state.x, state.y);
    position(owned[1].p, state.x + owned[1].dx, state.y + owned[1].dy);
    if (combat) combat.step(input,!vitals||vitals.alive());
    if(combat&&vitals&&vitals.alive())combat.checkIncoming(owned[0],state.tick,vitals);
    if(vitals)vitals.draw();
    if(CONFIG.character_checkpoints&&combat&&vitals&&state.tick%600===0){
      const health=vitals.snapshot();
      send({kind:'character_checkpoint',avatar:{schema:'bloodroot.avatar.v1',dat:CONFIG.dat_sha256,
        map_id:CONFIG.map_id,frame_resource:CONFIG.frame_resource,x:state.x,y:state.y,
        hp:health.hp,max_hp:health.max_hp,character:combat.characterCheckpoint()}});
    }
    teammateGuide.draw({p1:p1(),p2:state});
    if(worldVisuals)worldVisuals.capture(state.tick,state);
    if(progress&&state.tick%60===0)send({kind:'progress_snapshot',progress:progress.capture(state.tick)});
    bounds.minX = Math.min(bounds.minX, state.x); bounds.maxX = Math.max(bounds.maxX, state.x);
    bounds.minY = Math.min(bounds.minY, state.y); bounds.maxY = Math.max(bounds.maxY, state.y);
    if (state.tick % 6 === 0) send({kind: 'sample', loop, state, input, original: p1(),
      vitals:vitals?vitals.snapshot():null,
      character:combat?combat.characterSnapshot():null,
      ...(worldVisuals?{visuals:{p1:{...visualState(ptr(CONFIG.visual.addr)),...worldVisuals.style(ptr(CONFIG.visual.addr))},
        p2:{...visualState(owned[1].p),...worldVisuals.style(owned[1].p)}},world:worldVisuals.sample(state)}:{}),
      thread: Process.getCurrentThreadId()});
  } catch (error) {
    send({kind: 'probe_error', error: String(error),stack:error.stack||null});
    cancelled = true;
    if (sameContext()) {
      try {requestCleanup('probe error'); if (!owned.length) finish(reason);}
      catch (cleanupError) {send({kind: 'cleanup_error', error: String(cleanupError)});}
    }
  } finally {busy = false;}
}, onLeave() {
  if (!this.ourFrame || complete || !cleanRequested) return;
  try {
    if (!anyRemaining()) finish(reason);
  } catch (error) {send({kind: 'cleanup_error', error: String(error)});}
}});

// Frame teardown can destroy objects without going through the normal queued
// callback. Restore the same-type links before the native destructor uses them.
const destructionHook = Interceptor.attach(game.base.add(0x26bf0), {onEnter() {
  this.checkCompletion = false;
  if (complete || !owned.length || !game.base.add(0x9e5dc).readPointer().equals(rh)) return;
  const slot = this.context.ecx.toInt32();
  const record = owned.find(o => o.num === slot && inTable(o));
  const originalBeingDestroyed = [CONFIG.body, CONFIG.visual].some(o =>
    o.num === slot && valid(ptr(o.addr), o));
  if ((!record || record.queued) && !originalBeingDestroyed) return;
  try {
    cancelled = true;
    reason = reason || 'native destruction interrupted the experiment';
    cleanRequested = true;
    for (const o of owned) if (inTable(o)) reinsert(o);
    if (record) record.queued = true; // This destructor already owns its removal.
    requestCleanup(reason);
    this.checkCompletion = true;
    send({kind: 'native_destruction', slot, original: originalBeingDestroyed});
  } catch (error) {send({kind: 'cleanup_error', error: String(error)});}
}, onLeave() {
  if (!this.checkCompletion || complete) return;
  try {if (!anyRemaining()) finish(reason);}
  catch (error) {send({kind: 'cleanup_error', error: String(error)});}
}});
rpc.exports = {
  population(packet){
    if(!packet||!Number.isSafeInteger(packet.sequence)||packet.sequence<0||![1,2].includes(packet.players))
      throw new Error('invalid host population update');
    if(packet.sequence<=populationSequence)return false;
    populationSequence=packet.sequence;populationPending={players:packet.players};return true;
  },
  input(packet) {
    if (combat) combat.validate(packet);
    const now=Date.now(), accepted=mailbox.accept(packet,now);
    if (accepted && combat) combat.accept(packet,now);
    return accepted;
  },
  cancel() {cancelled = true; if (!attempted) finish('cancelled before creating native instances');},
  status() {return {attempted, complete, cleanRequested, reason,
    owned: owned.map(o => ({slot: o.num, oi: o.oi, hidden: o.hidden, queued: o.queued}))};},
  stop() {
    if (!complete && owned.length) throw new Error('game-thread cleanup is pending; resume the game');
    if (combat) combat.stop();
    if (vitals) vitals.stop();
    if (worldVisuals) worldVisuals.stop();
    tickHook.detach(); destructionHook.detach();
    return {hooks_detached: true, complete};
  }
};
send({kind: 'ready'});
