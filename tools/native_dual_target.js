/* Host-side two-player enemy targeting candidate.
 *
 * Creates a private second player body and the OI748 coordinate proxy at the
 * peer's pose, then starts the audited NativeEnemyTargeting gate. Enemy AI
 * coordinate reads are rerouted to the peer; no player HP, damage or input is
 * copied. Cleanup returns the gate and both private objects.
 */
(function(root){
  'use strict';
  root.NativeDualTarget={create({game,rh,frame,program,config,inTable,spawnTemplate,position,hide,owned,originalLives=null}){
    if(CONFIG.role!=='host')return null;
    if(!config||!Array.isArray(config.groups)||!config.groups.length)throw new Error('dual-target config missing');
    if(!CONFIG.body||!Number.isInteger(CONFIG.body.hfii))throw new Error('dual-target needs the original body template');
    if(!CONFIG.proxy_template||CONFIG.proxy_template.oi!==748)throw new Error('dual-target needs the OI748 proxy template');
    const gateConfig={...config,combat:{program},bank:rh.add(0x58).readPointer().toUInt32()};
    const targeting=NativeEnemyTargeting.create({game,rh,frame,config:gateConfig,inTable});
    const privateLives=Memory.alloc(8);
    let body=null,proxy=null,started=false,paused=false,updates=0,last=null;
    function ensureVisual(visual){
      if(!visual||!inTable(visual))throw new Error('dual-target peer visual unavailable');
      return visual;
    }
    function updateLives(hp){
      // The 8-byte buffer is only the enemy gate's stand-in. Slot 0 copies the
      // pinned original host lives; slot 4 stores the peer. Neither slot is a
      // player-down sample, and the original lives pointer is never replaced.
      if(!Number.isFinite(hp)||hp>10000000)throw new Error('dual-target peer HP invalid');
      const lives=originalLives?originalLives():rh.add(0x18).readPointer().add(0x258).readPointer();
      if(lives.toUInt32()===privateLives.toUInt32())throw new Error('player lives pointer left the original object');
      privateLives.writeS32(lives.readS32());
      privateLives.add(4).writeS32(~Math.max(0,Math.floor(hp)));
    }
    function validPose(pose){return pose&&['body_x','body_y','proxy_x','proxy_y'].every(k=>Number.isInteger(pose[k]));}
    function start(pose,visual,hp){
      if(started){if(paused){targeting.start(body,visual,proxy,privateLives);paused=false;}return true;}
      if(!validPose(pose))throw new Error('dual-target peer pose invalid');
      ensureVisual(visual);
      if(body||proxy)throw new Error('dual-target private objects leaked before start');
      body=spawnTemplate({oi:122,hfii:CONFIG.body.hfii,layer:CONFIG.body.layer},pose.body_x,pose.body_y);
      proxy=spawnTemplate(CONFIG.proxy_template,pose.proxy_x,pose.proxy_y);
      hide(body.p);hide(proxy.p);
      updateLives(hp);targeting.start(body,visual,proxy,privateLives);
      started=true;last={...pose};updates++;
      return true;
    }
    function step(pose,visual,hp){
      if(!started)return start(pose,visual,hp);
      if(paused){targeting.start(body,visual,proxy,privateLives);paused=false;}
      if(!validPose(pose))throw new Error('dual-target peer pose invalid');
      ensureVisual(visual);
      if(!inTable(body)||!inTable(proxy))throw new Error('dual-target private proxy identity changed');
      position(body.p,pose.body_x,pose.body_y);position(proxy.p,pose.proxy_x,pose.proxy_y);updateLives(hp);
      last={...pose};updates++;
      return true;
    }
    function pause(){
      if(!started||paused)return false;targeting.disable();paused=true;return true;
    }
    function setBossTarget(mode=0,mainOi=0,visualOi=0,hpOi=0){
      if(targeting&&typeof targeting.setBossTarget==='function')targeting.setBossTarget(mode,mainOi,visualOi,hpOi);
    }
    function stop(){
      if(targeting)targeting.stop();
      started=false;paused=false;
      for(const record of [body,proxy])if(record&&inTable(record)&&!record.queued){hide(record.p);}
      body=null;proxy=null;
    }
    return {start,step,setBossTarget,stop,pause,started:()=>started,
      summary(){return {started,paused,updates,groups:config.groups.length,last,
        gate:targeting?targeting.summary():null,private_objects:[body&&body.num,proxy&&proxy.num].filter(n=>n!==null&&n!==undefined)}}};
  }};
})(globalThis);
