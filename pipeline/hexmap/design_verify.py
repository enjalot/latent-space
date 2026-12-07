"""Checks and verification renders for the `design-1` additions of a bundle.

Checks: the coast field against an exact distance at random points (as the shader samples it: bilinear on the
encoded value, then decoded), seams between neighbouring deepest tiles, every listed tile exists, set tiles against
their cells, set totals against the source, thumbnail sizes. Renders (one PNG per bundle): coast contours over the far
colour tiles at three zooms (whole map, a strait-rich middle view centred on a tile corner, a cell-zoom view across a
deepest-tile corner), a magnified crop of the raw field, each set's far tiles (outline + value-suppressed fill), and
the two thumbnails on their water.
"""
from __future__ import annotations

import json, math
from pathlib import Path

import numpy as np

from . import hexlib as H
from .design import TILE, Bundle, MODES, cell_colours, hexrgb, sd_hex, log
from .design_coast import decode, WATER_MAX, LAND_MAX

CONTOURS = [24 / 2 ** i for i in range(13)]
PAL = ['#c5411b', '#3299bc', '#d0e64b', '#a57cf5', '#53bd7a', '#fdccac', '#af6588', '#50f5db', '#a7855c', '#89b71d', '#c0c7f8', '#8e52c4']


class Pyr:
    """sample a pyramid (`root/{t}/{x}_{y}.webp`) at map points through a mosaic of the tiles in view"""
    def __init__(self, b: Bundle, root: Path, present: dict, channels='L', fill=0):
        self.b, self.root, self.fill, self.ch = b, root, fill, channels
        self.present = {int(t): set(v) for t, v in present.items()}; self.maxl = max(self.present) if self.present else 0; self.cache = {}

    def tile(self, t, x, y):
        from PIL import Image
        k = (t, x, y)
        if k not in self.cache:
            if y * (1 << t) + x in self.present.get(t, ()):
                im = Image.open(self.root / str(t) / f'{x}_{y}.webp'); self.cache[k] = np.asarray(im.convert(self.ch)).astype(np.float64)
            else:
                self.cache[k] = None
        return self.cache[k]

    def sample(self, t, X, Y, nearest=False):
        Hh = self.b.Hh; u = 2 * Hh / (TILE << t)
        fx = (X + Hh) / u - 0.5; fy = (Y + Hh) / u - 0.5
        ix0, iy0 = int(np.floor(fx.min())) - 1, int(np.floor(fy.min())) - 1; ix1, iy1 = int(np.floor(fx.max())) + 2, int(np.floor(fy.max())) + 2
        nc = 1 if self.ch == 'L' else len(self.ch)
        mos = np.full((iy1 - iy0 + 1, ix1 - ix0 + 1, nc), self.fill, np.float64)
        for ty in range(iy0 // TILE, iy1 // TILE + 1):
            for tx in range(ix0 // TILE, ix1 // TILE + 1):
                if not (0 <= tx < (1 << t) and 0 <= ty < (1 << t)):
                    continue
                a = self.tile(t, tx, ty)
                if a is None:
                    continue
                a = a.reshape(TILE, TILE, nc)
                gx0, gy0 = tx * TILE, ty * TILE; sx0, sy0 = max(ix0, gx0), max(iy0, gy0); sx1, sy1 = min(ix1 + 1, gx0 + TILE), min(iy1 + 1, gy0 + TILE)
                mos[sy0 - iy0:sy1 - iy0, sx0 - ix0:sx1 - ix0] = a[sy0 - gy0:sy1 - gy0, sx0 - gx0:sx1 - gx0]
        if nearest:
            jx = np.floor(fx + 0.5).astype(np.int64) - ix0; jy = np.floor(fy + 0.5).astype(np.int64) - iy0
            r = mos[jy, jx]
        else:
            x0 = np.floor(fx).astype(np.int64); y0 = np.floor(fy).astype(np.int64); ax = (fx - x0)[..., None]; ay = (fy - y0)[..., None]
            x0 -= ix0; y0 -= iy0
            r = (mos[y0, x0] * (1 - ax) * (1 - ay) + mos[y0, x0 + 1] * ax * (1 - ay) + mos[y0 + 1, x0] * (1 - ax) * ay + mos[y0 + 1, x0 + 1] * ax * ay)
        return r[..., 0] if nc == 1 else r


def level_for(b, k, maxl):
    return int(max(0, min(maxl, math.ceil(math.log2(max(k, 1e-9) * 2 * b.Hh / TILE) - 0.2))))


# ------------------------------------------------------------------ exact distance (water side and land side)
RING = np.array([(dq, dr) for dq in range(-6, 7) for dr in range(-6, 7) if max(abs(dq), abs(dr), abs(dq + dr)) <= 6], np.int64)


def exact_signed(b, X, Y, tree, cxy):
    lk = b.lookup(); qq, rr = H.hex_round(np.stack([X, Y], -1)); _, on = lk.get(qq, rr); d = np.empty(len(X))
    w = ~on
    if w.any():
        dist, ii = tree.query(np.c_[X[w], Y[w]], k=24)
        d[w] = np.min(sd_hex(X[w][:, None] - cxy[ii, 0], Y[w][:, None] - cxy[ii, 1]), 1)
    if on.any():
        lq, lr = qq[on][:, None] + RING[:, 0], rr[on][:, None] + RING[:, 1]; _, isl = lk.get(lq.ravel(), lr.ravel()); isl = isl.reshape(lq.shape)
        c = H.hex_center(lq, lr); dd = sd_hex(X[on][:, None] - c[..., 0], Y[on][:, None] - c[..., 1]); dd[isl] = np.inf
        d[on] = -np.min(dd, 1)
    return d


def verify(b: Bundle, shots: Path | None = None, n_points=4000, seed=0):
    from scipy.spatial import cKDTree
    man = json.loads((b.dir / 'manifest.json').read_text()); D = man['design']; rep = dict(bundle=b.dir.name)
    rng = np.random.default_rng(seed); cxy = H.hex_center(b.c['q'], b.c['r']); tree = cKDTree(cxy)
    # every listed tile exists, nothing unlisted is on disk
    for pk, pres in D['present'].items():
        if pk == 'gz':
            assert all((b.dir / f).exists() and (b.dir / (f + '.gz')).exists() for f in pres), pk
            continue
        root = b.out / ({'timeline-far': 'timeline/far', 'coast-birth': 'timeline/coast-birth', 'coast-base': 'timeline/coast-base'}.get(pk)
                        or (pk if pk in ('coast', 'far-dark', 'far-light') else
                            'sets/' + pk.split(':', 1)[1] + '-presence' if pk.startswith('presence:') else 'sets/collection-strength' if pk.startswith('strength:') else 'sets/' + pk.split(':', 1)[1]))
        listed = sum(len(v) for v in pres.values()); on_disk = len(list(root.rglob('*.webp')))
        assert listed == on_disk, f'{pk}: {listed} listed, {on_disk} on disk'
    rep['tiles_listed_ok'] = True
    # coast accuracy where it matters (|d| < 30), as the shader reads it
    co = D['coast']; T = co['levels'] - 1; P = Pyr(b, b.out / 'coast', D['present']['coast'], 'L', fill=255)
    pick = cxy[rng.integers(0, len(cxy), n_points)]; ang = rng.uniform(0, 2 * np.pi, n_points); rad = rng.uniform(0, 30, n_points) ** 1.0
    X = pick[:, 0] + rad * np.cos(ang); Y = pick[:, 1] + rad * np.sin(ang)
    ex = np.clip(exact_signed(b, X, Y, tree, cxy), -LAND_MAX, WATER_MAX)
    got = np.concatenate([decode(P.sample(T, X[i:i + 500], Y[i:i + 500])) for i in range(0, n_points, 500)])
    err = np.abs(got - ex); w = (ex > 0) & (ex < 30); near = (ex > 0) & (ex < 3); land = ex < -0.05
    rep['coast_err'] = dict(texel=co['texel'], water_p50=float(np.median(err[w])), water_p99=float(np.percentile(err[w], 99)), water_max=float(err[w].max()),
                            near_coast_max=float(err[near].max()) if near.any() else None, land_max=float(err[land].max()) if land.any() else None)
    # seams: the step across a tile edge vs the steps inside, on the deepest level
    ids = D['present']['coast'][str(T)]; n = 1 << T; have = set(ids); jumps, inner = [], []
    for i in ids[:4000]:
        x, y = i % n, i // n
        if y * n + x + 1 in have and x + 1 < n:
            a = decode(P.tile(T, x, y)); c = decode(P.tile(T, x + 1, y))
            jumps.append(np.abs(a[:, -1] - c[:, 0]).max()); inner.append(np.abs(a[:, -1] - a[:, -2]).max())
    rep['seams'] = dict(pairs=len(jumps), edge_step_max=float(max(jumps)) if jumps else None, inner_step_max=float(max(inner)) if inner else None)
    # sets: deepest-level tiles against the cells; totals against the source
    for s in D.get('sets') or []:
        Ps = Pyr(b, b.out / 'sets' / s['key'], D['present'][f'set:{s["key"]}'], 'RGBA', fill=0)
        sel = rng.integers(0, len(cxy), 3000); X, Y = cxy[sel, 0], cxy[sel, 1]
        px = Ps.sample(b.tmax, X, Y, nearest=True)
        blocks = json.loads((b.dir / 'baked' / 'blocks.json').read_text())['blocks']; idx = np.fromfile(b.dir / 'baked' / 'cells.blk.idx', '<u4')
        raw = open(b.dir / s['files']['cells'], 'rb').read(); import zlib
        si = json.loads((b.out / 'sets.json').read_text())['sets'][s['key']]; G = len(s['groups'])
        M = np.zeros((len(b.c), G + 1), np.int64)
        for bl, (o, ln) in zip(blocks, si['blocks']):
            cells = idx[bl['idx'][0] // 4:(bl['idx'][0] + bl['idx'][1]) // 4]
            M[cells] = np.frombuffer(zlib.decompress(raw[o:o + ln], 31), s.get('dtype', '<u2')).reshape(len(cells), G + 1)
        dom = np.where(M[:, :G].max(1) > 0, M[:, :G].argmax(1), 255)
        tot_ok = int(M.sum()) == s['n_items'] and all(int(M[:, g['id']].sum()) == g['n'] for g in s['groups'])
        extra = {}
        if s['kind'] == 'facet':       # exact against the facet file; its manifest `pictures` is reported, not required
            f = man['baked']['facets'][s['key']]; src = np.fromfile(b.dir / f['file'], '<u2').astype(np.int64).sum()
            tot_ok &= int(M.sum()) == int(src)
            if int(src) != int(f['pictures']):
                extra['facet_file_vs_manifest_pictures'] = [int(src), int(f['pictures'])]
        else:
            cnt = int(b.c['count'].astype(np.int64).sum())         # sampled members + facet counts: exact to cells.bin
            tot_ok &= int(M.sum()) in (int(man['n_rows']), cnt)
            if int(M.sum()) != int(man['n_rows']):
                extra['vs_n_rows'] = [int(M.sum()), int(man['n_rows'])]
        rep[f'set:{s["key"]}'] = dict(groups=G, far_tiles=s['tiles'], far_bytes=s['far_bytes'], cells_bytes=s['cells_bytes'],
                                       dominant_match=float((px[:, 0].astype(int) == dom[sel]).mean()), totals_ok=bool(tot_ok), **extra)
    if D.get('far_tuned'):
        rep['far_tuned'] = far_check(b, D, rng)
    if D.get('timeline'):
        rep['timeline'] = timeline_check(b, D)
        if shots:
            shots.mkdir(parents=True, exist_ok=True); render_timeline(b, D, shots / f'{b.dir.name}-timeline.png'); rep['timeline_render'] = str(shots / f'{b.dir.name}-timeline.png')
    rep['thumb_bytes'] = {m: D['thumb'][m]['bytes'] for m in ('dark', 'light')}
    assert max(rep['thumb_bytes'].values()) <= 40_000
    log(json.dumps(rep))
    if shots:
        shots.mkdir(parents=True, exist_ok=True); render(b, D, P, shots / f'{b.dir.name}.png'); rep['render'] = str(shots / f'{b.dir.name}.png')
    return rep


# ------------------------------------------------------------------ renders
def contour_overlay(img, d, k, colour=(255, 255, 255), dists=None, alpha=0.9):
    """draw the contours the design shows at this zoom (5 to 44 px from the coast), 1 px wide, like the shader would"""
    dists = dists or [c for c in CONTOURS if 5 <= c * k <= 44]
    for c in dists:
        cov = np.clip(1.0 - np.abs(d - c) * k / 0.75, 0, 1)[..., None] * alpha
        img[:] = img * (1 - cov) + np.array(colour, np.float64) * cov
    return dists


def view_far(b, D, P, cx, cy, k, size, mode='dark', cells=False, seams=True):
    """far colour tiles (or exact cells) + coast contours, size x size px at k px per map unit, centred (cx, cy)"""
    g = (np.arange(size) + 0.5 - size / 2) / k; X, Y = np.meshgrid(cx + g, cy + g)
    water = hexrgb(MODES[mode]['water']); img = np.broadcast_to(water, (size, size, 3)).astype(np.float64).copy()
    if cells:
        qq, rr = H.hex_round(np.stack([X, Y], -1)); idx, hit = b.lookup().get(qq.ravel(), rr.ravel()); hit = hit.reshape(size, size); idx = idx.reshape(size, size)
        col = cell_colours(b, mode); img[hit] = col[idx[hit]]
    else:
        far = Pyr(b, b.dir / 'baked' / 'far', b.man['baked']['present']['far'], 'RGBA', fill=0)
        t = level_for(b, k, b.tmax); a = far.sample(t, X, Y); al = a[..., 3:4] / 255
        img = img * (1 - al) + a[..., :3] * al
    tc = level_for(b, k, D['coast']['levels'] - 1); d = decode(P.sample(tc, X, Y))
    dists = contour_overlay(img, d, k, (95, 211, 230) if mode == 'dark' else (40, 90, 140))
    if seams:     # deepest coast tile edges as faint red ticks at the image border and a dotted line
        s = 2 * b.Hh / (1 << (D['coast']['levels'] - 1))
        for e in np.arange(math.ceil((X.min() + b.Hh) / s), math.floor((X.max() + b.Hh) / s) + 1) * s - b.Hh:
            j = int(round((e - cx) * k + size / 2 - 0.5))
            if 0 <= j < size:
                img[::6, j] = (255, 60, 60); img[:8, j] = (255, 0, 0)
        for e in np.arange(math.ceil((Y.min() + b.Hh) / s), math.floor((Y.max() + b.Hh) / s) + 1) * s - b.Hh:
            j = int(round((e - cy) * k + size / 2 - 0.5))
            if 0 <= j < size:
                img[j, ::6] = (255, 60, 60); img[j, :8] = (255, 0, 0)
    return np.clip(img, 0, 255).astype(np.uint8), dists, tc


def find_corner(b, D, P, want=(0.3, 3.0)):
    """a deepest-level tile corner with coast (water and land) close by: for the seam view"""
    T = D['coast']['levels'] - 1; n = 1 << T; s = 2 * b.Hh / n; ids = set(D['present']['coast'][str(T)]); best = None
    for i in sorted(ids):
        x, y = i % n, i // n
        if not {i + 1, i + n, i + n + 1} <= ids:
            continue
        cx, cy = -b.Hh + (x + 1) * s, -b.Hh + (y + 1) * s; g = np.linspace(-4, 4, 17); XX, YY = np.meshgrid(cx + g, cy + g)
        d = decode(P.sample(T, XX, YY)); sc = ((d > want[0]) & (d < want[1])).mean() + 0.5 * (d < 0).mean() * (d > 0).mean() * 4
        if best is None or sc > best[0]:
            best = (sc, cx, cy)
    return best[1], best[2]


def busiest(b, D, P, span):
    """centre (a deepest-level tile corner) of the square of side `span` with the most coast: straits and islands"""
    xy = H.hex_center(b.c['q'], b.c['r']); s = 2 * b.Hh / (1 << (D['coast']['levels'] - 1))
    nb = H.neighbour_index(b.c['q'].astype(np.int64), b.c['r'].astype(np.int64)); coastal = (nb < 0).any(1)
    g = np.floor((xy[coastal] + b.Hh) / span).astype(np.int64); u, cnt = np.unique(g, axis=0, return_counts=True); gx, gy = u[cnt.argmax()]
    cx, cy = -b.Hh + (gx + 0.5) * span, -b.Hh + (gy + 0.5) * span
    return round((cx + b.Hh) / s) * s - b.Hh, round((cy + b.Hh) / s) * s - b.Hh


def view_set(b, D, s, size):
    xy = H.hex_center(b.c['q'], b.c['r']); x0, y0 = xy.min(0) - 2; x1, y1 = xy.max(0) + 2; k = size / max(x1 - x0, y1 - y0)
    g = (np.arange(size) + 0.5 - size / 2) / k; X, Y = np.meshgrid((x0 + x1) / 2 + g, (y0 + y1) / 2 + g)
    Ps = Pyr(b, b.out / 'sets' / s['key'], D['present'][f'set:{s["key"]}'], 'RGBA', fill=0); t = level_for(b, k * 2, b.tmax)
    a = Ps.sample(t, X, Y, nearest=True); R = a[..., 0].astype(int); pur = a[..., 1] / 255; cnt = a[..., 2] / 255; land = a[..., 3] / 255
    G = len(s['groups'])
    pal = np.array([hexrgb(PAL[i % 12]) for i in range(G)] + [hexrgb('#555555')]) if not s['ordered'] else \
        np.array([[60 + 190 * i / max(1, G - 1), 80 + 120 * math.sin(math.pi * i / max(1, G - 1)), 230 - 190 * i / max(1, G - 1)] for i in range(G)] + [[85, 85, 85]])
    ground = hexrgb(MODES['dark']['water']); neutral = np.array([60, 66, 72.])
    gid = np.where(R == 255, G, np.minimum(R, G))
    u = np.clip((pur - 0.35) / 0.55, 0, 1) * np.clip((cnt - 0.3) / 0.5, 0, 1)    # VSUP-ish certainty
    col = neutral + (pal[gid] - neutral) * (0.25 + 0.75 * u)[..., None]
    img = ground + (col - ground) * land[..., None]
    edge = np.zeros(R.shape, bool); edge[:, 1:] |= (R[:, 1:] != R[:, :-1]) & (land[:, 1:] > 0) & (land[:, :-1] > 0); edge[1:] |= (R[1:] != R[:-1]) & (land[1:] > 0) & (land[:-1] > 0)
    img[edge] = img[edge] * 0.2 + 255 * 0.8
    return np.clip(img, 0, 255).astype(np.uint8), t


def render(b, D, P, path, size=520):
    from PIL import Image, ImageDraw
    panels = []
    xy = H.hex_center(b.c['q'], b.c['r']); x0, y0 = xy.min(0); x1, y1 = xy.max(0); k0 = size / max(x1 - x0, y1 - y0) * 0.95
    a, d1, t1 = view_far(b, D, P, (x0 + x1) / 2, (y0 + y1) / 2, k0, size, seams=False)
    panels.append((a, f'whole map k={k0:.2f} px/unit, contours {[round(c, 3) for c in d1]}, coast level {t1}'))
    k1 = 1.6; cx, cy = busiest(b, D, P, size / k1)
    a, d2, t2 = view_far(b, D, P, cx, cy, k1, size, seams=True)
    panels.append((a, f'middle k={k1} (hexagon {k1 * 3 ** .5:.1f} px), contours {[round(c, 3) for c in d2]}, coast level {t2}; red = deepest tile edges'))
    cx2, cy2 = find_corner(b, D, P); k2 = 22.0
    a, d3, t3 = view_far(b, D, P, cx2, cy2, k2, size, cells=True, seams=True)
    panels.append((a, f'cells k={k2} (hexagon {k2 * 3 ** .5:.0f} px) on a deepest-tile corner, contours {[round(c, 3) for c in d3]}, level {t3} magnified'))
    # magnified crop of the raw field, 12 x bilinear around the same corner
    g = (np.arange(size) + 0.5 - size / 2) / 40.0; XX, YY = np.meshgrid(cx2 + g, cy2 + g); T = D['coast']['levels'] - 1
    v = P.sample(T, XX, YY); grey = np.repeat(v[..., None], 3, -1); dd = decode(v)
    contour_overlay(grey, dd, 40.0, (255, 80, 40), dists=[0.1, 0.25, 0.5, 1.0, 2.0])
    qq, rr = H.hex_round(np.stack([XX, YY], -1)); _, hit = b.lookup().get(qq.ravel(), rr.ravel()); hit = hit.reshape(size, size)
    edge = np.zeros_like(hit); edge[:, 1:] |= hit[:, 1:] != hit[:, :-1]; edge[1:] |= hit[1:] != hit[:-1]; grey[edge] = (0, 200, 0)
    panels.append((np.clip(grey, 0, 255).astype(np.uint8), f'raw field (grey = v), level {T} texel {D["coast"]["texel"]} magnified {40 * D["coast"]["texel"]:.0f}x; green = true hexagon coast; orange = d 0.1/0.25/0.5/1/2'))
    for s in D.get('sets') or []:
        a, t = view_set(b, D, s, size)
        panels.append((a, f'set {s["key"]} ({len(s["groups"])} groups{", ordered" if s["ordered"] else ""}) level {t}: outline + VSUP-like fill; {s["far_bytes"] // 1024} KB far'))
    for mode in ('dark', 'light'):
        th = Image.open(b.dir / D['thumb'][mode]['file']).convert('RGBA'); bg = Image.new('RGBA', (size, size), tuple(int(v) for v in hexrgb(MODES[mode]['water'])) + (255,))
        bg.alpha_composite(th, ((size - th.width) // 2, (size - th.height) // 2)); panels.append((np.asarray(bg.convert('RGB')), f'thumb {mode} {th.width}x{th.height} {D["thumb"][mode]["bytes"]} B'))
    cols = 4; rows = (len(panels) + cols - 1) // cols; cap = 30
    sheet = Image.new('RGB', (cols * (size + 8), rows * (size + cap + 8)), (24, 24, 24)); dr = ImageDraw.Draw(sheet)
    for i, (a, txt) in enumerate(panels):
        x, y = (i % cols) * (size + 8), (i // cols) * (size + cap + 8); sheet.paste(Image.fromarray(a), (x, y + cap))
        words, line, lines = txt.split(' '), '', []
        for w_ in words:
            if len(line) + len(w_) > 80:
                lines.append(line); line = ''
            line += w_ + ' '
        lines.append(line); dr.text((x + 2, y + 1), '\n'.join(lines[:2]), fill=(230, 230, 230))
    sheet.save(path); log(f'render {path}')


def far_check(b, D, rng, n_tiles=8):
    """the same view from the tuned tiles and from the cells with the page's rule, at the deepest far level (one texel
    per pixel: every land pixel is one cell) and at a level 3 coarser (cells averaged over each texel's area by 8 x 8
    samples); per mode, per channel |difference| on land in 0..255: mean and p99. Also the old way (raw far tile, tuned
    afterwards) for comparison."""
    from .design_far import tune
    out = {}; T = b.tmax; n = 1 << T; ids = D['present']['far-dark'][str(T)]; pick = [ids[i] for i in rng.choice(len(ids), min(n_tiles, len(ids)), replace=False)]
    lk = b.lookup(); raw_rgb = np.c_[b.c['cr'], b.c['cg'], b.c['cb']]
    for mode in D['far_tuned']['files']:
        cell = tune(raw_rgb, mode) * 255; P = Pyr(b, b.out / f'far-{mode}', D['present'][f'far-{mode}'], 'RGBA', 0)
        R = Pyr(b, b.dir / 'baked' / 'far', b.man['baked']['present']['far'], 'RGBA', 0); res = {}
        for lev in (T, max(0, T - 3)):
            ss = 1 << (T - lev)
            e_new, e_old = [], []
            for i in pick:
                x, y = i % n, i // n; sh = T - lev; xl, yl = x >> sh, y >> sh
                # 128 x 128 texels of the level-`lev` tile holding this deepest tile, at its own resolution
                u = 2 * b.Hh / (TILE << lev); ox = (x - (xl << sh)) * (TILE >> sh) if sh else 0; oy = (y - (yl << sh)) * (TILE >> sh) if sh else 0
                px0 = -b.Hh + xl * TILE * u + ox * u; py0 = -b.Hh + yl * TILE * u + oy * u; m = 128
                X = px0 + (np.arange(m) + 0.5) * u; Y = py0 + (np.arange(m) + 0.5) * u; XX, YY = np.meshgrid(X, Y)
                tl = P.sample(lev, XX, YY, nearest=True); ol = R.sample(lev, XX, YY, nearest=True)
                g = (np.arange(ss) + 0.5) / ss * u - u / 2; sx = np.broadcast_to(XX[..., None, None] + g[None, None, None, :], (m, m, ss, ss)).ravel(); sy = np.broadcast_to(YY[..., None, None] + g[None, None, :, None], (m, m, ss, ss)).ravel()
                qq, rr = H.hex_round(np.stack([sx, sy], -1)); idx, hit = lk.get(qq, rr)
                hit2 = hit.reshape(m, m, ss * ss); cnt = hit2.sum(-1)
                ref = np.zeros((m * m * ss * ss, 3)); ref[hit] = cell[idx[hit]]; ref = ref.reshape(m, m, ss * ss, 3).sum(2) / np.maximum(cnt, 1)[..., None]
                oldr = np.zeros((m * m * ss * ss, 3)); oldr[hit] = raw_rgb[idx[hit]]; oldr = oldr.reshape(m, m, ss * ss, 3).sum(2) / np.maximum(cnt, 1)[..., None]
                full = (cnt == ss * ss) & (tl[..., 3] == 255)
                e_new.append(np.abs(tl[..., :3] - ref)[full])
                old_t = tune(ol[..., :3].reshape(-1, 3), mode).reshape(m, m, 3) * 255
                e_old.append(np.abs(old_t - ref)[full & (ol[..., 3] == 255)])
            en, eo = np.concatenate(e_new), np.concatenate(e_old)
            res[f'level_{lev}'] = dict(pixels=int(len(en)), tiles_mean=[round(float(v), 2) for v in en.mean(0)], tiles_p99=[round(float(v), 2) for v in np.percentile(en, 99, 0)],
                                       old_way_mean=[round(float(v), 2) for v in eo.mean(0)], old_way_p99=[round(float(v), 2) for v in np.percentile(eo, 99, 0)])
        out[mode] = res
    return out


def timeline_check(b, D):
    """birth per block = birth in cells order; month totals = the set's groups = the manifest; birth = first month with works"""
    import zlib
    tl = D['timeline']; TJ = json.loads((b.out / 'timeline.json').read_text())
    birth = np.fromfile(b.out / 'timeline' / 'birth.bin', np.uint8)
    blocks = json.loads((b.dir / 'baked' / 'blocks.json').read_text())['blocks']; idx = np.fromfile(b.dir / 'baked' / 'cells.blk.idx', '<u4')
    raw = (b.out / 'timeline' / 'birth.blk.gzm').read_bytes(); ok_blk = True
    for bl, (o, ln) in zip(blocks, TJ['birth']['blocks']):
        cells = idx[bl['idx'][0] // 4:(bl['idx'][0] + bl['idx'][1]) // 4]
        ok_blk &= np.array_equal(np.frombuffer(zlib.decompress(raw[o:o + ln], 31), np.uint8), birth[cells])
    S = next(s for s in D['sets'] if s.get('timeline')); M = np.fromfile(b.dir / S['files']['table'], S['dtype']).reshape(len(b.c), -1).astype(np.int64)
    ok_birth = np.array_equal(np.argmax(M > 0, 1), birth)
    colls = b.man['collections']; key_n = {c['key']: int(c['n']) for c in colls}
    ok_tot = all(m['works'] == key_n[m['key']] for m in TJ['months']) and TJ['months'][-1]['cumulative'] == int(b.man['n_rows'])
    return dict(birth_blocks_ok=bool(ok_blk), birth_from_counts_ok=bool(ok_birth), month_totals_ok=bool(ok_tot),
                cells_born=[m['cells_born'] for m in TJ['months']], regions_born=np.bincount(TJ['clusters']['birth'], minlength=len(TJ['months'])).tolist())


def render_timeline(b, D, path, size=420):
    """the far view as of a few months from the baked files alone: far colour, hidden land (R > m), arrivals lit
    (1 <= G <= m, strength B), coast contours where coast birth <= m; the whole map and a close view on the last
    month's busiest arrival region"""
    from PIL import Image, ImageDraw
    from .design_coast import decode
    TJ = json.loads((b.out / 'timeline.json').read_text()); G = len(TJ['months'])
    months = [m for m in (0, 3, 6, 9, G - 1) if m < G]; months = sorted(set(months))
    far = Pyr(b, b.dir / 'baked' / 'far', b.man['baked']['present']['far'], 'RGBA', 0)
    tlp = Pyr(b, b.out / 'timeline' / 'far', D['present']['timeline-far'], 'RGBA', 0)
    co = Pyr(b, b.out / 'coast', D['present']['coast'], 'L', 255); cb = Pyr(b, b.out / 'timeline' / 'coast-birth', D['present']['coast-birth'], 'L', 0)
    cbase = Pyr(b, b.out / 'timeline' / 'coast-base', D['present'].get('coast-base') or {}, 'L', 255)
    xy = H.hex_center(b.c['q'], b.c['r']); x0, y0 = xy.min(0); x1, y1 = xy.max(0)
    last = TJ['months'][-1]; tr = (last.get('top_regions') or [{}])[0]
    views = [((x0 + x1) / 2, (y0 + y1) / 2, size / max(x1 - x0, y1 - y0) * 0.95, 'whole map')]
    if tr.get('point'):
        views.append((tr['point'][0], tr['point'][1], 1.3, f'near "{tr["name"]}"'))
    # the month (after the first) with most cells born beside older land: its largest new region, close up
    mo = max(TJ['months'][1:], key=lambda e: e.get('cells_born', 0) * e.get('placement', {}).get('new_cells_beside_land', 0))
    rb = (mo.get('regions_born') or [{}])[0]
    if rb.get('point'):
        views.append((rb['point'][0], rb['point'][1], 3.0, f'{mo["label"]}: "{rb["name"]}"'))
    water = np.array([4, 7, 11.]); amber = np.array([255, 181, 71.]); cyan = np.array([95, 211, 230.])
    sheet = Image.new('RGB', (len(months) * (size + 6), len(views) * (size + 22)), (24, 24, 24)); dr = ImageDraw.Draw(sheet)
    for vi, (cx, cy, k, vname) in enumerate(views):
        g = (np.arange(size) + 0.5 - size / 2) / k; X, Y = np.meshgrid(cx + g, cy + g)
        t = level_for(b, k, b.tmax); fa = far.sample(t, X, Y, nearest=True); ta = tlp.sample(t, X, Y, nearest=True)
        tc = level_for(b, k, D['coast']['levels'] - 1); d = decode(co.sample(tc, X, Y)); cbv = cb.sample(tc, X, Y, nearest=True)
        d0 = decode(cbase.sample(tc, X, Y))
        for mi, m in enumerate(months):
            land = (fa[..., 3] > 0) & (ta[..., 0] <= m)
            img = np.broadcast_to(water, (size, size, 3)).copy(); al = (fa[..., 3:4] / 255)
            img[land] = (img * (1 - al) + fa[..., :3] * al)[land]
            lit = land & (ta[..., 1] >= 1) & (ta[..., 1] <= m); st = np.clip(3 * ta[..., 2] / 255, 0, 1)[..., None]      # sqrt(share) x 3: 11% and more full
            img[lit] = (img * (1 - st) + amber * st)[lit]
            dm = np.where(cbv <= m, d, d0)          # the rule: the final field where coast birth <= m, else the base land's
            contour_overlay(img, dm, k, tuple(cyan), alpha=0.8)
            x, y = mi * (size + 6), vi * (size + 22); sheet.paste(Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)), (x, y + 20))
            dr.text((x + 3, y + 4), f'as of {TJ["months"][m]["label"]} ({TJ["months"][m]["cumulative"]:,} works) - {vname}', fill=(230, 230, 230))
    sheet.save(path); log(f'render {path}')
