"""Facets: per-picture values from a collection's metadata that the page can filter on (format in docs/hexmap-format.md,
"Facets"). Config, per map:

    [[facets]]
    key = "year"; label = "Year"; field = "y"; kind = "number"
    bins = "decades"          # or explicit edges [1800, 1850, 1900]; "decades": decades clipped to the range holding
                              # `coverage` (default 0.995) of the pictures with a value, open-ended first and last bins
    collections = ["bl"]      # optional: only these collections' pictures carry a value (default: every collection)

Per facet: baked/facets/<key>.bin (+ .gz): per cell in cells.bin order, n_bins + 1 u16 counts (the pictures of the
cell in each bin, then the pictures with no value), saturating at 65535; manifest.baked.facets[key] describes it.
Values are parsed with `parse_number` (years: "1875", 1875, "[1871]", "c. 1880", "1850-1860" -> 1850; "n.d.",
"Unknown", "18--" -> none). When the raw values are not all clean numbers, set `clean_field = "<name>"`: the info
step then writes the parsed value into that record field of every picture that has one (`clean_records`), and the
manifest's `value_field` tells the page which field to read (the raw `field` otherwise).
"""
from __future__ import annotations

import gzip
import json
import math
import re
from pathlib import Path

import numpy as np

from .hexlib import log
from .writer import MEM, Members

YEAR = re.compile(r'(?<!\d)(\d{4})(?!\d)')


def parse_number(v, lo=1000, hi=2099):
    """A clean year from a metadata value: an int/float as is (if in [lo, hi]); a string's first 4-digit number in
    [lo, hi] (so a range gives its first year and brackets or "c." are ignored); anything else (None, "n.d.",
    "Unknown", "18--") gives None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v) if v == v and lo <= v <= hi else None
    for m in YEAR.finditer(str(v)):
        y = int(m.group(1))
        if lo <= y <= hi:
            return y
    return None


def edges_for(spec, vals):
    b = spec.get('bins', 'decades')
    if isinstance(b, list):
        return [float(x) for x in b]
    assert b == 'decades', f'facet {spec["key"]}: bins must be a list of edges or "decades"'
    cov = float(spec.get('coverage', 0.995)); t = (1 - cov) / 2
    q0, q1 = np.quantile(vals, [t, 1 - t]); lo = int(math.floor(q0 / 10) * 10); hi = int(math.floor(q1 / 10) * 10 + 10)
    return [float(x) for x in range(lo, hi + 1, 10)]


def bin_labels(E, integer=True):
    f = (lambda x: str(int(x))) if integer else (lambda x: f'{x:g}')
    out = [f'before {f(E[0])}']
    out += [f'{f(a)}s' if integer and b - a == 10 and a % 10 == 0 else f'{f(a)}-{f(b - 1) if integer else f(b)}' for a, b in zip(E[:-1], E[1:])]
    return out + [f'{f(E[-1])} and later']


def clean_specs(cfg):
    """(collections or None, raw field, clean field) for each facet that asks for a clean record field."""
    return [(set(f['collections']) if f.get('collections') else None, f['field'], f['clean_field'])
            for f in cfg.raw.get('facets') or [] if f.get('clean_field')]


def clean_records(recs: list, field: str, clean_field: str) -> list:
    """Record bytes with the parsed value of `field` added as `clean_field` (records without one unchanged)."""
    out = []
    for b in recs:
        d = json.loads(b) if b else {}
        y = parse_number(d.get(field))
        if y is not None:
            d[clean_field] = y; b = json.dumps(d, ensure_ascii=False, separators=(',', ':')).encode()
        out.append(b)
    return out


def _category(spec, bdir, colls, records, n_mem, coll, loc, cell_of, nc):
    """A label per picture (record field `field`): per cell the pictures with each value, most common values first."""
    key = spec['key']; field = spec['field']; want = set(spec.get('collections') or [c.key for c in colls]); code = np.full(n_mem, -1, np.int32); names: dict = {}
    for ci, c in enumerate(colls):
        m = np.flatnonzero(coll == ci)
        if c.key not in want or records[ci] is None or not len(m):
            continue
        rows = np.unique(loc[m]); v = np.full(int(rows.max()) + 1, -1, np.int32)
        for a in range(0, len(rows), 1 << 18):
            part = rows[a:a + (1 << 18)]
            for r, b in zip(part.tolist(), records[ci].get(part)):
                x = json.loads(b).get(field)
                if x not in (None, ''):
                    v[r] = names.setdefault(str(x), len(names))
        code[m] = v[loc[m]]
        del v, rows
    cnt_v = np.bincount(code[code >= 0], minlength=len(names)); order = np.argsort(-cnt_v, kind='stable'); mx = int(spec.get('max_values', 64)); labels = list(names)
    remap = np.empty(len(names) + 1, np.uint16); vals = [labels[i] for i in order[:mx]]; remap[order[:mx]] = np.arange(len(vals), dtype=np.uint16)
    if len(order) > mx:
        remap[order[mx:]] = len(vals); vals.append('Other')
    nv = len(vals); remap[-1] = nv; b = remap[code]; del code                         # code -1 -> the no-value column
    _BINS[key] = (b.astype(np.uint8 if nv + 1 <= 256 else np.uint16, copy=False), nv + 1)
    cnt = np.zeros((nc, nv + 1), np.int64)
    for a in range(0, n_mem, 1 << 22):
        np.add.at(cnt, (cell_of[a:a + (1 << 22)], b[a:a + (1 << 22)]), 1)
    tbl = np.minimum(cnt, 65535).astype('<u2'); rel = f'baked/facets/{key}.bin'
    (bdir / rel).write_bytes(tbl.tobytes()); (bdir / (rel + '.gz')).write_bytes(gzip.compress(tbl.tobytes(), 6, mtime=0)); tot = cnt.sum(0)
    log(f'facet {key}: {nv} values, {int(tot[nv]):,} of {int(tot.sum()):,} pictures without a value')
    return dict(label=spec.get('label', key), kind='category', field=field, value_field=field, values=vals, collections=sorted(want), file=rel, dtype='<u2',
                layout=f'cells x {nv + 1}: the pictures with each value (in `values` order), then the pictures with none; counts saturate at 65535',
                totals=[int(x) for x in tot[:nv]], no_value=int(tot[nv]), pictures=int(tot.sum()), saturated_cells=int((cnt > 65535).any(1).sum()))


_BINS: dict = {}          # facet key -> (column of every member, columns) while write_facets runs
JOINT_LEVEL = 2           # the far table groups cells by level-2 coarse hexagon (hexlib.coarse: about 16 cells)


def _pairs(group, code, n_groups):
    """Distinct (group, code) with counts, sorted by group then code: (per-group pair count, codes, counts)."""
    radix = int(code.max()) + 1; u, cnt = np.unique(group.astype(np.int64) * radix + code, return_counts=True)
    return np.bincount(u // radix, minlength=n_groups), (u % radix), cnt


def write_joint(bdir: Path, keys, cell_of, nc):
    """The facets together, exactly (format: docs/hexmap-format.md, "Facets together"). A picture's code is its
    column in every facet, mixed radix in `keys` order (first key least significant). Two files:
    joint.blk.gzm: one gzip member per block of blocks.json: u16 pairs per cell (the block's cells.blk order), then
    (u16 code, u16 count) pairs; joint.far.bin(.gz): the same counts summed over level-2 coarse hexagons, for the far view."""
    from . import hexlib as H
    from .bake import gz_members
    radix = [int(_BINS[k][1]) for k in keys]; code = np.zeros(len(cell_of), np.uint16); mul = 1
    for k, r in zip(keys, radix):
        assert mul * r <= 65536, f'facets together: {mul * r} combinations do not fit 16 bits; set facets_joint = false'
        code += _BINS[k][0].astype(np.uint16) * np.uint16(mul); mul *= r
    _BINS.clear()
    npair, pc, pn = _pairs(cell_of, code, nc); start = np.r_[0, np.cumsum(npair)]; out = bdir / 'baked' / 'facets'
    blocks = json.loads((bdir / 'baked' / 'blocks.json').read_text())['blocks']; idx = np.frombuffer((bdir / 'baked' / 'cells.blk.idx').read_bytes(), '<u4'); parts = []
    pair = np.empty(len(pc), np.dtype([('code', '<u2'), ('n', '<u2')])); pair['code'] = pc; pair['n'] = np.minimum(pn, 65535)
    for b in blocks:
        ids = idx[b['idx'][0] // 4:(b['idx'][0] + b['idx'][1]) // 4].astype(np.int64)
        sel = np.concatenate([np.arange(start[i], start[i + 1]) for i in ids]) if len(ids) else np.zeros(0, np.int64)
        parts.append(np.minimum(npair[ids], 65535).astype('<u2').tobytes() + pair[sel].tobytes())
    blob, ranges = gz_members(parts); (out / 'joint.blk.gzm').write_bytes(blob)
    c = np.fromfile(bdir / 'cells.bin', np.dtype([('q', '<i2'), ('r', '<i2'), ('rest', 'V16')])); Q, R = H.coarse(c['q'], c['r'], JOINT_LEVEL)
    gk = (R + 32768) * 65536 + (Q + 32768); ug, ginv = np.unique(gk, return_inverse=True); ng = len(ug)
    gp, gc, gn = _pairs(ginv[cell_of], code, ng); tot = np.bincount(ginv[cell_of], minlength=ng)
    far = (np.array([ng, len(gc), JOINT_LEVEL, 0], '<u4').tobytes() + ((ug % 65536) - 32768).astype('<i2').tobytes() + ((ug // 65536) - 32768).astype('<i2').tobytes()
           + tot.astype('<u4').tobytes() + gp.astype('<u2').tobytes() + gc.astype('<u2').tobytes() + gn.astype('<u4').tobytes())
    (out / 'joint.far.bin').write_bytes(far); (out / 'joint.far.bin.gz').write_bytes(gzip.compress(far, 6, mtime=0))
    rec = dict(version='joint-1', keys=list(keys), radix=radix, code='sum over keys of column[key] * product of the radix of the keys before it; a facet\'s last column = no value',
               blocks=dict(file='baked/facets/joint.blk.gzm', ranges=ranges, member='u16 pairs per cell (cells.blk order), then per cell its pairs (u16 code, u16 count), codes ascending'),
               far=dict(file='baked/facets/joint.far.bin', level=JOINT_LEVEL, groups=int(ng), pairs=int(len(gc)),
                        layout='u32 groups, u32 pairs, u32 level, u32 0; i16 Q[groups]; i16 R[groups]; u32 total[groups]; u16 pairs_per_group[groups]; u16 code[pairs]; u32 count[pairs] '
                               '(a group = the cells whose level-`level` coarse hexagon is (Q, R); centre = 2^level * hexagon centre of (Q, R))'),
               bytes=dict(blocks=len(blob), far=len(far), far_gz=(out / 'joint.far.bin.gz').stat().st_size), cell_pairs=int(len(pc)))
    (out / 'joint.json').write_text(json.dumps(rec, separators=(',', ':'))); (out / 'joint.json.gz').write_bytes(gzip.compress((out / 'joint.json').read_bytes(), 6, mtime=0))
    log(f"facets together: {len(pc):,} cell pairs in {len(blob) / 2 ** 20:.1f} MiB by block; far table {ng:,} groups, {len(gc):,} pairs, {rec['bytes']['far_gz'] / 2 ** 20:.2f} MiB gz")
    return {k: v for k, v in rec.items() if k != 'blocks'} | {'index': 'baked/facets/joint.json', 'blocks_file': 'baked/facets/joint.blk.gzm'}


def write_facets(cfg, bdir: Path, man: dict, colls, records, local_of_ref):
    """colls: the target's collections in store-id order; records: per collection a Records or None;
    local_of_ref(refs, coll) -> collection row of each member."""
    specs = cfg.raw.get('facets') or []
    out = bdir / 'baked' / 'facets'; facets = {}
    if not specs:
        man['baked'].pop('facets', None); return facets
    out.mkdir(parents=True, exist_ok=True)
    M = Members(bdir, man); mem = M.all(); nc = len(M.idx) - 1; n_mem = len(mem)
    cell_of = np.repeat(np.arange(nc, dtype=np.int32), np.diff(M.idx) // MEM.itemsize)
    coll = np.array(mem['coll'], dtype=np.uint8, copy=True); loc = local_of_ref(mem['ref'], coll); del mem
    for spec in specs:
        key = spec['key']; field = spec['field']; kind = spec.get('kind', 'number'); assert kind in ('number', 'category'), f'facet {key}: kind {kind!r}'
        if kind == 'category':
            facets[key] = _category(spec, bdir, colls, records, n_mem, coll, loc, cell_of, nc); continue
        want = set(spec.get('collections') or [c.key for c in colls])
        val = np.full(n_mem, np.nan, dtype=np.float32); clean_raw = True; per_coll = {}
        for ci, c in enumerate(colls):
            m = np.flatnonzero(coll == ci)
            if c.key not in want or records[ci] is None or not len(m):
                continue
            rows = np.unique(loc[m]); v = np.full(int(rows.max()) + 1, np.nan, dtype=np.float32); n_raw = 0; n_clean = 0
            for a in range(0, len(rows), 1 << 18):
                part = rows[a:a + (1 << 18)]
                for r, b in zip(part.tolist(), records[ci].get(part)):
                    raw = json.loads(b).get(field); y = parse_number(raw)
                    n_raw += raw is not None
                    if y is not None:
                        v[r] = y; n_clean += 1
                        clean_raw &= isinstance(raw, int) and raw == y
            val[m] = v[loc[m]]; per_coll[c.key] = dict(pictures=int(len(m)), raw_values=int(n_raw), parsed=int(n_clean))
            del v, rows
        has = ~np.isnan(val); E = edges_for(spec, val[has]); nb = len(E) + 1
        E_arr = np.array(E, dtype=np.float32)
        b_dt = np.uint8 if nb + 1 <= 256 else np.uint16
        b = np.full(n_mem, nb, dtype=b_dt)
        for a in range(0, n_mem, 1 << 22):
            e = min(n_mem, a + (1 << 22)); hs = has[a:e]
            if hs.any():
                b[a:e][hs] = np.searchsorted(E_arr, val[a:e][hs], side='right').astype(b_dt)
        del val, has
        _BINS[key] = (b, nb + 1)
        cnt = np.zeros((nc, nb + 1), np.int64)
        for a in range(0, n_mem, 1 << 22):
            np.add.at(cnt, (cell_of[a:a + (1 << 22)], b[a:a + (1 << 22)]), 1)
        tbl = np.minimum(cnt, 65535).astype('<u2'); rel = f'baked/facets/{key}.bin'
        (bdir / rel).write_bytes(tbl.tobytes()); (bdir / (rel + '.gz')).write_bytes(gzip.compress(tbl.tobytes(), 6, mtime=0))
        tot = cnt.sum(0)
        vf = spec.get('clean_field') or field
        facets[key] = dict(label=spec.get('label', key), kind='number', field=field, value_field=vf,
                           parse='first 4-digit number in 1000..2099 (hexmap.facets.parse_number); none otherwise',
                           edges=E, bins=bin_labels(E), open_ended=True,
                           rule=spec.get('bins', 'decades') if not isinstance(spec.get('bins'), list) else 'explicit',
                           coverage=float(spec.get('coverage', 0.995)), collections=sorted(want),
                           file=rel, dtype='<u2', layout=f'cells x {nb + 1}: {nb} bins (bin i holds edges[i-1] <= v < edges[i]; '
                           'first and last open-ended), then the pictures with no value; counts saturate at 65535',
                           totals=[int(x) for x in tot[:nb]], no_value=int(tot[nb]), pictures=int(tot.sum()),
                           saturated_cells=int((cnt > 65535).any(1).sum()), per_collection=per_coll)
        log(f'facet {key}: {nb} bins {E[0]:g}..{E[-1]:g}, {int(tot[nb]):,} of {int(tot.sum()):,} pictures without a value; '
            f'raw values clean: {clean_raw}')
        assert clean_raw or spec.get('clean_field'), (f'facet {key}: some {field!r} values are not clean numbers; set '
                                                      f'clean_field = "{key}" and re-run the info step, which writes the parsed value there')
    man['baked']['facets'] = facets
    man['baked'].pop('facets_joint', None)
    if len(specs) > 1 and cfg.raw.get('facets_joint', True):
        man['baked']['facets_joint'] = write_joint(bdir, [s_['key'] for s_ in specs], cell_of, nc)
    _BINS.clear()
    return facets
