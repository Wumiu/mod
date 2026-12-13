/* Private compiled-action construction; no pointers, allocation or game calls. */
(function(root) {
  'use strict';
  function livesAction(player, amount, operation) {
    if(!Number.isInteger(player)||player<0||player>3||!Number.isInteger(amount)||amount<0||amount>2147483647||
        !['set','subtract'].includes(operation))throw new Error('invalid native Lives action');
    const bytes=new Uint8Array(34),v=new DataView(bytes.buffer);
    v.setUint16(0,34,true);v.setInt16(2,-7,true);v.setInt16(4,operation==='set'?1:7,true);
    v.setUint16(6,player,true);v.setUint8(12,1);
    v.setUint16(14,20,true);v.setUint16(16,22,true);
    v.setInt16(20,-1,true);v.setInt16(22,0,true);v.setUint16(24,10,true);v.setInt32(26,amount,true);
    return bytes;
  }
  function frameAction(resource){
    if(!Number.isInteger(resource)||resource<9||resource>14)throw new Error('invalid native gameplay destination');
    const bytes=livesAction(0,resource+1,'set'),v=new DataView(bytes.buffer);
    v.setInt16(2,-3,true);v.setInt16(4,2,true);return bytes;
  }
  const api={livesAction,frameAction};root.NativeEventCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
