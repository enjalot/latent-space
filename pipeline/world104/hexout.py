"""hexmap-1 writer for the 104M world: pipeline/hexmap/build.py write_bundle at this scale.

Changes from build.py (format unchanged apart from what CONTRACT-CHANGES "hexmap-1" 2026-11-28 world104 lists):
- members are an order array + starts instead of a list of arrays; slot order is the same rule (Morton order of the map
  positions over the cell's own bounding box, base pictures first, then joined arrivals over their own box), vectorised;
- a cell's representative is the member nearest the median position of its base members among those with a thumbnail
  (MONET has 159,386 rows whose thumbnail failed to decode);
- lod levels 1 to 4 (level 4 added: territories hold ~600 cells here, five times the 20M map's).
"""
from __future__ import annotations

import gzip, io, json, shutil, sys, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'hexmap')); sys.path.insert(0, str(HERE.parent / 'map2d'))
from w104 import HEX, log  # noqa: E402
import hexlib as H  # noqa: E402
from bundle import ThumbReader  # noqa: E402   (pipeline/map2d/bundle.py)

ATLAS_PX = (32, 96); BLOCK = 16; LOD_LEVELS = (1, 2, 3, 4)
REC = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep_ref', '<u4'), ('cr', 'u1'), ('cg', 'u1'), ('cb', 'u1'),
                ('flags', 'u1'), ('arrival', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])
MEM = np.dtype([('ref', '<u4'), ('coll', 'u1'), ('slot', 'u1'), ('res', '<u2')])


def _spread(v):
    v = v.astype(np.uint64)
    for sh, m in ((8, 0x00FF00FF), (4, 0x0F0F0F0F), (2, 0x33333333), (1, 0x55555555)):
        v = (v | (v << np.uint64(sh))) & np.uint64(m)
    return v


def member_order(row_cell, nc, pos, n_base=None):
    """Rows sorted by cell, then base before arrivals (rows >= n_base), then Morton order of their 2D positions over the
    bounding box of their (cell, part). Returns (order int64, starts int64 (nc + 1))."""
    n = len(row_cell); part = np.zeros(n, np.int64) if n_base is None else (np.arange(n) >= n_base).astype(np.int64)
    g = row_cell.astype(np.int64) * 2 + part; o = np.argsort(g, kind='stable'); gs = g[o]
    st = np.flatnonzero(np.r_[True, gs[1:] != gs[:-1]]); P = np.asarray(pos, np.float64)[o]
    lo = np.minimum.reduceat(P, st, axis=0); hi = np.maximum.reduceat(P, st, axis=0); grp = np.repeat(np.arange(len(st)), np.diff(np.r_[st, n]))
    s = np.maximum(hi - lo, 1e-12)[grp]; q = np.minimum(((P - lo[grp]) / s * 65535).astype(np.uint64), np.uint64(65535))
    key = _spread(q[:, 0]) | (_spread(q[:, 1]) << np.uint64(1)); del P, q, s
    o2 = np.lexsort((key, gs)); order = o[o2]
    starts = np.searchsorted(row_cell[order], np.arange(nc + 1)); return order, starts


_RD = None


def _block_job(job):
    from PIL import Image
    (bq, br), items, out, stores = job
    global _RD
    if _RD is None:
        _RD = ThumbReader(stores)
    sheets = {px: Image.new('RGBA', (BLOCK * px, BLOCK * px), (0, 0, 0, 0)) for px in ATLAS_PX}; cols = []
    for ci, q, r, ref in items:
        b = _RD.read(int(ref)); rgb = (60, 60, 60)
        if b:
            im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; s = min(w, h)
            im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
            for px in ATLAS_PX:
                sheets[px].paste(im.resize((px, px), Image.Resampling.LANCZOS), ((q - BLOCK * bq) * px, (r - BLOCK * br) * px))
            rgb = tuple(int(v) for v in np.asarray(im.resize((8, 8), Image.Resampling.BOX), np.float64).reshape(-1, 3).mean(0))
        cols.append((ci, rgb))
    for px in ATLAS_PX:
        p = out / 'atlas' / str(px); p.mkdir(parents=True, exist_ok=True); sheets[px].save(p / f'{bq}_{br}.webp', 'WEBP', quality=74, method=4)
    return cols


def _page_job(job):
    from PIL import Image
    page, items, out, stores, sub = job
    global _RD
    if _RD is None:
        _RD = ThumbReader(stores)
    sheets = {px: Image.new('RGBA', (BLOCK * px, BLOCK * px), (0, 0, 0, 0)) for px in ATLAS_PX}
    for slot, ref in items:
        b = _RD.read(int(ref))
        if not b:
            continue
        im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; s = min(w, h)
        im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
        for px in ATLAS_PX:
            sheets[px].paste(im.resize((px, px), Image.Resampling.LANCZOS), ((slot % BLOCK) * px, (slot // BLOCK) * px))
    for px in ATLAS_PX:
        p = out / 'atlas' / str(px) / sub; p.mkdir(parents=True, exist_ok=True); sheets[px].save(p / f'p{page}.webp', 'WEBP', quality=74, method=4)
    return page


def write_lods(out, rec, stores, workers, levels=LOD_LEVELS):
    """build.py write_lods, unchanged rule (hexlib.coarse, ties half up; groups within one cluster; representative = the
    member cell nearest the group's centre, ties to the fuller cell; sheets by record index)."""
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
        for px in ATLAS_PX:
            shutil.rmtree(out / 'atlas' / str(px) / f'L{L}', ignore_errors=True)
        n_pages = (len(g) + 255) // 256
        jobs = [(p, [(i - p * 256, int(g['rep_ref'][i])) for i in range(p * 256, min(len(g), (p + 1) * 256))], out, stores, f'L{L}') for p in range(n_pages)]
        with get_context('fork').Pool(workers) as pool:
            for _ in pool.imap_unordered(_page_job, jobs, chunksize=4):
                pass
        shared = int(len(g) - len(np.unique(g['q'].astype(np.int64) * 70000 + g['r'])))
        info.append(dict(level=L, records=int(len(g)), pages=int(n_pages), file=f'lod{L}.bin', atlas=f'atlas/{{px}}/L{L}/p{{page}}.webp',
                         addressing='page = i // 256, slot = i % 256, column = slot % 16, row = slot // 16', coarse_hexagons_shared_by_clusters=shared))
        log(f'lod {L}: {len(g):,} groups, {n_pages} pages, {shared} coarse hexagons shared')
    return info


def write_bundle(name, cq, cr, ccl, order, starts, pos, ref, coll, has_thumb, collections, clusters, families, stores, scores, built, readme,
                 n_coll=16, workers=22, layout='leaf', base_rows=None, rep_from=None, extra_readme='', title=None):
    """cells (cq, cr, ccl) sorted by cluster then (r, q); members order/starts (member_order). ref/coll/has_thumb per row.
    base_rows: rows < base_rows are base pictures (representative and packing come from them when a cell has any).
    rep_from: optional (n_cells_prefix, rep_ref, rgb, packing) to copy for the first cells verbatim (surgery bundles)."""
    out = HEX / name; out.mkdir(parents=True, exist_ok=True); t0 = time.monotonic(); nc = len(cq)
    counts = np.diff(starts); assert counts.min() >= 1 and counts.max() < 65536, (counts.min(), counts.max())
    rows_sorted = order; cell_of = np.repeat(np.arange(nc), counts)
    isb = np.ones(len(order), bool) if base_rows is None else rows_sorted < base_rows
    P = np.asarray(pos, np.float64)[rows_sorted]
    # packing: mean distance of the base pictures (all, if none) to their mean
    use = isb.copy(); nb = np.bincount(cell_of, weights=isb, minlength=nc); use[nb[cell_of] == 0] = True
    w = use.astype(np.float64); sw = np.bincount(cell_of, weights=w, minlength=nc)
    mu = np.stack([np.bincount(cell_of, weights=P[:, j] * w, minlength=nc) for j in range(2)], 1) / sw[:, None]
    dd = np.sqrt(((P - mu[cell_of]) ** 2).sum(1)); pack = np.bincount(cell_of, weights=dd * w, minlength=nc) / sw; pack[sw <= 1] = 0
    hasb = nb > 0; ref_d = np.sort(pack[hasb]); rank = np.searchsorted(ref_d, pack, side='left')
    packing = np.clip(np.round(255 * (1 - rank / max(len(ref_d) - 1, 1))), 0, 255).astype(np.uint8)
    # representative: nearest the median of the base pictures, among members with a thumbnail when any has one
    reps = np.empty(nc, np.int64); th = np.asarray(has_thumb)[rows_sorted]; t = time.monotonic()
    for i in range(nc):
        a, b = starts[i], starts[i + 1]; u = use[a:b]; Pc = P[a:b]; med = np.median(Pc[u], 0)
        ok = u & th[a:b]; ok = ok if ok.any() else u
        d = ((Pc - med) ** 2).sum(1); d[~ok] = np.inf; reps[i] = rows_sorted[a + int(np.argmin(d))]
    log(f'representatives: {time.monotonic() - t:.0f}s')
    del P
    cc = np.zeros((nc, n_coll), np.int64); np.add.at(cc, (cell_of, np.asarray(coll)[rows_sorted].astype(np.int64)), 1)
    arr = counts - cc[:, 0]; dom = cc.argmax(1).astype(np.uint8)
    rep_ref = np.asarray(ref)[reps].astype(np.uint32)
    if rep_from is not None:                  # surgery: base cells keep their representative, colour and packing byte
        k0, rr0, rgb0, pk0 = rep_from; rep_ref[:k0] = rr0; packing[:k0] = pk0
    # atlas + colours
    bq = np.floor_divide(cq, BLOCK); br = np.floor_divide(cr, BLOCK); bk = (bq + 32768) * 65536 + (br + 32768)
    o = np.argsort(bk, kind='stable'); st = np.flatnonzero(np.r_[True, bk[o][1:] != bk[o][:-1]]); en = np.r_[st[1:], nc]
    jobs = [((int(bq[o[a]]), int(br[o[a]])), [(int(i), int(cq[i]), int(cr[i]), int(rep_ref[i])) for i in o[a:b]], out, stores) for a, b in zip(st, en)]
    rgb = np.zeros((nc, 3), np.uint8); t = time.monotonic()
    with get_context('fork').Pool(workers) as pool:
        for k, cols in enumerate(pool.imap_unordered(_block_job, jobs, chunksize=4)):
            for ci, c in cols:
                rgb[ci] = c
            if k % 2000 == 0:
                log(f'atlas {k}/{len(jobs)} blocks, {time.monotonic() - t:.0f}s')
    if rep_from is not None:
        rgb[:rep_from[0]] = rep_from[2]
    log(f'atlas: {len(jobs)} blocks in {time.monotonic() - t:.0f}s')
    rec = np.zeros(nc, REC)
    assert np.abs(cq).max() < 32768 and np.abs(cr).max() < 32768 and len(clusters) < 65536
    newc = np.array([c['state'] == 'new' for c in clusters])
    rec['q'] = cq; rec['r'] = cr; rec['cluster'] = ccl; rec['count'] = counts; rec['rep_ref'] = rep_ref
    rec['cr'], rec['cg'], rec['cb'] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    rec['flags'] = (arr > 0) * 1 | newc[ccl] * 2; rec['arrival'] = np.clip(np.round(255 * arr / counts), 0, 255); rec['coll'] = dom; rec['packing'] = packing
    rec.tofile(out / 'cells.bin')
    # members
    mm = np.zeros(len(order), MEM); mm['ref'] = np.asarray(ref)[order]; mm['coll'] = np.asarray(coll)[order]
    mm['slot'] = np.minimum(np.arange(len(order)) - np.repeat(starts[:-1], counts), 255); mm.tofile(out / 'members.bin'); del mm
    (starts.astype(np.uint64) * 8).astype('<u8').tofile(out / 'members.idx')
    xy = H.hex_center(cq, cr)
    bounds = dict(xmin=float(xy[:, 0].min() - 1), xmax=float(xy[:, 0].max() + 1), ymin=float(xy[:, 1].min() - 1), ymax=float(xy[:, 1].max() + 1))
    blocks = sorted({(int(a), int(b)) for a, b in zip(bq, br)})
    man = dict(format='hexmap-1', name=name, layout=layout, n_rows=int(counts.sum()), n_cells=int(nc), n_clusters=len(clusters), n_families=len(families),
               cell_target=H.CELL_TARGET, bounds=bounds, grid=dict(orientation='pointy', radius=1, axial='x = sqrt(3)*(q + r/2), y = 1.5*r'),
               collections=collections, thumb_stores={'ref': 'as map2d-1: store = ref >>> 28; store 0 sharded (shard = (ref >>> 14) & 0x3FFF, '
                                                             'row = ref & 0x3FFF); store s > 0 single (row = ref & 0x0FFFFFFF); bytes = blob[off[row] .. off[row+1]), u64 offsets',
                                                      'stores': [{k: v for k, v in s.items() if not k.startswith('local_')} for s in stores]},
               atlas=dict(block=BLOCK, sizes=list(ATLAS_PX), blocks=blocks), cells_per_picture_stats=dict(
                   min=int(counts.min()), p05=float(np.percentile(counts, 5)), median=float(np.median(counts)), p95=float(np.percentile(counts, 95)), max=int(counts.max())),
               scores=scores, built=dict(**built, utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())))
    if title:
        man['title'] = title
    man['lod'] = write_lods(out, rec, stores, workers)
    (out / 'manifest.json').write_text(json.dumps(man, indent=1, default=float))
    (out / 'clusters.json').write_text(json.dumps(clusters, separators=(',', ':')))
    (out / 'families.json').write_text(json.dumps(families, separators=(',', ':')))
    for f in ['manifest.json', 'clusters.json', 'families.json', 'cells.bin'] + [f'lod{L}.bin' for L in LOD_LEVELS]:
        (out / (f + '.gz')).write_bytes(gzip.compress((out / f).read_bytes(), 9))
    (out / 'README.md').write_text(f"""# {name} (hexmap-1)

{readme}

Format `hexmap-1` (studies/map2d/BRIEF-HEX.md + CONTRACT-CHANGES.md "hexmap-1", including the world104 entry). Built by
`latent-hunt-lab/pipeline/world104/`; command in `manifest.built`.

- {man['n_rows']:,} pictures in {nc:,} cells of {len(clusters):,} clusters in {len(families)} families. Pictures per cell:
  {man['cells_per_picture_stats']}.
- `cells.bin(.gz)`: 20-byte records (i16 q, i16 r, u16 cluster, u16 count, u32 rep_ref, u8 r g b, u8 flags (1 arrivals,
  2 new cluster), u8 arrival_share, u8 collection, u8 packing (255 = tightest on the 2D map, by rank), u8 reserved),
  sorted by cluster then (r, q); `clusters[k].cell_start`/`n_cells` give the run.
- `members.idx` (u64 byte offsets, cells + 1) / `members.bin` (8 bytes: u32 ref, u8 collection, u8 slot, u16 reserved),
  in slot order (Morton order of 2D map positions inside the cell; base pictures before joined arrivals).
- `atlas/{{32,96}}/{{bq}}_{{br}}.webp`: 16x16 sheets of square thumbnails, bq = floor(q/16), br = floor(r/16).
- `lod{{1,2,3,4}}.bin(.gz)` + `atlas/{{px}}/L{{L}}/p{{page}}.webp`: continent previews (rule in CONTRACT-CHANGES).
- `clusters.json`, `families.json`: see the contract; `label` is the centre of the cell deepest inside the territory.
{extra_readme}""")
    log(f'bundle {name}: {time.monotonic() - t0:.0f}s')
    return man, rec
