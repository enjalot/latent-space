"""Step 0: BL embedding prep shared by all grid studies.
 - unit rows, subtract mean (SigLIP cone), renormalise
 - exact cosine kNN (k=30) for 20K sampled query rows in the full 1152-d centred space (ground truth)
 - PCA96 (fit on 300K sample), unit rows -> prep/bl_pca96.f32.npy
 - NN-descent kNN graph k=30 on PCA96 (cosine) for reuse by UMAP variants
Run: systemd-run --user --unit=huntlab-grid-prep -p MemoryMax=24G ... python pipeline/grid/prep.py
"""
import os, time
os.environ.setdefault('OMP_NUM_THREADS', '12'); os.environ.setdefault('NUMBA_NUM_THREADS', '12'); os.environ.setdefault('OPENBLAS_NUM_THREADS', '12')
import numpy as np
from sklearn.decomposition import PCA
from common import *

t0 = time.time()
src = np.load(SOURCE, mmap_mode='r'); assert src.shape == (N, 1152)
X = np.empty((N, 1152), np.float32)
for s in range(0, N, 65536):
    x = np.asarray(src[s:s + 65536], dtype=np.float32); x /= np.linalg.norm(x, axis=1, keepdims=True); X[s:s + len(x)] = x
mu = X.mean(0, dtype=np.float64).astype(np.float32)
print('cone mean-norm', float(np.linalg.norm(mu)), flush=True)
np.save(PREP / 'bl_mean.npy', mu)
for s in range(0, N, 65536):
    x = X[s:s + 65536]; x -= mu; x /= np.linalg.norm(x, axis=1, keepdims=True)
print('centred', time.time() - t0, flush=True)

rng = np.random.default_rng(20261111)
q = np.sort(rng.choice(N, 20000, replace=False)); K = 30
knn = np.empty((len(q), K), np.int32); sim = np.empty((len(q), K), np.float32)
B = 250
for s in range(0, len(q), B):
    S = X[q[s:s + B]] @ X.T
    S[np.arange(S.shape[0]), q[s:s + B]] = -2
    np.negative(S, out=S)
    idx = np.argpartition(S, K, axis=1)[:, :K]
    v = np.take_along_axis(S, idx, 1); o = np.argsort(v, 1)
    knn[s:s + B] = np.take_along_axis(idx, o, 1); sim[s:s + B] = -np.take_along_axis(v, o, 1)
    del S
np.save(PREP / 'gt_queries.npy', q); np.save(PREP / 'gt_knn.npy', knn); np.save(PREP / 'gt_sim.npy', sim)
print('gt knn', time.time() - t0, 'mean sim@1', sim[:, 0].mean(), '@15', sim[:, 14].mean(), flush=True)

samp = rng.choice(N, 300000, replace=False)
p = PCA(n_components=96, random_state=0, svd_solver='randomized').fit(X[np.sort(samp)])
print('pca explained', p.explained_variance_ratio_.sum(), flush=True)
Z = np.empty((N, 96), np.float32)
for s in range(0, N, 65536):
    z = p.transform(X[s:s + 65536]).astype(np.float32); z /= np.linalg.norm(z, axis=1, keepdims=True); Z[s:s + len(z)] = z
np.save(PREP / 'bl_pca96.f32.npy', Z)
np.save(PREP / 'pca_components.npy', p.components_.astype(np.float32)); np.save(PREP / 'pca_mean.npy', p.mean_.astype(np.float32))
# recall of PCA96 neighbours vs full-space ground truth
rec = []
for s in range(0, len(q), B):
    S = Z[q[s:s + B]] @ Z.T; S[np.arange(S.shape[0]), q[s:s + B]] = -2; np.negative(S, out=S)
    idx = np.argpartition(S, 15, axis=1)[:, :15]
    rec += [len(set(a) & set(b)) / 15 for a, b in zip(idx, knn[s:s + B, :15])]
    del S
print('pca96 recall@15 vs full', np.mean(rec), time.time() - t0, flush=True)
del X
from pynndescent import NNDescent
nnd = NNDescent(Z, n_neighbors=31, metric='cosine', random_state=0, n_jobs=12, low_memory=True, verbose=True)
i, d = nnd.neighbor_graph
np.save(PREP / 'knn30_idx.npy', i.astype(np.int32)); np.save(PREP / 'knn30_dist.npy', d.astype(np.float32))
r15 = np.mean([len(set(a[1:16]) & set(b)) / 15 for a, b in zip(i[q], knn[:, :15])])
print('nnd graph recall@15 vs full gt', r15, 'done', time.time() - t0, flush=True)
dump(PREP / 'prep.json', {'n': N, 'cone_mean_norm': r(np.linalg.norm(mu)), 'pca_dims': 96, 'pca_explained': r(p.explained_variance_ratio_.sum()), 'pca96_recall15_vs_full': r(np.mean(rec)), 'nnd_recall15_vs_full': r(r15)})
