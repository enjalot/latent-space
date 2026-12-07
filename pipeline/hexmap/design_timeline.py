"""Timeline (`timeline-1`): a map that grows by month, shown as of month m from one bundle.

Needs the `sets` step first (its collection set is the timeline: `design.sets[...].timeline`). Writes
`baked/design/timeline.json`, `baked/design/timeline/{birth.bin, birth.blk.gzm, far/, coast-birth/}` and the manifest
key `design.timeline`. Format: docs/hexmap-format.md, "Timeline".
"""
from __future__ import annotations

import gzip, json, math, re, shutil

import numpy as np

from . import hexlib as H
from .design import TILE, Bundle, build_pyramid, pixel_centres, quad, save_webp, write_atomic, write_json_gz, log

SUFFIX = re.compile(r'\s*\(\d{4}-\d{2}\)(\s*#\d+)?\s*$')


def load_counts(b: Bundle, S):
    return np.fromfile(b.dir / S['files']['table'], S.get('dtype', '<u2')).reshape(len(b.c), -1)[:, :len(S['groups'])].astype(np.int64)


def q16(x):
    return (np.round(np.clip(x, 0, 1) * 15) * 17).astype(np.uint8)


def components(idx, nb):
    """connected components (6-neighbour) of the cells `idx`; returns a label per entry of idx"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    pos = -np.ones(len(nb), np.int64); pos[idx] = np.arange(len(idx)); rows, cols = [], []
    for j in range(6):
        o = nb[idx, j]; ok = o >= 0; ok[ok] &= pos[o[ok]] >= 0
        rows.append(np.arange(len(idx))[ok]); cols.append(pos[o[ok]])
    r = np.concatenate(rows); c = np.concatenate(cols)
    g = coo_matrix((np.ones(len(r)), (r, c)), shape=(len(idx), len(idx)))
    return connected_components(g, directed=False)[1]


def timeline(b: Bundle, ledger=None, workers=12):
    D = b.man.get('design') or {}
    S = next((s for s in D.get('sets') or [] if s.get('timeline')), None)
    assert S, f'{b.dir.name}: no timeline set (run the sets step first; collections must be a base plus one per month)'
    out = b.out / 'timeline'; shutil.rmtree(out, ignore_errors=True); out.mkdir(parents=True)
    M = load_counts(b, S); G = M.shape[1]; n = len(b.c); tl = S['timeline']['groups']
    assert all(int(M[:, g['id']].sum()) == g2['n'] for g, g2 in zip(tl, S['groups']))
    birth = np.argmax(M > 0, 1).astype(np.uint8); assert (M.sum(1) > 0).all(), 'a cell with no works'
    # birth per cell: cells order and per block
    write_atomic(out / 'birth.bin', birth.tobytes()); write_atomic(out / 'birth.bin.gz', gzip.compress(birth.tobytes(), 9, mtime=0))
    blocks = json.loads((b.dir / 'baked' / 'blocks.json').read_text())['blocks']; bidx = np.fromfile(b.dir / 'baked' / 'cells.blk.idx', '<u4').astype(np.int64)
    parts, ranges, off = [], [], 0
    for bl in blocks:
        o, ln = bl['idx']; z = gzip.compress(birth[bidx[o // 4:(o + ln) // 4]].tobytes(), 9, mtime=0); parts.append(z); ranges.append([off, len(z)]); off += len(z)
    write_atomic(out / 'birth.blk.gzm', b''.join(parts))
    # regions and families
    clusters = json.loads((b.dir / 'clusters.json').read_text()); fams = json.loads((b.dir / 'families.json').read_text())
    cl = b.c['cluster'].astype(np.int64); nc = len(clusters); fam_of = np.array([c['family'] for c in clusters], np.int64); nf = len(fams)
    CC = np.stack([np.bincount(cl, weights=M[:, g], minlength=nc) for g in range(G)], 1).astype(np.int64)
    FC = np.stack([np.bincount(fam_of, weights=CC[:, g], minlength=nf) for g in range(G)], 1).astype(np.int64)
    cbirth = np.argmax(CC > 0, 1); fbirth = np.argmax(FC > 0, 1)
    point = {c['id']: [round(float(v), 1) for v in c['label']] for c in clusters}; name = {c['id']: c['name'] for c in clusters}
    # months
    nb = H.neighbour_index(b.c['q'].astype(np.int64), b.c['r'].astype(np.int64))
    led = {}
    if ledger and ledger.exists():
        for line in ledger.read_text().splitlines():
            if line.strip():
                r = json.loads(line); led[r['month']] = r
    months, cum = [], 0
    for m, g in enumerate(tl):
        w = int(M[:, m].sum()); cum += w
        e = dict(m=m, key=g['key'], label=g['label'], works=w, cumulative=cum, cells=int((birth <= m).sum()))
        if m == 0:
            e['cells_born'] = int((birth == 0).sum()); months.append(e); continue
        born = np.flatnonzero(birth == m); into_old = int(M[birth < m, m].sum())
        beside = island = 0
        if len(born):
            lab = components(born, nb); older = np.zeros(len(born), bool)
            for j in range(6):
                o = nb[born, j]; ok = o >= 0; older[ok] |= birth[o[ok]] < m
            touch = np.bincount(lab, weights=older, minlength=lab.max() + 1) > 0
            wb = M[born, m]; beside = int(wb[touch[lab]].sum()); island = int(wb[~touch[lab]].sum())
        e.update(cells_born=int(len(born)), placement=dict(into_existing_cells=round(into_old / max(w, 1), 4), new_cells_beside_land=round(beside / max(w, 1), 4),
                                                           new_islands=round(island / max(w, 1), 4)))
        rb = np.flatnonzero(cbirth == m)
        e['regions_born'] = [dict(id=int(k), name=name[int(k)], point=point[int(k)], works=int(CC[k].sum()), works_this_month=int(CC[k, m])) for k in rb[np.argsort(-CC[rb, m])]]
        top = np.argsort(-CC[:, m])[:8]
        e['top_regions'] = [dict(id=int(k), name=name[int(k)], point=point[int(k)], works=int(CC[k, m]), share=round(float(CC[k, m]) / max(w, 1), 4)) for k in top if CC[k, m] > 0]
        L = led.get(g['key'])
        if L:
            e['ledger'] = dict(beside_existing=round(L.get('docked_pct', 0) / 100, 4), outskirts=round(L.get('outskirt_pct', 0) / 100, 4), works=L.get('n_works'))
            topics = []
            for t in L.get('top_topics') or []:
                hit = [k for k in range(nc) if CC[k, m] > 0 and SUFFIX.sub('', name[k]).strip().lower() == t.strip().lower()]
                hit.sort(key=lambda k: -CC[k, m])
                topics.append(dict(topic=t, regions=[dict(id=int(k), name=name[k], point=point[k], works=int(CC[k, m])) for k in hit[:5]]))
            e['topics'] = topics
        months.append(e)
    write_json_gz(b.out / 'timeline.json', dict(version='timeline-1', unit='month', months=months,
                                                clusters=dict(birth=cbirth.tolist(), counts=CC.tolist()), families=dict(birth=fbirth.tolist(), counts=FC.tolist()),
                                                birth=dict(file='baked/design/timeline/birth.blk.gzm', blocks=ranges, dtype='u8')))
    log(f'{b.dir.name}: timeline: cells born per month {np.bincount(birth, minlength=G).tolist()}, regions born {np.bincount(cbirth, minlength=G).tolist()}')
    far = far_timeline(b, M, birth, out / 'far', workers)
    cb = coast_birth(b, birth, out / 'coast-birth', workers)
    cbase = coast_base(b, birth, out / 'coast-base', workers)
    return dict(version='timeline-1', unit='month', set=S['key'],
                months=[dict(m=i, key=g['key'], date=g['date'], label=g['label']) for i, g in enumerate(tl)],
                index='baked/design/timeline.json',
                birth=dict(blocks='baked/design/timeline/birth.blk.gzm', table='baked/design/timeline/birth.bin', dtype='u8',
                           rule='the first month in which the cell holds any work (0 = the base)'),
                far=dict(file='baked/design/timeline/far/{t}/{x}_{y}.webp', tile_px=TILE, levels=b.tmax + 1, lossless=True, **far,
                         R='birth (deepest: the cell\'s; coarser: the month by which half of the texel\'s final land exists)',
                         G='month with the most arrivals among additions (1..), 0 none', B='additions\' share of the texel\'s works: share = (B / 255)^2',
                         A='land share, 16 steps'),
                coast_birth=dict(file='baked/design/timeline/coast-birth/{t}/{x}_{y}.webp', levels=D['coast']['levels'], lossless=True, **cb,
                                 rule='per texel the birth of the land its coast distance is measured to; coarser levels the largest of 2 x 2; absent tile = 0'),
                coast_base=dict(file='baked/design/timeline/coast-base/{t}/{x}_{y}.webp', levels=D['coast']['levels'], lossless=True, **cbase,
                                rule='the coast field (same encoding) of the base land alone, for exactly the tiles listed in coast-birth; read it where coast birth > m'),
                rule='as of month m: cells with birth <= m; far texels with R <= m, lit as arrivals when 1 <= G <= m (strength B); '
                     'coast distance from coast where coast birth <= m, else from coast-base; region names while cluster birth <= m')


def far_timeline(b, M, birth, out, workers):
    G = M.shape[1]; T = b.tmax; nT = 1 << T; s = 2 * b.Hh / nT; lk = b.lookup()
    onehot = np.zeros((len(b.c), G), np.float32); onehot[np.arange(len(b.c)), birth] = 1
    V = np.concatenate([onehot, M[:, 1:].astype(np.float32), M.sum(1, keepdims=True).astype(np.float32), np.ones((len(b.c), 1), np.float32)], 1)
    C = V.shape[1]
    xy = H.hex_center(b.c['q'], b.c['r']); occ = set()
    for ox in (-1.0, 0.0, 1.0):
        for oy in (-1.0, 0.0, 1.0):
            tx = np.floor((xy[:, 0] + ox + b.Hh) / s).astype(np.int64); ty = np.floor((xy[:, 1] + oy + b.Hh) / s).astype(np.int64)
            occ.update(map(tuple, np.unique(np.c_[tx, ty], axis=0).tolist()))

    def leaf(x, y):
        X, Y, _ = pixel_centres(b.Hh, T, x, y); XX, YY = np.meshgrid(X, Y)
        qq, rr = H.hex_round(np.stack([XX, YY], -1)); idx, hit = lk.get(qq.ravel(), rr.ravel())
        if not hit.any():
            return None
        a = np.zeros((TILE * TILE, C), np.float32); a[hit] = V[idx[hit]]; return a.reshape(TILE, TILE, C)

    def reduce4(kids):
        return quad(kids, lambda k: k.reshape(TILE // 2, 2, TILE // 2, 2, C).sum((1, 3)), 0.0, (C,))

    def save(t, x, y, a):
        land = a[..., -1]; on = land > 0
        if not on.any():
            return 0
        cum = np.cumsum(a[..., :G], -1); R = np.argmax(cum >= land[..., None] / 2 - 1e-6, -1).astype(np.uint8)
        add = a[..., G:2 * G - 1]; mx = add.max(-1); Gc = np.where(mx > 0, add.argmax(-1) + 1, 0).astype(np.uint8)
        Bc = np.round(255 * np.sqrt(np.clip(np.where(a[..., -2] > 0, add.sum(-1) / np.maximum(a[..., -2], 1e-9), 0), 0, 1))).astype(np.uint8)   # small shares matter: 1% = 26
        A = q16(land / float(4 ** (T - t))); A[on & (A == 0)] = 17
        rgba = np.stack([R, Gc, Bc, A], -1); rgba[~on] = 0
        return save_webp(out / str(t) / f'{x}_{y}.webp', rgba, 'RGBA', lossless=True, quality=100, method=4)

    st = build_pyramid(T, occ, leaf, reduce4, save, split=min(2, T), workers=min(workers, 8))
    log(f'{b.dir.name}: timeline far {st["tiles"]} tiles {st["bytes"] / 2**20:.1f} MiB'); return dict(tiles=st['tiles'], bytes=st['bytes'])


def coast_birth(b, birth, out, workers):
    from .design_coast import WATER_MAX
    from scipy.ndimage import distance_transform_edt
    T = b.man['design']['coast']['levels'] - 1; nT = 1 << T; s = 2 * b.Hh / nT; lk = b.lookup()
    later = birth > 0; xy = H.hex_center(b.c['q'], b.c['r']); occ = set(); m = WATER_MAX + 2
    for ox in (-m, 0.0, m):
        for oy in (-m, 0.0, m):
            tx = np.floor((xy[later, 0] + ox + b.Hh) / s).astype(np.int64); ty = np.floor((xy[later, 1] + oy + b.Hh) / s).astype(np.int64)
            ok = (tx >= 0) & (tx < nT) & (ty >= 0) & (ty < nT); occ.update(map(tuple, np.unique(np.c_[tx[ok], ty[ok]], axis=0).tolist()))

    def leaf(x, y):
        u = s / TILE; B = int(math.ceil((WATER_MAX + 1.5) / u)) + 2
        X, Y, _ = pixel_centres(b.Hh, T, x, y, border=B); N = len(X); XX, YY = np.meshgrid(X, Y)
        qq, rr = H.hex_round(np.stack([XX, YY], -1)); idx, hit = lk.get(qq.ravel(), rr.ravel()); idx = idx.reshape(N, N); land = hit.reshape(N, N)
        if not land.any():
            return None
        bw = np.zeros((N, N), np.uint8); bw[land] = birth[idx[land]]
        if not bw.any():
            return None
        d, (iy, ix) = distance_transform_edt(~land, return_indices=True)
        v = bw[iy, ix]; v[d * u > WATER_MAX + 1] = 0
        a = v[B:B + TILE, B:B + TILE].copy()
        return a if a.any() else None

    def reduce4(kids):
        a = quad(kids, lambda k: k.reshape(TILE // 2, 2, TILE // 2, 2).max((1, 3)), 0, (), np.uint8)
        return a if a is not None and a.any() else None

    def save(t, x, y, a):
        return save_webp(out / str(t) / f'{x}_{y}.webp', a, 'L', lossless=True, quality=100, method=6)

    st = build_pyramid(T, occ, leaf, reduce4, save, split=min(3, T), workers=workers)
    log(f'{b.dir.name}: coast birth {st["tiles"]} tiles {st["bytes"] / 2**20:.2f} MiB'); return dict(tiles=st['tiles'], bytes=st['bytes'])


def coast_base(b, birth, out, workers=12):
    """the coast field of the base land alone (birth 0), only for the tiles listed in coast-birth (elsewhere it equals
    the final field): where coast birth > m the page reads this instead, so the older land keeps whole contours"""
    from .design import Lookup, tile_ids
    from .design_coast import tile_field, encode, decode, WATER_MAX
    from PIL import Image
    T = b.man['design']['coast']['levels'] - 1; pres = tile_ids(b.out / 'timeline' / 'coast-birth')
    want = {t: set((i % (1 << int(t)), i // (1 << int(t))) for i in v) for t, v in pres.items()}
    deep = sorted(want.get(str(T), ()))
    base = birth == 0; _BASE['lk'] = Lookup(b.c['q'][base], b.c['r'][base]); _BASE['Hh'] = b.Hh; _BASE['T'] = T
    from multiprocessing import get_context
    with get_context('fork').Pool(min(workers, max(1, len(deep)))) as pool:
        res = pool.map(_base_leaf, deep, chunksize=1)
    final = b.out / 'coast'

    def final_tile(t, x, y):
        f = final / str(t) / f'{x}_{y}.webp'
        return decode(np.asarray(Image.open(f).convert('L')).astype(np.float64)).astype(np.float32) if f.exists() else np.full((TILE, TILE), WATER_MAX, np.float32)
    level = {xy: (D if D is not None else np.full((TILE, TILE), WATER_MAX, np.float32)) for xy, D in zip(deep, res)}
    tiles = nbytes = 0
    for t in range(T, -1, -1):
        if t < T:
            up = {}
            for (px, py) in sorted(want.get(str(t), ())):
                a = np.empty((TILE, TILE), np.float32); h = TILE // 2
                for j in (0, 1):
                    for i in (0, 1):
                        k = level.get((2 * px + i, 2 * py + j))
                        k = final_tile(t + 1, 2 * px + i, 2 * py + j) if k is None else k
                        a[j * h:(j + 1) * h, i * h:(i + 1) * h] = k.reshape(h, 2, h, 2).mean((1, 3))
                up[(px, py)] = a
            level = up
        for (x, y), D in level.items():
            nbytes += save_webp(out / str(t) / f'{x}_{y}.webp', encode(D), 'L', lossless=True, quality=100, method=6); tiles += 1
    log(f'{b.dir.name}: coast of the base land {tiles} tiles {nbytes / 2**20:.1f} MiB'); return dict(tiles=tiles, bytes=nbytes)


_BASE = {}


def _base_leaf(xy):
    from .design_coast import tile_field
    return tile_field(_BASE['lk'], _BASE['Hh'], _BASE['T'], *xy)
