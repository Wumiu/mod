/* Runtime contract for source-side enemy HP doubling and Boss bar maximums.
 * The native adapter owns the actual AV7/opcode-84 writes; this module only
 * decides what to write and keeps per-(resource, epoch) exactly-once claims. */
(function(root){
  'use strict';
  const FACTOR=2;
  const finite=n=>typeof n==='number'&&Number.isFinite(n)&&n>=0&&n<=10000000;
  function scaleHealth(baseMaximum,current){
    if(!finite(baseMaximum)||baseMaximum<=0||!finite(current)||current>baseMaximum)
      throw new Error('invalid base HP for source scaling');
    const maximum=baseMaximum*FACTOR;
    return {maximum,hp:Math.min(maximum,current*FACTOR)};
  }
  function phaseHealth(phaseMaximum,previousMaximum,previousCurrent){
    if(!finite(phaseMaximum)||phaseMaximum<=0||!finite(previousMaximum)||previousMaximum<=0||
       !finite(previousCurrent)||previousCurrent>previousMaximum)throw new Error('invalid phase HP');
    const maximum=phaseMaximum*FACTOR;
    const ratio=previousCurrent/previousMaximum;
    return {maximum,hp:Math.min(maximum,Math.max(0,ratio*maximum))};
  }
  class Ledger{
    constructor(){this._buckets=new Map();}
    begin(resource,epoch){
      if(!Number.isInteger(resource)||resource<0||resource>20)throw new Error('invalid HP resource');
      if(!Number.isInteger(epoch)||epoch<0)throw new Error('invalid HP epoch');
      const key=resource+':'+epoch;
      if(!this._buckets.has(key))this._buckets.set(key,new Set());
      return key;
    }
    claim(resource,epoch,scope,...parts){
      const bucket=this._buckets.get(this.begin(resource,epoch));
      if(typeof scope!=='string'||!scope)throw new Error('invalid HP claim scope');
      const key=scope+':'+parts.map(String).join(':');
      if(bucket.has(key))return false;
      bucket.add(key);return true;
    }
    snapshot(){return Object.fromEntries([...this._buckets].map(([key,value])=>[key,[...value].sort()]));}
  }
  function enemyPlan({entity,phase,baseMaximum,current,resource,epoch},ledger){
    if(typeof entity!=='string'||!entity||typeof phase!=='string'||!phase)
      throw new Error('missing enemy identity for HP scaling');
    if(!(ledger instanceof Ledger))throw new Error('HP scaling requires a ledger');
    if(!ledger.claim(resource,epoch,'enemy',entity,phase))return null;
    return {entity,phase,...scaleHealth(baseMaximum,current)};
  }
  function phasePlan({entity,phase,phaseMaximum,previousMaximum,previousCurrent,resource,epoch},ledger){
    if(typeof entity!=='string'||!entity||typeof phase!=='string'||!phase)
      throw new Error('missing enemy phase identity');
    if(!(ledger instanceof Ledger))throw new Error('HP scaling requires a ledger');
    if(!ledger.claim(resource,epoch,'phase',entity,phase))return null;
    return {entity,phase,...phaseHealth(phaseMaximum,previousMaximum,previousCurrent)};
  }
  function barPlan({bar,phase,maximum,current,resource,epoch},ledger){
    if(!Number.isInteger(bar)||bar<0||bar>32767||typeof phase!=='string'||!phase)
      throw new Error('invalid Boss bar identity');
    if(!finite(maximum)||maximum<=0||!finite(current)||current>maximum)
      throw new Error('invalid Boss bar health');
    if(!(ledger instanceof Ledger))throw new Error('Boss bar scaling requires a ledger');
    if(!ledger.claim(resource,epoch,'bar',bar,phase))return null;
    return {bar,phase,opcode:84,maximum,current};
  }
  const api={FACTOR,Ledger,scaleHealth,phaseHealth,enemyPlan,phasePlan,barPlan};
  root.HPScalingCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
