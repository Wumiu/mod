/* Pure planning for the five private weapon runtime anchors.
 * The native adapter creates these from local templates; this module only
 * validates identities, binding completeness and cleanup order. */
(function(root){
  'use strict';
  const ANCHORS=[
    {oi:703,name:'Platform Movement object',role:'movement'},
    {oi:777,name:'b weapon effect',role:'weapon_effect'},
    {oi:778,name:'b weapon hitbox',role:'weapon_hitbox'},
    {oi:833,name:'crouch weapon effect',role:'crouch_effect'},
    {oi:834,name:'b weapon hitbox 2',role:'weapon_hitbox_2'}
  ];
  const DEFAULT={members:128,actors:128,depth:144},EXPANDED={members:512,actors:64,depth:512};
  const ROLES=new Set(ANCHORS.map(a=>a.role));
  function capacity(groups,actors){
    if(!Number.isInteger(groups)||groups<1||groups>1024)throw new Error('invalid weapon family group count');
    if(!Number.isInteger(actors)||actors<1||actors>256)throw new Error('invalid weapon family actor count');
    const expanded=groups>DEFAULT.members||actors>DEFAULT.actors;
    const limits=expanded?{...EXPANDED}:{...DEFAULT};
    const required={members:groups,actors:actors,depth:Math.max(144,groups)};
    if(required.members>limits.members||required.actors>limits.actors||required.depth>limits.depth)
      throw new Error('weapon family exceeds the expanded event domain');
    return {required,limits,expanded};
  }
  function validatePlan(plan){
    if(!plan||typeof plan!=='object'||!Array.isArray(plan.anchors)||plan.anchors.length!==ANCHORS.length)
      throw new Error('weapon plan requires five anchors');
    const seen=new Set(),byOi=new Map();
    for(const row of plan.anchors){
      const expected=ANCHORS.find(a=>a.oi===row.oi);
      if(!expected||seen.has(row.oi))throw new Error('unknown or duplicate weapon anchor');
      if(row.role!==expected.role)throw new Error('weapon anchor role differs');
      if(!Number.isInteger(row.handle)||row.handle<0||row.handle>=65535)throw new Error('invalid anchor template handle');
      if(!Number.isInteger(row.layer)||row.layer<0||row.layer>31)throw new Error('invalid anchor template layer');
      seen.add(row.oi);byOi.set(row.oi,row);
    }
    if(seen.size!==ANCHORS.length)throw new Error('weapon anchor set is incomplete');
    const groups=plan.family_groups!==undefined?plan.family_groups:plan.required&&plan.required.members;
    const actors=plan.actors!==undefined?plan.actors:plan.required&&plan.required.actors;
    const expected=capacity(groups,actors);
    if(!plan.limits||plan.limits.members!==expected.limits.members||plan.limits.actors!==expected.limits.actors||
       plan.limits.depth!==expected.limits.depth)throw new Error('weapon plan has no audited capacity');
    return plan;
  }
  function bindingPlan(plan,instances){
    validatePlan(plan);
    if(!Array.isArray(instances))throw new Error('anchor instances must be an array');
    const byOi=new Map();
    for(const item of instances){
      if(!item||typeof item!=='object')throw new Error('invalid anchor instance');
      const anchor=ANCHORS.find(a=>a.oi===item.oi);
      if(!anchor)throw new Error('instance is not a weapon anchor');
      if(byOi.has(item.oi))throw new Error('anchor instance is duplicated');
      if(!Number.isInteger(item.num)||item.num<0||!Number.isInteger(item.creation_id)||item.creation_id<0)
        throw new Error('anchor instance identity is not portable');
      byOi.set(item.oi,{oi:item.oi,role:anchor.role,num:item.num,creation_id:item.creation_id});
    }
    const missing=ANCHORS.filter(a=>!byOi.has(a.oi)).map(a=>a.oi);
    if(missing.length)throw new Error('weapon anchor instances missing: '+missing.join(','));
    return ANCHORS.map(a=>byOi.get(a.oi));
  }
  function cleanupOrder(bindings){
    if(!Array.isArray(bindings))throw new Error('anchor bindings must be an array');
    return [...bindings].reverse().map(item=>({...item}));
  }
  const api={ANCHORS,DEFAULT,EXPANDED,capacity,validatePlan,bindingPlan,cleanupOrder};
  root.WeaponAnchorCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
