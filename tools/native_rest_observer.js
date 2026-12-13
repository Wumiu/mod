/* Observe only the original, statically verified accepted-statue action.
 * Does not replay rest, write saves or initiate a native enemy reset.
 */
(function(root){
  'use strict';
  root.NativeRestObserver={create({game,rh,frame,program,actions,record,inTable}){
    const source=ptr(record.addr),original={...record,p:source},approved=new Set(actions.map(n=>ptr(program).add(n).toString()));
    let pending=null,serial=0,active=true;
    function current(){return active&&game.base.add(0x9e5dc).readPointer().equals(rh)&&rh.add(0x1c).readPointer().equals(frame);}
    function countdown(){
      if(!current()||!inTable(original))return 0;
      const offset=source.add(0x80).readU32(),v=source.add(offset);
      if(offset<0x130||offset+0x6c>source.add(4).readU32()||v.add(4).readU32()<=14)
        throw new Error('statue state lost its verified value layout');
      const value=v.readPointer().add(14*16);
      return value.readU32()===0?value.add(8).readS32():value.readU32()===2?value.add(8).readDouble():NaN;
    }
    const hook=Interceptor.attach(game.base.add(0x1dca0),{
      onEnter(args){this.approved=current()&&approved.has(args[0].toString());},
      onLeave(){
        if(!this.approved||!current()||!inTable(original))return;
        if(countdown()!==60)throw new Error('accepted statue action did not set its verified countdown');
        pending={serial:++serial,x:ptr(CONFIG.body.addr).add(0x4c).readS32(),y:ptr(CONFIG.body.addr).add(0x54).readS32()};
        send({kind:'native_statue_accepted',...pending,role:CONFIG.role,epoch:CONFIG.epoch,resource:CONFIG.frame_resource,frame_resource:CONFIG.frame_resource});
      }
    });
    return {poll(){const p=pending;pending=null;return p;},countdown,summary(){return {accepted:serial};},stop(){active=false;hook.detach();}};
  }};
})(globalThis);
