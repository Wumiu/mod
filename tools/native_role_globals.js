/* Constant-time native role lookup before entering JS on hot global getters. */
(function(root){
  'use strict';
  root.NativeRoleGlobals={create({entry,lookup,application,values}){
    if(values.size>32)throw new Error('private global binding count exceeds bound');
    const state=Memory.alloc(20),bindings=Memory.alloc(Math.max(values.size*8,8));state.writeByteArray(new Uint8Array(20));
    let n=0;for(const [index,value]of values){
      if(!Number.isInteger(index)||index<0||index>=65536||![0,2].includes(value.readU32()))throw new Error('invalid private numeric global');
      bindings.add(n*8).writeU32(index);bindings.add(n*8+4).writePointer(value);n++;
    }
    state.add(4).writeU32(n);state.add(8).writePointer(bindings);state.add(12).writePointer(application);
    const module=new CModule(ROLE_GLOBALS_GATE_SOURCE,{role_globals:state,actor_lookup:lookup},{toolchain:'internal'});
    if(new NativeFunction(module.role_globals_size,'uint',[],{abi:'mscdecl'})()!==20)throw new Error('private global gate layout differs');
    const hook=Interceptor.attach(entry,{onEnter:module.globals_enter,onLeave:module.globals_leave});state.writeU32(1);
    return {memory:{state,bindings,module,values},disable(){state.writeU32(0);},
      summary(){return {bindings:n,routes:state.add(16).readU32()};},stop(){state.writeU32(0);hook.detach();}};
  }};
})(globalThis);
