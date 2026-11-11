"""Study 1+3 metrics for every label file -> studies/cluster/methods.json.

Per arm: size distribution, Gini, cohesion (mean cosine to own centroid in z128),
neighbour preservation (share of exact full-space 15-NN with the same label, 20K queries),
layout coherence (share of 3D-layout 8-NN with same label, 20K queries),
and seed stability (ARI / AMI across seeds of the same config).
"""
import re
import sys
import itertools
import numpy as np
from sklearn.metrics import adjusted_rand_score, adjusted_mutual_info_score
from common import *

LAB_DIR = WORK / 'labels'
z = load_z(128)
rows, knn_full, _ = load_eval()
coords = load_coords()

# 3D-layout neighbours of the eval rows (exact, 8-NN) for layout coherence
import faiss
faiss.omp_set_num_threads(12)
ix = faiss.IndexFlatL2(3)
ix.add(coords)
_, knn3d = ix.search(coords[rows], 9)
knn3d = knn3d[:, 1:]

arms = []
names = sorted(p.name[:-len('.i32.npy')] for p in LAB_DIR.glob('*.i32.npy') if not p.name.startswith('micro'))
only = sys.argv[1] if len(sys.argv) > 1 else None
labels = {}
for name in names:
    if only and not re.search(only, name):
        continue
    lab = np.load(LAB_DIR / f'{name}.i32.npy')
    mp = LAB_DIR / f'{name}.json'
    meta = json.loads(mp.read_text()) if mp.exists() else {'method': name.split('_')[0] + '+' + name.split('__')[-1], 'sizes': {}}
    labels[name] = lab
    k = int(lab.max()) + 1
    cent = centroids_of(z, lab, k)
    coh, per = cohesion(z, lab, cent)
    np_all, np_assigned = neighbour_preservation(lab, rows, knn_full)
    l3_all, l3_assigned = neighbour_preservation(lab, rows, knn3d)
    sizes = np.bincount(lab[lab >= 0], minlength=k)
    pos = None
    if k <= 400:
        m = lab >= 0
        pos = np.stack([np.bincount(lab[m], weights=coords[m, j], minlength=k) for j in range(3)], 1) / np.maximum(sizes, 1)[:, None]
        pos = np.round(pos, 3).tolist()
    arm = {'name': name, 'method': meta.get('method'), 'k': k, 'seed': meta.get('seed'),
           'sizes': meta['sizes'] | size_stats(lab), 'sizeList': sizes.tolist() if k <= 400 else np.sort(sizes)[::-1][:400].tolist(), 'pos': pos,
           'cohesion': round(coh, 4), 'cohesionP10': round(float(np.percentile(per, 10)), 4),
           'nbrPreservation': round(np_all, 4), 'nbrPreservationAssigned': round(np_assigned, 4),
           'layoutCoherence': round(l3_all, 4), 'layoutCoherenceAssigned': round(l3_assigned, 4),
           'seconds': meta.get('trainSeconds', meta.get('fitSeconds')),
           'meta': {k_: v for k_, v in meta.items() if k_ not in ('sizes', 'name')}}
    arms.append(arm)
    print(name, k, arm['sizes']['gini'], arm['sizes']['min'], arm['sizes']['median'], arm['sizes']['max'],
          'noise', arm['sizes']['noiseShare'], 'coh', arm['cohesion'], 'np', arm['nbrPreservation'], arm['nbrPreservationAssigned'],
          'l3', arm['layoutCoherence'], 't', arm['seconds'], flush=True)

# seed stability: group by name with the seed stripped
groups = {}
for name in labels:
    groups.setdefault(re.sub(r'_s\d+', '', name), []).append(name)
stability = []
rng = np.random.default_rng(SEED)
sub = rng.choice(N, 300000, replace=False)
for key, members in groups.items():
    if len(members) < 2:
        continue
    aris, amis, cover = [], [], []
    for a, b in itertools.combinations(sorted(members), 2):
        la, lb = labels[a][sub], labels[b][sub]
        both = (la >= 0) & (lb >= 0)
        aris.append(adjusted_rand_score(la[both], lb[both]))
        amis.append(adjusted_mutual_info_score(la[both], lb[both]))
        cover.append(float(both.mean()))
    stability.append({'config': key, 'seeds': len(members), 'ari': round(float(np.mean(aris)), 4), 'ariMin': round(float(np.min(aris)), 4),
                      'ami': round(float(np.mean(amis)), 4), 'jointCoverage': round(float(np.mean(cover)), 4), 'n': len(sub)})
    print('stability', stability[-1], flush=True)

out = STUDY / ('methods.json' if not only else f'methods-{re.sub(r"[^a-z0-9]+", "-", only.lower())}.json')
dump(out, {'dataset': 'bl-siglip2-1m', 'n': N, 'input': 'unit(unit(raw)-mean) -> PCA128 -> unit', 'evalQueries': len(rows),
           'prep': json.loads((WORK / 'prep.json').read_text()), 'arms': arms, 'stability': stability})
