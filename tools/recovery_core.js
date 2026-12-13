/* Cooperative recovery uses simulation ticks, never packet count or wall time.
 * Three uninterrupted seconds beside a living, stationary teammate restore
 * one quarter HP. A verified nearby statue rest restores full HP instead.
 */
(function(root){
  'use strict';
  class Recovery{
    constructor(required=180){
      if(!Number.isInteger(required)||required<1||required>600)throw new Error('invalid recovery duration');
      this.required=required;this.progress=0;this.until=0;this.lastTick=-1;this.helper=null;this.anchor=null;this.revives=0;
    }
    hit(tick){this.clock(tick);this.progress=0;this.helper=null;this.anchor=null;}
    clock(tick){if(!Number.isSafeInteger(tick)||tick<0)throw new Error('invalid recovery clock');}
    canTakeDamage(tick){this.clock(tick);return tick>=this.until;}
    step(tick,dead,patient,helper){
      this.clock(tick);
      if(tick<=this.lastTick)throw new Error('recovery simulation did not advance');
      if(typeof dead!=='boolean'||![patient,helper].every(p=>p&&Number.isFinite(p.x)&&Number.isFinite(p.y))||
          !Number.isInteger(helper.hp))throw new Error('invalid recovery participants');
      const continuous=this.lastTick<0||tick===this.lastTick+1;this.lastTick=tick;
      const still=this.anchor===null||(Math.abs(helper.x-this.anchor.x)<=2&&Math.abs(helper.y-this.anchor.y)<=2);
      const unharmed=this.helper===null||helper.hp>=this.helper.hp;
      const close=Math.abs(patient.x-helper.x)<=80&&Math.abs(patient.y-helper.y)<=64;
      if(dead&&helper.hp>0&&close&&still&&unharmed&&continuous){
        if(this.progress===0)this.anchor={x:helper.x,y:helper.y};this.progress=Math.min(this.required,this.progress+1);
      }else{this.progress=0;this.anchor=null;}
      this.helper={...helper};return this.progress>=this.required;
    }
    restored(tick,maximum,full=false){
      this.clock(tick);if(!Number.isInteger(maximum)||maximum<1||maximum>10000000)throw new Error('invalid recovery maximum');
      this.progress=0;this.helper=null;this.anchor=null;this.until=tick+120;this.revives++;
      return full?maximum:Math.max(1,Math.ceil(maximum/4));
    }
    snapshot(tick){this.clock(tick);return {revive_progress:this.progress,revive_required:this.required,
      invulnerable_ticks:Math.max(0,this.until-tick),revives:this.revives};}
  }
  const api={Recovery};root.RecoveryCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
