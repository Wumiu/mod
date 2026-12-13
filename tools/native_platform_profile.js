/* Read the actual original Platform instance; never call extension actions. */
(function(root){
  'use strict';
  root.NativePlatformProfile={create({rh,record,fields}){
    const p=ptr(record.addr);let reads=0,last=null;
    return {read(){
      if(!rh.add(0x1278).readPointer().add(record.num*8).readPointer().equals(p)||
          p.readS16()!==record.num||p.add(0x1a).readU16()!==record.creation_id||
          p.add(0x12).readU16()!==record.oi||p.add(0x18).readS16()!==32||
          !p.add(8).readPointer().equals(rh)||p.add(4).readU32()<0x1b4)
        throw new Error('original Platform instance changed');
      const raw={};for(const [key,offset] of Object.entries(fields))raw[key]=p.add(offset).readS32();
      const values=PlatformProfileCore.vertical(raw);reads++;last={raw,values};return values;
    },summary(){return {reads,...last,jump_hold_applied:false,
      note:'MFX getters only. This game uses event-driven velocity; stair limits are collision-adapter policy, not native locomotion equivalence.'};}};
  }};
})(globalThis);
