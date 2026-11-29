"""Bake icon atlases the renderer can load.

  python pipeline/icons/atlas.py <ids.json> <out dir> [--msdf-size 40]

ids.json: a list of icon ids (catalogue ids such as "game-icons:lorc/brain"). Writes into <out dir>:
  icons.ttf           every icon as a glyph (private-use code points from U+E000, then U+F0000), 1000 units per em
  msdf.png            multi-channel signed distance field atlas (msdfgen through msdf-bmfont-xml), RGB
  bitmap32.png        plain coverage atlas, 32 px cells, 8-bit grey (use as alpha)
  bitmap64.png        the same at 64 px
  manifest.json       {meta, icons: {icon id: {i, name, source, licence, author, codepoint,
                                               msdf: [x, y, w, h] px, plane: [l, b, r, t] in em (where that rect sits around
                                               the icon's unit square, y up), b32: [x, y, w, h], b64: [x, y, w, h]}}}

How the font is made: draw.path() gives one filled outline per icon in a 1000 box; contours are converted to quadratic
TrueType outlines with the outer contours clockwise.
"""
import io, json, math, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import draw  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

NODE = S.icons_node                  # node_modules of the msdf baker (`icons_node` in configs/text.toml)


def codepoint(i): return 0xE000 + i if i < 6400 else 0xF0000 + (i - 6400)


def build_font(ids, out):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.pens.reverseContourPen import ReverseContourPen
    from fontTools.svgLib.path import parse_path
    names = ['.notdef'] + [f'i{i}' for i in range(len(ids))]; glyphs = {}; fb = FontBuilder(1000, isTTF=True); fb.setupGlyphOrder(names)
    fb.setupCharacterMap({codepoint(i): f'i{i}' for i in range(len(ids))})
    pen = TTGlyphPen(None); glyphs['.notdef'] = pen.glyph()
    for i, icon in enumerate(ids):
        pen = TTGlyphPen(None)
        # SVG is y down, fonts are y up: the flip also reverses contour direction, which ReverseContourPen puts back
        parse_path(draw.path(icon), TransformPen(ReverseContourPen(Cu2QuPen(pen, 1.0, reverse_direction=False)), (1, 0, 0, -1, 0, 1000)))
        glyphs[f'i{i}'] = pen.glyph()
    fb.setupGlyf(glyphs); fb.setupHorizontalMetrics({n: (1000, 0) for n in names}); fb.setupHorizontalHeader(ascent=1000, descent=0)
    fb.setupNameTable({'familyName': 'TextWorldIcons', 'styleName': 'Regular'}); fb.setupOS2(sTypoAscender=1000, sTypoDescender=0, usWinAscent=1000, usWinDescent=0); fb.setupPost()
    fb.save(str(out))


def msdf(ids, outdir, size, rng=6):
    cs = outdir / 'charset.txt'; cs.write_text(''.join(chr(codepoint(i)) for i in range(len(ids))), encoding='utf-8')
    cell = size + 2 * rng + 2; side = 1 << math.ceil(math.log2(max(64, math.sqrt(len(ids)) * cell * 1.08)))
    script = """
const g = require('msdf-bmfont-xml'), fs = require('fs');
const [font, charset, out, size, range, side] = process.argv.slice(2);
g(font, {charset: fs.readFileSync(charset, 'utf8'), fontSize: +size, distanceRange: +range, fieldType: 'msdf', textureSize: [+side, +side], texturePadding: 1, outputType: 'json', smartSize: false, pot: true, filename: 'msdf'},
  (err, textures, fontOut) => { if (err) { console.error(err); process.exit(1); }
    textures.forEach((t, i) => fs.writeFileSync(out + '/msdf' + (textures.length > 1 ? '-' + i : '') + '.png', t.texture));
    fs.writeFileSync(out + '/msdf-bmfont.json', fontOut.data); console.log(textures.length + ' page(s)'); });
"""
    js = NODE / 'bake-msdf.cjs'; js.write_text(script)
    while True:
        r = subprocess.run(['bash', '-lc', f'source {S.nvm} >/dev/null && cd {NODE} && node bake-msdf.cjs {outdir}/icons.ttf {cs} {outdir} {size} {rng} {side}'], capture_output=True, text=True)
        if r.returncode: raise RuntimeError(r.stderr[-2000:])
        if '1 page' in r.stdout: break
        for p in outdir.glob('msdf-*.png'): p.unlink()
        side *= 2   # did not fit on one page: double the texture
    return json.loads((outdir / 'msdf-bmfont.json').read_text()), side


def bitmap(ids, outdir, px):
    from PIL import Image
    cols = math.ceil(math.sqrt(len(ids))); rows = math.ceil(len(ids) / cols); im = Image.new('L', (cols * px, rows * px), 0); rects = []
    for i, icon in enumerate(ids):
        a = Image.open(io.BytesIO(draw.raster(icon, px))).getchannel('A'); x, y = (i % cols) * px, (i // cols) * px; im.paste(a, (x, y)); rects.append([x, y, px, px])
    im.save(outdir / f'bitmap{px}.png', optimize=True); return rects, im.size


def credit(ids):
    a = {}
    for i in ids:
        r = draw.record(i)
        if r['source'] == 'game-icons' and r['licence'] != 'CC0-1.0': a[r['author']] = a.get(r['author'], 0) + 1
    srcs = {draw.record(i)['source'] for i in ids}; parts = []
    if a: parts.append('Icons from game-icons.net, CC BY 3.0, by ' + ', '.join(k for k, _ in sorted(a.items(), key=lambda kv: -kv[1])) + '.')
    if 'noto' in srcs: parts.append('Noto Emoji, (c) Google, SIL Open Font License 1.1.')
    if 'material' in srcs: parts.append('Material Symbols, (c) Google, Apache License 2.0.')
    return ' '.join(parts)


def build_bitmaps(ids, outdir):
    """Bitmap atlases only (64 and 32 px) with a manifest: the light form, for per-region fetches."""
    outdir = Path(outdir); outdir.mkdir(parents=True, exist_ok=True); r32, s32 = bitmap(ids, outdir, 32); r64, s64 = bitmap(ids, outdir, 64); icons = {}
    for i, icon in enumerate(ids):
        r = draw.record(icon); icons[icon] = dict(i=i, name=r['name'], source=r['source'], licence=r['licence'], author=r.get('author'), b32=r32[i], b64=r64[i])
    meta = dict(count=len(ids), bitmap32=dict(file='bitmap32.png', size=list(s32), cell=32, bytes=(outdir / 'bitmap32.png').stat().st_size), bitmap64=dict(file='bitmap64.png', size=list(s64), cell=64, bytes=(outdir / 'bitmap64.png').stat().st_size),
                credit=credit(ids), uv_origin='top-left, pixels; divide by size for 0..1')
    (outdir / 'manifest.json').write_text(json.dumps(dict(meta=meta, icons=icons))); return meta


def build(ids, outdir, size=40, rng=6):
    from PIL import Image
    outdir = Path(outdir); outdir.mkdir(parents=True, exist_ok=True); build_font(ids, outdir / 'icons.ttf')
    bm, side = msdf(ids, outdir, size, rng); chars = {c['id']: c for c in bm['chars']}; base = bm['common']['base']
    im = Image.open(outdir / 'msdf.png').convert('RGB'); im.save(outdir / 'msdf.png', optimize=True)
    r32, s32 = bitmap(ids, outdir, 32); r64, s64 = bitmap(ids, outdir, 64); icons = {}; missing = []
    for i, icon in enumerate(ids):
        r = draw.record(icon); c = chars.get(codepoint(i))
        if not c or c['width'] == 0: missing.append(icon)
        # plane: where the atlas rect sits relative to the icon's unit square (0..1, y up from the bottom of the em box)
        plane = None if not c else [round(c['xoffset'] / size, 4), round((base - c['yoffset'] - c['height']) / size, 4), round((c['xoffset'] + c['width']) / size, 4), round((base - c['yoffset']) / size, 4)]
        icons[icon] = dict(i=i, name=r['name'], source=r['source'], licence=r['licence'], author=r.get('author'), codepoint=codepoint(i),
                           msdf=[c['x'], c['y'], c['width'], c['height']] if c else None, plane=plane, b32=r32[i], b64=r64[i])
    meta = dict(count=len(ids), msdf=dict(file='msdf.png', size=[im.width, im.height], em_px=size, distance_range_px=rng, channels='RGB, median of three = signed distance, 0.5 = edge', bytes=(outdir / 'msdf.png').stat().st_size),
                bitmap32=dict(file='bitmap32.png', size=list(s32), cell=32, bytes=(outdir / 'bitmap32.png').stat().st_size), bitmap64=dict(file='bitmap64.png', size=list(s64), cell=64, bytes=(outdir / 'bitmap64.png').stat().st_size),
                font=dict(file='icons.ttf', units_per_em=1000, bytes=(outdir / 'icons.ttf').stat().st_size), missing_in_msdf=missing, credit=credit(ids), uv_origin='top-left, pixels; divide by size for 0..1')
    for f in ('charset.txt', 'msdf-bmfont.json'): (outdir / f).unlink(missing_ok=True)
    (outdir / 'manifest.json').write_text(json.dumps(dict(meta=meta, icons=icons))); return meta


if __name__ == '__main__':
    size = int(sys.argv[sys.argv.index('--msdf-size') + 1]) if '--msdf-size' in sys.argv else 40
    print(json.dumps(build(json.loads(Path(sys.argv[1]).read_text()), sys.argv[2], size), indent=1))
