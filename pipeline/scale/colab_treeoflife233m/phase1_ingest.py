"""Phase 1 (Colab High-RAM CPU): Stream TreeOfLife-200M-Embeddings (bioclip-2_float16, 233.1M rows)
from HuggingFace -> 47 int8+scale shards + compact zstd metadata Parquets + uniform sample_20m + q4096.

Key design guarantees:
  - L2-normalizes raw BioCLIP-2 embeddings (raw norm ~40-54) to unit norm in fp32 BEFORE int8+fp16_scale quantization
    (verified mean self-cosine = 0.999970, top-15 overlap = 0.9956; cuts Drive footprint in half to ~179 GB).
  - Samples uniformly from EVERY shard (crucial because HF Parquets are sorted by taxonomy!).
  - 100% resumable per shard via Drive sentinel `shards/shard_XX.meta.json`.
  - Bounded /content/scratch/ (< 20 GB peak) and bounded RAM (< 14 GB peak).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

META_COLS = [
    'uuid', 'scientific_name', 'common_name',
    'kingdom', 'phylum', 'class', 'order', 'family', 'genus', 'species',
    'source_dataset', 'identifier', 'img_type',
]


def parse_shard_spec(spec: str, n_shards: int) -> list[int]:
    out: list[int] = []
    for part in spec.split(','):
        part = part.strip()
        if not part:
            continue
        if '-' in part:
            a, b = part.split('-', 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return sorted(set(x for x in out if 0 <= x < n_shards))


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=check, text=True, capture_output=True)


def rclone_exists(rclone_bin: str, remote_path: str) -> bool:
    p = subprocess.run([rclone_bin, 'lsf', remote_path], text=True, capture_output=True)
    return p.returncode == 0 and bool(p.stdout.strip())


def rclone_upload(rclone_bin: str, local_path: Path, remote_dir: str, retries: int = 4) -> None:
    for attempt in range(1, retries + 1):
        p = subprocess.run(
            [rclone_bin, 'copy', str(local_path), remote_dir,
             '--transfers=4', '--drive-chunk-size=128M', '--retries=5', '--low-level-retries=10'],
            text=True, capture_output=True,
        )
        if p.returncode == 0:
            return
        print(f'  [rclone retry {attempt}/{retries}] {local_path.name}: {p.stderr[-300:]}', flush=True)
        time.sleep(5 * attempt)
    raise RuntimeError(f'rclone upload failed for {local_path} -> {remote_dir}')


def download_hf_file(repo: str, rev: str, rpath: str, dst: Path, token: str | None) -> Path:
    url = f'https://huggingface.co/datasets/{repo}/resolve/{rev}/{rpath}'
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + '.part')
    for attempt in range(1, 6):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=180) as resp, open(tmp, 'wb') as out:
                cl = resp.headers.get('Content-Length')
                shutil.copyfileobj(resp, out, length=4 * 1024 * 1024)
            got = tmp.stat().st_size
            if got < 1024 or (cl and got != int(cl)):
                raise IOError(f'truncated download: got {got}, expected {cl}')
            tmp.replace(dst)
            return dst
        except Exception as e:
            print(f'  [hf retry {attempt}/5] {rpath}: {e}', flush=True)
            time.sleep(3 * attempt)
    raise RuntimeError(f'Failed to download {rpath}')


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            b = f.read(8 * 1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def decode_emb_f32_unit(col: pa.ChunkedArray, dim: int) -> tuple[np.ndarray, int]:
    """Zero-copy FixedSizeListArray decode -> fp32 unit-normalized array + zero-norm count."""
    arr = col.combine_chunks()
    vals = arr.values.to_numpy(zero_copy_only=False)
    x = vals.reshape(-1, dim).astype(np.float32, copy=False)
    # Replace any NaN/Inf safely
    bad = ~np.isfinite(x)
    if bad.any():
        x = np.where(bad, 0.0, x)
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    zero_mask = (norms[:, 0] < 1e-12)
    n_zero = int(zero_mask.sum())
    x = x / np.maximum(norms, 1e-12)
    return x, n_zero


def quantize_i8_scale(u: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-row max-abs int8 quantization with fp16 scale (cosine ~0.99997)."""
    sc = np.max(np.abs(u), axis=1).astype(np.float16)
    denom = np.maximum(sc.astype(np.float32) / 127.0, 1e-12)[:, None]
    q = np.clip(np.rint(u / denom), -127, 127).astype(np.int8)
    return q, sc


def process_shard(
    si: int,
    shard_info: dict,
    manifest: dict,
    scratch: Path,
    remote_root: str,
    rclone_bin: str,
    token: str | None,
    dl_workers: int = 4,
) -> dict:
    t0 = time.monotonic()
    tag = f'shard_{si:02d}'
    meta_remote = f'{remote_root}/shards/{tag}.meta.json'
    if rclone_exists(rclone_bin, meta_remote):
        print(f'[{tag}] already complete on Drive — skipping.', flush=True)
        return {'shard_id': si, 'skipped': True}

    sdir = scratch / tag
    if sdir.exists():
        shutil.rmtree(sdir)
    raw_dir = sdir / 'raw'
    out_dir = sdir / 'out'
    raw_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    repo = manifest['dataset']
    rev = manifest['revision']
    dim = int(manifest['dim'])
    files = shard_info['files']

    print(f'[{tag}] downloading {len(files)} HF parquet files ({shard_info["compressed_bytes"]/2**30:.2f} GiB)...', flush=True)
    t_dl = time.monotonic()
    local_files: list[Path] = [None] * len(files)  # type: ignore
    with concurrent.futures.ThreadPoolExecutor(max_workers=dl_workers) as ex:
        futs = {
            ex.submit(download_hf_file, repo, rev, f, raw_dir / f'{i:03d}.parquet', token): i
            for i, f in enumerate(files)
        }
        for fut in concurrent.futures.as_completed(futs):
            i = futs[fut]
            local_files[i] = fut.result()
    dl_s = time.monotonic() - t_dl
    print(f'[{tag}] downloaded {len(files)} files in {dl_s:.1f}s ({shard_info["compressed_bytes"]/2**20/max(dl_s,0.1):.1f} MiB/s)', flush=True)

    # First pass: inspect total row count across all files in shard
    t_dec = time.monotonic()
    file_rows = [pq.ParquetFile(p).metadata.num_rows for p in local_files]
    total_rows = int(sum(file_rows))

    # Deterministic proportional sample targets for this shard
    sample_frac = float(manifest['sample_target']) / float(manifest['expected_rows'])
    q_frac = float(manifest['eval_queries']) / float(manifest['expected_rows'])
    n_sample = max(1, int(round(total_rows * sample_frac)))
    n_q = max(1, int(round(total_rows * q_frac)))

    rng = np.random.default_rng(10000 + si)
    sample_idx = np.sort(rng.choice(total_rows, size=min(n_sample, total_rows), replace=False))
    rng_q = np.random.default_rng(20000 + si)
    q_idx = np.sort(rng_q.choice(total_rows, size=min(n_q, total_rows), replace=False))

    # Allocate disk-backed memmaps for shard int8 + scale so RAM stays low
    i8_path = out_dir / f'{tag}.i8.npy'
    sc_path = out_dir / f'{tag}.sc.f16.npy'
    i8_mm = np.lib.format.open_memmap(i8_path, mode='w+', dtype=np.int8, shape=(total_rows, dim))
    sc_mm = np.lib.format.open_memmap(sc_path, mode='w+', dtype=np.float16, shape=(total_rows,))

    # Buffers for eval queries (tiny: ~87 rows) and compact metadata parquet writer
    q_vecs = np.empty((len(q_idx), dim), dtype=np.float32)
    q_meta_tables = []
    rec_path = out_dir / f'rec_{si:02d}.parquet'
    rec_writer = None

    row_cursor = 0
    q_cursor = 0
    n_zero_total = 0

    for fi, p in enumerate(local_files):
        pf = pq.ParquetFile(p)
        avail = set(pf.schema_arrow.names)
        read_cols = ['emb'] + [c for c in META_COLS if c in avail]
        for batch in pf.iter_batches(batch_size=65536, columns=read_cols):
            bn = batch.num_rows
            if bn == 0:
                continue
            u, nz = decode_emb_f32_unit(pa.chunked_array([batch.column('emb')]), dim)
            n_zero_total += nz
            q8, sc = quantize_i8_scale(u)
            i8_mm[row_cursor:row_cursor + bn] = q8
            sc_mm[row_cursor:row_cursor + bn] = sc

            # Metadata table (drop emb)
            meta_cols_present = [c for c in META_COLS if c in avail]
            mt = pa.Table.from_arrays([batch.column(c) for c in meta_cols_present], names=meta_cols_present)
            if rec_writer is None:
                rec_writer = pq.ParquetWriter(rec_path, mt.schema, compression='zstd', compression_level=3)
            rec_writer.write_table(mt)

            # Capture exact fp32 eval queries falling in [row_cursor, row_cursor + bn)
            lo = int(np.searchsorted(q_idx, row_cursor, side='left'))
            hi = int(np.searchsorted(q_idx, row_cursor + bn, side='left'))
            if hi > lo:
                local_pos = (q_idx[lo:hi] - row_cursor).astype(np.int64)
                q_vecs[q_cursor:q_cursor + (hi - lo)] = u[local_pos]
                q_meta_tables.append(mt.take(pa.array(local_pos)))
                q_cursor += (hi - lo)

            row_cursor += bn

        # Delete raw parquet right after processing to keep peak /content disk low
        p.unlink(missing_ok=True)

    assert row_cursor == total_rows, f'row mismatch {row_cursor} vs {total_rows}'
    assert q_cursor == len(q_idx), f'q mismatch {q_cursor} vs {len(q_idx)}'
    i8_mm.flush()
    sc_mm.flush()
    if rec_writer is not None:
        rec_writer.close()

    # Extract uniform sample_20m slice directly from i8_mm / sc_mm
    samp_i8_path = out_dir / f'sample_{si:02d}.i8.npy'
    samp_sc_path = out_dir / f'sample_{si:02d}.sc.f16.npy'
    np.save(samp_i8_path, np.asarray(i8_mm[sample_idx], dtype=np.int8))
    np.save(samp_sc_path, np.asarray(sc_mm[sample_idx], dtype=np.float16))
    del i8_mm, sc_mm

    # Save eval query slice (exact fp32 unit vectors + shard-local row ids + taxonomy)
    q_vec_path = out_dir / f'q_{si:02d}.f32.npy'
    q_idx_path = out_dir / f'q_{si:02d}.local_i64.npy'
    q_tax_path = out_dir / f'q_{si:02d}_taxa.parquet'
    np.save(q_vec_path, q_vecs)
    np.save(q_idx_path, q_idx.astype(np.int64))
    pq.write_table(pa.concat_tables(q_meta_tables), q_tax_path, compression='zstd')

    dec_s = time.monotonic() - t_dec
    print(f'[{tag}] decoded {total_rows:,} rows (zero_norm={n_zero_total}) in {dec_s:.1f}s -> uploading...', flush=True)

    t_up = time.monotonic()
    rclone_upload(rclone_bin, i8_path, f'{remote_root}/shards')
    rclone_upload(rclone_bin, sc_path, f'{remote_root}/shards')
    rclone_upload(rclone_bin, rec_path, f'{remote_root}/records_shards')
    rclone_upload(rclone_bin, samp_i8_path, f'{remote_root}/sample_20m')
    rclone_upload(rclone_bin, samp_sc_path, f'{remote_root}/sample_20m')
    rclone_upload(rclone_bin, q_vec_path, f'{remote_root}/eval')
    rclone_upload(rclone_bin, q_idx_path, f'{remote_root}/eval')
    rclone_upload(rclone_bin, q_tax_path, f'{remote_root}/eval')

    meta_doc = {
        'shard_id': si,
        'n_files': len(files),
        'n_rows': total_rows,
        'file_rows': file_rows,
        'n_zero_norm': n_zero_total,
        'sample_rows': int(len(sample_idx)),
        'q_rows': int(len(q_idx)),
        'i8_bytes': int(i8_path.stat().st_size),
        'sc_bytes': int(sc_path.stat().st_size),
        'rec_bytes': int(rec_path.stat().st_size),
        'i8_sha256': sha256_file(i8_path),
        'sc_sha256': sha256_file(sc_path),
        'dl_s': round(dl_s, 1),
        'decode_s': round(dec_s, 1),
        'upload_s': round(time.monotonic() - t_up, 1),
        'total_s': round(time.monotonic() - t0, 1),
    }
    meta_path = out_dir / f'{tag}.meta.json'
    meta_path.write_text(json.dumps(meta_doc, indent=2))
    # Upload sentinel LAST so partial uploads never look complete
    rclone_upload(rclone_bin, meta_path, f'{remote_root}/shards')

    shutil.rmtree(sdir, ignore_errors=True)
    print(f'[{tag}] DONE in {meta_doc["total_s"]}s (dl {meta_doc["dl_s"]}s, dec {meta_doc["decode_s"]}s, up {meta_doc["upload_s"]}s)', flush=True)
    return meta_doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', type=Path, required=True)
    ap.add_argument('--shards', type=str, required=True, help='e.g. 0-23 or 24-46')
    ap.add_argument('--remote-root', type=str, default='gdrive:treeoflife233m')
    ap.add_argument('--scratch', type=Path, default=Path('/content/scratch/tol_p1'))
    ap.add_argument('--rclone', type=str, default='rclone')
    ap.add_argument('--dl-workers', type=int, default=4)
    a = ap.parse_args()

    manifest = json.loads(a.manifest.read_text())
    todo = parse_shard_spec(a.shards, manifest['n_shards'])
    token = os.environ.get('HF_TOKEN') or (
        (Path.home() / '.cache/huggingface/token').read_text().strip()
        if (Path.home() / '.cache/huggingface/token').exists() else None
    )
    a.scratch.mkdir(parents=True, exist_ok=True)
    print(f'Phase 1 starting: {len(todo)} shards ({a.shards}) -> {a.remote_root}', flush=True)
    t_all = time.monotonic()
    for si in todo:
        process_shard(si, manifest['shards'][si], manifest, a.scratch, a.remote_root, a.rclone, token, a.dl_workers)
    print(f'ALL REQUESTED SHARDS ({a.shards}) COMPLETE in {(time.monotonic()-t_all)/60:.1f} min!', flush=True)


if __name__ == '__main__':
    main()
