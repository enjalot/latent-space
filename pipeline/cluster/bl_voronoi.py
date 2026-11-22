"""British Library, map-aligned cut at one level (the hunt tiles plan's Voronoi cut, on BL).

  python bl_voronoi.py [--k 150] [--seed 1]   ->  work/labels/voronoi_k<k>_s<seed>.{i32.npy,json}

Clusters are regions of the existing 3D map: k-means on every image's map position, then a map-aware balance (a region
under 0.3 x the mean size joins the region whose centre is nearest; a region over 2.5 x the mean is split in two by
k-means on position, repeatedly). Scored like every other BL labelling (true 15 neighbours kept, sizes), plus how the
images of a cluster sit on the map (share within one cluster spacing of its centre; home: own centre is the nearest).
"""
import argparse, json, time
import numpy as np, faiss
from common import WORK, load_coords, load_eval, neighbour_preservation, size_stats, relabel_by_size, dump

ap = argparse.ArgumentParser(); ap.add_argument('--k', type=int, default=150); ap.add_argument('--seed', type=int, default=1); a = ap.parse_args()
P = np.ascontiguousarray(load_coords(), np.float32); n = len(P); t0 = time.time()


def km(X, k, seed, niter=25, nredo=2):
    m = faiss.Kmeans(3, k, niter=niter, nredo=nredo, seed=seed, verbose=False, min_points_per_centroid=1, max_points_per_centroid=10 ** 9); m.train(X)
    return m.index.search(X, 1)[1][:, 0].astype(np.int64), m.centroids


lab, _ = km(P, a.k, a.seed); raw = int(lab.max()) + 1; mean = n / raw; split = merged = 0
while True:                                          # giants first, so their halves can take part in the merge
    cnt = np.bincount(lab); g = int(cnt.argmax())
    if cnt[g] <= 2.5 * mean: break
    idx = np.flatnonzero(lab == g); two, _ = km(P[idx], 2, a.seed, 15, 1); lab[idx[two == 1]] = lab.max() + 1; split += 1
while True:
    cnt = np.bincount(lab); live = np.flatnonzero(cnt > 0); d = live[cnt[live].argmin()]
    if cnt[d] >= 0.3 * mean: break
    cen = np.array([P[lab == c].mean(0) for c in live]); me = cen[live == d][0]; dist = np.linalg.norm(cen - me, axis=1); dist[live == d] = np.inf
    lab[lab == d] = live[dist.argmin()]; merged += 1
lab = relabel_by_size(lab.astype(np.int32)); k = int(lab.max()) + 1

rows, knn_full, _ = load_eval()
cen = np.array([P[lab == c].mean(0) for c in range(k)]); nn = np.sort(np.linalg.norm(cen[:, None] - cen[None], axis=2), 1)[:, 1]; spacing = float(np.median(nn))
dist = np.linalg.norm(P - cen[lab], axis=1); idx = faiss.IndexFlatL2(3); idx.add(cen.astype(np.float32)); home = float((idx.search(P, 1)[1][:, 0] == lab).mean())
rec = dict(arm='voronoi', seed=a.seed, target=a.k, k=k, rawK=raw, balance=dict(giantsSplit=split, dwarfsMerged=merged), totalSeconds=round(time.time() - t0, 1),
           nbrPreservation=round(float(neighbour_preservation(lab, rows, knn_full)[0]), 4), sizes=size_stats(lab),
           map=dict(spacing=round(spacing, 4), withinOneSpacing=round(float((dist <= spacing).mean()), 4), home=round(home, 4)))
name = f'voronoi_k{a.k}_s{a.seed}'; np.save(WORK / 'labels' / f'{name}.i32.npy', lab); dump(WORK / 'labels' / f'{name}.json', rec); print(name, json.dumps(rec))
# the same map measures for the labelling it replaces, for comparison
old = np.load(WORK / 'labels' / 'cleiden_f65536_k150_s1.i32.npy'); ko = int(old.max()) + 1; co = np.array([P[old == c].mean(0) for c in range(ko)])
so = float(np.median(np.sort(np.linalg.norm(co[:, None] - co[None], axis=2), 1)[:, 1])); io = faiss.IndexFlatL2(3); io.add(co.astype(np.float32))
print('cleiden65k for comparison', json.dumps(dict(k=ko, nbr=round(float(neighbour_preservation(old, rows, knn_full)[0]), 4), withinOneSpacing=round(float((np.linalg.norm(P - co[old], axis=1) <= so).mean()), 4), home=round(float((io.search(P, 1)[1][:, 0] == old).mean()), 4))))
