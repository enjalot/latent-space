#!/usr/bin/env python3
"""Cut a small real patch out of a baked hexmap bundle for the hexmap design study page.

    python build_fixture.py monet   # monet104-plus8: 8 regions, 3 families, a docked Prelinger region (additions)
    python build_fixture.py bl1m    # bl1m: 6 regions of line engravings, a year range as the highlight
    python build_fixture.py all

Reads the bundle's own files (docs/hexmap-format.md): cells.bin, clusters.json, families.json, baked/labels.json,
atlas/{32,96}/ sheets, members.idx + members shards, the thumbnail stores, baked/facets/year.bin. Writes
<out>/<name>/:

  manifest.json   regions and families (names, baked label anchors, wraps and zoom ranges), collections, the count
                  scale of the whole bundle (count_p995: the production density ramp), what "highlight" means here,
                  which cells carry their member pictures, thumbnail sheet layout
  cells.json      columnar cell table: q, r, region (local index), count, mean colour, flags, arrival share,
                  dominant collection, highlight share (0..255)
  geometry.json   region coasts and family "countries" (family land grown by up to 4 hexagons, split at mid-water
                  between families) as closed loops on the hexagon corner lattice
  thumbs/32-<page>.webp, thumbs/96-<page>.webp   every cell's representative, cropped from the bundle's atlas sheets
                                                  (pages of at most 1024 px a side: 32 x 32 or 10 x 10 cells)
  members/<cell>-<page>.webp                      the member pictures of a few cells (the innermost zoom), 8 x 8 per page
  (text and audio maps, manifest.kind "text" in the bundle: no thumbnails; cells.json adds each cell's text `t` and its
  district `d`, audio also its waveform `wf` (32 bins + spectral centroid, null without a playable clip); titles.json
  holds the first titles or captions of every cell; the manifest lists the patch's districts)

Thumbnails and member sheets stay out of git (they live under /data2/hunt-lab/hexmap-design/fixture/).
"""
import argparse, json, math, os, sys, time
from collections import deque
import numpy as np
from PIL import Image

S3 = math.sqrt(3)
DT = np.dtype([('q', '<i2'), ('r', '<i2'), ('cl', '<u2'), ('n', '<u2'), ('ref', '<u4'), ('R', 'u1'), ('G', 'u1'), ('B', 'u1'),
               ('fl', 'u1'), ('arr', 'u1'), ('coll', 'u1'), ('pack', 'u1'), ('res', 'u1')])
# neighbour across edge i of a pointy-top hexagon, edge i running from corner i to corner i+1 (corner i at 60 i - 30 deg,
# y down); corners on the lattice x = X sqrt(3)/2, y = Y/2
NB = [(1, 0), (0, 1), (-1, 1), (-1, 0), (0, -1), (1, -1)]
CORNER = [(1, -1), (1, 1), (0, 2), (-1, 1), (-1, -1), (0, -2)]

FIXTURES = {
    'monet': dict(
        bundle='/data2/hunt-lab/hexmap/monet104-plus8', title='MONET 103.6M plus 8 collections: a patch of 8 regions',
        clusters=[453, 242, 1518, 890, 1713, 1952, 1615, 155],
        highlight=dict(kind='additions', label='Pictures added in the update (Prelinger films, docked beside the original map)',
                       short='Added pictures'),
        members_near=(1952, 1713), focus=1952),
    'bl1m': dict(
        bundle='/data2/hunt-lab/hexmap/bl1m', title='British Library 1.08M: a patch of 6 regions of engravings',
        clusters=[64, 79, 107, 128, 132, 143],
        highlight=dict(kind='facet', facet='year', range=[1860, 1880], label='Pictures published 1860 to 1879 (the year filter)',
                       short='Published 1860-1879'),
        members_near=(143, 128), focus=143),
    'openalex': dict(
        bundle='/data2/hunt-lab/hexmap/openalex125m', title='OpenAlex 125.1M: a patch of 7 regions of history, politics and law',
        clusters=[90, 196, 365, 513, 1023, 1495, 1667], highlight=None, focus=513),
    'audio': dict(
        bundle='/data2/hunt-lab/hexmap/audioxl365m', title='LAION-Audio-XL 365M: a patch of 7 regions of piano and music-box sounds',
        clusters=[50, 303, 318, 460, 698, 1516, 1523], highlight=None, focus=698),
}


def axial_xy(q, r):
    return S3 * (q + r / 2), 1.5 * r


def loops_of(cells):
    """boundary loops of a set of (q, r): list of flat [X0, Y0, X1, Y1, ...] on the corner lattice, the set on the right
    of the direction of travel (corners run clockwise on screen)"""
    out = {}
    for (q, r) in cells:
        X0, Y0 = 2 * q + r, 3 * r
        for i, (dq, dr) in enumerate(NB):
            if (q + dq, r + dr) in cells: continue
            a = (X0 + CORNER[i][0], Y0 + CORNER[i][1]); b = (X0 + CORNER[(i + 1) % 6][0], Y0 + CORNER[(i + 1) % 6][1])
            out.setdefault(a, []).append(b)
    loops = []
    while out:
        start = next(iter(out)); cur = start; pts = []
        while True:
            pts.append(cur); nxt = out[cur].pop()
            if not out[cur]: del out[cur]
            cur = nxt
            if cur == start or cur not in out: break
        # drop collinear vertices (straight runs along a row of hexagons stay as zig-zags: corners are never collinear
        # on a hexagonal outline, so this only removes exact repeats)
        loops.append([v for p in pts for v in p])
    return loops


def ring(q, r, k):
    if k == 0: return [(q, r)]
    res = []; cq, cr = q + NB[4][0] * k, r + NB[4][1] * k
    for i in range(6):
        for _ in range(k):
            res.append((cq, cr)); dq, dr = NB[i]; cq += dq; cr += dr
    return res


def countries(land_by_fam, radius):
    """each family's land grown by up to `radius` hexagons over water, water split between families by nearest land
    (multi-source BFS, ties to the lower family id), small water holes inside closed"""
    owner, dist = {}, {}
    dq = deque()
    for f in sorted(land_by_fam):
        for c in land_by_fam[f]: owner[c] = f; dist[c] = 0; dq.append(c)
    while dq:
        c = dq.popleft()
        if dist[c] >= radius: continue
        for (a, b) in NB:
            n = (c[0] + a, c[1] + b)
            if n in owner: continue
            owner[n] = owner[c]; dist[n] = dist[c] + 1; dq.append(n)
    by = {}
    for c, f in owner.items(): by.setdefault(f, set()).add(c)
    # close holes: unowned cells fully surrounded (flood from outside the box)
    for f, s in by.items():
        qs = [c[0] for c in s]; rs = [c[1] for c in s]
        q0, q1, r0, r1 = min(qs) - 2, max(qs) + 2, min(rs) - 2, max(rs) + 2
        outside = set(); st = [(q0, r0)]
        while st:
            c = st.pop()
            if c in outside or c in s or not (q0 <= c[0] <= q1 and r0 <= c[1] <= r1): continue
            outside.add(c); st.extend((c[0] + a, c[1] + b) for a, b in NB)
        for q in range(q0, q1 + 1):
            for r in range(r0, r1 + 1):
                if (q, r) not in s and (q, r) not in outside and (q, r) not in owner: s.add((q, r))
    return by


def resolve(bundle, url):
    if url.startswith('/hunt-lab/data/'): return '/data2/hunt-lab/' + url[len('/hunt-lab/data/'):]
    if url.startswith('http'): raise SystemExit(f'remote store not supported: {url}')
    return os.path.normpath(os.path.join(bundle, url))


class Stores:
    def __init__(self, bundle, man):
        self.bundle = bundle; self.st = {s['id']: s for s in man['thumb_stores']['stores']}; self.files = {}

    def read(self, ref):
        s = self.st[ref >> 28]; shard = (ref >> 14) & 0x3FFF; row = ref & 0x3FFF
        blob = resolve(self.bundle, s['blob'].replace('{shard:04d}', f'{shard:04d}'))
        offs = resolve(self.bundle, s['offsets'].replace('{shard:04d}', f'{shard:04d}'))
        with open(offs, 'rb') as f:
            f.seek(row * 8); a, b = np.frombuffer(f.read(16), '<u8')
        if b <= a: return None
        with open(blob, 'rb') as f:
            f.seek(int(a)); data = f.read(int(b - a))
        import io
        return Image.open(io.BytesIO(data)).convert('RGB'), s['px']


def members_of(bundle, man, cell):
    idx = np.memmap(os.path.join(bundle, man['members']['index']), '<u8', 'r')
    a, b = int(idx[cell]), int(idx[cell + 1]); out = b''
    pos = 0
    for sh in man['files']['members']['shards']:
        lo, hi = pos, pos + sh['bytes']
        if b > lo and a < hi:
            with open(os.path.join(bundle, sh['url']), 'rb') as f:
                f.seek(max(a, lo) - lo); out += f.read(min(b, hi) - max(a, lo))
        pos = hi
    rec = np.frombuffer(out, np.dtype([('ref', '<u4'), ('coll', 'u1'), ('slot', 'u1'), ('res', '<u2')]))
    return rec


def build(name, spec, out_root):
    t0 = time.time(); bundle = spec['bundle']; out = os.path.join(out_root, name)
    man = json.load(open(os.path.join(bundle, 'manifest.json')))
    kind = 'audio' if man.get('baked', {}).get('audio_opus') else 'text' if man.get('kind') == 'text' else 'pictures'
    os.makedirs(out, exist_ok=True)
    if kind == 'pictures': os.makedirs(os.path.join(out, 'thumbs'), exist_ok=True); os.makedirs(os.path.join(out, 'members'), exist_ok=True)
    C = np.fromfile(os.path.join(bundle, 'cells.bin'), DT)
    CL = json.load(open(os.path.join(bundle, 'clusters.json'))); FA = json.load(open(os.path.join(bundle, 'families.json')))
    LB = json.load(open(os.path.join(bundle, 'baked/labels.json')))
    ids = spec['clusters']; sel = np.where(np.isin(C['cl'], ids))[0]
    # order: by region (spec order), then r, q
    reg_of = {cid: i for i, cid in enumerate(ids)}
    sel = sorted(sel.tolist(), key=lambda i: (reg_of[int(C['cl'][i])], int(C['r'][i]), int(C['q'][i])))
    P = C[sel]; n = len(P)
    fam_ids = []
    for cid in ids:
        f = CL[cid]['family']
        if f not in fam_ids: fam_ids.append(f)
    fam_of = {f: i for i, f in enumerate(fam_ids)}
    lab = {(l['kind'], l['id']): l for l in LB['labels']}
    count_p995 = man['baked']['far'].get('meta', {}).get('count_p995') or float(np.percentile(C['n'], 99.5))
    # the shared density scale: the map's own 2nd and 99.5th percentile of count per cell (production's text-map rule)
    ramp = (man.get('text') or {}).get('ramp') or {}
    count_lo = float(ramp.get('count_lo') or np.percentile(C['n'], 2)); count_hi = float(ramp.get('count_p995') or np.percentile(C['n'], 99.5))

    # highlight share per cell, 0..255
    hl = spec['highlight']
    if hl is None:
        share = np.zeros(n, np.int32); holds = np.zeros(n, np.int32); hl = dict(kind='none', label='No highlight on this map', short='')
    elif hl['kind'] == 'additions':
        share = P['arr'].astype(np.int32); holds = (P['fl'] & 1).astype(np.int32)
    else:
        f = man['baked']['facets'][hl['facet']]; E = f['edges']; nb = len(E) + 1
        tab = np.fromfile(os.path.join(bundle, f['file']), '<u2').reshape(-1, nb + 1)[sel].astype(np.float64)
        a = 1 + E.index(hl['range'][0]); z = E.index(hl['range'][1])      # bins [a, z]: edges[a-1] <= v < edges[z]
        inside = tab[:, a:z + 1].sum(1); tot = np.maximum(1, tab.sum(1))
        share = np.round(255 * inside / tot).astype(np.int32); holds = (inside > 0).astype(np.int32)
        hl = dict(hl, bins=f['bins'][a:z + 1], map_share=float(sum(f['totals'][a:z + 1]) / f['pictures']))

    cells = dict(q=P['q'].tolist(), r=P['r'].tolist(), reg=[reg_of[int(c)] for c in P['cl']], n=P['n'].tolist(),
                 rgb=[(int(a) << 16) | (int(b) << 8) | int(c) for a, b, c in zip(P['R'], P['G'], P['B'])],
                 fl=P['fl'].tolist(), arr=P['arr'].tolist(), coll=P['coll'].tolist(), hl=share.tolist(), holds=holds.tolist(),
                 ref=P['ref'].tolist())

    # text and audio: each cell's own text and district (baked/celltext.gzm by block), its first titles (baked/info),
    # and for audio its waveform (baked/waveforms.bin.gz)
    districts, titles = [], None
    if kind != 'pictures':
        import gzip, zlib
        BJ = json.load(open(os.path.join(bundle, 'baked/blocks.json'))); TJ = json.load(open(os.path.join(bundle, 'baked/text.json')))
        BS = BJ.get('block', 128); blocks = BJ['blocks']; by_key = {(b['bq'], b['br']): (j, b) for j, b in enumerate(blocks)}
        want = {(int(q) // BS, int(r) // BS) for q, r in zip(P['q'], P['r'])}
        tmap, dmap = {}, {}
        for key in want:
            j, b = by_key[key]
            with open(os.path.join(bundle, 'baked/cells.blk.idx'), 'rb') as f:
                f.seek(b['idx'][0]); orig = np.frombuffer(f.read(b['idx'][1]), '<u4')
            o, ln = TJ['celltext']['blocks'][j]
            with open(os.path.join(bundle, 'baked/celltext.gzm'), 'rb') as f:
                f.seek(o); jt = json.loads(zlib.decompress(f.read(ln), 31))
            for k2, ci in enumerate(orig.tolist()): tmap[ci] = jt['t'][k2]; dmap[ci] = jt['d'][k2]
        cells['t'] = [tmap.get(int(c), '') for c in sel]; cells['d'] = [dmap.get(int(c), -1) for c in sel]
        DJ = json.load(open(os.path.join(bundle, 'baked/districts.json')))['districts']
        used = sorted({d for d in cells['d'] if d >= 0})
        dloc = {d: i for i, d in enumerate(used)}
        for d in used:
            r0 = DJ[d]; districts.append(dict(i=dloc[d], id=d, name=r0['name'], lines=r0['text'], anchor=r0['anchor'], box=r0['box'], n=r0['n'], n_cells=r0['n_cells'], z_min=r0['z_min']))
        cells['d'] = [dloc.get(d, -1) for d in cells['d']]
        inf = man['baked']['info']; IX = np.fromfile(os.path.join(bundle, inf['cells']), np.dtype([('f', '<u2'), ('r', '<u2'), ('len', '<u4'), ('off', '<u8')]))
        titles = []
        for c in sel:
            e = IX[int(c)]
            if not e['len']: titles.append([]); continue
            with open(os.path.join(bundle, inf['files'][int(e['f'])]), 'rb') as f:
                f.seek(int(e['off'])); lines = zlib.decompress(f.read(int(e['len'])), 31).decode().splitlines()
            titles.append([str(json.loads(ln).get('t', ''))[:140] for ln in lines[:5]])
        if kind == 'audio':
            ac = man['baked']['audio_opus']; stride = ac['waveform_stride']; nb = ac['n_bins']
            W = np.frombuffer(gzip.open(os.path.join(bundle, ac['waveforms'])).read(), np.uint8)
            wf = []
            for c in sel:
                row = W[int(c) * stride:(int(c) + 1) * stride]
                wf.append(row.tolist() if len(row) == stride and row[:nb].any() else None)
            cells['wf'] = wf

    # regions, families, labels
    regions = []
    xs, ys = axial_xy(P['q'].astype(float), P['r'].astype(float))
    for i, cid in enumerate(ids):
        c = CL[cid]; l = lab.get(('cluster', cid)); m = np.array(cells['reg']) == i
        regions.append(dict(i=i, id=cid, name=c['name'], family=fam_of[c['family']], n=c['n'], n_cells=c['n_cells'], state=c['state'],
                            weak=int(c.get('name_weak', 0) or 0), mix=c['collection_mix'], centre=[float(xs[m].mean()), float(ys[m].mean())],
                            label=None if not l else dict(lines=l['text'], anchor=l['anchor'], box=l['box'], scale=l.get('scale', 1),
                                                          z=l['z']['desktop'])))
    land_by_fam = {}
    for k in range(n):
        land_by_fam.setdefault(regions[cells['reg'][k]]['family'], set()).add((cells['q'][k], cells['r'][k]))
    cty = countries(land_by_fam, 4)
    families = []
    for fi, f in enumerate(fam_ids):
        F = FA[f]; l = lab.get(('family', f))
        area = cty[fi]; ax = np.array([axial_xy(q, r) for q, r in area])
        land = np.array([axial_xy(q, r) for q, r in land_by_fam[fi]])
        # the patch's own anchor: the production anchor is for the whole family (often off this patch)
        cx, cy = land.mean(0)
        families.append(dict(i=fi, id=f, name=F['name'], n=F['n'], n_regions_total=F['n_clusters'],
                             regions=[r['i'] for r in regions if r['family'] == fi],
                             label=dict(lines=l['text'] if l else [F['name']], anchor=[float(cx), float(cy)], baked_anchor=l['anchor'] if l else None,
                                        box=l['box'] if l else None, z=(l['z']['desktop'] if l else None))))
    geometry = dict(lattice='corner lattice: x = X * sqrt(3)/2, y = Y/2; each loop a flat [X0, Y0, X1, Y1, ...], land on the right of travel',
                    regions=[loops_of({(cells['q'][k], cells['r'][k]) for k in range(n) if cells['reg'][k] == i}) for i in range(len(ids))],
                    countries=[loops_of(cty[fi]) for fi in range(len(fam_ids))],
                    country_radius=4)

    # representative thumbnails from the atlas sheets (production's own sheets: what the page shows)
    thumbs = {}
    sheets = {}
    for px in ((32, 96) if kind == 'pictures' else ()):
        # pages of at most 1024 px a side (a phone or Safari refuses to decode much larger images): 32 px slots 32 x 32
        # per page, 96 px slots 10 x 10
        cols = 32 if px == 32 else 10; per = cols * cols
        pages = []
        for k in range(n):
            q, r = cells['q'][k], cells['r'][k]; bq, br = q // 16, r // 16
            key = (px, bq, br)
            if key not in sheets:
                p = os.path.join(bundle, f'atlas/{px}/{bq}_{br}.webp')
                sheets[key] = Image.open(p).convert('RGBA') if os.path.exists(p) else None
            sh = sheets[key]
            pg, s = divmod(k, per)
            while len(pages) <= pg:
                left = min(per, n - len(pages) * per); rows = math.ceil(left / cols)
                pages.append(Image.new('RGBA', (cols * px, rows * px), (0, 0, 0, 0)))
            if sh is None: continue
            tile = sh.crop(((q - 16 * bq) * px, (r - 16 * br) * px, (q - 16 * bq + 1) * px, (r - 16 * br + 1) * px))
            pages[pg].paste(tile, ((s % cols) * px, (s // cols) * px))
        files = []
        for pi, im in enumerate(pages):
            fn = f'thumbs/{px}-{pi}.webp'
            im.convert('RGB').save(os.path.join(out, fn), 'WEBP', quality=88, method=5); files.append(fn)
        # exact byte sizes: the page checks every sheet it receives (a server that drops a connection can deliver a cut
        # file, which a browser may decode as a picture whose lower rows are black)
        thumbs[px] = dict(cols=cols, per_page=min(per, n), files=files, bytes=[os.path.getsize(os.path.join(out, f)) for f in files],
                          sizes=[list(Image.open(os.path.join(out, f)).size) for f in files])
        sheets = {k: v for k, v in sheets.items() if k[0] != px}

    # members: a focus cell of the added / chosen region beside its neighbour region, and a few cells around it
    at = {(cells['q'][k], cells['r'][k]): k for k in range(n)}
    st = Stores(bundle, man) if kind == 'pictures' else None
    a_reg, b_reg = (reg_of[spec['members_near'][0]], reg_of[spec['members_near'][1]]) if kind == 'pictures' else (-1, -1)
    best = None
    for k in (range(n) if kind == 'pictures' else ()):
        if cells['reg'][k] != a_reg or cells['n'][k] > 91: continue
        q, r = cells['q'][k], cells['r'][k]
        for d in range(2, 9):
            for c in ring(q, r, d):
                j = at.get(c)
                if j is not None and cells['reg'][j] == b_reg and cells['n'][j] <= 91:
                    score = d * 1000 - min(cells['n'][k], cells['n'][j])
                    if best is None or score < best[0]: best = (score, k, j)
    picks = []
    if best:
        _, k, j = best
        picks = [k, j]
        # fill in up to 6 more cells near the pair's midpoint (any region), each opening into its pictures (<= 91)
        mq = (cells['q'][k] + cells['q'][j]) / 2; mr = (cells['r'][k] + cells['r'][j]) / 2
        near = sorted((abs(cells['q'][i] - mq) + abs(cells['r'][i] - mr) + abs(cells['q'][i] + cells['r'][i] - mq - mr), i) for i in range(n)
                      if cells['n'][i] <= 91 and i not in picks)
        picks += [i for _, i in near[:6]]
    members = {}
    for k in picks:
        cell_index = int(sel[k]); rec = members_of(bundle, man, cell_index)
        imgs = []
        for m in rec:
            got = st.read(int(m['ref']))
            imgs.append(got)
        # 128 px slots, 8 x 8 per page (1024 px a side at most); a rect is [page, x, y, w, h]
        S, cols, per = 128, 8, 64; pages, rects = [], []
        for i, got in enumerate(imgs):
            pg, s = divmod(i, per)
            if pg == len(pages):
                left = min(per, len(imgs) - pg * per); pages.append(Image.new('RGB', (min(cols, left) * S, math.ceil(left / cols) * S), (0, 0, 0)))
            if not got: rects.append(None); continue
            im, _ = got; im.thumbnail((S, S), Image.LANCZOS)
            x0 = (s % cols) * S; y0 = (s // cols) * S
            pages[pg].paste(im, (x0, y0)); rects.append([pg, x0, y0, im.width, im.height])
        files = []
        for pg, sh in enumerate(pages):
            fn = f'members/{k}-{pg}.webp'; sh.save(os.path.join(out, fn), 'WEBP', quality=86, method=5); files.append(fn)
        members[k] = dict(files=files, bytes=[os.path.getsize(os.path.join(out, f)) for f in files], n=len(imgs), slot=rec['slot'].tolist(), coll=rec['coll'].tolist(), rects=rects)

    bx0, by0, bx1, by1 = float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())
    colls = sorted(set(cells['coll']))
    manifest = dict(
        format='hexmap-design-fixture-2', name=name, kind=kind, title=spec['title'], source=os.path.basename(bundle),
        noun=(man.get('text') or {}).get('noun') or ['picture', 'pictures'], districts=districts,
        built=time.strftime('%Y-%m-%d %H:%M'), n_cells=n, bounds=[bx0, by0, bx1, by1],
        count=dict(min=int(P['n'].min()), median=float(np.median(P['n'])), max=int(P['n'].max()),
                   p995_bundle=float(count_p995), lo=count_lo, hi=count_hi,
                   note='production picture ramp: log1p(count) / log1p(p995_bundle); shared scale (every theme of the design system, and production text maps): (log count - log lo) / (log hi - log lo), lo and hi the whole map\'s 2nd and 99.5th percentile, clipped to 0..1'),
        collections=[dict(id=c['id'], key=c['key'], name=c['name'], colour=c['colour'], kind=c['kind'], placement=c.get('placement'))
                     for c in man['collections'] if c['id'] in colls],
        highlight=hl, regions=regions, families=families, focus_region=reg_of[spec['focus']],
        members=members, thumbs=thumbs,
        named_zooms=dict(z_regions=LB.get('z_regions'), z_thumb=LB.get('z_thumb'),
                         family_label_note='family label anchors are moved to the centre of the family\'s land in this patch; the baked anchor (whole family) is kept as baked_anchor'),
        far=dict(deep_texels_per_unit=man['baked']['far']['tile_px'] * 2 ** (man['baked']['far']['levels'] - 1) / (2 * man['baked']['far']['frame_half'])))
    json.dump(manifest, open(os.path.join(out, 'manifest.json'), 'w'), separators=(',', ':'))
    json.dump(cells, open(os.path.join(out, 'cells.json'), 'w'), separators=(',', ':'))
    json.dump(geometry, open(os.path.join(out, 'geometry.json'), 'w'), separators=(',', ':'))
    if titles is not None: json.dump(titles, open(os.path.join(out, 'titles.json'), 'w'), separators=(',', ':'), ensure_ascii=False)
    sz = {f: os.path.getsize(os.path.join(out, f)) for f in ('manifest.json', 'cells.json', 'geometry.json')}
    print(f'{name}: {n} cells, {len(ids)} regions, {len(fam_ids)} families, {len(members)} cells with members '
          f'({sum(m["n"] for m in members.values())} pictures), {sz}, {time.time() - t0:.1f}s')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('which', choices=[*FIXTURES, 'all'])
    ap.add_argument('--out', default='/data2/hunt-lab/hexmap-design/fixture')
    a = ap.parse_args()
    for k in (FIXTURES if a.which == 'all' else [a.which]): build(k, FIXTURES[k], a.out)
