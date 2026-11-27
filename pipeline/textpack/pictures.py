"""Text as text against text as pictures: bake real preview lines into image tiles (the image worlds' way) and weigh
them against the same lines shipped as strings and drawn from a shared glyph atlas (the render track's).
Writes studies/text/pack/results/pictures.json and two sample pages under /data2/hunt-lab/text/pack/exp/pictures/.
"""
import glob, gzip, io, json, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0, str(Path(__file__).parent))
from common import *
import build as bld
RES = Path(__file__).resolve().parents[2] / 'studies/text/pack/results'; OUT = PACK / 'exp/pictures'; OUT.mkdir(parents=True, exist_ok=True)
h = Hier(PACK / 'hier/openalex-interim'); w = bld.OpenAlexWorld(h); cells = list(h.top_cells(75))[:300]; infos = [w.cell(c) for c in cells]
lines = [l for i in infos for l in [i['name']] + i['preview']]; full = [t for i in infos[:8] for t in i['titles']]
font_path = (glob.glob('/data2/hunt-lab/text/render/fonts/inter/**/Inter-Regular.ttf', recursive=True) + glob.glob('/data2/hunt-lab/text/render/fonts/inter/**/Inter*Regular*.ttf', recursive=True) + ['/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'])[0]
R = dict(font=font_path, room=dict(cells=len(infos), lines=len(lines), chars=sum(map(len, lines)), mean_chars=float(np.mean(list(map(len, lines))))), sizes={})
def sizes(img, tag):
    d = {}
    b = io.BytesIO(); img.save(b, 'PNG', optimize=True); d['png'] = b.tell()
    b = io.BytesIO(); img.save(b, 'WEBP', lossless=True, method=6); d['webp_lossless'] = b.tell()
    b = io.BytesIO(); img.save(b, 'WEBP', quality=75, method=6); d['webp_q75'] = b.tell()
    with tempfile.TemporaryDirectory(dir='/data2/hunt-lab/text/pack/exp') as td:
        p = f'{td}/a.png'; img.convert('RGB').save(p)
        for name, args in (('ktx2_etc1s', ['-q', '128']), ('ktx2_uastc_zstd', ['-uastc', '-uastc_level', '2'])):
            subprocess.run([str(Path.home() / '.local/bin/basisu'), '-ktx2', *args, '-output_file', f'{td}/{name}.ktx2', p], capture_output=True); f = Path(f'{td}/{name}.ktx2'); d[name] = f.stat().st_size if f.exists() else None
    img.save(OUT / f'{tag}.png'); return d
for px in (13, 16, 24):
    font = ImageFont.truetype(font_path, px); lh = int(round(px * 1.3)); wmax = int(np.percentile([font.getlength(l) for l in lines], 99)) + 4; colw = min(wmax, 1024); meanw = float(np.mean([font.getlength(l) for l in lines]))
    per_page = (1024 // lh) * max(1, 1024 // colw); pages = []; tot = None
    for a in range(0, len(lines), per_page):
        img = Image.new('L', (1024, 1024), 0); dr = ImageDraw.Draw(img)
        for k, l in enumerate(lines[a:a + per_page]): dr.text(((k // (1024 // lh)) * colw + 2, (k % (1024 // lh)) * lh + 1), l, fill=255, font=font)
        s = sizes(img, f'lines-{px}px-page{len(pages)}') if len(pages) < 2 else None
        if s: pages.append(s)
    n2 = min(len(lines), 2 * per_page) if len(pages) == 2 else min(len(lines), per_page)
    wire = {k: sum(p[k] for p in pages if p[k]) / n2 for k in pages[0]}
    px_per_line = colw * lh
    R['sizes'][px] = dict(line_box=[colw, lh], mean_line_px=round(meanw), lines_per_1024_page=per_page, x_height_px=round(px * 0.546, 1), wire_bytes_per_line=wire,
                          gpu_bytes_per_line=dict(r8=px_per_line, rgba8=4 * px_per_line, bc4_or_eac_r11=px_per_line // 2, etc2_rgb_or_bc1=px_per_line // 2, astc4x4_or_bc7=px_per_line, with_mips_factor=1.333))
# text way: bytes on the wire for the same lines (the builder's preview payload, deflate-raw 9, one block per sub-container) and the shared atlas
subs = {}
for c, i in zip(cells, infos): subs.setdefault(int(h.fparent[c]), []).append(i)
pv = sum(len(deflate_raw(bld.preview_payload(v))) for v in subs.values()) + len(deflate_raw('\n'.join(i['name'] for i in infos).encode()))
A = {}
for f in sorted(glob.glob('/data2/hunt-lab/text/render/atlas/*.json')):
    try:
        j = json.load(open(f)); p = Path(f); A[p.stem] = dict(type=j.get('type'), w=j.get('w'), h=j.get('h'), glyphs=len(j.get('glyphs', [])) // 10, json=p.stat().st_size, json_gz=len(gzip.compress(p.read_bytes(), 9)),
                                                              png=p.with_suffix('.png').stat().st_size if p.with_suffix('.png').exists() else None, webp=p.with_suffix('.webp').stat().st_size if p.with_suffix('.webp').exists() else None,
                                                              gpu_rgba8=4 * j['w'] * j['h'] if j.get('w') else None)
    except Exception as e: A[Path(f).stem] = dict(error=str(e))
R['text'] = dict(wire_bytes_per_line=pv / len(lines), wire_bytes_room=pv, gpu_bytes_per_glyph_instanced=16, gpu_bytes_per_glyph_quads=80, gpu_room_instanced=16 * R['room']['chars'], gpu_room_quads=80 * R['room']['chars'], atlases=A)
R['peek'] = dict(titles=len(full), chars=sum(map(len, full)), mean_chars=float(np.mean(list(map(len, full)))))
(RES / 'pictures.json').write_text(json.dumps(R, indent=1)); print(json.dumps({k: v for k, v in R.items() if k != 'text'}, indent=1)[:3000]); print(R['text']['wire_bytes_per_line'], R['text']['gpu_room_instanced'], list(A.items())[:2])
