/* Capture P2's initial ordinary motion values from the actual event controller.
 * Never follow P1's transient movement values or change any original actor.
 */
(function(root){
  'use strict';
  root.NativeLocomotionProfile={create({rh,record,fields,units_per_pixel}){
    const p=ptr(record.addr);let captured=null,raw=null;
    function value(index){
      const offset=p.add(0x80).readU32(),size=p.add(4).readU32();
      if(offset<0x88||offset+0x6c>size)throw new Error('invalid original locomotion value structure');
      const v=p.add(offset),count=v.add(4).readU32();
      if(count>4096||!Number.isInteger(index)||index<0||index>=count)throw new Error('locomotion field outside the controller');
      const a=v.readPointer().add(index*16),tag=a.readU32();
      const n=tag===0?a.add(8).readS32():tag===2?a.add(8).readDouble():NaN;
      if(!Number.isFinite(n)||n<=0||n>6400)throw new Error('invalid original locomotion value');
      return n;
    }
    return {read(){
      if(captured)return {...captured};
      if(units_per_pixel!==100||!rh.add(0x1278).readPointer().add(record.num*8).readPointer().equals(p)||
          p.readS16()!==record.num||p.add(0x1a).readU16()!==record.creation_id||p.add(0x12).readU16()!==741||
          !p.add(8).readPointer().equals(rh))throw new Error('original locomotion controller changed');
      raw={gravity:value(fields.gravity),jump_strength:value(fields.jump_strength)};
      captured={gravity:raw.gravity/100,jumpSpeed:raw.jump_strength/100};
      return {...captured};
    },summary(){return {raw,values:captured,source:'original event controller 741',
      capture:'private initial values; does not track P1 changes',special_movement_complete:false};}};
  }};
})(globalThis);
