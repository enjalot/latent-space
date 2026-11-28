"""Far-meta size options, measured on one bundle along a whole-map-to-cells zoom path.

  $PY measure_meta.py monet-leaf-surgery-r6   -> studies/map2d/hex-meta-options.json

The path: a 1440 x 900 CSS px view centred on the largest family's centre, at the zoom of each far level t = 0..deepest;
the bytes are those of the tiles that view needs at that level (colour pyramid `far/` and each meta variant).
Variants are made from the baked-2 far-meta tiles (exact values), so only the encoding changes.
"""
import io, json, math, sys
from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path('/data2/hunt-lab/hexmap'); STUDY = Path(__file__).resolve().parents[2] / 'studies' / 'map2d'


def q_count(G, steps):
    return (np.round(G / 255 * (steps - 1)) * (255 / (steps - 1))).round().astype(np.uint8)


def half(a):
    """2x2 -> 1: A = land share, G and B = mean over land, R = collection of the land pixel with the highest G."""
    h = a.shape[0] // 2; q4 = a.reshape(h, 2, h, 2, 4).transpose(0, 2, 1, 3, 4).reshape(h, h, 4, 4).astype(np.float64)
    land = q4[..., 3] > 0; nl = land.sum(-1)
    g = np.where(nl > 0, (q4[..., 1] * land).sum(-1) / np.maximum(nl, 1), 0); b = np.where(nl > 0, (q4[..., 2] * land).sum(-1) / np.maximum(nl, 1), 0)
    best = np.argmax(np.where(land, q4[..., 1], -1), -1); rid = np.take_along_axis(q4[..., 0], best[..., None], -1)[..., 0]
    return np.clip(np.round(np.stack([np.where(nl > 0, rid, 0), g, b, q4[..., 3].mean(-1)], -1)), 0, 255).astype(np.uint8)


def variant(a, opt):
    a = a.copy()
    if opt.get('half'):
        a = half(a)
    if opt.get('gq'):
        a[..., 1] = q_count(a[..., 1].astype(np.float64), opt['gq'])
    if opt.get('bq'):
        a[..., 2] = q_count(a[..., 2].astype(np.float64), opt['bq'])
    if opt.get('aq'):                                    # land share to 4 steps (exact 0 and 255 kept)
        a[..., 3] = q_count(a[..., 3].astype(np.float64), opt['aq'])
    a[a[..., 3] == 0] = 0
    return a


def enc(a, fmt):
    b = io.BytesIO()
    if fmt == 'webp':
        Image.fromarray(a, 'RGBA').save(b, 'WEBP', lossless=True, quality=100, method=6)
    else:
        Image.fromarray(a, 'RGBA').save(b, 'PNG', optimize=True)
    return len(b.getvalue())


def main(bundle):
    bd = OUT / bundle; man = json.loads((bd / 'manifest.json').read_text())['baked']; Hh = man['far']['frame_half']; tmax = man['far']['levels'] - 1
    fits = json.loads((bd / 'baked' / 'fits.json').read_text()); fam = max(fits['families'], key=lambda f: f['bbox'][2] - f['bbox'][0]); cx, cy = fam['centre']
    path = []
    for t in range(tmax + 1):
        ppu = 1024 * 2 ** t / (2 * Hh); s = 2 * Hh / 2 ** t; hw, hh = 720 / ppu, 450 / ppu
        xs = range(max(0, int((cx - hw + Hh) // s)), min(2 ** t - 1, int((cx + hw + Hh) // s)) + 1)
        ys = range(max(0, int((cy - hh + Hh) // s)), min(2 ** t - 1, int((cy + hh + Hh) // s)) + 1)
        path += [(t, x, y) for x in xs for y in ys if (bd / 'baked' / 'far' / str(t) / f'{x}_{y}.webp').exists()]
    opts = {
        'baked-2 (full res, exact, lossless webp)': {},
        'count 16 / arrival 8 steps, full res': dict(gq=16, bq=8),
        'count 16 / arrival 8, half res': dict(gq=16, bq=8, half=True),
        'count 8 / arrival 4, half res': dict(gq=8, bq=4, half=True),
        'count 8 / arrival 4, half res, land share 4 steps': dict(gq=8, bq=4, half=True, aq=4),
    }
    colour = sum((bd / 'baked' / 'far' / str(t) / f'{x}_{y}.webp').stat().st_size for t, x, y in path)
    res = dict(bundle=bundle, path_tiles=len(path), levels=tmax + 1, colour_bytes=colour, options={})
    tiles = {k: np.asarray(Image.open(bd / 'baked' / 'far-meta' / str(k[0]) / f'{k[1]}_{k[2]}.webp').convert('RGBA')) for k in path}
    for name, o in opts.items():
        for fmt in ('webp', 'png'):
            per_level = {}
            for (t, x, y), a in tiles.items():
                per_level[t] = per_level.get(t, 0) + enc(variant(a, o), fmt)
            tot = sum(per_level.values()); shallow = tot - per_level.get(tmax, 0)
            res['options'][f'{name} [{fmt}]'] = dict(bytes=tot, share_of_colour=round(tot / colour, 3), without_deepest_level=shallow,
                                                    share_without_deepest=round(shallow / colour, 3), per_level=per_level)
            print(f'{name:55s} {fmt:4s} {tot:>10,} ({tot / colour:.2f} of colour)  without deepest {shallow:>10,} ({shallow / colour:.2f})', flush=True)
    (STUDY / 'hex-meta-options.json').write_text(json.dumps(res, indent=1)); print('colour', colour, 'tiles', len(path))


if __name__ == '__main__':
    main(sys.argv[1])
