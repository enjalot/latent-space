"""Stage S1: Polite HTTP-Range row-group fetcher for HF `laion/laion-audio-xl` noncommercial parquets."""
from __future__ import annotations

import argparse
import concurrent.futures
import os
import tempfile
import time
import urllib.parse
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import requests

from store import (
    FETCH_ROOT,
    SHM_TMP,
    UA,
    QuiltStore,
    aud_revision,
    decode_audio_to_opus,
    hf_token,
)


def download_parquet_shm(url: str, token: str) -> tuple[Path, int]:
    """Download one HF parquet in a single HTTP GET into /dev/shm (strips Authorization on CDN redirect)."""
    sess = requests.Session()
    sess.headers.update({"User-Agent": UA, "Authorization": f"Bearer {token}"})
    fd, name = tempfile.mkstemp(prefix="hfnc_", suffix=".parquet", dir=SHM_TMP)
    os.close(fd)
    dst = Path(name)
    try:
        for att in range(1, 5):
            try:
                r_head = sess.head(url, allow_redirects=True, timeout=25)
                if r_head.status_code == 429 or r_head.status_code >= 500:
                    time.sleep(min(60, 5 * (2 ** att)))
                    continue
                r_head.raise_for_status()
                final_url = r_head.url
                exp = int(r_head.headers.get("Content-Length") or 0)
                if urllib.parse.urlparse(final_url).hostname != "huggingface.co":
                    sess.headers.pop("Authorization", None)
                got = 0
                with sess.get(final_url, stream=True, timeout=(25, 180)) as r:
                    if r.status_code == 429 or r.status_code >= 500:
                        time.sleep(min(60, 5 * (2 ** att)))
                        continue
                    r.raise_for_status()
                    with open(dst, "wb", buffering=4 * 1024 * 1024) as out:
                        for ch in r.iter_content(chunk_size=4 * 1024 * 1024):
                            if ch:
                                out.write(ch)
                                got += len(ch)
                if got < 1024 or (exp > 0 and got != exp):
                    raise IOError(f"truncated {got}/{exp}")
                return dst, got
            except Exception:
                if att == 4:
                    dst.unlink(missing_ok=True)
                    raise
                time.sleep(min(30, 4 * att))
        raise RuntimeError(f"download retries exhausted for {url}")
    finally:
        sess.close()


def process_file(
    rel_file: str,
    df_file: pd.DataFrame,
    rev: str,
    tok: str,
    store: QuiltStore,
    decode_pool: concurrent.futures.ThreadPoolExecutor,
) -> tuple[int, int, int]:
    """Download one HF noncommercial parquet to /dev/shm (1 GET), decode needed rows, and unlink immediately."""
    todo = [r for r in df_file.itertuples(index=False) if not store.has_cell(int(r.cell)) and store.district_needs(int(r.district)) > 0]
    if not todo:
        return 0, 0, 0

    url = f"https://huggingface.co/datasets/laion/laion-audio-xl/resolve/{rev}/{rel_file}"
    by_rg: dict[int, list] = {}
    for r in todo:
        by_rg.setdefault(int(r.row_group), []).append(r)

    ok_n = 0
    fail_n = 0
    bytes_read = 0
    tmp_pq: Path | None = None
    try:
        t0 = time.monotonic()
        tmp_pq, bytes_read = download_parquet_shm(url, tok)
        pf = pq.ParquetFile(tmp_pq)
        rg_offsets = []
        acc = 0
        for i in range(pf.num_row_groups):
            rg_offsets.append(acc)
            acc += pf.metadata.row_group(i).num_rows

        for rg, items in sorted(by_rg.items()):
            items = [r for r in items if not store.has_cell(int(r.cell)) and store.district_needs(int(r.district)) > 0]
            if not items:
                continue
            tbl = pf.read_row_group(rg, columns=["audio_id", "audio", "spectral_centroid_hz", "short_caption"])
            rg_start = rg_offsets[rg]
            n_rg = len(tbl)
            dec_jobs = []
            for r in items:
                loc = int(r.row_in_file) - rg_start
                if loc < 0 or loc >= n_rg:
                    fail_n += 1
                    store.record_attempt(cell_id=int(r.cell), tier="S1_hosted_nc", host="huggingface.co",
                                         url=url, status="bad_row_idx", error=f"loc={loc} n_rg={n_rg}")
                    continue
                aud_obj = tbl["audio"][loc].as_py()
                ab = aud_obj.get("bytes") if isinstance(aud_obj, dict) else None
                if not ab:
                    fail_n += 1
                    store.record_attempt(cell_id=int(r.cell), tier="S1_hosted_nc", host="huggingface.co",
                                         url=url, status="empty_audio")
                    continue
                aid = int(tbl["audio_id"][loc].as_py())
                sc = tbl["spectral_centroid_hz"][loc].as_py()
                cap = tbl["short_caption"][loc].as_py() or r.caption or ""
                dec_jobs.append((r, aid, ab, float(sc) if sc is not None else None, cap))

            if dec_jobs:
                futs = [
                    decode_pool.submit(decode_audio_to_opus, ab, spectral_centroid_hz=sc, ext_hint=".flac")
                    for (_, _, ab, sc, _) in dec_jobs
                ]
                elapsed_ms = int((time.monotonic() - t0) * 1000)
                for (r, aid, ab, _, cap), fut in zip(dec_jobs, futs):
                    res = fut.result()
                    if res is None:
                        fail_n += 1
                        store.record_attempt(cell_id=int(r.cell), tier="S1_hosted_nc", host="huggingface.co",
                                             url=url, status="decode_fail", elapsed_ms=elapsed_ms)
                        continue
                    wf, opus, sc_u8, dur_s = res
                    saved = store.save_clip(
                        cell_id=int(r.cell), tier="S1_hosted_nc", row_id=int(r.row), audio_id=aid,
                        source=str(r.source), licence=str(r.licence), caption=str(cap),
                        tax_l1=str(r.tax_l1), wf=wf, opus=opus, sc_u8=sc_u8, duration_s=dur_s,
                    )
                    if saved:
                        ok_n += 1
                        store.record_attempt(cell_id=int(r.cell), tier="S1_hosted_nc", host="huggingface.co",
                                             url=url, status="ok", http_code=200, bytes_read=len(ab), elapsed_ms=elapsed_ms)
    except Exception as e:
        fail_n += len(todo)
        store.record_attempt(cell_id=int(todo[0].cell), tier="S1_hosted_nc", host="huggingface.co",
                             url=url, status="error", error=f"{type(e).__name__}: {e}")
    finally:
        if tmp_pq is not None:
            tmp_pq.unlink(missing_ok=True)
    return ok_n, fail_n, bytes_read


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4, help="Concurrent HF parquet range readers")
    ap.add_argument("--decode-workers", type=int, default=6, help="Concurrent ffmpeg decoders")
    ap.add_argument("--max-files", type=int, default=0)
    a = ap.parse_args()

    q = pd.read_parquet(FETCH_ROOT / "quilt_queue.parquet")
    s1 = q[q["stage"] == 1].drop_duplicates("cell").copy()
    print(f"S1 hosted_nc queue: {len(s1):,} cells across {s1['file'].nunique()} parquets", flush=True)

    store = QuiltStore(target_k=6)
    rev = aud_revision()
    tok = hf_token()
    groups = [(f, g) for f, g in s1.groupby("file", sort=True)]
    if a.max_files > 0:
        groups = groups[:a.max_files]

    t0 = time.monotonic()
    tot_ok = tot_fail = tot_bytes = done_files = 0
    with (
        concurrent.futures.ThreadPoolExecutor(max_workers=a.decode_workers) as decode_pool,
        concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as file_pool,
    ):
        futs = {
            file_pool.submit(process_file, f, g, rev, tok, store, decode_pool): f
            for f, g in groups
        }
        for fut in concurrent.futures.as_completed(futs):
            ok_n, fail_n, br = fut.result()
            tot_ok += ok_n
            tot_fail += fail_n
            tot_bytes += br
            done_files += 1
            if done_files % 25 == 0 or done_files == len(groups):
                store.flush()
                dt = time.monotonic() - t0
                print(
                    f"[S1 {done_files}/{len(groups)} files] +{tot_ok:,} ok, {tot_fail:,} fail, "
                    f"rx={tot_bytes/1e9:.2f} GB ({dt/60:.1f}m) | {store.stats_line()}",
                    flush=True,
                )
    store.close()
    print(f"S1 COMPLETE: +{tot_ok:,} clips, {tot_fail:,} fails, {tot_bytes/1e9:.2f} GB read.", flush=True)


if __name__ == "__main__":
    main()
