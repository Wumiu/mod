# -*- coding: utf-8 -*-
"""Task 004: dump the holder / root / rhApp window and report whether the chain still holds."""
import hashlib
import json
import struct
import sys

import numpy as np

import brtool
from windows_process import WindowsProcess
import fusion_runtime as fusion

HOLDER = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0x1B3953EC
ROOT = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x28525190
TARGET = int(sys.argv[3], 0) if len(sys.argv) > 3 else 0x28525228
OUT = sys.argv[4] if len(sys.argv) > 4 else r'collab/shared/dumps/004-app-values.json'

pid = brtool.find_pid('Blood root.exe')[0]
p = brtool.Process(pid)
proc = WindowsProcess(pid)
exe = [m for m in p.modules() if m[0].lower() == 'blood root.exe'][0]
app_sha = hashlib.sha256(open('Blood root.exe', 'rb').read()).hexdigest()


def window(addr, size=32):
    d = p.read(addr, size)
    return {'addr': addr, 'addr_hex': '0x%08X' % addr, 'size': size,
            'hex': d.hex() if d else None}


def decode_records(base, count=32):
    d = p.read(base, count * 16)
    if not d or len(d) < count * 16:
        return None
    out = []
    for k in range(count):
        o = k * 16
        tag, pad = struct.unpack('<2I', d[o:o + 8])
        payload = d[o + 8:o + 16]
        item = {'index': k, 'record_addr': base + o, 'tag': tag, 'pad': pad,
                'payload_hex': payload.hex()}
        if tag == 0:
            item['value'] = struct.unpack('<i', payload[:4])[0]
            item['kind'] = 'integer'
        elif tag == 2:
            value, = struct.unpack('<d', payload)
            item['value'] = value
            item['kind'] = 'double'
        elif tag == 1:
            item['value'] = struct.unpack('<I', payload[:4])[0]
            item['kind'] = 'string_pointer'
        else:
            item['kind'] = 'unknown'
        out.append(item)
    return out


holder_raw = p.read(HOLDER, 4)
holder_target = struct.unpack('<I', holder_raw)[0] if holder_raw and len(holder_raw) == 4 else None

rows = fusion.scan_objects(proc)
hyps = fusion.discover_runheaders(proc, rows)
runheader = hyps[0]['runhdr'] if hyps else None
app_raw = p.read(runheader + 0x18, 4) if runheader else None
app_candidate = struct.unpack('<I', app_raw)[0] if app_raw and len(app_raw) == 4 else None

record = {
    'schema': 'bloodroot.app_values_evidence.v1',
    'pid': pid,
    'exe_sha256': app_sha,
    'exe_base': exe[1],
    'holder': {
        'addr': HOLDER, 'points_to': holder_target,
        'still_points_to_root': holder_target == ROOT,
        'window': window(HOLDER - 32, 64),
    },
    'root': {
        'addr': ROOT,
        'records': decode_records(ROOT, 32),
        'target_offset': TARGET - ROOT,
        'target_is_cvalue7_payload': (TARGET - ROOT) == 9 * 16 + 8,
        'target_value_now': (struct.unpack('<d', p.read(TARGET, 8))[0]
                             if p.read(TARGET, 8) else None),
    },
    'runheaders': [{'runhdr': h['runhdr'], 'objects': h['objects']} for h in hyps],
    'rhApp_candidate': {
        'runhdr': runheader, 'field_offset': 0x18, 'value': app_candidate,
        'holder_minus_app': (HOLDER - app_candidate) if app_candidate else None,
        'inside_app_window': bool(app_candidate and app_candidate <= HOLDER < app_candidate + 0x100000),
        'window': window(app_candidate - 32, 64) if app_candidate else None,
    },
    'limitations': [
        'Mutable reads are not atomic.',
        '32 records is a probe length, not a proven array length.',
        'Only tag 0/1/2 are decoded; unknown tags keep raw hex.',
        'No writes, no input injection, no whole-process blind scan.',
    ],
}

json.dump(record, open(OUT, 'w'), indent=1)
print('holder 0x%08X -> 0x%08X (still root: %s)' % (HOLDER, holder_target or 0, record['holder']['still_points_to_root']))
print('root 0x%08X target_offset 0x%X cvalue7_payload=%s' % (ROOT, TARGET - ROOT, record['root']['target_is_cvalue7_payload']))
print('target now:', record['root']['target_value_now'])
print('rhApp candidate:', hex(app_candidate) if app_candidate else None, 'inside_app_window:', record['rhApp_candidate']['inside_app_window'])
print('saved %s' % OUT)
