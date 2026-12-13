"""Match every observed Fusion context to local compiled event resources.

Reads only. Matching covers every group and event boundary, object handle and
parameter shape. It does not identify maps from dimensions or choose the largest
context. Runtime opcode changes are reported separately and never called exact.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import struct

if __package__:
    from .fusion_chunks import GameFile, event_groups
else:
    from fusion_chunks import GameFile, event_groups


def shape(groups):
    return [(g['size'], len(g['conditions']), len(g['actions']),
             [(e['size'], e['type'], e['oi'],
               [(p['code'], len(p['raw_hex']) // 2) for p in e['parameters']])
              for e in g['conditions'] + g['actions']]) for g in groups]


def digest(groups):
    return hashlib.sha256(json.dumps(shape(groups), separators=(',', ':')).encode()).hexdigest()


def opcode_changes(source, live):
    if shape(source) != shape(live):
        raise ValueError('cannot compare opcodes across different program structures')
    result = []
    for number, (a, b) in enumerate(zip(source, live)):
        for category in ('conditions', 'actions'):
            for index, (x, y) in enumerate(zip(a[category], b[category])):
                if x['opcode'] != y['opcode']:
                    result.append({'group': number, 'category': category, 'event': index,
                                   'type': x['type'], 'oi': x['oi'], 'source_offset': x['offset'],
                                   'source_opcode': x['opcode'], 'runtime_opcode': y['opcode']})
    return result


def fields(process, runheader):
    raw = process.read(runheader, 0xE0)
    if raw is None:
        raise ValueError('RunHeader unreadable')
    result = {name: struct.unpack_from('<I', raw, offset)[0] for name, offset in (
        ('app', 0x18), ('frame', 0x1C), ('object_count', 0x3C), ('program', 0x88),
        ('width', 0xA8), ('height', 0xAC), ('loop', 0xD0))}
    result['header_hex'] = raw.hex()
    return result


def inspect(process, runheaders, game, rows):
    from collections import Counter
    source = []
    for frame in game.frames():
        groups = frame.get('events', {}).get('groups', [])
        if not groups:
            continue
        source.append({'index': frame['index'], 'name': frame['name'], 'width': frame['width'],
                       'height': frame['height'], 'groups': groups, 'digest': digest(groups),
                       'bytes': sum(g['size'] for g in groups)})
    contexts = []
    for runheader in runheaders:
        before = fields(process, runheader)
        matches, errors = [], []
        cached = {}
        for candidate in source:
            length = candidate['bytes']
            try:
                if length not in cached:
                    raw = process.read(before['program'], length)
                    if raw is None:
                        raise ValueError('program unreadable for candidate length')
                    parsed = event_groups(b'ERev' + struct.pack('<I', length) + raw + b'<<ER', game.build)
                    cached[length] = parsed['groups']
                live = cached[length]
                if digest(live) != candidate['digest']:
                    continue
                changes = opcode_changes(candidate['groups'], live)
                matches.append({'frame_index': candidate['index'], 'name': candidate['name'],
                                'source_dimensions': [candidate['width'], candidate['height']],
                                'group_count': len(live), 'program_bytes': length,
                                'structural_sha256': candidate['digest'], 'opcode_changes': changes,
                                'match': 'structure_with_opcode_changes' if changes else 'structure_and_opcodes'})
            except (ValueError, struct.error) as error:
                errors.append({'frame_index': candidate['index'], 'reason': str(error)})
        after = fields(process, runheader)
        stable = (all(before[k] == after[k] for k in ('app', 'frame', 'program', 'width', 'height'))
                  and after['loop'] >= before['loop'])
        counts = Counter(r['oi'] for r in rows if r['runhdr'] == runheader)
        contexts.append({'runheader': runheader, 'before': before, 'after': after,
                         'context_stable': stable, 'matches': matches,
                         'unique_structural_match': stable and len(matches) == 1,
                         'objects': [{'oi': oi, 'name': game.objects.get(oi, {}).get('name'), 'count': count}
                                     for oi, count in sorted(counts.items())],
                         'rejected_candidates': errors})
    return contexts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, default=Path(__file__).resolve().parents[1] / 'Blood root.dat')
    parser.add_argument('--pid', type=int)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    # Pure signature helpers can be tested without Windows or process access.
    if __package__:
        from .windows_process import WindowsProcess
        from .capture_evidence import find_pid, process_metadata
        from . import fusion_runtime as fusion
    else:
        from windows_process import WindowsProcess
        from capture_evidence import find_pid, process_metadata
        import fusion_runtime as fusion
    with GameFile(args.game) as game, WindowsProcess(args.pid or find_pid('Blood root.exe')) as process:
        metadata = process_metadata(process)
        rows = fusion.scan_objects(process)
        hypotheses = fusion.discover_runheaders(process, rows, require_native_table=True)
        contexts = inspect(process, [h['runhdr'] for h in hypotheses], game, rows)
        report = {'schema': 'bloodroot.runtime_program_map.v1',
                  'created_at': datetime.now(timezone.utc).isoformat(), 'process': metadata,
                  'source_sha256': hashlib.sha256(game.data).hexdigest(), 'contexts': contexts,
                  'limitations': ['External reads are not atomic; stability checks reject some races only.',
                                  'Structural matches are build-local evidence, not a cross-version network map ID.',
                                  'Event parameter payloads can contain runtime pointers and are not compared byte-for-byte.',
                                  'Opcode changes are observations, not evidence of equivalent semantics.',
                                  'No game state, input, object pool or save data is written.']}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8', newline='\n') as out:
            json.dump(report, out, ensure_ascii=True, indent=1)
            out.write('\n')
        print(json.dumps({'output': str(args.output), 'contexts': [{
            'runheader': c['runheader'], 'stable': c['context_stable'], 'matches': c['matches']}
            for c in contexts]}, ensure_ascii=True))


if __name__ == '__main__':
    main()
