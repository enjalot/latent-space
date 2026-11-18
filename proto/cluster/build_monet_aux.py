"""Sidecars for the MONET worlds (world-monet-v0, world-monet-v1-leaf16, world-monet-v1-leaf18 and their sub-worlds).
Does not touch the BL bundles or their sidecars; the BL builders (build_aux / build_shapes / build_faces / build_map)
are unchanged and their logic is copied here, so the files have the formats the prototype already reads.

  proto-aux/<world>/refs/<id>.bin          MONET layout, 8 bytes per image, in clusters/<id>.bin order:
                                           u32 off[n] | u16 len[n] | u16 shard[n]   -> bytes [off, off+len) of
                                           /hunt-lab/data/monet-thumbs256/<shard:04d>.blob (256 px WebP)
  proto-aux/shapes/<world>/                shapes.json, shapes.bin, wrap.bin   (build_shapes.py's formats)
  proto-aux/faces/<world>/                 faces.webp, faces.json              (build_faces.py's formats)
  proto-aux/map/<world>/                   hulls.json, labels.u16.bin, grid.u16.bin, points.i16.bin, grid.bin (build_map.py's
                                           formats; points and grid are per world here, and the points are a uniform sample)
<world> is a top-level bundle or a sub-world ("world-monet-v1-leaf16/sub/12").

Usage: /data2/hunt-lab/cluster/venv/bin/python build_monet_aux.py <world> [<world> ...]
"""
import json, math, os, sys, time
from multiprocessing import get_context
from pathlib import Path
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import ConvexHull

ROOT = Path('/data2/hunt-lab/cluster'); AUX = ROOT / 'proto-aux'
M = Path('/data2/latent-basemap-research/ruler-20261109/m/hunt-monet')
POOL = Path('/data2/monet/pool-20m'); SHARDS = Path('/data2/monet/pool-20m-thumbs256/shards')
HEAD = Path('/data2/hunt-lab/scale/monet-19m/coords3d.f32.npy')
THUMB_LINK = Path('/data2/hunt-lab/monet-thumbs256')       # = ~/.agent/hunt-lab/data/monet-thumbs256, served at /hunt-lab/data/monet-thumbs256/
KEEP, DIRS = 0.3, 96
MAP_POINTS = 1_000_000


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


_O = {}


def offsets(shard):
    if shard not in _O:
        if len(_O) > 256:
            _O.clear()
        _O[shard] = np.fromfile(SHARDS / f'{shard:04d}.offsets.u64', dtype='<u8')
    return _O[shard]


def refs(world):
    top = json.loads((ROOT / world / 'top.json').read_text()); out = AUX / world / 'refs'; out.mkdir(parents=True, exist_ok=True)
    sh = np.load(POOL / 'prov_shard_idx.npy', mmap_mode='r'); lr = np.load(POOL / 'prov_local_row.npy', mmap_mode='r'); total = 0; missing = 0
    for c in top['clusters']:
        if c.get('subworld'):
            continue
        n = json.loads((ROOT / world / c['interior']['meta']).read_text())['count']; rows = np.fromfile(ROOT / world / c['interior']['bin'], dtype='<u4', count=n).astype(np.int64)
        s = np.asarray(sh[rows]).astype(np.int64); l = np.asarray(lr[rows]).astype(np.int64); off = np.zeros(n, np.int64); ln = np.zeros(n, np.int64)
        for u in np.unique(s):
            m = s == u; o = offsets(int(u)); off[m] = o[l[m]]; ln[m] = o[l[m] + 1] - o[l[m]]
        assert off.max() < 2 ** 32 and ln.max() < 65536 and s.max() < 65536
        missing += int((ln == 0).sum())
        with open(out / f"{c['id']}.bin", 'wb') as f:
            f.write(off.astype('<u4').tobytes()); f.write(ln.astype('<u2').tobytes()); f.write(s.astype('<u2').tobytes())
        total += n
    return dict(images=total, no_thumbnail=missing)


def shapes(world):
    """build_shapes.py's voxel shapes and shrinkwrapped shells (copied)."""
    top = json.loads((ROOT / world / 'top.json').read_text()); out = AUX / 'shapes' / world; out.mkdir(parents=True, exist_ok=True)
    index = []; blob = bytearray(); wblob = bytearray(); PAD = 3; S6 = ndi.generate_binary_structure(3, 1); S26 = np.ones((3, 3, 3), bool)
    for c in top['clusters']:
        meta = json.loads((ROOT / world / c['interior']['meta']).read_text()); g = meta['grid']
        cells = np.array([l['cell'] for l in meta['leaves']], int).reshape(-1, 3); cnt = np.array([l['count'] for l in meta['leaves']], float)
        occ = np.zeros((g + 2,) * 3, bool); occ[tuple((cells + 1).T)] = True
        nb = sum(np.roll(occ, (a, b, d), (0, 1, 2)) for a in (-1, 0, 1) for b in (-1, 0, 1) for d in (-1, 0, 1)) - occ
        gap = np.argwhere(~occ[1:-1, 1:-1, 1:-1] & (nb[1:-1, 1:-1, 1:-1] >= 14))
        ref = max(1.0, np.quantile(cnt, .95)); full = np.clip(np.round(255 * cnt / ref), 1, 255)
        rec = np.r_[np.c_[cells, full], np.c_[gap, np.zeros(len(gap))]].astype('u1')
        G = g + 2 * PAD; big = np.zeros((G + 2 * g,) * 3, bool); o = PAD + g
        big[tuple((cells + o).T)] = True; closed = big; r = 0
        for r in range(1, g + 1):
            closed = ndi.binary_erosion(ndi.binary_dilation(big, S6, iterations=r), S6, iterations=r) | big
            if ndi.label(closed, S6)[1] == 1:
                break
        solid = ndi.binary_dilation(ndi.binary_fill_holes(closed), S26, iterations=2)
        skin = (ndi.binary_dilation(solid, S6) & ~solid)[g:g + G, g:g + G, g:g + G]
        dens = np.zeros((G,) * 3); dens[tuple((cells + PAD).T)] = full; near = ndi.maximum_filter(dens, size=7)
        sk = np.argwhere(skin); wrec = np.c_[sk, near[tuple(sk.T)]].astype('u1')
        index.append(dict(g=g, n=len(rec), off=len(blob) // 4, w=dict(G=G, n=len(wrec), off=len(wblob) // 4, pad=PAD, closing=r)))
        blob += rec.tobytes(); wblob += wrec.tobytes()
    (out / 'wrap.bin').write_bytes(bytes(wblob)); (out / 'shapes.bin').write_bytes(bytes(blob)); (out / 'shapes.json').write_text(json.dumps(dict(clusters=index), separators=(',', ':')))
    return dict(shell_voxels=len(wblob) // 4, voxels=len(blob) // 4, bytes=len(blob) + len(wblob))


def faces(world):
    """build_faces.py's face atlas (copied): each cluster's own mosaic scaled into one cell."""
    from PIL import Image
    top = json.loads((ROOT / world / 'top.json').read_text()); cs = top['clusters']
    cols = math.ceil(math.sqrt(len(cs))); cell = min(256, 4096 // cols // 8 * 8); rows = math.ceil(len(cs) / cols)
    sheet = Image.new('RGB', (cols * cell, rows * cell), (20, 16, 14))
    for i, c in enumerate(cs):
        sheet.paste(Image.open(ROOT / world / c['mosaic']).convert('RGB').resize((cell, cell), Image.LANCZOS), ((i % cols) * cell, (i // cols) * cell))
    out = AUX / 'faces' / world; out.mkdir(parents=True, exist_ok=True); sheet.save(out / 'faces.webp', quality=82, method=5)
    b = (out / 'faces.webp').stat().st_size; (out / 'faces.json').write_text(json.dumps(dict(cellPx=cell, cols=cols, tiles=top['mosaic']['tilesPerSide'], width=sheet.width, height=sheet.height, bytes=b)))
    return dict(bytes=b)


# ---------------------------------------------------------------- map sidecar (hulls drive the 'spaced' and 'map' layouts)
g_ = (1 + 5 ** .5) / 2; i_ = np.arange(DIRS) + .5; phi = np.arccos(1 - 2 * i_ / DIRS); th = 2 * np.pi * i_ / g_
FIB = np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], 1)


def inside(H, X):
    return (X @ H.equations[:, :3].T + H.equations[:, 3] <= 1e-9).all(1)


def mode(X, G=40):
    v = np.minimum((X * G).astype(int), G - 1); occ = np.zeros((G, G, G)); np.add.at(occ, tuple(v.T), 1)
    occ = ndi.gaussian_filter(occ, 1.0); return (np.array(np.unravel_index(occ.argmax(), occ.shape)) + .5) / G


def world_points(world, top):
    """Every image of the world with its map position in [0,1]^3 (the world's frame) and its cluster index."""
    rows = np.load(M / 'rows.npy'); pos_of = np.full(19344847, -1, np.int64); pos_of[rows] = np.arange(len(rows))
    if world == 'world-monet-v0':
        P = np.asarray(np.load(HEAD, mmap_mode='r')[rows], np.float64); lab = np.load(M / 'labels-emeans150.i32.npy')
        idx = {c['id']: i for i, c in enumerate(top['clusters'])}; return P, np.array([idx[x] for x in range(int(lab.max()) + 1)])[lab]
    if '/sub/' not in world:
        P = np.load(M / 'map' / 'coords3d.f32.npy').astype(np.float64); lab = np.load(M / 'labels-l1.i32.npy')
        idx = np.full(int(lab.max()) + 1, -1); idx[[c['id'] for c in top['clusters']]] = np.arange(len(top['clusters'])); return P, idx[lab]
    # a sub-world: its members in the container's cube, from the bundle's own interiors (rows + container-cube xyz are
    # not stored per container, so recompute the container cube as monet_world did)
    c = int(world.rsplit('/', 1)[1]); L1 = np.load(M / 'labels-l1.i32.npy'); L2 = np.load(M / 'labels-l2.i32.npy'); p = np.flatnonzero(L1 == c)
    Y = np.load(M / 'map' / 'coords3d.f32.npy', mmap_mode='r')[p].astype(np.float64)
    a, b = np.percentile(Y, .5, axis=0), np.percentile(Y, 99.5, axis=0); cen = (a + b) / 2; half = (b - a).max() / 2 * 1.04
    y = (np.clip((Y - cen) / max(half, 1e-9), -1, 1) + 1) / 2
    idx = {cc['id']: i for i, cc in enumerate(top['clusters'])}; return y, np.array([idx[int(x)] for x in L2[p]])


def mapside(world):
    top = json.loads((ROOT / world / 'top.json').read_text()); out = AUX / 'map' / world; out.mkdir(parents=True, exist_ok=True)
    P, lab = world_points(world, top); N = len(P); K = len(top['clusters']); rng = np.random.default_rng(20261118)
    perm = rng.permutation(N)[:min(N, MAP_POINTS)]
    (np.clip((P[perm] * 2 - 1) * 32767, -32767, 32767)).astype('<i2').tofile(out / 'points.i16.bin'); lab[perm].astype('<u2').tofile(out / 'labels.u16.bin')
    V = np.minimum((P * 160).astype(np.int64), 159); key = V[:, 0] * 25600 + V[:, 1] * 160 + V[:, 2]
    vox, vinv, vcount = np.unique(key, return_inverse=True, return_counts=True)
    with open(out / 'grid.bin', 'wb') as f:
        f.write(np.stack([vox // 25600, vox // 160 % 160, vox % 160], 1).astype('u1').tobytes()); f.write(np.minimum(vcount, 65535).astype('<u2').tobytes())
    pk, pc = np.unique(vinv.astype(np.int64) * K + lab, return_counts=True); pv = pk // K; o = np.lexsort((-pc, pv)); first = np.r_[True, pv[o][1:] != pv[o][:-1]]
    maj = np.zeros(len(vox), np.int64); maj[pv[o][first]] = (pk[o][first] % K); maj.astype('<u2').tofile(out / 'grid.u16.bin')   # majority cluster per voxel
    S = P[perm]; Sl = lab[perm]; hulls = []; multi = np.zeros(len(S), np.int16)
    order = np.argsort(lab, kind='stable'); st = np.r_[0, np.cumsum(np.bincount(lab, minlength=K))]
    for ci in range(K):
        X = P[order[st[ci]:st[ci + 1]]]
        if len(X) < 8:
            X = np.r_[X, X[:1] + np.random.default_rng(ci).normal(0, 2e-3, (8, 3))]
        d = np.linalg.norm(X - mode(X), axis=1); core = X[d <= np.quantile(d, KEEP)]
        if len(core) < 8:
            core = X
        centre = core.mean(0); pts = core[np.unique(((core - centre) @ FIB.T).argmax(0))]
        try:
            H = ConvexHull(pts)
        except Exception:   # a group whose core collapses to (nearly) one point, e.g. clipped at the frame edge: a tiny ball at its centre
            pts = centre + FIB[::max(1, len(FIB) // 24)] * max(2e-3, float(np.ptp(core, 0).max()) / 2); H = ConvexHull(pts)
        verts = pts[H.vertices]; remap = {v: k for k, v in enumerate(H.vertices)}; faces_ = []
        for s, eq in zip(H.simplices, H.equations):
            a, b, cc = pts[s]
            faces_ += [remap[s[0]], remap[s[1]], remap[s[2]]] if np.dot(np.cross(b - a, cc - a), eq[:3]) > 0 else [remap[s[0]], remap[s[2]], remap[s[1]]]
        r = float(np.linalg.norm(verts - centre, axis=1).max()); inr = float((-(H.equations[:, :3] @ centre + H.equations[:, 3])).min() / r)
        box = ((S >= pts.min(0)) & (S <= pts.max(0))).all(1); ins = np.flatnonzero(box); ins = ins[inside(H, S[ins])]; multi[ins] += 1; own = Sl[ins] == ci
        hulls.append(dict(c=[round(float(x), 5) for x in centre * 2 - 1], r=round(r * 2, 5), inr=round(inr, 4), v=[round(float(x), 4) for x in ((verts - centre) / r).ravel()],
                          f=[int(x) for x in faces_], purity=round(float(own.mean()) if len(ins) else 0.0, 3), coverage=round(float(own.sum() / max(1, (Sl == ci).sum())), 3)))
    stats = dict(keep=KEEP, directions=DIRS, clusters=K, purityMedian=float(np.median([h['purity'] for h in hulls])), coverageMedian=float(np.median([h['coverage'] for h in hulls])),
                 vertsMedian=float(np.median([len(h['v']) / 3 for h in hulls])), trisTotal=int(sum(len(h['f']) / 3 for h in hulls)),
                 pointsIn=[float((multi == k).mean()) for k in (0, 1, 2)] + [float((multi >= 3).mean())], points=int(len(S)), note='inside counts over the uniform point sample')
    (out / 'hulls.json').write_text(json.dumps(dict(stats=stats, hulls=hulls), separators=(',', ':')))
    return dict(points=int(len(S)), voxels=int(len(vox)), purityMedian=stats['purityMedian'])


def one(world):
    t = time.monotonic(); r = dict(world=world, refs=refs(world), shapes=shapes(world), faces=faces(world), map=mapside(world), seconds=round(time.monotonic() - t, 1)); log(json.dumps(r)); return r


if __name__ == '__main__':
    if not THUMB_LINK.exists():
        os.symlink(SHARDS, THUMB_LINK)
    worlds = []
    for w in sys.argv[1:]:
        worlds.append(w)
        top = json.loads((ROOT / w / 'top.json').read_text())
        worlds += [c['subworld'] for c in top['clusters'] if c.get('subworld')]
    with get_context('fork').Pool(int(os.environ.get('AUX_WORKERS', '8'))) as pool:
        res = list(pool.imap_unordered(one, worlds))
    (AUX / 'monet-work').mkdir(parents=True, exist_ok=True)
    (AUX / 'monet-work' / f"aux-{sys.argv[1].replace('/', '_')}.json").write_text(json.dumps(res, indent=1))
