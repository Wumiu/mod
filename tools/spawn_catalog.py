"""Index compiled enemy-spawn loops and build-local placement identities.

Static extraction does not prove coverage of every enemy or room. Optional live
verification reads the native object table and compiled program; it never writes
game state, calls game functions, installs hooks, or injects input.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct

if __package__:
    from .fusion_chunks import GameFile, event_groups
    from .runtime_map import digest, opcode_changes, fields
else:
    from fusion_chunks import GameFile, event_groups
    from runtime_map import digest, opcode_changes, fields


def placement_key(source_sha256, frame_index, handle):
    return f'sha256:{source_sha256}/frame:{frame_index}/instance:{handle}'


def catalog_frame(frame, source_sha256):
    placements = frame.get('instances', [])
    by_handle = {row['handle']: row for row in placements}
    sites = []
    for number, group in enumerate(frame.get('events', {}).get('groups', [])):
        enemy_loop = any(event['type'] >= 0 and event['opcode'] == -41 and
            any([token.get('string') for token in param.get('expression', {}).get('tokens', [])] == ['敵生成']
                for param in event['parameters']) for event in group['conditions'])
        if not enemy_loop:
            continue
        for action in group['actions']:
            # The built-in Create Object action, not an extension-private field.
            if action['type'] != -5 or action['opcode'] != 0:
                continue
            for param in action['parameters']:
                if 'created_object' not in param or 'position' not in param:
                    continue
                created, position = param['created_object'], param['position']
                template = by_handle.get(created['hfii'])
                sites.append({'group': number, 'source_offset': group['offset'],
                    'runtime_offset': group['runtime_offset'],
                    'action_runtime_offset': action['runtime_offset'],
                    'created_oi': created['oi'], 'template_hfii': created['hfii'],
                    'template_matches_object': bool(template and template['oi'] == created['oi']),
                    'position': position})
    parents = sorted({site['position']['parent_oi'] for site in sites
                      if 0 <= site['position']['parent_oi'] < 0x8000})
    markers = [{**row, 'placement_key': placement_key(source_sha256, frame['index'], row['handle'])}
               for row in placements if row['oi'] in parents]
    return {'frame_index': frame['index'], 'name': frame.get('name'),
            'frame_instance_count': len(placements), 'marker_ois': parents,
            'spawn_sites': sites, 'marker_placements': markers,
            'unresolved_parent_sites': [site for site in sites if site['position']['parent_oi'] >= 0x8000]}


def match_live_markers(catalog, objects):
    expected = {(row['oi'], row['handle']): row for row in catalog['marker_placements']}
    rows = [row for row in objects if row['oi'] in catalog['marker_ois']]
    counts = Counter((row['oi'], row['hfii']) for row in rows)
    result = []
    for row in rows:
        pair = row['oi'], row['hfii']
        original = expected.get(pair)
        reason = ('duplicate_live_placement' if counts[pair] != 1 else
                  'no_compiled_placement' if original is None else
                  'placement_geometry_changed' if any(row[key] != original[key] for key in ('x', 'y', 'layer')) else
                  None)
        result.append({'slot': row['num'], 'creation_id': row['creation_id'],
            'oi': row['oi'], 'hfii': row['hfii'], 'x': row['x'], 'y': row['y'], 'layer': row['layer'],
            'placement_key': original['placement_key'] if reason is None else None,
            'verified': reason is None, 'reason': reason})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, default=Path(__file__).resolve().parents[1] / 'Blood root.dat')
    parser.add_argument('--frame', type=int, action='append')
    parser.add_argument('--all-frames', action='store_true')
    parser.add_argument('--runheader', type=lambda value: int(value, 0), help='optional read-only live verification')
    parser.add_argument('--pid', type=int)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists(): parser.error('output already exists')
    if args.all_frames and args.frame: parser.error('choose --all-frames or --frame')
    selected = None if args.all_frames else (args.frame or [9])
    if args.runheader is not None and (selected is None or len(selected) != 1):
        parser.error('live verification requires exactly one --frame')
    with GameFile(args.game) as game:
        source_sha256 = hashlib.sha256(game.data).hexdigest()
        catalogs, target = [], None
        for frame in game.frames(selected, include_instances=True):
            catalogs.append(catalog_frame(frame, source_sha256))
            if args.runheader is not None: target = frame
        if selected is not None and set(selected) != {row['frame_index'] for row in catalogs}:
            raise ValueError('requested frame is missing')
        report = {'schema': 'bloodroot.spawn_catalog.v1', 'source_sha256': source_sha256,
            'build': game.build, 'frames': catalogs,
            'limitations': ['Only the literal named enemy-spawn loop is indexed; other spawning mechanisms may exist.',
                'Placement keys are scoped to this data-file hash and frame, not a room ID or a complete network entity ID.',
                'A template HFII identifies the creation template, not the original spawn location.',
                'Dynamic or duplicated marker instances need separately assigned authority identities.',
                'No enemy state, reset, inventory, save or networking behavior is implemented by this tool.']}
        if args.runheader is not None:
            if __package__:
                from .windows_process import WindowsProcess
                from .capture_evidence import find_pid, process_metadata
                from .native_profile import verify_native_profile
                from .object_table import enumerate_table
            else:
                from windows_process import WindowsProcess
                from capture_evidence import find_pid, process_metadata
                from native_profile import verify_native_profile
                from object_table import enumerate_table
            with WindowsProcess(args.pid or find_pid('Blood root.exe')) as process:
                metadata = process_metadata(process)
                profile = verify_native_profile(process, metadata)
                before = fields(process, args.runheader)
                groups = target['events']['groups']
                length = sum(group['size'] for group in groups)
                raw = process.read(before['program'], length)
                if raw is None: raise ValueError('live event program unreadable')
                live = event_groups(b'ERev' + struct.pack('<I', length) + raw + b'<<ER', game.build)['groups']
                if digest(groups) != digest(live) or opcode_changes(groups, live):
                    raise ValueError('live program does not exactly match the selected frame structure/opcodes')
                pool = enumerate_table(process, args.runheader)
                after = fields(process, args.runheader)
                if (not pool['context_stable'] or
                    any(before[key] != after[key] for key in ('app', 'frame', 'program', 'width', 'height')) or
                    after['loop'] < before['loop']):
                    raise ValueError('context changed during live placement verification')
                report['live'] = {'process': metadata, 'profile': profile, 'runheader': args.runheader,
                    'program_match': 'structure_and_opcodes', 'atomic_snapshot': False,
                    'markers': match_live_markers(catalogs[0], pool['objects'])}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8') as output:
            json.dump(report, output, ensure_ascii=True, separators=(',', ':'))
            output.write('\n')
    print(json.dumps({'output': str(args.output), 'frames': [{'index': row['frame_index'],
        'spawn_sites': len(row['spawn_sites']), 'marker_placements': len(row['marker_placements'])}
        for row in catalogs], 'live_verified': sum(row['verified'] for row in report.get('live', {}).get('markers', []))}))


if __name__ == '__main__': main()
