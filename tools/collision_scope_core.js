/* Native collision type lists: repeated {OI, OIL index}, then {-1,-1}. */
(function(root){
  'use strict';
  function typeList(rows){
    if(!Array.isArray(rows)||rows.length>4096)throw new Error('collision type list exceeds bound');
    const bytes=new Uint8Array((rows.length+1)*4),v=new DataView(bytes.buffer),seen=new Set();
    rows.forEach((r,i)=>{
      if(!r||!Number.isInteger(r.oi)||r.oi<0||r.oi>=32768||
          !Number.isInteger(r.index)||r.index<0||r.index>=32768||seen.has(r.index))
        throw new Error('invalid or duplicate native collision type');
      seen.add(r.index);v.setUint16(i*4,r.oi,true);v.setUint16(i*4+2,r.index,true);
    });
    v.setInt16(rows.length*4,-1,true);v.setInt16(rows.length*4+2,-1,true);return bytes;
  }
  const api={typeList};root.CollisionScopeCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
