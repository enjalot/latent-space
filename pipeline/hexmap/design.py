"""Design additions (`design-1`) for a finished hexmap bundle: coast distance field, sets, picker thumbnails.

    python -m hexmap.design all    <bundle dir> [--workers 12]      # coast, sets, thumb, then the manifest key
    python -m hexmap.design coast  <bundle dir>                     # one step (each also updates manifest.design)
    python -m hexmap.design sets   <bundle dir>
    python -m hexmap.design far    <bundle dir>                     # picture maps: far colour tuned per cell, per mode
    python -m hexmap.design timeline <bundle dir> [--ledger monthly-ledger.jsonl]   # maps that grow by month (after sets)
    python -m hexmap.design names  <bundle dir> [--model M --cap USD]   # clean names for regions added by surgery (override)
    python -m hexmap.design presence <bundle dir>                     # per-texel group presence (+ timeline strength), checked
    python -m hexmap.design locate <bundle dir>                       # work id -> cell for paper search (baked/work_locate/)
    python -m hexmap.design thumb  <bundle dir>
    python -m hexmap.design verify <bundle dir> [--shots DIR]       # checks and verification renders

Reads only the bundle's own files (manifest.json, cells.bin, members, baked/facets, baked/blocks.json, baked/far*);
writes only under <bundle>/baked/design/ and the top-level manifest key `design` (manifest.json and its .gz are
replaced atomically, re-read immediately before writing, only the `design` key changed). Format: docs/hexmap-format.md,
"Design additions". Code: this file (shared parts, thumbnails, CLI), design_coast.py, design_sets.py, design_verify.py.
"""
from __future__ import annotations

import argparse, gzip, json, math, os, shutil, time
from pathlib import Path

import numpy as np

from .hexlib import log
from . import hexlib as H

VERSION = 'design-1'
TILE = 1024
REC = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep_ref', '<u4'), ('cr', 'u1'), ('cg', 'u1'), ('cb', 'u1'),
                ('flags', 'u1'), ('arrival', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])


# ------------------------------------------------------------------ bundle access
class Bundle:
    def __init__(self, bdir):
        self.dir = Path(bdir); self.man = json.loads((self.dir / 'manifest.json').read_text())
        assert self.man.get('format') in ('hexmap-1', 'hexmap-2'), self.man.get('format')
        assert 'baked' in self.man and 'far' in self.man['baked'], f'{self.dir}: not baked'
        self.c = np.fromfile(self.dir / 'cells.bin', REC)
        far = self.man['baked']['far']; self.Hh = float(far['frame_half']); self.tmax = int(far['levels']) - 1
        self.out = self.dir / 'baked' / 'design'

    @property
    def kind(self):
        return self.man.get('kind') or 'pictures'

    def is_pictures(self):
        return self.kind not in ('text', 'audio') and bool((self.man.get('thumb_stores') or {}).get('stores'))

    def lookup(self):
        if not hasattr(self, '_lk'):
            self._lk = Lookup(self.c['q'], self.c['r'])
        return self._lk


class Lookup:
    """(q, r) -> cell index, vectorised (sorted keys + searchsorted)."""
    def __init__(self, q, r):
        k = key(q, r); self.o = np.argsort(k).astype(np.int64); self.k = k[self.o]

    def get(self, q, r):
        k = key(q, r); p = np.minimum(np.searchsorted(self.k, k), len(self.k) - 1); hit = self.k[p] == k
        return np.where(hit, self.o[p], -1), hit


def key(q, r):
    return (np.asarray(q, np.int64) + 40000) * 100000 + (np.asarray(r, np.int64) + 40000)


def density_bounds(b: Bundle):
    cnt = b.c['count'].astype(np.float64)
    ramp = (b.man.get('text') or {}).get('ramp') or {}
    lo = float(ramp.get('count_lo') or np.percentile(cnt, 2)); hi = float(ramp.get('count_p995') or np.percentile(cnt, 99.5))
    return max(lo, 1.0), max(hi, lo + 1e-6)


def cw_of(b: Bundle):
    lo, hi = density_bounds(b); cnt = np.maximum(b.c['count'].astype(np.float64), 1)
    return np.clip((np.log(cnt) - math.log(lo)) / max(1e-9, math.log(hi) - math.log(lo)), 0, 1)


# ------------------------------------------------------------------ files: atomic writes, the manifest key
def write_atomic(p: Path, data: bytes):
    p.parent.mkdir(parents=True, exist_ok=True); tmp = p.with_name(p.name + f'.tmp{os.getpid()}')
    tmp.write_bytes(data); os.replace(tmp, p)


def write_json_gz(p: Path, obj):
    raw = json.dumps(obj, separators=(',', ':')).encode(); write_atomic(p, raw); write_atomic(p.with_name(p.name + '.gz'), gzip.compress(raw, 9))


def update_design(bdir: Path, drop_present=(), **parts):
    """Re-read manifest.json now, set/merge manifest.design[...] = parts, write manifest.json and .gz atomically."""
    bdir = Path(bdir); mp = bdir / 'manifest.json'; man = json.loads(mp.read_text())
    d = man.get('design') or {}
    d['version'] = VERSION; far = man['baked']['far']
    d['made_from'] = dict(baked_version=man['baked'].get('version'), frame_half=far['frame_half'], far_levels=far['levels'])
    pres = {k: v for k, v in (d.get('present') or {}).items() if not any(k.startswith(p) for p in drop_present)}
    for k, v in parts.items():
        if k == 'present':
            pres.update(v)
        elif k == 'timing':
            d['timing'] = {**(d.get('timing') or {}), **v}
        else:
            d[k] = v
    out = bdir / 'baked' / 'design'
    pres['gz'] = sorted(str(p.relative_to(bdir))[:-3] for p in out.rglob('*.gz')) if out.exists() else []
    d['present'] = pres
    d['bytes'] = int(sum(p.stat().st_size for p in out.rglob('*') if p.is_file())) if out.exists() else 0
    man['design'] = d
    txt = json.dumps(man, indent=1)
    write_atomic(mp, txt.encode())
    write_atomic(bdir / 'manifest.json.gz', gzip.compress(txt.encode(), 9))
    return d


def tile_ids(root: Path):
    """{level: sorted [y * 2^level + x]} of the .webp tiles under root/{t}/."""
    lv = {}
    if not root.is_dir():
        return lv
    for d in sorted((x for x in root.iterdir() if x.is_dir() and x.name.isdigit()), key=lambda x: int(x.name)):
        t = int(d.name); ids = []
        for f in d.glob('*.webp'):
            x, y = map(int, f.stem.split('_')); ids.append(y * (1 << t) + x)
        if ids:
            lv[str(t)] = sorted(ids)
    return lv


def save_webp(p: Path, arr: np.ndarray, mode: str, lossless=True, quality=100, method=4):
    from PIL import Image
    p.parent.mkdir(parents=True, exist_ok=True); tmp = p.with_name(p.name + '.tmp.webp')
    Image.fromarray(arr, mode).save(tmp, 'WEBP', lossless=lossless, quality=quality, method=method); os.replace(tmp, p)
    return p.stat().st_size


# ------------------------------------------------------------------ hexagon distance
def sd_hex(dx, dy):
    """Signed distance from (dx, dy) (relative to a hexagon's centre) to a pointy-top hexagon of circumradius 1
    (negative inside). Inigo Quilez's hexagon distance with the axes swapped."""
    px = np.abs(dy); py = np.abs(dx)
    m = np.minimum(-0.8660254037844386 * px + 0.5 * py, 0.0)
    px = px + 2 * m * 0.8660254037844386; py = py - 2 * m * 0.5
    px = px - np.clip(px, -0.5, 0.5); py = py - 0.8660254037844386
    return np.hypot(px, py) * np.sign(py)


# ------------------------------------------------------------------ a pyramid built depth first, subtrees in parallel
_PY = {}


def build_pyramid(T, occ, leaf, reduce4, save, split=3, workers=8):
    """Levels 0..T of the far frame. occ: set of (x, y) at level T worth computing. leaf(x, y) -> array | None;
    reduce4([[a00, a10], [a01, a11]]) -> array | None (kids[j][i] = child (2x+i, 2y+j), None = absent);
    save(t, x, y, array) -> bytes written (0 = not written). Subtrees rooted at level min(split, T) run in worker
    processes (fork: the callables and their data are inherited); the levels above are reduced here."""
    s = min(split, T); sh = T - s
    roots = sorted({(x >> sh, y >> sh) for x, y in occ})
    _PY.update(T=T, occ=occ, leaf=leaf, reduce4=reduce4, save=save, s=s); _OCC.clear()
    stats = dict(tiles=0, bytes=0)
    if workers > 1 and len(roots) > 1:
        from multiprocessing import get_context
        with get_context('fork').Pool(min(workers, len(roots))) as pool:
            res = pool.map(_subtree, roots, chunksize=1)
    else:
        res = [_subtree(r) for r in roots]
    level = {}
    for (rx, ry), (arr, st) in zip(roots, res):
        stats['tiles'] += st['tiles']; stats['bytes'] += st['bytes']
        if arr is not None:
            level[(rx, ry)] = arr
    for t in range(s - 1, -1, -1):
        up = {}
        for (px, py) in sorted({(x >> 1, y >> 1) for x, y in level}):
            kids = [[level.get((2 * px + i, 2 * py + j)) for i in (0, 1)] for j in (0, 1)]
            a = reduce4(kids)
            if a is not None:
                n = save(t, px, py, a)
                if n:
                    stats['tiles'] += 1; stats['bytes'] += n
                up[(px, py)] = a
        level = up
    return stats


def _subtree(root):
    T, occ, leaf, reduce4, save, s = (_PY[k] for k in ('T', 'occ', 'leaf', 'reduce4', 'save', 's'))
    st = dict(tiles=0, bytes=0)

    def has_occ(t, x, y):
        return (x, y) in _occ_index(t)

    def rec(t, x, y):
        if not has_occ(t, x, y):
            return None
        if t == T:
            a = leaf(x, y)
        else:
            kids = [[rec(t + 1, 2 * x + i, 2 * y + j) for i in (0, 1)] for j in (0, 1)]
            a = reduce4(kids)
        if a is not None:
            n = save(t, x, y, a)
            if n:
                st['tiles'] += 1; st['bytes'] += n
        return a
    return rec(s, *root), st


_OCC = {}


def _occ_index(t):
    if t not in _OCC:
        sh = _PY['T'] - t; _OCC[t] = {(x >> sh, y >> sh) for x, y in _PY['occ']}
    return _OCC[t]


def half_sum(a):
    """2x2 sum of an (N, N, ...) array -> (N/2, N/2, ...)."""
    h = a.shape[0] // 2
    return a.reshape(h, 2, h, 2, *a.shape[2:]).sum((1, 3))


def quad(kids, fn, fill, shape_tail=(), dtype=np.float32):
    """Assemble a parent tile from 4 children: each child's 2x2 reduction `fn` into its quadrant; absent = fill."""
    if all(k is None for row in kids for k in row):
        return None
    h = TILE // 2; out = np.full((TILE, TILE, *shape_tail), fill, dtype)
    for j in (0, 1):
        for i in (0, 1):
            k = kids[j][i]
            if k is not None:
                out[j * h:(j + 1) * h, i * h:(i + 1) * h] = fn(k)
    return out


def pixel_centres(Hh, t, x, y, border=0, n=TILE):
    s = 2 * Hh / (1 << t); u = s / n
    g = (np.arange(-border, n + border) + 0.5) * u
    return -Hh + x * s + g, -Hh + y * s + g, u


# ------------------------------------------------------------------ thumbnails
# the two modes' density ramps and grounds (visualizer/hexmap/themes/deep-field.js and atlas.js); picture tuning is in
# visualizer/hexmap/tuning.json (design_far.tune)
MODES = {
    'dark': dict(ramp=[(0, '#0b171e'), (0.25, '#0d2833'), (0.5, '#11414f'), (0.75, '#185d70'), (1, '#1f7186')], water='#04070b', land='#0b171e'),
    'light': dict(ramp=[(0, '#f6f3ec'), (0.25, '#f3e9d5'), (0.5, '#eed6ab'), (0.75, '#e6bd85'), (1, '#dca468')], water='#c3d9e6', land='#f3f0e9'),
}


def hexrgb(h):
    h = h.lstrip('#'); return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float64)


def ramp(stops, t):
    t = np.clip(t, 0, 1); pos = np.array([p for p, _ in stops]); cols = np.stack([hexrgb(c) for _, c in stops])
    return np.stack([np.interp(t, pos, cols[:, k]) for k in range(3)], -1)


def lum(c):
    return 0.3 * c[..., 0] + 0.59 * c[..., 1] + 0.11 * c[..., 2]


THUMB_TUNING = {'light': dict(lumCeil=0.62)}      # thumbnails: pale pictures one step darker on the light water


def cell_colours(b: Bundle, mode, thumb=False):
    """0..255 per cell: picture maps tuned per visualizer/hexmap/tuning.json (the page's rule; count not in the fill),
    text and audio maps the mode's density ramp"""
    if b.is_pictures():
        from .design_far import tune, tuning
        tn = tuning()
        if thumb and mode in THUMB_TUNING:
            tn = json.loads(json.dumps(tn)); tn['modes'][mode].update(THUMB_TUNING[mode])
        return tune(np.c_[b.c['cr'], b.c['cg'], b.c['cb']], mode, tn) * 255
    return ramp(MODES[mode]['ramp'], cw_of(b))


# thumbnails carry no type, so their density ramp is the mode's ramp continued one step brighter (dark) or deeper
# (light) than the theme's, which is capped for type legibility; and it is stretched over the thumbnail's own pixels
THUMB_RAMP = {'dark': [(0, '#10323e'), (0.3, '#11414f'), (0.55, '#185d70'), (0.75, '#1f7186'), (1, '#5fc4d8')],
              'light': [(0, '#f3e9d5'), (0.3, '#eed6ab'), (0.55, '#e6bd85'), (0.75, '#dca468'), (1, '#b97a3c')]}
ALPHA_FLOOR = 0.45


def thumb(b: Bundle, width=320, margin=0.04, max_bytes=40_000):
    """Land share per pixel = the larger of 4 x 4 area samples and cells-with-their-centre-there x hexagon area / pixel
    area (so no island is lost); alpha = sqrt(share), at least ALPHA_FLOOR on any pixel holding a cell; colour = the mean of its cells'
    colours (pictures: tuned for the mode) or, for text and audio maps, its cells' mean density position stretched
    over the occupied pixels' 2nd..99th percentile onto THUMB_RAMP."""
    t0 = time.monotonic(); xy = H.hex_center(b.c['q'], b.c['r'])
    x0, y0 = xy.min(0) - 1; x1, y1 = xy.max(0) + 1; w, h = x1 - x0, y1 - y0
    x0 -= margin * w; x1 += margin * w; y0 -= margin * h; y1 += margin * h; w, h = x1 - x0, y1 - y0
    sc = min(width / w, width / h); W = max(1, int(round(w * sc))); Hp = max(1, int(round(h * sc)))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2; x0, y0 = cx - W / sc / 2, cy - Hp / sc / 2        # centre the land in the image
    px = np.clip(np.floor((xy[:, 0] - x0) * sc).astype(np.int64), 0, W - 1); py = np.clip(np.floor((xy[:, 1] - y0) * sc).astype(np.int64), 0, Hp - 1)
    pix = py * W + px; n = np.bincount(pix, minlength=W * Hp).astype(np.float64)
    # area coverage by 4 x 4 samples per pixel too: where cells are about a pixel or larger, centres alone leave holes
    ss = 4; u = 1 / (sc * ss); X = x0 + (np.arange(W * ss) + 0.5) * u; Y = y0 + (np.arange(Hp * ss) + 0.5) * u
    XX, YY = np.meshgrid(X, Y); qq, rr = H.hex_round(np.stack([XX, YY], -1)); sidx, shit = b.lookup().get(qq.ravel(), rr.ravel())
    spix = ((np.arange(Hp * ss)[:, None] // ss) * W + (np.arange(W * ss)[None, :] // ss)).ravel()
    sidx, spix = sidx[shit], spix[shit]; ns = np.bincount(spix, minlength=W * Hp).astype(np.float64)
    use_s = ns > 0; on = use_s | (n > 0)
    share = np.maximum(np.minimum(1.0, n * H.A_HEX * sc * sc), ns / (ss * ss)); alpha = np.where(on, np.maximum(ALPHA_FLOOR, np.sqrt(share)), 0)

    def per_pixel(v):
        a = np.bincount(pix, weights=v, minlength=W * Hp) / np.maximum(n, 1); bs = np.bincount(spix, weights=v[sidx], minlength=W * Hp) / np.maximum(ns, 1)
        return np.where(use_s, bs, a)
    out = {}; cwp = None
    if not b.is_pictures():
        cwp = per_pixel(cw_of(b))
        lo, hi = np.percentile(cwp[on], [2, 99]); cwp = np.clip((cwp - lo) / max(hi - lo, 1e-6), 0, 1)
    for mode in ('dark', 'light'):
        if cwp is None:
            col = cell_colours(b, mode, thumb=True); cs = np.stack([per_pixel(col[:, k]) for k in range(3)], -1)
        else:
            cs = ramp(THUMB_RAMP[mode], cwp)
        rgba = np.dstack([np.clip(np.round(cs), 0, 255).reshape(Hp, W, 3), np.round(alpha * 255).reshape(Hp, W)]).astype(np.uint8); rgba[~on.reshape(Hp, W), :3] = 0
        p = b.out / f'thumb-{mode}.webp'
        for q in (86, 80, 72, 64, 56, 48, 40):
            nb = save_webp(p, rgba, 'RGBA', lossless=False, quality=q, method=6)
            if nb <= max_bytes:
                break
        out[mode] = dict(file=f'baked/design/thumb-{mode}.webp', w=int(W), h=int(Hp), bytes=int(nb), quality=q)
    look = 'pictures: one colour per cell, tuned per tuning.json (light thumbnail capped at 0.62), mean per pixel' if b.is_pictures() \
        else 'density: mean density position per pixel, stretched over the occupied pixels (2nd..99th percentile), on the thumbnail ramp (the mode ramp continued one step)'
    res = dict(**out, bbox=[round(float(v), 2) for v in (x0, y0, x0 + W / sc, y0 + Hp / sc)], margin=margin, splat='4 x 4 samples per pixel, plus cell centres (no island lost)',
               picture_tuning=dict(source='visualizer/hexmap/tuning.json', thumbnail_overrides=THUMB_TUNING) if b.is_pictures() else None, alpha_floor=ALPHA_FLOOR, look=look,
               ramp=THUMB_RAMP if cwp is not None else None)
    log(f'{b.dir.name}: thumbnails {out["dark"]["w"]}x{out["dark"]["h"]} px, {out["dark"]["bytes"]} + {out["light"]["bytes"]} bytes')
    return res, round(time.monotonic() - t0, 1)


# ------------------------------------------------------------------ CLI
def run(step, bdir, workers=12, shots=None, texel=None, base=None, ledger=None, model='deepseek/deepseek-v4-flash', cap=0.5):
    bdir = Path(bdir); b = Bundle(bdir); b.out.mkdir(parents=True, exist_ok=True)
    lo, hi = density_bounds(b)
    dens = dict(scale='map', count_lo=lo, count_hi=hi, rule='cw = clamp((ln count - ln count_lo) / (ln count_hi - ln count_lo), 0, 1); count_lo, count_hi = the 2nd and 99.5th percentile of count per cell')
    if step in ('coast', 'all'):
        from .design_coast import coast
        t = time.monotonic(); meta = coast(b, workers=workers, **({'texel_max': texel} if texel else {})); dt = round(time.monotonic() - t, 1)
        update_design(bdir, coast=meta, density=dens, present=dict(coast=tile_ids(b.out / 'coast')), timing=dict(coast_s=dt))
    if step in ('sets', 'all'):
        from .design_sets import sets
        t = time.monotonic(); meta = sets(b, workers=workers, base=base); dt = round(time.monotonic() - t, 1)
        pres = {f'set:{s["key"]}': tile_ids(b.out / 'sets' / s['key']) for s in meta}
        update_design(bdir, drop_present=('set:',), sets=meta, density=dens, present=pres, timing=dict(sets_s=dt))
    if step == 'far' or (step == 'all' and b.is_pictures()):
        from .design_far import far_tuned
        t = time.monotonic(); meta = far_tuned(b, workers=workers); dt = round(time.monotonic() - t, 1)
        update_design(bdir, far_tuned=meta, present={f'far-{m}': tile_ids(b.out / f'far-{m}') for m in meta['files']}, timing=dict(far_tuned_s=dt))
    if step == 'timeline' or (step == 'all' and any(st.get('timeline') for st in (json.loads((bdir / 'manifest.json').read_text()).get('design') or {}).get('sets') or [])):
        from .design_timeline import timeline
        t = time.monotonic(); b = Bundle(bdir); meta = timeline(b, ledger=Path(ledger) if ledger else None, workers=workers); dt = round(time.monotonic() - t, 1)
        update_design(bdir, timeline=meta, present={'timeline-far': tile_ids(b.out / 'timeline' / 'far'), 'coast-birth': tile_ids(b.out / 'timeline' / 'coast-birth'),
                                                    'coast-base': tile_ids(b.out / 'timeline' / 'coast-base')},
                      timing=dict(timeline_s=dt))
    if step == 'names':
        from .design_names import names, retitle_timeline
        t = time.monotonic(); out, meta = names(Bundle(bdir), model=model, cap=cap)
        n = retitle_timeline(Bundle(bdir), {r['id']: r['name'] for r in out['regions']}); meta['timeline_names_updated'] = n
        update_design(bdir, names=meta, timing=dict(names_s=round(time.monotonic() - t, 1)))
        for r in out['regions']:
            log(f"  {r['id']}: {r['was']!r} -> {r['name']!r}")
        for f in out['findings']:
            log(f'  finding: {f}')
    if step == 'presence':
        from .design_presence import presence, check
        t = time.monotonic(); b = Bundle(bdir); meta = presence(b, workers=workers); dt = round(time.monotonic() - t, 1)
        if meta:
            pres = {f'presence:{k}': tile_ids(b.out / 'sets' / f'{k}-presence') for k in meta['sets']}
            if meta['strength']:
                pres[f'strength:{meta["strength"]["set"]}'] = tile_ids(b.out / 'sets' / 'collection-strength')
            update_design(bdir, drop_present=('presence:', 'strength:'), presence=meta, present=pres, timing=dict(presence_s=dt))
            rep = check(Bundle(bdir)); log(f'{bdir.name}: presence check {json.dumps(rep)}')
            bad = [(k, lv) for k, v in rep.items() for lv, r in v.items() if r['presence_ok'] != r['texels'] or r.get('strength_ok', r['texels']) != r['texels']]
            assert not bad, f'presence check failed: {bad}'
            return rep
    if step == 'locate-register':
        from .design_locate import register, check
        register(Bundle(bdir)); rep = check(Bundle(bdir)); log(f'{bdir.name}: locator check {json.dumps(rep)}')
        assert rep['listed_by_located_cell'] == rep['sampled'], rep
        return rep
    if step == 'locate':
        from .design_locate import locate, check
        t = time.monotonic(); idx = locate(Bundle(bdir)); rep = check(Bundle(bdir)); rep['seconds'] = round(time.monotonic() - t, 1)
        log(f'{bdir.name}: locator check {json.dumps(rep)}')
        assert rep['listed_by_located_cell'] == rep['sampled'], rep
        return rep
    if step in ('thumb', 'all'):
        meta, dt = thumb(b)
        update_design(bdir, thumb=meta, density=dens, timing=dict(thumb_s=dt))
    if step == 'verify':
        from .design_verify import verify
        return verify(b, shots=Path(shots) if shots else None)
    if step == 'clean':
        shutil.rmtree(b.out, ignore_errors=True)
        mp = bdir / 'manifest.json'; man = json.loads(mp.read_text()); man.pop('design', None); txt = json.dumps(man, indent=1)
        write_atomic(mp, txt.encode()); write_atomic(bdir / 'manifest.json.gz', gzip.compress(txt.encode(), 9))


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m hexmap.design', description=__doc__.split('\n')[0])
    ap.add_argument('step', choices=['all', 'coast', 'sets', 'far', 'timeline', 'names', 'presence', 'locate', 'locate-register', 'thumb', 'verify', 'clean'])
    ap.add_argument('bundle'); ap.add_argument('--workers', type=int, default=12); ap.add_argument('--shots', default=None)
    ap.add_argument('--base', default=None, help='sets: a bundle with the same cells whose collection counts are exact (a growth bundle\'s base)')
    ap.add_argument('--ledger', default=None, help='timeline: the build\'s monthly ledger (JSON lines: month, top_topics, docked_pct, outskirt_pct)')
    ap.add_argument('--model', default='deepseek/deepseek-v4-flash', help='names: the OpenRouter model')
    ap.add_argument('--cap', type=float, default=0.5, help='names: spending cap in USD (ledger baked/design/names-ledger.jsonl)')
    ap.add_argument('--texel', type=float, default=None, help='coast: deepest level = first texel <= this (map units; default 0.3)')
    a = ap.parse_args(argv)
    t = time.monotonic(); run(a.step, a.bundle, a.workers, a.shots, a.texel, a.base, a.ledger, a.model, a.cap); log(f'{Path(a.bundle).name}: design {a.step} done in {time.monotonic() - t:.1f} s')


if __name__ == '__main__':
    main()
