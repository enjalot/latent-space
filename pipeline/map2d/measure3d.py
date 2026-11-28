"""The 3D map's cluster compactness, measured the same way as the 2D bundles (clusters.py), for the side-by-side table.

  $PY measure3d.py    -> studies/map2d/measure3d.json

Rooms = t0_monet19m rooms (1,933, k-means on the 2^18 placement centroids), rows = pos_t0. Measures: share of rows
nearest their own room centre (row-mass centres); share of rows in grid cells their room owns (majority) at 512^3 (the
3D worlds' voxel purity, also recorded in t0_summary.json) and at 128^3 (about the same number of cells per room as a
2048^2 grid has in 2D).
"""
import json, sys, time
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import T0  # noqa: E402


def owned(U, lab, G):
    v = np.clip((U * G).astype(np.int64), 0, G - 1); cell = (v[:, 0] * G + v[:, 1]) * G + v[:, 2]
    K = int(lab.max()) + 1; u, c = np.unique(cell * K + lab, return_counts=True); p, l = u // K, u % K
    o = np.lexsort((-c, p)); first = np.r_[True, p[o][1:] != p[o][:-1]]
    return float(c[o][first].sum() / len(lab))


def main():
    t = time.monotonic()
    P = np.load(T0 / 'pos_t0.f32.npy').astype(np.float64); lab = np.load(T0 / 'row_room_t0.i32.npy').astype(np.int64); K = int(lab.max()) + 1
    n = np.bincount(lab, minlength=K); cen = np.stack([np.bincount(lab, weights=P[:, j], minlength=K) for j in range(3)], 1) / np.maximum(n, 1)[:, None]
    _, j = cKDTree(cen).query(P, k=1, workers=12); near = float((j == lab).mean())
    fr = json.loads((T0 / 'frame_t0.json').read_text())
    import importlib.util
    spec = importlib.util.spec_from_file_location('scale_common', '/home/enjalot/code/latent-hunt-lab/pipeline/scale/common.py')
    sc = importlib.util.module_from_spec(spec); spec.loader.exec_module(sc)       # the lab frame the 3D voxel purity used
    U = np.clip(np.asarray(sc.to_unit(P, fr), np.float64), 0, 1 - 1e-9)
    rec = dict(n_rows=len(P), rooms=K, rows_nearest_own_centre=round(near, 4), owned_share_512=round(owned(U, lab, 512), 4),
               owned_share_128=round(owned(U, lab, 128), 4), recorded_voxel_purity_512=json.loads((T0 / 't0_summary.json').read_text())['voxel_purity_512_t0'],
               seconds=round(time.monotonic() - t, 1))
    (Path(__file__).resolve().parents[2] / 'studies' / 'map2d' / 'measure3d.json').write_text(json.dumps(rec, indent=1)); print(rec)


if __name__ == '__main__':
    main()
