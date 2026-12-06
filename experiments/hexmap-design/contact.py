#!/usr/bin/env python3
"""contact.py <out.png> <shot.png>...: the zoom series as a grid of three columns, each shot scaled to the same size, labelled."""
import sys
from PIL import Image, ImageDraw, ImageFont

VAR = '--variants' in sys.argv
args = [a for a in sys.argv[1:] if a != '--variants']
out, files = args[0], args[1:]
ims = [Image.open(f).convert('RGB') for f in files]
h = 560
ims = [im.resize((round(im.width * h / im.height), h), Image.LANCZOS) for im in ims]
gap, top, cols = 8, 30, 3
cw = max(im.width for im in ims); rows = (len(ims) + cols - 1) // cols
sheet = Image.new('RGB', (cols * cw + gap * (cols - 1), rows * (h + top)), (20, 23, 25))
d = ImageDraw.Draw(sheet)
try: font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 18)
except OSError: font = ImageFont.load_default()
for j, (f, im) in enumerate(zip(files, ims)):
    x, y = (j % cols) * (cw + gap), (j // cols) * (h + top)
    pic = '-pic' in f; raw = '-raw' in f; z = f.replace('-pic', '').replace('-raw', '').replace('-hl.png', '.png').rsplit('-', 1)[-1].replace('.png', '')
    d.text((x + 6, y + 5), ('whole patch' if z == 'patch' else f'hexagons {z} px') + (', one colour per cell, tuned' if pic else ', one colour per cell, raw' if raw else ', colour: density' if VAR else ''), fill=(220, 214, 200), font=font)
    sheet.paste(im, (x, y + top))
sheet.save(out, optimize=True)
print('wrote', out, sheet.size)
