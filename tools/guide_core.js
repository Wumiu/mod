/* Position a teammate marker on the current world viewport boundary. */
(function(root){
  'use strict';
  function layout(target,focus,view){
    for(const p of [target,focus])if(!p||!Number.isFinite(p.x)||!Number.isFinite(p.y))throw new Error('invalid guide coordinates');
    if(!view||!['x','y','width','height'].every(k=>Number.isFinite(view[k]))||view.width<96||view.height<96||view.width>8192||view.height>8192)
      throw new Error('invalid guide viewport');
    const cx=view.x+view.width/2,cy=view.y+view.height/2,dx=target.x-cx,dy=target.y-cy;
    const hx=view.width/2-32,hy=view.height/2-32;
    if(Math.abs(dx)<=hx&&Math.abs(dy)<=hy)return {visible:false};
    const scale=Math.min(dx?hx/Math.abs(dx):Infinity,dy?hy/Math.abs(dy):Infinity);
    return {visible:true,x:Math.round(cx+dx*scale),y:Math.round(cy+dy*scale),
      angle:Math.atan2(-dy,dx)*180/Math.PI||0,distance:Math.round(Math.hypot(target.x-focus.x,target.y-focus.y))};
  }
  const api={layout};root.GuideCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
