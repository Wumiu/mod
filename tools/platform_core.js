/* Flat single-direction floors use a swept feet/rectangle crossing test.
 * These collision markers are deliberately hidden; visibility is irrelevant.
 */
(function(root){
  'use strict';
  function flat(p){return p.width>0&&p.height>0&&p.height<=8&&p.angle===0&&p.scale_x===1&&p.scale_y===1;}
  function crosses(body,x,y,motion,platforms){
    if(motion.axis!=='y'||motion.direction<=0)return false;
    const bottomOffset=body.height-body.hotspot_y,left=x-body.hotspot_x,right=left+body.width;
    const previousBottom=motion.previousY+bottomOffset,bottom=y+bottomOffset;
    return platforms.some(p=>flat(p)&&left<p.x-p.hotspot_x+p.width&&right>p.x-p.hotspot_x&&
      previousBottom<=p.y-p.hotspot_y&&bottom>p.y-p.hotspot_y);
  }
  const api={flat,crosses};root.PlatformCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
