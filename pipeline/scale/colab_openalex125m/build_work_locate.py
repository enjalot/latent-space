"""Build sharded sorted OpenAlex work_id -> (cell_id, q, r) lookup files for fast HTTP Range search.

Each record is 12 bytes (little-endian, packed, unaligned-safe):
  bytes 0..3 : uint32  work_id low 32 bits
  byte  4    : uint8   work_id high 8 bits  (uint40, covers up to 1.099e12; OpenAlex max ~7.2e9)
  bytes 5..7 : uint24  cell_id              (covers up to 16.7M cells; openalex125m has 1,048,508)
  bytes 8..9 : int16   q                    (hex axial coordinate)
  bytes 10..11: int16  r                    (hex axial coordinate)

Records are sorted strictly ascending by work_id and divided into fixed blocks of BLOCK_RECORDS (2,048)
records (24,576 bytes/block). Shards are exact multiples of the block size (<= 200 MiB each so every
bundle file stays well under 256 MiB and NO block ever straddles a shard boundary).

Outputs in <bundle>/baked/work_locate/:
  - s0.bin .. sN.bin      : sharded sorted 12-byte records
  - blocks.u64(.gz)       : uint64 LE first work_id of each block (for O(log B) binary search)
  - index.json(.gz)       : metadata, shard layout, record/block sizes

Also registers `baked.work_locate` and `search` metadata + ScienceMadeReadable / OpenAlex credits
in <bundle>/manifest.json and refreshes `baked.present.gz`.
"""
import argparse, gzip, json, math, sys, time
from pathlib import Path
import numpy as np

BLOCK_RECORDS = 2048
RECORD_BYTES = 12
BLOCK_BYTES = BLOCK_RECORDS * RECORD_BYTES          # 24,576 bytes (24 KiB)
MAX_SHARD_BLOCKS = 8192                             # 8,192 * 24 KiB = 192 MiB (< 256 MiB verify cap)


def build(bdir: Path, work_ids_path: Path, top15_path: Path, layout_path: Path):
    t0 = time.monotonic()
    out = bdir / 'baked' / 'work_locate'
    out.mkdir(parents=True, exist_ok=True)

    print(f'[1/5] Loading inputs ({work_ids_path.name}, {top15_path.name}, {layout_path.name})...', flush=True)
    work_ids = np.load(work_ids_path, mmap_mode='r')
    top15 = np.load(top15_path, mmap_mode='r')
    lay = np.load(layout_path)
    cell_of_cent = np.asarray(lay['cell_of_cent'], dtype=np.int32)
    cq = np.asarray(lay['cq'], dtype=np.int16)
    cr = np.asarray(lay['cr'], dtype=np.int16)

    n = len(work_ids)
    assert len(top15) == n, f'length mismatch: work_ids={n}, top15={len(top15)}'
    cbin = np.fromfile(bdir / 'cells.bin', np.dtype([('q', '<i2'), ('r', '<i2'), ('rest', 'V16')]))
    assert len(cbin) == len(cq) and np.array_equal(cbin['q'], cq) and np.array_equal(cbin['r'], cr), \
        'layout.npz cq/cr does not match bundle cells.bin'

    max_wid = int(work_ids.max())
    assert max_wid < (1 << 40), f'work_id {max_wid} exceeds uint40'
    assert len(cq) < (1 << 24), f'n_cells {len(cq)} exceeds uint24'

    print(f'[2/5] Computing row -> cell_id for {n:,} works & sorting by work_id...', flush=True)
    t1 = time.monotonic()
    # Read work_ids into contiguous u64 array and argsort
    w = np.array(work_ids, dtype=np.uint64)
    order = np.argsort(w, kind='quicksort')
    w_sorted = w[order]
    del w
    # Map top15[:, 0] -> cell_id in sorted work_id order (chunked to keep peak RAM low)
    top0 = np.empty(n, dtype=np.int32)
    CHUNK = 10_000_000
    for s in range(0, n, CHUNK):
        e = min(n, s + CHUNK)
        top0[s:e] = top15[s:e, 0]
    row_cell = cell_of_cent[top0]
    del top0
    assert int(row_cell.min()) >= 0 and int(row_cell.max()) < len(cq), 'invalid cell_id'
    c_sorted = row_cell[order].astype(np.uint32)
    del row_cell, order
    print(f'      sorted in {time.monotonic() - t1:.1f}s (min W{int(w_sorted[0])}, max W{int(w_sorted[-1])})', flush=True)

    n_blocks = math.ceil(n / BLOCK_RECORDS)
    first_wids = w_sorted[::BLOCK_RECORDS].copy()
    assert len(first_wids) == n_blocks

    print(f'[3/5] Writing {n_blocks:,} blocks ({BLOCK_BYTES:,} B/block) across shards (<= {MAX_SHARD_BLOCKS * BLOCK_BYTES / 2**20:.0f} MiB each)...', flush=True)
    t2 = time.monotonic()
    # Remove any old shard files
    for old in out.glob('s*.bin'):
        old.unlink()

    rec_dt = np.dtype([
        ('w_lo', '<u4'),
        ('w_hi', 'u1'),
        ('c_b0', 'u1'),
        ('c_b1', 'u1'),
        ('c_b2', 'u1'),
        ('q', '<i2'),
        ('r', '<i2'),
    ])
    assert rec_dt.itemsize == RECORD_BYTES

    shards = []
    b_start = 0
    si = 0
    while b_start < n_blocks:
        b_end = min(n_blocks, b_start + MAX_SHARD_BLOCKS)
        r_start = b_start * BLOCK_RECORDS
        r_end = min(n, b_end * BLOCK_RECORDS)
        cnt = r_end - r_start

        buf = np.empty(cnt, dtype=rec_dt)
        ws = w_sorted[r_start:r_end]
        cs = c_sorted[r_start:r_end]
        buf['w_lo'] = (ws & np.uint64(0xFFFFFFFF)).astype(np.uint32)
        buf['w_hi'] = (ws >> np.uint64(32)).astype(np.uint8)
        buf['c_b0'] = (cs & np.uint32(0xFF)).astype(np.uint8)
        buf['c_b1'] = ((cs >> np.uint32(8)) & np.uint32(0xFF)).astype(np.uint8)
        buf['c_b2'] = ((cs >> np.uint32(16)) & np.uint32(0xFF)).astype(np.uint8)
        buf['q'] = cq[cs]
        buf['r'] = cr[cs]

        fname = f's{si}.bin'
        spath = out / fname
        buf.tofile(spath)
        fsize = spath.stat().st_size
        shards.append(dict(
            file=f'baked/work_locate/{fname}',
            bytes=int(fsize),
            block_start=int(b_start),
            blocks=int(b_end - b_start),
            records=int(cnt),
        ))
        print(f'      wrote {fname}: {cnt:,} works ({b_end - b_start:,} blocks, {fsize / 2**20:.1f} MiB)', flush=True)
        b_start = b_end
        si += 1

    print(f'      shards written in {time.monotonic() - t2:.1f}s', flush=True)

    print('[4/5] Writing blocks.u64(.gz) & index.json(.gz) and self-verifying random lookups...', flush=True)
    b_raw = first_wids.astype('<u8').tobytes()
    (out / 'blocks.u64').write_bytes(b_raw)
    (out / 'blocks.u64.gz').write_bytes(gzip.compress(b_raw, compresslevel=9))

    idx = dict(
        version='work-locate-1',
        n_works=int(n),
        record_bytes=RECORD_BYTES,
        block_records=BLOCK_RECORDS,
        block_bytes=BLOCK_BYTES,
        n_blocks=int(n_blocks),
        min_work_id=int(w_sorted[0]),
        max_work_id=int(w_sorted[-1]),
        blocks_file='baked/work_locate/blocks.u64',
        shards=shards,
    )
    idx_bytes = json.dumps(idx, separators=(',', ':')).encode()
    (out / 'index.json').write_bytes(idx_bytes)
    (out / 'index.json.gz').write_bytes(gzip.compress(idx_bytes, compresslevel=9))

    # Self-verify 200 random records via exact block binary search from disk
    rng = np.random.default_rng(42)
    sample_i = rng.integers(0, n, size=200)
    for ii in sample_i:
        wid = int(w_sorted[ii])
        exp_c = int(c_sorted[ii])
        exp_q = int(cq[exp_c])
        exp_r = int(cr[exp_c])
        bi = int(np.searchsorted(first_wids, np.uint64(wid), side='right')) - 1
        assert 0 <= bi < n_blocks
        sh = next(s for s in shards if s['block_start'] <= bi < s['block_start'] + s['blocks'])
        off = (bi - sh['block_start']) * BLOCK_BYTES
        length = min(BLOCK_BYTES, sh['bytes'] - off)
        with open(bdir / sh['file'], 'rb') as fp:
            fp.seek(off)
            raw = fp.read(length)
        arr = np.frombuffer(raw, dtype=rec_dt)
        wids = arr['w_lo'].astype(np.uint64) | (arr['w_hi'].astype(np.uint64) << np.uint64(32))
        pos = int(np.searchsorted(wids, np.uint64(wid)))
        assert pos < len(wids) and int(wids[pos]) == wid
        got_c = int(arr['c_b0'][pos]) | (int(arr['c_b1'][pos]) << 8) | (int(arr['c_b2'][pos]) << 16)
        assert got_c == exp_c and int(arr['q'][pos]) == exp_q and int(arr['r'][pos]) == exp_r
    print('      200/200 random disk-range lookups verified exact!', flush=True)

    print('[5/5] Updating manifest.json (baked.work_locate, search config, credits, present.gz)...', flush=True)
    man_path = bdir / 'manifest.json'
    man = json.loads(man_path.read_text())
    man['baked']['work_locate'] = 'baked/work_locate/index.json'
    man['search'] = {
        'provider': 'smr',
        'smr_base': 'https://api.sciencemadereadable.com/api/data',
        'smr_home': 'https://sciencemadereadable.com',
        'smr_ask': 'https://ask.sciencemadereadable.com',
        'openalex_base': 'https://api.openalex.org',
        'openalex_home': 'https://openalex.org',
        'default_k': 50,
    }
    man['search_credits'] = [
        {
            'name': 'ScienceMadeReadable (Ask Science)',
            'description': 'Semantic and keyword paper search, similar-paper lookup, and field maps over OpenAlex + DenseOn.',
            'credit': 'Built and operated by Maxime Rivest (free public API, 30 req/min per IP).',
            'home': 'https://sciencemadereadable.com',
            'api': 'https://ask.sciencemadereadable.com',
        },
        {
            'name': 'OpenAlex API',
            'description': 'Open scholarly metadata catalog and automatic fallback search index.',
            'licence': 'CC0',
            'credit': 'OurResearch / OpenAlex',
            'home': 'https://openalex.org',
        },
    ]
    man_path.write_text(json.dumps(man, indent=1))

    # Refresh baked.present.gz via hexmap.bake.index_bundle so index.json.gz & blocks.u64.gz are registered
    sys.path.insert(0, '/home/enjalot/code/latent-hunt-lab-text2d/pipeline')
    from hexmap.bake import index_bundle
    index_bundle(bdir)

    tot_mb = sum(s['bytes'] for s in shards) / 2**20
    gz_kb = (out / 'blocks.u64.gz').stat().st_size / 1024
    print(f'Done in {time.monotonic() - t0:.1f}s! {len(shards)} shards ({tot_mb:.1f} MiB total), blocks.u64.gz = {gz_kb:.1f} KiB', flush=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--bundle', type=Path, default=Path('/data2/hunt-lab/hexmap/openalex125m'))
    ap.add_argument('--work-ids', type=Path, default=Path('/data/openalex-denseon/20261012T073823Z/projection-cohort/work_ids.u64.npy'))
    ap.add_argument('--top15', type=Path, default=Path('/data2/hunt-lab/hexmap/build/openalex125m/map_v2_2d/top15.i32.npy'))
    ap.add_argument('--layout', type=Path, default=Path('/data2/hunt-lab/hexmap/build/openalex125m/base/layout.npz'))
    a = ap.parse_args()
    build(a.bundle, a.work_ids, a.top15, a.layout)
