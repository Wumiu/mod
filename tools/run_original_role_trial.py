"""Bounded two-original-player trial over authenticated loopback TCP.

No game launch, keyboard input, menu action, save or load is automated. The
operator controls both original players. The optional shared phase arms a small
set of stationary NPCs in the same resource, keeps health host-authoritative and
restores every masked flag on cleanup.

Round 1 shares the encounter, not one enemy: both players' native hits are
committed once per enemy by the host (effective HP x2 at the settlement point),
each enemy dies once, and each corpse may be absorbed once.
"""
import argparse
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import os
import queue
import secrets
import struct
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
TRAVEL_INITIAL_RETRY_SECONDS=0.015
TRAVEL_RETRY_SECONDS=0.04
STARTUP_NAVIGATION_SECONDS=20.0
sys.path.insert(0,str(ROOT))
from coop.link import InputServer,InputClient
from coop.combat_epoch import CombatEpoch
from coop.role_world import HostWorldRuntime, map_id
from coop.preparation import PreparationDispatcher
from coop.bounded_call import bounded_call
from coop.static_profile import StaticProfileCache,get_static_game
from coop.mask_journal import MaskJournal,JournalFault,restore_probe_source
from tools.capture_evidence import process_metadata
from tools.global_values import EXE_SHA256,read_exact,owner_chain
from tools.native_profile import verify_native_profile,DAT_SHA256
from tools.windows_process import WindowsProcess
from tools.gameplay_frames import GAMEPLAY_FRAMES,match_live_frame
from tools.object_table import enumerate_table
from tools.role_trial_profile import compile_profile
from tools.fusion_runtime import scan_objects,discover_runheaders

PreparationExecutor=ProcessPoolExecutor
_STATIC_PROFILES=None
def static_profiles():
    global _STATIC_PROFILES
    if _STATIC_PROFILES is None:
        _STATIC_PROFILES=StaticProfileCache(ROOT,ROOT/'_dev/static-profile-cache',DAT_SHA256,EXE_SHA256)
    return _STATIC_PROFILES


def warm_static_catalog():
    """Verify the static catalog before accepting native preparation work."""
    return dict(get_static_game(ROOT/'Blood root.dat',DAT_SHA256).stats)


def warm_static_profiles(resources,all_enemy_families=False,dual_target=True,allow_death=True,world_facts=False,parse_frames=True):
    """Build only source-derived profiles; native addresses stay travel-local."""
    cache=static_profiles();game=get_static_game(ROOT/'Blood root.dat',DAT_SHA256)
    from tools.role_trial_profile import death_profile
    if parse_frames:
        for _ in game.frames(resources,include_instances=True,copy=False):
            pass
    for resource in resources:
        cache.load_or_build('role_trial',resource,{'all_enemy_families':bool(all_enemy_families)},
            lambda resource=resource:compile_profile(ROOT/'Blood root.dat',resource,all_enemy_families,game=game))
        if dual_target:
            from tools.target_profile import compile_boss_target_groups, compile_regular_non_q3_target_groups, compile_target_config
            cache.load_or_build('target_gate',resource,{},
                lambda resource=resource:compile_target_config(ROOT/'Blood root.dat',resource,game=game))
            cache.load_or_build('boss_target_gate',resource,{},
                lambda resource=resource:compile_boss_target_groups(ROOT/'Blood root.dat',resource,game=game))
            cache.load_or_build('regular_extra_target_gate',resource,{},
                lambda resource=resource:compile_regular_non_q3_target_groups(ROOT/'Blood root.dat',resource,game=game))
        if allow_death:
            cache.load_or_build('death_absorption',resource,{},
                lambda resource=resource:death_profile(ROOT/'Blood root.dat',resource,game=game))
        if world_facts:
            from tools.world_fact_guard import compile_chest_switches, compile_guard
            report=ROOT/'tools/data/reward_inventory.json'
            report_hash=hashlib.sha256(report.read_bytes()).hexdigest()
            cache.load_or_build('chest_switches',resource,{'report_sha256':report_hash},
                lambda resource=resource:compile_chest_switches(ROOT/'Blood root.dat',report,resource,game=game))
            cache.load_or_build('world_fact_guard',resource,{'report_sha256':report_hash},
                lambda resource=resource:compile_guard(ROOT/'Blood root.dat',report,resource,game=game))
            from tools.shared_grant_profile import compile_grants
            cache.load_or_build('shared_grant',resource,{'schema':'bloodroot.shared_grant.v1'},
                lambda resource=resource:compile_grants(ROOT/'Blood root.dat',resource,game=game))
    return {'resources':list(resources),'static_cache':dict(cache.stats)}


def _noop_warm_ping():
    return True


def _bg_warm_worker_frames(resources):
    try:
        game=get_static_game(ROOT/'Blood root.dat',DAT_SHA256)
        for resource in resources:
            for _ in game.frames([resource],include_instances=True,copy=False):
                pass
            time.sleep(0.05)
    except Exception:
        pass


def _init_preparation_worker(all_enemy_families=False,dual_target=True,allow_death=True,world_facts=False):
    warm_static_catalog()
    try:
        warm_static_profiles(GAMEPLAY_FRAMES,all_enemy_families,dual_target,allow_death,world_facts,parse_frames=False)
    except TypeError:
        warm_static_profiles(GAMEPLAY_FRAMES,all_enemy_families,dual_target,allow_death,world_facts)
    import threading as _threading
    _threading.Thread(target=_bg_warm_worker_frames,args=(GAMEPLAY_FRAMES,),name='frame-warm',daemon=True).start()


def write_json(path,data,compact=False):
    temporary=path.with_suffix(path.suffix+'.pending')
    if compact:
        temporary.write_text(json.dumps(data,ensure_ascii=True,allow_nan=False,separators=(',',':')),encoding='utf-8')
    else:
        temporary.write_text(json.dumps(data,ensure_ascii=True,allow_nan=False,indent=1),encoding='utf-8')
    # Windows readers may hold a destination without FILE_SHARE_DELETE. Keep
    # atomic replacement, but tolerate brief inspection/antivirus handles.
    for attempt in range(20):
        try:temporary.replace(path);return
        except PermissionError as caught:
            if getattr(caught,'winerror',None)not in(5,32,33)or attempt==19:raise
            time.sleep(0.01)


def encounter_runtime_id(session,role,epoch,resource,channel,identity):
    """Persisted receipts must never reuse per-script counters after reconnect."""
    if not isinstance(session,str)or not session or role not in('host','client')or \
            type(epoch)is not int or epoch<1 or type(resource)is not int or \
            not isinstance(identity,str)or not identity or len(identity)>512:
        raise ValueError('invalid encounter observation identity')
    suffix=hashlib.sha256(identity.encode('utf-8')).hexdigest()
    return '%s:%s:%d:%d:%s:%s'%(session,role,epoch,resource,channel,suffix)


def confirm_encounter_application(world,session,resource,epoch,command,receipt,profiles):
    """Commit the host's verified private start, which bypasses source hooks.

    The event domain executes a private program copy. Its writes cannot be
    observed by a hook keyed to addresses in the original program; its checked
    application receipt is the authority evidence for this path instead.
    """
    matches=[p for p in profiles if p['encounter_id']==command['encounter_id']]
    if len(matches)!=1:raise ValueError('unknown encounter application profile')
    transition=next(t for t in matches[0]['transitions']if t['kind']==command['transition'])
    writes=receipt.get('writes',{})
    if not isinstance(writes,dict)or any(writes.get(str(w['index']),writes.get(w['index']))!=w['value']for w in transition['writes']):
        raise ValueError('host encounter application write receipt differs from the source')
    current=world.encounter_summary(resource,command['encounter_id'])
    if command['transition']=='start'and current['phase']=='combat':
        # A fresh native lifetime reconstructed an already committed fight.
        # Its HP comes from the world snapshot, without re-committing start.
        return {**current,'accepted':True,'reconstructed':True}
    return world.observe_encounter_native(resource,command['encounter_id'],{
        'event_id':encounter_runtime_id(session,'host',epoch,resource,'applied',command['command_id']),
        'source_group':transition['source_group'],'map_incarnation':epoch})


def confirm_encounter_start(world,session,resource,epoch,command,receipt,profiles):
    if command.get('transition')!='start':raise ValueError('expected an encounter start application')
    return confirm_encounter_application(world,session,resource,epoch,command,receipt,profiles)


def native_command_roles(command,configs):
    # A host intro already ran the original group. Replaying it on the host
    # spawns a second boss. Only a rebuilt lifetime still applies start to both.
    # 13605 is the heal settlement. It is not sent as an encounter command.
    if command.get('transition')=='players_defeated':return []
    if command['transition']=='start' and str(command['command_id']).startswith('native-start:'):
        return list(configs)if configs['host'].get('encounter_rendezvous')else ['client']
    return ['client']


def encounter_recipients(command, roles, epochs, completed_dialogues):
    """Keep a finished scene's retries and barrier waits in its original lifetimes.

    One player can leave before the other acknowledges the dialogue. Replaying the
    old intro or rescue in a new replica can undo its story progress. A later
    rematch has its own higher encounter revision.
    """
    end = completed_dialogues.get((command['resource'], command['encounter_id']))
    if end is None or command['generation'] > end['generation']:
        return roles
    return [role for role in roles if epochs[role] == end[role + '_epoch']]


def _integer_down(row,resource,epoch):
    """Original player-zero lives for this machine. Peer HP is not this field."""
    if not isinstance(row,dict) or row.get('resource')!=resource or row.get('epoch')!=epoch:return False
    character=row.get('character') if isinstance(row,dict) else None
    hp=character.get('hp') if isinstance(character,dict) else None
    return type(hp) is int and hp<=0


def _down_streak(samples,role,resource,epoch,count=2):
    rows=samples.get(role) if isinstance(samples,dict) else None
    if rows is None:return False
    tail=list(rows)[-count:]
    return len(tail)==count and all(_integer_down(row,resource,epoch) for row in tail)


def rescue_prelude_roles(configs):
    return [role for role in ('host','client') if isinstance(configs,dict) and role in configs]


def _living_encounter_boss(row,profile):
    """The authoritative body is still up. A dead body belongs to boss_defeated."""
    combat=set((profile.get('native_plan') or {}).get('combat_ois') or ())
    if not combat or not isinstance(row,dict):return False
    alive=False
    for enemy in row.get('enemies') or []:
        spawn=enemy.get('spawn') if isinstance(enemy,dict) else None
        if not isinstance(spawn,dict) or spawn.get('parent_id')!=profile.get('encounter_id') or enemy.get('oi') not in combat:
            continue
        hp=enemy.get('hp')
        if type(hp) not in (int,float) or hp!=hp or abs(hp)==float('inf') or hp<=0:return False
        alive=True
    return alive


def rescue_prelude_commands(world,session,configs,latest,epochs,samples,pending=None,rematched=None):
    """Release the original approach once both pinned lives have stayed at 0.

    The command has no transition. It does not replay group 13605 and it does
    not read global 499. One integer zero, or a single machine at zero, leaves
    the approach sealed so the fight continues.
    """
    if set(configs)!={'host','client'} or set(latest)!={'host','client'} or not isinstance(samples,dict):return []
    if not all(isinstance(configs.get(role),dict) and configs[role].get('encounter_events') for role in ('host','client')):return []
    resource=configs['host'].get('frame_resource')
    if type(resource) is not int:return []
    if any(configs[role].get('frame_resource')!=resource or latest[role].get('resource')!=resource or latest[role].get('epoch')!=epochs.get(role) for role in ('host','client')):return []
    if not all(_down_streak(samples,role,resource,epochs.get(role)) for role in ('host','client')):return []
    client_ids={profile.get('encounter_id') for profile in configs['client'].get('encounters') or []}
    claimed=set((pending or {}).keys())
    commands=[]
    for profile in configs['host'].get('encounters') or []:
        encounter_id=profile.get('encounter_id')
        if encounter_id not in client_ids:continue
        # A rematch is a pure fight: keep the scripted-loss rescue sealed so losing
        # does not replay the early-story heal/dialogue cutscene.
        if (resource,encounter_id) in (rematched or set()):continue
        command_id='rescue-prelude:%s:%s'%(resource,encounter_id)
        if command_id in claimed:continue
        if not any(row.get('kind')=='players_defeated' for row in profile.get('transitions') or []):continue
        if not ((profile.get('native_plan') or {}).get('rescue_hold_groups') or []):continue
        try:state=world.encounter_summary(resource,encounter_id)
        except Exception:continue
        revision=state.get('revision') if isinstance(state,dict) else None
        if not isinstance(state,dict) or state.get('phase')!='combat' or type(revision) is not int or revision<1:continue
        # The host body is the fight. A dead body belongs to boss_defeated.
        # The client's copy of that body does not count as a second boss.
        if not _living_encounter_boss(latest['host'],profile):continue
        commands.append({'session_id':session,'resource':resource,'host_epoch':epochs['host'],'client_epoch':epochs['client'],
            'generation':revision+1,'command_id':command_id,'encounter_id':encounter_id})
    return commands


def resumed_encounter_starts(world,session,configs,latest,epochs,pending=None,rematched=None):
    """Rebuild a fight that was already in combat before this session.

    The host's original intro is mirrored by its own command. Queuing a second
    native-start at that same revision makes the client reject it as a stale
    generation and drop the session. Replaying it on the host also deletes the
    boss the intro just spawned, leaving the bar and the story behind.
    """
    if set(configs)!={'host','client'}or set(latest)!={'host','client'}:return []
    resource=configs['host']['frame_resource']
    if any(configs[r]['frame_resource']!=resource or latest[r].get('resource')!=resource or
           latest[r].get('epoch')!=epochs[r]for r in configs):return []
    if not all(c.get('encounter_events')and c.get('encounter_rendezvous')for c in configs.values()):return []
    covered={command.get('encounter_id') for command in (pending or {}).values()
             if command.get('transition')=='start' and command.get('resource')==resource}
    commands=[]
    for profile in configs['host'].get('encounters',[]):
        if profile['encounter_id'] in covered:continue
        if (resource,profile['encounter_id']) in (rematched or set()):continue
        state=world.encounter_summary(resource,profile['encounter_id'])
        if state['phase']!='combat':continue
        commands.append({'session_id':session,'resource':resource,'host_epoch':epochs['host'],'client_epoch':epochs['client'],
            'generation':max(1,state['revision']),'command_id':'native-start:'+str(resource)+':'+profile['encounter_id'],
            'encounter_id':profile['encounter_id'],'transition':'start'})
    return commands


def encounter_bodies_ready(profile,receipt,state):
    """Constructor acknowledgements precede original per-object initialization."""
    combat=set(profile.get('native_plan',{}).get('combat_ois',[]))
    if not combat:return True
    ids={row['id']for row in receipt.get('created',[])if row['oi']in combat}
    observed={row['id']for row in state.get('enemies',[])}
    return bool(ids)and ids<=observed


def _registered_app_runheaders(p,profile):
    """Read live RunHeaders from the engine's global CRunApp registry (0x9e5f0..0x9e5f8).

    Between sub-application ticks, 0x9e5dc points to the outer container CRunApp
    rather than the inner gameplay CRunApp. Walking the engine's registered
    CRunApp array -> m_Frame (+0x1d8) -> m_rhPtr (+0x7c) locates the gameplay
    RunHeader in <1 ms instead of scanning the entire 32-bit process heap.
    """
    try:
        raw=read_exact(p,profile['live_base']+0x9e5f0,12)
        count,capacity,array=struct.unpack('<iiI',raw)
        if not (1<=count<=capacity<=64 and 0x10000<=array<0xFFFF0000):
            return False,[]
        table=read_exact(p,array,count*4)
        apps=[addr for (addr,) in struct.iter_unpack('<I',table) if 0x10000<=addr<0xFFFF0000]
        if len(apps)!=count:
            return False,[]
    except (ValueError,OSError,struct.error):
        return False,[]
    rhs=[]
    for app in apps:
        try:
            frame=struct.unpack('<I',read_exact(p,app+0x1d8,4))[0]
            if not (0x10000<=frame<0xFFFF0000):continue
            rh=struct.unpack('<I',read_exact(p,frame+0x7c,4))[0]
            if 0x10000<=rh<0xFFFF0000 and rh not in rhs:rhs.append(rh)
        except (ValueError,OSError,struct.error):continue
    return True,rhs


def bind_current_runheader(p,profile,game,allow_full_scan=True):
    """Return a validated current RunHeader and the path used to bind it."""
    matches=[];binding_path='current_context';current=0
    try:
        current=struct.unpack('<I',read_exact(p,profile['live_base']+0x9e5dc,4))[0]
        pool=enumerate_table(p,current)
        if pool['context_stable']and all(sum(r['oi']==oi for r in pool['objects'])==1 for oi in(122,937)):
            matches.append((current,match_live_frame(p,current,game)))
    except (ValueError,OSError,struct.error):matches=[]
    registry_valid=False
    if not matches:
        registry_valid,app_rhs=_registered_app_runheaders(p,profile)
        for candidate_rh in app_rhs:
            if candidate_rh==current:continue
            try:
                pool=enumerate_table(p,candidate_rh)
                if not pool['context_stable']or any(sum(r['oi']==oi for r in pool['objects'])!=1 for oi in(122,937)):continue
                matches.append((candidate_rh,match_live_frame(p,candidate_rh,game)))
            except (ValueError,OSError,struct.error):continue
        if matches:
            binding_path='app_table'
    if not matches and (allow_full_scan or not registry_valid):
        binding_path='full_process_scan'
        candidates=discover_runheaders(p,scan_objects(p),require_native_table=True)
        for candidate in candidates:
            try:
                candidate_rh=candidate['runhdr'];pool=enumerate_table(p,candidate_rh)
                if not pool['context_stable']or any(sum(r['oi']==oi for r in pool['objects'])!=1 for oi in(122,937)):continue
                matches.append((candidate_rh,match_live_frame(p,candidate_rh,game)))
            except (ValueError,OSError):continue
    if len(matches)!=1:raise ValueError('expected exactly one current gameplay context, found '+str(matches))
    rh,matched=matches[0]
    return rh,binding_path,matched


def _read_visual_pose(p,visual,width,height):
    """Read exact live sprite pose (animation/direction/frame/scale) for zero-flicker warm ghost."""
    try:
        addr=int(visual['addr'])
        if not (0x10000<=addr<0xFFFF0000):return None
        hdr=p.read(addr,0xEC)
        if not isinstance(hdr,(bytes,bytearray)) or len(hdr)!=0xEC:return None
        size=struct.unpack_from('<I',hdr,4)[0]
        anim_off=struct.unpack_from('<I',hdr,0xB8)[0]
        if anim_off<0x130 or anim_off+0x50>size:
            return None
        x=struct.unpack_from('<i',hdr,0x4C)[0]
        y=struct.unpack_from('<i',hdr,0x54)[0]
        sx,sy,angle=struct.unpack_from('<fff',hdr,0xE0)
        anim_raw=p.read(addr+anim_off,0x48)
        if not isinstance(anim_raw,(bytes,bytearray)) or len(anim_raw)!=0x48:return None
        anim=struct.unpack_from('<i',anim_raw,0x10)[0]
        direction=struct.unpack_from('<i',anim_raw,0x18)[0]
        anim_frame=struct.unpack_from('<i',anim_raw,0x44)[0]
        if not (-4096<=x<=width+4096 and -4096<=y<=height+4096):return None
        if not (0<=anim<=4095 and 0<=direction<=31 and 0<=anim_frame<=65535):return None
        if not (0.001<=abs(sx)<=64 and 0.001<=abs(sy)<=64 and -36000<=angle<=36000):return None
        return {'x':x,'y':y,'animation':anim,'direction':direction,'frame':anim_frame,
                'scale_x':float(sx),'scale_y':float(sy),'angle':float(angle)}
    except Exception:
        return None


def prepare(role,pid,trial,seconds,rediscover=False,attack_replay=False,runheader=None,all_enemy_families=False,dual_target=False,world_facts=False,remote_client=False,allow_full_scan=True,pool_out=None):
    cached=None if rediscover or runheader is not None else json.loads((ROOT/'_dev/role-trial'/(role+'-preflight.json')).read_text(encoding='utf-8'))
    expected_paths=((ROOT/'Blood root.exe').resolve(),) if role=='host' and not remote_client else ((ROOT/'Blood root.exe').resolve(),(ROOT/'_dev/native-client-game/Blood root.exe').resolve())
    game=get_static_game(ROOT/'Blood root.dat',DAT_SHA256);cache=static_profiles()
    cache_started=dict(cache.stats);catalog_started=dict(game.stats)
    with WindowsProcess(pid)as p:
        meta=process_metadata(p)
        resolved_image=Path(meta['image_path']).resolve()
        path_ok=(resolved_image in expected_paths) or (remote_client and resolved_image.name.lower()=='blood root.exe')
        if not path_ok or cached and meta['process_started_100ns']!=cached['process']['process_started_100ns']:
            raise ValueError('trial process changed; refresh the read-only preflight')
        profile=verify_native_profile(p,meta);rh=runheader if runheader is not None else cached['runheader']if cached else 0
        binding_path='preflight'
        if rediscover:
            # Once travel has settled, the engine's current-context pointer or
            # CRunApp table locates the live frame in <1ms; only an unreadable
            # registry or exhausted retries pay for a full-process heap scan.
            rh,binding_path,matched=bind_current_runheader(p,profile,game,allow_full_scan=allow_full_scan)
        else:matched=match_live_frame(p,rh,game)
        frame,_,program=matched
        pool=enumerate_table(p,rh)
        if not pool['context_stable']:raise ValueError('trial map changed during preflight')
        if pool_out is not None:pool_out['objects']=pool['objects']
        originals={}
        for oi,key in[(122,'body'),(937,'visual')]:
            rows=[r for r in pool['objects']if r['oi']==oi]
            if len(rows)!=1:raise ValueError('old adapter still owns player instances or original role is unavailable')
            originals[key]=rows[0]
        live_visual_pose=_read_visual_pose(p,originals['visual'],frame['width'],frame['height'])
        arrows=[i for i in frame['instances']if i['oi']==1454]
        guide_insts=[i for i in frame['instances']if i['oi']==991]
        guides=[row for row in pool['objects']if row['oi']==991 and row['object_type']==7]
        guide_template={'oi':1454,'hfii':arrows[0]['handle'],'layer':originals['body']['layer']} if arrows else None
        # Prefer the static frame template for OI 991 (damage-number counter) so
        # transient live damage numbers during combat/revive/reload never disable
        # the teammate pointer for the entire map.
        if guide_insts:
            guide_counter={'oi':991,'hfii':guide_insts[0]['handle'],'layer':guide_insts[0]['layer'],'object_type':7}
        elif guides:
            guide_counter=guides[0]
        else:
            guide_counter=None
        app=struct.unpack('<I',read_exact(p,rh+0x18,4))[0];owner=owner_chain(p,app)[-1]
        base_profile=cache.load_or_build('role_trial',frame['index'],{'all_enemy_families':bool(all_enemy_families)},
            lambda:compile_profile(ROOT/'Blood root.dat',frame['index'],all_enemy_families,game=game))
        cfg={'role':role,'trial':trial,'guide_template':guide_template,'guide_counter':guide_counter,'runheader':rh,'frame':pool['before']['frame'],'program':program,'runtime_binding_path':binding_path,
            'frame_resource':frame['index'],'width':frame['width'],'height':frame['height'],'dat_sha256':DAT_SHA256,
            'max_ms':round(seconds*1000),'global_owner':owner['app'],'visual_pose':live_visual_pose,**originals,**base_profile}
        # Static-placement carriers bind by compiled geometry on the same native
        # path as spawn-loop markers, so they join CONFIG.markers here. The
        # compiler keeps them separate to preserve spawn-loop coverage accounting.
        cfg['markers']=[*cfg['markers'],*cfg.pop('static_markers',[])]
        if cfg.get('encounters'):
            from tools.event_scopes import read_scopes
            from tools.encounter_dependencies import compile_dependencies
            cfg['encounter_dependencies']=compile_dependencies(frame,read_scopes(p,rh,frame,program),cfg['encounters'])
        health_bars=[row for row in pool['objects']if row['oi']==718]
        if len(health_bars)!=1:raise ValueError('original player HP counter is ambiguous')
        cfg['player_health_bar']=health_bars[0]
        camera_ois={guard['oi'] for guard in cfg.get('encounter_entry_guards',[])}
        cfg['encounter_entry_cameras']=[]
        for oi in sorted(camera_ois):
            cameras=[row for row in pool['objects']if row['oi']==oi]
            if len(cameras)!=1:raise ValueError('encounter entry camera is absent or ambiguous: '+str(oi))
            cfg['encounter_entry_cameras'].append(cameras[0])
        statue_flags=[row for row in pool['objects']if row['oi']==893]
        if len(statue_flags)!=1:raise ValueError('original accepted-statue flags are ambiguous')
        cfg['rest_config']={'program':program,'rest_actions':cfg.pop('rest_actions'),'flags':statue_flags[0]}
        if dual_target:
            proxies=[r for r in pool['objects']if r['oi']==748]
            if len(proxies)!=1:raise ValueError('original targeting coordinate proxy is ambiguous')
            cfg['dual_target_positions']=True;cfg['target_proxy']=proxies[0]
        if dual_target and role=='host':
            # Static offsets are cached per resource; OIL indices remain runtime bindings.
            from tools.target_profile import compile_boss_target_groups, compile_regular_non_q3_target_groups, compile_target_config, bind_target_config
            bank=struct.unpack('<I',read_exact(p,rh+0x58,4))[0];count=struct.unpack('<I',read_exact(p,rh+0x54,4))[0]
            if not 1<=count<=4096:raise ValueError('native targeting OIL bound')
            bank_raw=read_exact(p,bank,count*0x92)
            indices={struct.unpack_from('<H',bank_raw,i*0x92)[0]:i for i in range(count)}
            target_static=cache.load_or_build('target_gate',frame['index'],{},lambda:compile_target_config(ROOT/'Blood root.dat',frame['index'],game=game))
            boss_target_static=cache.load_or_build('boss_target_gate',frame['index'],{},lambda:compile_boss_target_groups(ROOT/'Blood root.dat',frame['index'],game=game))
            regular_extra_static=cache.load_or_build('regular_extra_target_gate',frame['index'],{},lambda:compile_regular_non_q3_target_groups(ROOT/'Blood root.dat',frame['index'],game=game))
            cfg['dual_target']=True;cfg['target_config']=bind_target_config(target_static,indices,boss_groups=boss_target_static['groups'],extra_groups=regular_extra_static['groups'])
            cfg['combat']={'program':program}
        if world_facts:
            from tools.progress_profile import save_columns
            switch_oi=save_columns(frame['events']['groups'])['switches']
            banks=[row for row in pool['objects']if row['oi']==switch_oi]
            if len(banks)!=1:raise ValueError('world-facts switch bank is ambiguous')
            # Chests are per-player: each game opens its own containers and keeps
            # its own loot and maps. Only the story switch bank stays host-mirrored;
            # the chest grant/mask/entitlement profiles are deliberately not built,
            # so neither the pickup hooks nor the client chest masking activate.
            cfg['world_facts']=True;cfg['switch_bank']=banks[0];cfg['fact_max_index']=1104
            # The mirror must not overwrite the client's own chest open-state, so
            # exclude the audited chest switches (story switches stay mirrored).
            from tools.world_fact_guard import compile_chest_switches
            report=ROOT/'tools/data/reward_inventory.json'
            report_hash=hashlib.sha256(report.read_bytes()).hexdigest()
            chest_profile=cache.load_or_build('chest_switches',frame['index'],{'report_sha256':report_hash},
                lambda:compile_chest_switches(ROOT/'Blood root.dat',report,frame['index'],game=game))
            cfg['chest_switches']=chest_profile['indexes']
            # Map chests index their switch by system-flag AV0 at runtime; the host
            # captures the real index when these groups create their drop item and
            # shares it with the client, which then keeps its own value too.
            cfg['chest_dynamic_groups']=chest_profile['dynamic_groups']
            sysflag_rows=[row for row in pool['objects']if row['oi']==26]
            if len(sysflag_rows)!=1:raise ValueError('chest system-flag object is ambiguous')
            cfg['sysflag_chest']=sysflag_rows[0]
        if attack_replay:
            from tools.host_attack_trial_profile import compile_profile as attack_profile
            # The attack compiler only reads the frame; borrow the cached parse
            # instead of paying a multi-second deep copy on every preparation.
            source_frame=next(game.frames([frame['index']],include_instances=True,copy=False))
            cfg['attack_config']=attack_profile(p,cfg,source_frame,game.objects,pool)
            cfg['attack_replay']=True
        if (read_exact(p,rh+0x88,4)!=struct.pack('<I',program) or
                read_exact(p,rh+0xa8,8)!=struct.pack('<II',frame['width'],frame['height']) or
                struct.unpack('<I',read_exact(p,rh+0x1c,4))[0]!=cfg['frame']):
            raise ValueError('trial map changed during preflight')
    cfg['static_cache']=dict(cache.stats)
    cfg['static_cache_delta']={name:cache.stats[name]-cache_started[name] for name in cache.stats}
    cfg['static_catalog']=dict(game.stats)
    cfg['static_catalog_delta']={name:game.stats[name]-catalog_started[name] for name in game.stats}
    return cfg,meta,profile


_ORIGINAL_PREPARE=prepare


def choose_targets(latest,limit=0,allowed=None):
    """Enroll verified identities independently of their absorption capability."""
    if type(limit) is not int or not 0<=limit<=4096:raise ValueError('invalid target limit')
    if set(latest)!={'host','client'}:return []
    a,b=latest['host'],latest['client']
    if 'resource' in a and 'resource' in b and a['resource']!=b['resource']:return []
    by_id={e['id']:e for e in b['enemies']if e['hp']>0}
    choices=[]
    for e in a['enemies']:
        other=by_id.get(e['id'])
        if allowed is not None and e['id'] not in allowed:continue
        if not other or e['hp']<=0 or e['oi']!=other['oi']:continue
        if bool(e.get('spawn'))!=bool(other.get('spawn'))or e.get('spawn')!=other.get('spawn'):continue
        # Native AI can move a verified placement before the first shared frame.
        distances=[abs(e['x']-p['pose']['x'])+abs(e['y']-p['pose']['y'])for p in(a,b)]
        # Both native records must exist, but only one player needs to be near.
        # Requiring BOTH distances recreated a single-camera combat boundary.
        if min(distances)<=2800:choices.append((sum(distances),e['id']))
    ordered=[key for _,key in sorted(choices)]
    return ordered if limit==0 else ordered[:limit]


def choose_host_targets(latest,limit=1,allowed=None):
    """The host's own NPC-attack replay; any armed family qualifies, not just OI781."""
    if type(limit) is not int or not 0<=limit<=4096:raise ValueError('invalid target limit')
    if set(latest)!={'host','client'}:return []
    choices=[]
    for e in latest['host']['enemies']:
        if allowed is not None and e['id'] not in allowed:continue
        distances=[abs(e['x']-p['pose']['x'])+abs(e['y']-p['pose']['y'])for p in latest.values()]
        if e['hp']>1 and max(distances)<=1200:choices.append((sum(distances),e['id']))
    ordered=[key for _,key in sorted(choices)]
    return ordered if limit==0 else ordered[:limit]


def shared_enemy_ids(world,resource,config,observed):
    """Use one source admission policy for observation, snapshots and enrollment."""
    allowed={m['id']for m in [*config.get('markers',[]),*config.get('boss_markers',[])]
            if m.get('coop_enabled') and
             (not config.get('enemy_lifecycle')or m['capabilities']['phases'])}
    dynamic_ois={oi for p in config.get('encounters',[])if config.get('encounter_events')and
                 (not callable(getattr(world,'encounter_summary',None))or world.encounter_summary(resource,p['encounter_id'])['phase']=='combat')
                 for oi in p['native_plan']['combat_ois']}
    allowed.update(e['id']for e in observed if (e.get('spawn')or{}).get('kind')=='dynamic' and e['oi']in dynamic_ois)
    boss_ois={b['main_oi']for b in config.get('normal_bosses',[])}if config.get('normal_boss_events',bool(config.get('normal_bosses')))else set()
    allowed.update(e['id']for e in observed if (e.get('spawn')or{}).get('kind')=='normal_boss' and e['oi']in boss_ois)
    return allowed


def shared_snapshot_entities(world,resource,config,observed):
    allowed=shared_enemy_ids(world,resource,config,observed)
    observed_ids={row['id'] for row in observed} if isinstance(observed,list) else set()
    regular_sync=bool(config.get('regular_spawn_groups'))
    rows=[]
    for row in world.snapshot_entities(resource):
        if row['id'] not in allowed:
            continue
        if (regular_sync and row.get('dead') and row['id'] not in observed_ids
                and not row['id'].startswith('boss:') and not row['id'].startswith('dynamic:')):
            continue
        rows.append(row)
    return rows


def minimal_peer_state(state):
    """Safe warm-start projection: identity and pose only, never combat queues."""
    return {'schema': state.get('schema','bloodroot.original_role_trial.v1'), 'trial': state.get('trial',''), 'role': state['role'],
            'epoch': state['epoch'], 'sequence': state.get('sequence',0), 'resource': state['resource'],
            'dat': state.get('dat','0'*64), 'pose': dict(state['pose']), 'character': dict(state['character']),
            'enemies': [], 'effects': [], 'weapons': [], 'hits': [], 'ack': 0, 'receipts': [], 'active_keys': [], 'attacks': [],
            'target_pose': None if state.get('target_pose') is None else dict(state['target_pose']),
            'facts': None, 'bars': None, 'casts': [], 'absorption': None}


def preflight_peer_state(cfg,epoch,previous=None):
    """Minimal valid state for a reloaded role, used only to place its ghost early."""
    prior=(previous or {}).get('character')
    character=dict(prior) if prior else {'weapon':0,'category':0,'hp':1,'mp':0,'max_mp':1,'level':1,'currency':0,
        'attributes':[1,1,1,1,1,1],'equipment':[0]*14,'skill_rewards':[0]*14,'inventory':[0]*150,'item_state':[0]*50}
    character.setdefault('max_hp',max(1,character.get('hp',1)))
    # Packet pose is the visual anchor. Preflight body coordinates precede the
    # native restore and belong to a different anchor (and possibly old room).
    visual=cfg.get('visual') or cfg.get('body') or {'x':0,'y':0}
    live_pose=cfg.get('visual_pose') if isinstance(cfg.get('visual_pose'),dict) else None
    prior_pose=(previous or {}).get('pose') if isinstance((previous or {}).get('pose'),dict) else {}
    restore=cfg.get('role_restore') or {}
    saved=next((row['value']for row in restore.get('plan',{}).get('operations',[])
                if row.get('kind')=='native_pose'),None)
    if saved and saved.get('map_id')==map_id(cfg['frame_resource']):
        visual=saved;live_pose=None
    pose=dict(live_pose) if live_pose else {
        'x':visual.get('x',0),'y':visual.get('y',0),
        'animation':prior_pose.get('animation',0) if 0<=prior_pose.get('animation',0)<=4095 else 0,
        'direction':prior_pose.get('direction',0) if 0<=prior_pose.get('direction',0)<=31 else 0,
        'frame':0,'scale_x':1,'scale_y':1,'angle':0}
    return {'schema':'bloodroot.original_role_trial.v1','trial':cfg['trial'],'role':cfg['role'],
            'epoch':epoch,'sequence':0,'resource':cfg['frame_resource'],'dat':cfg.get('dat_sha256','0'*64),
            'pose':pose,
            'character':character,'enemies':[],'effects':[],'weapons':[],'hits':[],'ack':0,'receipts':[],'active_keys':[],
            'attacks':[],'target_pose':None,'facts':None,'bars':None,
            'casts':[],'absorption':None}


def native_restoration_from_plan(pid,plan,cfg):
    """Bind a host-owned restoration plan to this exact local frame's actors."""
    # Restarted originals load their start map; the sidecar pose names the map
    # the co-op session actually ended on. Coordinates are map-local, so the
    # restore refuses early with instructions instead of failing inside the
    # native preflight with a bare "another map" error.
    pose=next((row for row in plan['operations']if row['kind']=='native_pose'),None)
    if pose and pose['value']['map_id']!=map_id(cfg['frame_resource']):
        raise ValueError('联机进度在地图 %s，但原版进程当前在地图 %s；请先把两个原版进程都走回联机时的地图再重新启动，恢复不会把坐标写到别的地图上。'
                         %(pose['value']['map_id'],map_id(cfg['frame_resource'])))
    from tools.role_restoration_profile import bind_plan
    return bind_plan(pid,plan,cfg,static_profiles())


def native_restoration(role,pid,args,cfg):
    """Load a local sidecar plan; a remote client receives P2 from the host."""
    if not args.state_root:return None
    from coop.role_persistence import RolePersistence
    persistence=RolePersistence(args.state_root.resolve(),'sha256:'+DAT_SHA256,args.coop_slot,
        args.original_save.resolve(),args.original_save_slot,DAT_SHA256,cfg['trial'])
    try:
        if persistence.data is None:return None
        # The original continue already placed this process. Restoring the
        # sidecar sample drags them to wherever the last co-op tick stood,
        # often the boss entry, instead of the save they just loaded.
        plan=persistence.restoration_plan('p1' if role=='host' else 'p2', apply_pose=False)
    finally:persistence.close()
    return native_restoration_from_plan(pid,plan,cfg)


def remote_restoration_plan(args,trial):
    if not args.state_root:return None
    from coop.role_persistence import RolePersistence
    persistence=RolePersistence(args.state_root.resolve(),'sha256:'+DAT_SHA256,args.coop_slot,
        args.original_save.resolve(),args.original_save_slot,DAT_SHA256,trial)
    try:
        return None if persistence.data is None else persistence.restoration_plan('p2', apply_pose=False)
    finally:persistence.close()


def sidecar_map_target(args,trial,role):
    """The gameplay resource this role's sidecar pose names, or None."""
    if not args.state_root:return None
    from coop.role_persistence import RolePersistence
    persistence=RolePersistence(args.state_root.resolve(),'sha256:'+DAT_SHA256,args.coop_slot,
        args.original_save.resolve(),args.original_save_slot,DAT_SHA256,trial)
    try:
        if persistence.data is None:return None
        pose=persistence.data.get('players',{}).get('p1' if role=='host' else 'p2',{}).get('pose') or {}
    finally:persistence.close()
    map_name=pose.get('map_id')
    if not isinstance(map_name,str)or not map_name.startswith('resource-'):return None
    digits=map_name[len('resource-'):]
    if not digits.isdigit()or int(digits)not in GAMEPLAY_FRAMES:
        raise ValueError('联机存档记录的地图 %s 不是可玩地图，无法自动导航。'%map_name)
    return int(digits)


def current_map_resource(process,profile,game,binding=None):
    """Read-only check of which gameplay resource the engine is on right now.

    Returns ``(resource, reason)``. ``resource`` is None whenever the live
    event program cannot be attributed to exactly one verified gameplay map —
    a title screen, a loading frame and a half-initialised RunHeader all look
    identical from here, so the reason travels with the answer instead of
    being swallowed into a bare timeout.
    """
    # The current-context pointer may name the outer menu sub-application
    # between gameplay ticks. That is not evidence that gameplay is absent.
    # Reuse the last verified gameplay header across polls, validating it again
    # each time; discover a replacement if travel retired that header.
    binding={} if binding is None else binding
    failure=None;current=None
    try:current=struct.unpack('<I',read_exact(process,profile['live_base']+0x9e5dc,4))[0]
    except (ValueError,OSError,struct.error)as caught:failure=caught
    hint=binding.get('runheader')
    candidates=list(dict.fromkeys(rh for rh in(current,hint)if type(rh)is int and rh>0))
    for rh in candidates:
        try:
            if rh!=current:
                pool=enumerate_table(process,rh)
                if not pool['context_stable']or any(sum(r['oi']==oi for r in pool['objects'])!=1 for oi in(122,937)):
                    raise ValueError('cached gameplay context is no longer live')
            resource=match_live_frame(process,rh,game)[0]['index']
            binding['runheader']=rh
            return resource,None
        except (ValueError,OSError,struct.error)as caught:failure=caught
    try:
        rh,_,matched=bind_current_runheader(process,profile,game)
        resource=matched[0]['index']
        binding['runheader']=rh
        return resource,None
    except (ValueError,OSError,struct.error)as caught:
        return None,'当前画面无法对应到唯一的可玩地图（%s；重新识别：%s）。'%(failure or '引擎运行头为空',caught)


def navigate_role_to_sidecar_map(role,pid,target,trial,print_event):
    """Take a restarted original to the sidecar's co-op map before preflight.

    The engine's own GOLEVEL storyboard jump is invoked once, on its game
    thread, at an idle tick of the bound frame — the same primitive the
    encounter rendezvous uses — and the engine acknowledges the destination
    itself. No position is written here: the sidecar restoration applies the
    saved pose once the new map is live. Returns True when this process
    actually traveled to the target resource.
    """
    game=get_static_game(ROOT/'Blood root.dat',DAT_SHA256)
    with WindowsProcess(pid)as p:
        profile=verify_native_profile(p,process_metadata(p))
        try:rh,_,matched=bind_current_runheader(p,profile,game)
        except (ValueError,OSError)as caught:
            raise ValueError('找不到正在运行的游戏画面（%s）。请先让该进程读档进入游戏画面，再重新启动联机。'%caught)
        frame,_,_=matched
        if frame['index']==target:return False
        nav_cfg={'role':role,'resource':target,'runheader':rh,
            'frame':struct.unpack('<I',read_exact(p,rh+0x1c,4))[0],'from_resource':frame['index']}
        source=('const CONFIG='+json.dumps(nav_cfg,allow_nan=False)+';\n'
            +(ROOT/'tools/native_event_core.js').read_text(encoding='utf-8')+'\n'
            +(ROOT/'tools/native_startup_travel.js').read_text(encoding='utf-8'))
        print_event(json.dumps({'kind':'startup_navigation_begin',**nav_cfg}),flush=True)
        import frida
        session=frida.get_local_device().attach(pid);script=None
        try:
            script=session.create_script(source)
            messages=queue.Queue()
            script.on('message',lambda message,data:messages.put_nowait(message))
            script.load()
            failure=None;deadline=time.monotonic()+STARTUP_NAVIGATION_SECONDS;stalled=None
            map_binding={'runheader':rh}
            while failure is None and time.monotonic()<deadline:
                try:
                    while failure is None:
                        message=messages.get_nowait()
                        payload=message.get('payload')if isinstance(message,dict)else None
                        kind=payload.get('kind')if isinstance(payload,dict)else None
                        if kind=='startup_navigation_applied':print_event(json.dumps(payload),flush=True)
                        elif kind=='startup_navigation_failed':failure='自动导航失败：'+str(payload.get('error'))
                        elif message.get('type')=='error':failure='导航脚本错误：'+str(message.get('description')or message)
                except queue.Empty:pass
                if failure is not None:break
                current,reason=current_map_resource(p,profile,game,map_binding)
                if current==target:break
                # Keep the newest explanation of *why* the map is still wrong;
                # a bare timeout would otherwise hide an unreadable frame.
                if reason is not None:stalled=reason
                time.sleep(0.25)
        finally:
            if script is not None:
                try:script.unload()
                except Exception:pass
            try:session.detach()
            except Exception:pass
        if failure is not None:raise ValueError(failure)
        current,reason=current_map_resource(p,profile,game,map_binding)
        if current!=target:
            explanation=reason or stalled
            raise ValueError('等待进入联机地图超时（约 %d 秒）。%s请确认该进程已读档并显示在可玩地图上，然后重试；也可以手动把该进程走回联机地图。'
                %(round(STARTUP_NAVIGATION_SECONDS),(explanation+' ')if explanation else ''))
        print_event(json.dumps({'kind':'startup_navigation_settled','role':role,'resource':target}),flush=True)
        return True


def remote_trial_options(args):
    """Portable preparation options; deliberately excludes host paths and PIDs."""
    return {
        **{name:getattr(args,name,None)for name in (
            'rediscover','host_runheader','client_runheader','seconds','attack_replay',
            'all_enemy_families','dual_target','world_facts','client_npc_attacks',
            'enemy_attack_replay','max_targets','boss_bars','encounter_events',
            'enemy_lifecycle','allow_death','absorption_proof','absorption_optional')},
        'sync_mode':getattr(args,'sync_mode','guest') or 'guest',
        'enemy_hp_scale':1 if getattr(args,'enemy_hp_scale',2)==1 else 2,
    }


def prepare_lifetime(role,pid,trial,args,folder,epoch,previous=None,remote_client=False,allow_full_scan=True,restore_plan=None):
    """Prepare one native frame lifetime without creating a network session."""
    sync_mode=getattr(args,'sync_mode','guest') or 'guest'
    if sync_mode not in ('guest','shared','coop'):raise ValueError('invalid sync_mode: '+str(sync_mode))
    rediscover=bool(args.rediscover or previous is not None)
    runheader=None if previous is not None else args.host_runheader if role=='host' else args.client_runheader
    prepare_args=(role,pid,trial,args.seconds,rediscover,args.attack_replay,runheader,args.all_enemy_families,args.dual_target,args.world_facts)
    pool_out={}
    if prepare is _ORIGINAL_PREPARE:
        cfg,meta,profile=prepare(*prepare_args,remote_client=remote_client,allow_full_scan=allow_full_scan,pool_out=pool_out)
    elif remote_client:cfg,meta,profile=prepare(*prepare_args,remote_client=True)
    else:cfg,meta,profile=prepare(*prepare_args)
    cfg['epoch']=epoch
    cfg['sync_mode']=sync_mode
    cfg['enemy_hp_scale']=1 if getattr(args,'enemy_hp_scale',2)==1 else 2
    cfg['client_npc_attacks']=bool(args.client_npc_attacks) and not args.enemy_attack_replay
    cfg['max_targets']=args.max_targets;cfg['boss_bars']=bool(args.boss_bars)
    cfg['max_attack_outbox']=64;cfg['max_pending_hits']=256
    cfg['encounter_events']=bool(args.encounter_events and cfg.get('encounters'))
    cfg['normal_boss_events']=bool(args.encounter_events and cfg.get('normal_bosses'))
    cfg['encounter_rendezvous']=bool(args.encounter_events)
    cfg['enemy_lifecycle']=bool(args.enemy_lifecycle);cfg['enemy_attack_replay']=bool(args.enemy_attack_replay)
    pool_objects=pool_out.get('objects')
    def get_pool_objects():
        nonlocal pool_objects
        if pool_objects is None:
            with WindowsProcess(pid)as p:
                pool_objects=enumerate_table(p,cfg['runheader'])['objects']
        return pool_objects
    has_wave_cleanup=any(s.get('unregister') for s in cfg.get('wave_spawners', ()))
    if sync_mode=='coop':
        try:
            coop_pool=get_pool_objects() if (pool_objects is not None or cfg.get('runheader')) else []
        except Exception:
            coop_pool=[]
        ab_rows=[r for r in coop_pool if r.get('oi')==152]
        if len(ab_rows)==1:cfg['ability_bank']=ab_rows[0]
        sys_rows=[r for r in coop_pool if r.get('oi')==26]
        if len(sys_rows)==1:cfg['sysflag_bank']=sys_rows[0]
        pmo_rows=[r for r in coop_pool if r.get('object_type')==32]
        if len(pmo_rows)==1:cfg['platform_observer']=pmo_rows[0]
    if args.enemy_attack_replay or cfg['normal_boss_events'] or has_wave_cleanup:
        pool=get_pool_objects()
        rows=[r for r in pool if r['oi']==738 and r['object_type']==41]
        if len(rows)!=1:raise ValueError('native ForEach registrar 738 is ambiguous')
        cfg['enemy_event_registrar']=rows[0]
        if args.enemy_attack_replay:
            vars_rows=[r for r in pool if r['oi']==8];platforms=[r for r in pool if r['object_type']==32]
            if len(vars_rows)!=1 or len(platforms)!=1:raise ValueError('original player combat observers are ambiguous')
            cfg['player_combat_observer']={'variables':vars_rows[0],'platform':platforms[0]}
    cfg['allow_death']=bool(args.allow_death)
    if cfg['allow_death']:
        from tools.role_trial_profile import death_profile
        # Ordinary death rewards stay per-player: each game grants its own drops
        # and currency. Only boss rewards cross ends (via the encounter channel).
        cfg['death_config']=static_profiles().load_or_build('death_absorption',cfg['frame_resource'],{},
            lambda:death_profile(ROOT/'Blood root.dat',cfg['frame_resource'],game=get_static_game(ROOT/'Blood root.dat',DAT_SHA256)))
    cfg['absorption_proof']=bool(args.absorption_proof and cfg['allow_death'])
    if cfg['absorption_proof'] and not cfg['death_config']['absorption_enabled']:
        if not getattr(args,'absorption_optional',False):
            raise ValueError('this resource has no source-audited OI781 absorption chain')
        # Optional absorption is a per-map capability, never a reason to suppress
        # the original player, presence, or the whole native map lifetime.
        cfg['absorption_proof']=False
        cfg['absorption_unavailable']='no_source_audited_OI781_chain'
    if cfg['absorption_proof']:
        rows=[r for r in get_pool_objects()if r['oi']==cfg['death_config']['switch_oi']]
        if len(rows)!=1:raise ValueError('absorption switch object is ambiguous')
        cfg['absorption_switch']=rows[0]
    supplied_restore=restore_plan if restore_plan is not None else getattr(args,'role_restore_plan',None)
    if epoch==1 and supplied_restore:cfg['role_restore']=native_restoration_from_plan(pid,supplied_restore,cfg)
    elif epoch==1 and args.state_root:cfg['role_restore']=native_restoration(role,pid,args,cfg)
    files=['role_trial_core.js','enemy_binding_core.js','native_detached_objects.js','native_role_effects.js','guide_core.js','native_replica_guide.js','native_rest_observer.js']
    if cfg.get('enemy_provenance'):files+=['enemy_provenance_core.js','native_enemy_provenance.js']
    extra=''
    if cfg.get('role_restore'):files+=['character_core.js','native_role_restoration.js']
    if args.attack_replay:
        extra='\nconst ACTOR_SCOPE_GATE_SOURCE='+json.dumps((ROOT/'tools/actor_scope_gate.c').read_text(encoding='utf-8'))+';\nconst ROLE_GLOBALS_GATE_SOURCE='+json.dumps((ROOT/'tools/role_globals_gate.c').read_text(encoding='utf-8'))+';\n'
        files+=['host_attack_trial_core.js','actor_scope_gate.js','native_role_globals.js','native_event_domain.js','native_host_attack_trial.js']
    if args.dual_target and role=='host':
        extra+='\nconst ENEMY_TARGET_GATE_SOURCE='+json.dumps((ROOT/'tools/enemy_target_gate.c').read_text(encoding='utf-8'))+';\n'
        files+=['boss_aggro_core.js','native_enemy_targeting.js','native_dual_target.js']
    if args.world_facts:files+=['world_facts_core.js','native_switch_facts.js','shared_grant_core.js','native_shared_grant.js']
    if cfg.get('save_guard'):files+=['native_save_guard.js']
    if args.boss_bars:files+=['counter_visual_core.js','native_counter_presentation.js']
    if cfg['encounter_rendezvous']:files+=['native_event_core.js']
    if cfg['encounter_events']:
        files+=['native_event_domain.js','native_loop_domain.js','native_authorized_leaf.js','native_encounter_adapter.js','encounter_attack_core.js']
        if role=='host':files+=['native_encounter_observer.js']
    if cfg['normal_boss_events']:
        files+=['native_event_domain.js','native_authorized_leaf.js','encounter_attack_core.js']
    if has_wave_cleanup:
        files+=['native_event_domain.js','native_authorized_leaf.js']
    if cfg['absorption_proof']:files+=['native_absorption_trial.js']
    if args.enemy_attack_replay:
        extra+='\nconst INTEREST_GATE_SOURCE='+json.dumps((ROOT/'tools/interest_gate.c').read_text(encoding='utf-8'))+';\n'
        files+=['native_event_domain.js','native_authorized_leaf.js','native_world_interest.js']
    files=list(dict.fromkeys(files))+['native_role_trial.js']
    source='const CONFIG='+json.dumps(cfg,allow_nan=False)+';\n'+extra+'\n'.join((ROOT/'tools'/name).read_text(encoding='utf-8')for name in files)
    suffix='' if epoch==1 else '-epoch'+str(epoch)
    (folder/(role+'-source'+suffix+'.js')).write_text(source,encoding='utf-8')
    return cfg,meta,profile,source


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host-pid',type=int,required=True);parser.add_argument('--client-pid',type=int,default=0)
    parser.add_argument('--remote-client',action='store_true',help='Use an authenticated remote LocalAgent instead of attaching to a local client PID')
    parser.add_argument('--remote-listen',default='0.0.0.0');parser.add_argument('--remote-port',type=int,default=18773)
    parser.add_argument('--remote-join-code')
    parser.add_argument('--frp-tls',action='store_true',help='Use the local Sakura TCP forwarding target and per-room TLS')
    parser.add_argument('--remote-reconnect-seconds',type=float,default=45.0,help='Seconds to accept a resumed remote worker after a transient socket drop')
    parser.add_argument('--seconds',type=int,default=0,help='Per-map seconds; 0 is unlimited');parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--prepare-only',action='store_true');parser.add_argument('--rediscover',action='store_true');parser.add_argument('--attack-replay',action='store_true')
    parser.add_argument('--auto-shared',action='store_true',help='Start directly in shared combat phase without waiting for manual/polled phase promotion')
    parser.add_argument('--allow-death',action='store_true',help='Bounded corpse trial; absorption disabled; defeated enemies are not revived on cleanup')
    parser.add_argument('--absorption-proof',action='store_true',help='Host-only native absorption with one source-backed client reward delivery')
    parser.add_argument('--absorption-optional',action='store_true',help='Disable absorption instead of blocking a map without its audited native chain')
    parser.add_argument('--max-targets',type=int,default=0,help='Co-located enemies to arm: 0=all verified targets, or 1..4096')
    parser.add_argument('--client-npc-attacks',action='store_true',help='Leave the client NPC shooting groups live so the second player is really attacked')
    parser.add_argument('--enemy-lifecycle',action='store_true',help='Broadcast the host enemy phase/death/corpse/absorption state and mirror it on the client')
    parser.add_argument('--all-enemy-families',action='store_true',help='Bind every enemy type in the literal spawn loop, not only the trial OI781')
    parser.add_argument('--dual-target',action='store_true',help='Start the audited two-player enemy targeting gate (resource-local tables for 9..14, host only)')
    parser.add_argument('--world-facts',action='store_true',help='Mirror the per-resource event switch bank from host to client (world facts; candidate)')
    parser.add_argument('--boss-bars',action='store_true',help='Mirror the host Boss HP bars onto client counters (display candidate)')
    parser.add_argument('--encounter-events',action='store_true',help='Rendezvous both players and apply one source-locked encounter on both native instances (Blood Knight)')
    parser.add_argument('--enemy-attack-replay',action='store_true',help='Replay host enemy attacks on the client by re-running the original constructor group (masks the client NPC timers)')
    parser.add_argument('--checkpoint-seconds',type=int,default=600,help='Sidecar autosave interval, 60..3600 seconds')
    parser.add_argument('--sync-mode',choices=('guest','shared','coop'),default='guest',help='Story sync mode: guest preserves client story progress; shared syncs story progress; coop syncs world from Host and commits both players to the Co-op Slot on Host save')
    parser.add_argument('--enemy-hp-scale',type=int,choices=(1,2),default=2,help='Effective enemy HP multiplier in co-op: 2 (default, halves per-hit damage) or 1 (vanilla 1x HP)')
    parser.add_argument('--coop-save-root',type=Path,help='Root directory for unified co-op slot storage (_mod_state/saves/slot-N)')
    parser.add_argument('--coop-save-slot',choices=('1','2','3','4'),default='1')
    parser.add_argument('--coop-save-load',choices=('none','client','both'),default='none',help='Whether to restore saved character data from the co-op slot at session start (positions are never restored)')
    parser.add_argument('--coop-client-mode',choices=('auto','resume_coop','personal','fresh'),default='auto',help='Client character selection in co-op: resume_coop, personal, fresh, or auto (follows --coop-save-load)')
    parser.add_argument('--coop-restore-source',choices=('official','latest_backup'),default='official',help='Co-op slot restore source: official statue save or latest recovery backup')
    parser.add_argument('--coop-auto-backup-seconds',type=int,default=180,help='Rolling 3-slot co-op auto-backup interval (0 disables, or 30..3600 seconds)')
    parser.add_argument('--host-sandbox-dir',type=Path,help='Optional Host sandbox save directory snapshotted read-only into the co-op slot on Host in-game save')
    parser.add_argument('--state-root',type=Path,help='Enable the two-player mod sidecar and host-world checkpoints')
    parser.add_argument('--coop-slot',choices=('1','2','3','4'),default='1')
    parser.add_argument('--original-save',type=Path,help='Original save is read for binding only, never written')
    parser.add_argument('--original-save-slot',choices=('1','2','3','4'),default='1')
    parser.add_argument('--host-runheader',type=lambda s:int(s,0));parser.add_argument('--client-runheader',type=lambda s:int(s,0));args=parser.parse_args()
    if bool(args.state_root)!=bool(args.original_save):parser.error('state-root and original-save must be supplied together')
    if args.frp_tls:
        if not args.remote_client or args.remote_listen!='127.0.0.1':
            parser.error('FRP requires a loopback remote host')
        args.remote_join_code=os.environ.pop('BR_COOP_ROOM_CODE',None)
    if args.remote_client:
        if args.client_pid:parser.error('remote-client and client-pid are mutually exclusive')
        if not args.remote_join_code or not 8<=len(args.remote_join_code)<=256:parser.error('remote-client requires an 8..256 character join code')
        if not 1<=args.remote_port<=65535:parser.error('invalid remote agent port')
    elif not args.client_pid:parser.error('client-pid is required without remote-client')
    elif args.client_pid==args.host_pid:parser.error('host-pid and client-pid must be two distinct game windows')
    if not 0<=args.max_targets<=4096:parser.error('max targets must be 0 (all verified) or 1..4096')
    if args.client_npc_attacks and args.attack_replay:parser.error('client NPC attacks belong to the shared encounter, not the attack replay')
    if not(args.seconds==0 or 30<=args.seconds<=3600):parser.error('trial duration must be 0 (unlimited) or 30..3600 seconds')
    if not 60<=args.checkpoint_seconds<=3600:parser.error('checkpoint interval must be 60..3600 seconds')
    if not(args.coop_auto_backup_seconds==0 or 30<=args.coop_auto_backup_seconds<=3600):parser.error('coop auto-backup interval must be 0 or 30..3600 seconds')
    if args.absorption_proof:args.allow_death=True
    if args.allow_death and args.attack_replay:parser.error('death trial uses client hit proposals only')
    folder=args.output.resolve();folder.mkdir(parents=True,exist_ok=False)
    trial=secrets.token_hex(16);configs={};preflights={};sources={}
    from coop.event_log import TrialEventLog
    event_log=TrialEventLog(folder/'events.jsonl',trial)
    evidence={'incomplete':False}
    def emit_event(source,kind,role=None,payload=None,key=False,**fields):
        row=event_log.emit(source,kind,role=role,resource=fields.get('resource'),
            local_epoch=fields.get('local_epoch'),peer_epoch=fields.get('peer_epoch'),
            combat_generation=fields.get('combat_generation'),world_revision=fields.get('world_revision'),
            payload=payload,key=key or None)
        if row is None:evidence['incomplete']=True
        return row
    def print_event(value,**print_options):
        print(value,**print_options)
        try:payload=json.loads(value)
        except (TypeError,ValueError):return
        if not isinstance(payload,dict) or not payload.get('kind'):return
        kind=payload['kind']
        if kind in {'preflight_ready','presence_sent','combat_open_sent','native_lifetime_reloaded','native_lifetime_ready'}:return
        emit_event('coordinator',kind,role=payload.get('role'),resource=payload.get('resource'),
            local_epoch=payload.get('epoch'),peer_epoch=payload.get('peer_epoch'),
            combat_generation=payload.get('combat_generation',payload.get('generation')),
            world_revision=payload.get('world_revision'),payload=payload,
            key=kind in {'presence_error','barrier_failed_debug','barrier_setup_debug','combat_close_error','finished'})
    emit_event('coordinator','preflight_start',key=True,payload={'host_pid':args.host_pid,'client_pid':args.client_pid})
    startup={'schema':'bloodroot.trial_startup.v1','trial':trial,'stage':'preflight','native_attach_attempted':False}
    write_json(folder/'startup.json',startup)
    remote=None;remote_options=None
    coop_store=None;coop_restore_plans={}
    host_owner_id=None;client_owner_id=None
    effective_client_mode='personal'
    effective_restore_source=getattr(args,'coop_restore_source','official') or 'official'
    pre_replace_on_next_save=False
    identity_mismatch=False
    if getattr(args,'coop_save_root',None):
        from coop.coop_save import CoopSlotStore, ensure_machine_identity, fresh_character_plan
        coop_root=args.coop_save_root.resolve()
        coop_store=CoopSlotStore(coop_root,args.coop_save_slot)
        host_owner_id=ensure_machine_identity(coop_root)
        if not args.remote_client:
            client_owner_id=host_owner_id
        raw_cmode=getattr(args,'coop_client_mode','auto') or 'auto'
        if raw_cmode=='auto':
            effective_client_mode='resume_coop' if args.coop_save_load in ('client','both') else 'personal'
        else:
            effective_client_mode=raw_cmode
        if effective_client_mode=='resume_coop' and coop_store.has_player('p2',source=effective_restore_source):
            plan=coop_store.restoration_plan('p2',source=effective_restore_source)
            if not args.remote_client and plan.get('expected_owner_id') and client_owner_id and plan['expected_owner_id']!=client_owner_id:
                identity_mismatch=True
                pre_replace_on_next_save=True
            else:
                coop_restore_plans['client']=plan
        elif effective_client_mode=='fresh':
            if coop_store.exists():
                coop_store.commit_pre_replace_backup('fresh_character')
            coop_restore_plans['client']=fresh_character_plan(args.coop_save_slot,'p2')
        elif effective_client_mode=='personal':
            if coop_store.exists() and coop_store.has_player('p2'):
                pre_replace_on_next_save=True
        if (args.coop_save_load=='both' or effective_restore_source=='latest_backup') and coop_store.has_player('p1',source=effective_restore_source):
            coop_restore_plans['host']=coop_store.restoration_plan('p1',source=effective_restore_source)
    def remote_wait_cancelled():
        try:return json.loads((folder/'control.json').read_text(encoding='utf-8')).get('phase')=='stop'
        except (OSError,ValueError,AttributeError):return False
    try:
        if args.remote_client:
            from coop.remote_agent import RemoteAgentHost
            context=None
            if args.frp_tls:
                from coop.tunnel_tls import new_room
                context,pin=new_room()
            remote=RemoteAgentHost(args.remote_listen,args.remote_port,args.remote_join_code,trial,
                {'exe':EXE_SHA256,'dat':DAT_SHA256},
                on_message=lambda message,data:receive('client',message,data),
                on_detached=lambda *details:detached('client',*details),tls_context=context)
            if args.frp_tls:
                write_json(folder/'frp-ready.json',{'pin':pin,'port':args.remote_port})
            remote.accept(cancel_check=remote_wait_cancelled, tolerate_invalid=True)
            remote_options=remote_trial_options(args)
            remote_options['role_restore_plan']=coop_restore_plans.get('client') or remote_restoration_plan(args,trial)
            emit_event('coordinator','remote_agent_connected',role='client',key=True,payload=remote.summary())
        for role,pid in[('host',args.host_pid),('client',args.client_pid)]:
            # 续档位置属于原版存档。联机启动不再按伴随档案切图或改坐标。
            with event_log.timed_stage('prepare_lifetime',role,1):
                if role=='client'and remote is not None:
                    prepared=remote.prepare(remote_options,1)
                    cfg,meta,profile,source=(prepared[name]for name in('config','process','profile','source'))
                    if isinstance(meta,dict):
                        if meta.get('owner_id'):
                            client_owner_id=meta['owner_id']
                        if meta.get('restore_skipped_owner_mismatch'):
                            coop_restore_plans.pop('client',None)
                            identity_mismatch=True
                            pre_replace_on_next_save=True
                            emit_event('coordinator','coop_identity_mismatch',role='client',key=True,
                                payload={'client_owner_id':client_owner_id})
                else:cfg,meta,profile,source=prepare_lifetime(role,pid,trial,args,folder,1,restore_plan=coop_restore_plans.get(role))
            configs[role]=cfg;sources[role]=source
            preflights[role]={'process':meta,'profile':profile,'config':cfg}
            write_json(folder/(role+'-preflight.json'),preflights[role],compact=True)
            emit_event('coordinator','preflight_success',role=role,key=True,resource=cfg.get('frame_resource'),local_epoch=cfg.get('epoch'),payload={'trial':trial})
    except Exception as caught:
        if remote is not None:remote.close()
        emit_event('coordinator','preflight_failed',key=True,payload={'error':str(caught)})
        try:write_json(folder/'startup.json',{**startup,'stage':'preflight_failed','error':str(caught)})
        except (OSError,ValueError):pass
        raise
    # Coordinator-wide encounter options apply only when both sides support them.
    args.allow_death=all(cfg['allow_death'] for cfg in configs.values())
    args.absorption_proof=all(cfg['absorption_proof'] for cfg in configs.values())
    # Each original may sit in a different gameplay resource. When the two
    # resources differ there is no shared encounter to arm: the trial keeps both
    # players running natively and only the identity fields are cross-checked.
    separate=configs['host']['frame_resource']!=configs['client']['frame_resource']
    print_event(json.dumps({'kind':'resource_relation','shared':not separate,
        'host':configs['host']['frame_resource'],'client':configs['client']['frame_resource']}),flush=True)
    initial_phase='shared' if getattr(args,'auto_shared',False) else 'original'
    control=folder/'control.json';write_json(control,{'phase':initial_phase})
    print_event(json.dumps({'kind':'preflight_ready','folder':str(folder),'resource':configs['host']['frame_resource'],'trial':trial}),flush=True)
    emit_event('coordinator','preflight_ready',key=True,resource=configs['host']['frame_resource'],payload={'folder':str(folder),'trial':trial})
    if args.prepare_only:
        write_json(folder/'startup.json',{**startup,'stage':'prepared'})
        if remote is not None:remote.close()
        return
    import frida
    # Only local games use this pool. A remote client prepares its maps on its
    # own machine, so a second host worker would race to warm the same files.
    local_workers=1 if remote is not None else 2
    raw_executor=PreparationExecutor(
        max_workers=local_workers,
        initializer=_init_preparation_worker,
        initargs=(args.all_enemy_families,args.dual_target,args.allow_death,args.world_facts),
    )
    if PreparationExecutor is ProcessPoolExecutor:
        for _ in range(local_workers):
            raw_executor.submit(_noop_warm_ping)
    preparations=PreparationDispatcher(raw_executor)
    remote_preparations=None
    remote_reconnecting=False;remote_reconnect_thread=None;remote_reconnect_result=None;remote_resumes=0
    if remote is not None:
        from concurrent.futures import ThreadPoolExecutor
        remote_preparations=PreparationDispatcher(ThreadPoolExecutor(max_workers=1))
    events=queue.Queue(maxsize=4096);overflow=False;sessions={};scripts={};servers={};receivers={};lost={}
    latest={};latest_at={};warm={};completions={};travel_completed={};last_lifetime={};lifetime_history=[]
    traveling=set();retry_at={};retries={role:0 for role in configs};epochs={role:1 for role in configs}
    preparing={};preparation_started={}
    error=None;closing=False;targets=None;control_mtime=None;phase=initial_phase
    rest_pending=None
    boss_warp_file=folder/'boss-warp.json';boss_warp_mtime=None;pending_warp_landings={}
    combat_open=False;combat_generation=0;combat_resource=None;combat_world_revision=0
    barrier_epoch=None;barrier_pending=None;barrier_acks={};barrier_retry_at=0;barrier_serial=0
    static_identities={resource:{row['id']for row in [*cfg.get('markers',[]),*cfg.get('boss_markers',[])]}
        for resource,cfg in ((cfg['frame_resource'],cfg)for cfg in configs.values())}
    encounter_profiles={resource:cfg.get('encounters',[])
        for resource,cfg in ((cfg['frame_resource'],cfg)for cfg in configs.values())}
    persistence=None;persistence_status={'enabled':False,'mode':'native_sandbox','sync_mode':args.sync_mode};last_checkpoint=0
    # The crash-mask journal lives outside the per-trial output folder: a coordinator
    # restart uses a new --output but the same live game PIDs, so recovery must find
    # the previous lifetime's leaked masks here. Identity gating decides restore vs discard.
    mask_journal_dir=ROOT/'_mod_state'/'mask-journal';mask_journal_dir.mkdir(parents=True,exist_ok=True)
    mask_journals={role:MaskJournal(mask_journal_dir/(role+'.json'))for role in configs}
    if args.state_root:
        from coop.role_persistence import RolePersistence
        persistence=RolePersistence(args.state_root.resolve(),'sha256:'+DAT_SHA256,args.coop_slot,
            args.original_save.resolve(),args.original_save_slot,DAT_SHA256,trial)
        persistence_status={'enabled':True,'slot':args.coop_slot,'restored':persistence.data is not None,'native_restores':{}}
        for role,cfg in configs.items():
            restore=cfg.get('role_restore')
            if restore:
                receipt=persistence.begin_restoration(restore['plan'])
                persistence_status['native_restores'][role]=receipt
                emit_event('coordinator','native_role_restore_committed',role=role,key=True,resource=cfg['frame_resource'],local_epoch=1,payload=receipt)
    elif coop_store is not None:
        coop_info=None
        try:coop_info,_=coop_store.load_with_fallback(source=effective_restore_source)
        except ValueError:coop_info=None
        persistence_status={
            'enabled':True,
            'mode':'coop_slot',
            'sync_mode':args.sync_mode,
            'enemy_hp_scale':1 if getattr(args,'enemy_hp_scale',2)==1 else 2,
            'slot':args.coop_save_slot,
            'load_mode':args.coop_save_load,
            'client_mode':effective_client_mode,
            'restore_source':effective_restore_source,
            'identity_mismatch':identity_mismatch,
            'restored':bool(coop_restore_plans),
            'host_saves':0,
            'client_saves':0,
            'auto_backups':0,
            'last_auto_backup_at':None,
            'exit_backup_saved':False,
            'last_host_save_at':coop_info.get('saved_at') if coop_info else None,
            'last_client_save_at':None,
            'revision':coop_info.get('revision',0) if coop_info else 0,
            'world_name':(coop_info.get('world') or {}).get('world_name') if coop_info else None,
            'p1_level':(coop_info.get('players',{}).get('p1') or {}).get('level') if coop_info else None,
            'p2_level':(coop_info.get('players',{}).get('p2') or {}).get('level') if coop_info else None,
            'native_restores':{},
        }
        for role,plan in coop_restore_plans.items():
            receipt={'restore_id':plan['restore_id'],'state':'committed','gameplay_open':False}
            persistence_status['native_restores'][role]=receipt
            emit_event('coordinator','native_role_restore_committed',role=role,key=True,resource=configs[role]['frame_resource'],local_epoch=1,payload=receipt)
    world=(persistence.restore_world(static_identities) if persistence else None) or HostWorldRuntime(trial,static_identities,encounter_profiles)
    world.reset_encounter_admission()
    encounter_commands={};encounter_acks={};encounter_retry_at=0;rendezvous_pending={};normal_boss_rendezvous_sent=set()
    initial_join_done=False;initial_join_sent_epochs=set();initial_join_wait_started=None;initial_join_last_probe=0.0;initial_join_wait_reason=None;last_safe_host_pos={}
    last_coop_auto_backup=time.monotonic()
    completed_dialogues={}
    rescue_commands={};rescue_acks={};rescue_retry_at=0;rematched_encounters=set()
    live_outcomes={};live_acks={};live_retry_at=0
    shared_grants={};shared_grant_acks={};shared_grant_retry_at=0
    chest_switches_learned=set();chest_switches_sent_epoch=None
    counts={'forwarded':0,'discarded_during_travel':0,'travels':0,'host_hits':0,'client_hits':0,'commits':0,'native_replays':0,'host_p2_hits':0,'rejects':0,'deaths':0,'corpses':0,'absorption_commits':0,'absorption_applied':0,'enemy_attacks_replayed':0,'population_refreshes':0}
    samples={role:deque(maxlen=1800)for role in configs};began=time.monotonic();last_status=0
    loop_metrics={'iterations':0,'max_iteration_ms':0.0,'max_body_ms':0.0};last_loop_started=None
    def receive(role,message,data):
        nonlocal overflow
        try:events.put_nowait((role,message))
        except queue.Full:overflow=True
    def detached(role,*details):
        if role not in traveling and (not closing or any('process-terminated' in str(value).lower() for value in details)):
            lost[role]=[str(value)for value in details]
    def status():
        return {'schema':'bloodroot.original_role_trial_status.v1','phase':phase,'closing':closing,'targets':targets,'error':error,
            'elapsed_seconds':round(time.monotonic()-began,1),'counts':counts,'completed':list(completions),
            'performance':{'message_loop':dict(loop_metrics),'preparation':dict(preparations.stats)},
            'resources':{role:cfg['frame_resource'] for role,cfg in configs.items()},
            'features':{name:configs['host'].get(name,False) for name in ('allow_death','absorption_proof','dual_target','dual_target_positions')},
            'evidence_incomplete':evidence['incomplete'],'sync_mode':args.sync_mode,'persistence':persistence_status,
            'barrier':{'combat_open':combat_open,'generation':combat_generation,'pending':None if barrier_pending is None else {'generation':barrier_pending['generation'],'resource':barrier_pending['resource'],'world_revision':barrier_pending['world_revision']},'acks':sorted(barrier_acks)},
            'worlds':{resource:ledger.summary()for resource,ledger in world.ledgers.items()},
            'encounters':world.encounter_summaries(),
            'travel':{role:{'retries':retries[role],'preparing':preparing.get(role),'retry_in_seconds':round(max(0,retry_at.get(role,0)-time.monotonic()),1)}for role in traveling},
            'network':{role:server.summary() for role,server in servers.items()},
            'remote_agent':None if remote is None else {**remote.summary(),'reconnecting':remote_reconnecting,'resumes':remote_resumes},
            'roles':{role:{'sequence':p['sequence'],'epoch':p['epoch'],'resource':p['resource'],'character':p['character'],'pose':p['pose'],'enemies':p['enemies'],'active_keys':p['active_keys'],
                'age_seconds':round(time.monotonic()-latest_at[role],2)}for role,p in latest.items()}}
    def write_status():
        try:write_json(folder/'status.json',status(),compact=True)
        except (OSError,ValueError):pass
    last_presence={};last_target_pick_key=None;last_boss_rdv_key=None
    QUIET_LOG_KINDS=frozenset({'trial_interest_state','trial_targeting_state','trial_chest_switch_debug',
        'trial_local_skill_object','trial_local_skill_destroyed','trial_remote_skill_created',
        'trial_remote_skill_destroyed','native_enemy_source_bound'})
    def save_checkpoint(best_effort=False):
        nonlocal last_checkpoint,error,closing
        if persistence is None or 'host' not in latest or 'host' in lost:return False
        if persistence.data is None and 'client' not in latest:return False
        # A periodic commit between begin_restoration and the matching
        # native_role_restored advances the bundle revision, so the still
        # unapplied plan fails complete_restoration's stale-sidecar check and
        # would abort the whole session mid-restore.
        if any(row.get('state')!='applied' for role,row in (persistence_status.get('native_restores') or {}).items()
                if role not in lost):return False
        states={role:state for role,state in latest.items()if role=='host'or role not in lost}
        try:
            result=persistence.checkpoint(world,states);last_checkpoint=time.monotonic()
            persistence_status.update({'revision':result['revision'],'generation':result['generation'],
                'ownership':result['ownership'],'character_revisions':result['character_revisions'],
                'p2_reused':result['p2_reused'],'save_untouched':result['save_untouched'],'last_error':None})
            emit_event('coordinator','role_checkpoint_committed',key=True,payload=result)
            return True
        except PermissionError:
            # The original game holds save.sav open while writing it (a statue
            # rest); the integrity read retries on the next checkpoint tick.
            last_checkpoint=time.monotonic()
            return False
        except Exception as caught:
            persistence_status['last_error']=str(caught)
            emit_event('coordinator','role_checkpoint_failed',key=True,payload={'error':str(caught)})
            if not best_effort:error=error or 'checkpoint failed: '+str(caught);closing=True
            return False
    def capture_coop_extras():
        host_extras=None;client_extras=None
        if 'host' in scripts and 'host' not in traveling and 'host' not in lost:
            try:host_extras=bounded_call(scripts['host'].exports_sync.readCharacterExtras,1.5)
            except Exception:host_extras=None
        if 'client' in scripts and 'client' not in traveling and 'client' not in lost and not remote_reconnecting:
            try:client_extras=bounded_call(scripts['client'].exports_sync.readCharacterExtras,1.5)
            except Exception:client_extras=None
        return host_extras,client_extras

    def live_client_state_for_coop():
        if 'client' in lost:return None
        cand=latest.get('client') or warm.get('client')
        if isinstance(cand,dict) and isinstance(cand.get('character'),dict) and cand.get('sequence',0)>=0:
            return cand
        return None

    def coop_restores_settled():
        return all(row.get('state')=='applied' for role,row in (persistence_status.get('native_restores') or {}).items()
            if role not in lost)

    def save_coop_auto_backup():
        nonlocal last_coop_auto_backup
        if coop_store is None or args.coop_auto_backup_seconds<=0:return False
        if 'host' not in latest or 'host' in lost or 'host' in traveling:return False
        if 'client' in traveling or 'client' in lost or remote_reconnecting:return False
        if not coop_restores_settled():return False
        client_live=live_client_state_for_coop()
        if client_live is None:return False
        host_extras,client_extras=capture_coop_extras()
        story_globals=(latest['host'].get('facts') or {}).get('story_globals')
        try:
            saved=coop_store.commit_auto_backup(
                latest['host'],client_live,
                host_extras=host_extras,client_extras=client_extras,
                world_checkpoint=world.checkpoint(),story_globals=story_globals,
                session_id=trial,host_owner_id=host_owner_id,client_owner_id=client_owner_id,
            )
            last_coop_auto_backup=time.monotonic()
            persistence_status['auto_backups']=int(persistence_status.get('auto_backups',0))+1
            persistence_status['last_auto_backup_at']=saved['saved_at']
            emit_event('coordinator','coop_auto_backup_saved',key=True,resource=saved.get('host_resource'),payload=saved)
            write_status()
            return True
        except Exception as bk_err:
            last_coop_auto_backup=time.monotonic()
            emit_event('coordinator','coop_auto_backup_failed',key=True,payload={'error':str(bk_err)})
            return False

    def save_coop_exit_backup():
        if coop_store is None or error is not None or lost:return False
        if remote is not None and remote.closed.is_set():return False
        if 'host' not in latest or not coop_restores_settled():return False
        client_live=live_client_state_for_coop()
        if client_live is None:return False
        host_extras,client_extras=capture_coop_extras()
        story_globals=(latest['host'].get('facts') or {}).get('story_globals')
        try:
            saved=coop_store.commit_exit_backup(
                latest['host'],client_live,
                host_extras=host_extras,client_extras=client_extras,
                world_checkpoint=world.checkpoint(),story_globals=story_globals,
                session_id=trial,host_owner_id=host_owner_id,client_owner_id=client_owner_id,
            )
            persistence_status['exit_backup_saved']=True
            emit_event('coordinator','coop_exit_backup_saved',key=True,resource=saved.get('host_resource'),payload=saved)
            return True
        except Exception as bk_err:
            emit_event('coordinator','coop_exit_backup_failed',key=True,payload={'error':str(bk_err)})
            return False

    def finish_rest():
        nonlocal rest_pending
        rest_pending=None
        for r_occ in configs:
            if r_occ not in traveling:
                world.end_rest(r_occ)
        for m_id,m_state in list(world.maps._maps.items()):
            if m_state.pending_reset is not None and not any(row['resting'] for row in world.maps._occupants(m_id).values()):
                m_state.pending_reset=None

    def drain(log):
        nonlocal error,closing,barrier_pending,barrier_acks,barrier_retry_at,rest_pending,initial_join_done,pre_replace_on_next_save
        for _ in range(256):
            try:role,message=events.get_nowait()
            except queue.Empty:break
            p=message.get('payload',{});kind=p.get('kind')
            if closing and kind not in('complete','probe_error','cleanup_error','trial_cleanup_requested','mask_journal_cleared')and message.get('type')!='error':
                # An authority failure ends gameplay processing. Pending entry
                # events must not repeat that failure inside the cleanup loop
                # and prevent both native adapters from acknowledging removal.
                log.write(json.dumps({'role':role,'during_cleanup':True,'message':message},allow_nan=False)+'\n');log.flush()
                continue
            if kind=='trial_state':
                state=p['state'];resource=state['resource']
                if state.get('epoch')!=epochs.get(role) or resource!=configs[role]['frame_resource'] or role in traveling:
                    continue
                previous=latest.get(role)
                if previous is not None and state.get('sequence',0)<=previous.get('sequence',-1):continue
                presence_key=(resource,state['epoch'])
                if last_presence.get(role)!=presence_key:
                    world.static_identities[resource]={row['id']for row in [*configs[role].get('markers',[]),*configs[role].get('boss_markers',[])]}
                    for changed in world.presence(role,resource,state['epoch']):
                        counts['population_refreshes']+=1
                        emit_event('coordinator','world_population_refreshed',key=True,resource=changed['resource'],world_revision=changed['world_revision'],payload=changed)
                    last_presence[role]=presence_key
                if role=='host':
                    observed=state.get('enemies',[])
                    allowed=shared_enemy_ids(world,resource,configs[role],observed)
                    allow_reg_respawn=bool(configs[role].get('regular_spawn_groups'))
                    world.observe(resource,[row for row in observed if row['id']in allowed],allow_regular_respawn=allow_reg_respawn)
                    if world.reconciliation_required(resource) and combat_open:
                        close_combat()
                        emit_event('coordinator','native_population_reconciliation_required',key=True,resource=resource,
                            local_epoch=state['epoch'],payload={'entities':world.reconciliation_required(resource)})
                    if persistence:state=persistence.filter_peer_absorption(state,world)
                latest[role]=state;warm[role]=state;latest_at[role]=time.monotonic();samples[role].append(state)
                if previous is None or any(previous.get(name)!=state.get(name) for name in ('resource','epoch','combat_generation')):
                    metric={'sequence':state.get('sequence'),'enemies':len(state.get('enemies',[])),'active_keys':len(state.get('active_keys',[]))}
                    emit_event(role,'trial_state',role=role,resource=state.get('resource'),local_epoch=state.get('epoch'),
                        combat_generation=state.get('combat_generation'),payload=metric)
                    emit_event('coordinator','peer_state_received',role=role,resource=state.get('resource'),local_epoch=state.get('epoch'),
                        combat_generation=state.get('combat_generation'),payload=metric)
                if not closing and role in servers:servers[role].publish(state)
            else:
                at=round(time.monotonic()-began,3)
                emit_event(role or 'coordinator',kind or message.get('type','native'),role=role,
                    resource=p.get('resource'),local_epoch=p.get('epoch'),peer_epoch=p.get('peer_epoch'),
                    combat_generation=p.get('combat_generation',p.get('generation')),world_revision=p.get('world_revision'),
                    payload=message,key=kind in('probe_error','cleanup_error','complete','trial_peer_absent','trial_peer_ready','native_statue_accepted','world_population_refreshed'))
                log.write(json.dumps({'role':role,'at':at,'message':message},allow_nan=False)+'\n')
                if kind not in QUIET_LOG_KINDS:
                    log.flush()
                    print(json.dumps({'role':role,'at':at,**p}if p else{'role':role,'at':at,**message}),flush=True)
            if kind=='complete':
                if p.get('reason')in('native travel','encounter rendezvous')and not closing:travel_completed[role]=p
                else:completions[role]=p;closing=True
            if kind=='trial_host_hit_committed':counts['host_hits']+=1
            if kind=='trial_hit_proposed':counts['client_hits']+=1
            if kind=='trial_client_hit_committed':counts['commits']+=1
            if kind=='trial_hit_rejected':counts['rejects']+=1
            if kind=='trial_death_observed':counts['deaths']+=1
            if kind=='trial_corpse_observed':counts['corpses']+=1
            if kind in ('trial_absorption_committed','trial_absorption_applied'):
                expected_role='host' if kind=='trial_absorption_committed' else 'client'
                if role!=expected_role:raise ValueError('absorption receipt role differs')
                if role=='host' and p.get('epoch')==epochs[role] and p.get('resource')==configs[role]['frame_resource']:
                    world.commit_absorption(p['resource'],p['target'])
                counts['absorption_commits' if expected_role=='host' else 'absorption_applied']+=1
                if persistence and p.get('epoch')==epochs[role] and p.get('resource')==configs[role]['frame_resource']:
                    receipt=persistence.record_absorption(role,p,world,p['resource'],
                        'committed' if expected_role=='host' else 'applied')
                    emit_event('coordinator','absorption_receipt_persisted',role=role,key=True,resource=p['resource'],payload=receipt)
            if kind=='trial_enemy_attack_replayed':counts['enemy_attacks_replayed']+=1
            if kind=='mask_journal':
                try:
                    identity=mask_identity(role)
                    if(p.get('program')==identity['program']and p.get('dat')==identity['dat_sha256']
                       and p.get('resource')==identity['frame_resource']and p.get('epoch')==epochs[role]):
                        mask_journals[role].record(identity,p['snapshot'])
                except(JournalFault,KeyError,TypeError)as fault:
                    emit_event('coordinator','mask_journal_rejected',role=role,payload={'error':str(fault)})
            if kind=='mask_journal_cleared':
                try:mask_journals[role].clear(mask_identity(role))
                except(JournalFault,KeyError,TypeError):pass
            if kind=='native_encounter_entry':
                if role not in configs or p.get('epoch')!=epochs[role] or p.get('resource')!=configs[role]['frame_resource'] or type(p.get('inside')) is not bool:
                    raise ValueError('encounter entry belongs to another native lifetime')
                observation_id=encounter_runtime_id(trial,role,epochs[role],p['resource'],'entry',p['observation_id'])
                world.observe_encounter_entry(p['resource'],p['encounter_id'],role,p['inside'],observation_id)
                summary=world.encounter_summary(p['resource'],p['encounter_id'])
                if summary['phase']=='dormant' and summary['start_request'] is None and p['inside']:
                    requested=world.request_encounter_start(p['resource'],p['encounter_id'],role,
                        encounter_runtime_id(trial,role,epochs[role],p['resource'],'request',p['encounter_id']))
                    summary=world.encounter_summary(p['resource'],p['encounter_id'])
                    emit_event('coordinator','encounter_start_admitted',key=True,resource=p['resource'],payload=requested)
                if summary['phase']=='awaiting_entry' and configs[role].get('encounter_rendezvous'):
                    target=next(name for name in configs if name not in summary['inside'])
                    key=(p['resource'],p['encounter_id'])
                    if key not in rendezvous_pending:
                        profile=next(row for row in configs[role]['encounters']if row['encounter_id']==p['encounter_id'])
                        gate=profile['native_plan']['entry'];mid=(gate['min_x_exclusive']+gate['max_x_exclusive'])//2
                        x=max(gate['min_x_exclusive']+1,min(gate['max_x_exclusive']-1,p['x']+(64 if p['x']<mid else -64)))
                        command={'session_id':trial,'command_id':'rendezvous:'+role+':'+str(epochs[role])+':'+p['encounter_id'],
                            'target_role':target,'resource':p['resource'],'encounter_id':p['encounter_id'],'x':x,'y':p['y']}
                        rendezvous_pending[key]={**command,'sent_epochs':{}}
                        emit_event('coordinator','encounter_rendezvous_requested',role=target,key=True,resource=p['resource'],payload=command)
            if kind=='native_encounter_applied':
                command=encounter_commands.get(p.get('command_id'))
                if role not in configs or command is None or p.get('epoch')!=epochs[role] or p.get('resource')!=command['resource'] or any(
                        p.get(name)!=command[name] for name in ('encounter_id','transition','generation')):
                    raise ValueError('stale or unknown encounter application receipt')
                encounter_acks.setdefault(p['command_id'],{})[role]=p
                if role=='host'and(role in native_command_roles(command,configs)):
                    result=confirm_encounter_application(world,trial,p['resource'],epochs[role],command,p,configs[role]['encounters'])
                    emit_event('coordinator','encounter_transition_committed',role='host',key=True,resource=p['resource'],
                        local_epoch=epochs[role],payload={'command_id':p['command_id'],'transition':command['transition'],'result':result})
                emit_event('coordinator','encounter_application_confirmed',key=True,resource=p['resource'],payload=p)
            if kind=='rescue_prelude_released':
                command=rescue_commands.get(p.get('command_id'))
                if role not in configs or command is None or p.get('epoch')!=epochs[role] or p.get('resource')!=command['resource'] or p.get('encounter_id')!=command['encounter_id'] or p.get('generation')!=command['generation']:
                    raise ValueError('stale or unknown rescue prelude receipt')
                rescue_acks.setdefault(p['command_id'],{})[role]=p
                emit_event('coordinator','rescue_prelude_released',role=role,key=True,resource=p['resource'],
                    local_epoch=epochs[role],payload={'command_id':p['command_id'],'encounter_id':p['encounter_id'],
                    'groups':p.get('groups'),'duplicate':p.get('duplicate') is True})
            if kind=='trial_shared_grant':
                from tools.shared_grant_profile import host_grant
                command=host_grant(p, trial) if role=='host' else None
                if command and command['command_id'] not in shared_grants:
                    shared_grants[command['command_id']]=command
                    emit_event('coordinator','shared_grant_observed',role='host',key=True,resource=command['resource'],
                        payload={'command_id':command['command_id'],'index':command['index'],'operation':command['operation'],'delta':command['delta']})
                    record_chest_entitlement(command)
            if kind=='trial_chest_switches':
                if role=='host' and isinstance(p.get('indexes'),list):
                    learned=[i for i in p['indexes'] if type(i) is int and 0<=i<=1104]
                    if learned and not set(learned)<=chest_switches_learned:
                        chest_switches_learned.update(learned);chest_switches_sent_epoch=None
                        emit_event('coordinator','chest_switches_learned',role='host',key=True,resource=p.get('resource'),
                            payload={'indexes':sorted(chest_switches_learned)})
            if kind=='trial_shared_grant_applied':
                command_id=p.get('command_id')
                command=shared_grants.get(command_id)
                if role=='client' and command is not None and p.get('session_id')==trial and \
                        p.get('epoch')==epochs['client'] and p.get('index')==command['index']:
                    shared_grant_acks[command_id]=epochs['client']
                    emit_event('coordinator','shared_grant_applied',role='client',key=True,resource=p.get('resource'),
                        payload={'command_id':command_id,'index':p.get('index'),'wrote':p.get('wrote') is True})
            if kind=='native_live_outcome_noted':
                command=live_outcomes.get(p.get('command_id'))
                if role not in configs or command is None or p.get('outcome')!='noted' or p.get('epoch')!=epochs[role] or p.get('resource')!=command['resource'] or p.get('encounter_id')!=command['encounter_id'] or p.get('generation')!=command['generation'] or p.get('transition')!='players_defeated':
                    raise ValueError('stale or unknown live rescue note')
                live_acks.setdefault(p['command_id'],{})[role]=p
                emit_event('coordinator','live_rescue_noted',role=role,key=True,resource=p['resource'],
                    local_epoch=epochs[role],payload={'command_id':p['command_id'],'encounter_id':p['encounter_id'],'phase':p.get('phase')})
            if kind=='native_encounter_apply_failed':
                error=error or 'native encounter application failed: '+str(p)
            if kind=='native_encounter_transition':
                if role!='host' or not configs['host'].get('encounter_events') or p.get('epoch')!=epochs['host'] or p.get('map_incarnation')!=epochs['host'] or p.get('resource')!=configs['host']['frame_resource']:
                    raise ValueError('encounter event belongs to another authority/lifetime')
                if not isinstance(p.get('event_id'),str) or not p['event_id'] or p.get('transition') not in ('start','boss_defeated','players_defeated','dialogue_completed'):
                    raise ValueError('invalid native encounter transition')
                # 13605 already ran on the host because its own conditions passed.
                # Remember the fight is over so a reconnect does not spawn
                # another boss. Do not replay the group, and do not read 499.
                if p['transition']=='players_defeated':
                    result=world.observe_encounter_native(p['resource'],p['encounter_id'],
                        {'event_id':encounter_runtime_id(trial,role,epochs[role],p['resource'],'native',p['event_id']),
                         'source_group':p['source_group'],'map_incarnation':p['map_incarnation']})
                    close_combat()
                    command_id='live-rescue:'+p['event_id']
                    if command_id not in live_outcomes:
                        live_outcomes[command_id]={'session_id':trial,'resource':p['resource'],
                            'host_epoch':epochs['host'],'client_epoch':epochs['client'],'generation':result['revision'],
                            'command_id':command_id,'encounter_id':p['encounter_id'],'transition':'players_defeated'}
                    emit_event('coordinator','rescue_settlement_observed',role='host',key=True,resource=p['resource'],
                        local_epoch=p['epoch'],payload={'event_id':p['event_id'],'encounter_id':p['encounter_id'],
                        'source_group':p['source_group'],'replayed':False,'command_id':command_id,'result':result})
                    continue
                rematch_group=p.get('rematch_source_group')
                if rematch_group is not None:
                    allowed_rematch={row['source_group'] for row in configs['host'].get('encounter_rematch_applications',[])
                                     if row.get('encounter_id')==p['encounter_id']}
                    if p['transition']!='start' or type(rematch_group) is not int or rematch_group not in allowed_rematch:
                        raise ValueError('invalid native encounter rematch source group')
                is_rematch=p['transition']=='start' and (rematch_group is not None or ':rematch:' in str(p.get('event_id','')))
                result=world.observe_encounter_native(p['resource'],p['encounter_id'],
                    {'event_id':encounter_runtime_id(trial,role,epochs[role],p['resource'],'native',p['event_id']),
                     'source_group':p['source_group'],'map_incarnation':p['map_incarnation']},
                    adopt_existing=p['transition']=='start',rematch=is_rematch)
                if is_rematch:
                    rematched_encounters.add((p['resource'],p['encounter_id']))
                if p['event_id'] not in encounter_commands:
                    close_combat()
                    if is_rematch:
                        for old_id in [cid for cid,cmd in encounter_commands.items()
                                       if cmd.get('resource')==p['resource'] and cmd.get('encounter_id')==p['encounter_id']]:
                            encounter_commands.pop(old_id,None)
                            encounter_acks.pop(old_id,None)
                    command={'session_id':trial,'resource':p['resource'],
                        'host_epoch':epochs['host'],'client_epoch':epochs['client'],'generation':result['revision'],
                        'command_id':p['event_id'],'encounter_id':p['encounter_id'],'transition':p['transition']}
                    if rematch_group is not None:
                        command['source_group']=rematch_group
                    encounter_commands[p['event_id']]=command
                    if p['transition']=='dialogue_completed':
                        completed_dialogues[(p['resource'],p['encounter_id'])]=command
                emit_event('coordinator','encounter_transition_committed',role='host',key=True,resource=p['resource'],
                    local_epoch=p['epoch'],payload={'event_id':p['event_id'],'encounter_id':p['encounter_id'],
                    'transition':p['transition'],'result':result})
            if kind=='native_role_restored':
                restore=configs.get(role,{}).get('role_restore')
                if persistence is not None:
                    if restore is None or p.get('native_epoch')!=1 or epochs.get(role)!=1 or p.get('restore_id')!=restore['plan']['restore_id']:
                        raise ValueError('native restoration receipt belongs to another lifetime')
                    evidence={name:p.get(name)for name in ('restore_id','native_epoch','completed','source_groups')}
                    receipt=persistence.complete_restoration(restore['plan'],p.get('readback'),evidence)
                    persistence_status['native_restores'][role]=receipt
                    emit_event('coordinator','native_role_restore_applied',role=role,key=True,resource=configs[role]['frame_resource'],local_epoch=1,payload=receipt)
                elif coop_store is not None and role in coop_restore_plans:
                    if restore is None or p.get('native_epoch')!=1 or epochs.get(role)!=1 or p.get('restore_id')!=restore['plan']['restore_id']:
                        raise ValueError('native restoration receipt belongs to another lifetime')
                    evidence={name:p.get(name)for name in ('restore_id','native_epoch','completed','source_groups')}
                    receipt=coop_store.verify_restoration(restore['plan'],p.get('readback'),evidence)
                    persistence_status['native_restores'][role]=receipt
                    emit_event('coordinator','native_role_restore_applied',role=role,key=True,resource=configs[role]['frame_resource'],local_epoch=1,payload=receipt)
                    write_status()
                else:
                    raise ValueError('native restoration receipt belongs to another lifetime')
            if kind=='native_role_restore_failed':error=error or 'native role restoration failed: '+str(p.get('error'))
            if kind=='native_encounter_rendezvous_applied' and role=='client' and p.get('encounter_id')=='initial-join':
                initial_join_done=True
                emit_event('coordinator','initial_join_rendezvous_settled',role='client',key=True,resource=p.get('resource'),local_epoch=epochs.get('client'),payload={'x':p.get('x'),'y':p.get('y')})
            if kind=='host_game_saved' and role=='host' and coop_store is not None:
                if p.get('epoch')==epochs.get('host') and 'host' in latest:
                    host_extras,client_extras=capture_coop_extras()
                    client_live=live_client_state_for_coop()
                    story_globals=(latest['host'].get('facts') or {}).get('story_globals')
                    try:
                        if pre_replace_on_next_save:
                            coop_store.commit_pre_replace_backup('character_mode_replace')
                            pre_replace_on_next_save=False
                        saved=coop_store.commit_host_save(
                            latest['host'],
                            client_live,
                            host_extras=host_extras,
                            client_extras=client_extras,
                            world_checkpoint=world.checkpoint(),
                            story_globals=story_globals,
                            host_sandbox_dir=args.host_sandbox_dir,
                            session_id=trial,
                            host_owner_id=host_owner_id,
                            client_owner_id=client_owner_id,
                        )
                        persistence_status['host_saves']=int(persistence_status.get('host_saves',0))+1
                        persistence_status['revision']=saved['revision']
                        persistence_status['last_host_save_at']=saved['saved_at']
                        persistence_status['p1_level']=saved['p1_level']
                        persistence_status['p2_level']=saved['p2_level']
                        persistence_status['last_error']=None
                        emit_event('coordinator','coop_slot_saved',role='host',key=True,resource=p.get('resource'),local_epoch=epochs.get('host'),payload=saved)
                        print_event(json.dumps({'kind':'coop_slot_saved',**saved},ensure_ascii=False),flush=True)
                        write_status()
                    except Exception as save_err:
                        persistence_status['last_error']=str(save_err)
                        emit_event('coordinator','coop_slot_save_failed',role='host',key=True,resource=p.get('resource'),payload={'error':str(save_err)})
                        write_status()
            if kind=='client_game_saved' and role=='client':
                # Client saving in-game saves ONLY Client's own native save; NEVER touch coop_store.
                persistence_status['client_saves']=int(persistence_status.get('client_saves',0))+1
                persistence_status['last_client_save_at']=datetime.now(timezone.utc).isoformat()
                emit_event('coordinator','client_own_save_recorded',role='client',key=True,resource=p.get('resource'),local_epoch=epochs.get('client'),
                    payload={'client_saves':persistence_status['client_saves']})
                write_status()
            if kind=='native_statue_accepted':
                if role not in configs or p.get('epoch')!=epochs[role] or p.get('resource')!=configs[role]['frame_resource']:
                    emit_event('coordinator','stale_statue_ignored',role=role,key=True,resource=p.get('resource'),local_epoch=p.get('epoch'),payload=p)
                    continue
                close_combat();world.end_rest(role)
                refreshed_rows=world.rest(role,p['resource'],p['epoch'],p.get('serial'))
                for changed in refreshed_rows:
                    counts['population_refreshes']+=1
                    emit_event('coordinator','world_population_refreshed',key=True,resource=changed['resource'],world_revision=changed['world_revision'],payload=changed)
                if world.maps.reset_deferred(map_id(p['resource'])):
                    rest_pending={'initiator':role,'resource':p['resource'],'epochs':dict(epochs),'at':time.monotonic()}
                else:
                    finish_rest()
            if kind=='trial_snapshot_applied':
                expected={'generation','resource','world_revision','population_epoch','checksum','host_epoch','client_epoch','session_id'}
                if barrier_pending is not None and all(p.get(name)==barrier_pending.get(name)for name in expected):barrier_acks[role]=p
                else:
                    mismatched=[] if barrier_pending is None else [name for name in sorted(expected)if p.get(name)!=barrier_pending.get(name)]
                    print(json.dumps({'kind':'stale_snapshot_ack','role':role,'mismatched':mismatched,'pending':barrier_pending is not None}),flush=True)
                    emit_event('coordinator','stale_snapshot_ack',role=role,key=True,payload={'ack':p,'mismatched':mismatched})
            if kind=='trial_snapshot_failed':
                if barrier_epoch is not None:barrier_epoch.fail(p.get('error','snapshot failed'))
                barrier_pending=None;barrier_acks={};barrier_retry_at=time.monotonic()+0.5
            if kind in ('trial_enemy_attack_snapshot_required','trial_hit_snapshot_required','trial_combat_snapshot_required') and not closing:
                close_combat();barrier_pending=None;barrier_acks={};barrier_retry_at=0
            if kind=='host_original_attack_replayed':counts['native_replays']+=1
            if kind=='host_attack_native_hit'and role=='host'and p.get('owner')=='p2':counts['host_p2_hits']+=1
            if message.get('type')=='error'or kind in('probe_error','cleanup_error'):error=error or str(message)
    def notify_presence(source,present,peer_state=None):
        target='client' if source=='host' else 'host'
        if target not in scripts:return False
        command={'present':present,'role':source,'resource':configs[source]['frame_resource'],'epoch':epochs[source]}
        if peer_state is not None:command['peer_state']=minimal_peer_state(peer_state)
        try:
            scripts[target].exports_sync.presence(command)
            print_event(json.dumps({'kind':'presence_sent','source':source,'target':target,'present':present,
                'resource':configs[source]['frame_resource'],'epoch':epochs[source],
                'warm_peer':peer_state is not None,'at':round(time.monotonic()-began,3)},separators=(',',':')),flush=True)
            emit_event('coordinator','presence_sent',role=target,key=True,resource=configs[source]['frame_resource'],local_epoch=epochs[source],peer_epoch=epochs[source],combat_generation=combat_generation,payload=command)
            return True
        except Exception as caught:
            print_event(json.dumps({'kind':'presence_error','source':source,'target':target,'error':str(caught),'at':round(time.monotonic()-began,3)}),flush=True)
            return False
    def _is_remote_drop(role,caught=None):
        return role=='client' and remote is not None and (remote_reconnecting or remote.closed.is_set())
    def _is_script_gone(caught):
        msg=str(caught).lower()
        return 'script has been destroyed' in msg or 'script is destroyed' in msg
    def safe_script_call(role,method,*call_args):
        script=scripts.get(role)
        if script is None:return False
        if _is_remote_drop(role):return False
        try:
            getattr(script.exports_sync,method)(*call_args)
            return True
        except Exception as caught:
            if _is_remote_drop(role,caught) or (_is_script_gone(caught) and (role in travel_completed or role in traveling)):
                return False
            raise
    def send_initial_join_rendezvous():
        nonlocal initial_join_done,initial_join_wait_started,initial_join_last_probe,initial_join_wait_reason
        if initial_join_done or args.sync_mode!='coop':return
        host_cfg=configs.get('host') or {}
        if not host_cfg.get('encounter_rendezvous'):return
        if 'host' not in latest or 'client' not in latest or 'client' not in scripts:return
        if 'host' in traveling or 'client' in traveling:return
        client_restore=(persistence_status.get('native_restores') or {}).get('client')
        if client_restore is not None and client_restore.get('state')!='applied':return
        if latest['host'].get('epoch')!=epochs.get('host') or latest['client'].get('epoch')!=epochs.get('client'):return
        host_res=latest['host'].get('resource');client_res=latest['client'].get('resource')
        if host_res!=host_cfg.get('frame_resource') or not isinstance(host_res,int) or not 9<=host_res<=14:return
        htarget=latest['host'].get('target_pose') or {};hpose=latest['host'].get('pose') or {}
        ctarget=latest['client'].get('target_pose') or {};cpose=latest['client'].get('pose') or {}
        hx=htarget.get('body_x',hpose.get('x'));hy=htarget.get('body_y',hpose.get('y'))
        cx=ctarget.get('body_x',cpose.get('x'));cy=ctarget.get('body_y',cpose.get('y'))
        if hx is None or hy is None or cx is None or cy is None:return
        hx=int(round(hx));hy=int(round(hy));cx=int(round(cx));cy=int(round(cy))
        if client_res==host_res and abs(hx-cx)<=96 and abs(hy-cy)<=96:
            initial_join_done=True
            emit_event('coordinator','initial_join_rendezvous_settled',role='client',key=True,resource=host_res,local_epoch=epochs['client'],payload={'x':cx,'y':cy,'already_beside_host':True})
            return
        if epochs['client'] in initial_join_sent_epochs:return
        spawn_x,spawn_y=hx,hy
        now=time.monotonic()
        if 'host' in scripts and now-initial_join_last_probe>=0.15:
            initial_join_last_probe=now
            safe_info=None
            try:safe_info=bounded_call(scripts['host'].exports_sync.readSafeSpawn,0.5)
            except Exception:safe_info=None
            if isinstance(safe_info,dict):
                if safe_info.get('safe'):
                    spawn_x=int(round(safe_info.get('x',hx)))
                    spawn_y=int(round(safe_info.get('y',hy)))
                    last_safe_host_pos[host_res]=(spawn_x,spawn_y)
                elif safe_info.get('in_cutscene') or safe_info.get('hp',1)<=0:
                    reason='cutscene' if safe_info.get('in_cutscene') else 'host_down'
                    if initial_join_wait_reason!=reason:
                        initial_join_wait_reason=reason
                        emit_event('coordinator','initial_join_waiting_safe_spawn',role='client',key=True,resource=host_res,payload={'reason':reason})
                    return
                else:
                    if initial_join_wait_started is None:initial_join_wait_started=now
                    if now-initial_join_wait_started<5.0:
                        if initial_join_wait_reason!='airborne':
                            initial_join_wait_reason='airborne'
                            emit_event('coordinator','initial_join_waiting_safe_spawn',role='client',key=True,resource=host_res,payload={'reason':'airborne'})
                        return
                    if host_res in last_safe_host_pos:
                        spawn_x,spawn_y=last_safe_host_pos[host_res]
        elif 'host' in scripts and initial_join_wait_reason is not None:
            return
        command={
            'session_id':trial,
            'command_id':f"initial-join:{epochs['host']}:{epochs['client']}:{host_res}",
            'target_role':'client',
            'resource':host_res,
            'encounter_id':'initial-join',
            'x':spawn_x,
            'y':spawn_y,
        }
        if not safe_script_call('client','rendezvous',command):return
        initial_join_sent_epochs.add(epochs['client'])
        emit_event('coordinator','initial_join_rendezvous_sent',role='client',key=True,resource=host_res,local_epoch=epochs['client'],payload=command)
    def send_rendezvous():
        for key,pending in list(rendezvous_pending.items()):
            role=pending['target_role']
            state=world.encounter_summary(pending['resource'],pending['encounter_id'])
            if state['phase']!='awaiting_entry'or role in state['inside']:
                del rendezvous_pending[key];continue
            if role not in scripts or role in traveling or pending['sent_epochs'].get(role)==epochs[role]:continue
            if latest.get(role,{}).get('epoch')!=epochs[role]:continue
            command={name:value for name,value in pending.items()if name!='sent_epochs'}
            if not safe_script_call(role,'rendezvous',command):continue
            pending['sent_epochs'][role]=epochs[role]
            emit_event('coordinator','encounter_rendezvous_sent',role=role,key=True,resource=command['resource'],local_epoch=epochs[role],payload=command)
    def send_normal_boss_rendezvous():
        if 'host'not in latest or 'client'not in latest or 'client'not in scripts or 'client'in traveling:return
        host_cfg=configs.get('host')or{}
        if not host_cfg.get('encounter_rendezvous'):return
        host_res=latest['host'].get('resource')
        if host_res!=host_cfg.get('frame_resource')or latest['host'].get('epoch')!=epochs.get('host'):return
        if latest['client'].get('epoch')!=epochs.get('client'):return
        boss_by_id={b['boss_id']:b for b in host_cfg.get('normal_bosses',[])}
        if not boss_by_id:return
        hpose=latest['host'].get('pose') or {};cpose=latest['client'].get('pose') or {}
        if 'x'not in hpose or 'y'not in hpose or 'x'not in cpose or 'y'not in cpose:return
        client_res=latest['client'].get('resource')
        for e in latest['host'].get('enemies',[]):
            spawn=e.get('spawn') or {}
            if spawn.get('kind')!='normal_boss' or e.get('hp',0)<=0:continue
            bstate=e.get('boss_state') or {}
            # Never pull Client into an arena while Host is still inside an intro
            # cutscene (notably R13 Yuris G13167 briefly sets Flag[31]=ON during
            # the scripted intro clash while OI 26.Flag[22] is still ON).
            if bstate.get('in_cutscene'):continue
            active_combat=((e.get('flags',0)&0x80000000)!=0) or bool(bstate.get('gate_locked'))
            if not active_combat:continue
            boss=boss_by_id.get(spawn.get('parent_id'))
            if not boss:continue
            arena=boss['arena']
            cx,cy=cpose['x'],cpose['y']
            outside=(client_res!=host_res) or cx<arena['min_x']-32 or cx>arena['max_x']+32 or cy<arena['min_y']-64 or cy>arena['max_y']+64
            if not outside:continue
            key=(epochs['client'],host_res,boss['boss_id'],e['id'])
            if key in normal_boss_rendezvous_sent:continue
            hx=int(round(hpose['x']));hy=int(round(hpose['y']))
            rx=max(arena['min_x']+48,min(arena['max_x']-48,hx))
            ry=max(arena['min_y']+16,min(arena['max_y']-16,hy))
            command={'session_id':trial,'command_id':f"boss-rendezvous:{epochs['host']}:{epochs['client']}:{boss['boss_id']}:{e['id']}",
                'target_role':'client','resource':host_res,'encounter_id':boss['boss_id'],'x':rx,'y':ry}
            if not safe_script_call('client','rendezvous',command):break
            normal_boss_rendezvous_sent.add(key)
            emit_event('coordinator','normal_boss_rendezvous_sent',role='client',key=True,resource=host_res,local_epoch=epochs['client'],payload=command)
            break
    def send_encounter_commands(force=False):
        nonlocal encounter_retry_at
        for command in resumed_encounter_starts(world,trial,configs,latest,epochs,encounter_commands,rematched_encounters):
            if command['command_id']not in encounter_commands:
                close_combat();encounter_commands[command['command_id']]=command
                emit_event('coordinator','encounter_reconstruction_requested',key=True,resource=command['resource'],payload=command)
        now=time.monotonic()
        if now<encounter_retry_at and not force:return False
        sent=0
        for command_id,base in encounter_commands.items():
            roles=native_command_roles(base,configs)
            for role in encounter_recipients(base,roles,epochs,completed_dialogues):
                if role not in scripts or role in traveling or base['resource']!=configs[role]['frame_resource']:continue
                # A rematch never sends the first fight's live settlement, so
                # its dialogue must not wait for that settlement's receipt.
                if (base.get('transition')=='dialogue_completed'
                        and (base['resource'],base['encounter_id']) not in rematched_encounters
                        and any(item.get('encounter_id')==base['encounter_id'] and item.get('resource')==base['resource'] for item in live_outcomes.values())):
                    noted=any(item.get('encounter_id')==base['encounter_id'] and item.get('resource')==base['resource'] and live_acks.get(item_id,{}).get(role,{}).get('epoch')==epochs[role] for item_id,item in live_outcomes.items())
                    if not noted:continue
                ack=encounter_acks.get(command_id,{}).get(role)
                if ack and ack.get('epoch')==epochs[role]:continue
                command={**base,'host_epoch':epochs['host'],'client_epoch':epochs['client']}
                if not safe_script_call(role,'encounter',command):continue
                emit_event('coordinator','encounter_command_sent',role=role,resource=command['resource'],
                    local_epoch=epochs[role],peer_epoch=epochs['host'if role=='client'else'client'],payload=command)
                sent+=1
        encounter_retry_at=now+0.5
        return sent>0
    def send_live_outcomes(force=False):
        nonlocal live_retry_at
        now=time.monotonic()
        if now<live_retry_at and not force:return False
        sent=0
        for command_id,base in live_outcomes.items():
            if (base['resource'],base['encounter_id']) in rematched_encounters:continue
            for role in encounter_recipients(base,('host','client'),epochs,completed_dialogues):
                if role not in scripts or role in traveling or base['resource']!=configs[role]['frame_resource']:continue
                ack=live_acks.get(command_id,{}).get(role)
                if ack and ack.get('epoch')==epochs[role]:continue
                command={**base,'host_epoch':epochs['host'],'client_epoch':epochs['client']}
                if not safe_script_call(role,'liveOutcome',command):continue
                emit_event('coordinator','live_rescue_note_sent',role=role,resource=command['resource'],
                    local_epoch=epochs[role],payload=command)
                sent+=1
        live_retry_at=now+0.5
        return sent>0
    def world_unique_groups():
        guard=configs.get('host',{}).get('world_fact_guard') or {}
        return {g['source_group'] for g in guard.get('groups',[])}
    def record_chest_entitlement(command):
        # A world-unique chest opens once on the host; both players nevertheless
        # earn a permanent usage right. The numeric pickup still crosses by the
        # shared-grant channel; this is the durable qualification record.
        if persistence is None or command.get('source_group') is None:return
        if command['source_group'] not in world_unique_groups():return
        key='%d:%d'%(command['resource'],command['source_group'])
        result=persistence.store.open_unique('chest:'+key,'world_unique:'+key,['p1','p2'],'open:'+key)
        emit_event('coordinator','chest_entitlement_recorded',role='host',key=True,resource=command['resource'],
            payload={'chest_id':'chest:'+key,'rights':result['rights']})
    def regrant_client_chests():
        # Late join / re-attach: idempotently confirm P2's qualification for every
        # already-opened world-unique chest. A stable command keeps this a no-op
        # once the right exists; the container is never reopened.
        if persistence is None:return
        for chest in persistence.store.shared_chests():
            # The command cache replays the original result (granted_now stays
            # True forever), so gate on the durable right itself to keep re-attach
            # a silent no-op once P2 is qualified.
            if persistence.store.has_right(chest['chest_id'],'p2'):continue
            result=persistence.store.grant_entitlement(chest['chest_id'],chest['reward_id'],'p2','rejoin:'+chest['chest_id'])
            if result['granted_now']:
                emit_event('coordinator','chest_right_regranted',role='client',key=True,payload=result)
    def send_chest_switches():
        nonlocal chest_switches_sent_epoch
        if not chest_switches_learned or 'client' not in scripts or 'client' in traveling:return
        if chest_switches_sent_epoch==epochs['client']:return
        indexes=sorted(chest_switches_learned)
        if not safe_script_call('client','chestSwitches',{'indexes':indexes}):return
        chest_switches_sent_epoch=epochs['client']
        emit_event('coordinator','chest_switches_sent',role='client',key=True,local_epoch=epochs['client'],payload={'indexes':indexes})
    def send_shared_grants(force=False):
        nonlocal shared_grant_retry_at
        now=time.monotonic()
        if now<shared_grant_retry_at and not force:return False
        sent=0
        if 'client' in scripts and 'client' not in traveling and latest.get('client',{}).get('epoch')==epochs.get('client'):
            for command_id,base in list(shared_grants.items()):
                ack_epoch=shared_grant_acks.get(command_id)
                if command_id.startswith('grant:map:'):
                    # Permanent map rights belong to every client incarnation;
                    # an older epoch's ack must not silence a re-attach.
                    if ack_epoch==epochs['client']:continue
                elif ack_epoch is not None:continue
                # An add must apply exactly once. Bind it to the client incarnation
                # it first reached; drop it if the client re-incarnated before the
                # ack. A set is idempotent (never lowers a cell) and may be replayed.
                bound=base.get('client_epoch')
                if base['operation']=='add' and bound is not None and bound!=epochs['client']:
                    del shared_grants[command_id]
                    emit_event('coordinator','shared_grant_dropped_stale',role='client',key=True,resource=base['resource'],
                        local_epoch=epochs['client'],payload={'command_id':command_id,'bound_epoch':bound})
                    continue
                command={**base,'host_epoch':epochs['host'],'client_epoch':epochs['client']}
                if not safe_script_call('client','sharedGrant',command):continue
                shared_grants[command_id]=command
                emit_event('coordinator','shared_grant_sent',role='client',resource=command['resource'],
                    local_epoch=epochs['client'],payload={'command_id':command_id,'index':command['index'],'operation':command['operation'],'delta':command['delta']})
                sent+=1
        shared_grant_retry_at=now+0.5
        return sent>0
    def send_rescue_preludes(force=False):
        nonlocal rescue_retry_at
        if all(time.monotonic()-latest_at.get(role,0)<2 for role in configs):
            for command in rescue_prelude_commands(world,trial,configs,latest,epochs,samples,rescue_commands,rematched_encounters):
                if command['command_id']not in rescue_commands:
                    rescue_commands[command['command_id']]=command
                    emit_event('coordinator','rescue_prelude_requested',key=True,resource=command['resource'],payload=command)
        now=time.monotonic()
        if now<rescue_retry_at and not force:return False
        sent=0
        for command_id,base in rescue_commands.items():
            if (base['resource'],base['encounter_id']) in rematched_encounters:continue
            for role in encounter_recipients(base,rescue_prelude_roles(configs),epochs,completed_dialogues):
                if role not in scripts or role in traveling or base['resource']!=configs[role]['frame_resource']:continue
                ack=rescue_acks.get(command_id,{}).get(role)
                if ack and ack.get('epoch')==epochs[role]:continue
                command={**base,'host_epoch':epochs['host'],'client_epoch':epochs['client']}
                if not safe_script_call(role,'rescuePrelude',command):continue
                emit_event('coordinator','rescue_prelude_sent',role=role,resource=command['resource'],
                    local_epoch=epochs[role],payload=command)
                sent+=1
        rescue_retry_at=now+0.5
        return sent>0
    def open_combat():
        nonlocal combat_open,combat_generation,combat_resource,combat_world_revision
        nonlocal barrier_epoch,barrier_pending,barrier_acks,barrier_retry_at,barrier_serial
        if combat_open or set(latest)!={'host','client'} or any(role in traveling for role in configs):return False
        a,b=latest['host'],latest['client'];resource=a.get('resource')
        if resource is None or resource!=b.get('resource') or time.monotonic()<barrier_retry_at or not world.can_open(resource):return False
        if any(world.encounter_summary(resource,p['encounter_id'])['phase']=='aftermath'for p in configs['host'].get('encounters',[])):
            return False  # Native rescue/dialogue owns poses and HP during the cutscene.
        for command_id,command in encounter_commands.items():
            if command['resource']!=resource:continue
            required=encounter_recipients(command,native_command_roles(command,configs),epochs,completed_dialogues)
            if any(encounter_acks.get(command_id,{}).get(role,{}).get('epoch')!=epochs[role]for role in required):return False
            if command['transition']=='start'and world.encounter_summary(resource,command['encounter_id'])['phase']=='combat':
                profile=next(p for p in configs['host']['encounters']if p['encounter_id']==command['encounter_id'])
                if any(not encounter_bodies_ready(profile,encounter_acks[command_id][role],latest[role])for role in required):return False
        identity={'session_id':trial,'host_epoch':epochs['host'],'client_epoch':epochs['client']}
        if barrier_pending is not None:
            if set(barrier_acks)=={'host','client'}:
                bindings={}
                try:
                    expected_ids=set(barrier_pending['entity_ids'])
                    static_ids={m['id']for m in [*configs['host'].get('markers',[]),*configs['host'].get('boss_markers',[])]}
                    required_dynamic={eid for eid in (expected_ids-static_ids) if not eid.startswith('dynamic:boss:')}
                    for role,row in barrier_acks.items():
                        role_bindings={}
                        for item in row.get('bound',[]):
                            if not isinstance(item,dict) or not isinstance(item.get('id'),str)or item['id']in role_bindings:raise ValueError('invalid/duplicate bound entity')
                            role_bindings[item['id']]={'slot':int(item['slot']),'creation_id':int(item['creation_id'])}
                        if not set(role_bindings).issubset(expected_ids):raise ValueError('unexpected snapshot binding entity')
                        if not required_dynamic.issubset(role_bindings):raise ValueError('snapshot bindings differ between roles')
                        for entity,binding in role_bindings.items():bindings[role+':'+entity]=binding
                    barrier_epoch.bindings_ready(bindings)
                    barrier_epoch.snapshot_applied(barrier_pending['world_revision'],barrier_pending['checksum'])
                    barrier_epoch.acknowledge();barrier_epoch.open()
                    for role in configs:
                        scripts[role].exports_sync.combat({'open':True,**identity,'generation':barrier_pending['generation'],
                            'resource':resource,'world_revision':barrier_pending['world_revision']})
                    world.complete_native_baseline(resource,epochs['host'])
                    combat_open=True;combat_generation=barrier_pending['generation']
                    combat_resource=resource;combat_world_revision=barrier_pending['world_revision']
                    emit_event('coordinator','combat_open_sent',key=True,resource=resource,
                        combat_generation=combat_generation,world_revision=combat_world_revision,
                        payload={'roles':list(configs),'bindings':len(bindings),'barrier':barrier_epoch.summary()})
                    print_event(json.dumps({'kind':'combat_open_sent','generation':combat_generation,'resource':resource,
                        'world_revision':combat_world_revision,'bindings':len(bindings),'at':round(time.monotonic()-began,3)}),flush=True)
                    emit_event('coordinator','combat_ready',key=True,resource=resource,combat_generation=combat_generation,
                        world_revision=combat_world_revision,payload={'bindings':len(bindings),'native_acks':sorted(barrier_acks)})
                    barrier_pending=None;barrier_acks={};return True
                except Exception as caught:
                    for role in configs:
                        if role in scripts:
                            try:scripts[role].exports_sync.combat({'open':False,**identity,'generation':barrier_pending['generation'],'resource':resource,'world_revision':barrier_pending['world_revision']})
                            except Exception:pass
                    print_event(json.dumps({'kind':'barrier_failed_debug','error':str(caught),'at':round(time.monotonic()-began,3)}),flush=True)
                    barrier_epoch.fail(str(caught));barrier_pending=None;barrier_acks={}
                    barrier_retry_at=time.monotonic()+0.5
                    emit_event('coordinator','barrier_failed',key=True,resource=resource,payload={'error':str(caught)})
                    return False
            if time.monotonic()>barrier_pending['deadline']:
                barrier_epoch.fail('snapshot ack timeout');barrier_pending=None;barrier_acks={}
                barrier_retry_at=time.monotonic()+0.5
                emit_event('coordinator','barrier_timeout',key=True,resource=resource,payload={})
            return False
        generation=max(combat_generation,barrier_serial)+1;barrier_serial=generation
        ledger=world.ledger(resource);entities=shared_snapshot_entities(world,resource,configs['host'],a.get('enemies',[]))
        revision=ledger.revision;population_epoch=ledger.population_epoch
        receipts=[dict(row) for row in a.get('receipts',[]) if isinstance(row,dict) and row.get('channel')=='hit']
        attacks=[]
        body={**identity,'resource':resource,'world_revision':revision,'population_epoch':population_epoch,
              'generation':generation,'entities':entities,'attacks':attacks,'receipts':receipts}
        checksum=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        try:
            barrier_epoch=CombatEpoch(trial,resource,epochs['host'],epochs['client'],generation)
            barrier_epoch.begin_rendezvous();barrier_epoch.snapshot_ready(checksum,revision)
            command={**body,'checksum':checksum}
            from coop.snapshot import chunks as snapshot_chunks
            pages=snapshot_chunks(command)
            for role in configs:
                for page in pages:
                    scripts[role].exports_sync.worldSnapshot(page)
                    emit_event('coordinator','world_snapshot_sent',key=page['chunk_index']==0,role=role,resource=resource,
                        combat_generation=generation,world_revision=revision,
                        payload={'entities':len(entities),'page_entities':len(page['entities']),
                            'chunk_index':page['chunk_index'],'chunk_count':page['chunk_count'],
                            'total_entities':page['total_entities'],'checksum':checksum,'population_epoch':population_epoch})
            barrier_pending={**command,'entity_ids':[row['id']for row in entities],'deadline':time.monotonic()+5.0}
            barrier_acks={}
            return False
        except Exception as caught:
            print_event(json.dumps({'kind':'barrier_setup_debug','error':str(caught),'at':round(time.monotonic()-began,3)}),flush=True)
            barrier_pending=None;barrier_acks={};barrier_retry_at=time.monotonic()+0.5
            emit_event('coordinator','barrier_setup_failed',key=True,resource=resource,payload={'error':str(caught)})
            return False
    def close_combat():
        nonlocal targets,combat_open,combat_resource,barrier_pending,barrier_acks,barrier_epoch
        if combat_open or barrier_pending is not None:
            identity={'session_id':trial,'host_epoch':epochs['host'],'client_epoch':epochs['client']}
            generation=combat_generation if combat_open else barrier_pending['generation']
            resource=combat_resource if combat_open else barrier_pending['resource']
            revision=combat_world_revision if combat_open else barrier_pending['world_revision']
            for role in configs:
                if role in scripts:
                    try:scripts[role].exports_sync.combat({'open':False,**identity,'generation':generation,'resource':resource,'world_revision':revision})
                    except Exception as caught:print_event(json.dumps({'kind':'combat_close_error','role':role,'error':str(caught),'at':round(time.monotonic()-began,3)}),flush=True)
        targets=None;combat_open=False;combat_resource=None
        barrier_pending=None;barrier_acks={};barrier_epoch=None
    def mask_identity(role):
        cfg=configs[role];meta=preflights[role].get('process') or {}
        return {'role':role,'pid':meta.get('pid'),'process_started_100ns':meta.get('process_started_100ns'),
                'dat_sha256':cfg.get('dat_sha256'),'program':cfg.get('program'),'frame_resource':cfg.get('frame_resource')}
    def recover_leaked_masks(role,session,local):
        # Prove the leaked masks belong to THIS live incarnation before any write.
        # restore -> gated idempotent probe; discard -> stale journal, no write;
        # blocked/unverifiable -> refuse to arm and fall back to a manual restart.
        journal=mask_journals[role]
        try:identity=mask_identity(role)
        except (KeyError,TypeError):identity=None
        if identity is None or identity.get('pid') is None:
            return
        plan=journal.plan_recovery(identity)
        action=plan['action']
        if action=='none':return
        if action=='discard':
            journal.clear(identity)
            emit_event('coordinator','mask_journal_discarded',role=role,key=True,resource=identity['frame_resource'],payload={'differing':plan.get('differing')})
            return
        if action=='blocked' or not local:
            emit_event('coordinator','mask_recovery_blocked',role=role,key=True,resource=identity['frame_resource'],payload=plan)
            raise ValueError('leaked mask journal needs manual recovery ('+str(plan.get('code') or ('remote' if not local else action))+'); restart the game processes')
        probe=session.create_script(restore_probe_source(plan));probe.load()
        try:report=probe.exports_sync.recover()
        finally:probe.unload()
        if not(report.get('conditions_ok')and report.get('masks_ok')):
            emit_event('coordinator','mask_recovery_blocked',role=role,key=True,resource=identity['frame_resource'],payload=report)
            raise ValueError('mask recovery write did not verify; restart the game processes')
        journal.clear(identity)
        emit_event('coordinator','mask_recovery_applied',role=role,key=True,resource=identity['frame_resource'],payload=report)
    def attach(role):
        pid=args.host_pid if role=='host' else args.client_pid
        cfg=configs[role]
        registration=world.register_resource(cfg['frame_resource'],
            {row['id'] for row in [*cfg.get('markers',[]),*cfg.get('boss_markers',[])]},cfg.get('encounters',[]))
        emit_event('coordinator','world_resource_registered',role=role,resource=cfg['frame_resource'],
            local_epoch=epochs[role],payload=registration)
        with event_log.timed_stage('process_attach',role,epochs[role]):
            if role=='client'and remote is not None:
                from coop.remote_agent import RemoteSession
                remote.request('attach')
                sessions[role]=RemoteSession(remote)
            else:sessions[role]=frida.get_local_device().attach(pid)
        sessions[role].on('detached',lambda *details,role=role:detached(role,*details))
        recover_leaked_masks(role,sessions[role],local=not(role=='client'and remote is not None))
        with event_log.timed_stage('script_compile_check',role,epochs[role]):
            sessions[role].compile_script(sources[role])
        with event_log.timed_stage('script_create',role,epochs[role]):
            script=sessions[role].create_script(sources[role])
        script.on('message',lambda message,data,role=role:receive(role,message,data))
        with event_log.timed_stage('script_load',role,epochs[role]):
            try:
                script.load()
            except Exception:
                try:bounded_call(script.unload,2)
                except Exception:pass
                try:bounded_call(sessions[role].detach,2)
                except Exception:pass
                sessions.pop(role,None)
                raise
        scripts[role]=script
        if role=='host':world.bind_native_execution(cfg['frame_resource'],epochs[role])
        emit_event('coordinator','attach',role=role,key=True,resource=configs[role]['frame_resource'],local_epoch=epochs[role],payload={})
        other='client' if role=='host' else 'host'
        if other in scripts:
            warm_other=latest.get(other) or warm.get(other)
            if (warm_other is None
                    or warm_other.get('epoch')!=epochs[other]
                    or warm_other.get('resource')!=configs[other]['frame_resource']):
                warm_other=preflight_peer_state(configs[other],epochs[other],warm.get(other))
            notify_presence(other,True,warm_other)
            # Warm start restores identity and exact live doorway pose immediately;
            # also forward the peer's latest full snapshot right away if co-located.
            old=warm.get(role) or {}
            role_seed=preflight_peer_state(configs[role],epochs[role],old)
            warm[role]=role_seed
            notify_presence(role,True,role_seed)
            live_other=latest.get(other)
            if (live_other is not None
                    and live_other.get('epoch')==epochs[other]
                    and live_other.get('resource')==configs[role]['frame_resource']):
                try:
                    if role=='client'and remote is not None:
                        if not remote_reconnecting:remote.push_state(live_other)
                    else:scripts[role].exports_sync.accept(live_other)
                except Exception:pass
    def retire_for_travel(role):
        nonlocal targets,combat_open,combat_resource,barrier_pending,barrier_acks,barrier_epoch
        from coop.cleanup import verify_restoration
        completion=travel_completed.pop(role)
        old_resource=configs[role]['frame_resource'];old_epoch=epochs[role]
        emit_event('coordinator','travel_detected',role=role,key=True,resource=old_resource,local_epoch=old_epoch,payload={'tcp_preserved':True})
        verify_restoration({'error':None,'detached':{},'completions':{role:completion}},roles=(role,),require_fields=True)
        emit_event('coordinator','native_cleanup_complete',role=role,key=True,resource=old_resource,local_epoch=old_epoch,payload={'owned_remaining':completion.get('owned_remaining')})
        notify_presence(role,False)
        close_combat()
        if role=='host':
            world.release_native_execution(old_resource,old_epoch)
            for old_id in [cid for cid,cmd in encounter_commands.items()
                           if cmd.get('resource')==old_resource and (cmd.get('source_group') is not None or ':rematch:' in str(cid))]:
                encounter_commands.pop(old_id,None)
                encounter_acks.pop(old_id,None)
        for changed in world.leave(role):
            counts['population_refreshes']+=1
            emit_event('coordinator','world_population_refreshed',key=True,resource=changed['resource'],world_revision=changed['world_revision'],payload=changed)
        if rest_pending is not None:
            traveling.add(role)
            finish_rest()
        last_presence.pop(role,None)
        if configs[role].get('regular_spawn_groups') and not world.maps._occupants(map_id(old_resource)):
            world.clear_regular_entities(old_resource)
        traveling.add(role)
        for _teardown in (lambda:scripts[role].exports_sync.stop(),lambda:scripts[role].unload(),lambda:sessions[role].detach()):
            try:_teardown()
            except Exception as _td_err:
                if not (_is_remote_drop(role,_td_err) or _is_script_gone(_td_err)):
                    emit_event('coordinator','travel_teardown_warning',role=role,resource=old_resource,local_epoch=old_epoch,payload={'error':str(_td_err)})
        scripts.pop(role,None);sessions.pop(role,None)
        emit_event('coordinator','old_context_released',role=role,key=True,resource=old_resource,local_epoch=old_epoch,payload={'tcp_preserved':True})
        last_lifetime[role]=completion
        lifetime_history.append({'role':role,'epoch':epochs[role],'resource':configs[role]['frame_resource'],'completion':completion})
        latest.pop(role,None);latest_at.pop(role,None);targets=None;combat_open=False;combat_resource=None
        barrier_pending=None;barrier_acks={};barrier_epoch=None
        retry_at[role]=time.monotonic()+TRAVEL_INITIAL_RETRY_SECONDS;counts['travels']+=1
        print_event(json.dumps({'kind':'native_lifetime_reloaded','role':role,'epoch':epochs[role],'tcp_preserved':True,'at':round(time.monotonic()-began,3)}),flush=True)
        emit_event('coordinator','native_lifetime_reloaded',role=role,key=True,resource=configs[role]['frame_resource'],local_epoch=epochs[role],payload={'tcp_preserved':True})
    def preparation_metric(role,ticket,outcome,failure=None):
        started=preparation_started.pop(ticket['preparation_id'],time.monotonic())
        event_log.emit('coordinator','latency_stage_finished',role=role,local_epoch=epochs[role] if outcome=='ok' else epochs[role]+1,
            payload={'stage':'prepare_lifetime_async','outcome':outcome,'error':failure,
                     'duration_ms':round((time.monotonic()-started)*1000,3),'preparation_id':ticket['preparation_id']})
    def prepare_reload(role):
        pid=args.host_pid if role=='host' else args.client_pid;epoch=epochs[role]+1
        allow_scan=retries[role]>=25
        if role=='client'and remote is not None:
            def remote_prepare():
                prepared=remote.prepare(remote_options,epoch,last_lifetime[role])
                return tuple(prepared[name]for name in('config','process','profile','source'))
            ticket=remote_preparations.submit(role,remote_prepare)
        else:ticket=preparations.submit(role,prepare_lifetime,role,pid,trial,args,folder,epoch,last_lifetime[role],False,allow_scan)
        preparing[role]=ticket;preparation_started[ticket['preparation_id']]=time.monotonic()
        event_log.emit('coordinator','latency_stage_started',role=role,local_epoch=epoch,
            payload={'stage':'prepare_lifetime_async','preparation_id':ticket['preparation_id']})
        emit_event('coordinator','preparation_submitted',role=role,local_epoch=epoch,payload=ticket)
    def install_prepared(role,ticket,result):
        if preparing.get(role)!=ticket or role not in traveling:
            emit_event('coordinator','preparation_stale_discarded',role=role,key=True,payload=ticket)
            return False
        preparing.pop(role,None)
        cfg,meta,profile,source=result;expected_epoch=epochs[role]+1
        if cfg.get('epoch')!=expected_epoch or cfg.get('role')!=role:raise ValueError('stale prepared lifetime identity')
        expected=preflights[role].get('process') or {}
        for key in ('pid','process_started_100ns'):
            if key in expected and meta.get(key)!=expected[key]:raise ValueError('prepared lifetime belongs to a restarted process')
        configs[role]=cfg;sources[role]=source;epochs[role]=expected_epoch
        preflights[role]={'process':meta,'profile':profile,'config':cfg}
        write_json(folder/(role+'-preflight.json'),preflights[role],compact=True)
        preparation_metric(role,ticket,'ok')
        cache_delta=cfg.get('static_cache_delta',{})
        emit_event('coordinator','new_context_validated',role=role,key=True,resource=cfg['frame_resource'],local_epoch=expected_epoch,
            payload={'preparation_id':ticket['preparation_id'],'static_cache':cfg.get('static_cache',{}),'static_cache_delta':cache_delta,
                     'static_catalog':cfg.get('static_catalog',{}),'static_catalog_delta':cfg.get('static_catalog_delta',{}),
                     'runtime_binding_path':cfg.get('runtime_binding_path')})
        for kind in ('static_cache_hit','static_cache_miss'):
            count=cache_delta.get(kind.rsplit('_',1)[-1]+'es' if kind.endswith('miss') else 'hits',0)
            if count:emit_event('coordinator',kind,role=role,resource=cfg['frame_resource'],local_epoch=expected_epoch,payload={'count':count,'preparation_id':ticket['preparation_id']})
        return True
    with (folder/'events.jsonl').open('a',encoding='utf-8')as log:
        try:
            write_json(folder/'startup.json',{**startup,'stage':'attaching','native_attach_attempted':True})
            # These four objects are the user session. Native travel never closes,
            # recreates or re-pairs them; only the final cleanup reaches close().
            for role in configs:servers[role]=InputServer('127.0.0.1',0,EXE_SHA256,DAT_SHA256,trial)
            receivers['host']=InputClient(*servers['client'].address,EXE_SHA256,DAT_SHA256,trial)
            receivers['client']=InputClient(*servers['host'].address,EXE_SHA256,DAT_SHA256,trial)
            for role in configs:attach(role)
            write_json(folder/'startup.json',{**startup,'stage':'running','native_attach_attempted':True})
            while not closing:
                loop_started=time.monotonic()
                if last_loop_started is not None:
                    loop_metrics['max_iteration_ms']=max(loop_metrics['max_iteration_ms'],(loop_started-last_loop_started)*1000)
                last_loop_started=loop_started;loop_metrics['iterations']+=1
                drain(log)
                for role in list(travel_completed):
                    if not closing:retire_for_travel(role)
                for server in servers.values():server.poll()
                for role,client in receivers.items():
                    for packet in client.poll():
                        if role=='client'and remote is not None:
                            if not remote_reconnecting and role in scripts and remote.push_state(packet['data']):
                                counts['forwarded']+=1
                            else:
                                counts['discarded_during_travel']+=1
                        elif role in scripts:
                            if safe_script_call(role,'accept',packet['data']):counts['forwarded']+=1
                            else:counts['discarded_during_travel']+=1
                        else:counts['discarded_during_travel']+=1
                    if client.closed:error=error or 'trial TCP peer closed'
                if overflow:error='trial callback queue overflow'
                if lost:error=error or 'trial process detached: '+str(lost)
                if remote is not None and not closing:
                    if remote_reconnecting:
                        if remote_reconnect_result is not None:
                            ok,detail=remote_reconnect_result
                            remote_reconnect_result=None;remote_reconnect_thread=None;remote_reconnecting=False
                            if ok:
                                remote_resumes+=1
                                emit_event('coordinator','remote_agent_resumed',role='client',key=True,payload={'resumes':remote_resumes,**remote.summary()})
                                print_event(json.dumps({'kind':'remote_agent_resumed','resumes':remote_resumes,'at':round(time.monotonic()-began,3)}),flush=True)
                                chest_switches_sent_epoch=None;last_target_pick_key=None
                                if 'client'in scripts and 'host'in latest:
                                    notify_presence('host',True,latest['host'])
                                    remote.push_state(latest['host'])
                                elif 'host'in latest:
                                    remote.push_state(latest['host'])
                                if 'client'in traveling and 'client'not in preparing:
                                    retry_at['client']=time.monotonic()
                            else:
                                error=error or ('remote client control connection lost: '+str(detail))
                    elif remote.closed.is_set():
                        grace=max(0.0,float(getattr(args,'remote_reconnect_seconds',30.0)))
                        if grace>0:
                            remote_reconnecting=True;remote_reconnect_result=None
                            drop_reason=remote.reader_error
                            emit_event('coordinator','remote_agent_reconnecting',role='client',key=True,payload={'grace_seconds':grace,'reason':drop_reason})
                            print_event(json.dumps({'kind':'remote_agent_reconnecting','grace_seconds':grace,'reason':drop_reason,'at':round(time.monotonic()-began,3)}),flush=True)
                            def _accept_resume(timeout_s=grace):
                                nonlocal remote_reconnect_result
                                try:
                                    remote.accept(timeout=timeout_s,cancel_check=lambda:closing or remote_wait_cancelled(),resume=True,tolerate_invalid=True)
                                    remote_reconnect_result=(True,None)
                                except Exception as resume_err:
                                    remote_reconnect_result=(False,str(resume_err))
                            import threading as _threading
                            remote_reconnect_thread=_threading.Thread(target=_accept_resume,name='remote-agent-resume',daemon=True)
                            remote_reconnect_thread.start()
                        else:
                            error=error or 'remote client control connection lost: '+str(remote.reader_error)
                completed_preparations=preparations.poll()+(remote_preparations.poll()if remote_preparations is not None else[])
                for ticket,result,preparation_error in completed_preparations:
                    role=ticket['owner']
                    if preparing.get(role)!=ticket or role not in traveling:
                        preparation_metric(role,ticket,'stale')
                        emit_event('coordinator','preparation_stale_discarded',role=role,key=True,payload=ticket)
                        continue
                    if preparation_error is not None:
                        preparing.pop(role,None);preparation_metric(role,ticket,'failed',str(preparation_error))
                        retries[role]+=1;retry_at[role]=time.monotonic()+TRAVEL_RETRY_SECONDS
                        print_event(json.dumps({'kind':'native_lifetime_retry','role':role,'retries':retries[role],'error':str(preparation_error),'tcp_preserved':True}),flush=True)
                        continue
                    try:
                        if not install_prepared(role,ticket,result):continue
                    except (ValueError,OSError,TypeError)as caught:
                        preparing.pop(role,None);preparation_metric(role,ticket,'failed',str(caught))
                        retries[role]+=1;retry_at[role]=time.monotonic()+TRAVEL_RETRY_SECONDS
                        emit_event('coordinator','prepared_binding_rejected',role=role,key=True,payload={'error':str(caught),**ticket})
                        continue
                    # Attach failures are terminal for local sessions, but if the remote
                    # link dropped transiently between prepare and attach, keep the role
                    # in traveling so reconnect grace can resume and re-attach cleanly.
                    try:
                        attach(role)
                    except Exception as attach_err:
                        if _is_remote_drop(role,attach_err):
                            retries[role]+=1;retry_at[role]=time.monotonic()+TRAVEL_RETRY_SECONDS
                            emit_event('coordinator','remote_attach_deferred',role=role,key=True,payload={'error':str(attach_err)})
                            continue
                        raise
                    traveling.remove(role);retry_at.pop(role,None);retries[role]=0
                    emit_event('coordinator','runtime_bind',role=role,key=True,resource=configs[role]['frame_resource'],local_epoch=epochs[role],payload=ticket)
                    print_event(json.dumps({'kind':'native_lifetime_ready','role':role,'epoch':epochs[role],'resource':configs[role]['frame_resource'],'tcp_preserved':True,'at':round(time.monotonic()-began,3)}),flush=True)
                    emit_event('coordinator','native_lifetime_ready',role=role,key=True,resource=configs[role]['frame_resource'],local_epoch=epochs[role],payload={'tcp_preserved':True})
                for role in list(traveling):
                    if closing or role in preparing or time.monotonic()<retry_at[role]:continue
                    if role=='client' and remote is not None and (remote_reconnecting or remote.closed.is_set()):continue
                    try:prepare_reload(role)
                    except (ValueError,OSError)as caught:
                        retries[role]+=1;retry_at[role]=time.monotonic()+TRAVEL_RETRY_SECONDS
                        print_event(json.dumps({'kind':'native_lifetime_retry','role':role,'retries':retries[role],'error':str(caught),'tcp_preserved':True}),flush=True)
                mtime=control.stat().st_mtime_ns
                if mtime!=control_mtime:
                    desired=json.loads(control.read_text(encoding='utf-8'))
                    if set(desired)!={'phase'}or desired['phase']not in('original','shared','stop'):raise ValueError('invalid trial control file')
                    if desired['phase']=='stop':closing=True
                    elif phase=='shared'and desired['phase']=='original':raise ValueError('shared phase cannot revert without cleanup')
                    else:phase=desired['phase']
                    control_mtime=mtime
                if not remote_reconnecting:
                    if rest_pending is not None and time.monotonic()-rest_pending['at']>=1.5 and not traveling:
                        other_role='client' if rest_pending['initiator']=='host' else 'host'
                        rest_res=rest_pending['resource']
                        if (not closing and rest_pending['epochs']==epochs and other_role in scripts
                                and all(configs.get(r,{}).get('frame_resource')==rest_res for r in ('host','client'))
                                and world.maps.reset_deferred(map_id(rest_res))):
                            command={'resource':rest_res,'epoch':epochs[other_role]}
                            try:
                                accepted=scripts[other_role].exports_sync.cooperateRest(command)
                            except Exception as exc:
                                accepted=False
                                emit_event('coordinator','cooperate_rest_failed',role=other_role,key=True,resource=rest_res,payload={'error':str(exc)})
                            emit_event('coordinator','cooperate_rest_requested',role=other_role,key=True,resource=rest_res,payload={**command,'accepted':accepted})
                            for changed in world.join_pending_rest(other_role,rest_res) if accepted else ():
                                counts['population_refreshes']+=1
                                emit_event('coordinator','world_population_refreshed',key=True,resource=changed['resource'],world_revision=changed['world_revision'],payload=changed)
                        finish_rest()
                    if boss_warp_file.exists():
                        bw_mtime=boss_warp_file.stat().st_mtime_ns
                        if bw_mtime!=boss_warp_mtime and not traveling and set(scripts)=={'host','client'}:
                            boss_warp_mtime=bw_mtime
                            try:
                                from tools import boss_warp as bw_mod
                                if remote is not None and not (preflights.get('client',{}).get('process') or {}).get('sandboxed'):
                                    raise ValueError('远程客机未使用启动器沙盒开窗，已拒绝 Boss 传送以保护对方原版存档')
                                req=json.loads(boss_warp_file.read_text(encoding='utf-8'))
                                plan=bw_mod.warp_plan(req['boss_id'],req['mode'])
                                cmd_id='boss-warp:%s:%s:%d'%(plan['boss_id'],plan['mode'],bw_mtime)
                                g_pairs=[[int(k),int(v)]for k,v in sorted(plan['globals'].items())]
                                close_combat();rest_pending=None
                                for r_target in ('host','client'):
                                    pending_warp_landings[r_target]={
                                        'target_epoch':epochs[r_target]+1,
                                        'command_id':cmd_id+':land',
                                        'resource':plan['resource'],
                                        'x':plan['door_x'],'y':plan['door_y'],
                                        'globals':g_pairs,
                                    }
                                    scripts[r_target].exports_sync.bossWarp({
                                        'session_id':trial,'command_id':cmd_id,
                                        'resource':plan['resource'],'x':plan['door_x'],'y':plan['door_y'],
                                        'globals':g_pairs,'reload_same_frame':True,
                                    })
                                emit_event('coordinator','live_boss_warp_sent',key=True,resource=plan['resource'],payload={'boss_id':plan['boss_id'],'mode':plan['mode']})
                            except Exception as bw_err:
                                print_event(json.dumps({'kind':'boss_warp_error','error':str(bw_err)}),flush=True)
                    for r_land,land_cmd in list(pending_warp_landings.items()):
                        if r_land in scripts and r_land not in traveling and epochs.get(r_land,0)>=land_cmd['target_epoch'] and configs[r_land]['frame_resource']==land_cmd['resource']:
                            try:
                                scripts[r_land].exports_sync.bossWarp({
                                    'session_id':trial,'command_id':land_cmd['command_id'],
                                    'resource':land_cmd['resource'],'x':land_cmd['x'],'y':land_cmd['y'],
                                    'globals':land_cmd['globals'],'reload_same_frame':False,
                                })
                                pending_warp_landings.pop(r_land,None)
                            except Exception:pass
                    send_initial_join_rendezvous()
                    send_rendezvous()
                    rdv_key=(latest.get('host',{}).get('epoch'),latest.get('host',{}).get('sequence'),latest.get('client',{}).get('epoch'),latest.get('client',{}).get('sequence'))
                    if rdv_key!=last_boss_rdv_key:
                        last_boss_rdv_key=rdv_key
                        send_normal_boss_rendezvous()
                    send_live_outcomes();send_encounter_commands();send_rescue_preludes();send_shared_grants();send_chest_switches()
                    prev_combat_open=combat_open
                    if phase=='shared'and not traveling and not combat_open:open_combat()
                    if combat_open!=prev_combat_open:write_status();last_status=time.monotonic()
                    if combat_open and any(role not in latest or latest[role].get('resource')!=combat_resource for role in configs):close_combat()
                    target_capacity=args.max_targets==0 or len(targets or[])<args.max_targets
                    pick_key=(combat_generation,latest.get('host',{}).get('epoch'),latest.get('host',{}).get('sequence'),latest.get('client',{}).get('epoch'),latest.get('client',{}).get('sequence'))
                    if phase=='shared'and not traveling and combat_open and pick_key!=last_target_pick_key and (targets is None or not args.attack_replay and target_capacity)and all(time.monotonic()-latest_at.get(role,0)<2 for role in configs):
                        last_target_pick_key=pick_key
                        allowed=shared_enemy_ids(world,combat_resource,configs['host'],latest['host']['enemies'])
                        picked=choose_host_targets(latest,1,allowed)if args.attack_replay else choose_targets(latest,args.max_targets,allowed)
                        added=[key for key in picked if key not in(targets or[])]
                        if args.max_targets:added=added[:max(0,args.max_targets-len(targets or[]))]
                        if added:
                            pushed_ok=True
                            for idx_chunk in range(0,len(added),64):
                                chunk=added[idx_chunk:idx_chunk+64]
                                for r_name in list(scripts):
                                    if not safe_script_call(r_name,'control',{'targets':chunk}):
                                        pushed_ok=False
                            if pushed_ok:
                                targets=[*(targets or[]),*added]
                                print_event(json.dumps({'kind':'shared_targets_selected','targets':targets,'added':added,'max_targets':args.max_targets}),flush=True)
                            else:
                                last_target_pick_key=None
                if (last_status==0 and set(latest)=={'host','client'}) or time.monotonic()-last_status>=0.5:write_status();last_status=time.monotonic()
                if persistence and time.monotonic()-last_checkpoint>=args.checkpoint_seconds:save_checkpoint()
                if coop_store and args.coop_auto_backup_seconds>0 and time.monotonic()-last_coop_auto_backup>=args.coop_auto_backup_seconds:
                    save_coop_auto_backup()
                if error or (args.seconds>0 and time.monotonic()-began>=args.seconds):closing=True
                loop_metrics['max_body_ms']=max(loop_metrics['max_body_ms'],(time.monotonic()-loop_started)*1000)
                time.sleep(0.003 if (traveling or travel_completed or barrier_pending is not None) else 0.01)
        except KeyboardInterrupt:closing=True
        except Exception as caught:error=str(caught);closing=True
        finally:
            closing=True;preparations.close()
            if remote_reconnect_thread is not None:remote_reconnect_thread.join(timeout=1.0)
            if remote_preparations is not None:remote_preparations.close()
            save_coop_exit_backup()
            cleanup_blocked={}
            try:drain(log)
            except Exception:pass
            remote_disconnected=bool(remote is not None and remote.closed.is_set())
            for role,p in travel_completed.items():completions[role]=p
            for role in traveling:
                if role not in scripts and role in last_lifetime:completions[role]=last_lifetime[role]
            for role,script in scripts.items():
                if role in completions or role in lost or (role=='client'and remote_disconnected):continue
                try:bounded_call(script.exports_sync.cancel,2)
                except Exception as caught:
                    if role=='client'and remote is not None and remote.closed.is_set():
                        remote_disconnected=True;continue
                    if role in lost:continue
                    cleanup_blocked[role]=str(caught);error=error or str(caught)
            print_event(json.dumps({'kind':'cleanup_pending','message':'Return both original games from menus to their maps; no game will be force-closed.'}),flush=True)
            cleanup_deadline=time.monotonic()+15
            while True:
                if remote is not None and remote.closed.is_set():remote_disconnected=True
                settled=set(completions)|set(lost)|set(cleanup_blocked)|({'client'} if remote_disconnected else set())
                if set(scripts).issubset(settled):break
                if time.monotonic()>=cleanup_deadline:
                    for role in scripts:
                        if role not in settled:
                            cleanup_blocked[role]='native cleanup acknowledgement timeout'
                            emit_event('coordinator','cleanup_timeout',role=role,key=True,payload={'state':'blocked-safe','error':cleanup_blocked[role]})
                    error=error or 'native cleanup acknowledgement timeout';break
                try:drain(log);write_status();time.sleep(0.1)
                except KeyboardInterrupt:pass
            for role,script in scripts.items():
                if role in lost or role in cleanup_blocked or (role=='client'and remote_disconnected):continue
                try:
                    bounded_call(script.exports_sync.stop,2)
                    bounded_call(script.unload,2)
                    bounded_call(sessions[role].detach,2)
                except Exception as caught:
                    if role=='client'and remote is not None and remote.closed.is_set():
                        remote_disconnected=True;continue
                    if role in lost:continue
                    cleanup_blocked[role]=str(caught);error=error or str(caught)
                    emit_event('coordinator','cleanup_blocked_safe',role=role,key=True,payload={'error':str(caught)})
            exited_roles=sorted(role for role,details in lost.items() if any('process-terminated' in str(item).lower() for item in details))
            non_exited_lost={role:details for role,details in lost.items() if role not in exited_roles}
            cleanup_state={'state':'blocked-safe' if cleanup_blocked or non_exited_lost else 'clean','blocked':dict(cleanup_blocked),
                           'exited_roles':exited_roles,'remote_disconnected':remote_disconnected}
            for client in receivers.values():client.close()
            for server in servers.values():server.close()
            remote_report=None
            if remote is not None:
                try:
                    if not remote.closed.is_set():remote.request('shutdown',timeout=5)
                except Exception as shutdown_error:
                    emit_event('coordinator','remote_agent_shutdown_error',role='client',key=True,payload={'error':str(shutdown_error)})
                remote_report=remote.summary();remote.close()
            save_checkpoint(best_effort=True)
            if persistence:persistence.close()
            report={'schema':'bloodroot.original_role_trial.v1','trial':trial,'created_at':datetime.now(timezone.utc).isoformat(),
                'preflight':preflights,'counts':counts,'targets':targets,'completions':completions,'detached':lost,'error':error,'attack_replay':args.attack_replay,'allow_death':args.allow_death,'absorption_proof':args.absorption_proof,'client_npc_attacks':args.client_npc_attacks,'max_targets':args.max_targets,
                'lifetimes':lifetime_history,'cleanup_state':cleanup_state,'network':{role:server.summary() for role,server in servers.items()},'remote_agent':remote_report,
                'performance':{'message_loop':dict(loop_metrics),'preparation':dict(preparations.stats),'remote_preparation':None if remote_preparations is None else dict(remote_preparations.stats)},
                'samples':{role:list(rows)for role,rows in samples.items()},'evidence_incomplete':evidence['incomplete'],'game_launched':False,'game_input_sent':False,
                'limits':[('Authenticated LAN remote LocalAgent; native client PID/Frida ownership stays on the client computer.' if remote is not None else 'Same-computer authenticated loopback TCP, not a deployed LAN release.'),
                    'TCP identity persists across native travel; each map lifetime separately proves native cleanup before reattach.',
                    'Original local characters remain active; user must verify actual menus, equipment and actions.',
                    ('Shared phase arms all verified co-located targets' if args.max_targets==0 else 'Shared phase arms at most '+str(args.max_targets)+' verified co-located targets')+('; optional death proof blocks absorption and client kill rewards. Dead enemies are not revived during cleanup.' if args.allow_death else ' with nonlethal native HP decrements.'),
                    'Client damage amount is trusted original-game output; server-side hit validation remains unimplemented.',
                    'Client NPC shots stay suppressed in six audited groups so the host decides when an armed enemy attacks; every host attack intent is replayed natively on the client. --client-npc-attacks restores the client\'s own timers instead, which is two independent AIs and will drift.',
                    'Death, absorption, drops, unique rewards, saves and complete content coverage are not certified by this test.']+(['All spawn-loop enemy families are bound, but client-side death/reward groups are only masked for the audited OI781 family; use nonlethal or non-absorption checks first.']if args.all_enemy_families else [])}
            try:
                from coop.event_log import TrialEventLog
                write_json(folder/'summary.json',TrialEventLog.summarize_file(folder/'events.jsonl',trial))
            except Exception as summary_error:
                print_event(json.dumps({'kind':'summary_error','error':str(summary_error)}),flush=True)
            write_json(folder/'result.json',report);write_status()
            print_event(json.dumps({'kind':'finished','folder':str(folder),'error':error,'counts':counts}),flush=True)
    if error:raise SystemExit(1)


if __name__=='__main__':main()
