/* Portable numeric save sources. No strings, fixed values or native addresses. */
(function(root){
  'use strict';
  const KEYS=['globals','warps','status','switches','markers'];
  function validate(p,dat,resource){
    if(!p||Object.keys(p).sort().join(',')!=='arrays,dat,resource,schema,tick'||p.schema!==1||
        p.dat!==dat||p.resource!==resource||!Number.isSafeInteger(p.tick)||p.tick<0||
        !Array.isArray(p.arrays)||p.arrays.length!==KEYS.length)throw new Error('invalid progress envelope');
    const seen=new Set();let total=0;
    const arrays=p.arrays.map(a=>{
      if(!a||Object.keys(a).sort().join(',')!=='count,entries,key'||!KEYS.includes(a.key)||seen.has(a.key)||
          !Number.isInteger(a.count)||a.count<1||a.count>8192||!Array.isArray(a.entries)||a.entries.length>a.count)
        throw new Error('invalid progress array');
      seen.add(a.key);total+=a.count;if(total>32768)throw new Error('progress total exceeds bound');
      let previous=-1;
      const entries=a.entries.map(e=>{
        if(!Array.isArray(e)||e.length!==3||!Number.isInteger(e[0])||e[0]<=previous||e[0]>=a.count||
            ![0,2].includes(e[1])||!Number.isFinite(e[2])||
            (e[1]===0&&(!Number.isInteger(e[2])||e[2]<-2147483648||e[2]>2147483647)))
          throw new Error('invalid numeric progress value');
        previous=e[0];return e.slice();
      });
      return {key:a.key,count:a.count,entries};
    });
    return {schema:1,dat,resource,tick:p.tick,arrays};
  }
  // Restore exact pre-session data on disconnect. The adapter must validate
  // identities and prepare all allocations before writing any numeric value.
  class Mirror{
    constructor(adapter,dat,resource){this.adapter=adapter;this.dat=dat;this.resource=resource;
      this.backup=null;this.pending=null;this.tick=-1;this.applied=0;this.restored=true;}
    accept(p){const next=validate(p,this.dat,this.resource);
      if(next.tick<=this.tick||(this.pending&&next.tick<=this.pending.tick))return false;
      this.pending=next;return true;}
    step(){
      if(!this.pending)return false;
      const next=this.pending;
      if(!this.backup)this.backup=validate(this.adapter.capture(0),this.dat,this.resource);
      this.restored=false;
      this.adapter.apply(next);
      this.tick=next.tick;this.pending=null;this.applied++;return true;
    }
    cleanup(){this.pending=null;if(this.backup&&!this.restored){this.adapter.apply(this.backup);this.restored=true;}}
    summary(){return {applied:this.applied,last_tick:this.tick,restored:this.restored};}
  }
  const api={KEYS,validate,Mirror};root.ProgressCore=api;
  if(typeof module!=='undefined')module.exports=api;
})(typeof globalThis!=='undefined'?globalThis:this);
