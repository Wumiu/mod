# -*- coding: utf-8 -*-
"""Sequential unpacker for the chunked zlib container used by Blood root.dat."""
import zlib, mmap, struct, sys, json, os

PATH = r'D:\game2\blood root\Blood root.dat'
OUT = r'D:\game2\blood root\_dev\datdump'
os.makedirs(OUT, exist_ok=True)

f = open(PATH, 'rb')
m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
n = len(m)
print('size', n)

HDR = 32  # observed header length before first chunk tag
print('header', m[:HDR].hex(' '))

# Walk forward: at each position try to find the next zlib stream start.
pos = HDR
chunks = []
tries = 0
while pos < n - 8:
    i = m.find(b'\x78\xda', pos, min(pos + 1 << 20, n))
    if i < 0:
        break
    d = zlib.decompressobj()
    out = []
    p = i
    ok = False
    try:
        while p < n:
            block = m[p:p + 1 << 20]
            if not block:
                break
            out.append(d.decompress(block))
            p += len(block)
            if d.eof:
                ok = True
                break
    except zlib.error:
        ok = False
    tries += 1
    if ok:
        data = b''.join(out)
        chunks.append({'off': i, 'clen': p - len(d.unused_data) - i, 'ulen': len(data)})
        pos = p - len(d.unused_data)
    else:
        pos = i + 2
    if len(chunks) % 200 == 0 and chunks:
        print('chunks', len(chunks), 'pos', pos)

print('total chunks', len(chunks), 'tries', tries)
json.dump(chunks, open(os.path.join(OUT, 'index.json'), 'w'))
sizes = sorted((c['ulen'] for c in chunks), reverse=True)[:10]
print('largest uncompressed', sizes)
