/* Match a live qualifier-3 enemy to exactly one compiled spawn marker.
 * Marker identity is the pinned placement key; a duplicate or unknown geometry
 * is rejected instead of binding an arbitrary look-alike. */
(function(root){
  'use strict';
  function match(row,markers){
    if(!row||!Number.isInteger(row.oi)||!Number.isInteger(row.x)||!Number.isInteger(row.y)||
       !Number.isInteger(row.layer))throw new Error('invalid enemy binding row');
    if(!Array.isArray(markers)||markers.length>4096)throw new Error('invalid spawn marker table');
    const matches=[];
    for(const marker of markers){
      if(!marker||typeof marker.id!=='string'||!marker.id.length)throw new Error('invalid spawn marker identity');
      // Pre-enemy_oi preflights only ever carried the OI781 trial markers.
      const enemyOi=marker.enemy_oi===undefined?781:marker.enemy_oi;
      if(enemyOi!==row.oi||marker.x!==row.x||marker.y!==row.y||marker.layer!==row.layer)continue;
      matches.push(marker);
    }
    if(matches.length!==1)return null;
    return matches[0];
  }
  /* A second object at a marker must not kill the session. A dead, inactive or
   * queued holder is replaced. A living holder keeps the id and the new object
   * is left unbound. An unreadable holder is not living, so this does not throw. */
  function keepStationary(holders){
    if(!Array.isArray(holders))return 'keep';
    let living=false;
    for(const holder of holders){
      if(!holder||holder.inTable!==true)continue;
      if(holder.living===true&&holder.queued!==true&&holder.inactive!==true)living=true;
    }
    return living?'keep':'bind';
  }
  const api={match, keepStationary};
  root.EnemyBindingCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
