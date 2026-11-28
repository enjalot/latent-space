"""Cluster overlay for a map2d bundle: outlines, names carried over from 3D rooms, compactness and contiguity.

Outline of cluster k = boundary of the largest 8-connected region of pixels (G x G over the unit square) where k holds
the most rows, holes filled, simplified to at most 64 vertices. That is the cluster's Voronoi cell clipped to where its
rows are, measured on the rows themselves rather than on the centres.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from bundle import log


def _rdp(P, eps):
    if len(P) < 3:
        return P
    a, b = P[0], P[-1]; ab = b - a; L = np.hypot(*ab)
    d = np.abs(np.cross(ab, P - a)) / L if L > 0 else np.hypot(*(P - a).T)
    i = int(np.argmax(d))
    if d[i] > eps:
        return np.vstack([_rdp(P[:i + 1], eps)[:-1], _rdp(P[i:], eps)])
    return np.vstack([a, b])


def simplify(ring, max_v=64):
    """Ring (closed, first != last) -> at most max_v vertices by Ramer-Douglas-Peucker with a growing tolerance."""
    if len(ring) <= max_v:
        return ring
    # split the closed ring at the two most distant points so RDP has stable endpoints
    i0 = 0; i1 = int(np.argmax(np.hypot(*(ring - ring[0]).T)))
    A = ring[i0:i1 + 1]; B = np.vstack([ring[i1:], ring[:1]])
    eps = 0.5
    while True:
        s = np.vstack([_rdp(A, eps)[:-1], _rdp(B, eps)[:-1]])
        if len(s) <= max_v:
            return s
        eps *= 1.4


def majority_grid(xy, label, G):
    ix = np.minimum((xy[:, 0] * G).astype(np.int64), G - 1); iy = np.minimum((xy[:, 1] * G).astype(np.int64), G - 1)
    pix = iy * G + ix
    K = int(label.max()) + 1
    u, c = np.unique(pix * K + label.astype(np.int64), return_counts=True)
    p, l = u // K, u % K
    o = np.lexsort((-c, p)); p, l, c = p[o], l[o], c[o]
    first = np.r_[True, p[1:] != p[:-1]]
    grid = np.full(G * G, -1, np.int64); grid[p[first]] = l[first]
    return grid.reshape(G, G), pix


def outlines(xy, label, n_clusters, G=2048, max_v=64, close_px=4):
    """Polygons (unit-square coordinates) and contiguity per cluster.

    Rows sit in tight clumps (the placement puts each row within .45 of its centroid's gap), so the occupied pixels are
    specks. Regions are therefore measured on the occupied pixels grown by close_px: an empty pixel within close_px of an
    occupied one belongs to the nearest occupied pixel's owner (the Voronoi cell clipped to a band around its rows)."""
    import contourpy
    raw, pix = majority_grid(xy, label, G)
    dist, (iy, ix) = ndi.distance_transform_edt(raw < 0, return_indices=True)
    grid = np.where(dist <= close_px, raw[iy, ix], -1)
    rows_in = np.bincount(label, minlength=n_clusters).astype(np.int64)
    objs = ndi.find_objects(grid + 1, max_label=n_clusters)
    polys = [None] * n_clusters; main_share = np.zeros(n_clusters); n_comp = np.zeros(n_clusters, np.int32)
    comp_of_pixel = np.zeros(G * G, np.int32)               # 1 where the pixel is in its owner's largest component
    S8 = np.ones((3, 3), bool)
    for k in range(n_clusters):
        sl = objs[k]
        if sl is None:
            polys[k] = []; continue
        sub = grid[sl] == k
        lab, nl = ndi.label(sub, S8)
        sizes = np.bincount(lab.ravel(), minlength=nl + 1); sizes[0] = 0
        big = int(np.argmax(sizes)); n_comp[k] = nl
        main = lab == big
        yy, xx = np.nonzero(main)
        comp_of_pixel[(yy + sl[0].start) * G + (xx + sl[1].start)] = 1
        filled = ndi.binary_fill_holes(main)
        pad = np.pad(filled, 1).astype(np.float64)
        lines = contourpy.contour_generator(z=pad).lines(0.5)
        ring = max(lines, key=len)[:-1] if lines else np.zeros((0, 2))
        ring = simplify(ring, max_v)
        # contour coords are (col, row) in the padded crop; pixel centre i maps to (i + 0.5) / G
        X = (ring[:, 0] - 1 + sl[1].start + 0.5) / G; Y = (ring[:, 1] - 1 + sl[0].start + 0.5) / G
        polys[k] = [[round(float(a), 6), round(float(b), 6)] for a, b in zip(X, Y)]
    gl = raw.ravel()[pix]
    in_main = (gl == label) & (comp_of_pixel[pix] == 1)
    main_share = np.bincount(label, weights=in_main.astype(np.float64), minlength=n_clusters) / np.maximum(rows_in, 1)
    owned = np.bincount(label, weights=(gl == label).astype(np.float64), minlength=n_clusters) / np.maximum(rows_in, 1)
    return polys, main_share, owned, n_comp


def nearest_centre_share(xy, label, centres):
    _, j = cKDTree(centres).query(xy, k=1, workers=16)
    return (j == label)


def carry_names(label, label3d, names3d: dict, n_clusters):
    """For each 2D cluster, the 3D room holding most of its rows, and that share."""
    K3 = int(label3d.max()) + 1
    u, c = np.unique(label.astype(np.int64) * K3 + label3d.astype(np.int64), return_counts=True)
    k2, k3 = u // K3, u % K3
    o = np.lexsort((-c, k2)); k2, k3, c = k2[o], k3[o], c[o]
    first = np.r_[True, k2[1:] != k2[:-1]]
    tot = np.bincount(label, minlength=n_clusters)
    best = np.full(n_clusters, -1, np.int64); share = np.zeros(n_clusters)
    best[k2[first]] = k3[first]; share[k2[first]] = c[first] / np.maximum(tot[k2[first]], 1)
    return [names3d.get(int(b), f'cluster {i}') for i, b in enumerate(best)], best, share


def cluster_table(xy, label, ref, coll, coll_keys, names, name_from, overlap, state, n_clusters, seed=0, n_rep=16, G=2048):
    """clusters.json records + the compactness / contiguity measures."""
    t = __import__('time').monotonic()
    n = np.bincount(label, minlength=n_clusters)
    cx = np.bincount(label, weights=xy[:, 0], minlength=n_clusters) / np.maximum(n, 1)
    cy = np.bincount(label, weights=xy[:, 1], minlength=n_clusters) / np.maximum(n, 1)
    polys, main_share, owned, n_comp = outlines(xy, label, n_clusters, G=G)
    log(f'clusters: outlines in {__import__("time").monotonic() - t:.0f}s')
    near = nearest_centre_share(xy, label, np.c_[cx, cy])
    near_k = np.bincount(label, weights=near.astype(np.float64), minlength=n_clusters) / np.maximum(n, 1)
    mix = np.zeros((n_clusters, len(coll_keys)), np.int64)
    np.add.at(mix, (label, coll.astype(np.int64)), 1)
    o = np.argsort(label, kind='stable'); st = np.r_[0, np.cumsum(n)]
    rng = np.random.default_rng(seed); recs = []
    for k in range(n_clusters):
        mem = o[st[k]:st[k + 1]]
        rep = mem if len(mem) <= n_rep else np.sort(rng.choice(mem, n_rep, replace=False))
        recs.append(dict(id=k, name=names[k], name_overlap=round(float(overlap[k]), 4), name_from=name_from[k],
                         n=int(n[k]), cx=round(float(cx[k]), 6), cy=round(float(cy[k]), 6), state=state[k],
                         collection_mix={coll_keys[c]: int(mix[k, c]) for c in range(len(coll_keys)) if mix[k, c]},
                         polygon=polys[k], rep=[int(ref[r]) for r in rep],
                         contiguous_share=round(float(main_share[k]), 4), owned_share=round(float(owned[k]), 4),
                         nearest_centre_share=round(float(near_k[k]), 4), regions=int(n_comp[k])))
    w = n / n.sum()
    stats = dict(
        n_clusters=int(n_clusters), grid_px=G, region_close_px=4,
        rows_nearest_own_centre=round(float(near.mean()), 4),
        rows_in_main_region=round(float((main_share * w).sum()), 4),
        rows_in_pixels_cluster_owns=round(float((owned * w).sum()), 4),
        clusters_single_region=round(float((n_comp == 1).mean()), 4),
        clusters_main_region_ge_90pct_rows=round(float((main_share >= 0.9).mean()), 4),
        cluster_rows_median=float(np.median(n)), cluster_rows_p05=float(np.percentile(n, 5)), cluster_rows_p95=float(np.percentile(n, 95)),
        name_overlap_median=round(float(np.median(overlap)), 4), name_overlap_lt_50pct=round(float((overlap < 0.5).mean()), 4),
    )
    return recs, stats
