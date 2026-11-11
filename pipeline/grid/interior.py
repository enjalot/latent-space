"""Study 4: interior worlds. Fresh UMAP per block (block-local mean-centring), laid on a finer leaf grid.
Library: fit_interior(), normalise(), leaf_cells(), local_truth().
CLI:  python interior.py study <assign.npz>   -> results/interior_study.json  (param sweep on a stratified block sample)
Workers set NUMBA_NUM_THREADS=1; parallelism is over blocks (12 processes).
"""
import os, sys, time
os.environ.setdefault('NUMBA_NUM_THREADS', '1'); os.environ.setdefault('OMP_NUM_THREADS', '1'); os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
import warnings; warnings.filterwarnings('ignore')
import numpy as np
from common import *


def local_centre(Zb):
    """block-local mean-centring: remove the block's own mean direction so within-block variation drives the map."""
    X = Zb - Zb.mean(0, keepdims=True); n = np.linalg.norm(X, axis=1, keepdims=True); n[n == 0] = 1
    return (X / n).astype(np.float32)


def fit_interior(Zb, n_neighbors=15, min_dist=0.3, dim=3, seed=0):
    import umap
    n = len(Zb); X = local_centre(Zb)
    if n <= dim + 2:  # degenerate: PCA / jitter
        Y = np.zeros((n, dim), np.float32); Y[:, :min(dim, X.shape[1])] = X[:, :dim]; return Y
    if n < 4 * dim + 4:  # too small for a kNN graph: PCA layout
        from sklearn.decomposition import PCA
        return PCA(n_components=dim).fit_transform(X).astype(np.float32)
    nn = int(min(n_neighbors, n - 1))
    m = umap.UMAP(n_components=dim, n_neighbors=nn, min_dist=min_dist, metric='cosine', random_state=seed, n_jobs=1,
                  init='pca' if n < 200 else 'spectral')
    return m.fit_transform(X).astype(np.float32)


def normalise(Y, mode='cube'):
    """-> [-1,1]^dim. 'cube': uniform scale (shape preserved), robust 0.5/99.5 pct, clipped.
    'rank': per-axis rank transform (equal mass per slab; fills the box, distorts distances)."""
    if mode == 'rank':
        n = len(Y); out = np.empty_like(Y, dtype=np.float32)
        for a in range(Y.shape[1]):
            out[np.argsort(Y[:, a], kind='stable'), a] = (np.arange(n) + .5) / n * 2 - 1
        return out
    lo = np.percentile(Y, 0.5, axis=0); hi = np.percentile(Y, 99.5, axis=0); mid = (lo + hi) / 2
    half = max((hi - lo).max() / 2, 1e-9) * 1.02
    return np.clip((Y - mid) / half, -1, 1).astype(np.float32)


def leaf_cells(P, g):
    """P in [-1,1]^dim -> leaf index per point on a g^dim grid, plus ijk."""
    ijk = np.clip(np.floor((P + 1) / 2 * g), 0, g - 1).astype(np.int32)
    f = ijk[:, 0]
    for a in range(1, P.shape[1]): f = f * g + ijk[:, a]
    return f, ijk


def local_truth(Zb, k=10, nq=1500, seed=0):
    """exact cosine kNN inside the block (block-local centred space) for up to nq query rows."""
    X = local_centre(Zb); n = len(X); k = min(k, n - 1)
    q = np.arange(n) if n <= nq else np.sort(np.random.default_rng(seed).choice(n, nq, replace=False))
    S = X[q] @ X.T; S[np.arange(len(q)), q] = -2
    return q, np.argsort(-S, axis=1)[:, :k]


def leaf_stats(P, g, q, knn):
    f, ijk = leaf_cells(P, g); c = np.bincount(f); c = c[c > 0]
    d = np.abs(ijk[knn] - ijk[q][:, None, :]).max(2)
    return {'g': g, 'leaves': int(len(c)), 'fill': r(len(c) / g ** P.shape[1]), 'leaf_med': r(np.median(c), 1), 'leaf_mean': r(c.mean(), 1), 'leaf_p90': r(np.percentile(c, 90), 1), 'leaf_max': int(c.max()),
            'pt_weighted_leaf': r((c.astype(float) ** 2).sum() / c.sum(), 1), 'recall_same': r((d == 0).mean()), 'recall_adj': r((d <= 1).mean())}


GLIST = [2, 3, 4, 5, 6, 8, 10, 12, 16, 20, 24]
CONFIGS = [(nn, md, dim) for dim in (3, 2) for nn in (8, 15, 30) for md in (0.05, 0.3, 0.8)]


def _study_one(args):
    bid, rows = args
    Zb = np.asarray(pca()[rows]); q, knn = local_truth(Zb); out = []
    for nn, md, dim in CONFIGS:
        t = time.time(); Y = fit_interior(Zb, nn, md, dim); wall = time.time() - t
        for norm in ('cube', 'rank'):
            P = normalise(Y, norm)
            out.append({'block': int(bid), 'n': int(len(rows)), 'nn': nn, 'min_dist': md, 'dim': dim, 'norm': norm, 'wall_s': r(wall, 2),
                        'g': [leaf_stats(P, g, q, knn) for g in GLIST if g ** dim <= 4 * len(rows) + 64]})
    return out


if __name__ == '__main__' and sys.argv[1] == 'study':
    from multiprocessing import Pool
    a = np.load(sys.argv[2]); blk = a['block']; cnt = np.bincount(blk)
    order = np.argsort(cnt); order = order[cnt[order] > 0]; lc = np.log(cnt[order])
    pick = np.unique(order[np.searchsorted(lc, np.linspace(lc[0], lc[-1], 40)).clip(0, len(order) - 1)])  # stratified by log size, includes smallest and largest
    rows_of = [(b, np.flatnonzero(blk == b)) for b in pick]
    print('blocks', [(int(b), len(rw)) for b, rw in rows_of], flush=True)
    res = []
    with Pool(12) as p:
        for o in p.imap_unordered(_study_one, sorted(rows_of, key=lambda x: -len(x[1]))):
            res += o; print('done block', o[0]['block'], o[0]['n'], flush=True)
    dump(RESULTS / 'interior_study.json', res)
