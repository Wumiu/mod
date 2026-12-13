/* Portable Counter data. No CValue/string/renderer pointer is transmitted. */
(function(root){
  'use strict';
  function validate(p,width,height){
    if(!p||p.kind!=='counter')throw new Error('unsupported counter presentation');
    for(const k of ['x','y','width','height','box_width','box_height','minimum','maximum'])
      if(!Number.isInteger(p[k]))throw new Error('invalid counter integer '+k);
    if(p.x< -8192||p.x>width+8192||p.y< -8192||p.y>height+8192||
        p.minimum< -2147483648||p.maximum>2147483647||p.minimum>p.maximum)
      throw new Error('counter geometry/range exceeds native bounds');
    for(const k of ['width','height','box_width','box_height'])if(p[k]<0||p[k]>8192)
      throw new Error('counter dimensions exceed native bounds');
    for(const k of ['value','minimum_double','maximum_double'])if(!Number.isFinite(p[k])||Math.abs(p[k])>1e12)
      throw new Error('nonfinite or excessive numeric counter '+k);
    if(p.minimum_double>p.maximum_double||p.value<p.minimum_double||p.value>p.maximum_double)
      throw new Error('counter value outside native range');
    for(const k of ['color1','color2'])if(!Number.isInteger(p[k])||p[k]<0||p[k]>0xffffffff)
      throw new Error('invalid native Counter color');
    return Object.fromEntries(['kind','x','y','width','height','box_width','box_height','minimum','maximum',
      'minimum_double','maximum_double','value','color1','color2'].map(k=>[k,p[k]]));
  }
  // The original Counter position includes the host's camera offset. Use the
  // local camera even when the two players stand on different floors.
  function atCamera(model,host,local,width,height){
    if(!host||!local||![host.cam_x,host.cam_y,local.cam_x,local.cam_y].every(Number.isSafeInteger))return model;
    const x=local.cam_x+(model.x-host.cam_x),y=local.cam_y+(model.y-host.cam_y);
    if(x< -8192||x>width+8192||y< -8192||y>height+8192)return model;
    return {...model,x,y};
  }
  const api={validate,atCamera};root.CounterVisualCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
