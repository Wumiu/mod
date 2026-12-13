/* Original vertical settings; horizontal input still uses the separate actor. */
(function(root){
  'use strict';
  function vertical(raw){
    for(const k of ['max_fall','gravity','jump_strength','jump_hold','step_up','step_down'])
      if(!Number.isInteger(raw[k])||raw[k]<0)throw new Error('invalid native platform value '+k);
    if(raw.max_fall<1||raw.max_fall>6400||raw.gravity>6400||raw.jump_strength>6400||
        raw.jump_hold>6400||raw.step_up>32||raw.step_down>32)throw new Error('native platform values exceed swept movement bound');
    return {fallSpeed:raw.max_fall/100,gravity:raw.gravity/100,jumpSpeed:raw.jump_strength/100,
      stepHeight:raw.step_up,stepDownHeight:raw.step_down};
  }
  const api={vertical};root.PlatformProfileCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
