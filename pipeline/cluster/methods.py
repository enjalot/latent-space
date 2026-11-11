"""Study 1: clustering arms on BL 1.08M. Each arm writes labels + a meta JSON.

  python methods.py emeans  --k 150 --seed 1 --epochs 2 [--d 128|96|1152]
  python methods.py lloyd   --k 150 --seed 1 [--niter 25]
  python methods.py evoc    --seed 1 [--approx 150] [--noise 0.5]
  python methods.py twolevel --seed 1 --micro 4096 --ks 50,100,150,200,300
  python methods.py leiden  --res 0.5,1,2,...

Labels: WORK/labels/<name>.i32.npy (N int32, -1 = noise), cluster ids sorted by size.
Meta:   WORK/labels/<name>.json (params, seconds, extra).
"""
import argparse
import time
import numpy as np
from common import *

LAB_DIR = WORK / 'labels'
LAB_DIR.mkdir(parents=True, exist_ok=True)


def data(d):
    if d == 1152:
        return np.asarray(load_full(), dtype=np.float32)
    return load_z(d)


def save(name, labels, meta):
    labels = relabel_by_size(np.asarray(labels))
    np.save(LAB_DIR / f'{name}.i32.npy', labels)
    meta = dict(meta, name=name, sizes=size_stats(labels))
    dump(LAB_DIR / f'{name}.json', meta)
    return labels


def run_emeans(z, k, seed, epochs, threads=12):
    import faiss
    from faiss.contrib.e_means import NumpyEmeans
    faiss.omp_set_num_threads(threads)
    em = NumpyEmeans(z.shape[1], k, nepochs=epochs, spherical=True, seed=seed)
    t = time.time(); c0 = time.process_time()
    cent, last = em.train(z)
    t_train = time.time() - t; cpu = time.process_time() - c0
    t = time.time()
    _, exact = em.assign(z)
    t_assign = time.time() - t
    exact = np.asarray(exact).reshape(-1)
    last = np.asarray(last).reshape(-1)
    recipe = {k_: (v if isinstance(v, (int, float, str, bool)) or v is None else str(v)) for k_, v in (em.recipe or {}).items()}
    return cent, last, exact, {'trainSeconds': round(t_train, 2), 'trainCpuSeconds': round(cpu, 1), 'assignSeconds': round(t_assign, 2),
                               'lastEpochLabelMismatch': round(float((last != exact).mean()), 5),
                               'nSplits': int(em.n_splits), 'recipe': recipe}


def run_lloyd(z, k, seed, niter, threads=12):
    import faiss
    faiss.omp_set_num_threads(threads)
    km = faiss.Kmeans(z.shape[1], k, niter=niter, spherical=True, seed=seed, max_points_per_centroid=10 ** 9, verbose=False)
    t = time.time(); c0 = time.process_time()
    km.train(z)
    t_train = time.time() - t; cpu = time.process_time() - c0
    t = time.time()
    _, lab = km.index.search(z, 1)
    return km.centroids, lab.reshape(-1), {'trainSeconds': round(t_train, 2), 'trainCpuSeconds': round(cpu, 1), 'assignSeconds': round(time.time() - t, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('arm')
    ap.add_argument('--k', type=int, default=150)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--epochs', type=float, default=2)
    ap.add_argument('--niter', type=int, default=25)
    ap.add_argument('--d', type=int, default=128)
    ap.add_argument('--approx', type=int, default=0)
    ap.add_argument('--noise', type=float, default=0.5)
    ap.add_argument('--micro', type=int, default=4096)
    ap.add_argument('--ks', default='50,100,150,200,300')
    ap.add_argument('--res', default='1')
    ap.add_argument('--threads', type=int, default=12)
    a = ap.parse_args()
    dtag = '' if a.d == 128 else f'_d{a.d}'

    if a.arm == 'emeans':
        z = data(a.d)
        cent, last, exact, meta = run_emeans(z, a.k, a.seed, a.epochs, a.threads)
        e = int(a.epochs) if float(a.epochs).is_integer() else a.epochs
        name = f'emeans_k{a.k}_e{e}_s{a.seed}{dtag}'
        zc = unit(np.asarray(cent))
        meta['meanCosine'] = round(float(np.einsum('ij,ij->i', z, zc[exact]).mean()), 5)
        save(name, exact, dict(meta, method='emeans', k=a.k, seed=a.seed, epochs=a.epochs, d=a.d))

    elif a.arm == 'lloyd':
        z = data(a.d)
        cent, lab, meta = run_lloyd(z, a.k, a.seed, a.niter, a.threads)
        name = f'lloyd_k{a.k}_i{a.niter}_s{a.seed}{dtag}'
        meta['meanCosine'] = round(float(np.einsum('ij,ij->i', z, unit(cent)[lab]).mean()), 5)
        save(name, lab, dict(meta, method='lloyd', k=a.k, seed=a.seed, niter=a.niter, d=a.d))

    elif a.arm == 'evoc':
        import evoc
        z = data(a.d)
        kw = dict(random_state=a.seed, noise_level=a.noise)
        if a.approx:
            kw['approx_n_clusters'] = a.approx
        t = time.time()
        model = evoc.EVoC(**kw).fit(z)
        secs = time.time() - t
        tag = f'evoc_s{a.seed}' + (f'_a{a.approx}' if a.approx else '') + (f'_n{a.noise}' if a.noise != 0.5 else '') + dtag
        layers = []
        for i, (lab, st) in enumerate(zip(model.cluster_layers_, model.membership_strength_layers_)):
            lab = np.asarray(lab)
            name = f'{tag}_L{i}'
            np.save(LAB_DIR / f'{name}.strength.f16.npy', np.asarray(st, dtype=np.float16))
            # keep evoc's own ids aligned with strengths? we relabel by size; strengths are per point so still valid
            out = save(name, lab, {'method': 'evoc', 'seed': a.seed, 'layer': i, 'fitSeconds': round(secs, 1),
                                   'approx': a.approx, 'noiseLevel': a.noise, 'd': a.d})
            layers.append({'layer': i, 'k': int(out.max() + 1), 'noiseShare': float((out < 0).mean())})
            print(layers[-1], flush=True)
        dump(LAB_DIR / f'{tag}.layers.json', {'fitSeconds': round(secs, 1), 'layers': layers})

    elif a.arm == 'twolevel':
        from scipy.cluster.hierarchy import linkage, fcluster
        z = data(a.d)
        cent, last, exact, meta = run_emeans(z, a.micro, a.seed, a.epochs, a.threads)
        zc = unit(np.asarray(cent)).astype(np.float64)
        np.save(LAB_DIR / f'micro{a.micro}_s{a.seed}.labels.i32.npy', exact.astype(np.int32))
        np.save(LAB_DIR / f'micro{a.micro}_s{a.seed}.centroids.npy', zc.astype(np.float32))
        t = time.time()
        link = linkage(zc, method='ward')
        t_ward = time.time() - t
        for k in [int(x) for x in a.ks.split(',')]:
            top = fcluster(link, k, criterion='maxclust') - 1
            save(f'twolevel_k{k}_m{a.micro}_s{a.seed}', top[exact],
                 dict(meta, method='twolevel', k=k, seed=a.seed, micro=a.micro, wardSeconds=round(t_ward, 2), d=a.d))

    elif a.arm == 'leiden':
        import igraph as ig
        knn = np.load(WORK / 'knn15.i32.npy')
        sim = np.load(WORK / 'knn15.sim.f32.npy')
        src = np.repeat(np.arange(N, dtype=np.int64), knn.shape[1])
        dst = knn.reshape(-1).astype(np.int64)
        lo, hi = np.minimum(src, dst), np.maximum(src, dst)
        key = lo * N + hi
        key, first = np.unique(key, return_index=True)
        wts = np.maximum(sim.reshape(-1)[first], 0.0).astype(np.float64)
        g = ig.Graph(n=N, edges=np.stack([key // N, key % N], 1), directed=False)
        print('graph', g.vcount(), g.ecount(), flush=True)
        for res in [float(x) for x in a.res.split(',')]:
            t = time.time()
            import random
            random.seed(a.seed)
            part = g.community_leiden(objective_function='modularity', weights=wts, resolution=res, n_iterations=2)
            lab = np.array(part.membership)
            sizes = np.bincount(lab)
            print('leiden res', res, 'communities', len(sizes), 'over100', int((sizes >= 100).sum()), time.time() - t, flush=True)
            save(f'leiden_r{res}_s{a.seed}', lab, {'method': 'leiden', 'resolution': res, 'seed': a.seed,
                                                    'fitSeconds': round(time.time() - t, 1), 'rawCommunities': int(len(sizes)),
                                                    'communitiesOver100': int((sizes >= 100).sum())})


if __name__ == '__main__':
    main()
