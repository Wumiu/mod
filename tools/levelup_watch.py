# -*- coding: utf-8 -*-
"""Snapshot, wait for a level-up, then report addresses whose value rose by an exact delta.

Level 1 -> 2 in BLOOD ROOT raises HP 300 -> 311 and 侵蚀耐性 250 -> 264, so +11 and +14
are distinctive fingerprints that a blind "find the HP bar" scan cannot produce.
"""
import json
import sys
import time

import numpy as np

import brtool

DELTAS = [int(x) for x in (sys.argv[1].split(',') if len(sys.argv) > 1 else ['11', '14', '1'])]
OUT = r'_dev/levelup_hits.json'

pid = brtool.find_pid('Blood root.exe')[0]
p = brtool.Process(pid)
regions = [(b, s) for b, s, pr in p.regions()
           if 0x1000 <= s <= 64 * 1024 * 1024 and (pr & 0x04 or pr & 0x08)]
print('pid %d  regions %d  %d MB' % (pid, len(regions), sum(s for _, s in regions) // 1048576), flush=True)
print('looking for exact increases of %s' % DELTAS, flush=True)

before = {}
for b, s in regions:
    d = p.read(b, s)
    if d and len(d) >= 8:
        before[b] = np.frombuffer(d[:len(d) // 4 * 4], dtype=np.int32)
print('baseline captured (%d regions).' % len(before), flush=True)
print('现在去升级（Level 1 -> 2）。升完之后回到本窗口按 Ctrl+C。', flush=True)

try:
    while True:
        time.sleep(1.0)
except KeyboardInterrupt:
    pass

hits = []
for b, s in regions:
    d = p.read(b, s)
    if not d or len(d) < 8:
        continue
    cur = np.frombuffer(d[:len(d) // 4 * 4], dtype=np.int32)
    old = before.get(b)
    if old is None or len(old) != len(cur):
        continue
    delta = cur.astype(np.int64) - old.astype(np.int64)
    for target in DELTAS:
        for i in np.nonzero(delta == target)[0]:
            hits.append({'addr': b + int(i) * 4, 'delta': target,
                         'before': int(old[i]), 'after': int(cur[i])})

print('\n=== exact-delta hits ===', flush=True)
for h in hits[:60]:
    print('  +%-3d %08x  %6d -> %6d' % (h['delta'], h['addr'], h['before'], h['after']), flush=True)
print('total hits: %d' % len(hits), flush=True)
json.dump(hits, open(OUT, 'w'))
print('saved %s' % OUT, flush=True)
