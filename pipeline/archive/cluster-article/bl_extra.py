"""BL 1.08M: finer k steps for e-means and what each k looks like as a placed world.

  python bl_extra.py

For k in 50/75/100/125/150/175/200/250/300 (e-means, 2 epochs, spherical, PCA-128):
 - labels from the cluster study where they exist (k = 50/100/150/200/300, seeds 1-3), fitted here otherwise
 - sizes, Gini, cohesion, neighbour preservation (exact 15-NN in full 1,152-d, the study's 20K queries)
 - seed stability: mean pairwise ARI over seeds 1-3 on a 300K sample (the study's protocol)
 - placement: the study's centroid-umap + relaxation (functions imported from pipeline/cluster/layout.py),
   spheres with volume ~ count at fill 0.08; overlap, adjacency and ray-cast sightlines (80 views);
   the same for spheres at member means in the existing BL map (umap-mean)
Writes studies/cluster-article/bl-k-sweep.json; new labels under work/bl/.
"""
import time
from cfg import *
import numpy as np
from common import *
from methods import run_emeans
from layout import normalise, radii_for, relax, inside, sightlines, nbr_agreement
from sklearn.metrics import adjusted_rand_score
import umap

out = OUT_WORK / 'bl'
out.mkdir(parents=True, exist_ok=True)
z = load_z(128)
coords = load_coords().astype(np.float64)
rows, knn_full, _ = load_eval()
rng = np.random.default_rng(SEED)
sub = rng.choice(N, 300000, replace=False)
KS9 = (50, 75, 100, 125, 150, 175, 200, 250, 300)
res = []
for k in KS9:
    labs, secs = [], None
    for seed in (1, 2, 3):
        p = CLUSTER_WORK / 'labels' / f'emeans_k{k}_e2_s{seed}.i32.npy'
        mine = out / f'emeans_k{k}_e2_s{seed}.i32.npy'
        if p.exists():
            lab = np.load(p)
        elif mine.exists():
            lab = np.load(mine)
        else:
            _, _, lab, meta = run_emeans(z, k, seed, 2, 12)
            lab = relabel_by_size(np.asarray(lab))
            np.save(mine, lab)
            if seed == 1:
                secs = meta['trainSeconds']
        labs.append(lab)
    lab = labs[0]
    cent = centroids_of(z, lab, k).astype(np.float64)
    counts = np.bincount(lab, minlength=k).astype(np.float64)
    coh, _ = cohesion(z, lab, cent.astype(np.float32))
    npres, _ = neighbour_preservation(lab, rows, knn_full)
    ari = float(np.mean([adjusted_rand_score(labs[i][sub], labs[j][sub]) for i, j in ((0, 1), (0, 2), (1, 2))]))
    row = {'k': k, 'sizes': size_stats(lab), 'sizeList': counts.astype(int).tolist(), 'cohesion': round(coh, 4),
           'nbrPreservation': round(npres, 4), 'seedAri': round(ari, 4), 'fittedHere': secs is not None, 'trainSeconds': secs, 'layouts': {}}
    mean_pos = np.stack([coords[lab == c].mean(0) for c in range(k)])
    base, _ = normalise(mean_pos)
    um = umap.UMAP(n_components=3, n_neighbors=min(15, k - 1), min_dist=0.3, metric='cosine', random_state=7).fit_transform(cent)
    um, _ = normalise(um.astype(np.float64))
    for lname, p0, do_relax in (('umap-mean', base, False), ('centroid-umap', um, True)):
        r = radii_for(counts, p0, 0.08)
        pos = relax(p0, r) if do_relax else p0
        pos, sc = normalise(pos, r)
        r = r * sc
        agree, rho, top1, _ = nbr_agreement(cent, pos, r)
        pts = np.random.default_rng(SEED).uniform(-1, 1, (200000, 3))
        cnt, pair = inside(pts, pos, 'sphere', r)
        filled = float((cnt >= 1).mean()); over = float((cnt >= 2).mean())
        sl = sightlines(pos, r, None, None, 'sphere', np.random.default_rng(SEED), views=80, rays=2500)
        row['layouts'][lname] = {'pos': np.round(pos, 4).tolist(), 'radius': np.round(r, 4).tolist(),
                                 'overlapShareOfFilled': round(over / max(filled, 1e-9), 4), 'overlappingPairs': int((pair > 0).sum() // 2),
                                 'nbrAgreement5': round(agree, 3), 'nearestNbrAdjacent': round(top1, 3), 'sightlines': sl}
    res.append(row)
    print(k, row['sizes'], row['nbrPreservation'], row['seedAri'], {l: (v['overlapShareOfFilled'], v['nearestNbrAdjacent'], v['sightlines']) for l, v in row['layouts'].items()}, flush=True)
    dump(OUT_STUDY / 'bl-k-sweep.json', {'dataset': 'bl-siglip2-1m', 'n': N, 'method': 'e-means, 2 epochs, spherical, PCA-128', 'fill': 0.08,
                                         'note': 'k = 75/125/175/250 fitted for the article; the rest reuse the cluster study labels. Sightlines: ray casts against spheres from 80 viewpoints (40 outside, 40 inside), as in studies/cluster.',
                                         'rows': res})
