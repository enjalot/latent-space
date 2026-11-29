"""The two E3 worlds (owner decision at the E3 gate, 2026-11-22): monet_world.py's v1 recipe driven by the labels of
e3_world_labels.py instead of labels-l1 / labels-l2 / leaf-16. Parallel like monet_world104.py (interiors, sub-worlds and the
top level's slow reads in workers; MADV_RANDOM on the memmapped vectors).

  python monet_world_e3.py skel [--workers 7]     world-monet-v1-e3skel   (c18-L-skel-cos-p1q0-150-m16k, 147 containers)
  python monet_world_e3.py dbal [--workers 7]     world-monet-v1-e3dbal   (c18-D-map-bal-150-m16k, 138 containers)

Leaves are merged 2^18 centroids inside each sub-container (about leaf16 size), 4 pictures each from the leaf's 8 members
nearest its mean vector (thumbnailed rows only). Names here are the CLIP placeholders; the Haiku names are published later.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import os
os.environ.setdefault('OMP_NUM_THREADS', '1')
import argparse, json, mmap, sys, time
from multiprocessing import get_context
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import monet_world as mw  # noqa: E402

E3W = CFG.cluster / 'work/e3w'; WORLDS = {'skel': 'world-monet-v1-e3skel', 'dbal': 'world-monet-v1-e3dbal'}
TITLE = {'skel': 'E3 level 1: Leiden on 16K micro-cells over a cosine-weighted 3D skeleton of the 2^18 centroids (147 containers)',
         'dbal': 'E3 level 1: mass-weighted 3D k-means on the 2^18 centroids with map-aware balance (138 containers)'}
_inputs = mw.inputs


def inputs():
    if not mw._G:
        _inputs()
        for a in (mw._G['pca'], mw._G['clip']):
            m = getattr(a, '_mmap', None)
            if m is not None:
                m.madvise(mmap.MADV_RANDOM)
    return mw._G


mw.inputs = inputs
_CACHE = {}; _S = {}
_mean_clip, _mean_pca, _reps = mw.mean_clip, mw.mean_pca, mw.reps


def _key(pos):
    return (int(pos[0]), int(pos[-1]), len(pos))


def _stats(job):
    c, p, k, seed = job; return _key(p), dict(clip=_mean_clip(p), pca=_mean_pca(p), reps=_reps(p, k, seed), k=k, seed=seed)


def _cached_clip(pos):
    v = _CACHE.get(_key(pos)); return v['clip'] if v is not None else _mean_clip(pos)


def _cached_pca(pos):
    v = _CACHE.get(_key(pos)); return v['pca'] if v is not None else _mean_pca(pos)


def _cached_reps(pos, k, seed):
    v = _CACHE.get(_key(pos)); return v['reps'] if v is not None and v['k'] == k and v['seed'] == seed else _reps(pos, k, seed)


mw.mean_clip, mw.mean_pca, mw.reps = _cached_clip, _cached_pca, _cached_reps


def _subworld(c):
    S = _S; p, y, sub = S['subs'][c]; W = S['W']; name = S['name']; res2 = S['res2']; SW = W / 'sub' / str(c)
    ii = lambda s: {'bin': f'clusters/{s}.bin', 'meta': f'clusters/{s}.json', 'grid': res2[s]['grid'], 'leaves': res2[s]['leaves'], 'atlasPages': res2[s]['atlasPages'], 'atlasTiles': res2[s]['atlasTiles']}
    pname = mw.name_of(_mean_clip(p), S['T'], S['V'])[0]
    cl, mb, tb = mw.top_sub(SW, name, c, sub, p, y, lambda s, q: {'interior': ii(s)}, S['T'], S['V'], pname)
    mw.dump(SW / 'top.json', mw.doc(f'{name}-l2-{c}', f'sub-containers of container {c}', cl, len(p), 4, levels=3, parent={'world': name, 'id': int(c), 'label': pname, 'twins': S['twins'](c)}, leafLevel=18))
    return c, pname, mb, tb


def build(w, workers):
    name = WORLDS[w]; W = mw.ROOT / name; assert not (W / 'top.json').exists(), f'{name} exists: nothing is overwritten'
    T, V = mw.namer(); G = inputs(); n = len(G['rows']); t = time.monotonic(); D = E3W / w; info = json.loads((D / 'labels.json').read_text())
    P = np.load(mw.M / 'map' / 'coords3d.f32.npy'); L1 = np.load(D / 'l1.i32.npy'); L2 = np.load(D / 'l2.i32.npy'); leaf = np.load(D / 'leaf.i32.npy')
    pictures = {int(k): v for k, v in json.loads((D / 'pictures.json').read_text()).items()}
    other = 'dbal' if w == 'skel' else 'skel'
    tw16 = mw.twins(L1.astype(np.int64), np.load(mw.M / 'labels-l1.i32.npy').astype(np.int64)); two = mw.twins(L1.astype(np.int64), np.load(E3W / other / 'l1.i32.npy').astype(np.int64))
    twins = lambda c: {'world-monet-v1-leaf16': int(tw16[c]), WORLDS[other]: int(two[c])}
    gr1 = mw.groups_of(L1); res2 = {}; subs = {}; jobs = []
    for c, p in gr1:
        y = mw.cubify(P[p].astype(np.float64)); sub = mw.groups_of(L2[p]); subs[c] = (p, y, sub)
        for s, q in sub:
            lq = leaf[p[q]]; jobs.append((s, p[q], y[q], lq, {int(l): pictures[int(l)] for l in np.unique(lq)}, W / 'sub' / str(c)))
    jobs.sort(key=lambda j: -len(j[1])); log = mw.log
    with get_context('fork').Pool(workers) as pool:
        for r in pool.imap_unordered(mw.interior_v1, jobs, chunksize=2):
            res2[r['id']] = r
            if len(res2) % 200 == 0:
                log(name, 'sub-container interiors', len(res2), '/', len(jobs), round(time.monotonic() - t), 's')
    _S.update(subs=subs, res2=res2, W=W, name=name, T=T, V=V, twins=twins); ylab = {}; mb2 = tb2 = 0
    with get_context('fork').Pool(workers) as pool:
        for c, pname, mb, tb in pool.imap_unordered(_subworld, [c for c, _ in sorted(gr1, key=lambda g: -len(g[1]))]):
            ylab[c] = pname; mb2 += mb; tb2 += tb
            if len(ylab) % 20 == 0:
                log(name, 'sub-worlds', len(ylab), '/', len(gr1), round(time.monotonic() - t), 's')
    with get_context('fork').Pool(workers) as pool:
        for key, val in pool.imap_unordered(_stats, [(c, p, 64, mw.SEED + int(c)) for c, p in gr1]):
            _CACHE[key] = val

    def extra1(c, p):
        sm = mw.shape_meta(c, P[p], W)
        return {'interior': {'bin': f'clusters/{c}.bin', 'meta': f'clusters/{c}.json', 'grid': sm['grid'], 'leaves': len(subs[c][2]), 'atlasPages': 0, 'atlasTiles': 0},
                'subworld': f'{name}/sub/{c}', 'subCount': len(subs[c][2]), 'twins': twins(c)}
    cl, mb, tb = mw.top_doc(W, name, gr1, P, lambda m: m * 2 - 1, name, n, extra1, 8, T, V, seed=mw.SEED)
    for x in cl:
        x['label'] = ylab[x['id']]; x['labels'] = [ylab[x['id']]] + [v for v in x['labels'] if v != ylab[x['id']]][:2]
    mw.dump(W / 'top.json', mw.doc(f'{name}-l1', TITLE[w] + ' › ~2,049 sub-containers (3D k-means inside) › leaves of merged 2^18 centroids · the chained map', cl, n, 8, levels=3, leafLevel=18))
    stats = dict(world=name, containers=len(cl), subContainers=len(res2), leaves=int(sum(r['leaves'] for r in res2.values())), atlasBytes=int(sum(r['atlasBytes'] for r in res2.values())),
                 atlasTiles=int(sum(r['atlasTiles'] for r in res2.values())), mosaicBytes=mb + mb2, topAtlasBytes=tb + tb2, leafMedian=float(np.median([r['leafMedian'] for r in res2.values()])),
                 rowsInLeavesOver300=float(np.average([r['over300'] for r in res2.values()], weights=[r['count'] for r in res2.values()])), seconds=round(time.monotonic() - t))
    (D / 'build.json').write_text(json.dumps(stats, indent=1)); readme(W, w, info, stats); log(name, 'done', stats)


def readme(W, w, info, stats):
    (W / 'README.md').write_text(f"""# {W.name}: an E3 world for the cluster prototype

Made by `latent-hunt-lab-tiles/pipeline/cluster/monet_world_e3.py {w}` (branch `tiles-20261122`; monet_world.py's v1 recipe
driven by `e3_world_labels.py`), owner decision at the E3 gate, 2026-11-22. Same format as `../world-monet-v1-leaf16/README.md`
(levels 3: containers > sub-containers > leaves). Differences:

- **Level 1**: `{info['cut']}` from E3, exactly the scored array
  (`{CFG.host}:{CFG.cluster}/work/e3/{info['cut']}.npy`, sha256 `{info['cut_sha256']}`), {info['containers']} containers.
- **Level 2**: inside each container, its 2^18 centroids by mass-weighted 3D k-means on map position (n_init 2, seed 0),
  max(2, round(2049 x share)) parts, then sub-containers under 0.3 x the mean size ({info['sub_dwarf_threshold']:,} images) merged
  into their most-touching neighbour in the same container ({info['sub_merged']} merged): {info['sub_containers']} sub-containers,
  {info['sub_sizes']['min']:,} / {info['sub_sizes']['median']:,} / {info['sub_sizes']['max']:,} images (min / median / max).
- **Leaves**: 2^18 centroids merged inside each sub-container by 3D k-means into round(mass / 255) parts:
  {info['leaves']:,} leaves, median {info['leaf_sizes']['median']:.0f} images; 4 pictures each from its 8 members nearest
  the leaf's mean vector, thumbnailed rows only ({info.get('leaves_without_picture', '?')} leaves without a picture).
- **Twins**: world-monet-v1-leaf16 and the other E3 world (the cluster sharing most images).
- Labels: `{CFG.host}:{CFG.cluster}/work/e3w/{w}/` (l1 / l2 / leaf row labels in rows.npy order).
- Build: {stats['seconds']} s wall.
""")


def publish(w):
    """Haiku names (naming runs e3w-<w>-l1 / -l2) into proto-aux/names/<world>[/sub/<c>]/names.json, as publish_monet.py;
    a sub-world's names carry its container's name as parent, and the sub-world's parent label is set to it."""
    NAMING = CFG.naming; AUX = mw.ROOT / 'proto-aux' / 'names'; name = WORLDS[w]; W = mw.ROOT / name
    def run(r):
        j = json.loads((NAMING / r / 'names.json').read_text()); return {g['id']: g for g in j['groups']}, j.get('models')
    def write(world, top, names, models, parent=None):
        out = dict(version=2, models=models, cores=[], clusters=[dict(name=(names.get(c['id']) or {}).get('name') or c['label'], description=(names.get(c['id']) or {}).get('description') or '', named=0, cores=[]) for c in top['clusters']])
        if parent:
            out['parent'] = parent
        d = AUX / world; d.mkdir(parents=True, exist_ok=True); (d / 'names.json').write_text(json.dumps(out, separators=(',', ':')))
        return sum(1 for c in top['clusters'] if not (names.get(c['id']) or {}).get('name'))
    l1, m1 = run(f'e3w-{w}-l1'); l2, m2 = run(f'e3w-{w}-l2'); top = json.loads((W / 'top.json').read_text()); miss = write(name, top, l1, m1); miss2 = 0
    for c in top['clusters']:
        f = W / 'sub' / str(c['id']) / 'top.json'; sub = json.loads(f.read_text()); pn = (l1.get(c['id']) or {}).get('name') or c['label']
        sub['parent']['label'] = pn; f.write_text(json.dumps(sub, separators=(',', ':'))); miss2 += write(f"{name}/sub/{c['id']}", sub, l2, m2, parent=pn)
    mw.log(name, 'names published; containers missing', miss, 'sub-containers missing', miss2)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('w'); ap.add_argument('--workers', type=int, default=7); ap.add_argument('--publish', action='store_true'); a = ap.parse_args()
    publish(a.w) if a.publish else build(a.w, a.workers)
