# -*- coding: utf-8 -*-
"""Find the player stat block by locating several distinctive values close together."""
import json
import sys

import numpy as np

import brtool

# Values read off the in-game status screen at Level 2.
ANCHOR = int(sys.argv[1]) if len(sys.argv) > 1 else 311
NEAR = [264, 250, 300, 70, 80, 773, 100]
WINDOW = 0x400

pid = brtool.find_pid('Blood root.exe')[0]
p = brtool.Process(pid)
regions = [(b, s) for b, s, pr in p.regions()
           if 0x1000 <= s <= 64 * 1024 * 1024 and (pr & 0x04 or pr & 0x08)]
print('regions %d  %d MB' % (len(regions), sum(s for _, s in regions) // 1048576))

hits = []
for b, s in regions:
    d = p.read(b, s)
    if not d or len(d) < 8:
        continue
    a = np.frombuffer(d[:len(d) // 4 * 4], dtype=np.int32)
    idx = np.nonzero(a == ANCHOR)[0]
    if not len(idx):
        continue
    for i in idx:
        lo = max(0, i - WINDOW // 4)
        hi = min(len(a), i + WINDOW // 4)
        seg = set(int(v) for v in a[lo:hi])
        score = sum(1 for v in NEAR if v in seg)
        if score >= 3:
            hits.append({'addr': b + int(i) * 4, 'score': score,
                         'neighbours': sorted(v for v in NEAR if v in seg)})

hits.sort(key=lambda h: -h['score'])
print('stat-block candidates: %d' % len(hits))
for h in hits[:12]:
    print('  %08x score=%d  neighbours=%s' % (h['addr'], h['score'], h['neighbours']))
json.dump(hits, open(r'_dev/statblock.json', 'w'))
