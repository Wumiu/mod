# -*- coding: utf-8 -*-
"""Watch alterable values of objects near a fixed point; log every change with timestamps."""
import json, struct, sys, time
import brtool
import game_state

DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 120.0
CX, CY = 956, 673
OUT = r'D:\game2\blood root\_dev\watch.jsonl'

pid = brtool.find_pid('Blood root.exe')[0]
p = brtool.Process(pid)
st = game_state.get_state(pid)
near = [r for r in st['objects'] if abs(r['x'] - CX) < 90 and abs(r['y'] - CY) < 90]
print('watching %d objects near (%d,%d)' % (len(near), CX, CY), flush=True)
for r in near:
    print('   %08x n=%3d pos=(%d,%d)' % (r['addr'], r['num'], r['x'], r['y']), flush=True)


def readvals(a):
    d = p.read(a, 0x60)
    if not d:
        return None
    com, = struct.unpack('<I', d[0x44:0x48])
    if not (0x10000 < com < 0x80000000):
        return None
    cd = p.read(com, 0x40)
    if not cd:
        return None
    ocv, = struct.unpack('<H', cd[0x26:0x28])
    if not (4 <= ocv <= 0x2000):
        return None
    vd = p.read(com + ocv, 4 + 32 * 4)
    if not vd:
        return None
    cnt, = struct.unpack('<H', vd[0:2])
    if not (1 <= cnt <= 32):
        return None
    return list(struct.unpack('<%di' % cnt, vd[2:2 + 4 * cnt]))


state = {r['addr']: readvals(r['addr']) for r in near}
f = open(OUT, 'w', encoding='utf-8')
t0 = time.time()
while time.time() - t0 < DUR:
    t = round(time.time() - t0, 2)
    for r in near:
        a = r['addr']
        cur = readvals(a)
        if cur is None:
            continue
        old = state.get(a)
        if old != cur:
            f.write(json.dumps({'t': t, 'a': a, 'n': r['num'], 'old': old, 'new': cur}) + '\n')
            f.flush()
            state[a] = cur
    time.sleep(0.05)
f.close()
print('watch done', flush=True)
