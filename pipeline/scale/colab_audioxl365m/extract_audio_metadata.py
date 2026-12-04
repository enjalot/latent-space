"""Rung 2 Phase 4a-meta (Colab High-RAM CPU): Fast span-pruned metadata extraction for LAION-Audio-XL 365M.

Streams ONLY the needed metadata columns (zero audio bytes!) from:
  - `links/` (384 files, ~365M rows; span-pruned to ~62 MiB/file = ~24 GiB total)
  - `open/`, `sharealike/`, `noncommercial/` (metadata-only columns, < 0.5 MiB/file)
Joins on `audio_id: int64` against all 64 shards' `audio_id.i64.npy` in RAM and outputs:
  1. Compact per-row columnar facet arrays (~1.8 GB zstd total for ALL 365M rows):
       - tax_l1.u8.npy, tax_l3.u16.npy, lang_id.u8.npy, dur_bin.u8.npy, lic.u8.npy, src.u8.npy, centroid_u8.npy
       - vocabs.json (string lookup tables for each integer code)
  2. Rich captions & links for top-10 medoids per live cell (`medoid_records.parquet`, ~400 MB zstd)
     + exact eval metadata (`eval_meta.parquet`) for `tax_l1` and `tax_l3` purity @15!
"""
from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import os
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import requests


def rclone_cmd(args: list[str], retries: int = 4) -> None:
    for attempt in range(1, retries + 1):
        p = subprocess.run(['rclone', *args], text=True, capture_output=True)
        if p.returncode == 0:
            return
        print(f'[rclone retry {attempt}/{retries}] {args[:3]}: {p.stderr[-200:]}', flush=True)
        time.sleep(min(30, 5 * attempt))
    raise RuntimeError(f'rclone failed: {args}')


_TLS = threading.local()


def get_session(tok: str) -> requests.Session:
    s = getattr(_TLS, 'sess', None)
    if s is None:
        s = requests.Session()
        s.headers.update({'Authorization': f'Bearer {tok}'})
        adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16)
        s.mount('https://', adapter)
        _TLS.sess = s
    return s


def http_get_range(sess: requests.Session, url: str, start: int, end_inclusive: int, retries: int = 5) -> bytes:
    expected = end_inclusive - start + 1
    for attempt in range(1, retries + 1):
        try:
            r = sess.get(url, headers={'Range': f'bytes={start}-{end_inclusive}'}, timeout=120)
            if r.status_code in (200, 206) and len(r.content) == expected:
                return r.content
            if r.status_code == 200 and start == 0 and len(r.content) >= expected:
                return r.content[:expected]
        except Exception:
            pass
        time.sleep(min(20, 2 * attempt))
    raise RuntimeError(f'Range GET failed: {url} [{start}-{end_inclusive}]')


class SpanPrefetchRangeFile(io.RawIOBase):
    def __init__(self, sess: requests.Session, url: str, size: int):
        self.sess = sess
        self.url = url
        self.size = size
        self.pos = 0
        self.spans: list[tuple[int, int, bytes]] = []

    def readable(self) -> bool: return True
    def seekable(self) -> bool: return True

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET: self.pos = offset
        elif whence == io.SEEK_CUR: self.pos += offset
        elif whence == io.SEEK_END: self.pos = self.size + offset
        return self.pos

    def tell(self) -> int: return self.pos

    def prefetch_spans(self, ranges: list[tuple[int, int]], max_gap: int = 256 * 1024) -> None:
        if not ranges:
            return
        sr = sorted(ranges)
        merged = [list(sr[0])]
        for a, b in sr[1:]:
            if a <= merged[-1][1] + max_gap:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        for a, b in merged:
            a_c = max(0, a)
            b_c = min(self.size, b)
            if b_c > a_c:
                self.spans.append((a_c, b_c, http_get_range(self.sess, self.url, a_c, b_c - 1)))

    def readinto(self, b: bytearray) -> int:
        n = len(b)
        if n == 0 or self.pos >= self.size:
            return 0
        end = min(self.size, self.pos + n)
        for a, e, buf in self.spans:
            if a <= self.pos and end <= e:
                s = self.pos - a
                chunk = buf[s:s + (end - self.pos)]
                b[:len(chunk)] = chunk
                self.pos += len(chunk)
                return len(chunk)
        data = http_get_range(self.sess, self.url, self.pos, end - 1)
        b[:len(data)] = data
        self.pos += len(data)
        return len(data)


def read_parquet_columns_pruned(tok: str, url: str, want_cols: list[str]) -> pa.Table:
    sess = get_session(tok)
    for attempt in range(1, 5):
        try:
            h = sess.head(url, allow_redirects=True, timeout=60)
            size = int(h.headers['Content-Length'])
            final_url = h.url
            break
        except Exception:
            if attempt == 4:
                raise
            time.sleep(2 * attempt)

    tail_len = min(size, 512 * 1024)
    tail_start = size - tail_len
    tail_buf = http_get_range(sess, final_url, tail_start, size - 1)
    flen = struct.unpack('<I', tail_buf[-8:-4])[0]
    if flen + 8 > tail_len:
        tail_start = size - flen - 8
        tail_buf = http_get_range(sess, final_url, tail_start, size - 1)

    rf = SpanPrefetchRangeFile(sess, final_url, size)
    rf.spans.append((tail_start, size, tail_buf))
    pf = pq.ParquetFile(io.BufferedReader(rf, buffer_size=64 * 1024))
    avail = set(pf.schema_arrow.names)
    cols = [c for c in want_cols if c in avail]
    col_set = set(cols)

    md = pf.metadata
    ranges = []
    for rg in range(md.num_row_groups):
        rgi = md.row_group(rg)
        for ci in range(rgi.num_columns):
            cm = rgi.column(ci)
            if cm.path_in_schema in col_set:
                off = cm.dictionary_page_offset if (cm.has_dictionary_page and cm.dictionary_page_offset > 0) else cm.data_page_offset
                ranges.append((off, off + cm.total_compressed_size))
    rf.prefetch_spans(ranges)
    return pf.read(columns=cols)


class Vocab:
    def __init__(self, max_size: int):
        self.max_size = max_size
        self.s2i: dict[str, int] = {'': 0}
        self.i2s: list[str] = ['']
        self.lock = threading.Lock()

    def encode_list(self, vals: list) -> np.ndarray:
        out = np.zeros(len(vals), dtype=np.uint16 if self.max_size > 255 else np.uint8)
        with self.lock:
            s2i = self.s2i
            i2s = self.i2s
            cap = self.max_size
            for j, v in enumerate(vals):
                if not v:
                    continue
                s = str(v).strip()
                if not s:
                    continue
                idx = s2i.get(s)
                if idx is None:
                    if len(i2s) < cap:
                        idx = len(i2s)
                        s2i[s] = idx
                        i2s.append(s)
                    else:
                        idx = 0
                out[j] = idx
        return out


def dur_to_bin(d: float) -> int:
    if not np.isfinite(d) or d <= 0:
        return 0
    if d < 5.0: return 1        # < 5s
    if d < 10.0: return 2       # 5–10s
    if d < 20.0: return 3       # 10–20s
    if d < 60.0: return 4       # 20–60s
    if d < 300.0: return 5      # 1–5m
    return 6                    # 5m+


DUR_LABELS = ['', '< 5s', '5–10s', '10–20s', '20–60s', '1–5m', '5m+']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', type=Path, required=True)
    ap.add_argument('--remote-root', type=str, default='gdrive:audioxl365m')
    ap.add_argument('--work', type=Path, default=Path('/content/work_aud_meta'))
    ap.add_argument('--workers', type=int, default=24)
    ap.add_argument('--splits', type=str, default='links')
    a = ap.parse_args()

    t0 = time.monotonic()
    a.work.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(a.manifest.read_text())
    tok = os.environ.get('HF_TOKEN') or (Path.home() / '.cache/huggingface/token').read_text().strip()

    # 1. Load shards_index + all 64 audio_id arrays + top10_medoids + eval q4096/map15 rows (cached on disk!)
    for rel, dst in [
        ('shards_index.json', a.work / 'shards_index.json'),
        ('map_v2_2d/top10_medoids.npz', a.work / 'top10_medoids.npz'),
        ('map_v2_2d/q4096_map15.i64.npy', a.work / 'q4096_map15.i64.npy'),
        ('eval/q4096.i64.npy', a.work / 'q4096.i64.npy'),
    ]:
        if not dst.exists():
            rclone_cmd(['copyto', f'{a.remote_root}/{rel}', str(dst)])
    aid_dir = a.work / 'aids'
    aid_dir.mkdir(exist_ok=True)
    si = json.loads((a.work / 'shards_index.json').read_text())
    if len(list(aid_dir.glob('*.audio_id.i64.npy'))) < int(si['n_shards']):
        rclone_cmd(['copy', f'{a.remote_root}/shards', str(aid_dir), '--include', '*.audio_id.i64.npy', '--transfers=8'])
    N = int(si['total_rows'])
    print(f'Building sorted audio_id lookup for N={N:,} rows...', flush=True)
    aids = np.concatenate([np.load(aid_dir / f'shard_{s:02d}.audio_id.i64.npy') for s in range(si['n_shards'])])
    assert len(aids) == N
    order = np.argsort(aids)
    aids_s = aids[order]
    del aids

    # Mark rows whose full caption/url we want to preserve (top-10 medoids per cell + q4096 + q4096_map15)
    want_rich = np.zeros(N, dtype=bool)
    med = np.load(a.work / 'top10_medoids.npz')['rows']
    med_v = med[med >= 0]
    want_rich[med_v] = True
    q_gids = np.load(a.work / 'q4096.i64.npy')
    map15 = np.load(a.work / 'q4096_map15.i64.npy')
    want_rich[q_gids] = True
    want_rich[map15.ravel()] = True
    print(f'Tracking full rich captions/URLs for {int(want_rich.sum()):,} medoid+eval rows', flush=True)

    # Allocate compact columnar arrays for ALL 365M rows (~2.9 GB RAM)
    tax_l1 = np.zeros(N, dtype=np.uint8)
    tax_l3 = np.zeros(N, dtype=np.uint16)
    lang_id = np.zeros(N, dtype=np.uint8)
    dur_bin = np.zeros(N, dtype=np.uint8)
    lic_id = np.zeros(N, dtype=np.uint8)
    src_id = np.zeros(N, dtype=np.uint8)
    cent_u8 = np.zeros(N, dtype=np.uint8)

    v_l1 = Vocab(255)
    v_l3 = Vocab(65535)
    v_lang = Vocab(255)
    v_lic = Vocab(255)
    v_src = Vocab(255)

    rich_lock = threading.Lock()
    rich_rows: list[int] = []
    rich_cap: list[str] = []
    rich_url: list[str] = []
    rich_yt: list[str] = []
    rich_dur: list[float] = []
    rich_hz: list[float] = []
    matched_total = [0]

    # Build file list from --splits (default 'links' covers 360.9M/365M = 98.9% in ~25m!)
    repo = manifest['aud_dataset']
    rev = manifest['aud_revision']
    file_jobs = []
    for sp in [s.strip() for s in a.splits.split(',') if s.strip()]:
        for rp in manifest['aud_files'].get(sp, []):
            file_jobs.append((sp, rp))
    print(f'Streaming span-pruned metadata from {len(file_jobs):,} parquets ({a.splits}) with {a.workers} threads...', flush=True)

    WANT_COLS = ['audio_id', 'tax_l1', 'tax_l3', 'lang_id', 'duration', 'spectral_centroid_hz',
                 'license', 'source_dataset', 'short_caption', 'url', 'youtube_id']

    def process_file(job):
        sp, rp = job
        url = f'https://huggingface.co/datasets/{repo}/resolve/{rev}/{rp}'
        try:
            tbl = read_parquet_columns_pruned(tok, url, WANT_COLS)
        except Exception as exc:
            print(f'  [skip {rp}] {exc}', flush=True)
            return 0
        faids = tbl['audio_id'].to_numpy(zero_copy_only=False).astype(np.int64)
        pos = np.searchsorted(aids_s, faids)
        vm = (pos < N) & (aids_s[np.minimum(pos, N - 1)] == faids)
        vi = np.flatnonzero(vm)
        if len(vi) == 0:
            return 0
        grows = order[pos[vi]]

        # Vectorized column fills
        def col_py(name):
            if name not in tbl.column_names:
                return [''] * len(vi)
            return tbl[name].take(vi).to_pylist()

        def col_f64(name):
            if name not in tbl.column_names:
                return np.zeros(len(vi), dtype=np.float64)
            return tbl[name].take(vi).to_numpy(zero_copy_only=False).astype(np.float64)

        tax_l1[grows] = v_l1.encode_list(col_py('tax_l1'))
        tax_l3[grows] = v_l3.encode_list(col_py('tax_l3'))
        lang_id[grows] = v_lang.encode_list(col_py('lang_id'))
        lic_id[grows] = v_lic.encode_list(col_py('license'))
        src_id[grows] = v_src.encode_list(col_py('source_dataset'))

        durs = col_f64('duration')
        db = np.fromiter((dur_to_bin(x) for x in durs), dtype=np.uint8, count=len(durs))
        dur_bin[grows] = db

        hz = col_f64('spectral_centroid_hz')
        hz_c = np.where(np.isfinite(hz) & (hz > 0), hz, 1000.0)
        cent_u8[grows] = np.clip((np.log2(np.maximum(hz_c, 100.0) / 100.0) / np.log2(80.0)) * 255.0, 0, 255).astype(np.uint8)

        # Save rich captions & URLs for medoid/eval rows
        rmask = want_rich[grows]
        if rmask.any():
            rpos = np.flatnonzero(rmask)
            rg = grows[rpos].tolist()
            caps = col_py('short_caption')
            urls = col_py('url')
            yts = col_py('youtube_id')
            with rich_lock:
                for p_i, g_i in zip(rpos.tolist(), rg):
                    rich_rows.append(g_i)
                    rich_cap.append((caps[p_i] or '')[:180])
                    rich_url.append((urls[p_i] or '')[:180])
                    rich_yt.append((yts[p_i] or '')[:32])
                    rich_dur.append(float(durs[p_i]) if np.isfinite(durs[p_i]) else 0.0)
                    rich_hz.append(float(hz_c[p_i]))
        return len(vi)

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
        for cnt in pool.map(process_file, file_jobs):
            done += 1
            matched_total[0] += cnt
            if done % 50 == 0 or done == len(file_jobs):
                print(f'  [{done}/{len(file_jobs)}] matched={matched_total[0]:,}/{N:,} rich={len(rich_rows):,} ({(time.monotonic()-t0)/60:.1f}m)', flush=True)

    # Save columnar arrays (compressed npz + vocabs) & rich medoid parquet
    out = a.work / 'out'
    out.mkdir(exist_ok=True)
    print('Saving compact columnar arrays + medoid_records.parquet...', flush=True)
    np.save(out / 'tax_l1.u8.npy', tax_l1)
    np.save(out / 'tax_l3.u16.npy', tax_l3)
    np.save(out / 'lang_id.u8.npy', lang_id)
    np.save(out / 'dur_bin.u8.npy', dur_bin)
    np.save(out / 'lic_id.u8.npy', lic_id)
    np.save(out / 'src_id.u8.npy', src_id)
    np.save(out / 'cent_u8.npy', cent_u8)

    vocabs = {
        'tax_l1': v_l1.i2s,
        'tax_l3': v_l3.i2s,
        'lang_id': v_lang.i2s,
        'dur_bin': DUR_LABELS,
        'lic_id': v_lic.i2s,
        'src_id': v_src.i2s,
        'matched_rows': int(matched_total[0]),
        'total_rows': N,
    }
    (out / 'vocabs.json').write_text(json.dumps(vocabs, indent=1, ensure_ascii=False))

    rich_tbl = pa.table({
        'row': pa.array(rich_rows, type=pa.int64()),
        'short_caption': pa.array(rich_cap, type=pa.string()),
        'url': pa.array(rich_url, type=pa.string()),
        'youtube_id': pa.array(rich_yt, type=pa.string()),
        'duration': pa.array(rich_dur, type=pa.float32()),
        'spectral_centroid_hz': pa.array(rich_hz, type=pa.float32()),
    })
    pq.write_table(rich_tbl, out / 'medoid_records.parquet', compression='zstd', compression_level=6)

    # Also compute tax_l1 & tax_l3 purity @15 right here!
    purity = {}
    for name, arr in [('tax_l1', tax_l1), ('tax_l3', tax_l3)]:
        q_lab = arr[q_gids]
        nb_lab = arr[map15]
        valid = q_lab > 0
        if valid.any():
            hits = (nb_lab[valid] == q_lab[valid, None]).mean(axis=1)
            purity[name] = {'purity_pct': round(100.0 * float(hits.mean()), 2), 'n_labeled_queries': int(valid.sum())}
    (out / 'audio_purity.json').write_text(json.dumps(purity, indent=2))
    print(f'[AUDIO TAXONOMY PURITY @15] {json.dumps(purity, indent=2)}', flush=True)

    # Upload to Drive (zstd-tarred columnar arrays? Or raw npy — ~2.9 GB total, easy upload!)
    rclone_cmd(['copy', str(out), f'{a.remote_root}/meta', '--transfers=6', '--drive-chunk-size=128M'])
    print(f'AUDIO-XL METADATA EXTRACTION COMPLETE in {(time.monotonic()-t0)/60:.1f} min!', flush=True)


if __name__ == '__main__':
    main()
