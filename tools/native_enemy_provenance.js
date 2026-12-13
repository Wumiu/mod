/* Passive source-bound birth capture. This adapter never changes enemy state. */
(function(root){'use strict';
root.NativeEnemyProvenance={create({game,rh,program,profile,current,record,inTable,selected,allowBirth,emit,onCreate}){
 const registry=new EnemyProvenanceCore.Registry(profile,inTable);let captured=0,unbound=0,closed=false,error=null;
 const watchedOis=new Set([...profile.roots,...profile.births].map(b=>b.oi));
 function failed(e){error=String(e);closed=true;emit({kind:'native_enemy_provenance_unavailable',error});}
 function handleEnter(oi,hfii){
  try{if(closed||!current()||!allowBirth()||!watchedOis.has(oi))return null;
  const group=rh.add(0xe0).readPointer().sub(program).toUInt32(),candidates=registry.candidates(group,oi,hfii);
  if(!candidates.length)return null;
  const matches=[];
  for(const spec of candidates){const parent=selected(spec.parent_oi);if(!parent)continue;
   parent.hfii=parent.p.add(0x10).readU16();
   if(spec.family_id?registry.placements.has(parent.oi+':'+parent.hfii):registry.get(parent))matches.push({spec,parent});
  }
  // Multiple same-template actions in one source event use the same ownership
  // edge. Preserve that event's native creation ordinal instead of inventing a
  // unique action pointer the engine did not expose.
  if(matches.length&&matches.every(m=>m.parent.num===matches[0].parent.num&&m.spec.parent_oi===matches[0].spec.parent_oi))return {parent:matches[0].parent,spec:{...matches[0].spec,action_offsets:[...new Set(matches.map(m=>m.spec.action_offset))]}};
  unbound++;return null;
  }catch(e){failed(e);return null;}
 }
 function handleLeave(birth,slot,p){
  try{if(!birth||closed||slot<0||!p||p.isNull())return;
  const r=record(p);r.hfii=p.add(0x10).readU16();const row=registry.born(r,birth.spec,birth.parent);
  if(row){captured++;
   if(row.depth===0||row.hp_carrier){
    emit({kind:'native_enemy_source_bound',entity_id:row.entity_id,placement_id:row.placement_id,
     family_id:row.family_id,oi:row.oi,hp_carrier:row.hp_carrier,source_group:row.source_group});
   }
  }else unbound++;
  }catch(e){failed(e);}
 }
 const hook=typeof onCreate==='function'
  ?onCreate({ois:watchedOis,onEnter(oi,hfii){return handleEnter(oi,hfii);},onLeave(slot,p,birth){handleLeave(birth,slot,p);}})
  :Interceptor.attach(game.base.add(0x26390),{onEnter(){
   this.birth=handleEnter(this.context.edx.toInt32()&65535,this.context.ecx.toInt32()&65535);
  },onLeave(result){
   if(!this.birth||closed||result.toInt32()<0)return;
   const slot=result.toInt32();if(slot>=rh.add(0x40).readU32())return;
   handleLeave(this.birth,slot,rh.add(0x1278).readPointer().add(slot*8).readPointer());
  }});
 return {registry,prune:()=>registry.prune(),summary:()=>({...registry.summary(),captured,unbound,error}),stop(){closed=true;hook.detach();}};
}};
})(globalThis);
