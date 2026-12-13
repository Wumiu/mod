/* Host-side enemy registry: turn live object observations into stable network
 * identities, and refuse every identity that cannot survive a reconnect.
 *
 * Why this module exists: the 2026-10-28 trial bound enemies by static
 * placement and still failed to find a shared target, because the two processes
 * had diverged. The handoff is explicit that an HFII template number or a
 * process address must never be used as a network identity. This module is the
 * single place that decides what an enemy's identity is, so the rule is
 * testable offline instead of being rediscovered during a live run.
 *
 * Identity rules:
 *   - only a family BODY is registered; hitboxes (判定) and dummies (ダミー) are
 *     part of the same enemy and must never become separate network entities,
 *     otherwise HP is tracked twice and a kill is reported for a hitbox;
 *   - a body that matches exactly one static placement of the same OI within
 *     the tolerance becomes `placement:<handle>`;
 *   - a body that matches none becomes `spawn:<oi>:<generation>` using the
 *     runtime creation id (hoCreationId at ho+0x1A), which is unique per spawn;
 *   - an ambiguous match (two live instances equally close to one placement) is
 *     rejected loudly rather than guessed;
 *   - re-observing a known identity never resets its authoritative state.
 *
 * Pure logic, no Frida. The native side supplies observations.
 */
(function(root){
  'use strict';

  const integer=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
  const finite=(n,min,max)=>typeof n==='number'&&Number.isFinite(n)&&n>=min&&n<=max;

  /* familyTable: { bodies:[oi...], hitboxes:[oi...], dummies:[oi...],
   *                settings:[oi...], spawners:[oi...] }
   * placements:  [{handle, oi, x, y}] straight from the frame instance section. */
  function create(options){
    const cfg=options||{};
    const family=cfg.family||{};
    const bodies=new Set(family.bodies||[]);
    const excluded=new Set([...(family.hitboxes||[]),...(family.dummies||[])]);
    const placements=cfg.placements||[];
    const tolerance=cfg.tolerance===undefined?48:cfg.tolerance;
    if(!integer(tolerance,0,65535))throw new Error('placement match tolerance out of range');
    if(!bodies.size)throw new Error('enemy registry requires at least one body OI');
    const byOi=new Map();
    for(const p of placements){
      if(!p||!integer(p.handle,0,1048575)||!integer(p.oi,0,32767)||
         !finite(p.x,-65536,65536)||!finite(p.y,-65536,65536))
        throw new Error('invalid static placement record');
      if(!byOi.has(p.oi))byOi.set(p.oi,[]);
      byOi.get(p.oi).push(p);
    }
    const bound=new Map();          // id -> {id, oi, slot, generation, origin, handle}
    const bySlot=new Map();         // live slot -> id, so a re-observation is stable
    const stats={observations:0,registered:0,refreshed:0,skippedExcluded:0,
                 skippedUnknownOi:0,ambiguous:0,slotReused:0};

    function classify(oi){
      if(excluded.has(oi))return 'excluded';
      if(bodies.has(oi))return 'body';
      return 'unknown';
    }

    /* One observation: {slot, oi, x, y, generation, hp}. Returns the identity
     * decision without mutating authoritative state. */
    function identify(obs){
      if(!obs||!integer(obs.slot,0,32767)||!integer(obs.oi,0,32767)||
         !finite(obs.x,-65536,65536)||!finite(obs.y,-65536,65536))
        throw new Error('invalid enemy observation');
      if(!integer(obs.generation,0,65535))throw new Error('invalid spawn generation');
      stats.observations++;
      const kind=classify(obs.oi);
      if(kind==='excluded'){stats.skippedExcluded++;return {decision:'skip',reason:'hitbox-or-dummy'};}
      // The object pool reuses slots, so a slot alone is not an identity: it is
      // only trusted while the OI *and* the spawn generation still match.
      const existing=bySlot.get(obs.slot);
      if(existing){
        if(existing.oi===obs.oi&&existing.generation===obs.generation)
          return {decision:'known',id:existing.id,reason:'same-slot'};
        return {decision:'slot-reused',previous:existing.id,
                reason:'slot now holds a different object'};
      }
      if(kind!=='body'){stats.skippedUnknownOi++;return {decision:'skip',reason:'oi-not-in-family'};}
      const candidates=(byOi.get(obs.oi)||[]).filter(p=>
        Math.abs(p.x-obs.x)<=tolerance&&Math.abs(p.y-obs.y)<=tolerance);
      if(candidates.length===1)
        return {decision:'bind',id:`placement:${candidates[0].handle}`,origin:'placement',
                handle:candidates[0].handle};
      if(candidates.length>1){
        // Two placements of the same OI within tolerance: pick the nearest only
        // when it is strictly nearer, otherwise refuse instead of guessing.
        const ranked=candidates.map(p=>({p,d:Math.abs(p.x-obs.x)+Math.abs(p.y-obs.y)}))
          .sort((a,b)=>a.d-b.d);
        if(ranked[0].d<ranked[1].d)
          return {decision:'bind',id:`placement:${ranked[0].p.handle}`,origin:'placement',
                  handle:ranked[0].p.handle,note:'nearest-of-several'};
        stats.ambiguous++;
        return {decision:'reject',reason:'ambiguous-placement',
                handles:ranked.slice(0,4).map(r=>r.p.handle)};
      }
      return {decision:'bind',id:`spawn:${obs.oi}:${obs.generation}`,origin:'spawn',handle:null};
    }

    /* Register (or refresh) an observation. Returns the authoritative row. */
    function observe(obs){
      let result=identify(obs);
      if(result.decision==='slot-reused'){
        // Drop the stale identity first, then identify the newcomer by position
        // so a respawned placement keeps its handle and a new spawn gets a new id.
        forget(obs.slot);stats.slotReused=(stats.slotReused||0)+1;
        result=identify(obs);
        if(result.decision==='slot-reused')throw new Error('slot reuse did not resolve');
      }
      if(result.decision==='reject')throw new Error(`enemy identity rejected: ${result.reason}`);
      if(result.decision==='skip')return null;
      const known=bound.get(result.id);
      if(known){
        stats.refreshed++;
        known.slot=obs.slot;known.x=obs.x;known.y=obs.y;known.generation=obs.generation;
        return known;
      }
      if(bound.size>=(cfg.maxEntities||4096))throw new Error('enemy registry bound exceeded');
      const row={id:result.id,oi:obs.oi,slot:obs.slot,generation:obs.generation,
                 origin:result.origin,handle:result.handle,x:obs.x,y:obs.y,
                 hp:obs.hp===undefined?null:obs.hp};
      if(row.hp!==null&&!finite(row.hp,-10000000,10000000))
        throw new Error('enemy hp out of range');
      bound.set(result.id,row);bySlot.set(obs.slot,row);stats.registered++;
      return row;
    }

    /* A slot that disappeared (destroyed or decommitted) must drop out so its
     * identity can never be reused by another object at the same slot. */
    function forget(slot){
      const row=bySlot.get(slot);
      if(!row)return null;
      bySlot.delete(slot);bound.delete(row.id);
      return row.id;
    }

    return {identify,observe,forget,classify,
            stats,tolerance,
            ids:()=>[...bound.keys()],
            rows:()=>[...bound.values()],
            get:(id)=>bound.get(id)||null,
            size:()=>bound.size};
  }

  const api={create};
  root.CombatRegistryCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
