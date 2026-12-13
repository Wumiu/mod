/* Pointer-free intent for a bounded original-constructor proof, weapon 349 only. */
(function(root){'use strict';
 const finite=n=>typeof n==='number'&&Number.isFinite(n)&&Math.abs(n)<=1e9;
 const integer=(n,a,b)=>Number.isSafeInteger(n)&&n>=a&&n<=b;
 const keys=(v,s)=>v&&Object.keys(v).sort().join(',')===s;
 function validate(c,cfg){
  if(!keys(c,'actors,constructor_group,globals,platform_crouch,sequence,weapon')||!integer(c.sequence,1,Number.MAX_SAFE_INTEGER)||c.weapon!==349||typeof c.platform_crouch!=='boolean')throw new Error('invalid original attack intent');
  const profile=cfg.attack_config;
  if(!profile.replay_roots.includes(c.constructor_group))throw new Error('attack constructor is not source-backed');
  if(!c.globals||Object.keys(c.globals).sort().join(',')!==profile.globals.map(String).sort().join(',')||Object.values(c.globals).some(n=>!finite(n))||c.globals['34']!==349)throw new Error('invalid original attack globals');
  if(!Array.isArray(c.actors)||c.actors.length!==Object.keys(profile.actors).length)throw new Error('invalid original attack actor set');
  const seen=new Set();
  for(const a of c.actors){
   const fields=profile.fields[String(a.oi)];
   if(!keys(a,'direction,flags,oi,values,x,y')||!fields||seen.has(a.oi)||!integer(a.x,-4096,cfg.width+4096)||!integer(a.y,-4096,cfg.height+4096)||!integer(a.direction,0,31)||!integer(a.flags,0,0xffffffff)||!Array.isArray(a.values)||a.values.length!==fields.length)throw new Error('invalid original attack actor');
   for(let i=0;i<fields.length;i++)if(!keys(a.values[i],'index,value')||a.values[i].index!==fields[i]||!finite(a.values[i].value))throw new Error('invalid original attack field');
   seen.add(a.oi);
  }
  return c;
 }
 class Inbox{
  constructor(){this.ack=0;}
  next(casts){return casts.find(c=>c.sequence>this.ack)||null;}
  commit(c){if(c.sequence!==this.ack+1)throw new Error('original attack sequence gap');this.ack=c.sequence;}
 }
 const api={validate,Inbox};root.HostAttackTrialCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
