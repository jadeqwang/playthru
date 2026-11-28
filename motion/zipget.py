#!/usr/bin/env python3
"""zipget.py: list / extract single members of a REMOTE zip with HTTP range requests (no full download: a 1.5 GB dataset zip costs a
few hundred KB per clip). Members are CRC32-checked after inflating. Supports zip64 and stored / deflated members.

usage: zipget.py URL list
       zipget.py URL get OUTDIR MEMBER [MEMBER ...]
as a module: entries(url) -> {name: (method, csize, usize, offset, crc)}; get(url, ents, member, out_path)
"""
import os, struct, sys, urllib.request, zlib

UA = {'User-Agent': 'playthru-downloader/1'}


def _rng(url, a, b):
    r = urllib.request.Request(url, headers={**UA, 'Range': f'bytes={a}-{b}'})
    with urllib.request.urlopen(r, timeout=120) as f:
        if f.status != 206: raise IOError(f'server ignored the Range request (HTTP {f.status}): {url}')
        return f.read()


def _size(url):
    r = urllib.request.Request(url, method='HEAD', headers=UA)
    with urllib.request.urlopen(r, timeout=60) as f: return int(f.headers['Content-Length'])


def entries(url):
    N = _size(url); tail = _rng(url, max(0, N - 70000), N - 1); i = tail.rfind(b'PK\x05\x06')
    if i < 0: raise IOError('no zip end-of-central-directory record')
    cd_size, cd_off = struct.unpack('<II', tail[i + 12:i + 20])
    if cd_off == 0xffffffff:
        j = tail.rfind(b'PK\x06\x06'); cd_size, cd_off = struct.unpack('<QQ', tail[j + 40:j + 56])
    cd = _rng(url, cd_off, cd_off + cd_size - 1); ents = {}; p = 0
    while p < len(cd) and cd[p:p + 4] == b'PK\x01\x02':
        meth, = struct.unpack('<H', cd[p + 10:p + 12]); crc, csz, usz = struct.unpack('<III', cd[p + 16:p + 28])
        nl, el, cl = struct.unpack('<HHH', cd[p + 28:p + 34])
        off, = struct.unpack('<I', cd[p + 42:p + 46]); name = cd[p + 46:p + 46 + nl].decode('utf8', 'replace'); ex = cd[p + 46 + nl:p + 46 + nl + el]
        q = 0
        while q < len(ex):
            hid, hl = struct.unpack('<HH', ex[q:q + 4])
            if hid == 1:
                vals = list(struct.unpack('<' + 'Q' * (hl // 8), ex[q + 4:q + 4 + hl]))
                if usz == 0xffffffff: usz = vals.pop(0)
                if csz == 0xffffffff: csz = vals.pop(0)
                if off == 0xffffffff: off = vals.pop(0)
            q += 4 + hl
        ents[name] = (meth, csz, usz, off, crc); p += 46 + nl + el + cl
    return ents


def get(url, ents, member, out_path):
    m, c, u, o, crc = ents[member]
    h = _rng(url, o, o + 29); nl, el = struct.unpack('<HH', h[26:30])
    d = _rng(url, o + 30 + nl + el, o + 30 + nl + el + c - 1)
    d = zlib.decompress(d, -15) if m == 8 else d
    if m not in (0, 8): raise IOError(f'unsupported compression method {m}')
    if len(d) != u or (zlib.crc32(d) & 0xffffffff) != crc: raise IOError(f'CRC / size mismatch for {member}')
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    tmp = out_path + '.part'; open(tmp, 'wb').write(d); os.replace(tmp, out_path)
    return len(d)


if __name__ == '__main__':
    url = sys.argv[1]; E = entries(url)
    if sys.argv[2] == 'list':
        for n, (m, c, u, o, crc) in E.items(): print(u, n)
    else:
        for n in sys.argv[4:]:
            print('got', n, get(url, E, n, os.path.join(sys.argv[3], os.path.basename(n))))
