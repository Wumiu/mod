/* Enemy ownership follows an actual original constructor and its selected
 * parent. Process slots only index local records; portable IDs name sources. */
(function(root){'use strict';
class Registry{
 constructor(profile,isLive){
  if(!profile||profile.schema!=='bloodroot.enemy_provenance.v1')throw new Error('unsupported enemy provenance');
  this.profile=profile;this.isLive=isLive;this.rows=new Map();this.ordinals=new Map();this.ordinalParents=new Map();this.roots=new Map();
  this.families=new Map(profile.families.map(f=>[f.family_id,f]));
  this.placements=new Map(profile.placements.map(p=>[p.oi+':'+p.hfii,p]));
  this.index=new Map();for(const b of [...profile.roots,...profile.births]){const k=b.group_offset+':'+b.oi+':'+b.hfii;let rows=this.index.get(k);if(!rows)this.index.set(k,rows=[]);rows.push(b);}
 }
 key(r){if(!r||!Number.isInteger(r.num)||!Number.isInteger(r.creation_id))throw new Error('invalid local birth identity');return r.num+':'+r.creation_id;}
 get(r){const old=this.rows.get(this.key(r));return old&&old.oi===r.oi&&this.isLive(old)?old:null;}
 candidates(group,oi,hfii){return this.index.get(group+':'+oi+':'+hfii)||[];}
 born(record,spec,parent){
  if(this.get(record))return this.get(record);
  if(record.oi!==spec.oi||record.hfii!==spec.hfii||!parent||parent.oi!==spec.parent_oi||!this.isLive(record)||!this.isLive(parent))return null;
  let owner,entityId,ordinal=0;
  if(spec.family_id){
   const placement=this.placements.get(parent.oi+':'+parent.hfii);if(!placement)return null;
   const key=placement.id+':'+spec.group+':'+record.oi;
   ordinal=this.ordinals.get(key)||0;this.ordinals.set(key,ordinal+1);
   owner={placement_id:placement.id,family_id:spec.family_id,depth:0};entityId=placement.id+'/g:'+spec.group+'/root:'+ordinal;
  }else{
   const bound=this.get(parent);if(!bound||!spec.families.includes(bound.family_id))return null;
   const key=bound.entity_id+':'+spec.group+':'+spec.oi+':'+spec.hfii;
   ordinal=this.ordinals.get(key)||0;this.ordinals.set(key,ordinal+1);
   this.ordinalParents.set(key,this.key(parent));
   owner={placement_id:bound.placement_id,family_id:bound.family_id,depth:bound.depth+1};
   entityId=bound.entity_id+'/g:'+spec.group+'/oi:'+record.oi+'/n:'+ordinal;
  }
  if(owner.depth>16||entityId.length>1024||this.rows.size>=32768)throw new Error('enemy provenance resource bound exceeded');
  const row={...record,...owner,entity_id:entityId,parent_key:spec.family_id?null:this.key(parent),
   source_group:spec.group,action_offsets:spec.action_offsets||[spec.action_offset],hp_carrier:this.families.get(owner.family_id).hp_ois.includes(record.oi)};
  this.rows.set(this.key(record),row);if(spec.family_id)this.roots.set(this.key(record),row);return row;
 }
 prune(){for(const[k,r]of this.rows)if(!this.isLive(r))this.rows.delete(k);for(const[k,r]of this.roots)if(!this.isLive(r))this.roots.delete(k);
  // Root counters belong to finite source placements. Descendant counters
  // belong to one parent's native lifetime and must not accumulate all night.
  for(const[key,parent]of this.ordinalParents)if(!this.rows.has(parent)){this.ordinalParents.delete(key);this.ordinals.delete(key);}
 }
 summary(){const counts={};for(const row of this.rows.values())counts[row.family_id]=(counts[row.family_id]||0)+1;return {tracked:this.rows.size,families:counts,hp_carriers:[...this.rows.values()].filter(r=>r.hp_carrier).length};}
}
const api={Registry};root.EnemyProvenanceCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
