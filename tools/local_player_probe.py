"""Native P2 adapter for six verified original gameplay resources.

This creates two native instances, temporarily excludes them from the original
same-type event lists, and controls them using separate logical input. Native
terrain collision and position functions run on the game thread. --combat adds
one native attack with scoped actor routing. --vitals enables a private native
Lives slot, common enemy damage and native HP counters. Authenticated TCP
controls P2 and publishes Active-world presentation. --session is supervised
continuous party-follow travel; full abilities and independent resources remain
pending. F10 cancels keyboard mode; native cleanup must finish before detaching.
"""
import argparse
from collections import deque
import configparser
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import struct
import sys
import threading
import time

if __package__:
    from .windows_process import WindowsProcess
    from .capture_evidence import find_pid, process_metadata
    from .global_values import read_exact
    from .native_profile import verify_native_profile, DAT_SHA256, UNUSED_PLAYER_SLOTS
    from .platform_profile import verify_platform_getters, FIELDS
    from .presentation_evidence import PresentationEvidence
    from .native_sources import build_host_source
    from .gameplay_frames import match_live_frame, template_profile, map_id
    from .object_table import enumerate_table
    from .fusion_chunks import GameFile, event_groups, references, expression_tokens
    from .runtime_map import digest, opcode_changes
    from . import fusion_runtime as fusion
else:
    from windows_process import WindowsProcess
    from capture_evidence import find_pid, process_metadata
    from global_values import read_exact
    from native_profile import verify_native_profile, DAT_SHA256, UNUSED_PLAYER_SLOTS
    from platform_profile import verify_platform_getters, FIELDS
    from presentation_evidence import PresentationEvidence
    from native_sources import build_host_source
    from gameplay_frames import match_live_frame, template_profile, map_id
    from object_table import enumerate_table
    from fusion_chunks import GameFile, event_groups, references, expression_tokens
    from runtime_map import digest, opcode_changes
    import fusion_runtime as fusion


def configuration(process, runheader, ticks, seconds, mode, combat=False, facing=1, script_axis=0, routing='native', vitals=False, script_jump=False, no_attack=False, native_cast_events=False):
    metadata = process_metadata(process)
    profile = verify_native_profile(process, metadata)
    pool = enumerate_table(process, runheader)
    if not pool['context_stable']:
        raise ValueError('native gameplay context changed during preflight')
    game_path = Path(__file__).resolve().parents[1] / 'Blood root.dat'
    with GameFile(game_path) as game:
        frame, live, program = match_live_frame(process, runheader, game)
        resource = template_profile(frame, game.objects)
        source = frame['events']['groups']
        source_hash = hashlib.sha256(game.data).hexdigest()
        if source_hash != DAT_SHA256:raise ValueError('unsupported immutable DAT build')
    originals = {}
    for oi, label in ((122, 'body'), (937, 'visual')):
        candidates = [o for o in pool['objects'] if o['oi'] == oi]
        if len(candidates) != 1:
            raise ValueError(f'expected one original {label}; got {len(candidates)}')
        originals[label] = candidates[0]
    after = enumerate_table(process, runheader)
    if not after['context_stable'] or any(pool['before'][k] != after['before'][k] for k in ('app', 'frame', 'table', 'capacity')):
        raise ValueError('frame changed during preflight')
    for oi, original in ((122,originals['body']),(937,originals['visual'])):
        current = [row for row in after['objects'] if row['oi']==oi]
        if len(current)!=1 or fusion.identity(current[0])!=fusion.identity(original):
            raise ValueError('original player instance changed during preflight')
    config = {'runheader': runheader, 'frame': pool['before']['frame'],
              'width': frame['width'], 'height': frame['height'],
              'ticks': ticks, 'max_ms': int(seconds * 1000), 'mode': mode,
              'dat_sha256': source_hash, **originals,
              'frame_resource': frame['index'], 'map_id': map_id(source_hash, frame['index']),
              'resource_profile': resource,
              'world_templates': [{'hfii':i['handle'],'oi':i['oi'],'type':game.objects[i['oi']]['type']} for i in frame['instances']
                                  if game.objects[i['oi']]['type'] in (2,3,7)]}
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from tools.progress_profile import configuration as progress_configuration
    config['progress'] = progress_configuration(process, runheader, after['objects'], source)
    platforms = [o for o in after['objects'] if o['oi'] == resource['platform_oi'] and o['object_type'] == 32]
    modules = [m for m in metadata['modules'] if m['name'].lower() == 'platform.mfx']
    if len(platforms) != 1 or len(modules) != 1:
        raise ValueError('expected the original Platform Movement instance and module')
    platform_profile = verify_platform_getters(modules[0]['path'])
    for name, (rva, offset) in FIELDS.items():
        expected = bytes.fromhex('8b4424048b80') + struct.pack('<I', offset) + bytes.fromhex('c20800')
        if read_exact(process, modules[0]['base'] + rva, len(expected)) != expected:
            raise ValueError('live Platform.mfx getter differs: ' + name)
    config['platform'] = {'record': platforms[0], **platform_profile}
    menus=[o for o in after['objects']if o['oi']==989 and o['object_type']==3]
    if len(menus)!=1:raise ValueError('expected one original character-menu text template')
    config['character_menu_template']=menus[0]
    from tools.locomotion_profile import profile as locomotion_profile
    controllers = [o for o in after['objects'] if o['oi'] == 741 and o['object_type'] == 2]
    if len(controllers) != 1: raise ValueError('expected one original event locomotion controller')
    config['locomotion'] = {'record': controllers[0], **locomotion_profile(frame, resource['platform_oi'])}
    arrows = [i for i in frame['instances'] if i['oi'] == 1454]
    config['guide_template'] = {'oi':1454, 'hfii':arrows[0]['handle'], 'layer':originals['body']['layer']} if arrows else None
    for oi, label in [(991, 'health_display'), (718, 'health_bar')]:
        counters = [o for o in after['objects'] if o['oi'] == oi and o['object_type'] == 7]
        if len(counters) != 1: raise ValueError('expected one native ' + label + ' template')
        config[label] = counters[0]
    if combat:
        actors = {}
        actor_types = [(629, 'calculator'), (893, 'flags'),(748,'position_proxy')]
        if vitals: actor_types += [(8,'hurtbox'),(490,'defense'),(678,'stats'),(607,'purification_flags'),(42,'purification_sound')]
        for oi, label in actor_types:
            candidates = [o for o in after['objects'] if o['oi'] == oi]
            if len(candidates) != 1: raise ValueError(f'expected one original {label}')
            actors[label] = candidates[0]
        if any(o['oi'] in [1629, 1631] for o in after['objects']):
            raise ValueError('wait for the existing native projectile to finish')
        enemies = []
        for row in after['objects']:
            oil = struct.unpack('<I', read_exact(process,row['addr']+0x1c,4))[0]
            if 3 in struct.unpack('<8h',read_exact(process,oil+0x4a,16)):
                enemies.append(row)
        config['combat'] = {'program': program, 'root_oi': resource['root_oi'], 'root_hfii': resource['root_hfii'],
            'hitbox_oi': 1629, 'actor_groups': [g['runtime_offset'] for g in source
                if any(1631 in references(e)[0] for key in ('conditions','actions') for e in g[key])],
            'initial_facing': facing, 'script_axis':script_axis, 'script_jump':script_jump,
            'allow_attack':not no_attack,'routing':routing, 'enemies':enemies, **actors}
        damage_actions = [a for group in source for a in group['actions']
            if a['type'] == 2 and a['oi'] == 0x8003 and a['opcode'] == 33
            and a['parameters'] and a['parameters'][0].get('index') == 7]
        for action in damage_actions:
            tokens = action['parameters'][1].get('expression', {}).get('tokens', [])
            if len(tokens) != 1 or tokens[0].get('oi') != 629 or tokens[0].get('alterable_index') != 7:
                raise ValueError('unverified common enemy combat damage expression')
        if len(damage_actions) != 3: raise ValueError('unexpected common enemy damage action count')
        config['combat']['enemy_damage_actions'] = [a['runtime_offset'] for a in damage_actions]
        rests = [a['runtime_offset'] for group in source
                 if any(p.get('expression', {}).get('tokens', [{}])[0].get('string') == 'セーブカウント'
                        for c in group['conditions'] for p in c['parameters']
                        if p.get('expression', {}).get('tokens'))
                 for a in group['actions'] if a['oi'] == 893 and a['opcode'] == 31
                 and a['parameters'][0].get('index') == 14
                 and [t.get('integer') for t in a['parameters'][1].get('expression', {}).get('tokens', [])] == [60]]
        if len(rests) != 1: raise ValueError('original accepted-statue action is ambiguous')
        config['combat']['rest_actions'] = rests
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        from tools.enemy_target_profile import target_groups
        from tools.interest_profile import interest_conditions
        from tools.spawn_catalog import catalog_frame
        bank,=struct.unpack('<I',read_exact(process,runheader+0x58,4))
        count,=struct.unpack('<I',read_exact(process,runheader+0x54,4))
        if not 1<=count<=32767:raise ValueError('enemy target OIL bank exceeds native bound')
        enemy_types={};interest_types=set()
        for index in range(count):
            raw=read_exact(process,bank+index*0x92,0x92)
            if 3 in struct.unpack_from('<8h',raw,0x4a):enemy_types[struct.unpack_from('<H',raw)[0]]=index
            if set(struct.unpack_from('<8h',raw,0x4a)) & {3,31,6}:interest_types.add(struct.unpack_from('<H',raw)[0])
        config['combat']['enemy_targeting']={'bank':bank,'groups':target_groups(source,enemy_types,resource['platform_oi'])}
        if not config['combat']['enemy_targeting']['groups']:raise ValueError('no original enemy targeting contexts matched; refuse a silent no-op adapter')
        markers=catalog_frame(frame,source_hash)['marker_ois']
        config['combat']['world_interest']={'conditions':interest_conditions(source,interest_types|set(markers))}
        graph = None
        if vitals:
            from tools.character_profile import compile_profile as character_profile
            from tools.event_scopes import read_scopes
            from tools.fusion_chunks import global_write
            graph=read_scopes(process,runheader,frame,program)
            growth=character_profile(frame,graph)
            from tools.purification_profile import compile_profile as purification_profile
            purification=purification_profile(frame,graph)
            config['combat']['purification']=purification
            records=[]
            for oi in growth['actors']:
                matches=[o for o in after['objects'] if o['oi']==oi]
                if len(matches)!=1:raise ValueError('ambiguous original character context: '+str(oi))
                records.append(matches[0])
            rewards=[a['runtime_offset'] for g in source if any(c['type']>=0 for c in g['conditions'])
                     for a in g['actions'] if (global_write(a)or{}).get('index')==61
                     and global_write(a)['operation']=='add' and a['opcode']==5]
            if len(rewards)<3:raise ValueError('original world reward sources are incomplete')
            config['combat']['character']={'profile':growth,'actors':records,
                'global_owner':config['progress']['global_owner'],'global_count':config['progress']['global_count'],
                'reward_actions':rewards,'reward_entry':0x425f0,'statue_qualifier':growth['statue_qualifier'],
                'skill_rewards':purification['grants'],'skill_reward_entry':0x424e0,
                'magic_regeneration':purification['magic_regeneration']}
        if native_cast_events:
            from tools.event_scopes import read_scopes
            from tools.weapon_event_profile import compile_profile
            if not vitals or routing!='native':raise ValueError('native constructor events require the complete private actor set')
            if graph is None:graph=read_scopes(process,runheader,frame,program)
            caster=compile_profile(frame,game.objects,graph,resource['platform_oi'])
            caster['global_owner']=config['progress']['global_owner']
            array,=struct.unpack('<I',read_exact(process,caster['global_owner']+0x268,4))
            raw=read_exact(process,array+34*16,16);tag,=struct.unpack_from('<I',raw)
            equipped=struct.unpack_from('<i'if tag==0 else'<d',raw,8)[0]if tag in(0,2)else None
            if equipped!=349:raise ValueError('native constructor event activation currently requires original equipped weapon 349')
            config['combat']['native_weapon_events']=caster
        if vitals:
            counters=[o for o in after['objects'] if o['oi']==991 and o['object_type']==7]
            if len(counters)!=1:raise ValueError('expected one original damage-number counter template')
            config['health_display']=counters[0]
            bars=[o for o in after['objects'] if o['oi']==718 and o['object_type']==7]
            if len(bars)!=1:raise ValueError('expected one original player HP bar template')
            config['health_bar']=bars[0]
            candidates=[g for g in live if any(e['oi']==629 and e['opcode']==31 and
                e['parameters'] and e['parameters'][0].get('index')==23 for e in g['actions'])]
            if len(candidates)!=1:raise ValueError('native incoming-damage formula is ambiguous')
            config['combat']['damage_program']=[{'index':e['parameters'][0]['index'],
                'raw_hex':e['parameters'][1]['raw_hex']} for e in candidates[0]['actions']
                if e['oi']==629 and e['opcode']==31 and e['parameters'][0].get('index') in [9,23]]
            if [step['index'] for step in config['combat']['damage_program']]!=[9,23]:
                raise ValueError('native incoming-damage formula changed')
            source_group=candidates[0]
            group_number=live.index(source_group)
            preparation=[e for g in live[max(0,group_number-2):group_number] for e in g['actions']
                if e['oi']==629 and e['opcode']==31 and e['parameters'][0].get('index')==24]
            if len(preparation)!=2:raise ValueError('native damage preparation changed')
            defaults=[e for e in preparation if len(e['parameters'][1].get('expression',{}).get('tokens',[]))==1
                and 'integer' in e['parameters'][1]['expression']['tokens'][0]]
            dynamic=[e for e in preparation if e not in defaults]
            if len(defaults)!=1 or len(dynamic)!=1:raise ValueError('native penetration defaults are ambiguous')
            prep_raw=bytes.fromhex(dynamic[0]['parameters'][1]['raw_hex'])
            source_strings=[t for t in dynamic[0]['parameters'][1]['expression']['tokens']
                if t.get('oi')==0x801f and t['opcode']==19]
            if len(source_strings)!=1:raise ValueError('native penetration source string changed')
            token=source_strings[0];start=token['offset'];length=struct.unpack_from('<H',prep_raw,start+4)[0]
            config['combat']['damage_program'].insert(0,{'index':24,'raw_hex':prep_raw.hex(),
                'default_if_empty':defaults[0]['parameters'][1]['expression']['tokens'][0]['integer'],
                'source_string_raw_hex':(b'\0\0'+prep_raw[start:start+length]+bytes(4)).hex()})
            for step in config['combat']['damage_program']:
                tokens=[]
                for token in expression_tokens(bytes.fromhex(step['raw_hex']))['tokens']:
                    if 'oi' not in token:continue
                    if token['oi'] not in [8,490,629,0x801f]:raise ValueError('damage formula needs an unsupported actor')
                    tokens.append({'offset':token['offset'],'oi':token['oi']})
                step['object_tokens']=tokens
                if 'source_string_raw_hex' in step:
                    step['source_string_tokens']=[{'offset':t['offset'],'oi':t['oi']} for t in
                        expression_tokens(bytes.fromhex(step['source_string_raw_hex']))['tokens'] if 'oi' in t]
    return metadata, profile, config


def check_keyboard_bindings(path, combat=False):
    config = configparser.ConfigParser(interpolation=None)
    with Path(path).open(encoding='utf-8-sig') as source: config.read_file(source)
    occupied = {}
    for action, raw in config.items('key'):
        try: code = int(raw.split()[0])
        except (ValueError, IndexError): continue
        occupied.setdefault(code, []).append(action)
    for key in ('J','L','I','U') if combat else ('J','L','I'):
        if ord(key) in occupied:
            raise ValueError(f'P2 key {key} conflicts with original controls: {occupied[ord(key)]}')


def keyboard_reader(pid, combat=False):
    """Read only while this game's window is foreground; never inject keys."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL('user32', use_last_error=True)
    user.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user.GetAsyncKeyState.restype = ctypes.c_short
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    import uuid
    menu={'open':False,'selected':0};previous=set()
    def read():
        nonlocal previous
        foreground_pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(user.GetForegroundWindow(), ctypes.byref(foreground_pid))
        if foreground_pid.value != pid:
            return {'axis': 0, 'jump': False}, False
        pressed = lambda key: bool(user.GetAsyncKeyState(key) & 0x8000)
        commands=[]
        if combat:
            current={key for key in (ord('O'),0x26,0x28,0x0d)if pressed(key)}
            rising=current-previous;previous=current
            if ord('O')in rising:menu['open']=not menu['open']
            if menu['open']:
                if 0x26 in rising:menu['selected']=(menu['selected']-1)%6
                if 0x28 in rising:menu['selected']=(menu['selected']+1)%6
                if 0x0d in rising:
                    attribute=('vitality','spirit','technique','endurance','blood','root')[menu['selected']]
                    commands.append({'type':'upgrade','id':uuid.uuid4().hex,'attribute':attribute,'points':1})
        packet = {'axis': int(pressed(ord('L'))) - int(pressed(ord('J'))), 'jump': pressed(ord('I'))}
        if combat:
            packet['attack'] = pressed(ord('U'))
            packet['purify'] = pressed(ord('K'))
            packet['menu']=menu['open'];packet['commands']=commands
            if menu['open']:packet.update(axis=0,jump=False,attack=False,purify=False)
        return packet, pressed(0x79)
    read.menu_state=menu
    return read


def discover_player_context(process):
    rows = fusion.scan_objects(process)
    candidates = []
    for candidate in fusion.discover_runheaders(process, rows, require_native_table=True):
        table = enumerate_table(process, candidate['runhdr'])
        if not table['context_stable']:
            continue
        members = table['objects']
        if all(sum(o['oi'] == oi for o in members) == 1 for oi in (122, 937)):
            candidates.append(candidate['runhdr'])
    if len(candidates) != 1:
        raise ValueError(f'gameplay context is ambiguous; supply a freshly verified --runheader: {candidates}')
    return candidates[0]


def main():
    from tools.entry_gate import block_retired
    block_retired('tools/local_player_probe.py')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', type=int)
    parser.add_argument('--runheader', type=lambda s: int(s, 0), help='auto-discover when omitted')
    parser.add_argument('--ticks', type=int, default=240)
    parser.add_argument('--seconds', type=float, default=15)
    parser.add_argument('--mode', choices=('scripted', 'keyboard'), default='scripted')
    parser.add_argument('--network-host', action='store_true', help='use one authenticated TCP input owner instead of local/scripted controls')
    parser.add_argument('--listen', default='127.0.0.1', help='network test bind interface')
    parser.add_argument('--port', type=int, default=18772, help='network test TCP port; 0 chooses a free port')
    parser.add_argument('--join-code', help='optional network test code; generated when omitted')
    parser.add_argument('--stop-file',type=Path,help='coordinator-created stop request; must not exist at launch')
    parser.add_argument('--session',action='store_true',help='continuous authenticated host; no scripted inputs or timer restart')
    parser.add_argument('--avatar-state',type=Path,help='clean portable P2 state; never a game save')
    parser.add_argument('--checkpoint-file',type=Path,help='periodic private numerical checkpoint inside this report folder')
    parser.add_argument('--combat', action='store_true', help='experimental one-ability native actor routing; U attacks')
    parser.add_argument('--native-cast-events',action='store_true',help='experimental original constructor replay for verified weapon 349; not full abilities')
    parser.add_argument('--facing', type=int, choices=(-1,1), default=1, help='initial native-attack direction')
    parser.add_argument('--script-axis', type=int, choices=(-1,0,1), default=0,
                        help='combat scripted mode: move for the first 60 updates, or 120 with --script-jump')
    parser.add_argument('--routing', choices=('native','js'), default='native', help='combat object-routing backend')
    parser.add_argument('--script-jump', action='store_true', help='repeat bounded jumps in scripted combat mode')
    parser.add_argument('--no-attack', action='store_true', help='disable P2 attacks for incoming-damage experiments')
    parser.add_argument('--vitals', action='store_true', help='experimental independent P2 native Lives slot')
    parser.add_argument('--vitals-test-damage', type=int, default=0, help='scripted diagnostic damage to P2 only')
    parser.add_argument('--enemy-health-scale', type=int, choices=(1,2), default=2,
                        help='co-op combat durability multiplier, preserving original normalized HP/phase logic')
    parser.add_argument('--hud-layer-max', type=int, choices=(0,7,8,9,10,11), default=0,
                        help='experimental HUD/Boss layer channel ceiling; 0 disables it')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.stop_file and args.stop_file.exists():parser.error('stop request already exists')
    if args.session and not args.network_host:parser.error('--session requires the authenticated network host')
    if not 1 <= args.ticks <= 18000 or not 1 <= args.seconds <= 300:
        parser.error('ticks must be 1..18000 and seconds must be 1..300')
    if args.vitals and not args.combat: parser.error('--vitals requires --combat')
    if args.native_cast_events and (not args.vitals or args.routing!='native'):parser.error('--native-cast-events requires --vitals and native routing')
    if args.network_host and (not args.vitals or not 0<=args.port<=65535):
        parser.error('--network-host requires --vitals and a valid port')
    if args.network_host and args.vitals_test_damage:parser.error('diagnostic damage is not a network input operation')
    if args.vitals and args.routing!='native':parser.error('--vitals requires native actor routing')
    if args.checkpoint_file and(not args.vitals or args.checkpoint_file.resolve()!=args.output.resolve().with_suffix('.avatar.json')or args.checkpoint_file.exists()):
        parser.error('character checkpoints require vitals and a fresh report-owned .avatar.json path')
    if not 0 <= args.vitals_test_damage <= 100000 or (args.vitals_test_damage and
            (not args.vitals or args.mode != 'scripted')):
        parser.error('diagnostic damage requires scripted vitals mode and a bounded amount')
    source_path = args.output.with_suffix('.js')
    if args.output.suffix.lower() != '.json':
        parser.error('--output must be a .json report')
    if args.output.exists() or source_path.exists():
        parser.error('report or source output already exists')
    pid = args.pid or find_pid('Blood root.exe')
    if args.mode == 'keyboard' and not args.network_host:
        check_keyboard_bindings(Path(__file__).resolve().parents[1] / 'data/config.ini', args.combat)
    with WindowsProcess(pid) as process:
        runheader = args.runheader or discover_player_context(process)
        metadata, profile, config = configuration(process, runheader, args.ticks,
                                                  args.seconds, 'rpc' if args.network_host or args.mode=='keyboard' else 'scripted', args.combat, args.facing, args.script_axis, args.routing, args.vitals, args.script_jump, args.no_attack,args.native_cast_events)
        if args.vitals:
            if config['dat_sha256'] != DAT_SHA256 or 1 not in UNUSED_PLAYER_SLOTS:
                raise ValueError('native Lives slot reservation is not verified for this DAT')
            config['vitals'] = {'slot':1,'diagnostic_damage':args.vitals_test_damage}
        if args.hud_layer_max:config['hud_layer_max']=args.hud_layer_max
        if args.network_host:config['network_snapshots']=True
        if args.session:config.update(max_ms=0,ticks=0)
        if args.avatar_state:
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
            from tools.avatar_state import load_avatar
            config['resume']=load_avatar(args.avatar_state)
        config['character_checkpoints']=bool(args.checkpoint_file)
        if args.combat:config['combat']['enemy_health_scale']=args.enemy_health_scale
    source = build_host_source(config, combat=args.combat, vitals=args.vitals)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with source_path.open('x', encoding='utf-8', newline='\n') as output:
        output.write(source)
    events, cleanup, wire_state = deque(maxlen=4096), {}, {}
    evidence = PresentationEvidence()
    ready, done, gone, failed = (threading.Event() for _ in range(4))
    def receive(message, data):
        events.append(evidence.message(message))
        if message.get('type') == 'error':
            failed.set()
            print(json.dumps(message), flush=True)
            return
        payload = message.get('payload', {})
        kind = payload.get('kind')
        if kind in ('probe_error','cleanup_error'): failed.set()
        if kind == 'ready': ready.set()
        if kind == 'complete': done.set()
        if kind=='sample':
            wire_state['latest']={'tick':payload['state']['tick'],
                'frame_resource':config['frame_resource'],'dat':config['dat_sha256'],
                'p1':payload['original'],
                'p2':{k:payload['state'][k] for k in ('x','y','vx','vy','grounded')},
                'p2_vitals':payload.get('vitals')}
            if payload.get('character')is not None:wire_state['latest']['p2_character']=payload['character']
            if 'visuals' in payload:wire_state['latest']['visuals']=payload['visuals']
            if 'world' in payload:wire_state['latest']['world']=payload['world']
            if 'progress' in wire_state:wire_state['latest']['progress']=wire_state['progress']
        if kind=='progress_snapshot':
            from tools.progress_wire import pack
            try:wire_state['progress']=pack(payload['progress'])
            except (ValueError,TypeError,KeyError)as error:
                failed.set();events.append({'type':'error','description':'native progress snapshot rejected: '+str(error)})
        if kind=='character_checkpoint'and args.checkpoint_file:
            from tools.avatar_state import save_avatar
            try:save_avatar(args.checkpoint_file,payload['avatar'])
            except(ValueError,TypeError,KeyError,OSError)as error:
                failed.set();events.append({'type':'error','description':'private character checkpoint rejected: '+str(error)})
        if kind in ('spawn', 'complete', 'probe_error', 'cleanup_error', 'p2_native_attack', 'p2_native_child', 'p2_combat_started', 'p2_native_damage', 'p2_vitals_started', 'p2_vitals_damage', 'p2_vitals_restored', 'p2_incoming_hit'):
            print(json.dumps(payload), flush=True)
    def detached(reason, crash):
        cleanup['session_detached_reason'] = reason
        if crash is not None: cleanup['crash'] = str(crash)
        gone.set()
    link=None
    if args.network_host:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        from coop.link import InputServer
        from tools.global_values import EXE_SHA256
        link=InputServer(args.listen,args.port,EXE_SHA256,config['dat_sha256'],args.join_code)
        print(json.dumps({'kind':'network_host','address':link.address,'join_code':link.join_code,
            'scope':'authoritative P2 input and Active-world presentation; full abilities and independent regions pending'}),flush=True)
    import frida
    session = frida.get_local_device().attach(pid)
    session.on('detached', detached)
    script = session.create_script(source)
    script.on('message', receive)
    read_keyboard = keyboard_reader(pid, args.combat) if args.mode == 'keyboard' and not link else None
    started, sequence, cancelled = time.monotonic(), 0, False
    error = None
    last_wire_tick=-1;last_population=None;population_sequence=0
    try:
        script.load()
        while not ready.wait(0.05):
            if failed.is_set() or gone.is_set() or time.monotonic() - started > 8:
                raise RuntimeError('script did not initialize')
        print('READY: native P2 adapter active; cleanup runs on the game thread.', flush=True)
        while not done.is_set() and not gone.is_set():
            try:
                if read_keyboard and not cancelled:
                    packet, stop = read_keyboard()
                    packet['sequence'] = sequence
                    sequence += 1
                    script.exports_sync.input(packet)
                    if stop: cancelled = True; script.exports_sync.cancel()
                if link:
                    for packet in link.poll():
                        if not cancelled:script.exports_sync.input(packet)
                    population=2 if link.owner is not None else 1
                    if not cancelled and population!=last_population:
                        script.exports_sync.population({'players':population,'sequence':population_sequence})
                        population_sequence+=1;last_population=population
                    latest=wire_state.get('latest')
                    if latest and latest['tick']!=last_wire_tick:
                        link.publish(latest);last_wire_tick=latest['tick']
                if not cancelled and (failed.is_set() or (not args.session and time.monotonic() - started > args.seconds + 5) or
                                      (args.stop_file and args.stop_file.exists())):
                    cancelled = True
                    script.exports_sync.cancel()
                    print('Cleanup requested. If paused, resume this map so the game thread can remove the instances.', flush=True)
                done.wait(0.025)
            except KeyboardInterrupt:
                cancelled = True
                script.exports_sync.cancel()
                print('Cancellation requested; waiting for native cleanup before detaching.', flush=True)
        if not gone.is_set():
            cleanup['status'] = script.exports_sync.status()
            cleanup['script'] = script.exports_sync.stop()
    except Exception as caught:
        error = str(caught)
        if ready.is_set() and not gone.is_set():
            script.exports_sync.cancel()
            # Keep the instrumentation alive until the game thread has cleaned
            # owned native objects. A paused game cannot be cleaned by Python.
            while not done.wait(0.1) and not gone.is_set():
                pass
            if not gone.is_set(): cleanup['script'] = script.exports_sync.stop()
    finally:
        if link:
            completions=[e.get('payload',{}) for e in events if e.get('payload',{}).get('kind')=='complete']
            link.finish(completions[-1].get('reason','native host stopped') if completions else 'native host stopped')
            cleanup['network']=link.summary();link.close()
        if not gone.is_set():
            script.unload(); cleanup['unloaded'] = True
            session.detach(); cleanup['detached'] = True
        if error is None and failed.is_set(): error = 'native instrumentation reported an error; see event records'
        report = {'schema': ('bloodroot.local_p2_native_combat_experiment.v1' if args.combat
                             else 'bloodroot.local_p2_movement_experiment.v1'),
                  'created_at': datetime.now(timezone.utc).isoformat(), 'process': metadata,
                  'profile': profile, 'config': config,
                  'script_source_path': str(source_path),
                  'script_sha256': hashlib.sha256(source.encode()).hexdigest(),
                  'events': list(events), 'cleanup': cleanup, 'error': error,
                  'presentation_evidence': evidence.snapshot(),
                  'limitations': ['Native lifetime is one verified resource; supervised party-follow travel is optional. Independent regions are not simulated.',
                                  'Separate simple movement rules, not the original ability system.',
                                  'Native backdrop rectangle and active-object collision queries.',
                                  ('One native attack slice, independent P2 HP, recovery and shared numeric save-source mirror. Full loadout/status effects, symmetric death and native reward delivery remain pending.'
                                   if args.combat else 'Combat, damage, abilities, shared loot and multiplayer are not implemented.'),
                                  'Temporarily mutates same-type lists; owned instances are reinserted before native destruction.']}
        with args.output.open('x', encoding='utf-8', newline='\n') as output:
            json.dump(report, output, ensure_ascii=True, indent=1)
            output.write('\n')
    print(json.dumps({'output': str(args.output), 'cleanup': cleanup, 'error': error}), flush=True)
    if error or not done.is_set(): raise SystemExit(1)


if __name__ == '__main__':
    main()
