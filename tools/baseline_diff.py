# -*- coding: utf-8 -*-
"""Compare two baselines and report every alterable value that dropped."""
import json, sys

A = json.load(open(sys.argv[1] if len(sys.argv) > 1 else r'D:\game2\blood root\_dev\baseline_before.json'))
B = json.load(open(sys.argv[2] if len(sys.argv) > 2 else r'D:\game2\blood root\_dev\baseline_after.json'))

a = {r['addr']: r for r in A['objects']}
b = {r['addr']: r for r in B['objects']}
print('objects: before %d, after %d' % (len(a), len(b)))
gone = [k for k in a if k not in b]
new = [k for k in b if k not in a]
print('gone %d, new %d' % (len(gone), len(new)))
for k in gone[:5]:
    r = a[k]
    print('  GONE %08x n=%3d pos=(%5d,%5d) vals=%s' % (r['addr'], r['num'], r['x'], r['y'], r['vals'][:8]))
for k in new[:5]:
    r = b[k]
    print('  NEW  %08x n=%3d pos=(%5d,%5d) vals=%s' % (r['addr'], r['num'], r['x'], r['y'], r['vals'][:8]))

drops = []
for k in set(a) & set(b):
    va, vb = a[k]['vals'], b[k]['vals']
    if len(va) != len(vb):
        continue
    for i, (x, y) in enumerate(zip(va, vb)):
        if 0 < x - y <= 100000:
            drops.append((a[k]['addr'], a[k]['num'], a[k]['x'], a[k]['y'], i, x, y))

print('\nvalue drops: %d' % len(drops))
for d in sorted(drops, key=lambda z: -(z[5] - z[6]))[:20]:
    print('  obj %08x n=%3d pos=(%5d,%5d) val[%2d] %8d -> %8d  (-%d)' % (d[0], d[1], d[2], d[3], d[4], d[5], d[6], d[5] - d[6]))
