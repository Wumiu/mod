/* The original spawn predicate runs against the better of two viewports.
 * Its callback restores the real host camera before returning to the engine.
 * Spawned enemies keep their native simulation; no JS enemy AI is invented.
 */
(function(root){
  'use strict';
  root.NativeWorldInterest={create({game,rh,frame,config,inTable,getState,onCreate,oilEntryByOi}){
    const state=Memory.alloc(68),conditions=Memory.alloc(Math.max(4,config.conditions.length*4)),tracked=new Map(),dynamicTracked=new Map();
    state.writeByteArray(new Uint8Array(68));config.conditions.forEach((v,i)=>conditions.add(4*i).writeU32(v));
    const put=(i,v)=>state.add(4*i).writeU32(v),putS32=(i,v)=>state.add(4*i).writeS32(v),qualifiers=p=>Array.from({length:8},(_,i)=>p.add(0x1c).readPointer().add(0x4a+i*2).readS16());
    put(1,rh.toUInt32());put(2,frame.toUInt32());put(3,game.base.add(0x9e5dc).toUInt32());put(4,config.program===undefined?CONFIG.combat.program:config.program);
    put(5,config.conditions.length);put(6,conditions.toUInt32());
    const module=new CModule(INTEREST_GATE_SOURCE,{interest:state},{toolchain:'internal'});
    if(new NativeFunction(module.interest_size,'uint',[],{abi:'mscdecl',traps:'none'})()!==68)throw new Error('interest gate layout differs');
    const awakeTypes=Array.isArray(config.awake_types)?new Set(config.awake_types):null;
    let active=false,tagged=0,restored=0,restoration=[],stepCount=0;
    function syncPeerCam(){
      const s=getState();
      if(s&&Number.isInteger(s.cam_x)&&Number.isInteger(s.cam_y)){
        putS32(15,s.cam_x);putS32(16,s.cam_y);put(14,1);
      }else{
        put(14,0);
      }
    }
    function current(){return active&&game.base.add(0x9e5dc).readPointer().equals(rh)&&rh.add(0x1c).readPointer().equals(frame);}
    function tag(p){
      if(p.isNull()||p.add(0x18).readS16()!==2||(p.add(0x7c).readU16()&1))return;
      const oi=p.add(0x12).readU16(),q=awakeTypes?[]:qualifiers(p);
      const enemy=awakeTypes?awakeTypes.has(oi):q.includes(3);
      const projectile=!awakeTypes&&(q.includes(31)||q.includes(6)||oi===(CONFIG.combat||{}).root_oi);
      if(!enemy&&!projectile)return;
      const r={p,num:p.readS16(),creation_id:p.add(0x1a).readU16(),oi};
      if(!inTable(r))return;
      const key=r.num+':'+r.creation_id;if(tracked.has(key))return;
      const entry={...r,enemy,original:p.add(0x78).readU32()&0x6000,awakeApplied:false};
      tracked.set(key,entry);if(!enemy)dynamicTracked.set(key,entry);tagged++;
      update(entry);
    }
    function update(r){
      if(!inTable(r))return;
      if(r.enemy){
        if(r.awakeApplied)return;
        r.p.add(0x78).writeU32((r.p.add(0x78).readU32()&~0x6000)|0x6000);
        r.awakeApplied=true;
        return;
      }
      const s=getState();if(!s)return;
      const near=Math.abs(r.p.add(0x4c).readS32()-s.x)<=1024&&Math.abs(r.p.add(0x54).readS32()-s.y)<=768;
      const bits=r.original|(near?0x6000:0);
      const cur=r.p.add(0x78).readU32();
      if((cur&0x6000)!==bits)r.p.add(0x78).writeU32((cur&~0x6000)|bits);
    }
    function tagExisting(){
      const table=rh.add(0x1278).readPointer(),cap=rh.add(0x40).readU32();
      if(awakeTypes&&typeof oilEntryByOi==='function'){
        let usedOil=false;
        for(const oi of awakeTypes){
          const oil=oilEntryByOi(oi);
          if(oil===undefined){usedOil=false;break;}
          usedOil=true;
          if(!oil||oil.add(0x10).readS32()<=0)continue;
          let slot=oil.add(6).readS16(),hops=0;
          while(slot>=0&&slot<cap&&++hops<=32768){
            const p=table.add(slot*8).readPointer();
            if(p.isNull()||p.add(0x12).readU16()!==oi)break;
            tag(p);
            slot=p.add(0x16).readS16();
          }
        }
        if(usedOil)return;
      }
      for(let i=0;i<cap;i++)tag(table.add(i*8).readPointer());
    }
    const hook=Interceptor.attach(game.base.add(0x16dd0),{onEnter:module.interest_enter,onLeave:module.interest_leave});
    const createHook=typeof onCreate==='function'
      ?onCreate({ois:awakeTypes,onLeave(slot,p){if(current()&&p&&!p.isNull())tag(p);}})
      :Interceptor.attach(game.base.add(0x26390),{onLeave(result){
        if(!current())return;const slot=result.toInt32();if(slot>=0&&slot<rh.add(0x40).readU32())tag(rh.add(0x1278).readPointer().add(slot*8).readPointer());
      }});
    return {memory:{state,conditions,module},active:()=>active,start(body){
      if(!inTable(body))throw new Error('world interest body identity changed');
      put(7,body.p.toUInt32());put(8,body.num);put(9,body.creation_id);put(13,Process.getCurrentThreadId());syncPeerCam();put(0,1);active=true;
      tagExisting();
    },step(){
      syncPeerCam();
      for(const [key,r] of dynamicTracked){if(!inTable(r)){dynamicTracked.delete(key);tracked.delete(key);continue;}update(r);}
      if(++stepCount%30===0){
        for(const [key,r] of tracked){if(!inTable(r)){tracked.delete(key);dynamicTracked.delete(key);}}
      }
    },cleanup(){
      put(0,0);put(14,0);active=false;
      if(state.add(12*4).readU32())throw new Error('cannot stop inside a temporary viewport transaction');
      restoration=[];
      for(const r of tracked.values())if(inTable(r)){
        r.p.add(0x78).writeU32((r.p.add(0x78).readU32()&~0x6000)|r.original);restored++;
        restoration.push({slot:r.num,generation:r.creation_id,original:r.original,current:r.p.add(0x78).readU32()&0x6000});
      }
      tracked.clear();dynamicTracked.clear();
    },summary(){return {conditions:config.conditions.length,checks:state.add(10*4).readU32(),alternate:state.add(11*4).readU32(),
      viewport_depth:state.add(12*4).readU32(),tagged,tracked:tracked.size,restored,
      restored_flags:!active&&restoration.every(r=>r.original===r.current),restoration};},
    pause(){this.cleanup();},stop(){this.cleanup();hook.detach();createHook.detach();}};
  }};
})(globalThis);
