"""`place` bundles: monet-place-base, monet-place-surgery-r6 (method in place.py).

  PY=/data2/latent-basemap-research/ruler-20261109/env/oct/bin/python
  $PY build_place.py base        layout saved to /data2/hunt-lab/hexmap/work/place-base.npz
  $PY build_place.py surgery     base patches fixed; joined arrivals to the hexagon they landed in (b = 0), new clusters
                                 cut and blended like the base, moved to the nearest place with water around them
"""
import json, os, sys, time
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import hexlib as H  # noqa: E402
import place as PL  # noqa: E402
from hexlib import log  # noqa: E402
import build as B  # noqa: E402

S = float(os.environ.get('PLACE_S', '2600')); BLEND = float(os.environ.get('PLACE_BLEND', '0.5')); F = float(os.environ.get('PLACE_F', '1.3'))
N_FAM = 45


def fill_empty(cell, tgt_hex, n_hex):
    """Every region hexagon gets at least one picture: an empty hexagon takes one row whose even-spread target it is."""
    c = np.bincount(cell, minlength=n_hex); empty = np.flatnonzero(c == 0)
    if len(empty) == 0:
        return cell, 0
    o = np.argsort(tgt_hex, kind='stable'); ts = tgt_hex[o]; p = np.searchsorted(ts, empty)
    ok = (p < len(ts)) & (ts[np.minimum(p, len(ts) - 1)] == empty)
    cell = cell.copy(); cell[o[p[ok]]] = empty[ok]
    # a donor hexagon could have been left empty by this; repeat once more is enough in practice, report the rest
    return cell, int((np.bincount(cell, minlength=n_hex) == 0).sum())


def stats(c):
    c = np.asarray(c); return dict(median=float(np.median(c)), p95=float(np.percentile(c, 95)), p99=float(np.percentile(c, 99)), max=int(c.max()),
                                   min=int(c.min()), mean=round(float(c.mean()), 1))


def sort_cells(cq, cr, ccl):
    o = np.lexsort((cq, cr, ccl)); inv = np.empty(len(o), np.int64); inv[o] = np.arange(len(o)); return o, inv


def cmd_base():
    t0 = time.monotonic(); D = B.load('base'); U = D['U']; lab = D['lab']; K = int(lab.max()) + 1; cl = D['clusters']
    P = U * S; q, r = H.hex_round(P)
    rq, rr, rcl, occ = PL.regions((q, r), lab, K); rq, rr, rcl, rs = PL.sort_regions(rq, rr, rcl, K)
    log(f'regions: {len(rq):,} hexagons ({occ:,} occupied), median per cluster {np.median(np.diff(rs)):.0f}')
    tgt = PL.even_targets(P, lab, rq, rr, rs, K)
    tgt_hex = PL.bin_rows(tgt, lab, rq, rr, rs, K, 0.0)                     # the hexagon each row's even target is
    cell0 = PL.bin_rows(P, lab, rq, rr, rs, K, 0.0)
    cell = PL.bin_rows(P, lab, rq, rr, rs, K, BLEND, tgt)
    c0 = np.bincount(cell0, minlength=len(rq)); cb = np.bincount(cell, minlength=len(rq))
    cell, still_empty = fill_empty(cell, tgt_hex, len(rq)); cf = np.bincount(cell, minlength=len(rq))
    spread = dict(no_blend=dict(**stats(c0[c0 > 0]), empty_region_hexes=round(float((c0 == 0).mean()), 4)),
                  blend=dict(b=BLEND, **stats(cb[cb > 0]), empty_region_hexes=round(float((cb == 0).mean()), 4)),
                  blend_filled=dict(**stats(cf[cf > 0]), empty_after_fill=still_empty))
    log('spread', json.dumps(spread))
    keep = cf > 0; remap = np.cumsum(keep) - 1; rq, rr, rcl = rq[keep], rr[keep], rcl[keep]; cell = remap[cell]
    C_r1, n = B.centres_of(U, lab, K); fam = B.family_cut(C_r1, n, N_FAM)
    tq, tr, start, it, cen = PL.space(rq, rr, rcl, fam, K, f=F)
    log(f'spacing: {it} iterations')
    cq, cr = rq + tq[rcl], rr + tr[rcl]
    o, inv = sort_cells(cq, cr, rcl); cq, cr, ccl = cq[o], cr[o], rcl[o]; row_cell = inv[cell]
    cs = np.r_[0, np.cumsum(np.bincount(ccl, minlength=K))]
    np.savez(B.WORK / 'place-base.npz', S=S, blend=BLEND, f=F, cq=cq, cr=cr, ccl=ccl, cs=cs, tq=tq, tr=tr, tq0=start[0], tr0=start[1], fam=fam,
             row_cell=row_cell, cen_pre=cen, rq=rq[o], rr=rr[o], base_mean=cen[np.bincount(rcl, minlength=K) > 0].mean(0))
    mem = B.members_of(row_cell, len(cq), U=U)
    cl_rec = B.cluster_records(cl, ccl, cq, cr, cs, fam, n, K, B.mix(lab, D['coll'], D['keys'], K))
    fams = B.family_records(fam, B.family_names(fam, [c['name'] for c in cl], n, N_FAM), cl_rec, cq, cr, ccl, N_FAM)
    name = 'monet-place-base'
    B.write_bundle(name, D, cq, cr, ccl, cs, mem, U, cl_rec, fams, B.stores_for(name, D['keys']), layout='place',
                   scores=dict(spread=spread, spacing_iterations=int(it), S=S, f=F), built=dict(command='pipeline/hexmap/build_place.py base', S=S, blend=BLEND, f=F),
                   readme=f'MONET 19.3M, `place` layout: hexagons at the round 1 map positions (grid scale S = {S:g} hexagons per unit), '
                          f'clusters cut over hexagons, a {BLEND:g} blend towards an even spread inside each cluster, patches spaced '
                          f'rigidly (uniform expansion {F:g}, then one-hexagon steps) with one hexagon of water, two between {N_FAM} families.')
    log(f'place base {time.monotonic() - t0:.0f}s')


def cmd_surgery():
    t0 = time.monotonic(); D = B.load('surgery'); U = D['U']; lab = D['lab']; N0 = D['N0']; n_r0 = D['n_r0']; cl = D['clusters']; K = len(cl)
    L = np.load(B.WORK / 'place-base.npz'); S_, b_, f_ = float(L['S']), float(L['blend']), float(L['f'])
    bq, br, bcl, bcs = L['cq'], L['cr'], L['ccl'], L['cs']; tq0, tr0 = L['tq'], L['tr']
    P = U * S_
    # joined arrivals: the base hexagon of their cluster nearest where they landed (pre-spacing grid), b = 0
    arr = np.arange(N0, len(lab)); joined = arr[lab[arr] < n_r0]; newr = arr[lab[arr] >= n_r0]
    pre_q = bq - tq0[bcl]; pre_r = br - tr0[bcl]; Hpre = H.hex_center(pre_q, pre_r)
    row_cell = np.full(len(lab), -1, np.int64); row_cell[:N0] = L['row_cell']
    o = np.argsort(lab[joined], kind='stable'); js = joined[o]; ks = lab[js]; st = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1]]); en = np.r_[st[1:], len(js)]
    for a, e in zip(st, en):
        k = int(ks[a]); rows = js[a:e]; _, j = cKDTree(Hpre[bcs[k]:bcs[k + 1]]).query(P[rows], k=1); row_cell[rows] = bcs[k] + j
    # new clusters: regions from their own rows, blend, then nudged into water
    Kn = K - n_r0; labn = lab[newr] - n_r0; Pn = P[newr]; qn, rn = H.hex_round(Pn)
    # each new cluster's region from its own rows alone (new clusters may interleave; spacing separates them after)
    parts = []
    for k in range(Kn):
        m = labn == k; a, b2, _, _ = PL.regions((qn[m], rn[m]), np.zeros(int(m.sum()), np.int64), 1); parts.append((a, b2, np.full(len(a), k)))
    rq = np.concatenate([p[0] for p in parts]); rr = np.concatenate([p[1] for p in parts]); rcl = np.concatenate([p[2] for p in parts])
    rq, rr, rcl, rs = PL.sort_regions(rq, rr, rcl, Kn)
    missing = np.flatnonzero(np.diff(rs) == 0)
    assert len(missing) == 0, f'new clusters without a region: {missing}'
    tgt = PL.even_targets(Pn, labn, rq, rr, rs, Kn); tgt_hex = PL.bin_rows(tgt, labn, rq, rr, rs, Kn, 0.0)
    celln = PL.bin_rows(Pn, labn, rq, rr, rs, Kn, b_, tgt); celln, _ = fill_empty(celln, tgt_hex, len(rq))
    keep = np.bincount(celln, minlength=len(rq)) > 0; remap = np.cumsum(keep) - 1; rq, rr, rcl = rq[keep], rr[keep], rcl[keep]; celln = remap[celln]
    # families: near-novel new clusters take the family of the nearest base cluster; each far collection is a family
    am = D['am']; modes = am['placement_modes']; keys = D['keys']
    C_all, n_all = B.centres_of(U, lab, K); fam_b = L['fam']; n_fam_b = int(fam_b.max()) + 1
    coll_of_new = np.array([max(cl[n_r0 + k]['collection_mix'], key=cl[n_r0 + k]['collection_mix'].get) for k in range(Kn)])
    _, nb = cKDTree(C_all[:n_r0]).query(C_all[n_r0:], k=1)
    far_keys = [k for k in keys[1:] if modes.get(k) != 'interior_1c']
    fam_n = np.array([fam_b[nb[k]] if modes.get(coll_of_new[k]) == 'interior_1c' else n_fam_b + far_keys.index(coll_of_new[k]) for k in range(Kn)])
    fam = np.r_[fam_b, fam_n]; n_fam = int(fam.max()) + 1
    # all cells together; base clusters fixed at their translation, new ones start at the uniform expansion of their centre
    allq = np.r_[pre_q, rq]; allr = np.r_[pre_r, rr]; allcl = np.r_[bcl, rcl + n_r0]
    xy = H.hex_center(rq, rr); nc_n = np.bincount(rcl, minlength=Kn)
    cen_n = np.stack([np.bincount(rcl, weights=xy[:, j], minlength=Kn) for j in range(2)], 1) / nc_n[:, None]
    iq, ir = H.hex_round((f_ - 1) * (cen_n - L['base_mean']))
    # nudge each new patch, in arrival order, to the nearest translation with water around it (base patches fixed)
    order = np.argsort(np.array([keys.index(c) for c in coll_of_new]) * 10000 + np.arange(Kn), kind='stable')
    tqa, tra, ringa = PL.nudge(pre_q, pre_r, bcl, fam, rq, rr, rcl + n_r0, np.r_[tq0, iq], np.r_[tr0, ir], order + n_r0)
    tqn, trn, ring = tqa[n_r0:], tra[n_r0:], ringa[n_r0:]; it = int(ring.max())
    tq = np.r_[tq0, tqn]; tr = np.r_[tr0, trn]
    R_hex = np.sqrt(nc_n * H.A_HEX / np.pi)
    moved = np.hypot(*(H.hex_center(tqn, trn) - H.hex_center(iq, ir)).T) / R_hex
    cq_n, cr_n = rq + tqn[rcl], rr + trn[rcl]
    o, inv = sort_cells(cq_n, cr_n, rcl); cq_n, cr_n, ccl_n = cq_n[o], cr_n[o], rcl[o] + n_r0
    cq = np.r_[bq, cq_n]; cr = np.r_[br, cr_n]; ccl = np.r_[bcl, ccl_n]
    row_cell[newr] = len(bq) + inv[celln]
    cs = np.r_[0, np.cumsum(np.bincount(ccl, minlength=K))]
    assert (cs[:n_r0 + 1] == bcs).all()
    mem = B.members_of(row_cell, len(cq), rows_first=N0, U=U)
    cnt = np.array([len(m) for m in mem]); base_cnt = np.bincount(L['row_cell'], minlength=len(bq))
    gained = cnt[:len(bq)] - base_cnt
    upd = dict(new_clusters=int(Kn), new_cells=int(len(cq_n)), joined_arrivals=int(len(joined)), cells_gaining=int((gained > 0).sum()),
               joined_gain_per_cell=stats(gained[gained > 0]) if (gained > 0).any() else None, fullest_cell_before=int(base_cnt.max()), fullest_cell_after=int(cnt[:len(bq)].max()),
               new_cluster_move_from_dock_radii=dict(median=round(float(np.median(moved)), 2), p95=round(float(np.percentile(moved, 95)), 2), max=round(float(moved.max()), 2)),
               per_collection_move=dict((k, round(float(np.median(moved[coll_of_new == k])), 2)) for k in keys[1:] if (coll_of_new == k).any()),
               largest_nudge_rings=int(it))
    log('update', json.dumps(upd))
    np.savez(B.WORK / 'place-surgery.npz', cq=cq, cr=cr, ccl=ccl, cs=cs, row_cell=row_cell, fam=fam, tq=tq, tr=tr, moved=moved)
    cl_rec = B.cluster_records(cl, ccl, cq, cr, cs, fam, n_all, K, B.mix(lab, D['coll'], keys, K))
    names = B.family_names(fam_b, [c['name'] for c in cl[:n_r0]], np.bincount(lab[:N0], minlength=n_r0), n_fam_b) + [cl_name(k) for k in far_keys]
    fams = B.family_records(fam, names, cl_rec, cq, cr, ccl, n_fam)
    name = 'monet-place-surgery-r6'; B.write_arrival_offsets(name, keys, am)
    B.write_bundle(name, D, cq, cr, ccl, cs, mem, U, cl_rec, fams, B.stores_for(name, keys), layout='place',
                   scores=dict(update=upd), built=dict(command='pipeline/hexmap/build_place.py surgery'),
                   readme='monet-place-base plus the round 1 surgery arrivals: base cells unchanged (same q, r, cluster, members first); '
                          'joined arrivals added to the hexagon of their cluster nearest where they landed; new clusters cut and blended '
                          'like the base and moved to the nearest place with water around them. One family per far-novel collection.')
    log(f'place surgery {time.monotonic() - t0:.0f}s')


def cl_name(k):
    from common import COLL_NAMES
    return COLL_NAMES[k]


if __name__ == '__main__':
    if os.environ.get('HEX_TRACE'):
        import faulthandler; faulthandler.dump_traceback_later(int(os.environ['HEX_TRACE']), repeat=True)
    {'base': cmd_base, 'surgery': cmd_surgery}[sys.argv[1]]()
