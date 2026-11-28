"""hexmap-1: equal-count hexagon cells, cluster territories on one global grid, families. Shared by the drivers in build.py.

Grid: pointy-top hexagons, circumradius 1, axial (q, r); centre x = sqrt(3) * (q + r/2), y = 1.5 * r.

Layout of the base (cartogram):
  1. each cluster k needs Q_k = ceil(n_k / 64) cells; its disc radius R_k = sqrt(Q_k * A_hex / pi) * 1.05
  2. round 1 cluster centres are scaled so nearest neighbours' discs just touch, then discs are pushed apart until
     every pair is separated by its water gap (GAP_IN inside a family, GAP_OUT between families)
  3. territories grow on the grid from their disc centres, concurrently, nearest-first by distance / R_k; a hexagon is
     taken only if no hexagon within 1 (same family) or 2 (other family) belongs to another cluster, so territories never
     touch and families have two hexagons of water. A territory only grows from its own frontier, so it is one patch.
  4. inside a territory, pictures go to hexagons by recursive co-bisection: split the hexagons in two along their
     longer axis, split the pictures at the same axis in the same proportion, recurse. Counts per cell differ by at most
     one inside a cluster, and the round 1 arrangement is kept.
"""
from __future__ import annotations

import heapq, math, time

import numpy as np
from scipy.spatial import cKDTree

S3 = math.sqrt(3.0)
A_HEX = 1.5 * S3            # area of a hexagon of circumradius 1
NB = np.array([(1, 0), (-1, 0), (0, 1), (0, -1), (1, -1), (-1, 1)], np.int64)
RING2 = np.array([(dq, dr) for dq in range(-2, 3) for dr in range(-2, 3) if 0 < max(abs(dq), abs(dr), abs(dq + dr)) <= 2], np.int64)
CELL_TARGET = 64
GAP_IN, GAP_OUT = 2.2, 4.4  # disc separation (map units) inside / between families: a hexagon is sqrt(3) = 1.73 wide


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


# ------------------------------------------------------------------ cartogram
def quotas(n):
    return np.maximum(1, np.ceil(np.asarray(n) / CELL_TARGET).astype(np.int64))


def disc_radius(Q):
    return np.sqrt(np.asarray(Q) * A_HEX / math.pi) * 1.05


def separate(C, R, fam, fixed=None, iters=2000, tol=1e-3):
    """Push discs apart until |ci - cj| >= Ri + Rj + gap(fi, fj). fixed discs do not move."""
    P = np.asarray(C, np.float64).copy(); n = len(P); fixed = np.zeros(n, bool) if fixed is None else np.asarray(fixed, bool)
    mob = (~fixed).astype(np.float64)
    for it in range(iters):
        tree = cKDTree(P); rmax = R.max() * 2 + GAP_OUT
        pairs = tree.query_pairs(rmax, output_type='ndarray')
        if len(pairs) == 0:
            break
        i, j = pairs[:, 0], pairs[:, 1]
        need = R[i] + R[j] + np.where(fam[i] == fam[j], GAP_IN, GAP_OUT)
        d = P[j] - P[i]; dist = np.linalg.norm(d, axis=1)
        ov = need - dist; m = ov > tol
        if not m.any():
            break
        i, j, d, dist, ov = i[m], j[m], d[m], dist[m], ov[m]
        u = d / np.maximum(dist, 1e-9)[:, None]
        wi, wj = mob[i], mob[j]; tot = np.maximum(wi + wj, 1e-9)
        step = np.zeros_like(P)
        np.add.at(step, i, -u * (ov * wi / tot * 0.5)[:, None]); np.add.at(step, j, u * (ov * wj / tot * 0.5)[:, None])
        P += step
    return P, it


def initial_scale(C, R):
    d, j = cKDTree(C).query(C, k=2); d, j = d[:, 1], j[:, 1]
    return float(np.median((R + R[j]) / np.maximum(d, 1e-12)))


# ------------------------------------------------------------------ territories on the grid
class Grid:
    def __init__(self, half):
        self.h = int(half); n = 2 * self.h + 1
        self.owner = np.full((n, n), -1, np.int32)        # [q + h, r + h]
        self.fam = np.full((n, n), -1, np.int32)

    def ok(self, q, r, k, f):
        h = self.h; o = self.owner; F = self.fam
        if o[q + h, r + h] != -1:
            return False
        for dq, dr in NB:
            v = o[q + dq + h, r + dr + h]
            if v != -1 and v != k:
                return False
        for dq, dr in RING2:
            if F[q + dq + h, r + dr + h] not in (-1, f):
                return False
        return True

    def take(self, q, r, k, f):
        self.owner[q + self.h, r + self.h] = k; self.fam[q + self.h, r + self.h] = f


def grow(grid: Grid, centres, Q, fam, ids):
    """Grow the territories `ids` (indices into centres / Q / fam) concurrently. Returns {k: (qs, rs)} and stuck ids."""
    R = disc_radius(Q); heap = []; got = {int(k): [] for k in ids}; seen = set()
    for k in ids:
        q0, r0 = hex_round(centres[k]); q0, r0 = int(q0), int(r0)
        if not grid.ok(q0, r0, k, fam[k]):           # seed blocked: nearest free valid hexagon by a ring search
            found = False
            for rad in range(1, 400):
                for dq in range(-rad, rad + 1):
                    for dr in range(max(-rad, -dq - rad), min(rad, -dq + rad) + 1):
                        if hex_dist(dq, dr, 0, 0) == rad and grid.ok(q0 + dq, r0 + dr, k, fam[k]):
                            q0, r0, found = q0 + dq, r0 + dr, True; break
                    if found:
                        break
                if found:
                    break
        heapq.heappush(heap, (0.0, int(k), q0, r0)); seen.add((int(k), q0, r0))
    while heap:
        p, k, q, r = heapq.heappop(heap)
        if len(got[k]) >= Q[k] or not grid.ok(q, r, k, fam[k]):
            continue
        grid.take(q, r, k, fam[k]); got[k].append((q, r))
        if len(got[k]) >= Q[k]:
            continue
        for dq, dr in NB:
            qq, rr = q + dq, r + dr
            if (k, qq, rr) in seen:
                continue
            seen.add((k, qq, rr))
            d = np.hypot(*(hex_center(qq, rr) - centres[k])) / R[k]
            heapq.heappush(heap, (float(d), k, int(qq), int(rr)))
    stuck = [k for k in got if len(got[k]) < Q[k]]
    return {k: (np.array([a for a, _ in v], np.int64), np.array([b for _, b in v], np.int64)) for k, v in got.items()}, stuck


# ------------------------------------------------------------------ pictures into hexagons
def cobisect(P, H):
    """P (n, 2) picture positions, H (m, 2) hexagon centres -> cell index (0..m-1) per picture, counts differ by <= 1."""
    out = np.empty(len(P), np.int64)

    def rec(pi, hi):
        if len(hi) == 1:
            out[pi] = hi[0]; return
        hs = H[hi]; ax = int(np.argmax(hs.max(0) - hs.min(0)))
        ho = hi[np.argsort(hs[:, ax], kind='stable')]; m1 = len(hi) // 2
        po = pi[np.argsort(P[pi, ax], kind='stable')]; n1 = int(round(len(pi) * m1 / len(hi)))
        rec(po[:n1], ho[:m1]); rec(po[n1:], ho[m1:])
    rec(np.arange(len(P)), np.arange(len(H)))
    return out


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
