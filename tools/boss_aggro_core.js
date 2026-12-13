/* Host-authoritative co-op Boss aggro / threat state machine.
 *
 * Pure JS (no Frida/DOM/Node dependencies) so it can be verified offline and
 * embedded directly into the Host native adapter.
 *
 * Design goals:
 * - Zero mid-attack target snapping: while a Boss's native attack timer AV[19]
 *   is active (1..999), keep the locked target steady unless that player dies
 *   or leaves the Boss arena.
 * - Sticky minimum lock + hysteresis: prevents frame-by-frame ping-pong when
 *   Host and Client stand at similar distances.
 * - Damage threat + proximity + soft anti-tunneling: actively attacking pulls
 *   aggro, standing close pulls aggro, and prolonged tunneling gradually shifts
 *   weight to the neglected living teammate.
 * - Hard liveness / arena overrides: downed or out-of-arena players lose aggro
 *   immediately (0 tick delay).
 */
(function(root){
 'use strict';
 const DEFAULTS={
  minLockTicks:180,
  burstLockTicks:90,
  softHoldTicks:360,
  maxAttackLockTicks:300,
  threatDecay:0.994,
  switchRatio:1.18,
  burstRatio:2.2,
  switchRetain:0.65,
  arenaPad:240,
  maxThreat:5000,
  maxSingleHitThreat:2000,
 };
 function finitePos(p){return !!(p&&Number.isFinite(p.x)&&Number.isFinite(p.y));}
 function inArena(p,arena,pad){
  if(!finitePos(p))return false;
  if(!arena)return true;
  return p.x>=arena.min_x-pad&&p.x<=arena.max_x+pad&&p.y>=arena.min_y-pad&&p.y<=arena.max_y+pad;
 }
 function dist(a,b){
  if(!finitePos(a)||!finitePos(b))return 1e9;
  const dx=a.x-b.x,dy=a.y-b.y;
  return Math.sqrt(dx*dx+dy*dy);
 }
 function proximityScore(boss,player){
  return 280/(1+dist(boss,player)/140);
 }
 function create(options={}){
  const cfg={...DEFAULTS,...options};
  const states=new Map();
  let lastDecision=null;
  function ensureState(id,initialTarget){
   let st=states.get(id);
   if(!st){
    st={
     target:initialTarget==='client'?'client':'host',
     lockTicks:cfg.minLockTicks,
     holdTicks:0,
     threat:{host:0,client:0},
     switches:0,
     lastSwitchReason:'initial',
    };
    states.set(id,st);
   }
   return st;
  }
  function recordDamage(bossId,actorRole,damage){
   if(typeof bossId!=='string'||!bossId)return;
   if(actorRole!=='host'&&actorRole!=='client')return;
   if(!Number.isFinite(damage)||damage<=0)return;
   const st=ensureState(bossId,actorRole);
   const add=Math.min(cfg.maxSingleHitThreat,damage);
   st.threat[actorRole]=Math.min(cfg.maxThreat,st.threat[actorRole]+add);
  }
  function switchTarget(st,nextTarget,reason){
   const prev=st.target;
   if(nextTarget!==prev){
    st.threat[prev]*=cfg.switchRetain;
    st.target=nextTarget;
    st.lockTicks=cfg.minLockTicks;
    st.holdTicks=0;
    st.switches++;
   }
   st.lastSwitchReason=reason;
  }
  function step(bossInfo,hostState,clientState){
   if(!bossInfo||typeof bossInfo.id!=='string'||!bossInfo.id||!(bossInfo.hp>0)){
    lastDecision={mode:0,target:null,boss_id:null,reason:'no_active_boss'};
    return lastDecision;
   }
   const hostAlive=!!(hostState&&hostState.alive);
   const clientAlive=!!(clientState&&clientState.same_resource&&clientState.alive);
   const hostIn=hostAlive&&inArena(hostState,bossInfo.arena,cfg.arenaPad);
   const clientIn=clientAlive&&inArena(clientState,bossInfo.arena,cfg.arenaPad);
   let st=states.get(bossInfo.id);
   if(!st){
    let initial='host';
    if(!clientAlive)initial='host';
    else if(!hostAlive)initial='client';
    else if(clientIn&&!hostIn)initial='client';
    else if(hostIn&&!clientIn)initial='host';
    else initial=dist(bossInfo,clientState)<dist(bossInfo,hostState)?'client':'host';
    st=ensureState(bossInfo.id,initial);
   }
   st.threat.host*=cfg.threatDecay;
   st.threat.client*=cfg.threatDecay;
   if(st.threat.host<0.01)st.threat.host=0;
   if(st.threat.client<0.01)st.threat.client=0;

   const inAttack=!!bossInfo.in_attack;
   if(!clientAlive){
    switchTarget(st,'host','client_unavailable');
   }else if(!hostAlive){
    switchTarget(st,'client','host_down');
   }else if(hostIn&&!clientIn){
    switchTarget(st,'host','client_outside_arena');
   }else if(clientIn&&!hostIn){
    switchTarget(st,'client','host_outside_arena');
   }else{
    st.holdTicks++;
    if(st.lockTicks>0)st.lockTicks--;
    const cur=st.target,other=cur==='host'?'client':'host';
    const curPlayer=cur==='host'?hostState:clientState;
    const otherPlayer=other==='host'?hostState:clientState;
    const over=Math.max(0,st.holdTicks-cfg.softHoldTicks);
    const fatigue=over>0?Math.max(0.45,1-over/480):1;
    const neglectBonus=over>0?Math.min(240,over*0.5):0;
    const curScore=(st.threat[cur]+proximityScore(bossInfo,curPlayer))*fatigue;
    const otherScore=st.threat[other]+proximityScore(bossInfo,otherPlayer)+neglectBonus;
    const attackLocked=inAttack&&st.holdTicks<cfg.maxAttackLockTicks;
    if(!attackLocked){
     if(st.lockTicks===0&&otherScore>curScore*cfg.switchRatio){
      switchTarget(st,other,'aggro_switch');
     }else if(st.lockTicks<=cfg.minLockTicks-cfg.burstLockTicks&&st.threat[other]>0&&otherScore>Math.max(220,curScore*cfg.burstRatio)){
      switchTarget(st,other,'burst_threat');
     }
    }
   }
   lastDecision={
    mode:st.target==='client'?2:1,
    target:st.target,
    boss_id:bossInfo.boss_id||bossInfo.id,
    lock_ticks:st.lockTicks,
    hold_ticks:st.holdTicks,
    in_attack:inAttack,
    reason:st.lastSwitchReason,
    threat:{host:Math.round(st.threat.host),client:Math.round(st.threat.client)},
    switches:st.switches,
   };
   return lastDecision;
  }
  function prune(activeIds){
   const keep=activeIds instanceof Set?activeIds:new Set(activeIds||[]);
   for(const id of [...states.keys()])if(!keep.has(id))states.delete(id);
   if(!keep.size)lastDecision=null;
  }
  function reset(){states.clear();lastDecision=null;}
  function summary(){
   return {tracked:states.size,active:lastDecision?{...lastDecision,threat:lastDecision.threat?{...lastDecision.threat}:undefined}:null};
  }
  return {recordDamage,step,prune,reset,summary};
 }
 const api={create,DEFAULTS};
 root.BossAggroCore=api;
 if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
