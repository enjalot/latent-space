"""Study 3 legibility: per-cluster contact sheets + zero-shot label suggestions.

  python sheets.py <labels-name> [--all-strategies N] [--cell 72]

Strategies (16 thumbnails each):
  density  16 k-means modes of the cluster, the member nearest each mode, biggest mode first
           (the render study's winner; this is what the world bundle shows)
  diverse  medoid first, then farthest-point sampling (cosine, z128) over the cluster's
           core (the 75% of members nearest the centroid, <=4000 candidates)
  nearest  16 nearest the centroid
  random   16 uniform random members
Writes FIG/sheets/<name>/<c>-<strategy>.webp (4x4) and studies/cluster/sheets-<name>.json
(rows per strategy, coverage per strategy, zero-shot labels, per-cluster stats).
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse
import numpy as np
from common import *


def fps(zc, start, n):
    pick = [start]
    d = 1 - zc @ zc[start]
    for _ in range(n - 1):
        j = int(np.argmax(d))
        pick.append(j)
        d = np.minimum(d, 1 - zc @ zc[j])
    return pick


def density_pick(z, members, n, seed=1):
    """k-means modes: split the cluster into n sub-clusters (spherical k-means, z128), show the member nearest
    each sub-centroid, biggest mode first. The render study found this covers the inside best."""
    import faiss
    if len(members) <= n:
        return members
    faiss.omp_set_num_threads(2)
    sub = members if len(members) <= 20000 else members[np.random.default_rng(seed).choice(len(members), 20000, replace=False)]
    km = faiss.Kmeans(z.shape[1], n, niter=15, spherical=True, seed=seed, verbose=False, min_points_per_centroid=1)
    km.train(np.ascontiguousarray(z[sub]))
    sims, lab = km.index.search(np.ascontiguousarray(z[sub]), 1)
    lab, sims = lab.reshape(-1), sims.reshape(-1)
    sizes = np.bincount(lab, minlength=n)
    out = []
    for m in np.argsort(-sizes):
        idx = np.flatnonzero(lab == m)
        if len(idx):
            out.append(sub[idx[np.argmax(sims[idx])]])
    return np.array(out)


def coverage(z, members, rows, rng):
    """Mean over members of the best cosine to any shown image (how well the shown set stands for the inside)."""
    m = members if len(members) <= 4000 else members[rng.choice(len(members), 4000, replace=False)]
    return float((z[m] @ z[rows].T).max(1).mean())


def pick_rows(z, members, cent, rng, n=16):
    sims = z[members] @ cent
    order = np.argsort(-sims)
    nearest = members[order[:n]]
    core = order[:max(n, int(len(order) * 0.75))]
    if len(core) > 4000:
        core = np.concatenate([core[:1], rng.choice(core[1:], 3999, replace=False)])
    zc = z[members[core]]
    diverse = members[core[fps(zc, 0, min(n, len(core)))]]
    random = members[rng.choice(len(members), min(n, len(members)), replace=False)]
    return {'density': density_pick(z, members, n), 'diverse': diverse, 'nearest': nearest, 'random': random}


def zero_shot(labels, k):
    """Top text phrases per cluster: cluster-mean of centred vectors . text, minus the across-cluster mean."""
    v = np.load(WORK / 'vocab.npz')
    text, vocab = v['text'], v['vocab']
    xc = load_full()
    sums = np.zeros((k, 1152), np.float64)
    for s in range(0, N, 65536):
        lab = labels[s:s + 65536]
        m = lab >= 0
        np.add.at(sums, lab[m], np.asarray(xc[s:s + 65536], dtype=np.float32)[m])
    c = unit(sums)
    sims = c @ text.T.astype(np.float64)
    rel = sims - sims.mean(0, keepdims=True)
    rel = rel / rel.std(0, keepdims=True)
    out = []
    for i in range(k):
        o = np.argsort(-rel[i])[:3]
        out.append([{'text': str(vocab[j]), 'z': round(float(rel[i, j]), 2)} for j in o])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('--all-strategies', type=int, default=16, help='clusters (spread over sizes) that get all three sheets')
    ap.add_argument('--cell', type=int, default=72)
    ap.add_argument('--no-labels', action='store_true')
    a = ap.parse_args()
    labels = np.load(WORK / 'labels' / f'{a.name}.i32.npy')
    z = load_z(128)
    k = int(labels.max()) + 1
    cent = centroids_of(z, labels, k)
    _, per = cohesion(z, labels, cent)
    rows_e, knn_full, _ = load_eval()
    same = labels[knn_full] == labels[rows_e][:, None]
    rng = np.random.default_rng(SEED)
    out_dir = FIG / 'sheets' / a.name
    out_dir.mkdir(parents=True, exist_ok=True)
    th = Thumbs()
    spread = set(np.unique(np.linspace(0, k - 1, min(k, a.all_strategies)).astype(int)).tolist())
    zs = None if a.no_labels else zero_shot(labels, k)
    clusters = []
    order = np.argsort(labels, kind='stable')
    bounds = np.searchsorted(labels[order], np.arange(k + 1))
    for c in range(k):
        members = order[bounds[c]:bounds[c + 1]]
        picks = pick_rows(z, members, cent[c], rng)
        for strat, rows in picks.items():
            if strat in ('diverse', 'density') or c in spread:
                sheet(th, rows, 4, a.cell).save(out_dir / f'{c}-{strat}.webp', 'WEBP', quality=78)
        q = labels[rows_e] == c

        def pairwise(rows):
            s = z[rows] @ z[rows].T
            return round(float(s[np.triu_indices(len(rows), 1)].mean()), 3) if len(rows) > 1 else 1.0
        clusters.append({'id': c, 'count': int(len(members)), 'cohesion': round(float(per[c]), 4),
                         'nbrPreservation': round(float(same[q].mean()), 4) if q.any() else None,
                         'pairCosRandom16': pairwise(picks['random']), 'pairCosDiverse16': pairwise(picks['diverse']),
                         'coverage': {s_: round(coverage(z, members, r_, rng), 4) for s_, r_ in picks.items()},
                         'rows': {s: [int(r) for r in rows] for s, rows in picks.items()},
                         'allStrategies': c in spread, 'zeroShot': zs[c] if zs else None})
        if c % 25 == 0:
            print('sheet', c, '/', k, flush=True)
    dump(STUDY / f'sheets-{a.name}.json', {'labels': a.name, 'k': k, 'cell': a.cell,
                                            'imageBase': f'{CFG.lan_data}/cluster/figures/sheets/{a.name}/', 'clusters': clusters})


if __name__ == '__main__':
    main()
