"""The `leaf` layout: one hexagon per finest centroid that has rows, a compact patch per cluster, patches spaced with water.

Base: clusters are a mass-weighted k-means over the finest centroids' map positions (basemap.recipe.rooms), families a
k-means over cluster centres; each cluster's patch has exactly as many hexagons as it has live centroids, grown
nearest-first around them, centroids assigned to hexagons by minimum total squared displacement; the grid scale is the
one on a ladder that moves sites least (median, in patch radii); patches are expanded about the map centre and then
moved apart one hexagon at a time until one hexagon of water separates clusters and two separate families.

Update: new clusters get patches built the same way and are moved to the nearest place (map distance) where the water
rule holds against everything already placed, found by an FFT correlation of the occupancy grid. Placed patches never
move.
"""
from __future__ import annotations

import heapq
import time
from multiprocessing import get_context

import numpy as np

from . import hexlib as H
from .hexlib import log

RING1 = H.NB
RING2 = np.array([(dq, dr) for dq in range(-2, 3) for dr in range(-2, 3) if max(abs(dq), abs(dr), abs(dq + dr)) == 2], np.int64)
DIRXY = H.hex_center(H.NB[:, 0], H.NB[:, 1])


# ------------------------------------------------------------------ clusters and families
def cut_clusters(W2, mass, k, seed=0):
    """Mass-weighted k-means over 2D positions (basemap.recipe.rooms.cut_rooms_kmeans, positions padded with z = 0)."""
    from basemap.recipe.rooms import cut_rooms_kmeans
    lab, _ = cut_rooms_kmeans(np.c_[np.asarray(W2, np.float64)[:, :2], np.zeros(len(W2))], mass, int(k), seed=seed)
    return lab.astype(np.int64)


def cluster_centres(W2, mass, lab, K):
    from basemap.recipe.rooms import room_stats
    m, c, r = room_stats(np.c_[np.asarray(W2, np.float64)[:, :2], np.zeros(len(W2))], mass, lab, K)
    return m, c[:, :2], r


def cut_families(ccen, cmass, n, seed=0):
    from sklearn.cluster import KMeans
    return KMeans(int(n), n_init=4, random_state=seed).fit(ccen, sample_weight=np.maximum(cmass, 1)).labels_.astype(np.int64)


# ------------------------------------------------------------------ patches
def patch(P, max_spread_ratio=3.5):
    """Compact connected patch of len(P) hexagons around points P (map units, grid scale applied), and the assignment.

    If P is much wider than an area-matched disc of len(P) hexagons (RMS radius > max_spread_ratio x disc RMS, e.g.
    an interior surgery cluster whose sparse coarse anchors stretched its fine centroids), compress P radially about
    its mean to disc scale before growing the patch so the greedy growth cannot degenerate into a 1-hex filament.
    """
    from scipy.optimize import linear_sum_assignment
    from scipy.spatial import cKDTree
    P = np.asarray(P, np.float64); n = len(P)
    P_fit = P
    if n > 2 and max_spread_ratio is not None:
        mu = P.mean(0); rms = float(np.sqrt(((P - mu) ** 2).sum(1).mean()))
        r_disc = float(np.sqrt(n * H.A_HEX / np.pi) / np.sqrt(2.0))
        if rms > max_spread_ratio * r_disc and rms > 1e-12:
            P_fit = mu + (P - mu) * (r_disc / rms)
    tree = cKDTree(P_fit)
    q0, r0 = H.hex_round(np.median(P_fit, 0)); q0, r0 = int(q0), int(r0)
    heap = [(0.0, q0, r0)]; seen = {(q0, r0)}; got = []
    while len(got) < n:
        d, q, r = heapq.heappop(heap); got.append((q, r))
        for dq, dr in H.NB:
            k = (q + int(dq), r + int(dr))
            if k not in seen:
                seen.add(k); dd = tree.query(H.hex_center(*k), k=1)[0]; heapq.heappush(heap, (float(dd), k[0], k[1]))
    hq = np.array([g[0] for g in got]); hr = np.array([g[1] for g in got]); Hc = H.hex_center(hq, hr)
    cost = ((P_fit[:, None, :] - Hc[None, :, :]) ** 2).sum(2)
    ri, ci = linear_sum_assignment(cost); a = np.empty(n, np.int64); a[ri] = ci
    return hq[a], hr[a], np.sqrt(cost[ri, ci])


_P: dict = {}


def _patch_job(k):
    m = _P['m'][k]; return k, (patch(_P['P'][m]) if len(m) else None)


def build_patches(P, ccl, ids, workers=8):
    """Patches for the clusters `ids`, in parallel (fork). Returns cq, cr, displacement aligned with P."""
    cq = np.zeros(len(P), np.int64); cr = np.zeros(len(P), np.int64); disp = np.zeros(len(P))
    o = np.argsort(ccl, kind='stable'); st = np.r_[0, np.cumsum(np.bincount(ccl, minlength=int(ccl.max()) + 1))]
    _P.update(P=P, m={int(k): o[st[k]:st[k + 1]] for k in ids})
    try:
        order = sorted((int(k) for k in ids), key=lambda k: -len(_P['m'][k]))
        if workers <= 1:
            res = map(_patch_job, order)
        else:
            pool = get_context('fork').Pool(workers); res = pool.imap_unordered(_patch_job, order, chunksize=1)
        for k, r in res:
            if r is not None:
                m = _P['m'][k]; cq[m], cr[m], disp[m] = r
        if workers > 1:
            pool.close(); pool.join()
    finally:
        _P.clear()
    return cq, cr, disp


def s0_of(W, ccl, n_sample=200, seed=0):
    """Area-matched starting grid scale: the S at which a cluster's patch (radius sqrt(n A_hex / pi)) is as wide as the
    disc its centroids spread over (sqrt(2) x their RMS distance from their mean); median over up to n_sample clusters."""
    v = []; K = int(ccl.max()) + 1
    for k in np.random.default_rng(seed).choice(K, min(n_sample, K), replace=False):
        p = W[ccl == k]
        if len(p) > 2:
            rms = np.sqrt(((p - p.mean(0)) ** 2).sum(1).mean()); v.append(np.sqrt(len(p) * H.A_HEX / np.pi) / (np.sqrt(2) * rms))
    return float(np.median(v))


def choose_scale(P0, ccl, ladder, n_clusters=150, workers=8, seed=1):
    """Grid scale: for each factor of the ladder (times s0_of), patches of n_clusters random clusters; the factor with the
    smallest median site move in patch radii wins."""
    K = int(ccl.max()) + 1; s0 = s0_of(P0, ccl); ids = np.random.default_rng(seed).choice(K, min(n_clusters, K), replace=False); res = {}
    sel = np.isin(ccl, ids); sub = np.flatnonzero(sel); remap = {int(k): i for i, k in enumerate(ids)}
    cl2 = np.array([remap[int(k)] for k in ccl[sub]]); nk = np.bincount(cl2); R = np.sqrt(nk * H.A_HEX / np.pi)
    for f in ladder:
        t = time.monotonic(); _, _, disp = build_patches(P0[sub] * s0 * f, cl2, range(len(ids)), workers); mv = disp / R[cl2]
        res[f'{f:g}'] = dict(S=round(s0 * f, 2), median_move_patch_radii=round(float(np.median(mv)), 3), p95=round(float(np.percentile(mv, 95)), 3),
                             median_move_hexagons=round(float(np.median(disp)), 2), seconds=round(time.monotonic() - t, 1))
    best = min(res, key=lambda k: res[k]['median_move_patch_radii'])
    return res[best]['S'], dict(s0=s0, ladder=res, chosen=best, S=res[best]['S'], rule='minimum median site move in patch radii')


# ------------------------------------------------------------------ spacing
def keyof(q, r):
    return (np.asarray(q, np.int64) + 1_000_000) * 2_000_003 + (np.asarray(r, np.int64) + 1_000_000)


def conflicts(cq, cr, ccl, cfam):
    """Pairs of clusters with cells closer than allowed (1 water hexagon; 2 between families)."""
    key = keyof(cq, cr); o = np.argsort(key); ks = key[o]; pairs = []
    for ring, need_other_family in ((RING1, False), (RING2, True)):
        for dq, dr in ring:
            k2 = keyof(cq + dq, cr + dr); p = np.minimum(np.searchsorted(ks, k2), len(ks) - 1); hit = ks[p] == k2
            j = o[p[hit]]; i = np.flatnonzero(hit)
            bad = ccl[i] != ccl[j]
            if need_other_family:
                bad &= cfam[ccl[i]] != cfam[ccl[j]]
            if bad.any():
                pairs.append(np.c_[ccl[i[bad]], ccl[j[bad]]])
    st = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1]]); dup = np.diff(np.r_[st, len(ks)]) > 1
    if dup.any():
        for a in st[dup]:
            pairs.append(np.array([[ccl[o[a]], ccl[o[a + 1]]]]))
    if not pairs:
        return np.zeros((0, 2), np.int64)
    P = np.sort(np.concatenate(pairs), 1); return np.unique(P[P[:, 0] != P[:, 1]], axis=0)


def space(cq, cr, ccl, cfam, K, f=1.3, max_iter=5000):
    """Axial translation per cluster: uniform expansion f about the mean, then one-hexagon steps (the smaller patch gives
    way; a pair stuck for 20 rounds both move) until conflicts() is empty."""
    n_cells = np.bincount(ccl, minlength=K)
    xy = H.hex_center(cq, cr); cen = np.stack([np.bincount(ccl, weights=xy[:, j], minlength=K) for j in range(2)], 1) / np.maximum(n_cells, 1)[:, None]
    tq, tr = H.hex_round((f - 1) * (cen - cen[n_cells > 0].mean(0)))
    tq = tq.astype(np.int64).copy(); tr = tr.astype(np.int64).copy(); start = (tq.copy(), tr.copy()); t = time.monotonic()
    mom = np.zeros((K, 2)); stuck: dict = {}; it = 0
    for it in range(max_iter):
        C = conflicts(cq + tq[ccl], cr + tr[ccl], ccl, cfam)
        if len(C) == 0:
            break
        cpos = cen + H.hex_center(tq, tr); push = np.zeros((K, 2))
        for a, b in C:
            d = cpos[a] - cpos[b]; nd = np.hypot(*d); d = d / nd if nd > 1e-9 else np.array([1.0, 0.0])
            sp = stuck.get((a, b), 0); stuck[(a, b)] = sp + 1
            wa = 1.0 if (n_cells[a] <= n_cells[b] or sp > 20) else 0.0; wb = 1.0 if (n_cells[b] < n_cells[a] or sp > 20) else 0.0
            push[a] += wa * d; push[b] -= wb * d
        hit = np.hypot(push[:, 0], push[:, 1]) > 1e-9
        push[hit] += 0.6 * mom[hit] * np.hypot(push[hit, 0], push[hit, 1])[:, None]
        mv = np.flatnonzero(hit); j = np.argmax(push[mv] @ DIRXY.T, axis=1)
        tq[mv] += H.NB[j, 0]; tr[mv] += H.NB[j, 1]; mom[:] = 0; mom[mv] = DIRXY[j] / np.hypot(*DIRXY[0])
        if it % 50 == 0:
            log(f'space: iteration {it}, {len(C)} conflicting pairs, {len(mv)} moved ({time.monotonic() - t:.0f}s)')
    return tq, tr, start, it, cen


def base_layout(W2, mass, node_cl, fam, S, f=1.3, workers=8):
    """Cells of the base: live finest centroids (mass > 0) laid out per cluster. Returns a dict of arrays (cells sorted by
    cluster, then r, then q)."""
    t0 = time.monotonic(); K = int(node_cl[mass > 0].max()) + 1; live = np.flatnonzero(mass > 0); ccl = node_cl[live]; P = np.asarray(W2, np.float64)[live, :2] * S
    cq, cr, disp = build_patches(P, ccl, range(K), workers); log(f'patches: {len(live):,} cells, {K} clusters, {time.monotonic() - t0:.0f}s')
    tq, tr, start, it, cen = space(cq, cr, ccl, fam, K, f=f); log(f'spacing: {it} iterations, {time.monotonic() - t0:.0f}s')
    fq, fr = cq + tq[ccl], cr + tr[ccl]
    o = np.lexsort((fq, fr, ccl)); inv = np.empty(len(o), np.int64); inv[o] = np.arange(len(o))
    cell_of_cent = np.full(len(mass), -1, np.int64); cell_of_cent[live] = inv
    return dict(S=S, f=f, cq=fq[o], cr=fr[o], ccl=ccl[o], cs=np.r_[0, np.cumsum(np.bincount(ccl, minlength=K))], tq=tq, tr=tr, fam=fam,
                cent_of_cell=live[o], cell_of_cent=cell_of_cent, pre_q=cq[o], pre_r=cr[o], base_mean=cen[np.bincount(ccl, minlength=K) > 0].mean(0),
                site_disp=disp[o], spacing_iterations=it)


# ------------------------------------------------------------------ update: new patches into water
D1 = np.r_[[[0, 0]], RING1]; D2 = np.r_[D1, RING2]


class Occ:
    """Occupancy of the axial grid: owner cluster and family per hexagon (-1 = water)."""

    def __init__(self, qlo, qhi, rlo, rhi):
        self.q0, self.r0 = int(qlo), int(rlo); self.own = np.full((int(qhi - qlo) + 1, int(rhi - rlo) + 1), -1, np.int32); self.fam = self.own.copy()

    def put(self, q, r, k, f):
        self.own[q - self.q0, r - self.r0] = k; self.fam[q - self.q0, r - self.r0] = f

    def find(self, pq, pr, f, tq, tr, R0=48):
        """Translation nearest (tq, tr) by map distance where patch cells (pq, pr) keep the water rule. Returns
        (q, r, distance, tries, free share near the target)."""
        from scipy.signal import fftconvolve
        pq = pq - pq.min(); pr = pr - pr.min()
        fp1 = np.zeros((pq.max() + 3, pr.max() + 3)); fp2 = np.zeros((pq.max() + 5, pr.max() + 5))
        for d in D1:
            fp1[pq + 1 + d[0], pr + 1 + d[1]] = 1
        for d in D2:
            fp2[pq + 2 + d[0], pr + 2 + d[1]] = 1
        R = R0; tries = 0
        while True:
            tries += 1
            a0, b0 = tq - R - 2 - self.q0, tr - R - 2 - self.r0; a1, b1 = a0 + 2 * R + fp2.shape[0], b0 + 2 * R + fp2.shape[1]
            if a0 < 0 or b0 < 0 or a1 > self.own.shape[0] or b1 > self.own.shape[1]:
                self.grow(max(-a0, -b0, a1 - self.own.shape[0], b1 - self.own.shape[1], 0) + 64); continue
            win_o = (self.own[a0:a1, b0:b1] >= 0).astype(np.float32); win_f = ((self.fam[a0:a1, b0:b1] >= 0) & (self.fam[a0:a1, b0:b1] != f)).astype(np.float32)
            c2 = fftconvolve(win_f, fp2[::-1, ::-1], mode='valid'); c1 = fftconvolve(win_o[1:-1, 1:-1], fp1[::-1, ::-1], mode='valid')
            ok = (c1[:2 * R + 1, :2 * R + 1] < 0.5) & (c2[:2 * R + 1, :2 * R + 1] < 0.5)
            if ok.any():
                dq, dr = np.nonzero(ok); dq = dq - R; dr = dr - R; d = np.hypot(*H.hex_center(dq, dr).T); j = int(np.argmin(d))
                return tq + int(dq[j]), tr + int(dr[j]), float(d[j]), tries, float(ok[max(0, R - 6):R + 7, max(0, R - 6):R + 7].mean())
            R *= 2

    def grow(self, m):
        o = np.full((self.own.shape[0] + 2 * m, self.own.shape[1] + 2 * m), -1, np.int32); f = o.copy()
        o[m:-m, m:-m] = self.own; f[m:-m, m:-m] = self.fam; self.own, self.fam = o, f; self.q0 -= m; self.r0 -= m


def update_layout(base, W_new, mass_new, ncl_new, coll_of_new, island_family, S, workers=8):
    """New cells for new finest centroids. base: the base layout (cq, cr, ccl, fam, pre_q, pre_r, base_mean, f).
    W_new (m, 2) map positions of the new centroids, mass_new rows per new centroid, ncl_new new cluster (0..Kn-1) per new
    centroid, coll_of_new placement order (collection index) per new cluster, island_family {collection index: family id}
    for collections placed as islands. A docked new cluster takes the family of the base cluster nearest its patch
    (pre-spacing positions). Patches are placed in collection order, then by id. Returns combined cells and records."""
    from scipy.spatial import cKDTree
    bq, br, bcl, fam_b = base['cq'], base['cr'], base['ccl'], base['fam']; K_b = int(bcl.max()) + 1
    live = np.flatnonzero(mass_new > 0); ncl = ncl_new[live]; Kn = int(ncl_new.max()) + 1 if len(ncl_new) else 0
    empty = dict(cq=bq, cr=br, ccl=bcl, fam=fam_b, fam_new=np.zeros(0, np.int64), cell_of_new=np.full(len(W_new), -1, np.int64), moved_r=np.zeros(0),
                 tries=np.zeros(0, np.int64), free_near=np.zeros(0), n_cells_base=len(bq), K_b=K_b, nearest=np.zeros(0, np.int64))
    if Kn == 0 or len(live) == 0:
        return empty
    P = np.asarray(W_new, np.float64)[live, :2] * S; t = time.monotonic(); cq, cr, disp = build_patches(P, ncl, range(Kn), workers)
    log(f'new patches: {len(live):,} cells, {Kn} clusters, {time.monotonic() - t:.0f}s')
    xy = H.hex_center(cq, cr); nc_n = np.bincount(ncl, minlength=Kn)
    cen_n = np.stack([np.bincount(ncl, weights=xy[:, j], minlength=Kn) for j in range(2)], 1) / np.maximum(nc_n, 1)[:, None]
    iq, ir = H.hex_round((base['f'] - 1) * (cen_n - base['base_mean']))
    xyb = H.hex_center(base['pre_q'], base['pre_r']); nbc = np.bincount(bcl, minlength=K_b)
    cen_b = np.stack([np.bincount(bcl, weights=xyb[:, j], minlength=K_b) for j in range(2)], 1) / np.maximum(nbc, 1)[:, None]
    _, nearest = cKDTree(cen_b).query(cen_n, k=1)
    fam_new = np.array([island_family[int(c)] if int(c) in island_family else int(fam_b[nearest[k]]) for k, c in enumerate(coll_of_new)], np.int64)
    qlo, qhi = min(bq.min(), (cq + iq[ncl]).min()) - 256, max(bq.max(), (cq + iq[ncl]).max()) + 256
    rlo, rhi = min(br.min(), (cr + ir[ncl]).min()) - 256, max(br.max(), (cr + ir[ncl]).max()) + 256
    occ = Occ(qlo, qhi, rlo, rhi); occ.put(bq, br, bcl, fam_b[bcl])
    order = np.lexsort((np.arange(Kn), coll_of_new)); by = {k: np.flatnonzero(ncl == k) for k in range(Kn)}
    tq = np.zeros(Kn, np.int64); tr = np.zeros(Kn, np.int64); moved = np.zeros(Kn); tries = np.zeros(Kn, np.int64); free_near = np.zeros(Kn)
    for j, k in enumerate(order):
        idx = by[int(k)]
        if len(idx) == 0:
            continue
        mq, mr = int(cq[idx].min()), int(cr[idx].min())
        a, b, d, tr_, fr = occ.find(cq[idx], cr[idx], int(fam_new[k]), int(iq[k]) + mq, int(ir[k]) + mr)
        tq[k] = a - mq; tr[k] = b - mr; moved[k] = d; tries[k] = tr_; free_near[k] = fr
        occ.put(cq[idx] + tq[k], cr[idx] + tr[k], K_b + k, fam_new[k])
        if j % 50 == 0:
            log(f'nudge {j}/{Kn} ({time.monotonic() - t:.0f}s)')
    R_hex = np.sqrt(np.maximum(nc_n, 1) * H.A_HEX / np.pi); fq, fr2 = cq + tq[ncl], cr + tr[ncl]
    o = np.lexsort((fq, fr2, ncl)); inv = np.empty(len(o), np.int64); inv[o] = np.arange(len(o))
    cell_of_new = np.full(len(W_new), -1, np.int64); cell_of_new[live] = len(bq) + inv
    return dict(cq=np.r_[bq, fq[o]], cr=np.r_[br, fr2[o]], ccl=np.r_[bcl, K_b + ncl[o]], fam=np.r_[fam_b, fam_new], fam_new=fam_new, cell_of_new=cell_of_new,
                moved_r=moved / R_hex, tries=tries, free_near=free_near, n_cells_base=len(bq), K_b=K_b, nearest=nearest, new_site_disp=disp[o])
