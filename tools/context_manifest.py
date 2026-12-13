"""Index player-context boundaries without replaying events or inferring ownership.

This build-time tool distinguishes references, writes, creations, engine actions
and named loop edges. It never expands a connected component into a 'player':
shared enemies, pickups and scratch objects must not become private by accident.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

if __package__:
    from .fusion_chunks import GameFile, references, global_write
else:
    from fusion_chunks import GameFile, references, global_write


DEFAULT_SEEDS = {17, 18, 122, 703, 727, 893, 748, 937, 1307}


def literal_string(parameter):
    tokens = parameter.get('expression', {}).get('tokens', [])
    return tokens[0].get('string') if len(tokens) == 1 else None


def effects(group):
    result = {'references': set(), 'global_references': set(), 'object_actions': set(),
              'creates': [], 'global_writes': [], 'engine_actions': [],
              'loop_calls': [], 'loop_conditions': []}
    for category in ('conditions', 'actions'):
        for event in group[category]:
            objects, globals_ = references(event)
            result['references'].update(objects)
            result['global_references'].update(globals_)
            parameters = event['parameters']
            if category == 'conditions':
                if event['type'] == -1 and event['opcode'] == -16:
                    result['loop_conditions'].append(literal_string(parameters[0]) if parameters else None)
                continue
            if event['type'] >= 0:
                result['object_actions'].add(event['oi'])
            else:
                result['engine_actions'].append({'type': event['type'], 'opcode': event['opcode']})
            for parameter in parameters:
                if 'created_object' in parameter:
                    result['creates'].append({**parameter['created_object'],
                        'parent_oi': parameter.get('position', {}).get('parent_oi')})
            write = global_write(event)
            if write is not None:
                result['global_writes'].append(write)
            if event['type'] == -1 and event['opcode'] in (14, 15):
                result['loop_calls'].append({'operation': 'start' if event['opcode'] == 14 else 'stop',
                    'name': literal_string(parameters[0]) if parameters else None})
    return result


def build_manifest(frame, seeds):
    groups = frame.get('events', {}).get('groups', [])
    indexed = [effects(group) for group in groups]
    loop_entries = defaultdict(list)
    candidates = defaultdict(list)
    for number, row in enumerate(indexed):
        for name in row['loop_conditions']:
            if name is not None: loop_entries[name].append(number)
        for created in row['creates']:
            if created['parent_oi'] in seeds:
                candidates[created['oi']].append({'group': number, **created})
    selected, counts, loop_edges = [], Counter(), []
    for number, row in enumerate(indexed):
        touches_seed = bool(row['references'] & seeds)
        touches_candidate = bool(row['references'].intersection(candidates))
        if not touches_seed and not touches_candidate:
            continue
        outside_actions = sorted(row['object_actions'] - seeds)
        flags = []
        if outside_actions: flags.append('actions_on_nonseed_objects')
        if row['global_writes']: flags.append('application_global_writes')
        if any(e['type'] == -7 for e in row['engine_actions']): flags.append('native_player_slot_actions')
        if any(e['type'] == -3 for e in row['engine_actions']): flags.append('storyboard_actions')
        if any(oi & 0x8000 for oi in row['references']): flags.append('qualifier_membership_requires_resolution')
        if any(call['name'] is None for call in row['loop_calls']): flags.append('dynamic_loop_name')
        label = 'seed_boundary' if touches_seed else 'created_object_consumer'
        counts[label] += 1
        counts.update(flags)
        selected.append({'group': number, 'offset': groups[number]['offset'], 'category': label,
            'runtime_offset': groups[number].get('runtime_offset'),
            'references': sorted(row['references']), 'seed_references': sorted(row['references'] & seeds),
            'object_actions': sorted(row['object_actions']), 'nonseed_object_actions': outside_actions,
            'global_references': sorted(row['global_references']), 'global_writes': row['global_writes'],
            'creates': row['creates'], 'engine_actions': row['engine_actions'],
            'loop_calls': row['loop_calls'], 'loop_conditions': row['loop_conditions'], 'flags': flags})
        for call in row['loop_calls']:
            loop_edges.append({'caller_group': number, **call,
                'condition_groups': loop_entries.get(call['name'], []) if call['name'] is not None else [],
                'resolved_literal_name': call['name'] is not None})
    return {'frame_index': frame['index'], 'name': frame.get('name'), 'group_count': len(groups),
            'seeds': sorted(seeds), 'counts': dict(counts), 'groups': selected, 'loop_edges': loop_edges,
            'owner_created_candidates': [{'oi': oi, 'creation_sites': sites,
                'ownership_verified': False} for oi, sites in sorted(candidates.items())],
            'limitations': ['A seed is an investigation input, not proof that all of its state is private.',
                'References and optimized selection lists do not prove mutation or resource ownership.',
                'Nonseed objects are never automatically promoted into the player context.',
                'Creation candidates can include shared objects; consumers are indexed for review only.',
                'Unknown opcodes and extension-private parameter formats retain their raw representation.',
                'Literal loop edges are structural links, not an executable replay plan.',
                'No game functions are called and no compiled events are replayed.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, default=Path(__file__).resolve().parents[1] / 'Blood root.dat')
    parser.add_argument('--frame', type=int, action='append')
    parser.add_argument('--all-frames', action='store_true')
    parser.add_argument('--seeds', default=','.join(str(i) for i in sorted(DEFAULT_SEEDS)))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists(): parser.error('output already exists')
    try:
        seeds = {int(i, 0) for i in args.seeds.split(',')}
    except ValueError:
        parser.error('seeds must be comma-separated object handles')
    if not seeds or any(not 0 <= i < 0x8000 for i in seeds):
        parser.error('seeds must be concrete object handles, not qualifiers')
    if args.all_frames and args.frame: parser.error('choose --all-frames or --frame')
    with GameFile(args.game) as game:
        if seeds - game.objects.keys(): parser.error('a seed is missing from the selected game build')
        frames = [build_manifest(frame, seeds) for frame in game.frames(None if args.all_frames else (args.frame or [9]))]
        report = {'schema': 'bloodroot.player_context_boundaries.v1', 'build': game.build,
            'source_sha256': hashlib.sha256(game.data).hexdigest(),
            'seed_names': [{'oi': oi, 'name': game.objects[oi]['name']} for oi in sorted(seeds)],
            'frames': frames, 'classification_is_ownership_proof': False}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8', newline='\n') as output:
            json.dump(report, output, ensure_ascii=True, separators=(',', ':'))
            output.write('\n')
    print(json.dumps({'output': str(args.output), 'frames': [{
        'index': f['frame_index'], 'groups': f['group_count'], 'indexed': len(f['groups']),
        'created_candidates': len(f['owner_created_candidates']), 'loop_edges': len(f['loop_edges'])}
        for f in frames]}))


if __name__ == '__main__': main()
