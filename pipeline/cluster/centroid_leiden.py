"""Containers from Leiden over fine centroids (the F4 recipe, ported to CPU for BL 1.08M).

  python centroid_leiden.py --fine 2048 --target 150 --seed 1 [--epochs 5]

1. e-means (spherical) with `fine` centroids on z128; every image takes its nearest centroid.
2. Exact 15-neighbour graph among the centroids, weighted by cosine similarity.
3. Leiden CPM (leidenalg) with each centroid's image count as its node size; the resolution is
   bisected until the balanced container count is within 3% of `target`.
4. Balancing, F4 order: containers below 0.3 x the mean size dissolve into the nearest remaining
   container mean, then containers above 2.5 x the median are split by mass-weighted spherical
   k-means of their centroids into ceil(size / 1.5 median) parts.
An image's container is its centroid's, so a new image can be placed by nearest centroid alone.

Source: latent-labs research/campaigns/basemap-ruler-20261109/f4-learning.md
Writes WORK/labels/cleiden_f<fine>_k<target>_s<seed>.{i32.npy,json} and
WORK/labels/fine<fine>_s<seed>.{labels.i32.npy,centroids.npy,container.i32.npy}.
"""
import argparse
import time
import numpy as np
from common import *
from methods import run_emeans, save, LAB_DIR

MAXR, MINR, PARTR = 2.5, 0.3, 1.5


def balance(lab, mass, C):
    """lab: container per centroid; mass: images per centroid; C: unit centroids."""
    lab = lab.copy()
    sizes = np.bincount(lab, weights=mass)
    live = sizes > 0
    mean = sizes[live].sum() / live.sum()
    small = np.flatnonzero(live & (sizes < MINR * mean))
    nxt = int(lab.max()) + 1

    def means(L, n):
        S = np.zeros((n, C.shape[1]))
        np.add.at(S, L, C * mass[:, None])
        return S / np.maximum(np.linalg.norm(S, axis=1, keepdims=True), 1e-12)

    if len(small) and len(small) < live.sum():
        keep = np.setdiff1d(np.flatnonzero(live), small)
        M = means(lab, nxt)[keep]
        mv = np.flatnonzero(np.isin(lab, small))
        lab[mv] = keep[(C[mv] @ M.T).argmax(1)]
    sizes = np.bincount(lab, weights=mass, minlength=nxt)
    med = float(np.median(sizes[sizes > 0]))
    splits = 0
    for c in np.flatnonzero(sizes > MAXR * med):
        m = np.flatnonzero(lab == c)
        parts = min(max(2, int(np.ceil(sizes[c] / (PARTR * med)))), len(m))
        if parts < 2:
            continue
        X, wt = C[m], mass[m]
        rng = np.random.default_rng(1)
        Cc = X[rng.choice(len(m), parts, replace=False, p=wt / wt.sum())].copy()
        for _ in range(25):
            asg = (X @ Cc.T).argmax(1)
            S = np.zeros_like(Cc)
            np.add.at(S, asg, X * wt[:, None])
            nr = np.linalg.norm(S, axis=1)
            Cc[nr > 0] = S[nr > 0] / nr[nr > 0, None]
        sub = (X @ Cc.T).argmax(1)
        lab[m[sub > 0]] = nxt + sub[sub > 0] - 1
        nxt += parts - 1
        splits += 1
    u, lab = np.unique(lab, return_inverse=True)
    return lab.astype(np.int32), {'giantsSplit': splits, 'dwarfsMerged': int(len(small)), 'k': int(len(u)),
                                  'meanBefore': float(mean), 'medianAfterMerge': med}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fine', type=int, default=2048)
    ap.add_argument('--target', type=int, default=150)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--epochs', type=float, default=5)
    ap.add_argument('--threads', type=int, default=12)
    a = ap.parse_args()
    import igraph as ig
    import leidenalg as la
    import faiss
    z = load_z(128)
    cpath = LAB_DIR / f'fine{a.fine}_s{a.seed}.centroids.npy'
    if cpath.exists():
        C = np.load(cpath).astype(np.float64)
        fine = np.load(LAB_DIR / f'fine{a.fine}_s{a.seed}.labels.i32.npy')
        emeta = {}
    else:
        cent, _, fine, emeta = run_emeans(z, a.fine, a.seed, a.epochs, a.threads)
        C = unit(np.asarray(cent)).astype(np.float64)
        np.save(cpath, C.astype(np.float32))
        np.save(LAB_DIR / f'fine{a.fine}_s{a.seed}.labels.i32.npy', fine.astype(np.int32))
    k = a.fine
    mass = np.bincount(fine, minlength=k).astype(np.float64)
    live = mass > 0
    print('fine centroids', k, 'live', int(live.sum()), 'median mass', np.median(mass[live]), 'max', mass.max(), flush=True)

    # exact 15-NN among centroids, cosine
    S = C @ C.T
    np.fill_diagonal(S, -2)
    G = np.argsort(-S, axis=1)[:, :15]
    W = np.take_along_axis(S, G, 1)
    e = np.c_[np.repeat(np.arange(k), 15), G.ravel()]
    w = W.ravel()
    ok = live[e[:, 0]] & live[e[:, 1]]
    e, w = e[ok], w[ok]
    lo, hi = np.minimum(e[:, 0], e[:, 1]), np.maximum(e[:, 0], e[:, 1])
    key = lo.astype(np.int64) * k + hi
    u, inv = np.unique(key, return_inverse=True)
    wu = np.zeros(len(u))
    np.maximum.at(wu, inv, w)
    gr = ig.Graph(n=k, edges=np.c_[u // k, u % k].tolist())
    sizes = mass / mass[live].mean()
    idx = np.flatnonzero(live)

    runs = {}

    def run(gamma):
        if gamma in runs:
            return runs[gamma]
        t = time.time()
        p = la.find_partition(gr, la.CPMVertexPartition, weights=wu.tolist(), node_sizes=sizes.tolist(),
                              resolution_parameter=float(gamma), seed=a.seed, n_iterations=-1)
        lab = np.asarray(p.membership, np.int64)
        _, sub = np.unique(lab[live], return_inverse=True)
        raw = int(sub.max()) + 1
        bl, info = balance(sub, mass[idx], C[idx])
        full = np.full(k, -1, np.int32)
        full[idx] = bl
        runs[gamma] = dict(resolution=float(gamma), rawK=raw, leidenSeconds=round(time.time() - t, 2), **info, labels=full)
        print('gamma', gamma, 'raw', raw, info, flush=True)
        return runs[gamma]

    T = a.target
    for gm in np.logspace(-4, 0, 9):
        run(float(gm))
    for _ in range(20):
        ks = sorted((v['k'], v['resolution']) for v in runs.values())
        best = min(ks, key=lambda kr: abs(np.log(kr[0] / T)))
        if abs(np.log(best[0] / T)) < np.log(1.03):
            break
        lo_ = max([kr for kr in ks if kr[0] < T], default=None, key=lambda kr: (kr[0], kr[1]))
        hi_ = min([kr for kr in ks if kr[0] > T], default=None, key=lambda kr: (kr[0], -kr[1]))
        run(float(np.sqrt(lo_[1] * hi_[1])) if lo_ and hi_ else (best[1] * 10 if best[0] < T else best[1] / 10))
    best = min(runs.values(), key=lambda v: abs(np.log(v['k'] / T)))
    cont = best['labels']
    np.save(LAB_DIR / f'fine{a.fine}_s{a.seed}.container.i32.npy', cont)
    labels = cont[fine]
    name = f'cleiden_f{a.fine}_k{T}_s{a.seed}'
    out = save(name, labels, dict({kk: vv for kk, vv in best.items() if kk != 'labels'}, method='centroid-leiden', fine=a.fine,
                                  target=T, seed=a.seed, epochs=a.epochs, d=128, emeans=emeta,
                                  rule='dwarfs < 0.3 x mean dissolved first, then giants > 2.5 x median split',
                                  searched=sorted((v['resolution'], v['k']) for v in runs.values())))
    rows, knn_full, _ = load_eval()
    print(name, size_stats(out), 'nbrPreservation', neighbour_preservation(out, rows, knn_full)[0],
          'fine-level', neighbour_preservation(fine.astype(np.int32), rows, knn_full)[0], flush=True)


if __name__ == '__main__':
    main()
