/* Scoped native collision queries. Never pass the engine's all-sprites mode. */
(function(root){
  'use strict';
  root.NativeCollisionQuery={create({game,rh}){
    // Build 295 also takes angle in XMM2 and scaleX in XMM3. Plain fastcall
    // leaves those registers unspecified. Independently verified in an owned
    // x86 helper with 20,000 synthetic calls; no game calls needed for proof.
    const nativeQuery=NativeCollisionAbi.entry(game.base.add(0x34f50));
    const abiProof=nativeQuery.verify();
    const oils=rh.add(0x58).readPointer(),oilCount=rh.add(0x54).readU32(),scopes=[];
    if(oilCount<1||oilCount>4096)throw new Error('collision OIL bank exceeds bound');
    const notify=typeof send==='function'?send:function(){};
    let calls=0,errors=0,filtered=0,boxed=0;

    function capacity(){return rh.add(0x40).readU32();}
    function table(){return rh.add(0x1278).readPointer();}
    // The native enumerator follows oilObject(+6) then headerObject.next(+0x16).
    // A stale/queued object must not be handed to it: validate every link first.
    function validate(row){
      if(!Number.isInteger(row.index)||row.index<0||row.index>=oilCount)
        return 'oil_index_out_of_range';
      const oil=oils.add(row.index*0x92);
      if(oil.readU16()!==row.oi)return 'oil_oi_mismatch';
      const count=oil.add(0x10).readS32(),head=oil.add(6).readS16();
      if(count<0||count>32768||(head<0)!==(count===0))return 'oil_chain_header';
      const cap=capacity(),tbl=table();
      if(cap<1||cap>32768)return 'object_table_bounds';
      let slot=head,seen=0;
      while(slot>=0){
        if(++seen>count)return 'oil_chain_longer_than_count';
        if(slot>=cap)return 'oil_slot_out_of_range';
        const p=tbl.add(slot*8).readPointer();
        if(p.isNull())return 'oil_slot_empty';
        if(p.readS16()!==slot||p.add(0x12).readU16()!==row.oi||
            !p.add(8).readPointer().equals(rh)||!p.add(0x1c).readPointer().equals(oil))return 'oil_slot_changed';
        slot=p.add(0x16).readS16();
      }
      return seen===count?null:'oil_chain_count_mismatch';
    }
    function refresh(scope){
      const loop=rh.add(0xd0).readU32();
      if(scope.loop===loop&&!scope.data.isNull())return;
      const live=[];let dropped=0,last=null;
      for(const row of scope.rows){
        try{
          const why=validate(row);
          if(why){dropped++;last=why;}else live.push(row);
        }catch(error){dropped++;last='validation_read_failed';}
      }
      // Never silently remove an obstacle type: that would turn a transient
      // validation failure into a hole in the map for the rest of the session.
      if(dropped){
        filtered+=dropped;
        notify({kind:'collision_scope_filtered',purpose:scope.purpose,dropped,
          live:live.length,reason:last,loop});
        throw new Error('invalid native collision chain for '+scope.purpose+': '+last);
      }
      scope.loop=loop;
    }
    return {
      // Keep the backing allocations alive: native code stores raw addresses.
      scopes,
      select(qualifiers,purpose){
        if(!qualifiers.length||qualifiers.some(q=>!Number.isInteger(q)||q<0||q>32767))
          throw new Error('invalid collision qualifier scope');
        const rows=[];
        for(let i=0;i<oilCount;i++){
          const oil=oils.add(i*0x92),qs=Array.from({length:8},(_,j)=>oil.add(0x4a+2*j).readS16());
          if(qs.some(q=>qualifiers.includes(q)))rows.push({oi:oil.readU16(),index:i});
        }
        const bytes=CollisionScopeCore.typeList(rows),data=Memory.alloc(bytes.length);data.writeByteArray(bytes);
        const scope={data,rows,purpose,loop:-1};scopes.push(scope);return scope;
      },
      run(p,x,y,scope,options){
        options=options||{};
        if(!scopes.includes(scope)||!scope.data||scope.data.isNull())throw new Error('unregistered native collision scope');
        if(!game.base.add(0x9e5dc).readPointer().equals(rh)||!rh.add(0x58).readPointer().equals(oils))
          throw new Error('native collision context changed');
        try{refresh(scope);}catch(error){
          errors++;notify({kind:'collision_scope_error',purpose:scope.purpose,error:String(error),
            selector_types:scope.rows.length,loop:rh.add(0xd0).readU32()});
          throw error;
        }
        const start=rh.add(0x98).readPointer(),end=rh.add(0x9c).readPointer();
        const needed=(rh.add(0x3c).readU32()+1)*8;
        if(start.isNull()||end.compare(start)<0||end.sub(start).toUInt32()<needed)
          throw new Error('native collision scratch buffer has insufficient space');
        calls++;
        const flags=p.add(0x7c).readU16();
        // A detached/hidden synthetic body can outlive the sprite mask cached
        // for its template. Terrain only needs the image rectangle; bypass
        // Ordinal_72 sprite-mask collision for those calls and restore flags.
        const box=options.box===true&&(flags&0x24)!==0;
        if(box)boxed++;
        try{
          let count;
          try{
            if(box)p.add(0x7c).writeU16(flags&~0x24);
            count=nativeQuery(p,p.add(0xdc).readU32(),p.add(0xe4).readU32(),x,y,NULL,scope.data,
              p.add(0xe8).readU32(),p.add(0xe0).readU32());
          }finally{
            if(box)p.add(0x7c).writeU16(flags);
          }
          if(count<0||count>rh.add(0x40).readU32()||!rh.add(0x98).readPointer().equals(start))
            throw new Error('native collision output exceeds verified bounds');
          return {count,list:start};
        }catch(error){
          errors++;notify({kind:'collision_query_error',purpose:scope.purpose,error:String(error),
            slot:p.readS16(),oi:p.add(0x12).readU16(),generation:p.add(0x1a).readU16(),
            flags,sprite:p.add(0xd4).readPointer().toString(),image:p.add(0xdc).readU32(),x,y,
            angle_bits:p.add(0xe8).readU32().toString(16),scale_x_bits:p.add(0xe0).readU32().toString(16),
            scale_y_bits:p.add(0xe4).readU32().toString(16),
            selector_types:scope.rows.length,boxed:box,
            scratch_start:start.toString(),scratch_end:end.toString(),needed});
          throw error;
        }
      },
      summary(){return {calls,errors,filtered,boxed,abi:{verified:abiProof.angle.matches&&abiProof.scaleX.matches,
        angle_offset:NativeCollisionAbi.ANGLE_OFFSET,scale_x_offset:NativeCollisionAbi.SCALE_X_OFFSET},scopes:scopes.map(s=>({purpose:s.purpose,
        types:s.rows.length,object_types:s.rows.map(r=>r.oi)}))};}
    };
  }};
})(globalThis);
