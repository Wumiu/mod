/* Original constructor event replay. Activation is initially restricted to the
 * already routed 349 family; other families need complete ownership/resource
 * routing before activation. This is not a second full player controller.
 */
(function(root){
  'use strict';
  root.NativeWeaponReplay={create({game,rh,frame,actors,inTable,number,setNumber,register,getGate,getCharacter=()=>null}){
    const cfg=CONFIG.combat.native_weapon_events;if(!cfg)return null;
    const run=new NativeFunction(game.base.add(0x35eb0),'void',['pointer'],{abi:'fastcall',traps:'none'});
    const destroyScope=new NativeFunction(game.base.add(0x339e0),'void',['pointer'],{abi:'fastcall',traps:'none'});
    let values=new Map(cfg.globals.map(i=>[i,Memory.alloc(16)]));let domain=null,roleGlobals=null,casts=0,createdCount=0,blocked=0;
    function globalArray(){
      const owner=ptr(cfg.global_owner),count=owner.add(0x264).readU32(),array=owner.add(0x268).readPointer();
      if(array.isNull()||count<35||count>8192)throw new Error('native constructor globals changed ownership');
      return array;
    }
    function flags(p){const offset=p.add(0x80).readU32();if(offset<0x88||offset+0x6c>p.add(4).readU32())throw new Error('invalid constructor actor values');return p.add(offset+0x68);}
    function current(){return game.base.add(0x9e5dc).readPointer().equals(rh)&&rh.add(0x1c).readPointer().equals(frame);}
    return {start(){
      const character=getCharacter();
      if(character){values=new Map(cfg.globals.map(i=>[i,character.cells.get(i)]));if([...values.values()].some(p=>!p))throw new Error('constructor character globals missing');}
      const array=globalArray();if(!character)for(const [i,value]of values){
        const src=array.add(i*16);if(![0,2].includes(src.readU32()))throw new Error('constructor global is not numeric');
        value.writeByteArray(src.readByteArray(16));
      }
      const weapon=values.get(34),id=weapon.readU32()===0?weapon.add(8).readS32():weapon.add(8).readDouble();
      if(id!==349)throw new Error('audited native constructor activation currently requires equipped weapon 349');
      domain=NativeEventDomain.create({rh,frame,program:ptr(CONFIG.combat.program),programLength:cfg.program_length,
        groups:cfg.groups,members:cfg.members,rootOffset:cfg.root,invoke:run,destroyScope,isCurrent:current,inTable});
      domain.bindThread();
      const gate=getGate();if(!gate)throw new Error('private globals require the native actor gate');
      if(!character)roleGlobals=NativeRoleGlobals.create({entry:game.base.add(0x48f0),lookup:gate.module.actor_lookup,
        application:game.base.add(0x9e5d4).readPointer(),values});
    },cast(projectiles){
      if(!domain)throw new Error('native constructor domain has not started');
      const body=actors.get(122),weapon=actors.get(490),old=number(body.p,0),guard=flags(weapon.p),oldFlags=guard.readU32();
      const stage=number(weapon.p,4);
      if(!Number.isInteger(stage)||Math.abs(stage)>1000000)throw new Error('invalid native attack-stage value');
      const bindings=new Map();
      for(const oi of cfg.private_actors){const actor=actors.get(oi);if(!actor||!inTable(actor))throw new Error('native constructor actor is unavailable');bindings.set(oi,[actor]);}
      const readonly=CONFIG.platform.record;bindings.set(readonly.oi,[{...readonly,p:ptr(readonly.addr),queued:false}]);
      for(const oi of cfg.constructor_types)bindings.set(oi,projectiles.filter(r=>r.oi===oi&&inTable(r)&&!r.queued));
      const array=globalArray(),globals=[...values].map(([i,privateValue])=>({target:array.add(i*16),privateValue}));
      let made=[];
      try{
        setNumber(body.p,0,stage);guard.writeU32(oldFlags&~(1<<7));made=domain.run(bindings,globals);
      }catch(error){for(const r of error.created||[])register(r);throw error;}
      finally{setNumber(body.p,0,old);guard.writeU32(oldFlags);}
      for(const r of made){register(r);if(r.oi!==1631)throw new Error('weapon constructor escaped its activated family');}
      casts++;createdCount+=made.length;if(!made.length)blocked++;return made;
    },disable(){if(roleGlobals)roleGlobals.disable();},stop(){if(roleGlobals)roleGlobals.stop();},
    summary(){return {casts,created:createdCount,blocked,weapon:349,source_root:cfg.source_root,
      scope:'original constructor events; complete input/combo/resources remain pending',domain:domain?domain.summary():null,
      private_globals:roleGlobals?roleGlobals.summary():null};}};
  }};
})(globalThis);
