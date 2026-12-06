"""Coast distance field (`design-1`): the signed distance to the coast in map units, as a tile pyramid on the far frame.

Land = the union of the bundle's hexagons. The deepest level (first texel <= 0.15 map units) is computed per tile with
a border of WATER_MAX + 2 texels: an exact Euclidean distance transform of the hexagon raster gives each texel its
nearest land (water) texel, then the distance is measured exactly to that texel's hexagon and its six neighbours.
Coarser levels: 2 x 2 means of the decoded distance (absent = WATER_MAX). Format: docs/hexmap-format.md.
"""
from __future__ import annotations

import math, shutil

import numpy as np

from . import hexlib as H
from .design import TILE, Bundle, build_pyramid, pixel_centres, quad, save_webp, sd_hex, log

WATER_MAX = 32.0          # map units: the outermost contour (24) plus a margin
LAND_MAX = 4.0
COAST_V = 64
TEXEL_MAX = 0.3           # deepest level: the first whose texel is at most this many map units (0.25 for every current
                          # bundle: far tmax + 1; 0.15 gives 0.125, about 3x the bytes, for half the error near the coast)


def encode(d):
    d = np.asarray(d, np.float64)
    v = np.where(d >= 0, COAST_V + (255 - COAST_V) * np.sqrt(np.minimum(np.abs(d), WATER_MAX) / WATER_MAX),
                 COAST_V - COAST_V * np.sqrt(np.minimum(np.abs(d), LAND_MAX) / LAND_MAX))
    return np.clip(np.round(v), 0, 255).astype(np.uint8)


def decode(v):
    u = np.asarray(v, np.float64) - COAST_V
    return np.where(u >= 0, WATER_MAX * (u / (255 - COAST_V)) ** 2, -LAND_MAX * (u / COAST_V) ** 2)


def deepest_level(Hh, texel_max=TEXEL_MAX):
    t = 0
    while 2 * Hh / (TILE * 2 ** t) > texel_max:
        t += 1
    return t


def tile_field(lk, Hh, T, x, y):
    """Exact signed distance (float32, TILE x TILE) for tile (x, y) of level T, or None when no land is within reach."""
    from scipy.ndimage import distance_transform_edt
    u = 2 * Hh / (1 << T) / TILE; B = int(math.ceil((WATER_MAX + 1.5) / u)) + 2
    X, Y, _ = pixel_centres(Hh, T, x, y, border=B); N = len(X)
    XX, YY = np.meshgrid(X, Y); qq, rr = H.hex_round(np.stack([XX, YY], -1))
    _, land = lk.get(qq.ravel(), rr.ravel()); land = land.reshape(N, N)
    if not land.any():
        return None
    c = (slice(B, B + TILE), slice(B, B + TILE))
    D = np.full((TILE, TILE), WATER_MAX, np.float64)
    px, py = XX[c], YY[c]

    def refine(sel, ny, nx, want_land, cap):
        """distance from the selected crop texels to the nearest hexagon among (the hexagon of their nearest
        opposite texel and its 6 neighbours) that is land (want_land) or water"""
        nq, nr = qq[ny, nx], rr[ny, nx]; sx, sy = px[sel], py[sel]; best = np.full(len(sx), np.inf)
        for dq, dr in [(0, 0)] + [tuple(v) for v in H.NB]:
            cq, cr = nq + dq, nr + dr; cxy = H.hex_center(cq, cr)
            kx = np.round((cxy[:, 0] - X[0]) / u).astype(np.int64); ky = np.round((cxy[:, 1] - Y[0]) / u).astype(np.int64)
            inside = (kx >= 0) & (kx < N) & (ky >= 0) & (ky < N)
            is_land = np.zeros(len(cq), bool); is_land[inside] = land[ky[inside], kx[inside]]
            ok = inside & (is_land if want_land else ~is_land)
            d = sd_hex(sx - cxy[:, 0], sy - cxy[:, 1])
            best = np.where(ok, np.minimum(best, d), best)
        return np.clip(best, 0, cap)

    lc = land[c]
    if not land.all():
        dw, (iy, ix) = distance_transform_edt(~land, return_indices=True)
        sel = ~lc & (dw[c] * u < WATER_MAX + 2 * u)
        if sel.any():
            D[sel] = refine(sel, iy[c][sel], ix[c][sel], True, WATER_MAX)
        del dw, iy, ix
        dl, (jy, jx) = distance_transform_edt(land, return_indices=True)
        D[lc] = -LAND_MAX
        sel = lc & (dl[c] * u < LAND_MAX + 2 * u)
        if sel.any():
            D[sel] = -refine(sel, jy[c][sel], jx[c][sel], False, LAND_MAX)
    else:
        D[:] = -LAND_MAX
    return D.astype(np.float32)


def coast(b: Bundle, workers=12, texel_max=TEXEL_MAX):
    T = deepest_level(b.Hh, texel_max); n = 1 << T; s = 2 * b.Hh / n; lk = b.lookup(); out = b.out / 'coast'
    shutil.rmtree(out, ignore_errors=True)          # a re-run replaces every tile (none stale)
    xy = H.hex_center(b.c['q'], b.c['r']); occ = set(); m = WATER_MAX + 2
    for ox in (-m, 0.0, m):
        for oy in (-m, 0.0, m):
            tx = np.floor((xy[:, 0] + ox + b.Hh) / s).astype(np.int64); ty = np.floor((xy[:, 1] + oy + b.Hh) / s).astype(np.int64)
            ok = (tx >= 0) & (tx < n) & (ty >= 0) & (ty < n)
            occ.update(map(tuple, np.unique(np.c_[tx[ok], ty[ok]], axis=0).tolist()))
    log(f'{b.dir.name}: coast field, levels 0..{T} (far 0..{b.tmax}), texel {s / TILE:.4f} map units, {len(occ)} candidate deepest tiles')

    def leaf(x, y):
        D = tile_field(lk, b.Hh, T, x, y)
        return None if D is None or D.min() >= WATER_MAX else D

    def reduce4(kids):
        a = quad(kids, lambda k: k.reshape(TILE // 2, 2, TILE // 2, 2).mean((1, 3)), WATER_MAX)
        return None if a is None or a.min() >= WATER_MAX else a

    def save(t, x, y, D):
        return save_webp(out / str(t) / f'{x}_{y}.webp', encode(D), 'L', lossless=True, quality=100, method=6)

    st = build_pyramid(T, occ, leaf, reduce4, save, split=min(3, T), workers=workers)
    log(f'{b.dir.name}: coast field {st["tiles"]} tiles, {st["bytes"] / 2**20:.1f} MiB')
    return dict(file='baked/design/coast/{t}/{x}_{y}.webp', tile_px=TILE, levels=T + 1,
                z_of_level=[round(math.log2(TILE * 2 ** t / (2 * b.Hh)), 4) for t in range(T + 1)], texel=s / TILE,
                encoding=dict(coast_v=COAST_V, water_max=WATER_MAX, land_max=LAND_MAX,
                              water='d = 32 * ((v - 64) / 191)^2 for v >= 64', land='d = -4 * ((64 - v) / 64)^2 for v < 64',
                              absent='water at least 32 map units from land (v = 255)'),
                tiles=st['tiles'], bytes=st['bytes'])
