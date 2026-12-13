/* Validate portable player/world presentation; no process pointers or game calls. */
(function(root){
  'use strict';
  const counterCore=typeof module!=='undefined'&&module.exports?require('./counter_visual_core.js'):root.CounterVisualCore;
  const stringCore=typeof module!=='undefined'&&module.exports?require('./string_visual_core.js'):root.StringVisualCore;
  const characterCore=typeof module!=='undefined'&&module.exports?require('./character_view_core.js'):root.CharacterViewCore;
  function modelType(e){return e.kind==='counter'?7:e.kind==='string'?3:2;}
  function worldPose(p,width,height){
    if(p.kind==='counter')return counterCore.validate(p,width,height);
    if(p.kind==='string')return stringCore.validate(p,width,height);
    if(p.kind!==undefined&&p.kind!=='active')throw new Error('unsupported world presentation kind');
    return pose(p,width,height,true);
  }
  function pose(p,width,height,world=false){
    if(!p||typeof p!=='object')throw new Error('missing authoritative visual');
    for(const k of ['x','y','animation','direction','frame'])
      if(!Number.isInteger(p[k]))throw new Error('non-integer visual field '+k);
    const margin=world?8192:480;
    if(p.x < -margin||p.x>width+margin||p.y < -(world?8192:300)||p.y>height+(world?8192:300)||p.animation<0||p.animation>65534||
      p.direction<0||p.direction>31||p.frame<0||p.frame>65534||!Number.isFinite(p.angle)||Math.abs(p.angle)>36000)
      throw new Error('visual exceeds native replica bounds');
    for(const k of ['scale_x','scale_y'])if(!Number.isFinite(p[k])||Math.abs(p[k])<0.001||Math.abs(p[k])>(world?64:4))
      throw new Error('invalid authoritative visual scale');
    return Object.fromEntries(['x','y','animation','direction','frame','scale_x','scale_y','angle'].map(k=>[k,p[k]]));
  }
  function style(p,maxLayer){
    for(const k of ['layer','z','effect'])if(!Number.isInteger(p[k]))throw new Error('invalid visual style '+k);
    if(p.layer<0||p.layer>maxLayer||p.z<0||p.z>0x7fffffff||p.effect<0||p.effect>0xffffffff)
      throw new Error('style exceeds native bounds');
    if((p.effect&0xfff)===13){if(p.effect_param!==null)throw new Error('shader pointer is not portable');}
    else if(!Number.isInteger(p.effect_param)||p.effect_param<0||p.effect_param>0xffffffff)
      throw new Error('invalid portable effect parameter');
    return {layer:p.layer,z:p.z,effect:p.effect,effect_param:p.effect_param};
  }
  class Buffer{
    constructor({width,height,dat_sha256,world_templates,body,frame_resource=9}){
      this.width=width;this.height=height;this.dat=dat_sha256;this.frames=[];this.revision=-1;
      this.templates=world_templates?new Map(world_templates.map(t=>[t.hfii,t.oi])):null;
      this.templateTypes=world_templates?new Map(world_templates.map(t=>[t.hfii,t.type===undefined?2:t.type])):null;
      this.maxLayer=body?body.layer:31;
      this.transients=new Map();
      if(!Number.isInteger(frame_resource)||frame_resource<9||frame_resource>14)throw new Error('invalid gameplay resource');
      this.resource=frame_resource;
    }
    accept(packet,now){
      if(!packet||!Number.isSafeInteger(packet.revision)||packet.revision<0)throw new Error('invalid state revision');
      if(packet.revision<=this.revision)return false;
      const d=packet.data;
      if(!d||d.frame_resource!==this.resource||d.dat!==this.dat||!Number.isSafeInteger(d.tick)||d.tick<0)
        throw new Error('incompatible authoritative frame or clock');
      if(this.frames.length&&d.tick<=this.frames[this.frames.length-1].tick)throw new Error('host simulation clock went backwards');
      const entry={tick:d.tick,received:now,poses:{p1:pose(d.visuals.p1,this.width,this.height),p2:pose(d.visuals.p2,this.width,this.height)}};
      for(const id of ['p1','p2'])if(this.templates||d.visuals[id].layer!==undefined)
        Object.assign(entry.poses[id],style(d.visuals[id],this.maxLayer));
      if(!d.p2_vitals||!Number.isInteger(d.p2_vitals.hp)||!Number.isInteger(d.p2_vitals.max_hp)||
        d.p2_vitals.hp<0||d.p2_vitals.max_hp<1||d.p2_vitals.max_hp>10000000||d.p2_vitals.hp>d.p2_vitals.max_hp||
        typeof d.p2_vitals.dead!=='boolean'||d.p2_vitals.dead!==(d.p2_vitals.hp===0))
        throw new Error('invalid authoritative player health');
      entry.vitals={hp:d.p2_vitals.hp,max_hp:d.p2_vitals.max_hp,dead:d.p2_vitals.dead};
      entry.character=d.p2_character?characterCore.validate(d.p2_character,entry.vitals):null;
      if(d.p2_vitals.recovery!==undefined){
        const r=d.p2_vitals.recovery;
        if(!r||!['revive_progress','revive_required','invulnerable_ticks','revives'].every(k=>Number.isSafeInteger(r[k])&&r[k]>=0)||
            r.revive_required<1||r.revive_required>600||r.revive_progress>r.revive_required||r.invulnerable_ticks>120)
          throw new Error('invalid authoritative recovery state');
        entry.vitals.recovery=Object.fromEntries(['revive_progress','revive_required','invulnerable_ticks','revives'].map(k=>[k,r[k]]));
      }
      if(this.templates&&!d.world)throw new Error('missing authoritative world presentation');
      entry.world=[];entry.hud=[];
      if(d.world&&d.world.hud!==undefined){
        if(!Array.isArray(d.world.hud)||d.world.hud.length>64)throw new Error('invalid HUD presentation envelope');
        const seenHud=new Set();
        for(const e of d.world.hud){
          if(!Number.isSafeInteger(e.id)||e.id<1||seenHud.has(e.id)||!Number.isInteger(e.oi)||e.oi<0||e.oi>=0x8000||
              !Number.isInteger(e.hfii)||e.hfii<0||e.hfii>=0xffff||(this.templates&&this.templates.get(e.hfii)!==e.oi)||
              (this.templateTypes&&this.templateTypes.get(e.hfii)!==modelType(e)))
            throw new Error('invalid or duplicate HUD identity/template');
          if(!Number.isInteger(e.layer)||e.layer<7||e.layer>31)throw new Error('HUD model is outside the HUD layer range');
          seenHud.add(e.id);entry.hud.push({id:e.id,oi:e.oi,hfii:e.hfii,...worldPose(e,this.width,this.height),...style(e,31)});
        }
      }
      let short=new Map(this.transients);
      if(d.world){
        if(d.world.schema!==1||!Array.isArray(d.world.entities)||d.world.entities.length>512)
          throw new Error('invalid world presentation envelope');
        const seen=new Set(),previous=new Map((this.frames.length?this.frames[this.frames.length-1].world:[]).map(e=>[e.id,e]));
        for(const e of d.world.entities){
          if(!Number.isSafeInteger(e.id)||e.id<1||seen.has(e.id)||!Number.isInteger(e.oi)||e.oi<0||e.oi>=0x8000||
              !Number.isInteger(e.hfii)||e.hfii<0||e.hfii>=0xffff||(this.templates&&this.templates.get(e.hfii)!==e.oi)||
              (this.templateTypes&&this.templateTypes.get(e.hfii)!==modelType(e)))
            throw new Error('invalid or duplicate world identity/template');
          const prior=previous.get(e.id);
          if(prior&&(prior.oi!==e.oi||prior.hfii!==e.hfii||modelType(prior)!==modelType(e)))
            throw new Error('live world identity changed template or renderer');
          seen.add(e.id);entry.world.push({id:e.id,oi:e.oi,hfii:e.hfii,...worldPose(e,this.width,this.height),...style(e,this.maxLayer)});
        }
        const events=d.world.transients===undefined?[]:d.world.transients,seenEvents=new Set();
        if(!Array.isArray(events)||events.length>128)throw new Error('invalid short effect history');
        for(const e of events){
          if(!Number.isSafeInteger(e.id)||e.id<1||!Number.isInteger(e.oi)||e.oi<0||e.oi>=0x8000||
              !Number.isInteger(e.hfii)||e.hfii<0||e.hfii>=0xffff||(this.templates&&this.templates.get(e.hfii)!==e.oi)||
              (this.templateTypes&&this.templateTypes.get(e.hfii)!==modelType(e))||
              !Number.isSafeInteger(e.born)||!Number.isSafeInteger(e.died)||e.born<0||e.died<=e.born||
              e.died-e.born>=6||e.died>d.tick||d.tick-e.died>60)
            throw new Error('invalid short effect identity or time range');
          const key=e.id+':'+e.born,prior=short.get(key)||previous.get(e.id);
          if(seenEvents.has(key)||(prior&&(prior.oi!==e.oi||prior.hfii!==e.hfii||modelType(prior)!==modelType(e)||
              (prior.died!==undefined&&prior.died!==e.died))))throw new Error('conflicting short effect history');
          seenEvents.add(key);short.set(key,{id:e.id,oi:e.oi,hfii:e.hfii,born:e.born,died:e.died,
            ...worldPose(e,this.width,this.height),...style(e,this.maxLayer)});
        }
      }
      for(const [key,e] of short)if(d.tick-e.died>60)short.delete(key);
      while(short.size>256)short.delete(short.keys().next().value);
      this.transients=short;
      this.frames.push(entry);if(this.frames.length>2)this.frames.shift();this.revision=packet.revision;return true;
    }
    render(now){
      if(!this.frames.length)return null;
      const latest=this.frames[this.frames.length-1],earlier=this.frames[0];
      const target=Math.min(latest.tick,latest.tick-6+Math.max(0,now-latest.received)*0.06);
      const t=latest.tick===earlier.tick?1:Math.max(0,Math.min(1,(target-earlier.tick)/(latest.tick-earlier.tick)));
      const poses={};
      for(const id of ['p1','p2']){
        const a=earlier.poses[id],b=latest.poses[id];poses[id]={...b,
          x:Math.round(a.x+(b.x-a.x)*t),y:Math.round(a.y+(b.y-a.y)*t)};
      }
      const prior=new Map(earlier.world.map(e=>[e.id,e]));
      const world=latest.world.map(b=>{
        const a=prior.get(b.id);return a?{...b,x:Math.round(a.x+(b.x-a.x)*t),y:Math.round(a.y+(b.y-a.y)*t)}:{...b};
      });
      const drawn=new Set(world.map(e=>e.id));
      for(const e of this.transients.values())if(e.born<=target&&target<e.died&&!drawn.has(e.id)){
        world.push({...e});drawn.add(e.id);
      }
      return {poses,world,hud:latest.hud,vitals:latest.vitals,character:latest.character,host_tick:latest.tick,stale:now-latest.received>500};
    }
  }
  const api={pose,style,Buffer};root.ReplicaCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
