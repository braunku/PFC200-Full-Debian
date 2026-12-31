#!/usr/bin/env python3
"""Compare two device tree blobs by path and property, ignoring phandle numbering."""
import struct, sys

def load(path):
    b = open(path, 'rb').read()
    magic, _, off, stroff = struct.unpack('>4I', b[:16])
    assert magic == 0xd00dfeed, path
    out, stack, p = {}, [], off
    while True:
        tok, = struct.unpack('>I', b[p:p+4]); p += 4
        if tok == 1:
            e = b.index(0, p); stack.append(b[p:e].decode()); p = (e + 4) & ~3
            out['/'.join(stack) or '/'] = {}
        elif tok == 2: stack.pop()
        elif tok == 3:
            n, so = struct.unpack('>2I', b[p:p+8]); p += 8
            name = b[stroff+so:b.index(0, stroff+so)].decode()
            out['/'.join(stack) or '/'][name] = b[p:p+n]; p = (p + n + 3) & ~3
        elif tok == 9: return out

def norm(t):
    ph = {v['phandle']: k for k, v in t.items() if 'phandle' in v}
    r = {}
    for k, v in t.items():
        if k.startswith('/__'): continue
        r[k] = {n: tuple(ph.get(d[i:i+4], d[i:i+4].hex()) if int.from_bytes(d[i:i+4], 'big') > 0 else '00000000'
                         for i in range(0, len(d), 4)) if len(d) % 4 == 0 and not (d[-1:] == b'\0' and d[:1].isalpha()) else d
                for n, d in v.items() if n not in ('phandle', 'linux,phandle')}
    return r

a, b = (norm(load(p)) for p in sys.argv[1:3])
for k in sorted(a.keys() - b.keys()): print('- node', k)
for k in sorted(b.keys() - a.keys()): print('+ node', k)
for k in sorted(a.keys() & b.keys()):
    for n in sorted(a[k].keys() | b[k].keys()):
        if a[k].get(n) != b[k].get(n): print(f'~ {k} {n}: {a[k].get(n)} -> {b[k].get(n)}'[:260])
