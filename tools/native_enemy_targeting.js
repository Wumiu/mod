(function(root){
  'use strict';
  root.NativeEnemyTargeting={create({game,rh,frame,config,inTable}){
    const state=Memory.alloc(144),data=Memory.alloc(Math.max(12*config.groups.length,12)),indices=[];
    const bossGroups=Array.isArray(config.boss_groups)?config.boss_groups:[];
    const bossData=Memory.alloc(Math.max(12*bossGroups.length,12));
    const extraGroups=Array.isArray(config.extra_groups)?config.extra_groups:[];
    const extraData=Memory.alloc(Math.max(12*extraGroups.length,12));
    state.writeByteArray(new Uint8Array(144));
    function put(i,v){state.add(4*i).writeU32(v);}
    config.groups.forEach((g,i)=>{
      const values=Memory.alloc(Math.max(4,g.selectors.length*4));g.selectors.forEach((n,j)=>values.add(j*4).writeU32(n));indices.push(values);
      data.add(i*12).writeU32(g.offset);data.add(i*12+4).writeU32(g.selectors.length);data.add(i*12+8).writePointer(values);
    });
    bossGroups.forEach((g,i)=>{
      const values=Memory.alloc(Math.max(4,g.selectors.length*4));g.selectors.forEach((n,j)=>values.add(j*4).writeU32(n));indices.push(values);
      bossData.add(i*12).writeU32(g.offset);bossData.add(i*12+4).writeU32(g.selectors.length);bossData.add(i*12+8).writePointer(values);
    });
    extraGroups.forEach((g,i)=>{
      const values=Memory.alloc(Math.max(4,g.selectors.length*4));g.selectors.forEach((n,j)=>values.add(j*4).writeU32(n));indices.push(values);
      extraData.add(i*12).writeU32(g.offset);extraData.add(i*12+4).writeU32(g.selectors.length);extraData.add(i*12+8).writePointer(values);
    });
    put(1,rh.toUInt32());put(2,frame.toUInt32());put(3,game.base.add(0x9e5dc).toUInt32());
    put(4,CONFIG.combat.program);put(5,config.bank);put(6,config.groups.length);put(7,data.toUInt32());
    put(26,bossGroups.length);put(27,bossGroups.length?bossData.toUInt32():0);
    put(34,extraGroups.length);put(35,extraGroups.length?extraData.toUInt32():0);
    const original=CONFIG.body;put(8,original.addr);put(9,original.num);put(10,original.creation_id);
    const module=new CModule(ENEMY_TARGET_GATE_SOURCE,{targeting:state},{toolchain:'internal'});
    if(new NativeFunction(module.targeting_size,'uint',[],{abi:'mscdecl',traps:'none'})()!==144)throw new Error('enemy target gate layout differs');
    // 0x379b0 runs for every object expression. Leave it unhooked until a fight
    // actually needs two-player routing, then remove the trampoline again.
    let hook=null;
    function attach(){if(!hook)hook=Interceptor.attach(game.base.add(0x379b0),{onEnter:module.target_enter,onLeave:module.target_leave});}
    function detach(){if(hook){hook.detach();hook=null;}}
    function setBossTarget(mode=0,mainOi=0,visualOi=0,hpOi=0){
      const safeMode=mode===1||mode===2?mode:0;
      put(29,safeMode?((mainOi|0)>>>0):0);
      put(30,safeMode?((visualOi|0)>>>0):0);
      put(31,safeMode?((hpOi|0)>>>0):0);
      put(28,safeMode);
    }
    return {memory:{state,data,bossData,extraData,indices,module},start(body,visual,proxy,privateLives=null){
      if(!inTable(body)||!inTable(visual)||!inTable(proxy)||!rh.add(0x58).readPointer().equals(ptr(config.bank)))throw new Error('enemy target actor context changed');
      put(11,body.p.toUInt32());put(12,body.num);put(13,body.creation_id);
      put(14,visual.p.toUInt32());put(15,visual.num);put(16,visual.creation_id);
      put(23,proxy.p.toUInt32());put(24,proxy.num);put(25,proxy.creation_id);
      put(17,privateLives?privateLives.toUInt32():rh.add(0x18).readPointer().add(0x258).readPointer().toUInt32());put(18,Process.getCurrentThreadId());put(0,1);
      attach();
    },setBossTarget,disable(){setBossTarget(0,0,0,0);put(0,0);detach();},summary(){return {groups:config.groups.length,boss_groups:bossGroups.length,extra_groups:extraGroups.length,queries:state.add(19*4).readU32(),
      p2_routes:state.add(20*4).readU32(),ambiguous:state.add(21*4).readU32(),stale:state.add(22*4).readU32(),
      boss_target_mode:state.add(28*4).readU32(),boss_routes_p1:state.add(32*4).readU32(),boss_routes_p2:state.add(33*4).readU32(),
      armed:!!hook,
      scope:'sticky threat-based Boss lock + nearest living player coordinates in proven enemy-selected, non-player-mutating event groups'};},
    stop(){setBossTarget(0,0,0,0);put(0,0);detach();}};
  }};
})(globalThis);
