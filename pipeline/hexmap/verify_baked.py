"""Check a baked bundle from its baked files alone (plus clusters.json for ids), and a base/surgery pair.

  python -m hexmap verify --config map.toml   (calls verify_baked(bundle dir, render dir, pair_with=base bundle dir))

1. far mosaic of the deepest level, borders.far over it, block borders over far tiles at two closer zooms
2. labels at four zooms with their boxes (desktop set), and a scripted check over 400 zooms: no two labels shown at the
   same zoom overlap (desktop and phone), and every cluster label box at its z_min covers only its own hexagons
3. with --pair: far tiles of the base and surgery bundles compared pixel by pixel away from added cells; base cluster
   border polylines compared as sets
"""
import argparse, io, json, math, sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import hexlib as H
from .bake import REC, Lookup, FONTS, FONT_DIR
HDR = np.dtype([('n', '<u4'), ('id', '<u4'), ('flags', 'u1'), ('kind', 'u1'), ('res', '<u2')])


def polylines(buf):
    out = []; o = 0; b = memoryview(buf)
    while o < len(buf):
        h = np.frombuffer(b[o:o + 12], HDR)[0]; o += 12; n = int(h['n'])
        out.append((int(h['id']), int(h['flags']), int(h['kind']), np.frombuffer(b[o:o + 8 * n], '<f4').reshape(n, 2))); o += 8 * n
    return out


def far_image(bd, t, window=None):
    """Mosaic of far level t (optionally only tiles intersecting window = (x0, y0, x1, y1) map units)."""
    man = json.loads((bd / 'manifest.json').read_text())['baked']; Hh = man['far']['frame_half']; n = 1 << t; s = 2 * Hh / n
    x0, y0, x1, y1 = window if window else (-Hh, -Hh, Hh, Hh)
    tx0, tx1 = int(max(0, math.floor((x0 + Hh) / s))), int(min(n - 1, math.floor((x1 + Hh) / s)))
    ty0, ty1 = int(max(0, math.floor((y0 + Hh) / s))), int(min(n - 1, math.floor((y1 + Hh) / s)))
    im = Image.new('RGBA', ((tx1 - tx0 + 1) * 1024, (ty1 - ty0 + 1) * 1024), (18, 32, 48, 255))
    for x in range(tx0, tx1 + 1):
        for y in range(ty0, ty1 + 1):
            f = bd / 'baked' / 'far' / str(t) / f'{x}_{y}.webp'
            if f.exists():
                tile = Image.open(f).convert('RGBA'); im.paste(tile, ((x - tx0) * 1024, (y - ty0) * 1024), tile)
    ppu = 1024 / s; ox, oy = -Hh + tx0 * s, -Hh + ty0 * s
    return im, ppu, (ox, oy)


def draw_lines(im, ppu, org, polys, colour, width, window=None):
    d = ImageDraw.Draw(im)
    for pid, flags, kind, P in polys:
        if window is not None and (P[:, 0].max() < window[0] or P[:, 0].min() > window[2] or P[:, 1].max() < window[1] or P[:, 1].min() > window[3]):
            continue
        pts = [((x - org[0]) * ppu, (y - org[1]) * ppu) for x, y in P]
        if len(pts) > 1:
            d.line(pts, fill=colour if not callable(colour) else colour(kind), width=width)


def shown(labels, sname, z):
    return [L for L in labels if L['z'][sname] and L['z'][sname][0] <= z < L['z'][sname][1]]


def overlaps(ls, z, margin):
    if len(ls) < 2:
        return 0
    A = np.array([[L['anchor'][0] * 2 ** z, L['anchor'][1] * 2 ** z, L['box'][0], L['box'][1]] for L in ls])
    dx = np.abs(A[:, None, 0] - A[None, :, 0]); dy = np.abs(A[:, None, 1] - A[None, :, 1])
    sx = (A[:, None, 2] + A[None, :, 2]) / 2 + margin - 1e-6; sy = (A[:, None, 3] + A[None, :, 3]) / 2 + margin - 1e-6
    m = (dx < sx) & (dy < sy); np.fill_diagonal(m, False); return int(m.sum() // 2)


def verify_baked(bd: Path, render_dir: Path, pair_with: Path | None = None, zooms=None) -> dict:
    """Checks of the baked files (pictures into render_dir); with pair_with, the base/update comparison."""
    bd = Path(bd); name = bd.name; RENDER = Path(render_dir); man = json.loads((bd / 'manifest.json').read_text())['baked']; RENDER.mkdir(parents=True, exist_ok=True); rep = {}
    blocks = json.loads((bd / 'baked' / 'blocks.json').read_text())['blocks']
    lab = json.loads((bd / 'baked' / 'labels.json').read_text()); labels = lab['labels']
    tmax = man['far']['levels'] - 1
    # 1. far mosaic + far borders (whole map, scaled)
    im, ppu, org = far_image(bd, min(tmax, 2))
    draw_lines(im, ppu, org, polylines((bd / 'baked' / 'borders.far.bin').read_bytes()), lambda k: (255, 215, 120, 255) if k == 1 else (230, 230, 230, 200), 1)
    bb = im.getbbox(); im = im.crop(bb) if bb else im; im.thumbnail((2400, 2400)); im.save(RENDER / f'baked-{name}-far.png')
    # 2. block borders at two closer zooms around the largest family's centre
    fits = json.loads((bd / 'baked' / 'fits.json').read_text()); fam = max(fits['families'], key=lambda f: (f['bbox'][2] - f['bbox'][0]))
    cx, cy = fam['centre']
    for zname, half in (('mid', 200.0), ('near', 60.0)):
        win = (cx - half, cy - half * 0.6, cx + half, cy + half * 0.6)
        im, ppu, org = far_image(bd, tmax, win)
        k = max(1, int(math.ceil((8 if zname == 'mid' else 16) / ppu)))       # upsample the far tiles so the lines are visible
        if k > 1:
            im = im.resize((im.width * k, im.height * k), Image.Resampling.NEAREST); ppu *= k
        cl = []; fm = []
        cbuf = (bd / 'baked' / 'borders.cluster.bin').read_bytes(); fbuf = (bd / 'baked' / 'borders.family.bin').read_bytes()
        for b in blocks:
            x0, y0, x1, y1 = b['bounds']
            if x1 < win[0] or x0 > win[2] or y1 < win[1] or y0 > win[3]:
                continue
            o, n = b['borders_cluster']; cl += polylines(cbuf[o:o + n]); o, n = b['borders_family']; fm += polylines(fbuf[o:o + n])
        draw_lines(im, ppu, org, fm, (255, 215, 120, 255), 3, win); draw_lines(im, ppu, org, cl, (240, 240, 240, 255), 1, win)
        c = ((win[0] - org[0]) * ppu, (win[1] - org[1]) * ppu, (win[2] - org[0]) * ppu, (win[3] - org[1]) * ppu)
        im.crop(tuple(int(v) for v in c)).save(RENDER / f'baked-{name}-borders-{zname}.png')
    # 3. labels at four zooms, desktop window 1440 x 900 centred on that family
    font_c = ImageFont.truetype(str(FONT_DIR / FONTS['cluster']['file']), FONTS['cluster']['px'])
    font_s = ImageFont.truetype(str(FONT_DIR / FONTS['subfamily']['file']), FONTS['subfamily']['px'])
    font_f = ImageFont.truetype(str(FONT_DIR / FONTS['family']['file']), FONTS['family']['px'])
    zs_all = sorted(v for L in labels for s in ('desktop',) if L['z'][s] for v in L['z'][s] if v > -90)
    zlist = list(zooms) if zooms else ([float(np.percentile(zs_all, p)) for p in (5, 35, 60, 85)] if zs_all else [])     # a small map may show no names before thumbnails
    for i, z in enumerate(zlist):
        W, Hh_ = 1440, 900; ppu = 2 ** z; win = (cx - W / 2 / ppu, cy - Hh_ / 2 / ppu, cx + W / 2 / ppu, cy + Hh_ / 2 / ppu)
        t = int(np.clip(round(math.log2(ppu * 2 * man['far']['frame_half'] / 1024)), 0, tmax))
        im, tppu, org = far_image(bd, t, win)
        c = ((win[0] - org[0]) * tppu, (win[1] - org[1]) * tppu, (win[2] - org[0]) * tppu, (win[3] - org[1]) * tppu)
        im = im.crop(tuple(int(v) for v in c)).resize((W, Hh_)); d = ImageDraw.Draw(im); n_shown = 0
        for L in shown(labels, 'desktop', z):
            x = (L['anchor'][0] - win[0]) * ppu; y = (L['anchor'][1] - win[1]) * ppu; w, h = L['box']
            if x + w / 2 < 0 or x - w / 2 > W or y + h / 2 < 0 or y - h / 2 > Hh_:
                continue
            n_shown += 1; fam_ = L['kind'] == 'family'; sub_ = L['kind'] == 'subfamily'
            d.rectangle([x - w / 2, y - h / 2, x + w / 2, y + h / 2], outline=(255, 200, 80) if fam_ else ((220, 210, 150) if sub_ else (120, 220, 255)))
            f = FONTS[L['kind']]; ft = font_f if fam_ else (font_s if sub_ else font_c)
            sc = 1.0 if (fam_ or sub_) else L.get('scale', 1.0)          # baked-7: cluster names at a baked size
            if sc != 1.0:
                ft = ImageFont.truetype(str(FONT_DIR / f['file']), max(1, round(f['px'] * sc)))
            for li, line in enumerate(L['text']):
                tt = line.upper() if f['upper'] else line; yy = y - h / 2 + f['pad'] * sc * 0.5 + li * f['line'] * sc + f['line'] * sc / 2
                if fam_:
                    xx = x - w / 2 + f['pad']
                    for ch in tt:
                        d.text((xx, yy), ch, font=ft, fill=(255, 255, 255), anchor='lm', stroke_width=2, stroke_fill=(0, 0, 0)); xx += ft.getlength(ch) + f['tracking'] * f['px']
                else:
                    d.text((x, yy), tt, font=ft, fill=(255, 255, 255), anchor='mm', stroke_width=2, stroke_fill=(0, 0, 0))
        im.save(RENDER / f'baked-{name}-labels-{i}.png'); rep[f'labels_view_{i}'] = dict(z=round(z, 3), shown_in_window=n_shown)
    # scripted checks
    zmin_all = min(v for L in labels for s in ('desktop', 'phone') if L['z'][s] for v in L['z'][s] if v > -90)
    zmax_all = max(L['z'][s][1] for L in labels for s in ('desktop', 'phone') if L['z'][s])
    worst = {}
    for s in ('desktop', 'phone'):
        tot = 0
        for z in np.linspace(zmin_all - 1, zmax_all, 400):
            tot += overlaps(shown(labels, s, z), z, lab['margin_px'])
        worst[s] = tot
    rep['overlapping_label_pairs_over_400_zooms'] = worst
    c = np.fromfile(bd / 'baked' / 'cells.blk.bin', REC); lk = Lookup(c['q'], c['r'], c['cluster'].astype(np.int64)); bad = 0; tested = 0
    for L in labels:
        if L['kind'] != 'cluster' or not L['z']['desktop']:
            continue
        z = L['z']['desktop'][0] + 1e-3; w, h = L['box']; bw, bh = w / 2 ** z, h / 2 ** z
        X, Y = np.meshgrid(L['anchor'][0] + np.linspace(-bw / 2, bw / 2, max(25, int(bw / 0.1))), L['anchor'][1] + np.linspace(-bh / 2, bh / 2, max(9, int(bh / 0.1))))
        qq, rr = H.hex_round(np.stack([X.ravel(), Y.ravel()], -1)); v, hit = lk.get(qq, rr); tested += 1; bad += int(not (hit.all() and (v == L['id']).all()))
    # baked-6 names need not fit inside their land (only label against label is thinned): reported, not a failure
    rep['cluster_labels_over_water_or_other_land'] = dict(tested=tested, overhanging=bad, rule=lab.get('version'))
    rep['shown'] = {s: sum(1 for L in labels if L['z'][s]) for s in ('desktop', 'phone')}; rep['labels'] = len(labels)
    bb = np.array([f['bbox'] for f in fits['clusters']]); mw, mh = bb[:, 2].max() - bb[:, 0].min(), bb[:, 3].max() - bb[:, 1].min()
    rep['labels_in_whole_map_view'] = {s: len(shown(labels, s, math.log2(min(w / mw, h / mh)))) for s, (w, h) in (('desktop', (1440, 900)), ('phone', (390, 800)))}
    zt = lab.get('z_thumb')
    if zt is not None:
        rep['cluster_labels_ending_before_thumbnails'] = sum(1 for L in labels if L['kind'] == 'cluster' and L['z']['desktop'] and L['z']['desktop'][1] < zt - 1e-3)
        rep['label_stats'] = lab.get('stats')
    if pair_with:
        rep['pair'] = pair(bd, Path(pair_with))
    return rep


def pair(bd, sd):
    mb = json.loads((bd / 'manifest.json').read_text())['baked']; ms = json.loads((sd / 'manifest.json').read_text())['baked']
    out = dict(same_frame=mb['far']['frame_half'] == ms['far']['frame_half'])
    if not out['same_frame']:
        return out
    t = mb['far']['levels'] - 1; Hh = mb['far']['frame_half']; s = 2 * Hh / (1 << t)
    cs = np.fromfile(sd / 'cells.bin', REC); cb = np.fromfile(bd / 'cells.bin', REC); nb = len(cb)
    added = np.zeros(len(cs), bool); added[nb:] = True                         # new cells (base cells keep their colour)
    xy = H.hex_center(cs['q'][added], cs['r'][added])
    same_files = diff_tiles = 0; max_outside = 0; p999 = []; flips = []
    for f in sorted((bd / 'baked' / 'far' / str(t)).glob('*.webp')):
        g = sd / 'baked' / 'far' / str(t) / f.name
        if f.read_bytes() == g.read_bytes():
            same_files += 1; continue
        diff_tiles += 1; x, y = map(int, f.stem.split('_'))
        A = np.asarray(Image.open(f).convert('RGBA'), np.int16); B = np.asarray(Image.open(g).convert('RGBA'), np.int16)
        mask = np.zeros(A.shape[:2], bool); ppu = 1024 / s
        px = ((xy[:, 0] - (-Hh + x * s)) * ppu).astype(int); py = ((xy[:, 1] - (-Hh + y * s)) * ppu).astype(int)
        r = int(math.ceil(2 * ppu)) + 2
        for a_, b_ in zip(px, py):
            if -r <= a_ < 1024 + r and -r <= b_ < 1024 + r:
                mask[max(0, b_ - r):b_ + r, max(0, a_ - r):a_ + r] = True
        land = (A[..., 3] > 0) | (B[..., 3] > 0); keep = ~mask & land
        dd = np.abs(A - B)[keep]; alpha_flip = int(((A[..., 3] > 0) != (B[..., 3] > 0))[~mask].sum())
        if dd.size:
            max_outside = max(max_outside, int(dd.max())); p999.append(float(np.percentile(dd, 99.9)))
        flips.append(alpha_flip)
    out.update(deepest_level=t, tiles_byte_identical=same_files, tiles_differing=diff_tiles, max_channel_diff_on_land_away_from_new_cells=max_outside,
               p999_channel_diff=round(max(p999), 1) if p999 else 0, land_pixels_appearing_or_vanishing_away_from_new_cells=int(sum(flips)))
    # base cluster borders: compare per base cluster the set of vertices
    def verts(d, kind, nmax):
        buf = (d / 'baked' / f'borders.{kind}.bin').read_bytes(); S = {}
        for pid, flags, k, P in polylines(buf):
            if pid < nmax:
                S.setdefault(pid, set()).update(map(tuple, np.round(P * 2, 0).astype(int).tolist()))
        return S
    ncl_b = len(json.loads((bd / 'clusters.json').read_text()))
    vb, vs = verts(bd, 'cluster', ncl_b), verts(sd, 'cluster', ncl_b)
    out['base_cluster_borders_identical'] = sum(vb[k] == vs.get(k) for k in vb); out['base_clusters'] = len(vb)
    nf_b = len(json.loads((bd / 'families.json').read_text())); fb, fs = verts(bd, 'family', nf_b), verts(sd, 'family', nf_b)
    out['base_family_borders_identical'] = sum(fb[k] == fs.get(k) for k in fb); out['base_families'] = len(fb)
    return out


if __name__ == '__main__':
    main()
