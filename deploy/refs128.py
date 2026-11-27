#!/usr/bin/env python3
"""128 px thumbnails for a MONET world that has 256 px refs: proto-aux/<world>/refs128/<id>.bin, same layout as refs/
(u32 off | u16 len | u16 shard).

- MONET rows: the 128 px release keeps the 256 px store's shards and row order, so each 256 px ref is turned back into
  its row (by its start offset) and looked up in the 128 px offsets. Nothing is re-encoded.
- A world's own images (local-surgery arrivals, shard ids 65528.. in <world>/thumbs-<id>.blob): re-encoded to 128 px
  with the settings of latent-craft's release (RGB, Lanczos, WebP quality 80, method 4) into new blobs
  <world>/thumbs-<60000..>.blob of at most 256 MB each, so Cloudflare can cache them (its limit is 512 MB an object).
  The 256 px blobs are left alone.
Usage: python deploy/refs128.py <world>      (AUX_WORKERS, default 8)"""
import io, json, os, sys
from multiprocessing import get_context
from pathlib import Path
import numpy as np

S256 = Path('/data2/monet/pool-20m-thumbs256/shards'); S128 = Path('/data/latent-craft/releases/monet-thumbs128-20260908a/shards')
ROOT = Path('/data2/hunt-lab/cluster'); AUX = ROOT / 'proto-aux'; NS = 10880; OWN0 = 60000; CAP = 256 * 2**20; U32 = np.uint64(32)
world = sys.argv[1]; src = AUX / world / 'refs'; out = AUX / world / 'refs128'; out.mkdir(exist_ok=True); W = ROOT / world


def small(job):
    from PIL import Image
    sh, spans = job; res = []
    with open(W / f'thumbs-{sh}.blob', 'rb') as f:
        for o, l in spans:
            f.seek(o); im = Image.open(io.BytesIO(f.read(l))).convert('RGB'); im.thumbnail((128, 128), Image.LANCZOS)
            b = io.BytesIO(); im.save(b, 'WEBP', quality=80, method=4); res.append(b.getvalue())
    return res


def read(f):
    buf = f.read_bytes(); n = len(buf) // 8
    return np.frombuffer(buf, '<u4', n).astype(np.uint64), np.frombuffer(buf, '<u2', n, n * 4), np.frombuffer(buf, '<u2', n, n * 6)


files = sorted(src.glob('*.bin'))
# ---- the world's own images -> 128 px blobs -------------------------------------------------------------------------
own = {}
for f in files:
    off, ln, sh = read(f); m = (sh >= NS) & (ln > 0)
    for s in np.unique(sh[m]): own.setdefault(int(s), []).append(np.stack([off[m & (sh == s)], ln[m & (sh == s)].astype(np.uint64)], 1))
table = {}                                            # source shard -> (sorted 256 px offsets, new shard, new offset, new length)
if own:
    for old in W.glob('thumbs-6[0-4]???.blob'): old.unlink()
    nid = OWN0; fh = open(W / f'thumbs-{nid}.blob', 'wb'); made = []
    with get_context('fork').Pool(int(os.environ.get('AUX_WORKERS', '8'))) as pool:
        for s in sorted(own):
            sp = np.unique(np.concatenate(own[s]), axis=0); assert len(np.unique(sp[:, 0])) == len(sp)
            jobs = [(s, [(int(o), int(l)) for o, l in sp[i:i + 2000]]) for i in range(0, len(sp), 2000)]; ns = np.zeros(len(sp), np.uint16); no = np.zeros(len(sp), np.uint64); nl = np.zeros(len(sp), np.uint64); k = 0
            for res in pool.imap(small, jobs):
                for b in res:
                    assert len(b) < 65536
                    if fh.tell() + len(b) > CAP: made.append(fh.tell()); fh.close(); nid += 1; fh = open(W / f'thumbs-{nid}.blob', 'wb')
                    ns[k] = nid; no[k] = fh.tell(); nl[k] = len(b); fh.write(b); k += 1
            table[s] = (sp[:, 0], ns, no, nl); print(f'  shard {s}: {len(sp):,} images, {int(sp[:, 1].sum()) / 1e9:.2f} GB at 256 px -> {int(nl.sum()) / 1e9:.2f} GB', flush=True)
    made.append(fh.tell()); fh.close(); assert nid < 65528
    (W / 'thumbs128.json').write_text(json.dumps(dict(what='128 px copies of thumbs-65528..65535.blob (deploy/refs128.py); refs in proto-aux/<world>/refs128', shards=list(range(OWN0, nid + 1)), bytes=made)))
    print(f'own images: {len(made)} blobs thumbs-{OWN0}..{nid}.blob, {sum(made) / 1e9:.2f} GB')
# ---- refs -----------------------------------------------------------------------------------------------------------
k256, o128 = [], []
for s in range(NS):
    a = np.fromfile(S256 / f'{s:04d}.offsets.u64', dtype='<u8'); b = np.fromfile(S128 / f'{s:04d}.offsets.u64', dtype='<u8'); assert len(a) == len(b), s
    k256.append(a + (np.uint64(s) << U32)); o128.append(b)
k256 = np.concatenate(k256); o128 = np.concatenate(o128); assert (np.diff(k256.astype(np.int64)) >= 0).all()
total = gone = b256 = b128 = mine = 0
for f in files:
    off, ln, sh = read(f); n = len(off)
    ok = (ln > 0) & (sh < NS); i = np.searchsorted(k256, off + (sh.astype(np.uint64) << U32), side='right') - 1; i[~ok] = 0
    assert (k256[i[ok]] & np.uint64(0xffffffff) == off[ok]).all(), f.name
    o = np.where(ok, o128[i], 0); l = np.where(ok, o128[i + 1] - o128[i], 0); s2 = sh.copy()
    for s, (k, ns, no, nl) in table.items():
        m = (sh == s) & (ln > 0)
        if m.any(): j = np.searchsorted(k, off[m]); assert (k[j] == off[m]).all(); o[m] = no[j]; l[m] = nl[j]; s2[m] = ns[j]; mine += int(m.sum())
    assert o.max() < 2**32 and l.max() < 65536
    (out / f.name).write_bytes(o.astype('<u4').tobytes() + l.astype('<u2').tobytes() + s2.astype('<u2').tobytes())
    total += n; gone += int((l == 0).sum()); b256 += int(ln.sum()); b128 += int(l.sum())
print(f'{world}: {total:,} refs ({mine:,} to the world\'s own images), {gone:,} without a thumbnail, mean {b256 / total:,.0f} bytes at 256 px, {b128 / total:,.0f} at 128 px')
