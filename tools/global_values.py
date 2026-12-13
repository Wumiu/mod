"""Read live application globals through the native getter's ownership rules.

Build-specific read-only profile: EXE RVA 0x48F0 follows app+0x1A8 while
app+0x24C is set, checks the count at +0x264, and indexes +0x268 in 16-byte
CValues. The native getter may allocate on out-of-range access; this reader
never calls it and instead refuses those indexes.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import struct

if __package__:
    from .fusion_runtime import decode_cvalues, pointer
else:
    from fusion_runtime import decode_cvalues, pointer


EXE_SHA256 = '80743925f19886cc8826a87285b80c218acc9c8e61f60dfcac05246dbf5ac2fa'
GETTER_RVA = 0x48F0
GETTER_PREFIX = bytes.fromhex('568bf1578bfa85f6744683be4c0200000074158b86a801000085c0740b8bf083be4c0200000075eb85ff78243bbe640200007c0e8d57018bcee802ffffff85c0')


def read_exact(process, address, count):
    raw = process.read(address, count)
    if raw is None or len(raw) != count:
        raise ValueError(f'unreadable memory at {address:#x}, length {count}')
    return raw


def verify_profile(process, metadata):
    if metadata.get('image_sha256') != EXE_SHA256:
        raise ValueError('unsupported executable hash; do not reuse this layout for another build')
    bases = {m['base'] for m in metadata['modules'] if m['name'].casefold() == 'blood root.exe'}
    if len(bases) != 1:
        raise ValueError('executable module base is ambiguous')
    base = bases.pop()
    if read_exact(process, base + GETTER_RVA, len(GETTER_PREFIX)) != GETTER_PREFIX:
        raise ValueError('live getter bytes differ from the pinned build')
    return {'exe_sha256': EXE_SHA256, 'getter_rva': GETTER_RVA, 'live_base': base,
            'getter_prefix_hex': GETTER_PREFIX.hex()}


def owner_chain(process, app):
    chain, seen = [], set()
    for _ in range(16):
        if not pointer(app) or app in seen:
            raise ValueError('invalid or cyclic application owner chain')
        seen.add(app)
        raw = read_exact(process, app, 0x26C)
        parent, = struct.unpack_from('<I', raw, 0x1A8)
        shared, = struct.unpack_from('<I', raw, 0x24C)
        count, array = struct.unpack_from('<II', raw, 0x264)
        chain.append({'app': app, 'parent': parent, 'shared': shared,
                      'count': count, 'array': array})
        if not shared or not parent:
            if not 0 <= count <= 65536 or (count and not pointer(array)):
                raise ValueError('invalid global array bounds')
            return chain
        app = parent
    raise ValueError('application owner chain exceeds bound')


def context(process, runheader):
    raw = read_exact(process, runheader, 0xD4)
    app, frame = struct.unpack_from('<II', raw, 0x18)
    loop, = struct.unpack_from('<I', raw, 0xD0)
    return {'app': app, 'frame': frame, 'loop': loop}


def observe(process, runheader, indices):
    if not indices or any(type(i) is not int or i < 0 or i >= 65536 for i in indices):
        raise ValueError('select nonnegative bounded global indexes')
    before = context(process, runheader)
    chain = owner_chain(process, before['app'])
    owner = chain[-1]
    if any(i >= owner['count'] for i in indices):
        raise ValueError('index is outside allocated globals; no getter call or allocation attempted')
    values = []
    for index in indices:
        address = owner['array'] + index * 16
        raw = read_exact(process, address, 16)
        decoded = decode_cvalues(raw, count=1)[0]
        values.append({'index': index, 'record_address': address, 'raw_hex': raw.hex(), **decoded})
    after_chain = owner_chain(process, before['app'])
    after = context(process, runheader)
    if (chain != after_chain or before['app'] != after['app'] or before['frame'] != after['frame']
            or after['loop'] < before['loop']):
        raise ValueError('application context or value storage changed during observation')
    return {'runheader': runheader, 'context_before': before, 'context_after': after,
            'owner_chain': chain, 'values': values, 'context_stable': True,
            'atomic_snapshot': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', type=int)
    parser.add_argument('--runheader', type=lambda s: int(s, 0), action='append')
    parser.add_argument('--indices', default='3,4,61,63,64')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    indices = list(dict.fromkeys(int(x.strip(), 0) for x in args.indices.split(',')))
    if __package__:
        from .windows_process import WindowsProcess
        from .capture_evidence import find_pid, process_metadata
        from . import fusion_runtime as fusion
    else:
        from windows_process import WindowsProcess
        from capture_evidence import find_pid, process_metadata
        import fusion_runtime as fusion
    with WindowsProcess(args.pid or find_pid('Blood root.exe')) as process:
        metadata = process_metadata(process)
        profile = verify_profile(process, metadata)
        runheaders = args.runheader
        if not runheaders:
            rows = fusion.scan_objects(process)
            runheaders = [h['runhdr'] for h in fusion.discover_runheaders(process, rows)]
        if not runheaders:
            raise ValueError('no runtime contexts found')
        observations = []
        for runheader in runheaders:
            try:
                observations.append(observe(process, runheader, indices))
            except ValueError as error:
                observations.append({'runheader': runheader, 'error': str(error)})
        report = {'schema': 'bloodroot.application_globals.v1',
                  'created_at': datetime.now(timezone.utc).isoformat(), 'process': metadata,
                  'profile': profile, 'observations': observations,
                  'limitations': ['External reads are not atomic.',
                                  'Global index roles require gameplay verification; no HP labels are assigned.',
                                  'The code path and offsets are pinned to the recorded EXE hash.',
                                  'No native getter invocation, allocation, writes, hooks or input injection.']}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8', newline='\n') as out:
            json.dump(report, out, ensure_ascii=True, indent=1)
            out.write('\n')
        print(json.dumps({'output': str(args.output), 'observations': observations}, ensure_ascii=True))


if __name__ == '__main__':
    main()
