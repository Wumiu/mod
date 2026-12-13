"""Read Fusion's four native Lives slots without calling setters or getters.

For this game's pinned EXE, the native Set/Add/Sub Lives handlers access
RunHeader.app(+0x18) -> app+0x258 -> four int32 values stored bitwise inverted.
REA resolves the handlers at RVAs 0x28A70, 0x28B10 and 0x28BC0.
The game uses player-zero Lives for HP; a second native Lives slot alone does
not establish a second controllable player.
"""
import argparse
import json
from pathlib import Path
import struct

if __package__:
    from .global_values import context, read_exact, verify_profile
    from .fusion_runtime import pointer
else:
    from global_values import context, read_exact, verify_profile
    from fusion_runtime import pointer


def decode_lives(raw):
    if len(raw) != 16:
        raise ValueError('expected exactly four encoded native Lives slots')
    return [{'player_index': index, 'encoded_hex': raw[index * 4:index * 4 + 4].hex(),
             'value': struct.unpack('<i', struct.pack('<I', value ^ 0xFFFFFFFF))[0]}
            for index, value in enumerate(struct.unpack('<4I', raw))]


def observe_lives(process, runheader):
    before = context(process, runheader)
    field = before['app'] + 0x258
    array, = struct.unpack('<I', read_exact(process, field, 4))
    if not pointer(array):
        raise ValueError('native Lives array unavailable')
    raw = read_exact(process, array, 16)
    values = decode_lives(raw)
    after = context(process, runheader)
    again, = struct.unpack('<I', read_exact(process, field, 4))
    if (before['app'] != after['app'] or before['frame'] != after['frame']
            or after['loop'] < before['loop'] or array != again):
        raise ValueError('native Lives ownership changed during observation')
    return {'runheader': runheader, 'context_before': before, 'context_after': after,
            'array': array, 'raw_hex': raw.hex(), 'native_lives': values,
            'context_stable': True, 'atomic_snapshot': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', type=int)
    parser.add_argument('--runheader', type=lambda s: int(s, 0), required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if __package__:
        from .windows_process import WindowsProcess
        from .capture_evidence import find_pid, process_metadata
    else:
        from windows_process import WindowsProcess
        from capture_evidence import find_pid, process_metadata
    with WindowsProcess(args.pid or find_pid('Blood root.exe')) as process:
        metadata = process_metadata(process)
        profile = verify_profile(process, metadata)
        observation = observe_lives(process, args.runheader)
        report = {'schema': 'bloodroot.native_lives.v1', 'process': metadata,
                  'profile': profile, 'observation': observation,
                  'limitations': ['External reads are not atomic.',
                                  'Four engine resource slots do not prove four-player gameplay.',
                                  'Set/Add/Sub handlers also trigger events and HUD updates; direct writes are not equivalent.',
                                  'No memory writes, hooks, input injection or native calls are performed.']}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8', newline='\n') as out:
            json.dump(report, out, ensure_ascii=True, indent=1)
            out.write('\n')
        print(json.dumps({'output': str(args.output), 'array': observation['array'],
                          'native_lives': observation['native_lives']}))


if __name__ == '__main__':
    main()
