"""Stage S3: Strict 1 req / 1.2s per-host institutional fetcher (Jamendo, archive.org, xeno-canto)."""
from __future__ import annotations

import argparse
import concurrent.futures
import time
import urllib.parse
from pathlib import Path

import pandas as pd
import requests

from store import (
    FETCH_ROOT,
    UA,
    HostRateLimiter,
    QuiltStore,
    decode_audio_to_opus,
    quote_url,
)

MAX_BYTES = 8 * 1024 * 1024  # 8 MB cap per institutional audio file


def run_host_queue(host: str, df_host: pd.DataFrame, store: QuiltStore, limiter: HostRateLimiter) -> tuple[int, int]:
    sess = requests.Session()
    sess.headers.update({"User-Agent": UA})
    ok_n = 0
    fail_n = 0
    consec_429 = 0
    t0 = time.monotonic()

    # Process primary cells first (ordered by tier_ord, rank)
    for idx, r in enumerate(df_host.itertuples(index=False), 1):
        cid = int(r.cell)
        d = int(r.district)
        if store.has_cell(cid) or store.district_needs(d) <= 0:
            continue
        if store.is_host_blocked(host):
            print(f"[S3 {host}] halted by circuit breaker after {ok_n} ok / {fail_n} fail", flush=True)
            break

        url = quote_url(str(r.url))
        lk = limiter.acquire(host)
        t_req = time.monotonic()
        extra_cd = 0.0
        try:
            with sess.get(url, stream=True, timeout=(15, 30), allow_redirects=True) as resp:
                code = resp.status_code
                ct = (resp.headers.get("Content-Type") or "").lower()
                if code == 429:
                    consec_429 += 1
                    extra_cd = min(300.0, 30.0 * (2 ** consec_429))
                    fail_n += 1
                    store.record_attempt(cell_id=cid, tier="S3_inst", host=host, url=url,
                                         status="rate_limited", http_code=code,
                                         elapsed_ms=int((time.monotonic() - t_req) * 1000))
                    if consec_429 >= 3:
                        print(f"[S3 {host}] 3 consecutive 429s — stopping host politely", flush=True)
                        break
                    continue
                consec_429 = 0
                if code >= 400 or ct.startswith("text/html"):
                    fail_n += 1
                    store.record_attempt(cell_id=cid, tier="S3_inst", host=host, url=url,
                                         status="html" if ct.startswith("text/html") else "http_err",
                                         http_code=code, elapsed_ms=int((time.monotonic() - t_req) * 1000),
                                         block_on_consec=10)
                    continue
                buf = bytearray()
                for ch in resp.iter_content(65536):
                    if ch:
                        buf.extend(ch)
                        if len(buf) >= MAX_BYTES:
                            break
        except Exception as e:
            fail_n += 1
            store.record_attempt(cell_id=cid, tier="S3_inst", host=host, url=url,
                                 status="error", error=f"{type(e).__name__}: {str(e)[:120]}",
                                 elapsed_ms=int((time.monotonic() - t_req) * 1000), block_on_consec=8)
            continue
        finally:
            limiter.release(host, lk, extra_cooldown_s=extra_cd)

        elapsed_ms = int((time.monotonic() - t_req) * 1000)
        ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
        if not ext or len(ext) > 6:
            ext = ".mp3"
        start_s = float(r.start_s) if pd.notna(r.start_s) and len(buf) < MAX_BYTES else 0.0
        res = decode_audio_to_opus(bytes(buf), start_s=start_s, ext_hint=ext)
        if res is None:
            fail_n += 1
            store.record_attempt(cell_id=cid, tier="S3_inst", host=host, url=url,
                                 status="decode_fail", http_code=200, bytes_read=len(buf), elapsed_ms=elapsed_ms)
            continue
        wf, opus, sc_u8, dur_s = res
        saved = store.save_clip(
            cell_id=cid, tier="S3_inst", row_id=int(r.row), audio_id=None,
            source=str(r.source), licence=str(r.licence), caption=str(r.caption or ""),
            tax_l1=str(r.tax_l1 or ""), wf=wf, opus=opus, sc_u8=sc_u8, duration_s=dur_s,
        )
        if saved:
            ok_n += 1
            store.record_attempt(cell_id=cid, tier="S3_inst", host=host, url=url,
                                 status="ok", http_code=200, bytes_read=len(buf), elapsed_ms=elapsed_ms)

        if (ok_n + fail_n) % 100 == 0:
            store.flush()
            dt = time.monotonic() - t0
            print(f"[S3 {host}] +{ok_n:,} ok, {fail_n:,} fail ({dt/60:.1f}m) | {store.stats_line()}", flush=True)

    sess.close()
    print(f"[S3 {host}] DONE: +{ok_n:,} ok, {fail_n:,} fail", flush=True)
    return ok_n, fail_n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=float, default=1.2, help="Min seconds between requests per host")
    a = ap.parse_args()

    q = pd.read_parquet(FETCH_ROOT / "quilt_queue.parquet")
    s3 = q[q["stage"] == 3].sort_values(["tier_ord", "cell", "rank"]).copy()
    print(f"S3 inst_file queue: {len(s3):,} candidates across {s3['cell'].nunique():,} cells", flush=True)
    print(s3["host"].value_counts().to_string(), flush=True)

    store = QuiltStore(target_k=6)
    limiter = HostRateLimiter(min_interval_s=a.interval)
    host_groups = [(h, g) for h, g in s3.groupby("host", sort=True)]

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(host_groups)) as pool:
        futs = [pool.submit(run_host_queue, h, g, store, limiter) for h, g in host_groups]
        tot_ok = tot_fail = 0
        for fut in concurrent.futures.as_completed(futs):
            ok_n, fail_n = fut.result()
            tot_ok += ok_n
            tot_fail += fail_n
    store.close()
    print(f"S3 COMPLETE: +{tot_ok:,} clips, {tot_fail:,} fails.", flush=True)


if __name__ == "__main__":
    main()
