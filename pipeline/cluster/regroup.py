"""Hunt tiles plan (latent-labs/guides/plan-hunt-tiles-three-tiers-20261122.md), experiments E1 and E2 on the 19.3M MONET world
(world-monet-v1-leaf16): regroup its 2,049 sub-containers into containers and score each cut.

  python regroup.py nodes          per sub-container: mass, exact mean PCA-768 (all members), mean map position
  python regroup.py e1             Leiden (CPM) over a 15-NN graph of the mean vectors at about 300, F4's balance rule
  python regroup.py e2             arms A (repair), B (blended graph, a = 0 .. 1), C (both-ways edges), D (map only),
                                   at about 150 and about 300 containers
  python regroup.py score <name>   score one saved cut (work/e/<name>.npy: a container per sub-container)

Scores (one per cut, the same for every arm):
  true15     share of a query's exact 15 nearest images (M1's 4,096 queries and truth) in the query's own container
  home       C8: share of images whose own container's centre (coordinate-wise median on the map) is the nearest centre
  shape      per container, exactly as the prototype builds it: members' map positions in the container's own cube
             (0.5..99.5 percentile, 4% pad), g = 16 cells holding >= max(3, 0.05%) of its images (monet_world.shape_meta);
             box fill = those cells / their bounding box; box aspect = longest / shortest side of that box; then
             build_shapes' gap cells and build_hull's closed shape (closing radius g / 3): pieces = parts of the closed
             shape before bridging, wrap = closed-shape cells / own cells. Calibrated on today's 145: fill 2.2%, aspect
             1.23, 143 of 145 in more than one piece, wrap 4.22 (the plan's 2%, 1.23, 143, 4.2).
Outputs: <cluster>/work/e/  (cuts, scores.json). CPU only.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, sys, time
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist

M = CFG.ruler_m; OUT = CFG.cluster / 'work/e'; OUT.mkdir(parents=True, exist_ok=True)
S26 = np.ones((3, 3, 3), bool); G16 = 16; SEED = 20261122


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


# ---------------------------------------------------------------- inputs
def nodes():
    p = OUT / 'nodes.npz'
    if p.exists():
        print('done'); return
    t = time.monotonic(); L2 = np.load(M / 'labels-l2.i32.npy'); L1 = np.load(M / 'labels-l1.i32.npy'); n = len(L2); k = int(L2.max()) + 1
    X = np.load(M / 'pca768.f16.npy', mmap_mode='r'); P = np.load(M / 'map' / 'coords3d.f32.npy')
    import scipy.sparse as sp
    S = np.zeros((k, 768)); CH = 1 << 20
    for a in range(0, n, CH):
        x = np.asarray(X[a:a + CH], np.float32); m = len(x)
        S += sp.csr_matrix((np.ones(m, np.float32), (L2[a:a + m], np.arange(m))), shape=(k, m)) @ x
    mass = np.bincount(L2, minlength=k); V = S / np.linalg.norm(S, axis=1, keepdims=True)
    pos = np.stack([np.bincount(L2, weights=P[:, j], minlength=k) for j in range(3)], 1) / mass[:, None]
    par = np.zeros(k, np.int64); par[L2] = L1; assert np.array_equal(par[L2], L1), 'level 2 nests in level 1'
    np.savez(p, V=V.astype(np.float32), pos=pos, mass=mass, today=par); log('nodes', k, round(time.monotonic() - t), 's')


_C = {}
LEVEL = 'sub'   # 'sub': the 2,049 sub-containers; 'c16': the 65,536 2^16 centroids (M1 levels/16, rows by assign-16)


def ctx():
    if not _C:
        z = np.load(OUT / ('nodes.npz' if LEVEL == 'sub' else 'nodes16.npz')); _C.update({k: z[k] for k in z.files})
        _C['L2'] = np.load(M / ('labels-l2.i32.npy' if LEVEL == 'sub' else 'assign-16.i32.npy')); _C['P'] = np.load(M / 'map' / 'coords3d.f32.npy').astype(np.float64)
        _C['qpos'] = np.load(M / 'queries-pos.npy'); _C['t15'] = np.asarray(np.load(M / 'true-top.i32.npy', mmap_mode='r')[:, :15])
    return _C


def nodes16():
    """The 65,536 2^16 centroids as nodes: centroid vector, images assigned, mean map position (empty centroids dropped
    from graphs by mass 0: they take the label of their nearest live neighbour)."""
    p = OUT / 'nodes16.npz'
    if p.exists():
        print('done'); return
    A = np.load(M / 'assign-16.i32.npy'); C = np.load(M / 'levels' / '16' / 'centroids.npy').astype(np.float32); k = len(C); P = np.load(M / 'map' / 'coords3d.f32.npy')
    mass = np.bincount(A, minlength=k); pos = np.stack([np.bincount(A, weights=P[:, j], minlength=k) for j in range(3)], 1) / np.maximum(mass, 1)[:, None]
    dead = mass == 0
    if dead.any():
        live = np.flatnonzero(~dead); pos[dead] = pos[live[(C[dead] @ C[live].T).argmax(1)]]
    C /= np.linalg.norm(C, axis=1, keepdims=True); np.savez(p, V=C, pos=pos, mass=np.maximum(mass, 0), today=np.zeros(k, np.int64)); log('nodes16', k, int(dead.sum()), 'empty')


# ---------------------------------------------------------------- shape (the prototype's own construction)
def cubify(y, lo=0.5, hi=99.5, pad=0.04):
    a, b = np.percentile(y, lo, axis=0), np.percentile(y, hi, axis=0); c = (a + b) / 2; half = (b - a).max() / 2 * (1 + pad)
    return np.clip((y - c) / max(half, 1e-9), -1, 1)


def closing(s, R):
    grown = ndi.distance_transform_edt(~s) <= R
    return (ndi.distance_transform_edt(grown) > R) | s


def shape(Y, g=G16):
    y = cubify(Y); idx = np.minimum(((y + 1) / 2 * g).astype(np.int64), g - 1); key = idx[:, 0] + g * (idx[:, 1] + g * idx[:, 2])
    u, cnt = np.unique(key, return_counts=True); keep = cnt >= max(3, 0.0005 * len(Y)); u = u[keep]
    cells = np.stack([u % g, u // g % g, u // (g * g)], 1)
    ext = cells.max(0) - cells.min(0) + 1; fill = len(cells) / float(np.prod(ext)); aspect = float(ext.max() / ext.min())
    occ = np.zeros((g + 2,) * 3, bool); occ[tuple((cells + 1).T)] = True                      # build_shapes: gaps with >= 14 of 26 occupied
    nb = sum(np.roll(occ, (a, b, d), (0, 1, 2)) for a in (-1, 0, 1) for b in (-1, 0, 1) for d in (-1, 0, 1)) - occ
    gap = np.argwhere(~occ[1:-1, 1:-1, 1:-1] & (nb[1:-1, 1:-1, 1:-1] >= 14)); allc = np.r_[cells, gap]
    R = max(1, round(g / 3)); pad = R + 2; Gg = g + 2 * pad; own = np.zeros((Gg,) * 3, bool); own[tuple((allc + pad).T)] = True
    s = closing(own, R); lab, k = ndi.label(s, S26)
    if k > 1:                                                                                  # build_hull's bridges
        pts = [np.argwhere(lab == i + 1) for i in range(k)]; Dm = np.full((k, k), np.inf); pair = {}
        for a in range(k):
            for b in range(a + 1, k):
                d = cdist(pts[a], pts[b]); i, j = np.unravel_index(d.argmin(), d.shape); Dm[a, b] = Dm[b, a] = d[i, j]; pair[(a, b)] = (pts[a][i], pts[b][j])
        inside = {0}
        while len(inside) < k:
            a, b = min(((a, b) for a in inside for b in range(k) if b not in inside), key=lambda e: Dm[e])
            p, q = pair[(min(a, b), max(a, b))]; steps = int(np.abs(q - p).max()) * 2 + 1
            for tt in np.linspace(0, 1, steps):
                s[tuple(np.round(p + (q - p) * tt).astype(int))] = True
            inside.add(b)
        s = closing(ndi.binary_dilation(s & ~closing(own, R), ndi.generate_binary_structure(3, 1)) | s, 1)
    s = ndi.binary_fill_holes(s)
    return dict(fill=fill, aspect=aspect, pieces=int(k), wrap=float(s.sum() / len(allc)), cells=int(len(cells)))


def score(cut, name=None):
    """cut: container id per sub-container."""
    c = ctx(); lab = np.unique(cut, return_inverse=True)[1]; row = lab[c['L2']]; K = int(lab.max()) + 1; P = c['P']; t = time.monotonic()
    true15 = float((row[c['t15']] == row[c['qpos']][:, None]).mean())
    order = np.argsort(row, kind='stable'); st = np.searchsorted(row[order], np.arange(K + 1)); shp = []; C = np.zeros((K, 3))
    for i in range(K):
        Y = P[order[st[i]:st[i + 1]]]; C[i] = np.median(Y, axis=0); shp.append(shape(Y))
    home = float((cKDTree(C).query(P, k=1, workers=8)[1] == row).mean())
    size = np.bincount(row)
    rec = dict(name=name, k=K, true15=round(100 * true15, 2), home=round(100 * home, 2),
               fill_median=round(100 * float(np.median([s['fill'] for s in shp])), 2), one_piece=int(sum(s['pieces'] == 1 for s in shp)),
               one_piece_share=round(100 * float(np.mean([s['pieces'] == 1 for s in shp])), 1), wrap_median=round(float(np.median([s['wrap'] for s in shp])), 2),
               aspect_median=round(float(np.median([s['aspect'] for s in shp])), 2), aspect_p90=round(float(np.percentile([s['aspect'] for s in shp], 90)), 2),
               size_median=int(np.median(size)), size_max=int(size.max()), size_min=int(size.min()), subs_per_container=round(len(cut) / K, 2), seconds=round(time.monotonic() - t, 1))
    if name:
        np.save(OUT / f'{name}.npy', lab.astype(np.int32)); sc = json.loads((OUT / 'scores.json').read_text()) if (OUT / 'scores.json').exists() else {}
        sc[name] = rec; (OUT / 'scores.json').write_text(json.dumps(sc, indent=1))
    log('score', json.dumps(rec)); return rec


# ---------------------------------------------------------------- cutting
MAXR, MINR, PARTR = 2.5, 0.3, 1.5   # latent-basemap experiments/ruler_20261109/f4.py balance(), copied


def balance(lab, w, V):
    """F4's rule (copied): dwarfs below 0.3 x the mean size go to the nearest remaining container mean; giants above 2.5 x
    the median are split into ceil(size / (1.5 x median)) parts by spherical k-means on their members' vectors."""
    lab = lab.copy(); sizes = np.bincount(lab, weights=w); live = sizes > 0; mean = sizes[live].sum() / live.sum(); nxt = int(lab.max()) + 1
    small = np.flatnonzero(live & (sizes < MINR * mean))

    def cmeans(L, n):
        S = np.zeros((n, V.shape[1])); np.add.at(S, L, V * w[:, None]); return S / np.maximum(np.linalg.norm(S, axis=1, keepdims=True), 1e-12)
    if len(small) and len(small) < live.sum():
        keep = np.setdiff1d(np.flatnonzero(live), small); Mm = cmeans(lab, nxt)[keep]; mv = np.flatnonzero(np.isin(lab, small)); lab[mv] = keep[(V[mv] @ Mm.T).argmax(1)]
    sizes = np.bincount(lab, weights=w, minlength=nxt); med = float(np.median(sizes[sizes > 0])); splits = 0
    for c in np.flatnonzero(sizes > MAXR * med):
        m = np.flatnonzero(lab == c); parts = min(max(2, int(np.ceil(sizes[c] / (PARTR * med)))), len(m))
        if parts < 2:
            continue
        Xs = V[m]; wt = w[m]; rng = np.random.default_rng(1); K = Xs[rng.choice(len(m), parts, replace=False, p=wt / wt.sum())].copy()
        for _ in range(25):
            a = (Xs @ K.T).argmax(1); S = np.zeros_like(K); np.add.at(S, a, Xs * wt[:, None]); nr = np.linalg.norm(S, axis=1); lv = nr > 0; K[lv] = S[lv] / nr[lv, None]
        a = np.unique((Xs @ K.T).argmax(1), return_inverse=True)[1]; lab[m[a > 0]] = nxt + a[a > 0] - 1; nxt += int(a.max()); splits += 1
    return np.unique(lab, return_inverse=True)[1], dict(dwarfs=int(len(small)), giants=splits)


def knn(X, k, metric='cos'):
    if metric == 'cos':
        I = np.empty((len(X), k), np.int64); Sv = np.empty((len(X), k))
        for a in range(0, len(X), 4096):
            S = X[a:a + 4096] @ X.T; S[np.arange(len(S)), np.arange(a, a + len(S))] = -9
            i = np.argpartition(-S, k, axis=1)[:, :k]; v = np.take_along_axis(S, i, 1); o = np.argsort(-v, axis=1); I[a:a + len(S)] = np.take_along_axis(i, o, 1); Sv[a:a + len(S)] = np.take_along_axis(v, o, 1)
        return I, Sv
    d, I = cKDTree(X).query(X, k=k + 1); return I[:, 1:], d[:, 1:]


def leiden(edges, w, sizes, target, seed=0):
    import igraph as ig, leidenalg as la
    n = len(sizes); a, b = np.minimum(edges[:, 0], edges[:, 1]), np.maximum(edges[:, 0], edges[:, 1]); key = a * n + b; u, inv = np.unique(key, return_inverse=True)
    wu = np.zeros(len(u)); np.maximum.at(wu, inv, w); gr = ig.Graph(n=n, edges=np.c_[u // n, u % n].tolist()); runs = {}

    def run(gm):
        if gm not in runs:
            p = la.find_partition(gr, la.CPMVertexPartition, weights=wu.tolist(), node_sizes=(sizes / sizes.mean()).tolist(), resolution_parameter=float(gm), seed=seed + 1, n_iterations=-1)
            runs[gm] = np.unique(np.asarray(p.membership), return_inverse=True)[1]
        return runs[gm]
    for gm in np.logspace(-4, 0, 9):
        run(float(gm))
    for _ in range(25):
        ks = sorted((int(v.max()) + 1, g) for g, v in runs.items()); best = min(ks, key=lambda kr: abs(np.log(kr[0] / target)))
        if abs(np.log(best[0] / target)) < np.log(1.08):
            break
        lo = max([kr for kr in ks if kr[0] < target], default=None); hi = min([kr for kr in ks if kr[0] > target], default=None)
        run(float(np.sqrt(lo[1] * hi[1])) if lo and hi else (best[1] * 10 if best[0] < target else best[1] / 10))
    g_, lab = min(((g, v) for g, v in runs.items()), key=lambda gv: abs(np.log((gv[1].max() + 1) / target)))
    return lab, dict(resolution=g_, raw_k=int(lab.max()) + 1)


def cut_graph(edges, w, target, name, meta):
    c = ctx(); lab, info = leiden(edges, w, c['mass'].astype(float), target); bl, binfo = balance(lab, c['mass'].astype(float), c['V'])
    rec = score(bl, name); rec.update(info, **binfo, **meta); sc = json.loads((OUT / 'scores.json').read_text()); sc[name] = rec; (OUT / 'scores.json').write_text(json.dumps(sc, indent=1)); return rec


def vec_graph(k=15):
    c = ctx(); I, S = knn(c['V'], k); return np.c_[np.repeat(np.arange(len(I)), k), I.ravel()], S.ravel(), I


def map_graph(k=15):
    c = ctx(); I, d = knn(c['pos'], k, 'map'); sig = float(np.median(d)); return np.c_[np.repeat(np.arange(len(I)), k), I.ravel()], np.exp(-(d.ravel() / sig) ** 2), I, sig


def e1():
    c = ctx(); score(c['today'], 'today-145')
    e, w, _ = vec_graph(); cut_graph(e, w, 300, 'e1-leiden-300', dict(arm='E1', graph='vector 15-NN, cosine'))


def repair(cut, Imap, rounds=10):
    """Arm A: each container's map-connected pieces (components of the map 15-NN graph among its sub-containers); every
    piece but the largest (by images) goes to the container most of its sub-containers' map neighbours belong to."""
    c = ctx(); cut = cut.copy(); n = len(cut); mass = c['mass']; moved = 0
    import scipy.sparse as sp
    A = sp.coo_matrix((np.ones(Imap.size), (np.repeat(np.arange(n), Imap.shape[1]), Imap.ravel())), shape=(n, n)).tocsr(); A = ((A + A.T) > 0).astype(np.int8)
    for _ in range(rounds):
        changed = 0
        for k in np.unique(cut):
            m = np.flatnonzero(cut == k)
            if len(m) < 2:
                continue
            ncomp, lab = sp.csgraph.connected_components(A[m][:, m], directed=False)
            if ncomp == 1:
                continue
            big = np.argmax(np.bincount(lab, weights=mass[m]))
            for j in range(ncomp):
                if j == big:
                    continue
                piece = m[lab == j]; nb = cut[Imap[piece].ravel()]; nb = nb[nb != k]
                if len(nb):
                    cut[piece] = np.bincount(nb).argmax(); changed += len(piece)
        moved += changed
        if not changed:
            break
    return np.unique(cut, return_inverse=True)[1], moved


def e2():
    c = ctx(); ev, wv, Iv = vec_graph(); em, wm, Im, sig = map_graph(); n = len(c['mass']); V = c['V']; pos = c['pos']
    # A: repair today's 145 and E1's 300
    for base in ('today-145', 'e1-leiden-300'):
        b = np.load(OUT / f'{base}.npy'); r, moved = repair(b, Im); rec = score(r, f'e2-A-repair-{base}'); rec.update(arm='A', base=base, moved_subs=int(moved))
        sc = json.loads((OUT / 'scores.json').read_text()); sc[rec['name']] = rec; (OUT / 'scores.json').write_text(json.dumps(sc, indent=1))
    # B: blended graph on the union of both neighbour sets
    E = np.unique(np.r_[ev, em], axis=0); E = E[E[:, 0] != E[:, 1]]
    cosw = np.einsum('ij,ij->i', V[E[:, 0]], V[E[:, 1]]); d = np.linalg.norm(pos[E[:, 0]] - pos[E[:, 1]], axis=1); mapw = np.exp(-(d / sig) ** 2)
    cosr = (cosw - cosw.min()) / (cosw.max() - cosw.min())                        # both weights on [0, 1]
    for target in (150, 300):
        for a in (0.0, 0.25, 0.5, 0.75, 1.0):
            cut_graph(E, (1 - a) * cosr + a * mapw + 1e-6, target, f'e2-B-a{a:.2f}-{target}', dict(arm='B', a=a, graph='union of vector 15-NN and map 15-NN', sigma=sig))
        # C: vector neighbours that are also within each other's 30 nearest on the map
        _, _, Im30, _ = map_graph(30); near = {(i, int(j)) for i in range(n) for j in Im30[i]}
        keep = np.array([(int(a_), int(b_)) in near or (int(b_), int(a_)) in near for a_, b_ in ev]); cut_graph(ev[keep], wv[keep], target, f'e2-C-both-{target}', dict(arm='C', edges=int(keep.sum()), of=int(len(ev))))
        # D: map only, mass-weighted k-means on the sub-containers' map positions
        rng = np.random.default_rng(SEED); w = c['mass'].astype(float); K = pos[rng.choice(n, target, replace=False, p=w / w.sum())].copy()
        for _ in range(50):
            lab = cKDTree(K).query(pos)[1]; S = np.zeros_like(K); np.add.at(S, lab, pos * w[:, None]); m = np.bincount(lab, weights=w, minlength=target); lv = m > 0; K[lv] = S[lv] / m[lv, None]
        rec = score(lab, f'e2-D-map-{target}'); rec.update(arm='D'); sc = json.loads((OUT / 'scores.json').read_text()); sc[rec['name']] = rec; (OUT / 'scores.json').write_text(json.dumps(sc, indent=1))


def e2c16():
    """The arms over the 65,536 2^16 centroids (the plan's second pass): B at a = 0, 0.5, 1, C and D, at about 150 and 300."""
    global LEVEL
    LEVEL = 'c16'; _C.clear(); nodes16(); c = ctx(); ev, wv, Iv = vec_graph(); em, wm, Im, sig = map_graph(); n = len(c['mass']); V = c['V']; pos = c['pos']
    E = np.unique(np.r_[ev, em], axis=0); E = E[E[:, 0] != E[:, 1]]
    cosw = np.einsum('ij,ij->i', V[E[:, 0]], V[E[:, 1]]); d = np.linalg.norm(pos[E[:, 0]] - pos[E[:, 1]], axis=1); mapw = np.exp(-(d / sig) ** 2); cosr = (cosw - cosw.min()) / (cosw.max() - cosw.min())
    for target in (150, 300):
        for a in (0.0, 0.5, 1.0):
            cut_graph(E, (1 - a) * cosr + a * mapw + 1e-6, target, f'e2c16-B-a{a:.2f}-{target}', dict(arm='B', level='2^16 centroids', a=a))
        _, _, Im30, _ = map_graph(30); s30 = set(map(tuple, np.c_[np.repeat(np.arange(n), 30), Im30.ravel()].tolist()))
        keep = np.array([(int(a_), int(b_)) in s30 or (int(b_), int(a_)) in s30 for a_, b_ in ev]); cut_graph(ev[keep], wv[keep], target, f'e2c16-C-both-{target}', dict(arm='C', level='2^16 centroids', edges=int(keep.sum())))
        rng = np.random.default_rng(SEED); w = c['mass'].astype(float) + 1e-9; K = pos[rng.choice(n, target, replace=False, p=w / w.sum())].copy()
        for _ in range(50):
            lab = cKDTree(K).query(pos)[1]; S = np.zeros_like(K); np.add.at(S, lab, pos * w[:, None]); m = np.bincount(lab, weights=w, minlength=target); lv = m > 0; K[lv] = S[lv] / m[lv, None]
        rec = score(lab, f'e2c16-D-map-{target}'); rec.update(arm='D', level='2^16 centroids'); sc = json.loads((OUT / 'scores.json').read_text()); sc[rec['name']] = rec; (OUT / 'scores.json').write_text(json.dumps(sc, indent=1))


def c16cut(arm, a, target):
    """One cut over the 65,536 2^16 centroids (one process per cut; scores.json is merged under a lock)."""
    global LEVEL
    import fcntl
    LEVEL = 'c16'; _C.clear(); c = ctx(); n = len(c['mass']); V = c['V']; pos = c['pos']; target = int(target); a = float(a)
    if arm == 'D':
        rng = np.random.default_rng(SEED); w = c['mass'].astype(float) + 1e-9; K = pos[rng.choice(n, target, replace=False, p=w / w.sum())].copy()
        for _ in range(50):
            lab = cKDTree(K).query(pos)[1]; S = np.zeros_like(K); np.add.at(S, lab, pos * w[:, None]); m = np.bincount(lab, weights=w, minlength=target); lv = m > 0; K[lv] = S[lv] / m[lv, None]
        name = f'e2c16-D-map-{target}'; rec = dict(arm='D', level='2^16 centroids')
    else:
        ev, wv, Iv = vec_graph(); em, wm, Im, sig = map_graph()
        if arm == 'B':
            E = np.unique(np.r_[ev, em], axis=0); E = E[E[:, 0] != E[:, 1]]
            cosw = np.einsum('ij,ij->i', V[E[:, 0]], V[E[:, 1]]); d = np.linalg.norm(pos[E[:, 0]] - pos[E[:, 1]], axis=1); mapw = np.exp(-(d / sig) ** 2); cosr = (cosw - cosw.min()) / (cosw.max() - cosw.min())
            E_, W_ = E, (1 - a) * cosr + a * mapw + 1e-6; name = f'e2c16-B-a{a:.2f}-{target}'; rec = dict(arm='B', level='2^16 centroids', a=a)
        else:
            _, _, Im30, _ = map_graph(30); s30 = set(map(tuple, np.c_[np.repeat(np.arange(n), 30), Im30.ravel()].tolist()))
            keep = np.array([(int(x), int(y)) in s30 or (int(y), int(x)) in s30 for x, y in ev]); E_, W_ = ev[keep], wv[keep]; name = f'e2c16-C-both-{target}'; rec = dict(arm='C', level='2^16 centroids', edges=int(keep.sum()))
        t = time.monotonic(); lab, info = leiden(E_, W_, c['mass'].astype(float), target); lab, binfo = balance(lab, c['mass'].astype(float), V); rec.update(info, **binfo, leiden_seconds=round(time.monotonic() - t))
    r = score(lab, None); r.update(rec, name=name); np.save(OUT / f'{name}.npy', np.asarray(lab, np.int32))
    with open(OUT / 'scores.lock', 'w') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX); sc = json.loads((OUT / 'scores.json').read_text()); sc[name] = r; (OUT / 'scores.json').write_text(json.dumps(sc, indent=1))
    log('c16cut', json.dumps(r))


def snap(name):
    """A centroid-level cut snapped onto the 2,049 sub-containers (each sub-container goes to the container holding most of its
    images), so it nests and the existing sub-worlds can be reused. Saved and scored at the sub level as <name>-snap."""
    import fcntl
    lab16 = np.load(OUT / f'{name}.npy'); a16 = np.load(M / 'assign-16.i32.npy'); l2 = np.load(M / 'labels-l2.i32.npy'); rc = lab16[a16]
    K = int(lab16.max()) + 1; S = int(l2.max()) + 1; cnt = np.zeros((S, K), np.int64); np.add.at(cnt, (l2, rc), 1)
    cut = cnt.argmax(1); u, cut = np.unique(cut, return_inverse=True); cut = cut.astype(np.int32)
    agree = float(cnt[np.arange(S), np.unique(cnt.argmax(1), return_inverse=True)[0][cut]].sum() / len(l2))
    r = score(cut, None); r.update(name=f'{name}-snap', arm='snap of ' + name, level='sub', images_kept_with_their_container=round(100 * agree, 2), empty_containers=int(K - len(u)))
    np.save(OUT / f'{name}-snap.npy', cut)
    with open(OUT / 'scores.lock', 'w') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX); sc = json.loads((OUT / 'scores.json').read_text()); sc[r['name']] = r; (OUT / 'scores.json').write_text(json.dumps(sc, indent=1))
    log('snap', json.dumps(r))


if __name__ == '__main__':
    f = sys.argv[1]
    if f == 'snap':
        snap(sys.argv[2]); sys.exit()
    if f == 'c16cut':
        c16cut(*sys.argv[2:]); sys.exit()
    if f == 'score':
        score(np.load(OUT / f'{sys.argv[2]}.npy'), sys.argv[2])
    else:
        globals()[f]()
