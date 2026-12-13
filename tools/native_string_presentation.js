/* Call the original ownership-aware UTF-16 buffer setter on private instances.
 * Never copy a host pointer, font handle or allocated native text buffer.
 */
(function(root){
  'use strict';
  root.NativeStringPresentation={create({game,position,inTable}){
    const write=new NativeFunction(game.base.add(0x3f950),'void',['pointer','pointer'],{abi:'fastcall',traps:'none'});
    const last=new Map();let updates=0;
    function read(p){
      if(p.add(0x18).readS16()!==3||p.add(4).readU32()<0x2ec)throw new Error('unsupported original String instance');
      const text=p.add(0x2dc).readPointer(),bytes=p.add(0x2e0).readU32();let value='';
      if(!text.isNull()){
        if(bytes<2||bytes>2*1025||bytes%2)throw new Error('world text exceeds portable length');
        let terminated=false;for(let i=0;i<bytes/2;i++){
          const code=text.add(i*2).readU16();if(!code){terminated=true;break;}value+=String.fromCharCode(code);
        }
        if(!terminated)throw new Error('unterminated original text buffer');
      }else if(bytes)throw new Error('missing original text buffer');
      return {kind:'string',x:p.add(0x4c).readS32(),y:p.add(0x54).readS32(),text:value,color:p.add(0x2e8).readU32(),
        width:p.add(0x60).readS32(),height:p.add(0x64).readS32(),box_width:p.add(0x2c0).readS32(),box_height:p.add(0x2c4).readS32()};
    }
    return {read,apply(r,model){
      if(!r||r.hidden!==true||r.queued||typeof inTable!=='function'||!inTable(r))
        throw new Error('world String writes require a live private replica');
      const p=r.p;StringVisualCore.validate(model,CONFIG.width,CONFIG.height);
      if(p.add(0x18).readS16()!==3||p.add(4).readU32()<0x2ec)throw new Error('world String template type changed');
      position(p,model.x,model.y);const key=r.num+':'+r.creation_id,fingerprint=JSON.stringify(model);
      if(last.get(key)===fingerprint)return;
      const input=Memory.allocUtf16String(model.text);write(p,input);
      if(read(p).text!==model.text)throw new Error('native String buffer allocation/copy failed');
      p.add(0x2a8).writeS32(-1); // same direct-string paragraph marker as action 88
      p.add(0x2c0).writeS32(model.box_width);p.add(0x2c4).writeS32(model.box_height);
      p.add(0x60).writeS32(model.width);p.add(0x64).writeS32(model.height);p.add(0x2e8).writeU32(model.color);
      p.add(0x2db).writeU8(1);p.add(0xfc).writeS32(1);
      const redraw=p.add(0x8c).readPointer();if(redraw.isNull())throw new Error('missing native text redraw callback');
      new NativeFunction(redraw,'void',['pointer'],{abi:'stdcall',traps:'none'})(p);
      p.add(0xfc).writeS32(1);last.set(key,fingerprint);updates++;
    },forget(r){last.delete(r.num+':'+r.creation_id);},summary(){return {updates,tracked:last.size,dynamic_font_complete:false};}};
  }};
})(globalThis);
