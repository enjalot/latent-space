"""True-density stand-in cells for Wikipedia while the worlds track builds the real hierarchy.

48 random seed passages; for each, its 8,192 nearest passages among all 41,969,857 (cosine on mean-centred MiniLM
vectors, exact scan) stand in for one sub-container; k-means inside (k=64) gives cells of about 128 passages.
Sampling 2M random passages instead would give cells 21x too sparse and hide how often one article repeats in a cell.
Output exp/wiki-sample/: rows.i64.npy (48, 8192) global passage rows, cell.i16.npy (48, 8192), meta.json.
"""
import glob, json, sys, time
from pathlib import Path
import numpy as np, faiss
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
TS = textsettings.load()                       # (S is the seed count below)
faiss.omp_set_num_threads(4)
OUT = TS.pack / 'exp/wiki-sample'; OUT.mkdir(parents=True, exist_ok=True)
fs = sorted(glob.glob(f'{TS.wiki_embeddings}/*.npy')); mm = [np.load(f, mmap_mode='r') for f in fs]
sizes = np.array([m.shape[0] for m in mm]); base = np.r_[0, np.cumsum(sizes)]; N = int(base[-1]); print(N, mm[0].shape, mm[0].dtype, flush=True)
rng = np.random.default_rng(20261127); S, K, KC = 48, 8192, 64
def take(rows):
    out = np.empty((len(rows), mm[0].shape[1]), np.float32); sh = np.searchsorted(base, rows, side='right') - 1
    for s in np.unique(sh): m = sh == s; o = np.argsort(rows[m]); idx = np.flatnonzero(m)[o]; out[idx] = mm[s][rows[idx] - base[s]]
    return out
samp = take(np.sort(rng.choice(N, 200_000, replace=False))); mu = samp.mean(0); un = samp / np.linalg.norm(samp, axis=1, keepdims=True)
cone = float(np.linalg.norm(un.mean(0))); print('cone (norm of mean unit vector)', cone, flush=True)
seeds = np.sort(rng.choice(N, S, replace=False)); Q = take(seeds) - mu; Q /= np.linalg.norm(Q, axis=1, keepdims=True)
topv = np.full((S, K), -2, np.float32); topi = np.zeros((S, K), np.int64); t0 = time.time(); CH = 400_000
for s, m in enumerate(mm):
    for a in range(0, m.shape[0], CH):
        x = np.asarray(m[a:a + CH], np.float32) - mu; x /= np.linalg.norm(x, axis=1, keepdims=True); sim = (x @ Q.T).T  # S x n
        v = np.concatenate([topv, sim], 1); ids = np.concatenate([topi, np.broadcast_to(base[s] + a + np.arange(sim.shape[1]), sim.shape)], 1)
        p = np.argpartition(-v, K - 1, axis=1)[:, :K]; topv = np.take_along_axis(v, p, 1); topi = np.take_along_axis(ids, p, 1)
    print('shard', s, round(time.time() - t0), flush=True)
cell = np.zeros((S, K), np.int16)
for j in range(S):
    X = take(topi[j]) - mu; X /= np.linalg.norm(X, axis=1, keepdims=True)
    km = faiss.Kmeans(X.shape[1], KC, niter=20, seed=1, spherical=True, min_points_per_centroid=1); km.train(X); cell[j] = km.index.search(X, 1)[1][:, 0]
np.save(OUT / 'rows.i64.npy', topi); np.save(OUT / 'cell.i16.npy', cell)
(OUT / 'meta.json').write_text(json.dumps(dict(n=N, seeds=seeds.tolist(), k_per_seed=K, cells_per_seed=KC, cone_mean_unit_norm=cone, min_sim=topv.min(1).tolist(), seconds=round(time.time() - t0))))
print('done', time.time() - t0)
