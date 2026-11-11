"""Assign EVERY row of a full corpus to the centroids trained on its 2M sample (measured, not extrapolated).

  python full_assign.py monet-19m|monet-104m|openalex-24m

Streams the raw embeddings in chunks: f16 -> unit -> subtract the 2M sample's mean -> PCA-128 (the 2M
sample's model) -> unit -> nearest centroid (inner product) for every e-means k in work/<2m ds>/.
Records per-k cluster sizes at full N, wall + CPU seconds, and for OpenAlex purity vs field/subfield/topic
on all 24.26M works. Centroids are NOT retrained at full N: this measures the size distribution and label
purity of a sample-then-assign build, and the cost of the assignment pass.
Writes studies/cluster-article/full-assign-<name>.json.
"""
import sys
import time
import json
from cfg import *
import numpy as np
import faiss
from common import dump

name = sys.argv[1]
faiss.omp_set_num_threads(12)
CFG = {
    'monet-19m': ('monet-2m', ['/data2/monet/pool-20m/dino1536.f16.npy']),
    'monet-104m': ('monet-2m', ['/data2/monet/pool-20m/dino1536.f16.npy', '/data2/monet/pool-complement-88m/dino1536.f16.npy']),
    'openalex-24m': ('openalex-2m', ['/data/openalex-denseon/20261012T073823Z/candidate-pool/embeddings.f16.npy']),
}
base, files = CFG[name]
model = np.load(SCALE / base / 'pca128-model.npz')
mean = model['mean'].astype(np.float32); comps = np.ascontiguousarray(model['components'].astype(np.float32))
cents = {k: np.load(OUT_WORK / base / f'emeans_k{k}.centroids.f32.npy') for k in KS}
index = {}
for k, c in cents.items():
    index[k] = faiss.IndexFlatIP(128); index[k].add(c)
oa = name.startswith('openalex')
truth = {}
if oa:
    d = SCALE / 'openalex-24m'
    for t in ('field', 'subfield', 'topic'):
        truth[t] = np.load(next(d.glob(f'{t}.u*.npy')), mmap_mode='r')
counts = {k: np.zeros(k, np.int64) for k in KS}
ct = {k: {t: np.zeros((k, int(np.max(v)) + 1), np.int64) for t, v in truth.items()} for k in KS}
CH = 250_000
t0 = time.time(); c0 = time.process_time(); done = 0; t_assign = 0.0
for f in files:
    x = np.load(f, mmap_mode='r')
    for s in range(0, len(x), CH):
        a = np.asarray(x[s:s + CH], dtype=np.float32)
        a /= np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-12)
        p = (a - mean) @ comps.T
        p /= np.maximum(np.linalg.norm(p, axis=1, keepdims=True), 1e-12)
        ta = time.time()
        for k in KS:
            _, lab = index[k].search(p, 1)
            lab = lab[:, 0]
            counts[k] += np.bincount(lab, minlength=k)
            for t, v in truth.items():
                np.add.at(ct[k][t], (lab, np.asarray(v[done:done + len(a)], dtype=np.int64)), 1)
        t_assign += time.time() - ta
        done += len(a)
        if (s // CH) % 8 == 0:
            print(name, done, round(time.time() - t0), 's', flush=True)
wall = time.time() - t0; cpu = time.process_time() - c0
arms = []
for k in KS:
    lab_sizes = counts[k]                           # NOT relabelled: index i = centroid i of the 2M run (size-sorted at 2M)
    s = np.sort(lab_sizes)
    g = float((2 * np.arange(1, k + 1) - k - 1).dot(s) / (k * s.sum()))
    arm = {'k': k, 'sizeList': lab_sizes.tolist(), 'min': int(s[0]), 'median': int(np.median(s)), 'max': int(s[-1]),
           'gini': round(g, 4), 'maxOverMedian': round(float(s[-1] / np.median(s)), 2), 'empty': int((s == 0).sum())}
    if oa:
        arm['purity'] = {t: round(float(c.max(1).sum() / c.sum()), 4) for t, c in ct[k].items()}
        arm['majorityFieldShare'] = [round(float(c.max() / max(c.sum(), 1)), 4) for c in ct[k]['field']]
    arms.append(arm)
    print(arm['k'], arm['min'], arm['median'], arm['max'], arm['gini'], arm.get('purity'), flush=True)
dump(OUT_STUDY / f'full-assign-{name}.json', {
    'dataset': name, 'n': int(done), 'centroidsFrom': base, 'method': 'e-means centroids trained on the 2M sample, every row assigned to its nearest centroid',
    'wallSeconds': round(wall, 1), 'cpuSeconds': round(cpu, 1), 'assignSecondsAllK': round(t_assign, 1), 'ks': list(KS), 'threads': 12,
    'note': 'wall/CPU cover reading the raw embeddings, the PCA-128 projection and assignment to six centroid sets at once; machine shared with other jobs',
    'arms': arms})
