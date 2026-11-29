"""Sidecars for the E3 worlds: build_monet_aux.py's refs / shapes / faces / map for the world and each sub-world, with its
world_points taught the E3 labels (it knows only labels-l1 / labels-l2), then build_hull.py's shells for all of them.

  python e3_world_aux.py <skel|dbal> [--workers 7]
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, os, sys, subprocess, time
from multiprocessing import get_context
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE.parents[1] / 'pipeline' / 'world3d'))
import build_monet_aux as ba  # noqa: E402

E3W = CFG.cluster / 'work/e3w'; WORLDS = {'skel': 'world-monet-v1-e3skel', 'dbal': 'world-monet-v1-e3dbal'}
w = sys.argv[1]; WORKERS = int(sys.argv[sys.argv.index('--workers') + 1]) if '--workers' in sys.argv else 7
NAME = WORLDS[w]; L1 = np.load(E3W / w / 'l1.i32.npy').astype(np.int64); L2 = np.load(E3W / w / 'l2.i32.npy').astype(np.int64)


def world_points(world, top):
    P = np.load(ba.M / 'map' / 'coords3d.f32.npy', mmap_mode='r')
    if '/sub/' not in world:
        idx = np.full(int(L1.max()) + 1, -1); idx[[c['id'] for c in top['clusters']]] = np.arange(len(top['clusters'])); return np.asarray(P, np.float64), idx[L1]
    c = int(world.rsplit('/', 1)[1]); p = np.flatnonzero(L1 == c); Y = np.asarray(P[p], np.float64)
    a, b = np.percentile(Y, .5, axis=0), np.percentile(Y, 99.5, axis=0); cen = (a + b) / 2; half = (b - a).max() / 2 * 1.04
    idx = {cc['id']: i for i, cc in enumerate(top['clusters'])}; return (np.clip((Y - cen) / max(half, 1e-9), -1, 1) + 1) / 2, np.array([idx[int(x)] for x in L2[p]])


ba.world_points = world_points

if __name__ == '__main__':
    t = time.monotonic(); top = json.loads((ba.ROOT / NAME / 'top.json').read_text()); worlds = [NAME] + [c['subworld'] for c in top['clusters']]
    with get_context('fork').Pool(WORKERS) as pool:
        res = list(pool.imap_unordered(ba.one, worlds))
    (E3W / w / 'aux.json').write_text(json.dumps(res, indent=1))
    r = subprocess.run([sys.executable, str(HERE.parents[1] / 'pipeline' / 'world3d' / 'build_hull.py'), *worlds, '--quiet'], capture_output=True, text=True)
    print(r.stdout[-2000:], r.stderr[-2000:]); assert r.returncode == 0
    nothumb = sum(x['refs']['no_thumbnail'] for x in res); print(time.strftime('%H:%M:%S'), NAME, 'aux done', len(worlds), 'worlds', 'images without a thumbnail', nothumb, round(time.monotonic() - t), 's', flush=True)
