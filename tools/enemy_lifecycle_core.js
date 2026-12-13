/* Portable mirror of the host enemy lifecycle snapshot.
 * The client never invents HP, phase, death or absorption state: it applies
 * exactly the host's revisioned rows and rejects stale/reordered packets. */
(function(root){
  'use strict';
  const SCHEMA='bloodroot.enemy_lifecycle.v1';
  const STATES=new Set(['alive','dead','corpse','absorbed','expired']);
  const finite=n=>typeof n==='number'&&Number.isFinite(n);
  const integer=(n,min,max)=>Number.isInteger(n)&&n>=min&&n<=max;
  function entity(row){
    if(!row||typeof row!=='object')throw new Error('invalid enemy lifecycle row');
    for(const key of ['entity_id','phase_id'])if(typeof row[key]!=='string'||!row[key].length||row[key].length>512||row[key].includes('\0'))
      throw new Error('invalid enemy lifecycle identity');
    if(!integer(row.oi,0,32767)||!integer(row.spawn_generation,0,0x7fffffff)||
       !integer(row.x,-10000000,10000000)||!integer(row.y,-10000000,10000000)||!integer(row.layer,0,31)||
       !integer(row.revision,0,Number.MAX_SAFE_INTEGER))throw new Error('invalid enemy lifecycle coordinates');
    if(!finite(row.base_maximum)||row.base_maximum<=0||!finite(row.maximum)||row.maximum<=0||
       !finite(row.hp)||row.hp<0||row.hp>row.maximum)throw new Error('invalid enemy lifecycle health');
    if(row.factor!==1&&row.factor!==2)throw new Error('invalid enemy lifecycle factor');
    if(row.maximum!==row.base_maximum*row.factor)throw new Error('enemy lifecycle factor/health differ');
    if(!STATES.has(row.state))throw new Error('invalid enemy lifecycle state');
    if((row.state==='alive')!==(row.hp>0))throw new Error('enemy lifecycle state/health differ');
    if(row.state==='absorbed'&&!['p1','p2'].includes(row.consumed_by))throw new Error('invalid absorbed owner');
    if(!['absorbed','expired'].includes(row.state)&&row.consumed_by!==null)throw new Error('unabsorbed enemy has an owner');
    return row;
  }
  function validate(snapshot, expected){
    expected=expected||{};
    if(!snapshot||snapshot.schema!==SCHEMA||typeof snapshot.world_id!=='string'||
       typeof snapshot.map_id!=='string'||!integer(snapshot.epoch,0,1000000)||
       !integer(snapshot.revision,0,Number.MAX_SAFE_INTEGER)||!Array.isArray(snapshot.entities)||
       snapshot.entities.length>4096)throw new Error('invalid enemy lifecycle snapshot');
    if(expected.map_id&&snapshot.map_id!==expected.map_id)throw new Error('enemy snapshot map differs');
    if(expected.epoch!==undefined&&snapshot.epoch!==expected.epoch)throw new Error('enemy snapshot epoch differs');
    const seen=new Set();
    for(const row of snapshot.entities){
      entity(row);
      if(seen.has(row.entity_id))throw new Error('duplicate enemy lifecycle identity');
      if(row.revision>snapshot.revision)throw new Error('enemy row revision exceeds snapshot');
      seen.add(row.entity_id);
    }
    return snapshot;
  }
  class Mirror{
    constructor(map_id,epoch){
      if(typeof map_id!=='string'||!map_id.length)throw new Error('mirror map required');
      if(!integer(epoch,0,1000000))throw new Error('mirror epoch required');
      this.map_id=map_id;this.epoch=epoch;this.revision=-1;this.entities=new Map();
    }
    apply(snapshot){
      validate(snapshot,{map_id:this.map_id,epoch:this.epoch});
      if(snapshot.revision<=this.revision)throw new Error('stale enemy lifecycle snapshot');
      const incoming=new Map(snapshot.entities.map(row=>[row.entity_id,row]));
      const actions=[];
      for(const [id,prior] of this.entities){
        const row=incoming.get(id);
        if(!row){actions.push({kind:'remove',entity:prior});continue;}
        if(row.revision<prior.revision)throw new Error('enemy lifecycle revision went backwards');
        if(row.state!=='alive'&&prior.state==='alive')actions.push({kind:'death',entity:row});
        else if(row.state==='corpse'&&prior.state==='dead')actions.push({kind:'corpse',entity:row});
        else if(row.state==='absorbed'&&prior.state!=='absorbed')actions.push({kind:'absorbed',entity:row});
        else if(row.state==='expired'&&prior.state!=='expired')actions.push({kind:'expire',entity:row});
        else if(row.hp!==prior.hp||row.maximum!==prior.maximum||row.x!==prior.x||row.y!==prior.y||
                row.layer!==prior.layer||row.phase_id!==prior.phase_id||row.state!==prior.state)
          actions.push({kind:'update',entity:row});
      }
      for(const [id,row] of incoming)if(!this.entities.has(id))actions.push({kind:'spawn',entity:row});
      this.revision=snapshot.revision;this.entities=incoming;
      return {revision:this.revision,actions,alive:[...incoming.values()].filter(row=>row.state==='alive').length,
        corpses:[...incoming.values()].filter(row=>row.state==='corpse').length};
    }
    view(id){
      if(!this.entities.has(id))throw new Error('unknown mirrored enemy');
      return {...this.entities.get(id)};
    }
  }
  function hit(intent,active){
    if(!intent||!Number.isSafeInteger(intent.sequence)||intent.sequence<1||
       typeof intent.target!=='string'||!finite(intent.damage)||intent.damage<=0||intent.damage>100000||
       !Number.isInteger(intent.weapon)||intent.weapon<0||intent.weapon>65535)throw new Error('invalid hit intent');
    if(!(active instanceof Set)||!active.has(intent.target))throw new Error('hit target is not in the shared encounter');
    return intent;
  }
  const api={SCHEMA,STATES,validate,Mirror,hit,entity};
  root.EnemyLifecycleCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
