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


def _category(spec, bdir, colls, records, mem, coll, loc, cell_of, nc):
    """A label per picture (record field `field`): per cell the pictures with each value, most common values first."""
    key = spec['key']; field = spec['field']; want = set(spec.get('collections') or [c.key for c in colls]); code = np.full(len(mem), -1, np.int64); names: dict = {}
    for ci, c in enumerate(colls):
        m = np.flatnonzero(coll == ci)
        if c.key not in want or records[ci] is None or not len(m):
            continue
        rows = np.unique(loc[m]); v = np.full(int(rows.max()) + 1, -1, np.int64)
        for a in range(0, len(rows), 1 << 18):
            part = rows[a:a + (1 << 18)]
            for r, b in zip(part.tolist(), records[ci].get(part)):
                x = json.loads(b).get(field)
                if x not in (None, ''):
                    v[r] = names.setdefault(str(x), len(names))
        code[m] = v[loc[m]]
    cnt_v = np.bincount(code[code >= 0], minlength=len(names)); order = np.argsort(-cnt_v, kind='stable'); mx = int(spec.get('max_values', 64)); labels = list(names)
    remap = np.empty(len(names) + 1, np.int64); vals = [labels[i] for i in order[:mx]]; remap[order[:mx]] = np.arange(len(vals))
    if len(order) > mx:
        remap[order[mx:]] = len(vals); vals.append('Other')
    nv = len(vals); remap[-1] = nv; b = remap[code]                                   # code -1 -> the no-value column
    cnt = np.zeros((nc, nv + 1), np.int64); np.add.at(cnt, (cell_of, b), 1); tbl = np.minimum(cnt, 65535).astype('<u2'); rel = f'baked/facets/{key}.bin'
    (bdir / rel).write_bytes(tbl.tobytes()); (bdir / (rel + '.gz')).write_bytes(gzip.compress(tbl.tobytes(), 6, mtime=0)); tot = cnt.sum(0)
    log(f'facet {key}: {nv} values, {int(tot[nv]):,} of {int(tot.sum()):,} pictures without a value')
    return dict(label=spec.get('label', key), kind='category', field=field, value_field=field, values=vals, collections=sorted(want), file=rel, dtype='<u2',
                layout=f'cells x {nv + 1}: the pictures with each value (in `values` order), then the pictures with none; counts saturate at 65535',
                totals=[int(x) for x in tot[:nv]], no_value=int(tot[nv]), pictures=int(tot.sum()), saturated_cells=int((cnt > 65535).any(1).sum()))


def write_facets(cfg, bdir: Path, man: dict, colls, records, local_of_ref):
    """colls: the target's collections in store-id order; records: per collection a Records or None;
    local_of_ref(refs, coll) -> collection row of each member."""
    specs = cfg.raw.get('facets') or []
    out = bdir / 'baked' / 'facets'; facets = {}
    if not specs:
        man['baked'].pop('facets', None); return facets
    out.mkdir(parents=True, exist_ok=True)
    M = Members(bdir, man); mem = M.all(); nc = len(M.idx) - 1
    cell_of = np.repeat(np.arange(nc), np.diff(M.idx) // MEM.itemsize)
    coll = mem['coll'].astype(np.int64); loc = local_of_ref(mem['ref'], coll)
    for spec in specs:
        key = spec['key']; field = spec['field']; kind = spec.get('kind', 'number'); assert kind in ('number', 'category'), f'facet {key}: kind {kind!r}'
        if kind == 'category':
            facets[key] = _category(spec, bdir, colls, records, mem, coll, loc, cell_of, nc); continue
        want = set(spec.get('collections') or [c.key for c in colls])
        val = np.full(len(mem), np.nan); clean_raw = True; per_coll = {}
        for ci, c in enumerate(colls):
            m = np.flatnonzero(coll == ci)
            if c.key not in want or records[ci] is None or not len(m):
                continue
            rows = np.unique(loc[m]); v = np.full(int(rows.max()) + 1, np.nan); n_raw = 0; n_clean = 0
            for r, b in zip(rows.tolist(), records[ci].get(rows)):
                raw = json.loads(b).get(field); y = parse_number(raw)
                n_raw += raw is not None
                if y is not None:
                    v[r] = y; n_clean += 1
                    clean_raw &= isinstance(raw, int) and raw == y
            val[m] = v[loc[m]]; per_coll[c.key] = dict(pictures=int(len(m)), raw_values=int(n_raw), parsed=int(n_clean))
        has = ~np.isnan(val); E = edges_for(spec, val[has]); nb = len(E) + 1
        b = np.where(has, np.searchsorted(np.array(E), np.where(has, val, 0), side='right'), nb)   # bin, nb = no value
        cnt = np.zeros((nc, nb + 1), np.int64); np.add.at(cnt, (cell_of, b), 1)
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
    return facets
