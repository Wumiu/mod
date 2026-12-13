/* Client-only P2 HP counters. No Lives-slot or save writes on the receiver. */
(function(root){
  'use strict';
  root.NativeReplicaHealthDisplay={create({game,spawn,position,inTable,numberTemplate,barTemplate,layer}){
    const native={abi:'fastcall',traps:'none'};
    const normalize=new NativeFunction(game.base.add(0x13850),'void',['pointer','pointer'],native);
    const setCounter=new NativeFunction(game.base.add(0x138f0),'void',['pointer','pointer'],native);
    const show=new NativeFunction(game.base.add(0xe730),'void',['pointer'],native);
    const value=Memory.alloc(16);let number=null,bar=null,lastHP=null,lastMax=null,lastBarMax=null,lastProgress=null,updates=0,original=null,restored=false;
    const originalBar={...barTemplate,p:ptr(barTemplate.addr)};
    function current(p){const tag=p.add(0x2b0).readU32();return tag===0?~p.add(0x2b8).readS32():tag===2?p.add(0x2b8).readDouble():NaN;}
    function write(p,n){
      value.writeByteArray(new Uint8Array(16));
      if(Number.isInteger(n)){value.add(8).writeS32(n);}else{value.writeU32(2);value.add(8).writeDouble(n);}
      normalize(p,value);setCounter(p,value);
      if(current(p)!==n)throw new Error('replica HP counter readback mismatch');
    }
    return {start(){
      if(!inTable(originalBar))throw new Error('client HUD template identity changed');
      original={value:current(originalBar.p),min:originalBar.p.add(0x2a8).readS32(),max:originalBar.p.add(0x2ac).readS32(),
        min_double:originalBar.p.add(0x2c8).readDouble(),max_double:originalBar.p.add(0x2d0).readDouble()};
      if(!Number.isFinite(original.value))throw new Error('client HUD value is not numeric');
      number=spawn(numberTemplate,0,0,layer);bar=spawn(barTemplate,0,0,layer);
      for(const r of [number,bar]){
        r.p.add(0x78).writeU32(r.p.add(0x78).readU32()&~0x0800);show(r.p);
      }
      bar.p.add(0x2c0).writeS32(80);bar.p.add(0x2c4).writeS32(4);
      bar.p.add(0x60).writeS32(80);bar.p.add(0x64).writeS32(4);
    },draw(pose,vitals){
      if(!number||[number,bar].some(r=>!inTable(r)||!r.hidden||r.queued))throw new Error('replica HP display identity changed');
      position(number.p,pose.x+2,pose.y-61);position(bar.p,pose.x-50,pose.y-51);
      const recovering=vitals.dead&&vitals.recovery;
      const barMax=recovering?vitals.recovery.revive_required:vitals.max_hp;
      const progress=recovering?vitals.recovery.revive_progress:vitals.hp;
      if(lastMax!==vitals.max_hp||lastBarMax!==barMax){
        if(!inTable(originalBar))throw new Error('client HUD identity changed');
        for(const [r,maximum] of [[bar,barMax],[originalBar,vitals.max_hp]]){
          r.p.add(0x2a8).writeS32(0);r.p.add(0x2ac).writeS32(maximum);
          r.p.add(0x2c8).writeDouble(0);r.p.add(0x2d0).writeDouble(maximum);
        }
      }
      if(lastHP===vitals.hp&&lastMax===vitals.max_hp&&lastBarMax===barMax&&lastProgress===progress)return;
      for(const r of [number,originalBar])write(r.p,vitals.hp);write(bar.p,progress);
      lastHP=vitals.hp;lastMax=vitals.max_hp;lastBarMax=barMax;lastProgress=progress;updates++;
    },cleanup(){
      if(restored||!original)return;
      if(inTable(originalBar)){
        const p=originalBar.p;p.add(0x2a8).writeS32(original.min);p.add(0x2ac).writeS32(original.max);
        p.add(0x2c8).writeDouble(original.min_double);p.add(0x2d0).writeDouble(original.max_double);write(p,original.value);
      }
      restored=true;
    },order(){return number?[number,bar].map((record,i)=>({key:'p2hud'+i,record,style:{layer,z:0x7fffffff}})):[];},
    summary(){return {updates,last_hp:lastHP,max_hp:lastMax,original_hud_restored:restored};}};
  }};
})(globalThis);
