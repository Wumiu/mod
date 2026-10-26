# -*- coding: utf-8 -*-
"""Dump a full baseline: every object plus its alterable values."""
import json, struct, sys
import brtool
import game_state

OUT = sys.argv[1] if len(sys.argv) > 1 else r'D:\game2\blood root\_dev\baseline.json'
pid = brtool.find_pid('Blood root.exe')[0]
p = brtool.Process(pid)
st = game_state.get_state(pid)
rows = []

for r in st['objects']:
    a = r['addr']
    d = p.read(a, 0x60)
    if not d:
        continue
    com, = struct.unpack('<I', d[0x44:0x48])
    vals = []
    cd = p.read(com, 0x40) if 0x10000 < com < 0x80000000 else None
    if cd:
        ocv, = struct.unpack('<H', cd[0x26:0x28])
        if 4 <= ocv <= 0x2000:
            vd = p.read(com + ocv, 4 + 32 * 4)
            if vd:
                cnt, = struct.unpack('<H', vd[0:2])
                if 1 <= cnt <= 32:
                    vals = list(struct.unpack('<%di' % cnt, vd[2:2 + 4 * cnt]))
    rows.append({'addr': a, 'num': r['num'], 'size': r['size'], 'com': com,
                 'x': r['x'], 'y': r['y'], 'vals': vals})

json.dump({'runhdr': st['runhdr'], 'objects': rows}, open(OUT, 'w'))
print('runheader %08x  objects %d  saved -> %s' % (st['runhdr'], len(rows), OUT))
with_vals = [r for r in rows if r['vals']]
print('objects with alterable values:', len(with_vals))
for r in sorted(with_vals, key=lambda z: -len(z['vals']))[:8]:
    print('  %08x n=%3d pos=(%5d,%5d) cnt=%2d %s' % (r['addr'], r['num'], r['x'], r['y'], len(r['vals']), r['vals'][:8]))
