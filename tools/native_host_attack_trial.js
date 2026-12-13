/* Keep both original players. Replay only a captured weapon-349 constructor on
 * the host game thread, with private actors and owner-gated native formulas. */
(function(root){'use strict';
 root.NativeHostAttackTrial={create(env){
  const {game,rh,frame,program,owned,inTable,spawn,position,show,number,valueCell,numericCell}=env;
  const cfg=CONFIG.attack_config,isHost=CONFIG.role==='host',actors=new Map(),projectiles=[],pending=[];
  const inbox=new HostAttackTrialCore.Inbox(),cells=new Map(cfg.globals.map(i=>[i,Memory.alloc(16)]));
  for(const cell of cells.values())cell.writeByteArray(new Uint8Array(16));
  const native={abi:'fastcall',traps:'none'},hide=new NativeFunction(game.base.add(0xe6e0),'void',['pointer'],native);
  const resize=new NativeFunction(game.base.add(0xe9a0),'uint8',['pointer','int'],native);
  let armed=false,closing=false,initialized=false,sequence=0,replays=0,children=0,gate=null,globalsGate=null,domain=null;const domains=new Map();
  function current(){return game.base.add(0x9e5dc).readPointer().equals(rh)&&rh.add(0x1c).readPointer().equals(frame);}
  function record(p){return {p,num:p.readS16(),oi:p.add(0x12).readU16(),creation_id:p.add(0x1a).readU16(),queued:false,hidden:false};}
  function flags(p){const offset=p.add(0x80).readU32();if(offset<0x88||offset+0x6c>p.add(4).readU32())throw new Error('attack role flags layout changed');return p.add(offset+0x68);}
  function globalArray(){const p=ptr(CONFIG.global_owner),n=p.add(0x264).readU32(),a=p.add(0x268).readPointer();if(n<100||n>8192||a.isNull())throw new Error('attack globals storage changed');return a;}
  function put(cell,n){if(!Number.isFinite(n)||Math.abs(n)>1e9)throw new Error('attack numeric bound');if(Number.isInteger(n)&&n>=-2147483648&&n<=2147483647){cell.writeU32(0);cell.add(8).writeS32(n);}else{cell.writeU32(2);cell.add(8).writeDouble(n);}}
  function set(p,i,n){const offset=p.add(0x80).readU32(),values=p.add(offset),count=values.add(4).readU32();if(i>=count&&!resize(values,i+10))throw new Error('attack private values allocation failed');put(valueCell(p,i),n);}
  function oil(oi){const bank=rh.add(0x58).readPointer(),n=rh.add(0x54).readU32();for(let i=0;i<n;i++){const o=bank.add(i*0x92);if(o.readU16()===oi)return o;}throw new Error('attack object type missing');}
  const rootOil=oil(1631),hitOil=oil(1629),writeHooks=[];
  function selected(o){const slot=o.add(2).readS16();if(slot<0||slot>=rh.add(0x40).readU32()||o.add(0x2c).readS32()!==1||o.add(0x28).readS32()!==rh.add(0x11c).readS32())return null;const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();return projectiles.find(r=>r.p.equals(p)&&inTable(r)&&!r.queued)||null;}
  function update(){if(gate)gate.update(actors,projectiles,rootOil);}
  function indexValue(e,source){if(e[0]==='number')return e[1];if(e[0]==='value'&&e[1]===0x8006)return number(source.p,e[2]);if(e[0]==='add')return indexValue(e[1],source)+indexValue(e[2],source);if(e[0]==='sub')return indexValue(e[1],source)-indexValue(e[2],source);throw new Error('unprofiled native role global target');}
  if(isHost)for(const entry of new Set(cfg.global_writes.map(w=>w.entry))){
   const actions=new Map(cfg.global_writes.filter(w=>w.entry===entry).map(w=>[program.add(w.offset).toString(),w]));
   writeHooks.push(Interceptor.attach(game.base.add(entry),{onEnter(args){
    this.scope=null;if(!armed||closing||!current())return;const w=actions.get(args[0].toString()),source=selected(hitOil);if(!w||!source)return;
    const index=indexValue(w.index,source),array=globalArray();if(!Number.isInteger(index)||index<0||index>=ptr(CONFIG.global_owner).add(0x264).readU32())throw new Error('native role global target outside bank');
    const target=array.add(index*16);numericCell(target);this.scope={index,target,backup:target.readByteArray(16),before:numericCell(target)};
    if(cells.has(index))target.writeByteArray(cells.get(index).readByteArray(16));
   },onLeave(){if(!this.scope)return;const s=this.scope;try{const after=numericCell(s.target);if(cells.has(s.index))cells.get(s.index).writeByteArray(s.target.readByteArray(16));send({kind:'host_p2_global_side_effect_isolated',index:s.index,host_before:s.before,native_result:after,persisted:false});}finally{s.target.writeByteArray(s.backup);}}}));
  }
  function own(r){if(projectiles.some(x=>x.num===r.num&&x.creation_id===r.creation_id))return;projectiles.push(r);owned.push(r);update();}
  function capture(constructorGroup){
   const array=globalArray(),globals=Object.fromEntries(cfg.globals.map(i=>[String(i),numericCell(array.add(i*16))]));
   if(globals['34']!==349)return null;
   const rows=[];
   for(const [key,source]of Object.entries(cfg.actors)){
    const p=ptr(source.addr);if(!env.valid(p,source))throw new Error('client original attack actor changed');
    rows.push({oi:Number(key),x:p.add(0x4c).readS32(),y:p.add(0x54).readS32(),direction:p.add(0xec).readS32(),flags:flags(p).readU32(),values:cfg.fields[key].map(i=>({index:i,value:number(p,i)}))});
   }
   return {sequence:sequence+1,weapon:349,constructor_group:constructorGroup,globals,actors:rows,platform_crouch:!!(flags(ptr(cfg.platform.addr)).readU32()&4)};
  }
  function init(){
   if(initialized||!isHost)return;
   for(const [oi,source]of Object.entries(cfg.actors)){const r=spawn(source,source.x,source.y);actors.set(Number(oi),r);hide(r.p);}
   gate=NativeActorGate.create({game,rh,frame,program:program.toUInt32(),groups:cfg.actor_groups,rootOi:1631,inTable,families:[{oi:1629,groups:cfg.damage_groups}]});
   globalsGate=NativeRoleGlobals.create({entry:game.base.add(0x48f0),lookup:gate.module.actor_lookup,application:game.base.add(0x9e5d4).readPointer(),values:cells});
   const invoke=new NativeFunction(game.base.add(0x35eb0),'void',['pointer'],native),destroyScope=new NativeFunction(game.base.add(0x339e0),'void',['pointer'],native);
   const c=cfg.constructor;for(const offset of cfg.replay_roots){const d=NativeEventDomain.create({rh,frame,program,programLength:c.program_length,groups:c.groups,members:[offset],rootOffset:offset,invoke,destroyScope,isCurrent:current,inTable});d.bindThread();domains.set(offset,d);}
   initialized=true;update();send({kind:'host_attack_proxy_ready',private_actors:[...actors.keys()],world_input_automated:false});
  }
  function replay(c){
   HostAttackTrialCore.validate(c,CONFIG);if(c.sequence!==inbox.ack+1)throw new Error('attack intent sequence gap');
   for(const a of c.actors){const r=actors.get(a.oi);if(!r||!inTable(r))throw new Error('host attack private actor expired');position(r.p,a.x,a.y);r.p.add(0xec).writeS32(a.direction);flags(r.p).writeU32(a.flags);for(const v of a.values)set(r.p,v.index,v.value);}
   for(const [key,value]of Object.entries(c.globals))put(cells.get(Number(key)),value);
   const bindings=new Map([...actors].map(([oi,r])=>[oi,[r]]));
   for(const oi of cfg.constructor.constructor_types)bindings.set(oi,projectiles.filter(r=>r.oi===oi&&inTable(r)&&!r.queued));
   const platform=ptr(cfg.platform.addr);if(!env.valid(platform,cfg.platform))throw new Error('host movement context changed');
   bindings.set(703,[{...cfg.platform,p:platform,queued:false}]);
   const flag=flags(platform),oldFlag=flag.readU32(),array=globalArray(),mainBefore=Object.fromEntries(cfg.globals.map(i=>[i,numericCell(array.add(i*16))]));
   let made=[];domain=domains.get(c.constructor_group);if(!domain)throw new Error('unbound original constructor leaf');
   try{flag.writeU32((oldFlag&~4)|(c.platform_crouch?4:0));made=domain.run(bindings,cfg.constructor.globals.map(i=>({target:array.add(i*16),privateValue:cells.get(i)})));}
   catch(error){for(const r of error.created||[])own(r);throw error;}
   finally{flag.writeU32(oldFlag);}
   for(const r of made){own(r);if(r.oi!==1631)throw new Error('original constructor escaped weapon 349');show(r.p);}
   if(made.length!==1){send({kind:'host_constructor_empty',constructor_group:c.constructor_group,created:made.length,platform_flags:oldFlag,client_crouch:c.platform_crouch,private_body_stage:number(actors.get(122).p,0),private_weapon_stage:number(actors.get(490).p,4),domain:domain.summary()});throw new Error('original constructor did not create exactly one native attack');}
   const mainAfter=Object.fromEntries(cfg.globals.map(i=>[i,numericCell(array.add(i*16))]));
   if(JSON.stringify(mainAfter)!==JSON.stringify(mainBefore))throw new Error('host original globals changed during replay');
   inbox.commit(c);replays++;send({kind:'host_original_attack_replayed',sequence:c.sequence,weapon:c.weapon,source:'original_constructor_leaf_after_client_native_authorization',constructor_group:c.constructor_group,created:made.map(r=>({slot:r.num,generation:r.creation_id,oi:r.oi})),main_globals_before:mainBefore,main_globals_after:mainAfter,platform_restored:flag.readU32()===oldFlag,domain:domain.summary()});
  }
  const birth=Interceptor.attach(game.base.add(0x26390),{onEnter(){
   this.intent=null;this.parent=null;if(!armed||closing||!current())return;
   const oi=this.context.edx.toUInt32()&0xffff,offset=rh.add(0xe0).readPointer().sub(program).toUInt32();
   if(!isHost&&oi===1631&&cfg.replay_roots.includes(offset)){this.intent=capture(offset);if(this.intent)HostAttackTrialCore.validate(this.intent,CONFIG);}
   if(isHost&&oi===1629&&cfg.child_groups.includes(offset))this.parent=selected(rootOil);
  },onLeave(result){
   if(result.toInt32()<0||closing)return;
   if(this.intent){if(pending.length>=4)throw new Error('attack intent queue full');sequence++;pending.push(this.intent);send({kind:'client_original_attack_captured',sequence,weapon:349});}
   if(this.parent&&inTable(this.parent)){const p=rh.add(0x1278).readPointer().add(result.toInt32()*8).readPointer(),r=record(p);if(r.oi!==1629)throw new Error('native child type changed');own(r);children++;send({kind:'host_attack_child_bound',slot:r.num,generation:r.creation_id,parent_slot:this.parent.num});}
  }});
  return {arm(){armed=true;},step(peer){
   if(closing||!armed)return;if(isHost){init();for(let i=projectiles.length-1;i>=0;i--)if(!inTable(projectiles[i]))projectiles.splice(i,1);update();if(peer){const c=inbox.next(peer.casts||[]);if(c&&projectiles.filter(r=>r.oi===1631&&inTable(r)).length<2)replay(c);}}
   else if(peer)while(pending.length&&pending[0].sequence<=peer.ack)pending.shift();
  },snapshot(){return {casts:pending.map(c=>c),ack:inbox.ack};},source(){return isHost?selected(hitOil)||selected(rootOil):null;},
  cleanup(){closing=true;if(gate)gate.disable();if(globalsGate)globalsGate.disable();},
  summary(){return {replays,captured:sequence,children,ack:inbox.ack,gate:gate?gate.stats():null,domain:domain?domain.summary():null};},
  stop(){if(projectiles.some(inTable))throw new Error('original attack cleanup pending');if(gate)gate.stop();if(globalsGate)globalsGate.stop();birth.detach();for(const h of writeHooks)h.detach();}};
 }};
})(globalThis);
