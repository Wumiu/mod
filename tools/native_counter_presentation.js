/* Native Counter instances keep their own template and renderer allocations.
 * Fields and setter ABI are the same pinned contracts as the private HP HUD.
 */
(function(root){
  'use strict';
  root.NativeCounterPresentation={create({game,position,inTable}){
    const native={abi:'fastcall',traps:'none'};
    const normalize=new NativeFunction(game.base.add(0x13850),'void',['pointer','pointer'],native);
    const set=new NativeFunction(game.base.add(0x138f0),'void',['pointer','pointer'],native);
    const cell=Memory.alloc(16),last=new Map();let updates=0;
    function read(p){
      if(p.add(0x18).readS16()!==7||p.add(4).readU32()<0x2f0)throw new Error('unsupported native Counter instance');
      const tag=p.add(0x2b0).readU32(),value=tag===0?~p.add(0x2b8).readS32():tag===2?p.add(0x2b8).readDouble():NaN;
      return {kind:'counter',x:p.add(0x4c).readS32(),y:p.add(0x54).readS32(),value,
        width:p.add(0x60).readS32(),height:p.add(0x64).readS32(),box_width:p.add(0x2c0).readS32(),box_height:p.add(0x2c4).readS32(),
        minimum:p.add(0x2a8).readS32(),maximum:p.add(0x2ac).readS32(),
        minimum_double:p.add(0x2c8).readDouble(),maximum_double:p.add(0x2d0).readDouble(),
        color1:p.add(0x2e8).readU32(),color2:p.add(0x2ec).readU32()};
    }
    return {read,apply(r,model){
      if(!r||r.hidden!==true||r.queued||typeof inTable!=='function'||!inTable(r))
        throw new Error('world Counter writes require a live private replica');
      const p=r.p;CounterVisualCore.validate(model,CONFIG.width,CONFIG.height);
      if(p.add(0x18).readS16()!==7||p.add(4).readU32()<0x2f0)throw new Error('Counter template type changed');
      position(p,model.x,model.y);
      const key=r.num+':'+r.creation_id,fingerprint=JSON.stringify(model);
      if(last.get(key)===fingerprint)return;
      p.add(0x2a8).writeS32(model.minimum);p.add(0x2ac).writeS32(model.maximum);
      p.add(0x2c8).writeDouble(model.minimum_double);p.add(0x2d0).writeDouble(model.maximum_double);
      p.add(0x2c0).writeS32(model.box_width);p.add(0x2c4).writeS32(model.box_height);
      p.add(0x60).writeS32(model.width);p.add(0x64).writeS32(model.height);
      p.add(0x2e8).writeU32(model.color1);p.add(0x2ec).writeU32(model.color2);
      cell.writeByteArray(new Uint8Array(16));
      if(Number.isInteger(model.value)&&model.value>=-2147483648&&model.value<=2147483647)cell.add(8).writeS32(model.value);
      else{cell.writeU32(2);cell.add(8).writeDouble(model.value);}
      normalize(p,cell);set(p,cell);
      if(read(p).value!==model.value)throw new Error('native world Counter did not accept its host value');
      // SetCounter returns early when only range, dimensions or colors changed.
      // Rebuild the private renderer for those changes as native color actions do.
      const redraw=p.add(0x8c).readPointer();if(redraw.isNull())throw new Error('missing native Counter redraw callback');
      p.add(0xfc).writeS32(1);new NativeFunction(redraw,'void',['pointer'],{abi:'stdcall',traps:'none'})(p);
      p.add(0xfc).writeS32(1);
      last.set(key,fingerprint);updates++;
    },forget(r){last.delete(r.num+':'+r.creation_id);},summary(){return {updates,tracked:last.size};}};
  }};
})(globalThis);
