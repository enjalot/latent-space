"""E1 / E2 curve (hunt tiles plan): neighbours kept (true-15) against median box fill, one point per cut in
<cluster>/work/e/scores.json. PIL only (no matplotlib in the venv).  python regroup_curve.py <out.png>"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, sys
from PIL import Image, ImageDraw, ImageFont

S = json.load(open(f'{CFG.cluster}/work/e/scores.json'))
W, H, L, R, T, B = 1300, 760, 90, 30, 50, 100
x0, x1, y0, y1 = 1.4, 4.7, 80.5, 91.5
im = Image.new('RGB', (W, H), 'white'); d = ImageDraw.Draw(im)
try:
    f = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 14); fb = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 17)
except OSError:
    f = fb = ImageFont.load_default()
X = lambda v: L + (v - x0) / (x1 - x0) * (W - L - R); Y = lambda v: T + (y1 - v) / (y1 - y0) * (H - T - B)
for v in [1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5]:
    d.line([X(v), T, X(v), H - B], fill='#eee'); d.text((X(v) - 12, H - B + 8), f'{v:.1f}%', fill='#555', font=f)
for v in range(81, 92, 2):
    d.line([L, Y(v), W - R, Y(v)], fill='#eee'); d.text((L - 40, Y(v) - 8), str(v), fill='#555', font=f)
base = S['today-145']; lim = base['true15'] - 3
d.line([L, Y(lim), W - R, Y(lim)], fill='#c0392b', width=2); d.text((L + 6, Y(lim) + 4), f'3 points below today ({lim:.2f})', fill='#c0392b', font=f)
d.line([X(base['fill_median'] * 2), T, X(base['fill_median'] * 2), H - B], fill='#c0392b', width=2)
d.text((X(base['fill_median'] * 2) - 250, T + 4), f"E1 line: fill doubles ({base['fill_median'] * 2:.2f}%)", fill='#c0392b', font=f)
COL = {'today': '#000', 'e1': '#7f8c8d', 'A': '#8e44ad', 'B': '#2471a3', 'C': '#16a085', 'D': '#d35400', 'snap': '#555'}
for k, r in S.items():
    if r['fill_median'] < x0 or r['true15'] < y0:
        continue
    arm = 'today' if k.startswith('today') else 'e1' if k.startswith('e1') else 'snap' if k.endswith('-snap') else k.split('-')[1]
    c16 = k.startswith('e2c16'); x, y = X(r['fill_median']), Y(r['true15']); s = 6
    (d.rectangle if c16 else d.ellipse)([x - s, y - s, x + s, y + s], fill=None if arm == 'snap' else COL[arm], outline=COL[arm], width=2)
    lab = k.replace('e2c16-', 'c16 ').replace('e2-', '').replace('-snap', ' snap') + f' k{r["k"]}'
    if arm in ('today', 'e1', 'D', 'snap') or k in ('e2-B-a1.00-150', 'e2c16-B-a1.00-150', 'e2-C-both-150', 'e2c16-C-both-150', 'e2-B-a0.25-300'):
        d.text((x + 8, y - 8), lab + ('  <- built' if k == 'e2-B-a1.00-150' else ''), fill=COL[arm], font=fb if k == 'e2-B-a1.00-150' else f)
d.text((L, 14), 'E1 / E2: true-15 neighbours kept in the same container vs median box fill (MONET 19.3M, 2,049 sub-containers / 2^16 centroids)', fill='#000', font=fb)
d.text((L, H - 52), 'circle = cut over the 2,049 sub-containers; square = over the 65,536 centroids; hollow = a centroid cut snapped onto sub-containers.', fill='#333', font=f)
d.text((L, H - 32), 'Colour: black today, grey E1, purple A repair, blue B blended graph (unlabelled: other a values), green C both-ways, orange D map only. Every point is in the table.', fill='#333', font=f)
d.text((W // 2 - 60, H - B + 26), 'median box fill', fill='#000', font=f)
im.save(sys.argv[1]); print(sys.argv[1])
