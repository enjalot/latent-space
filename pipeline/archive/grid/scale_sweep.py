"""Study 6: grid-size sweep on the scale agent's substrates (/data2/hunt-lab/scale/<name>/coords3d.f32.npy, unit cube,
same robust-cubify frame as BL; all monet-* share one frame). Counts-only stats (uniform cubic grid) for every substrate;
neighbour preservation where a pca128 matrix exists (monet-2m, openalex-2m: exact cosine 15-NN for 5K sampled queries).
Usage: python scale_sweep.py <substrate> [...]  -> results/scale_<substrate>.json
"""
import os, sys, time
os.environ.setdefault('OMP_NUM_THREADS', '12')
import numpy as np
from common import *
from sweep import stats, GS

SCALE = Path('/data2/hunt-lab/scale')
for name in sys.argv[1:]:
    d = SCALE / name; C = np.load(d / 'coords3d.f32.npy', mmap_mode='r'); n = len(C); q = knn = None
    if (d / 'pca128.f16.npy').exists():
        gq = RESULTS / f'scale_gt_{name}.npz'
        if gq.exists(): q, knn = np.load(gq)['q'], np.load(gq)['knn']
        else:
            Z = np.load(d / 'pca128.f16.npy').astype(np.float32); q = np.sort(np.random.default_rng(1).choice(n, 5000, replace=False)); knn = np.empty((5000, 15), np.int32)
            for s in range(0, 5000, 250):
                S = Z[q[s:s + 250]] @ Z.T; S[np.arange(S.shape[0]), q[s:s + 250]] = -2; np.negative(S, out=S)
                idx = np.argpartition(S, 15, axis=1)[:, :15]; knn[s:s + 250] = np.take_along_axis(idx, np.argsort(np.take_along_axis(S, idx, 1), 1), 1)
            np.savez(gq, q=q, knn=knn); del Z
    res = []; blk = {}
    for G in GS + [48, 64]:
        t = time.time(); ijk = np.empty((n, 3), np.int16)
        for s in range(0, n, 8_000_000):
            ijk[s:s + 8_000_000] = np.minimum((np.asarray(C[s:s + 8_000_000]) * G).astype(np.int32), G - 1)
        st, b = stats(ijk, (G, G, G), q, knn, np.random.default_rng(G))
        st.update(layout=name, mode='uniform', G=G, n=n); res.append(st)
        if G <= 40: blk[f'uniform/{G}'] = {'dims': [G] * 3, 'ijkc': b}
        print(name, G, st['occupied'], st['count'], st.get('recall'), round(time.time() - t, 1), flush=True)
    dump(RESULTS / f'scale_{name}.json', res); dump(RESULTS / f'scale_blocks_{name}.json', blk)
