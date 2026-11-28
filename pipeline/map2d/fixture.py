"""fixture-2m: a format-complete map2d-1 bundle from a cheap 2D layout, so the viewer has real files early.

  PY=/data2/latent-basemap-research/ruler-20261109/env/oct/bin/python
  $PY fixture.py            # writes /data2/hunt-lab/map2d/fixture-2m/

Rows: 2,000,000 hunt-monet rows at an even stride over the 19,334,153. Layout: the two leading principal axes of the 3D
base map's positions (t0_monet19m/pos_t0), so it is a projection of the 3D map, not a 2D map of its own. Clusters:
k-means (k=200) on those positions; names carried over from the 3D rooms by row overlap. Not for measurement.
"""
import json, sys, time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bundle import Rows, write_bundle, log  # noqa: E402
from clusters import carry_names, cluster_table  # noqa: E402
from common import OUT, T0, collections_table, frame_from, monet_refs, monet_store, names3d_base, to_unit  # noqa: E402


def main():
    t0 = time.monotonic(); name = 'fixture-2m'
    N = 19_334_153; n = 2_000_000
    idx = np.unique(np.linspace(0, N - 1, n).astype(np.int64)); assert len(idx) == n
    P = np.load(T0 / 'pos_t0.f32.npy', mmap_mode='r')[idx].astype(np.float64)
    Pc = P - P.mean(0); _, _, Vt = np.linalg.svd(Pc[::20], full_matrices=False); xy = Pc @ Vt[:2].T
    lo, hi = np.percentile(xy, 0.2, axis=0), np.percentile(xy, 99.8, axis=0)          # the 3D map has a far outlier tail
    xy = np.clip(xy, lo, hi); fr = frame_from(xy, margin=0.05); fr['note'] += '; fixture: axes clipped to their 0.2/99.8 percentiles'
    U = to_unit(xy, fr)
    from sklearn.cluster import KMeans
    km = KMeans(200, n_init=1, random_state=0, max_iter=50).fit(U[::4])
    lab = km.predict(U).astype(np.int64)
    ref = monet_refs()[idx]; coll = np.zeros(n, np.uint8)
    l3, names3 = names3d_base(); l3 = np.asarray(l3[idx])
    names, best, share = carry_names(lab, l3, names3, 200)
    recs, cstats = cluster_table(U, lab, ref, coll, ['monet'], names, [f'3d:{WORLD}:{b}' for b in best], share, ['base'] * 200, 200)
    rows = Rows(xy=U, ref=ref, coll=coll, cluster=lab.astype(np.uint16), new_cluster=np.zeros(200, bool))
    write_bundle(OUT / name, rows, recs, collections_table(['monet'], [n]), [monet_store()], name=name, leaf_max=64, max_depth=12,
                 scores={'note': 'fixture: not measured', 'clusters': cstats}, frame=fr,
                 built={'command': 'pipeline/map2d/fixture.py', 'rows': 'hunt-monet rows np.linspace(0, N-1, 2e6)', 'layout': 'PCA-2 of pos_t0'},
                 readme_extra='Fixture for the viewer: 2,000,000 hunt-monet rows at an even stride, laid out on the two leading principal axes '
                              'of the 3D base map (t0_monet19m/pos_t0); 200 k-means clusters with names carried from the 3D rooms. Not for measurement.')
    np.save(OUT / 'work' / 'fixture-2m-rows.i64.npy', idx)
    log(f'fixture done in {time.monotonic() - t0:.0f}s')


WORLD = 'world-monet-v1-e3dbal-flat'

if __name__ == '__main__':
    (OUT / 'work').mkdir(parents=True, exist_ok=True)
    main()
