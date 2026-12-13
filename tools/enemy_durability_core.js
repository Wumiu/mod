/* Keep engine HP normalized for its original phase/health-bar logic while
 * exposing a larger combat health pool. Only verified combat subtraction sites
 * use this conversion; initialization, scripted kills and healing are untouched.
 */
(function(root){
  'use strict';
  class Durability{
    constructor(multiplier=2){if(![1,2].includes(multiplier))throw new Error('unsupported durability multiplier');this.requested=multiplier;this.factor=1;this.applied=0;}
    population(players){
      if(!Number.isInteger(players)||![1,2].includes(players))throw new Error('invalid combat population');
      this.factor=Math.max(this.factor,players===2?this.requested:1);return this.factor;
    }
    normalize(before,after){
      if(!Number.isFinite(before)||!Number.isFinite(after)||Math.abs(before)>1e9||Math.abs(after)>1e9)
        throw new Error('invalid native combat HP');
      if(this.factor===1||before<=0||after>=before)return after;
      this.applied++;return before-(before-after)/this.factor;
    }
    effective(current){
      if(!Number.isFinite(current)||Math.abs(current)>1e9)throw new Error('invalid normalized HP');
      return current*this.factor;
    }
    summary(){return {requested:this.requested,factor:this.factor,applied:this.applied,
      mode:'normalized_engine_hp',scope:'verified current-resource qualifier-3 combat damage actions'};}
  }
  const api={Durability};root.EnemyDurabilityCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
