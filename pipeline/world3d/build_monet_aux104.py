"""Sidecars for the 104M MONET worlds (world-monet-104m-leaf18, -leaf20 and their sub-worlds): build_monet_aux.py's formats,
with two inputs changed: thumbnail refs use the global key (pool then complement provenance; shard ids 0..10,879 of the
full 256px store, already served at <lan_data>monet-thumbs256/), and map points come from the 104M build
(n/monet-104m: map/coords3d, labels-l1, labels-l2, storage order).

Usage: <python> build_monet_aux104.py world-monet-104m-leaf18 [world-monet-104m-leaf20]
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, os, sys
from multiprocessing import get_context
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.path.insert(0, str(CFG.basemap))
import build_monet_aux as A  # noqa: E402

N = CFG.ruler_n
A.M = N
_P = {}


def prov():
    if not _P:
        try:
            from experiments.ruler_20261109 import n1
        except ImportError:
            sys.path.insert(0, str(CFG.basemap / 'research/campaigns/2026-11_recipe'))
            from ruler_20261109 import n1
        _P['sh'], _P['lr'] = n1.global_prov()
    return _P['sh'], _P['lr']


def refs(world):
    top = json.loads((A.ROOT / world / 'top.json').read_text()); out = A.AUX / world / 'refs'; out.mkdir(parents=True, exist_ok=True); sh, lr = prov(); total = 0; missing = 0
    for c in top['clusters']:
        if c.get('subworld'):
            continue
        n = json.loads((A.ROOT / world / c['interior']['meta']).read_text())['count']; rows = np.fromfile(A.ROOT / world / c['interior']['bin'], dtype='<u4', count=n).astype(np.int64)
        s = sh[rows].astype(np.int64); l = lr[rows].astype(np.int64); off = np.zeros(n, np.int64); ln = np.zeros(n, np.int64)
        for u in np.unique(s):
            m = s == u; o = A.offsets(int(u)); off[m] = o[l[m]]; ln[m] = o[l[m] + 1] - o[l[m]]
        assert off.max() < 2 ** 32 and ln.max() < 65536 and s.max() < 65536
        missing += int((ln == 0).sum())
        with open(out / f"{c['id']}.bin", 'wb') as f:
            f.write(off.astype('<u4').tobytes()); f.write(ln.astype('<u2').tobytes()); f.write(s.astype('<u2').tobytes())
        total += n
    return dict(images=total, no_thumbnail=missing)


def world_points(world, top):
    if '/sub/' not in world:
        P = np.load(N / 'map' / 'coords3d.f32.npy').astype(np.float64); lab = np.load(N / 'labels-l1.i32.npy')
        idx = np.full(int(lab.max()) + 1, -1); idx[[c['id'] for c in top['clusters']]] = np.arange(len(top['clusters'])); return P, idx[lab]
    c = int(world.rsplit('/', 1)[1]); L1 = np.load(N / 'labels-l1.i32.npy', mmap_mode='r'); L2 = np.load(N / 'labels-l2.i32.npy', mmap_mode='r'); p = np.flatnonzero(np.asarray(L1) == c)
    Y = np.load(N / 'map' / 'coords3d.f32.npy', mmap_mode='r')[p].astype(np.float64)
    a, b = np.percentile(Y, .5, axis=0), np.percentile(Y, 99.5, axis=0); cen = (a + b) / 2; half = (b - a).max() / 2 * 1.04
    y = (np.clip((Y - cen) / max(half, 1e-9), -1, 1) + 1) / 2
    idx = {cc['id']: i for i, cc in enumerate(top['clusters'])}; return y, np.array([idx[int(x)] for x in np.asarray(L2)[p]])


A.refs = refs; A.world_points = world_points

if __name__ == '__main__':
    if not A.THUMB_LINK.exists():
        os.symlink(A.SHARDS, A.THUMB_LINK)
    worlds = []
    for w in sys.argv[1:]:
        worlds.append(w)
        top = json.loads((A.ROOT / w / 'top.json').read_text())
        worlds += [c['subworld'] for c in top['clusters'] if c.get('subworld')]
    with get_context('fork').Pool(int(os.environ.get('AUX_WORKERS', '8'))) as pool:
        res = list(pool.imap_unordered(A.one, worlds))
    (A.AUX / 'monet-work').mkdir(parents=True, exist_ok=True)
    (A.AUX / 'monet-work' / f"aux-{sys.argv[1].replace('/', '_')}.json").write_text(json.dumps(res, indent=1))
