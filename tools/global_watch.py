# -*- coding: utf-8 -*-
"""Watch whole-process memory for decreases: the signature of damage and MP spend."""
import json, sys, time
import numpy as np
import brtool

DURATION = float(sys.argv[1]) if len(sys.argv) > 1 else 75.0
OUT = sys.argv[2] if len(sys.argv) > 2 else r'_dev/global_watch.jsonl'

pid = brtool.find_pid('Blood root.exe')[0]
p = brtool.Process(pid)
regions = [(b, s) for b, s, pr in p.regions()
           if 0x1000 <= s <= 64 * 1024 * 1024 and (pr & 0x04 or pr & 0x08)]
print('pid %d regions %d MB %d' % (pid, len(regions), sum(s for _, s in regions) // 1048576), flush=True)

prev = {}
out = open(OUT, 'w', encoding='utf-8')
t0 = time.time()
passes = 0
stopped = 'duration'
try:
    while time.time() - t0 < DURATION:
        ts = round(time.time() - t0, 2)
        events = []
        for b, s in regions:
            d = p.read(b, s)
            if not d or len(d) < 8:
                continue
            cur = np.frombuffer(d[:len(d) // 4 * 4], dtype=np.int32)
            old = prev.get(b)
            if old is not None and len(old) == len(cur):
                delta = old.astype(np.int64) - cur.astype(np.int64)
                m = (delta >= 1) & (delta <= 5000) & (cur >= 0) & (cur <= 1000000)
                for i in np.nonzero(m)[0]:
                    events.append((b + int(i) * 4, int(old[i]), int(cur[i])))
            prev[b] = cur
        if events:
            out.write(json.dumps({'t': ts, 'e': events}) + '\n')
            out.flush()
        passes += 1
        time.sleep(max(0.0, 0.5 - (time.time() - t0 - ts)))
except KeyboardInterrupt:
    stopped = 'user_stopped'
finally:
    out.close()
print('done passes=%d elapsed=%.1f stopped=%s file=%s' % (passes, time.time() - t0, stopped, OUT), flush=True)
