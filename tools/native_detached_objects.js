/* Own native instances without compiled same-type selections. Game thread only. */
(function(root){
  'use strict';
  root.NativeDetachedObjects={create({rh,create}){
    const owned=[];
    function valid(p,e){return !p.isNull()&&p.readS16()===e.num&&p.add(0x1a).readU16()===e.creation_id&&
      p.add(0x12).readU16()===e.oi&&p.add(8).readPointer().equals(rh);}
    function inTable(r){return rh.add(0x1278).readPointer().add(r.num*8).readPointer().equals(r.p)&&valid(r.p,r);}
    let oilCache=null;
    function oilFor(oi){
      const base=rh.add(0x58).readPointer(),count=rh.add(0x54).readU32();
      if(count>32767)throw new Error('invalid OIL bank');
      if(typeof base.equals==='function'){
        if(!oilCache||!oilCache.base.equals(base)||oilCache.count!==count){
          const map=new Map();
          for(let i=0;i<count;i++){const oil=base.add(i*0x92),k=oil.readU16();if(!map.has(k))map.set(k,oil);}
          oilCache={base,count,map};
        }
        const hit=oilCache.map.get(oi);if(hit)return hit;
        throw new Error('template type is absent from this frame');
      }
      for(let i=0;i<count;i++){const oil=base.add(i*0x92);if(oil.readU16()===oi)return oil;}
      throw new Error('template type is absent from this frame');
    }
    function headObject(oil,oi){
      const head=oil.add(6).readS16(),count=oil.add(0x10).readS32();
      if(count<0||count>32767||(head<0)!==(count===0))throw new Error('inconsistent same-type list');
      if(head<0)return null;
      const p=rh.add(0x1278).readPointer().add(head*8).readPointer();
      if(p.isNull()||p.readS16()!==head||p.add(0x12).readU16()!==oi||
          !p.add(0x1c).readPointer().equals(oil)||p.add(0x14).readS16()>=0)
        throw new Error('same-type head changed');
      return p;
    }
    function spawnTemplate(template,x,y,flags=0){
      const {oi,hfii,layer}=template;
      if(!Number.isInteger(oi)||oi<0||oi>=0x8000||!Number.isInteger(hfii)||hfii<0||hfii>=0xffff||
          !Number.isInteger(layer)||layer<0||layer>31||![0,1].includes(flags))throw new Error('invalid native template');
      const oil=oilFor(oi),old=headObject(oil,oi);
      const backup={head:oil.add(6).readS16(),selection:oil.add(2).readS16(),
        runtime:oil.add(0xc).readByteArray(0x24),count:oil.add(0x10).readS32(),
        previous:old?old.add(0x14).readS16():null,nextSelected:old?old.add(2).readS16():null};
      const slot=create(hfii,oi,x,y,-1,flags,layer,-1);
      if(slot<0)throw new Error('native create refused');
      const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();
      const r={p,num:slot,creation_id:p.add(0x1a).readU16(),oi,oil,hidden:false,queued:false};owned.push(r);
      if(!valid(p,r)||oil.add(6).readS16()!==slot||oil.add(0x10).readS32()!==backup.count+1||
          p.add(0x14).readS16()>=0||(old&&p.add(0x16).readS16()!==backup.head)||
          (!old&&p.add(0x16).readS16()>=0)||(old&&old.add(0x14).readS16()!==slot))
        throw new Error('native creation did not prepend the expected same-type chain');
      r.sentinel=p.add(0x14).readS16();
      if(old){old.add(0x14).writeS16(backup.previous);old.add(2).writeS16(backup.nextSelected);}
      oil.add(6).writeS16(backup.head);oil.add(2).writeS16(backup.selection);
      oil.add(0xc).writeByteArray(backup.runtime);
      p.add(0x16).writeS16(-32768);p.add(2).writeS16(-32768);r.hidden=true;
      return r;
    }
    function spawn(expected,x,y,layerOverride){
      const old=ptr(expected.addr);
      if(!valid(old,expected))throw new Error('spawn template identity changed');
      const oil=old.add(0x1c).readPointer();
      if(oil.add(0x10).readS32()!==1||oil.add(6).readS16()!==expected.num||old.add(0x16).readS16()>=0)
        throw new Error('spawn requires one original instance');
      const layer=layerOverride===undefined?old.add(0x84).readU32():layerOverride;
      if(!Number.isInteger(layer)||layer<0||layer>old.add(0x84).readU32())throw new Error('invalid private spawn layer');
      const r=spawnTemplate({oi:expected.oi,hfii:old.add(0x10).readU16(),layer},x,y);
      send({kind:'spawn',slot:r.num,generation:r.creation_id,oi:r.oi,address:r.p.toString(),x,y,event_list_hidden:true});
      return r;
    }
    function reinsert(r){
      if(!r.hidden)return;
      if(!inTable(r))throw new Error('cannot reinsert an expired native identity');
      const oil=r.oil,first=headObject(oil,r.oi),head=oil.add(6).readS16();
      if(head===r.num)throw new Error('detached instance already in its chain');
      r.p.add(0x14).writeS16(first?first.add(0x14).readS16():r.sentinel);
      r.p.add(0x16).writeS16(first?head:-32768);
      if(first)first.add(0x14).writeS16(r.num);
      oil.add(6).writeS16(r.num);oil.add(0x10).writeS32(oil.add(0x10).readS32()+1);r.hidden=false;
    }
    function prune(){for(let i=owned.length-1;i>=0;i--)if(owned[i].queued&&!inTable(owned[i]))owned.splice(i,1);}
    return {owned,valid,inTable,spawn,spawnTemplate,reinsert,prune};
  }};
})(globalThis);
