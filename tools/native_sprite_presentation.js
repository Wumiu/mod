/* SDK sprite presentation APIs, traced through the pinned EXE delay thunks.
 * Ordinal 83 = ModifSpriteEffect; 97 = MoveSpriteBefore (WINAPI/stdcall).
 * Runtime shader objects belong to their own process and are never copied.
 */
(function(root){
  'use strict';
  root.NativeSpritePresentation={create({game,rh}){
    const effect=new NativeFunction(game.base.add(0x5fe85),'pointer',['pointer','pointer','uint','uint'],{abi:'stdcall',traps:'none'});
    const before=new NativeFunction(game.base.add(0x5fe8f),'void',['pointer','pointer','pointer'],{abi:'stdcall',traps:'none'});
    const flushOrder=new NativeFunction(game.base.add(0x21830),'void',['pointer'],{abi:'fastcall',traps:'none'});
    let lastOrder='',effects=0,orders=0,shaderMismatch=new Set();
    return {style(record,style){
      const p=record.p,rs=p.add(p.add(0xbc).readU32()),current=rs.add(0x18).readU32();
      const shader=(style.effect&0xfff)===13,localShader=(current&0xfff)===13;
      if(shader||localShader){
        // Preserve a valid, independently constructed local shader. Replacing
        // it needs the original ownership-aware effect action, not a raw write.
        if(shader!==localShader)shaderMismatch.add(record.oi);
        return;
      }
      if(current===style.effect&&rs.add(0x1c).readU32()===style.effect_param)return;
      rs.add(0x18).writeU32(style.effect);rs.add(0x1c).writeU32(style.effect_param);p.add(0xfc).writeS32(1);
      const sprite=p.add(0xd4).readPointer();if(!sprite.isNull())effect(rh.readPointer(),sprite,style.effect,style.effect_param);
      effects++;
    },order(entries){
      const sorted=entries.slice().sort((a,b)=>a.style.layer-b.style.layer||a.style.z-b.style.z||a.key.localeCompare(b.key));
      const signature=sorted.map(e=>e.key+':'+e.record.num+':'+e.record.creation_id+':'+e.style.layer+':'+e.record.p.add(0xd4).readPointer()).join(',');
      if(signature===lastOrder)return;
      flushOrder(rh);
      for(let i=sorted.length-2;i>=0;i--){
        const a=sorted[i],b=sorted[i+1];if(a.style.layer!==b.style.layer)continue;
        const sa=a.record.p.add(0xd4).readPointer(),sb=b.record.p.add(0xd4).readPointer();
        if(!sa.isNull()&&!sb.isNull())before(rh.readPointer(),sa,sb);
      }
      lastOrder=signature;orders++;
    },summary(){return {effects,orders,shader_mismatch_types:[...shaderMismatch]};}};
  }};
})(globalThis);
