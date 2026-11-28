"""Pictures of the 104M bundles for checking: far view (one flat colour per cell, family names) and close-ups (each cell's
32 px atlas thumbnail at its hexagon, cluster borders where neighbouring cells differ).

  $PY render104.py far <bundle> [--px 3000] [--arrivals]          -> work/render/<bundle>-far.png
  $PY render104.py close <bundle> <cluster id> [--pad 40]         -> work/render/<bundle>-c<id>.png (around one cluster)
"""
import argparse, io, json, math, sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'hexmap'))
from w104 import HEX, WORK  # noqa: E402
import hexout as X  # noqa: E402

S3 = math.sqrt(3); OUTD = WORK / 'render'; OUTD.mkdir(parents=True, exist_ok=True)
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'


def load(b):
    c = np.fromfile(HEX / b / 'cells.bin', X.REC); return c, json.loads((HEX / b / 'clusters.json').read_text()), json.loads((HEX / b / 'families.json').read_text())


def far(b, px=3000, arrivals=False):
    c, cl, fams = load(b); x = S3 * (c['q'] + c['r'] / 2); y = 1.5 * c['r']
    x0, x1, y0, y1 = x.min() - 4, x.max() + 4, y.min() - 4, y.max() + 4; s = px / max(x1 - x0, y1 - y0)
    W = int((x1 - x0) * s) + 2; Hh = int((y1 - y0) * s) + 2
    img = np.zeros((Hh, W, 3), np.float64); n = np.zeros((Hh, W)); ix = ((x - x0) * s).astype(int); iy = ((y - y0) * s).astype(int)
    col = np.c_[c['cr'], c['cg'], c['cb']].astype(np.float64)
    if arrivals:                                      # arrivals in their collection colour, base dimmed
        new = c['coll'] > 0; col[~new] *= 0.35
        pal = np.array([[200, 204, 212], [224, 164, 88], [95, 179, 224], [212, 106, 154], [63, 127, 212], [232, 211, 106], [155, 123, 224], [95, 212, 160], [224, 122, 95], [242, 242, 242]], float)
        col[new] = pal[c['coll'][new]]
    np.add.at(img, (iy, ix), col); np.add.at(n, (iy, ix), 1)
    out = np.where(n[..., None] > 0, img / np.maximum(n, 1)[..., None], np.array([18, 32, 48])).astype(np.uint8)
    im = Image.fromarray(out); d = ImageDraw.Draw(im); font = ImageFont.truetype(FONT, max(11, px // 130))
    for f in fams:
        lx, ly = (f['label'][0] - x0) * s, (f['label'][1] - y0) * s
        d.text((lx, ly), f['name'].upper(), fill=(255, 255, 255), font=font, anchor='mm', stroke_width=3, stroke_fill=(0, 0, 0))
    p = OUTD / f"{b}-far{'-arrivals' if arrivals else ''}.png"; im.save(p); print(p, im.size); return p


def close(b, cid, pad=40, cell_px=12):
    c, cl, fams = load(b); k = cl[cid]; a, e = k['cell_start'], k['cell_start'] + k['n_cells']
    qa, ra = c['q'][a:e].astype(int), c['r'][a:e].astype(int)
    xs = S3 * (qa + ra / 2); ys = 1.5 * ra; x0, x1, y0, y1 = xs.min() - pad, xs.max() + pad, ys.min() - pad, ys.max() + pad
    x = S3 * (c['q'] + c['r'] / 2); y = 1.5 * c['r']; m = np.flatnonzero((x > x0) & (x < x1) & (y > y0) & (y < y1))
    s = cell_px / S3; W = int((x1 - x0) * s) + 1; Hh = int((y1 - y0) * s) + 1
    im = Image.new('RGB', (W, Hh), (18, 32, 48)); d = ImageDraw.Draw(im); sheets = {}
    ang = np.deg2rad(np.arange(6) * 60 + 30); hx, hy = np.cos(ang), np.sin(ang); tile = max(4, int(cell_px))
    for i in m:
        q, r = int(c['q'][i]), int(c['r'][i]); bq, br = q // 16, r // 16; key = (bq, br)
        if key not in sheets:
            p = HEX / b / 'atlas' / '32' / f'{bq}_{br}.webp'; sheets[key] = Image.open(p).convert('RGBA') if p.exists() else None
        sh = sheets[key]; cx, cy = (x[i] - x0) * s, (y[i] - y0) * s
        if sh is not None:
            t = sh.crop(((q - 16 * bq) * 32, (r - 16 * br) * 32, (q - 16 * bq) * 32 + 32, (r - 16 * br) * 32 + 32)).resize((tile, tile))
            im.paste(t, (int(cx - tile / 2), int(cy - tile / 2)), t)
        if c['flags'][i] & 2:
            d.polygon([(cx + a_ * s, cy + b_ * s) for a_, b_ in zip(hx, hy)], outline=(255, 200, 80))
    font = ImageFont.truetype(FONT, 14)
    for kk in {int(v) for v in c['cluster'][m]}:
        lx, ly = cl[kk]['label']
        if x0 < lx < x1 and y0 < ly < y1:
            d.text(((lx - x0) * s, (ly - y0) * s), cl[kk]['name'][:40], fill=(255, 255, 255), font=font, anchor='mm', stroke_width=3, stroke_fill=(0, 0, 0))
    p = OUTD / f'{b}-c{cid}.png'; im.save(p); print(p, im.size); return p


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('what'); ap.add_argument('bundle'); ap.add_argument('cid', nargs='?', type=int)
    ap.add_argument('--px', type=int, default=3000); ap.add_argument('--pad', type=float, default=40); ap.add_argument('--arrivals', action='store_true')
    a = ap.parse_args()
    far(a.bundle, a.px, a.arrivals) if a.what == 'far' else close(a.bundle, a.cid, a.pad)
