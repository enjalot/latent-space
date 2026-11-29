"""Labels for the two E3 worlds (owner decision at the E3 gate, 2026-11-22): level 1 is an E3 cut as scored, level 2 and
the leaves are cut from the 2^18 centroids inside it. Everything nests: a 2^18 node is in exactly one leaf, sub-container
and container.

  python e3_world_labels.py thumbs           has_thumb per row (a non-empty span in the 256 px store)
  python e3_world_labels.py labels <w>       w = skel | dbal: L1 / L2 / leaf row labels, scored level 2
  python e3_world_labels.py pictures         8 pictures per leaf for both worlds (one pass over pca768)

Rules, fixed before the run (also in research/campaigns/hunt-tiles-20261122/e3-worlds.md):
  level 1   the E3 label arrays as scored: skel = work/e3/c18-L-skel-cos-p1q0-150-m16k.npy (147),
            dbal = work/e3/c18-D-map-bal-150-m16k.npy (138); sha256 recorded in each world's README
  level 2   inside each container, its live 2^18 nodes cut by mass-weighted 3D k-means on their mean map positions
            (sklearn KMeans, n_init = 2, random_state = 0, as E3's scored --l2-kmeans) into max(2, round(2049 * mass_c / N))
            parts; then the minimum-size merge: a sub-container under 0.3 x the mean sub-container size of the world joins
            the sub-container of the same container it shares the most 3D 15-NN edges with (the 2^18 graph), else the
            nearest centre in the same container; smallest first, into non-dwarfs only
  leaves    inside each sub-container, its 2^18 nodes cut by mass-weighted 3D k-means (n_init = 1, random_state = 0) into
            max(1, round(mass_s / 255)) parts, 255 = 19.3M / 75,661 (world-monet-v1-leaf16's mean leaf), capped at the
            node count; a leaf never crosses a sub-container
  pictures  per leaf, its 8 members nearest the leaf's mean PCA-768 vector (the exact sum of its 2^18 nodes' unit vectors),
            rows with a thumbnail first; a leaf with no thumbnailed member has no picture
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import hashlib, json, os, sys, time
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import regroup_c18 as R  # noqa: E402

M = R.M; OUT = CFG.cluster / 'work/e3w'; OUT.mkdir(parents=True, exist_ok=True)
CUTS = {'skel': 'c18-L-skel-cos-p1q0-150-m16k', 'dbal': 'c18-D-map-bal-150-m16k'}
WORLDS = {'skel': 'world-monet-v1-e3skel', 'dbal': 'world-monet-v1-e3dbal'}
LEAF_MEAN = 255.0; MIN_RATIO = 0.3


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def thumbs():
    p = OUT / 'has_thumb.npy'
    if p.exists():
        return np.load(p)
    POOL = CFG.monet_pool; SH = CFG.monet_shards; rows = np.load(M / 'rows.npy')
    sh = np.asarray(np.load(POOL / 'prov_shard_idx.npy', mmap_mode='r')[rows]).astype(np.int64); lr = np.asarray(np.load(POOL / 'prov_local_row.npy', mmap_mode='r')[rows]).astype(np.int64)
    has = np.zeros(len(rows), bool)
    for s in np.unique(sh):
        o = np.fromfile(SH / f'{s:04d}.offsets.u64', dtype='<u8').astype(np.int64); m = sh == s; has[m] = (o[lr[m] + 1] - o[lr[m]]) > 0
    np.save(p, has); log('thumbs', int((~has).sum()), 'rows without a thumbnail'); return has


def labels(w):
    t = time.monotonic(); f = R.OUT / f'{CUTS[w]}.npy'; sha = hashlib.sha256(f.read_bytes()).hexdigest()
    A = R.G('A18'); row1 = np.load(f).astype(np.int64); N = R.nodes18(); live = np.flatnonzero(N['mass'] > 0); total = N['mass'].sum()
    n1 = np.full(262144, -1, np.int64); n1[A] = row1; assert np.array_equal(n1[A], row1), 'level 1 is a union of 2^18 nodes'
    pos, mass = N['pos'], N['mass']
    # level 2
    n2 = np.full(262144, -1, np.int64); nxt = 0; parent = []
    for c in range(int(row1.max()) + 1):
        m = live[n1[live] == c]; kc = min(len(m), max(2, int(round(2049 * mass[m].sum() / total))))
        a, _ = R.kmeans3d(pos[m], mass[m], kc, seed=0, n_init=2); a = np.unique(a, return_inverse=True)[1]
        n2[m] = nxt + a; parent += [c] * (int(a.max()) + 1); nxt += int(a.max()) + 1
    parent = np.array(parent); k2 = nxt; size = np.bincount(n2[live], weights=mass[live], minlength=k2); thr = MIN_RATIO * size.mean()
    e, _, _ = R.map_graph(pos[live]); e = live[e]; same = n1[e[:, 0]] == n1[e[:, 1]]; e = e[same]
    cen = np.stack([np.bincount(n2[live], weights=pos[live, j] * mass[live], minlength=k2) for j in range(3)], 1) / np.maximum(size, 1e-9)[:, None]
    dw = [s for s in np.argsort(size) if size[s] < thr]; isd = np.zeros(k2, bool); isd[dw] = True; remap = np.arange(k2); merged = 0
    a_, b_ = n2[e[:, 0]], n2[e[:, 1]]; contact = {}
    for x, y in ((a_, b_), (b_, a_)):
        mk = isd[x] & ~isd[y]; kk, cnt = np.unique(x[mk] * k2 + y[mk], return_counts=True)
        for key, val in zip(kk, cnt):
            d, tg = divmod(int(key), k2)
            if val > contact.get(d, (0, -1))[0]:
                contact[d] = (val, tg)
    for d in dw:
        cands = np.flatnonzero((parent == parent[d]) & ~isd)
        if d in contact:
            remap[d] = contact[d][1]
        elif len(cands):
            remap[d] = cands[np.argmin(np.linalg.norm(cen[cands] - cen[d], axis=1))]
        else:
            continue                                           # a container of dwarfs only: kept as they are
        merged += 1
    n2[live] = np.unique(remap[n2[live]], return_inverse=True)[1]; k2 = int(n2[live].max()) + 1
    # leaves
    nl = np.full(262144, -1, np.int64); nxt = 0
    for s in range(k2):
        m = live[n2[live] == s]; parts = min(len(m), max(1, int(round(mass[m].sum() / LEAF_MEAN))))
        a = np.zeros(len(m), np.int64) if parts == 1 else np.unique(R.kmeans3d(pos[m], np.maximum(mass[m], 1e-9), parts, seed=0, n_init=1)[0], return_inverse=True)[1]
        nl[m] = nxt + a; nxt += int(a.max()) + 1
    L1, L2, LF = n1[A], n2[A], nl[A]; assert (L2 >= 0).all() and (LF >= 0).all()
    d = OUT / w; d.mkdir(exist_ok=True)
    for nm, arr in (('l1', L1), ('l2', L2), ('leaf', LF)):
        np.save(d / f'{nm}.i32.npy', arr.astype(np.int32))
    np.save(d / 'node-l2.npy', n2); np.save(d / 'node-leaf.npy', nl)
    lc = np.bincount(LF); sc = np.bincount(L2)
    info = dict(world=WORLDS[w], cut=CUTS[w], cut_sha256=sha, containers=int(L1.max()) + 1, sub_containers=k2, sub_dwarf_threshold=round(float(thr)), sub_merged=merged,
                sub_sizes=dict(min=int(sc.min()), median=int(np.median(sc)), max=int(sc.max())), leaves=int(len(lc)), leaf_sizes=dict(min=int(lc.min()), median=float(np.median(lc)), mean=round(float(lc.mean()), 1), max=int(lc.max()), over300_rows=round(float(lc[lc > 300].sum() / lc.sum()), 3)),
                seconds=round(time.monotonic() - t, 1))
    (d / 'labels.json').write_text(json.dumps(info, indent=1)); log('labels', json.dumps(info))
    R.score(L2, f'e3w-{w}-l2', meta=dict(level=2, nodes='2^18 inside the world\'s level-1 containers', world=WORLDS[w], rule='kmeans n_init=2 seed 0, merge < 0.3 x mean'))


def pictures():
    import scipy.sparse as sp
    has = thumbs(); S18 = R.G('S18'); A = R.G('A18'); rows = np.load(M / 'rows.npy'); X = np.load(M / 'pca768.f16.npy', mmap_mode='r'); n = len(A)
    arrs = {}
    for w in WORLDS:
        nl = np.load(OUT / w / 'node-leaf.npy'); ok = nl >= 0; k = int(nl.max()) + 1
        LV = R.groupsum(nl[ok], S18[ok], k); LV /= np.maximum(np.linalg.norm(LV, axis=1, keepdims=True), 1e-12); arrs[w] = (np.load(OUT / w / 'leaf.i32.npy').astype(np.int64), LV.astype(np.float32), np.empty(n, np.float32))
    CH = 1 << 20; t = time.monotonic()
    for a in range(0, n, CH):
        x = np.asarray(X[a:a + CH], np.float32)
        for w, (lf, LV, cs) in arrs.items():
            cs[a:a + len(x)] = np.einsum('nd,nd->n', x, LV[lf[a:a + len(x)]])
    for w, (lf, LV, cs) in arrs.items():
        cs = np.where(has, cs, cs - 10); o = np.lexsort((-cs, lf)); cnt = np.bincount(lf); st = np.r_[0, np.cumsum(cnt)]
        pick = {}                                    # pool rows; has is by position, so filter before mapping through rows
        for i in range(len(cnt)):
            seg = o[st[i]:st[i] + min(8, cnt[i])]; pick[i] = [int(rows[j]) for j in seg if has[j]]
        nopic = int(sum(1 for v in pick.values() if not v))
        (OUT / w / 'pictures.json').write_text(json.dumps({str(k): v for k, v in pick.items()}, separators=(',', ':')))
        info = json.loads((OUT / w / 'labels.json').read_text()); info.update(leaves_without_picture=nopic, rows_without_thumbnail=int((~has).sum())); (OUT / w / 'labels.json').write_text(json.dumps(info, indent=1))
        log('pictures', w, len(pick), 'leaves', nopic, 'without a picture', round(time.monotonic() - t), 's')


if __name__ == '__main__':
    {'thumbs': lambda: thumbs(), 'labels': lambda: labels(sys.argv[2]), 'pictures': pictures}[sys.argv[1]]()
