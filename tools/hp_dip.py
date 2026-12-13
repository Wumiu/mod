# -*- coding: utf-8 -*-
"""Find current HP by its death dip: value goes 311 -> 0 -> 311.

Phase 1 scans once for float64 candidates in a narrow band around the known max HP and
keeps only their addresses, so later phases touch a few hundred words instead of 400 MB.
"""
import json
import struct
import sys
import time

import numpy as np

import brtool

LO = float(sys.argv[1]) if len(sys.argv) > 1 else 250.0
HI = float(sys.argv[2]) if len(sys.argv) > 2 else 380.0
OUT = r'_dev/hp_dip.json'

pid = brtool.find_pid('Blood root.exe')[0]
p = brtool.Process(pid)
regions = [(b, s) for b, s, pr in p.regions()
           if 0x1000 <= s <= 64 * 1024 * 1024 and (pr & 0x04 or pr & 0x08)]
print('pid %d  regions %d' % (pid, len(regions)), flush=True)

cands = []
for b, s in regions:
    d = p.read(b, s)
    if not d or len(d) < 8:
        continue
    usable = len(d) // 8 * 8
    a = np.frombuffer(d[:usable], dtype=np.float64)
    idx = np.nonzero((a >= LO) & (a <= HI))[0]
    for i in idx:
        cands.append(b + int(i) * 8)
cands = sorted(set(cands))
print('phase1: %d float64 candidates in [%g, %g]' % (len(cands), LO, HI), flush=True)


def read_values(addrs):
    out = {}
    for addr in addrs:
        raw = p.read(addr, 8)
        if raw and len(raw) == 8:
            out[addr] = struct.unpack('<d', raw)[0]
    return out


print('现在让怪物把你打死。血量归零之后，回到本窗口按 Ctrl+C。', flush=True)
try:
    while True:
        time.sleep(1.0)
except KeyboardInterrupt:
    pass

dead = read_values(cands)
zeroish = [a for a, v in dead.items() if abs(v) < 0.5]
print('phase2: %d candidates are now 0' % len(zeroish), flush=True)
for a in zeroish[:20]:
    print('   %08x  %g -> %g' % (a, LO, 0.0), flush=True)

print('继续：选择「归还/回到存档点」复活，血量回满后回到本窗口再按一次 Ctrl+C。', flush=True)
try:
    while True:
        time.sleep(1.0)
except KeyboardInterrupt:
    pass

alive = read_values(zeroish)
back = [(a, v) for a, v in alive.items() if LO <= v <= HI]
print('\n=== survivors: 311 -> 0 -> 311 ===', flush=True)
for a, v in back[:20]:
    print('   %08x  now %g' % (a, v), flush=True)
print('total survivors: %d' % len(back), flush=True)
json.dump({'candidates': len(cands), 'zero': zeroish, 'survivors': back},
          open(OUT, 'w'))
print('saved %s' % OUT, flush=True)
