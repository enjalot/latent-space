"""Study 3 size balancing: split giants, merge dwarfs, report the tradeoff.

  python balance.py <labels-name> --max-ratio 2.5 --min-ratio 0.3 --out <new-name>

A cluster larger than max-ratio x median is split with spherical k-means into
ceil(size / (1.5 x median)) parts; a cluster smaller than min-ratio x median is dissolved and
its members go to the nearest remaining centroid. Writes labels + meta (method 'balanced').
"""
import argparse
import numpy as np
import faiss
from common import *


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('--max-ratio', type=float, default=2.5)
    ap.add_argument('--min-ratio', type=float, default=0.3)
    ap.add_argument('--part-ratio', type=float, default=1.5, help='a split giant is cut into ceil(size / (part-ratio x median)) parts')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    faiss.omp_set_num_threads(8)
    lab = np.load(WORK / 'labels' / f'{a.name}.i32.npy').astype(np.int64)
    z = load_z(128)
    sizes = np.bincount(lab)
    med = np.median(sizes)
    out = lab.copy()
    nxt = int(lab.max()) + 1
    splits = merges = 0
    for c in np.flatnonzero(sizes > a.max_ratio * med):
        m = np.flatnonzero(lab == c)
        parts = max(2, int(np.ceil(len(m) / (a.part_ratio * med))))
        km = faiss.Kmeans(128, parts, niter=25, spherical=True, seed=1, max_points_per_centroid=10 ** 9)
        km.train(z[m])
        _, sub = km.index.search(z[m], 1)
        sub = sub.reshape(-1)
        out[m[sub > 0]] = nxt + sub[sub > 0] - 1
        nxt += parts - 1
        splits += 1
    sizes2 = np.bincount(out, minlength=nxt)
    small = np.flatnonzero(sizes2 < a.min_ratio * med)
    if len(small):
        keep = np.setdiff1d(np.arange(nxt), small)
        cent = centroids_of(z, out, nxt)[keep]
        ix = faiss.IndexFlatIP(128)
        ix.add(cent)
        m = np.flatnonzero(np.isin(out, small))
        _, near = ix.search(z[m], 1)
        out[m] = keep[near.reshape(-1)]
        merges = len(small)
    out = relabel_by_size(out)
    np.save(WORK / 'labels' / f'{a.out}.i32.npy', out)
    dump(WORK / 'labels' / f'{a.out}.json', {'method': 'balanced', 'from': a.name, 'maxRatio': a.max_ratio, 'minRatio': a.min_ratio, 'partRatio': a.part_ratio,
                                              'giantsSplit': splits, 'dwarfsMerged': merges, 'k': int(out.max()) + 1, 'sizes': size_stats(out), 'name': a.out})


if __name__ == '__main__':
    main()
