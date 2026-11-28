"""`leaf` bundles: one hexagon per 2^18 fine centroid (the 3D recipe's leaf). monet-leaf-base, monet-leaf-surgery-r6.

  $PY build_leaf.py base       layout saved to /data2/hunt-lab/hexmap/work/leaf-base.npz
  $PY build_leaf.py surgery    base patches fixed; joined arrivals add to their centroid's cell; new centroids (all in
                               new clusters) are new cells, new clusters built the same way and nudged into water

Method, per cluster: its live centroids at their round 1 positions (grid scale S hexagons per round 1 unit); a compact
patch of exactly as many hexagons, grown from the hexagon nearest the centroids' median, nearest-first by distance to
the nearest centroid (one connected patch shaped by where the centroids sit); centroids assigned to the patch's
hexagons minimising total squared displacement (scipy linear_sum_assignment). Patches are then spaced rigidly as in
`place` (uniform expansion F, then one-hexagon steps; one water hexagon, two between families).
"""
import heapq, json, os, sys, time
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.spatial import cKDTree

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import hexlib as H  # noqa: E402
import place as PL  # noqa: E402
from hexlib import log  # noqa: E402
import build as B  # noqa: E402
from build_place import stats, sort_cells, cl_name  # noqa: E402

R1W = Path('/data2/hunt-lab/map2d/work'); M1 = Path('/data2/latent-basemap-research/ruler-20261109/m/hunt-monet')
F = float(os.environ.get('LEAF_F', '1.3')); N_FAM = 45; K0 = 262144


def to_unit(W):
    fr = json.loads((R1W / 'frame-umap15.json').read_text()); return (np.asarray(W, np.float64) - np.asarray(fr['centre'])) / fr['side'] + 0.5


def patch(P):
    """Compact connected patch of len(P) hexagons around points P (map units), and the assignment point -> hexagon."""
    n = len(P); tree = cKDTree(P)
    q0, r0 = H.hex_round(np.median(P, 0)); q0, r0 = int(q0), int(r0)
    heap = [(0.0, q0, r0)]; seen = {(q0, r0)}; got = []
    while len(got) < n:
        d, q, r = heapq.heappop(heap); got.append((q, r))
        for dq, dr in H.NB:
            k = (q + int(dq), r + int(dr))
            if k not in seen:
                seen.add(k); dd = tree.query(H.hex_center(*k), k=1)[0]; heapq.heappush(heap, (float(dd), k[0], k[1]))
    hq = np.array([g[0] for g in got]); hr = np.array([g[1] for g in got]); Hc = H.hex_center(hq, hr)
    cost = ((P[:, None, :] - Hc[None, :, :]) ** 2).sum(2)
    ri, ci = linear_sum_assignment(cost); a = np.empty(n, np.int64); a[ri] = ci
    return hq[a], hr[a], np.sqrt(cost[ri, ci])


def choose_scale(Pu, cl, K, target=1.0):
    """S such that, summed over clusters, the hexagons a cluster's centroids fall in ~ target x its centroid count / 1.6
    (centroids cluster, so a patch of n hexagons spans about the area of their spread)."""
    lo, hi = 2000.0, 60000.0
    for _ in range(18):
        S = (lo * hi) ** 0.5; q, r = H.hex_round(Pu * S); u = len(np.unique((cl.astype(np.int64) << 40) | ((q + 2 ** 19) << 20) | (r + 2 ** 19)))
        if u < 0.6 * len(Pu):
            lo = S
        else:
            hi = S
    return S, u / len(Pu)


def build_patches(Pmap, cl, ids):
    cq = np.empty(len(cl), np.int64); cr = np.empty(len(cl), np.int64); disp = np.empty(len(cl))
    o = np.argsort(cl, kind='stable'); st = np.r_[0, np.cumsum(np.bincount(cl, minlength=int(cl.max()) + 1))]
    for k in ids:
        m = o[st[k]:st[k + 1]]
        if len(m):
            a, b, d = patch(Pmap[m]); cq[m], cr[m], disp[m] = a, b, d
    return cq, cr, disp


def cmd_base():
    t0 = time.monotonic(); D = B.load('base'); U = D['U']; lab = D['lab']; K = int(lab.max()) + 1; clr = D['clusters']
    rz = np.load(R1W / 'base' / 'umap15' / 'rooms.npz'); node_room = rz['node_room'].astype(np.int64); mass = rz['c18_mass']
    c18 = np.asarray(np.load(M1 / 'top15-18.i32.npy', mmap_mode='r')[:, 0]).astype(np.int64)
    assert (node_room[c18] == lab).all()
    live = np.flatnonzero(mass > 0); W = to_unit(np.load(R1W / 'base' / 'umap15' / 'w18.npy'))[live]; ccl = node_room[live]
    S = float(os.environ.get('LEAF_S', '3500')); log(f'scale {S:.0f}')   # picked on 150 random clusters: S 2,500 / 3,500 / 5,000 / 7,000 / 10,000 -> median site move 0.38 / 0.34 / 0.35 / 0.56 / 1.00 patch radii
    P = W * S; t = time.monotonic(); cq, cr, disp = build_patches(P, ccl, range(K)); log(f'patches: {time.monotonic() - t:.0f}s')
    C_r1, n = B.centres_of(U, lab, K); fam = B.family_cut(C_r1, n, N_FAM)
    tq, tr, start, it, cen = PL.space(cq, cr, ccl, fam, K, f=F); log(f'spacing: {it} iterations')
    fq, fr = cq + tq[ccl], cr + tr[ccl]
    o, inv = sort_cells(fq, fr, ccl); fq, fr, fcl = fq[o], fr[o], ccl[o]; cent_of_cell = live[o]
    cell_of_cent = np.full(len(mass), -1, np.int64); cell_of_cent[live] = inv
    row_cell = cell_of_cent[c18]; assert (row_cell >= 0).all()
    cs = np.r_[0, np.cumsum(np.bincount(fcl, minlength=K))]
    np.savez(B.WORK / 'leaf-base.npz', S=S, f=F, cq=fq, cr=fr, ccl=fcl, cs=cs, tq=tq, tr=tr, tq0=start[0], tr0=start[1], fam=fam, row_cell=row_cell,
             cent_of_cell=cent_of_cell, cell_of_cent=cell_of_cent, pre_q=cq[o], pre_r=cr[o], base_mean=cen[np.bincount(ccl, minlength=K) > 0].mean(0),
             site_disp=disp[o])
    mem = B.members_of(row_cell, len(fq), U=U)
    cl_rec = B.cluster_records(clr, fcl, fq, fr, cs, fam, n, K, B.mix(lab, D['coll'], D['keys'], K))
    fams = B.family_records(fam, B.family_names(fam, [c['name'] for c in clr], n, N_FAM), cl_rec, fq, fr, fcl, N_FAM)
    m = mass[live]
    leafstats = dict(cells=int(len(live)), centroids_without_rows=int(len(mass) - len(live)), mass=stats(m), over_500=int((m > 500).sum()),
                     site_displacement_hexagons=dict(median=round(float(np.median(disp)), 2), p95=round(float(np.percentile(disp, 95)), 2), max=round(float(disp.max()), 2)),
                     S=round(S, 1), f=F, spacing_iterations=int(it))
    log('leaf', json.dumps(leafstats))
    name = 'monet-leaf-base'
    B.write_bundle(name, D, fq, fr, fcl, cs, mem, U, cl_rec, fams, B.stores_for(name, D['keys']), layout='leaf', scores=dict(leaf=leafstats),
                   built=dict(command='pipeline/hexmap/build_leaf.py base', S=S, f=F),
                   readme=f'MONET 19.3M, `leaf` layout: one hexagon per 2^18 fine centroid with rows (count = its mass), each at the '
                          f'hexagon of a compact patch of its cluster nearest its round 1 position (assignment minimising squared '
                          f'displacement; grid scale S = {S:.0f}); patches spaced rigidly (expansion {F:g}, then one-hexagon steps), one '
                          f'hexagon of water, two between {N_FAM} families.')
    log(f'leaf base {time.monotonic() - t0:.0f}s')


def cmd_surgery():
    t0 = time.monotonic(); D = B.load('surgery'); U = D['U']; lab = D['lab']; N0 = D['N0']; n_r0 = D['n_r0']; clr = D['clusters']; K = len(clr)
    L = np.load(B.WORK / 'leaf-base.npz'); S = float(L['S']); bq, br, bcl, bcs = L['cq'], L['cr'], L['ccl'], L['cs']
    c0 = np.load(R1W / 'surgery' / 'umap15' / 'c0_arrivals.i32.npy').astype(np.int64)
    nr = np.load(R1W / 'surgery' / 'umap15' / 'node_room.i32.npy').astype(np.int64); Wall = to_unit(np.load(R1W / 'surgery' / 'umap15' / 'w_all.f64.npy'))
    arr = np.arange(N0, len(lab)); assert (nr[c0] == lab[arr]).all()
    row_cell = np.full(len(lab), -1, np.int64); row_cell[:N0] = L['row_cell']
    old = c0 < K0; row_cell[arr[old]] = L['cell_of_cent'][c0[old]]; assert (row_cell[arr[old]] >= 0).all()
    newc = np.unique(c0[~old]); ncl = nr[newc]; assert (ncl >= n_r0).all(), 'a new centroid in a base cluster'
    Kn = K - n_r0; P = Wall[newc] * S
    cq, cr, disp = build_patches(P, ncl - n_r0, range(Kn))
    # families and order as in place
    am = D['am']; modes = am['placement_modes']; keys = D['keys']; fam_b = L['fam']; n_fam_b = int(fam_b.max()) + 1
    C_all, n_all = B.centres_of(U, lab, K)
    coll_of_new = np.array([max(clr[n_r0 + k]['collection_mix'], key=clr[n_r0 + k]['collection_mix'].get) for k in range(Kn)])
    _, nb = cKDTree(C_all[:n_r0]).query(C_all[n_r0:], k=1); far_keys = [k for k in keys[1:] if modes.get(k) != 'interior_1c']
    fam = np.r_[fam_b, [fam_b[nb[k]] if modes.get(coll_of_new[k]) == 'interior_1c' else n_fam_b + far_keys.index(coll_of_new[k]) for k in range(Kn)]]
    xy = H.hex_center(cq, cr); nc_n = np.bincount(ncl - n_r0, minlength=Kn)
    cen_n = np.stack([np.bincount(ncl - n_r0, weights=xy[:, j], minlength=Kn) for j in range(2)], 1) / nc_n[:, None]
    iq, ir = H.hex_round((F - 1) * (cen_n - L['base_mean']))
    order = np.argsort(np.array([keys.index(c) for c in coll_of_new]) * 10000 + np.arange(Kn), kind='stable')
    tqa, tra, ringa = PL.nudge(L['pre_q'], L['pre_r'], bcl, fam, cq, cr, ncl, np.r_[L['tq'], iq], np.r_[L['tr'], ir], order + n_r0)
    tqn, trn = tqa[n_r0:], tra[n_r0:]
    R_hex = np.sqrt(nc_n * H.A_HEX / np.pi); moved = np.hypot(*(H.hex_center(tqn, trn) - H.hex_center(iq, ir)).T) / R_hex
    fq, fr = cq + tqn[ncl - n_r0], cr + trn[ncl - n_r0]
    o, inv = sort_cells(fq, fr, ncl); fq, fr, fcl = fq[o], fr[o], ncl[o]
    cell_of_new = np.full(len(Wall), -1, np.int64); cell_of_new[newc] = len(bq) + inv
    row_cell[arr[~old]] = cell_of_new[c0[~old]]
    cq_all = np.r_[bq, fq]; cr_all = np.r_[br, fr]; ccl_all = np.r_[bcl, fcl]; cs = np.r_[0, np.cumsum(np.bincount(ccl_all, minlength=K))]
    assert (cs[:n_r0 + 1] == bcs).all() and (row_cell >= 0).all()
    mem = B.members_of(row_cell, len(cq_all), rows_first=N0, U=U)
    cnt = np.array([len(m) for m in mem]); base_cnt = np.bincount(L['row_cell'], minlength=len(bq)); gained = cnt[:len(bq)] - base_cnt
    newmass = cnt[len(bq):]
    upd = dict(new_clusters=int(Kn), new_cells=int(len(fq)), new_centroids_in_base_clusters=0, joined_arrivals=int(old.sum()), cells_gaining=int((gained > 0).sum()),
               joined_gain_per_cell=stats(gained[gained > 0]), fullest_cell_before=int(base_cnt.max()), fullest_cell_after=int(cnt[:len(bq)].max()),
               new_cell_mass=stats(newmass), new_cells_over_500=int((newmass > 500).sum()),
               new_cluster_move_from_dock_radii=dict(median=round(float(np.median(moved)), 2), p95=round(float(np.percentile(moved, 95)), 2), max=round(float(moved.max()), 2)),
               per_collection_move=dict((k, round(float(np.median(moved[coll_of_new == k])), 2)) for k in keys[1:] if (coll_of_new == k).any()))
    log('update', json.dumps(upd))
    np.savez(B.WORK / 'leaf-surgery.npz', cq=cq_all, cr=cr_all, ccl=ccl_all, cs=cs, row_cell=row_cell, fam=fam, moved=moved)
    cl_rec = B.cluster_records(clr, ccl_all, cq_all, cr_all, cs, fam, n_all, K, B.mix(lab, D['coll'], keys, K))
    names = B.family_names(fam_b, [c['name'] for c in clr[:n_r0]], np.bincount(lab[:N0], minlength=n_r0), n_fam_b) + [cl_name(k) for k in far_keys]
    fams = B.family_records(fam, names, cl_rec, cq_all, cr_all, ccl_all, int(fam.max()) + 1)
    name = 'monet-leaf-surgery-r6'; B.write_arrival_offsets(name, keys, am)
    B.write_bundle(name, D, cq_all, cr_all, ccl_all, cs, mem, U, cl_rec, fams, B.stores_for(name, keys), layout='leaf', scores=dict(update=upd),
                   built=dict(command='pipeline/hexmap/build_leaf.py surgery'),
                   readme='monet-leaf-base plus the round 1 surgery arrivals: arrivals on existing centroids add to that cell; the '
                          'round 6 run\'s new centroids are new cells (all of them belong to new clusters), built like the base and nudged '
                          'into water. Base cells unchanged apart from count and flags. One family per far-novel collection.')
    log(f'leaf surgery {time.monotonic() - t0:.0f}s')


if __name__ == '__main__':
    {'base': cmd_base, 'surgery': cmd_surgery}[sys.argv[1]]()
