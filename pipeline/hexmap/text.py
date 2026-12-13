"""Text maps (`[map] kind = "text"`): a collection of titled rows with no pictures.

What differs from a picture map (docs/hexmap-format.md, "Text maps"):
  cells      coloured by rows per cell (log scale, RAMP) instead of a thumbnail's mean colour; no stores, atlas, lods
  refs       a member's `ref` is its row number in the collection (one base collection)
  districts  a naming level between clusters and cells: each cell's node of the coarsest centroid level
  cell text  a short phrase per cell made from its rows' titles (title terms; optionally a text model)
  names      cluster and family names from a text model reading district names and sample titles

Steps: `celltext` (districts and cell text, before `names`), `names`, and `bake` adds `baked/text.json`,
`baked/districts.json`, `baked/celltext.gzm`.
"""
from __future__ import annotations

import gzip
import json
import math
import os
import re
import time
import zlib
from collections import Counter
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from . import hexlib as H
from .hexlib import log

VERSION = 'text-1'
S3 = math.sqrt(3.0)
# rows per cell -> colour: position = log(count) / log(count_p995), clipped to 0..1; linear RGB interpolation between stops
RAMPS = {
    # dark navy to pale yellow: the widest range, but type must switch between light and dark across it
    'sea': dict(stops=[(0.0, '#1b2440'), (0.25, '#28457a'), (0.5, '#2f7f9b'), (0.75, '#5cbf8f'), (1.0, '#f3e37c')]),
    # navy, violet, magenta, red: relative luminance rises from 0.012 to 0.15 only, so light type has a contrast of
    # at least 4.5:1 on every cell (`type: "light"`: the page writes all cell text in one colour)
    'ember': dict(stops=[(0.0, '#141a2e'), (0.25, '#2b3a80'), (0.5, '#7a3a98'), (0.75, '#a83a78'), (1.0, '#c04040')], type='light'),
}
RAMP = RAMPS['sea']['stops']          # the default (`[text] ramp = "<name>"` picks another)
Z_DISTRICT = math.log2(14 / S3)      # district names from hexagons 14 CSS px wide (where cluster names stop)
Z_CELL = math.log2(76 / S3)          # cell text from hexagons 76 CSS px wide
DISTRICT_FONT = dict(file='DejaVuSans-Bold.ttf', px=11, line=13, pad=4, css='600 11px system-ui, sans-serif; line-height 13px')
MARGIN = 4.0
HASH_BITS = 25

STOP = set('''a an and the of in on with for to by at from or as is are its it this that their his her was were be been being have has had
not but into than then there these those which who whom whose what when where why how can could may might shall should will would do does
did done using used use based via between among within without during after before under over about against through toward towards
study studies analysis approach case new some any all each both more most other such no nor only own same so too very we our you your
i ii iii iv v vi vii viii ix x vs et al de la le les des du un une et en dans pour par sur au aux el los las del y con por para una
uno o e do da dos das em no na nos nas um uma com der die das und im von zu den dem ein eine für mit auf bei nach aus zur zum als
di il lo gli nel nella per che non si su al alla dan yang untuk pada dengan dari terhadap dalam di ke sebagai
introduction review reviews editorial preface foreword note notes chapter book vol volume part abstract abstracts index comment comments reply
erratum correction corrigendum proceedings conference journal report paper papers article articles issue contents untitled appendix'''.split())
_TOK = re.compile(r"[^\W\d_][\w'’\-]*", re.U)


def is_text(cfg) -> bool:
    return cfg.map.get('kind') == 'text'


def ramp_rgb(t, stops=None):
    """(n,) positions 0..1 -> (n, 3) uint8 along the stops (default RAMP)."""
    RAMP = stops or globals()['RAMP']
    t = np.clip(np.asarray(t, np.float64), 0, 1); xs = np.array([s for s, _ in RAMP]); cols = np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for _, c in RAMP], np.float64)
    return np.stack([np.interp(t, xs, cols[:, j]) for j in range(3)], -1).round().astype(np.uint8)


def density(counts, name=None):
    """Colour position of every cell and the scale's record for the manifest. The scale runs (in log) from the count
    2% of cells stay under (`count_lo`, at least 1) to the count 99.5% stay under, so it spreads over the counts the map
    actually has: a map whose cells mostly hold about 100 rows would otherwise sit in the top quarter of the scale."""
    c = np.asarray(counts, np.float64); name = name or 'sea'; lo = float(max(np.percentile(c, 2), 1.0)); p995 = float(max(np.percentile(c, 99.5), lo * 2, 2.0))
    t = (np.log(np.maximum(c, 1)) - math.log(lo)) / (math.log(p995) - math.log(lo))
    return np.clip(t, 0, 1), dict(scale='log', of='rows per cell', count_lo=lo, count_p995=p995, count_max=int(c.max()), count_median=float(np.median(c)),
                                  position='(log(count) - log(count_lo)) / (log(count_p995) - log(count_lo)), clipped to 0..1', name=name,
                                  stops=[[s, col] for s, col in RAMPS[name]['stops']], **({'type': RAMPS[name]['type']} if RAMPS[name].get('type') else {}))


class Titles:
    """Titles of a collection's rows: `text = {titles = "<utf-8 bytes>", offsets = "<u64, rows + 1>"}`."""

    def __init__(self, spec):
        self.buf = np.memmap(spec['titles'], np.uint8, 'r'); self.off = np.fromfile(spec['offsets'], '<u8').astype(np.int64)

    def __len__(self):
        return len(self.off) - 1

    def get(self, i):
        return bytes(self.buf[self.off[i]:self.off[i + 1]]).decode('utf-8', 'replace')


def titles_of(cfg):
    spec = cfg.base().get('text')
    if not spec:
        raise ValueError('a text map needs `text = {titles = ..., offsets = ...}` on its base collection')
    return Titles(spec)


# ------------------------------------------------------------------ title terms
def stem(w):
    """Plural and possessive endings off, so "hotel" and "hotels" are one term (the key only; the surface is kept)."""
    if w.endswith("'s"):
        w = w[:-2]
    if len(w) > 4 and w.endswith('ies'):
        return w[:-3] + 'y'
    if len(w) > 4 and w.endswith(('sses', 'shes', 'ches', 'xes')):
        return w[:-2]
    if len(w) > 3 and w.endswith('s') and not w.endswith(('ss', 'us', 'is')):
        return w[:-1]
    return w


def terms_of(title):
    """One title -> {term key: surface}: single words and pairs of adjacent words, stop words never inside a term."""
    upper = title.isupper()
    out = {}; prev = None
    for w in _TOK.findall(title):
        low = w.lower().replace('’', "'")
        if low in STOP or len(low) < 3:
            prev = None; continue
        k = stem(low); s = low if upper else w                # the title's own casing (names, acronyms) unless it shouts
        out.setdefault(k, s)
        if prev is not None:
            out.setdefault(prev[0] + ' ' + k, prev[1] + ' ' + s)
        prev = (k, s)
    return out


def _h(term):
    return zlib.crc32(term.encode()) & ((1 << HASH_BITS) - 1)


_G: dict = {}


def _df_job(job):
    a, b, path = job; T = _G['T']; df = np.zeros(1 << HASH_BITS, np.uint32); n = 0
    for i in range(a, b):
        ks = terms_of(T.get(i))
        if ks:
            np.add.at(df, np.fromiter((_h(k) for k in ks), np.int64, len(ks)), 1); n += 1
    np.save(path, df); return n


def clip_title(t, limit=44):
    t = ' '.join(t.split())
    if t.isupper() and len(t) > 8:
        t = t.capitalize()
    if len(t) <= limit:
        return t
    cut = t[:limit].rsplit(' ', 1)[0]
    return (cut if len(cut) > limit // 2 else t[:limit]).rstrip(' ,;:-') + '…'


def cell_label(titles, idf, limit=34):
    """A phrase for a set of titles: terms shared by several titles, weighted by rarity; overlapping pairs joined
    ("magnetic resonance" + "resonance imaging"); up to two phrases. One or no shared term: the first title, cut."""
    n = len(titles); tf = Counter(); surf = {}
    for t in titles:
        ks = terms_of(t)
        tf.update(ks.keys())
        for k, s in ks.items():
            surf.setdefault(k, s)
    need = 2 if n < 12 else max(2, int(math.ceil(0.12 * n)))
    cand = []
    for k, c in tf.items():
        if c < need:
            continue
        w = idf[_h(k)]
        if w <= 0:
            continue
        cand.append(((c / n) ** 1.5 * min(float(w), 7.0) * (1.3 if ' ' in k else 1.0), k))      # coverage first; rarity counts up to a point
    if not cand:
        return clip_title(titles[0], 90) if titles else '', []      # nothing shared: the first title; the page cuts it to fit
    cand.sort(reverse=True); top = [k for _, k in cand[:12]]; sc = dict((k, s) for s, k in cand)
    best = top[0]; words = best.split()
    for _ in range(2):                                     # join a pair that continues the phrase on either side
        for k in top[1:6]:
            kw = k.split()
            if len(kw) == 2 and sc[k] >= 0.5 * sc[best]:
                if kw[0] == words[-1] and kw[1] not in words:
                    words = words + [kw[1]]
                elif kw[1] == words[0] and kw[0] not in words:
                    words = [kw[0]] + words
    used = set(words); phrase = ' '.join(surf.get(w, w) for w in words); out = [phrase]
    for k in top[1:]:
        kw = k.split()
        if used & set(kw) or sc[k] < 0.45 * sc[best]:
            continue
        p2 = ' '.join(surf.get(w, w) for w in kw)
        if len(phrase) + len(p2) + 3 <= limit:
            out.append(p2)
        break
    label = ' · '.join(out)
    return label[:1].upper() + label[1:], top[:6]


def _label_job(job):
    a, b = job; T = _G['T']; order = _G['order']; starts = _G['starts']; idf = _G['idf']; out = []; terms = []
    for c in range(a, b):
        rows = order[starts[c]:starts[c + 1]]
        if len(rows) > 300:
            rows = rows[np.linspace(0, len(rows) - 1, 300).astype(np.int64)]
        lab, top = cell_label([T.get(int(i)) for i in rows], idf); out.append(lab.replace('\n', ' ')); terms.append(top[:3])
    return a, out, terms


# ------------------------------------------------------------------ districts
def cent_district(m: Path):
    """District of every finest centroid: its nearest parent, level by level, up to the coarsest level."""
    z = np.load(m / 'parents.npz'); keys = sorted(z.files, key=lambda k: -int(k[1:])); d = None
    for k in keys:
        p = z[k][:, 0].astype(np.int64); d = p if d is None else p[d]
    return d


def wrap(name, width=15, max_lines=3):
    words = name.split(); lines = []; cur = ''
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur); cur = w
        else:
            cur = (cur + ' ' + w).strip()
    lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + [' '.join(lines[max_lines - 1:])]
    return lines


def _sample_cell_rows(row_cell: np.ndarray, nc: int, k_max: int = 64, row_mask: np.ndarray | None = None, row_offset: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Memory-safe O(N) reservoir/strided sampler of up to k_max rows per cell + exact counts per cell.
    Avoids O(N) int64 argsort at 1B+ rows (~500 MB RAM for 2.1M cells × 64!)."""
    n = len(row_cell)
    counts = np.zeros(nc, dtype=np.int64)
    CHUNK = 1 << 24
    for a in range(0, n, CHUNK):
        b = min(n, a + CHUNK)
        rc = np.asarray(row_cell[a:b], dtype=np.int64)
        if row_mask is not None:
            rc = rc[row_mask[a:b]]
        if len(rc):
            counts += np.bincount(rc, minlength=nc)
    # Deterministic strided take: pick row when seen_in_cell % stride == 0
    strides = np.maximum(counts // k_max, 1)
    seen = np.zeros(nc, dtype=np.int64)
    taken = np.zeros(nc, dtype=np.int32)
    cap = np.minimum(counts, k_max).astype(np.int64)
    starts = np.zeros(nc + 1, dtype=np.int64); np.cumsum(cap, out=starts[1:])
    order = np.empty(int(starts[-1]), dtype=np.int64)
    for a in range(0, n, CHUNK):
        b = min(n, a + CHUNK)
        rc = np.asarray(row_cell[a:b], dtype=np.int32)
        if row_mask is not None:
            loc_idx = np.flatnonzero(row_mask[a:b])
            rc = rc[loc_idx]
            g_rows = loc_idx + a + row_offset
        else:
            g_rows = np.arange(a, b, dtype=np.int64) + row_offset
        if not len(rc):
            continue
        # Only process rows belonging to cells that still need samples
        need = taken[rc] < cap[rc]
        if not need.any():
            continue
        rc_n = rc[need]; gr_n = g_rows[need]
        # Fast inner loop via per-chunk unique or python loop only on strided hits
        # Approximate strided subsample: randomly/deterministically thin dense cells first
        st_n = strides[rc_n]
        keep = (gr_n % st_n) == 0
        # Always allow cells with stride == 1 or underfilled
        if not keep.all():
            keep |= (st_n == 1)
        rc_k = rc_n[keep]; gr_k = gr_n[keep]
        for c_id, r_id in zip(rc_k.tolist(), gr_k.tolist()):
            t = int(taken[c_id])
            if t < int(cap[c_id]):
                order[int(starts[c_id]) + t] = r_id
                taken[c_id] = t + 1
    # Backfill any cell that got fewer than cap due to modular alignment
    short = np.flatnonzero(taken < np.minimum(counts, 8))
    if len(short):
        short_set = np.zeros(nc, dtype=bool); short_set[short] = True
        for a in range(0, n, CHUNK):
            b = min(n, a + CHUNK)
            rc = np.asarray(row_cell[a:b], dtype=np.int32)
            if row_mask is not None:
                loc_idx = np.flatnonzero(row_mask[a:b])
                rc = rc[loc_idx]; g_rows = loc_idx + a + row_offset
            else:
                g_rows = np.arange(a, b, dtype=np.int64) + row_offset
            m = short_set[rc]
            if not m.any():
                continue
            for c_id, r_id in zip(rc[m].tolist(), g_rows[m].tolist()):
                t = int(taken[c_id])
                if t < int(cap[c_id]):
                    order[int(starts[c_id]) + t] = r_id
                    taken[c_id] = t + 1
    # Compact starts/order to exact `taken`
    new_starts = np.zeros(nc + 1, dtype=np.int64); np.cumsum(taken, out=new_starts[1:])
    if int(new_starts[-1]) < len(order):
        compact = np.empty(int(new_starts[-1]), dtype=np.int64)
        for c_id in range(nc):
            t = int(taken[c_id])
            if t:
                compact[int(new_starts[c_id]):int(new_starts[c_id]) + t] = order[int(starts[c_id]):int(starts[c_id]) + t]
        order = compact; starts = new_starts
    return order, starts, counts


def step_celltext(cfg, target='base'):
    """Districts (id, name, cells) and one phrase per cell. Writes <work>/<target>/text/{celltext.txt, cell_district.i32.npy,
    districts.json, terms.json}. Supports multi-collection text updates (base cells keep base text & districts verbatim)."""
    from . import recipe as RC
    from .steps import assemble
    w = cfg.target_work(target) / 'text'; w.mkdir(parents=True, exist_ok=True)
    if (w / 'celltext.txt').exists() and (w / 'districts.json').exists():
        log('cell text exists'); return
    t0 = time.monotonic(); A = assemble(cfg, target); L = A['L']; nc = len(L['cq']); n = A['n']; P = max(1, cfg.threads)
    if target == 'update':
        # Preserve base celltext & districts verbatim; label ONLY new cells (nb..nc) from the added collection(s)!
        bw = cfg.target_work('base') / 'text'
        b_texts = (bw / 'celltext.txt').read_text().split('\n')
        b_terms = json.loads((bw / 'terms.json').read_text())
        b_cd = np.load(bw / 'cell_district.i32.npy').astype(np.int32)
        b_D = json.loads((bw / 'districts.json').read_text())
        nb = int(L['n_cells_base']); n_new = nc - nb
        assert len(b_texts) == nb == len(b_cd), (len(b_texts), nb, len(b_cd))
        # Read added collection titles (last collection in cs)
        c_add = A['cs'][-1]; T_add = Titles(c_add.get('text')); a0 = int(A['off'][-2]); n_add = int(A['counts'][-1])
        assert len(T_add) == n_add
        rc_add = A['row_cell'][a0:]
        new_mask = rc_add >= nb
        rc_new_local = np.where(new_mask, rc_add - nb, 0).astype(np.int32)
        ord_n, st_n, cnt_n = _sample_cell_rows(rc_new_local, n_new, k_max=64, row_mask=new_mask, row_offset=0)
        # Fast IDF on up to 5M sampled added titles
        stride_df = max(1, n_add // 5_000_000)
        df = np.zeros(1 << HASH_BITS, np.int64); nt = 0
        for i in range(0, n_add, stride_df):
            ks = terms_of(T_add.get(i))
            if ks:
                np.add.at(df, np.fromiter((_h(k) for k in ks), np.int64, len(ks)), 1); nt += 1
        idf = np.log(max(nt, 1) / np.maximum(df, 1)).astype(np.float32); idf[df < 2] = 0; idf[df > 0.02 * nt] = 0
        _G.update(T=T_add, order=ord_n, starts=st_n, idf=idf)
        new_texts = [''] * n_new; new_terms = [None] * n_new; cs_b = 2000
        with get_context('fork').Pool(P) as pool:
            for a, out_t, tm in pool.imap_unordered(_label_job, [(a, min(n_new, a + cs_b)) for a in range(0, n_new, cs_b)]):
                new_texts[a:a + len(out_t)] = out_t; new_terms[a:a + len(tm)] = tm
        _G.clear()
        texts = b_texts + new_texts; terms = b_terms + new_terms
        (w / 'celltext.txt').write_text('\n'.join(texts))
        # New districts = new clusters (display rooms) of the added cells
        nd_b = len(b_D); new_ccl = L['ccl'][nb:]
        u_cl, inv_cl = np.unique(new_ccl, return_inverse=True); nd_new = len(u_cl)
        cell_d = np.concatenate([b_cd, (inv_cl + nd_b).astype(np.int32)])
        xy_new = H.hex_center(L['cq'][nb:], L['cr'][nb:])
        dn = np.bincount(inv_cl, weights=cnt_n, minlength=nd_new).astype(np.int64); dcells = np.bincount(inv_cl, minlength=nd_new)
        cen = np.stack([np.bincount(inv_cl, weights=xy_new[:, j] * cnt_n, minlength=nd_new) for j in range(2)], 1) / np.maximum(dn, 1)[:, None]
        d2 = ((xy_new - cen[inv_cl]) ** 2).sum(1); o = np.lexsort((d2, inv_cl)); first = o[np.r_[True, inv_cl[o][1:] != inv_cl[o][:-1]]]
        oc = np.argsort(inv_cl, kind='stable'); st = np.searchsorted(inv_cl[oc], np.arange(nd_new + 1))
        recs = list(b_D)
        for d_loc in range(nd_new):
            tally = Counter()
            for c_loc in oc[st[d_loc]:st[d_loc + 1]]:
                if new_terms[c_loc]:
                    tally[new_terms[c_loc][0]] += int(cnt_n[c_loc])
            nm_d = tally.most_common(1)[0][0].title() if tally else f'Science District {d_loc + 1}'
            recs.append(dict(id=nd_b + d_loc, name=nm_d, how='terms' if tally else 'placeholder',
                             n=int(dn[d_loc]), n_cells=int(dcells[d_loc]), cell=int(nb + first[d_loc])))
        np.save(w / 'cell_district.i32.npy', cell_d.astype(np.int32))
        (w / 'districts.json').write_text(json.dumps(recs, ensure_ascii=False))
        (w / 'terms.json').write_text(json.dumps(terms, ensure_ascii=False))
        log(f'update cell text: {nb:,} base + {n_new:,} new cells, {nd_new:,} new districts, {time.monotonic() - t0:.0f}s')
        return

    T = titles_of(cfg); assert len(T) == n, (len(T), n)
    order, starts, counts = _sample_cell_rows(A['row_cell'], nc, k_max=64)
    # document frequency of title terms, hashed (cap at 10M stratified sample for 1B+ speed & identical IDF!)
    tmp = w / 'tmp'; tmp.mkdir(exist_ok=True)
    if n > 15_000_000:
        stride_df = max(1, n // 10_000_000)
        df = np.zeros(1 << HASH_BITS, np.int64); nt = 0
        for i in range(0, n, stride_df):
            ks = terms_of(T.get(i))
            if ks:
                np.add.at(df, np.fromiter((_h(k) for k in ks), np.int64, len(ks)), 1); nt += 1
    else:
        step = int(math.ceil(n / (P * 4)))
        jobs = [(a, min(n, a + step), str(tmp / f'df-{k}.npy')) for k, a in enumerate(range(0, n, step))]; _G.update(T=T)
        with get_context('fork').Pool(P) as pool:
            nt = sum(pool.imap_unordered(_df_job, jobs))
        df = np.zeros(1 << HASH_BITS, np.int64)
        for _, _, p in jobs:
            df += np.load(p); os.unlink(p)
    idf = np.log(max(nt, 1) / np.maximum(df, 1)).astype(np.float32); idf[df < 2] = 0; idf[df > 0.02 * nt] = 0      # one-off and everywhere terms carry nothing
    log(f'title terms: {nt:,} titles, {int((df > 0).sum()):,} term buckets, {time.monotonic() - t0:.0f}s')
    _G.update(T=T, order=order, starts=starts, idf=idf); texts = [''] * nc; terms = [None] * nc; cs = 2000
    with get_context('fork').Pool(P) as pool:
        for a, out, tm in pool.imap_unordered(_label_job, [(a, min(nc, a + cs)) for a in range(0, nc, cs)]):
            texts[a:a + len(out)] = out; terms[a:a + len(tm)] = tm
    _G.clear(); tmp.rmdir()
    (w / 'celltext.txt').write_text('\n'.join(texts)); log(f'cell text: {nc:,} cells, {time.monotonic() - t0:.0f}s')
    # districts
    m = cfg.work / 'map'; cd = cent_district(m); coc = L['cell_of_cent']; cent_of_cell = np.empty(nc, np.int64); live = np.flatnonzero(coc >= 0); cent_of_cell[coc[live]] = live
    raw = cd[cent_of_cell]; ids, cell_d = np.unique(raw, return_inverse=True); nd = len(ids); xy = H.hex_center(L['cq'], L['cr'])
    dn = np.bincount(cell_d, weights=counts, minlength=nd).astype(np.int64); dcells = np.bincount(cell_d, minlength=nd)
    cen = np.stack([np.bincount(cell_d, weights=xy[:, j] * counts, minlength=nd) for j in range(2)], 1) / np.maximum(dn, 1)[:, None]
    d2 = ((xy - cen[cell_d]) ** 2).sum(1); o = np.lexsort((d2, cell_d)); first = o[np.r_[True, cell_d[o][1:] != cell_d[o][:-1]]]     # the cell nearest the centre of mass
    names = [None] * nd; how = [None] * nd; share = [None] * nd; tx = cfg.sec('text'); src = tx.get('district_names') or {}
    if src.get('names') and src.get('rows'):
        # names of an earlier grouping of the same rows: a district takes the name of the group holding most of its rows
        g = np.load(src['rows'], mmap_mode='r'); assert len(g) == n; rd = cell_d[A['row_cell']]
        key = rd.astype(np.int64) * (int(g.max()) + 1) + np.asarray(g, np.int64); u, cnt = np.unique(key, return_counts=True); ud = u // (int(g.max()) + 1); ug = u % (int(g.max()) + 1)
        o2 = np.lexsort((-cnt, ud)); f2 = o2[np.r_[True, ud[o2][1:] != ud[o2][:-1]]]
        F = json.loads(Path(src['names']).read_text()); gname = {int(x['id']): x for x in F['groups']}
        for j in f2:
            d = int(ud[j]); s = float(cnt[j] / max(dn[d], 1)); x = gname.get(int(ug[j]))
            if x and x.get('name') and s >= float(src.get('min_share', 0.5)):
                names[d] = x['name']; how[d] = 'carry'; share[d] = round(s, 3)
    oc = np.argsort(cell_d, kind='stable'); st = np.searchsorted(cell_d[oc], np.arange(nd + 1))
    for d in range(nd):
        if names[d] is None:                                 # the commonest leading term of its cells, by rows
            tally = Counter()
            for c in oc[st[d]:st[d + 1]]:
                if terms[c]:
                    tally[terms[c][0]] += int(counts[c])
            names[d] = (tally.most_common(1)[0][0].title() if tally else f'District {d + 1}'); how[d] = 'terms' if tally else 'placeholder'
    np.save(w / 'cell_district.i32.npy', cell_d.astype(np.int32))
    recs = [dict(id=d, name=names[d], how=how[d], n=int(dn[d]), n_cells=int(dcells[d]), cell=int(first[d]), **({'share': share[d]} if share[d] is not None else {})) for d in range(nd)]
    (w / 'districts.json').write_text(json.dumps(recs, ensure_ascii=False))
    (w / 'terms.json').write_text(json.dumps(terms, ensure_ascii=False))
    log(f'districts: {nd:,} ({dict(Counter(how))}), {time.monotonic() - t0:.0f}s')


def load_text(cfg, target='base'):
    w = cfg.target_work(target) / 'text'
    over = w / 'celltext.api.json'; texts = (w / 'celltext.txt').read_text().split('\n')
    api = {int(k): v for k, v in json.loads(over.read_text()).items()} if over.exists() else {}
    return dict(texts=texts, api=api, cell_district=np.load(w / 'cell_district.i32.npy'), districts=json.loads((w / 'districts.json').read_text()))


# ------------------------------------------------------------------ names by a text model
CLUSTER_PROMPT = '''You are naming one region on a map of {subject}. Works that are about similar things sit together on the map.
This region holds {n:,} works. Its districts, largest first (works in brackets):
{districts}

Titles picked at random from the region:
{titles}

Name the region the way a map would: 1 to 3 words, at most 24 characters, title case, a plain noun phrase for the subject matter. No filler words ("studies", "research", "topics", "and more") unless the name needs them. Be as specific as the contents allow.
Reply with JSON only: {{"name": "...", "covers": "one short line on what is inside"}}'''

SIBLING_PROMPT = '''These are draft names of {n} neighbouring regions on a map of {subject}; together they form the area "{area}".
{rows}

Readers must be able to tell the regions apart by name alone. Keep a draft when it is distinct and specific; change it when it repeats another, is nearly the same as another, or is vaguer than its contents. Rules: 1 to 3 words, at most 24 characters, title case, plain noun phrases, every name different.
Reply with JSON only: a list [{{"id": <id>, "name": "..."}}, ...] with every id.'''

FAMILY_PROMPT = '''You are naming one large area on a map of {subject}. It holds {n:,} works in {k} regions. Its regions, largest first (works in brackets):
{members}

Name the area the way an atlas names a continent: 1 to 3 words, at most 26 characters, title case, the broad field these regions share.
Reply with JSON only: {{"name": "...", "covers": "one short line on what is inside"}}'''

FAMILY_SIBLINGS = '''These are draft names of the {n} large areas of a map of {subject}.
{rows}

Every area needs a different name that tells it apart from the others; keep good drafts, fix repeats and near-repeats by naming what is particular to each. Rules: 1 to 3 words, at most 26 characters, title case.
Reply with JSON only: a list [{{"id": <id>, "name": "..."}}, ...] with every id.'''

CELL_PROMPT = '''Each numbered group below is one small cell on a map of {subject}: a handful of works about nearly the same thing, inside the district "{district}". For each group write a short label for what its works share and what sets it apart from the other groups: 2 or 3 words, 24 characters at most, sentence case, specific terms, no full stop, no quotes, not the district's name again.
{groups}

Reply with one line per group and nothing else, in the form
<number>: <label>'''


def _cap(s):
    s = ' '.join(str(s).split()).strip('"\'. *'); return s[:1].upper() + s[1:]


def _api(cfg, w):
    from . import naming as NM
    nm = cfg.sec('naming'); a = dict(nm.get('api') or {})
    if not a.get('enabled') or not os.environ.get(a.get('key_env', 'OPENROUTER_KEY')):
        return None, NM
    a.setdefault('ledger', str(w / 'naming-ledger.jsonl')); a.setdefault('cap_usd', 0.0); return a, NM


def _ask(NM, a, kind, gid, prompt, check, max_tokens=600, tries=3):
    for _ in range(tries):
        try:
            r = NM.parse(NM.api_call(a, kind, gid, prompt, max_tokens=max_tokens))
        except (RuntimeError, OSError) as e:        # an API refusal, or the network
            if 'spending cap' in str(e):
                return None
            log(f'naming: {kind} {gid}: {str(e)[:160]}'); time.sleep(2); continue
        if r is not None and check(r):
            return r
    return None


def text_names(cfg, A, w: Path, target: str = 'base'):
    """names.json (the picture maps' shape) for clusters and families. Sources, in `[naming] order`: `file` (names saved
    by export-names), `api` (drafts from district names and titles, then one pass per family over sibling drafts),
    `districts` (the largest district's name), `placeholder`."""
    from concurrent.futures import ThreadPoolExecutor
    nm = cfg.sec('naming'); order = nm.get('order') or ['districts']; L = A['L']; K = A['K']; fam = L['fam']; nf = int(fam.max()) + 1
    TX = load_text(cfg, target); cd = TX['cell_district']; D = TX['districts']; ccl = L['ccl']; nc = len(ccl); subject = nm.get('subject') or cfg.base().name
    counts = np.zeros(nc, dtype=np.int64)
    for a in range(0, A['n'], 1 << 24):
        counts += np.bincount(A['row_cell'][a:min(A['n'], a + (1 << 24))], minlength=nc)
    n_cl = np.bincount(ccl, weights=counts, minlength=K).astype(np.int64)
    key = ccl.astype(np.int64) * len(D) + cd; u, inv = np.unique(key, return_inverse=True); wsum = np.bincount(inv, weights=counts)
    by_cl: dict = {}
    for kk, s in zip(u.tolist(), wsum.tolist()):
        by_cl.setdefault(kk // len(D), []).append((s, kk % len(D)))
    for k in by_cl:
        by_cl[k].sort(reverse=True)
    out = [None] * K; how = [None] * K; extra = [dict() for _ in range(K)]; fam_out = {}; fam_how = {}; covers = {}
    if target == 'update':
        bb = cfg.bundle_dir('base')
        bcl = json.loads((bb / 'clusters.json').read_text()); bfam = json.loads((bb / 'families.json').read_text())
        for c in bcl:
            cid = int(c['id'])
            if cid < K:
                out[cid] = c['name']; how[cid] = c.get('name_how', 'carry')
        for f in bfam:
            fid = int(f['id']); fam_out[fid] = f['name']; fam_how[fid] = 'carry'
    if 'file' in order and nm.get('names_file') and Path(nm['names_file']).exists():
        F = json.loads(Path(nm['names_file']).read_text())
        for c in F['clusters']:
            if int(c['id']) < K:
                out[int(c['id'])] = c['name']; how[int(c['id'])] = 'file'
        for f in F.get('families', []):
            fam_out[int(f['id'])] = f['name']; fam_how[int(f['id'])] = 'file'
    a, NM = _api(cfg, w)
    if 'api' in order and a:
        T = titles_of(cfg); oc = np.argsort(ccl[A['row_cell']], kind='stable'); st = np.searchsorted(ccl[A['row_cell']][oc], np.arange(K + 1))

        def draft(k):
            ds = '\n'.join(f"- {D[d]['name']} ({int(s):,})" for s, d in by_cl.get(k, [])[:24])
            rows = oc[st[k]:st[k + 1]]; rows = np.random.default_rng(k).choice(rows, min(14, len(rows)), replace=False)
            ts = '\n'.join('- ' + clip_title(T.get(int(i)), 110) for i in rows if T.get(int(i)))
            r = _ask(NM, a, 'cluster', k, CLUSTER_PROMPT.format(subject=subject, n=int(n_cl[k]), districts=ds, titles=ts), lambda r: isinstance(r, dict) and r.get('name'), max_tokens=200)
            if r:
                out[k] = _cap(r['name']); how[k] = 'api'; covers[k] = str(r.get('covers', ''))[:160]; extra[k].update(name_from=a['model'])
        with ThreadPoolExecutor(int(a.get('parallel', 8))) as ex:
            list(ex.map(draft, [k for k in range(K) if out[k] is None]))
        log(f"cluster drafts by api: {sum(h == 'api' for h in how)}/{K}; spent {NM.spent(Path(a['ledger'])):.4f} USD")
        (w / 'cluster-drafts.json').write_text(json.dumps(dict(names=out, covers={str(k): v for k, v in covers.items()}), ensure_ascii=False, indent=1))

        def famdraft(f):
            mem = sorted(np.flatnonzero(fam == f).tolist(), key=lambda k: -n_cl[k])
            members = '\n'.join(f'- {out[k]} ({int(n_cl[k]):,})' for k in mem[:60] if out[k])
            r = _ask(NM, a, 'family', f, FAMILY_PROMPT.format(subject=subject, n=int(n_cl[mem].sum()), k=len(mem), members=members), lambda r: isinstance(r, dict) and r.get('name'), max_tokens=200)
            if r:
                fam_out[f] = _cap(r['name']); fam_how[f] = 'api'; covers[('f', f)] = str(r.get('covers', ''))[:160]
        todo_f = [f for f in range(nf) if f not in fam_out]
        with ThreadPoolExecutor(int(a.get('parallel', 8))) as ex:
            list(ex.map(famdraft, todo_f))
        if todo_f:
            rows = '\n'.join(f"- id {f}: draft \"{fam_out[f]}\"; covers: {covers.get(('f', f), '')}; largest regions: " +
                             '; '.join(out[k] or '' for k in sorted(np.flatnonzero(fam == f).tolist(), key=lambda k: -n_cl[k])[:6]) for f in todo_f if f in fam_out)
            r = _ask(NM, a, 'family-siblings', -1, FAMILY_SIBLINGS.format(subject=subject, n=len(todo_f), rows=rows),
                     lambda r: isinstance(r, list) and {int(x['id']) for x in r if 'id' in x} >= set(f for f in todo_f if f in fam_out), max_tokens=4000)
            for x in r or []:
                if int(x['id']) in fam_out and x.get('name'):
                    fam_out[int(x['id'])] = _cap(x['name'])

        def siblings(f):
            mem = [k for k in np.flatnonzero(fam == f).tolist() if how[k] == 'api']
            if len(mem) < 2:
                return
            rows = '\n'.join(f"- id {k}: draft \"{out[k]}\" ({int(n_cl[k]):,} works); covers: {covers.get(k, '')}; districts: " + '; '.join(D[d]['name'] for _, d in by_cl.get(k, [])[:4]) for k in mem)
            r = _ask(NM, a, 'cluster-siblings', f, SIBLING_PROMPT.format(subject=subject, n=len(mem), area=fam_out.get(f, ''), rows=rows),
                     lambda r: isinstance(r, list) and {int(x['id']) for x in r if 'id' in x} >= set(mem), max_tokens=6000)
            for x in r or []:
                if int(x['id']) in mem and x.get('name'):
                    out[int(x['id'])] = _cap(x['name'])
        with ThreadPoolExecutor(int(a.get('parallel', 8))) as ex:
            list(ex.map(siblings, range(nf)))
        log(f"names by api: clusters {sum(h == 'api' for h in how)}, families {len(fam_out)}; spent {NM.spent(Path(a['ledger'])):.4f} USD (cap {a['cap_usd']})")
    for k in range(K):
        if out[k] is None and by_cl.get(k) and 'placeholder' != order[0]:
            out[k] = D[by_cl[k][0][1]]['name']; how[k] = 'districts'; extra[k]['name_weak'] = 1
        elif out[k] is None:
            out[k] = f'Region {k + 1}'; how[k] = 'placeholder'; extra[k]['name_weak'] = 1
    seen: dict = {}                                            # exact repeats across the map get a number, largest first
    rep = {x for x, c in Counter(out).items() if c > 1}
    for k in sorted(range(K), key=lambda j: -n_cl[j]):
        if out[k] in rep:
            seen[out[k]] = seen.get(out[k], 0) + 1
            if seen[out[k]] > 1:
                out[k] = f'{out[k]} {seen[out[k]]}'
    from .writer import family_word_names
    words = family_word_names(fam, out, n_cl, nf); fnames = [fam_out.get(f, words[f]) for f in range(nf)]
    rec = dict(clusters=out, how=how, extra=extra, families=fnames, family_how=[fam_how.get(f, 'words') for f in range(nf)],
               counts=dict(Counter(how)), family_counts=dict(Counter(fam_how.get(f, 'words') for f in range(nf))))
    (w / 'names.json').write_text(json.dumps(rec, indent=1, ensure_ascii=False)); log(f"names: {rec['counts']}, families {rec['family_counts']}")
    return rec


def step_cellnames(cfg, target='base'):
    """Cell labels from a text model, for the cells of the clusters listed in `[text] api_clusters` (ids) or the
    `api_cells` fullest cells; one call per district part (up to `api_batch` cells). Writes <work>/base/text/celltext.api.json;
    cells without a reply keep their title-term phrase. Spending stops at `[naming] api.cap_usd`."""
    from concurrent.futures import ThreadPoolExecutor
    from .steps import assemble
    w = cfg.target_work(target) / 'text'; tx = cfg.sec('text'); a, NM = _api(cfg, cfg.target_work(target))
    if not a:
        log('cell names: the naming api is not enabled or its key is not set'); return
    A = assemble(cfg, target); L = A['L']; nc = len(L['cq']); TXT = load_text(cfg); cd = TXT['cell_district']; D = TXT['districts']; T = titles_of(cfg)
    order = np.argsort(A['row_cell'], kind='stable'); starts = np.searchsorted(A['row_cell'][order], np.arange(nc + 1)); counts = np.diff(starts)
    done = dict(TXT['api']); pick = np.zeros(nc, bool)
    if tx.get('api_clusters'):
        pick |= np.isin(L['ccl'], np.array(tx['api_clusters'], np.int64))
    if tx.get('api_families'):
        pick |= np.isin(L['fam'][L['ccl']], np.array(tx['api_families'], np.int64))
    if tx.get('api_cells'):
        pick[np.argsort(-counts, kind='stable')[:int(tx['api_cells'])]] = True
    pick &= counts >= int(tx.get('api_min_rows', 3)); todo = np.flatnonzero(pick); todo = todo[[int(c) not in done for c in todo]]
    B = int(tx.get('api_batch', 24)); o = todo[np.argsort(cd[todo], kind='stable')]; jobs = []; i = 0
    while i < len(o):
        j = i
        while j < len(o) and j - i < B and cd[o[j]] == cd[o[i]]:
            j += 1
        jobs.append(o[i:j]); i = j
    subject = cfg.sec('naming').get('subject') or cfg.base().name; kt = int(tx.get('api_titles', 8)); lock = NM._lock; stop = [False]
    log(f'cell names: {len(todo):,} cells in {len(jobs):,} calls')

    def one(cells):
        if stop[0]:
            return
        groups = []
        for g, c in enumerate(cells.tolist(), 1):
            rows = order[starts[c]:starts[c + 1]]
            if len(rows) > kt:
                rows = rows[np.linspace(0, len(rows) - 1, kt).astype(np.int64)]
            groups.append(f'{g}. ' + ' | '.join(clip_title(T.get(int(r)), 90) for r in rows))
        prompt = CELL_PROMPT.format(subject=subject, district=D[int(cd[cells[0]])]['name'], groups='\n'.join(groups)); got = {}
        for _ in range(2):
            try:
                txt = NM.api_call(a, 'cells', int(cells[0]), prompt, max_tokens=14 * len(cells) + 60)
            except (RuntimeError, OSError) as e:        # an API refusal, or the network
                if 'spending cap' in str(e):
                    stop[0] = True; return
                log(f'cell names: {str(e)[:160]}'); time.sleep(2); continue
            for m in re.finditer(r'^\s*(\d+)\s*[:.)]\s*(.+?)\s*$', txt, re.M):
                g = int(m.group(1)) - 1; lab = _cap(m.group(2))
                if 0 <= g < len(cells) and 2 < len(lab) <= 48:
                    got[int(cells[g])] = lab
            if len(got) >= 0.8 * len(cells):
                break
        with lock:
            done.update(got)
    t0 = time.monotonic()
    with ThreadPoolExecutor(int(a.get('parallel', 8))) as ex:
        for k, _ in enumerate(ex.map(one, jobs)):
            if k % 500 == 0:
                with lock:
                    (w / 'celltext.api.json').write_text(json.dumps(done, ensure_ascii=False))
                log(f'cell names: {k}/{len(jobs)} calls, {len(done):,} cells, {NM.spent(Path(a["ledger"])):.3f} USD, {time.monotonic() - t0:.0f}s')
    (w / 'celltext.api.json').write_text(json.dumps(done, ensure_ascii=False))
    log(f"cell names: {len(done):,} cells named by {a['model']}; spent {NM.spent(Path(a['ledger'])):.4f} USD (cap {a['cap_usd']})")


# ------------------------------------------------------------------ baked text files
def _measure(lines):
    from PIL import ImageFont
    from .bake import FONT_DIR
    f = DISTRICT_FONT; font = ImageFont.truetype(str(FONT_DIR / f['file']), f['px'])
    return max(font.getlength(x) for x in lines) + 2 * f['pad'], f['line'] * len(lines) + f['pad']


def place_districts(D, xy_cell):
    """District names sit on the district's cell nearest its centre of mass, from Z_DISTRICT until cell text starts
    (Z_CELL); thinned name against name, most rows first: a name that would overlap one already placed starts at the
    zoom where they separate (null when that is at or after Z_CELL)."""
    from scipy.spatial import cKDTree
    n = len(D); lines = [wrap(d['name']) for d in D]; box = np.array([_measure(l) for l in lines]); A = xy_cell[[d['cell'] for d in D]]
    order = sorted(range(n), key=lambda i: -D[i]['n']); zmin = np.full(n, np.nan); placed = np.zeros(n, bool); tree = cKDTree(A)
    R = (float(box[:, 0].max()) + MARGIN) / 2 ** Z_DISTRICT
    for i in order:
        nb = np.array([j for j in tree.query_ball_point(A[i], R) if placed[j]], np.int64); z = Z_DISTRICT
        if len(nb):
            dx = np.abs(A[nb, 0] - A[i, 0]); dy = np.abs(A[nb, 1] - A[i, 1]); sx = (box[i, 0] + box[nb, 0]) / 2 + MARGIN; sy = (box[i, 1] + box[nb, 1]) / 2 + MARGIN
            with np.errstate(divide='ignore'):
                zs = np.log2(np.minimum(np.where(dx > 0, sx / np.maximum(dx, 1e-12), 1e18), np.where(dy > 0, sy / np.maximum(dy, 1e-12), 1e18)))
            zs = np.where(np.isnan(zmin[nb]), -np.inf, zs)                  # a neighbour that never shows blocks nothing
            z = max(z, float(zs.max()))
        placed[i] = True; zmin[i] = z if z < Z_CELL - 0.25 else np.nan
    out = []
    for i, d in enumerate(D):
        out.append(dict(id=d['id'], name=d['name'], text=lines[i], anchor=[round(float(A[i, 0]), 3), round(float(A[i, 1]), 3)], box=[round(float(box[i, 0]), 1), round(float(box[i, 1]), 1)],
                        n=d['n'], n_cells=d['n_cells'], z_min=None if np.isnan(zmin[i]) else round(float(zmin[i]), 3)))
    shown = int((~np.isnan(zmin)).sum()); return out, dict(districts=n, shown=shown, at_start=int((zmin <= Z_DISTRICT + 1e-9).sum()))


def bake_text(cfg, bdir: Path, target='base'):
    """baked/districts.json, baked/celltext.gzm (one gzip member per block of baked/blocks.json: UTF-8 JSON
    {"t": [text per cell], "d": [district id per cell], "m": [1 where a text model wrote it]} in the block's cell order),
    baked/text.json and manifest.baked.text."""
    from .bake import gz_members, index_bundle, wgz
    t0 = time.monotonic(); man = json.loads((bdir / 'manifest.json').read_text()); out = bdir / 'baked'; TX = load_text(cfg, target)
    c = np.fromfile(bdir / 'cells.bin', np.dtype([('q', '<i2'), ('r', '<i2'), ('rest', 'V16')])); nc = len(c); assert nc == len(TX['texts']) == len(TX['cell_district']), (nc, len(TX['texts']))
    xy = H.hex_center(c['q'], c['r']); labs, stats = place_districts(TX['districts'], xy)
    wgz(out / 'districts.json', json.dumps(dict(version=VERSION, z=[round(Z_DISTRICT, 4), round(Z_CELL, 4)], font=DISTRICT_FONT, margin_px=MARGIN, stats=stats, districts=labs),
                                           ensure_ascii=False, separators=(',', ':')).encode())
    blocks = json.loads((out / 'blocks.json').read_text())['blocks']; idx = np.frombuffer((out / 'cells.blk.idx').read_bytes(), '<u4'); parts = []
    texts = TX['texts']; api = TX['api']; cd = TX['cell_district']
    for b in blocks:
        ids = idx[b['idx'][0] // 4:(b['idx'][0] + b['idx'][1]) // 4].tolist()
        parts.append(json.dumps(dict(t=[api.get(i, texts[i]) for i in ids], d=[int(cd[i]) for i in ids], m=[1 if i in api else 0 for i in ids]), ensure_ascii=False, separators=(',', ':')).encode())
    blob, ranges = gz_members(parts); (out / 'celltext.gzm').write_bytes(blob)
    rec = dict(version=VERSION, districts='baked/districts.json', z_district=round(Z_DISTRICT, 4), z_cell=round(Z_CELL, 4),
               celltext=dict(file='baked/celltext.gzm', blocks=ranges, member='gzip of UTF-8 JSON {t: [text], d: [district id], m: [1 = written by a text model]}, one entry per cell in the '
                             'order of the block\'s records in cells.blk.bin'),
               cells_by_model=len(api), district_stats=stats, bytes=int(len(blob) + (out / 'districts.json').stat().st_size), seconds=round(time.monotonic() - t0, 1))
    wgz(out / 'text.json', json.dumps(rec, separators=(',', ':')).encode())
    man = json.loads((bdir / 'manifest.json').read_text()); man['baked']['text'] = {k: v for k, v in rec.items() if k != 'celltext'} | {'index': 'baked/text.json'}
    (bdir / 'manifest.json').write_text(json.dumps(man, indent=1)); index_bundle(bdir)
    log(f"text baked: {stats}, cell text {len(blob) / 2 ** 20:.1f} MiB in {len(blocks)} blocks, {time.monotonic() - t0:.0f}s")


# ------------------------------------------------------------------ another colour scale for a built bundle
def recolour(cfg, bdir: Path):
    """Rewrites only the cell colours of a built text bundle from `[text] ramp`: cells.bin, the baked cells by block,
    the far pyramid and manifest.text.ramp. Geometry, names, records and filters are untouched."""
    from .bake import REC, far_pyramid, frame_H, gz_members, index_bundle, wgz
    name = cfg.sec('text').get('ramp') or 'sea'; man = json.loads((bdir / 'manifest.json').read_text()); out = bdir / 'baked'; t0 = time.monotonic()
    c = np.fromfile(bdir / 'cells.bin', REC); pos, ramp = density(c['count'], name); rgb = ramp_rgb(pos, RAMPS[name]['stops'])
    c['cr'], c['cg'], c['cb'] = rgb[:, 0], rgb[:, 1], rgb[:, 2]; c.tofile(bdir / 'cells.bin'); (bdir / 'cells.bin.gz').write_bytes(gzip.compress(c.tobytes(), 9))
    J = json.loads((out / 'blocks.json').read_text()); idx = np.frombuffer((out / 'cells.blk.idx').read_bytes(), '<u4'); cblk = c[idx]; wgz(out / 'cells.blk.bin', cblk.tobytes())
    blob, ranges = gz_members([cblk[b['cells'][0] // 20:(b['cells'][0] + b['cells'][1]) // 20].tobytes() for b in J['blocks']]); (out / J['gz_files']['cells']).write_bytes(blob)
    for b, r in zip(J['blocks'], ranges):
        b['gz']['cells'] = r
    wgz(out / 'blocks.json', json.dumps(J, separators=(',', ':')).encode())
    clusters = json.loads((bdir / 'clusters.json').read_text()); newc = np.array([cl['state'] == 'new' for cl in clusters])
    far_pyramid(out, c, newc, frame_H(c), int(man['baked']['far']['levels']) - 1)
    man['text']['ramp'] = ramp; (bdir / 'manifest.json').write_text(json.dumps(man, indent=1)); index_bundle(bdir)
    log(f"recoloured {bdir.name} with '{name}': {time.monotonic() - t0:.0f}s")


# ------------------------------------------------------------------ source ids of the rows (links from a cell's list)
def step_ids(cfg, target='base'):
    """baked/ids/s<k>.bin: the source id of every member as an unsigned 40-bit integer (5 bytes, little-endian), in
    members order, in shards of at most 192 MiB; manifest.baked.ids = {record_bytes, shards, links}. Config, on the
    collection: `ids = {path = "<u64 .npy, one per row>", links = [{label = "OpenAlex", url = "https://openalex.org/W{id}"}]}`.
    The page reads one range per opened cell (members.idx gives the member offset) and writes each link with {id} filled in."""
    from .bake import index_bundle
    from .writer import Members
    bd = cfg.bundle_dir(target); spec = cfg.base().get('ids')
    if not spec:
        log('no `ids` on the collection: nothing to do'); return
    t0 = time.monotonic(); man = json.loads((bd / 'manifest.json').read_text()); ids = np.load(spec['path'], mmap_mode='r'); M = Members(bd, man)
    out = bd / 'baked' / 'ids'; out.mkdir(parents=True, exist_ok=True); n = M.n; assert len(ids) == man['n_rows'] == n, (len(ids), man['n_rows'], n)
    for f in out.glob('s*.bin'):
        f.unlink()
    per = (192 * 2 ** 20) // 5; shards = []; step = 1 << 24; buf = []; held = 0; mem_dt = np.dtype([('ref', '<u4'), ('rest', 'V4')])

    def flush(final=False):
        nonlocal buf, held
        while held >= per or (final and held):
            b = np.concatenate(buf) if len(buf) > 1 else buf[0]; part, rest = b[:per], b[per:]
            f = out / f's{len(shards)}.bin'; f.write_bytes(part.tobytes()); shards.append(dict(file=f'baked/ids/{f.name}', bytes=int(part.size), records=int(part.size // 5)))
            buf = [rest] if len(rest) else []; held = len(rest)
    for a in range(0, n, step):
        b = min(n, a + step); ref = np.frombuffer(M.bytes(a * 8, b * 8), mem_dt)['ref'].astype(np.int64); v = np.asarray(ids)[ref] if False else ids[np.sort(ref)]
        o = np.argsort(ref, kind='stable'); w = np.empty(len(ref), np.uint64); w[o] = v                  # read the id file in ascending order, then back to members order
        assert int(w.max()) < 1 << 40
        b5 = w.astype('<u8').view(np.uint8).reshape(-1, 8)[:, :5].reshape(-1); buf.append(b5.reshape(-1, 5)); held += len(ref); flush()
    flush(final=True)
    man = json.loads((bd / 'manifest.json').read_text())
    man['baked']['ids'] = dict(version='ids-1', record_bytes=5, order='members (record i of the logical file = member i; a cell\'s members start at members.idx[cell] / 8)',
                              records=int(n), shards=shards, links=list(spec.get('links') or []))
    (bd / 'manifest.json').write_text(json.dumps(man, indent=1)); index_bundle(bd); log(f'ids: {n:,} in {len(shards)} shards, {time.monotonic() - t0:.0f}s')
