# -*- coding: utf-8 -*-
"""Blood Root live state reader.

Auto-discovers the MMF2 RunHeader, enumerates live headerObject instances and
exposes player position / object table. Pure memory reads (no hooks, no injection).
"""
import json, os, struct, sys
from collections import Counter
import numpy as np
import brtool

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rh_cache.json')

# headerObject field offsets (empirical, 4 bytes tighter than the public SDK)
OFF_NUM, OFF_SIZE, OFF_RUN, OFF_COMMON, OFF_X, OFF_Y = 0, 4, 8, 0x44, 0x4C, 0x54


def _pages(p):
    NP = 1 << 19
    pages = np.zeros(NP, dtype=bool)
    for b, s, pr in p.regions():
        if b < 0x80000000:
            a0, a1 = b >> 12, min((b + s) >> 12, NP - 1)
            if a0 < NP:
                pages[a0:a1 + 1] = True
    return pages, NP


def discover_runheader(p, verbose=False):
    """A real object table has a dense hoNumber sequence and valid hoCommon pointers."""
    from collections import defaultdict
    pages, NP = _pages(p)
    groups = defaultdict(list)
    for b, s, pr in p.regions():
        if not (0x1000 <= s <= 32 * 1024 * 1024 and (pr & 0x04 or pr & 0x08)):
            continue
        d = p.read(b, s)
        if not d or len(d) < 0x120:
            continue
        a = np.frombuffer(d[:len(d) // 4 * 4], dtype=np.uint32)
        n = len(a) - 24
        num = a[0:0 + n] & 0xFFFF
        size = a[1:1 + n]
        run = a[2:2 + n]
        common = a[17:17 + n]
        x = a[19:19 + n]
        y = a[21:21 + n]
        m = ((num < 300) & (size >= 0x40) & (size <= 0x20000) & ((size & 3) == 0) &
             (run > 0x01000000) & (run < 0x30000000) &
             pages[(common >> 12) & (NP - 1)] & (common > 0x01000000) & (common < 0x30000000) &
             (x > -20000) & (x < 60000) & (y > -20000) & (y < 60000))
        for i in np.nonzero(m)[0]:
            groups[int(run[i])].append(int(num[i]))
    best, best_score = None, 0
    for R, nums in groups.items():
        u = set(nums)
        if not (20 <= len(nums) <= 400 and len(u) >= 15):
            continue
        dens = len(nums) / (max(u) - min(u) + 1)
        score = len(nums) * dens
        if max(u) <= 300 and dens >= 0.75 and score > best_score:
            best, best_score = R, score
    if verbose:
        print('discover: %d groups, best R=%s score=%.0f' % (len(groups), hex(best) if best else None, best_score))
    return best


def enumerate_objects(p, R):
    objs = []
    for b, s, pr in p.regions():
        if not (0x1000 <= s <= 32 * 1024 * 1024 and (pr & 0x04 or pr & 0x08)):
            continue
        d = p.read(b, s)
        if not d or len(d) < 0x120:
            continue
        a = np.frombuffer(d[:len(d) // 4 * 4], dtype=np.uint32)
        for i in np.nonzero(a[2:len(a) - 24] == R)[0]:
            objs.append(b + int(i) * 4)
    return objs


def read_objects(p, objs):
    out = []
    for o in objs:
        d = p.read(o, 0x60)
        if not d or len(d) < 0x60:
            continue
        num, = struct.unpack('<h', d[OFF_NUM:OFF_NUM + 2])
        size, = struct.unpack('<i', d[OFF_SIZE:OFF_SIZE + 4])
        com, = struct.unpack('<I', d[OFF_COMMON:OFF_COMMON + 4])
        x, = struct.unpack('<i', d[OFF_X:OFF_X + 4])
        y, = struct.unpack('<i', d[OFF_Y:OFF_Y + 4])
        if not (0 <= num < 300 and 0x40 <= size <= 0x20000):
            continue
        out.append({'addr': o, 'num': num, 'size': size, 'com': com, 'x': x, 'y': y})
    return out


def get_state(pid=None, refresh=False):
    pid = pid or brtool.find_pid('Blood root.exe')[0]
    p = brtool.Process(pid)
    R = None
    if not refresh and os.path.exists(CACHE):
        try:
            R = json.load(open(CACHE)).get('runhdr')
        except Exception:
            R = None
    objs = enumerate_objects(p, R) if R else []
    if len(objs) < 25:
        R = discover_runheader(p, verbose=True)
        objs = enumerate_objects(p, R)
        json.dump({'runhdr': R}, open(CACHE, 'w'))
    rows = read_objects(p, objs)
    return {'runhdr': R, 'objects': rows}


def player_proxy(rows):
    """The player is drawn as a rigid cluster of ~12 sprites; use their median position."""
    if not rows:
        return None
    pts = [(r['x'], r['y']) for r in rows if 600 <= r['size'] <= 900]
    if not pts:
        return None
    xs = sorted(p[0] for p in pts)
    ys = sorted(p[1] for p in pts)
    return (xs[len(xs) // 2], ys[len(ys) // 2])


def map_fingerprint(rows):
    """Stable per-level signature: layout of object sizes and spawn positions."""
    sig = sorted((r['size'], r['num'] // 8) for r in rows)
    h = 1469598103934665603
    for a, b in sig:
        h = ((h ^ (a * 1000003 + b)) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return '%016x' % h


if __name__ == '__main__':
    st = get_state(refresh='--refresh' in sys.argv)
    print('runheader %08x  objects %d' % (st['runhdr'], len(st['objects'])))
    print('player proxy:', player_proxy(st['objects']))
    print('map fingerprint:', map_fingerprint(st['objects']))
    c = Counter(r['com'] for r in st['objects'])
    print('distinct types:', len(c), ' largest types:', [(hex(k), v) for k, v in c.most_common(4)])
    json.dump(st, open(os.path.join(os.path.dirname(CACHE), 'state.json'), 'w'), default=str)
