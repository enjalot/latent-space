"""Synthetic hexmap-1 bundle at real scale (~317K cells, 2,000 clusters, 50 families) for measuring the far view.
Cells, clusters and families only: no atlas, no members, no preview levels (the page must cope without them).

    UV_CACHE_DIR=/data/cache/uv uv run --with numpy --with scipy python proto/hexmap/tools/make_big.py /data2/hunt-lab/hexmap/viewer-big
"""
import json, math, os, sys, time
import numpy as np
from scipy.spatial import cKDTree

OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
rng = np.random.default_rng(5)
Rad = int(os.environ.get('RAD', 540))
q, r = np.meshgrid(np.arange(-Rad, Rad + 1), np.arange(-Rad, Rad + 1), indexing='xy')
q, r = q.ravel(), r.ravel(); keep = np.abs(q + r) <= Rad; q, r = q[keep], r[keep]
x, y = math.sqrt(3) * (q + r / 2), 1.5 * r
NC, NF = int(os.environ.get('NC', 2000)), int(os.environ.get('NF', 50))
cent = rng.uniform(-1, 1, (NC, 2)) * [Rad * 1.5, Rad * 1.2]
fam_c = rng.uniform(-1, 1, (NF, 2)) * [Rad * 1.5, Rad * 1.2]
fam = cKDTree(fam_c).query(cent)[1]
lab = cKDTree(cent).query(np.c_[x, y])[1]
# trim to a blobby continent shape
blob = np.hypot(x / 1.2, y) < Rad * 1.25 * (0.75 + 0.25 * np.sin(np.arctan2(y, x) * 3))
G = {}
key = (q + 1000) * 4000 + (r + 1000)
pos = {int(k): i for i, k in enumerate(key)}
NB = [(1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1)]
water = ~blob
for dq, dr in NB:      # one hexagon of water between clusters (the lower id gives way)
    nk = (q + dq + 1000) * 4000 + (r + dr + 1000)
    j = np.array([pos.get(int(k), -1) for k in nk])
    ok = j >= 0
    water[ok & (lab[np.where(ok, j, 0)] != lab) & (lab[np.where(ok, j, 0)] > lab)] = True
    water[ok & (fam[lab[np.where(ok, j, 0)]] != fam[lab])] = True        # families: both sides give way
sel = ~water
q, r, x, y, lab = q[sel], r[sel], x[sel], y[sel], lab[sel]
order = np.lexsort((q, r, lab)); q, r, x, y, lab = q[order], r[order], x[order], y[order], lab[order]
n = len(q); print('cells', n)
rec = np.zeros(n, dtype=[('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep', '<u4'), ('cr', 'u1'), ('cg', 'u1'),
                         ('cb', 'u1'), ('flags', 'u1'), ('share', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])
rec['q'] = q; rec['r'] = r; rec['cluster'] = lab; rec['count'] = rng.lognormal(4, 0.8, n).clip(1, 60000).astype(np.uint16)
hue = rng.random(NC)[lab]
rec['cr'] = (120 + 80 * np.sin(6.28 * hue) + rng.normal(0, 20, n)).clip(0, 255); rec['cg'] = (110 + 60 * np.sin(6.28 * hue + 2) + rng.normal(0, 20, n)).clip(0, 255)
rec['cb'] = (100 + 60 * np.sin(6.28 * hue + 4) + rng.normal(0, 20, n)).clip(0, 255); rec['packing'] = rng.integers(0, 256, n)
rec.tofile(f'{OUT}/cells.bin')
clusters, starts = [], np.searchsorted(lab, np.arange(NC))
for c in range(NC):
    s, e = starts[c], (starts[c + 1] if c + 1 < NC else n)
    if e <= s: continue
    m = slice(s, e); xs, ys = x[m], y[m]; i = int(np.argmin((xs - xs.mean()) ** 2 + (ys - ys.mean()) ** 2))
    clusters.append(dict(id=c, name=f'region {c}', name_overlap=float(rng.uniform(0.2, 0.9)), family=int(fam[c]), n=int(rec['count'][m].astype(np.int64).sum()),
                         n_cells=int(e - s), cell_start=int(s), state='base', collection_mix={'monet': 1}, label=[float(xs[i]), float(ys[i])], rep=[]))
json.dump(clusters, open(f'{OUT}/clusters.json', 'w'))
fams = []
for f in range(NF):
    cs = [c for c in clusters if c['family'] == f]
    if not cs: continue
    lx = np.mean([c['label'][0] for c in cs]); ly = np.mean([c['label'][1] for c in cs])
    fams.append(dict(id=f, name=f'family {f}', n=sum(c['n'] for c in cs), n_clusters=len(cs), clusters=[c['id'] for c in cs], label=[float(lx), float(ly)]))
json.dump(fams, open(f'{OUT}/families.json', 'w'))
json.dump(dict(format='hexmap-1', name=os.path.basename(OUT.rstrip('/')), n_rows=int(rec['count'].astype(np.int64).sum()), n_cells=n, n_clusters=len(clusters), n_families=len(fams),
               cell_target=64, bounds=[float(x.min() - 3), float(y.min() - 3), float(x.max() + 3), float(y.max() + 3)],
               collections=[dict(id=0, key='monet', name='synthetic', n=n, kind='base', colour='#c8ccd4')], thumb_stores=dict(stores=[]),
               atlas=dict(block=16, sizes=[32, 96], blocks=[]), lod=[], built=dict(command=' '.join(sys.argv), utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))),
          open(f'{OUT}/manifest.json', 'w'))
open(f'{OUT}/README.md', 'w').write(__doc__)
print('done', n, len(clusters), len(fams))
