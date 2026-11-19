"""Sidecar for the shape gallery page (shapes.html): where each of a cluster's images sits in the ORIGINAL map, in the
same order as the bundle's interior file, so a page can move every image from its map place to its interior place.

  /data2/hunt-lab/cluster/proto-aux/members/<bundle>/<id>.i16.bin   count x 3 int16, map position in scene units
        ((p * 2 - 1) * 32767, the frame of proto-aux/map/points.i16.bin), rows in the order of clusters/<id>.bin
  /data2/hunt-lab/cluster/proto-aux/members/<bundle>/gallery.json   per cluster, in top.json order:
        { id, count, grid, leaves, pieces, fill, long, flat, spread, core }  and  picks: [{ index, why }]
        pieces = 26-connected groups of occupied interior cells; fill = occupied cells / grid^3;
        long, flat = ratios of the interior point cloud's principal standard deviations (1st/2nd, 2nd/3rd);
        spread, core = distance from the cluster's median map place holding 90% / 50% of its images (map width = 1)

Does not touch the world bundles. Usage: /data2/hunt-lab/cluster/venv/bin/python build_members.py [bundle ...]
"""
import sys, json
from pathlib import Path
import numpy as np
from scipy import ndimage as ndi

ROOT = Path('/data2/hunt-lab/cluster'); OUT = ROOT / 'proto-aux' / 'members'
BUNDLES = sys.argv[1:] or ['world-v2-cleiden65k']
P = np.load('/data2/hunt-lab/scale/bl-1m/coords3d.f32.npy').astype(np.float64)      # [0,1]^3, substrate row order
for bundle in BUNDLES:
    top = json.loads((ROOT / bundle / 'top.json').read_text()); out = OUT / bundle; out.mkdir(parents=True, exist_ok=True)
    recs = []
    for c in top['clusters']:
        meta = json.loads((ROOT / bundle / c['interior']['meta']).read_text()); n = meta['count']; g = meta['grid']
        raw = (ROOT / bundle / c['interior']['bin']).read_bytes()
        rows = np.frombuffer(raw, '<u4', n); xyz = np.frombuffer(raw, '<i2', n * 3, n * 4).reshape(n, 3) / 32767
        m = P[rows]
        np.clip((m * 2 - 1) * 32767, -32767, 32767).astype('<i2').tofile(out / f"{c['id']}.i16.bin")
        cells = np.array([l['cell'] for l in meta['leaves']], int).reshape(-1, 3)
        occ = np.zeros((g,) * 3, bool); occ[tuple(cells.T)] = True
        sd = np.sqrt(np.maximum(np.linalg.eigvalsh(np.cov(xyz.T))[::-1], 1e-12))
        d = np.linalg.norm(m - np.median(m, 0), axis=1)
        recs.append(dict(id=c['id'], count=n, grid=g, leaves=len(cells), pieces=int(ndi.label(occ, np.ones((3, 3, 3)))[1]),
                         fill=round(len(cells) / g ** 3, 4), long=round(float(sd[0] / sd[1]), 3), flat=round(float(sd[1] / sd[2]), 3),
                         spread=round(float(np.quantile(d, .9)), 4), core=round(float(np.quantile(d, .5)), 4)))
    # a small, varied set: each pick is the extreme of one measure among clusters not picked yet
    picks = []; used = set()
    def pick(key, why, sign=1):
        i = max((i for i in range(len(recs)) if i not in used), key=lambda i: sign * recs[i][key]); used.add(i); picks.append(dict(index=i, why=why))
    pick('count', 'the largest'); pick('count', 'the smallest', -1); pick('pieces', 'the most separate pieces'); pick('long', 'the most stretched')
    pick('flat', 'the flattest'); pick('fill', 'the most solid'); pick('spread', 'the most scattered on the map'); pick('spread', 'the tightest on the map', -1)
    (out / 'gallery.json').write_text(json.dumps(dict(bundle=bundle, clusters=recs, picks=picks), separators=(',', ':')))
    print(bundle, len(recs), 'clusters;', 'picks:', [(p['why'], recs[p['index']]) for p in picks])
