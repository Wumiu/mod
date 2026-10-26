# -*- coding: utf-8 -*-
"""Find the real OC layout by self-validating the ocValues offset."""
import struct
import brtool

pid = brtool.find_pid('Blood root.exe')[0]
p = brtool.Process(pid)

import game_state
st = game_state.get_state(pid)
rows = st['objects']
print('objects', len(rows))

# pick a few distinct object types
seen = set()
picked = []
for r in rows:
    if r['com'] in seen:
        continue
    seen.add(r['com'])
    picked.append(r)
    if len(picked) >= 6:
        break

for r in picked:
    com = r['com']
    d = p.read(com, 0x80)
    if not d:
        continue
    ocsz, = struct.unpack('<I', d[0:4])
    print('\n--- obj %08x num=%d size=%d com=%08x ocSize=%d' % (r['addr'], r['num'], r['size'], com, ocsz))
    cands = []
    for off in range(4, 0x60, 2):
        v, = struct.unpack('<H', d[off:off + 2])
        if v < 4 or v > 0x2000:
            continue
        vd = p.read(com + v, 4 + 32 * 4)
        if not vd:
            continue
        cnt, = struct.unpack('<H', vd[0:2])
        if not (1 <= cnt <= 40):
            continue
        vals = struct.unpack('<%di' % min(cnt, 12), vd[2:2 + 4 * min(cnt, 12)])
        if all(-5_000_000 < x < 5_000_000 for x in vals):
            score = 1 if cnt >= 6 else 0
            cands.append((score, off, v, cnt, vals[:8]))
    cands.sort(reverse=True)
    for c in cands[:3]:
        print('   ocValues@+0x%02x -> +0x%x  count=%2d vals=%s' % (c[1], c[2], c[3], list(c[4])))
