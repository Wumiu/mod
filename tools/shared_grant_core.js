/* One application of a host pickup grant. Add applies the delta once.
 * Set never lowers a cell. Overflow and a bad command are skips, not throws. */
(function(root){
  'use strict';
  const MAX=2147483647;
  function nextValue(current, command){
    if(!Number.isSafeInteger(current)||current<0||current>MAX||!command)return {write:false, reason:'skip'};
    if(command.operation==='add'){
      if(!Number.isSafeInteger(command.delta)||command.delta<1)return {write:false, reason:'skip'};
      if(current>MAX-command.delta)return {write:false, reason:'overflow'};
      return {write:true, value:current+command.delta};
    }
    if(command.operation==='set'){
      if(!Number.isSafeInteger(command.after)||command.after<0||command.after>MAX)return {write:false, reason:'skip'};
      if(current>=command.after)return {write:false, reason:'held'};
      return {write:true, value:command.after};
    }
    return {write:false, reason:'skip'};
  }
  const api={nextValue, MAX};
  root.SharedGrantCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
