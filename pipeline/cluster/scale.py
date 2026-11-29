"""Study 6: scale preview on the scale agent's 2M substrates (MONET DINO, OpenAlex).

  python scale.py monet-2m|openalex-2m [--evoc]

Input: <scale>/<ds>/pca128.f16.npy (already L2 -> centre -> PCA128 -> L2).
Runs e-means (2 epochs) and Lloyd (25 it.) at k = 50/150/300, the two-level arm, optional EVoC,
with wall + CPU seconds; neighbour preservation (exact 15-NN in the PCA-128 space, 20K queries);
OpenAlex: purity / AMI against field (27) / subfield (246) / topic (4,517).
Writes studies/cluster/scale-<ds>.json and labels under WORK/scale/<ds>/.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse
import time
import numpy as np
import faiss
from common import *
from methods import run_emeans, run_lloyd

SCALE = CFG.scale


def purity_ami(lab, truth, rng):
    from sklearn.metrics import adjusted_mutual_info_score
    m = (lab >= 0) & (truth >= 0)
    lab, truth = lab[m], truth[m]
    ct = np.zeros((lab.max() + 1, truth.max() + 1), np.int64)
    np.add.at(ct, (lab, truth), 1)
    purity = float(ct.max(1).sum() / ct.sum())
    inv = float(ct.max(0).sum() / ct.sum())          # share of each truth class that lands in its main cluster
    sub = rng.choice(len(lab), min(len(lab), 300000), replace=False)
    return {'purity': round(purity, 4), 'classCapture': round(inv, 4), 'ami': round(float(adjusted_mutual_info_score(truth[sub], lab[sub])), 4),
            'coverage': round(float(m.mean()), 4)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ds')
    ap.add_argument('--evoc', action='store_true')
    ap.add_argument('--only-evoc', action='store_true', help='keep the arms already in the study JSON, add EVoC')
    ap.add_argument('--threads', type=int, default=12)
    a = ap.parse_args()
    faiss.omp_set_num_threads(a.threads)
    src = SCALE / a.ds
    out_dir = WORK / 'scale' / a.ds
    out_dir.mkdir(parents=True, exist_ok=True)
    z = np.ascontiguousarray(np.load(src / 'pca128.f16.npy', mmap_mode='r'), dtype=np.float32)
    n = len(z)
    rng = np.random.default_rng(SEED)
    q = np.sort(rng.choice(n, 20000, replace=False))
    t = time.time()
    ix = faiss.IndexFlatIP(128)
    ix.add(z)
    _, knn = ix.search(z[q], 16)
    knn = np.stack([r[r != qi][:15] for r, qi in zip(knn, q)])
    del ix
    print('eval knn', time.time() - t, flush=True)
    truth = {}
    if a.ds.startswith('openalex'):
        for name in ('field', 'subfield', 'topic'):
            f = next(src.glob(f'{name}.u*.npy'))
            truth[name] = np.load(f).astype(np.int64)
    arms = []
    prior = {}
    if a.only_evoc:
        prior = json.loads((STUDY / f'scale-{a.ds}.json').read_text())
        arms = [x for x in prior['arms'] if not x['method'].startswith('evoc')]

    def record(name, method, lab, extra):
        lab = relabel_by_size(np.asarray(lab))
        np.save(out_dir / f'{name}.i32.npy', lab)
        k = int(lab.max()) + 1
        cent = centroids_of(z, lab, k)
        coh, _ = cohesion(z, lab, cent)
        np_all, np_as = neighbour_preservation(lab, q, knn)
        arm = {'name': name, 'method': method, 'k': k, 'sizes': size_stats(lab), 'sizeList': np.bincount(lab[lab >= 0]).tolist() if k <= 400 else None,
               'cohesion': round(coh, 4), 'nbrPreservation': round(np_all, 4), 'nbrPreservationAssigned': round(np_as, 4), **extra}
        if truth:
            arm['truth'] = {tn: purity_ami(lab, tv, np.random.default_rng(1)) for tn, tv in truth.items()}
        arms.append(arm)
        print({k_: v for k_, v in arm.items() if k_ != 'sizeList'}, flush=True)
        dump(STUDY / f'scale-{a.ds}.json', {'dataset': a.ds, 'n': n, 'd': 128, 'threads': a.threads, 'arms': arms,
                                            'note': 'neighbour preservation is against exact 15-NN in the PCA-128 space'})
        return lab

    for k in (() if a.only_evoc else (150, 50, 300)):
        _, last, exact, meta = run_emeans(z, k, 1, 2, a.threads)
        record(f'emeans_k{k}', 'emeans', exact, meta)
        _, lab, meta = run_lloyd(z, k, 1, 25, a.threads)
        record(f'lloyd_k{k}', 'lloyd', lab, meta)
    stab = prior.get('stability', {})
    if not a.only_evoc:
        # seed stability at k=150
        from sklearn.metrics import adjusted_rand_score
        _, _, e2, _ = run_emeans(z, 150, 2, 2, a.threads)
        e1 = np.load(out_dir / 'emeans_k150.i32.npy')
        sub = rng.choice(n, 300000, replace=False)
        stab = {'emeans_k150_ari': round(float(adjusted_rand_score(e1[sub], np.asarray(e2)[sub])), 4)}
        # two-level
        from scipy.cluster.hierarchy import linkage, fcluster
        cent, _, micro, meta = run_emeans(z, 4096, 1, 2, a.threads)
        t = time.time()
        link = linkage(unit(np.asarray(cent)).astype(np.float64), method='ward')
        meta['wardSeconds'] = round(time.time() - t, 2)
        for k in (150,):
            record(f'twolevel_k{k}', 'twolevel', (fcluster(link, k, criterion='maxclust') - 1)[micro], meta)
    if a.evoc or a.only_evoc:
        import evoc
        t = time.time()
        c0 = time.process_time()
        model = evoc.EVoC(random_state=1).fit(z)
        secs, cpu = time.time() - t, time.process_time() - c0
        for i, lab in enumerate(model.cluster_layers_):
            record(f'evoc_L{i}', 'evoc', np.asarray(lab), {'fitSeconds': round(secs, 1), 'fitCpuSeconds': round(cpu, 1), 'layer': i})
        # full assignment of noise by nearest centroid at the layer nearest 150
        best = min([x for x in arms if x['method'] == 'evoc'], key=lambda x: abs(x['k'] - 150))
        lab = np.load(out_dir / f"{best['name']}.i32.npy").astype(np.int64)
        cent = centroids_of(z, lab)
        ix = faiss.IndexFlatIP(128)
        ix.add(cent)
        _, near = ix.search(z, 1)
        lab[lab < 0] = near[lab < 0, 0]
        record(f"{best['name']}__nearest", 'evoc+nearest', lab, {'layer': best.get('layer')})
    doc = json.loads((STUDY / f'scale-{a.ds}.json').read_text())
    doc['stability'] = stab
    dump(STUDY / f'scale-{a.ds}.json', doc)


if __name__ == '__main__':
    main()
