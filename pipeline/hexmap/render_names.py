"""Families view of a baked bundle: far tiles, family outlines and the family labels shown at a given desktop zoom.
  $PY render_names.py <bundle> <z offset from the families' start>  -> work/render/names-<bundle>-<z>.png"""
import json, math, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from verify_baked import far_image, shown
from bake import FONTS
bd = Path('/data2/hunt-lab/hexmap') / sys.argv[1]; dz = float(sys.argv[2])
lab = json.loads((bd / 'baked/labels.json').read_text()); L = lab['labels']; outl = json.loads((bd / 'baked/family-outlines.json').read_text())['families']
fams = [l for l in L if l['kind'] == 'family' and l['z']['desktop']]; z = min(l['z']['desktop'][0] for l in fams) + dz
man = json.loads((bd / 'manifest.json').read_text())['baked']; tmax = man['far']['levels'] - 1
t = max(0, min(tmax, int(round(math.log2(2 ** z * 2 * man['far']['frame_half'] / 1024)))))
im, ppu, org = far_image(bd, t); s = 2 ** z / ppu; im = im.resize((int(im.width * s), int(im.height * s))); ppu = 2 ** z
d = ImageDraw.Draw(im)
for f in outl:
    for R in f['rings']:
        pts = [((x - org[0]) * ppu, (y - org[1]) * ppu) for x, y in R]; d.line(pts + pts[:1], fill=(255, 215, 120), width=2)
ff = ImageFont.truetype(FONTS['family']['file'], FONTS['family']['px']); fc = ImageFont.truetype(FONTS['cluster']['file'], FONTS['cluster']['px'])
for l in shown(L, 'desktop', z):
    x, y = (l['anchor'][0] - org[0]) * ppu, (l['anchor'][1] - org[1]) * ppu; w, h = l['box']; f = FONTS[l['kind']]
    for i, line in enumerate(l['text']):
        tt = line.upper() if f['upper'] else line
        d.text((x, y - h / 2 + f['pad'] * 0.5 + (i + 0.5) * f['line']), tt, font=ff if l['kind'] == 'family' else fc, fill=(255, 255, 255), anchor='mm', stroke_width=2, stroke_fill=(0, 0, 0))
bb = im.getbbox(); im = im.crop(bb) if bb else im
out = bd.parent / 'work' / 'render' / f'names-{bd.name}-{dz:g}.png'; im.save(out); print(out, im.size, 'z', round(z, 2), 'shown', len(shown(L, 'desktop', z)))
