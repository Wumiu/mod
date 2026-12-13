/* Portable world text. Font/renderer allocations remain local to the template. */
(function(root){
  'use strict';
  function validate(p,width,height){
    if(!p||p.kind!=='string'||typeof p.text!=='string'||p.text.length>1024||p.text.includes('\0'))
      throw new Error('invalid portable world text');
    for(const k of ['x','y','width','height','box_width','box_height','color'])if(!Number.isInteger(p[k]))
      throw new Error('invalid text geometry/color');
    if(p.x< -8192||p.x>width+8192||p.y< -8192||p.y>height+8192||p.color<0||p.color>0xffffffff)
      throw new Error('text geometry/color exceeds native bounds');
    for(const k of ['width','height','box_width','box_height'])if(p[k]<0||p[k]>8192)throw new Error('invalid text dimensions');
    return Object.fromEntries(['kind','x','y','width','height','box_width','box_height','color','text'].map(k=>[k,p[k]]));
  }
  const api={validate};root.StringVisualCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
