"""Bake one multi-channel signed distance field atlas (msdf-atlas-gen, type mtsdf: RGB = multi-channel field for sharp
corners, A = true distance for outlines and halos) for a face, with the characters the titles use (charset.json from
coverage.py). Characters the face lacks come from Noto Sans, then Noto Sans Math, packed into the same atlas.
Pair kerning for the Latin set is read with HarfBuzz (GPOS), which the generator itself does not read.
  venv/bin/python bake_atlas.py <key> <face.ttf> [--size 40] [--range 8] [--type mtsdf] [--fallback-weight Regular|Medium]
Writes atlas/<key>.png (lossless), atlas/<key>.webp (lossless) and atlas/<key>.json:
  { name, type, size (pixels per em in the atlas), range (field width in atlas pixels), w, h, ascender, descender,
    lineHeight, capHeight, xHeight (all in ems), glyphs: [cp, advance, planeL, planeB, planeR, planeT, u0, v0, u1, v1, ...]
    (plane box in ems about the pen position, y up; atlas box in pixels, y down), kerning: [cp1, cp2, ems, ...] }"""
import argparse, json, subprocess, sys, os, time, tempfile
from PIL import Image
from fontTools.ttLib import TTFont
import uharfbuzz as hb
R = '/data2/hunt-lab/text/render/'
GEN = R + 'build/msdf-atlas-gen/build/bin/msdf-atlas-gen'
ap = argparse.ArgumentParser(); ap.add_argument('key'); ap.add_argument('face'); ap.add_argument('--size', type=int, default=40); ap.add_argument('--range', type=int, default=8)
ap.add_argument('--type', default='mtsdf'); ap.add_argument('--fallback-weight', default='Regular'); ap.add_argument('--name', default=None); ap.add_argument('--ascii', action='store_true'); ap.add_argument('--chars', default=None, help='comma-separated hex code points instead of charset.json; no fallback faces')
a = ap.parse_args()
charset = json.load(open(R + 'charset.json'))
if a.ascii: charset = [c for c in charset if c < 0x7F]
faces = [a.face, R + f'fonts/NotoSans-{a.fallback_weight}.ttf', R + 'fonts/NotoSansMath-Regular.ttf']
if a.chars: charset = [int(c, 16) for c in a.chars.split(',')]; faces = faces[:1]
cmaps = [set(TTFont(f, lazy=True).getBestCmap()) for f in faces]
left = set(charset); parts = []
for f, cm in zip(faces, cmaps):
    take = sorted(left & cm); left -= cm
    if take: parts.append((f, take))
tmp = tempfile.mkdtemp(dir=R + 'work'); cmd = [GEN]
for i, (f, take) in enumerate(parts):
    cs = f'{tmp}/cs{i}.txt'; open(cs, 'w').write(', '.join(str(c) for c in take))
    cmd += (['-and'] if i else []) + ['-font', f, '-charset', cs]
ch = {'mtsdf': 4, 'msdf': 3, 'sdf': 1}[a.type]
cmd += ['-type', a.type, '-format', 'bin', '-square4', '-yorigin', 'bottom', '-size', str(a.size), '-pxrange', str(a.range), '-imageout', f'{tmp}/a.bin', '-json', f'{tmp}/a.json', '-threads', '8']
t0 = time.time(); r = subprocess.run(cmd, capture_output=True, text=True); secs = time.time() - t0
if r.returncode: sys.exit(r.stdout + r.stderr)
j = json.load(open(f'{tmp}/a.json')); w, h = j['atlas']['width'], j['atlas']['height']
raw = open(f'{tmp}/a.bin', 'rb').read(); assert len(raw) == w * h * ch, (len(raw), w, h, ch)
img = Image.frombytes({4: 'RGBA', 3: 'RGB', 1: 'L'}[ch], (w, h), raw)
img = img.transpose(Image.FLIP_TOP_BOTTOM)          # the raw output is stored bottom row first
os.makedirs(R + 'atlas', exist_ok=True)
img.save(R + f'atlas/{a.key}.png', optimize=True); img.save(R + f'atlas/{a.key}.webp', lossless=True, quality=100, method=6, exact=True)
variants = j.get('variants') or [j]
glyphs = []
for v in variants:
    for g in v['glyphs']:
        p, t = g.get('planeBounds'), g.get('atlasBounds')
        glyphs += [g['unicode'], round(g['advance'], 5)] + ([round(p['left'], 5), round(p['bottom'], 5), round(p['right'], 5), round(p['top'], 5), t['left'], h - t['top'], t['right'], h - t['bottom']] if p else [0] * 8)
# metrics of the main face (ems)
tt = TTFont(a.face); upm = tt['head'].unitsPerEm; os2 = tt['OS/2']; m = variants[0]['metrics']
# pair kerning through HarfBuzz for letters, digits and punctuation of the Latin set
blob = hb.Blob.from_file_path(a.face); font = hb.Font(hb.Face(blob)); cm = tt.getBestCmap()
letters = [] if a.chars else [c for c in parts[0][1] if c < 0x250 and c != 0x20]
def adv(s):
    b = hb.Buffer(); b.add_str(s); b.guess_segment_properties(); hb.shape(font, b, {'kern': True, 'liga': False, 'calt': False}); return sum(p.x_advance for p in b.glyph_positions), len(b.glyph_infos)
single = {c: adv(chr(c))[0] for c in letters}; kern = []
for c1 in letters:
    for c2 in letters:
        if c1 > 0x7E and c2 > 0x7E: continue
        s, n = adv(chr(c1) + chr(c2))
        if n == 2 and s != single[c1] + single[c2]: kern += [c1, c2, round((s - single[c1] - single[c2]) / upm, 5)]
out = dict(name=a.name or a.key, type=a.type, size=a.size, range=a.range, w=w, h=h, ascender=round(abs(m['ascender']), 5), descender=round(-abs(m['descender']), 5), lineHeight=round(m['lineHeight'], 5),
           capHeight=round(os2.sCapHeight / upm, 5), xHeight=round(os2.sxHeight / upm, 5), glyphs=glyphs, kerning=kern,
           sources=[dict(face=os.path.basename(f), glyphs=len(t)) for f, t in parts], pngBytes=os.path.getsize(R + f'atlas/{a.key}.png'), webpBytes=os.path.getsize(R + f'atlas/{a.key}.webp'))
json.dump(out, open(R + f'atlas/{a.key}.json', 'w'), separators=(',', ':'))
print(json.dumps(dict(key=a.key, w=w, h=h, glyphs=len(glyphs) // 10, kerning_pairs=len(kern) // 3, bake_seconds=round(secs, 1), png=os.path.getsize(R + f'atlas/{a.key}.png'), webp=os.path.getsize(R + f'atlas/{a.key}.webp'),
                      json=os.path.getsize(R + f'atlas/{a.key}.json'), gpu_bytes=w * h * ch, sources=out['sources'], capHeight=out['capHeight'], missing=len(left))))
