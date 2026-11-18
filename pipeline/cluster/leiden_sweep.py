"""How much does Leiden gain from finer units? Same recipe at every grain, on BL 1.08M.

  python leiden_sweep.py --arm f2048|f8192|f32768|layer65536|points --seed 1 [--target 150]
  python leiden_sweep.py --summary

Every arm: similarity-weighted 15-NN graph among its units, Leiden CPM (leidenalg) with unit mass as node size,
resolution searched by geometric bisection until the balanced container count is within 4% of the target, then
centroid_leiden's balance rule (dwarfs < 0.3 x mean dissolve, giants > 2.5 x median split).
  f<k>        units = k e-means centroids (5 epochs up to 8,192, 2 above), exact graph among them
  layer65536  units = the 65,536 centroids of centroid_layer.py (one e-means fit; the seed only reseeds Leiden)
  points      units = the images themselves, on prep's 15-NN graph (IVF, recall 0.987), node size 1
Leiden runs to convergence (n_iterations=-1) up to 8,192 units and 3 iterations above (cost).
Writes WORK/labels/sweep_<arm>_s<seed>.i32.npy and studies/cluster/leiden-sweep/<arm>_s<seed>.json.
"""
import argparse, json, time
import numpy as np
from common import *
from methods import run_emeans
from centroid_leiden import balance

OUT = STUDY / 'leiden-sweep'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--arm'); ap.add_argument('--seed', type=int, default=1); ap.add_argument('--target', type=int, default=150)
    ap.add_argument('--threads', type=int, default=6); ap.add_argument('--summary', action='store_true')
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if a.summary:
        return summary()
    import faiss, igraph as ig, leidenalg as la
    faiss.omp_set_num_threads(a.threads)
    z = load_z(128); t0 = time.time(); rec = dict(arm=a.arm, seed=a.seed, target=a.target)
    if a.arm == 'points':
        knn = np.load(WORK / 'knn15.i32.npy'); sim = np.load(WORK / 'knn15.sim.f32.npy')
        k = N; unit_of = None; mass = np.ones(N); C = np.asarray(z, np.float64)
        src = np.repeat(np.arange(N, dtype=np.int64), knn.shape[1]); dst = knn.reshape(-1).astype(np.int64); w = sim.reshape(-1).astype(np.float64)
    else:
        if a.arm == 'layer65536':
            C = np.load(WORK / 'layer' / 'k65536' / 'centroids128.npy').astype(np.float32); unit_of = np.load(WORK / 'layer' / 'k65536' / 'assign.i32.npy')
        else:
            kk = int(a.arm[1:]); cent, _, unit_of, meta = run_emeans(z, kk, a.seed, 5 if kk <= 8192 else 2, a.threads)
            C = unit(np.asarray(cent)).astype(np.float32); rec['emeansSeconds'] = round(time.time() - t0, 1)
        k = len(C); mass = np.bincount(unit_of, minlength=k).astype(np.float64)
        ix = faiss.IndexFlatIP(C.shape[1]); ix.add(C); S, G = ix.search(C, 16)
        src = np.repeat(np.arange(k, dtype=np.int64), 15); dst = G[:, 1:].reshape(-1).astype(np.int64); w = S[:, 1:].reshape(-1).astype(np.float64)
        C = C.astype(np.float64)
    live = mass > 0
    ok = (src != dst) & live[src] & live[dst] & (dst >= 0); src, dst, w = src[ok], dst[ok], w[ok]
    lo, hi = np.minimum(src, dst), np.maximum(src, dst); key = lo * k + hi
    u, inv = np.unique(key, return_inverse=True); wu = np.zeros(len(u)); np.maximum.at(wu, inv, w)
    gr = ig.Graph(n=k, edges=np.c_[u // k, u % k]); sizes = (mass / mass[live].mean()).tolist(); wl = wu.tolist()
    idx = np.flatnonzero(live); rec.update(units=int(live.sum()), edges=int(len(u)), imagesPerUnit=round(N / live.sum(), 1))
    print(a.arm, 'units', rec['units'], 'edges', rec['edges'], 'graph', round(time.time() - t0, 1), 's', flush=True)
    iters = -1 if k <= 8192 else 3; runs = []

    def run(gamma):
        t = time.time()
        p = la.find_partition(gr, la.CPMVertexPartition, weights=wl, node_sizes=sizes, resolution_parameter=float(gamma), seed=a.seed, n_iterations=iters)
        lab = np.asarray(p.membership, np.int64); _, sub = np.unique(lab[live], return_inverse=True); raw = int(sub.max()) + 1
        if raw > 40 * a.target:                     # far too fine: skip the balance step, it only says "lower the resolution"
            r = dict(gamma=float(gamma), raw=raw, k=raw, seconds=round(time.time() - t, 1), labels=None)
        else:
            bl, info = balance(sub, mass[idx], C[idx]); full = np.full(k, -1, np.int32); full[idx] = bl
            r = dict(gamma=float(gamma), raw=raw, k=info['k'], seconds=round(time.time() - t, 1), labels=full, info=info)
        runs.append(r); print('  gamma %.3g raw %d balanced %d  %.0f s' % (gamma, raw, r['k'], r['seconds']), flush=True); return r

    T = a.target; glo, ghi = 1e-6, 1.0; best = None
    g = 1e-3
    for _ in range(18):
        r = run(g)
        if r['labels'] is not None and (best is None or abs(np.log(r['k'] / T)) < abs(np.log(best['k'] / T))): best = r
        if best is not None and abs(np.log(best['k'] / T)) < np.log(1.04): break
        if r['k'] < T: glo = g
        else: ghi = g
        g = float(np.sqrt(glo * ghi))
    cont = best['labels']; labels = cont if unit_of is None else cont[unit_of]
    np.save(WORK / 'labels' / f'sweep_{a.arm}_s{a.seed}.i32.npy', labels.astype(np.int32))
    rows, knn_full, _ = load_eval()
    rec.update(k=int(best['k']), rawK=int(best['raw']), resolution=best['gamma'], balance=best['info'], leidenIterations=iters,
               leidenSecondsPerRun=round(float(np.median([r['seconds'] for r in runs])), 1), runs=len(runs), totalSeconds=round(time.time() - t0, 1),
               nbrPreservation=round(float(neighbour_preservation(labels.astype(np.int32), rows, knn_full)[0]), 4), sizes=size_stats(labels.astype(np.int32)))
    dump(OUT / f'{a.arm}_s{a.seed}.json', rec); print(json.dumps({k2: v for k2, v in rec.items() if k2 != 'balance'}), flush=True)


def summary():
    from sklearn.metrics import adjusted_rand_score
    arms = {}
    for p in sorted(OUT.glob('*_s*.json')):
        r = json.loads(p.read_text()); arms.setdefault(r['arm'], []).append(r)
    table = []
    for arm, rs in sorted(arms.items(), key=lambda kv: -kv[1][0]['imagesPerUnit']):
        labs = [np.load(WORK / 'labels' / f"sweep_{arm}_s{r['seed']}.i32.npy") for r in rs]
        ari = [round(float(adjusted_rand_score(labs[i], labs[j])), 3) for i in range(len(labs)) for j in range(i + 1, len(labs))]
        table.append(dict(arm=arm, units=rs[0]['units'], imagesPerUnit=rs[0]['imagesPerUnit'], seeds=[r['seed'] for r in rs], k=[r['k'] for r in rs],
                          nbrPreservation=[r['nbrPreservation'] for r in rs], gini=[r['sizes'].get('gini') for r in rs], seedARI=ari,
                          leidenSecondsPerRun=[r['leidenSecondsPerRun'] for r in rs], totalSeconds=[r['totalSeconds'] for r in rs]))
        print(json.dumps(table[-1]))
    dump(OUT / 'summary.json', table)


if __name__ == '__main__':
    main()
