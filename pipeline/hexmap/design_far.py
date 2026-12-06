"""Tuned far colour (`design-1`): far colour pyramids of picture maps with the mode's per-cell tuning applied before
averaging, one per mode (`baked/design/far-{dark,light}/{t}/{x}_{y}.webp`), so the far view and the cells agree.

The tuning (saturation, luminance floor or cap, tint) is nonlinear, so the mean of tuned cells is not the tuning of
the mean colour (up to about 40/255 in light mode). Constants: visualizer/hexmap/tuning.json, shared with the page.
Same frame, tiling, levels and land as baked/far/; lossless (as small as WebP q95 here, and exact). Deepest level:
each pixel is its cell's tuned colour; coarser: 2 x 2 means with premultiplied alpha, as bake.far_pyramid.
"""
from __future__ import annotations

import json, math, shutil
from pathlib import Path

import numpy as np

from . import hexlib as H
from .design import TILE, Bundle, build_pyramid, pixel_centres, quad, save_webp, hexrgb, log

TUNING_JSON = Path(__file__).resolve().parents[2] / 'visualizer' / 'hexmap' / 'tuning.json'
FALLBACK = {'version': 1, 'lum': [0.3, 0.59, 0.11], 'floorMinLum': 6 / 255,
            'modes': {'dark': dict(saturation=0.92, lumFloor=0.3, lumCeil=0, tint='#0b171e', tintMix=0),
                      'light': dict(saturation=0.8, lumFloor=0, lumCeil=0.72, tint='#f3f0e9', tintMix=0.1)}}


def tuning():
    return json.loads(TUNING_JSON.read_text()) if TUNING_JSON.exists() else FALLBACK


def tune(rgb255, mode, tn=None):
    """the page's per-cell rule (gl.js), float64; rgb255 (n, 3) 0..255 -> (n, 3) 0..1"""
    tn = tn or tuning(); M = tn['modes'][mode]; w = np.array(tn['lum'], np.float64)
    c = np.asarray(rgb255, np.float64) / 255
    l = (c @ w)[:, None]; c = l + (c - l) * M['saturation']
    if M['lumFloor'] > 0:
        l = c @ w; k = np.where(l < M['lumFloor'], M['lumFloor'] / np.maximum(l, tn['floorMinLum']), 1.0); c = np.minimum(1.0, c * k[:, None])
    if M['lumCeil'] > 0:
        l = c @ w; k = np.where(l > M['lumCeil'], M['lumCeil'] / np.maximum(l, 1e-9), 1.0); c = c * k[:, None]
    if M['tintMix'] > 0:
        c = c + (hexrgb(M['tint']) / 255 - c) * M['tintMix']
    return c


def far_tuned(b: Bundle, workers=12):
    tn = tuning(); modes = list(tn['modes']); T = b.tmax; n = 1 << T; s = 2 * b.Hh / n; lk = b.lookup()
    V = np.concatenate([tune(np.c_[b.c['cr'], b.c['cg'], b.c['cb']], m, tn) * 255 for m in modes], 1).astype(np.float32)   # (n, 3 * modes)
    for m in modes:
        shutil.rmtree(b.out / f'far-{m}', ignore_errors=True)
    xy = H.hex_center(b.c['q'], b.c['r']); occ = set()
    for ox in (-1.0, 0.0, 1.0):
        for oy in (-1.0, 0.0, 1.0):
            tx = np.floor((xy[:, 0] + ox + b.Hh) / s).astype(np.int64); ty = np.floor((xy[:, 1] + oy + b.Hh) / s).astype(np.int64)
            occ.update(map(tuple, np.unique(np.c_[tx, ty], axis=0).tolist()))
    C = V.shape[1] + 1

    def leaf(x, y):          # premultiplied: colour * alpha (alpha 1 on land), then alpha
        X, Y, _ = pixel_centres(b.Hh, T, x, y); XX, YY = np.meshgrid(X, Y)
        qq, rr = H.hex_round(np.stack([XX, YY], -1)); idx, hit = lk.get(qq.ravel(), rr.ravel())
        if not hit.any():
            return None
        a = np.zeros((TILE * TILE, C), np.float32); a[hit, :-1] = V[idx[hit]]; a[hit, -1] = 1; return a.reshape(TILE, TILE, C)

    def reduce4(kids):
        return quad(kids, lambda k: k.reshape(TILE // 2, 2, TILE // 2, 2, C).mean((1, 3)), 0.0, (C,))

    def save(t, x, y, a):
        al = a[..., -1]
        if not (al > 0).any():
            return 0
        tot = 0
        for i, m in enumerate(modes):
            rgb = np.where(al[..., None] > 0, a[..., 3 * i:3 * i + 3] / np.maximum(al, 1e-9)[..., None], 0)
            rgba = np.dstack([np.clip(np.round(rgb), 0, 255), np.clip(np.round(al * 255), 0, 255)]).astype(np.uint8)
            rgba[(al > 0) & (rgba[..., 3] == 0), 3] = 1
            tot += save_webp(b.out / f'far-{m}' / str(t) / f'{x}_{y}.webp', rgba, 'RGBA', lossless=True, quality=100, method=4)
        return tot

    st = build_pyramid(T, occ, leaf, reduce4, save, split=min(2, T), workers=min(workers, 12))
    per = {m: int(sum(p.stat().st_size for p in (b.out / f'far-{m}').rglob('*.webp'))) for m in modes}
    log(f'{b.dir.name}: tuned far tiles, {st["tiles"]} tile writes, ' + ', '.join(f'{m} {v / 2**20:.1f} MiB' for m, v in per.items()))
    return dict(files={m: f'baked/design/far-{m}/{{t}}/{{x}}_{{y}}.webp' for m in modes}, tile_px=TILE, levels=T + 1, lossless=True,
                tuning=tn, tuning_source='visualizer/hexmap/tuning.json', bytes=per,
                rule='deepest level: each pixel = its cell\'s colour tuned per tuning.json (count not in the fill); coarser: 2 x 2 means, '
                     'premultiplied alpha (A = land share), as baked/far/. Same tiles as baked/far/ (design.present["far-dark"], ["far-light"]).')
