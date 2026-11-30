"""MONET worlds of all 103.6M world images (plan latent-labs/guides/plan-monet-100m-world-20261119.md, N10).

  python monet_world104.py v2 18 [--workers 12]   world-monet-104m-leaf18: Leiden ~150 > ~2,048 > 2^18 centroid leaves (~400 images)
  python monet_world104.py v2 20 [--workers 12]   world-monet-104m-leaf20: the same containers, 2^20 leaves (~100 images); shares
                                                  leaf18's mosaics and top atlases (identical containers and sub-containers)
  python monet_world104.py travel                 C8's travel_median / spread / home into every container record

monet_world.py's v1 recipe, unchanged, on the ruler's 104M build
(<ruler_n>/, read only). Differences from the 19.3M worlds:
- rows in clusters/<id>.bin are GLOBAL MONET rows (pool-20m [0, 19,344,847), then pool-complement-88m), not pool rows;
- thumbnails come from the full 256px store through the global key (prov_shard_idx / prov_local_row of pool then
  complement; shard ids are global, 0..10,879); a row with a zero-length span is never a leaf picture;
- vectors are the build's PCA-768 (n1.Pop, storage order) and CLIP-512 from pool or complement by global row;
- no twins with the 19.3M worlds (different rows); twins between leaf18 and leaf20 are the same container ids.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import os
os.environ.setdefault('OMP_NUM_THREADS', '1')
import argparse, json, mmap, sys, time
from multiprocessing import get_context
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.path.insert(0, str(CFG.basemap))
import monet_world as mw  # noqa: E402

N = CFG.ruler_n
NPOOL = 19344847
mw.M = N
mw.PER_LEAF = int(os.environ.get('MONET104_PER_LEAF', '4'))  # pictures per leaf (the plan's cap if the CPU or bundle budget needs it)


def _random(*arrs):
    """MADV_RANDOM on memmapped arrays: these are read a few rows at a time, and readahead turned each 2 KB row into ~128 KB."""
    for a in arrs:
        m = getattr(a, '_mmap', None)
        if m is not None:
            m.madvise(mmap.MADV_RANDOM)


class Vecs:
    """PCA-768 of world rows by storage position (sorted index arrays), read in place through the build's reader."""
    def __init__(self):
        try:
            from experiments.ruler_20261109 import n1
        except ImportError:
            sys.path.insert(0, str(CFG.basemap / 'research/campaigns/2026-11_recipe'))
            from ruler_20261109 import n1
        self.p = n1.Pop(); _random(self.p.head, self.p.tail, self.p.B, self.p.C)

    def __getitem__(self, pos):
        return self.p[np.asarray(pos)]


class Clip:
    """CLIP-512 by global row (sorted arrays)."""
    def __init__(self):
        self.a = np.load(mw.POOL / 'clip512.f32.npy', mmap_mode='r'); self.b = np.load(f'{CFG.monet_complement}/clip512.f32.npy', mmap_mode='r'); _random(self.a, self.b)

    def __getitem__(self, r):
        r = np.asarray(r); m = r < NPOOL; out = np.empty((len(r), 512), np.float32)
        if m.any():
            out[m] = self.a[r[m]]
        if (~m).any():
            out[~m] = self.b[r[~m] - NPOOL]
        return out


def inputs():
    if not mw._G:
        mw._G['rows'] = np.load(N / 'rows.npy'); mw._G['pca'] = Vecs(); mw._G['clip'] = Clip()
    return mw._G


class Thumbs(mw.Thumbs):
    def __init__(self):
        from lsvoxel.monet_thumbs import MonetThumbStore
        try:
            from experiments.ruler_20261109 import n1
        except ImportError:
            sys.path.insert(0, str(CFG.basemap / 'research/campaigns/2026-11_recipe'))
            from ruler_20261109 import n1
        self.s = MonetThumbStore(); self.sh, self.lr = n1.global_prov()


mw.inputs = inputs; mw.Thumbs = Thumbs


def doc(name, title, clusters, n, mos_grid, **kw):
    d = mw.doc(name, title, clusters, n, mos_grid, **kw); d['dataset'] = 'monet-104m'; d['rows'] = 'global MONET rows (pool then complement)'; return d


_S = {}; _CACHE = {}
_mean_clip, _mean_pca, _reps = mw.mean_clip, mw.mean_pca, mw.reps


def _key(pos):
    return (int(pos[0]), int(pos[-1]), len(pos))


def _stats(job):
    """One container's mean CLIP, mean PCA and 64 representatives (top_doc's three slow reads), computed in a worker."""
    c, p, k, seed = job; return _key(p), dict(clip=_mean_clip(p), pca=_mean_pca(p), reps=_reps(p, k, seed), k=k, seed=seed)


def _cached_clip(pos):
    v = _CACHE.get(_key(pos)); return v['clip'] if v is not None else _mean_clip(pos)


def _cached_pca(pos):
    v = _CACHE.get(_key(pos)); return v['pca'] if v is not None else _mean_pca(pos)


def _cached_reps(pos, k, seed):
    v = _CACHE.get(_key(pos)); return v['reps'] if v is not None and v['k'] == k and v['seed'] == seed else _reps(pos, k, seed)


mw.mean_clip, mw.mean_pca, mw.reps = _cached_clip, _cached_pca, _cached_reps


def _subworld(c):
    """A container's sub-world (as build_v1's per-container block): its sub-containers' top.json, mosaics and top atlas."""
    S = _S; p, y, sub = S['subs'][c]; W = S['W']; name = S['name']; res2 = S['res2']; SW = W / 'sub' / str(c); ROOT = mw.ROOT; mb = tb = 0
    ii = lambda s: {'bin': f'clusters/{s}.bin', 'meta': f'clusters/{s}.json', 'grid': res2[s]['grid'], 'leaves': res2[s]['leaves'], 'atlasPages': res2[s]['atlasPages'], 'atlasTiles': res2[s]['atlasTiles']}
    if S['share']:
        src = ROOT / 'world-monet-104m-leaf18' / 'sub' / str(c); old = json.loads((src / 'top.json').read_text())
        for f in ('mosaic', 'top-atlas.webp'):
            if not (SW / f).exists():
                os.symlink(src / f, SW / f)
        byid = {x['id']: x for x in old['clusters']}; cl = [dict(byid[s], interior=ii(s)) for s, _ in sub]; pname = old['parent']['label']
    elif (SW / 'top.json').exists() and (SW / 'top-atlas.webp').exists():  # finished by an earlier run: keep it, refresh the interiors
        old = json.loads((SW / 'top.json').read_text()); cl = [dict(x, interior=ii(x['id'])) for x in old['clusters']]; pname = old['parent']['label']
    else:
        pname = mw.name_of(_mean_clip(p), S['T'], S['V'])[0]
        cl, mb, tb = mw.top_sub(SW, name, c, sub, p, y, lambda s, q: {'interior': ii(s)}, S['T'], S['V'], pname)
    mw.dump(SW / 'top.json', doc(f'monet-104m-l2-{c}', f'sub-containers of container {c}', cl, len(p), 4, levels=3, parent={'world': name, 'id': int(c), 'label': pname, 'twins': {S['other']: int(c)}}, leafLevel=int(S['b'])))
    return c, pname, mb, tb


def build(b, workers):
    b = str(b); name = f'world-monet-104m-leaf{b}'; other = f'world-monet-104m-leaf{"20" if b == "18" else "18"}'; ROOT = mw.ROOT; W = ROOT / name
    T, V = mw.namer(); G = inputs(); n = len(G['rows']); t = time.monotonic()
    P = np.load(N / 'map' / 'coords3d.f32.npy'); L1 = np.load(N / 'labels-l1.i32.npy'); L2 = np.load(N / 'labels-l2.i32.npy'); leaf = np.load(N / f'leaf-{b}.i32.npy')
    pictures = {d['id']: d['pictures'] for d in json.loads((N / f'leaves-{b}.json').read_text())['leaf']}
    share = b == '20' and (ROOT / 'world-monet-104m-leaf18' / 'top.json').exists()
    gr1 = mw.groups_of(L1); res2 = {}; subs = {}; jobs = []
    for c, p in gr1:
        y = mw.cubify(P[p].astype(np.float64)); sub = mw.groups_of(L2[p]); subs[c] = (p, y, sub)
        for s, q in sub:
            lq = leaf[p[q]]; jobs.append((s, p[q], y[q], lq, {int(l): pictures[int(l)] for l in np.unique(lq)}, W / 'sub' / str(c)))  # only this sub-container's leaves
    jobs.sort(key=lambda j: -len(j[1])); log = mw.log
    with get_context('fork').Pool(workers) as pool:
        for r in pool.imap_unordered(mw.interior_v1, jobs):
            res2[r['id']] = r
            if len(res2) % 100 == 0:
                log(name, 'sub-container interiors', len(res2), '/', len(jobs), round(time.monotonic() - t), 's')
    mb2 = tb2 = 0; ylab = {}
    # sub-worlds in parallel over containers (each writes only its own sub/<c>/): the serial loop was ~4.5 min per container
    _S.update(subs=subs, res2=res2, W=W, name=name, other=other, share=share, T=T, V=V, b=b)
    with get_context('fork').Pool(workers) as pool:
        for c, pname, mb, tb in pool.imap_unordered(_subworld, [c for c, _ in gr1]):
            ylab[c] = pname; mb2 += mb; tb2 += tb
            if len(ylab) % 10 == 0:
                log(name, 'sub-worlds', len(ylab), '/', len(gr1), round(time.monotonic() - t), 's')

    def extra1(c, p):
        sm = mw.shape_meta(c, P[p], W)
        return {'interior': {'bin': f'clusters/{c}.bin', 'meta': f'clusters/{c}.json', 'grid': sm['grid'], 'leaves': len(subs[c][2]), 'atlasPages': 0, 'atlasTiles': 0},
                'subworld': f'{name}/sub/{c}', 'subCount': len(subs[c][2]), 'twins': {other: int(c)}}
    if share:
        old = json.loads((ROOT / 'world-monet-104m-leaf18' / 'top.json').read_text())
        for f in ('mosaic', 'top-atlas.webp'):
            if not (W / f).exists():
                os.symlink(ROOT / 'world-monet-104m-leaf18' / f, W / f)
        d1 = dict(gr1); cl = [dict(x, **extra1(x['id'], d1[x['id']])) for x in old['clusters']]; mb = tb = 0
    else:
        with get_context('fork').Pool(workers) as pool:
            for key, val in pool.imap_unordered(_stats, [(c, p, 64, mw.SEED + int(c)) for c, p in gr1]):
                _CACHE[key] = val
        log(name, 'top-level stats', len(_CACHE), round(time.monotonic() - t), 's')
        cl, mb, tb = mw.top_doc(W, name, gr1, P, lambda m: m * 2 - 1, name, n, extra1, 8, T, V, seed=mw.SEED)
        for x in cl:
            x['label'] = ylab[x['id']]; x['labels'] = [ylab[x['id']]] + [v for v in x['labels'] if v != ylab[x['id']]][:2]
    mw.dump(W / 'top.json', doc('monet-104m-l1', f'MONET 103.6M · Leiden over centroids (~150 containers > ~2,048 sub-containers > 2^{b} centroid leaves) · chain c20-18-15 with N6 at the top', cl, n, 8, levels=3, leafLevel=int(b)))
    stats = dict(world=name, containers=len(cl), subContainers=len(res2), leaves=int(sum(r['leaves'] for r in res2.values())), atlasBytes=int(sum(r['atlasBytes'] for r in res2.values())),
                 atlasTiles=int(sum(r['atlasTiles'] for r in res2.values())), mosaicBytes=mb + mb2, topAtlasBytes=tb + tb2,
                 leafMedian=float(np.median([r['leafMedian'] for r in res2.values()])), rowsInLeavesOver300=float(np.average([r['over300'] for r in res2.values()], weights=[r['count'] for r in res2.values()])),
                 seconds=time.monotonic() - t, sharedWith='world-monet-104m-leaf18' if share else None)
    mw.dump(mw.WORK / f'build-104m-{b}.json', stats); readme(W, b); log(name, 'done', stats)


def readme(W, b):
    (W / 'README.md').write_text(f"""# {W.name}: all 103.6M MONET world images for the cluster prototype

Made by `latent-hunt-lab/pipeline/cluster/monet_world104.py` (the v1 recipe of `monet_world.py`) from the ruler build in
`{CFG.host}:{CFG.ruler_n}/` (plan `latent-labs/guides/plan-monet-100m-world-20261119.md`).
Same format as `../world-monet-v1-leaf18/README.md` (levels 3: containers > sub-containers > centroid leaves), except:

- `top.json` `dataset: "monet-104m"`: rows in `clusters/<id>.bin` are **global MONET rows** (pool-20m rows [0, 19,344,847),
  then pool-complement-88m), and thumbnails are refs into the full 256px store (`proto-aux/<world>/refs/<id>.bin`, MONET layout;
  shard ids are global, 0..10,879). The 100,000 held-out "new image" rows and the held, sealed and query-role rows are in no world.
- Leaves are 2^{b} centroid leaves (`n/monet-104m/leaves-{b}.json`), 4 pictures each (members nearest the leaf's mean vector);
  rows whose thumbnail failed to decode (zero-length span) are never pictures.
- `twins`: the same container in the other leaf size (`world-monet-104m-leaf{'20' if b == '18' else '18'}`). No twins with the 19.3M worlds.
- Names: CLIP ViT-B/32 text against mean CLIP vectors, as the 19.3M worlds.
""")


def add_travel():
    t = json.loads((N / 'scores' / 'travel.json').read_text())['cells']
    per = {k: {x['id']: {f: round(float(x[f]), 4) for f in ('travel_median', 'spread', 'home')} for x in t[k]['per_container']} for k in t}
    note = 'travel_median, spread, home: C8 of the hunt MONET plan on the 104M map (n/monet-104m/scores/travel.json; {cell}); in container spacings'

    def patch(f, cell):
        d = json.loads(f.read_text())
        for x in d['clusters']:
            x.update(per[cell][x['id']])
        d['travel'] = note.format(cell=cell); mw.dump(f, d)
    for b in ('18', '20'):
        W = mw.ROOT / f'world-monet-104m-leaf{b}'; patch(W / 'top.json', 'chain/leiden150')
        for SW in sorted((W / 'sub').iterdir()):
            patch(SW / 'top.json', 'chain/leiden2048')
    mw.log('travel fields added')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('what'); ap.add_argument('arg', nargs='?'); ap.add_argument('--workers', type=int, default=12); a = ap.parse_args()
    if a.what == 'v2':
        build(a.arg, a.workers)
    elif a.what == 'travel':
        add_travel()
