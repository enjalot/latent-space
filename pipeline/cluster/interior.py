"""Study 5 + bundle interiors: a fresh 3D UMAP per cluster, leaf grid, landmarks, atlases.

  python interior.py <labels-name> --world /data2/hunt-lab/cluster/world-v1 [--workers 10] [--no-atlas]

Per cluster c it writes
  <world>/clusters/<c>.bin    u32 rows[n] | i16 xyz[n*3] (x,y,z interleaved; value/32767 in [-1,1])
                              rows are ordered by leaf, so a leaf is a contiguous range
  <world>/clusters/<c>.json   grid size, leaves (cell, start, count, atlas tiles), landmarks, stats
  <world>/atlas/<c>-<page>.webp   64px tiles, 32x32 per 2048px page, <=8 images per leaf
and a study JSON with interior neighbour preservation + leaf-size distributions.
"""
import os
os.environ['NUMBA_NUM_THREADS'] = '1'
os.environ['OMP_NUM_THREADS'] = '1'
import argparse
import time
import warnings
from multiprocessing import get_context
import numpy as np
from common import *

warnings.filterwarnings('ignore')
TARGET_LEAF = 74          # mean images per occupied leaf (the current game's mean block)
PER_LEAF = 8              # images offered per leaf (the current game's fan)
TILE = 64
PAGE = 32                 # tiles per atlas side
GLOBAL_PATH = os.environ.get('HUNT_GLOBAL_COORDS')   # N x 3 layout for --coords global (default: the existing BL map)
REFINE_EPOCHS = int(os.environ.get('HUNT_REFINE_EPOCHS', '50'))
GRIDS = [1, 2, 3, 4, 5, 6, 8, 10, 12, 14, 16, 20, 24, 28, 32, 40, 48, 64]


def cubify(y, lo=0.5, hi=99.5, pad=0.04):
    a, b = np.percentile(y, lo, axis=0), np.percentile(y, hi, axis=0)
    c = (a + b) / 2
    half = (b - a).max() / 2 * (1 + pad)
    return np.clip((y - c) / max(half, 1e-9), -1, 1)


def cells(y, g):
    idx = np.minimum(((y + 1) / 2 * g).astype(np.int64), g - 1)
    return idx[:, 0] + g * (idx[:, 1] + g * idx[:, 2])


def leaf_stats(y, g):
    cid = cells(y, g)
    cnt = np.bincount(cid, minlength=g ** 3)
    occ = cnt[cnt > 0]
    return {'g': g, 'occupied': int(len(occ)), 'mean': round(float(occ.mean()), 1), 'median': int(np.median(occ)),
            'p90': int(np.percentile(occ, 90)), 'max': int(occ.max()),
            'under8': int((occ < 8).sum()), 'shareInLeavesOver300': round(float(occ[occ > 300].sum() / len(y)), 4)}


def equal_mass_blend(y, alpha):
    """Blend cube coordinates toward per-axis rank transform (equal mass, study 4b)."""
    if alpha > 0 and len(y) > 1:
        rank = np.argsort(np.argsort(y, axis=0, kind='stable'), axis=0) / (len(y) - 1) * 2 - 1
        return (1 - alpha) * y + alpha * rank
    return y


def select_grid(y, target_leaf=TARGET_LEAF):
    """Sweep GRIDS and pick the coarsest g whose mean occupied leaf size <= target_leaf."""
    sweep = [leaf_stats(y, g) for g in GRIDS]
    g = next((s['g'] for s in sweep if s['mean'] <= target_leaf), GRIDS[-1])
    return g, sweep


def room_pca(xg, seed):
    """Mean-center unit vectors and project to min(50, n - 1, d) unit PCA coordinates."""
    n = len(xg)
    x = unit(xg - xg.mean(0))
    d = min(50, n - 1, x.shape[1])
    if n >= 8:
        from sklearn.decomposition import PCA
        return unit(PCA(n_components=d, svd_solver='randomized', random_state=seed).fit_transform(x)).astype(np.float32)
    return x.astype(np.float32)


def room_layout(p, seed, mode='umap', alpha=0.0, global_coords=None):
    """Compute a room's 3D interior coordinates in [-1, 1]^3 using the standard interior recipe."""
    n = len(p)
    if mode in ('global', 'refine'):
        y = np.asarray(global_coords, dtype=np.float64)
    elif n >= 16:
        import umap
        y = umap.UMAP(n_components=3, n_neighbors=min(15, n - 1), min_dist=0.1, metric='cosine',
                      random_state=seed, n_jobs=1).fit_transform(p)
    else:
        y = np.random.default_rng(seed).normal(size=(n, 3))
    moved = None
    if mode == 'refine' and n >= 16:
        import umap
        y0 = cubify(y.astype(np.float64))
        y = umap.UMAP(n_components=3, n_neighbors=min(15, n - 1), min_dist=0.1, metric='cosine', init=y0.astype(np.float32),
                      n_epochs=REFINE_EPOCHS, random_state=seed, n_jobs=1).fit_transform(p)
        y = cubify(y.astype(np.float64))
        moved = float(np.median(np.linalg.norm(y - y0, axis=1)))
    y = cubify(y.astype(np.float64))
    y = equal_mass_blend(y, alpha)
    return y, moved


def build_landmarks(rows, y, p, seed):
    """Sub-cluster landmarks via spherical k-means on room PCA vectors (same rule as work())."""
    import faiss
    faiss.omp_set_num_threads(1)
    n = len(rows)
    landmarks = []
    sub = None
    ks = int(np.clip(round(n / 1500), 3, 12)) if n >= 300 else 0
    if ks:
        km = faiss.Kmeans(p.shape[1], ks, niter=20, spherical=True, seed=seed, verbose=False)
        km.train(p)
        sims, sub_idx = km.index.search(p, 1)
        sub = sub_idx.reshape(-1)
        for s in range(ks):
            m = np.flatnonzero(sub == s)
            if len(m) == 0:
                continue
            rep = m[np.argmax(sims[m, 0])]
            landmarks.append({'count': int(len(m)), 'pos': np.round(np.median(y[m], 0), 3).tolist(), 'row': int(rows[rep]),
                              'spread': round(float(np.percentile(np.linalg.norm(y[m] - np.median(y[m], 0), axis=1), 75)), 3)})
    return landmarks, sub


def build_leaves(rows, y, g, per_leaf=PER_LEAF):
    """Order rows by leaf cell and pick up to `per_leaf` representative tiles per occupied cell."""
    cid = cells(y, g)
    order = np.argsort(cid, kind='stable')
    rows_s, y_s, cid_s = rows[order], y[order], cid[order]
    uniq, start, count = np.unique(cid_s, return_index=True, return_counts=True)
    leaves, tiles = [], []
    for li, (u, s, cnt) in enumerate(zip(uniq, start, count)):
        centre = y_s[s:s + cnt].mean(0)
        o = np.argsort(np.linalg.norm(y_s[s:s + cnt] - centre, axis=1))
        pick = o[np.unique(np.linspace(0, cnt - 1, min(per_leaf, cnt)).astype(int))]
        leaves.append({'cell': [int(u % g), int(u // g % g), int(u // (g * g))], 'start': int(s), 'count': int(cnt),
                       'tile': len(tiles), 'tiles': int(len(pick)), 'sample': [int(s + i) for i in pick], 'leaf': int(li)})
        tiles.extend(int(rows_s[s + i]) for i in pick)
    return order, rows_s, y_s, cid_s, leaves, tiles


def build_room_interior_from_vectors(
    cid_out,
    rows,
    xg,
    seed,
    mode='umap',
    alpha=0.5,
    global_coords=None,
    target_leaf=TARGET_LEAF,
    per_leaf=PER_LEAF,
):
    """Reusable standard interior builder for any dataset's vectors (no BL-only load_full dependency).

    Runs `room_pca` -> `room_layout` (with fallback to `global` + `equal_mass_blend` if UMAP fails)
    -> `select_grid` -> `build_leaves` -> `build_landmarks`. Returns all arrays & metadata needed
    to write `clusters/<id>.{bin,json}` and atlas pages.
    """
    t0 = time.time()
    xg_f32 = unit(np.asarray(xg, dtype=np.float32))
    p = room_pca(xg_f32, seed)
    used_fallback = False
    fallback_reason = None
    try:
        y, moved = room_layout(p, seed, mode=mode, alpha=alpha, global_coords=global_coords)
    except Exception as exc:
        if global_coords is None:
            raise
        used_fallback = True
        fallback_reason = str(exc)
        y, moved = room_layout(p, seed, mode='global', alpha=alpha, global_coords=global_coords)
    t_layout = time.time() - t0

    g, sweep = select_grid(y, target_leaf=target_leaf)
    order, rows_s, y_s, cid_s, leaves, tiles = build_leaves(np.asarray(rows, dtype=np.int64), y, g, per_leaf=per_leaf)
    p_s = p[order]
    landmarks, _ = build_landmarks(rows_s, y_s, p_s, seed)
    chosen = next(s for s in sweep if s['g'] == g)
    return {
        'id': int(cid_out),
        'rows_s': rows_s,
        'y_s': y_s,
        'order': order,
        'grid': int(g),
        'leaves': leaves,
        'tiles': tiles,
        'landmarks': landmarks,
        'leaf_stats': chosen,
        'used_fallback': used_fallback,
        'fallback_reason': fallback_reason,
        'moved': moved,
        'layout_seconds': round(t_layout, 2),
        'seconds': round(time.time() - t0, 2),
    }


def work(job):
    c, rows, world, make_atlas, seed, mode, alpha = job
    import faiss
    faiss.omp_set_num_threads(1)
    t0 = time.time()
    n = len(rows)
    xc = load_full()
    xg = np.asarray(xc[rows], dtype=np.float32)   # global frame (collection mean removed), unit
    x = unit(xg - xg.mean(0))
    d = min(50, n - 1, x.shape[1])
    if n >= 8:
        from sklearn.decomposition import PCA
        p = unit(PCA(n_components=d, svd_solver='randomized', random_state=seed).fit_transform(x)).astype(np.float32)
    else:
        p = x
    if mode in ('global', 'refine'):
        # the members' positions in the one global 3D layout, rescaled (isotropically) to fill the interior
        y = np.load(GLOBAL_PATH or COORDS3D, mmap_mode='r')[rows].astype(np.float64)
    elif n >= 16:
        import umap
        y = umap.UMAP(n_components=3, n_neighbors=min(15, n - 1), min_dist=0.1, metric='cosine',
                      random_state=seed, n_jobs=1).fit_transform(p)
    else:
        y = np.random.default_rng(seed).normal(size=(n, 3))
    moved = None
    if mode == 'refine' and n >= 16:
        # second stage: a short UMAP of the members only, started from their global positions
        import umap
        y0 = cubify(y.astype(np.float64))
        y = umap.UMAP(n_components=3, n_neighbors=min(15, n - 1), min_dist=0.1, metric='cosine', init=y0.astype(np.float32),
                      n_epochs=REFINE_EPOCHS, random_state=seed, n_jobs=1).fit_transform(p)
        y = cubify(y.astype(np.float64))
        moved = float(np.median(np.linalg.norm(y - y0, axis=1)))   # cube units; the cube is 2 wide
    y = cubify(y.astype(np.float64))
    if alpha > 0 and n > 1:
        # blend toward equal mass (grid track, study 4b): alpha 1 = per-axis rank transform, fills the box
        rank = np.argsort(np.argsort(y, axis=0, kind='stable'), axis=0) / (n - 1) * 2 - 1
        y = (1 - alpha) * y + alpha * rank
    t_umap = time.time() - t0

    sweep = [leaf_stats(y, g) for g in GRIDS]
    g = next((s['g'] for s in sweep if s['mean'] <= TARGET_LEAF), GRIDS[-1])
    cid = cells(y, g)
    order = np.argsort(cid, kind='stable')
    rows, y, p, cid, xg = rows[order], y[order], p[order], cid[order], xg[order]
    uniq, start, count = np.unique(cid, return_index=True, return_counts=True)

    # interior neighbour preservation
    rng = np.random.default_rng(seed)
    q = rng.choice(n, min(n, 1000), replace=False)
    kk = min(15, n - 1)
    pres = {}
    if n > 20:
        ix = faiss.IndexFlatIP(p.shape[1]); ix.add(p)
        _, te = ix.search(p[q], kk + 1)
        iy = faiss.IndexFlatL2(3); iy.add(y.astype(np.float32))
        _, t3 = iy.search(y[q].astype(np.float32), kk + 1)
        te, t3 = te[:, 1:], t3[:, 1:]
        pres['knn3d'] = float(np.mean([len(set(a) & set(b)) / kk for a, b in zip(te, t3)]))
        pres['sameLeaf'] = float((cid[te] == cid[q][:, None]).mean())
        cq = np.stack([cid[q] % g, cid[q] // g % g, cid[q] // (g * g)], 1)
        cn = np.stack([cid[te] % g, cid[te] // g % g, cid[te] // (g * g)], 2)
        pres['sameOrAdjacentLeaf'] = float((np.abs(cn - cq[:, None]).max(2) <= 1).mean())
        pres['randomSameLeaf'] = float(((count / n) ** 2).sum())
        # same score against a truth neither interior was fitted on: exact cosine among members in the
        # global 1152-d frame (what F4 used)
        tg = np.argsort(-(xg[q] @ xg.T), axis=1)[:, :kk + 1]
        tg = np.stack([r[r != qi][:kk] for r, qi in zip(tg, q)])
        pres['knn3dGlobalTruth'] = float(np.mean([len(set(a) & set(b)) / kk for a, b in zip(tg, t3)]))
        pres['sameLeafGlobalTruth'] = float((cid[tg] == cid[q][:, None]).mean())

    # sub-cluster landmarks
    landmarks = []
    ks = int(np.clip(round(n / 1500), 3, 12)) if n >= 300 else 0
    if ks:
        km = faiss.Kmeans(p.shape[1], ks, niter=20, spherical=True, seed=seed, verbose=False)
        km.train(p)
        sims, sub = km.index.search(p, 1)
        sub = sub.reshape(-1)
        if n > 20:
            _, n8 = iy.search(y[q].astype(np.float32), 9)
            pres['landmarkCoherence3d'] = float((sub[n8[:, 1:]] == sub[q][:, None]).mean())
        for s in range(ks):
            m = np.flatnonzero(sub == s)
            if len(m) == 0:
                continue
            rep = m[np.argmax(sims[m, 0])]
            landmarks.append({'count': int(len(m)), 'pos': np.round(np.median(y[m], 0), 3).tolist(), 'row': int(rows[rep]),
                              'spread': round(float(np.percentile(np.linalg.norm(y[m] - np.median(y[m], 0), axis=1), 75)), 3)})

    # leaves + atlas tiles
    leaves, tiles = [], []
    for u, s, cnt in zip(uniq, start, count):
        centre = y[s:s + cnt].mean(0)
        o = np.argsort(np.linalg.norm(y[s:s + cnt] - centre, axis=1))
        pick = o[np.unique(np.linspace(0, cnt - 1, min(PER_LEAF, cnt)).astype(int))]
        leaves.append({'cell': [int(u % g), int(u // g % g), int(u // (g * g))], 'start': int(s), 'count': int(cnt),
                       'tile': len(tiles), 'tiles': int(len(pick)), 'sample': [int(s + i) for i in pick]})
        tiles.extend(int(rows[s + i]) for i in pick)
    pages = 0
    atlas_bytes = 0
    if make_atlas:
        from PIL import Image
        th = Thumbs()
        per = PAGE * PAGE
        pages = (len(tiles) + per - 1) // per
        for pg in range(pages):
            chunk = tiles[pg * per:(pg + 1) * per]
            rws = (len(chunk) + PAGE - 1) // PAGE
            im = Image.new('RGB', (PAGE * TILE, max(rws, 1) * TILE), '#000000')
            for i, r in enumerate(chunk):
                im.paste(th.image(r, TILE), ((i % PAGE) * TILE, (i // PAGE) * TILE))
            path = world / 'atlas' / f'{c}-{pg}.webp'
            im.save(path, 'WEBP', quality=72, method=4)
            atlas_bytes += path.stat().st_size

    with open(world / 'clusters' / f'{c}.bin', 'wb') as f:
        f.write(rows.astype('<u4').tobytes())
        f.write(np.round(y * 32767).astype('<i2').tobytes())
    meta = {'id': int(c), 'count': int(n), 'grid': int(g), 'leafCount': len(leaves), 'tileSize': TILE, 'tilesPerSide': PAGE,
            'atlasPages': pages, 'atlasTiles': len(tiles), 'perLeaf': PER_LEAF, 'leaves': leaves, 'landmarks': landmarks}
    (world / 'clusters' / f'{c}.json').write_text(json.dumps(meta, separators=(',', ':')))
    chosen = next(s for s in sweep if s['g'] == g)
    prev = rng.choice(n, min(n, 2500), replace=False)
    preview = {'xyz': np.round(y[prev], 3).tolist(), 'sub': (sub[prev].tolist() if ks else None)}
    return {'id': int(c), 'count': int(n), 'grid': int(g), 'leaf': chosen, 'gridSweep': sweep, 'preservation': {k_: round(v, 4) for k_, v in pres.items()},
            'moved': moved, 'landmarks': len(landmarks), 'atlasPages': pages, 'atlasTiles': len(tiles), 'atlasBytes': atlas_bytes,
            'umapSeconds': round(t_umap, 1), 'seconds': round(time.time() - t0, 1), 'preview': preview}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('--world', required=True)
    ap.add_argument('--workers', type=int, default=10)
    ap.add_argument('--no-atlas', action='store_true')
    ap.add_argument('--only', default=None, help='comma list of cluster ids')
    ap.add_argument('--coords', default='umap', choices=['umap', 'global', 'refine'],
                    help="umap = fresh 3D UMAP per cluster; global = members' positions in the global BL layout, rescaled")
    ap.add_argument('--blend', type=float, default=0.0, help='0 = shape-preserving cube frame, 1 = per-axis rank transform (equal mass)')
    ap.add_argument('--tag', default='', help='suffix for the study / preview JSON names')
    a = ap.parse_args()
    world = Path(a.world)
    (world / 'clusters').mkdir(parents=True, exist_ok=True)
    (world / 'atlas').mkdir(parents=True, exist_ok=True)
    labels = np.load(WORK / 'labels' / f'{a.name}.i32.npy')
    k = int(labels.max()) + 1
    order = np.argsort(labels, kind='stable')
    bounds = np.searchsorted(labels[order], np.arange(k + 1))
    ids = range(k) if not a.only else [int(x) for x in a.only.split(',')]
    jobs = [(c, order[bounds[c]:bounds[c + 1]].astype(np.int64), world, not a.no_atlas, SEED + c, a.coords, a.blend) for c in ids]
    jobs.sort(key=lambda j: -len(j[1]))
    t0 = time.time()
    out = []
    with get_context('spawn').Pool(a.workers) as pool:
        for r in pool.imap_unordered(work, jobs):
            out.append(r)
            print(len(out), '/', len(jobs), 'cluster', r['id'], 'n', r['count'], 'g', r['grid'], 'leaves', r['leaf']['occupied'],
                  r['preservation'], r['seconds'], 's', flush=True)
    out.sort(key=lambda r: r['id'])
    total = round(time.time() - t0, 1)
    previews = {r['id']: r.pop('preview') for r in out}
    FIG.mkdir(parents=True, exist_ok=True)
    dump(FIG / f'interior-previews-{a.name}{a.tag}.json', previews)
    summary = {'labels': a.name, 'coords': a.coords, 'blend': a.blend, 'k': k, 'targetLeaf': TARGET_LEAF, 'perLeaf': PER_LEAF, 'wallSeconds': total, 'workers': a.workers,
               'cpuSeconds': round(sum(r['seconds'] for r in out), 1),
               'atlasBytes': int(sum(r['atlasBytes'] for r in out)), 'atlasPages': int(sum(r['atlasPages'] for r in out)),
               'atlasTiles': int(sum(r['atlasTiles'] for r in out)), 'leaves': int(sum(r['leaf']['occupied'] for r in out)),
               'clusters': out}
    if not a.only:
        dump(STUDY / f'interiors-{a.name}{a.tag}.json', summary)


if __name__ == '__main__':
    main()
