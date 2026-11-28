"""2D centroid-chain map of the 103.6M MONET world (the 104M build's own vectors, centroids, assignments and queries;
only positions are new).

  $PY base.py top        2D UMAP (cosine, 15 neighbours, min_dist 0.1, seed 0, spectral init) of the 2^15 centroids
  $PY base.py chain      2^18 against their 15 nearest 2^15, 2^20 against their 15 nearest 2^18 (radius 0.45), the
                         build's own parent lists (graphs.npz par18_15 / par20_18)
  $PY base.py rows       every row against its exact 15 nearest 2^20 (top15-20) by micro_source10 (basemap.recipe.place)
  $PY base.py rooms      surgery rooms (mass-weighted k-means over the 2^20 positions, ~10,000 rows each, as the frozen
                         round 6 settings' target_room_size) and display clusters (same rule, k = 1,790 as the 3D 104M
                         world); then one scale factor so the median room radius equals the 3D 19.3M map's (0.2306), so
                         round 6's distances mean the same in room radii
  $PY base.py score      GPU: wider score (15 / 100 / 400 / 2,000 / 10,000) and B15 on the build's 4,096 queries against
                         its exact top 0.1% (103,649), for the 2D map and the 3D map (layer.f32), same scorer
                         (basemap.recipe.score.score_map); the 3D row also checked against the build's scores.json

Writes /data2/hunt-lab/hexmap/world104/work/base/.
"""
import json, os, sys, time
from pathlib import Path

os.environ.setdefault('OMP_NUM_THREADS', '24')
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from w104 import N, WORK, THREADS, log, jdump, Pop, lease  # noqa: E402

B = WORK / 'base'; B.mkdir(parents=True, exist_ok=True)
UMAP_KW = dict(n_neighbors=15, min_dist=0.1)
ROOM_RAD_3D = 0.2306          # median room radius of the 3D 19.3M map the round 6 constants were set on (t0 rooms_t0.npz)
K_CLUSTERS = 1790             # the 3D 104M world (world-monet-104m-voronoi-flat)
TARGET_ROOM = 10000           # frozen-settings-r6-outskirts.json target_room_size


def cent(l):
    return np.load(N / 'levels' / str(l) / 'centroids.npy', mmap_mode='r')


def cmd_top():
    import umap
    if (B / 'w15_raw.npy').exists():
        log('top exists'); return
    C15 = np.asarray(cent(15), np.float32); t = time.monotonic()
    W = umap.UMAP(n_components=2, metric='cosine', random_state=0, init='spectral', **UMAP_KW).fit_transform(C15)
    np.save(B / 'w15_raw.npy', W.astype(np.float64)); log(f'top: {time.monotonic() - t:.0f}s')


def cmd_chain():
    from basemap.recipe.place import chain_step
    W15 = np.load(B / 'w15_raw.npy'); G = np.load(N / 'graphs.npz'); t = time.monotonic()
    W18 = chain_step(cent(18), cent(15), W15, G['par18_15'][:, :15], rfrac=0.45, K=15); log(f'chain 2^18: {time.monotonic() - t:.0f}s')
    W20 = chain_step(cent(20), cent(18), W18, G['par20_18'][:, :15], rfrac=0.45, K=15); log(f'chain 2^20: {time.monotonic() - t:.0f}s')
    assert np.isfinite(W20).all() and W20.shape[1] == 2
    np.save(B / 'w18_raw.npy', W18); np.save(B / 'w20_raw.npy', W20)


def cmd_rows():
    from basemap.recipe.place import place_all
    W20 = np.load(B / 'w20_raw.npy'); C20 = np.asarray(cent(20), np.float32); I = np.load(N / 'top15-20.i32.npy', mmap_mode='r'); pop = Pop()
    assert pop.n == len(I); t = time.monotonic()
    R = place_all(I, lambda s: pop.read(int(s[0]), int(s[-1]) + 1), W20, C20, {}, threads=THREADS)
    assert np.isfinite(R).all() and R.shape == (pop.n, 2)
    np.save(B / 'pos_raw.f32.npy', R.astype(np.float32)); log(f'rows placed: {time.monotonic() - t:.0f}s')
    jdump(B / 'rows.json', dict(rows=int(pop.n), seconds=round(time.monotonic() - t, 1), threads=THREADS))


def cmd_rooms():
    from basemap.recipe.rooms import cut_rooms_kmeans, room_stats
    W20 = np.load(B / 'w20_raw.npy'); n = len(np.load(N / 'rows.npy', mmap_mode='r'))
    p = B / 'c20_mass.i64.npy'
    if not p.exists():
        I0 = np.empty(n, np.int32); I = np.load(N / 'top15-20.i32.npy', mmap_mode='r')
        for a in range(0, n, 1 << 24):
            I0[a:a + (1 << 24)] = I[a:a + (1 << 24), 0]
        np.save(B / 'c20_of_row.i32.npy', I0); np.save(p, np.bincount(I0, minlength=len(W20)).astype(np.int64))
    mass = np.load(p); t = time.monotonic(); P3 = np.c_[W20, np.zeros(len(W20))]
    k_rooms = int(round(n / TARGET_ROOM))
    node_room, _ = cut_rooms_kmeans(P3, mass, k_rooms, seed=0); log(f'rooms ({k_rooms}): {time.monotonic() - t:.0f}s')
    rmass, rcen, rrad = room_stats(P3, mass, node_room, k_rooms)
    node_cl, _ = cut_rooms_kmeans(P3, mass, K_CLUSTERS, seed=0); log(f'clusters ({K_CLUSTERS}): {time.monotonic() - t:.0f}s')
    cmass, ccen, crad = room_stats(P3, mass, node_cl, K_CLUSTERS)
    s = float(ROOM_RAD_3D / np.median(rrad))
    W15 = np.load(B / 'w15_raw.npy') * s; W18 = np.load(B / 'w18_raw.npy') * s; W20s = W20 * s
    np.save(B / 'w15.npy', W15); np.save(B / 'w18.npy', W18); np.save(B / 'w20.npy', W20s)
    np.savez(B / 'rooms.npz', c20_mass=mass, node_room=node_room, rmass=rmass, rcen=rcen[:, :2] * s, rrad=rrad * s)
    np.savez(B / 'clusters.npz', node_cl=node_cl, cmass=cmass, ccen=ccen[:, :2] * s, crad=crad * s)
    pos = np.load(B / 'pos_raw.f32.npy', mmap_mode='r'); out = np.lib.format.open_memmap(B / 'pos.f32.npy', mode='w+', dtype=np.float32, shape=pos.shape)
    for a in range(0, len(pos), 1 << 24):
        out[a:a + (1 << 24)] = pos[a:a + (1 << 24)] * np.float32(s)
    out.flush(); del out
    rec = dict(scale_to_3d_room_radius=s, k_rooms=k_rooms, room_mass=dict(median=float(np.median(rmass)), min=float(rmass.min()), max=float(rmass.max())),
               k_clusters=K_CLUSTERS, cluster_mass=dict(median=float(np.median(cmass)), min=float(cmass.min()), max=float(cmass.max()), p05=float(np.percentile(cmass, 5)), p95=float(np.percentile(cmass, 95))),
               cluster_radius_median=float(np.median(crad) * s), centroids_without_rows=int((mass == 0).sum()), c20_mass=dict(median=float(np.median(mass[mass > 0])),
               p95=float(np.percentile(mass[mass > 0], 95)), max=int(mass.max())), seconds=round(time.monotonic() - t, 1))
    jdump(B / 'rooms.json', rec); log('rooms', json.dumps(rec))


def cmd_score():
    import torch
    from basemap.recipe.score import score_map, summarize
    qpos = np.load(N / 'queries-pos.npy'); true = np.load(N / 'true-top.i32.npy', mmap_mode='r')
    out = {}
    g = lease('score', need_mib=12000)
    try:
        torch.backends.cuda.matmul.allow_tf32 = False
        for nm, f in (('2d', B / 'pos.f32.npy'), ('3d', N / 'map' / 'layer.f32.npy')):
            t = time.monotonic(); P = np.load(f, mmap_mode='r')
            P3 = np.zeros((len(P), 3), np.float32)
            for a in range(0, len(P), 1 << 24):
                P3[a:a + (1 << 24), :P.shape[1]] = P[a:a + (1 << 24)]
            sc = score_map(P3, qpos, true); del P3
            np.savez(B / f'score-{nm}.npz', **sc); out[nm] = summarize(sc); log(nm, out[nm], f'{time.monotonic() - t:.0f}s')
    finally:
        g.release()
    out['3d_recorded_chain_exact'] = json.loads((N / 'scores.json').read_text())['maps']['chain-exact']
    jdump(B / 'score.json', out)


def score_cpu(P, qpos, true, ks=(15, 100, 400, 2000, 10000), workers=24):
    """Same definitions as basemap.recipe.score.score_map (own row excluded; wide@k = share of the k nearest map rows in the
    true top 0.1%; B15 = share of the 15 nearest in the true top 15), with an exact cKDTree on the CPU."""
    from scipy.spatial import cKDTree
    t = time.monotonic(); tree = cKDTree(np.asarray(P, np.float64), balanced_tree=False, compact_nodes=False); log(f'tree {time.monotonic() - t:.0f}s')
    K = max(ks) + 1; wide = np.zeros((len(qpos), len(ks)), np.float32); b15 = np.zeros(len(qpos), np.float32)
    for a in range(0, len(qpos), 256):
        q = qpos[a:a + 256]; _, I = tree.query(np.asarray(P[q], np.float64), k=K, workers=workers)
        tt = np.asarray(true[a:a + 256])
        for j in range(len(q)):
            nb = I[j][I[j] != q[j]][:K - 1]; hit = np.isin(nb, tt[j]); c = np.cumsum(hit)
            wide[a + j] = [c[k - 1] / k for k in ks]; b15[a + j] = np.isin(nb[:15], tt[j, :15]).mean()
    return {**{f'wide{k}': round(100.0 * float(wide[:, i].mean()), 2) for i, k in enumerate(ks)}, 'B15': round(100.0 * float(b15.mean()), 2), 'n_queries': int(len(qpos))}


def cmd_score_cpu():
    qpos = np.load(N / 'queries-pos.npy'); true = np.load(N / 'true-top.i32.npy', mmap_mode='r'); out = {}
    for nm, f in (('2d', B / 'pos.f32.npy'), ('3d', N / 'map' / 'layer.f32.npy')):
        t = time.monotonic(); out[nm] = score_cpu(np.load(f), qpos, true); log(nm, out[nm], f'{time.monotonic() - t:.0f}s')
    out['3d_recorded_chain_exact'] = json.loads((N / 'scores.json').read_text())['maps']['chain-exact']
    jdump(B / 'score-cpu.json', out)


if __name__ == '__main__':
    {'top': cmd_top, 'chain': cmd_chain, 'rows': cmd_rows, 'rooms': cmd_rooms, 'score': cmd_score, 'score-cpu': cmd_score_cpu}[sys.argv[1]]()
