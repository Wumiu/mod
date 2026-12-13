/* Native teammate marker for off-screen players in the same resource space.
 * Uses the game's warp-arrow template; no external overlay or input injection.
 */
(function(root){
  'use strict';
  root.NativeReplicaGuide={create({game,rh,spawn,spawnTemplate,position,apply,template,numberTemplate,
      target='p1',focus='p2',inTable,numberLayer,arrowLayer}){
    const native={abi:'fastcall',traps:'none'};
    const show=new NativeFunction(game.base.add(0xe730),'void',['pointer'],native);
    const hide=new NativeFunction(game.base.add(0xe6e0),'void',['pointer'],native);
    const normalize=new NativeFunction(game.base.add(0x13850),'void',['pointer','pointer'],native);
    const setCounter=new NativeFunction(game.base.add(0x138f0),'void',['pointer','pointer'],native);
    const animate=new NativeFunction(game.base.add(0x4b4b0),'void',['pointer','int'],native);
    const update=apply||function(record,pose){
      const p=record.p,a=p.add(p.add(0xb8).readU32());
      a.writeS32(pose.animation+1);a.add(4).writeS32(pose.direction+1);a.add(0x4c).writeS32(pose.frame+1);
      a.add(0xc).writeS32(0);p.add(0xec).writeS32(pose.direction);
      p.add(0xe0).writeFloat(pose.scale_x);p.add(0xe4).writeFloat(pose.scale_y);p.add(0xe8).writeFloat(pose.angle);
      animate(p,0);position(p,pose.x,pose.y);a.add(0xc).writeS32(1);
    };
    const value=Memory.alloc(16);let arrow=null,number=null,visible=false,lastDistance=null,updates=0;
    return {start(){
      if(!template)return;
      if(!numberTemplate||!Number.isInteger(numberTemplate.hfii))throw new Error('guide number template is incomplete');
      if(numberLayer===undefined)numberLayer=template.layer;
      if(arrowLayer===undefined)arrowLayer=template.layer;
      if(!Number.isInteger(numberLayer)||numberLayer<0||numberLayer>31)throw new Error('invalid guide number layer');
      if(!Number.isInteger(arrowLayer)||arrowLayer<0||arrowLayer>31)throw new Error('invalid guide arrow layer');
      arrow=spawnTemplate({...template,layer:arrowLayer},0,0,1);
      number=spawnTemplate({oi:numberTemplate.oi,hfii:numberTemplate.hfii,layer:numberLayer},0,0);
      for(const r of [arrow,number]){r.p.add(0x78).writeU32(r.p.add(0x78).readU32()&~0x0800);hide(r.p);}
    },draw(poses){
      if(!arrow)return;
      if(inTable&&[arrow,number].some(r=>!inTable(r)||!r.hidden||r.queued))throw new Error('teammate guide identity changed');
      const point=GuideCore.layout(poses[target],poses[focus],{x:rh.add(0xb0).readS32(),y:rh.add(0xb4).readS32(),
        width:rh.add(0x19c).readS32(),height:rh.add(0x1a0).readS32()});
      if(point.visible){
        update(arrow,{...point,animation:0,direction:0,frame:0,scale_x:0.75,scale_y:0.75});
        position(number.p,point.x,point.y+20);
        if(lastDistance!==point.distance){
          value.writeByteArray(new Uint8Array(16));value.add(8).writeS32(point.distance);
          normalize(number.p,value);setCounter(number.p,value);lastDistance=point.distance;
        }
        if(!visible){show(arrow.p);show(number.p);}
      }else if(visible){hide(arrow.p);hide(number.p);}
      visible=point.visible;updates++;
    },hide(){if(!arrow)return;if(visible){hide(arrow.p);hide(number.p);}visible=false;},order(){return arrow?[arrow,number].map((record,i)=>({key:'guide'+i,record,
      style:{layer:template.layer,z:0x7ffffffe}})):[];},
    summary(){return {available:!!template,updates,visible,distance:lastDistance,
      target,focus,scope:'same resource only; cross-resource routing remains unsupported'};}};
  }};
})(globalThis);
