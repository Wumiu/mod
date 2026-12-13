/* Story/save guard for native .sav persistence.
 *
 * Guest mode (syncMode === 'guest', client):
 *   - Snapshots client's pre-coop story globals on attach.
 *   - Hooks native Start-loop (0x40ab0) on save loops (リストセーブ / セーブ),
 *     temporarily reverting host-mirrored switches and story globals during the
 *     synchronous save loop, then re-applying live co-op state on return.
 *   - Restores client's pre-coop story globals on cleanup/disconnect.
 *
 * Shared campaign mode (syncMode === 'shared'):
 *   - Host captures audited story/Boss globals into world facts packets.
 *   - Client writes them into RAM (respecting active encounter locks and the
 *     Boss skill dialogue guard) and never reverts switches/globals on save
 *     or cleanup, so statue saves persist shared progression natively.
 *
 * Unified Co-op mode (syncMode === 'coop'):
 *   - World progress follows Host live in RAM (same story/Boss/lever mirroring
 *     as shared mode, respecting encounter locks & Boss dialogue guards).
 *   - Client saves ONLY Client's own game save: hooks 0x40ab0 on Client to
 *     suspend Host switches & revert story globals during save, restores them
 *     on return, emits `client_game_saved`, and restores originals on cleanup.
 *   - Host saves BOTH Host's own game save AND Co-op Slot: hooks 0x40ab0 on
 *     Host (read-only, never alters Host's save), and emits `host_game_saved`
 *     via `poll()` on the next frame tick after DataGrid/Cypher flush `.sav`. */
(function(root){
  'use strict';
  const MOVEMENT_ABILITY_AVS=[0,3,4,5,6,7,9,11,13,15,19,20,21,32,33,34,35];
  const MOVEMENT_ABILITY_AV_SET=new Set(MOVEMENT_ABILITY_AVS);
  const MOVEMENT_GLOBALS=[929,1450];
  const MOVEMENT_GLOBAL_SET=new Set(MOVEMENT_GLOBALS);
  const ABILITY_GLOBAL_BASE=799; // 1-based 800+k == 0-based 799+k (G226 技データ読み込み)

  // DAT-verified intermediate cutscene-step & active-arena value ranges that
  // must never cross the wire raw (syncing mid-cutscene steps freezes Client via
  // シーン開始 / G13348 input locks or triggers premature mini-boss rewards).
  const CUTSCENE_BLOCKED_RANGES=new Map([
    [509,[[5,7]]],
    [512,[[1,7]]],
    [526,[[1,4],[6,10]]],
    [532,[[1,6],[8,49]]],
    [536,[[1,9]]],
    [540,[[1,1]]],
    [570,[[1,1]]],
    [571,[[1,1]]],
    [572,[[1,1]]],
    [576,[[1,1]]],
    [577,[[1,1]]],
    [578,[[1,1]]],
    [579,[[1,1]]],
    [580,[[1,1]]],
    [599,[[-2,4]]]
  ]);
  const LOCAL_CUTSCENE_PROTECTED=new Set([499,500,504,509,512,519,526,532,535,536,540,599]);

  function isBlockedCutsceneStep(idx,val){
    const ranges=CUTSCENE_BLOCKED_RANGES.get(idx);
    if(!ranges)return false;
    for(let i=0;i<ranges.length;i++){
      if(val>=ranges[i][0]&&val<=ranges[i][1])return true;
    }
    return false;
  }

  root.NativeSaveGuard={create(e){
    const {game,program,current,profile,role,syncMode,globalOwner,switchFacts,resource,epoch,emit,abilityBank,valid}=e;
    if(!profile||profile.schema!=='bloodroot.save_guard.v1'||profile.resource!==resource)
      throw new Error('invalid save guard profile');
    if(syncMode!=='guest'&&syncMode!=='shared'&&syncMode!=='coop')
      throw new Error('invalid sync mode: '+String(syncMode));
    if(role!=='host'&&role!=='client')
      throw new Error('invalid save guard role: '+String(role));
    if(!Number.isInteger(profile.entry)||profile.entry<=0)
      throw new Error('invalid save guard entry RVA');
    if(!Array.isArray(profile.save_loop_offsets)||profile.save_loop_offsets.some(o=>!Number.isSafeInteger(o)||o<0))
      throw new Error('invalid save guard loop offsets');
    const storyGlobals=profile.story_globals;
    if(!Array.isArray(storyGlobals)||storyGlobals.length>64||storyGlobals.some((idx,i)=>
        !Number.isInteger(idx)||idx<0||idx>8191||(i>0&&idx<=storyGlobals[i-1])))
      throw new Error('invalid save guard story globals');
    const storySet=new Set(storyGlobals);
    const saveOffsets=new Set(profile.save_loop_offsets);
    const base=(globalOwner&&typeof globalOwner==='object'&&typeof globalOwner.add==='function')?globalOwner:ptr(globalOwner);

    let closed=false,hook=null,savesGuarded=0,hostSavesObserved=0,globalWrites=0,pendingHostSave=null;
    const originalGlobals=new Map();
    const initialHostStory=new Map();
    const borrowedAv=new Map();
    const borrowedGlobals=new Map();
    const sharedWorld=syncMode==='shared'||syncMode==='coop';
    const protectClientSave=(syncMode==='guest'||syncMode==='coop')&&role==='client';
    const watchHostSave=syncMode==='coop'&&role==='host';
    const allowMovementBorrow=syncMode==='coop';

    function abilityArray(){
      if(!abilityBank||!abilityBank.addr)return null;
      try{
        const p=(typeof abilityBank.addr==='object'&&typeof abilityBank.addr.add==='function')?abilityBank.addr:ptr(abilityBank.addr);
        if(valid&&!valid(p,abilityBank))return null;
        const offset=p.add(0x80).readU32(),size=p.add(4).readU32();
        if(offset<0x88||offset+0x6c>size)return null;
        const v=p.add(offset),count=v.add(4).readU32(),array=v.readPointer();
        if(count<1||count>4096||array.isNull())return null;
        return {count,array};
      }catch(error){return null;}
    }
    function readAbilityAv(k){
      const arr=abilityArray();
      if(!arr||!Number.isInteger(k)||k<0||k>=arr.count)return undefined;
      const cell=arr.array.add(k*16);
      if(cell.readU32()!==0)return undefined;
      const val=cell.add(8).readS32();
      return Number.isSafeInteger(val)?val:undefined;
    }
    function writeAbilityAv(k,value){
      const arr=abilityArray();
      if(!arr||!Number.isInteger(k)||k<0||k>=arr.count)return false;
      const cell=arr.array.add(k*16);
      if(cell.readU32()!==0)return false;
      cell.writeU32(0);cell.add(8).writeS32(value);return true;
    }
    function revertBorrowedMovement(clearMaps){
      if(!borrowedAv.size&&!borrowedGlobals.size)return 0;
      let count=0;
      try{
        const store=owner();
        for(const [k,rec]of borrowedAv){
          if(rec.origAv!==undefined&&writeAbilityAv(k,rec.origAv))count++;
          if(store&&rec.origG!==undefined&&writeInt(store,ABILITY_GLOBAL_BASE+k,rec.origG))count++;
        }
        if(store){
          for(const [idx,rec]of borrowedGlobals){
            if(writeInt(store,idx,rec.orig))count++;
          }
        }
      }catch(error){}
      if(clearMaps){borrowedAv.clear();borrowedGlobals.clear();}
      return count;
    }
    function reapplyBorrowedMovement(){
      if(!borrowedAv.size&&!borrowedGlobals.size)return 0;
      let count=0;
      try{
        const store=owner();
        for(const [k,rec]of borrowedAv){
          if(rec.origAv!==undefined&&writeAbilityAv(k,rec.val))count++;
          if(store&&rec.origG!==undefined&&writeInt(store,ABILITY_GLOBAL_BASE+k,rec.val))count++;
        }
        if(store){
          for(const [idx,rec]of borrowedGlobals){
            if(writeInt(store,idx,rec.val))count++;
          }
        }
      }catch(error){}
      return count;
    }

    function owner(){
      const count=base.add(0x264).readU32(),array=base.add(0x268).readPointer();
      if(count<1||count>8192||array.isNull())return null;
      return {count,array};
    }
    function readInt(store,index){
      if(!store||!Number.isInteger(index)||index<0||index>=store.count)return undefined;
      const cell=store.array.add(index*16);
      if(cell.readU32()!==0)return undefined;
      const value=cell.add(8).readS32();
      return Number.isSafeInteger(value)?value:undefined;
    }
    function writeInt(store,index,value){
      if(!store||!Number.isInteger(index)||index<0||index>=store.count)return false;
      const cell=store.array.add(index*16);
      if(cell.readU32()!==0)return false;
      cell.writeU32(0);cell.add(8).writeS32(value);return true;
    }

    // R9 groups 560/564 unlock the lower lever (G401). G400 must
    // follow the local platform creation and destruction events. An
    // arriving client must not import an old unlock into a new host save.
    const sharedLever=sharedWorld&&resource===9;
    let leverBefore=sharedLever?readInt(owner(),401):undefined,openedHere=false;
    function offerLowerLever(){
      if(!sharedLever||closed)return false;
      const state=readInt(owner(),401);
      if(leverBefore===0&&state===1)openedHere=true;
      if(state===0||state===1)leverBefore=state;
      return state===1&&(role==='host'||openedHere);
    }
    function unlockLowerLever(){
      if(!sharedLever||closed)return false;
      const store=owner();
      if(readInt(store,401)!==0||!writeInt(store,401,1))return false;
      leverBefore=1;
      if(typeof emit==='function')emit({kind:'shared_lower_lever_unlocked',resource,role});
      return true;
    }

    if(protectClientSave){
      try{
        const store=owner();
        if(store){
          for(const idx of storyGlobals){
            const value=readInt(store,idx);
            if(value!==undefined)originalGlobals.set(idx,value);
          }
        }
      }catch(error){}
      hook=Interceptor.attach(game.base.add(profile.entry),{
        onEnter(args){
          this.guarded=false;this.switchesSuspended=false;this.liveGlobals=null;this.offset=null;
          if(closed||!current())return;
          try{
            const offset=args[0].sub(program).toUInt32();
            if(!saveOffsets.has(offset))return;
            this.offset=offset;
            this.guarded=true;
            this.switchesSuspended=switchFacts&&typeof switchFacts.suspendForSave==='function'
              ?switchFacts.suspendForSave()
              :false;
            const store=owner();
            if(store&&originalGlobals.size){
              this.liveGlobals=new Map();
              for(const [idx,origVal]of originalGlobals){
                const liveVal=readInt(store,idx);
                if(liveVal!==undefined){
                  this.liveGlobals.set(idx,liveVal);
                  writeInt(store,idx,origVal);
                }
              }
            }
            this.movementSuspended=revertBorrowedMovement(false)>0;
          }catch(error){
            if(this.movementSuspended){try{reapplyBorrowedMovement();}catch(_){}}
            if(this.switchesSuspended&&switchFacts&&typeof switchFacts.resumeAfterSave==='function'){
              try{switchFacts.resumeAfterSave();}catch(_){}
            }
            this.guarded=false;this.switchesSuspended=false;this.movementSuspended=false;this.liveGlobals=null;
          }
        },
        onLeave(){
          if(!this.guarded)return;
          let restoredCount=0;
          try{
            if(this.liveGlobals&&this.liveGlobals.size){
              const store=owner();
              if(store){
                for(const [idx,liveVal]of this.liveGlobals){
                  if(writeInt(store,idx,liveVal))restoredCount++;
                }
              }
            }
            if(this.movementSuspended)reapplyBorrowedMovement();
            if(this.switchesSuspended&&switchFacts&&typeof switchFacts.resumeAfterSave==='function'){
              switchFacts.resumeAfterSave();
            }
            savesGuarded++;
            if(typeof emit==='function'&&!closed){
              emit({
                kind:syncMode==='coop'?'client_game_saved':'guest_save_protected',
                role,
                resource,
                epoch:typeof epoch==='function'?epoch():epoch,
                offset:this.offset,
                switches_suspended:this.switchesSuspended,
                globals_restored:restoredCount
              });
            }
          }catch(error){}
        }
      });
    }else if(watchHostSave){
      hook=Interceptor.attach(game.base.add(profile.entry),{
        onEnter(args){
          this.observed=false;this.offset=null;
          if(closed||!current())return;
          try{
            const offset=args[0].sub(program).toUInt32();
            if(!saveOffsets.has(offset))return;
            this.observed=true;
            this.offset=offset;
          }catch(error){
            this.observed=false;
          }
        },
        onLeave(){
          if(!this.observed||closed)return;
          // Defer notification by one frame tick so DataGrid write & Cypher
          // encryption in the rest of G770 finish flushing Host's .sav first.
          pendingHostSave={
            offset:this.offset,
            resource,
            epoch:typeof epoch==='function'?epoch():epoch
          };
        }
      });
    }

    function poll(){
      if(closed||!pendingHostSave)return false;
      const saved=pendingHostSave;
      pendingHostSave=null;
      hostSavesObserved++;
      if(typeof emit==='function'){
        emit({
          kind:'host_game_saved',
          role,
          resource:saved.resource,
          epoch:saved.epoch,
          offset:saved.offset
        });
      }
      return true;
    }

    function captureStoryGlobals(){
      if(closed||!sharedWorld||role!=='host')return null;
      const store=owner();
      if(!store)return null;
      const out={};
      let count=0;
      for(const idx of storyGlobals){
        const value=readInt(store,idx);
        if(value!==undefined){
          if(isBlockedCutsceneStep(idx,value))continue;
          out[String(idx)]=value;
          count++;
        }
      }
      return count>0?out:null;
    }

    // DAT-verified post-defeat Boss dialogue / skill-pickup / reward ranges.
    // While client is inside [min, max] (actively talking to a defeated Boss
    // before picking up its skill or reward drop), never let host's faster
    // advance skip client past the spawn condition:
    //   499 (Blood Knight): 499==3 spawns スキル鮮血 (OI 622), then 499=4
    //   504 (Succubus):     504==5 spawns ドロップアイテム (OI 1132, 1451), then 504=6
    //   509 (Rapier):       509==3 spawns drop (1463), 509->8 spawns スキル落下攻撃 (OI 623)
    //   519 (Reaper):       519==4 spawns スキル夢見 (OI 1417), then 519=5
    //   535 (Mage):         535==2 spawns ドロップアイテム (OI 1132, 1494), then 535=3
    // When Host started this co-op session BEFORE `complete` (a fresh kill
    // during this session), even a Client still at 0 (e.g. died right before the
    // killing blow, or hasn't talked to defeated Mage yet) is clamped to
    // `defeatFloor` instead of jumping straight past the skill/item pickup.
    const BOSS_REWARD_DIALOGUE_GUARDS=new Map([
      [499,{min:2,max:3,defeatFloor:2,complete:4}],
      [504,{min:1,max:5,defeatFloor:1,complete:6}],
      [509,{min:1,max:7,defeatFloor:1,complete:8}],
      [519,{min:1,max:4,defeatFloor:1,complete:5}],
      [535,{min:1,max:2,defeatFloor:0,complete:3}]
    ]);

    function applyStoryGlobals(incoming,lockedGlobals,inLocalCutscene){
      if(closed||!sharedWorld||role!=='client'||!incoming||typeof incoming!=='object')return 0;
      const store=owner();
      if(!store)return 0;
      let writes=0;
      for(const idx of storyGlobals){
        if(!storySet.has(idx))continue;
        const key=String(idx);
        if(!Object.prototype.hasOwnProperty.call(incoming,key))continue;
        const rawValue=incoming[key];
        if(!Number.isSafeInteger(rawValue)||rawValue<-2147483648||rawValue>2147483647)continue;
        if(!initialHostStory.has(idx)&&BOSS_REWARD_DIALOGUE_GUARDS.has(idx)){
          initialHostStory.set(idx,rawValue);
        }
        if(lockedGlobals&&typeof lockedGlobals.has==='function'&&lockedGlobals.has(idx))continue;
        if(isBlockedCutsceneStep(idx,rawValue))continue;
        if(inLocalCutscene&&LOCAL_CUTSCENE_PROTECTED.has(idx))continue;
        const cur=readInt(store,idx);
        if(cur===undefined||cur===rawValue)continue;
        let value=rawValue;
        const dialogueGuard=BOSS_REWARD_DIALOGUE_GUARDS.get(idx);
        if(dialogueGuard){
          if(cur>=dialogueGuard.min&&cur<=dialogueGuard.max&&value>cur)continue;
          const hostStartedFresh=initialHostStory.has(idx)&&initialHostStory.get(idx)<dialogueGuard.complete;
          if(hostStartedFresh&&cur<dialogueGuard.min&&value>dialogueGuard.defeatFloor){
            if(dialogueGuard.defeatFloor<=cur)continue;
            value=dialogueGuard.defeatFloor;
            if(value===cur)continue;
          }
        }
        if(writeInt(store,idx,value)){
          writes++;
          globalWrites++;
        }
      }
      return writes;
    }

    function ensureStoryMilestone(idx,minValue){
      if(closed||!sharedWorld||role!=='client')return false;
      if(!storySet.has(idx)||!Number.isSafeInteger(minValue))return false;
      if(isBlockedCutsceneStep(idx,minValue))return false;
      const store=owner();
      if(!store)return false;
      const cur=readInt(store,idx);
      if(cur===undefined||cur>=minValue)return false;
      if(writeInt(store,idx,minValue)){
        globalWrites++;
        return true;
      }
      return false;
    }

    function captureMovementAbilities(){
      if(closed||!allowMovementBorrow||role!=='host')return null;
      const store=owner();
      const av={},g={};
      let count=0;
      for(const k of MOVEMENT_ABILITY_AVS){
        const aVal=readAbilityAv(k);
        const gVal=store?readInt(store,ABILITY_GLOBAL_BASE+k):undefined;
        const best=Math.max(aVal||0,gVal||0);
        if(Number.isSafeInteger(best)&&best>=1&&best<=99){
          av[String(k)]=best;
          count++;
        }
      }
      if(store){
        for(const idx of MOVEMENT_GLOBALS){
          const val=readInt(store,idx);
          if(Number.isSafeInteger(val)&&val>=1&&val<=99){
            g[String(idx)]=val;
            count++;
          }
        }
      }
      return count>0?{av,g}:null;
    }

    function applyMovementAbilities(incoming){
      if(closed||!allowMovementBorrow||role!=='client'||!incoming||typeof incoming!=='object')return 0;
      const store=owner();
      let writes=0;
      if(incoming.av&&typeof incoming.av==='object'){
        for(const [kStr,val]of Object.entries(incoming.av)){
          const k=Number(kStr);
          if(!MOVEMENT_ABILITY_AV_SET.has(k)||!Number.isSafeInteger(val)||val<1||val>99)continue;
          const prev=borrowedAv.get(k);
          if(prev){
            if(val>prev.val)prev.val=val;
            const curAv=readAbilityAv(k);
            // Only re-apply if the engine reset it to 0 (e.g. frame reload / 技データ読み込み);
            // never clobber 1 (acknowledged in menu) or 99 (Dive toggled off) back to 11.
            if(curAv!==undefined&&curAv<=0&&writeAbilityAv(k,prev.val))writes++;
            if(store){
              const curG=readInt(store,ABILITY_GLOBAL_BASE+k);
              if(curG!==undefined&&curG<=0&&writeInt(store,ABILITY_GLOBAL_BASE+k,prev.val))writes++;
            }
            continue;
          }
          const origAv=readAbilityAv(k);
          const origG=store?readInt(store,ABILITY_GLOBAL_BASE+k):undefined;
          // Only temporarily borrow if Client does NOT already own this traversal ability.
          if((origAv!==undefined&&origAv>0)||(origG!==undefined&&origG>0))continue;
          if(origAv===undefined&&origG===undefined)continue;
          borrowedAv.set(k,{origAv,origG,val});
          if(origAv!==undefined&&writeAbilityAv(k,val))writes++;
          if(store&&origG!==undefined&&writeInt(store,ABILITY_GLOBAL_BASE+k,val))writes++;
        }
      }
      if(store&&incoming.g&&typeof incoming.g==='object'){
        for(const [idxStr,val]of Object.entries(incoming.g)){
          const idx=Number(idxStr);
          if(!MOVEMENT_GLOBAL_SET.has(idx)||!Number.isSafeInteger(val)||val<1||val>99)continue;
          const prev=borrowedGlobals.get(idx);
          if(prev){
            if(val>prev.val){
              prev.val=val;
              if(writeInt(store,idx,val))writes++;
            }else{
              const cur=readInt(store,idx);
              if(cur!==undefined&&cur<prev.val&&writeInt(store,idx,prev.val))writes++;
            }
            continue;
          }
          const orig=readInt(store,idx);
          if(orig===undefined||val<=orig)continue;
          borrowedGlobals.set(idx,{orig,val});
          if(writeInt(store,idx,val))writes++;
        }
      }
      return writes;
    }

    function markAbilityEarned(k){
      if(closed||role!=='client'||!MOVEMENT_ABILITY_AV_SET.has(k))return false;
      const had=borrowedAv.delete(k);
      if(had){
        try{
          const store=owner();
          const curAv=readAbilityAv(k);
          if(store&&curAv!==undefined&&curAv>0){
            const curG=readInt(store,ABILITY_GLOBAL_BASE+k);
            if(curG!==undefined&&curG<=0)writeInt(store,ABILITY_GLOBAL_BASE+k,curAv);
          }
        }catch(error){}
      }
      return had;
    }

    function markMovementGlobalEarned(idx){
      if(closed||role!=='client'||!MOVEMENT_GLOBAL_SET.has(idx))return false;
      const had=borrowedGlobals.delete(idx);
      if(idx===929)markAbilityEarned(19);
      return had;
    }

    function ownGlobalValue(idx,liveValue){
      const b=borrowedGlobals.get(idx);
      if(b)return b.orig;
      if(idx>=ABILITY_GLOBAL_BASE&&idx<=ABILITY_GLOBAL_BASE+50){
        const ba=borrowedAv.get(idx-ABILITY_GLOBAL_BASE);
        if(ba&&ba.origG!==undefined)return ba.origG;
      }
      return liveValue;
    }

    function restore(){
      const restoredBorrow=revertBorrowedMovement(true)>0;
      if(!protectClientSave||!originalGlobals.size)return restoredBorrow;
      try{
        const store=owner();
        if(!store){originalGlobals.clear();return restoredBorrow;}
        for(const [idx,origVal]of originalGlobals)writeInt(store,idx,origVal);
        originalGlobals.clear();
        return true;
      }catch(error){
        originalGlobals.clear();
        return restoredBorrow;
      }
    }

    function stop(){
      closed=true;
      pendingHostSave=null;
      if(hook){hook.detach();hook=null;}
    }

    function summary(){
      return {
        sync_mode:syncMode,
        saves_guarded:savesGuarded,
        host_saves:hostSavesObserved,
        global_writes:globalWrites,
        borrowed_abilities:borrowedAv.size+borrowedGlobals.size,
        hooked:hook!==null
      };
    }

    return {
      captureStoryGlobals,applyStoryGlobals,ensureStoryMilestone,
      captureMovementAbilities,applyMovementAbilities,markAbilityEarned,markMovementGlobalEarned,ownGlobalValue,
      offerLowerLever,unlockLowerLever,poll,restore,stop,summary
    };
  }};
})(globalThis);
