/* Original purification birth/cost/animation subtree in a private role domain.
 * Its native qualifier-92 object participates in the existing corpse events. */
(function(root){
  'use strict';
  root.NativePurification={create({game,rh,frame,actors,inTable,number,setNumber,character,register}){
    const cfg=CONFIG.combat.purification;if(!cfg)return null;
    const charge=new PurificationCore.Charge(cfg),invoke=new NativeFunction(game.base.add(0x35eb0),'void',['pointer'],{abi:'fastcall',traps:'none'}),
      destroyScope=new NativeFunction(game.base.add(0x339e0),'void',['pointer'],{abi:'fastcall',traps:'none'});
    let domain=null,casts=0;
    function current(){return game.base.add(0x9e5dc).readPointer().equals(rh)&&rh.add(0x1c).readPointer().equals(frame);}
    return {start(){
      if(!character)throw new Error('purification requires independent magic state');
      for(const oi of cfg.private_actors){const r=actors.get(oi);if(!r||!inTable(r)||!r.hidden)throw new Error('purification role binding missing');}
      domain=NativeEventDomain.create({rh,frame,program:ptr(CONFIG.combat.program),programLength:cfg.program_length,
        groups:cfg.groups,members:cfg.members,rootOffset:cfg.root,invoke,destroyScope,isCurrent:current,inTable});domain.bindThread();
      setNumber(actors.get(607).p,16,0);
    },step(held,alive){
      if(!domain)return;
      const mp=character.snapshot().mp,ready=charge.step(held,alive,mp),control=actors.get(607);
      if(!inTable(control)||!control.hidden||control.queued)throw new Error('purification charge actor expired');
      setNumber(control.p,16,charge.value);
      if(!ready)return;
      const bindings=new Map();for(const oi of cfg.private_actors)bindings.set(oi,[actors.get(oi)]);
      bindings.set(cfg.created.oi,[]);
      const globals=character.globalScope(),privateValue=character.cells.get(3);
      const before=privateValue.readU32()===0?privateValue.add(8).readS32():privateValue.add(8).readDouble();
      let created=[];
      try{created=domain.run(bindings,[{target:globals.array.add(3*16),privateValue}]);}
      catch(error){for(const r of error.created||[])register(r);throw error;}
      for(const r of created){register(r);if(r.oi!==cfg.created.oi)throw new Error('purification constructor escaped its audited subtree');}
      const after=character.snapshot().mp;
      if(created.length!==1||after!==before-cfg.cost||number(control.p,16)!==cfg.reset)throw new Error('original purification result disagrees with its resource contract');
      charge.fired();casts++;send({kind:'p2_purification_cast',mp:after,cost:cfg.cost,slot:created[0].num});
    },summary(){return {casts,charge:charge.value,threshold:cfg.threshold,cost:cfg.cost,domain:domain?domain.summary():null};}};
  }};
})(globalThis);
