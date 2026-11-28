"""`place` layout: hexagons at true round 1 map positions, uneven counts, clusters cut over hexagons, patches spaced
rigidly with water between.

  1. grid: round 1 unit positions * S -> axial hexagons (S chosen so a median cluster region has ~100-150 hexagons)
  2. regions: each occupied hexagon goes to the cluster with most pictures in it; empty hexagons within GROW steps
     of an occupied one go to a neighbouring owner; each cluster keeps its largest connected part, holes filled.
     Regions are disjoint, so every hexagon is in exactly one cluster.
  3. blend (the 3D interiors' equal-mass blend, part-way): a picture's position moves a fraction b of the way from its
     round 1 position to the centre of the hexagon an equal-count co-bisection of its cluster's region gives it; its
     hexagon is the region hexagon nearest the blended position. Region hexagons left empty are dropped.
  4. spacing: each patch moves rigidly by an axial translation, first (f - 1) * its centre (uniform expansion), then one
     hexagon step at a time away from any patch that comes within 1 hexagon (2 between families) until none does.
"""
from __future__ import annotations

import time

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

import hexlib as H
from hexlib import log

HEXSTRUCT = np.array([[0, 1, 1], [1, 1, 1], [1, 1, 0]], bool)     # axial neighbours in a [q, r] array
RING1 = H.NB
RING2 = np.array([(dq, dr) for dq in range(-2, 3) for dr in range(-2, 3) if max(abs(dq), abs(dr), abs(dq + dr)) == 2], np.int64)
DIRS = H.NB.astype(np.float64)
DIRXY = H.hex_center(H.NB[:, 0], H.NB[:, 1])


def keyof(q, r):
    return (np.asarray(q, np.int64) + 1_000_000) * 2_000_003 + (np.asarray(r, np.int64) + 1_000_000)


def regions(qr_rows, lab, K, grow=2):
    """Disjoint cluster regions on the hexagon grid. Returns (rq, rr, rcl) arrays of region hexagons."""
    q, r = qr_rows; q0, r0 = q.min() - grow - 2, r.min() - grow - 2
    A = np.full((q.max() - q0 + grow + 3, r.max() - r0 + grow + 3), -1, np.int64)
    flat = (q - q0) * A.shape[1] + (r - r0)
    u, c = np.unique(flat * K + lab, return_counts=True); p, l = u // K, u % K
    o = np.lexsort((-c, p)); first = np.r_[True, p[o][1:] != p[o][:-1]]
    A.ravel()[p[o][first]] = l[o][first]
    occupied = A >= 0
    for _ in range(grow):
        B = A.copy()
        for dq, dr in RING1:
            sh = np.full_like(A, -1)
            sq = slice(max(dq, 0), A.shape[0] + min(dq, 0)); dq_ = slice(max(-dq, 0), A.shape[0] + min(-dq, 0))
            sr = slice(max(dr, 0), A.shape[1] + min(dr, 0)); dr_ = slice(max(-dr, 0), A.shape[1] + min(-dr, 0))
            sh[dq_, dr_] = A[sq, sr]                                   # sh[q, r] = A[q + dq, r + dr]
            m = (B < 0) & (sh >= 0); B[m] = sh[m]
        A = B
    out = np.full_like(A, -1); objs = ndi.find_objects(A + 1, max_label=K)
    for k in range(K):
        sl = objs[k]
        if sl is None:
            continue
        sub = A[sl] == k; lb, nl = ndi.label(sub, HEXSTRUCT)
        if nl == 0:
            continue
        sz = np.bincount(lb.ravel()); sz[0] = 0; main = ndi.binary_fill_holes(lb == np.argmax(sz), HEXSTRUCT)
        tgt = out[sl]; tgt[main & (tgt < 0)] = k
    iq, ir = np.nonzero(out >= 0)
    return iq + q0, ir + r0, out[iq, ir], int(occupied.sum())


def sort_regions(rq, rr, rcl, K):
    o = np.argsort(rcl, kind='stable'); return rq[o], rr[o], rcl[o], np.r_[0, np.cumsum(np.bincount(rcl[o], minlength=K))]


def even_targets(P_map, lab, rq, rr, rs, K):
    """Centre of the hexagon an equal-count co-bisection of each cluster's region gives each row (regions sorted)."""
    Hc = H.hex_center(rq, rr); ro = np.argsort(lab, kind='stable'); ls = np.r_[0, np.cumsum(np.bincount(lab, minlength=K))]
    tgt = np.empty_like(P_map)
    for k in range(K):
        rows = ro[ls[k]:ls[k + 1]]
        if len(rows):
            Hk = Hc[rs[k]:rs[k + 1]]; tgt[rows] = Hk[H.cobisect(P_map[rows], Hk)]
    return tgt


def bin_rows(P_map, lab, rq, rr, rs, K, b, tgt=None):
    """Hexagon of each row (index into the sorted region arrays) after a part-way blend b towards the even spread."""
    Hc = H.hex_center(rq, rr); ro = np.argsort(lab, kind='stable'); ls = np.r_[0, np.cumsum(np.bincount(lab, minlength=K))]
    cell = np.empty(len(lab), np.int64)
    for k in range(K):
        rows = ro[ls[k]:ls[k + 1]]
        if len(rows) == 0:
            continue
        if rs[k + 1] == rs[k]:
            raise RuntimeError(f'cluster {k} has no region')
        P = P_map[rows] if b == 0 else (1 - b) * P_map[rows] + b * tgt[rows]
        _, j = cKDTree(Hc[rs[k]:rs[k + 1]]).query(P, k=1); cell[rows] = rs[k] + j
    return cell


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
    # a cell on the same hexagon as another cluster's cell is a conflict too
    st = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1]]); dup = np.diff(np.r_[st, len(ks)]) > 1
    if dup.any():
        for a in st[dup]:
            pairs.append(np.array([[ccl[o[a]], ccl[o[a + 1]]]]))
    if not pairs:
        return np.zeros((0, 2), np.int64)
    P = np.concatenate(pairs); P = np.sort(P, 1); return np.unique(P[P[:, 0] != P[:, 1]], axis=0)


def space(cq, cr, ccl, cfam, K, f=1.3, fixed=None, init=None, max_iter=5000):
    """Axial translation per cluster so no two patches come too close. Base cells (fixed clusters) never move."""
    n_cells = np.bincount(ccl, minlength=K)
    xy = H.hex_center(cq, cr); cen = np.stack([np.bincount(ccl, weights=xy[:, j], minlength=K) for j in range(2)], 1) / np.maximum(n_cells, 1)[:, None]
    fixed = np.zeros(K, bool) if fixed is None else fixed
    if init is None:
        tq, tr = H.hex_round((f - 1) * (cen - cen[n_cells > 0].mean(0)))
    else:
        tq, tr = init
    tq = np.where(fixed, 0, tq) if init is None else tq; tr = np.where(fixed, 0, tr) if init is None else tr
    tq = tq.astype(np.int64).copy(); tr = tr.astype(np.int64).copy(); start = (tq.copy(), tr.copy()); t = time.monotonic()
    mom = np.zeros((K, 2)); stuck = {}
    for it in range(max_iter):
        C = conflicts(cq + tq[ccl], cr + tr[ccl], ccl, cfam)
        if len(C) == 0:
            break
        cpos = cen + H.hex_center(tq, tr)
        push = np.zeros((K, 2)); age_hit = np.zeros(K, bool)
        for a, b in C:
            if fixed[a] and fixed[b]:
                continue
            d = cpos[a] - cpos[b]; nd = np.hypot(*d)
            d = d / nd if nd > 1e-9 else np.array([1.0, 0.0])
            # the smaller patch gives way; a pair stuck for long makes both move
            stuckpair = stuck.get((a, b), 0); stuck[(a, b)] = stuckpair + 1
            wa = 0.0 if fixed[a] else (1.0 if (n_cells[a] <= n_cells[b] or fixed[b] or stuckpair > 20) else 0.0)
            wb = 0.0 if fixed[b] else (1.0 if (n_cells[b] < n_cells[a] or fixed[a] or stuckpair > 20) else 0.0)
            push[a] += wa * d; push[b] -= wb * d
        hit = np.hypot(push[:, 0], push[:, 1]) > 1e-9
        push[hit] += 0.6 * mom[hit] * np.hypot(push[hit, 0], push[hit, 1])[:, None]
        mv = np.flatnonzero(hit & ~fixed)
        j = np.argmax(push[mv] @ DIRXY.T, axis=1)
        tq[mv] += H.NB[j, 0]; tr[mv] += H.NB[j, 1]
        mom[:] = 0; mom[mv] = DIRXY[j] / np.hypot(*DIRXY[0])
        moved = mv
        if it % 50 == 0:
            log(f'space: iteration {it}, {len(C)} conflicting pairs, {len(moved)} moved ({time.monotonic() - t:.0f}s)')
    return tq, tr, start, it, cen


def nudge(fixed_q, fixed_r, fixed_cl, fam, new_q, new_r, new_cl, init_q, init_r, order, max_rad=400):
    """fixed_q, fixed_r: the placed cells at their FINAL positions. Place each new patch (in `order`) at the translation nearest its initial one where it keeps one hexagon of water to
    every placed cell (two to other families). Placed patches never move. Returns translations and ring distance moved."""
    near1 = {}; near2 = {}

    def add(q, r, k):
        f = int(fam[k])
        for dq, dr in np.r_[[[0, 0]], RING1]:
            near1.setdefault((int(q + dq), int(r + dr)), set()).add(k)
        for dq, dr in RING2:
            near2.setdefault((int(q + dq), int(r + dr)), set()).add(f)
    for q, r, k in zip(fixed_q, fixed_r, fixed_cl):
        add(q, r, int(k))
    tq = np.zeros(int(new_cl.max()) + 1, np.int64); tr = np.zeros_like(tq); dist = np.zeros_like(tq)
    by = {int(k): np.flatnonzero(new_cl == k) for k in np.unique(new_cl)}
    for k in order:
        idx = by[int(k)]; pq, pr = new_q[idx], new_r[idx]; f = int(fam[k]); done = False
        for rad in range(0, max_rad):
            ring = [(0, 0)] if rad == 0 else [(dq, dr) for dq in range(-rad, rad + 1) for dr in range(max(-rad, -dq - rad), min(rad, -dq + rad) + 1)
                                              if max(abs(dq), abs(dr), abs(dq + dr)) == rad]
            for dq, dr in ring:
                ok = True
                for q, r in zip(pq, pr):
                    key = (int(q + init_q[k] + dq), int(r + init_r[k] + dr))
                    s1 = near1.get(key)
                    if s1 and (s1 - {k}):
                        ok = False; break
                    s2 = near2.get(key)
                    if s2 and (s2 - {f}):
                        ok = False; break
                if ok:
                    tq[k], tr[k], dist[k] = init_q[k] + dq, init_r[k] + dr, rad; done = True; break
            if done:
                break
        assert done, f'no room for patch {k}'
        for q, r in zip(pq, pr):
            add(q + tq[k], r + tr[k], int(k))
    return tq, tr, dist
