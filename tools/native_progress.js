/* Native numeric save-source mirror. Capture/apply/restore only on game thread.
 * This does not invoke native save/load, item use, rewards or disk operations.
 */
(function(root){
  'use strict';
  root.NativeProgress={create({game,rh,frame,config}){
    if(!config)return null;
    const resize=new NativeFunction(game.base.add(0xe9a0),'uint8',['pointer','int'],{abi:'fastcall',traps:'none'});
    const records=new Map(config.objects.map(r=>[r.key,r.record]));
    let captures=0,writes=0,allocations=0;
    function current(){
      if(!game.base.add(0x9e5dc).readPointer().equals(rh)||!rh.add(0x1c).readPointer().equals(frame))
        throw new Error('progress frame ownership changed');
    }
    function numeric(array,count){
      if(array.isNull()||!Number.isInteger(count)||count<1||count>8192)throw new Error('invalid native progress storage');
      const entries=[];
      for(let i=0;i<count;i++){
        const p=array.add(i*16),tag=p.readU32();
        if(tag!==0&&tag!==2)throw new Error('refuse owned/string progress storage');
        const n=tag===0?p.add(8).readS32():p.add(8).readDouble();
        if(!Number.isFinite(n))throw new Error('non-finite native progress value');
        if(n!==0||tag===2)entries.push([i,tag,n]);
      }
      return entries;
    }
    function storage(key){
      current();
      if(key==='globals'){
        let owner=rh.add(0x18).readPointer();const seen=new Set();
        for(let i=0;i<16;i++){
          if(owner.isNull()||seen.has(owner.toString()))throw new Error('invalid progress application chain');
          seen.add(owner.toString());
          const parent=owner.add(0x1a8).readPointer();
          if(!owner.add(0x24c).readU32()||parent.isNull()){
            if(!owner.equals(ptr(config.global_owner)))throw new Error('progress application owner changed');
            return {array:owner.add(0x268).readPointer(),count:owner.add(0x264).readU32(),v:null};
          }
          owner=parent;
        }
        throw new Error('progress application chain exceeds bound');
      }
      const r=records.get(key);if(!r)throw new Error('unapproved progress object');
      const p=ptr(r.addr),capacity=rh.add(0x40).readU32();
      if(r.num<0||r.num>=capacity||!rh.add(0x1278).readPointer().add(r.num*8).readPointer().equals(p)||
          p.readS16()!==r.num||p.add(0x12).readU16()!==r.oi||p.add(0x1a).readU16()!==r.creation_id||
          !p.add(8).readPointer().equals(rh)||(p.add(0x7c).readU16()&1))
        throw new Error('progress object identity changed');
      const size=p.add(4).readU32(),offset=p.add(0x80).readU32();
      if(offset<0x88||offset+8>size)throw new Error('invalid progress value structure');
      const v=p.add(offset);return {array:v.readPointer(),count:v.add(4).readU32(),v};
    }
    function capture(tick){
      const arrays=ProgressCore.KEYS.map(key=>{
        const s=storage(key);return {key,count:s.count,entries:numeric(s.array,s.count)};
      });
      captures++;
      return ProgressCore.validate({schema:1,dat:CONFIG.dat_sha256,resource:CONFIG.frame_resource,tick,arrays},
        CONFIG.dat_sha256,CONFIG.frame_resource);
    }
    function apply(packet){
      const model=ProgressCore.validate(packet,CONFIG.dat_sha256,CONFIG.frame_resource);
      // Validate ALL owners/types before allocations or writes. Never resize
      // application globals through an unproven allocator or shrink to zero.
      const plan=model.arrays.map(a=>{
        const s=storage(a.key);numeric(s.array,s.count);
        if(a.key==='globals'&&a.count!==s.count)throw new Error('host/client allocated global counts differ');
        return {a,s};
      });
      for(const row of plan)if(row.s.count!==row.a.count){
        if(!row.s.v||!resize(row.s.v,row.a.count))throw new Error('native progress allocation failed');
        allocations++;row.s=storage(row.a.key);
        if(row.s.count!==row.a.count)throw new Error('native progress resize readback failed');
      }
      for(const {a,s}of plan){
        s.array.writeByteArray(new Uint8Array(a.count*16));
        for(const [index,tag,n]of a.entries){
          const p=s.array.add(index*16);p.writeU32(tag);
          if(tag===0)p.add(8).writeS32(n);else p.add(8).writeDouble(n);
        }
      }
      writes++;
    }
    return {capture,apply,summary(){return {captures,writes,allocations,objects:records.size,
      disk_writes:0,owned_strings_copied:0};}};
  }};
})(globalThis);
