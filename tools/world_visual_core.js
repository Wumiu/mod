/* Portable native Active-object presentation. No gameplay or process pointers. */
(function(root){
  'use strict';
  const MAX_ENTITIES=512,EXCLUDED=new Set([8,122,490,629,748,893,937]);
  const HUD_MIN_LAYER=7,MAX_HUD=64,HUD_EXCLUDED=new Set([718]);
  function candidate({type,oi,layer,flags,oe_flags},maxLayer){
    return (type===2||type===3||type===7)&&!EXCLUDED.has(oi)&&layer>=0&&layer<=maxLayer&&!(flags&1)&&!(oe_flags&0x800);
  }
  /* HUD/Boss objects live above the world layer. They are a separate channel:
   * no interest culling and no world-layer bound, but a small bounded model set.
   * OI718 is the local player HP gauge and must not be mirrored from the host. */
  function hudCandidate({type,oi,layer,flags,oe_flags},hudLayerMax){
    return Number.isInteger(hudLayerMax)&&hudLayerMax>=HUD_MIN_LAYER&&hudLayerMax<=31&&
      (type===2||type===3||type===7)&&!EXCLUDED.has(oi)&&!HUD_EXCLUDED.has(oi)&&
      layer>=HUD_MIN_LAYER&&layer<=hudLayerMax&&!(flags&1)&&!(oe_flags&0x800);
  }
  function hudBudget(models){
    if(!Array.isArray(models)||models.length>MAX_HUD)throw new Error('HUD presentation exceeds its bound');
    return models;
  }
  function interested(model,focus,worldLayer){
    if(model.layer<worldLayer)return true;
    const left=model.x-model.hotspot_x,top=model.y-model.hotspot_y;
    return left<=focus.x+960&&left+model.width>=focus.x-960&&top<=focus.y+704&&top+model.height>=focus.y-704;
  }
  class Ids{
    constructor(){this.next=1;this.slots=new Map();}
    observe(slot,signature,fresh=false){
      let r=this.slots.get(slot);
      if(fresh||!r||r.signature!==signature){r={id:this.next++,signature};this.slots.set(slot,r);}
      if(!Number.isSafeInteger(this.next))throw new Error('presentation identity exhausted');return r.id;
    }
    sweep(alive){for(const key of this.slots.keys())if(!alive.has(key))this.slots.delete(key);}
  }
  class ShortLived{
    constructor(){this.active=new Map();this.recent=new Map();this.dropped=0;}
    observe(id,model,tick){
      const prior=this.active.get(id);
      if(model){
        if(prior){prior.model=model;return tick-prior.born<6;}
        this.active.set(id,{model,born:tick});return true;
      }
      if(prior){
        this.active.delete(id);
        if(tick>prior.born&&tick-prior.born<6){
          this.recent.set(id+':'+prior.born,{...prior.model,born:prior.born,died:tick});
          while(this.recent.size>128){this.recent.delete(this.recent.keys().next().value);this.dropped++;}
        }
      }
      return false;
    }
    forget(id){this.active.delete(id);}
    wire(tick){
      for(const [key,e] of this.recent)if(tick-e.died>60)this.recent.delete(key);
      return [...this.recent.values()].map(e=>({...e}));
    }
  }
  const api={MAX_ENTITIES,MAX_HUD,HUD_MIN_LAYER,candidate,hudCandidate,hudBudget,interested,Ids,ShortLived};root.WorldVisualCore=api;
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
