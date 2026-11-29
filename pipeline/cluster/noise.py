"""Study 2: what to do with EVoC's noise points.

  python noise.py <evoc-layer-name>

Handlings compared on the same layer:
  keep            noise stays noise (the "wilderness")
  nearest         every noise point -> nearest cluster centroid (cosine, z128)
  knn-vote        label propagation over the 15-NN graph (majority of labelled neighbours,
                  repeated until nothing changes); unreachable points stay noise
  confident       assign only when (a) the point is at least as close to the centroid as that
                  cluster's 25th-percentile member AND (b) >= half of its 15-NN that carry a label
                  carry that same label; everything else stays wilderness
  motes           'confident', then the leftover is cut into stray groups (e-means, ~--mote-size
                  images each, at most --max-motes) that live between the clusters and can still be opened
Writes studies/cluster/noise-<name>.json, labels for each handling, and contact sheets.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse
import numpy as np
from common import *


def propagate(labels, knn, sim, rounds=30):
    lab = labels.copy()
    k = int(lab.max()) + 1
    for r in range(rounds):
        todo = np.flatnonzero(lab < 0)
        if len(todo) == 0:
            break
        nb = lab[knn[todo]]                                  # m x 15
        w = np.where(nb >= 0, np.maximum(sim[todo], 1e-3), 0.0)
        has = (nb >= 0).any(1)
        new = np.full(len(todo), -1, np.int64)
        idx = np.flatnonzero(has)
        # weighted vote per row
        for s in range(0, len(idx), 200000):
            ii = idx[s:s + 200000]
            votes = np.zeros((len(ii), k), np.float32)
            rr = np.repeat(np.arange(len(ii)), nb.shape[1])
            cc = nb[ii].reshape(-1)
            ww = w[ii].reshape(-1)
            ok = cc >= 0
            np.add.at(votes, (rr[ok], cc[ok]), ww[ok])
            new[ii] = votes.argmax(1)
        if (new >= 0).sum() == 0:
            break
        lab[todo[new >= 0]] = new[new >= 0]
        print('  propagate round', r, 'assigned', int((new >= 0).sum()), 'left', int((lab < 0).sum()), flush=True)
    return lab


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('--mote-size', type=int, default=1500)
    ap.add_argument('--max-motes', type=int, default=200)
    a = ap.parse_args()
    L = np.load(WORK / 'labels' / f'{a.name}.i32.npy').astype(np.int64)
    z = load_z(128)
    knn = np.load(WORK / 'knn15.i32.npy')
    sim = np.load(WORK / 'knn15.sim.f32.npy')
    rows_e, knn_full, _ = load_eval()
    th = Thumbs()
    rng = np.random.default_rng(SEED)
    k = int(L.max()) + 1
    noise = L < 0
    cent = centroids_of(z, L, k)
    member_sim = np.einsum('ij,ij->i', z[~noise], cent[L[~noise]])
    p25 = np.array([np.percentile(member_sim[L[~noise] == c], 25) for c in range(k)])

    # nearest centroid for every point
    import faiss
    faiss.omp_set_num_threads(12)
    ix = faiss.IndexFlatIP(128)
    ix.add(cent)
    csim, cidx = ix.search(z, 2)
    near = L.copy()
    near[noise] = cidx[noise, 0]

    vote = propagate(L, knn, sim)
    # one-round vote share for the confidence rule
    nb = L[knn]
    labelled = (nb >= 0).sum(1)
    agree = (nb == cidx[:, :1]).sum(1)
    conf_mask = noise & (csim[:, 0] >= p25[cidx[:, 0]]) & (labelled > 0) & (agree * 2 >= np.maximum(labelled, 1)) & (labelled >= 3)
    conf = L.copy()
    conf[conf_mask] = cidx[conf_mask, 0]

    # motes: e-means over the leftover wilderness
    left = np.flatnonzero(conf < 0)
    from faiss.contrib.e_means import NumpyEmeans
    n_motes = int(np.clip(round(len(left) / a.mote_size), 2, a.max_motes))
    em = NumpyEmeans(128, n_motes, nepochs=3, spherical=True, seed=1)
    mcent, _ = em.train(np.ascontiguousarray(z[left]))
    _, mlab = em.assign(np.ascontiguousarray(z[left]))
    mlab = np.asarray(mlab).reshape(-1)
    motes = conf.copy()
    motes[left] = k + mlab
    mote_sizes = np.bincount(mlab, minlength=n_motes)
    mote_coh = np.einsum('ij,ij->i', z[left], unit(np.asarray(mcent))[mlab])

    handlings = {'keep': L, 'nearest': near, 'knn-vote': vote, 'confident': conf, 'motes': motes}
    base_np = neighbour_preservation(L, rows_e, knn_full)
    orig = ~noise
    results = []
    for hname, lab in handlings.items():
        np.save(WORK / 'labels' / f'{a.name}__{hname}.i32.npy', lab.astype(np.int32))
        moved = noise & (lab >= 0) & (lab < k)
        kk = int(lab.max()) + 1
        c2 = centroids_of(z, lab, kk)
        # cohesion of the k original clusters before / after receiving points (own, re-fit centroid)
        m_after = (lab >= 0) & (lab < k)
        coh_after = float(np.einsum('ij,ij->i', z[m_after], c2[lab[m_after]]).mean())
        coh_moved = float(np.einsum('ij,ij->i', z[moved], c2[lab[moved]]).mean()) if moved.any() else None
        # purity proxy: share of a query's exact 15-NN carrying the query's label
        np_all, np_assigned = neighbour_preservation(lab, rows_e, knn_full)
        # same measure restricted to queries that were original members (does receiving noise dilute them?)
        qo = orig[rows_e]
        dil = float((lab[knn_full[qo]] == lab[rows_e[qo]][:, None]).mean())
        ss = size_stats(np.where(lab < k, lab, -1).astype(np.int64)) if hname != 'keep' else size_stats(L)
        results.append({'handling': hname, 'pointsMoved': int(moved.sum()), 'movedShareOfNoise': round(float(moved.sum() / noise.sum()), 4),
                        'leftoverNoise': int((lab < 0).sum()) if hname != 'motes' else int(len(left)),
                        'leftoverShare': round(float(((lab < 0) | (lab >= k)).mean()), 4),
                        'cohesionClusters': round(coh_after, 4), 'cohesionMovedPoints': None if coh_moved is None else round(coh_moved, 4),
                        'nbrPreservationAll': round(np_all, 4), 'nbrPreservationAssigned': round(np_assigned, 4),
                        'nbrPreservationOriginalMembers': round(dil, 4), 'clusterSizes': ss})
        print(results[-1], flush=True)

    # what is the noise?  density, distance to a centroid, subset mix
    dens = sim.mean(1)
    subset = np.asarray(th.points['subset'])
    desc = {
        'noiseShare': round(float(noise.mean()), 4), 'k': k,
        'meanKnnSim': {'noise': round(float(dens[noise].mean()), 4), 'assigned': round(float(dens[~noise].mean()), 4)},
        'knnSimQuantiles': {'q': [5, 25, 50, 75, 95],
                            'noise': np.round(np.percentile(dens[noise], [5, 25, 50, 75, 95]), 4).tolist(),
                            'assigned': np.round(np.percentile(dens[~noise], [5, 25, 50, 75, 95]), 4).tolist()},
        'simToNearestCentroid': {'noise': round(float(csim[noise, 0].mean()), 4), 'assigned': round(float(csim[~noise, 0].mean()), 4)},
        'centroidMargin': {'noise': round(float((csim[noise, 0] - csim[noise, 1]).mean()), 4),
                           'assigned': round(float((csim[~noise, 0] - csim[~noise, 1]).mean()), 4)},
        'noiseWithNoLabelledNeighbour': round(float((labelled[noise] == 0).mean()), 4),
        'noiseWithMajorityLabelledNeighbours': round(float((labelled[noise] >= 8).mean()), 4),
        'nearestVsVoteAgreement': round(float((near[noise] == vote[noise])[vote[noise] >= 0].mean()), 4),
        'subsetMix': {s: {'noise': round(float((subset[noise] == i).mean()), 4), 'assigned': round(float((subset[~noise] == i).mean()), 4)}
                      for i, s in enumerate(SUBSETS)},
        'densityHistogram': {'edges': np.round(np.linspace(0.3, 1.0, 36), 3).tolist(),
                             'noise': np.histogram(dens[noise], np.linspace(0.3, 1.0, 36))[0].tolist(),
                             'assigned': np.histogram(dens[~noise], np.linspace(0.3, 1.0, 36))[0].tolist()},
        'motes': {'count': int(n_motes), 'sizeMedian': int(np.median(mote_sizes)), 'sizeMin': int(mote_sizes.min()), 'sizeMax': int(mote_sizes.max()),
                  'cohesion': round(float(mote_coh.mean()), 4), 'clusterCohesionForReference': round(float(member_sim.mean()), 4)},
    }

    # contact sheets
    out = FIG / 'noise' / a.name
    out.mkdir(parents=True, exist_ok=True)
    nidx = np.flatnonzero(noise)
    aidx = np.flatnonzero(~noise)
    lidx = left
    order = nidx[np.argsort(dens[nidx])]
    picks = {
        'noise-random': rng.choice(nidx, 96, replace=False),
        'assigned-random': rng.choice(aidx, 96, replace=False),
        'noise-sparsest': order[rng.choice(int(len(order) * 0.02), 96, replace=False)],
        'noise-densest': order[-int(len(order) * 0.02):][rng.choice(int(len(order) * 0.02), 96, replace=False)],
        'noise-rescued-confident': rng.choice(np.flatnonzero(conf_mask), 96, replace=False),
        'wilderness-leftover': rng.choice(lidx, 96, replace=False),
    }
    for nm, rows in picks.items():
        sheet(th, rows, 16, 72).save(out / f'{nm}.webp', 'WEBP', quality=78)
    # a few motes: 6 spread over cohesion rank
    mc = np.array([mote_coh[mlab == m].mean() if mote_sizes[m] else 0 for m in range(n_motes)])
    mo = np.argsort(-mc)
    mote_pick = mo[np.unique(np.linspace(0, n_motes - 1, 8).astype(int))]
    mote_info = []
    for m in mote_pick:
        rows = left[mlab == m]
        rows = rows[np.argsort(-mote_coh[mlab == m])][np.unique(np.linspace(0, len(rows) - 1, min(32, len(rows))).astype(int))]
        sheet(th, rows, 16, 72).save(out / f'mote-{m}.webp', 'WEBP', quality=78)
        mote_info.append({'id': int(m), 'count': int(mote_sizes[m]), 'cohesion': round(float(mc[m]), 3)})
    desc['moteSheets'] = mote_info
    dump(STUDY / f'noise-{a.name}.json', {'labels': a.name, 'n': N, 'describe': desc, 'handlings': results,
                                           'imageBase': f'{CFG.lan_data}/cluster/figures/noise/{a.name}/', 'sheets': list(picks)})


if __name__ == '__main__':
    main()
