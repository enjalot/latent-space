"""Sidecar for the cluster prototype's map layers and hull shapes (does not touch the world bundles).

  <cluster>/proto-aux/map/points.i16.bin      N x 3 int16, the existing BL 3D UMAP in scene units
        ((p * 2 - 1) * 32767), rows in one fixed random order so any prefix is a uniform sample
  <cluster>/proto-aux/map/grid.bin            occupied 160^3 voxels (the game's grid):
        u8 xyz[m*3], then u16 count[m] (clipped at 65535)
  <cluster>/proto-aux/map/<bundle>/labels.u16.bin   cluster index (position in top.json) per point, same order
  <cluster>/proto-aux/map/<bundle>/grid.u16.bin     majority cluster index per voxel
  <cluster>/proto-aux/map/<bundle>/hulls.json       per cluster, in top.json order:
        { c: centre (scene units), r: circumradius, inr: inscribed radius / r, v: unit-space vertices (flat),
          f: triangle indices (flat), purity, coverage }  and  stats for the whole bundle

A hull is the convex hull of a cluster's CORE: the `KEEP` share of its members nearest its densest spot in the
map (densest voxel of a smoothed 40^3 histogram), reduced to the support points along 96 directions.
The full membership is not convex in the map: hulls of all members overlap almost everywhere (stats.full).

Usage: <python> build_map.py
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import sys, json, os
from pathlib import Path
import numpy as np
from scipy import ndimage
from scipy.spatial import ConvexHull

ROOT = CFG.cluster; OUT = ROOT / 'proto-aux' / 'map'
BUNDLES = sys.argv[1:] or ['world-v1', 'world-v1-leiden', 'world-v1-alt', 'world-v1-cleiden', 'world-v1-cleiden-umap', 'world-v1-cleiden-blend', 'world-v1-cleiden-refine', 'world-v2-cleiden65k']   # name bundles on the command line to build only those
KEEP, DIRS = 0.3, 96
P = np.load(f'{CFG.scale}/bl-1m/coords3d.f32.npy').astype(np.float64)      # [0,1]^3
V = np.load(f'{CFG.scale}/bl-1m/voxel160.u8.npy')
N = len(P)
OUT.mkdir(parents=True, exist_ok=True)
perm = np.random.default_rng(20261117).permutation(N)
(np.clip((P[perm] * 2 - 1) * 32767, -32767, 32767)).astype('<i2').tofile(OUT / 'points.i16.bin')
key = V[:, 0].astype(np.int64) * 25600 + V[:, 1].astype(np.int64) * 160 + V[:, 2]
vox, vinv, vcount = np.unique(key, return_inverse=True, return_counts=True)
with open(OUT / 'grid.bin', 'wb') as f:
    f.write(np.stack([vox // 25600, vox // 160 % 160, vox % 160], 1).astype('u1').tobytes()); f.write(np.minimum(vcount, 65535).astype('<u2').tobytes())
print('points', N, 'voxels', len(vox), 'largest voxel', vcount.max())

g = (1 + 5 ** .5) / 2; i = np.arange(DIRS) + .5
phi = np.arccos(1 - 2 * i / DIRS); th = 2 * np.pi * i / g
FIB = np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], 1)


def inside(H, X): return (X @ H.equations[:, :3].T + H.equations[:, 3] <= 1e-9).all(1)


def mode(X, G=40):
    v = np.minimum((X * G).astype(int), G - 1); occ = np.zeros((G, G, G)); np.add.at(occ, tuple(v.T), 1)
    occ = ndimage.gaussian_filter(occ, 1.0); return (np.array(np.unravel_index(occ.argmax(), occ.shape)) + .5) / G


def members_in(H, pts):
    box = ((P >= pts.min(0)) & (P <= pts.max(0))).all(1); idx = np.flatnonzero(box)
    return idx[inside(H, P[idx])]


done = {}
for bundle in BUNDLES:
    top = json.loads((ROOT / bundle / 'top.json').read_text()); out = OUT / bundle
    name = top.get('labelsName') or bundle
    if name in done:                                   # same clustering, different interiors: share the files
        if out.is_symlink() or out.exists(): os.system(f'rm -rf "{out}"')
        os.symlink(done[name], out); print(bundle, '->', done[name]); continue
    out.mkdir(parents=True, exist_ok=True); done[name] = bundle
    lab = np.full(N, 65535, np.int64)
    for ci, c in enumerate(top['clusters']):
        n = json.loads((ROOT / bundle / c['interior']['meta']).read_text())['count']
        lab[np.fromfile(ROOT / bundle / c['interior']['bin'], dtype='<u4', count=n)] = ci
    assert (lab < 65535).all()
    lab[perm].astype('<u2').tofile(out / 'labels.u16.bin')
    K = len(top['clusters'])
    votes = np.zeros((len(vox), K), np.int32); np.add.at(votes, (vinv, lab), 1)
    votes.argmax(1).astype('<u2').tofile(out / 'grid.u16.bin')
    hulls = []; multi = np.zeros(N, np.int16); multi_full = np.zeros(N, np.int16); pur_full = []
    for ci, c in enumerate(top['clusters']):
        X = P[lab == ci]
        if len(X) < 8: X = X + np.random.default_rng(ci).normal(0, 1e-4, (8, 3))[:len(X)] if len(X) >= 4 else np.r_[X, X[:1] + np.random.default_rng(ci).normal(0, 2e-3, (8, 3))]
        d = np.linalg.norm(X - mode(X), axis=1); core = X[d <= np.quantile(d, KEEP)]
        if len(core) < 8: core = X
        centre = core.mean(0)
        pts = core[np.unique(((core - centre) @ FIB.T).argmax(0))]
        H = ConvexHull(pts); verts = pts[H.vertices]; remap = {v: k for k, v in enumerate(H.vertices)}
        faces = []
        for s, eq in zip(H.simplices, H.equations):                           # wind outward
            a, b, cc = pts[s]
            faces += [remap[s[0]], remap[s[1]], remap[s[2]]] if np.dot(np.cross(b - a, cc - a), eq[:3]) > 0 else [remap[s[0]], remap[s[2]], remap[s[1]]]
        r = float(np.linalg.norm(verts - centre, axis=1).max())
        inr = float((-(H.equations[:, :3] @ centre + H.equations[:, 3])).min() / r)
        ins = members_in(H, pts); multi[ins] += 1
        own = lab[ins] == ci
        if c.get('kind') != 'mote':
            HF = ConvexHull(X); insf = members_in(HF, X); multi_full[insf] += 1; pur_full.append(float((lab[insf] == ci).mean()))
        hulls.append(dict(c=[round(float(x), 5) for x in centre * 2 - 1], r=round(r * 2, 5), inr=round(inr, 4),
                          v=[round(float(x), 4) for x in ((verts - centre) / r).ravel()], f=[int(x) for x in faces],
                          purity=round(float(own.mean()), 3), coverage=round(float(own.sum() / max(1, (lab == ci).sum())), 3)))
    solid = [h for h, c in zip(hulls, top['clusters']) if c.get('kind') != 'mote']
    stats = dict(keep=KEEP, directions=DIRS, clusters=len(solid),
                 purityMedian=float(np.median([h['purity'] for h in solid])), coverageMedian=float(np.median([h['coverage'] for h in solid])),
                 vertsMedian=float(np.median([len(h['v']) / 3 for h in hulls])), trisTotal=int(sum(len(h['f']) / 3 for h in hulls)),
                 pointsIn=[float((multi == k).mean()) for k in (0, 1, 2)] + [float((multi >= 3).mean())],
                 full=dict(purityMedian=float(np.median(pur_full)), pointsIn=[float((multi_full == k).mean()) for k in (0, 1, 2)] + [float((multi_full >= 3).mean())]))
    (out / 'hulls.json').write_text(json.dumps(dict(stats=stats, hulls=hulls), separators=(',', ':')))
    print(bundle, json.dumps(stats))
