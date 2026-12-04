"""Phase 1 for Rung 2 (Colab High-RAM CPU): Stream LAION-Audio-XL-Embeddings (M, 640d, ~365M rows)
from HuggingFace using HTTP Range Parquet column pruning (`columns=['audio_id', 'audio_emb']` ONLY —
skips 65% of the 1.2 TB files!) -> 64 int8+scale shards (~234 GB total) + audio_id.i64 + uniform sample_20m + q4096.

100% resumable per shard via Drive sentinel `shards/shard_XX.meta.json`.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import io
import json
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import requests


class HttpRangeFile(io.RawIOBase):
    """Fast keep-alive HTTP Range reader with span prefetching for Parquet column pruning."""
    def __init__(self, url: str, session: requests.Session, headers: dict[str, str], timeout: int = 120):
        self.url = url
        self.session = session
        self.headers = headers
        self.timeout = timeout
        self.pos = 0
        self.spans: list[tuple[int, int, bytes]] = []
        for attempt in range(1, 6):
            try:
                r = self.session.get(url, headers={**headers, 'Range': 'bytes=0-1'}, timeout=timeout)
                r.raise_for_status()
                cr = r.headers.get('Content-Range', '')
                self.size = int(cr.split('/')[-1]) if '/' in cr else int(r.headers['Content-Length'])
                return
            except Exception:
                if attempt == 5:
                    raise
                time.sleep(2 * attempt)

    def _fetch_span(self, start: int, end_excl: int) -> bytes:
        for attempt in range(1, 6):
            try:
                r = self.session.get(self.url, headers={**self.headers, 'Range': f'bytes={start}-{end_excl - 1}'}, timeout=self.timeout)
                r.raise_for_status()
                b = r.content
                if len(b) != (end_excl - start):
                    raise IOError(f'short range read {len(b)} != {end_excl - start}')
                return b
            except Exception:
                if attempt == 5:
                    raise
                time.sleep(2 * attempt)
        raise RuntimeError('unreachable')

    def prefetch_spans(self, ranges: list[tuple[int, int]]) -> None:
        if not ranges:
            return
        ranges = sorted(ranges)
        merged: list[list[int]] = [[ranges[0][0], ranges[0][1]]]
        for a, b in ranges[1:]:
            if a <= merged[-1][1] + 65536:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        self.spans = []
        for a, b in merged:
            a = max(0, a)
            b = min(self.size, b)
            if b > a:
                self.spans.append((a, b, self._fetch_span(a, b)))

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == 0:
            self.pos = offset
        elif whence == 1:
            self.pos += offset
        elif whence == 2:
            self.pos = self.size + offset
        return self.pos

    def read(self, n: int = -1) -> bytes:
        if self.pos >= self.size:
            return b''
        end = self.size if n < 0 else min(self.size, self.pos + n)
        for a, b, data in self.spans:
            if a <= self.pos and end <= b:
                out = data[self.pos - a:end - a]
                self.pos = end
                return out
        data = self._fetch_span(self.pos, end)
        self.pos = end
        return data

    def readinto(self, b):
        data = self.read(len(b))
        n = len(data)
        b[:n] = data
        return n


def parse_shard_spec(spec: str, n_shards: int) -> list[int]:
    out = []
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


def rclone_exists(rclone_bin: str, remote_path: str) -> bool:
    p = subprocess.run([rclone_bin, 'lsf', remote_path], text=True, capture_output=True)
    return p.returncode == 0 and bool(p.stdout.strip())


def rclone_upload(rclone_bin: str, local_path: Path, remote_dir: str, retries: int = 5) -> None:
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
    raise RuntimeError(f'rclone upload failed: {local_path}')


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            b = f.read(8 * 1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def fetch_file_columns(repo: str, rev: str, rpath: str, dim: int, headers: dict[str, str]) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Read ONLY ['audio_id', 'audio_emb'] over HTTP Range -> (audio_ids i64, q8 i8, sc f16, n_zero)."""
    url = f'https://huggingface.co/datasets/{repo}/resolve/{rev}/{rpath}'
    sess = requests.Session()
    try:
        for attempt in range(1, 5):
            try:
                f = HttpRangeFile(url, session=sess, headers=headers, timeout=120)
                pf = pq.ParquetFile(f)
                # Prefetch exact byte spans of ONLY ['audio_id', 'audio_emb'] across all row groups!
                spans = []
                meta = pf.metadata
                for rgi in range(meta.num_row_groups):
                    rg = meta.row_group(rgi)
                    for ci in range(rg.num_columns):
                        col = rg.column(ci)
                        if col.path_in_schema.startswith(('audio_id', 'audio_emb')):
                            start_off = col.dictionary_page_offset if col.has_dictionary_page else col.data_page_offset
                            spans.append((start_off, start_off + col.total_compressed_size))
                f.prefetch_spans(spans)
                t = pf.read(columns=['audio_id', 'audio_emb'])
                f.spans = []
                aids = t['audio_id'].combine_chunks().to_numpy(zero_copy_only=False).astype(np.int64, copy=False)
                emb_col = t['audio_emb'].combine_chunks()
                if pa.types.is_fixed_size_list(emb_col.type):
                    vals = emb_col.values.to_numpy(zero_copy_only=False).reshape(-1, dim)
                else:
                    offs = emb_col.offsets.to_numpy(zero_copy_only=False)
                    lens = np.diff(offs)
                    assert np.all(lens == dim), f'variable length emb in {rpath}: min={lens.min()} max={lens.max()}'
                    vals = emb_col.values.to_numpy(zero_copy_only=False).reshape(-1, dim)
                x = vals.astype(np.float32, copy=False)
                bad = ~np.isfinite(x)
                if bad.any():
                    x = np.where(bad, 0.0, x)
                nrm = np.linalg.norm(x, axis=1, keepdims=True)
                nz = int((nrm[:, 0] < 1e-12).sum())
                u = x / np.maximum(nrm, 1e-12)
                sc = np.max(np.abs(u), axis=1).astype(np.float16)
                denom = np.maximum(sc.astype(np.float32) / 127.0, 1e-12)[:, None]
                q8 = np.clip(np.rint(u / denom), -127, 127).astype(np.int8)
                return aids, q8, sc, nz
            except Exception as e:
                print(f'  [range-read retry {attempt}/4] {rpath}: {e}', flush=True)
                time.sleep(4 * attempt)
        raise RuntimeError(f'Failed range read for {rpath}')
    finally:
        sess.close()


def process_shard(
    si: int,
    shard_info: dict,
    manifest: dict,
    scratch: Path,
    remote_root: str,
    rclone_bin: str,
    headers: dict[str, str],
    workers: int = 4,
) -> dict:
    t0 = time.monotonic()
    tag = f'shard_{si:02d}'
    if rclone_exists(rclone_bin, f'{remote_root}/shards/{tag}.meta.json'):
        print(f'[{tag}] already complete on Drive — skipping.', flush=True)
        return {'shard_id': si, 'skipped': True}

    sdir = scratch / tag
    if sdir.exists():
        shutil.rmtree(sdir)
    sdir.mkdir(parents=True, exist_ok=True)

    repo = manifest['emb_dataset']
    rev = manifest['emb_revision']
    dim = int(manifest['dim'])
    files = shard_info['files']

    print(f'[{tag}] column-pruned HTTP Range reading {len(files)} files (audio_id + {dim}d audio_emb)...', flush=True)
    t_dl = time.monotonic()
    parts: list[tuple[np.ndarray, np.ndarray, np.ndarray, int]] = [None] * len(files)  # type: ignore
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_file_columns, repo, rev, fp, dim, headers): i for i, fp in enumerate(files)}
        for fut in concurrent.futures.as_completed(futs):
            i = futs[fut]
            parts[i] = fut.result()
    dl_s = time.monotonic() - t_dl

    total_rows = int(sum(len(p[0]) for p in parts))
    n_zero = int(sum(p[3] for p in parts))

    # Concatenate into shard arrays
    aids = np.concatenate([p[0] for p in parts], axis=0)
    i8 = np.concatenate([p[1] for p in parts], axis=0)
    sc = np.concatenate([p[2] for p in parts], axis=0)
    del parts

    i8_p = sdir / f'{tag}.i8.npy'
    sc_p = sdir / f'{tag}.sc.f16.npy'
    aid_p = sdir / f'{tag}.audio_id.i64.npy'
    np.save(i8_p, i8)
    np.save(sc_p, sc)
    np.save(aid_p, aids)

    # Uniform sample_20m + eval q4096 slice
    sample_frac = float(manifest['sample_target']) / float(manifest['expected_rows'])
    q_frac = float(manifest['eval_queries']) / float(manifest['expected_rows'])
    rng = np.random.default_rng(30000 + si)
    s_idx = np.sort(rng.choice(total_rows, size=max(1, int(round(total_rows * sample_frac))), replace=False))
    rng_q = np.random.default_rng(40000 + si)
    q_idx = np.sort(rng_q.choice(total_rows, size=max(1, int(round(total_rows * q_frac))), replace=False))

    samp_i8_p = sdir / f'sample_{si:02d}.i8.npy'
    samp_sc_p = sdir / f'sample_{si:02d}.sc.f16.npy'
    np.save(samp_i8_p, i8[s_idx])
    np.save(samp_sc_p, sc[s_idx])

    # Dequantize q_idx back to unit fp32 for eval queries
    qv = i8[q_idx].astype(np.float32) * (sc[q_idx].astype(np.float32) / 127.0)[:, None]
    qv /= np.maximum(np.linalg.norm(qv, axis=1, keepdims=True), 1e-12)
    q_vec_p = sdir / f'q_{si:02d}.f32.npy'
    q_loc_p = sdir / f'q_{si:02d}.local_i64.npy'
    q_aid_p = sdir / f'q_{si:02d}.audio_id.i64.npy'
    np.save(q_vec_p, qv.astype(np.float32))
    np.save(q_loc_p, q_idx.astype(np.int64))
    np.save(q_aid_p, aids[q_idx])
    del i8, sc, aids

    print(f'[{tag}] fetched+encoded {total_rows:,} rows (zero_norm={n_zero}) in {dl_s:.1f}s -> uploading...', flush=True)
    t_up = time.monotonic()
    for fp, sub in [
        (i8_p, 'shards'), (sc_p, 'shards'), (aid_p, 'shards'),
        (samp_i8_p, 'sample_20m'), (samp_sc_p, 'sample_20m'),
        (q_vec_p, 'eval'), (q_loc_p, 'eval'), (q_aid_p, 'eval'),
    ]:
        rclone_upload(rclone_bin, fp, f'{remote_root}/{sub}')

    meta_doc = {
        'shard_id': si,
        'n_files': len(files),
        'n_rows': total_rows,
        'n_zero_norm': n_zero,
        'sample_rows': int(len(s_idx)),
        'q_rows': int(len(q_idx)),
        'i8_bytes': int(i8_p.stat().st_size),
        'i8_sha256': sha256_file(i8_p),
        'fetch_s': round(dl_s, 1),
        'upload_s': round(time.monotonic() - t_up, 1),
        'total_s': round(time.monotonic() - t0, 1),
    }
    meta_p = sdir / f'{tag}.meta.json'
    meta_p.write_text(json.dumps(meta_doc, indent=2))
    rclone_upload(rclone_bin, meta_p, f'{remote_root}/shards')
    shutil.rmtree(sdir, ignore_errors=True)
    print(f'[{tag}] DONE in {meta_doc["total_s"]}s (fetch {meta_doc["fetch_s"]}s, up {meta_doc["upload_s"]}s)', flush=True)
    return meta_doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', type=Path, required=True)
    ap.add_argument('--shards', type=str, required=True)
    ap.add_argument('--remote-root', type=str, default='gdrive:audioxl365m')
    ap.add_argument('--scratch', type=Path, default=Path('/content/scratch/aud_p1'))
    ap.add_argument('--rclone', type=str, default='rclone')
    ap.add_argument('--workers', type=int, default=4)
    a = ap.parse_args()

    manifest = json.loads(a.manifest.read_text())
    todo = parse_shard_spec(a.shards, manifest['n_shards'])
    tok = os.environ.get('HF_TOKEN') or (Path.home() / '.cache/huggingface/token').read_text().strip()
    headers = {'Authorization': f'Bearer {tok}'}
    a.scratch.mkdir(parents=True, exist_ok=True)
    print(f'Audio-XL Phase 1 starting: {len(todo)} shards ({a.shards}) -> {a.remote_root}', flush=True)
    t0 = time.monotonic()
    for si in todo:
        process_shard(si, manifest['shards'][si], manifest, a.scratch, a.remote_root, a.rclone, headers, a.workers)
    print(f'AUDIO-XL SHARDS ({a.shards}) COMPLETE in {(time.monotonic()-t0)/60:.1f} min!', flush=True)


if __name__ == '__main__':
    main()
