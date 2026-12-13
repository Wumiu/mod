# -*- coding: utf-8 -*-
"""Concise analysis: monotone-decreasing instance values and the player cluster."""
import sys
from collections import defaultdict

sys.path.insert(0, 'tools')
import session_store

SESSION = sys.argv[1] if len(sys.argv) > 1 else r'_dev/sessions/20261026-194845-cebc8144'
snaps = list(session_store.snapshots(SESSION))


def flat(rv):
    if not rv or rv.get('status') != 'candidate':
        return None
    out = []
    for v in rv.get('values', []):
        val = v.get('value')
        out.append(val if isinstance(val, (int, float)) else None)
    return out


def key(row):
    return (row['addr'], row['creation_id'])


series = defaultdict(list)
meta = {}
for s in snaps:
    for row in s['objects']:
        f = flat(row.get('runtime_values'))
        if f is None:
            continue
        k = key(row)
        series[k].append((s['elapsed_seconds'], f, row))
        meta[k] = (row['size'], row['x'], row['y'])

print('instances with readable runtime values:', len(series))

# --- monotone decreasing index candidates ---
rows = []
for k, seq in series.items():
    if len(seq) < len(snaps) * 0.6:
        continue
    n = min(len(f) for _, f, _ in seq)
    for i in range(n):
        vals = [f[i] for _, f, _ in seq if f[i] is not None]
        if len(vals) < 3:
            continue
        drops = sum(1 for a, b in zip(vals, vals[1:]) if b < a)
        rises = sum(1 for a, b in zip(vals, vals[1:]) if b > a)
        if drops >= 1 and rises == 0 and max(vals) - min(vals) >= 5:
            rows.append((drops, k, i, vals))
rows.sort(reverse=True)
print('\n=== monotone-decreasing value candidates ===')
for drops, k, i, vals in rows[:15]:
    size, x, y = meta[k]
    print('  addr=0x%08x cid=%-4d size=%-4d val[%2d] drops=%d  %s' % (k[0], k[1], size, i, drops, vals[:10]))

# --- player cluster: instances that moved the most ---
movers = []
for k, seq in series.items():
    xs = [r['x'] for _, _, r in seq]
    ys = [r['y'] for _, _, r in seq]
    movers.append((max(xs) - min(xs) + max(ys) - min(ys), k))
movers.sort(reverse=True)
print('\n=== player cluster (top movers, with their values) ===')
for span, k in movers[:5]:
    seq = series[k]
    print('  addr=0x%08x cid=%-4d span=%d' % (k[0], k[1], span))
    print('     first:', seq[0][1][:12])
    print('     last :', seq[-1][1][:12])
