"""Study 1: fresh 3D UMAPs of BL tuned for coarse blocks.
Input: PCA96 of mean-centred+renormalised SigLIP2 and the shared NN-descent graph (prep.py).
Usage: python fit_top_umap.py name:n_neighbors:min_dist:spread [...]
Writes /data2/hunt-lab/grid/layouts/<name>.f32.npy (+ .json)."""
import os, sys, time
os.environ.setdefault('NUMBA_NUM_THREADS', '12'); os.environ.setdefault('OMP_NUM_THREADS', '12')
import numpy as np, umap
from common import *

Z = np.asarray(pca()); idx = np.load(PREP / 'knn30_idx.npy'); dist = np.load(PREP / 'knn30_dist.npy')
for spec in sys.argv[1:]:
    name, nn, md, sp = spec.split(':'); nn = int(nn); md = float(md); sp = float(sp)
    if (LAYOUTS / f'{name}.f32.npy').exists(): continue
    t = time.time()
    m = umap.UMAP(n_components=3, n_neighbors=nn, min_dist=md, spread=sp, metric='cosine', random_state=42, n_jobs=12,
                  precomputed_knn=(idx[:, :nn], dist[:, :nn]), verbose=True)
    Y = m.fit_transform(Z).astype(np.float32)
    np.save(LAYOUTS / f'{name}.f32.npy', Y)
    dump(LAYOUTS / f'{name}.json', {'name': name, 'n_neighbors': nn, 'min_dist': md, 'spread': sp, 'metric': 'cosine', 'input': 'prep/bl_pca96.f32.npy (centred, renormed, PCA96)', 'seed': 42, 'wall_s': r(time.time() - t, 1), 'umap': umap.__version__})
    print(name, 'done', time.time() - t, flush=True)
