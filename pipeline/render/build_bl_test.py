"""Cut render-study test content out of BL (N=1,080,814): ~165 grid cubes + 150 k-means clusters,
thumbnail samples under three policies, mosaic atlases, and a small interior (fresh 3D UMAP +
thumbnail atlas) per container. CPU only. Output: <render>/bl-test (see its README).

  export UV_CACHE_DIR=<uv_cache>   # / is nearly full: keep the uv cache off it
  OMP_NUM_THREADS=12 uv run --with numpy --with pillow --with faiss-cpu --with umap-learn --with scikit-learn \
      python pipeline/render/build_bl_test.py [stage ...]     stages: pca clusters containers samples interiors atlases
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import os
os.environ.setdefault('OMP_NUM_THREADS', '12')
os.environ.setdefault('NUMBA_NUM_THREADS', '2')
import json, sys, time
from pathlib import Path
from multiprocessing import Pool
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
from bl_data import SOURCE, N_ROWS, voxel_xyz, ThumbReader
from thumb_atlas import build_atlas

OUT = CFG.render / 'bl-test'
WORK = CFG.render / 'work'
GRID = 8            # 160^3 voxels -> 8^3 blocks of 20 voxels (40 m at the game's 2 m cells)
MIN_POINTS = 10
K = 150
CELL_M = 2.0
INTERIOR_N = 512
SEED = 20261111


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def stage_pca():
    """Mean-centre + renormalise (BL SigLIP2 is an anisotropic cone), PCA to 64 dims, renormalise."""
    src = np.load(SOURCE, mmap_mode='r')
    rng = np.random.default_rng(SEED)
    sample = np.sort(rng.choice(N_ROWS, 120_000, replace=False))
    x = np.asarray(src[sample], dtype=np.float32)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    mean = x.mean(0)
    x -= mean
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    mu2 = x.mean(0)
    _, s, vt = np.linalg.svd(x - mu2, full_matrices=False)
    comp = vt[:64].T.copy()
    log('pca explained', float((s[:64] ** 2).sum() / (s ** 2).sum()))
    out = np.lib.format.open_memmap(WORK / 'pca64.f16.npy', mode='w+', dtype=np.float16, shape=(N_ROWS, 64))
    for a in range(0, N_ROWS, 65536):
        y = np.asarray(src[a:a + 65536], dtype=np.float32)
        y /= np.linalg.norm(y, axis=1, keepdims=True)
        y -= mean
        y /= np.linalg.norm(y, axis=1, keepdims=True)
        y = (y - mu2) @ comp
        y /= np.linalg.norm(y, axis=1, keepdims=True)
        out[a:a + 65536] = y
    out.flush()


def load_pca():
    return np.load(WORK / 'pca64.f16.npy', mmap_mode='r')


def stage_clusters():
    import faiss
    faiss.omp_set_num_threads(12)
    x = np.asarray(load_pca(), dtype=np.float32)
    km = faiss.Kmeans(64, K, niter=25, spherical=True, seed=SEED, max_points_per_centroid=4000)
    km.train(x)
    _, lab = km.index.search(x, 1)
    np.save(WORK / 'cluster_labels.npy', lab[:, 0].astype(np.int16))
    log('clusters', np.bincount(lab[:, 0], minlength=K).min(), np.bincount(lab[:, 0], minlength=K).max())


def stage_containers():
    xyz = voxel_xyz().astype(np.float32)
    world = (xyz - 79.5) * CELL_M                      # game metres, same frame as the live game
    # --- grid cubes: coarse blocks; blocks under MIN_POINTS give their points to the nearest surviving block
    cell = (xyz.astype(np.int64) * GRID // 160)
    key = cell[:, 0] + cell[:, 1] * GRID + cell[:, 2] * GRID * GRID
    u, counts = np.unique(key, return_counts=True)
    keep = u[counts >= MIN_POINTS]
    side = 160 / GRID * CELL_M
    centre = lambda k: (np.stack([k % GRID, k // GRID % GRID, k // GRID // GRID], -1) + .5) * side - 80 * CELL_M
    keep_c = centre(keep)
    remap = {int(k): i for i, k in enumerate(keep)}
    lab = np.array([remap.get(int(k), -1) for k in key], dtype=np.int32)
    orphan = np.flatnonzero(lab < 0)
    if len(orphan):
        d = ((world[orphan, None, :] - keep_c[None]) ** 2).sum(-1)
        lab[orphan] = d.argmin(1)
    np.save(WORK / 'cube_labels.npy', lab.astype(np.int16))
    cubes = [{'id': f'cube-{i:03d}', 'position': [round(float(v), 2) for v in keep_c[i]], 'size': round(side * .42, 2),
              'count': int((lab == i).sum())} for i in range(len(keep))]
    log('cubes', len(cubes), 'orphans reassigned', len(orphan))
    # --- clusters: position = median of members' map coords, radius ~ count^(1/3), mild ellipsoid from map covariance
    cl = np.load(WORK / 'cluster_labels.npy')
    clusters = []
    for i in range(K):
        m = np.flatnonzero(cl == i)
        p = world[m]
        pos = np.median(p, 0)
        inl = p[np.linalg.norm(p - pos, axis=1) < np.percentile(np.linalg.norm(p - pos, axis=1), 80)]
        w, v = np.linalg.eigh(np.cov((inl - inl.mean(0)).T) + np.eye(3) * 1e-3)
        ax = np.sqrt(np.maximum(w, 1e-6))
        ax = np.clip(ax / np.cbrt(ax.prod()), .72, 1.38)
        if np.linalg.det(v) < 0:
            v[:, 0] *= -1
        clusters.append({'id': f'cluster-{i:03d}', 'position': pos, 'size': .62 * len(m) ** (1 / 3), 'count': int(len(m)), 'axes': ax, 'basis': v})
    # relax overlaps so shapes do not interpenetrate (positions stay near their map location)
    P = np.stack([c['position'] for c in clusters]); R = np.array([c['size'] * 1.25 for c in clusters]); P0 = P.copy()
    for _ in range(60):
        d = P[:, None] - P[None]; dist = np.linalg.norm(d, axis=-1) + 1e-6
        over = np.maximum(0, R[:, None] + R[None] - dist); np.fill_diagonal(over, 0)
        P += (d / dist[..., None] * over[..., None] * .25).sum(1) + (P0 - P) * .02
    for c, p in zip(clusters, P):
        c['position'] = [round(float(v), 2) for v in p]; c['size'] = round(float(c['size']), 2)
        c['axes'] = [round(float(v), 3) for v in c['axes']]; c['basis'] = [round(float(v), 4) for v in c['basis'].T.reshape(-1)]
    (WORK / 'containers.json').write_text(json.dumps({'cube': cubes, 'cluster': clusters}))
    log('clusters', len(clusters), 'radius', min(c['size'] for c in clusters), max(c['size'] for c in clusters))


def _policies(args):
    """Samples for one container under random / diverse / density policies + coverage numbers."""
    track, ci, members = args
    rng = np.random.default_rng(SEED + ci * 7 + (0 if track == 'cube' else 100000))
    x = np.asarray(load_pca()[np.sort(members)], dtype=np.float32)
    members = np.sort(members)
    n = len(members)
    out = {'random': members[rng.permutation(n)[:256]].tolist()}
    cand = rng.permutation(n)[:6000]
    xc = x[cand]
    cen = xc.mean(0); cen /= np.linalg.norm(cen) + 1e-9
    # diverse = medoid, then farthest-point (max-min cosine distance)
    first = int((xc @ cen).argmax())
    pick = [first]; best = xc @ xc[first]
    for _ in range(min(63, len(cand) - 1)):
        j = int(best.argmin()); pick.append(j); best = np.maximum(best, xc @ xc[j])
    out['diverse'] = members[cand[pick]].tolist()
    # density = k-means medoids, biggest mode first (k = 4, 16, 64 so each mosaic size gets its own modes)
    import faiss
    faiss.omp_set_num_threads(1)
    dens = {}
    for k in (4, 16, 64):
        if len(cand) < k * 3:
            dens[k] = out['random'][:k]; continue
        km = faiss.Kmeans(64, k, niter=12, spherical=True, seed=SEED, min_points_per_centroid=1, verbose=False)
        km.train(xc)
        sims, lab = km.index.search(xc, 1)
        sizes = np.bincount(lab[:, 0], minlength=k)
        med = [int(np.flatnonzero(lab[:, 0] == c)[sims[lab[:, 0] == c, 0].argmax()]) for c in np.argsort(-sizes) if sizes[c]]
        dens[k] = members[cand[med]].tolist()
    out['density'] = dens
    # coverage: mean over members of best cosine to the shown set (higher = the mosaic stands for more of the inside)
    row_to = {int(r): i for i, r in enumerate(members)}
    cov = {}
    for pol in ('random', 'diverse', 'density'):
        for k in (4, 16, 64):
            rows = out[pol][k] if pol == 'density' else out[pol][:k]
            s = x[[row_to[r] for r in rows]]
            cov[f'{pol}-{k}'] = [float((xc @ s.T).max(1).mean()), float((s @ cen).mean())]
    out['coverage'] = cov
    return track, ci, out


def members_of(track):
    lab = np.load(WORK / f'{track}_labels.npy')
    order = np.argsort(lab, kind='stable')
    bounds = np.searchsorted(lab[order], np.arange(lab.max() + 2))
    return [order[bounds[i]:bounds[i + 1]] for i in range(lab.max() + 1)]


def stage_samples():
    jobs = [(t, i, m) for t in ('cube', 'cluster') for i, m in enumerate(members_of(t))]
    res = {'cube': {}, 'cluster': {}}
    with Pool(12) as pool:
        for t, i, out in pool.imap_unordered(_policies, jobs, chunksize=4):
            res[t][i] = out
    (WORK / 'samples.json').write_text(json.dumps({t: [res[t][i] for i in range(len(res[t]))] for t in res}))
    for t in res:
        keys = res[t][0]['coverage'].keys()
        log(t, {k: round(float(np.mean([res[t][i]['coverage'][k][0] for i in res[t]])), 4) for k in keys})


def _interior(args):
    """A fresh 3D UMAP of up to INTERIOR_N members (the first 256 are the 'random' mosaic rows, in order)."""
    track, ci, members, first = args
    rng = np.random.default_rng(SEED + ci)
    rest = np.setdiff1d(members, np.array(first, dtype=members.dtype))
    extra = rest[rng.permutation(len(rest))[:max(0, INTERIOR_N - len(first))]]
    rows = np.concatenate([np.array(first, dtype=np.int64), extra.astype(np.int64)])
    pca = load_pca()
    x = np.stack([np.asarray(pca[int(r)], dtype=np.float32) for r in rows])
    if len(rows) >= 24:
        import umap
        y = umap.UMAP(n_components=3, n_neighbors=min(15, len(rows) - 1), min_dist=.35, metric='cosine', random_state=SEED, n_jobs=1).fit_transform(x)
    else:
        xc = x - x.mean(0); u, s, _ = np.linalg.svd(xc, full_matrices=False)
        y = np.zeros((len(rows), 3), np.float32); k = min(3, u.shape[1]); y[:, :k] = u[:, :k] * s[:k]
        y += rng.normal(0, 1e-3, y.shape)
    y = y - np.median(y, 0)
    y = y / (np.percentile(np.abs(y), 98) + 1e-9)       # one isotropic scale keeps the map's shape
    y = np.clip(y, -1, 1)
    return track, ci, rows.tolist(), np.round(y, 3).tolist()


def stage_interiors():
    conts = json.loads((WORK / 'containers.json').read_text())
    samples = json.loads((WORK / 'samples.json').read_text())
    reader = ThumbReader()
    (OUT / 'interior').mkdir(parents=True, exist_ok=True)
    jobs = [(t, i, m, samples[t][i]['random']) for t in ('cube', 'cluster') for i, m in enumerate(members_of(t))]
    total = 0
    with Pool(12) as pool:
        for t, i, rows, pos in pool.imap_unordered(_interior, jobs, chunksize=2):
            cid = conts[t][i]['id']
            # interior atlas: one block per image (n=1), 64 px
            idx = build_atlas(reader, [{'id': str(r), 'rows': [[r]]} for r in rows], OUT / 'interior' / cid, n=1, block_px=64, faces=1, quality=78)
            meta = json.loads((OUT / 'interior' / f'{cid}.json').read_text())
            meta.pop('ids'); meta.pop('colors')
            (OUT / 'interior' / f'{cid}.json').write_text(json.dumps({'id': cid, 'count': conts[t][i]['count'], 'n': len(rows), 'rows': rows,
                                                                      'positions': [v for p in pos for v in p], 'atlas': meta}, separators=(',', ':')))
            total += idx['bytes']['webp']
    log('interiors', len(jobs), 'webp bytes total', total, 'mean', total // len(jobs))


ATLASES = [  # name, policy, n, block_px, faces, ktx2
    ('same-random-n2', 'random', 2, 256, 1, False), ('same-random-n4', 'random', 4, 256, 1, True),
    ('same-random-n8', 'random', 8, 256, 1, False), ('same-random-n16', 'random', 16, 256, 1, False),
    ('same-diverse-n4', 'diverse', 4, 256, 1, False), ('same-diverse-n8', 'diverse', 8, 256, 1, False),
    ('same-density-n4', 'density', 4, 256, 1, True), ('same-density-n8', 'density', 8, 256, 1, False),
    ('faces-random-n4', 'random', 4, 128, 6, False), ('faces-nearest-n4', 'nearest', 4, 128, 6, True),
    # budget (2048^2) candidates
    ('same-density-n4-b128', 'density', 4, 128, 1, True), ('same-density-n2-b128', 'density', 2, 128, 1, True),
    ('faces-nearest-n2-b64', 'nearest', 2, 64, 6, True), ('faces-nearest-n4-b64', 'nearest', 4, 64, 6, True),
    ('same-density-n2-b64', 'density', 2, 64, 1, True),
]


# Face frames, shared with visualizer/world3d/shared/containers.js: for each face (+x,-x,+y,-y,+z,-z) the unit vectors
# that run right and down across the face as seen from outside. Mosaic cell (col,row) sits at right/down.
FACE_FRAMES = [((0, 0, -1), (0, -1, 0)), ((0, 0, 1), (0, -1, 0)), ((1, 0, 0), (0, 0, 1)),
               ((1, 0, 0), (0, 0, -1)), ((1, 0, 0), (0, -1, 0)), ((-1, 0, 0), (0, -1, 0))]


def face_rows_nearest(interior, n):
    """Per face: the n*n interior items nearest that side, laid out as they sit behind the face."""
    pos = np.array(interior['positions']).reshape(-1, 3); rows = np.array(interior['rows'])
    out = []
    for f, (right, down) in enumerate(FACE_FRAMES):
        axis, sign = f // 2, 1 - 2 * (f % 2)
        order = np.argsort(-sign * pos[:, axis])[:n * n]
        order = order[np.argsort(pos[order] @ np.array(down))]
        grid = [sorted(order[r * n:(r + 1) * n], key=lambda j: float(pos[j] @ np.array(right))) for r in range(n)]
        out.append([int(rows[j]) for r in grid for j in r])
    return out


def stage_atlases():
    conts = json.loads((WORK / 'containers.json').read_text())
    samples = json.loads((WORK / 'samples.json').read_text())
    reader = ThumbReader()
    (OUT / 'atlas').mkdir(parents=True, exist_ok=True)
    only = set(os.environ.get('ATLASES', '').split(',')) - {''}
    for track in ('cube', 'cluster'):
        atl = {}
        for name, policy, n, block_px, faces, ktx2 in ATLASES:
            stem = OUT / 'atlas' / f'{track}-{name}'
            if only and name not in only and stem.with_suffix('.json').exists():
                atl[name] = f'atlas/{track}-{name}.json'; continue
            specs = []
            for i, c in enumerate(conts[track]):
                s = samples[track][i]
                if policy == 'nearest':
                    rows = face_rows_nearest(json.loads((OUT / 'interior' / f"{c['id']}.json").read_text()), n)
                elif policy == 'density':
                    rows = [s['density'][str(n * n)]]
                elif faces == 6:
                    rows = [s['random'][f * n * n:(f + 1) * n * n] or s['random'][:n * n] for f in range(6)]
                else:
                    rows = [s[policy][:n * n]]
                specs.append({'id': c['id'], 'rows': rows})
            idx = build_atlas(reader, specs, stem, n=n, block_px=block_px, faces=faces, ktx2=ktx2)
            atl[name] = f'atlas/{track}-{name}.json'
            log(track, name, idx['width'], idx['height'], idx['bytes'])
        base = json.loads((OUT / 'atlas' / f'{track}-same-density-n4.json').read_text())
        cov = {k: round(float(np.mean([s['coverage'][k][0] for s in samples[track]])), 4) for k in samples[track][0]['coverage']}
        typ = {k: round(float(np.mean([s['coverage'][k][1] for s in samples[track]])), 4) for k in samples[track][0]['coverage']}
        world = {'track': track, 'dataset': 'bl-siglip2-1m', 'nRows': N_ROWS, 'shape': 'cube' if track == 'cube' else 'sphere',
                 'containers': [dict(c, color=base['colors'][i], interior=f"interior/{c['id']}.json") for i, c in enumerate(conts[track])],
                 'atlases': atl, 'samplingCoverage': cov, 'samplingTypicality': typ}
        (OUT / f'world-{track}.json').write_text(json.dumps(world, separators=(',', ':')))


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True); WORK.mkdir(parents=True, exist_ok=True)
    stages = sys.argv[1:] or ['pca', 'clusters', 'containers', 'samples', 'interiors', 'atlases']
    for s in stages:
        log('stage', s); globals()[f'stage_{s}']()
    log('done')
