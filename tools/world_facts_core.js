/* Portable world-fact values from the per-resource イベントスイッチ用 bank.
 * The host owns the bank; a client mirror writes the same integer cells and
 * restores its own values on cleanup in guest mode, or persists them natively
 * alongside audited story globals in shared campaign mode. */
(function(root){
  'use strict';
  const MAX_INDEX=1104,MAX_VALUE=0x7fffffff,MAX_GLOBAL_INDEX=8191,MAX_STORY_GLOBALS=64;
  const MOVEMENT_ABILITY_AVS=new Set([0,3,4,5,6,7,9,11,13,15,19,20,21,32,33,34,35]);
  const MOVEMENT_GLOBALS=new Set([929,1450]);
  function validateAbilitySync(abilitySync){
    if(abilitySync===undefined)return;
    if(!abilitySync||typeof abilitySync!=='object'||Array.isArray(abilitySync))
      throw new Error('invalid world-fact ability_sync');
    for(const k of Object.keys(abilitySync)){
      if(k!=='av'&&k!=='g')throw new Error('invalid world-fact ability_sync key');
    }
    if(abilitySync.av!==undefined){
      if(!abilitySync.av||typeof abilitySync.av!=='object'||Array.isArray(abilitySync.av))
        throw new Error('invalid world-fact ability_sync.av');
      for(const [k,v]of Object.entries(abilitySync.av)){
        if(!/^\d+$/.test(k)||!MOVEMENT_ABILITY_AVS.has(Number(k)))throw new Error('disallowed movement ability AV: '+k);
        if(!Number.isSafeInteger(v)||v<0||v>99)throw new Error('invalid movement ability AV value');
      }
    }
    if(abilitySync.g!==undefined){
      if(!abilitySync.g||typeof abilitySync.g!=='object'||Array.isArray(abilitySync.g))
        throw new Error('invalid world-fact ability_sync.g');
      for(const [k,v]of Object.entries(abilitySync.g)){
        if(!/^\d+$/.test(k)||!MOVEMENT_GLOBALS.has(Number(k)))throw new Error('disallowed movement ability global: '+k);
        if(!Number.isSafeInteger(v)||v<0||v>99)throw new Error('invalid movement ability global value');
      }
    }
  }
  function validateStoryGlobals(storyGlobals){
    if(storyGlobals===undefined)return;
    if(!storyGlobals||typeof storyGlobals!=='object'||Array.isArray(storyGlobals))
      throw new Error('invalid world-fact story_globals');
    const keys=Object.keys(storyGlobals);
    if(keys.length>MAX_STORY_GLOBALS)throw new Error('world-fact story_globals exceed bound');
    for(const key of keys){
      if(!/^\d+$/.test(key))throw new Error('invalid world-fact story_global key');
      const idx=Number(key);
      if(!Number.isInteger(idx)||idx<0||idx>MAX_GLOBAL_INDEX)throw new Error('world-fact story_global index out of bounds');
      const val=storyGlobals[key];
      if(!Number.isSafeInteger(val)||val<-2147483648||val>2147483647)throw new Error('invalid world-fact story_global value');
    }
  }
  function validate(model,maxIndex=MAX_INDEX){
    if(!model||typeof model!=='object'||Array.isArray(model))
      throw new Error('invalid world-fact envelope');
    let keyCount=0;
    for(const k in model){
      if(!Object.prototype.hasOwnProperty.call(model,k))continue;
      if(k!=='tick'&&k!=='values'&&k!=='story_globals'&&k!=='ability_sync')throw new Error('invalid world-fact envelope');
      keyCount++;
    }
    const expectedCount=2+(model.story_globals===undefined?0:1)+(model.ability_sync===undefined?0:1);
    if(keyCount!==expectedCount||!Object.prototype.hasOwnProperty.call(model,'tick')||!Object.prototype.hasOwnProperty.call(model,'values'))
      throw new Error('invalid world-fact envelope');
    if(!Number.isSafeInteger(model.tick)||model.tick<0)throw new Error('invalid world-fact tick');
    if(!Number.isInteger(maxIndex)||maxIndex<0||maxIndex>MAX_INDEX)throw new Error('invalid world-fact bound');
    if(!Array.isArray(model.values)||model.values.length!==maxIndex+1)throw new Error('world-fact array length differs');
    const vals=model.values;
    for(let i=0;i<vals.length;i++){
      const value=vals[i];
      if(!Number.isInteger(value)||value<0||value>MAX_VALUE)throw new Error('invalid world-fact value');
    }
    validateStoryGlobals(model.story_globals);
    validateAbilitySync(model.ability_sync);
    return model;
  }
  function same(a,b){
    if(!a||!b||a.values.length!==b.values.length)return false;
    for(let i=0;i<a.values.length;i++)if(a.values[i]!==b.values[i])return false;
    return true;
  }
  function changed(a,b){
    if(!a)return b.values.map((value,index)=>[index,value]);
    if(a.values.length!==b.values.length)throw new Error('world-fact bound changed');
    const out=[];for(let i=0;i<b.values.length;i++)if(a.values[i]!==b.values[i])out.push([i,b.values[i]]);
    return out;
  }
  const api={MAX_INDEX,MAX_VALUE,MAX_GLOBAL_INDEX,MAX_STORY_GLOBALS,validate,same,changed};
  root.WorldFactsCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
