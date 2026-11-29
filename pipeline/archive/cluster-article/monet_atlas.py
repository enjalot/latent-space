"""One thumbnail atlas for the MONET-2M e-means k=150 top level (the BL world's top-atlas, at scale).

  python monet_atlas.py

Per cluster: 16 k-means modes of its members in PCA-128 (the study's "density" policy), the member
nearest each mode, biggest mode first -> a 4x4 cell of 48 px thumbnails. Cells laid out 13 per row.
Writes <article>/public/data/world/monet-top-atlas.webp and studies/cluster-article/monet-atlas.json.
"""
import io
from cfg import *
import numpy as np
import faiss
from PIL import Image
from common import cover, dump

faiss.omp_set_num_threads(8)
src = SCALE / 'monet-2m'
lab = np.load(OUT_WORK / 'monet-2m' / 'emeans_k150.i32.npy')
z = np.ascontiguousarray(np.load(src / 'pca128.f16.npy', mmap_mode='r'), dtype=np.float32)
sh = np.load(src / 'thumb_shard.u16.npy'); lr = np.load(src / 'thumb_local_row.u16.npy')
D = '/data2/monet/pool-20m-thumbs256/shards/'


def thumb(i):
    o = np.fromfile(f'{D}{int(sh[i]):04d}.offsets.u64', dtype='<u8', count=2, offset=int(lr[i]) * 8)
    with open(f'{D}{int(sh[i]):04d}.blob', 'rb') as f:
        f.seek(int(o[0])); b = f.read(int(o[1] - o[0]))
    return cover(Image.open(io.BytesIO(b)).convert('RGB'), 48) if b else None


K, COLS, CELL = 150, 13, 192
atlas = Image.new('RGB', (COLS * CELL, ((K + COLS - 1) // COLS) * CELL), '#14171f')
rng = np.random.default_rng(1)
reps = []
for c in range(K):
    idx = np.flatnonzero(lab == c)
    sub = idx if len(idx) <= 20000 else rng.choice(idx, 20000, replace=False)
    km = faiss.Kmeans(128, 16, niter=10, seed=1, spherical=True, verbose=False)
    km.train(z[sub])
    _, a = km.index.search(z[sub], 1)
    order = np.argsort(-np.bincount(a[:, 0], minlength=16))
    ix = faiss.IndexFlatIP(128); ix.add(z[sub])
    _, near = ix.search(km.centroids, 4)
    rows = []
    for j, mode in enumerate(order):
        for cand in near[mode]:
            im = thumb(int(sub[cand]))
            if im is not None:
                atlas.paste(im, ((c % COLS) * CELL + (j % 4) * 48, (c // COLS) * CELL + (j // 4) * 48))
                rows.append(int(sub[cand]))
                break
    reps.append(rows)
    if c % 25 == 0:
        print(c, flush=True)
out = Path('/data2/hunt-lab/cluster-article/hunt-cluster/public/data/world/monet-top-atlas.webp')
atlas.save(out, quality=78)
dump(OUT_STUDY / 'monet-atlas.json', {'file': 'world/monet-top-atlas.webp', 'labels': 'monet-2m emeans_k150 (ids sorted by size)', 'cellPx': CELL, 'cols': COLS, 'tilesPerCell': 4, 'k': K, 'reps': reps})
print(out.stat().st_size)
