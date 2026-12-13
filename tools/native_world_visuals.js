/* Read-only world model sampling at a stable host game-thread boundary. */
(function(root){
  'use strict';
  root.NativeWorldVisuals={create({game,rh,frame,templates,maxLayer,hudLayerMax=0,isPrivate=()=>false}){
    const ids=new WorldVisualCore.Ids(),hudIds=new WorldVisualCore.Ids(),catalog=new Map(templates.map(t=>[t.hfii,t.oi]));
    const counters=NativeCounterPresentation.create({game});
    const strings=NativeStringPresentation.create({game});
    const pending=new Map(),short=new WorldVisualCore.ShortLived();
    let snapshots=0,lastStats=null,eventCaptures=0,lastEventTick=0;
    function current(){return game.base.add(0x9e5dc).readPointer().equals(rh)&&rh.add(0x1c).readPointer().equals(frame);}
    function signature(p){return p.toString()+':'+p.add(0x1a).readU16()+':'+p.add(0x12).readU16();}
    const hook=Interceptor.attach(game.base.add(0x26390),{onLeave(result){
      if(!current())return;const slot=result.toInt32();if(slot<0)return;
      const p=rh.add(0x1278).readPointer().add(slot*8).readPointer();
      if(!p.isNull()){
        const old=pending.get(slot);if(old)short.observe(old.id,null,lastEventTick+1);
        const sig=signature(p),id=ids.observe(slot,sig,true);
        if([2,3,7].includes(p.add(0x18).readS16()))pending.set(slot,{p,signature:sig,id,started:null});
      }
    }});
    function pose(p){
      const a=p.add(p.add(0xb8).readU32());
      return {x:p.add(0x4c).readS32(),y:p.add(0x54).readS32(),animation:a.add(0x10).readS32(),
        direction:a.add(0x18).readS32(),frame:a.add(0x44).readS32(),scale_x:p.add(0xe0).readFloat(),
        scale_y:p.add(0xe4).readFloat(),angle:p.add(0xe8).readFloat()};
    }
    function style(p){
      const rs=p.add(p.add(0xbc).readU32()),effect=rs.add(0x18).readU32();
      return {layer:p.add(0x84).readU32(),z:rs.add(0xc).readS32(),effect,
        effect_param:(effect&0xfff)===13?null:rs.add(0x1c).readU32()};
    }
    function readModel(p,id,focus,stats,hud=false){
      if(isPrivate(p))return null;
      const oi=p.add(0x12).readU16(),layer=p.add(0x84).readU32(),modelRow={type:p.add(0x18).readS16(),oi,layer,
        flags:p.add(0x7c).readU16(),oe_flags:p.add(0x78).readU32()};
      if(hud){if(!WorldVisualCore.hudCandidate(modelRow,hudLayerMax))return null;stats.hud_eligible++;}
      else{if(!WorldVisualCore.candidate(modelRow,maxLayer))return null;stats.eligible++;}const rsOffset=p.add(0xbc).readU32(),aOffset=p.add(0xb8).readU32(),size=p.add(4).readU32();
      const isCounter=p.add(0x18).readS16()===7;
      const isString=p.add(0x18).readS16()===3;
      if(rsOffset<0x130||rsOffset+0x24>size||(!isCounter&&!isString&&(aOffset<0x130||aOffset+0x50>size))){stats.unsupported_animation++;return null;}
      const rs=p.add(rsOffset);if((rs.add(0x20).readU16()&0x21)!==0x20)return null;
      if(hud)stats.hud_visible++;else stats.visible++;
      const hfii=p.add(0x10).readU16();if(catalog.get(hfii)!==oi){if(hud)stats.hud_unsupported_template++;else stats.unsupported_template++;return null;}
      if(isCounter||isString){
        let model;try{model=isCounter?CounterVisualCore.validate(counters.read(p),rh.add(0xa8).readS32(),rh.add(0xac).readS32()):
          StringVisualCore.validate(strings.read(p),rh.add(0xa8).readS32(),rh.add(0xac).readS32());}
        catch(error){if(hud)stats.hud_unsupported++;else if(isCounter)stats.unsupported_counter++;else stats.unsupported_string++;return null;}
        if(isString&&stats.text_units+model.text.length>4096){stats.text_budget_dropped++;return null;}
        if(!hud&&!WorldVisualCore.interested({...model,layer,hotspot_x:p.add(0x58).readS32(),hotspot_y:p.add(0x5c).readS32()},focus,maxLayer))return null;
        const appearance=style(p);stats.interested++;
        if(hud){if(isCounter)stats.hud_counters++;else stats.hud_strings++;}
        else if(isCounter)stats.counters++;else{stats.strings++;stats.text_units+=model.text.length;}
        return {id,oi,hfii,...model,...appearance};
      }
      const visual=pose(p);
      if(visual.animation<0||visual.direction<0||visual.frame<0||visual.direction>31||
          !Number.isFinite(visual.angle)||Math.abs(visual.angle)>36000||
          !Number.isFinite(visual.scale_x)||!Number.isFinite(visual.scale_y)||
          Math.min(Math.abs(visual.scale_x),Math.abs(visual.scale_y))<0.001||
          Math.max(Math.abs(visual.scale_x),Math.abs(visual.scale_y))>64){stats.unsupported_animation++;return null;}
      if(!hud&&!WorldVisualCore.interested({...visual,layer,hotspot_x:p.add(0x58).readS32(),hotspot_y:p.add(0x5c).readS32(),
          width:Math.ceil(p.add(0x60).readS32()*Math.abs(visual.scale_x)),
          height:Math.ceil(p.add(0x64).readS32()*Math.abs(visual.scale_y))},focus,maxLayer))return null;
      const appearance=style(p);if(appearance.effect_param===null)stats.shader_models++;
      stats.interested++;return {id,oi,hfii,...visual,...appearance};
    }
    function stats(){return {eligible:0,visible:0,interested:0,unsupported_template:0,unsupported_animation:0,shader_models:0,
      counters:0,unsupported_counter:0,strings:0,unsupported_string:0,text_units:0,text_budget_dropped:0,
      hud_eligible:0,hud_visible:0,hud_unsupported_template:0,hud_unsupported:0,hud_counters:0,hud_strings:0};}
    return {pose,style,capture(tick,focus){
      if(!current())throw new Error('world event sampling context changed');
      const table=rh.add(0x1278).readPointer();
      for(const [slot,r] of pending){
        if(r.started===null)r.started=tick;
        const live=table.add(slot*8).readPointer().equals(r.p)&&signature(r.p)===r.signature;
        const model=live?readModel(r.p,r.id,focus,stats()):null;
        // Newly created animations may need one update before their direction
        // and image become valid. Do not discard them on that first frame.
        if(!model&&!r.seen&&live&&tick-r.started<6)continue;
        if(model)r.seen=true;
        if(!short.observe(r.id,model,tick)){pending.delete(slot);short.forget(r.id);}
      }
      eventCaptures++;lastEventTick=tick;
    },sample(focus){
      if(!current())throw new Error('world sampling context changed');
      const table=rh.add(0x1278).readPointer(),capacity=rh.add(0x40).readU32(),alive=new Set(),entities=[],hud=[];
      if(capacity>32768)throw new Error('world object capacity exceeds native slot bound');
      const counts=stats();
      for(let slot=0;slot<capacity;slot++){
        const p=table.add(slot*8).readPointer();if(p.isNull())continue;alive.add(slot);
        const id=ids.observe(slot,signature(p)),model=readModel(p,id,focus,counts);if(model)entities.push(model);
        if(hudLayerMax){const row={type:p.add(0x18).readS16(),oi:p.add(0x12).readU16(),layer:p.add(0x84).readU32(),flags:p.add(0x7c).readU16(),oe_flags:p.add(0x78).readU32()};
          if(WorldVisualCore.hudCandidate(row,hudLayerMax)){const hid=hudIds.observe(slot,signature(p)+':hud');const item=readModel(p,hid,focus,counts,true);if(item)hud.push(item);}}
      }
      ids.sweep(alive);hudIds.sweep(alive);
      if(entities.length>WorldVisualCore.MAX_ENTITIES)throw new Error('world presentation interest exceeds 512 models');
      WorldVisualCore.hudBudget(hud);
      snapshots++;lastStats=counts;return {schema:1,entities,hud,transients:short.wire(focus.tick),stats:counts};
    },summary(){return {snapshots,...lastStats,event_captures:eventCaptures,short_effects_dropped:short.dropped};},stop(){hook.detach();}};
  }};
})(globalThis);
