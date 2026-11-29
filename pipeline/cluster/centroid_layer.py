"""Global positions with a fine centroid layer (the BL analog of the ruler's "net3 + exact lookup").

  PYTHONPATH=~/code/latent-basemap python centroid_layer.py --k 65536 --arm umap|mean-old|mean-md03

The ruler (latent-labs research/campaigns/basemap-ruler-20261109, E1/F4) places every point among
its 15 nearest fine centroids (`micro_source10`: a ridge-regularised local chart from the Gram of
the point against those centroids), with the centroids sitting at fixed global 3D positions.
BL has no projection network, so the centroid positions come from one of:
  umap       one global 3D UMAP of the centroid vectors (the ruler's `refit3`, which matched net3)
  mean-old   mean position of each centroid's members in the existing BL map (the ruler's `mean3`)
  mean-md03  the same against the grid track's fresh global UMAP (min_dist 0.3)
Lookup is exact top-15 in the 128-d vectors; the Gram uses the full 1,152-d centred vectors.

Writes WORK/layer/k<k>/{centroids128.npy, assign.i32.npy, top15.i32.npy, cvec.f32.npy} and
WORK/layer/k<k>/<arm>.{centroid3d.npy, coords3d.f32.npy, json}.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse
import sys
import time
from multiprocessing import get_context
import numpy as np
from common import *
from methods import run_emeans

_G = {}


def _block(args):
    a, b = args
    from threadpoolctl import threadpool_limits
    from experiments.openalex_windows_20261024.source_micro_core import source_chart, TRI
    with threadpool_limits(limits=1):
        xc = load_full()
        I, W, D, tree = _G['I'], _G['W'], _G['D'], _G['tree']
        out = np.empty((b - a, 3))
        for s in range(a, b, 2048):
            e = min(s + 2048, b)
            loc = np.asarray(I[s:e])
            x = np.asarray(xc[s:e], dtype=np.float32)
            center = W[loc[:, 0]]
            radius = .45 * tree.query(center, k=2)[0][:, 1]
            z = D[loc].astype(np.float64) - x[:, None, :].astype(np.float64)
            gram = np.einsum('bid,bjd->bij', z, z, optimize=False)[:, TRI[0], TRI[1]].astype(np.float32)
            out[s - a:e - a] = center + radius[:, None] * source_chart(gram, W[loc], np.ones((len(loc), 15), bool), .1)
        return a, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--k', type=int, default=65536)
    ap.add_argument('--arm', default='umap')
    ap.add_argument('--epochs', type=float, default=5)
    ap.add_argument('--threads', type=int, default=12)
    a = ap.parse_args()
    import faiss
    faiss.omp_set_num_threads(a.threads)
    out = WORK / 'layer' / f'k{a.k}'
    out.mkdir(parents=True, exist_ok=True)
    z = load_z(128)
    rec = {'k': a.k, 'arm': a.arm, 'epochs': a.epochs}
    if not (out / 'cvec.f32.npy').exists():
        t = time.time()
        cent, _, assign, meta = run_emeans(z, a.k, 1, a.epochs, a.threads)
        C = unit(np.asarray(cent)).astype(np.float32)
        live = np.bincount(assign, minlength=a.k) > 0
        remap = np.cumsum(live) - 1
        C, assign = C[live], remap[assign].astype(np.int32)
        ix = faiss.IndexFlatIP(128)
        ix.add(C)
        _, top = ix.search(z, 15)
        xc = load_full()
        S = np.zeros((len(C), xc.shape[1]), np.float64)
        for s in range(0, N, 65536):
            np.add.at(S, assign[s:s + 65536], np.asarray(xc[s:s + 65536], dtype=np.float32))
        np.save(out / 'centroids128.npy', C)
        np.save(out / 'assign.i32.npy', assign)
        np.save(out / 'top15.i32.npy', top.astype(np.int32))
        np.save(out / 'cvec.f32.npy', unit(S).astype(np.float32))
        dump(out / 'fit.json', dict(meta, live=int(live.sum()), seconds=round(time.time() - t, 1)))
    C = np.load(out / 'centroids128.npy')
    assign = np.load(out / 'assign.i32.npy')
    top = np.load(out / 'top15.i32.npy')
    D = np.load(out / 'cvec.f32.npy')
    kc = len(C)
    mass = np.bincount(assign, minlength=kc)
    rec.update(live=kc, pointsPerCentroid=round(float(mass.mean()), 1))

    t = time.time()
    if a.arm == 'umap':
        import umap
        W = umap.UMAP(n_components=3, n_neighbors=15, min_dist=0.1, metric='cosine', random_state=7, n_jobs=a.threads).fit_transform(C)
    else:
        src = COORDS3D if a.arm == 'mean-old' else CFG.grid / 'layouts/c_md03.f32.npy'
        co = np.load(src).astype(np.float64)
        W = np.stack([np.bincount(assign, weights=co[:, j], minlength=kc) for j in range(3)], 1) / mass[:, None]
    W = W.astype(np.float64)
    rec['centroidSeconds'] = round(time.time() - t, 1)
    np.save(out / f'{a.arm}.centroid3d.npy', W.astype(np.float32))

    from scipy.spatial import cKDTree
    t = time.time()
    _G.update(I=top, W=W, D=D, tree=cKDTree(np.unique(W, axis=0)))
    pos = np.empty((N, 3))
    tasks = [(s, min(s + 32768, N)) for s in range(0, N, 32768)]
    with get_context('fork').Pool(a.threads) as pool:
        for s, v in pool.imap_unordered(_block, tasks):
            pos[s:s + len(v)] = v
    assert np.isfinite(pos).all()
    rec['placeSeconds'] = round(time.time() - t, 1)
    np.save(out / f'{a.arm}.coords3d.f32.npy', pos.astype(np.float32))
    dump(out / f'{a.arm}.json', rec)


if __name__ == '__main__':
    main()
