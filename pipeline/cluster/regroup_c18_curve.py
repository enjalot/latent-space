"""E3 trade-off plots: true-15 vs median box fill, and top-0.1% vs one-piece share, for every level-1 cut on the M1 map in
<cluster>/work/e3/scores.json (today, b98 and E2's c16 map-only cut as baselines). PIL only.
  python regroup_c18_curve.py <out.png>"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, sys
from PIL import Image, ImageDraw, ImageFont

S = json.load(open(f'{CFG.cluster}/work/e3/scores.json'))
L1 = {k: v for k, v in S.items() if v.get('frame', 'm1') == 'm1' and v.get('level', 1) == 1 and v['k'] < 600 and not k.startswith('e3x') and v['gini'] < 0.9}
NUM = {k: i + 1 for i, k in enumerate(sorted(L1, key=lambda k: (-L1[k]['one_piece_share'])))}
try:
    f = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 13); fb = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 16)
except OSError:
    f = fb = ImageFont.load_default()
W, H = 1500, 1060; im = Image.new('RGB', (W, H), 'white'); d = ImageDraw.Draw(im)


def colour(k):
    if k in ('today-145', 'e2-B-a1.00-150', 'e2c16-D-map-150', 'today-l2'):
        return '#000'
    if k.startswith('e4'):
        return '#8e44ad'
    if 'D-map' in k or 'voronoi' in k:
        return '#d35400'
    if 'ward' in k:
        return '#16a085'
    return '#2471a3'


def label(k):
    return {'today-145': 'today 145', 'e2-B-a1.00-150': 'b98', 'e2c16-D-map-150': 'E2 c16 D-map'}.get(k, k.replace('c18-', '').replace('-m16k', '').replace('-direct18', ' (2^18)'))


def panel(x0, y0, w, h, xs, ys, xr, yr, xl, yl, lines, title):
    X = lambda v: x0 + (v - xr[0]) / (xr[1] - xr[0]) * w; Y = lambda v: y0 + (yr[1] - v) / (yr[1] - yr[0]) * h
    d.rectangle([x0, y0, x0 + w, y0 + h], outline='#ccc'); d.text((x0, y0 - 24), title, fill='#000', font=fb)
    for i in range(6):
        v = xr[0] + i * (xr[1] - xr[0]) / 5; d.text((X(v) - 12, y0 + h + 6), f'{v:.1f}', fill='#555', font=f)
        v = yr[0] + i * (yr[1] - yr[0]) / 5; d.text((x0 - 40, Y(v) - 7), f'{v:.1f}', fill='#555', font=f)
    d.text((x0 + w // 2 - 60, y0 + h + 24), xl, fill='#000', font=f); d.text((x0, y0 + h + 42), yl, fill='#000', font=f)
    for axis, v, txt in lines:
        if axis == 'x':
            d.line([X(v), y0, X(v), y0 + h], fill='#c0392b'); d.text((X(v) + 3, y0 + 3), txt, fill='#c0392b', font=f)
        else:
            d.line([x0, Y(v), x0 + w, Y(v)], fill='#c0392b'); d.text((x0 + 4, Y(v) - 16), txt, fill='#c0392b', font=f)
    for k, r in L1.items():
        x, y = X(min(max(r[xs], xr[0]), xr[1])), Y(min(max(r[ys], yr[0]), yr[1])); c = colour(k)
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=c); d.text((x + 6, y - 15), str(NUM[k]), fill=c, font=f)


panel(80, 60, 620, 560, 'fill_median', 'true15', (1.5, 6.5), (85.5, 90.5), 'median box fill (%)', 'true-15 (% of 15 true neighbours in the container)',
      [('x', 4.5, 'fill 4.5 (bar)'), ('y', 88.0, 'true-15 88 (bar)')], 'true-15 vs box fill')
panel(840, 60, 620, 560, 'one_piece_share', 'top01', (0, 60), (56, 70), 'containers in one piece (%)', 'top-0.1% (% of 19,334 true neighbours in the container)',
      [('x', 50, 'one piece 50% (bar)'), ('y', 65, 'top-0.1% 65 (target)')], 'top-0.1% vs one-piece share')
for k, i in NUM.items():
    col, rw = (i - 1) // 9, (i - 1) % 9; d.text((80 + col * 470, 700 + rw * 17), f'{i}  {label(k)}', fill=colour(k), font=f)
d.text((80, H - 70), 'E3, MONET 19.3M on the M1 map, level 1 (k <= ~330). Black: today, b98, E2 c16 map-only. Orange: 3D Voronoi (k-means) on 2^18 / raw rows. Blue: Leiden on M16K micro-cells', fill='#333', font=f)
d.text((80, H - 50), 'or the 2^18 graph. Green: connectivity-constrained agglomerative. Purple: Experiment 4 (spatially split labels-l2, regrouped). Every point is in the master table.', fill='#333', font=f)
im.save(sys.argv[1]); print(sys.argv[1])
