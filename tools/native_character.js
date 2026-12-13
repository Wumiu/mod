/* P2 progression and currency. Only private numeric actors/Cells/Lives are
 * committed; original actors and application globals remain read-only here.
 */
(function(root){
  'use strict';
  root.NativeCharacter={create({game,rh,frame,actors,inTable,number,setNumber,getVitals,eligible}){
    const cfg=CONFIG.combat.character;if(!cfg)return null;
    const profile=cfg.profile,cells=new Map(),commands=[],skillRewards=cfg.skill_rewards||[],
      ownedGlobals=new Set([...profile.global_writes,3,6,34,49,61,62,63,64,65,66,67,68,82,83,95,...skillRewards.map(r=>r.index)]);
    if(ownedGlobals.size>32)throw new Error('private character global binding bound exceeded');
    let character=null,closing=false,lastResult=null,rewards=0,upgrades=0,absorptions=0,thread=null;
    function current(){return game.base.add(0x9e5dc).readPointer().equals(rh)&&rh.add(0x1c).readPointer().equals(frame);}
    function numeric(cell){const tag=cell.readU32();return tag===0?cell.add(8).readS32():tag===2?cell.add(8).readDouble():NaN;}
    function write(cell,n){
      if(!Number.isFinite(n))throw new Error('invalid private character global');
      cell.writeByteArray(new Uint8Array(16));
      if(Number.isInteger(n)&&n>=-2147483648&&n<=2147483647)cell.add(8).writeS32(n);
      else{cell.writeU32(2);cell.add(8).writeDouble(n);}
    }
    function globalArray(){
      const owner=ptr(cfg.global_owner),count=owner.add(0x264).readU32(),array=owner.add(0x268).readPointer();
      if(count!==cfg.global_count||count<1500||count>8192||array.isNull())throw new Error('character globals changed ownership');
      return {array,count};
    }
    function sourceActor(record){
      const native=actors.get(record.oi),r=native||{...record,p:ptr(record.addr)};
      if(!inTable(r))throw new Error('character source actor changed identity');
      if(native&&(!r.hidden||r.queued))throw new Error('character source is not private');
      const offset=r.p.add(0x80).readU32(),size=r.p.add(4).readU32();
      if(offset<0x88||offset+0x6c>size)throw new Error('invalid character numeric source');
      const values=r.p.add(offset),count=values.add(4).readU32(),array=values.readPointer();
      if(count>4096)throw new Error('character actor array exceeds bounds');
      const data=[];for(let i=0;i<count;i++){
        const n=numeric(array.add(i*16));if(Number.isNaN(n))throw new Error('character source contains owned/string data');data.push(n);
      }
      return {values:data,flags:values.add(0x68).readU32()};
    }
    function syncCells(){for(const [index,cell]of cells){
      const n=numeric(cell);if(!Number.isFinite(n))throw new Error('private character cell lost numeric ownership');character.state.globals[index]=n;
    }}
    function commit(){
      if(!current()||thread!==Process.getCurrentThreadId())throw new Error('character commit requires the owning game thread');
      const state=character.state;
      for(const [oi,indices]of Object.entries(profile.actor_writes)){
        const r=actors.get(Number(oi));if(!r)continue;
        if(!inTable(r)||!r.hidden||r.queued)throw new Error('character commit attempted to use a foreign actor');
        for(const index of indices)setNumber(r.p,index,state.values[oi][index]);
      }
      for(const [oi,flags]of Object.entries(state.flags)){
        const r=actors.get(Number(oi));if(!r)continue;
        if(!inTable(r)||!r.hidden||r.queued)throw new Error('character flag target is not private');
        r.p.add(r.p.add(0x80).readU32()+0x68).writeU32(flags);
      }
      for(const [index,cell]of cells)write(cell,state.globals[index]);
    }
    function rewardHook(entry,rows,kind){
      const approved=new Map(rows.map(r=>[ptr(CONFIG.combat.program).add(r.offset).toString(),r]));
      return Interceptor.attach(game.base.add(entry),{
      onEnter(args){
        this.before=null;
        if(!character||closing||thread!==Process.getCurrentThreadId()||!current()||!approved.has(args[0].toString()))return;
        this.source=approved.get(args[0].toString());this.before=numeric(globalArray().array.add(this.source.index*16));
      },onLeave(){
        if(this.before===null||!character||closing||!current())return;
        const index=this.source.index,delta=numeric(globalArray().array.add(index*16))-this.before;
        if(delta<=0)return;
        syncCells();
        if(!Number.isFinite(delta)||(this.source.amount!==undefined&&delta!==this.source.amount)||character.state.globals[index]+delta>2147483647)
          throw new Error('native character reward exceeds original numeric bounds');
        character.state.globals[index]+=delta;character.state.revision++;write(cells.get(index),character.state.globals[index]);
        if(kind==='blood'){rewards++;send({kind:'p2_blood_reward',amount:delta,blood:character.state.globals[index]});}
        else{absorptions++;send({kind:'p2_absorption_reward',index,amount:delta,total:character.state.globals[index]});}
      }
    });}
    const rewardHooks=[rewardHook(cfg.reward_entry,cfg.reward_actions.map(offset=>({offset,index:61})),'blood')];
    if(skillRewards.length)rewardHooks.push(rewardHook(cfg.skill_reward_entry,skillRewards,'absorption'));
    return {cells,start(){
      if(character)throw new Error('private character already started');thread=Process.getCurrentThreadId();
      const {array,count}=globalArray(),globals=[];for(let i=0;i<count;i++){
        const n=numeric(array.add(i*16));if(!Number.isFinite(n))throw new Error('nonnumeric character application globals');globals.push(n);
      }
      const values={},flags={};for(const record of cfg.actors){const source=sourceActor(record);values[record.oi]=source.values;flags[record.oi]=source.flags;}
      const maximum=ptr(CONFIG.health_bar.addr).add(0x2ac).readS32();
      const restored=CONFIG.resume&&CONFIG.resume.character;
      // The original may briefly overshoot a healing clamp between events.
      // Capture a valid private resource without changing its source cell.
      globals[3]=Math.max(0,Math.min(globals[3],globals[4]));
      character=restored?CharacterCore.restore(profile,restored):new CharacterCore.Character(profile,{globals,values,flags,maximum_hp:maximum,revision:0});
      // G6 is written by the original weapon-data tree: it is the role's
      // attack category, not the map identity. A resumed role keeps its own.
      if(restored)CharacterCore.recalculate(profile,character.state);
      for(const index of ownedGlobals){const cell=Memory.alloc(16);write(cell,character.state.globals[index]);cells.set(index,cell);}
      if(restored)commit();
      send({kind:'p2_character_started',character:character.summary(),restored:!!restored});
    },enqueue(items){
      if(!Array.isArray(items)||items.length>4||commands.length+items.length>32)throw new Error('character command queue exceeds bound');
      for(const command of items)commands.push(command);
    },step(){
      if(!character||closing)return;
      while(commands.length){
        syncCells();
        // Preserve the live private hurt/calculator state while recalculating
        // the same original attributes and equipment effects.
        for(const record of cfg.actors)if(actors.has(record.oi)){
          const source=sourceActor(record);character.state.values[record.oi]=source.values;character.state.flags[record.oi]=source.flags;
        }
        const command=commands.shift(),vitals=getVitals();
        const result=character.upgrade(command,!!vitals&&vitals.alive()&&eligible());
        lastResult={id:command.id,ok:result.ok,reason:result.reason||null};
        if(result.ok&&!result.duplicate){commit();vitals.setMaximum(character.state.maximum_hp,true);upgrades++;}
        send({kind:'p2_upgrade_result',...lastResult,character:character.summary()});
      }
    },maximum(){return character?character.state.maximum_hp:null;},
    restoreMagic(){
      if(!character||closing||!current()||thread!==Process.getCurrentThreadId())throw new Error('magic recovery requires the owning game thread');
      syncCells();character.state.globals[3]=character.state.globals[4];write(cells.get(3),character.state.globals[3]);
    },
    regenerateMagic(alive){
      if(!character||closing||!alive||!cfg.magic_regeneration)return;
      if(!current()||thread!==Process.getCurrentThreadId())throw new Error('magic regeneration requires the owning game thread');
      syncCells();const state=character.state;if(state.globals[3]>=state.globals[4])return;
      const control=actors.get(607);if(!control||!inTable(control)||!control.hidden||control.queued)throw new Error('magic resource controller expired');
      const flags=sourceActor(control).flags;
      if((flags&(1<<2))||((flags&1)&&(flags&(1<<10))))return;
      const calc=actors.get(629),stats=actors.get(678);
      if(!calc||!stats)throw new Error('private magic calculation actors missing');
      const values={...state.values,629:sourceActor(calc).values,678:sourceActor(stats).values};
      const program=values[678][15]>=values[678][16]?cfg.magic_regeneration.full:cfg.magic_regeneration.below;
      const mp=CharacterCore.expression(program,{...state,values},CharacterCore.execution());
      if(!Number.isFinite(mp)||mp<state.globals[3]||mp>state.globals[4])throw new Error('original private magic regeneration exceeded its bounds');
      state.globals[3]=mp;write(cells.get(3),mp);
    },
    globalScope(){const {array,count}=globalArray();return {array,count,values:cells};},
    movement(){
      if(!character)return null;const values=character.state.values[741];
      return values?{gravity:values[9]/100,jumpSpeed:values[10]/100}:null;
    },snapshot(){if(!character)return null;syncCells();return {...character.summary(),last_result:lastResult};},
    export(){if(!character)return null;syncCells();return character.export();},
    cleanup(){closing=true;commands.length=0;},stop(){for(const hook of rewardHooks)hook.detach();},
    summary(){return {upgrades,rewards,absorptions,character:character?this.export():null};}};
  }};
})(globalThis);
