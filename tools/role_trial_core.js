/* Protocol and nonlethal authority for the original-role feasibility trial.
 * This is a bounded same-resource experiment, not a production combat server. */
(function(root){
  'use strict';
  const SCHEMA='bloodroot.original_role_trial.v1';
  const finite=(n,min,max)=>typeof n==='number'&&Number.isFinite(n)&&n>=min&&n<=max;
  const integer=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
  const KEY_FIELDS=['session_id','resource','host_epoch','client_epoch','combat_generation','channel','sequence'];
  const TERMINAL=new Set(['committed','rejected','cancelled','superseded_by_snapshot']);
  const PACKET_KEYS=['absorption','ack','active_keys','attacks','bars','casts','character','combat_generation','dat','effects','enemies','epoch','facts','hits','pose','receipts','resource','role','schema','sequence','target_pose','trial','weapons'];
  const CHAR_KEYS=['attributes','category','currency','equipment','hp','inventory','item_state','level','max_hp','max_mp','mp','skill_rewards','weapon'];
  const WEAPON_KEYS=['angle','animation','direction','frame','hfii','layer','oi','scale_x','scale_y','x','y'];
  const EFFECT_BASE_KEYS=['angle','animation','direction','frame','hfii','id','layer','oi','scale_x','scale_y','x','y'];
  const EFFECT_SKILL_KEYS=['angle','animation','direction','frame','hfii','id','layer','oi','scale_x','scale_y','skill','x','y'];
  const EFFECT_SKILL_ORB_KEYS=['angle','animation','direction','frame','hfii','id','layer','oi','orb_use','scale_x','scale_y','skill','x','y'];
  const ORB_USE_KEYS=['id','shatter','use'];
  const LIGHT_ORB_MAX_USE=10;
  const TARGET_POSE_4=['body_x','body_y','proxy_x','proxy_y'];
  const TARGET_POSE_6=['body_x','body_y','cam_x','cam_y','proxy_x','proxy_y'];
  const ROOT_SYNC_KEYS=['dir','group','x','y'];
  const REG_HITBOX_KEYS=['active','anim','dir','dmg','frame','oi','poise','x','y'];
  const VISUAL_POSE_KEYS=['angle','animation','direction','frame','scale_x','scale_y','x','y'];
  const SPAWN_KEYS=['event_point','generation','kind','ordinal','parent_id'];
  const BOSS_STATE_ALLOWED=new Set(['carrier_state','companions','config_av13','config_av8','config_flags','form_av','form_flags','gate_locked','hitboxes','in_cutscene','projectiles','vis_effect','vis_effect_param','vis_visible']);
  const BOSS_STATE_REQUIRED=['config_av13','config_av8','form_flags','gate_locked'];
  const ENCOUNTER_BOSS_STATE_ALLOWED=new Set(['hitboxes','projectiles']);
  const BOSS_HITBOX_ALLOWED=new Set(['av10','av14','av2','av9','disabled','dmg','oi','poise','pose']);
  const BOSS_PROJECTILE_KEYS=['angle','dir','oi','seq','x','y'];
  const BOSS_COMPANION_KEYS=['oi','pose'];
  const ATTACK_KEYS=[...KEY_FIELDS,'group','hfii','layer','oi','target','x','y'];
  const CANCEL_ATTACK_KEYS=[...KEY_FIELDS,'target','cancelled'];
  const HIT_KEYS=[...KEY_FIELDS,'damage','target','weapon'];
  const SKILL_KEYS=['cast_id','caster','object_key','parent_key','source_group'];
  const ENEMY_BASE_STD=['hp','id','layer','oi','x','y'];
  const ENEMY_BASE_LIFE=['absorbed','flags','hp','id','layer','oi','phase','state','x','y'];
  const hasOwn=Object.prototype.hasOwnProperty;
  function hasExactKeys(obj,expected){
    if(!obj||typeof obj!=='object')return false;
    let count=0;
    for(const k in obj)if(hasOwn.call(obj,k))count++;
    if(count!==expected.length)return false;
    for(let i=0;i<expected.length;i++)if(!hasOwn.call(obj,expected[i]))return false;
    return true;
  }
  const cfgCache=new WeakMap();
  function cfgIndex(cfg){
    const mArr=cfg.markers||[],eArr=cfg.encounters||[],wArr=cfg.wave_spawners||[],bArr=cfg.normal_bosses||[];
    const wiArr=cfg.weapon_images||[],etArr=cfg.effect_templates||[],barArr=cfg.bar_templates||[];
    const sbArr=(cfg.player_effects&&cfg.player_effects.births)||[];
    const remArr=cfg.encounter_rematch_applications||[];
    const sig=mArr.length+'|'+eArr.length+'|'+wArr.length+'|'+bArr.length+'|'+wiArr.length+'|'+etArr.length+'|'+barArr.length+'|'+sbArr.length+'|'+remArr.length;
    const prev=cfgCache.get(cfg);
    if(prev&&prev.sig===sig&&prev.mArr===mArr&&prev.eArr===eArr&&prev.wArr===wArr&&prev.bArr===bArr&&prev.wiArr===wiArr&&prev.etArr===etArr&&prev.barArr===barArr&&prev.sbArr===sbArr&&prev.remArr===remArr)return prev;
    const markers=new Set(),markerById=new Map();
    for(let i=0;i<mArr.length;i++){const m=mArr[i];markers.add(m.id);markerById.set(m.id,m);}
    const encounterById=new Map();for(let i=0;i<eArr.length;i++)encounterById.set(eArr[i].encounter_id,eArr[i]);
    const waveById=new Map();for(let i=0;i<wArr.length;i++)waveById.set(wArr[i].spawner_id,wArr[i]);
    const normalBossById=new Map();for(let i=0;i<bArr.length;i++)normalBossById.set(bArr[i].boss_id,bArr[i]);
    const weaponImages=new Map();for(let i=0;i<wiArr.length;i++)weaponImages.set(wiArr[i].oi,wiArr[i]);
    const templates=new Map();for(let i=0;i<etArr.length;i++)templates.set(etArr[i].hfii,etArr[i].oi);
    const barOis=new Set();for(let i=0;i<barArr.length;i++)barOis.add(barArr[i].oi);
    const skillBirthKeys=new Set();for(let i=0;i<sbArr.length;i++){const b=sbArr[i];skillBirthKeys.add(b.source_group+':'+b.oi+':'+b.hfii);}
    const entry={sig,mArr,eArr,wArr,bArr,wiArr,etArr,barArr,sbArr,remArr,markers,markerById,encounterById,waveById,normalBossById,weaponImages,templates,barOis,skillBirthKeys};
    cfgCache.set(cfg,entry);return entry;
  }
  function operationKey(cfg,channel,sequence,peerEpoch,generation){
   if(channel!=='hit'&&channel!=='attack')throw new Error('invalid operation channel');
   const key={session_id:cfg.trial,resource:cfg.frame_resource,
    host_epoch:cfg.role==='host'?cfg.epoch:peerEpoch,client_epoch:cfg.role==='client'?cfg.epoch:peerEpoch,
    combat_generation:generation,channel,sequence};
   validateKey(key,cfg,peerEpoch,generation,channel);return key;
  }
  function keyOf(row){const key={};for(const name of KEY_FIELDS)key[name]=row&&row[name];return key;}
  function identity(key){return KEY_FIELDS.map(name=>String(key[name])).join('|');}
  function validateKey(key,cfg,peerEpoch,generation,channel){
   if(!hasExactKeys(key,KEY_FIELDS))throw new Error('incomplete operation key');
   const expected=cfg?{session_id:cfg.trial,resource:cfg.frame_resource,
    host_epoch:cfg.role==='host'?cfg.epoch:peerEpoch,client_epoch:cfg.role==='client'?cfg.epoch:peerEpoch,
    combat_generation:generation,channel,sequence:key.sequence}:null;
   if(key.channel!=='hit'&&key.channel!=='attack'||channel&&key.channel!==channel||
    !integer(key.resource,0,4095)||!integer(key.host_epoch,1,Number.MAX_SAFE_INTEGER)||
    !integer(key.client_epoch,1,Number.MAX_SAFE_INTEGER)||!integer(key.combat_generation,1,Number.MAX_SAFE_INTEGER)||
    !integer(key.sequence,1,Number.MAX_SAFE_INTEGER)||typeof key.session_id!=='string'||!key.session_id)throw new Error('invalid operation key');
   if(expected)for(const name of KEY_FIELDS)if(key[name]!==expected[name])throw new Error('stale operation key');
   return key;
  }
  function makeReceipt(operation,outcome,receipt,reason){
   if(!TERMINAL.has(outcome)||outcome==='superseded_by_snapshot')throw new Error('invalid operation receipt outcome');
   return {...keyOf(operation),outcome,receipt:String(receipt||''),reason:String(reason||'').slice(0,200)};
  }
  function validateReceipt(row,cfg,peerEpoch,generation,channel){
   if(!row||!TERMINAL.has(row.outcome)||row.outcome==='superseded_by_snapshot'||
    typeof row.receipt!=='string'||!row.receipt||typeof row.reason!=='string')throw new Error('invalid operation receipt');
   validateKey(keyOf(row),cfg,peerEpoch,generation,channel);return row;
  }
  class OperationJournal{
   constructor(sessionId){if(!sessionId)throw new Error('operation session required');this.sessionId=sessionId;this.rows=new Map();}
   register(operation){
    const key=keyOf(operation);validateKey(key);if(key.session_id!==this.sessionId)throw new Error('operation session differs');
    const id=identity(key);if(this.rows.has(id))throw new Error('duplicate operation');
    const row={operation:{...operation},outcome:'awaiting_reconciliation',receipt:null,reason:null,snapshot_id:null};this.rows.set(id,row);return row;
   }
   resolve(receipt){
    validateReceipt(receipt);const id=identity(receipt),row=this.rows.get(id);if(!row)throw new Error('unknown operation receipt');
    if(row.outcome!=='awaiting_reconciliation'&&(row.outcome!==receipt.outcome||row.receipt!==receipt.receipt))throw new Error('conflicting operation receipt');
    row.outcome=receipt.outcome;row.receipt=receipt.receipt;row.reason=receipt.reason;return row;
   }
   closeGeneration(generation,reason){
    for(const row of this.rows.values())if(row.operation.combat_generation===generation&&row.outcome==='awaiting_reconciliation'){
     if(row.operation.channel==='attack'){row.outcome='cancelled';row.receipt='closed:'+identity(row.operation);}
     row.reason=String(reason||'generation closed').slice(0,200);
    }
   }
   applySnapshot(snapshotId,checksum,committed){
    if(!snapshotId||!checksum)throw new Error('snapshot identity required');const ids=new Set((committed||[]).map(identity));
    for(const [id,row]of this.rows)if(row.outcome==='awaiting_reconciliation'){
     if(ids.has(id)){row.outcome='committed';row.receipt=snapshotId;}
     else if(row.operation.channel==='hit'){row.outcome='superseded_by_snapshot';row.snapshot_id=snapshotId;row.reason=checksum;}
     else{row.outcome='cancelled';row.receipt=snapshotId;row.snapshot_id=snapshotId;}
    }
   }
   summary(){const counts={awaiting_reconciliation:0,committed:0,rejected:0,cancelled:0,superseded_by_snapshot:0};
    for(const row of this.rows.values())counts[row.outcome]++;
    return{operations:this.rows.size,counts,complete:counts.awaiting_reconciliation===0,
     unresolved:[...this.rows.values()].filter(r=>r.outcome==='awaiting_reconciliation').map(r=>({...keyOf(r.operation),target:r.operation.target,outcome:r.outcome,reason:r.reason}))};}
  }
  function pose(p,cfg){
    if(!p||!integer(p.x,-4096,cfg.width+4096)||!integer(p.y,-4096,cfg.height+4096)||
      !integer(p.animation,0,4095)||!integer(p.direction,0,31)||!integer(p.frame,0,65535)||
      !finite(p.scale_x,-64,64)||!finite(p.scale_y,-64,64)||Math.abs(p.scale_x)<0.001||Math.abs(p.scale_y)<0.001||!finite(p.angle,-36000,36000))throw new Error('invalid original-role pose');
    return p;
  }
  function validateRegularHitboxes(list,cfg){
    if(!Array.isArray(list)||list.length>4)throw new Error('invalid regular enemy hitboxes');
    for(const hb of list){
      if(!hasExactKeys(hb,REG_HITBOX_KEYS)||!integer(hb.oi,1,32767)||
        !integer(hb.x,-4096,cfg.width+4096)||!integer(hb.y,-4096,cfg.height+4096)||
        !integer(hb.dir,0,31)||typeof hb.active!=='boolean'||
        !integer(hb.anim,-1,4095)||!integer(hb.frame,-1,65535)||
        !finite(hb.dmg,-100000,100000)||!finite(hb.poise,-100000,100000))throw new Error('invalid regular enemy hitboxes');
    }
  }
  function validateBossHitboxes(list,cfg){
    if(!Array.isArray(list)||list.length>8)throw new Error('invalid normal boss state');
    for(const hb of list){
      if(!hb||typeof hb!=='object'||!integer(hb.oi,1,32767)||typeof hb.disabled!=='boolean'||
        !finite(hb.dmg,-100000,100000)||!finite(hb.poise,-100000,100000)||
        !hasExactKeys(hb.pose,VISUAL_POSE_KEYS))throw new Error('invalid normal boss state');
      for(const k in hb){
        if(!hasOwn.call(hb,k))continue;
        if(!BOSS_HITBOX_ALLOWED.has(k))throw new Error('invalid normal boss state');
      }
      if((hb.av2!==undefined&&!finite(hb.av2,-100000,100000))||
        (hb.av9!==undefined&&!finite(hb.av9,-100000,100000))||
        (hb.av10!==undefined&&!finite(hb.av10,-100000,100000))||
        (hb.av14!==undefined&&!finite(hb.av14,-100000,100000)))throw new Error('invalid normal boss state');
      pose(hb.pose,cfg);
    }
  }
  function validateBossProjectiles(list,cfg){
    if(!Array.isArray(list)||list.length>24)throw new Error('invalid normal boss state');
    for(const pr of list){
      if(!hasExactKeys(pr,BOSS_PROJECTILE_KEYS)||!integer(pr.seq,1,Number.MAX_SAFE_INTEGER)||
        !integer(pr.oi,1,32767)||!integer(pr.x,-4096,cfg.width+4096)||!integer(pr.y,-4096,cfg.height+4096)||
        !integer(pr.dir,0,31)||!finite(pr.angle,-36000,36000))throw new Error('invalid normal boss state');
    }
  }
  function validateBossCompanions(list,cfg){
    if(!Array.isArray(list)||list.length>16)throw new Error('invalid normal boss state');
    for(const cp of list){
      if(!hasExactKeys(cp,BOSS_COMPANION_KEYS)||!integer(cp.oi,1,32767)||
        !hasExactKeys(cp.pose,VISUAL_POSE_KEYS))throw new Error('invalid normal boss state');
      pose(cp.pose,cfg);
    }
  }
  function characterObservation(c){
    /* Name the exact failing field so a legitimate maxed save (e.g. a graduation
     * save) is diagnosed instead of rejected with an opaque error. Bounds match
     * the audited original character engine (character_core.js); currency uses
     * the game's full 32-bit blood limit, not an artificial tighter cap. */
    const fail=(field,value,reason)=>{throw new Error('invalid native character observation: '+field+'='+JSON.stringify(value)+' ('+reason+')');};
    if(!c||typeof c!=='object')fail('character',c,'missing');
    if(!hasExactKeys(c,CHAR_KEYS))fail('keys',Object.keys(c).sort(),'unexpected field set');
    if(!integer(c.weapon,0,65535))fail('weapon',c.weapon,'integer 0..65535');
    if(!finite(c.category,-65536,65536))fail('category',c.category,'-65536..65536');
    if(!finite(c.hp,-2147483648,10000000))fail('hp',c.hp,'-2147483648..10000000');
    if(!finite(c.max_hp,1,10000000))fail('max_hp',c.max_hp,'1..10000000');
    if(c.hp>c.max_hp)fail('hp',c.hp,'exceeds max_hp '+c.max_hp);
    if(!finite(c.mp,-100000,10000000))fail('mp',c.mp,'-100000..10000000');
    if(!finite(c.max_mp,0,10000000))fail('max_mp',c.max_mp,'0..10000000');
    if(c.mp>c.max_mp)fail('mp',c.mp,'exceeds max_mp '+c.max_mp);
    // Level is global 62 = (sum of the six attributes) - 5 (audited level group).
    // Each attribute caps at 99, so the legitimate level range is 1..589, not 1..99.
    if(!integer(c.level,1,589))fail('level',c.level,'integer 1..589');
    if(!Array.isArray(c.attributes)||c.attributes.length!==6)fail('attributes',c.attributes,'6 entries');
    for(let i=0;i<6;i++){const n=c.attributes[i];if(!integer(n,1,99))fail('attributes['+i+']',n,'integer 1..99');}
    if(!Array.isArray(c.equipment)||c.equipment.length!==14)fail('equipment',c.equipment,'14 entries');
    for(let i=0;i<14;i++){const n=c.equipment[i];if(!integer(n,0,65535))fail('equipment['+i+']',n,'integer 0..65535');}
    if(!finite(c.currency,0,2147483647))fail('currency',c.currency,'0..2147483647');
    if(!Array.isArray(c.skill_rewards)||(c.skill_rewards.length!==7&&c.skill_rewards.length!==14))fail('skill_rewards',c.skill_rewards,'7 or 14 entries');
    for(let i=0;i<c.skill_rewards.length;i++){const n=c.skill_rewards[i];if(!integer(n,0,65535))fail('skill_rewards['+i+']',n,'integer 0..65535');}
    if(!Array.isArray(c.inventory)||c.inventory.length!==150)fail('inventory',c.inventory,'150 entries');
    for(let i=0;i<150;i++){const n=c.inventory[i];if(!integer(n,0,65535))fail('inventory['+i+']',n,'integer 0..65535');}
    if(!Array.isArray(c.item_state)||c.item_state.length!==50)fail('item_state',c.item_state,'50 entries');
    for(let i=0;i<50;i++){const n=c.item_state[i];if(!integer(n,0,65535))fail('item_state['+i+']',n,'integer 0..65535');}
  }
  /* The caster/target can disappear while a command is waiting for a receipt.
   * Only resolve its compiled spawn point and ordinal. Never arm it from
   * this identity, or let a withdrawn attack carry executable parameters. */
  function queuedTarget(id,idx,cfg){
    if(typeof id!=='string'||id.length>512||!id.startsWith('dynamic:'))return false;
    const tagEnd=id.indexOf(':',8),cut=id.lastIndexOf(':native:'),end=id.lastIndexOf(':');
    if(tagEnd<0||cut<=tagEnd+1||end<=cut)return false;
    const tag=id.slice(8,tagEnd),key=id.slice(tagEnd+1,cut),ordinal=Number(id.slice(end+1));
    if(!integer(ordinal,0,tag==='dynamic'?127:1000000))return false;
    const atSource=a=>id==='dynamic:'+tag+':'+key+':native:'+a.source_group+':'+a.action_offset+':'+ordinal;
    if(tag==='wave'){
      const spawn=idx.waveById.get(key);
      return !!spawn&&(spawn.spawn_actions||[]).some(atSource);
    }
    if(tag==='boss'){
      const boss=idx.normalBossById.get(key);
      return !!boss&&(boss.combat_birth_groups||[]).some(atSource);
    }
    if(tag!=='dynamic')return false;
    const enc=idx.encounterById.get(key);
    if(!enc||!enc.native_plan)return false;
    return enc.native_plan.applications.some(a=>a.groups.some(atSource))||
      (cfg.encounter_rematch_applications||[]).some(a=>a&&a.encounter_id===key&&a.groups.some(atSource));
  }
  const LEVER_PACKET_KEYS=[...PACKET_KEYS,'r9_lower_lever'];
  const ORB_USES_PACKET_KEYS=[...PACKET_KEYS,'orb_uses'];
  const LEVER_ORB_PACKET_KEYS=[...PACKET_KEYS,'r9_lower_lever','orb_uses'];
  function validate(data,cfg,expectedRole,peerEpoch){
    if(data&&data.combat_generation===undefined)data.combat_generation=0;
    /* Feature switches are local native capabilities, not wire identity. Every
     * lifetime emits the same fields so resource 9 (death/absorption) can talk
     * to resource 10 (nonlethal) without an asymmetric schema rejection. */
    const lever=data&&data.r9_lower_lever===true&&data.resource===9&&(cfg.sync_mode==='shared'||cfg.sync_mode==='coop');
    const hasOrbUses=!!(data&&hasOwn.call(data,'orb_uses'));
    const expectedPacketKeys=lever?(hasOrbUses?LEVER_ORB_PACKET_KEYS:LEVER_PACKET_KEYS):(hasOrbUses?ORB_USES_PACKET_KEYS:PACKET_KEYS);
    if(!hasExactKeys(data,expectedPacketKeys)||data.schema!==SCHEMA||data.trial!==cfg.trial||data.role!==expectedRole||
      data.dat!==cfg.dat_sha256||!integer(data.combat_generation,0,Number.MAX_SAFE_INTEGER)||!integer(data.resource,0,4095)||!integer(data.epoch,1,Number.MAX_SAFE_INTEGER)||!integer(data.sequence,0,Number.MAX_SAFE_INTEGER)||!integer(data.ack,0,Number.MAX_SAFE_INTEGER))throw new Error('original-role trial identity differs');
    if(hasOrbUses){
      if(!Array.isArray(data.orb_uses)||!data.orb_uses.length||data.orb_uses.length>64)throw new Error('invalid light orb usage list');
      const seenOrbs=new Set();
      for(const row of data.orb_uses){
        if(!row||!hasExactKeys(row,ORB_USE_KEYS)||!integer(row.id,1,Number.MAX_SAFE_INTEGER)||seenOrbs.has(row.id)||
          !finite(row.use,0,1000)||typeof row.shatter!=='boolean'||(row.use<=0&&!row.shatter))throw new Error('invalid light orb usage entry');
        seenOrbs.add(row.id);
      }
    }
    if(!Array.isArray(data.receipts)||data.receipts.length>256)throw new Error('operation receipt list exceeds bound');
    /* The executor acknowledges the peer's operation: the host settles hit
     * intents, while the client replays host enemy attacks. */
    for(const receipt of data.receipts){validateReceipt(receipt);if(receipt.channel!==(expectedRole==='host'?'hit':'attack'))throw new Error('wrong role exported operation receipt');}
    /* Split-map packets carry coordinates in the sender's frame (e.g. R13
     * flooded research wing width=38400 or R14 clock tower height=10208 while
     * the receiver is still on R9 width=19200, height=5120). Enforce exact
     * local frame bounds on same-resource packets and the maximum gameplay
     * canvas envelope (65536x65536) across split maps. */
    const sameResource=data.resource===cfg.frame_resource;
    const poseBounds=sameResource?cfg:{width:Math.max(cfg.width,65536),height:Math.max(cfg.height,65536)};
    pose(data.pose,poseBounds);
    if(data.target_pose!==null){
      const p=data.target_pose;
      const hasCam=hasExactKeys(p,TARGET_POSE_6);
      if(!p||(!hasCam&&!hasExactKeys(p,TARGET_POSE_4))||
        !integer(p.body_x,-4096,poseBounds.width+4096)||!integer(p.proxy_x,-4096,poseBounds.width+4096)||
        !integer(p.body_y,-4096,poseBounds.height+4096)||!integer(p.proxy_y,-4096,poseBounds.height+4096)||
        hasCam&&(!integer(p.cam_x,-4096,poseBounds.width+4096)||!integer(p.cam_y,-4096,poseBounds.height+4096)))throw new Error('invalid original targeting coordinates');
    }
    if(!Array.isArray(data.casts)||data.casts.length>4)throw new Error('attack intent queue exceeds bound');
    if(expectedRole==='host'&&data.casts.length)throw new Error('host cannot export client attack intents');
    const c=data.character;
    characterObservation(c);
    /* Null means disabled; undefined or a wrong container is never a valid
     * cross-resource placeholder. Resource-specific contents are checked below. */
    if(data.absorption!==null&&!Array.isArray(data.absorption)||data.bars!==null&&!Array.isArray(data.bars)||
      data.facts!==null&&(!data.facts||typeof data.facts!=='object'||Array.isArray(data.facts)))throw new Error('invalid optional snapshot field shape');
    /* Split maps: everything after this point describes a world this side cannot
     * address -- its enemy identities, effects and hit intents belong to another
     * frame. Identity, pose and character are still checked above; the rest is
     * accepted as opaque and dropped by syncPeer. */
    /* Standing/crouching weapon sprites travel with the avatar. Another map's
     * handles are not templates on this frame, so only the length is checked
     * until the resources match. */
    if(!Array.isArray(data.weapons)||data.weapons.length>2)throw new Error('invalid weapon image list');
    if(!sameResource)return data;
    const idx=cfgIndex(cfg);
    const {markers,markerById,encounterById,waveById,normalBossById,weaponImages,templates,barOis,skillBirthKeys}=idx;
    let dynamicRows=null;
    if(Array.isArray(data.enemies)){
      for(let i=0;i<data.enemies.length;i++){
        const e=data.enemies[i];
        if(e&&e.spawn!==undefined){if(!dynamicRows)dynamicRows=new Map();dynamicRows.set(e.id,e);}
      }
    }
    const knownTarget=id=>markers.has(id)||(dynamicRows!==null&&dynamicRows.has(id));
    let lastCast=0;for(const c of data.casts){HostAttackTrialCore.validate(c,cfg);if(c.sequence<=lastCast)throw new Error('attack intent order differs');lastCast=c.sequence;}
    const seenWeapons=new Set();
    for(const w of data.weapons){
      const template=weaponImages.get(w&&w.oi);
      if(!hasExactKeys(w,WEAPON_KEYS)||!template||seenWeapons.has(w.oi)||w.hfii!==template.hfii||w.layer!==template.layer)throw new Error('invalid weapon image');
      pose(w,cfg);seenWeapons.add(w.oi);
    }
    /* Static placements and source-created encounter entities share one bounded
     * target namespace. A dynamic target must also have a current entity row;
     * coordinates, slot numbers and encounter revisions never mint identity. */
    const dynamicBound=encounterById.size*128+waveById.size*32+normalBossById.size*8;
    if(!Array.isArray(data.active_keys)||data.active_keys.length>markers.size+dynamicBound)throw new Error('trial target list exceeds compiled placement bound');
    const active=new Set();
    for(const key of data.active_keys){
      if(!knownTarget(key)||active.has(key))throw new Error('unbound trial target');
      active.add(key);
    }
    if(data.absorption!==null){
      /* Client rows are requests; host rows are the sole authoritative commits.
       * Both use the same bounded, per-corpse idempotent wire representation. */
      if(!cfg.absorption_proof||!Array.isArray(data.absorption)||data.absorption.length>64)throw new Error('invalid absorption entry list');
      const committed=new Set();
      for(const a of data.absorption){
        if(!a||Object.keys(a).sort().join(',')!=='amount,sequence,target'||a.sequence!==1||a.amount!==20||
          !markers.has(a.target)||!active.has(a.target)||committed.has(a.target))throw new Error('invalid absorption entry');
        committed.add(a.target);
      }
    }
    const maxHits=Number.isInteger(cfg.max_pending_hits)?cfg.max_pending_hits:64;
    const maxAttacks=Number.isInteger(cfg.max_attack_outbox)?cfg.max_attack_outbox:8;
    const selfValidation=cfg.role===expectedRole&&peerEpoch!==undefined;
    const expectedHostEpoch=expectedRole==='host'?data.epoch:(selfValidation?peerEpoch:cfg.epoch);
    const expectedClientEpoch=expectedRole==='client'?data.epoch:(selfValidation?peerEpoch:cfg.epoch);
    if(!Array.isArray(data.enemies)||data.enemies.length>markers.size+dynamicBound||!Array.isArray(data.effects)||data.effects.length>1024||!Array.isArray(data.hits)||data.hits.length>maxHits)throw new Error('original-role snapshot exceeds bound');
    if(data.facts!==null){
      if(expectedRole!=='host'||!cfg.world_facts)throw new Error('client cannot export world facts');
      WorldFactsCore.validate(data.facts,cfg.fact_max_index);
    }
    if(data.bars!==null){
      if(expectedRole!=='host'||!cfg.boss_bars||!Array.isArray(data.bars)||data.bars.length>13)throw new Error('invalid Boss bar list');
      const seen=new Set();
      for(const bar of data.bars){
        if(!bar||!Number.isInteger(bar.id)||seen.has(bar.id)||!Number.isInteger(bar.layer)||bar.layer<0||bar.layer>31||
           !barOis.has(bar.id))throw new Error('invalid Boss bar identity');
        CounterVisualCore.validate(bar,cfg.width,cfg.height);seen.add(bar.id);
      }
    }
    /* Enemy attack intents: the host reports what an armed enemy just created so
     * the peer can play the same attack natively instead of running its own AI.
     * Only the host may populate this list; the peer answers with an empty one. */
    if(!Array.isArray(data.attacks)||data.attacks.length>maxAttacks)throw new Error('enemy attack intent list exceeds bound');
    if(expectedRole==='client'&&data.attacks.length)throw new Error('client cannot export enemy attack intents');
    let attackSequence=0;
    for(const a of data.attacks){
      const withdrawn=a&&a.cancelled===true;
      if(!hasExactKeys(a,withdrawn?CANCEL_ATTACK_KEYS:ATTACK_KEYS)||a.sequence<=attackSequence||
        (withdrawn?(active.has(a.target)||!queuedTarget(a.target,idx,cfg)):
        (!knownTarget(a.target)||!active.has(a.target)||!integer(a.group,0,0x40000000)||
        !integer(a.oi,0,32767)||!integer(a.hfii,0,65535)||!integer(a.layer,0,31)||
        !integer(a.x,-4096,cfg.width+4096)||!integer(a.y,-4096,cfg.height+4096))))throw new Error('invalid enemy attack intent');
      validateKey(keyOf(a),null,null,null,'attack');
      if(a.session_id!==data.trial||a.resource!==data.resource||a.combat_generation!==data.combat_generation||
        a.host_epoch!==expectedHostEpoch||a.client_epoch!==expectedClientEpoch)throw new Error('stale attack key');
      attackSequence=a.sequence;
    }
    const seen=new Set(),dynamicCounts=new Map(),waveCounts=new Map(),normalBossCounts=new Map(),baseKeys=cfg.enemy_lifecycle?ENEMY_BASE_LIFE:ENEMY_BASE_STD;
    for(const e of data.enemies){
      const dynamic=e&&e.spawn!==undefined,marker=markerById.get(e&&e.id),hasVisualPose=e&&e.visual_pose!==undefined,hasBossState=dynamic&&e.boss_state!==undefined,hasRootSync=!dynamic&&e&&e.root_sync!==undefined,hasRegHitboxes=!dynamic&&e&&e.reg_hitboxes!==undefined;
      if(hasVisualPose&&expectedRole!=='host')throw new Error('client cannot export enemy visual pose');
      if(hasBossState&&expectedRole!=='host')throw new Error('client cannot export boss state');
      if(hasRootSync&&expectedRole!=='host')throw new Error('client cannot export enemy root sync');
      if(hasRegHitboxes&&expectedRole!=='host')throw new Error('client cannot export enemy regular hitboxes');
      let okKeys=!!e&&typeof e==='object';
      if(okKeys){
        const expectedCount=baseKeys.length+(dynamic?1:0)+(hasRootSync?1:0)+(hasRegHitboxes?1:0)+(hasVisualPose?1:0)+(hasBossState?1:0);
        let kCount=0;for(const k in e)if(hasOwn.call(e,k))kCount++;
        if(kCount!==expectedCount)okKeys=false;
        else{
          for(let i=0;i<baseKeys.length;i++)if(!hasOwn.call(e,baseKeys[i])){okKeys=false;break;}
          if(okKeys&&((dynamic&&!hasOwn.call(e,'spawn'))||(hasRootSync&&!hasOwn.call(e,'root_sync'))||(hasRegHitboxes&&!hasOwn.call(e,'reg_hitboxes'))||(hasVisualPose&&!hasOwn.call(e,'visual_pose'))||(hasBossState&&!hasOwn.call(e,'boss_state'))))okKeys=false;
        }
      }
      if(!okKeys||(!marker&&!dynamic)||seen.has(e.id)||!integer(e.oi,0,32767)||
        !integer(e.x,-4096,cfg.width+4096)||!integer(e.y,-4096,cfg.height+4096)||!integer(e.layer,0,31)||!finite(e.hp,-10000000,10000000))throw new Error('invalid trial enemy');
      if(hasRootSync){
        const rs=e.root_sync;
        if(!hasExactKeys(rs,ROOT_SYNC_KEYS)||
          !integer(rs.x,-4096,cfg.width+4096)||!integer(rs.y,-4096,cfg.height+4096)||
          !integer(rs.dir,0,31)||!integer(rs.group,0,0x40000000))throw new Error('invalid enemy root sync');
      }
      if(hasRegHitboxes)validateRegularHitboxes(e.reg_hitboxes,cfg);
      if(!dynamic&&hasVisualPose){
        if(!hasExactKeys(e.visual_pose,VISUAL_POSE_KEYS))throw new Error('invalid enemy visual pose');
        pose(e.visual_pose,cfg);
      }
      let encounter=null;
      if(dynamic){
        const s=e.spawn;
        if(!hasExactKeys(s,SPAWN_KEYS)||(s.kind!=='dynamic'&&s.kind!=='wave'&&s.kind!=='normal_boss')||
          typeof s.parent_id!=='string'||typeof s.event_point!=='string'||s.generation!==1)throw new Error(s&&s.kind==='wave'?'invalid wave enemy provenance':'invalid dynamic encounter provenance');
        if(s.kind==='dynamic'){
          if(!integer(s.ordinal,0,127))throw new Error('invalid dynamic encounter provenance');
          encounter=encounterById.get(s.parent_id);
          if(!encounter||!encounter.native_plan||!encounter.native_plan.combat_ois.includes(e.oi))throw new Error('dynamic encounter family is not declared');
          const rematchApps=(cfg.encounter_rematch_applications||[]).filter(a=>a&&a.encounter_id===s.parent_id);
          const declaredApps=[...encounter.native_plan.applications,...rematchApps];
          const point=/^native:(\d+):(\d+)$/.exec(s.event_point);
          if(!point||!declaredApps.some(a=>a.groups.some(g=>g.source_group===Number(point[1])&&g.action_offset===Number(point[2]))))throw new Error('dynamic encounter event point is not source-bound');
          const expected='dynamic:dynamic:'+s.parent_id+':native:'+point[1]+':'+point[2]+':'+s.ordinal;
          if(e.id!==expected)throw new Error('dynamic encounter identity differs from provenance');
          if(hasVisualPose){
            if(!hasExactKeys(e.visual_pose,VISUAL_POSE_KEYS))throw new Error('invalid enemy visual pose');
            pose(e.visual_pose,cfg);
          }
          if(hasBossState){
            const bs=e.boss_state;
            if(!bs||typeof bs!=='object'||Array.isArray(bs))throw new Error('invalid normal boss state');
            let keyCount=0;
            for(const k in bs){
              if(!hasOwn.call(bs,k))continue;
              if(!ENCOUNTER_BOSS_STATE_ALLOWED.has(k))throw new Error('invalid normal boss state');
              keyCount++;
            }
            if(keyCount===0)throw new Error('invalid normal boss state');
            if(bs.hitboxes!==undefined)validateBossHitboxes(bs.hitboxes,cfg);
            if(bs.projectiles!==undefined)validateBossProjectiles(bs.projectiles,cfg);
          }
          const count=(dynamicCounts.get(s.parent_id)||0)+1;if(count>128)throw new Error('dynamic encounter entity bound exceeded');dynamicCounts.set(s.parent_id,count);
        }else if(s.kind==='normal_boss'){
          if(!integer(s.ordinal,0,1000000))throw new Error('invalid normal boss provenance');
          const boss=normalBossById.get(s.parent_id);
          if(!boss||boss.main_oi!==e.oi)throw new Error('normal boss family is not declared');
          const point=/^native:(\d+):(\d+)$/.exec(s.event_point);
          if(!point||!(boss.combat_birth_groups||[]).some(g=>g.source_group===Number(point[1])&&g.action_offset===Number(point[2])))throw new Error('normal boss event point is not source-bound');
          const expected='dynamic:boss:'+s.parent_id+':native:'+point[1]+':'+point[2]+':'+s.ordinal;
          if(e.id!==expected)throw new Error('normal boss identity differs from provenance');
          if(hasVisualPose){
            if(!hasExactKeys(e.visual_pose,VISUAL_POSE_KEYS))throw new Error('invalid enemy visual pose');
            pose(e.visual_pose,cfg);
          }
          if(hasBossState){
            const bs=e.boss_state;
            if(!bs||typeof bs!=='object'||!BOSS_STATE_REQUIRED.every(k=>k in bs)||
              Object.keys(bs).some(k=>!BOSS_STATE_ALLOWED.has(k))||
              typeof bs.gate_locked!=='boolean'||!integer(bs.form_flags,0,0xffffffff)||
              (bs.config_flags!==undefined&&!integer(bs.config_flags,0,0xffffffff))||
              (bs.form_av!==undefined&&!integer(bs.form_av,-1000,1000))||
              (bs.carrier_state!==undefined&&!integer(bs.carrier_state,-1000,1000))||
              (bs.vis_effect!==undefined&&!integer(bs.vis_effect,0,0xffffffff))||
              (bs.vis_effect_param!==undefined&&!integer(bs.vis_effect_param,-1,0xffffffff))||
              (bs.vis_visible!==undefined&&typeof bs.vis_visible!=='boolean')||
              (bs.in_cutscene!==undefined&&typeof bs.in_cutscene!=='boolean')||
              !integer(bs.config_av8,-1000,1000)||!integer(bs.config_av13,-1000,1000))throw new Error('invalid normal boss state');
            if(bs.hitboxes!==undefined)validateBossHitboxes(bs.hitboxes,cfg);
            if(bs.projectiles!==undefined)validateBossProjectiles(bs.projectiles,cfg);
            if(bs.companions!==undefined)validateBossCompanions(bs.companions,cfg);
          }
          const count=(normalBossCounts.get(s.parent_id)||0)+1;if(count>8)throw new Error('normal boss entity bound exceeded');normalBossCounts.set(s.parent_id,count);
        }else{
          if(hasVisualPose||hasBossState)throw new Error('wave enemy cannot export visual pose');
          if(!integer(s.ordinal,0,1000000))throw new Error('invalid wave enemy provenance');
          const spawner=waveById.get(s.parent_id);
          if(!spawner||spawner.enemy_oi!==e.oi)throw new Error('wave enemy family is not declared');
          const point=/^native:(\d+):(\d+)$/.exec(s.event_point);
          if(!point||!(spawner.spawn_actions||[]).some(a=>a.source_group===Number(point[1])&&a.action_offset===Number(point[2])))throw new Error('wave enemy event point is not source-bound');
          const expected='dynamic:wave:'+s.parent_id+':native:'+point[1]+':'+point[2]+':'+s.ordinal;
          if(e.id!==expected)throw new Error('wave enemy identity differs from provenance');
          const count=(waveCounts.get(s.parent_id)||0)+1;if(count>32)throw new Error('wave enemy entity bound exceeded');waveCounts.set(s.parent_id,count);
        }
      }else if(marker.enemy_oi!==undefined&&marker.enemy_oi!==e.oi)throw new Error('static enemy family differs from placement');
      if(cfg.enemy_lifecycle){
        if(!['alive','dead','corpse','absorbed','expired'].includes(e.state)||!integer(e.phase,0,65535)||
          !integer(e.flags,0,0xffffffff)||!integer(e.absorbed,0,1))throw new Error('invalid trial enemy lifecycle');
        if((e.state==='alive')!==(e.hp>0))throw new Error('trial enemy state and HP differ');
      }
      const lethal=dynamic?((e.spawn.kind==='wave'||e.spawn.kind==='normal_boss')?true:encounter.native_plan.lethal_ois.includes(e.oi)):cfg.allow_death&&marker.lethal_enabled===true;
      if(e.hp<=0&&!lethal)throw new Error('family is not authorized for lethal state');
      if(active.has(e.id)&&!dynamic&&(marker.coop_enabled!==true||cfg.enemy_lifecycle&&!marker.capabilities.phases))throw new Error('family is not authorized for shared combat');
      seen.add(e.id);
    }
    seen.clear();
    const skillKeys=new Set();
    for(const e of data.effects){
      const hasSkill=!!(e&&hasOwn.call(e,'skill'));
      const hasOrbUse=!!(e&&hasOwn.call(e,'orb_use'));
      if(!e||!hasExactKeys(e,hasOrbUse?EFFECT_SKILL_ORB_KEYS:hasSkill?EFFECT_SKILL_KEYS:EFFECT_BASE_KEYS)||
        (hasOrbUse&&(e.oi!==1002||!hasSkill||!finite(e.orb_use,0,1000)))||
        !integer(e.id,1,Number.MAX_SAFE_INTEGER)||seen.has(e.id)||templates.get(e.hfii)!==e.oi||!integer(e.layer,0,cfg.body.layer))throw new Error('invalid trial effect');
      if(e.skill){
        const s=e.skill;
        if(!hasExactKeys(s,SKILL_KEYS)||s.caster!==data.role||
          typeof s.cast_id!=='string'||!/^\d+:[1-9]\d*$/.test(s.cast_id)||Number(s.cast_id.split(':')[0])!==data.epoch||
          typeof s.object_key!=='string'||!/^\d+:\d+$/.test(s.object_key)||skillKeys.has(s.object_key)||
          s.parent_key!==null&&(typeof s.parent_key!=='string'||!/^\d+:\d+$/.test(s.parent_key)||s.parent_key===s.object_key)||
          s.source_group!==null&&!integer(s.source_group,0,Number.MAX_SAFE_INTEGER))throw new Error('invalid skill effect lifecycle');
        /* A native constructor is part of the wire authorization, not merely
         * telemetry. A peer cannot relabel an enemy/template alias as its cast. */
        if(s.source_group!==null&&!skillBirthKeys.has(s.source_group+':'+e.oi+':'+e.hfii))throw new Error('skill effect source is not authorized');
        if(s.source_group===null&&(!cfg.player_effects||e.oi!==cfg.player_effects.root_oi))throw new Error('unborn skill descendant cannot be adopted');
        skillKeys.add(s.object_key);
      }
      pose(e,cfg);seen.add(e.id);
    }
    let last=0;
    for(const h of data.hits){
      if(!hasExactKeys(h,HIT_KEYS)||h.sequence<=last||
        !(knownTarget(h.target)||(expectedRole==='client'&&queuedTarget(h.target,idx,cfg)))||
        !finite(h.damage,Number.MIN_VALUE,100000)||!integer(h.weapon,0,65535))throw new Error('invalid native hit intent');
      validateKey(keyOf(h),null,null,null,'hit');
      if(h.session_id!==data.trial||h.resource!==data.resource||h.combat_generation!==data.combat_generation||
        h.host_epoch!==expectedHostEpoch||h.client_epoch!==expectedClientEpoch)throw new Error('stale hit key');
      last=h.sequence;
    }
    return data;
  }
  function normalize(before,after,allowDeath=false,hpScale=2){
    if(!finite(before,Number.MIN_VALUE,10000000)||!finite(after,-10000000,10000000)||after>=before)throw new Error('invalid native HP decrement');
    const scale=hpScale===1?1:hpScale===2?2:null;
    if(scale===null)throw new Error('invalid enemy HP scale');
    const damage=before-after;if(damage>100000)throw new Error('trial damage exceeds bound');
    const applied=damage/scale;
    return {hp:Math.max(allowDeath?0:1,before-applied),damage,would_kill:allowDeath?before-applied<=0:before-applied<1};
  }
  class Authority{
    constructor(target,allowDeath=false,hpScale=2){this.target=target;this.allowDeath=allowDeath;this.hpScale=hpScale===1?1:2;this.ack=0;this.commits=0;}
    apply(h,hp){
      if(h.sequence<=this.ack)return {duplicate:true,hp};
      if(h.sequence!==this.ack+1||h.target!==this.target||!finite(h.damage,Number.MIN_VALUE,100000))throw new Error('native hit sequence/target differs');
      if(this.allowDeath&&hp===0){this.ack=h.sequence;return {duplicate:false,ignored_dead:true,hp:0};}
      const result=normalize(hp,hp-h.damage,this.allowDeath,this.hpScale);this.ack=h.sequence;this.commits++;return {...result,duplicate:false};
    }
  }
  /* Round 1: one authority over a SET of shared enemies.
   *
   * The proposing side keeps a single monotonic hit sequence across all targets
   * and a single FIFO unacknowledged queue, so `ack` stays one integer and the
   * existing retransmit-until-ack rule is unchanged. Per-target isolation is
   * therefore about which enemy a hit lands on, not about separate sequences:
   * a replayed hit is caught by the global ack exactly as before, and a hit
   * against an enemy the host never armed is a protocol violation, not damage.
   *
   * Durability is still applied once, here, by normalize(). Nothing downstream
   * may halve again; co-resident adapters that also hook the native subtract
   * entry would produce x4.
   *
   * reject() exists so that violation does not wedge the queue: the ack still
   * advances (the client is retransmitting until acknowledged) but no HP is
   * written. apply() keeps throwing on an unarmed target for direct callers. */
  class EncounterAuthority{
    constructor(allowDeath=false,hpScale=2){
      this.allowDeath=allowDeath;this.hpScale=hpScale===1?1:2;this.ack=0;this.commits=0;this.duplicates=0;this.rejects=0;
      this.armed=new Set();this.perTarget=new Map();
    }
    arm(id){
      if(typeof id!=='string'||!id.length)throw new Error('encounter target identity required');
      this.armed.add(id);
      if(!this.perTarget.has(id))this.perTarget.set(id,{commits:0,duplicates:0,ignored:0,rejects:0});
      return this.armed.size;
    }
    disarm(id){this.armed.delete(id);return this.armed.size;}
    has(id){return this.armed.has(id);}
    apply(h,hp,lethal=this.allowDeath){
      if(!h||typeof h!=='object')throw new Error('native hit intent required');
      if(!this.armed.has(h.target))throw new Error('native hit against an unarmed target');
      if(h.sequence<=this.ack){this.duplicates++;this.perTarget.get(h.target).duplicates++;return {duplicate:true,hp,target:h.target};}
      if(h.sequence!==this.ack+1||!finite(h.damage,Number.MIN_VALUE,100000)||typeof lethal!=='boolean'||lethal&&!this.allowDeath)throw new Error('native hit sequence/lethal policy differs');
      const row=this.perTarget.get(h.target);
      if(lethal&&hp===0){this.ack=h.sequence;row.ignored++;return {duplicate:false,ignored_dead:true,hp:0,target:h.target};}
      const result=normalize(hp,hp-h.damage,lethal,this.hpScale);
      this.ack=h.sequence;this.commits++;row.commits++;
      return {...result,duplicate:false,target:h.target};
    }
    /* Consume the sequence without touching HP: the target is outside the
     * shared encounter, so the hit may never deal damage, but an unacknowledged
     * intent would stall every later hit in the client's single FIFO. */
    reject(h){
      if(!h||typeof h!=='object')throw new Error('native hit intent required');
      if(h.sequence<=this.ack)return {duplicate:true,rejected:false,target:h.target};
      if(h.sequence!==this.ack+1)throw new Error('native hit sequence differs');
      this.ack=h.sequence;this.rejects++;
      const row=this.perTarget.get(h.target);if(row)row.rejects++;
      return {rejected:true,duplicate:false,target:h.target};
    }
    stats(id){
      const row=this.perTarget.get(id);
      if(!row)throw new Error('unarmed encounter target');
      return {target:id,...row};
    }
    summary(){
      return {allowDeath:this.allowDeath,ack:this.ack,commits:this.commits,duplicates:this.duplicates,rejects:this.rejects,
              armed:this.armed.size,targets:[...this.armed].sort(),
              perTarget:[...this.perTarget.keys()].sort().map(id=>this.stats(id))};
    }
  }
  function roundOrbUse(v){return Math.round(Math.max(0,Math.min(1000,Number(v)||0))*1000)/1000;}
  /* Bidirectional shared Light Magic Orb (OI 1002 / 1003) usage sync.
   * Vanilla OI 1002 accumulates attack cost in AV[1] (shatters at >= 10 via
   * G8415/G15020/G15031) or directly sets Flag[30]=ON for weapon arts.
   * Each peer tracks only its own monotonic cumulative usage (CRDT counter),
   * preventing echo loops while ensuring both players share the single vanilla
   * usage budget and shatter the caster's real 1002 + visual 1003 together. */
  class LightOrbSync{
    constructor(){this.remote=new Map();this.localApplied=new Map();}
    clearRemote(){this.remote.clear();}
    clearLocal(){this.localApplied.clear();}
    clearAll(){this.remote.clear();this.localApplied.clear();}
    pruneRemote(presentIds){for(const id of [...this.remote.keys()])if(!presentIds.has(id))this.remote.delete(id);}
    pruneLocal(liveLocalIds){for(const id of [...this.localApplied.keys()])if(!liveLocalIds.has(id))this.localApplied.delete(id);}
    syncFromCaster(id,casterUse,currentAv1,isNew=false){
      const cu=roundOrbUse(casterUse),cur=roundOrbUse(currentAv1);
      let entry=this.remote.get(id);
      if(!entry){
        entry={peer_use:0,shattered:cu>=LIGHT_ORB_MAX_USE,last_av1:Math.max(cu,cur)};
        this.remote.set(id,entry);
        return cu>cur?cu:null;
      }
      if(!isNew&&cur>entry.last_av1){
        entry.peer_use=roundOrbUse(entry.peer_use+(cur-entry.last_av1));
        entry.last_av1=cur;
      }
      const target=Math.max(cu,entry.last_av1);
      if(target>entry.last_av1)entry.last_av1=target;
      if(target>=LIGHT_ORB_MAX_USE)entry.shattered=true;
      return target>cur?target:null;
    }
    observeRemote(id,liveAv1,flag30,destroyed=false){
      const cur=roundOrbUse(liveAv1);
      let entry=this.remote.get(id);
      if(!entry){entry={peer_use:0,shattered:false,last_av1:0};this.remote.set(id,entry);}
      if(cur>entry.last_av1){
        entry.peer_use=roundOrbUse(entry.peer_use+(cur-entry.last_av1));
        entry.last_av1=cur;
      }
      const shatterNow=cur>=LIGHT_ORB_MAX_USE||!!flag30||!!destroyed;
      if(shatterNow)entry.shattered=true;
      return {shatterNow,peer_use:entry.peer_use,shattered:entry.shattered};
    }
    exportPeerUses(){
      const out=[];
      for(const [id,entry]of this.remote){
        if(entry.peer_use>0||entry.shattered){
          out.push({id,use:roundOrbUse(entry.peer_use),shatter:!!entry.shattered});
          if(out.length>=64)break;
        }
      }
      return out;
    }
    applyPeerReport(id,reportedUse,reportedShatter,casterCurrentAv1,casterFlag30){
      const rep=roundOrbUse(reportedUse),cur=roundOrbUse(casterCurrentAv1);
      let state=this.localApplied.get(id);
      if(!state){state={applied_use:0,shattered:false};this.localApplied.set(id,state);}
      const delta=rep>state.applied_use?roundOrbUse(rep-state.applied_use):0;
      const newAv1=delta>0?roundOrbUse(cur+delta):cur;
      if(delta>0)state.applied_use=rep;
      const reached=!!reportedShatter||newAv1>=LIGHT_ORB_MAX_USE;
      const shatter=reached&&!casterFlag30&&!state.shattered;
      if(reached)state.shattered=true;
      return {delta,newAv1,shatter};
    }
  }
  const api={SCHEMA,validate,normalize,Authority,EncounterAuthority,LightOrbSync,LIGHT_ORB_MAX_USE,pose,operationKey,validateKey,keyOf,identity,makeReceipt,validateReceipt,OperationJournal};root.RoleTrialCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
