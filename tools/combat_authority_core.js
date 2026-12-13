/* Host-authoritative combat state for the co-op round-1 combat loop.
 *
 * Extends the single-target feasibility trial (role_trial_core.js) to every
 * enemy the host owns. Pure logic, no Frida: the native side reports hit
 * intents and reads back authoritative state, so this module can be unit
 * tested offline and cannot corrupt a game process.
 *
 * Durability model — read before changing it:
 *   Effective HP x2 is implemented by HALVING combat damage at the single
 *   authoritative settlement point, not by doubling stored HP. The original
 *   HP value, boss-bar maximum (Counter opcode 84) and every phase threshold
 *   therefore stay untouched, and the 539 scripted AV7 re-sets (phase resets,
 *   summon copies, regen, scripted kills) keep working unchanged.
 *   Doubling HP *and* halving damage would give x4; the native doubling in
 *   OI781 (`AV7 := AV7*2`, gated on G19 > 14) is the same trap, so the caller
 *   must pass native_double_active and this module refuses to stack.
 *
 * Identity model:
 *   An enemy is identified by (dat sha256, resource, origin, ordinal) where
 *   origin is 'placement:<static instance handle>' for statically placed
 *   enemies and 'spawn:<group offset>:<generation>' for dynamically spawned
 *   ones. HFII template numbers and process addresses are never identities.
 */
(function(root){
  'use strict';

  const SCHEMA='bloodroot.combat_authority.v1';
  const STATES=['alive','dead','corpse','absorbed','expired'];
  const finite=(n,min,max)=>typeof n==='number'&&Number.isFinite(n)&&n>=min&&n<=max;
  const integer=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
  const HP_MAX=10000000;

  /* Reward keys travel as `${key}|${player}` so one unique reward can be given
   * to both players once each. The separator is therefore banned from bare keys,
   * which keeps the composite parseable. combat_protocol_core.js re-declares
   * these two patterns because the native side loads each module standalone;
   * tests/test_combat_protocol_core.cjs asserts the copies still agree. */
  const GRANT_KEY_RE=/^[A-Za-z0-9_:.\-\/#]{1,128}$/;
  const GRANT_RE=/^[A-Za-z0-9_:.\-\/#]{1,128}\|[0-7]$/;
  const POINTER_RE=/0x[0-9a-fA-F]{4,}/;

  function entityId(parts){
    if(!parts||typeof parts!=='object')throw new Error('entity identity requires an object');
    const {dat,resource,origin,ordinal}=parts;
    if(typeof dat!=='string'||!/^[0-9a-f]{64}$/.test(dat))throw new Error('entity identity needs the dat sha256');
    if(!integer(resource,0,65535))throw new Error('entity identity needs a bounded resource');
    if(typeof origin!=='string'||!origin.length||origin.length>128)throw new Error('entity identity needs an origin');
    if(ordinal!==undefined&&!integer(ordinal,0,1048575))throw new Error('entity identity ordinal out of range');
    return `${dat.slice(0,16)}/r${resource}/${origin}`+(ordinal===undefined?'':`#${ordinal}`);
  }

  /* One encounter fixes the durability scale exactly once. Reconnecting,
   * re-joining or re-entering the map must reuse the same epoch, never open a
   * new one, or the scale would compound. */
  class Encounter{
    constructor(epoch,durabilityScale,nativeDoubleActive){
      if(!integer(epoch,0,Number.MAX_SAFE_INTEGER))throw new Error('encounter epoch must be a bounded integer');
      if(!finite(durabilityScale,1,16))throw new Error('durability scale must be within 1..16');
      if(typeof nativeDoubleActive!=='boolean')throw new Error('native doubling state must be explicit');
      // The original game already doubles OI781 when G19 > 14. Stacking our
      // scale on top of it would silently produce x4, so refuse instead.
      if(nativeDoubleActive&&durabilityScale!==1)
        throw new Error('native HP doubling is active; refuse to stack a second multiplier');
      this.epoch=epoch;this.durabilityScale=durabilityScale;
      this.nativeDoubleActive=nativeDoubleActive;
    }
    scaleDamage(damage){
      if(!finite(damage,0,HP_MAX))throw new Error('damage out of range');
      return damage/this.durabilityScale;
    }
  }

  class Authority{
    constructor(encounter,options){
      if(!(encounter instanceof Encounter))throw new Error('authority requires an Encounter');
      const opts=options||{};
      this.encounter=encounter;
      this.entities=new Map();
      this.consumed=new Map();          // entity id -> player id that consumed the corpse
      this.grants=new Map();            // `${id}|${player}` -> reward revision
      this.revision=0;
      this.maxEntities=integer(opts.maxEntities,1,1048576)?opts.maxEntities:4096;
      this.allowDeath=opts.allowDeath!==false;
      this.settledHits=0;this.duplicates=0;this.rejected=0;
    }

    /* Register an enemy the host owns. Re-binding the same id is a no-op so a
     * reconnect or a repeated spawn observation cannot reset its health. */
    bind(id,hp,meta){
      if(typeof id!=='string'||!id.length)throw new Error('bind requires an entity id');
      if(!finite(hp,-HP_MAX,HP_MAX))throw new Error('bind requires finite hp');
      const existing=this.entities.get(id);
      if(existing){
        if(meta&&meta.rebind!==true&&existing.state==='alive'&&finite(meta.hp,-HP_MAX,HP_MAX)&&meta.hp!==existing.hp)
          throw new Error('refusing to silently overwrite authoritative hp on rebind');
        return existing;
      }
      if(this.entities.size>=this.maxEntities)throw new Error('combat authority entity bound exceeded');
      const row={id,hp,state:'alive',revision:0,sequence:{},
                 baseHp:hp,meta:Object.assign({},meta||{}),corpsePlayer:null};
      this.entities.set(id,row);
      return row;
    }

    /* A player reports an original-game hit. Damage is the amount the original
     * formula produced on that player's side; the host rescales it so the
     * encounter's durability policy is applied exactly once, here. */
    proposeHit(hit){
      if(!hit||typeof hit!=='object')throw new Error('hit intent required');
      const {id,player,sequence,damage,weapon}=hit;
      if(!integer(player,0,7))throw new Error('hit intent needs a bounded player slot');
      if(!integer(sequence,1,Number.MAX_SAFE_INTEGER))throw new Error('hit intent needs a positive sequence');
      if(!finite(damage,0,HP_MAX))throw new Error('hit intent damage out of range');
      if(weapon!==undefined&&!integer(weapon,0,65535))throw new Error('hit intent weapon out of range');
      const row=this.entities.get(id);
      if(!row){this.rejected++;throw new Error('hit against an unbound entity');}
      const last=row.sequence[player]||0;
      if(sequence<=last){this.duplicates++;return {duplicate:true,id,state:row.state,hp:row.hp,revision:row.revision};}
      if(sequence!==last+1){this.rejected++;throw new Error(`hit sequence gap for player ${player}: ${last} -> ${sequence}`);}
      if(row.state!=='alive'){
        row.sequence[player]=sequence;this.duplicates++;
        return {duplicate:false,ignored_not_alive:true,id,state:row.state,hp:row.hp,revision:row.revision};
      }
      const applied=this.encounter.scaleDamage(damage);
      const before=row.hp;
      const after=before-applied;
      row.sequence[player]=sequence;
      this.settledHits++;
      const killed=this.allowDeath&&after<=0;
      // Non-lethal mode keeps the target alive at 1 HP for diagnostics, exactly
      // like the bounded feasibility trial; would_kill still reports the truth.
      row.hp=killed?0:(this.allowDeath?after:Math.max(1,after));
      row.revision++;this.revision++;
      if(killed){row.state='dead';row.deathRevision=row.revision;}
      return {duplicate:false,id,before,after:row.hp,applied,rawDamage:damage,
              killed,state:row.state,revision:row.revision,
              would_kill:this.allowDeath?after<=0:false};
    }

    /* Host-side scripted transitions (phase reset, summon copy, regen) are
     * reported as absolute values. They bypass the damage scale on purpose:
     * the original HP scale is preserved, only incoming damage is rescaled. */
    setState(id,hp,state,reason){
      const row=this.entities.get(id);
      if(!row)throw new Error('setState against an unbound entity');
      if(state!==undefined&&!STATES.includes(state))throw new Error('unknown combat state');
      if(!finite(hp,-HP_MAX,HP_MAX))throw new Error('setState requires finite hp');
      row.hp=hp;if(state)row.state=state;
      row.revision++;this.revision++;row.lastReason=reason||null;
      return {id,hp:row.hp,state:row.state,revision:row.revision};
    }

    /* exactly-once corpse consumption; both players absorbing in the same
     * frame must yield one consumer and one grant. */
    toCorpse(id){
      const row=this.entities.get(id);
      if(!row)throw new Error('toCorpse against an unbound entity');
      if(row.state!=='dead')throw new Error(`only a dead entity becomes a corpse, not ${row.state}`);
      row.state='corpse';row.revision++;this.revision++;
      return {id,state:row.state,revision:row.revision};
    }

    consumeCorpse(id,player){
      const row=this.entities.get(id);
      if(!row)throw new Error('consumeCorpse against an unbound entity');
      if(!integer(player,0,7))throw new Error('consumeCorpse needs a bounded player slot');
      const owner=this.consumed.get(id);
      if(owner!==undefined){
        // A replay by the same player is idempotent; a second player is a race
        // that the host resolves to the first commit, never a second grant.
        return {id,player,granted:owner===player,race:owner!==player,owner,revision:row.revision};
      }
      if(row.state!=='corpse')throw new Error(`corpse already ${row.state}`);
      this.consumed.set(id,player);
      row.state='absorbed';row.corpsePlayer=player;row.revision++;this.revision++;
      return {id,player,granted:true,race:false,owner:player,revision:row.revision};
    }

    /* Rewards keyed by (entity, player) so a unique grant can be delivered to
     * both players once each without either being able to take it twice. */
    grant(key,player,value){
      if(typeof key!=='string'||!GRANT_KEY_RE.test(key))
        throw new Error('grant requires a bounded reward key without the player separator');
      // Grant keys are the one caller-supplied free-form string that reaches the
      // wire, so the no-addresses rule is enforced here too rather than only
      // when the host broadcasts.
      if(POINTER_RE.test(key))throw new Error('grant key looks like a process address');
      if(!integer(player,0,7))throw new Error('grant needs a bounded player slot');
      const composite=`${key}|${player}`;
      if(this.grants.has(composite))return {key,player,granted:false,duplicate:true,revision:this.grants.get(composite)};
      this.grants.set(composite,this.revision);
      return {key,player,granted:true,duplicate:false,value,revision:this.revision};
    }

    expire(id){
      const row=this.entities.get(id);
      if(!row)throw new Error('expire against an unbound entity');
      if(row.state==='absorbed'||row.state==='expired')return {id,state:row.state,revision:row.revision};
      row.state='expired';row.revision++;this.revision++;
      return {id,state:row.state,revision:row.revision};
    }

    /* Reconnect / late joiner: a bounded snapshot with no process pointers. */
    snapshot(){
      return {schema:SCHEMA,epoch:this.encounter.epoch,
              durabilityScale:this.encounter.durabilityScale,
              nativeDoubleActive:this.encounter.nativeDoubleActive,
              revision:this.revision,
              entities:[...this.entities.values()].map(r=>({id:r.id,hp:r.hp,baseHp:r.baseHp,
                state:r.state,revision:r.revision,sequence:Object.assign({},r.sequence)})),
              consumed:[...this.consumed.entries()].map(([id,player])=>({id,player})),
              grants:[...this.grants.keys()]};
    }

    restore(snapshot){
      if(!snapshot||snapshot.schema!==SCHEMA)throw new Error('combat snapshot schema differs');
      if(snapshot.epoch!==this.encounter.epoch)
        throw new Error('refusing to restore a snapshot from another encounter epoch');
      if(snapshot.durabilityScale!==this.encounter.durabilityScale)
        throw new Error('refusing to restore a snapshot with a different durability scale');
      this.entities.clear();this.consumed.clear();this.grants.clear();
      for(const row of snapshot.entities){
        if(!STATES.includes(row.state))throw new Error('snapshot entity has an unknown state');
        if(!finite(row.hp,-HP_MAX,HP_MAX)||!integer(row.revision,0,Number.MAX_SAFE_INTEGER))
          throw new Error('snapshot entity carries an invalid hp or revision');
        this.entities.set(row.id,{id:row.id,hp:row.hp,baseHp:row.baseHp,state:row.state,
          revision:row.revision,sequence:Object.assign({},row.sequence||{}),meta:{},corpsePlayer:null});
      }
      for(const c of snapshot.consumed||[])this.consumed.set(c.id,c.player);
      for(const g of snapshot.grants||[]){
        if(!GRANT_RE.test(g))throw new Error('snapshot grant is not a composite reward key');
        this.grants.set(g,this.revision);
      }
      this.revision=Math.max(this.revision,snapshot.revision||0);
      return {entities:this.entities.size,consumed:this.consumed.size,grants:this.grants.size};
    }

    summary(){
      const byState={};
      for(const row of this.entities.values())byState[row.state]=(byState[row.state]||0)+1;
      return {schema:SCHEMA,epoch:this.encounter.epoch,
              durabilityScale:this.encounter.durabilityScale,
              entities:this.entities.size,byState,revision:this.revision,
              settledHits:this.settledHits,duplicates:this.duplicates,rejected:this.rejected,
              consumed:this.consumed.size,grants:this.grants.size};
    }
  }

  const api={SCHEMA,STATES,GRANT_KEY_RE,GRANT_RE,POINTER_RE,entityId,Encounter,Authority};
  root.CombatAuthorityCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
