"""`even` bundles (equal-count cartogram, hexlib.py): monet-even-base, monet-even-surgery-r6.

  $PY build_even.py base       layout saved to /data2/hunt-lab/hexmap/work/even-base.npz
  $PY build_even.py surgery    base cells fixed; joined arrivals into their cluster's existing cells; new clusters docked
                               where the base's own displacement field sends their round 1 centre, separated from every
                               base disc, grown into free water
"""
import json, os, sys, time
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import hexlib as H  # noqa: E402
from hexlib import log  # noqa: E402
import build as B  # noqa: E402
from build_place import stats, cl_name  # noqa: E402

N_FAM = 45


def cmd_base():
    t0 = time.monotonic(); D = B.load('base'); U = D['U']; lab = D['lab']; K = int(lab.max()) + 1; cl = D['clusters']
    C_r1, n = B.centres_of(U, lab, K); fam = B.family_cut(C_r1, n, N_FAM)
    L = B.layout(C_r1, n, fam, N_FAM)
    cq, cr, ccl, cs, row_cell = B.assign_rows(U, lab, np.arange(len(lab)), L['terr'], K)
    np.savez(B.WORK / 'even-base.npz', cq=cq, cr=cr, ccl=ccl, cs=cs, row_cell=row_cell, fam=fam, C1=L['C1'], C_r1=C_r1, scale=L['scale'], shift=L['shift'],
             R=L['R'], half=L['grid'].h, stuck=np.array(L['stuck'], np.int64))
    mem = B.members_of(row_cell, len(cq), U=U)
    cl_rec = B.cluster_records(cl, ccl, cq, cr, cs, fam, n, K, B.mix(lab, D['coll'], D['keys'], K))
    fams = B.family_records(fam, B.family_names(fam, [c['name'] for c in cl], n, N_FAM), cl_rec, cq, cr, ccl, N_FAM)
    name = 'monet-even-base'
    B.write_bundle(name, D, cq, cr, ccl, cs, mem, U, cl_rec, fams, B.stores_for(name, D['keys']), layout='even',
                   scores=dict(stuck_territories=len(L['stuck']), scale=L['scale']), built=dict(command='pipeline/hexmap/build_even.py base'),
                   readme=f'MONET 19.3M, `even` layout: every cluster gets ceil(n/64) hexagons; discs from the round 1 cluster centres, '
                          f'separated, territories grown on one grid with one hexagon of water ({N_FAM} families, two between them); '
                          'pictures to hexagons by co-bisection of their round 1 positions.')
    log(f'even base {time.monotonic() - t0:.0f}s')


def cmd_surgery():
    t0 = time.monotonic(); D = B.load('surgery'); U = D['U']; lab = D['lab']; N0 = D['N0']; n_r0 = D['n_r0']; cl = D['clusters']; K = len(cl)
    L = np.load(B.WORK / 'even-base.npz'); bq, br, bcl, bcs = L['cq'], L['cr'], L['ccl'], L['cs']
    C_all, n_all = B.centres_of(U, lab, K); Kn = K - n_r0
    # joined arrivals: the cell of their cluster whose base pictures' round 1 centre is nearest
    row_cell = np.full(len(lab), -1, np.int64); row_cell[:N0] = L['row_cell']
    bc = np.bincount(L['row_cell'], minlength=len(bq)).astype(np.float64)
    cc = np.stack([np.bincount(L['row_cell'], weights=U[:N0, j], minlength=len(bq)) for j in range(2)], 1) / np.maximum(bc, 1)[:, None]
    arr = np.arange(N0, len(lab)); joined = arr[lab[arr] < n_r0]; newr = arr[lab[arr] >= n_r0]
    o = np.argsort(lab[joined], kind='stable'); js = joined[o]; ks = lab[js]; st = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1]]); en = np.r_[st[1:], len(js)]
    for a, e in zip(st, en):
        k = int(ks[a]); rows = js[a:e]; _, j = cKDTree(cc[bcs[k]:bcs[k + 1]]).query(U[rows], k=1); row_cell[rows] = bcs[k] + j
    # dock: round 1 centre carried by the base's displacement field (inverse-distance mean over the 8 nearest base clusters)
    s, shift, C1, Cr1 = float(L['scale']), L['shift'], L['C1'], L['C_r1']
    disp = C1 - (Cr1 - shift) * s
    d, nb = cKDTree(Cr1).query(C_all[n_r0:], k=8); w = 1 / np.maximum(d, 1e-9) ** 2
    dock = (C_all[n_r0:] - shift) * s + (w[:, :, None] * disp[nb]).sum(1) / w.sum(1, keepdims=True)
    Qn = H.quotas(n_all[n_r0:]); Rn = H.disc_radius(Qn)
    am = D['am']; modes = am['placement_modes']; keys = D['keys']; fam_b = L['fam']; n_fam_b = int(fam_b.max()) + 1
    coll_of_new = np.array([max(cl[n_r0 + k]['collection_mix'], key=cl[n_r0 + k]['collection_mix'].get) for k in range(Kn)])
    far_keys = [k for k in keys[1:] if modes.get(k) != 'interior_1c']
    fam_n = np.array([fam_b[nb[k, 0]] if modes.get(coll_of_new[k]) == 'interior_1c' else n_fam_b + far_keys.index(coll_of_new[k]) for k in range(Kn)])
    fam = np.r_[fam_b, fam_n]
    # separate the new discs from each other and from the fixed base discs
    R_all = np.r_[L['R'], Rn]; C_sep, it = H.separate(np.r_[C1, dock], R_all, fam, fixed=np.r_[np.ones(n_r0, bool), np.zeros(Kn, bool)])
    assert np.allclose(C_sep[:n_r0], C1)
    # the base grid as it was, then the new territories grown into free water
    half = int(max(L['half'], np.abs(C_sep).max() / 1.5 + R_all.max() + 200)); g = H.Grid(half)
    for q, r, k in zip(bq, br, bcl):
        g.take(int(q), int(r), int(k), int(fam[k]))
    Qa = np.r_[H.quotas(n_all[:n_r0]), Qn]
    terr, stuck = H.grow(g, C_sep, Qa, fam, np.arange(n_r0, K))
    # new cells, ordered as the base (cluster, then r, q), appended after the base cells
    cq_n, cr_n, ccl_n = [], [], []
    for k in range(n_r0, K):
        q, r = terr[k]; oo = np.lexsort((q, r)); cq_n.append(q[oo]); cr_n.append(r[oo]); ccl_n.append(np.full(len(q), k))
    cq_n = np.concatenate(cq_n); cr_n = np.concatenate(cr_n); ccl_n = np.concatenate(ccl_n)
    cq = np.r_[bq, cq_n]; cr = np.r_[br, cr_n]; ccl = np.r_[bcl, ccl_n]; cs = np.r_[0, np.cumsum(np.bincount(ccl, minlength=K))]
    assert (cs[:n_r0 + 1] == bcs).all()
    Hc = H.hex_center(cq, cr)
    for k in range(n_r0, K):
        rows = np.sort(newr[lab[newr] == k]); a, e = cs[k], cs[k + 1]
        row_cell[rows] = a + H.cobisect(np.asarray(U[rows], np.float64), Hc[a:e])
    mem = B.members_of(row_cell, len(cq), rows_first=N0, U=U)
    cnt = np.array([len(m) for m in mem]); base_cnt = np.bincount(L['row_cell'], minlength=len(bq)); gained = cnt[:len(bq)] - base_cnt
    terr_c = np.stack([np.bincount(ccl_n - n_r0, weights=H.hex_center(cq_n, cr_n)[:, j], minlength=Kn) for j in range(2)], 1) / np.bincount(ccl_n - n_r0, minlength=Kn)[:, None]
    moved = np.hypot(*(terr_c - dock).T) / Rn
    # what would break next: free hexagons (no base or new territory within 2) within 3 dock radii of each dock
    occ = g.owner >= 0; free_near = []
    for k in range(Kn):
        q0, r0 = H.hex_round(dock[k]); rad = int(3 * Rn[k] / 1.5) + 2
        sub = occ[q0 + g.h - rad:q0 + g.h + rad + 1, r0 + g.h - rad:r0 + g.h + rad + 1]
        free_near.append(float(1 - sub.mean()))
    free_near = np.array(free_near)
    upd = dict(new_clusters=int(Kn), stuck_new=len(stuck), new_cells=int(len(cq_n)), joined_arrivals=int(len(joined)), cells_gaining=int((gained > 0).sum()),
               joined_gain_per_cell=stats(gained[gained > 0]), fullest_cell_before=int(base_cnt.max()), fullest_cell_after=int(cnt[:len(bq)].max()),
               joined_cells_over_128=int((cnt[:len(bq)] > 128).sum()),
               base_cells_changed_position_or_cluster=0, separate_iterations=int(it),
               new_cluster_move_from_dock_radii=dict(median=round(float(np.median(moved)), 2), p95=round(float(np.percentile(moved, 95)), 2), max=round(float(moved.max()), 2)),
               per_collection_move=dict((k, round(float(np.median(moved[coll_of_new == k])), 2)) for k in keys[1:] if (coll_of_new == k).any()),
               near_novel_free_share_within_3_radii_of_dock=round(float(np.median(free_near[[modes.get(c) == 'interior_1c' for c in coll_of_new]])), 3),
               near_novel_docks_inside_land=int(((free_near < 0.3) & np.array([modes.get(c) == 'interior_1c' for c in coll_of_new])).sum()))
    log('update', json.dumps(upd))
    np.savez(B.WORK / 'even-surgery.npz', cq=cq, cr=cr, ccl=ccl, cs=cs, row_cell=row_cell, fam=fam, dock=dock, moved=moved)
    cl_rec = B.cluster_records(cl, ccl, cq, cr, cs, fam, n_all, K, B.mix(lab, D['coll'], keys, K))
    names = B.family_names(fam_b, [c['name'] for c in cl[:n_r0]], np.bincount(lab[:N0], minlength=n_r0), n_fam_b) + [cl_name(k) for k in far_keys]
    fams = B.family_records(fam, names, cl_rec, cq, cr, ccl, int(fam.max()) + 1)
    name = 'monet-even-surgery-r6'; B.write_arrival_offsets(name, keys, am)
    B.write_bundle(name, D, cq, cr, ccl, cs, mem, U, cl_rec, fams, B.stores_for(name, keys), layout='even',
                   scores=dict(update=upd), built=dict(command='pipeline/hexmap/build_even.py surgery'),
                   readme='monet-even-base plus the round 1 surgery arrivals. Base cells unchanged except count/flags of cells joined '
                          'arrivals went into (so those cells hold more than 64); new clusters docked by the base displacement field, '
                          'separated from the fixed base discs and grown into free water. One family per far-novel collection.')
    log(f'even surgery {time.monotonic() - t0:.0f}s')


if __name__ == '__main__':
    {'base': cmd_base, 'surgery': cmd_surgery}[sys.argv[1]]()
