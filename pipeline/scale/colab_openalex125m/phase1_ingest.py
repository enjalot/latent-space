"""Phase 1 (Colab High-RAM CPU): Stream OpenAlex HF Parquet -> 25 fp16 shards + records + sample_20m + q4096.

100% resumable per shard, < 25 GB peak /content disk, < 3 GB peak RAM, and cryptographically
verified per shard against gsv's projection-cohort/complete.json digests.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

# Allow importing openalex_records_stream from configs/prep or sibling path
_HERE = Path(__file__).resolve()
_CANDS = [_HERE.parent]
if len(_HERE.parents) > 3:
    _CANDS.insert(0, _HERE.parents[3] / 'configs' / 'prep')
for _cand in _CANDS:
    if _cand.exists() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from openalex_records_stream import extract_parquet_searchable, sha256_array  # noqa: E402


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


def rclone_cmd(args: list[str], retries: int = 4) -> subprocess.CompletedProcess:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            return subprocess.run(['rclone', *args], check=True, text=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            last_err = e
            print(f'[rclone retry {attempt}/{retries}] cmd={args[:3]} err={e.stderr[-300:]!r}', flush=True)
            time.sleep(min(30, 5 * attempt))
    raise RuntimeError(f'rclone failed after {retries} retries: {args}\n{last_err.stderr if last_err else ""}')


def list_done_shards(remote: str) -> set[int]:
    try:
        res = subprocess.run(['rclone', 'lsf', f'{remote}/shards_done'], check=True, text=True, capture_output=True)
    except subprocess.CalledProcessError:
        return set()
    done = set()
    for line in res.stdout.splitlines():
        name = line.strip()
        if name.startswith('shard_') and name.endswith('.json'):
            try:
                done.add(int(name[6:8]))
            except ValueError:
                pass
    return done


def upload_shard_bundle(shard_id: int, local_dir: Path, remote: str, meta_summary: dict) -> None:
    t0 = time.monotonic()
    s = f'{shard_id:02d}'
    base_flags = [
        '--no-traverse', '--transfers=4', '--drive-chunk-size=256M',
        '--retries=6', '--low-level-retries=15',
    ]

    # Stage into remote-matching subfolder tree so ONE rclone copy uploads all 7 files in parallel!
    stage = local_dir / '_stage'
    (stage / 'shards').mkdir(parents=True, exist_ok=True)
    (stage / 'records_shards').mkdir(parents=True, exist_ok=True)
    (stage / 'sample_shards').mkdir(parents=True, exist_ok=True)
    (stage / 'q4096_shards').mkdir(parents=True, exist_ok=True)

    shutil.move(str(local_dir / f'vec_{s}.f16.npy'), str(stage / 'shards' / f'vec_{s}.f16.npy'))
    for fn in (f'rec_{s}.bin', f'rec_{s}.off', f'titles_{s}.bin', f'titles_{s}.off'):
        shutil.move(str(local_dir / fn), str(stage / 'records_shards' / fn))
    shutil.move(str(local_dir / f'sample_{s}.f16.npy'), str(stage / 'sample_shards' / f'sample_{s}.f16.npy'))
    shutil.move(str(local_dir / f'q4096_{s}.f16.npy'), str(stage / 'q4096_shards' / f'q4096_{s}.f16.npy'))

    rclone_cmd(['copy', str(stage), remote, *base_flags])

    meta_summary['upload_s'] = round(time.monotonic() - t0, 1)
    done_p = local_dir / f'shard_{s}.json'
    done_p.write_text(json.dumps(meta_summary, indent=2) + '\n')
    rclone_cmd(['copyto', str(done_p), f'{remote}/shards_done/shard_{s}.json', '--no-traverse', '--retries=6'])

    shutil.rmtree(local_dir, ignore_errors=True)
    print(f'[shard {s}] uploaded + cleaned in {meta_summary["upload_s"]:.1f}s', flush=True)


def build_one_shard(
    shard_meta: dict,
    repo: str,
    revision: str,
    sample_idx_global: np.ndarray,
    q4096_idx_global: np.ndarray,
    work_dir: Path,
) -> tuple[Path, dict]:
    from huggingface_hub import hf_hub_download

    s_id = int(shard_meta['id'])
    s = f'{s_id:02d}'
    start_row = int(shard_meta['start_row'])
    end_row = int(shard_meta['end_row'])
    n_rows = int(shard_meta['n_rows'])
    files = shard_meta['files']

    shard_dir = work_dir / f'shard_{s}'
    hf_tmp = work_dir / f'hf_tmp_{s}'
    if shard_dir.exists():
        shutil.rmtree(shard_dir)
    if hf_tmp.exists():
        shutil.rmtree(hf_tmp)
    shard_dir.mkdir(parents=True, exist_ok=True)
    hf_tmp.mkdir(parents=True, exist_ok=True)

    t0 = time.monotonic()
    vec_p = shard_dir / f'vec_{s}.f16.npy'
    vec_mm = np.lib.format.open_memmap(str(vec_p), mode='w+', dtype=np.float16, shape=(n_rows, 768))

    sr_arr = np.empty(n_rows, dtype=np.uint32)
    wid_arr = np.empty(n_rows, dtype=np.uint64)
    flg_arr = np.empty(n_rows, dtype=np.uint8)
    xy_arr = np.empty((n_rows, 2), dtype=np.float32)

    rec_bin = open(shard_dir / f'rec_{s}.bin', 'wb')
    rec_off = open(shard_dir / f'rec_{s}.off', 'wb')
    tit_bin = open(shard_dir / f'titles_{s}.bin', 'wb')
    tit_off = open(shard_dir / f'titles_{s}.off', 'wb')

    np.array([0], dtype='<u8').tofile(rec_off)
    np.array([0], dtype='<u8').tofile(tit_off)
    rec_cursor = np.uint64(0)
    tit_cursor = np.uint64(0)

    # 2-file HF prefetch queue so download overlaps parsing while keeping /content disk tiny
    q: queue.Queue = queue.Queue(maxsize=2)
    stop_ev = threading.Event()
    err_box: list[BaseException] = []

    def prefetch_worker():
        try:
            for idx_f, fmeta in enumerate(files):
                if stop_ev.is_set():
                    break
                fpath = fmeta['path']
                local_p = None
                for attempt in range(1, 5):
                    try:
                        local_p = hf_hub_download(
                            repo_id=repo,
                            filename=fpath,
                            repo_type='dataset',
                            revision=revision,
                            local_dir=str(hf_tmp),
                        )
                        break
                    except Exception as e:
                        print(f'[shard {s}] HF retry {attempt}/4 for {fpath}: {e!r}', flush=True)
                        time.sleep(3 * attempt)
                if local_p is None:
                    raise RuntimeError(f'Failed to download {fpath}')
                q.put((idx_f, fmeta, Path(local_p)))
        except BaseException as exc:
            err_box.append(exc)
        finally:
            q.put(None)

    th = threading.Thread(target=prefetch_worker, daemon=True)
    th.start()

    pos = 0
    try:
        while True:
            item = q.get()
            if item is None:
                break
            idx_f, fmeta, local_p = item
            out = extract_parquet_searchable(local_p, check_norm_sample=64)
            # Delete downloaded parquet immediately!
            try:
                local_p.unlink()
            except OSError:
                pass

            m = out['n']
            exp_m = int(fmeta['searchable_rows'])
            if m != exp_m:
                raise RuntimeError(f'shard {s} file {fmeta["path"]}: searchable rows {m} != expected {exp_m}')

            if m > 0:
                vec_mm[pos:pos + m] = out['vectors']
                sr_arr[pos:pos + m] = out['source_rows']
                wid_arr[pos:pos + m] = out['work_ids']
                flg_arr[pos:pos + m] = out['flags']
                xy_arr[pos:pos + m] = out['coords']

                rec_bin.write(out['rec_buf'])
                ro = np.cumsum(out['rec_lens'], dtype=np.uint64) + rec_cursor
                ro.astype('<u8').tofile(rec_off)
                rec_cursor = ro[-1]

                tit_bin.write(out['title_buf'])
                to = np.cumsum(out['title_lens'], dtype=np.uint64) + tit_cursor
                to.astype('<u8').tofile(tit_off)
                tit_cursor = to[-1]

                pos += m

            if (idx_f + 1) % 5 == 0 or (idx_f + 1) == len(files):
                dt = time.monotonic() - t0
                print(f'[shard {s}] file {idx_f + 1}/{len(files)} rows={pos:,d}/{n_rows:,d} ({dt:.1f}s)', flush=True)
    finally:
        stop_ev.set()
        while th.is_alive():
            try:
                q.get_nowait()
            except queue.Empty:
                th.join(timeout=0.1)
        rec_bin.close()
        rec_off.close()
        tit_bin.close()
        tit_off.close()
        shutil.rmtree(hf_tmp, ignore_errors=True)

    if err_box:
        raise err_box[0]

    assert pos == n_rows, f'shard {s}: wrote {pos} != expected {n_rows}'
    vec_mm.flush()

    # Cryptographic verification against projection-cohort/complete.json!
    sr_sha = sha256_array(sr_arr)
    wid_sha = sha256_array(wid_arr)
    flg_sha = sha256_array(flg_arr)
    xy_sha = sha256_array(xy_arr)

    assert sr_sha == shard_meta['source_rows_sha256'], f'shard {s} source_rows SHA mismatch!'
    assert wid_sha == shard_meta['work_ids_sha256'], f'shard {s} work_ids SHA mismatch!'
    assert flg_sha == shard_meta['flags_sha256'], f'shard {s} flags SHA mismatch!'
    assert xy_sha == shard_meta['coords_sha256'], f'shard {s} coords SHA mismatch!'

    # Extract exact deterministic sample_20m and q4096 slices for this shard
    s_lo = int(np.searchsorted(sample_idx_global, start_row, side='left'))
    s_hi = int(np.searchsorted(sample_idx_global, end_row, side='left'))
    local_s = (sample_idx_global[s_lo:s_hi] - start_row).astype(np.int64)
    assert len(local_s) == int(shard_meta['sample_count'])
    # Slice in chunks to keep RAM tiny
    sample_p = shard_dir / f'sample_{s}.f16.npy'
    sample_mm = np.lib.format.open_memmap(str(sample_p), mode='w+', dtype=np.float16, shape=(len(local_s), 768))
    for a in range(0, len(local_s), 131072):
        b = min(len(local_s), a + 131072)
        sample_mm[a:b] = vec_mm[local_s[a:b]]
    sample_mm.flush()
    del sample_mm

    q_lo = int(np.searchsorted(q4096_idx_global, start_row, side='left'))
    q_hi = int(np.searchsorted(q4096_idx_global, end_row, side='left'))
    local_q = (q4096_idx_global[q_lo:q_hi] - start_row).astype(np.int64)
    assert len(local_q) == int(shard_meta['q4096_count'])
    np.save(shard_dir / f'q4096_{s}.f16.npy', np.ascontiguousarray(vec_mm[local_q], dtype=np.float16))
    del vec_mm

    summary = {
        'shard_id': s_id,
        'start_row': start_row,
        'end_row': end_row,
        'n_rows': n_rows,
        'sample_rows': len(local_s),
        'q4096_rows': len(local_q),
        'rec_bytes': int(rec_cursor),
        'titles_bytes': int(tit_cursor),
        'vec_bytes': int(vec_p.stat().st_size),
        'verified_cohort_sha256': True,
        'build_s': round(time.monotonic() - t0, 1),
    }
    print(
        f'[shard {s}] VERIFIED OK in {summary["build_s"]:.1f}s '
        f'(vec={summary["vec_bytes"]/1e9:.2f}GB, rec={summary["rec_bytes"]/1e9:.2f}GB, '
        f'titles={summary["titles_bytes"]/1e9:.2f}GB)',
        flush=True,
    )
    return shard_dir, summary


def main():
    os.environ.setdefault('HF_XET_HIGH_PERFORMANCE', '1')
    ap = argparse.ArgumentParser()
    ap.add_argument('--remote', default='gdrive:openalex125m')
    ap.add_argument('--work', default='/content/work_p1')
    ap.add_argument('--shards', default='0-24')
    args = ap.parse_args()

    work = Path(args.work)
    meta_dir = work / 'meta'
    meta_dir.mkdir(parents=True, exist_ok=True)
    remote = args.remote.rstrip('/')

    print(f'Fetching manifest and sample/eval indices from {remote}/meta ...', flush=True)
    rclone_cmd(['copy', f'{remote}/meta', str(meta_dir), '--transfers=2', '--drive-chunk-size=128M'])

    manifest = json.loads((meta_dir / 'manifest.json').read_text())
    sample_idx = np.load(meta_dir / 'sample_20m_idx.i64.npy')
    q4096_idx = np.load(meta_dir / 'q4096_idx.i64.npy')

    todo = parse_shard_spec(args.shards, int(manifest['n_shards']))
    done = list_done_shards(remote)
    remaining = [s for s in todo if s not in done]
    print(f'Shards requested={todo}, already done={sorted(done)}, remaining={remaining}', flush=True)

    if not remaining:
        print('All requested shards already complete!', flush=True)
        return

    # Overlap Drive upload of shard k-1 with HF ingest of shard k (max 1 upload in flight -> <=2 shards on disk)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as up_pool:
        pending_fut: concurrent.futures.Future | None = None
        for s_id in remaining:
            shard_dir, summary = build_one_shard(
                manifest['shards'][s_id],
                manifest['repo'],
                manifest['revision'],
                sample_idx,
                q4096_idx,
                work,
            )
            if pending_fut is not None:
                pending_fut.result()
            pending_fut = up_pool.submit(upload_shard_bundle, s_id, shard_dir, remote, summary)
        if pending_fut is not None:
            pending_fut.result()

    # Check if all 25 shards are now done -> assemble compact eval/q4096.f16.npy on Drive!
    done_now = list_done_shards(remote)
    print(f'Phase 1 worker finished! Total completed shards on Drive: {len(done_now)}/{manifest["n_shards"]}', flush=True)
    if len(done_now) == int(manifest['n_shards']):
        q_dir = work / 'q4096_shards'
        q_dir.mkdir(parents=True, exist_ok=True)
        rclone_cmd(['copy', f'{remote}/q4096_shards', str(q_dir), '--transfers=4'])
        parts = [np.load(q_dir / f'q4096_{i:02d}.f16.npy') for i in range(int(manifest['n_shards']))]
        Q = np.concatenate(parts, axis=0)
        assert Q.shape == (int(manifest['eval_queries']), 768), Q.shape
        eval_dir = work / 'eval'
        eval_dir.mkdir(parents=True, exist_ok=True)
        np.save(eval_dir / 'q4096.f16.npy', Q)
        shutil.copy2(meta_dir / 'q4096_idx.i64.npy', eval_dir / 'q4096.i64.npy')
        rclone_cmd(['copy', str(eval_dir), f'{remote}/eval', '--transfers=2'])
        print(f'Assembled & uploaded eval/q4096.f16.npy {Q.shape} to {remote}/eval!', flush=True)


if __name__ == '__main__':
    main()
