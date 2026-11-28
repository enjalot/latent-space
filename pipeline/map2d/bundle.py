"""map2d-1 bundle exporter: rows with 2D map positions -> quadtree, leaves, tiles, overview, clusters, manifest.

The format is specified in studies/map2d/BRIEF.md ("Contract: bundle format map2d-1") plus the dated entries in
studies/map2d/CONTRACT-CHANGES.md. The bundle's own README.md (written here) is the final word on what was built.

Use from a driver (fixture.py, build_base.py, build_surgery.py):

    rows = Rows(xy=..., ref=..., coll=..., cluster=...)     # xy in the unit square, x right, y down
    write_bundle(out_dir, rows, clusters, collections, thumb_stores, name=..., leaf_max=64, max_depth=12)

Conventions (also in the README it writes):
- positions are quantised to 16 bits per axis (Q = 16); cell (d, x, y) holds rows with qx >> (Q-d) == x and
  qy >> (Q-d) == y; Morton code at depth d interleaves x into the even bits and y into the odd bits.
- a cell is in the tree when its parent holds more than leaf_max rows (the root always is); a tree cell is a leaf when it
  holds at most leaf_max rows or sits at max_depth. Leaves are stored in curve order, i.e. ascending
  morton_d << 2*(max_depth - d); leaves.start.u64 holds that number for each leaf so a viewer can binary-search it.
"""
from __future__ import annotations

import io, json, os, time
from dataclasses import dataclass
from multiprocessing import get_context
from pathlib import Path

import numpy as np

Q = 16
TILE_SPAN = 3          # a tile at z shows depth z+3: 8 x 8 cells
CELL_PX = 64
TILE_PX = CELL_PX << TILE_SPAN


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


# ------------------------------------------------------------------ refs and thumbnail stores
REF_STORE_SHIFT = 28   # ref = store << 28 | payload; store 0 = MONET (payload = shard << 14 | local_row), store s>0 = one blob (payload = row)


def monet_ref(shard: np.ndarray, local_row: np.ndarray) -> np.ndarray:
    shard = np.asarray(shard, np.uint32); local_row = np.asarray(local_row, np.uint32)
    assert shard.max() < (1 << 14) and local_row.max() < (1 << 14)
    return (shard << np.uint32(14)) | local_row


def single_ref(store: int, row: np.ndarray) -> np.ndarray:
    row = np.asarray(row, np.uint32); assert 0 < store < 16 and row.max() < (1 << REF_STORE_SHIFT)
    return (np.uint32(store) << np.uint32(REF_STORE_SHIFT)) | row


class ThumbReader:
    """Reads thumbnail bytes for refs, from local paths of the same stores the manifest describes by URL."""

    def __init__(self, stores: list[dict]):
        self.stores = {s['id']: s for s in stores}
        self._fh: dict[str, int] = {}
        self._off: dict[int, np.ndarray] = {}

    def _fd(self, p: str) -> int:
        fd = self._fh.get(p)
        if fd is None:
            if len(self._fh) > 400:
                for v in self._fh.values():
                    os.close(v)
                self._fh.clear()
            fd = self._fh[p] = os.open(p, os.O_RDONLY)
        return fd

    def read(self, ref: int) -> bytes:
        ref = int(ref); s = self.stores[ref >> REF_STORE_SHIFT]; pay = ref & ((1 << REF_STORE_SHIFT) - 1)
        if s['kind'] == 'sharded':
            shard, row = pay >> 14, pay & 0x3FFF
            o = np.frombuffer(os.pread(self._fd(s['local_offsets'].format(shard=shard)), 16, row * 8), '<u8')
            a, b = int(o[0]), int(o[1])
            return os.pread(self._fd(s['local_blob'].format(shard=shard)), b - a, a) if b > a else b''
        offs = self._off.get(s['id'])
        if offs is None:
            offs = self._off[s['id']] = np.fromfile(s['local_offsets'], '<u8')
        a, b = int(offs[pay]), int(offs[pay + 1])
        return os.pread(self._fd(s['local_blob']), b - a, a) if b > a else b''


def public_stores(stores: list[dict]) -> list[dict]:
    return [{k: v for k, v in s.items() if not k.startswith('local_')} for s in stores]


# ------------------------------------------------------------------ quadtree
def _spread(v: np.ndarray) -> np.ndarray:
    v = v.astype(np.uint64) & np.uint64(0xFFFF)
    for sh, m in ((8, 0x00FF00FF), (4, 0x0F0F0F0F), (2, 0x33333333), (1, 0x55555555)):
        v = (v | (v << np.uint64(sh))) & np.uint64(m)
    return v


def morton(qx: np.ndarray, qy: np.ndarray) -> np.ndarray:
    return _spread(qx) | (_spread(qy) << np.uint64(1))


def _compact(v: np.ndarray) -> np.ndarray:
    v = v.astype(np.uint64) & np.uint64(0x55555555)
    for sh, m in ((1, 0x33333333), (2, 0x0F0F0F0F), (4, 0x00FF00FF), (8, 0x0000FFFF)):
        v = (v | (v >> np.uint64(sh))) & np.uint64(m)
    return v


def demorton(m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    m = m.astype(np.uint64); return _compact(m), _compact(m >> np.uint64(1))


@dataclass
class Rows:
    xy: np.ndarray        # (N, 2) float64 in [0, 1)
    ref: np.ndarray       # (N,) uint32 thumbnail ref
    coll: np.ndarray      # (N,) uint8 collection id (0 = MONET)
    cluster: np.ndarray   # (N,) uint16 cluster id
    new_cluster: np.ndarray | None = None   # (n_clusters,) bool: cluster state == "new"


def _rep_median(xs, ys, starts, ends):
    """Index (into the sorted arrays) of the row nearest the median position of each run."""
    import numba

    @numba.njit(parallel=True, cache=False)
    def run(xs, ys, starts, ends, out):
        for i in numba.prange(len(starts)):
            a, b = starts[i], ends[i]
            mx = np.median(xs[a:b]); my = np.median(ys[a:b])
            best = a; bd = 1e30
            for j in range(a, b):
                d = (xs[j] - mx) ** 2 + (ys[j] - my) ** 2
                if d < bd:
                    bd = d; best = j
            out[i] = best
    out = np.empty(len(starts), np.int64); run(xs, ys, starts.astype(np.int64), ends.astype(np.int64), out); return out


def build_tree(rows: Rows, leaf_max: int, max_depth: int, n_coll: int):
    """Sort rows into curve order and describe every tree cell at every depth."""
    xy = np.asarray(rows.xy, np.float64); n = len(xy)
    assert (xy >= 0).all() and (xy < 1).all(), 'positions must be inside the unit square'
    qx = np.minimum((xy[:, 0] * (1 << Q)).astype(np.int64), (1 << Q) - 1)
    qy = np.minimum((xy[:, 1] * (1 << Q)).astype(np.int64), (1 << Q) - 1)
    m = morton(qx, qy); order = np.argsort(m, kind='stable'); m = m[order]
    log(f'tree: sorted {n:,} rows')
    ld = np.full(n, max_depth, np.int8); unset = np.ones(n, bool)
    for d in range(max_depth + 1):
        k = m >> np.uint64(2 * (Q - d))
        st = np.flatnonzero(np.r_[True, k[1:] != k[:-1]]); cnt = np.diff(np.r_[st, n])
        small = np.repeat(cnt <= leaf_max, cnt) & unset
        ld[small] = d; unset &= ~small
    xs = xy[order, 0].copy(); ys = xy[order, 1].copy(); coll = np.asarray(rows.coll, np.uint8)[order]
    clu = np.asarray(rows.cluster, np.uint16)[order]; ref = np.asarray(rows.ref, np.uint32)[order]
    newc = rows.new_cluster
    levels = []
    for d in range(max_depth + 1):
        inside = np.flatnonzero(ld >= d)                      # rows in tree cells at depth d (in curve order)
        k = m[inside] >> np.uint64(2 * (Q - d))
        cut = np.r_[True, k[1:] != k[:-1]]; st = np.flatnonzero(cut); en = np.r_[st[1:], len(inside)]
        cnt = en - st; key = k[st]
        a, b = inside[st], inside[en - 1] + 1                 # cells are contiguous in the sorted arrays
        assert (b - a == cnt).all()
        rep = _rep_median(xs, ys, a, b)
        cc = np.zeros((len(st), n_coll), np.int64)
        oh = coll[inside]
        for c in range(n_coll):
            cc[:, c] = np.add.reduceat((oh == c).astype(np.int64), st) if len(st) else 0
        leaf = ld[a] == d
        cx, cy = demorton(key)
        lev = dict(depth=d, key=key, x=cx.astype(np.uint32), y=cy.astype(np.uint32), a=a, b=b, count=cnt.astype(np.uint32),
                   leaf=leaf, rep=rep, rep_ref=ref[rep], cluster=clu[rep], coll=cc.argmax(1).astype(np.uint8),
                   arrival=np.clip(np.round(255 * (cnt - cc[:, 0]) / np.maximum(cnt, 1)), 0, 255).astype(np.uint8),
                   in_new=(newc[clu[rep]] if newc is not None else np.zeros(len(st), bool)))
        levels.append(lev)
        log(f'tree: depth {d}: {len(st):,} cells, {int(leaf.sum()):,} leaves, {int(cnt[leaf].sum()):,} rows in leaves')
    return dict(order=order, m=m, ld=ld, xs=xs, ys=ys, coll=coll, clu=clu, ref=ref, levels=levels, n=n)


# ------------------------------------------------------------------ leaves
def write_leaves(out: Path, T, max_depth: int):
    n = T['n']; m = T['m']; ld = T['ld'].astype(np.int64)
    # each row's leaf key and its start on the full-depth curve
    lk = (m >> (np.uint64(2) * (np.uint64(Q) - ld.astype(np.uint64))))
    lkey = (ld.astype(np.uint64) << np.uint64(56)) | lk
    st = np.flatnonzero(np.r_[True, lkey[1:] != lkey[:-1]])
    keys = lkey[st]; dep = ld[st]
    start = lk[st] << (np.uint64(2) * (np.uint64(max_depth) - dep.astype(np.uint64)))
    assert (np.diff(start.astype(np.int64)) > 0).all(), 'leaves must be in curve order'
    idx = np.r_[st, n].astype(np.uint64) * np.uint64(12)
    # per-row record: u32 ref, u16 x, u16 y (inside the leaf square), u8 collection, u8 reserved, u16 cluster
    scale = (np.uint64(1) << ld.astype(np.uint64)).astype(np.float64)
    lx, ly = demorton(lk)
    fx = np.clip(np.floor((T['xs'] * scale - lx.astype(np.float64)) * 65536), 0, 65535).astype('<u2')
    fy = np.clip(np.floor((T['ys'] * scale - ly.astype(np.float64)) * 65536), 0, 65535).astype('<u2')
    rec = np.zeros(n, dtype=[('ref', '<u4'), ('x', '<u2'), ('y', '<u2'), ('coll', 'u1'), ('res', 'u1'), ('cluster', '<u2')])
    rec['ref'] = T['ref']; rec['x'] = fx; rec['y'] = fy; rec['coll'] = T['coll']; rec['cluster'] = T['clu']
    assert rec.itemsize == 12
    rec.tofile(out / 'leaves.bin'); idx.astype('<u8').tofile(out / 'leaves.idx')
    keys.astype('<u8').tofile(out / 'leaves.keys.u64'); start.astype('<u8').tofile(out / 'leaves.start.u64')
    sizes = np.diff(np.r_[st, n])
    return dict(leaves=int(len(st)), leaf_rows_median=float(np.median(sizes)), leaf_rows_p95=float(np.percentile(sizes, 95)),
                leaf_rows_max=int(sizes.max()))


# ------------------------------------------------------------------ tiles
TREC = np.dtype([('depth', 'u1'), ('flags', 'u1'), ('cluster', '<u2'), ('x', '<u4'), ('y', '<u4'), ('count', '<u4'),
                 ('rep_ref', '<u4'), ('coll', 'u1'), ('arrival', 'u1'), ('res', '<u2')])
assert TREC.itemsize == 24

_W: dict = {}


def _cover(im, px):
    from PIL import Image
    w, h = im.size; s = min(w, h)
    return im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)).resize((px, px), Image.Resampling.LANCZOS)


def _tile_job(job):
    from PIL import Image
    z, tx, ty, recs = job
    out = _W['out']; rd = _W['reader']; q = _W['quality']
    img = Image.new('RGBA', (TILE_PX, TILE_PX), (0, 0, 0, 0)); missing = 0
    for r in recs:
        d = int(r['depth']); span = 1 << (d - z); px = TILE_PX // span
        ox = int(r['x']) - tx * span; oy = int(r['y']) - ty * span
        b = rd.read(int(r['rep_ref']))
        if not b:
            missing += 1; continue
        im = _cover(Image.open(io.BytesIO(b)).convert('RGB'), px)
        img.paste(im, (ox * px, oy * px))
    p = out / 'tiles' / str(z) / str(tx); p.mkdir(parents=True, exist_ok=True)
    img.save(p / f'{ty}.webp', 'WEBP', quality=q, method=4)
    recs.tofile(p / f'{ty}.bin')
    return len(recs), missing


def _tile_records(T, z: int):
    """Records drawn in tiles at depth z: tree cells at z+3, and leaves at z..z+2; with their tile coordinates."""
    parts = []
    for d in range(z, min(z + TILE_SPAN, len(T['levels']) - 1) + 1):
        L = T['levels'][d]
        sel = np.ones(len(L['key']), bool) if d == z + TILE_SPAN else L['leaf']
        if not sel.any():
            continue
        r = np.zeros(int(sel.sum()), TREC)
        r['depth'] = d; r['flags'] = (L['leaf'][sel] * 1) | ((L['arrival'][sel] > 0) * 2) | (L['in_new'][sel] * 4)
        r['cluster'] = L['cluster'][sel]; r['x'] = L['x'][sel]; r['y'] = L['y'][sel]; r['count'] = L['count'][sel]
        r['rep_ref'] = L['rep_ref'][sel]; r['coll'] = L['coll'][sel]; r['arrival'] = L['arrival'][sel]
        tkey = L['key'][sel] >> np.uint64(2 * (d - z))
        parts.append((tkey, r))
    tk = np.concatenate([p[0] for p in parts]); rr = np.concatenate([p[1] for p in parts])
    o = np.argsort(tk, kind='stable'); return tk[o], rr[o]


def write_tiles(out: Path, T, max_depth: int, stores: list[dict], workers: int = 20, quality: int = 72):
    _W.update(out=out, reader=ThumbReader(stores), quality=quality)
    stats = []
    for z in range(0, max_depth - TILE_SPAN + 1):
        tk, rr = _tile_records(T, z)
        st = np.flatnonzero(np.r_[True, tk[1:] != tk[:-1]]); en = np.r_[st[1:], len(tk)]
        txs, tys = demorton(tk[st])
        jobs = [(z, int(txs[i]), int(tys[i]), rr[st[i]:en[i]]) for i in range(len(st))]
        t = time.monotonic(); n_rec = miss = 0
        with get_context('fork').Pool(workers) as pool:
            for a, b in pool.imap_unordered(_tile_job, jobs, chunksize=8):
                n_rec += a; miss += b
        stats.append(dict(z=z, tiles=len(jobs), records=n_rec, missing_thumbs=miss, seconds=round(time.monotonic() - t, 1)))
        log(f'tiles: z={z}: {len(jobs):,} tiles, {n_rec:,} records, {miss} missing thumbnails ({time.monotonic() - t:.0f}s)')
    return stats


# ------------------------------------------------------------------ overview
def write_overview(out: Path, xy: np.ndarray, coll: np.ndarray, px: int = 2048):
    from PIL import Image
    ix = np.minimum((xy[:, 0] * px).astype(np.int64), px - 1); iy = np.minimum((xy[:, 1] * px).astype(np.int64), px - 1)
    flat = iy * px + ix
    cnt = np.bincount(flat, minlength=px * px).astype(np.float64)
    arr = np.bincount(flat, weights=(coll > 0).astype(np.float64), minlength=px * px)
    nz = cnt > 0; v = np.zeros_like(cnt)
    ref = np.log1p(np.percentile(cnt[nz], 99.5)) if nz.any() else 1.0
    v[nz] = 0.18 + 0.82 * np.clip(np.log1p(cnt[nz]) / ref, 0, 1)
    share = np.divide(arr, cnt, out=np.zeros_like(cnt), where=nz)
    # brightness = count; arrivals tinted warm so the islands read on the overview
    r = v * (0.85 + 0.15 * share); g = v * (0.88 - 0.25 * share); b = v * (0.95 - 0.55 * share)
    rgba = np.zeros((px * px, 4), np.uint8)
    rgba[:, 0] = np.clip(r * 255, 0, 255); rgba[:, 1] = np.clip(g * 255, 0, 255); rgba[:, 2] = np.clip(b * 255, 0, 255)
    rgba[:, 3] = np.where(nz, 255, 0)
    Image.fromarray(rgba.reshape(px, px, 4), 'RGBA').save(out / 'overview.webp', 'WEBP', quality=85, method=4)
    return dict(px=px, occupied_pixels_share=round(float(nz.mean()), 4))


# ------------------------------------------------------------------ everything
def level_stats(T, leaf_max: int, max_depth: int):
    """Per depth: cells, leaves, rows in leaves, share of the unit square that holds rows, and the over-full leaves."""
    out = []
    for d, L in enumerate(T['levels']):
        leaf = L['leaf']
        occ_cells = len(L['key'])                     # tree cells at d with rows
        # share of the square holding rows at depth d: all non-empty cells at depth d (tree or not)
        k = T['m'] >> np.uint64(2 * (Q - d)); nonempty = int(np.count_nonzero(np.r_[True, k[1:] != k[:-1]]))
        rec = dict(depth=d, cells=int(occ_cells), leaves=int(leaf.sum()), rows_in_leaves=int(L['count'][leaf].sum()),
                   nonempty_cells=nonempty, occupied_share=round(nonempty / float(4 ** d), 6))
        if d == max_depth:
            over = leaf & (L['count'] > leaf_max)
            rec['overfull_leaves'] = int(over.sum()); rec['rows_in_overfull_leaves'] = int(L['count'][over].sum())
            rec['largest_leaf'] = int(L['count'].max()) if len(L['count']) else 0
        out.append(rec)
    return out


def write_bundle(out: Path, rows: Rows, clusters: list[dict], collections: list[dict], stores: list[dict], *, name: str,
                 leaf_max: int = 64, max_depth: int = 12, scores: dict | None = None, built: dict | None = None,
                 readme_extra: str = '', workers: int = 20, frame: dict | None = None, skip_tiles: bool = False):
    out = Path(out); out.mkdir(parents=True, exist_ok=True); t0 = time.monotonic()
    n_coll = max(int(np.asarray(rows.coll).max()) + 1, len(collections))
    T = build_tree(rows, leaf_max, max_depth, n_coll)
    lv = level_stats(T, leaf_max, max_depth)
    leaf_info = write_leaves(out, T, max_depth); log('leaves written', leaf_info)
    ov = write_overview(out, np.asarray(rows.xy), np.asarray(rows.coll)); log('overview written', ov)
    (out / 'clusters.json').write_text(json.dumps(clusters, separators=(',', ':')))
    tile_stats = [] if skip_tiles else write_tiles(out, T, max_depth, stores, workers=workers)
    # depth distribution of rows by leaf depth
    dd = np.bincount(T['ld'].astype(np.int64), minlength=max_depth + 1)
    man = {
        'format': 'map2d-1', 'name': name, 'n_rows': int(T['n']), 'max_depth': int(max_depth), 'leaf_max': int(leaf_max),
        'tile_cells': 1 << TILE_SPAN, 'thumb_px': CELL_PX, 'tile_px': TILE_PX, 'quant_bits': Q,
        'collections': collections, 'thumb_stores': {
            'ref': 'u32: store = ref >>> 28; store 0 (sharded): shard = (ref >>> 14) & 0x3FFF, row = ref & 0x3FFF; '
                   'store s > 0 (single): row = ref & 0x0FFFFFFF. Bytes of a thumbnail = blob[offsets[row] .. offsets[row+1]) '
                   'where offsets is a little-endian u64 array (n+1) read by range request (16 bytes at row*8).',
            'stores': public_stores(stores)},
        'levels': lv, 'leaves': leaf_info, 'rows_by_leaf_depth': [int(x) for x in dd], 'overview': ov,
        'tiles': tile_stats, 'n_clusters': len(clusters), 'frame': frame or {}, 'scores': scores or {},
        'built': {**(built or {}), 'utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'seconds': round(time.monotonic() - t0, 1)},
    }
    (out / 'manifest.json').write_text(json.dumps(man, indent=1))
    import gzip
    for f in ('manifest.json', 'clusters.json'):
        (out / (f + '.gz')).write_bytes(gzip.compress((out / f).read_bytes(), 9))
    write_readme(out, man, readme_extra)
    log(f'bundle {name} written in {time.monotonic() - t0:.0f}s')
    return man, T


def write_readme(out: Path, man: dict, extra: str = ''):
    lv = '\n'.join(f"| {l['depth']} | {l['cells']:,} | {l['leaves']:,} | {l['rows_in_leaves']:,} | {l['occupied_share']:.4f} |" for l in man['levels'])
    txt = f"""# {man['name']} (map2d-1)

{extra}

Format `map2d-1` as specified in `latent-hunt-lab/studies/map2d/BRIEF.md` with the changes in `CONTRACT-CHANGES.md`. This
file is the final word on what was built. Built by `latent-hunt-lab/pipeline/map2d/bundle.py`; command and time in
`manifest.json` → `built`.

- rows: {man['n_rows']:,}; max_depth {man['max_depth']}; leaf_max {man['leaf_max']}; clusters {man['n_clusters']:,};
  leaves {man['leaves']['leaves']:,} (median {man['leaves']['leaf_rows_median']:.0f} rows, largest {man['leaves']['leaf_rows_max']:,}).
- coordinates: unit square, x right, y down, quantised to 16 bits per axis. Cell (d, x, y) holds rows with
  floor(px * 2^d) == x and floor(py * 2^d) == y. Morton code at depth d: x in the even bits, y in the odd bits.
- tree: a cell is in the tree when its parent holds more than leaf_max rows; a tree cell is a leaf when it holds at most
  leaf_max rows or is at max_depth (those can be over-full: `levels[max_depth].rows_in_overfull_leaves`).
- `tiles/{{z}}/{{x}}/{{y}}.webp` (512 px RGBA, transparent where empty) and `.bin` (24-byte records, little-endian:
  u8 depth, u8 flags (1 leaf, 2 holds arrivals, 4 representative row is in a new cluster), u16 cluster (of the
  representative row), u32 x, u32 y (at the record's own depth), u32 count, u32 rep_ref, u8 dominant collection,
  u8 arrival share 0..255, u16 reserved). A tile exists for every tree cell at z = 0..max_depth-3 (so a leaf cell at
  depth z has a tile of its own, drawn as one picture). Records: every tree cell at depth z+3 under the tile, and every
  leaf at depth z..z+2 under it (drawn once, scaled to its square). Representative = the row nearest the cell's median
  position.
- `leaves.idx` (u64, leaves+1: byte offsets into `leaves.bin`), `leaves.keys.u64` (depth << 56 | morton at that depth),
  `leaves.start.u64` (added: morton << 2*(max_depth - depth), strictly increasing, for binary search), `leaves.bin`
  (12 bytes per row: u32 ref, u16 x, u16 y inside the leaf square 0..65535, u8 collection, u8 reserved, u16 cluster).
  Leaves are in curve order, which is also the order of `leaves.start.u64`.
- `overview.webp`: {man['overview']['px']} px, brightness = log count per pixel, warm tint = share of arrivals,
  transparent where empty.
- `clusters.json`: array of {{id, name, name_overlap, name_from, n, cx, cy, state, collection_mix, polygon, rep, ...}}; see
  the CONTRACT-CHANGES entry for the extra fields.
- refs: {man['thumb_stores']['ref']}

| depth | tree cells | leaves | rows in leaves | share of square holding rows |
| --- | --- | --- | --- | --- |
{lv}
"""
    (out / 'README.md').write_text(txt)
