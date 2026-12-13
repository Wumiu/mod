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
    const updateSprite=new NativeFunction(game.base.add(0xe560),'void',['pointer'],{abi:'stdcall',traps:'none'});
    function flushSprite(p){
      try{
        if(!p||p.add(0x18).readS16()!==2||(p.add(0x7c).readU16()&1))return;
        const sp=p.add(0xd4).readPointer();
        if(sp&&!sp.isNull()){updateSprite(p);p.add(0xfc).writeS32(0);}
      }catch(error){}
    }
    function forceOpaque(p){
      try{
        const sOff=p.add(0xbc).readU32(),size=p.add(4).readU32();
        if(sOff>=0x130&&sOff+0x24<=size){
          // Clear semi-transparent / hidden sprite flags so cutscene fades cannot hide the marker.
          const ef=p.add(sOff+0x14).readU32();
          if((ef&0xfff)!==0||((ef&0x10000000)!==0&&((p.add(sOff+0x18).readU32()>>>24)&0xff)<0xff)){
            p.add(sOff+0x14).writeU32(0);p.add(sOff+0x18).writeU32(0);
          }
          const fl=p.add(sOff+0x20).readU16();
          if((fl&0x20)===0||(fl&1)!==0)p.add(sOff+0x20).writeU16((fl|0x20)&~1);
        }
      }catch(error){}
    }
    const update=apply||function(record,pose){
      const p=record.p,a=p.add(p.add(0xb8).readU32());
      a.writeS32(pose.animation+1);a.add(4).writeS32(pose.direction+1);a.add(0x4c).writeS32(pose.frame+1);
      a.add(0xc).writeS32(0);p.add(0xec).writeS32(pose.direction);
      p.add(0xe0).writeFloat(pose.scale_x);p.add(0xe4).writeFloat(pose.scale_y);p.add(0xe8).writeFloat(pose.angle);
      animate(p,0);position(p,pose.x,pose.y);a.add(0xc).writeS32(1);
      forceOpaque(p);flushSprite(p);
    };
    const value=Memory.alloc(16);let arrow=null,number=null,visible=false,lastDistance=null,updates=0,rebuilds=0;
    function spawnPair(){
      if(!template)return false;
      if(!numberTemplate||!Number.isInteger(numberTemplate.hfii))throw new Error('guide number template is incomplete');
      if(numberLayer===undefined)numberLayer=template.layer;
      if(arrowLayer===undefined)arrowLayer=template.layer;
      if(!Number.isInteger(numberLayer)||numberLayer<0||numberLayer>31)throw new Error('invalid guide number layer');
      if(!Number.isInteger(arrowLayer)||arrowLayer<0||arrowLayer>31)throw new Error('invalid guide arrow layer');
      arrow=spawnTemplate({...template,layer:arrowLayer},0,0,1);
      number=spawnTemplate({oi:numberTemplate.oi,hfii:numberTemplate.hfii,layer:numberLayer},0,0);
      for(const r of [arrow,number]){r.p.add(0x78).writeU32(r.p.add(0x78).readU32()&~0x0800);hide(r.p);}
      visible=false;lastDistance=null;
      return true;
    }
    function alive(){
      return !!(arrow&&number&&(!inTable||[arrow,number].every(r=>inTable(r)&&r.hidden&&!r.queued&&!(r.p.add(0x7c).readU16()&1))));
    }
    return {start(){
      spawnPair();
    },draw(poses){
      if(!template)return;
      if(!alive()){
        // Self-heal if a native room-wipe or cutscene cleared the marker objects.
        if(rebuilds>=16)return;
        rebuilds++;
        if(!spawnPair())return;
      }
      const view={x:rh.add(0xb0).readS32(),y:rh.add(0xb4).readS32(),
        width:rh.add(0x19c).readS32(),height:rh.add(0x1a0).readS32()};
      const point=GuideCore.layout(poses[target],poses[focus],view);
      if(point.visible){
        update(arrow,{...point,animation:0,direction:0,frame:0,scale_x:1.05,scale_y:1.05});
        // Keep the distance counter tucked inside the viewport even when peer is below/side.
        const numX=Math.max(view.x+32,Math.min(view.x+view.width-32,point.x));
        const numY=point.y>view.y+view.height-54?point.y-22:point.y+20;
        position(number.p,numX,numY);
        if(lastDistance!==point.distance){
          value.writeByteArray(new Uint8Array(16));value.add(8).writeS32(point.distance);
          normalize(number.p,value);setCounter(number.p,value);lastDistance=point.distance;
        }
        // Re-assert show every visible tick so native fades/cutscenes never leave it hidden.
        show(arrow.p);show(number.p);
        flushSprite(arrow.p);
      }else if(visible){hide(arrow.p);hide(number.p);}
      visible=point.visible;updates++;
    },hide(){if(!arrow)return;if(visible){try{hide(arrow.p);hide(number.p);}catch(error){}}visible=false;},order(){return arrow?[arrow,number].map((record,i)=>({key:'guide'+i,record,
      style:{layer:arrowLayer===undefined?template.layer:arrowLayer,z:0x7ffffffe}})):[];},
    summary(){return {available:!!template,updates,visible,distance:lastDistance,rebuilds,
      target,focus,scope:'same resource only; cross-resource routing remains unsupported'};}};
  }};
})(globalThis);
