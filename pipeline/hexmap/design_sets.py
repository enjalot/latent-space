"""Sets (`design-1`): ways of grouping a map's items that a visitor can colour by.

A set is the collections of a map with more than one, or a facet of manifest.baked.facets, regrouped to at most 12
groups (unordered: the 11 largest + "other"; ordered: adjacent bins merged, smallest pair first). Writes per set the
cell counts per block (`<key>.blk.gzm`), a far pyramid (`<key>/{t}/{x}_{y}.webp`: dominant group, purity, count, land),
and `sets.json` (source columns -> groups, block ranges, adjacency). Format: docs/hexmap-format.md, "Sets".
"""
from __future__ import annotations

import gzip, json, math, re, shutil

import numpy as np

from . import hexlib as H
from .design import TILE, Bundle, build_pyramid, half_sum, pixel_centres, quad, save_webp, write_atomic, write_json_gz, log

MAX_GROUPS = 12


# ------------------------------------------------------------------ the logical members file
class Members:
    def __init__(self, b: Bundle):
        files = b.man['files']['members']; self.parts = []; off = 0
        for sh in (files['shards'] if isinstance(files, dict) else [dict(url=files, bytes=(b.dir / files).stat().st_size)]):
            mm = np.memmap(b.dir / sh['url'], np.uint8, 'r'); self.parts.append((off, off + len(mm), mm)); off += len(mm)
        self.size = off

    def read(self, a, z):
        out = []
        for lo, hi, mm in self.parts:
            if hi <= a or lo >= z:
                continue
            out.append(np.asarray(mm[max(a, lo) - lo:min(z, hi) - lo]))
        return np.concatenate(out) if len(out) > 1 else out[0]


SAT = 65535


def exact_totals(b: Bundle):
    """each cell's item count, exact: the row sums of a facet file none of whose entries saturated (u16 65535), else
    cells.bin count (exact unless it reads 65535)"""
    n = len(b.c)
    for fk, f in (b.man['baked'].get('facets') or {}).items():
        a = np.fromfile(b.dir / f['file'], '<u2').reshape(n, -1)
        if not (a == SAT).any():
            return a.astype(np.int64).sum(1), f'row sums of facet {fk}'
    return b.c['count'].astype(np.int64), 'cells.bin count' + (' (saturated in some cells)' if (b.c['count'] == SAT).any() else '')


def collection_counts(b: Bundle, chunk_cells=200_000, base=None):
    """(n_cells, n_collections) int64 and how it was counted. Exact from the members when they hold every row. Else
    (members are a sample, as in the 1B+ text maps: 120 to 150 medoids per cell) solved from exact sources:
    T = each cell's total (exact_totals); a facet whose unsaturated value columns sum, over the map, to the items of a
    subset S of the collections gives per cell count(S) = its value columns and count(not S) = T - that; a `base`
    bundle with the same cells (a growth bundle's base) gives its own collections' counts (solved the same way). A
    collection is known when its group's other members are; checked: every count >= 0 and each collection's total
    equals manifest n."""
    idx = np.fromfile(b.dir / 'members.idx', '<u8'); n = len(b.c); colls = b.man['collections']; K = len(colls)
    if int(idx[-1]) // 8 == int(b.man['n_rows']):
        return _member_counts(b, idx, n, K, chunk_cells), 'exact, from the members'
    from itertools import combinations
    keys = [c['key'] for c in colls]; N = np.array([int(c['n']) for c in colls], np.int64)
    T, tsrc = exact_totals(b); known = {}; used = [f'totals: {tsrc}']; groups = []          # groups: (set of collection idx, per-cell counts)
    if base is not None:
        bb = Bundle(base)
        assert np.array_equal(bb.c[['q', 'r']], b.c[['q', 'r']]), f'{bb.dir.name}: not the same cells'
        bc, bhow = collection_counts(bb, chunk_cells)
        for j, c in enumerate(bb.man['collections']):
            if c['key'] in keys:
                known[keys.index(c['key'])] = bc[:, j]
        used.append(f'{sorted(keys[i] for i in known)} from the base bundle {bb.dir.name} ({bhow})')
    groups.append((frozenset(range(K)), T))
    for fk, f in (b.man['baked'].get('facets') or {}).items():
        a = np.fromfile(b.dir / f['file'], '<u2').reshape(n, -1)
        if (a[:, :-1] == SAT).any():
            continue
        V = a[:, :-1].astype(np.int64).sum(1); tot = int(V.sum())
        for r in range(1, K):
            for S in combinations(range(K), r):
                if int(N[list(S)].sum()) == tot:
                    groups.append((frozenset(S), V)); groups.append((frozenset(range(K)) - frozenset(S), T - V)); used.append(f'facet {fk} values = {[keys[i] for i in S]}')
    changed = True
    while changed and len(known) < K:
        changed = False
        for S, cnt in groups:
            un = [i for i in S if i not in known]
            if len(un) == 1:
                known[un[0]] = cnt - sum((known[i] for i in S if i != un[0]), np.zeros(n, np.int64)); changed = True
    if len(known) == K:
        out = np.stack([known[i] for i in range(K)], 1)
        ok = (out >= 0).all() and np.array_equal(out.sum(0), N)
        if ok:
            return out, 'exact (members are a sample): ' + '; '.join(used)
        log(f'{b.dir.name}: solved collection counts fail the checks (negative {int((out < 0).sum())}, totals {out.sum(0).tolist()} vs {N.tolist()})')
    log(f'{b.dir.name}: members are a sample and no exact source for every collection: counting the sample')
    return _member_counts(b, idx, n, K, chunk_cells), 'from the members sample (NOT exact)'


def _member_counts(b, idx, n, K, chunk_cells):
    assert len(idx) == n + 1, 'members.idx: one offset per cell plus one'
    mem = Members(b); out = np.zeros((n, K), np.int64)
    for a in range(0, n, chunk_cells):
        z = min(n, a + chunk_cells); lo, hi = int(idx[a]), int(idx[z])
        if hi == lo:
            continue
        raw = mem.read(lo, hi); coll = raw[4::8].astype(np.int64)
        per = np.diff(idx[a:z + 1]).astype(np.int64) // 8; cell = np.repeat(np.arange(a, z), per)
        out[a:z] = np.bincount((cell - a) * K + coll, minlength=(z - a) * K).reshape(z - a, K)
    return out


# ------------------------------------------------------------------ grouping
NUMERIC = re.compile(r'^\s*([<>≤≥])?\s*(\d+(?:\.\d+)?)\s*([kKmM])?(\+)?')


def numeric_order(values):
    """sort keys if every value (bar 'Other') reads as a number or range ('< 5s', '5–10s', '0.70–0.80'), else None"""
    keys = []
    for v in values:
        if v == 'Other':
            keys.append(math.inf); continue
        m = NUMERIC.match(str(v))
        if not m:
            return None
        x = float(m.group(2)) * {'k': 1e3, 'm': 1e6}.get((m.group(3) or '').lower(), 1)      # '2k+' = 2000 and more
        keys.append(x - 1e-3 if m.group(1) in ('<', '≤') else x + 1e-3 if m.group(1) in ('>', '≥') or m.group(4) else x)
    return keys


def merge_adjacent(totals, n_max):
    """ranges [a, b] of adjacent columns, merging the adjacent pair with the smallest combined total until n_max remain"""
    R = [[i, i] for i in range(len(totals))]; T = [int(t) for t in totals]
    while len(R) > n_max:
        k = min(range(len(R) - 1), key=lambda i: (T[i] + T[i + 1], i))
        R[k] = [R[k][0], R[k + 1][1]]; T[k] += T[k + 1]; del R[k + 1]; del T[k + 1]
    return R


def fmt_edge(v):
    return str(int(v)) if float(v).is_integer() else f'{v:g}'


MONTH = re.compile(r'^(\d{4})-(\d{2})$')
MONTH_NAMES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def timeline_of(colls):
    """[{col, key, date, label}] in month order, base first, when the collections are one base plus one per month
    (keys YYYY-MM, consecutive); else None"""
    if len(colls) < 2:
        return None
    base = [i for i, c in enumerate(colls) if c.get('kind') == 'base']
    months = [(i, MONTH.match(str(c['key']))) for i, c in enumerate(colls) if i not in base]
    if len(base) != 1 or not months or not all(m for _, m in months):
        return None
    months.sort(key=lambda t: t[1].group(0)); ym = [int(m.group(1)) * 12 + int(m.group(2)) - 1 for _, m in months]
    if any(b - a != 1 for a, b in zip(ym, ym[1:])):
        return None
    first = months[0][1]; y0, mo0 = int(first.group(1)), int(first.group(2))
    end = f'{y0 - 1}' if mo0 == 1 else f'{MONTH_NAMES[mo0 - 2]} {y0}'
    out = [dict(col=base[0], key=colls[base[0]]['key'], date=None, label=f'Up to {end}')]
    for i, m in months:
        out.append(dict(col=i, key=colls[i]['key'], date=m.group(0), label=f'{MONTH_NAMES[int(m.group(2)) - 1]} {m.group(1)}'))
    return out


def define(b: Bundle, base=None):
    """[{key, label, kind, source, ordered, groups: [{label, cols, other?}], ncols, no_value_col, no_group_label, load}]"""
    out = []
    colls = b.man['collections']
    tl = timeline_of(colls)
    if tl:              # a base plus one collection per month: the collection set is the timeline (month order, no cap)
        groups = [dict(label=g['label'], cols=[g['col']], key=g['key']) for g in tl]
        out.append(dict(key='collection', label='Month added', kind='collection', source='collections', ordered=True, groups=groups,
                        timeline=dict(unit='month', base=0, groups=[dict(id=i, key=g['key'], date=g['date'], label=g['label']) for i, g in enumerate(tl)]),
                        ncols=len(colls), no_value_col=None, no_group_label=None, load=lambda: collection_counts(b, base=base)))
    elif len(colls) > 1:
        tot = np.array([c['n'] for c in colls], np.int64); order = list(np.argsort(-tot, kind='stable'))
        if len(colls) <= MAX_GROUPS:
            groups = [dict(label=colls[i]['name'], cols=[int(i)], key=colls[i]['key']) for i in order]
        else:
            groups = [dict(label=colls[i]['name'], cols=[int(i)], key=colls[i]['key']) for i in order[:MAX_GROUPS - 1]]
            groups.append(dict(label='Other collections', cols=[int(i) for i in order[MAX_GROUPS - 1:]], other=True))
        out.append(dict(key='collection', label='Collection', kind='collection', source='collections', ordered=False, groups=groups,
                        ncols=len(colls), no_value_col=None, no_group_label=None, load=lambda: collection_counts(b, base=base)))
    for fk, f in (b.man['baked'].get('facets') or {}).items():
        n = len(b.c)
        if f['kind'] == 'number':
            labels = list(f['bins']); totals = list(f['totals']); ordered = True; E = f['edges']
            R = merge_adjacent(totals, MAX_GROUPS); groups = []
            for a, z in R:
                if a == z:
                    lab = labels[a]
                elif a == 0:
                    lab = f'before {fmt_edge(E[z])}'
                elif z == len(labels) - 1:
                    lab = f'{fmt_edge(E[a - 1])} and later'
                else:
                    lab = f'{fmt_edge(E[a - 1])}–{fmt_edge(E[z] - 1)}' if all(float(e).is_integer() for e in E) else f'{fmt_edge(E[a - 1])}–{fmt_edge(E[z])}'
                groups.append(dict(label=lab, cols=list(range(a, z + 1))))
        else:
            labels = list(f['values']); totals = list(f['totals']); keys = numeric_order(labels)
            ordered = keys is not None and len(labels) <= MAX_GROUPS
            if ordered:
                groups = [dict(label=labels[i], cols=[i], **({'other': True} if labels[i] == 'Other' else {})) for i in sorted(range(len(labels)), key=lambda i: keys[i])]
            else:
                real = sorted((i for i in range(len(labels)) if labels[i] != 'Other'), key=lambda i: (-totals[i], i))
                oth = [i for i in range(len(labels)) if labels[i] == 'Other']
                keep = real if len(real) + (1 if oth else 0) <= MAX_GROUPS else real[:MAX_GROUPS - 1]
                rest = [i for i in real if i not in keep] + oth
                groups = [dict(label=labels[i], cols=[i]) for i in keep]
                if rest:
                    groups.append(dict(label='Other', cols=sorted(rest), other=True))
        ncols = len(labels) + 1
        path = b.dir / f['file']

        def load(path=path, ncols=ncols, n=n):
            return np.fromfile(path, '<u2').reshape(n, ncols)
        out.append(dict(key=fk, label=f.get('label', fk), kind='facet', source=f'facets.{fk}', ordered=bool(ordered), groups=groups,
                        ncols=ncols, no_value_col=ncols - 1, no_group_label=f'no {f.get("label", fk).lower()}', load=load))
    return out


def grouped(S, raw):
    """(n, G + 1) int64: per group, then no group"""
    G = len(S['groups']); M = np.zeros((raw.shape[0], G + 1), np.int64)
    for g, gr in enumerate(S['groups']):
        M[:, g] = raw[:, gr['cols']].astype(np.int64).sum(1)
    if S['no_value_col'] is not None:
        M[:, G] = raw[:, S['no_value_col']]
    return M


def adjacency(b: Bundle, M):
    G = M.shape[1] - 1; dom = np.where(M[:, :G].max(1) > 0, M[:, :G].argmax(1), -1)
    nb = H.neighbour_index(b.c['q'].astype(np.int64), b.c['r'].astype(np.int64)); A = np.zeros((G, G), np.int64)
    for j in (0, 2, 4):                   # (1, 0), (0, 1), (1, -1): each neighbouring pair once
        o = nb[:, j]; ok = (o >= 0) & (dom >= 0); ok[ok] &= dom[o[ok]] >= 0
        a, c = dom[ok], dom[o[ok]]; A += np.bincount(a * G + c, minlength=G * G).reshape(G, G)
    off = A - np.diag(np.diag(A)); return off + off.T + np.diag(np.diag(A))


# ------------------------------------------------------------------ the step
def sets(b: Bundle, workers=12, base=None):
    D = define(b, base); out = b.out / 'sets'
    shutil.rmtree(out, ignore_errors=True)
    if not D:
        log(f'{b.dir.name}: no sets (one collection, no facets)')
        write_json_gz(b.out / 'sets.json', dict(version='design-1', sets={}))
        return []
    blocks = json.loads((b.dir / 'baked' / 'blocks.json').read_text())['blocks']
    blk_idx = np.fromfile(b.dir / 'baked' / 'cells.blk.idx', '<u4').astype(np.int64)
    Ms, meta, index = [], [], {}
    for S in D:
        raw = S['load'](); how = None
        if isinstance(raw, tuple):
            raw, how = raw
        M = grouped(S, raw); G = len(S['groups'])
        dt = '<u2' if M.max() <= 65535 else '<u4'           # a cell can hold more than 65,535 items (1B+ maps)
        parts, ranges, off = [], [], 0
        for bl in blocks:
            o, ln = bl['idx']; cells = blk_idx[o // 4:(o + ln) // 4]
            z = gzip.compress(M[cells].astype(dt).tobytes(), 6, mtime=0); parts.append(z); ranges.append([off, len(z)]); off += len(z)
        f_cells = out / f'{S["key"]}.blk.gzm'; write_atomic(f_cells, b''.join(parts))
        files = dict(cells=f'baked/design/sets/{S["key"]}.blk.gzm', far=f'baked/design/sets/{S["key"]}/{{t}}/{{x}}_{{y}}.webp')
        if S['kind'] == 'collection':
            raw_t = M.astype(dt).tobytes(); write_atomic(out / 'collection.bin', raw_t); write_atomic(out / 'collection.bin.gz', gzip.compress(raw_t, 6, mtime=0))
            files['table'] = 'baked/design/sets/collection.bin'
        cols = [-1] * S['ncols']
        for g, gr in enumerate(S['groups']):
            for k in gr['cols']:
                cols[k] = g
        A = adjacency(b, M)
        index[S['key']] = dict(columns=cols, blocks=ranges, adjacency=A.ravel().tolist(), adjacency_rule='neighbouring cell pairs (6 lattice neighbours, each pair once) by dominant group; diagonal = same group')
        n = M.sum(0)
        meta.append(dict(key=S['key'], label=S['label'], kind=S['kind'], source=S['source'], ordered=S['ordered'],
                         groups=[dict(id=g, label=gr['label'], n=int(n[g]), **({'other': True} if gr.get('other') else {}), **({'key': gr['key']} if gr.get('key') else {}))
                                 for g, gr in enumerate(S['groups'])],
                         no_group=dict(label=S['no_group_label'], n=int(n[G])) if S['no_group_label'] else None,
                         n_items=int(n.sum()), files=files, dtype=dt, max_cell=int(M.max()), **({'counted': how} if how else {}),
                         **({'timeline': S['timeline']} if S.get('timeline') else {})))
        Ms.append(M)
        log(f'{b.dir.name}: set {S["key"]} ({S["kind"]}, {"ordered" if S["ordered"] else "unordered"}): {G} groups '
            f'{[gr["label"] for gr in S["groups"]]}; cells by block {off / 1024:.0f} KiB')
    write_json_gz(b.out / 'sets.json', dict(version='design-1', sets=index))
    # the far pyramid of every set, in one pass (one pixel -> cell lookup per deepest tile)
    c995 = float(b.man['baked']['far']['meta']['count_p995'])
    g = np.clip(np.round(255 * np.log1p(b.c['count'].astype(np.float64)) / math.log1p(max(c995, 1))), 0, 255)
    widths = [M.shape[1] for M in Ms]; starts = np.r_[0, np.cumsum(widths)]
    V = np.concatenate([M.astype(np.float32) for M in Ms] + [g[:, None].astype(np.float32), np.ones((len(b.c), 1), np.float32)], 1)
    del Ms
    C = V.shape[1]; T = b.tmax; nT = 1 << T; s = 2 * b.Hh / nT; lk = b.lookup()
    xy = H.hex_center(b.c['q'], b.c['r']); occ = set()
    for ox in (-1.0, 0.0, 1.0):
        for oy in (-1.0, 0.0, 1.0):
            tx = np.floor((xy[:, 0] + ox + b.Hh) / s).astype(np.int64); ty = np.floor((xy[:, 1] + oy + b.Hh) / s).astype(np.int64)
            occ.update(map(tuple, np.unique(np.c_[tx, ty], axis=0).tolist()))
    keys = [m['key'] for m in meta]; per_set = {k: dict(tiles=0, bytes=0) for k in keys}

    def leaf(x, y):
        X, Y, _ = pixel_centres(b.Hh, T, x, y); XX, YY = np.meshgrid(X, Y)
        qq, rr = H.hex_round(np.stack([XX, YY], -1)); idx, hit = lk.get(qq.ravel(), rr.ravel())
        if not hit.any():
            return None
        a = np.zeros((TILE * TILE, C), np.float32); a[hit] = V[idx[hit]]; return a.reshape(TILE, TILE, C)

    def reduce4(kids):
        return quad(kids, half_sum, 0.0, (C,))

    def q16(x):
        return (np.round(np.clip(x, 0, 1) * 15) * 17).astype(np.uint8)

    def save(t, x, y, a):
        land = a[..., -1]
        if not (land > 0).any():
            return 0
        npx = float(4 ** (T - t)); share = land / npx; on = land > 0
        Bc = np.zeros(land.shape, np.uint8)
        gm = np.where(on, a[..., -2] / np.maximum(land, 1e-9), 0); Bc[:] = (np.round(np.round(gm / 255 * 15) * 17)).astype(np.uint8)
        A = q16(share); A[on & (A == 0)] = 17
        total = 0
        for k, key in enumerate(keys):
            cols = a[..., starts[k]:starts[k + 1]]; G = cols.shape[-1] - 1; grp = cols[..., :G]
            mx = grp.max(-1); R = np.where(mx > 0, grp.argmax(-1), 255).astype(np.uint8)
            tot = cols.sum(-1); P = q16(np.where(tot > 0, mx / np.maximum(tot, 1e-9), 0))
            rgba = np.stack([R, P, Bc, A], -1); rgba[~on] = 0
            n = save_webp(out / key / str(t) / f'{x}_{y}.webp', rgba, 'RGBA', lossless=True, quality=100, method=4)
            total += n
        return total

    st = build_pyramid(T, occ, leaf, reduce4, save, split=min(2, T), workers=min(workers, 8))
    for m in meta:
        d = out / m['key']; fs = [p for p in d.rglob('*.webp')]
        m['tiles'] = len(fs); m['far_bytes'] = int(sum(p.stat().st_size for p in fs))
        m['cells_bytes'] = int((out / f'{m["key"]}.blk.gzm').stat().st_size)
        m['bytes'] = m['far_bytes'] + m['cells_bytes'] + (int((out / 'collection.bin').stat().st_size + (out / 'collection.bin.gz').stat().st_size) if m['kind'] == 'collection' else 0)
        log(f'{b.dir.name}: set {m["key"]}: far {m["tiles"]} tiles {m["far_bytes"] / 2**20:.2f} MiB, cells {m["cells_bytes"] / 2**20:.2f} MiB')
    return meta
