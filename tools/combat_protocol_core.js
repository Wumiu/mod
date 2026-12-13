/* Co-op combat wire protocol: schema, bounds and the identity grammar.
 *
 * This is the contract between the native side (which observes the original
 * game) and the host coordinator (which owns the world). It extends the
 * single-target feasibility trial protocol to every enemy the host owns.
 *
 * Two rules are enforced here rather than left to discipline:
 *   1. No message may carry a process address, pointer or HFII template as an
 *      identity. Entity ids must match the registry grammar, and any string
 *      that looks like a hex pointer is rejected outright. The handoff forbids
 *      uploading dereferenceable addresses; a schema check is the only way to
 *      keep that true after the code grows.
 *   2. Nothing may be NaN or infinite. Damage, HP and coordinates are bounded,
 *      so a corrupted read fails the message instead of poisoning host state.
 *
 * Pure logic, no Frida, no I/O. Unit tested in tests/test_combat_protocol_core.cjs.
 */
(function(root){
  'use strict';

  const SCHEMA='bloodroot.coop_combat.v5';
  const ID_RE=/^(placement:\d{1,7}|spawn:\d{1,5}:\d{1,5})$/;
  const KEY_RE=/^[A-Za-z0-9_:.\-\/#]{1,128}$/;
  /* Composite reward keys are produced by combat_authority_core.js as
   * `${key}|${player}`. Both modules are injected into the game as standalone
   * scripts, so the pattern is re-declared here rather than imported;
   * tests/test_combat_protocol_core.cjs asserts the two copies agree. */
  const GRANT_KEY_RE=KEY_RE;
  const GRANT_RE=/^[A-Za-z0-9_:.\-\/#]{1,128}\|[0-7]$/;
  const POINTER_RE=/0x[0-9a-fA-F]{4,}/;
  const HP_BOUND=10000000;
  const DAMAGE_BOUND=100000;

  const integer=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
  const finite=(n,min,max)=>typeof n==='number'&&Number.isFinite(n)&&n>=min&&n<=max;
  const bad=(message)=>{throw new Error(message);};

  function checkIdentity(value,what){
    if(typeof value!=='string'||!ID_RE.test(value))bad(`${what} is not a registry identity`);
    if(POINTER_RE.test(value))bad(`${what} looks like a process address`);
    return value;
  }

  function checkKey(value,what){
    if(typeof value!=='string'||!KEY_RE.test(value))bad(`${what} is not a bounded reward key`);
    if(POINTER_RE.test(value))bad(`${what} looks like a process address`);
    return value;
  }

  /* The wire form of a granted reward: bare key plus the player slot that owns
   * it, so a client cannot smuggle another player's slot inside a key string. */
  function checkGrant(value,what){
    if(typeof value!=='string'||!GRANT_RE.test(value))bad(`${what} is not a composite reward key`);
    if(POINTER_RE.test(value))bad(`${what} looks like a process address`);
    return value;
  }

  /* Deep scan: reject anything that looks like a leaked pointer, including in
   * free-form fields a future change might add. */
  function assertNoPointers(value,path){
    if(typeof value==='string'){
      if(POINTER_RE.test(value))bad(`possible process address at ${path}: ${value}`);
      return;
    }
    if(Array.isArray(value)){
      if(value.length>4096)bad(`array at ${path} exceeds bound`);
      value.forEach((item,index)=>assertNoPointers(item,`${path}[${index}]`));
      return;
    }
    if(value&&typeof value==='object'){
      for(const key of Object.keys(value))assertNoPointers(value[key],`${path}.${key}`);
    }
  }

  function pose(p,cfg,what){
    if(!p||typeof p!=='object')bad(`${what} pose missing`);
    if(!integer(p.x,-4096,cfg.width+4096)||!integer(p.y,-4096,cfg.height+4096))
      bad(`${what} pose coordinates out of range`);
    if(!integer(p.animation,0,4095)||!integer(p.direction,0,31)||!integer(p.frame,0,65535))
      bad(`${what} pose animation fields out of range`);
    if(!finite(p.scale_x,-64,64)||!finite(p.scale_y,-64,64)||
       Math.abs(p.scale_x)<0.001||Math.abs(p.scale_y)<0.001||!finite(p.angle,-36000,36000))
      bad(`${what} pose scale/angle out of range`);
    return p;
  }

  const SNAPSHOT_KEYS='ack,character,enemies,hits,pose,resource,role,schema,sequence,session';
  const AUTHORITY_KEYS='consumed,entities,epoch,grants,revision,schema,session';
  const ENEMY_KEYS='hp,id,oi,revision,state,x,y';
  const HIT_KEYS='damage,id,sequence,weapon';
  const CHARACTER_KEYS='attributes,category,equipment,hp,mp,weapon';
  const STATES=['alive','dead','corpse','absorbed','expired'];

  const sorted=(o)=>Object.keys(o).sort().join(',');

  /* Client/host -> host: what this process observed, plus its hit intents. */
  function validateSnapshot(data,cfg,expectedRole){
    if(!data||typeof data!=='object')bad('combat snapshot missing');
    // The no-addresses rule is checked before the shape rules on purpose: a
    // field a future change adds without a validator must still never be able
    // to carry a dereferenceable process address off the machine.
    assertNoPointers(data,'snapshot');
    if(sorted(data)!==SNAPSHOT_KEYS)bad('combat snapshot key set differs');
    if(data.schema!==SCHEMA)bad('combat snapshot schema differs');
    if(data.session!==cfg.session)bad('combat snapshot belongs to another session');
    if(data.role!==expectedRole)bad('combat snapshot role differs');
    if(data.resource!==cfg.frame_resource)bad('combat snapshot resource differs');
    if(!integer(data.sequence,0,Number.MAX_SAFE_INTEGER))bad('combat snapshot sequence out of range');
    if(!integer(data.ack,0,Number.MAX_SAFE_INTEGER))bad('combat snapshot ack out of range');
    if(!Array.isArray(data.enemies)||data.enemies.length>cfg.max_entities)
      bad('combat snapshot enemy list exceeds bound');
    const seen=new Set();
    for(const e of data.enemies){
      if(!e||sorted(e)!==ENEMY_KEYS)bad('combat enemy key set differs');
      checkIdentity(e.id,'combat enemy id');
      if(seen.has(e.id))bad('duplicate combat enemy id');
      seen.add(e.id);
      if(!integer(e.oi,0,32767))bad('combat enemy oi out of range');
      if(!integer(e.x,-4096,cfg.width+4096)||!integer(e.y,-4096,cfg.height+4096))
        bad('combat enemy coordinates out of range');
      if(!finite(e.hp,-HP_BOUND,HP_BOUND))bad('combat enemy hp is not finite');
      if(!STATES.includes(e.state))bad('combat enemy state unknown');
      if(!integer(e.revision,0,Number.MAX_SAFE_INTEGER))bad('combat enemy revision out of range');
    }
    if(!Array.isArray(data.hits)||data.hits.length>cfg.max_hits)
      bad('combat hit queue exceeds bound');
    let last=0;
    for(const h of data.hits){
      if(!h||sorted(h)!==HIT_KEYS)bad('combat hit key set differs');
      checkIdentity(h.id,'combat hit target');
      if(!integer(h.sequence,1,Number.MAX_SAFE_INTEGER))bad('combat hit sequence out of range');
      if(h.sequence<=last)bad('combat hit order differs');
      last=h.sequence;
      if(!finite(h.damage,0,DAMAGE_BOUND))bad('combat hit damage out of range');
      if(!integer(h.weapon,0,65535))bad('combat hit weapon out of range');
    }
    const c=data.character;
    if(!c||sorted(c)!==CHARACTER_KEYS)bad('combat character key set differs');
    if(!integer(c.weapon,0,65535)||!finite(c.category,-65536,65536)||
       !finite(c.hp,-2147483648,HP_BOUND)||!finite(c.mp,-100000,HP_BOUND))
      bad('combat character values out of range');
    if(!Array.isArray(c.attributes)||c.attributes.length!==6||c.attributes.some(n=>!integer(n,1,99)))
      bad('combat character attributes out of range');
    if(!Array.isArray(c.equipment)||c.equipment.length!==14||c.equipment.some(n=>!integer(n,0,65535)))
      bad('combat character equipment out of range');
    pose(data.pose,cfg,'combat snapshot');
    return data;
  }

  /* Host -> everyone: the authoritative world state delta. */
  function validateAuthority(data,cfg){
    if(!data||typeof data!=='object')bad('authority message missing');
    assertNoPointers(data,'authority');
    if(sorted(data)!==AUTHORITY_KEYS)bad('authority key set differs');
    if(data.schema!==SCHEMA)bad('authority schema differs');
    if(data.session!==cfg.session)bad('authority belongs to another session');
    if(!integer(data.epoch,0,Number.MAX_SAFE_INTEGER))bad('authority epoch out of range');
    if(data.epoch!==cfg.epoch)bad('authority epoch differs from the local encounter');
    if(!integer(data.revision,0,Number.MAX_SAFE_INTEGER))bad('authority revision out of range');
    if(!Array.isArray(data.entities)||data.entities.length>cfg.max_entities)
      bad('authority entity list exceeds bound');
    const seen=new Set();
    for(const e of data.entities){
      if(!e||sorted(e)!=='hp,id,revision,state')bad('authority entity key set differs');
      checkIdentity(e.id,'authority entity id');
      if(seen.has(e.id))bad('duplicate authority entity id');
      seen.add(e.id);
      if(!finite(e.hp,-HP_BOUND,HP_BOUND))bad('authority hp is not finite');
      if(!STATES.includes(e.state))bad('authority state unknown');
      if(!integer(e.revision,0,Number.MAX_SAFE_INTEGER))bad('authority revision out of range');
    }
    if(!Array.isArray(data.consumed)||data.consumed.length>cfg.max_entities)
      bad('authority consumed list exceeds bound');
    for(const c of data.consumed){
      if(!c||sorted(c)!=='id,player')bad('authority consumed key set differs');
      checkIdentity(c.id,'authority consumed id');
      if(!integer(c.player,0,7))bad('authority consumed player out of range');
    }
    if(!Array.isArray(data.grants)||data.grants.length>4096)bad('authority grant list exceeds bound');
    for(const g of data.grants)checkGrant(g,'authority grant key');
    return data;
  }

  /* A client may only propose; the fields it is allowed to send are fixed. */
  function hitIntent(target,player,sequence,damage,weapon){
    checkIdentity(target,'hit intent target');
    if(!integer(player,0,7))bad('hit intent player out of range');
    if(!integer(sequence,1,Number.MAX_SAFE_INTEGER))bad('hit intent sequence out of range');
    if(!finite(damage,0,DAMAGE_BOUND))bad('hit intent damage out of range');
    if(!integer(weapon,0,65535))bad('hit intent weapon out of range');
    return {id:target,sequence,damage,weapon};
  }

  const api={SCHEMA,ID_RE,KEY_RE,GRANT_KEY_RE,GRANT_RE,POINTER_RE,STATES,HP_BOUND,DAMAGE_BOUND,
             checkIdentity,checkKey,checkGrant,assertNoPointers,pose,
             validateSnapshot,validateAuthority,hitIntent};
  root.CombatProtocolCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
