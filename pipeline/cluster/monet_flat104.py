"""world-monet-104m-voronoi-flat: all 103.6M MONET world images, cut along the map, flat (clusters > leaves), for tiles.

  python monet_flat104.py labels            the cut: level 1, level 2 (the world's clusters), leaves, leaf pictures
  python monet_flat104.py leaves18          finer leaves: the build's 2^18 leaves as they are (run after labels)
  python monet_flat104.py thumbs            thumbnail ref (offset, length, shard) of every row, in storage order
  python monet_flat104.py build [--workers 24]   interiors, mosaics, top.json, surface atlases
  python monet_flat104.py aux               refs, shapes, placeholder hulls and names, then build_hull.py's shells

The recipe of the 19.3M world (e3_world_labels.py `dbal`, then monet_flat.py), on the ruler's 104M build
(<ruler_n>/, read only), with these differences:
- nodes are the 2^20 centroids (each row's nearest, top15-20[:, 0]): the level this map placed rows around, as 2^18 was
  for the 19.3M map; their map position is the mean of their rows' positions;
- the three-level world is not built: level 1 (mass-weighted 3D k-means, 150, map-aware balance) only shapes level 2
  (k-means inside each container into max(2, round(2049 x share)), then the under-0.3-x-mean merge), and level 2 is the
  world's top level;
- leaves are the nodes merged inside each cluster by 3D k-means into round(mass / LEAF_MEAN) parts, LEAF_MEAN = N / 75,661,
  so the world has about as many leaves as the 19.3M one and each holds about 1,370 images (owner, 2026-11-22);
- leaf pictures come from leaves-18.json (each node's members nearest its mean vector, thumbnailed rows only), biggest
  nodes first; no pass over the vectors, a quarter of which were deleted;
- a cluster's 16 surface pictures and its neighbours come from CLIP-512 (4,000 sampled members), not PCA-768;
- rows are GLOBAL MONET rows and thumbnails are refs into the full 256 px store, as world-monet-104m-leaf18.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import os
os.environ.setdefault('OMP_NUM_THREADS', '1'); os.environ.setdefault('E3_THREADS', '24')
import json, math, subprocess, sys, time
from multiprocessing import get_context
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parents[1] / 'pipeline' / 'world3d')); sys.path.insert(0, str(CFG.basemap))

N = CFG.ruler_n; ROOT = CFG.cluster; AUX = ROOT / 'proto-aux'
OUT = Path(os.environ.get('MONET104_WORK', str(ROOT / 'work' / 'e3w104'))); OUT.mkdir(parents=True, exist_ok=True)
COORDS3D = Path(os.environ.get('MONET104_COORDS3D', str(N / 'map' / 'coords3d.f32.npy')))
NAME = 'world-monet-104m-voronoi-flat'; W = ROOT / NAME
LEAVES = int(os.environ.get('LEAVES104', '293000')); MIN_RATIO = 0.3; SUBS = int(os.environ.get('SUBS104', '2049'))   # 2049 as the 19.3M recipe gives 1,577 here after the merge; 2,400 gives about 1,800


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


# ---------------------------------------------------------------- labels
def labels():
    import regroup_c18 as R
    from scipy.spatial import cKDTree
    # nodes: each row's nearest 2^20 centroid, the level the 104M map placed rows around (a row sits at its node's map
    # position to within 1e-4). The first build used the 2^18 leaves as nodes: 10% of rows were more than 0.04 of the map
    # from their leaf's centre and only 62% were nearest their own cluster's centre (2026-11-23).
    t = time.monotonic(); _, leaf18 = np.unique(np.ascontiguousarray(np.load(N / 'top15-20.i32.npy', mmap_mode='r')[:, 0]), return_inverse=True); leaf18 = leaf18.astype(np.int64)
    P = np.load(COORDS3D); K = int(leaf18.max()) + 1
    mass = np.bincount(leaf18, minlength=K).astype(np.float64); pos = np.stack([np.bincount(leaf18, weights=P[:, j], minlength=K) for j in range(3)], 1) / np.maximum(mass, 1)[:, None]
    assert (mass > 0).all(), 'every 2^18 leaf has rows'; total = mass.sum(); log('nodes', K, 'rows', int(total), round(time.monotonic() - t), 's')
    n1, info1 = R.cut_nodes(dict(arm='D', bal=True), dict(pos=pos, V=None, mass=mass), 150, seed=0); n1 = np.unique(n1, return_inverse=True)[1]; k1 = int(n1.max()) + 1
    log('level 1', k1, info1, round(time.monotonic() - t), 's')
    # level 2: k-means inside each container, then the minimum-size merge (e3_world_labels.labels)
    n2 = np.full(K, -1, np.int64); nxt = 0; parent = []
    for c in range(k1):
        m = np.flatnonzero(n1 == c); kc = min(len(m), max(2, int(round(SUBS * mass[m].sum() / total))))
        a, _ = R.kmeans3d(pos[m], mass[m], kc, seed=0, n_init=2); a = np.unique(a, return_inverse=True)[1]
        n2[m] = nxt + a; parent += [c] * (int(a.max()) + 1); nxt += int(a.max()) + 1
    parent = np.array(parent); k2 = nxt; size = np.bincount(n2, weights=mass, minlength=k2); thr = MIN_RATIO * size.mean()
    e, _, _ = R.map_graph(pos); e = e[n1[e[:, 0]] == n1[e[:, 1]]]
    cen = np.stack([np.bincount(n2, weights=pos[:, j] * mass, minlength=k2) for j in range(3)], 1) / np.maximum(size, 1e-9)[:, None]
    dw = [s for s in np.argsort(size) if size[s] < thr]; isd = np.zeros(k2, bool); isd[dw] = True; remap = np.arange(k2); merged = 0
    a_, b_ = n2[e[:, 0]], n2[e[:, 1]]; contact = {}
    for x, y in ((a_, b_), (b_, a_)):
        mk = isd[x] & ~isd[y]; kk, cnt = np.unique(x[mk] * k2 + y[mk], return_counts=True)
        for key, val in zip(kk, cnt):
            d, tg = divmod(int(key), k2)
            if val > contact.get(d, (0, -1))[0]:
                contact[d] = (val, tg)
    for d in dw:
        cands = np.flatnonzero((parent == parent[d]) & ~isd)
        if d in contact:
            remap[d] = contact[d][1]
        elif len(cands):
            remap[d] = cands[np.argmin(np.linalg.norm(cen[cands] - cen[d], axis=1))]
        else:
            continue
        merged += 1
    old = remap[n2]; u, n2 = np.unique(old, return_inverse=True); k2 = len(u); par2 = np.zeros(k2, np.int64); par2[n2] = n1
    log('level 2', k2, 'merged', merged, round(time.monotonic() - t), 's')
    # leaves
    leaf_mean = total / LEAVES; nl = np.full(K, -1, np.int64); nxt = 0; o = np.argsort(n2, kind='stable'); st = np.r_[0, np.cumsum(np.bincount(n2, minlength=k2))]
    for s in range(k2):
        m = o[st[s]:st[s + 1]]; parts = min(len(m), max(1, int(round(mass[m].sum() / leaf_mean))))
        a = np.zeros(len(m), np.int64) if parts == 1 else np.unique(R.kmeans3d(pos[m], mass[m], parts, seed=0, n_init=1)[0], return_inverse=True)[1]
        nl[m] = nxt + a; nxt += int(a.max()) + 1
    kl = nxt; log('leaves', kl, round(time.monotonic() - t), 's')
    for nm, arr in (('l1', n1), ('l2', n2), ('leaf', nl)):
        np.save(OUT / f'{nm}.i32.npy', arr[leaf18].astype(np.int32))
    np.savez(OUT / 'nodes.npz', n1=n1, n2=n2, nl=nl, mass=mass, pos=pos, parent2=par2)
    # pictures: the build's own picks for its 2^20 leaves (leaves-20.json: members nearest the leaf's mean vector, thumbnailed
    # rows only), each sent to the world leaf its row is in; per world leaf, first picks before second picks, up to 8
    rows = np.load(N / 'rows.npy'); pos_of = np.full(int(rows.max()) + 1, -1, np.int64); pos_of[rows] = np.arange(len(rows)); del rows
    L = json.loads((N / 'leaves-20.json').read_text())['leaf']; pr = []; rk = []
    for d in L:
        pr += d['pictures']; rk += range(len(d['pictures']))
    pr = np.array(pr, np.int64); rk = np.array(rk, np.int64); pl = nl[leaf18[pos_of[pr]]]; o = np.lexsort((rk, pl)); st = np.r_[0, np.cumsum(np.bincount(pl, minlength=kl))]; pick = {}; nopic = 0
    for i in range(kl):
        pick[i] = [int(x) for x in pr[o[st[i]:st[i] + 8]]]; nopic += not pick[i]
    (OUT / 'pictures.json').write_text(json.dumps({str(k): v for k, v in pick.items()}, separators=(',', ':')))
    sc = np.bincount(n2, weights=mass); lc = np.bincount(nl, weights=mass)
    info = dict(world=NAME, rows=int(total), nodes=K, level1=dict(containers=k1, **info1), clusters=k2, merged=merged, dwarf_threshold=round(float(thr)),
                cluster_sizes=dict(min=int(sc.min()), median=int(np.median(sc)), max=int(sc.max())), leaves=kl, leaf_mean_target=round(leaf_mean, 1),
                leaf_sizes=dict(min=int(lc.min()), median=float(np.median(lc)), max=int(lc.max()), p99=float(np.quantile(lc, .99))), leaves_without_picture=int(nopic), seconds=round(time.monotonic() - t, 1))
    (OUT / 'labels.json').write_text(json.dumps(info, indent=1)); log('labels', json.dumps(info))


def leaves18():
    """Finer leaves (owner, 2026-11-23): every 2^18 leaf of the build is a leaf of the world (about 350 images, about 164 per
    cluster), instead of merging them to about 1,370 images. Clusters are unchanged. Overwrites leaf.i32.npy and pictures.json."""
    leaf18 = np.load(N / 'leaf-18.i32.npy'); np.save(OUT / 'leaf.i32.npy', leaf18.astype(np.int32)); L = json.loads((N / 'leaves-18.json').read_text())['leaf']
    (OUT / 'pictures.json').write_text(json.dumps({str(d['id']): [int(x) for x in d['pictures']] for d in L}, separators=(',', ':')))
    lc = np.bincount(leaf18); info = json.loads((OUT / 'labels.json').read_text())
    info.update(leaves=len(lc), leaf_rule='the build\'s 2^18 leaves, unmerged', leaf_sizes=dict(min=int(lc.min()), median=float(np.median(lc)), max=int(lc.max()), p99=float(np.quantile(lc, .99))), leaves_without_picture=sum(1 for d in L if not d['pictures']))
    (OUT / 'labels.json').write_text(json.dumps(info, indent=1)); log('leaves18', json.dumps(info['leaf_sizes']), len(lc))


# ---------------------------------------------------------------- thumbnail refs of every row (storage order)
def thumbs():
    try:
        from experiments.ruler_20261109 import n1
    except ImportError:
        sys.path.insert(0, str(CFG.basemap / 'research/campaigns/2026-11_recipe'))
        from ruler_20261109 import n1
    import build_monet_aux as A
    t = time.monotonic(); rows = np.load(N / 'rows.npy'); sh, lr = n1.global_prov(); s = np.asarray(sh[rows]).astype(np.int64); l = np.asarray(lr[rows]).astype(np.int64)
    o = np.argsort(s, kind='stable'); ss = s[o]; b = np.r_[0, np.flatnonzero(np.diff(ss)) + 1, len(ss)]; off = np.zeros(len(rows), np.uint32); ln = np.zeros(len(rows), np.uint16)
    for i in range(len(b) - 1):
        m = o[b[i]:b[i + 1]]; of = np.fromfile(A.SHARDS / f'{int(ss[b[i]]):04d}.offsets.u64', dtype='<u8').astype(np.int64); a = of[l[m]]; d = of[l[m] + 1] - a
        assert a.max() < 2 ** 32 and d.max() < 65536; off[m] = a; ln[m] = d
    assert s.max() < 65536
    np.save(OUT / 'ref-off.u32.npy', off); np.save(OUT / 'ref-len.u16.npy', ln); np.save(OUT / 'ref-shard.u16.npy', s.astype(np.uint16))
    log('thumbs', len(rows), 'rows;', int((ln == 0).sum()), 'without a thumbnail', round(time.monotonic() - t), 's')


# ---------------------------------------------------------------- build
_S = {}


def _setup():
    import monet_world as mw
    import monet_world104 as m104
    if 'G' not in _S:
        _S['G'] = dict(rows=np.load(N / 'rows.npy'), clip=m104.Clip(), pca=None)
    mw.inputs = lambda: _S['G']; mw._G.update(_S['G']); return mw


def _top(job):
    """One cluster's surface: 16 representatives (spherical k-means on the CLIP vectors of up to 4,000 thumbnailed members,
    the member nearest each centre, largest parts first), its mosaic, mean CLIP vector, and place on the map."""
    cid, p = job; mw = _S['mw']; G = _S['G']; P = _S['P']; has = _S['has']; rng = np.random.default_rng(mw.SEED + int(cid))
    X3 = P[p].astype(np.float64); c = np.median(X3, 0); d = np.linalg.norm(X3 - c, axis=1)
    q = p[has[p]]; q = q if len(q) else p; s = np.sort(rng.choice(q, 4000, replace=False)) if len(q) > 4000 else q
    rows = G['rows'][s]; o = np.argsort(rows); X = np.empty((len(s), 512), np.float32); X[o] = mw.unit(np.asarray(G['clip'][rows[o]], np.float32))
    cm = X.sum(0); cm /= max(np.linalg.norm(cm), 1e-12); k = min(16, len(s)); C = X[rng.choice(len(X), k, replace=False)].copy()
    for _ in range(20):
        a = (X @ C.T).argmax(1); S = np.zeros_like(C); np.add.at(S, a, X); nr = np.linalg.norm(S, axis=1); lv = nr > 0; C[lv] = S[lv] / nr[lv, None]
    sims = X @ C.T; a = sims.argmax(1); size = np.bincount(a, minlength=k); r = []
    for j in np.argsort(-size):
        m = np.flatnonzero(a == j)
        if len(m):
            r.append(int(rows[m[np.argmax(sims[m, j])]]))
    r = (r * (16 // max(1, len(r)) + 1))[:16]; (W / 'mosaic').mkdir(parents=True, exist_ok=True); mb = mw.mosaic(r, 4, 64, W / 'mosaic' / f'{cid}.webp')
    return int(cid), cm, r, c * 2 - 1, float(np.quantile(d, .3)) * 2, mb


def build(workers):
    from PIL import Image
    mw = _setup(); assert not (W / 'top.json').exists(), f'{NAME} exists: nothing is overwritten'; t = time.monotonic(); info = json.loads((OUT / 'labels.json').read_text())
    P = np.load(COORDS3D); L2 = np.load(OUT / 'l2.i32.npy'); leaf = np.load(OUT / 'leaf.i32.npy'); par2 = np.load(OUT / 'nodes.npz')['parent2']
    pictures = {int(k): v for k, v in json.loads((OUT / 'pictures.json').read_text()).items()}; has = np.load(OUT / 'ref-len.u16.npy') > 0
    gr = mw.groups_of(L2); total = len(L2); log('groups', len(gr), round(time.monotonic() - t), 's')
    _S.update(mw=mw, P=P, has=has); W.mkdir(parents=True, exist_ok=True)

    def jobs():
        for s, p in sorted(gr, key=lambda g: -len(g[1])):
            lq = leaf[p]; yield (s, p, P[p], lq, {int(l): pictures[int(l)] for l in np.unique(lq)}, W)
    res = {}; tops = {}
    with get_context('fork').Pool(workers) as pool:
        for r in pool.imap_unordered(mw.interior_v1, jobs(), chunksize=2):
            res[r['id']] = r
            if len(res) % 200 == 0:
                log('interiors', len(res), '/', len(gr), round(time.monotonic() - t), 's')
        for r in pool.imap_unordered(_top, gr, chunksize=4):
            tops[r[0]] = r
            if len(tops) % 200 == 0:
                log('surfaces', len(tops), '/', len(gr), round(time.monotonic() - t), 's')
    T, V = mw.namer(); ids = [s for s, _ in gr]; CM = np.array([tops[s][1] for s in ids]); sims = CM @ CM.T; np.fill_diagonal(sims, -9)
    cen = np.array([tops[s][3] for s in ids]); ang = np.arctan2(cen[:, 2], cen[:, 0]); hgt = (cen[:, 1] - cen[:, 1].min()) / max(np.ptp(cen[:, 1]), 1e-9); clusters = []; hulls = []
    for i, (s, p) in enumerate(gr):
        _, cm, r, pos, core, _ = tops[s]; names = mw.name_of(cm, T, V); x = res[s]
        clusters.append({'id': int(s), 'kind': 'cluster', 'count': int(len(p)), 'color': mw.oklch(0.60 + 0.20 * hgt[i], 0.11, ang[i]), 'label': names[0], 'labels': names,
                         'reps': r, 'mosaicRows': r, 'mosaic': f'mosaic/{s}.webp', 'neighbours': [int(ids[j]) for j in np.argsort(-sims[i])[:5]],
                         'interior': {'bin': f'clusters/{s}.bin', 'meta': f'clusters/{s}.json', 'grid': x['grid'], 'leaves': x['leaves'], 'atlasPages': x['atlasPages'], 'atlasTiles': x['atlasTiles']},
                         'pos': [round(float(v), 5) for v in pos], 'radius': round(float((len(p) / total * 0.08 * 8 / 4.19) ** (1 / 3)), 5), 'axes': [1, 1, 1], 'rot': [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                         'blob': [1.0] * 42, 'container': int(par2[s])})
        hulls.append(dict(c=clusters[-1]['pos'], r=round(max(core, 1e-3), 5), inr=0.5, v=[1, 0, 0, -1, 0, 0, 0, 1, 0, 0, 0, 1], f=[0, 2, 3, 1, 3, 2, 0, 1, 2, 0, 3, 1], purity=0, coverage=0.3))
    n = len(clusters)

    def atlas(cell, path):
        cols = math.ceil(math.sqrt(n)); sheet = Image.new('RGB', (cols * cell, math.ceil(n / cols) * cell), (20, 16, 14))
        for i, c in enumerate(clusters):
            sheet.paste(Image.open(W / c['mosaic']).convert('RGB').resize((cell, cell), Image.LANCZOS), ((i % cols) * cell, (i // cols) * cell))
        path.parent.mkdir(parents=True, exist_ok=True); sheet.save(path, quality=80, method=4); return cols, sheet.size, path.stat().st_size
    tc, tsz, tb = atlas(64, W / 'top-atlas.webp'); fc, fsz, fb = atlas(128, AUX / 'faces' / NAME / 'faces.webp')
    (AUX / 'faces' / NAME / 'faces.json').write_text(json.dumps(dict(cellPx=128, cols=fc, tiles=4, width=fsz[0], height=fsz[1], bytes=fb)))
    doc = {'version': 'world-v1', 'dataset': 'monet-104m', 'rows': 'global MONET rows (pool then complement)', 'thumbs': 'monet', 'n': int(total), 'unassigned': 0, 'k': n, 'labelsName': 'monet-104m-voronoi-flat',
           'method': f"MONET 103.6M, cut along the map: mass-weighted 3D k-means on the 2^20 centroids ({info['level1']['containers']} regions, map-aware balance), k-means inside each, small ones merged; flat, {n} clusters at the top level",
           'layout': {'name': 'map', 'fill': 0.08, 'units': 'scene fits [-1,1]^3; radius in the same units'}, 'blobDirections': [[0, 0, 1]] * 42, 'levels': 2, 'leafLevel': 18,
           'topAtlas': dict(file='top-atlas.webp', cellPx=64, cellsPerSide=tc, tilesPerCell=4, note='cluster i of top.json is at column i % cellsPerSide'), 'mosaic': dict(px=256, tilesPerSide=4),
           'interiorAtlas': {'pattern': 'atlas/<id>-<page>.webp', 'tilePx': 64, 'tilesPerSide': 32}, 'clusters': clusters}
    (W / 'top.json').write_text(json.dumps(doc, separators=(',', ':')))
    (AUX / 'map' / NAME).mkdir(parents=True, exist_ok=True); (AUX / 'map' / NAME / 'hulls.json').write_text(json.dumps(dict(stats=dict(keep=0.3, note='placeholders: position and core radius only'), hulls=hulls), separators=(',', ':')))
    (AUX / 'names' / NAME).mkdir(parents=True, exist_ok=True)
    (AUX / 'names' / NAME / 'names.json').write_text(json.dumps(dict(version=2, models=None, cores=[], clusters=[dict(name=c['label'], description='', named=0, cores=[]) for c in clusters]), separators=(',', ':')))
    stats = dict(world=NAME, clusters=n, images=int(total), leaves=int(sum(r['leaves'] for r in res.values())), atlasBytes=int(sum(r['atlasBytes'] for r in res.values())), atlasTiles=int(sum(r['atlasTiles'] for r in res.values())),
                 leafMedian=float(np.median([r['leafMedian'] for r in res.values()])), mosaicBytes=int(sum(v[5] for v in tops.values())), topAtlas=[tsz, tb], faces=[fsz, fb], seconds=round(time.monotonic() - t))
    (OUT / 'build.json').write_text(json.dumps(stats, indent=1))
    (W / 'README.md').write_text(f"# {NAME}\n\nMade by `latent-hunt-lab/pipeline/cluster/monet_flat104.py` (see its header for the recipe) from the ruler build in\n`{CFG.host}:{CFG.ruler_n}/`. Two levels: {n} clusters, {stats['leaves']:,} leaves (median {stats['leafMedian']:.0f} images).\nRows in `clusters/<id>.bin` are global MONET rows; thumbnails are refs into the full 256 px store (`proto-aux/{NAME}/refs/<id>.bin`).\nLabels (storage order): `{CFG.host}:{CFG.cluster}/work/e3w104/`.\n")
    log('build done', json.dumps(stats))


# ---------------------------------------------------------------- sidecars
def aux():
    import build_monet_aux as A
    t = time.monotonic(); top = json.loads((W / 'top.json').read_text()); rows = np.load(N / 'rows.npy'); pos_of = np.full(int(rows.max()) + 1, -1, np.int32); pos_of[rows] = np.arange(len(rows), dtype=np.int32); del rows
    off = np.load(OUT / 'ref-off.u32.npy'); ln = np.load(OUT / 'ref-len.u16.npy'); sh = np.load(OUT / 'ref-shard.u16.npy'); out = AUX / NAME / 'refs'; out.mkdir(parents=True, exist_ok=True); total = missing = 0
    for c in top['clusters']:
        n = json.loads((W / c['interior']['meta']).read_text())['count']; p = pos_of[np.fromfile(W / c['interior']['bin'], dtype='<u4', count=n).astype(np.int64)]; assert (p >= 0).all()
        with open(out / f"{c['id']}.bin", 'wb') as f:
            f.write(off[p].astype('<u4').tobytes()); f.write(ln[p].astype('<u2').tobytes()); f.write(sh[p].astype('<u2').tobytes())
        total += n; missing += int((ln[p] == 0).sum())
    log('refs', total, 'images;', missing, 'without a thumbnail', round(time.monotonic() - t), 's')
    r = A.shapes(NAME); log('shapes', r, round(time.monotonic() - t), 's')
    r = subprocess.run([sys.executable, str(HERE.parents[1] / 'pipeline' / 'world3d' / 'build_hull.py'), NAME], capture_output=True, text=True); print(r.stdout[-1500:], r.stderr[-1500:]); assert r.returncode == 0
    import gzip                                   # the page prefers a .gz copy of its startup files (tiles.js fetchGz); names.json.gz is written by the names publish
    for f in (W / 'top.json', AUX / 'shapes' / NAME / 'shapes.bin', AUX / 'shapes' / NAME / 'wrap2.bin', AUX / 'names' / NAME / 'names.json'):
        Path(str(f) + '.gz').write_bytes(gzip.compress(f.read_bytes(), 6))
    log('aux done', round(time.monotonic() - t), 's')


if __name__ == '__main__':
    what = sys.argv[1]; workers = int(sys.argv[sys.argv.index('--workers') + 1]) if '--workers' in sys.argv else 24
    {'labels': labels, 'leaves18': leaves18, 'thumbs': thumbs, 'build': lambda: build(workers), 'aux': aux}[what]()
