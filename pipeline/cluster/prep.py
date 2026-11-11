"""Step 0: de-cone, PCA, evaluation neighbours, approximate full kNN graph.

Outputs (all under /data2/hunt-lab/cluster/work):
  xc.f16.npy       N x 1152 f16  unit(unit(raw) - mean)
  z128.f32.npy     N x 128  f32  unit(PCA128(xc))   (first d columns renormalised = PCA-d)
  prep.json        cone norm, PCA explained variance, kNN recall of PCA-d vs full
  eval20k.npz      rows (20000), knn_full (exact 15-NN in xc), knn_z128 (exact 15-NN in z128)
  knn15.i32.npy    N x 15 approximate kNN (IVF on z128), knn15.sim.f32.npy similarities
"""
import time
import numpy as np
import faiss
from common import *

faiss.omp_set_num_threads(12)
WORK.mkdir(parents=True, exist_ok=True)
src = np.load(SOURCE, mmap_mode='r')
assert src.shape == (N, 1152)
STEP = 65536
t0 = time.time()

mu = np.zeros(1152, np.float64)
for s in range(0, N, STEP):
    mu += unit(np.asarray(src[s:s + STEP], dtype=np.float32)).sum(0)
mu /= N
cone = float(np.linalg.norm(mu))
print('cone norm', cone, time.time() - t0, flush=True)

xc = np.lib.format.open_memmap(WORK / 'xc.f16.npy', mode='w+', dtype=np.float16, shape=(N, 1152))
cov = np.zeros((1152, 1152), np.float64)
mean_c = np.zeros(1152, np.float64)
for s in range(0, N, STEP):
    x = unit(unit(np.asarray(src[s:s + STEP], dtype=np.float32)) - mu.astype(np.float32))
    xc[s:s + STEP] = x.astype(np.float16)
    cov += x.T.astype(np.float64) @ x
    mean_c += x.sum(0)
xc.flush()
mean_c /= N
cov = cov / N - np.outer(mean_c, mean_c)
w, v = np.linalg.eigh(cov)
order = np.argsort(-w)
w, v = w[order], v[:, order]
ev = np.cumsum(w) / w.sum()
print('explained var @32/64/96/128/256', [round(float(ev[d - 1]), 4) for d in (32, 64, 96, 128, 256)], time.time() - t0, flush=True)
comp = v[:, :128].astype(np.float32)
np.save(WORK / 'pca128.npy', comp)
np.save(WORK / 'mu.npy', mu.astype(np.float32))
np.save(WORK / 'mean_c.npy', mean_c.astype(np.float32))

z = np.empty((N, 128), np.float32)
xc = np.load(WORK / 'xc.f16.npy', mmap_mode='r')
for s in range(0, N, STEP):
    z[s:s + STEP] = unit((np.asarray(xc[s:s + STEP], dtype=np.float32) - mean_c.astype(np.float32)) @ comp)
np.save(WORK / 'z128.f32.npy', z)
print('z128 done', time.time() - t0, flush=True)

# exact truth neighbours for 20K queries in the full centred space
rng = np.random.default_rng(SEED)
rows = np.sort(rng.choice(N, 20000, replace=False))
full = faiss.IndexFlatIP(1152)
for s in range(0, N, STEP):
    full.add(np.asarray(xc[s:s + STEP], dtype=np.float32))
q = np.asarray(xc[rows], dtype=np.float32)
_, knn_full = full.search(q, 16)
del full
print('full exact knn', time.time() - t0, flush=True)


def strip_self(knn, rows):
    out = np.empty((len(rows), 15), np.int64)
    for i, r in enumerate(rows):
        row = knn[i][knn[i] != r][:15]
        out[i] = row
    return out


knn_full = strip_self(knn_full, rows)
recall = {}
knn_z = {}
for d in (32, 64, 96, 128):
    zd = unit(z[:, :d]).astype(np.float32) if d < 128 else z
    ix = faiss.IndexFlatIP(d)
    ix.add(zd)
    _, k = ix.search(np.ascontiguousarray(zd[rows]), 16)
    k = strip_self(k, rows)
    knn_z[d] = k
    recall[d] = float(np.mean([len(set(a) & set(b)) / 15 for a, b in zip(k, knn_full)]))
    print('pca', d, 'recall@15 vs full', recall[d], time.time() - t0, flush=True)
np.savez(WORK / 'eval20k.npz', rows=rows, knn_full=knn_full, knn_z128=knn_z[128], knn_z96=knn_z[96])

# approximate full kNN graph on z128
quant = faiss.IndexFlatIP(128)
ivf = faiss.IndexIVFFlat(quant, 128, 2048, faiss.METRIC_INNER_PRODUCT)
ivf.train(z[rng.choice(N, 200000, replace=False)])
ivf.add(z)
ivf.nprobe = 32
knn = np.empty((N, 15), np.int32)
sim = np.empty((N, 15), np.float32)
for s in range(0, N, STEP):
    d_, i_ = ivf.search(z[s:s + STEP], 16)
    for j in range(len(i_)):
        keep = i_[j] != s + j
        knn[s + j] = i_[j][keep][:15]
        sim[s + j] = d_[j][keep][:15]
np.save(WORK / 'knn15.i32.npy', knn)
np.save(WORK / 'knn15.sim.f32.npy', sim)
graph_recall = float(np.mean([len(set(a) & set(b)) / 15 for a, b in zip(knn[rows], knn_z[128])]))
print('ivf graph recall vs exact z128', graph_recall, time.time() - t0, flush=True)

dump(WORK / 'prep.json', {'n': N, 'coneNorm': round(cone, 4),
                          'explainedVariance': {str(d): round(float(ev[d - 1]), 4) for d in (16, 32, 64, 96, 128, 256, 512)},
                          'knnRecallVsFull': {str(d): round(r, 4) for d, r in recall.items()},
                          'ivfGraphRecall': round(graph_recall, 4), 'seconds': round(time.time() - t0, 1)})
