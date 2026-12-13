(function(root){
  'use strict';
  class Charge{
    constructor(profile){
      if(!Number.isInteger(profile.threshold)||profile.threshold<1||profile.threshold>600||!Number.isInteger(profile.reset)||profile.reset<0||profile.reset>=profile.threshold||
          !Number.isInteger(profile.cost)||profile.cost<1||profile.cost>100000)throw new Error('invalid source purification limits');
      this.profile=profile;this.value=0;
    }
    step(held,alive,mp){
      if(typeof held!=='boolean'||typeof alive!=='boolean'||!Number.isFinite(mp)||mp<0)throw new Error('invalid purification input');
      if(!held||!alive){this.value=0;return false;}
      this.value=Math.min(this.profile.threshold,this.value+1);
      return this.value>=this.profile.threshold&&mp>=this.profile.cost;
    }
    fired(){this.value=this.profile.reset;}
  }
  const api={Charge};root.PurificationCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
