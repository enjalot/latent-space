"""Build the exact 25-shard Phase 1 manifest + deterministic sample/eval indices on gsv.

Reads local projection-cohort and inventory.json (zero Colab CUs) so every Phase 1 shard
on Colab is self-contained, balanced (~5M rows / ~7.2 GiB), and cryptographically verified
against gsv's projection-cohort/complete.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np

INV_PATH = Path('/data/openalex-denseon/20261012T073823Z/inventory.json')
COHORT_DIR = Path('/data/openalex-denseon/20261012T073823Z/projection-cohort')


def sha256_bytes_view(arr: np.ndarray) -> str:
    h = hashlib.sha256()
    mv = memoryview(np.ascontiguousarray(arr)).cast('B')
    step = 64 * 1024 * 1024
    for a in range(0, len(mv), step):
        h.update(mv[a:a + step])
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='/tmp/openalex125m_meta')
    ap.add_argument('--n-shards', type=int, default=25)
    ap.add_argument('--sample-size', type=int, default=20_000_000)
    ap.add_argument('--eval-queries', type=int, default=4096)
    ap.add_argument('--upload-remote', default='')
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    inv = json.loads(INV_PATH.read_text())
    complete = json.loads((COHORT_DIR / 'complete.json').read_text())

    sr = np.load(COHORT_DIR / 'source_rows.u32.npy', mmap_mode='r')
    wid = np.load(COHORT_DIR / 'work_ids.u64.npy', mmap_mode='r')
    flg = np.load(COHORT_DIR / 'flags.u8.npy', mmap_mode='r')
    xy = np.load(COHORT_DIR / 'coordinates.f32.npy', mmap_mode='r')

    N = int(len(sr))
    assert N == 125_130_657 == int(complete['rows'])

    # Sort all 502 Parquet files by exact row_min (fixes year-directory ordering!)
    files = []
    for f in inv['files']:
        rmin = min(g['row_min'] for g in f['groups'])
        rmax = max(g['row_max'] for g in f['groups'])
        files.append((rmin, rmax, f['path'], int(f['rows']), int(f['size'])))
    files.sort()

    lo = np.searchsorted(sr, [x[0] for x in files], side='left')
    hi = np.searchsorted(sr, [x[1] for x in files], side='right')
    counts = (hi - lo).astype(np.int64)
    assert int(counts.sum()) == N
    assert bool(np.all(lo[1:] == hi[:-1]))

    # Deterministic 20M uniform sample of non-retracted works ((flags & 2) == 0)
    print('Generating deterministic sample_20m_idx and q4096_idx...', flush=True)
    non_retracted = np.flatnonzero((np.asarray(flg) & 2) == 0).astype(np.int64)
    rng_s = np.random.default_rng(42)
    sample_idx = np.sort(rng_s.choice(non_retracted, size=args.sample_size, replace=False)).astype(np.int64)
    np.save(out / 'sample_20m_idx.i64.npy', sample_idx)

    rng_q = np.random.default_rng(20261129)
    q4096_idx = np.sort(rng_q.choice(N, size=args.eval_queries, replace=False)).astype(np.int64)
    np.save(out / 'q4096_idx.i64.npy', q4096_idx)

    # Partition 502 files into args.n_shards balanced contiguous shards
    target = N / float(args.n_shards)
    raw_shards = []
    cur_files = []
    cur_start = 0
    cur_cnt = 0
    for i, (rmin, rmax, path, raw_rows, size) in enumerate(files):
        c = int(counts[i])
        if (
            cur_files
            and len(raw_shards) < args.n_shards - 1
            and cur_cnt + c > target * 1.04
            and cur_cnt >= target * 0.85
        ):
            raw_shards.append((cur_start, cur_start + cur_cnt, cur_files))
            cur_start += cur_cnt
            cur_files = []
            cur_cnt = 0
        cur_files.append({
            'path': path,
            'row_min': int(rmin),
            'row_max': int(rmax),
            'raw_rows': raw_rows,
            'searchable_rows': c,
            'size': size,
        })
        cur_cnt += c
    raw_shards.append((cur_start, cur_start + cur_cnt, cur_files))
    assert len(raw_shards) == args.n_shards

    shards_meta = []
    for s, (a, b, flist) in enumerate(raw_shards):
        s_lo = int(np.searchsorted(sample_idx, a, side='left'))
        s_hi = int(np.searchsorted(sample_idx, b, side='left'))
        q_lo = int(np.searchsorted(q4096_idx, a, side='left'))
        q_hi = int(np.searchsorted(q4096_idx, b, side='left'))
        shards_meta.append({
            'id': s,
            'start_row': int(a),
            'end_row': int(b),
            'n_rows': int(b - a),
            'n_files': len(flist),
            'sample_count': s_hi - s_lo,
            'q4096_count': q_hi - q_lo,
            'source_rows_sha256': sha256_bytes_view(sr[a:b]),
            'work_ids_sha256': sha256_bytes_view(wid[a:b]),
            'flags_sha256': sha256_bytes_view(flg[a:b]),
            'coords_sha256': sha256_bytes_view(xy[a:b]),
            'files': flist,
        })
        print(
            f'  shard {s:02d}: [{a:>10,d}, {b:>10,d}) n={b-a:>9,d} '
            f'sample={s_hi-s_lo:>7,d} q={q_hi-q_lo:>3d} files={len(flist):>2d}',
            flush=True,
        )

    manifest = {
        'schema': 'openalex-125m-colab-manifest-v1',
        'repo': inv['repo'],
        'revision': inv['revision'],
        'total_rows': N,
        'non_retracted_rows': int(len(non_retracted)),
        'sample_size': int(args.sample_size),
        'eval_queries': int(args.eval_queries),
        'n_shards': args.n_shards,
        'cohort_complete': complete,
        'shards': shards_meta,
    }
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(f'Wrote {out / "manifest.json"} ({(out / "manifest.json").stat().st_size:,d} bytes)', flush=True)

    if args.upload_remote:
        remote = args.upload_remote.rstrip('/')
        print(f'Uploading meta/ to {remote}/meta/ ...', flush=True)
        subprocess.run([
            'rclone', 'copy', str(out), f'{remote}/meta',
            '--transfers=2', '--drive-chunk-size=128M', '--progress',
        ], check=True)
        print(f'Uploading cohort/ (2.6 GB) from {COHORT_DIR} to {remote}/cohort/ ...', flush=True)
        for src_name, dst_name in (
            ('source_rows.u32.npy', 'source_rows.u32.npy'),
            ('work_ids.u64.npy', 'work_ids.u64.npy'),
            ('flags.u8.npy', 'flags.u8.npy'),
            ('coordinates.f32.npy', 'supplied_atlas.f32.npy'),
            ('complete.json', 'complete.json'),
        ):
            subprocess.run([
                'rclone', 'copyto', str(COHORT_DIR / src_name), f'{remote}/cohort/{dst_name}',
                '--drive-chunk-size=128M', '--progress',
            ], check=True)
        print('Upload complete!', flush=True)


if __name__ == '__main__':
    main()
