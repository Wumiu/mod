/* Host read / client mirror of the per-resource イベントスイッチ用 bank.
 * The native adapter supplies the verified object identity and max index.
 * Only integer CValue cells are read or written; no strings/pointers travel.
 *
 * Chests are per-player: the client keeps its own container open-state, so the
 * mirror never writes (nor cleanup-restores) chest switches. Literal chest
 * switches are excluded up front; map chests index their switch by system-flag
 * AV0 at runtime, so the host captures the real index when a dynamic chest
 * action runs and shares it with the client, which then preserves its own value
 * for that switch too. */
(function(root){
  'use strict';
  root.NativeSwitchFacts={create({rh,inTable,config}){
    if(!config||!config.record||typeof inTable!=='function')throw new Error('world facts need a verified switch bank');
    const record=config.record,maxIndex=config.max_index;
    if(!Number.isInteger(maxIndex)||maxIndex<0||maxIndex>WorldFactsCore.MAX_INDEX)
      throw new Error('invalid switch-bank max index');
    const chest=config.chest_switches||[];
    if(!Array.isArray(chest)||chest.length>64||chest.some((i,k)=>
      !Number.isInteger(i)||i<0||i>maxIndex||(k>0&&i<=chest[k-1])))
      throw new Error('invalid chest switch exclusion list');
    const excluded=new Set(chest);
    const p=ptr(record.addr);
    const persist=config.persist===true;
    let original=null,suspended=null,captures=0,writes=0,learnedCount=0,saveSuspends=0,chestPending=false,chestSnapshot=null;
    const hooks=[];
    function identity(){
      const table=rh.add(0x1278).readPointer(),capacity=rh.add(0x40).readU32();
      if(record.num<0||record.num>=capacity||!table.add(record.num*8).readPointer().equals(p)||
         p.readS16()!==record.num||p.add(0x12).readU16()!==record.oi||p.add(0x1a).readU16()!==record.creation_id||
         !p.add(8).readPointer().equals(rh)||(p.add(0x7c).readU16()&1))throw new Error('switch-bank identity changed');
      const offset=p.add(0x80).readU32(),size=p.add(4).readU32();
      if(offset<0x88||offset+8>size)throw new Error('invalid switch-bank value structure');
      const v=p.add(offset),array=v.readPointer(),count=v.add(4).readU32();
      // The editor bank is 0..1104, but the live array is often allocated larger.
      // A shorter bank cannot be mirrored; the caller omits facts instead of
      // killing the session. Extra cells stay untouched.
      if(array.isNull()||count<1||count>4096)throw new Error('switch-bank allocation differs');
      return {array,count};
    }
    function read(array,index){
      const cell=array.add(index*16),tag=cell.readU32();
      if(tag!==0)throw new Error('switch bank contains an owned/string value');
      return cell.add(8).readS32();
    }
    function readAll(array){
      const count=maxIndex+1;
      if(typeof array.readByteArray==='function'){
        const raw=array.readByteArray(count*16);
        if(raw&&raw.byteLength===count*16){
          const view=new DataView(raw),out=new Array(count);
          for(let i=0;i<count;i++){
            const off=i*16;
            if(view.getUint32(off,true)!==0)throw new Error('switch bank contains an owned/string value');
            out[i]=view.getInt32(off+8,true);
          }
          return out;
        }
      }
      const out=new Array(count);
      for(let i=0;i<count;i++)out[i]=read(array,i);
      return out;
    }
    function write(array,index,value){
      const cell=array.add(index*16);cell.writeU32(0);cell.add(8).writeS32(value);
    }
    function snapshotOriginal(bank){
      if(original===null)original=readAll(bank.array);
    }
    function capture(tick){
      const bank=identity();
      if(bank.count<maxIndex+1)return null;
      const values=readAll(bank.array);
      if(chestPending&&chestSnapshot&&config.discovery){
        chestPending=false;
        const changed=[];
        for(let i=0;i<=maxIndex;i++){
          if(values[i]!==chestSnapshot[i]&&!excluded.has(i)){excluded.add(i);learnedCount++;changed.push(i);}
        }
        chestSnapshot=null;
        if(changed.length)config.discovery.emit({kind:'trial_chest_switches',role:'host',resource:config.resource,epoch:config.discovery.epoch(),indexes:[...excluded].filter(i=>!chest.includes(i)).sort((a,b)=>a-b)});
      }
      captures++;return WorldFactsCore.validate({tick,values},maxIndex);
    }
    function apply(model){
      const next=WorldFactsCore.validate(model,maxIndex);
      const bank=identity();
      if(bank.count<maxIndex+1)return null;
      const current=readAll(bank.array);
      if(original===null)original=current.slice();
      const written=[];
      for(let i=0;i<=maxIndex;i++){
        if(!excluded.has(i)&&current[i]!==next.values[i]){write(bank.array,i,next.values[i]);written.push(i);}
      }
      for(let k=0;k<written.length;k++){
        const i=written[k];
        if(read(bank.array,i)!==next.values[i])throw new Error('switch-bank readback failed');
      }
      writes++;
      return next;
    }
    // Client: adopt host-discovered dynamic chest switches, restoring the client's
    // own pre-mirror value so a chest the host opened re-closes on this side.
    function learn(indexes){
      if(!Array.isArray(indexes)||indexes.length>64)return 0;
      const bank=identity();
      if(bank.count<maxIndex+1)return 0;
      snapshotOriginal(bank);
      let added=0;
      for(const i of indexes){
        if(!Number.isInteger(i)||i<0||i>maxIndex||excluded.has(i))continue;
        excluded.add(i);write(bank.array,i,original[i]);added++;
      }
      learnedCount+=added;return added;
    }
    function suspendForSave(){
      if(original===null||suspended!==null)return false;
      const bank=identity();
      if(bank.count<maxIndex+1)return false;
      suspended=readAll(bank.array);
      for(let i=0;i<=maxIndex;i++){if(!excluded.has(i))write(bank.array,i,original[i]);}
      saveSuspends++;return true;
    }
    function resumeAfterSave(){
      if(suspended===null)return false;
      const bank=identity();
      if(bank.count<maxIndex+1){suspended=null;return false;}
      for(let i=0;i<=maxIndex;i++){if(!excluded.has(i))write(bank.array,i,suspended[i]);}
      suspended=null;return true;
    }
    function restore(){
      if(original===null)return false;
      if(persist){original=null;suspended=null;return false;}
      const bank=identity();
      if(bank.count<maxIndex+1){original=null;suspended=null;return false;}
      // Undo the story mirror; chest switches keep the client's own progress.
      for(let i=0;i<=maxIndex;i++){if(!excluded.has(i))write(bank.array,i,original[i]);}
      original=null;suspended=null;return true;
    }
    // Host: a dynamic chest group writes its switch by system-flag AV0 at runtime,
    // an OBJECT AV write the system global-set entry never sees. Hook object
    // creation (0x26390); when a dynamic chest group creates its drop item (1132),
    // snapshot the switch bank. The next capture() diffs it to learn the exact
    // switch the group wrote (sysflag.AV0 is stale at create time, so reading it
    // there captured the wrong index).
    const discovery=config.discovery;
    if(discovery&&discovery.role==='host'&&Array.isArray(discovery.groups)&&discovery.groups.length){
      const groups=new Set(discovery.groups),program=discovery.program;
      if(typeof discovery.emit!=='function')throw new Error('chest discovery needs an emit');
      const onDrop=(slot,obj)=>{
        try{
          if(slot<0||!obj||obj.isNull())return;
          if(obj.add(0x12).readU16()!==1132)return;
          const grp=rh.add(0xe0).readPointer().sub(program).toUInt32();
          if(!groups.has(grp))return;
          const bank=identity();if(bank.count<maxIndex+1)return;
          chestSnapshot=readAll(bank.array);
          chestPending=true;
        }catch(error){}
      };
      if(typeof discovery.onCreate==='function'){
        hooks.push(discovery.onCreate({ois:new Set([1132]),onLeave(slot,p){onDrop(slot,p);}}));
      }else{
        hooks.push(Interceptor.attach(discovery.game.base.add(0x26390),{onLeave(result){
          const slot=result.toInt32();if(slot<0)return;
          onDrop(slot,rh.add(0x1278).readPointer().add(slot*8).readPointer());
        }}));
      }
    }
    return {capture,apply,learn,suspendForSave,resumeAfterSave,restore,
      summary(){return {captures,writes,backed_up:original!==null,max_index:maxIndex,oi:record.oi,owned_strings_copied:0,chest_excluded:excluded.size,chest_learned:learnedCount,persist,save_suspends:saveSuspends};},
      stop(){for(const hook of hooks)hook.detach();hooks.length=0;}};
  }};
})(globalThis);