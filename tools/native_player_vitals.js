(function(root) {
  'use strict';
  root.NativePlayerVitals={create({game,rh,spawn,position,inTable,getState,getDisplay,getMaximum=()=>null,onStatue=()=>{}}) {
    const cfg=CONFIG.vitals,slot=cfg.slot;
    const setLives=new NativeFunction(game.base.add(0x28a70),'void',['pointer'],{abi:'mscdecl',traps:'none'});
    const subLives=new NativeFunction(game.base.add(0x28bc0),'void',['pointer'],{abi:'mscdecl',traps:'none'});
    const action=Memory.alloc(34),lives=rh.add(0x18).readPointer().add(0x258).readPointer();
    const normalize=new NativeFunction(game.base.add(0x13850),'void',['pointer','pointer'],{abi:'fastcall',traps:'none'});
    const setCounter=new NativeFunction(game.base.add(0x138f0),'void',['pointer','pointer'],{abi:'fastcall',traps:'none'});
    const show=new NativeFunction(game.base.add(0xe730),'void',['pointer'],{abi:'fastcall',traps:'none'});
    const counterValue=Memory.alloc(16);let hud=null,bar=null,displayed=null,displayedBar=null,displayedMax=null,hudUpdates=0;
    const recovery=new RecoveryCore.Recovery();
    const rest=NativeRestObserver.create({game,rh,frame:ptr(CONFIG.frame),program:CONFIG.combat.program,
      actions:CONFIG.combat.rest_actions,record:CONFIG.combat.flags,inTable});
    let started=false,restored=false,initial=null,hp=null,backup=null,dead=false,diagnosticApplied=false;
    let lastTick=0,restorations=0;
    function read(player){return ~lives.add(player*4).readS32();}
    function run(operation,amount){
      if(!game.base.add(0x9e5dc).readPointer().equals(rh))throw new Error('vitals action requires the current game context');
      action.writeByteArray(NativeEventCore.livesAction(slot,amount,operation));
      const expression=rh.add(0x530).readPointer(),depth=rh.add(0x52c).readS32();
      try{(operation==='set'?setLives:subLives)(action);}
      finally{rh.add(0x530).writePointer(expression);rh.add(0x52c).writeS32(depth);}
    }
    function restoreHealth(full,reason){
      const p1Before=read(0),amount=recovery.restored(lastTick,initial,full);
      run('set',amount);hp=read(slot);dead=hp<=0;
      if(hp!==amount||read(0)!==p1Before)throw new Error('native cooperative recovery changed an unexpected life slot');
      const state=getState();state.vx=0;state.vy=0;state.remainderX=0;state.remainderY=0;
      restorations++;send({kind:'p2_recovered',reason,hp,max_hp:initial,tick:lastTick});
    }
    return {
      start(){
        if(started)throw new Error('vitals slot already claimed');
        const sourceBar={...CONFIG.health_bar,p:ptr(CONFIG.health_bar.addr)};
        if(!inTable(sourceBar))throw new Error('original maximum-HP counter identity changed');
        const maximum=sourceBar.p.add(0x2ac).readS32();
        if(sourceBar.p.add(0x2d0).readDouble()!==maximum)throw new Error('native maximum-HP counter range disagrees');
        const health=PlayerVitalsCore.spawnHealth(read(0),maximum);
        const independent=getMaximum();
        if(independent!==null&&(!Number.isInteger(independent)||independent<1||independent>10000000))throw new Error('invalid independent character maximum HP');
        backup=read(slot);initial=independent===null?health.max_hp:independent;
        hp=CONFIG.resume?PlayerVitalsCore.resumeHealth(CONFIG.resume,initial):initial;dead=hp<=0;
        started=true;run('set',hp);
        if(read(slot)!==hp)throw new Error('native P2 Lives initialization failed');
        const state=getState();
        hud=spawn(CONFIG.health_display,state.x,state.y-100,CONFIG.body.layer);
        bar=spawn(CONFIG.health_bar,state.x-78,state.y-80,CONFIG.body.layer);
        // These HUD templates normally ignore camera scrolling. The private
        // copies follow the character in world space (SDK OEFLAG 0x0800).
        for(const r of [hud,bar])r.p.add(0x78).writeU32(r.p.add(0x78).readU32()&~0x0800);
        // Private rsBoxCx/Cy and matching object bounds; no shared graphics
        // or OC dimensions are modified.
        bar.p.add(0x2c0).writeS32(80);bar.p.add(0x2c4).writeS32(4);
        bar.p.add(0x60).writeS32(80);bar.p.add(0x64).writeS32(4);
        // Same private range fields written by native Counter action 84.
        // No shared OC/template storage is changed.
        bar.p.add(0x2a8).writeS32(0);bar.p.add(0x2ac).writeS32(initial);
        bar.p.add(0x2c8).writeDouble(0);bar.p.add(0x2d0).writeDouble(initial);
        show(hud.p);show(bar.p);this.draw();
        send({kind:'p2_vitals_started',slot,initial_hp:initial,original_hp:read(0),slot_backup:backup});
      },
      damage(amount,source){
        if(!started||restored||dead||!recovery.canTakeDamage(lastTick))return false;
        if(!Number.isInteger(amount)||amount<0||amount>100000)throw new Error('damage exceeds native prototype bound');
        const before=read(slot),p1Before=read(0);run('subtract',amount);hp=read(slot);dead=hp<=0;
        if(amount>0)recovery.hit(lastTick);
        if(read(0)!==p1Before)throw new Error('P2 damage changed the original Lives slot');
        send({kind:'p2_vitals_damage',slot,source,before,after:hp,dead,original_hp:read(0)});
        return true;
      },
      setMaximum(maximum,full=false){
        if(!started||restored||!Number.isInteger(maximum)||maximum<1||maximum>10000000)throw new Error('invalid independent HP upgrade');
        const p1Before=read(0),amount=full?maximum:Math.min(read(slot),maximum);
        run('set',amount);initial=maximum;hp=read(slot);dead=hp<=0;
        if(hp!==amount||read(0)!==p1Before)throw new Error('character upgrade changed an unexpected life slot');
      },
      step(tick){
        if(!started||restored)return;
        lastTick=tick;
        const state=getState(),host=ptr(CONFIG.body.addr),helper={x:host.add(0x4c).readS32(),y:host.add(0x54).readS32(),hp:read(0)};
        const accepted=rest.poll();
        const nearby=accepted&&Math.abs(state.x-accepted.x)<=160&&Math.abs(state.y-accepted.y)<=96;
        const help=recovery.step(tick,dead,state,helper);
        if(nearby&&helper.hp>0){restoreHealth(true,'native_statue');onStatue();}
        else if(help)restoreHealth(false,'nearby_teammate');
        if(cfg.diagnostic_damage&&!diagnosticApplied&&tick>=90){
          diagnosticApplied=true;this.damage(cfg.diagnostic_damage,{kind:'diagnostic_private_player_damage'});
        }
      },
      alive(){return !dead;},
      canTakeDamage(tick){return !dead&&recovery.canTakeDamage(tick);},
      snapshot(){return {...PlayerVitalsCore.snapshotHealth(started&&!restored?read(slot):hp,initial),recovery:recovery.snapshot(lastTick)};},
      draw(){
        if(!hud||restored)return;
        if([hud,bar].some(r=>!inTable(r)||!r.hidden||r.queued))throw new Error('private HP counter identity changed');
        const state=getState(),display=getDisplay();
        if(!inTable(display))throw new Error('private visual identity changed');
        display.p.add(0xe8).writeFloat(dead?90:0);display.p.add(0xfc).writeS32(1);
        // The visual's image bounds include a transparent margin above its
        // artwork. Anchor to the verified body feet instead of that rectangle.
        position(hud.p,state.x+12,state.y-100);position(bar.p,state.x-40,state.y-90);
        const current=PlayerVitalsCore.snapshotHealth(read(slot),initial).hp;
        const progress=recovery.snapshot(lastTick),barMax=dead?progress.revive_required:initial;
        const barValue=dead?progress.revive_progress:current;
        if(current===displayed&&barValue===displayedBar&&barMax===displayedMax)return;
        bar.p.add(0x2ac).writeS32(barMax);bar.p.add(0x2d0).writeDouble(barMax);
        for(const [r,n] of [[hud,current],[bar,barValue]]){
          counterValue.writeByteArray(new Uint8Array(16));counterValue.add(8).writeS32(n);
          normalize(r.p,counterValue);setCounter(r.p,counterValue);
          const tag=r.p.add(0x2b0).readU32();
          const actual=tag===0?~r.p.add(0x2b8).readS32():tag===2?r.p.add(0x2b8).readDouble():NaN;
          if(actual!==n)throw new Error('native P2 HP counter did not accept the value');
        }
        displayed=current;displayedBar=barValue;displayedMax=barMax;hudUpdates++;
      },
      cleanup(){
        if(!started||restored)return;
        hp=read(slot);dead=hp<=0;run('set',backup);restored=true;
        if(read(slot)!==backup)throw new Error('native P2 Lives slot restore failed');
        send({kind:'p2_vitals_restored',slot,logical_end_hp:hp,slot_restored_to:backup});
      },
      summary(){return {slot,initial_hp:initial,end_hp:hp,dead,restored,slot_restored_to:restored?backup:null,
        recoveries:restorations,recovery:recovery.snapshot(lastTick),statues:rest.summary(),
        health_display:hud?{oi:hud.oi,slot:hud.num,bar_slot:bar?bar.num:null,last_hp:displayed,updates:hudUpdates}:null};},
      stop(){rest.stop();}
    };
  }};
})(globalThis);
