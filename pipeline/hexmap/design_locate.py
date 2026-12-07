"""Work locator (`work-locate-1`): work id -> cell, for the page's paper search, in `baked/work_locate/`.

    python -m hexmap.design locate <bundle dir>            # build it (members must hold every row)
    python -m hexmap.design locate-register <bundle dir>   # only name an existing baked/work_locate/ in the manifest

Needs `manifest.baked.ids` (a u40 work id per member, members order) and members that hold every row. Every nonzero
work id, sorted, with its cell; 12-byte records (u40 id, u24 cell, i16 q, i16 r) in blocks of 2,048, `blocks.u64` =
each block's first id, shards of 8,192 blocks (192 MiB). The page reads index.json and blocks.u64 whole, then one
24 KiB range per block it needs (visualizer/hexmap/search.js). Format: docs/hexmap-format.md, "Work locator".
Writes baked/work_locate/ (files under temporary names, then renamed) and the manifest keys baked.work_locate and
baked.present.gz entries for its two whole-fetched files, re-reading the manifest just before writing.
"""
from __future__ import annotations

import gzip, json, os, time
from pathlib import Path

import numpy as np

from .design import Bundle, write_atomic, log

BR, SB, RB = 2048, 8192, 12


def member_ids(b: Bundle):
    I = b.man['baked']['ids']; rb = I.get('record_bytes', 5); parts = []
    for s in I['shards']:
        parts.append(np.fromfile(b.dir / s['file'], np.uint8))
    raw = np.concatenate(parts); n = raw.size // rb; raw = raw[:n * rb].reshape(n, rb)
    wid = np.zeros(n, np.uint64)
    for k in range(rb):
        wid |= raw[:, k].astype(np.uint64) << np.uint64(8 * k)
    return wid


def locate(b: Bundle):
    t0 = time.monotonic(); man = b.man
    assert 'ids' in man['baked'], f'{b.dir.name}: no manifest.baked.ids (per-member work ids)'
    wid = member_ids(b); idx = np.fromfile(b.dir / 'members.idx', '<u8') // 8
    assert int(idx[-1]) == len(wid), (int(idx[-1]), len(wid))
    assert len(wid) == int(man['n_rows']), f'members hold {len(wid):,} of {int(man["n_rows"]):,} rows: a locator from a sample would miss works'
    counts = np.diff(idx).astype(np.int64); cell = np.repeat(np.arange(len(counts), dtype=np.uint32), counts)
    order = np.argsort(wid, kind='stable'); wid = wid[order]; cell = cell[order]; del order
    nz = wid > 0; zero = int((~nz).sum()); wid = wid[nz]; cell = cell[nz]
    same = wid[1:] == wid[:-1]; dup = int(same.sum())
    dup_cells = int((same & (cell[1:] != cell[:-1])).sum())
    if dup:                       # one record per work: the first member's cell (the page's binary search can land on any copy)
        keep = np.r_[True, ~same]; wid = wid[keep]; cell = cell[keep]
    N = len(wid); rec = np.zeros((N, RB), np.uint8)
    for k in range(5):
        rec[:, k] = (wid >> np.uint64(8 * k)) & np.uint64(255)
    for k in range(3):
        rec[:, 5 + k] = (cell >> np.uint32(8 * k)) & np.uint32(255)
    q = b.c['q'].astype('<i2'); r = b.c['r'].astype('<i2')
    rec[:, 8:10] = q[cell].view(np.uint8).reshape(-1, 2); rec[:, 10:12] = r[cell].view(np.uint8).reshape(-1, 2)
    out = b.dir / 'baked' / 'work_locate'; out.mkdir(parents=True, exist_ok=True); nb = (N + BR - 1) // BR; shards = []
    for s in range((nb + SB - 1) // SB):
        a, z = s * SB * BR, min(N, (s + 1) * SB * BR); f = f's{s}.bin'
        write_atomic(out / f, rec[a:z].tobytes())
        shards.append(dict(file=f'baked/work_locate/{f}', bytes=int((z - a) * RB), block_start=s * SB, blocks=int((z - a + BR - 1) // BR), records=int(z - a)))
    blocks = wid[::BR].astype('<u8').tobytes(); write_atomic(out / 'blocks.u64', blocks); write_atomic(out / 'blocks.u64.gz', gzip.compress(blocks, 6, mtime=0))
    index = dict(version='work-locate-1', n_works=int(N), record_bytes=RB, block_records=BR, block_bytes=BR * RB, n_blocks=int(nb),
                 min_work_id=int(wid[0]), max_work_id=int(wid[-1]), blocks_file='baked/work_locate/blocks.u64', shards=shards,
                 duplicates=dict(member_ids_repeated=dup, in_another_cell=dup_cells, zero_ids=zero, rule='one record per work id: the cell of its first member'),
                 source=dict(bundle=man.get('name'), n_rows=int(man['n_rows'])))
    raw = json.dumps(index, indent=1).encode(); write_atomic(out / 'index.json', raw); write_atomic(out / 'index.json.gz', gzip.compress(raw, 9, mtime=0))
    # manifest: baked.work_locate (where the page looks) and the two .gz copies in baked.present.gz; nothing else
    mp = b.dir / 'manifest.json'; m2 = json.loads(mp.read_text())
    m2['baked']['work_locate'] = 'baked/work_locate/index.json'
    g = set(m2['baked'].get('present', {}).get('gz', [])); g.update(['baked/work_locate/index.json', 'baked/work_locate/blocks.u64'])
    m2.setdefault('baked', {}).setdefault('present', {})['gz'] = sorted(g)
    txt = json.dumps(m2, indent=1); write_atomic(mp, txt.encode()); write_atomic(b.dir / 'manifest.json.gz', gzip.compress(txt.encode(), 9))
    size = sum(p.stat().st_size for p in out.iterdir() if p.is_file())
    log(f'{b.dir.name}: work locator {N:,} works ({dup:,} repeated member ids, {dup_cells:,} in another cell, {zero:,} zero), '
        f'{nb:,} blocks, {len(shards)} shards, {size / 2**20:.0f} MiB, {time.monotonic() - t0:.0f} s')
    return index


def register(b: Bundle):
    """name an existing baked/work_locate/index.json in manifest.baked.work_locate (re-read, only that key, atomic)"""
    I = json.loads((b.dir / 'baked' / 'work_locate' / 'index.json').read_text())
    for s in I['shards']:
        assert (b.dir / s['file']).stat().st_size == s['bytes'] <= 256 * 2**20, s
    assert (b.dir / I['blocks_file']).stat().st_size == 8 * I['n_blocks']
    mp = b.dir / 'manifest.json'; m2 = json.loads(mp.read_text()); m2['baked']['work_locate'] = 'baked/work_locate/index.json'
    txt = json.dumps(m2, indent=1); write_atomic(mp, txt.encode()); write_atomic(b.dir / 'manifest.json.gz', gzip.compress(txt.encode(), 9))
    log(f'{b.dir.name}: manifest.baked.work_locate = baked/work_locate/index.json ({I["n_works"]:,} works)')


def lookup(b: Bundle, ids):
    """the page's algorithm (search.js): binary search blocks.u64, read one block, binary search it"""
    I = json.loads((b.dir / 'baked' / 'work_locate' / 'index.json').read_text())
    first = np.fromfile(b.dir / I['blocks_file'], '<u8'); out = {}
    for w in ids:
        bi = int(np.searchsorted(first, np.uint64(w), 'right')) - 1
        if bi < 0:
            continue
        sh = next(s for s in I['shards'] if s['block_start'] <= bi < s['block_start'] + s['blocks'])
        with open(b.dir / sh['file'], 'rb') as f:
            f.seek((bi - sh['block_start']) * I['block_bytes']); buf = np.frombuffer(f.read(I['block_bytes']), np.uint8)
        rec = buf.reshape(-1, RB); ws = np.zeros(len(rec), np.uint64)
        for k in range(5):
            ws |= rec[:, k].astype(np.uint64) << np.uint64(8 * k)
        j = int(np.searchsorted(ws, np.uint64(w)))
        if j < len(ws) and ws[j] == w:
            out[int(w)] = int(rec[j, 5]) | int(rec[j, 6]) << 8 | int(rec[j, 7]) << 16
    return out


def check(b: Bundle, n=200, seed=0):
    """n random members: the locator gives the cell whose member list holds them"""
    rng = np.random.default_rng(seed); wid = member_ids(b); idx = np.fromfile(b.dir / 'members.idx', '<u8') // 8
    pick = rng.choice(len(wid), n, replace=False); cells = np.searchsorted(idx, pick, 'right') - 1
    got = lookup(b, [int(wid[i]) for i in pick]); ok = same_cell = 0
    for i, c in zip(pick, cells):
        w = int(wid[i]); gc = got.get(w)
        if gc is None:
            continue
        ok += int(w in set(wid[idx[gc]:idx[gc + 1]].tolist())); same_cell += int(gc == c)
    return dict(sampled=n, found=len(got), listed_by_located_cell=ok, same_cell_as_member=same_cell)
