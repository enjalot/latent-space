#!/usr/bin/env python3
"""Contact sheets from sheets.mjs: one sheet per question and mode, a row per encoding, a column per zoom.
    /data2/hunt-lab/cluster/venv/bin/python contact.py      -> /data2/hunt-lab/hexmap-color/shots/sheets/*.webp + index.json"""
import json, os, re
from PIL import Image, ImageDraw, ImageFont
D = '/data2/hunt-lab/hexmap-color/shots'; C = f'{D}/cells'; O = f'{D}/sheets'; os.makedirs(O, exist_ok=True)
font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 22)
files = sorted(f for f in os.listdir(C) if f.endswith('.png'))
groups = {}
for f in files:
    m = re.match(r'(\w+)-(\w+)-(dark|light)-(.+)-([\w.]+)\.png$', f)
    if not m: continue
    fx, sc, mode, enc, z = m.groups(); groups.setdefault((fx, sc, mode), {}).setdefault(enc, {})[z] = f
index = []
for (fx, sc, mode), encs in groups.items():
    zooms = sorted({z for e in encs.values() for z in e}, key=lambda z: -1 if z == 'fit' else float(z))
    tw, th, lab, top = 500, 320, 330, 44
    sheet = Image.new('RGB', (lab + tw * len(zooms), top + th * len(encs)), (20, 23, 25)); dr = ImageDraw.Draw(sheet)
    for j, z in enumerate(zooms): dr.text((lab + j * tw + 10, 10), 'whole patch' if z == 'fit' else f'{z} px hexagons', fill=(200, 195, 185), font=font)
    for i, (enc, zs) in enumerate(encs.items()):
        dr.text((12, top + i * th + 10), enc.replace('.', '\n'), fill=(236, 231, 220), font=font)
        for j, z in enumerate(zooms):
            if z not in zs: continue
            im = Image.open(f'{C}/{zs[z]}').convert('RGB'); im.thumbnail((tw - 6, th - 6)); sheet.paste(im, (lab + j * tw + 3, top + i * th + 3))
    name = f'{fx}-{sc}-{mode}.webp'; sheet.save(f'{O}/{name}', 'WEBP', quality=82)
    index.append(dict(file=name, w=sheet.width, h=sheet.height, caption=f'{fx} / {sc}, {"Deep field" if mode == "dark" else "Atlas"}: {len(encs)} encodings at {len(zooms)} zooms'))
    print(name, sheet.size, os.path.getsize(f'{O}/{name}'))
index.sort(key=lambda s: s['file'])
json.dump(index, open(f'{O}/index.json', 'w'), indent=1)
