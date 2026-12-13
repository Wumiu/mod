(function(root){
  'use strict';
  function spawnHealth(originalCurrent,verifiedMaximum){
    if(!Number.isInteger(originalCurrent)||!Number.isInteger(verifiedMaximum)||originalCurrent<0||
        verifiedMaximum<1||verifiedMaximum>10000000||originalCurrent>verifiedMaximum)
      throw new Error('invalid original health bounds');
    return {hp:verifiedMaximum,max_hp:verifiedMaximum,original_hp:originalCurrent};
  }
  function snapshotHealth(raw,maximum){
    if(!Number.isInteger(raw)||raw < -2147483648||!Number.isInteger(maximum)||maximum<1||maximum>10000000||raw>maximum)
      throw new Error('invalid player health state');
    return {hp:Math.max(0,raw),max_hp:maximum,dead:raw<=0};
  }
  function resumeHealth(saved,maximum){
    snapshotHealth(0,maximum);
    if(!saved||!Number.isInteger(saved.hp)||!Number.isInteger(saved.max_hp)||saved.max_hp<1||
        saved.max_hp>10000000||saved.hp<0||saved.hp>saved.max_hp)throw new Error('invalid portable player health');
    return Math.min(maximum,Math.ceil(saved.hp*maximum/saved.max_hp));
  }
  const api={spawnHealth,snapshotHealth,resumeHealth};root.PlayerVitalsCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
