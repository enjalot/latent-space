"""The `hexmap-2` bundle writer: cells, clusters, families, members (sharded), atlas sheets, continent levels, manifest.

Format: docs/hexmap-format.md. The writer takes arrays; it knows nothing about datasets or machines.
"""
from __future__ import annotations

import gzip
import io
import json
import re
import shutil
import time
from collections import Counter
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from . import hexlib as H
from .hexlib import log
from .thumbs import Reader

FORMAT = 'hexmap-2'
ATLAS_PX = (32, 96); BLOCK = 16; LOD_LEVELS = (1, 2, 3, 4)
REC = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep_ref', '<u4'), ('cr', 'u1'), ('cg', 'u1'), ('cb', 'u1'),
                ('flags', 'u1'), ('arrival', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])
MEM = np.dtype([('ref', '<u4'), ('coll', 'u1'), ('slot', 'u1'), ('res', '<u2')])
STOP = set('a an and the of in on with for to by at from or as is are its it this that their his her de la le el des di images image photo '
           'photos photograph photographs picture pictures various other mixed misc'.split())


# ------------------------------------------------------------------ members: logical members.bin split into fixed-size files
class Members:
    """members.bin as the page sees it: one logical byte stream (members.idx: u64 byte offsets) stored as the pieces
    listed in manifest.files.members = {shards: [{url, bytes}, ...]} (their concatenation), or one members.bin."""

    def __init__(self, bdir: Path, man: dict | None = None):
        man = man or json.loads((bdir / 'manifest.json').read_text()); self.bdir = bdir
        f = (man.get('files') or {}).get('members', 'members.bin')
        sh = f['shards'] if isinstance(f, dict) else [dict(url=f, bytes=(bdir / f).stat().st_size)]
        self.urls = [x['url'] for x in sh]; self.starts = np.r_[0, np.cumsum([int(x['bytes']) for x in sh])]
        self.idx = np.fromfile(bdir / 'members.idx', '<u8').astype(np.int64); self.n = int(self.starts[-1]) // MEM.itemsize

    def bytes(self, a, b):
        out = []
        while a < b:
            k = int(np.searchsorted(self.starts, a, side='right') - 1); e = min(b, int(self.starts[k + 1]))
            with open(self.bdir / self.urls[k], 'rb') as f:
                f.seek(a - int(self.starts[k])); out.append(f.read(e - a))
            a = e
        return b''.join(out)

    def cell(self, i):
        return np.frombuffer(self.bytes(int(self.idx[i]), int(self.idx[i + 1])), MEM)

    def all(self):
        return np.frombuffer(self.bytes(0, self.n * MEM.itemsize), MEM)


def write_members(out: Path, mm: np.ndarray, starts: np.ndarray, shard_bytes: int):
    """members/{k:04d}.bin pieces of shard_bytes (a multiple of 8), members.idx (u64 byte offsets, cells + 1).
    Returns the manifest entry {shards: [{url, bytes}]} (format: docs/hexmap-format.md, "Sharded files")."""
    assert shard_bytes % MEM.itemsize == 0
    d = out / 'members'; shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True)
    per = shard_bytes // MEM.itemsize; sh = []
    for k, a in enumerate(range(0, len(mm), per)):
        chunk = mm[a:a + per].tobytes()
        (d / f'{k:04d}.bin').write_bytes(chunk); sh.append(dict(url=f'members/{k:04d}.bin', bytes=len(chunk)))
    (starts.astype(np.uint64) * MEM.itemsize).astype('<u8').tofile(out / 'members.idx')
    return dict(shards=sh)


# ------------------------------------------------------------------ member order
def _spread(v):
    v = v.astype(np.uint64)
    for sh, m in ((8, 0x00FF00FF), (4, 0x0F0F0F0F), (2, 0x33333333), (1, 0x55555555)):
        v = (v | (v << np.uint64(sh))) & np.uint64(m)
    return v


def _spread32(v):
    v = v.astype(np.uint32)
    for sh, m in ((8, 0x00FF00FF), (4, 0x0F0F0F0F), (2, 0x33333333), (1, 0x55555555)):
        v = (v | (v << np.uint32(sh))) & np.uint32(m)
    return v


def member_order(row_cell, nc, pos, n_base=None, has=None):
    """Rows sorted by cell, then base before arrivals (rows >= n_base), then locally-stored thumbnails first when
    `has` is sparse (e.g. 12 representative previews per cell), then Morton order of their 2D positions over the
    bounding box of their group. Returns (order int32/int64, starts int64 (nc + 1)).
    Chunked counting-sort + batched Morton sort keeps peak RAM < 18 GiB even at 1.14B rows!"""
    n = len(row_cell)
    sparse_has = has is not None and not bool(np.asarray(has, dtype=bool).all())
    stride = 4 if sparse_has else 2
    n_grp = nc * stride
    # Fast chunked counting sort by group id (no O(N) int64 argsort scratch!)
    cnt = np.zeros(n_grp, dtype=np.int64)
    CHUNK = 1 << 24  # 16.7M rows/chunk
    for a in range(0, n, CHUNK):
        b = min(n, a + CHUNK)
        g = np.asarray(row_cell[a:b], dtype=np.int64) * 2
        if n_base is not None:
            if a >= n_base:
                g += 1
            elif b > n_base:
                g[n_base - a:] += 1
        if sparse_has:
            g = g * 2 + (~np.asarray(has[a:b], dtype=bool)).astype(np.int64)
        cnt += np.bincount(g, minlength=n_grp)

    g_starts = np.zeros(n_grp + 1, dtype=np.int64)
    np.cumsum(cnt, out=g_starts[1:])
    idx_dtype = np.int32 if n < (1 << 31) else np.int64
    order = np.empty(n, dtype=idx_dtype)
    cursor = g_starts[:-1].copy()
    for a in range(0, n, CHUNK):
        b = min(n, a + CHUNK)
        g = np.asarray(row_cell[a:b], dtype=np.int64) * 2
        if n_base is not None:
            if a >= n_base:
                g += 1
            elif b > n_base:
                g[n_base - a:] += 1
        if sparse_has:
            g = g * 2 + (~np.asarray(has[a:b], dtype=bool)).astype(np.int64)
        # Stable scatter inside chunk using local argsort on chunk only (16.7M rows -> ~250 MB!)
        loc_o = np.argsort(g, kind='stable')
        gs = g[loc_o]
        u, fst, c_loc = np.unique(gs, return_index=True, return_counts=True)
        for gid, f0, cc in zip(u.tolist(), fst.tolist(), c_loc.tolist()):
            p0 = int(cursor[gid])
            order[p0:p0 + cc] = (loc_o[f0:f0 + cc] + a).astype(idx_dtype, copy=False)
            cursor[gid] = p0 + cc
    del cursor

    # Batched Morton sort per ~100K non-empty groups (~25-50M rows at a time -> < 1.5 GB RAM!)
    nonempty = np.flatnonzero(cnt > 1)
    b_start = 0
    while b_start < len(nonempty):
        # Accumulate up to ~20M rows per batch
        b_end = b_start
        rows_in_batch = 0
        while b_end < len(nonempty) and (rows_in_batch < 20_000_000 or b_end == b_start):
            rows_in_batch += int(cnt[nonempty[b_end]])
            b_end += 1
        gids = nonempty[b_start:b_end]
        # Slice each group's rows, compute Morton key, stable sort in place
        # Vectorized across contiguous span if dense, or direct per-group batch
        if len(gids) == 1:
            gid = int(gids[0]); s0, s1 = int(g_starts[gid]), int(g_starts[gid + 1])
            sl = order[s0:s1]
            P = np.asarray(pos[sl], dtype=np.float64)
            lo = P.min(0); hi = P.max(0); sc = np.maximum(hi - lo, 1e-12)
            q = np.minimum(((P - lo) / sc * 65535.0).astype(np.uint32), np.uint32(65535))
            key = _spread32(q[:, 0]) | (_spread32(q[:, 1]) << np.uint32(1))
            order[s0:s1] = sl[np.argsort(key, kind='stable')]
        else:
            # Concatenate this batch's slices for vectorized Morton computation!
            lens = cnt[gids]
            tot = int(lens.sum())
            loc_st = np.zeros(len(gids), dtype=np.int64)
            loc_st[1:] = np.cumsum(lens[:-1])
            # Gather row ids for this batch
            rows_b = np.empty(tot, dtype=idx_dtype)
            pos_b = 0
            for gid in gids.tolist():
                s0, s1 = int(g_starts[gid]), int(g_starts[gid + 1]); ln = s1 - s0
                rows_b[pos_b:pos_b + ln] = order[s0:s1]; pos_b += ln
            P = np.asarray(pos[rows_b], dtype=np.float64)
            lo = np.minimum.reduceat(P, loc_st, axis=0); hi = np.maximum.reduceat(P, loc_st, axis=0)
            grp = np.repeat(np.arange(len(gids), dtype=np.int32), lens)
            sc = np.maximum(hi - lo, 1e-12)[grp]
            q = np.minimum(((P - lo[grp]) / sc * 65535.0).astype(np.uint32), np.uint32(65535))
            key = _spread32(q[:, 0]) | (_spread32(q[:, 1]) << np.uint32(1))
            o2 = np.lexsort((key, grp))
            rows_sorted = rows_b[o2]
            pos_b = 0
            for gid in gids.tolist():
                s0, s1 = int(g_starts[gid]), int(g_starts[gid + 1]); ln = s1 - s0
                order[s0:s1] = rows_sorted[pos_b:pos_b + ln]; pos_b += ln
            del rows_b, P, lo, hi, grp, sc, q, key, o2, rows_sorted
        b_start = b_end

    # Cell starts are simply g_starts[::stride]
    starts = g_starts[::stride].copy()
    return order, starts


def cluster_reps(order, starts, cs, has, ref, k=9):
    """Per cluster, the middle member (with a thumbnail) of each of its k fullest cells."""
    cnt = np.diff(starts); out = []
    for c in range(len(cs) - 1):
        cells = np.arange(cs[c], cs[c + 1]); cells = cells[np.argsort(-cnt[cells], kind='stable')][:k]; r = []
        for i in cells:
            m = order[starts[i]:starts[i + 1]]; ok = m[has[m]] if has[m].any() else m; r.append(int(ref[ok[len(ok) // 2]]))
        out.append(r)
    return out


def cluster_records(cl_in, ccl, cq, cr, cell_start, fam, n, K, mix):
    best, _ = H.label_points(cq, cr, ccl, K); xy = H.hex_center(cq, cr); out = []
    for k in range(K):
        c = cl_in[k]
        rec = dict(id=k, name=c['name'], name_overlap=c.get('name_overlap', 1.0), family=int(fam[k]), n=int(n[k]),
                   n_cells=int(cell_start[k + 1] - cell_start[k]), cell_start=int(cell_start[k]), state=c['state'],
                   collection_mix=mix[k], label=[round(float(xy[best[k], 0]), 3), round(float(xy[best[k], 1]), 3)], rep=c['rep'][:9])
        for x in ('name_from', 'name_weak', 'name_old', 'name_how'):
            if x in c:
                rec[x] = c[x]
        out.append(rec)
    return out


def family_records(fam, names, cl_rec, cq, cr, ccl, n_fam, extra=None):
    xy = H.hex_center(cq, cr); fam_of_cell = fam[ccl]; out = []
    for f in range(n_fam):
        m = fam_of_cell == f
        if not m.any():
            continue
        p = xy[m]; c = p.mean(0); i = int(np.argmin(((p - c) ** 2).sum(1))); members = [r['id'] for r in cl_rec if r['family'] == f]
        rec = dict(id=f, name=names[f], n=int(sum(cl_rec[k]['n'] for k in members)), n_clusters=len(members),
                   label=[round(float(p[i, 0]), 3), round(float(p[i, 1]), 3)],
                   bbox=[round(float(p[:, 0].min() - 1), 2), round(float(p[:, 1].min() - 1), 2), round(float(p[:, 0].max() + 1), 2), round(float(p[:, 1].max() + 1), 2)],
                   clusters=members)
        rec.update((extra or {}).get(f, {})); out.append(rec)
    return out


def family_word_names(fam, names, n, k):
    """Plain word counts: a family's two most distinctive words among its clusters' names."""
    words = [Counter() for _ in range(k)]; df = Counter()
    for f, nm, m in zip(fam, names, n):
        for w in set(w for w in re.findall(r"[a-z][a-z'-]+", nm.lower()) if w not in STOP and len(w) > 2):
            words[f][w] += m
    for f in range(k):
        df.update(words[f].keys())
    out = []
    for f in range(k):
        sc = {w: c / (1 + df[w]) ** 0.7 for w, c in words[f].items()}; top = sorted(sc, key=lambda w: -sc[w])[:2]
        out.append(' & '.join(t.title() for t in top) if top else f'Family {f + 1}')
    return out


# ------------------------------------------------------------------ atlas sheets
_RD = None


def _square(b):
    from PIL import Image
    im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; s = min(w, h)
    return im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))


def _block_job(job):
    from PIL import Image
    (bq, br), items, out, stores = job[:4]; sizes = job[4] if len(job) > 4 else ATLAS_PX
    global _RD
    if _RD is None:
        _RD = Reader(stores)
    sheets = {px: Image.new('RGBA', (BLOCK * px, BLOCK * px), (0, 0, 0, 0)) for px in sizes}; cols = []
    for ci, q, r, ref in items:
        b = _RD.read(int(ref)); rgb = (60, 60, 60)
        if b:
            im = _square(b)
            for px in sizes:
                sheets[px].paste(im.resize((px, px), Image.Resampling.LANCZOS), ((q - BLOCK * bq) * px, (r - BLOCK * br) * px))
            rgb = tuple(int(v) for v in np.asarray(im.resize((8, 8), Image.Resampling.BOX), np.float64).reshape(-1, 3).mean(0))
        cols.append((ci, rgb))
    for px in sizes:
        p = out / 'atlas' / str(px); p.mkdir(parents=True, exist_ok=True); sheets[px].save(p / f'{bq}_{br}.webp', 'WEBP', quality=74, method=4)
    return cols


def _page_job(job):
    from PIL import Image
    page, items, out, stores, sub = job[:5]; sizes = job[5] if len(job) > 5 else ATLAS_PX
    global _RD
    if _RD is None:
        _RD = Reader(stores)
    sheets = {px: Image.new('RGBA', (BLOCK * px, BLOCK * px), (0, 0, 0, 0)) for px in sizes}
    for slot, ref in items:
        b = _RD.read(int(ref))
        if b:
            im = _square(b)
            for px in sizes:
                sheets[px].paste(im.resize((px, px), Image.Resampling.LANCZOS), ((slot % BLOCK) * px, (slot // BLOCK) * px))
    for px in sizes:
        p = out / 'atlas' / str(px) / sub; p.mkdir(parents=True, exist_ok=True); sheets[px].save(p / f'p{page}.webp', 'WEBP', quality=74, method=4)
    return page


def write_lods(out, rec, stores, workers, levels=LOD_LEVELS, sizes=ATLAS_PX):
    """Continent levels: groups of cells by coarse hexagon within one cluster (hexlib.coarse, ties half up);
    representative = the member cell nearest the group's centre (ties: fuller cell); sheets by record index."""
    info = []; xy = H.hex_center(rec['q'], rec['r']); cnt = rec['count'].astype(np.int64)
    for L in levels:
        Q, R = H.coarse(rec['q'], rec['r'], L)
        key = (rec['cluster'].astype(np.int64) << 34) | ((R + 65536) << 17) | (Q + 65536)
        cen = H.hex_center(Q, R) * (1 << L); d = np.round(((xy - cen) ** 2).sum(1), 6)
        o = np.lexsort((-cnt, d, key)); ks = key[o]; st = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1]]); en = np.r_[st[1:], len(o)]
        first = o[st]; g = rec[first].copy(); g['q'] = Q[first]; g['r'] = R[first]
        grp = np.repeat(np.arange(len(st)), en - st); m = o
        tot = np.bincount(grp, weights=cnt[m]); g['count'] = np.minimum(tot, 65535).astype(np.uint16)
        g['flags'] = np.bitwise_or.reduceat(rec['flags'][m], st)
        g['arrival'] = np.round(np.bincount(grp, weights=rec['arrival'][m] * cnt[m]) / np.maximum(tot, 1)).astype(np.uint8)
        cc = np.zeros((len(st), 16)); np.add.at(cc, (grp, rec['coll'][m].astype(np.int64)), cnt[m]); g['coll'] = cc.argmax(1)
        g['packing'] = np.round(np.bincount(grp, weights=rec['packing'][m]) / (en - st)).astype(np.uint8)
        g.tofile(out / f'lod{L}.bin')
        for px in sizes:
            shutil.rmtree(out / 'atlas' / str(px) / f'L{L}', ignore_errors=True)
        n_pages = (len(g) + 255) // 256
        jobs = [(p, [(i - p * 256, int(g['rep_ref'][i])) for i in range(p * 256, min(len(g), (p + 1) * 256))], out, stores, f'L{L}', sizes) for p in range(n_pages)]
        with get_context('fork').Pool(workers) as pool:
            for _ in pool.imap_unordered(_page_job, jobs, chunksize=4):
                pass
        shared = int(len(g) - len(np.unique(g['q'].astype(np.int64) * 70000 + g['r'])))
        info.append(dict(level=L, records=int(len(g)), pages=int(n_pages), file=f'lod{L}.bin', atlas=f'atlas/{{px}}/L{L}/p{{page}}.webp',
                         addressing='page = i // 256, slot = i % 256, column = slot % 16, row = slot // 16', coarse_hexagons_shared_by_clusters=shared))
        log(f'lod {L}: {len(g):,} groups, {n_pages} pages')
    return info


def rebuild_atlas(bdir: Path, sizes, local: dict, store_keys=None, workers=8):
    """Re-renders the cell sheets (atlas/{px}/{bq}_{br}.webp) and continent pages (atlas/{px}/L{L}/p{page}.webp) of a
    built bundle from its stores, at `sizes`: every sheet holding a representative from one of `store_keys` (all when
    None), every sheet at a size the bundle did not have. local: store key -> (blob path template, offsets template)
    for stores whose manifest URL is not a file under the bundle. Mean cell colours are kept. Updates atlas.sizes."""
    from .thumbs import STORE_SHIFT
    bdir = Path(bdir); man = json.loads((bdir / 'manifest.json').read_text()); old = set(man['atlas']['sizes']); sizes = tuple(int(x) for x in sizes)
    stores = []
    for st in man['thumb_stores']['stores']:
        if st['key'] in local:
            lb, lo = local[st['key']]
        else:
            lb, lo = str(bdir / st['blob']), str(bdir / st['offsets'])
        stores.append(dict(st, local_blob=lb, local_offsets=lo))
    ids = None if store_keys is None else {s['id'] for s in stores if s['key'] in set(store_keys)}
    def wanted(refs):
        return np.ones(len(refs), bool) if ids is None else np.isin(np.asarray(refs, np.int64) >> STORE_SHIFT, list(ids))
    rec = np.fromfile(bdir / 'cells.bin', REC); cq = rec['q'].astype(np.int64); cr = rec['r'].astype(np.int64)
    bq = np.floor_divide(cq, BLOCK); br = np.floor_divide(cr, BLOCK); bk = (bq + 32768) * 65536 + (br + 32768)
    o = np.argsort(bk, kind='stable'); st_ = np.flatnonzero(np.r_[True, bk[o][1:] != bk[o][:-1]]); en = np.r_[st_[1:], len(rec)]
    w = wanted(rec['rep_ref']); new_sizes = [px for px in sizes if px not in old]
    jobs = []
    for a, b in zip(st_, en):
        cells = o[a:b]; sz = sizes if w[cells].any() else tuple(new_sizes)
        if sz:
            jobs.append(((int(bq[cells[0]]), int(br[cells[0]])), [(int(i), int(cq[i]), int(cr[i]), int(rec['rep_ref'][i])) for i in cells], bdir, stores, sz))
    t = time.monotonic(); n_pages = 0
    with get_context('fork').Pool(workers) as pool:
        for k, _ in enumerate(pool.imap_unordered(_block_job, jobs, chunksize=4)):
            if k % 500 == 0:
                log(f'atlas {k}/{len(jobs)} sheets, {time.monotonic() - t:.0f}s')
        for L in LOD_LEVELS:
            f = bdir / f'lod{L}.bin'
            if not f.exists():
                continue
            g = np.fromfile(f, REC); wg = wanted(g['rep_ref']); pj = []
            for p in range((len(g) + 255) // 256):
                sl = slice(p * 256, min(len(g), (p + 1) * 256)); sz = sizes if wg[sl].any() else tuple(new_sizes)
                if sz:
                    pj.append((p, [(i - p * 256, int(g['rep_ref'][i])) for i in range(sl.start, sl.stop)], bdir, stores, f'L{L}', sz))
            for _ in pool.imap_unordered(_page_job, pj, chunksize=4):
                pass
            n_pages += len(pj)
    man['atlas']['sizes'] = sorted(old | set(sizes)); (bdir / 'manifest.json').write_text(json.dumps(man, indent=1))
    (bdir / 'manifest.json.gz').write_bytes(gzip.compress((bdir / 'manifest.json').read_bytes(), 9))
    log(f'atlas rebuilt: {len(jobs)} sheets, {n_pages} continent pages, sizes {man["atlas"]["sizes"]}, {time.monotonic() - t:.0f}s')
    return dict(sheets=len(jobs), pages=n_pages, sizes=man['atlas']['sizes'])


# ------------------------------------------------------------------ the bundle
def write_bundle(out: Path, name, cq, cr, ccl, order, starts, pos, ref, coll, has, collections, clusters, families, stores, scores, built, readme,
                 n_coll=16, workers=8, base_rows=None, rep_from=None, title=None, members_shard_bytes=128 * 2 ** 20, extra=None, atlas_px=ATLAS_PX, text=False):
    """cells (cq, cr, ccl) sorted by cluster then (r, q); members order/starts (member_order); ref/coll/has per row.
    base_rows: rows < base_rows are base pictures (representative and packing come from them when a cell has any).
    rep_from: (n_cells_prefix, rep_ref, rgb, packing) copied for the first cells (update bundles keep base cells)."""
    out.mkdir(parents=True, exist_ok=True); t0 = time.monotonic(); nc = len(cq)
    counts = np.diff(starts); assert counts.min() >= 1, (counts.min(), counts.max())
    if counts.max() >= 65536:
        log(f'note: {int((counts >= 65536).sum())} ultra-dense cells exceed uint16 (max={int(counts.max()):,}); clamping cells.bin count to 65535 (members.idx stays exact)')
    rows_sorted = order
    # Memory-safe chunked cell statistics (packing, representatives, collection counts) -> < 2 GB RAM even at 1.14B rows!
    nb = np.zeros(nc, dtype=np.int64)
    pack = np.zeros(nc, dtype=np.float64)
    reps = np.empty(nc, dtype=np.int64)
    cc = np.zeros((nc, n_coll), dtype=np.int64)
    has_arr = np.asarray(has, dtype=bool)
    coll_arr = np.asarray(coll)
    t = time.monotonic()
    CELL_CHUNK = 50_000
    for c0 in range(0, nc, CELL_CHUNK):
        c1 = min(nc, c0 + CELL_CHUNK)
        s0, s1 = int(starts[c0]), int(starts[c1])
        r_sl = rows_sorted[s0:s1]
        P_sl = np.asarray(pos[r_sl], dtype=np.float64)
        th_sl = has_arr[r_sl]
        co_sl = coll_arr[r_sl].astype(np.int64)
        isb_sl = np.ones(len(r_sl), dtype=bool) if base_rows is None else (r_sl < base_rows)
        loc_starts = starts[c0:c1 + 1] - s0
        loc_counts = np.diff(loc_starts)
        loc_cell = np.repeat(np.arange(c1 - c0, dtype=np.int32), loc_counts)
        nb_c = np.bincount(loc_cell, weights=isb_sl, minlength=c1 - c0).astype(np.int64)
        nb[c0:c1] = nb_c
        use_sl = isb_sl.copy(); use_sl[nb_c[loc_cell] == 0] = True
        w_sl = use_sl.astype(np.float64)
        sw_c = np.bincount(loc_cell, weights=w_sl, minlength=c1 - c0)
        mu_c = np.stack([np.bincount(loc_cell, weights=P_sl[:, j] * w_sl, minlength=c1 - c0) for j in range(2)], 1) / sw_c[:, None]
        dd_sl = np.sqrt(((P_sl - mu_c[loc_cell]) ** 2).sum(1))
        pk_c = np.bincount(loc_cell, weights=dd_sl * w_sl, minlength=c1 - c0) / sw_c
        pk_c[sw_c <= 1] = 0
        pack[c0:c1] = pk_c
        np.add.at(cc, (loc_cell + c0, co_sl), 1)
        for ci in range(c1 - c0):
            a, b = int(loc_starts[ci]), int(loc_starts[ci + 1])
            u = use_sl[a:b]; Pc = P_sl[a:b]; med = np.median(Pc[u], 0)
            ok = u & th_sl[a:b]; ok = ok if ok.any() else u
            d = ((Pc - med) ** 2).sum(1); d[~ok] = np.inf
            reps[c0 + ci] = int(r_sl[a + int(np.argmin(d))])
        del r_sl, P_sl, th_sl, co_sl, isb_sl, loc_cell, use_sl, w_sl, dd_sl
    hasb = nb > 0; ref_d = np.sort(pack[hasb]); rank = np.searchsorted(ref_d, pack, side='left')
    packing = np.clip(np.round(255 * (1 - rank / max(len(ref_d) - 1, 1))), 0, 255).astype(np.uint8)
    log(f'representatives: {time.monotonic() - t:.0f}s')
    arr = counts - cc[:, 0]; dom = cc.argmax(1).astype(np.uint8)
    rep_ref = np.asarray(ref)[reps].astype(np.uint32)
    if rep_from is not None:
        k0, rr0, rgb0, pk0 = rep_from; rep_ref[:k0] = rr0; packing[:k0] = pk0
    bq = np.floor_divide(cq, BLOCK); br = np.floor_divide(cr, BLOCK); bk = (bq + 32768) * 65536 + (br + 32768)
    o = np.argsort(bk, kind='stable'); st = np.flatnonzero(np.r_[True, bk[o][1:] != bk[o][:-1]]); en = np.r_[st[1:], nc]
    jobs = [((int(bq[o[a]]), int(br[o[a]])), [(int(i), int(cq[i]), int(cr[i]), int(rep_ref[i])) for i in o[a:b]], out, stores, tuple(atlas_px)) for a, b in zip(st, en)]
    rgb = np.zeros((nc, 3), np.uint8); t = time.monotonic()
    shutil.rmtree(out / 'atlas', ignore_errors=True); ramp = None
    if text:                                                   # a text map: no sheets, colour = rows per cell (hexmap.text)
        from .text import density, ramp_rgb
        from .text import RAMPS
        rname = text.pop('ramp', None) if isinstance(text, dict) else None; pos01, ramp = density(counts, rname); rgb = ramp_rgb(pos01, RAMPS[rname or 'sea']['stops']); jobs = []
    with get_context('fork').Pool(workers) as pool:
        for k, cols in enumerate(pool.imap_unordered(_block_job, jobs, chunksize=4)):
            for ci, c in cols:
                rgb[ci] = c
            if k % 2000 == 0:
                log(f'atlas {k}/{len(jobs)} blocks, {time.monotonic() - t:.0f}s')
    if rep_from is not None:
        rgb[:rep_from[0]] = rep_from[2]
    rec = np.zeros(nc, REC)
    assert np.abs(cq).max() < 32768 and np.abs(cr).max() < 32768 and len(clusters) < 65536
    newc = np.array([c['state'] == 'new' for c in clusters])
    rec['q'] = cq; rec['r'] = cr; rec['cluster'] = ccl; rec['count'] = np.minimum(counts, 65535); rec['rep_ref'] = rep_ref
    rec['cr'], rec['cg'], rec['cb'] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    rec['flags'] = (arr > 0) * 1 | newc[ccl] * 2; rec['arrival'] = np.clip(np.round(255 * arr / counts), 0, 255); rec['coll'] = dom; rec['packing'] = packing
    rec.tofile(out / 'cells.bin')
    # Stream members directly to fixed-size shards (~128 MiB RAM peak instead of 9+ GB!)
    assert members_shard_bytes % MEM.itemsize == 0
    md = out / 'members'; shutil.rmtree(md, ignore_errors=True); md.mkdir(parents=True)
    per = members_shard_bytes // MEM.itemsize; sh_m = []
    ref_arr = np.asarray(ref); coll_u8 = np.asarray(coll, dtype=np.uint8)
    n_ord = len(order)
    for k, a in enumerate(range(0, n_ord, per)):
        b = min(n_ord, a + per); sl = order[a:b]
        # Compute cell start for each position in [a, b) via searchsorted on starts
        c_idx = np.searchsorted(starts, np.arange(a, b, dtype=np.int64), side='right') - 1
        mm_chunk = np.zeros(b - a, MEM)
        mm_chunk['ref'] = ref_arr[sl]
        mm_chunk['coll'] = coll_u8[sl]
        mm_chunk['slot'] = np.minimum(np.arange(a, b, dtype=np.int64) - starts[c_idx], 255).astype(np.uint8)
        raw_c = mm_chunk.tobytes()
        (md / f'{k:04d}.bin').write_bytes(raw_c)
        sh_m.append(dict(url=f'members/{k:04d}.bin', bytes=len(raw_c)))
        del c_idx, mm_chunk, raw_c
    (starts.astype(np.uint64) * MEM.itemsize).astype('<u8').tofile(out / 'members.idx')
    members = dict(shards=sh_m)
    (out / 'members.bin').unlink(missing_ok=True)
    xy = H.hex_center(cq, cr)
    bounds = dict(xmin=float(xy[:, 0].min() - 1), xmax=float(xy[:, 0].max() + 1), ymin=float(xy[:, 1].min() - 1), ymax=float(xy[:, 1].max() + 1))
    blocks = sorted({(int(a), int(b)) for a, b in zip(bq, br)})
    man = dict(format=FORMAT, name=name, layout='leaf', n_rows=int(counts.sum()), n_cells=int(nc), n_clusters=len(clusters), n_families=len(families),
               bounds=bounds, grid=dict(orientation='pointy', radius=1, axial='x = sqrt(3)*(q + r/2), y = 1.5*r'),
               collections=collections, files=dict(members=members),
               members=dict(index='members.idx', record=MEM.itemsize, records=int(len(order)), layout='u32 ref, u8 collection, u8 slot, u16 reserved'),
               thumb_stores={'ref': 'store = ref >>> 28, shard = (ref >>> 14) & 0x3FFF, row = ref & 0x3FFF; bytes = blob[off[row] .. off[row+1]), '
                                    'u64 offsets; URLs relative to the bundle folder unless absolute',
                             'stores': [{k: v for k, v in s.items() if not k.startswith('local_')} for s in stores]},
               atlas=dict(block=BLOCK, sizes=[] if text else list(atlas_px), blocks=[] if text else blocks), cells_per_picture_stats=dict(
                   min=int(counts.min()), p05=float(np.percentile(counts, 5)), median=float(np.median(counts)), p95=float(np.percentile(counts, 95)), max=int(counts.max())),
               scores=scores, built=dict(**built, utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())))
    if title:
        man['title'] = title
    man.update(extra or {})
    if text:
        man['kind'] = 'text'; man['text'] = dict(ramp=ramp, ref='a member\'s ref is its row number in the collection', **(text if isinstance(text, dict) else {})); man['lod'] = []
        for L in LOD_LEVELS:
            (out / f'lod{L}.bin').unlink(missing_ok=True); (out / f'lod{L}.bin.gz').unlink(missing_ok=True)
    else:
        man['lod'] = write_lods(out, rec, stores, workers, sizes=tuple(atlas_px))
    (out / 'manifest.json').write_text(json.dumps(man, indent=1, default=float))
    (out / 'clusters.json').write_text(json.dumps(clusters, separators=(',', ':')))
    (out / 'families.json').write_text(json.dumps(families, separators=(',', ':')))
    for f in ['manifest.json', 'clusters.json', 'families.json', 'cells.bin'] + ([] if text else [f'lod{L}.bin' for L in LOD_LEVELS]):
        (out / (f + '.gz')).write_bytes(gzip.compress((out / f).read_bytes(), 9))
    (out / 'README.md').write_text(f"# {name} ({FORMAT})\n\n{readme}\n\nFormat: docs/hexmap-format.md in latent-hunt-lab. Built by "
                                   f"`python -m hexmap`; command and settings in `manifest.built`.\n\n- {man['n_rows']:,} pictures in {nc:,} cells of "
                                   f"{len(clusters):,} clusters in {len(families)} families; pictures per cell {man['cells_per_picture_stats']}.\n")
    log(f'bundle {name}: {time.monotonic() - t0:.0f}s')
    return man, rec
