"""Pick the place layout's grid size and blend: region size per cluster and pictures per hexagon on the 19.3M base.

  $PY explore_place.py   -> studies/map2d/hex-place-explore.json
"""
import json, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import hexlib as H  # noqa: E402
import place as PL  # noqa: E402
from hexlib import log  # noqa: E402

U = np.load('/data2/hunt-lab/map2d/work/base-unit.f64.npy'); lab = np.load('/data2/hunt-lab/map2d/work/base/umap15/row_room.i32.npy').astype(np.int64)
K = int(lab.max()) + 1; out = dict(n_rows=len(U), clusters=K, runs=[])
for S in (900, 1300, 1800):
    P = U * S; q, r = H.hex_round(P)
    rq, rr, rcl, occ = PL.regions((q, r), lab, K)
    rq, rr, rcl, rs = PL.sort_regions(rq, rr, rcl, K); sz = np.bincount(rcl, minlength=K)
    tgt = PL.even_targets(P, lab, rq, rr, rs, K); log(S, 'targets')
    rec = dict(S=S, occupied_hexes=occ, region_hexes=int(len(rq)), region_median=float(np.median(sz)), region_p05=float(np.percentile(sz, 5)),
               region_p95=float(np.percentile(sz, 95)), blends=[])
    for b in (0.0, 0.25, 0.5, 0.75):
        cell = PL.bin_rows(P, lab, rq, rr, rs, K, b, tgt)
        c = np.bincount(cell, minlength=len(rq)); nz = c[c > 0]
        rec['blends'].append(dict(b=b, empty_region_hexes=round(float((c == 0).mean()), 4), median=float(np.median(nz)), p95=float(np.percentile(nz, 95)),
                                  p99=float(np.percentile(nz, 99)), max=int(nz.max()), mean=round(float(nz.mean()), 1)))
        log(S, rec['blends'][-1])
    out['runs'].append(rec); log(S, {k: v for k, v in rec.items() if k != 'blends'})
(HERE.parents[1] / 'studies' / 'map2d' / 'hex-place-explore.json').write_text(json.dumps(out, indent=1))
