"""Study 4b: how to lay a block's UMAP onto the leaf grid. One recipe (n_neighbors 15, min_dist 0.3), 3D and 2D, same 40 blocks.
Normalisation = blend between the shape-preserving cube frame (alpha 0) and the per-axis rank transform (alpha 1, equal mass).
For each alpha the inner grid g is searched so the mean occupied leaf is closest to TARGET images.
Saves coords to results/interior_coords/<block>_<dim>d.npy. -> results/interior_norm.json"""
import os, sys, math
os.environ.setdefault('NUMBA_NUM_THREADS', '1'); os.environ.setdefault('OMP_NUM_THREADS', '1'); os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
import warnings; warnings.filterwarnings('ignore')
import numpy as np
from common import *
from interior import fit_interior, normalise, leaf_cells, local_truth, leaf_stats
ALPHAS = [0, 0.25, 0.5, 0.75, 1]; TARGETS = [8, 12, 24, 48]
(RESULTS / 'interior_coords').mkdir(exist_ok=True)

def blend(Y, a):
    return ((1 - a) * normalise(Y, 'cube') + a * normalise(Y, 'rank')).astype(np.float32)

def one(args):
    bid, rows = args; Zb = np.asarray(pca()[rows]); q, knn = local_truth(Zb); out = []; n = len(rows)
    for dim in (3, 2):
        p = RESULTS / 'interior_coords' / f'{bid}_{dim}d.npy'
        if p.exists(): Y = np.load(p)
        else: Y = fit_interior(Zb, 15, 0.3, dim); np.save(p, Y)
        for a in ALPHAS:
            P = blend(Y, a); cache = {}
            for tgt in TARGETS:
                best = None
                for g in range(1, 65):
                    if g not in cache: cache[g] = leaf_stats(P, g, q, knn)
                    s = cache[g]; d = abs(math.log(s['leaf_mean'] / tgt))
                    if best is None or d < best[0]: best = (d, s)
                    if s['leaf_mean'] < tgt / 1.5: break
                out.append({'block': int(bid), 'n': n, 'dim': dim, 'alpha': a, 'target': tgt, **best[1]})
    return out

if __name__ == '__main__':
    from multiprocessing import Pool
    a = np.load(sys.argv[1]); blk = a['block']; cnt = np.bincount(blk); order = np.argsort(cnt); lc = np.log(cnt[order])
    pick = np.unique(order[np.searchsorted(lc, np.linspace(lc[0], lc[-1], 40)).clip(0, len(order) - 1)])
    jobs = sorted([(b, np.flatnonzero(blk == b)) for b in pick], key=lambda x: -len(x[1])); res = []
    with Pool(12) as p:
        for o in p.imap_unordered(one, jobs): res += o; print('done', o[0]['block'], o[0]['n'], flush=True)
    dump(RESULTS / 'interior_norm.json', res)
    import collections
    for tgt in TARGETS:
        for dim in (3, 2):
            for al in ALPHAS:
                S = [x for x in res if x['target'] == tgt and x['dim'] == dim and x['alpha'] == al and x['n'] >= 300]
                f = lambda k: round(float(np.mean([x[k] for x in S])), 3)
                print(tgt, f'{dim}D', al, 'blocks', len(S), 'leaf_mean', f('leaf_mean'), 'med', f('leaf_med'), 'p90', f('leaf_p90'), 'max/mean', round(float(np.mean([x['leaf_max'] / x['leaf_mean'] for x in S])), 1),
                      'fill', f('fill'), 'same', f('recall_same'), 'adj', f('recall_adj'), 'g', f('g'), 'missed', sum(abs(math.log(x['leaf_mean'] / tgt)) > 0.5 for x in S))
