"""How deep a quadtree (2D) / octree (3D) has to go before every leaf holds at most 64 rows, on the same 19.3M rows.

  $PY measure_depth.py   -> studies/map2d/measure-depth.json

2D: the monet2d-base unit positions (work/base-unit.f64.npy). 3D: t0_monet19m/pos_t0 in a cube frame of the same
construction (centre = bounding-box centre, side = longest extent). Positions are quantised to 21 bits per axis, so depths
up to 21 are measured exactly; rows that still share a cell of more than 64 at depth 21 are counted as unresolved.
Per depth d: share of rows whose leaf is at depth <= d (the tree finished for them), share of rows in cells with more
than 64 rows (the over-full share if the tree stopped at d), and share of the 2^(dim*d) cells that hold any row.
"""
import json, sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import T0, WORK  # noqa: E402

B = 21; LEAF = 64


def key(U, dim):
    q = np.minimum((U * (1 << B)).astype(np.uint64), np.uint64((1 << B) - 1))
    k = np.zeros(len(U), np.uint64)
    for bit in range(B - 1, -1, -1):
        for a in range(dim):
            k = (k << np.uint64(1)) | ((q[:, a] >> np.uint64(bit)) & np.uint64(1))
    return k


def profile(U, dim):
    k = np.sort(key(U, dim)); n = len(k); out = []; done = np.zeros(n, bool)
    for d in range(B + 1):
        c = k >> np.uint64(dim * (B - d)); st = np.flatnonzero(np.r_[True, c[1:] != c[:-1]]); cnt = np.diff(np.r_[st, n])
        big = np.repeat(cnt > LEAF, cnt); done |= ~big
        out.append(dict(depth=d, rows_finished=round(float(done.mean()), 5), rows_in_cells_over_64=round(float(big.mean()), 5),
                        occupied_cells=int(len(st)), occupied_share=float(len(st) / float(2 ** (dim * d)))))
    return out


def main():
    U2 = np.load(WORK / 'base-unit.f64.npy')
    P = np.load(T0 / 'pos_t0.f32.npy').astype(np.float64); lo, hi = P.min(0), P.max(0); s = (hi - lo).max() * 1.0001
    U3 = (P - (lo + hi) / 2) / s + 0.5
    rec = dict(n_rows=len(U2), leaf_max=LEAF, quant_bits=B, map2d=profile(U2, 2), map3d=profile(U3, 3))
    (Path(__file__).resolve().parents[2] / 'studies' / 'map2d' / 'measure-depth.json').write_text(json.dumps(rec, indent=1))
    for d in range(B + 1):
        a, b = rec['map2d'][d], rec['map3d'][d]
        print(d, a['rows_finished'], a['rows_in_cells_over_64'], f"{a['occupied_share']:.3g}", '|', b['rows_finished'], b['rows_in_cells_over_64'], f"{b['occupied_share']:.3g}")


if __name__ == '__main__':
    main()
