/* Private character state driven by the pinned original numeric event tree.
 * World events, native memory, saves and network transport are outside this VM.
 */
(function(root){
  'use strict';
  const BUILD='bloodroot.character.v1';
  function validateCommand(c){
    if(!c||Object.keys(c).sort().join(',')!=='attribute,id,points,type'||c.type!=='upgrade'||
        typeof c.id!=='string'||!/^[A-Za-z0-9_-]{1,96}$/.test(c.id)||
        !['vitality','spirit','technique','endurance','blood','root'].includes(c.attribute)||
        !Number.isInteger(c.points)||c.points<1||c.points>99)throw new Error('invalid character command');
    return c;
  }
  const finite=n=>typeof n==='number'&&Number.isFinite(n);
  const clone=s=>({globals:s.globals.slice(),values:Object.fromEntries(Object.entries(s.values).map(([k,v])=>[k,v.slice()])),
    flags:{...s.flags},maximum_hp:s.maximum_hp,revision:s.revision||0});
  function expression(node,state,execution){
    execution.budget--;if(execution.budget<0)throw new Error('character arithmetic budget exhausted');
    const [op,...args]=node,ev=a=>expression(a,state,execution);
    let result;
    switch(op){
      case 'number':case 'string':return args[0];
      case 'infinity':return args[0]===1?Infinity:-Infinity;
      case 'global':result=state.globals[args[0]];break;
      case 'global_number':{const n=ev(args[0]);if(!Number.isInteger(n)||n<1||n>state.globals.length)throw new Error('character global index outside captured storage');result=state.globals[n-1];break;}
      case 'value':{const values=state.values[args[0]];if(!values||!Number.isInteger(args[1])||args[1]<0||args[1]>=4096)throw new Error('unbound character actor/value');result=args[1]<values.length?values[args[1]]:0;break;}
      case 'loop_index':{const name=ev(args[0]);if(typeof name!=='string'||!execution.indices.has(name))throw new Error('character reads an unbound loop index');return execution.indices.get(name);}
      case 'add':result=ev(args[0])+ev(args[1]);break;
      case 'sub':result=ev(args[0])-ev(args[1]);break;
      case 'mul':result=ev(args[0])*ev(args[1]);break;
      case 'min':result=Math.min(ev(args[0]),ev(args[1]));break;
      case 'max':result=Math.max(ev(args[0]),ev(args[1]));break;
      case 'trunc':result=Math.trunc(ev(args[0]));break;
      case 'ceil':result=Math.ceil(ev(args[0]));break;
      case 'floor':result=Math.floor(ev(args[0]));break;
      default:throw new Error('unknown character arithmetic '+op);
    }
    if(typeof result!=='number'||Number.isNaN(result))throw new Error('invalid original character arithmetic result');
    return result;
  }
  function execution(){return {budget:200000,indices:new Map(),activeLoop:null,depth:0,writes:new Set(),startFrame:false};}
  function variable(state,oi,index,value,special){
    if(!state.values[oi]||!Number.isInteger(index)||index<0||index>=4096||typeof value!=='number'||Number.isNaN(value)||
        (!Number.isFinite(value)&&!special.has(oi+':'+index)))throw new Error('invalid private character variable write');
    while(state.values[oi].length<=index)state.values[oi].push(0);state.values[oi][index]=value;
  }
  function recalculate(profile,state){
    const context=execution(),special=new Set(profile.special_values.map(([oi,index])=>oi+':'+index));
    function condition(c){
      const [op,...a]=c,ev=n=>expression(n,state,context);
      if(op==='true')return true;
      if(op==='not')return !condition(a[0]);
      if(op==='start_frame')return context.startFrame;
      if(op==='loop')return context.activeLoop===a[0];
      if(op==='flag'){
        const bit=ev(a[1]);if(!Number.isInteger(bit)||bit<0||bit>31||state.flags[a[0]]===undefined)throw new Error('unbound character flag');
        return !!((state.flags[a[0]]>>>bit)&1)===a[2];
      }
      if(op==='compare'){
        const left=ev(a[1]),right=ev(a[2]);
        return [()=>left===right,()=>left!==right,()=>left<=right,()=>left<right,()=>left>=right,()=>left>right][a[0]]();
      }
      throw new Error('unknown character condition '+op);
    }
    function runGroup(id){
      if(++context.depth>64)throw new Error('recursive character event tree');
      context.budget--;if(context.budget<0)throw new Error('character program budget exhausted');
      const group=profile.groups[id];if(!group)throw new Error('unbound character event group');
      const branches=[[]];for(const c of group.conditions){if(c[0]==='or')branches.push([]);else branches[branches.length-1].push(c);}
      if(branches.some(branch=>branch.every(condition)))for(const action of group.actions){
        const [op,...a]=action,ev=n=>expression(n,state,context);
        if(op==='children'){for(const child of a[0])runGroup(child);continue;}
        if(op==='loop'){runLoop(a[0],ev(a[1]));continue;}
        if(op==='maximum_hp'){
          const value=ev(a[0]);if(!finite(value)||value<1||value>10000000)throw new Error('invalid private maximum HP');
          state.maximum_hp=Math.trunc(value);continue;
        }
        if(op==='flag_write'){
          const bit=ev(a[1]);if(!Number.isInteger(bit)||bit<0||bit>31||state.flags[a[0]]===undefined)throw new Error('invalid character flag mutation');
          state.flags[a[0]]=(a[2]?state.flags[a[0]]|(1<<bit):state.flags[a[0]]&~(1<<bit))>>>0;continue;
        }
        if(op==='value_write'){
          const [operation,oi,index,rhs]=a,old=expression(['value',oi,index],state,context),n=ev(rhs);
          const value=operation==='set'?n:operation==='add'?old+n:old-n;
          variable(state,oi,index,value,special);context.writes.add(oi+':'+index);continue;
        }
        if(op==='global_write'){
          const [operation,target,rhs]=a,index=target[0]==='global'?target[1]:ev(target[1])-1;
          if(!Number.isInteger(index)||index<0||index>=state.globals.length)throw new Error('private character global write exceeds capture');
          const old=state.globals[index],n=ev(rhs),value=operation==='set'?n:operation==='add'?old+n:old-n;
          if(!finite(value))throw new Error('invalid private character global');state.globals[index]=value;continue;
        }
        throw new Error('unknown character action '+op);
      }
      context.depth--;
    }
    function runLoop(name,count){
      if(!Number.isInteger(count)||count<0||count>64||!profile.loops[name])throw new Error('character loop exceeds source-admitted bound');
      const old=context.activeLoop;context.activeLoop=name;context.indices.set(name,0);
      try{for(let i=0;i<count;i++){context.indices.set(name,i);for(const root of profile.loops[name])runGroup(root);}}
      finally{context.indices.set(name,count);context.activeLoop=old;}
    }
    runLoop(profile.entry,1);
    for(const id of profile.finalizers||[])runGroup(id);
    return {state,writes:[...context.writes],budget_used:200000-context.budget};
  }
  function validate(profile,state){
    if(!state||!Array.isArray(state.globals)||state.globals.length<1500||state.globals.length>8192||state.globals.some(n=>!finite(n)))
      throw new Error('invalid private character globals');
    const special=new Set(profile.special_values.map(([oi,index])=>oi+':'+index));
    for(const oi of profile.actors){
      const values=state.values[oi],flags=state.flags[oi];
      if(!Array.isArray(values)||values.length>4096||!Number.isInteger(flags)||flags<0||flags>0xffffffff)throw new Error('invalid private character actor');
      values.forEach((n,index)=>{if(typeof n!=='number'||Number.isNaN(n)||(!Number.isFinite(n)&&!special.has(oi+':'+index)))throw new Error('unadmitted private special value');});
    }
    for(const stat of profile.stats)if(!Number.isInteger(state.globals[stat.global])||state.globals[stat.global]<1||state.globals[stat.global]>stat.maximum)
      throw new Error('character attribute exceeds original limit');
    if(state.globals[62]!==expression(profile.level,state,execution()))throw new Error('character level disagrees with its attributes');
    if(!Number.isInteger(state.maximum_hp)||state.maximum_hp<1||state.maximum_hp>10000000)throw new Error('invalid character maximum HP');
    if(!finite(state.globals[61])||state.globals[61]<0||state.globals[61]>2147483647)throw new Error('invalid character blood currency');
    if(!Number.isSafeInteger(state.revision)||state.revision<0)throw new Error('invalid character revision');
    if(!Number.isInteger(state.globals[4])||state.globals[4]<1||state.globals[4]>10000000||
        !finite(state.globals[3])||state.globals[3]<0||state.globals[3]>state.globals[4])throw new Error('invalid character magic resource');
    return state;
  }
  class Character{
    constructor(profile,initial){
      if(!profile||profile.schema!==1||profile.stats.length!==6)throw new Error('unsupported character profile');
      this.profile=profile;this.state=clone(validate(profile,initial));this.requests=new Map();
      for(const oi of profile.pending_counters)if(this.state.values[oi])this.state.values[oi][2]=0;
    }
    nextCost(state=this.state){
      const context=execution(),n=expression(this.profile.cost,state,context);
      if(!Number.isSafeInteger(n)||n<1||n>2147483647)throw new Error('original level cost outside native range');return n;
    }
    upgrade(command,eligible){
      if(typeof eligible!=='boolean')throw new Error('upgrade eligibility must be decided by the host');
      if(!command||typeof command.id!=='string'||!command.id.length||command.id.length>96||!Number.isInteger(command.points)||command.points<1||command.points>99)
        throw new Error('invalid character upgrade command');
      if(this.requests.has(command.id))return {...this.requests.get(command.id),duplicate:true};
      const stat=this.profile.stats.find(s=>s.id===command.attribute);
      if(!stat)throw new Error('unknown upgrade attribute');
      let result;
      if(!eligible)result={ok:false,reason:'requires_statue'};
      else if(this.state.globals[stat.global]+command.points>stat.maximum)result={ok:false,reason:'attribute_limit'};
      else{
        const next=clone(this.state);let spent=0,writes=new Set();
        for(let n=0;n<command.points;n++){
          const cost=this.nextCost(next);spent+=cost;
          if(spent>this.state.globals[61]){result={ok:false,reason:'insufficient_blood'};break;}
          next.globals[stat.global]++;
          const calculated=recalculate(this.profile,next);calculated.writes.forEach(k=>writes.add(k));
        }
        if(!result){
          next.globals[61]-=spent;next.globals[3]=next.globals[4];next.revision=(this.state.revision||0)+1;
          validate(this.profile,next);this.state=next;
          result={ok:true,spent,attribute:stat.id,points:command.points,revision:next.revision,writes:[...writes]};
        }
      }
      const {writes,...receipt}=result;
      this.requests.set(command.id,receipt);while(this.requests.size>256)this.requests.delete(this.requests.keys().next().value);return result;
    }
    summary(){
      const g=this.state.globals;return {revision:this.state.revision||0,level:g[62],blood:g[61],mp:g[3],max_mp:g[4],
        weapon:g[34],next_cost:this.nextCost(),maximum_hp:this.state.maximum_hp,
        attributes:this.profile.stats.map(s=>({id:s.id,label:s.label,value:g[s.global],maximum:s.maximum}))};
    }
    export(){
      const state=clone(this.state);
      for(const [oi,values]of Object.entries(state.values))state.values[oi]=values.map(n=>Number.isFinite(n)?n:{infinity:n>0?1:-1});
      return {schema:BUILD,frame_resource:this.profile.frame_resource,state,requests:[...this.requests].map(([id,r])=>[id,r])};
    }
  }
  function restore(profile,data){
    if(!data||data.schema!==BUILD||!data.state||!Array.isArray(data.requests)||data.requests.length>256)throw new Error('invalid character checkpoint');
    const raw=data.state,state={...raw,values:{...raw.values}};
    for(const [oi,values]of Object.entries(state.values)){
      if(!Array.isArray(values))throw new Error('invalid character checkpoint values');
      state.values[oi]=values.map(n=>n&&typeof n==='object'&&Object.keys(n).length===1&&[1,-1].includes(n.infinity)?n.infinity*Infinity:n);
    }
    const character=new Character(profile,state);for(const row of data.requests){
      if(!Array.isArray(row)||row.length!==2||typeof row[0]!=='string'||row[0].length>96||!row[1]||typeof row[1].ok!=='boolean')throw new Error('invalid character checkpoint command');
      character.requests.set(row[0],row[1]);
    }
    return character;
  }
  const api={Character,recalculate,expression,execution,validate,validateCommand,restore,BUILD};root.CharacterCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
