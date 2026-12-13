/* Host-authorized native encounter application and real-position entry reports.
 * Pure transaction logic is separate from the game-thread native executor so
 * stale generations, retransmission and interrupted application are testable. */
(function(root){
  'use strict';
  const FIELDS=['session_id','resource','host_epoch','client_epoch','generation','command_id','encounter_id','transition'].sort().join(',');
  const START_REMATCH_FIELDS=['session_id','resource','host_epoch','client_epoch','generation','command_id','encounter_id','transition','source_group'].sort().join(',');
  const PHASE={start:['dormant','combat'],boss_defeated:['combat','aftermath'],players_defeated:['combat','aftermath'],dialogue_completed:['aftermath','completed']};
  function phases(row){const fallback=PHASE[row.kind];return [row.from_phase||(fallback&&fallback[0]),row.to_phase||(fallback&&fallback[1])];}
  function compile(profiles,rematchApplications=[]){
    if(!Array.isArray(profiles)||!profiles.length||profiles.length>64)throw new Error('invalid native encounter adapter profiles');
    if(!Array.isArray(rematchApplications))throw new Error('invalid native encounter rematch applications');
    const rows=new Map();
    for(const profile of profiles){
      if(!profile||profile.native_adapted!==true||!profile.native_plan||typeof profile.encounter_id!=='string'||!profile.encounter_id||rows.has(profile.encounter_id))throw new Error('native encounter adaptation evidence required');
      const combat=profile.native_plan.combat_ois,lethal=profile.native_plan.lethal_ois;
      if(!Array.isArray(combat)||!combat.length||!Array.isArray(lethal)||lethal.some(oi=>!combat.includes(oi))||combat.some(oi=>!profile.owned_ois.includes(oi)))throw new Error('native encounter combat/lethal declaration differs');
      const transitions=new Map(),applications=new Map();
      for(const row of profile.transitions){
        const flow=phases(row);if(!flow[0]||!flow[1]||flow[0]===flow[1]||transitions.has(row.source_group))throw new Error('invalid native encounter adapter transition');
        transitions.set(row.source_group,row);
      }
      for(const row of profile.native_plan.applications){
        if(applications.has(row.source_group)||!Array.isArray(row.groups)||!row.groups.length||!Array.isArray(row.actor_ois))throw new Error('invalid native encounter application');
        applications.set(row.source_group,row);
      }
      for(const number of [...transitions.keys(),...profile.native_plan.start_gate_groups])if(!applications.has(number))throw new Error('native encounter application is missing');
      rows.set(profile.encounter_id,{profile,transitions,applications,rematchApplications:new Map()});
    }
    for(const row of rematchApplications){
      if(!row||typeof row.encounter_id!=='string'||!rows.has(row.encounter_id)||
        !Number.isSafeInteger(row.source_group)||row.source_group<0||
        !Array.isArray(row.groups)||!row.groups.length||!Array.isArray(row.actor_ois))
        throw new Error('invalid native encounter rematch application');
      const entry=rows.get(row.encounter_id);
      if(entry.applications.has(row.source_group)||entry.rematchApplications.has(row.source_group))
        throw new Error('duplicate native encounter rematch application');
      entry.rematchApplications.set(row.source_group,row);
    }
    return rows;
  }
  function identity(command,env){
    const keys=command?Object.keys(command).sort().join(','):'';
    const validShape=keys===FIELDS||(keys===START_REMATCH_FIELDS&&command.transition==='start'&&Number.isSafeInteger(command.source_group)&&command.source_group>=0);
    if(!command||!validShape||command.session_id!==env.sessionId||
      command.resource!==env.resource||command.host_epoch!==env.hostEpoch()||command.client_epoch!==env.clientEpoch()||
      !Number.isSafeInteger(command.generation)||command.generation<1||typeof command.command_id!=='string'||!command.command_id||command.command_id.length>512)
      throw new Error('invalid/stale native encounter command');
    return command;
  }
  class Replica{
    constructor(row,env){
      this.row=row;this.env=env;this.phase='dormant';this.generation=0;this.journal=new Map();this.created=[];this.sequence=0;
    }
    apply(command){
      identity(command,this.env);
      if(command.encounter_id!==this.row.profile.encounter_id)throw new Error('native encounter command identity differs');
      const old=this.journal.get(command.command_id);
      if(old){
        if(old.command.transition!==command.transition||old.command.generation!==command.generation||old.command.source_group!==command.source_group)throw new Error('native encounter command was reused');
        return {...old.receipt,duplicate:true};
      }
      const transition=[...this.row.transitions.values()].find(row=>row.kind===command.transition);
      if(!transition)throw new Error('native encounter transition is not declared');
      const rematchApp=command.transition==='start'&&command.source_group!==undefined?this.row.rematchApplications.get(command.source_group):null;
      if(command.source_group!==undefined&&!rematchApp)throw new Error('native encounter rematch application is not declared');
      const isRematch=!!rematchApp||(command.transition==='start'&&command.command_id.includes(':rematch:'));
      const phase=phases(transition);
      if(command.generation<=this.generation){
        // The live intro and a same-revision reconstruction are two command
        // ids. Applying the second spawns another boss, and throwing here
        // tears the session down after the first apply already succeeded.
        const prior=[...this.journal.values()].find(row=>row.command.transition===command.transition&&row.receipt.outcome==='applied');
        if(prior&&this.phase===phase[1]){
          const receipt={accepted:true,outcome:'applied',duplicate:true,command_id:command.command_id,encounter_id:command.encounter_id,
            transition:command.transition,generation:command.generation,phase:this.phase,
            writes:{...prior.receipt.writes},created:prior.receipt.created.map(row=>({...row}))};
          if(this.journal.size<256)this.journal.set(command.command_id,{command:{...command},receipt});
          return receipt;
        }
        throw new Error('native encounter generation is stale');
      }
      // players_defeated is group 13605, the heal settlement. Co-op must not
      // apply it: the original approach has to reach that group on its own.
      // A dormant host has not applied start, and a party-wipe id is not an
      // exception.
      if(this.phase!==phase[0]){
        // A rematch re-starts after an earlier fight (aftermath/completed, or
        // combat after an earlier graduated rematch whose victory group does
        // not write global 499). Retire old instances and reset cleanly.
        if(command.transition==='start'&&(this.phase==='aftermath'||this.phase==='completed'||isRematch)){
          for(const row of this.created)this.env.retireCreated(row);
          this.created=[];this.phase='dormant';this.journal.clear();
        }else{
          throw new Error('native encounter command phase differs: '+this.phase);
        }
      }
      if(this.journal.size>=256)throw new Error('native encounter journal is full');
      // 13138 writes 499=4 and 500=1. The skill object is created only while
      // 499 is still 3. Copying that advance makes the client's next talk the
      // following segment, so the skill pickup never runs there. Leave the
      // numbers to the client's own dialogue and only move the replica on.
      if(command.transition==='dialogue_completed'&&this.env.role==='client'){
        this.phase=phase[1];this.generation=command.generation;
        const receipt={accepted:true,outcome:'applied',command_id:command.command_id,encounter_id:command.encounter_id,
          transition:command.transition,generation:command.generation,phase:this.phase,writes:{},created:[]};
        this.journal.set(command.command_id,{command:{...command},receipt});
        return receipt;
      }
      // Audited rematch groups (e.g. 13144/13147) set 2136.flag[1]=ON so the
      // native room door groups seal the arena on the next tick, and never
      // mutate story progress global 499 or spawn the first-encounter banner.
      const applications=rematchApp?[rematchApp]:[this.row.applications.get(transition.source_group)];
      if(command.transition==='start'&&!rematchApp)for(const number of this.row.profile.native_plan.start_gate_groups)applications.push(this.row.applications.get(number));
      const expectedWrites=rematchApp?[]:transition.writes;
      const before={};for(const write of expectedWrites)before[write.index]=this.env.readGlobal(write.index);
      let created=[];
      try{
        created=this.env.applyNative(applications,this.created.slice())||[];
        if(!Array.isArray(created)||created.length>128)throw new Error('native encounter creation bound exceeded');
        const writes={};
        for(const write of expectedWrites){
          const value=this.env.readGlobal(write.index);writes[write.index]=value;
          if(value!==write.value)throw new Error('native encounter application readback differs: '+write.index);
        }
        if(!rematchApp&&isRematch&&before[499]!==undefined){
          // Fallback for a rematch command without an explicit rematch group:
          // restore pre-rematch progress so canonical start never re-arms the
          // scripted-loss rescue on a graduated save, even from dormant phase.
          this.env.writeGlobal(499,before[499]);writes[499]=before[499];
        }
        const ordinal=this.ordinal||(this.ordinal=new Map());
        for(const row of created){
          if(!row||!Number.isSafeInteger(row.source_group)||!Number.isSafeInteger(row.action_offset)||!Number.isSafeInteger(row.oi))throw new Error('invalid native encounter creation');
          const key=row.source_group+':'+row.action_offset,n=ordinal.get(key)||0;ordinal.set(key,n+1);
          row.id='dynamic:dynamic:'+this.row.profile.encounter_id+':native:'+key+':'+n;
          // Population generation changes only on an explicit native refresh;
          // encounter revisions and retransmissions do not mint new identities.
          row.spawn={kind:'dynamic',parent_id:this.row.profile.encounter_id,event_point:'native:'+key,ordinal:n,generation:1};
        }
        // Register the exact same provenance in the native combat/entity tree
        // only after the original writes have passed readback. A failed command
        // therefore cannot leave a target that combat is allowed to damage.
        if(this.env.onCreated)this.env.onCreated(created);
        this.created.push(...created);this.phase=phase[1];this.generation=command.generation;
        const receipt={accepted:true,outcome:'applied',command_id:command.command_id,encounter_id:command.encounter_id,
          transition:command.transition,generation:command.generation,phase:this.phase,writes,created:created.map(row=>({...row}))};
        this.journal.set(command.command_id,{command:{...command},receipt});
        return receipt;
      }catch(error){
        try{for(const row of created)this.env.retireCreated(row);}catch(_){}
        try{for(const write of expectedWrites)this.env.writeGlobal(write.index,before[write.index]);}catch(_){}
        const receipt={accepted:false,outcome:'failed',command_id:command.command_id,encounter_id:command.encounter_id,
          transition:command.transition,generation:command.generation,phase:this.phase,error:String(error)};
        this.env.emit({kind:'native_encounter_apply_failed',role:this.env.role,epoch:this.env.role==='host'?this.env.hostEpoch():this.env.clientEpoch(),resource:this.env.resource,...receipt});
        return receipt;
      }
    }
    noteLive(command){
      // The original rescue group already settled this machine. Record the
      // phase so later dialogue can apply. Do not run group 13605 and do not
      // read its globals.
      identity(command,this.env);
      if(command.encounter_id!==this.row.profile.encounter_id)throw new Error('native encounter command identity differs');
      if(command.transition!=='players_defeated')throw new Error('live outcome is only the rescue settlement');
      const old=this.journal.get(command.command_id);
      if(old){
        if(old.command.transition!==command.transition||old.command.generation!==command.generation)throw new Error('native encounter command was reused');
        return {...old.receipt,duplicate:true};
      }
      const transition=[...this.row.transitions.values()].find(row=>row.kind==='players_defeated');
      if(!transition)throw new Error('native encounter transition is not declared');
      const phase=phases(transition);
      if(this.journal.size>=256)throw new Error('native encounter journal is full');
      if(this.phase===phase[1]||this.phase==='completed'){
        const receipt={accepted:true,outcome:'noted',duplicate:true,command_id:command.command_id,encounter_id:command.encounter_id,
          transition:command.transition,generation:command.generation,phase:this.phase,writes:{},created:[]};
        this.journal.set(command.command_id,{command:{...command},receipt});
        return receipt;
      }
      // The host replica can still be dormant: its original start was live.
      // The client replica is combat. Neither path may replay the settlement.
      if(this.phase!=='combat'&&this.phase!=='dormant')throw new Error('native encounter command phase differs: '+this.phase);
      if(command.generation<=this.generation)throw new Error('native encounter generation is stale');
      this.phase=phase[1];this.generation=command.generation;
      const receipt={accepted:true,outcome:'noted',command_id:command.command_id,encounter_id:command.encounter_id,
        transition:command.transition,generation:command.generation,phase:this.phase,writes:{},created:[]};
      this.journal.set(command.command_id,{command:{...command},receipt});
      return receipt;
    }
    stop(){for(const row of this.created)this.env.retireCreated(row);this.created=[];}
    summary(){return {phase:this.phase,generation:this.generation,commands:this.journal.size,created:this.created.length};}
  }
  function create(env){
    const rows=compile(env.profiles,env.rematchApplications||[]),replicas=new Map(),entry=new Map();
    const nativeEpoch=()=>env.role==='host'?env.hostEpoch():env.clientEpoch();
    for(const [id,row]of rows){replicas.set(id,new Replica(row,env));entry.set(id,{inside:null,sequence:0});}
    let active=true;
    function poll(){
      if(!active||!env.current())return;
      for(const [id,row]of rows){
        const plan=row.profile.native_plan.entry,position=env.bodyPosition(plan.body_oi),state=entry.get(id);
        const inside=position.x>plan.min_x_exclusive&&position.x<plan.max_x_exclusive&&(!env.entryAllowed||env.entryAllowed(plan,id));
        if(state.inside===inside)continue;
        state.inside=inside;const observationId=env.role+':'+nativeEpoch()+':'+id+':'+(++state.sequence);
        env.emit({kind:'native_encounter_entry',role:env.role,epoch:nativeEpoch(),resource:env.resource,
          encounter_id:id,inside,observation_id:observationId,x:position.x,y:position.y});
      }
    }
    function apply(command){
      if(!active||!['host','client'].includes(env.role))throw new Error('native encounter command requires an active authorized role');
      const replica=replicas.get(command&&command.encounter_id);if(!replica)throw new Error('unknown native encounter command');
      const receipt=replica.apply(command);
      if(receipt.outcome==='applied')env.emit({kind:'native_encounter_applied',role:env.role,epoch:nativeEpoch(),resource:env.resource,...receipt});
      return receipt;
    }
    function noteLive(command){
      if(!active||!['host','client'].includes(env.role))throw new Error('native encounter command requires an active authorized role');
      const replica=replicas.get(command&&command.encounter_id);if(!replica)throw new Error('unknown native encounter command');
      const receipt=replica.noteLive(command);
      if(receipt.outcome==='noted')env.emit({kind:'native_live_outcome_noted',role:env.role,epoch:nativeEpoch(),resource:env.resource,...receipt});
      return receipt;
    }
    function lockedGlobals(){
      const locked=new Set();
      for(const replica of replicas.values()){
        if(replica.phase!=='combat'&&replica.phase!=='aftermath')continue;
        for(const transition of replica.row.transitions.values()){
          for(const write of transition.writes||[]){
            if(Number.isInteger(write.index))locked.add(write.index);
          }
        }
      }
      return locked;
    }
    return {poll,apply,noteLive,lockedGlobals,stop(){if(!active)return;active=false;for(const row of replicas.values())row.stop();},
      summary(){return Object.fromEntries([...replicas].map(([id,row])=>[id,row.summary()]));}};
  }
  function suppressedLiveGroups(profile,rematchApplications=[]){
    // The client replay creates these. Leaving the same groups live makes the
    // original iterator birth a boss, bar or gate, and that birth is rejected
    // as an unauthorized client actor.
    if(!profile||!profile.native_plan||!Array.isArray(profile.native_plan.applications))throw new Error('native encounter profile required');
    const plan=profile.native_plan,seen=new Set(),specs=[];
    function add(spec){
      if(!spec||!Number.isSafeInteger(spec.source_group)||seen.has(spec.source_group))return;
      seen.add(spec.source_group);specs.push(spec);
    }
    const start=(profile.transitions||[]).find(row=>row&&row.kind==='start');
    const root=start&&plan.applications.find(row=>row.source_group===start.source_group);
    if(root)for(const spec of root.groups)add(spec);
    for(const number of plan.start_gate_groups||[]){
      const row=plan.applications.find(application=>application.source_group===number);
      if(row)for(const spec of row.groups)add(spec);
    }
    for(const spec of plan.resume_groups||[])add(spec);
    for(const row of rematchApplications||[]){
      if(row&&row.encounter_id===profile.encounter_id)for(const spec of row.groups||[])add(spec);
    }
    return specs;
  }
  const api={compile,Replica,create,suppressedLiveGroups};root.NativeEncounterAdapter=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
