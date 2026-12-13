"""Enumerate the pinned build's native object table without whole-memory scans.

The table offset/stride are independently present in Platform.mfx's fixed-value
resolver (RVA 0x16D0). Live tests cross-check every slot, header and RunHeader.
This is sampled evidence, not an atomic enumeration or a network entity ID.
"""
import argparse
import json
from pathlib import Path
import struct

if __package__:
    from . import fusion_runtime as fusion
    from .global_values import read_exact, verify_profile
else:
    import fusion_runtime as fusion
    from global_values import read_exact, verify_profile


def table_context(process, runheader):
    raw = read_exact(process, runheader, 0x127C)
    fields = {name: struct.unpack_from('<I', raw, offset)[0] for name, offset in (
        ('app', 0x18), ('frame', 0x1C), ('object_count', 0x3C), ('capacity', 0x40),
        ('loop', 0xD0), ('table', 0x1278))}
    if not (1 <= fields['capacity'] <= 32768 and fields['object_count'] <= fields['capacity']
            and fusion.pointer(fields['table'])):
        raise ValueError('invalid native object table bounds')
    return fields


def enumerate_table(process, runheader):
    before = table_context(process, runheader)
    table = read_exact(process, before['table'], before['capacity'] * 8)
    objects, rejected = [], []
    for slot in range(before['capacity']):
        address, routine = struct.unpack_from('<II', table, slot * 8)
        if not address:
            continue
        if not fusion.pointer(address):
            rejected.append({'slot': slot, 'reason': 'invalid object pointer'})
            continue
        raw = process.read(address, fusion.HEADER_SIZE)
        row = fusion.parse_header(raw, address, runheader)
        if row is None or row['num'] != slot:
            rejected.append({'slot': slot, 'reason': 'header does not match table slot/context'})
            continue
        if row['flags'] & 1:
            rejected.append({'slot': slot, 'reason': 'destruction flag is set'})
            continue
        final = fusion.parse_header(process.read(address, fusion.HEADER_SIZE), address, runheader)
        if (final is None or fusion.identity(final) != fusion.identity(row)
                or final['com'] != row['com'] or final['flags'] & 1):
            rejected.append({'slot': slot, 'reason': 'object changed during header observation'})
            continue
        row.update(table_slot=slot, table_routine=routine, header_hex=raw.hex())
        objects.append(row)
    after = table_context(process, runheader)
    stable = (all(before[k] == after[k] for k in ('app', 'frame', 'table', 'capacity'))
              and after['loop'] >= before['loop'])
    same_table = stable and process.read(before['table'], len(table)) == table
    return {'runheader': runheader, 'before': before, 'after': after,
            'context_stable': stable, 'table_stable': same_table, 'atomic_snapshot': False,
            'objects': objects, 'rejected': rejected}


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
        capture = enumerate_table(process, args.runheader)
        report = {'schema': 'bloodroot.native_object_table.v1', 'process': metadata,
                  'profile': profile, 'capture': capture}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8', newline='\n') as out:
            json.dump(report, out, ensure_ascii=True, indent=1)
            out.write('\n')
        print(json.dumps({'output': str(args.output), 'observed': len(capture['objects']),
                          'reported': capture['before']['object_count'],
                          'rejected': len(capture['rejected']), 'table_stable': capture['table_stable']}))


if __name__ == '__main__':
    main()
