/* Source-locked host observation of native encounter writes.
 * No global, object or event state is written by this adapter. The final write
 * of a known source group is accepted only after every bound value reads back. */
(function(root){
  'use strict';
  function compile(profiles){
    if(!Array.isArray(profiles)||profiles.length>64)throw new Error('invalid native encounter profile list');
    const rows=[],encounters=new Set(),actions=new Set();
    for(const profile of profiles){
      if(!profile||typeof profile.encounter_id!=='string'||!profile.encounter_id||encounters.has(profile.encounter_id)||
         !Number.isSafeInteger(profile.resource)||profile.resource<0||!Array.isArray(profile.transitions))throw new Error('invalid native encounter identity');
      encounters.add(profile.encounter_id);
      for(const transition of profile.transitions){
        if(!transition||!Number.isSafeInteger(transition.source_group)||transition.source_group<0||
           !Array.isArray(transition.writes)||!transition.writes.length)throw new Error('invalid native encounter transition');
        const writes=transition.writes.map(write=>{
          if(!write||!Number.isSafeInteger(write.index)||write.index<0||!Number.isSafeInteger(write.value)||write.value<0||
             !Number.isSafeInteger(write.action_offset)||write.action_offset<0)throw new Error('invalid native encounter write');
          return {...write};
        });
        const trigger=writes.reduce((a,b)=>a.action_offset>b.action_offset?a:b);
        const key=profile.encounter_id+':'+trigger.action_offset;
        if(actions.has(key))throw new Error('duplicate native encounter write binding');actions.add(key);
        if(!Number.isSafeInteger(transition.runtime_offset)||transition.runtime_offset<0)throw new Error('native encounter source group offset required');
        rows.push({encounter_id:profile.encounter_id,resource:profile.resource,source_group:transition.source_group,group_offset:transition.runtime_offset,
          kind:transition.kind,trigger_offset:trigger.action_offset,writes});
      }
    }
    return rows;
  }
  function observe(rows,actionOffset,readGlobal){
    if(!Array.isArray(rows)||!Number.isSafeInteger(actionOffset)||typeof readGlobal!=='function')throw new Error('invalid encounter observation');
    const matches=rows.filter(row=>row.trigger_offset===actionOffset);
    if(matches.length>1)throw new Error('ambiguous native encounter action');
    if(!matches.length)return null;
    const row=matches[0],values={};
    for(const write of row.writes){
      const value=readGlobal(write.index);values[write.index]=value;
      if(value!==write.value)throw new Error('native encounter write readback differs: '+row.source_group+':'+write.index);
    }
    return {encounter_id:row.encounter_id,resource:row.resource,source_group:row.source_group,kind:row.kind,writes:values};
  }
  function create({game,rh,frame,program,profiles,readGlobal,current,emit,role,epoch}){
    const rows=compile(profiles),byGroup=new Map(rows.map(row=>[row.group_offset,row.trigger_offset]));
    let active=true,sequence=0;
    // 0x1dca0 sets OBJECT alterable values. The verified event iterator calls
    // 0x36650 once for each action list; observe the source group after ALL its
    // writes, regardless of which system/global setter the list dispatches.
    const hook=Interceptor.attach(game.base.add(0x36650),{
      onEnter(){this.action=active&&current()?byGroup.get(rh.add(0xe0).readPointer().sub(ptr(program)).toUInt32()):undefined;},
      onLeave(){
        if(this.action===undefined||!active||!current())return;
        let result;
        try{result=observe(rows,this.action,readGlobal);}catch(error){emit({kind:'trial_encounter_observation_skipped',role,epoch,error:String(error)});return;}
        if(!result)return;
        const {kind:transition,...identity}=result;
        const event={kind:'native_encounter_transition',role,epoch,resource:result.resource,transition,
          map_incarnation:epoch,event_id:role+':'+epoch+':'+result.source_group+':'+(++sequence),...identity};
        emit(event);
      }
    });
    return {stop(){if(!active)return;active=false;hook.detach();},summary(){return {observations:sequence,bindings:rows.length,active};}};
  }
  const api={compile,observe,create};root.NativeEncounterObserver=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
