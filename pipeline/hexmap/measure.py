"""Verify base cells across the surgery bundles, and measure both layouts' cost and shape.

  $PY measure.py   -> studies/map2d/hex-verify.json, studies/map2d/hex-measure.json
"""
import json, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import hexlib as H  # noqa: E402
from hexlib import log  # noqa: E402

OUT = Path('/data2/hunt-lab/hexmap'); WORK = OUT / 'work'; STUDY = HERE.parents[1] / 'studies' / 'map2d'
R1W = Path('/data2/hunt-lab/map2d/work'); T0 = Path('/data2/latent-basemap-research/local-surgery-20261123/t0_monet19m')
REC = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep_ref', '<u4'), ('cr', 'u1'), ('cg', 'u1'), ('cb', 'u1'),
                ('flags', 'u1'), ('arrival', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])
MEM = np.dtype([('ref', '<u4'), ('coll', 'u1'), ('slot', 'u1'), ('res', '<u2')])


def cells(b):
    return np.fromfile(OUT / b / 'cells.bin', REC)


def verify(layout):
    a, s = cells(f'monet-{layout}-base'), cells(f'monet-{layout}-surgery-r6'); nb = len(a); s0 = s[:nb]
    ia = np.fromfile(OUT / f'monet-{layout}-base' / 'members.idx', '<u8'); is_ = np.fromfile(OUT / f'monet-{layout}-surgery-r6' / 'members.idx', '<u8')
    ma = np.fromfile(OUT / f'monet-{layout}-base' / 'members.bin', MEM); ms = np.fromfile(OUT / f'monet-{layout}-surgery-r6' / 'members.bin', MEM)
    joined = s0['count'] != a['count']
    prefix_ok = True
    for i in range(nb):
        x = ma[ia[i] // 8:ia[i + 1] // 8]; y = ms[is_[i] // 8:is_[i] // 8 + len(x)]
        if not np.array_equal(x['ref'], y['ref']):
            prefix_ok = False; break
    fields = {f: int((s0[f] != a[f]).sum()) for f in REC.names}
    other = {f: int((s0[f][~joined] != a[f][~joined]).sum()) for f in REC.names}
    return dict(base_cells=nb, same_q_r_cluster=bool((s0['q'] == a['q']).all() and (s0['r'] == a['r']).all() and (s0['cluster'] == a['cluster']).all()),
                base_members_identical_and_first=prefix_ok, cells_arrivals_joined=int(joined.sum()), fields_differing_all_base_cells=fields,
                fields_differing_in_cells_no_arrival_joined=other, bytes_identical_in_cells_no_arrival_joined=bool(np.array_equal(s0[~joined].tobytes(), a[~joined].tobytes())))


def umeyama2(A, B):
    ma, mb = A.mean(0), B.mean(0); Ac, Bc = A - ma, B - mb; U, S, Vt = np.linalg.svd(Bc.T @ Ac / len(A))
    d = np.sign(np.linalg.det(U @ Vt)); D = np.diag([1, d]); R = U @ D @ Vt; s = np.trace(np.diag(S) @ D) / (Ac ** 2).sum(1).mean()
    return s * (Ac @ R.T) + mb


def keep5(A, B):
    from scipy.spatial import cKDTree
    _, ia = cKDTree(A).query(A, k=6); _, ib = cKDTree(B).query(B, k=6)
    return float(np.mean([len(set(x[1:]) & set(y[1:])) / 5 for x, y in zip(ia, ib)]))


def same_or_adjacent(cq, cr, q, tt, ks=(15, 100)):
    out = {}
    for k in ks:
        nb = tt[:, :k]; d = H.hex_dist(cq[nb], cr[nb], cq[q][:, None], cr[q][:, None]); out[f'k{k}'] = round(100 * float((d <= 1).mean()), 2)
    return out


def r1_reading(U, n_target):
    """Hexagon grid over round 1 positions whose occupied hexagon count is about n_target; (q, r) per row."""
    S = 2600.0
    for _ in range(10):
        q, r = H.hex_round(U * S); n = len(np.unique(q * 1000003 + r))
        if abs(n / n_target - 1) < 0.01:
            break
        S *= (n_target / n) ** 0.6
    q, r = H.hex_round(U * S); return q, r, S, int(len(np.unique(q * 1000003 + r)))


def layout_measures(layout):
    b = f'monet-{layout}-base'; c = cells(b); cl = json.loads((OUT / b / 'clusters.json').read_text()); K = len(cl)
    W = np.load(WORK / f'{layout}-base.npz'); row_cell = W['row_cell']; U = np.load(R1W / 'base-unit.f64.npy'); lab = np.load(R1W / 'base' / 'umap15' / 'row_room.i32.npy')
    xy = H.hex_center(c['q'], c['r']); ncl = np.bincount(c['cluster'], minlength=K)
    tc = np.stack([np.bincount(c['cluster'], weights=xy[:, j], minlength=K) for j in range(2)], 1) / ncl[:, None]
    n = np.bincount(lab, minlength=K); r1c = np.stack([np.bincount(lab, weights=U[:, j], minlength=K) for j in range(2)], 1) / n[:, None]
    R = np.sqrt(ncl * H.A_HEX / np.pi)
    fit = umeyama2(r1c, tc); disp = np.hypot(*(tc - fit).T) / R
    q = np.load(T0 / 'q_old.i32.npy'); tt = np.load(T0 / 'truth_t0.i32.npy', mmap_mode='r')[:, :100]
    cq, cr = c['q'].astype(np.int64)[row_cell], c['r'].astype(np.int64)[row_cell]
    keep_hex = same_or_adjacent(cq, cr, q, np.asarray(tt))
    rq, rr, S1, n1 = r1_reading(U, len(c)); keep_r1 = same_or_adjacent(rq, rr, q, np.asarray(tt))
    cnt = c['count'].astype(np.int64)
    w = (xy[:, 0].max() - xy[:, 0].min() + S3()) ; h = (xy[:, 1].max() - xy[:, 1].min() + 2)
    chk = H.territory_checks(c['q'].astype(np.int64), c['r'].astype(np.int64), c['cluster'].astype(np.int64))
    m = dict(layout=layout, cells=int(len(c)), clusters=K, families=len(json.loads((OUT / b / 'families.json').read_text())),
             cluster_5nn_kept=round(keep5(r1c, tc), 4),
             displacement_cluster_radii=dict(median=round(float(np.median(disp)), 2), p95=round(float(np.percentile(disp, 95)), 2)),
             neighbours_same_or_adjacent_hex=keep_hex, round1_same_reading=dict(**keep_r1, occupied_hexes=n1, scale=round(S1, 1)),
             hexagons_across=int(round(w / S3())), hexagons_down=int(round(h / 1.5)), land_share_of_bbox=round(float(len(c) * H.A_HEX / (w * h)), 4),
             pictures_per_cell=dict(median=float(np.median(cnt)), p05=float(np.percentile(cnt, 5)), p95=float(np.percentile(cnt, 95)), max=int(cnt.max()), min=int(cnt.min())),
             territory_cells=dict(min=int(ncl.min()), median=float(np.median(ncl)), max=int(ncl.max())), **chk)
    if layout in ('place', 'leaf'):
        t = np.hypot(*(H.hex_center(W['tq'], W['tr']) - H.hex_center(W['tq0'], W['tr0'])).T) / R
        m['spacing_push_beyond_uniform_expansion_radii'] = dict(median=round(float(np.median(t)), 2), p95=round(float(np.percentile(t, 95)), 2), max=round(float(t.max()), 2))
    log(layout, json.dumps(m)); return m


def S3():
    return 3 ** 0.5


if __name__ == '__main__':
    v = {L: verify(L) for L in ('place', 'even', 'leaf')}; (STUDY / 'hex-verify.json').write_text(json.dumps(v, indent=1)); log(json.dumps(v))
    ms = {L: layout_measures(L) for L in ('place', 'even', 'leaf')}; (STUDY / 'hex-measure.json').write_text(json.dumps(ms, indent=1))
