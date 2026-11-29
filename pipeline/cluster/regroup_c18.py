"""E3 (latent-labs/guides/plan-cluster-cuts-c18-20261122.md): map-aligned container cuts over the 2^18 centroids of the
19.3M MONET world, scored against today's containers and E1/E2. CPU only. regroup.py (E1/E2) is left untouched; its
shape() and cubify() are imported so the shape numbers are the exact same construction.

  python regroup_c18.py prep          per-node sums of the unit PCA-768 vectors (2^18 and the 302K Lance fine centroids) and
                                      the exact cohesion of the baseline row labelings, in one pass over pca768
  python regroup_c18.py stage0        node scatter diagnostics, top-0.1% full vs strided, the Stage 0 gate cuts
  python regroup_c18.py micro         M16K micro-cells (mass-weighted 3D k-means on 2^18 positions), scatter check
  python regroup_c18.py exp1          every Experiment 1 arm on the micro-cells at k ~ 150 (then top 2 at ~300)
  python regroup_c18.py direct        the two chosen Leiden recipes directly on the 262K 2^18 graph
  python regroup_c18.py exp2          nested level 2 (~2,049) inside the top level-1 cuts
  python regroup_c18.py exp3          the three Lance global frames on the 302K fine centroids
  python regroup_c18.py exp4          spatial split of labels-l2, then a regroup to ~150
  python regroup_c18.py ari <name>    2-seed stability of a recipe
Outputs: <cluster>/work/e3/ (scores.json, <cut>.npy row labels as int32, nodes18.npz, micro16k.npz).

Rules fixed before any E3 score was seen (also in the E3 page):
  micro-cells   16,384 (M16K), mass-weighted 3D k-means on live 2^18 positions, sklearn KMeans n_init=1, seed 0
  sigma         mapw = exp(-(d / sigma)^2), sigma = median length of all 3D 15-NN edges of the graph in use
  cos_norm      for L-blend: (cos - min edge cos) / (1 - min edge cos) over the union edges
  ward          two linkages: Ward on unit V and average linkage on cosine, each with sklearn's 3D 15-NN connectivity,
                each unbalanced and with balance_map
  ranking       number of pass-bar criteria met (fill >= 4.5, one-piece >= 50%, home >= 92, wrap <= 3.2, purity >= 90,
                true15 >= 88, gini <= 0.30, size_min >= 20,000, k in [135, 165]); ties: one-piece share, then top-0.1%
  direct 2^18   the top 2 Leiden recipes (L-map / L-skel-cos / L-blend variants) at ~150 by that ranking
  winner        the top recipe at ~150 by that ranking, excluding the D (Voronoi) control family
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, os, sys, time
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from regroup import shape  # noqa: E402  (E1/E2's exact shape construction)

M = CFG.ruler_m; LANCE = CFG.lance_maps
OUT = CFG.cluster / 'work/e3'; OUT.mkdir(parents=True, exist_ok=True); E = CFG.cluster / 'work/e'
THREADS = int(os.environ.get('E3_THREADS', '12')); SPACING = 0.065
FRAMES = {'umap-s0': 'ivfpq_e32k.umap-s0.N1x', 'net': 'ivfpq_e32k.net.N1x', 'q25': 'ivfpq_e32k.q25.N1x'}
FINE = LANCE / 'p2' / 'monet' / 'ivfpq_e32k.umap-s0.s0'


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


# ---------------------------------------------------------------- shared inputs
_G = {}


def G(key):
    if key not in _G:
        if key == 'P':
            _G[key] = np.load(M / 'map' / 'coords3d.f32.npy').astype(np.float64)
        elif key == 'A18':
            _G[key] = np.ascontiguousarray(np.load(M / 'top15-18.i32.npy', mmap_mode='r')[:, 0]).astype(np.int64)
        elif key == 'AF':
            _G[key] = np.ascontiguousarray(np.load(FINE / 'N1x-near15.i32.npy', mmap_mode='r')[:, 0]).astype(np.int64)
        elif key == 'qpos':
            _G[key] = np.load(M / 'queries-pos.npy')
        elif key == 'ttop':
            _G[key] = np.load(M / 'true-top.i32.npy')
        elif key == 'vsample':
            _G[key] = np.sort(np.random.default_rng(42).choice(len(G('A18')), 1_000_000, replace=False))
        elif key == 'S18':
            _G[key] = np.load(OUT / 'sums18.npy')
        elif key == 'SF':
            _G[key] = np.load(OUT / 'sumsfine.npy')
        elif key.startswith('frame:'):
            _G[key] = frame_coords(key.split(':', 1)[1])
    return _G[key]


def frame_coords(fr):
    """A Lance map's per-row raw 3D positions to [0,1]^3 by the lab's frame rule (m1.py's compute_frame / to_unit)."""
    if fr == 'm1':
        return G('P')
    sys.path.insert(0, f'{settings.REPO}/pipeline/scale'); from common import compute_frame, to_unit  # noqa
    R = np.load(LANCE / 'maps' / 'monet' / FRAMES[fr] / 'layer.f32.npy'); return to_unit(R, compute_frame(R)).astype(np.float64)


def groupsum(lab, X, k, w=None):
    """sum of rows of X per label (sparse matmul; np.add.at on (n, 768) is far slower)."""
    import scipy.sparse as sp
    v = np.ones(len(lab)) if w is None else np.asarray(w, np.float64)
    return np.asarray(sp.csr_matrix((v, (lab, np.arange(len(lab)))), shape=(k, len(lab))) @ np.asarray(X, np.float64))


def node_pos(A, k, P):
    mass = np.bincount(A, minlength=k).astype(np.float64)
    pos = np.stack([np.bincount(A, weights=P[:, j], minlength=k) for j in range(3)], 1) / np.maximum(mass, 1)[:, None]
    return mass, pos


def scatter(A, P, name):
    k = int(A.max()) + 1; _, pos = node_pos(A, k, P); d = np.linalg.norm(P - pos[A], axis=1)
    r = dict(node=name, nodes=k, share_gt_spacing=round(100 * float((d > SPACING).mean()), 2), **{f'p{q}': round(float(np.percentile(d, q)), 4) for q in (50, 90, 95, 99)})
    log('scatter', json.dumps(r)); return r


# ---------------------------------------------------------------- the scorer (row labels in, one record out)
def _shape_job(i):
    Y = _SH['P'][_SH['order'][_SH['st'][i]:_SH['st'][i + 1]]]
    try:
        return shape(Y)
    except ValueError:              # a container too small to hold one cell of >= 3 images: counted as broken, not one piece
        return dict(fill=0.0, aspect=1.0, pieces=0, wrap=float('nan'), cells=0)


_SH = {}


def score(row, name, frame='m1', meta=None, save=True):
    """row: container per image (19,334,153). Neighbours are frame-free; home / shape / voxel purity use the frame's coords."""
    from multiprocessing import get_context
    t = time.monotonic(); row = np.unique(row, return_inverse=True)[1].astype(np.int64); K = int(row.max()) + 1; P = G(f'frame:{frame}') if frame != 'm1' else G('P')
    qpos, tt = G('qpos'), G('ttop'); own = row[qpos][:, None]
    true15 = float((row[tt[:, :15]] == own).mean()); top01 = float((row[tt] == own).mean())
    order = np.argsort(row, kind='stable'); st = np.searchsorted(row[order], np.arange(K + 1)); size = np.diff(st)
    C = np.stack([np.median(P[order[st[i]:st[i + 1]]], axis=0) for i in range(K)])
    _SH.update(P=P, order=order, st=st)
    with get_context('fork').Pool(THREADS) as pool:
        shp = pool.map(_shape_job, range(K), chunksize=max(1, K // (THREADS * 4)))
    home = float((cKDTree(C).query(P, k=1, workers=THREADS)[1] == row).mean())
    vs = G('vsample'); vox = np.minimum((P[vs] * 32).astype(np.int64), 31); vk = vox[:, 0] * 1024 + vox[:, 1] * 32 + vox[:, 2]
    pk, pc = np.unique(vk * K + row[vs], return_counts=True); pv = pk // K; uv, first = np.unique(pv, return_index=True)
    vmax = np.maximum.reduceat(pc, first); vtot = np.add.reduceat(pc, first); vn = np.diff(np.r_[first, len(pv)])
    purity = float(vmax.sum() / vtot.sum()); medc = float(np.median(vn[vtot >= 50]))
    s = np.sort(size).astype(np.float64); gini = float((2 * np.arange(1, K + 1) - K - 1) @ s / (K * s.sum()))
    fills = [x['fill'] for x in shp]; one = [x['pieces'] == 1 for x in shp]
    rec = dict(name=name, frame=frame, k=K, true15=round(100 * true15, 2), top01=round(100 * top01, 2), cohesion=cohesion(row, K) or base_cohesion(name), home=round(100 * home, 2),
               fill_median=round(100 * float(np.median(fills)), 2), fill_p90=round(100 * float(np.percentile(fills, 90)), 2),
               one_piece=int(sum(one)), one_piece_share=round(100 * float(np.mean(one)), 1), wrap_median=round(float(np.nanmedian([x['wrap'] for x in shp])), 2),
               aspect_median=round(float(np.median([x['aspect'] for x in shp])), 2), aspect_p90=round(float(np.percentile([x['aspect'] for x in shp], 90)), 2),
               voxel32_purity=round(100 * purity, 1), voxel32_med_containers=medc, size_min=int(size.min()), size_median=int(np.median(size)), size_max=int(size.max()),
               gini=round(gini, 3), score_seconds=round(time.monotonic() - t, 1), **(meta or {}))
    if save:
        np.save(OUT / f'{name}.npy', row.astype(np.int16 if K < 32767 else np.int32)); put(rec)
    log('score', json.dumps(rec)); return rec


def cohesion(row, K):
    """Exact mean cosine of member vectors to their container's mean vector: |sum of unit vectors| / count, from per-node sums
    when the cut is a union of 2^18 nodes (or of fine nodes); otherwise from the baseline pass (prep), else None."""
    for A, S in (('A18', 'S18'), ('AF', 'SF')):
        a = G(A); nk = int(a.max()) + 1; lab = np.full(nk, -1, np.int64); lab[a] = row
        if np.array_equal(lab[a], row):
            ok = lab >= 0; Sc = groupsum(lab[ok], G(S)[ok], K); n = np.bincount(row, minlength=K)
            return round(float(np.linalg.norm(Sc, axis=1).sum() / n.sum()), 4)
    return None


def put(rec):
    import fcntl
    with open(OUT / 'scores.lock', 'w') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX); p = OUT / 'scores.json'; sc = json.loads(p.read_text()) if p.exists() else {}
        sc[rec['name']] = rec; p.write_text(json.dumps(sc, indent=1))


def scores():
    return json.loads((OUT / 'scores.json').read_text())


# ---------------------------------------------------------------- prep: one pass over pca768
def baseline_rows():
    L2 = np.load(M / 'labels-l2.i32.npy').astype(np.int64); A16 = np.load(M / 'assign-16.i32.npy').astype(np.int64)
    return {'today-145': np.load(M / 'labels-l1.i32.npy').astype(np.int64), 'today-l2': L2,
            'e2-B-a1.00-150': np.load(E / 'e2-B-a1.00-150.npy').astype(np.int64)[L2], 'e2c16-D-map-150': np.load(E / 'e2c16-D-map-150.npy').astype(np.int64)[A16]}


def prep():
    if (OUT / 'sums18.npy').exists():
        print('done'); return
    import scipy.sparse as sp
    t = time.monotonic(); X = np.load(M / 'pca768.f16.npy', mmap_mode='r'); n = len(X); A18, AF = G('A18'), G('AF'); base = baseline_rows()
    ks = {'A18': 262144, 'AF': int(AF.max()) + 1, **{k: int(v.max()) + 1 for k, v in base.items()}}; arrs = {'A18': A18, 'AF': AF, **base}
    S = {k: np.zeros((ks[k], 768)) for k in arrs}; CH = 1 << 20
    for a in range(0, n, CH):
        x = np.asarray(X[a:a + CH], np.float32); m = len(x)
        for k, lab in arrs.items():
            S[k] += sp.csr_matrix((np.ones(m, np.float32), (lab[a:a + m], np.arange(m))), shape=(ks[k], m)) @ x
        if a % (8 * CH) == 0:
            log('prep', a, '/', n)
    np.save(OUT / 'sums18.npy', S['A18'].astype(np.float32)); np.save(OUT / 'sumsfine.npy', S['AF'].astype(np.float32))
    coh = {k: round(float(np.linalg.norm(S[k], axis=1).sum() / n), 4) for k in base}
    (OUT / 'cohesion-baselines.json').write_text(json.dumps(coh, indent=1)); log('prep done', coh, round(time.monotonic() - t), 's')


def base_cohesion(name):
    p = OUT / 'cohesion-baselines.json'; return json.loads(p.read_text()).get(name) if p.exists() else None


# ---------------------------------------------------------------- nodes
def nodes18():
    p = OUT / 'nodes18.npz'
    if p.exists():
        z = np.load(p); return {k: z[k] for k in z.files}
    A = G('A18'); mass, pos = node_pos(A, 262144, G('P')); V = np.load(M / 'levels' / '18' / 'centroids.npy').astype(np.float32)
    V /= np.linalg.norm(V, axis=1, keepdims=True); np.savez(p, mass=mass, pos=pos, V=V); log('nodes18', int((mass == 0).sum()), 'empty'); return dict(mass=mass, pos=pos, V=V)


def kmeans3d(pos, w, k, seed=0, n_init=4):
    from sklearn.cluster import KMeans
    km = KMeans(k, n_init=n_init, random_state=seed).fit(pos, sample_weight=w); return km.labels_.astype(np.int64), km.cluster_centers_


# ---------------------------------------------------------------- stage 0
def stage0():
    P = G('P'); diag = [scatter(G('A18'), P, '2^18 anchors (top15-18[:, 0])'), scatter(np.load(M / 'labels-l2.i32.npy').astype(np.int64), P, 'sub-containers (labels-l2)'),
                       scatter(np.load(M / 'assign-16.i32.npy').astype(np.int64), P, '2^16 centroids (assign-16)')]
    base = baseline_rows(); t1 = base['today-145']; qpos, tt = G('qpos'), G('ttop')
    full = float((t1[tt] == t1[qpos][:, None]).mean()); strided = float((t1[tt[:, ::10]] == t1[qpos][:, None]).mean())
    (OUT / 'stage0-diagnostics.json').write_text(json.dumps(dict(scatter=diag, top01_full=round(100 * full, 3), top01_strided10=round(100 * strided, 3)), indent=1))
    log('top0.1 full', full, 'strided', strided)
    for name, row in base.items():
        score(row, name, meta=dict(nodes='baseline', cohesion_exact=base_cohesion(name)))
    N = nodes18(); live = N['mass'] > 0; t = time.monotonic(); lab = np.zeros(262144, np.int64)
    lab[live], _ = kmeans3d(N['pos'][live], N['mass'][live], 150); score(lab[G('A18')], 'c18-D-map-150', meta=dict(nodes='2^18', arm='D', cut_seconds=round(time.monotonic() - t, 1)))
    from sklearn.cluster import KMeans
    rng = np.random.default_rng(0); S = P[rng.choice(len(P), 400_000, replace=False)]; km = KMeans(150, n_init=1, random_state=0).fit(S)
    score(cKDTree(km.cluster_centers_).query(P, k=1, workers=THREADS)[1], 'pure-3D-voronoi-150', meta=dict(nodes='raw rows (400K sample k-means)', arm='voronoi'))


# ---------------------------------------------------------------- micro-cells
def micro():
    p = OUT / 'micro16k.npz'
    if p.exists():
        z = np.load(p); return {k: z[k] for k in z.files}
    N = nodes18(); live = np.flatnonzero(N['mass'] > 0); t = time.monotonic()
    lab, _ = kmeans3d(N['pos'][live], N['mass'][live], 16384, n_init=1); cell = np.full(262144, -1, np.int64); cell[live] = lab
    cell = np.where(cell >= 0, cell, 0); k = int(cell.max()) + 1
    mass = np.bincount(cell, weights=N['mass'], minlength=k); pos = np.stack([np.bincount(cell, weights=N['pos'][:, j] * N['mass'], minlength=k) for j in range(3)], 1) / mass[:, None]
    V = groupsum(cell[live], N['V'][live], k, N['mass'][live]); V /= np.linalg.norm(V, axis=1, keepdims=True)
    r = scatter(cell[G('A18')], G('P'), 'M16K micro-cells'); r['seconds'] = round(time.monotonic() - t, 1); r['images_per_cell_median'] = float(np.median(mass))
    np.savez(p, cell=cell, mass=mass, pos=pos, V=V.astype(np.float32)); (OUT / 'micro16k.json').write_text(json.dumps(r, indent=1)); log('micro', r)
    return dict(cell=cell, mass=mass, pos=pos, V=V.astype(np.float32))


# ---------------------------------------------------------------- graphs and cuts over a node set (pos, V, mass)
def map_graph(pos, k=15):
    d, I = cKDTree(pos).query(pos, k=k + 1, workers=THREADS); d, I = d[:, 1:], I[:, 1:]
    e = np.c_[np.repeat(np.arange(len(pos)), k), I.ravel()]; dd = d.ravel(); sigma = float(np.median(dd))
    return e, dd, sigma


def dedup(e, w, n):
    a, b = np.minimum(e[:, 0], e[:, 1]), np.maximum(e[:, 0], e[:, 1]); keep = a != b; a, b, w = a[keep], b[keep], w[keep]
    u, inv = np.unique(a * n + b, return_inverse=True); wu = np.zeros(len(u)); np.maximum.at(wu, inv, w); return np.c_[u // n, u % n], wu


def cosv(V, e, ch=1 << 20):
    return np.concatenate([np.einsum('ij,ij->i', V[e[a:a + ch, 0]], V[e[a:a + ch, 1]]) for a in range(0, len(e), ch)]) if len(e) else np.zeros(0)


def graph_for(arm, pos, V, p=1, q=0, a=0.75, k=15):
    """(edges, weights) for an arm over a node set."""
    n = len(pos); e, d, sigma = map_graph(pos, k); mapw = np.exp(-(d / sigma) ** 2)
    if arm == 'L-map':
        return dedup(e, mapw, n)
    if arm == 'L-skel-cos':
        return dedup(e, np.maximum(cosv(V, e), 0) ** p * mapw ** q, n)
    if arm == 'L-blend':
        sys.path.insert(0, str(Path(__file__).resolve().parent)); from regroup import knn
        Iv, _ = knn(np.asarray(V, np.float32), 15); ev = np.c_[np.repeat(np.arange(n), 15), Iv.ravel()]
        eu, _ = dedup(np.r_[e, ev], np.ones(len(e) + len(ev)), n); c = cosv(V, eu); cn = (c - c.min()) / (1 - c.min())
        dist = np.linalg.norm(pos[eu[:, 0]] - pos[eu[:, 1]], axis=1); return eu, (1 - a) * cn + a * np.exp(-(dist / sigma) ** 2)
    raise ValueError(arm)


def leiden_at(e, w, sizes, res, seed=0, iters=-1):
    import igraph as ig, leidenalg as la
    if _GR.get('e') is not e:
        _GR.update(e=e, gr=ig.Graph(n=len(sizes), edges=e.tolist()))
    gr = _GR['gr']
    p = la.find_partition(gr, la.CPMVertexPartition, weights=w.tolist(), node_sizes=(sizes / sizes.mean()).tolist(), resolution_parameter=float(res), seed=seed + 1, n_iterations=iters)
    return np.unique(np.asarray(p.membership), return_inverse=True)[1]


_GR = {}


def balance_map(lab, w, pos, e, ew):
    """Map-aware balance: dwarfs (< 0.3 x mean) join the surviving container they share the most 3D-kNN edge weight with
    (nearest surviving 3D centre if none touches); giants (> 2.5 x median) are split by mass-weighted 3D k-means on pos into
    ceil(size / (1.5 x median)) parts."""
    lab = np.unique(lab, return_inverse=True)[1].astype(np.int64); K = int(lab.max()) + 1; sizes = np.bincount(lab, weights=w, minlength=K); mean = sizes.mean()
    dw = np.flatnonzero(sizes < 0.3 * mean); dwarfs = len(dw)
    if 0 < len(dw) < K:
        surv = np.setdiff1d(np.arange(K), dw); isd = np.zeros(K, bool); isd[dw] = True
        cen = np.stack([np.bincount(lab, weights=pos[:, j] * w, minlength=K) for j in range(3)], 1) / np.maximum(sizes, 1e-9)[:, None]
        la_, lb_ = lab[e[:, 0]], lab[e[:, 1]]; tree = cKDTree(cen[surv]); target = {}
        for x, y, ww in ((la_, lb_, ew), (lb_, la_, ew)):
            m = isd[x] & ~isd[y]
            if m.any():
                kk, cnt = np.unique(x[m] * K + y[m], return_inverse=True); s = np.bincount(cnt, weights=ww[m])
                for key, val in zip(kk, s):
                    d_, t_ = divmod(int(key), K)
                    if val > target.get(d_, (0, -1))[0]:
                        target[d_] = (val, t_)
        new = np.arange(K)
        for d_ in dw:
            new[d_] = target[d_][1] if d_ in target else surv[tree.query(cen[d_])[1]]
        lab = np.unique(new[lab], return_inverse=True)[1]
    sizes = np.bincount(lab, weights=w); med = float(np.median(sizes)); nxt = len(sizes); giants = 0
    for c in np.flatnonzero(sizes > 2.5 * med):
        m = np.flatnonzero(lab == c); parts = min(int(np.ceil(sizes[c] / (1.5 * med))), len(m))
        if parts < 2:
            continue
        a, _ = kmeans3d(pos[m], np.maximum(w[m], 1e-9), parts, n_init=2); lab[m[a > 0]] = nxt + a[a > 0] - 1; nxt += int(a.max()); giants += 1
    return np.unique(lab, return_inverse=True)[1], dict(dwarfs=dwarfs, giants=giants)


def leiden_post(e, w, sizes, pos, target, lo, hi, seed=0, bal=True, iters_probe=-1, grid=13, rlo=-5):
    """CPM resolution search on the post-balance k (inside [lo, hi])."""
    runs = {}

    def f(r, it=iters_probe):
        if r not in runs:
            raw = leiden_at(e, w, sizes, r, seed, it); lab, info = balance_map(raw, sizes, pos, e, w) if bal else (raw, dict(dwarfs=0, giants=0))
            runs[r] = (lab, dict(info, raw_k=int(raw.max()) + 1, resolution=r))
        return int(runs[r][0].max()) + 1
    for r in np.logspace(rlo, 1, grid):
        f(float(r))
    for _ in range(30):
        ks = sorted((f(r), r) for r in runs)
        ok = [kr for kr in ks if lo <= kr[0] <= hi]
        if ok and min(abs(kr[0] - target) for kr in ok) <= max(3, 0.02 * target):
            break
        below = [kr for kr in ks if kr[0] < target]; above = [kr for kr in ks if kr[0] > target]
        if not below or not above:
            break
        rl = max(below, key=lambda kr: kr[1])[1]; rh = min((kr for kr in above if kr[1] > rl), key=lambda kr: kr[1], default=above[0])[1]
        f(float(np.sqrt(rl * rh)))
    r = min(runs, key=lambda r: (not (lo <= f(r) <= hi), abs(f(r) - target)))
    lab, info = runs[r]; info['probes'] = len(runs); return lab, info


def agglo(V, pos, k, linkage):
    from sklearn.cluster import AgglomerativeClustering
    from sklearn.neighbors import kneighbors_graph
    A = kneighbors_graph(pos, 15, include_self=False); A = ((A + A.T) > 0).astype(np.float32)
    m = AgglomerativeClustering(n_clusters=k, connectivity=A, linkage=linkage, metric='euclidean' if linkage == 'ward' else 'cosine')
    return m.fit_predict(np.asarray(V, np.float64)).astype(np.int64)


RANGES = {150: (135, 165), 300: (270, 330)}


def cut_nodes(recipe, N, target, seed=0):
    """recipe: dict(arm, p, q, a, linkage, bal). N: node set dict(pos, V, mass). Returns (node labels, info)."""
    arm = recipe['arm']; lo, hi = RANGES[target]; t = time.monotonic(); pos, V, w = N['pos'], N['V'], N['mass']
    if arm == 'D':
        lab, _ = kmeans3d(pos, w, target, seed=seed); info = {}
        if recipe.get('bal'):
            e, d, s = map_graph(pos); e, ew = dedup(e, np.exp(-(d / s) ** 2), len(pos)); lab, info = balance_map(lab, w, pos, e, ew)
    elif arm == 'ward':
        lab = agglo(V, pos, target, recipe['linkage']); info = {}
        if recipe.get('bal'):
            e, d, s = map_graph(pos); e, ew = dedup(e, np.exp(-(d / s) ** 2), len(pos)); lab, info = balance_map(lab, w, pos, e, ew)
    else:
        e, ew = graph_for(arm, pos, V, recipe.get('p', 1), recipe.get('q', 0), recipe.get('a', 0.75))
        lab, info = leiden_post(e, ew, w, pos, target, lo, hi, seed=seed, bal=recipe.get('bal', True))
    info['cut_seconds'] = round(time.monotonic() - t, 1); return lab, info


def rname(r, target, level='m16k'):
    arm = r['arm']; s = {'D': 'c18-D-map', 'L-map': 'c18-L-map', 'L-skel-cos': f"c18-L-skel-cos-p{r.get('p')}q{r.get('q')}", 'L-blend': f"c18-L-blend-a{r.get('a')}",
                         'ward': f"c18-ward-{r.get('linkage')}"}[arm]
    return f"{s}{'-bal' if r.get('bal') and arm in ('D', 'ward') else ''}-{target}-{level}"


RECIPES = [dict(arm='D', bal=False), dict(arm='D', bal=True), dict(arm='L-map', bal=True)] + \
          [dict(arm='L-skel-cos', p=p, q=q, bal=True) for p, q in ((1, 0), (2, 0), (1, 1), (2, 1))] + [dict(arm='L-blend', a=a, bal=True) for a in (0.75, 0.9)] + \
          [dict(arm='ward', linkage=l, bal=b) for l in ('ward', 'average') for b in (False, True)]


def passes(r):
    c = [r['fill_median'] >= 4.5, r['one_piece_share'] >= 50, r['home'] >= 92, r['wrap_median'] <= 3.2, r['voxel32_purity'] >= 90, r['true15'] >= 88,
         r['gini'] <= 0.30, r['size_min'] >= 20000, 135 <= r['k'] <= 165]
    return int(sum(c))


def rank(recs):
    return sorted(recs, key=lambda r: (-passes(r), -r['one_piece_share'], -r['top01']))


def exp1():
    m = micro(); A = G('A18'); cell_row = m['cell'][A]; done = scores()
    for r in RECIPES:
        nm = rname(r, 150)
        if nm in done:
            continue
        lab, info = cut_nodes(r, m, 150); score(lab[cell_row], nm, meta=dict(nodes='M16K', recipe=r, **info))
    sc = scores(); cand = [sc[rname(r, 150)] for r in RECIPES if r['arm'] != 'D']; top = rank(cand)[:2]
    for rec in top:
        r = rec['recipe']; nm = rname(r, 300)
        if nm not in scores():
            lab, info = cut_nodes(r, m, 300); score(lab[cell_row], nm, meta=dict(nodes='M16K', recipe=r, **info))
    for r in (dict(arm='D', bal=False),):
        nm = rname(r, 300)
        if nm not in scores():
            lab, info = cut_nodes(r, m, 300); score(lab[cell_row], nm, meta=dict(nodes='M16K', recipe=r, **info))
    (OUT / 'exp1-ranking.json').write_text(json.dumps([dict(name=x['name'], passes=passes(x)) for x in rank(list(scores().values()))], indent=1)); log('exp1 top', [x['name'] for x in top])


def direct(knn_=15):
    """The top 2 Leiden recipes directly on the 262K live 2^18 nodes: n_iterations=2 probes, n_iterations=-1 at the final.
    knn_=15 is the plan's graph; at 2^18 it has 839 connected components, so direct30 reruns on a 3D 30-NN graph (114)."""
    sc = scores(); N = nodes18(); live = np.flatnonzero(N['mass'] > 0); Nl = dict(pos=N['pos'][live], V=N['V'][live], mass=N['mass'][live]); A = G('A18')
    leid = rank([sc[rname(r, 150)] for r in RECIPES if r['arm'].startswith('L-')])[:2]
    for rec in leid:
        r = rec['recipe']; nm = rname(r, 150, 'direct18' if knn_ == 15 else f'direct18-knn{knn_}')
        if nm in sc:
            continue
        t = time.monotonic(); e, ew = graph_for(r['arm'], Nl['pos'], Nl['V'], r.get('p', 1), r.get('q', 0), r.get('a', 0.75), k=knn_)
        lab2, info = leiden_post(e, ew, Nl['mass'], Nl['pos'], 150, 135, 165, iters_probe=2, grid=7 if knn_ == 15 else 9, rlo=-5 if knn_ == 15 else -9)
        lab, info2 = leiden_post_final(e, ew, Nl, info['resolution'])
        info.update(final=info2, cut_seconds=round(time.monotonic() - t, 1)); full = np.zeros(262144, np.int64); full[live] = lab
        score(full[A], nm, meta=dict(nodes='2^18 direct', recipe=r, **info))


def direct30():
    direct(30)


def leiden_post_final(e, ew, Nl, res):
    out = {}
    for r in (res,):
        raw = leiden_at(e, ew, Nl['mass'], r, 0, -1); lab, info = balance_map(raw, Nl['mass'], Nl['pos'], e, ew); out = dict(info, raw_k=int(raw.max()) + 1, k=int(lab.max()) + 1)
    return lab, out


def winner_recipes(n=2):
    sc = scores(); return [x['recipe'] for x in rank([sc[rname(r, 150)] for r in RECIPES if r['arm'] != 'D'])[:n]]


# ---------------------------------------------------------------- experiment 2: nested level 2
def exp2():
    N = nodes18(); A = G('A18'); sc = scores(); total = N['mass'].sum(); out = {}
    level1 = [rname(r, 150) for r in winner_recipes(2)] + ['c18-D-map-150']
    for l1 in level1:
        row = np.load(OUT / f'{l1}.npy').astype(np.int64); nl = np.full(262144, -1, np.int64); nl[A] = row; live = np.flatnonzero(nl >= 0)
        rec1 = sc[l1].get('recipe') or dict(arm='D')
        for how in ('same', 'kmeans'):
            nm = f'{l1}--l2-{how}'
            if nm in sc:
                continue
            t = time.monotonic(); sub = np.full(262144, -1, np.int64); nxt = 0
            for c in range(int(nl.max()) + 1):
                m = live[nl[live] == c]; kc = max(2, int(round(2049 * N['mass'][m].sum() / total))); kc = min(kc, len(m))
                Nc = dict(pos=N['pos'][m], V=N['V'][m], mass=N['mass'][m])
                if how == 'kmeans' or rec1['arm'] == 'D':
                    a, _ = kmeans3d(Nc['pos'], Nc['mass'], kc, n_init=2)
                elif rec1['arm'] == 'ward':
                    a = agglo(Nc['V'], Nc['pos'], kc, rec1['linkage']) if len(m) > kc else np.arange(len(m))
                else:
                    e, ew = graph_for(rec1['arm'], Nc['pos'], Nc['V'], rec1.get('p', 1), rec1.get('q', 0), rec1.get('a', 0.75))
                    a, _ = leiden_post(e, ew, Nc['mass'], Nc['pos'], kc, max(1, int(kc * 0.85)), int(np.ceil(kc * 1.15)) + 1, bal=True)
                sub[m] = nxt + a; nxt += int(a.max()) + 1
            score(sub[A], nm, meta=dict(nodes='2^18 inside level-1 containers', level=2, parent=l1, method=how if how == 'kmeans' else f"same as level 1 ({rec1['arm']})",
                                        cut_seconds=round(time.monotonic() - t, 1)))


# ---------------------------------------------------------------- experiment 3: three global frames on the 302K fine centroids
def exp3():
    AF = G('AF'); kf = int(AF.max()) + 1; Vf = np.load(FINE / 'fine.f32.npy'); Vf = Vf / np.linalg.norm(Vf, axis=1, keepdims=True); diag = {}
    win = winner_recipes(1)[0]
    for fr in FRAMES:
        P = G(f'frame:{fr}'); diag[fr] = scatter(AF, P, f'fine anchors on {fr}')
        mass, pos = node_pos(AF, kf, P); live = np.flatnonzero(mass > 0); Nf = dict(pos=pos[live], V=Vf[live], mass=mass[live])
        for r, tag in ((dict(arm='D', bal=False), 'D-map'), (win, 'winner')):
            nm = f'e3x-{fr}-{tag}-150'
            if nm in scores():
                continue
            if tag == 'winner' and r['arm'] not in ('D',):               # same micro-cell step as on 2^18: 16,384 cells on this frame's fine positions
                cl, _ = kmeans3d(Nf['pos'], Nf['mass'], 16384, n_init=1); k = int(cl.max()) + 1
                mm = np.bincount(cl, weights=Nf['mass'], minlength=k); pp = np.stack([np.bincount(cl, weights=Nf['pos'][:, j] * Nf['mass'], minlength=k) for j in range(3)], 1) / mm[:, None]
                VV = groupsum(cl, Nf['V'], k, Nf['mass']); VV /= np.linalg.norm(VV, axis=1, keepdims=True)
                lab, info = cut_nodes(r, dict(pos=pp, V=VV.astype(np.float32), mass=mm), 150); nlab = lab[cl]
            else:
                nlab, info = cut_nodes(r, Nf, 150)
            full = np.zeros(kf, np.int64); full[live] = nlab
            score(full[AF], nm, frame=fr, meta=dict(nodes='302K fine centroids', frame_map=FRAMES[fr], recipe=r, **info))
        _G.pop(f'frame:{fr}', None)
    (OUT / 'exp3-localization.json').write_text(json.dumps(diag, indent=1))


# ---------------------------------------------------------------- experiment 4: spatially split labels-l2
def exp4():
    N = nodes18(); A = G('A18'); L2 = np.load(M / 'labels-l2.i32.npy').astype(np.int64); n = len(A); live = np.flatnonzero(N['mass'] > 0)
    pk, pc = np.unique(A * 4096 + L2, return_counts=True); pa = pk // 4096; o = np.lexsort((-pc, pa)); first = np.r_[True, pa[o][1:] != pa[o][:-1]]
    maj = np.full(262144, -1, np.int64); maj[pa[o][first]] = pk[o][first] % 4096
    kept_major = float(pc[o][first].sum() / n)
    sub = maj.copy(); t = time.monotonic()
    e, d, s = map_graph(N['pos'][live]); e = live[e]; same = sub[e[:, 0]] == sub[e[:, 1]]
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    g = sp.coo_matrix((np.ones(int(same.sum())), (e[same, 0], e[same, 1])), shape=(262144, 262144))
    ncomp, comp = connected_components(g, directed=False); comp[N['mass'] == 0] = -1
    cm = np.bincount(comp[live], weights=N['mass'][live], minlength=ncomp)
    big = cm >= 2000
    # small components: to the component (big, other sub-container) they share most kNN edges with, else nearest big centre
    cid = comp.copy(); small = np.flatnonzero(~big & (cm > 0)); cpos = np.zeros((ncomp, 3)); np.add.at(cpos, comp[live], N['pos'][live] * N['mass'][live, None]); cpos /= np.maximum(cm, 1e-9)[:, None]
    ca, cb = comp[e[:, 0]], comp[e[:, 1]]; tgt = {}
    for x, y in ((ca, cb), (cb, ca)):
        mk = ~big[x] & big[y] & (x != y)
        kk, cnt = np.unique(x[mk] * ncomp + y[mk], return_counts=True)
        for key, val in zip(kk, cnt):
            a_, b_ = divmod(int(key), ncomp)
            if val > tgt.get(a_, (0, -1))[0]:
                tgt[a_] = (val, b_)
    bigs = np.flatnonzero(big); tree = cKDTree(cpos[bigs]); remap = np.arange(ncomp)
    for c in small:
        remap[c] = tgt[c][1] if c in tgt else bigs[tree.query(cpos[c])[1]]
    nodelab = np.full(262144, -1, np.int64); nodelab[live] = np.unique(remap[comp[live]], return_inverse=True)[1]
    row = nodelab[A]; moved = float((row_major_l2(row, L2) != L2).mean())
    info = dict(majority_kept=round(100 * kept_major, 2), intersect_pieces=int(len(pk)), components=int(ncomp), big_components=int(big.sum()), subcontainers=int(nodelab.max()) + 1,
                images_moved=round(100 * moved, 2), cut_seconds=round(time.monotonic() - t, 1))
    if 'e4-l2-split' not in scores():
        score(row, 'e4-l2-split', meta=dict(nodes='2^18 (majority labels-l2, split by 3D 15-NN components)', level=2, **info))
    # regroup to ~150 with the Experiment 1 winner's recipe over the repaired sub-containers
    k2 = int(nodelab.max()) + 1; mass = np.bincount(nodelab[live], weights=N['mass'][live], minlength=k2)
    pos = np.stack([np.bincount(nodelab[live], weights=N['pos'][live, j] * N['mass'][live], minlength=k2) for j in range(3)], 1) / mass[:, None]
    V = groupsum(nodelab[live], N['V'][live], k2, N['mass'][live]); V /= np.linalg.norm(V, axis=1, keepdims=True)
    for r in winner_recipes(1) + [dict(arm='D', bal=False)]:
        nm = f"e4-regroup-{rname(r, 150, 'l2split')}"
        if nm in scores():
            continue
        lab, inf = cut_nodes(r, dict(pos=pos, V=V.astype(np.float32), mass=mass), 150); score(lab[row], nm, meta=dict(nodes='spatially split labels-l2', recipe=r, **inf))


def row_major_l2(row, L2):
    """each new sub-container's majority labels-l2, per row (to count images whose sub-container changed)."""
    k = int(row.max()) + 1; pk, pc = np.unique(row * 4096 + L2, return_counts=True); pa = pk // 4096; o = np.lexsort((-pc, pa)); first = np.r_[True, pa[o][1:] != pa[o][:-1]]
    mj = np.zeros(k, np.int64); mj[pa[o][first]] = pk[o][first] % 4096; return mj[row]


# ---------------------------------------------------------------- stability
def ari(name):
    from sklearn.metrics import adjusted_rand_score
    sc = scores(); r = sc[name]['recipe']; target = 300 if '-300-' in name else 150; m = micro(); A = G('A18'); vs = G('vsample')
    lab, _ = cut_nodes(r, m, target, seed=1); a = adjusted_rand_score(np.load(OUT / f'{name}.npy')[vs], lab[m['cell'][A]][vs])
    rec = sc[name]; rec['ari_2seed'] = round(float(a), 3); put(rec); log('ari', name, a)


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'ari':
        ari(sys.argv[2])
    else:
        globals()[cmd]()
