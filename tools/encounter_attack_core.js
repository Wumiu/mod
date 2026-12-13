/* Whole-group encounter attack validation. No native addresses or gameplay writes. */
(function(root){
 'use strict';
 function identity(r){return r.num+':'+r.creation_id+':'+r.oi;}
 function bindings(spec,parent,sources){
  if(spec.parent_oi!==65535&&(!parent||parent.oi!==spec.parent_oi))throw new Error('encounter attack parent is not the authorized Boss');
  const result=spec.parent_oi===65535?new Map():new Map([[spec.parent_oi,[parent]]]);
  for(const oi of spec.actor_ois){
   if(oi===spec.parent_oi)continue;
   let rows;
   if(sources.dynamic(oi)){
    rows=sources.dynamicRecords(oi);
    if(rows.length!==1)throw new Error('encounter attack dynamic actor is missing or ambiguous: '+oi);
   }else if(oi===738)rows=[sources.registrar()];
   else rows=sources.staticRecords(oi);
   if(rows.some(r=>!r||r.oi!==oi))throw new Error('encounter attack actor type differs');
   result.set(oi,rows);
  }
  return result;
 }
 function matchCreation(spec,captured,made){
  // The private domain admits exactly this one source group. A native table
  // difference plus the whole creation manifest proves its origin even when
  // the caller is already inside a JavaScript Interceptor callback.
  if(captured.length===0)captured=made.map(r=>({r,sourceGroup:spec.source_group}));
  if(captured.length!==spec.created.length||made.length!==spec.created.length)
   throw new Error('encounter attack creation count differs from the source manifest');
  const live=new Map(made.map(r=>[identity(r),r])),remaining=spec.created.map((row,index)=>({...row,index})),matched=[];
  for(const row of captured){
   const r=live.get(identity(row.r));
   if(row.sourceGroup!==spec.source_group||!r||!(r.p===row.r.p||r.p.equals&&r.p.equals(row.r.p)))throw new Error('encounter attack creation escaped its authorized source group');
   live.delete(identity(r));
   const hfii=r.p.add(0x10).readU16(),index=remaining.findIndex(c=>c.oi===r.oi&&c.hfii===hfii);
   if(index<0)throw new Error('encounter attack created an undeclared object');
   const created=remaining.splice(index,1)[0];matched.push({r,created});
  }
  if(remaining.length)throw new Error('encounter attack source manifest is incomplete');
  return matched;
 }
 function matchConstructor(manifest,made,captured=[],bindings=[]){
  // A relative create runs once per selected parent, not once per action.
  // Count the exact private-domain bindings; newly created types can parent a
  // later action in the same application. Absolute creates remain singletons.
  const counts=new Map(Array.from(bindings,([oi,rows])=>[oi,rows.length])),expected=[];
  for(const group of manifest)for(const c of group.created){
   const count=c.parent_oi===undefined||c.parent_oi===65535?1:(counts.get(c.parent_oi)||0);
   if(!Number.isInteger(count)||count<0||count>128||expected.length+count>128)
    throw new Error('encounter constructor parent multiplicity exceeds bound');
   for(let i=0;i<count;i++)expected.push({...c,source_group:group.source_group});
   counts.set(c.oi,(counts.get(c.oi)||0)+count);
  }
  if(expected.length>128||made.length!==expected.length)
   throw new Error('encounter constructor creation count differs: expected '+expected.length+', native '+made.length+', hooks '+captured.length);
  const remaining=expected.slice(),seen=new Set(),matched=[];
  for(const r of made){
   const id=identity(r);if(seen.has(id))throw new Error('duplicate native encounter creation identity');seen.add(id);
   const hfii=r.p.add(0x10).readU16(),candidates=remaining.filter(c=>c.oi===r.oi&&c.hfii===hfii);
   if(!candidates.length)throw new Error('encounter constructor created an undeclared template');
   if(new Set(candidates.map(c=>c.source_group)).size!==1)throw new Error('encounter constructor creation source is ambiguous');
   const row=candidates[0];remaining.splice(remaining.indexOf(row),1);matched.push({r,source_group:row.source_group,source_order:expected.indexOf(row)});
  }
  const byId=new Map(matched.map(row=>[identity(row.r),row])),capturedIds=new Set();
  for(const row of captured){
   const id=identity(row.r),match=byId.get(id);
   if(!match||capturedIds.has(id)||row.source_group!==match.source_group||
      !(match.r.p===row.r.p||match.r.p.equals&&match.r.p.equals(row.r.p)))
    throw new Error('encounter constructor hook provenance identity differs');
   capturedIds.add(id);
  }
  // Slot allocation differs between processes. Source action order, rather
  // than object-table order, must determine the replicated spawn ordinals.
  return matched.sort((a,b)=>a.source_order-b.source_order);
 }
 function naturalDestruction(r){return !!(r&&r.encounter_attack&&!r.hidden);}
 const api={bindings,matchCreation,matchConstructor,naturalDestruction};
 root.EncounterAttackCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
