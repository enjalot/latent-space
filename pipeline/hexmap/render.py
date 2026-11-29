"""Far-view pictures of a hexmap-1 bundle (one flat colour per cell, borders between clusters, family names), for checking.

  python -m hexmap.render <bundle dir> <out dir> [--px 2048] [--family <id> ...]  -> <out dir>/<bundle>[-f<id>].png
"""
import argparse, json, math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

S3 = math.sqrt(3)
REC = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep_ref', '<u4'), ('cr', 'u1'), ('cg', 'u1'), ('cb', 'u1'),
                ('flags', 'u1'), ('arrival', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])


def render(bundle_dir, out_dir, px=2048, fam=None, lod=0):
    b = Path(bundle_dir); bundle = b.name; cells = np.fromfile(b / ('cells.bin' if lod == 0 else f'lod{lod}.bin'), REC)
    cl = json.loads((b / 'clusters.json').read_text()); fams = json.loads((b / 'families.json').read_text())
    famof = np.array([c['family'] for c in cl])
    sc = 2 ** lod
    x = S3 * (cells['q'] + cells['r'] / 2) * sc; y = 1.5 * cells['r'] * sc
    keep = np.ones(len(cells), bool) if fam is None else np.isin(famof[cells['cluster']], fam)
    x0, x1, y0, y1 = x[keep].min() - 3, x[keep].max() + 3, y[keep].min() - 3, y[keep].max() + 3
    s = px / max(x1 - x0, y1 - y0); W = int((x1 - x0) * s) + 1; Hh = int((y1 - y0) * s) + 1
    im = Image.new('RGB', (W, Hh), (18, 32, 48)); d = ImageDraw.Draw(im)
    ang = np.deg2rad(np.arange(6) * 60 + 30); hx, hy = np.cos(ang) * sc, np.sin(ang) * sc
    for i in np.flatnonzero(keep):
        cx, cy = (x[i] - x0) * s, (y[i] - y0) * s
        col = (int(cells['cr'][i]), int(cells['cg'][i]), int(cells['cb'][i]))
        d.polygon([(cx + a * s, cy + bb * s) for a, bb in zip(hx, hy)], fill=col)
    try:
        font = ImageFont.truetype(str(Path(__file__).resolve().parent / 'fonts' / 'DejaVuSans-Bold.ttf'), max(10, px // 90))
    except OSError:
        font = ImageFont.load_default()
    for f in fams:
        if fam is not None and f['id'] not in fam:
            continue
        lx, ly = (f['label'][0] - x0) * s, (f['label'][1] - y0) * s
        d.text((lx, ly), ' '.join(f['name'].upper()), fill=(255, 255, 255), font=font, anchor='mm', stroke_width=3, stroke_fill=(0, 0, 0))
    p = Path(out_dir); p.mkdir(parents=True, exist_ok=True)
    f = p / f"{bundle}{'' if fam is None else '-f' + '_'.join(map(str, fam))}{'' if lod == 0 else f'-L{lod}'}.png"; im.save(f); print(f, im.size)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('bundle'); ap.add_argument('out'); ap.add_argument('--px', type=int, default=2048)
    ap.add_argument('--family', type=int, nargs='*'); ap.add_argument('--lod', type=int, default=0)
    a = ap.parse_args(); render(a.bundle, a.out, a.px, a.family, a.lod)
