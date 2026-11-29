"""Hexagon grid: pointy-top hexagons of circumradius 1, axial (q, r); centre x = sqrt(3) * (q + r/2), y = 1.5 * r.
Coarse levels, Morton order, neighbours, label points and territory checks. No I/O."""
from __future__ import annotations

import heapq, math, time

import numpy as np
from scipy.spatial import cKDTree

S3 = math.sqrt(3.0)
A_HEX = 1.5 * S3            # area of a hexagon of circumradius 1
NB = np.array([(1, 0), (-1, 0), (0, 1), (0, -1), (1, -1), (-1, 1)], np.int64)
RING2 = np.array([(dq, dr) for dq in range(-2, 3) for dr in range(-2, 3) if 0 < max(abs(dq), abs(dr), abs(dq + dr)) <= 2], np.int64)
CELL_TARGET = 64


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def hex_center(q, r):
    q = np.asarray(q, np.float64); r = np.asarray(r, np.float64); return np.stack([S3 * (q + r / 2), 1.5 * r], -1)


def hex_round(xy):
    """Map units -> nearest axial (q, r)."""
    xy = np.asarray(xy, np.float64)
    qf = (S3 / 3 * xy[..., 0] - 1 / 3 * xy[..., 1]); rf = 2 / 3 * xy[..., 1]; sf = -qf - rf
    q = np.round(qf); r = np.round(rf); s = np.round(sf)
    dq, dr, ds = np.abs(q - qf), np.abs(r - rf), np.abs(s - sf)
    fq = (dq > dr) & (dq > ds); fr = ~fq & (dr > ds)
    q = np.where(fq, -r - s, q); r = np.where(fr, -q - s, r)
    return q.astype(np.int64), r.astype(np.int64)


def coarse(q, r, L):
    """Level-L coarse hexagon of axial (q, r): cube rounding of (q / 2^L, r / 2^L), ties half up (the page's rule)."""
    sc = float(1 << L); x = np.asarray(q, np.float64) / sc; z = np.asarray(r, np.float64) / sc; y = -x - z
    rx, ry, rz = np.floor(x + 0.5), np.floor(y + 0.5), np.floor(z + 0.5)
    dx, dy, dz = np.abs(rx - x), np.abs(ry - y), np.abs(rz - z)
    a = (dx > dy) & (dx > dz); b = ~a & (dy > dz)
    rx = np.where(a, -ry - rz, rx); ry = np.where(b, -rx - rz, ry); rz = np.where(~a & ~b, -rx - ry, rz)
    return rx.astype(np.int64), rz.astype(np.int64)


def hex_dist(q1, r1, q2, r2):
    dq = q1 - q2; dr = r1 - r2; return (np.abs(dq) + np.abs(dr) + np.abs(dq + dr)) // 2


def morton_rank(P):
    """Order of points along a Morton curve over their bounding box (keeps neighbours together)."""
    lo = P.min(0); s = np.maximum(P.max(0) - lo, 1e-12)
    q = np.minimum(((P - lo) / s * 65535).astype(np.uint64), np.uint64(65535))
    def spread(v):
        for sh, m in ((8, 0x00FF00FF), (4, 0x0F0F0F0F), (2, 0x33333333), (1, 0x55555555)):
            v = (v | (v << np.uint64(sh))) & np.uint64(m)
        return v
    key = spread(q[:, 0]) | (spread(q[:, 1]) << np.uint64(1))
    o = np.argsort(key, kind='stable'); rank = np.empty(len(P), np.int64); rank[o] = np.arange(len(P)); return rank


# ------------------------------------------------------------------ measures
def neighbour_index(cq, cr):
    """(n, 6) index of each cell's neighbour in the cell arrays, -1 where there is none."""
    key = (cq.astype(np.int64) + 40000) * 100000 + (cr.astype(np.int64) + 40000)
    o = np.argsort(key); ks = key[o]; out = np.full((len(cq), 6), -1, np.int64)
    for j, (dq, dr) in enumerate(NB):
        k2 = (cq.astype(np.int64) + dq + 40000) * 100000 + (cr.astype(np.int64) + dr + 40000)
        p = np.searchsorted(ks, k2); p = np.minimum(p, len(ks) - 1); hit = ks[p] == k2
        out[hit, j] = o[p[hit]]
    return out


def label_points(cells_q, cells_r, cluster_of_cell, n_clusters, nbr=None):
    """Per cluster, the cell farthest (in hexagon steps) from its border; returns (cell index, depth)."""
    nbr = neighbour_index(cells_q, cells_r) if nbr is None else nbr
    cl = cluster_of_cell
    same = np.where(nbr >= 0, cl[np.maximum(nbr, 0)] == cl[:, None], False)
    depth = np.zeros(len(cl), np.int64); cur = np.ones(len(cl), bool); d = 0
    while cur.any():
        d += 1; depth[cur] = d
        alive = np.where(nbr >= 0, cur[np.maximum(nbr, 0)], False)
        cur = cur & (same & alive).all(1)
    best = np.full(n_clusters, -1, np.int64); bd = np.zeros(n_clusters, np.int64)
    o = np.lexsort((-depth, cl)); first = np.r_[True, cl[o][1:] != cl[o][:-1]]
    best[cl[o][first]] = o[first]; bd[cl[o][first]] = depth[o][first]
    return best, bd


def territory_checks(cells_q, cells_r, cl):
    """Connected patches per cluster and whether any two clusters' cells are adjacent."""
    key = {(int(a), int(b)): int(c) for a, b, c in zip(cells_q, cells_r, cl)}
    touching = 0; peninsula = 0
    for (q, r), c in key.items():
        same = 0
        for dq, dr in NB:
            v = key.get((q + int(dq), r + int(dr)))
            if v is not None and v != c:
                touching += 1
            elif v == c:
                same += 1
        peninsula += same <= 1
    # components
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    idx = {k: i for i, k in enumerate(key)}; a, b = [], []
    for (q, r), i in idx.items():
        for dq, dr in NB:
            j = idx.get((q + int(dq), r + int(dr)))
            if j is not None and key[(q + int(dq), r + int(dr))] == key[(q, r)]:
                a.append(i); b.append(j)
    n = len(idx); _, comp = connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(n, n)), directed=False)
    clv = np.array(list(key.values())); pairs = np.unique(np.c_[clv, comp], axis=0)
    per = np.bincount(pairs[:, 0])
    return dict(adjacent_cell_pairs_of_different_clusters=touching // 2, clusters_not_one_patch=int((per > 1).sum()),
                single_neighbour_cells=int(peninsula), single_neighbour_share=round(peninsula / max(n, 1), 4))
