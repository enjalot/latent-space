"""One clean drawing per icon, whatever the source: a single filled path on a 1000 x 1000 box (y down).

Downloaded SVG files are never put on a page or run; they are parsed as data (picosvg: strokes become outlines,
shapes are unioned, transforms applied) and only the resulting path data is kept. Noto Emoji comes from the font's
glyph outlines (weight 400).

  path(icon_id)             -> SVG path data in the 1000 box (cached under work/geom/)
  svg(icon_id, size, color) -> a standalone SVG string made from that path
  raster(icon_id, px, pad)  -> PNG bytes, white on transparent, drawn by resvg
"""
import hashlib, json, re, sys
from functools import lru_cache
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ROOT = S.icons; SRC = ROOT / 'sources'; CAT = ROOT / 'catalog'; GEOM = ROOT / 'work' / 'geom'
STROKED = ('lucide', 'tabler', 'openmoji')


@lru_cache(None)
def _cat(src): return {r['id']: r for r in json.loads((CAT / f'{src}.json').read_text())}


def record(icon_id): return _cat(icon_id.split(':', 1)[0])[icon_id]


@lru_cache(None)
def _noto():
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
    p = ROOT / 'work' / 'NotoEmoji-400.ttf'
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True); f = instancer.instantiateVariableFont(TTFont(SRC / 'noto-emoji/NotoEmoji-wght.ttf'), {'wght': 400}); f.save(p)
    f = TTFont(p); return f, f.getGlyphSet()


def _fit(d, box):
    """Path data in any box -> rounded path data in the 1000 box (uniform scale, centred)."""
    from fontTools.svgLib.path import parse_path
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    x0, y0, w, h = box; s = 1000 / max(w, h)
    out = SVGPathPen(None, ntos=lambda v: str(int(round(v)))); parse_path(d, TransformPen(out, (s, 0, 0, s, -x0 * s + (1000 - w * s) / 2, -y0 * s + (1000 - h * s) / 2)))
    return out.getCommands()


def _from_svg(text, src):
    from picosvg.svg import SVG
    text = re.sub(r'<!--.*?-->', '', text, flags=re.S).replace('currentColor', '#000')
    if src == 'game-icons':   # white drawing on a black square (or, for the "badges" author, on a black disc with a white ring)
        text = text.replace('<path d="M0 0h512v512H0z"/>', '').replace('<circle cx="128" cy="128" r="128"/>', '').replace('<circle stroke="#fff"', '<circle fill="none" stroke="#000"').replace('fill="#fff"', 'fill="#000"')
    if src == 'tabler': text = re.sub(r'<path stroke="none" d="M0 0h24v24H0z"[^>]*/>', '', text)
    if src == 'openmoji':   # keep the line layer only (drop the colour, hair and skin layers)
        from lxml import etree
        root = etree.fromstring(text.encode())
        for ch in list(root):
            if ch.get('id') != 'line': root.remove(ch)
        text = etree.tostring(root).decode()
    if src in ('lucide', 'tabler'):   # the root carries fill / stroke for every child: write it onto a group so it is inherited
        m = re.match(r'(.*?<svg[^>]*>)(.*)</svg>', text, re.S); text = re.sub(r'\s(fill|stroke|stroke-width|stroke-linecap|stroke-linejoin|class|width|height)="[^"]*"', '', m.group(1)) + \
            '<g fill="none" stroke="#000" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + m.group(2) + '</g></svg>'
    pico = SVG.fromstring(text).topicosvg(allow_text=True, drop_unsupported=True); vb = pico.view_box()
    ds = [s.as_path().d for s in pico.shapes() if (s.fill or '').lower() not in ('none', '#fff', '#ffffff', 'white') and s.opacity != 0]
    return _fit(' '.join(ds), (vb.x, vb.y, vb.w, vb.h))


def path(icon_id):
    GEOM.mkdir(parents=True, exist_ok=True); p = GEOM / (hashlib.sha1(icon_id.encode()).hexdigest()[:20] + '.txt')
    if p.exists(): return p.read_text()
    r = record(icon_id); src = r['source']
    if src == 'noto':
        from fontTools.pens.svgPathPen import SVGPathPen
        from fontTools.pens.boundsPen import BoundsPen
        from fontTools.pens.transformPen import TransformPen
        f, gs = _noto(); g = gs[r['glyph']]; bp = BoundsPen(gs); g.draw(bp); x0, y0, x1, y1 = bp.bounds or (0, 0, 1, 1); side = max(x1 - x0, y1 - y0) / 0.86; s = 1000 / side
        out = SVGPathPen(gs, ntos=lambda v: str(int(round(v)))); g.draw(TransformPen(out, (s, 0, 0, -s, 500 - (x0 + x1) / 2 * s, 500 + (y0 + y1) / 2 * s))); d = out.getCommands()
    else:
        d = _from_svg((SRC / r['path']).read_text(), src)
    p.write_text(d); return d


def svg(icon_id, size=64, color='#efe6d2'):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 1000 1000"><path fill="{color}" fill-rule="nonzero" d="{path(icon_id)}"/></svg>'


def raster(icon_id, px, pad=0, color='#ffffff'):
    import resvg_py
    d = path(icon_id); s = px / 1000
    doc = f'<svg xmlns="http://www.w3.org/2000/svg" width="{px + 2 * pad}" height="{px + 2 * pad}"><path fill="{color}" transform="translate({pad} {pad}) scale({s})" d="{d}"/></svg>'
    return bytes(resvg_py.svg_to_bytes(svg_string=doc))
