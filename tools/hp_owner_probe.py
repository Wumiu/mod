# -*- coding: utf-8 -*-
"""Read-only ownership evidence for a known live value address."""
import json
import struct
import sys

import numpy as np

import brtool
import fusion_runtime as fusion
from windows_process import WindowsProcess

TARGET = int(sys.argv[1]) if len(sys.argv) > 1 else 676483624
OUT = sys.argv[2] if len(sys.argv) > 2 else r'collab/shared/dumps/003-hp-address.json'

pid = brtool.find_pid('Blood root.exe')[0]
proc = WindowsProcess(pid)

window = proc.read(TARGET - 0x80, 0x100)
record = {
    'schema': 'bloodroot.address_evidence.v1',
    'pid': pid,
    'target': TARGET,
    'target_hex': '0x%08X' % TARGET,
    'value_as_double': struct.unpack('<d', proc.read(TARGET, 8))[0],
    'window_base': TARGET - 0x80,
    'window_hex': window.hex() if window else None,
    'window_doubles': [
        {'addr': TARGET - 0x80 + i * 8, 'value': struct.unpack('<d', window[i * 8:i * 8 + 8])[0]}
        for i in range(len(window) // 8)
    ] if window else [],
}

# Which object's CValue array covers this address?
rows = fusion.scan_objects(proc)
owners = []
for row in rows:
    hdr = proc.read(row['addr'], fusion.HEADER_SIZE)
    parsed = fusion.parse_header(hdr, row['addr'], row['runhdr'])
    if not parsed:
        continue
    off = parsed['value_offset']
    if not (0 < off < 0x4000):
        continue
    raw = proc.read(row['addr'] + off, 4)
    if not raw or len(raw) != 4:
        continue
    ptr = struct.unpack('<I', raw)[0]
    if 0x10000 < ptr < 0x80000000 and ptr <= TARGET < ptr + 64 * fusion.CVALUE_SIZE:
        owners.append({
            'identity': list(fusion.identity(parsed)),
            'size': parsed['size'],
            'value_offset': off,
            'values_pointer': ptr,
            'index': (TARGET - ptr) // fusion.CVALUE_SIZE,
            'aligned': (TARGET - ptr) % fusion.CVALUE_SIZE == 0,
        })
record['owners'] = owners
record['objects_scanned'] = len(rows)

# 32-bit pointers that reference the exact address.
refs = []
for region in proc.regions():
    b, s, pr = region.base, region.size, region.protection
    if not (0x1000 <= s <= 64 * 1024 * 1024 and (pr & 0x04 or pr & 0x08)):
        continue
    for base in range(b, b + s, 4 * 1024 * 1024):
        d = proc.read(base, min(4 * 1024 * 1024, b + s - base))
        if not d or len(d) < 4:
            continue
        a = np.frombuffer(d[:len(d) // 4 * 4], dtype=np.uint32)
        for i in np.nonzero(a == TARGET)[0]:
            refs.append(base + int(i) * 4)
record['references_exact'] = refs[:32]
record['reference_count'] = len(refs)

json.dump(record, open(OUT, 'w'), indent=1)
print('target 0x%08X = %g' % (TARGET, record['value_as_double']))
print('owners: %d' % len(owners))
for o in owners[:5]:
    print('   identity=%s index=%d aligned=%s values_pointer=0x%08X' %
          (o['identity'], o['index'], o['aligned'], o['values_pointer']))
print('exact 32-bit references: %d' % len(refs))
for r in refs[:8]:
    print('   0x%08X' % r)
print('saved %s' % OUT)

