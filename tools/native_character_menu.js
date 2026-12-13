/* An independent P2 menu; the host's original menu/event selections are untouched. */
(function(root){
  'use strict';
  root.NativeCharacterMenu={create({game,rh,spawn,position,inTable,template,layer}){
    const native={abi:'fastcall',traps:'none'},show=new NativeFunction(game.base.add(0xe730),'void',['pointer'],native),
      hide=new NativeFunction(game.base.add(0xe6e0),'void',['pointer'],native);
    const strings=NativeStringPresentation.create({game,position,inTable});let records=[],open=false,selected=0,visible=false;
    return {input(state){
      if(!state||typeof state.open!=='boolean'||!Number.isInteger(state.selected)||state.selected<0||state.selected>5)
        throw new Error('invalid local character menu state');open=state.open;selected=state.selected;
    },start(){
      if(records.length)throw new Error('character menu already initialized');
      for(let i=0;i<2;i++){
        const r=spawn(template,0,0,layer);r.p.add(0x78).writeU32(r.p.add(0x78).readU32()&~0x800);hide(r.p);records.push(r);
      }
    },draw(character,vitals){
      if(!records.length)return;
      if(records.some(r=>!inTable(r)||!r.hidden||r.queued))throw new Error('private character menu identity changed');
      if(!open){if(visible)records.forEach(r=>hide(r.p));visible=false;return;}
      const text=CharacterViewCore.text(character,vitals,selected),x=rh.add(0xb0).readS32()+22,y=rh.add(0xb4).readS32()+65;
      for(let i=0;i<records.length;i++){
        strings.apply(records[i],{kind:'string',x:x+(i===0?1:0),y:y+(i===0?1:0),text,
          width:470,height:440,box_width:470,box_height:440,color:i===0?0:0xffffff});show(records[i].p);
      }
      visible=true;
    },order(){return visible?records.map((record,i)=>({key:'p2menu'+i,record,style:{layer,z:0x7fffffff}})):[];},
    summary(){return {open,selected,visible,...strings.summary()};}};
  }};
})(globalThis);
