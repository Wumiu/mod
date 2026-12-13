/* Bounded first native ability slice. The engine owns projectile simulation.
 * Actor reads/actions are routed only for a single selected, owned native root.
 * This is not full player-event virtualization or a complete ability/loadout system.
 */
(function(root) {
  'use strict';
  root.NativeActorCombat = {create(env) {
    const {game, rh, frame, spawn, inTable, getState, collision, position} = env;
    const incomingScope=collision.select([31],'enemy_damage');
    const cfg = CONFIG.combat;
    const ownership = new ActorScopeCore.Ownership(cfg.actor_groups);
    const trigger = new ActorScopeCore.Trigger(24), projectiles = [], pending = new Map(), hooks = [];
    const nativeOptions = {abi: 'fastcall', traps: 'none'};
    const make = new NativeFunction(game.base.add(0x26390), 'int',
      ['uint','uint','int','int','int','uint','int','int'], nativeOptions);
    const resize = new NativeFunction(game.base.add(0xe9a0), 'uint8', ['pointer','int'], nativeOptions);
    const hide = new NativeFunction(game.base.add(0xe6e0), 'void', ['pointer'], nativeOptions);
    const updateAnimation=new NativeFunction(game.base.add(0x4b4b0),'void',['pointer','int'],nativeOptions);
    const destroy = new NativeFunction(game.base.add(0x279b0), 'int', ['pointer','uint','int'], {abi:'stdcall',traps:'none'});
    const actors = new Map();
    let vitalsRef=null,roleGlobals=null;
    const statueScope=cfg.character?collision.select([cfg.character.statue_qualifier],'p2_statue_upgrade'):null;
    let rootOil = null, initialized = false, closing = false;
    let attack = false, purify=false, attackAt = -Infinity, facing = cfg.initial_facing || 1;
    let expressionRoutes = 0, actionRoutes = 0, shots = 0, damageEvents = 0;
    let gate = null;
    let nextIncomingTick=0;
    let menuOpen=false;
    function faceActors(){
      const direction=facing>0?0:16;
      for(const oi of [122,937]){
        const actor=actors.get(oi);if(!actor||!inTable(actor))throw new Error('private facing actor is unavailable');
        actor.p.add(0xec).writeS32(direction);
        if(oi===937){actor.p.add(actor.p.add(0xb8).readU32()+4).writeS32(direction+1);updateAnimation(actor.p,0);}
      }
    }
    function registerConstructor(r){
      if(projectiles.some(p=>p.num===r.num&&p.creation_id===r.creation_id))return;
      projectiles.push(r);ownership.add(r.num,r.creation_id,'p2');shots++;
      send({kind:'p2_native_attack',slot:r.num,generation:r.creation_id,owner:'p2',constructor:'original_events'});
    }
    function eligibleUpgrade(){
      const body=actors.get(122),state=getState();if(!body||!inTable(body)||!state.grounded)return false;
      const {count,list}=collision.run(body.p,state.x,state.y,statueScope);
      for(let i=0;i<count;i++){
        const p=list.add(i*8+4).readPointer();if(p.isNull()||(p.add(0x7c).readU16()&1))continue;
        // Statue flag 0 is the original P1 menu's active selection, not a world
        // availability flag. P2's separate menu must not depend on or set it.
        return true;
      }
      return false;
    }
    const character=cfg.character?NativeCharacter.create({game,rh,frame,actors,inTable,number,setNumber,
      getVitals:()=>vitalsRef,eligible:eligibleUpgrade}):null;
    const nativeCaster=cfg.native_weapon_events?NativeWeaponReplay.create({game,rh,frame,actors,inTable,number,setNumber,register:registerConstructor,
      getGate:()=>gate,getCharacter:()=>character}):null;
    const purification=cfg.purification?NativePurification.create({game,rh,frame,actors,inTable,number,setNumber,character,
      register(r){if(!projectiles.some(p=>p.num===r.num&&p.creation_id===r.creation_id))projectiles.push(r);}}):null;
    const damageContext=cfg.damage_program?NativeExpressionContext.create({game,rh,frame,actors,inTable,
      program:cfg.damage_program,setNumber,number,getGlobals:()=>character?character.globalScope():null}):null;
    const durability=NativeEnemyDurability.create({rh,program:ptr(cfg.program),
      actionOffsets:cfg.enemy_damage_actions,multiplier:cfg.enemy_health_scale||2,number,setNumber,inTable});
    const targeting=NativeEnemyTargeting.create({game,rh,frame,config:cfg.enemy_targeting,inTable});
    const interest=NativeWorldInterest.create({game,rh,frame,config:cfg.world_interest,inTable,getState});
    function current() {
      return game.base.add(0x9e5dc).readPointer().equals(rh) && rh.add(0x1c).readPointer().equals(frame);
    }
    function values(p) {
      const offset = p.add(0x80).readU32(), size = p.add(4).readU32();
      if (offset < 0x88 || offset + 0x6c > size) throw new Error('invalid value structure');
      const v = p.add(offset), count = v.add(4).readU32();
      if (count > 4096) throw new Error('value count exceeds combat bound');
      return {v, array:v.readPointer(), count};
    }
    function number(p, index) {
      const v = values(p); if (index >= v.count) throw new Error('missing numeric combat field');
      const a = v.array.add(index*16), tag = a.readU32();
      if (tag === 0) return a.add(8).readS32();
      if (tag === 2) return a.add(8).readDouble();
      throw new Error('combat field is not numeric');
    }
    function setNumber(p, index, n) {
      let v = values(p);
      if (index >= v.count) {
        if (!resize(v.v,index+10)) throw new Error('native value allocation failed');
        v = values(p);
      }
      const a = v.array.add(index*16);
      if(!Number.isFinite(n))throw new Error('non-finite native numeric value');
      if(Number.isInteger(n)&&n>=-2147483648&&n<=2147483647){a.writeU32(0);a.add(8).writeS32(n);}
      else {a.writeU32(2);a.add(8).writeDouble(n);}
    }
    function copyNumeric(record, original) {
      const src = values(ptr(original.addr)); let dest = values(record.p);
      for (const v of [src,dest]) for(let i=0;i<v.count;i++)
        if (![0,2].includes(v.array.add(i*16).readU32())) throw new Error('refuse to copy owned/string CValue data');
      if (dest.count < src.count) {
        if (!resize(dest.v,src.count)) throw new Error('native private values allocation failed');
        dest = values(record.p);
      }
      dest.array.writeByteArray(src.array.readByteArray(src.count*16));
      dest.v.add(0x68).writeU32(src.v.add(0x68).readU32());
    }
    function entity(p) { return {p, num:p.readS16(), creation_id:p.add(0x1a).readU16(), oi:p.add(0x12).readU16(), queued:false}; }
    function selectedOwner() {
      if (!initialized || closing || !current()) return null;
      const selected = rootOil.add(2).readS16();
      if (selected < 0 || rootOil.add(0x2c).readS32() !== 1 ||
          rootOil.add(0x28).readS32() !== rh.add(0x11c).readS32()) return null;
      const p = rh.add(0x1278).readPointer().add(selected*8).readPointer();
      if (p.isNull() || !p.add(8).readPointer().equals(rh) || p.add(0x12).readU16() !== cfg.root_oi) return null;
      return ownership.selected({groupOffset:rh.add(0xe0).readPointer().sub(ptr(cfg.program)).toUInt32(),
        sameSelectionEvent:true, selectedCount:1, live:true, destroying:!!(p.add(0x7c).readU16()&1),
        slot:selected, generation:p.add(0x1a).readU16()});
    }
    function route(oi) {
      if (!actors.has(oi)) return null;
      if (selectedOwner() !== 'p2') return null;
      const record = actors.get(oi);
      return record && inTable(record) && record.hidden && !record.queued ? record.p : null;
    }
    if(cfg.routing==='native') {
      gate=NativeActorGate.create({game,rh,frame,program:cfg.program,groups:cfg.actor_groups,
        rootOi:cfg.root_oi,inTable,families:cfg.purification?[{oi:cfg.purification.created.oi,groups:cfg.purification.actor_groups}]:[]});
    } else {
    hooks.push(Interceptor.attach(game.base.add(0x379b0), {
      onEnter() {
        this.replacement = null;
        if (!initialized || closing || !current()) return;
        const token = rh.add(0x530).readPointer();
        this.replacement = route(token.add(6).readU16());
      },
      onLeave(result) { if (this.replacement) {result.replace(this.replacement);expressionRoutes++;} }
    }));
    hooks.push(Interceptor.attach(game.base.add(0x37c90), {
      onEnter() {
        this.replacement = null;
        if (!initialized || closing || !current()) return;
        const index = this.context.ecx.toInt32() & 0xffff;
        if (index >= rh.add(0x54).readU32()) return;
        const oil = rh.add(0x58).readPointer().add(index*0x92);
        this.replacement = route(oil.readU16());
      },
      onLeave(result) { if (this.replacement) {result.replace(this.replacement);actionRoutes++;} }
    }));
    }
    hooks.push(Interceptor.attach(game.base.add(0x26390), {
      onEnter() {
        this.child = !closing && initialized && current() &&
          (this.context.edx.toUInt32()&0xffff) === cfg.hitbox_oi;
      },
      onLeave(result) {
        if (!this.child || result.toInt32()<0) return;
        const p = rh.add(0x1278).readPointer().add(result.toInt32()*8).readPointer();
        pending.set(result.toInt32(),entity(p));
      }
    }));
    hooks.push(Interceptor.attach(game.base.add(0x1e1a0), {
      onEnter(args) {
        this.durability=null;
        this.targets = null;
        if(!initialized||closing||!current())return;
        const event=args[0];
        this.durability=durability.begin(event);
        if(event.add(6).readU16()!==0x8003||event.add(0x10).readU16()!==50||event.add(0x12).readU16()!==7)return;
        const child=projectiles.find(r=>r.oi===cfg.hitbox_oi&&inTable(r)&&(()=>{
          const oil=r.p.add(0x1c).readPointer();
          return oil.add(2).readS16()===r.num&&oil.add(0x2c).readS32()===1&&oil.add(0x28).readS32()===rh.add(0x11c).readS32();
        })());
        this.source=child?{owner:'p2',slot:child.num,generation:child.creation_id}:null;
        this.targets=[];
        for(const original of cfg.enemies){
          const r={p:ptr(original.addr),num:original.num,oi:original.oi,creation_id:original.creation_id};
          if(inTable(r))this.targets.push({r,before:number(r.p,7)});
        }
      },
      onLeave() {
        durability.finish(this.durability);
        if(!this.targets)return;
        for(const target of this.targets)if(inTable(target.r)){
          const after=number(target.r.p,7);
          if(after!==target.before){
            if(this.source)damageEvents++;
            send({kind:'p2_native_damage',source:this.source,source_owner_verified:!!this.source,
              target_slot:target.r.num,target_generation:target.r.creation_id,target_oi:target.r.oi,
              before:target.before,after});
          }
        }
      }
    }));
    function collectChildren() {
      for (const [slot, r] of pending) {
        if (!inTable(r)) {pending.delete(slot);continue;}
        const parent = number(r.p,4)>>>0;
        const owner = projectiles.find(p => p.oi===cfg.root_oi && inTable(p) &&
          (p.creation_id*65536+p.num)>>>0 === parent);
        if (owner) {
          projectiles.push(r); pending.delete(slot);
          send({kind:'p2_native_child',slot:r.num,generation:r.creation_id,parent_slot:owner.num,owner:'p2'});
        }
      }
    }
    function retireExpired() {
      for(let i=projectiles.length-1;i>=0;i--){
        const r=projectiles[i];if(inTable(r))continue;
        if(r.oi===cfg.root_oi)ownership.remove(r.num,r.creation_id);
        projectiles.splice(i,1);
      }
    }
    return {
      start(body, display) {
        actors.set(122,body); actors.set(937,display);
        for (const original of [cfg.calculator,cfg.flags,cfg.hurtbox,cfg.defense,cfg.position_proxy,cfg.stats,cfg.purification_flags,cfg.purification_sound].filter(Boolean)) {
          const record = spawn(original,original.x,original.y); copyNumeric(record,original);actors.set(original.oi,record);
        }
        setNumber(actors.get(629).p,40,0);
        const proxy=actors.get(748),proxySource=ptr(cfg.position_proxy.addr),bodySource=ptr(CONFIG.body.addr);
        proxy.dx=proxySource.add(0x4c).readS32()-bodySource.add(0x4c).readS32();
        proxy.dy=proxySource.add(0x54).readS32()-bodySource.add(0x54).readS32();
        if(Math.abs(proxy.dx)>256||Math.abs(proxy.dy)>256)throw new Error('original target coordinate proxy is outside its avatar');
        position(proxy.p,getState().x+proxy.dx,getState().y+proxy.dy);
        hide(proxy.p);
        if(cfg.hurtbox){
          const hurt=actors.get(8),source=ptr(cfg.hurtbox.addr),original=ptr(CONFIG.body.addr);
          hurt.dx=source.add(0x4c).readS32()-original.add(0x4c).readS32();
          hurt.dy=source.add(0x54).readS32()-original.add(0x54).readS32();
        }
        const oils=rh.add(0x58).readPointer(), count=rh.add(0x54).readU32();
        for(let i=0;i<count;i++){const oil=oils.add(i*0x92);if(oil.readU16()===cfg.root_oi){rootOil=oil;break;}}
        if (!rootOil) throw new Error('projectile type is missing from the frame');
        initialized=true;
        targeting.start(body,display,proxy);
        interest.start(body);
        durability.population(CONFIG.network_snapshots?1:2);
        if(damageContext)damageContext.bindThread();
        if(gate)gate.update(actors,projectiles,rootOil);
        faceActors();
        if(character){
          character.start();
          if(!gate)throw new Error('character globals require native actor ownership routing');
          roleGlobals=NativeRoleGlobals.create({entry:game.base.add(0x48f0),lookup:gate.module.actor_lookup,
            application:game.base.add(0x9e5d4).readPointer(),values:character.cells});
        }
        if(nativeCaster)nativeCaster.start();
        if(purification)purification.start();
        send({kind:'p2_combat_started',private_counter:number(actors.get(629).p,40)});
      },
      accept(packet,now) {
        if (packet.attack!==undefined && typeof packet.attack!=='boolean') throw new Error('attack must be boolean');
        attack=packet.attack===true;attackAt=now;
        purify=packet.purify===true;
        menuOpen=packet.menu===true;
        if(packet.commands&&packet.commands.length){if(!character)throw new Error('character commands are unavailable');character.enqueue(packet.commands);}
      },
      population(players){return durability.population(players);},
      validate(packet) {
        if(packet.attack!==undefined&&typeof packet.attack!=='boolean')throw new Error('attack must be boolean');
        if(packet.purify!==undefined&&typeof packet.purify!=='boolean')throw new Error('purify must be boolean');
        if(packet.menu!==undefined&&typeof packet.menu!=='boolean')throw new Error('menu must be boolean');
        if(packet.commands!==undefined){if(!Array.isArray(packet.commands)||packet.commands.length>4)throw new Error('invalid character batch');packet.commands.forEach(CharacterCore.validateCommand);}
      },
      step(input,alive=true) {
        if(!initialized||closing)return;
        collectChildren();
        if(character)character.step();
        if(character)character.regenerateMagic(alive);
        interest.step();
        retireExpired();
        if(input.axis&&input.axis!==facing){facing=input.axis;faceActors();}
        const state=getState();
        const purifying=!menuOpen&&Date.now()-attackAt<=250&&Date.now()>=attackAt&&purify;
        if(purification)purification.step(purifying,alive);
        const proxy=actors.get(748);position(proxy.p,state.x+proxy.dx,state.y+proxy.dy);
        const pressed=menuOpen||purifying?false:CONFIG.mode==='scripted'?state.tick===60:
          Date.now()-attackAt<=250&&Date.now()>=attackAt&&attack;
        if(trigger.read(pressed,state.tick)&&cfg.allow_attack!==false&&alive&&projectiles.filter(r=>r.oi===cfg.root_oi&&inTable(r)).length<2){
          if(nativeCaster)nativeCaster.cast(projectiles);
          else{
          const body=actors.get(122), x=state.x+facing*60,y=state.y-54;
          {
            const slot=make(cfg.root_hfii,cfg.root_oi,x,y,facing>0?0:16,0,body.p.add(0x84).readU32(),-1);
            if(slot<0)throw new Error('native attack creation failed');
            const p=rh.add(0x1278).readPointer().add(slot*8).readPointer(),r=entity(p);
            projectiles.push(r);ownership.add(r.num,r.creation_id,'p2');setNumber(p,6,1);shots++;
            send({kind:'p2_native_attack',slot:r.num,generation:r.creation_id,owner:'p2',x,y,facing});
          }
          }
        }
        if(gate)gate.update(actors,projectiles,rootOil);
        if(state.tick%6===0)send({kind:'p2_combat_sample',tick:state.tick,
          private_counter:number(actors.get(629).p,40),
          original_counter:number(ptr(cfg.calculator.addr),40),
          remaining:projectiles.filter(inTable).map(r=>({slot:r.num,generation:r.creation_id,oi:r.oi,
            x:r.p.add(0x4c).readS32(),y:r.p.add(0x54).readS32()})),
          ...(gate?gate.stats():{expressionRoutes,actionRoutes})});
      },
      cleanup() {
        closing=true;if(character)character.cleanup();if(roleGlobals)roleGlobals.disable();if(nativeCaster)nativeCaster.disable(); if(gate)gate.disable();targeting.disable();interest.cleanup(); collectChildren();
        for(const r of projectiles)if(inTable(r)&&!r.queued){destroy(r.p,0,0);r.queued=true;}
      },
      checkIncoming(body,tick,vitals){
        if(!initialized||closing||!gate||!damageContext||tick<nextIncomingTick||!vitals.canTakeDamage(tick))return;
        const hurt=actors.get(8),state=getState();
        position(hurt.p,state.x+hurt.dx,state.y+hurt.dy);
        const {count,list}=collision.run(hurt.p,hurt.p.add(0x4c).readS32(),hurt.p.add(0x54).readS32(),incomingScope);
        const candidates=[];
        for(let i=0;i<count;i++){
          const p=list.add(i*8+4).readPointer();
          if(p.isNull())continue;
          const source=entity(p);
          if(!inTable(source)||(p.add(0x7c).readU16()&1))continue;
          const oil=p.add(0x1c).readPointer();
          const qualifiers=Array.from({length:8},(_,j)=>oil.add(0x4a+j*2).readS16());
          if(!qualifiers.includes(31)||qualifiers.includes(6))continue;
          if(projectiles.some(r=>r.num===source.num&&r.creation_id===source.creation_id))continue;
          if(values(p).count<=8||number(p,8)<=0)continue;
          candidates.push(source);
        }
        if(!candidates.length)return;
        const source=candidates[0],result=damageContext.evaluate(source),amount=result.damage;
        nextIncomingTick=tick+30;
        send({kind:'p2_incoming_hit',source_slot:source.num,source_generation:source.creation_id,
          source_oi:source.oi,native_damage:amount,owner:'p2',
          verified_source_tokens:result.verifiedSourceTokens,verified_actor_tokens:result.verifiedActorTokens});
        if(amount>0)vitals.damage(amount,{kind:'native_enemy_attack',slot:source.num,
          generation:source.creation_id,oi:source.oi});
      },
      remaining() {return projectiles.filter(inTable).length;},
      bindVitals(v){vitalsRef=v;},menuOpen(){return menuOpen&&Date.now()-attackAt<=250;},characterMaximum(){return character?character.maximum():null;},
      statueResources(){if(character)character.restoreMagic();},
      characterMovement(){return character?character.movement():null;},characterSnapshot(){return character?character.snapshot():null;},
      characterCheckpoint(){return character?character.export():null;},
      summary() {return {shots,...(gate?gate.stats():{expressionRoutes,actionRoutes}),character:character?character.summary():null,
        purification:purification?purification.summary():null,
        routing_backend:cfg.routing,native_constructor:nativeCaster?nativeCaster.summary():null,damageEvents,enemy_durability:durability.summary(),enemy_targeting:targeting.summary(),world_interest:interest.summary(),remaining:projectiles.filter(inTable).length};},
      stop() {
        if(projectiles.some(inTable))throw new Error('native projectile cleanup pending');
        if(character)character.stop();if(roleGlobals)roleGlobals.stop();if(nativeCaster)nativeCaster.stop();if(gate)gate.stop();targeting.stop();interest.stop();for(const hook of hooks)hook.detach();
      }
    };
  }};
})(globalThis);
