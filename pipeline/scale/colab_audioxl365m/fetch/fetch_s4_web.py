"""Stage S4: Polite, host-interleaved, rate-limited web_file fetcher (Common Crawl etc.).

Guarantees:
  - Max 1 concurrent request per host, >= 1.2s spacing per host (never stalls workers waiting on a heavy host)
  - Global cap: 24 HTTP workers across distinct hosts, 8 concurrent ffmpeg decoders
  - 6 MB stream cap per file, 15s timeout, reject text/html
  - Per-host circuit breaker (drops host on 2 consec 429s, 4 consec 403/5xx/errors, or >90% fail after 15 tries)
  - Short-circuits immediately when a district reaches K=6 clips
"""
from __future__ import annotations

import argparse
import concurrent.futures
import heapq
import threading
import time
import urllib.parse
from collections import deque
from pathlib import Path

import pandas as pd
import requests

from store import (
    FETCH_ROOT,
    UA,
    QuiltStore,
    decode_audio_to_opus,
    is_denied_host,
    quote_url,
)

MAX_BYTES = 6 * 1024 * 1024  # 6 MB stream cap per web audio/video file
_TLS = threading.local()


def get_session() -> requests.Session:
    s = getattr(_TLS, "sess", None)
    if s is None:
        s = requests.Session()
        s.headers.update({"User-Agent": UA})
        ad = requests.adapters.HTTPAdapter(pool_connections=32, pool_maxsize=32)
        s.mount("https://", ad)
        s.mount("http://", ad)
        _TLS.sess = s
    return s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=24, help="Max concurrent HTTP workers across distinct hosts")
    ap.add_argument("--decode-workers", type=int, default=8, help="Max concurrent ffmpeg decoders")
    ap.add_argument("--interval", type=float, default=1.2, help="Min seconds between requests to the same host")
    ap.add_argument("--max-requests", type=int, default=0, help="Optional hard cap on requests for dry/partial runs")
    ap.add_argument("--shard-base", type=int, default=2000, help="Opus shard base index for parallel-safe writes")
    ap.add_argument("--exclude-hosts", type=str, default="", help="Comma-separated hosts to skip (e.g. handled by S3)")
    a = ap.parse_args()

    q = pd.read_parquet(FETCH_ROOT / "quilt_queue.parquet")
    s4 = q[q["stage"] == 4].sort_values(["tier_ord", "cell", "rank"]).copy()
    print(f"S4 web_file queue: {len(s4):,} candidates across {s4['cell'].nunique():,} cells, {s4['host'].nunique():,} hosts", flush=True)

    store = QuiltStore(target_k=6, shard_base=a.shard_base)
    dec_sem = threading.Semaphore(a.decode_workers)
    excl = {h.strip().lower() for h in a.exclude_hosts.split(",") if h.strip()}

    # Build per-host FIFO queues (ordered by tier_ord so primary quilt cells go before backups)
    host_queues: dict[str, deque] = {}
    for r in s4.itertuples(index=False):
        h = str(r.host or "").lower().strip()
        if not h or h in excl or store.is_host_blocked(h):
            continue
        cid = int(r.cell)
        if store.has_cell(cid) or store.district_needs(int(r.district)) <= 0:
            continue
        host_queues.setdefault(h, deque()).append(r)

    print(f"Active S4 queues after skipping filled districts & denied/blocked hosts: {len(host_queues):,} hosts, "
          f"{sum(len(v) for v in host_queues.values()):,} candidates", flush=True)

    # Min-heap of (ready_monotonic_ts, -queue_len, host) so heaviest hosts stay evenly paced alongside tail hosts
    heap: list[tuple[float, int, str]] = []
    now0 = time.monotonic()
    for h, dq in host_queues.items():
        heapq.heappush(heap, (now0, -len(dq), h))

    sched_lock = threading.Lock()
    inflight_hosts: set[str] = set()
    counters = {"sent": 0, "ok": 0, "fail": 0, "skipped_filled": 0, "bytes": 0}
    stop_event = threading.Event()
    t_start = time.monotonic()

    def pop_next_task():
        while not stop_event.is_set():
            sleep_for = 0.0
            with sched_lock:
                if a.max_requests > 0 and counters["sent"] >= a.max_requests:
                    return None
                if not heap:
                    if not inflight_hosts:
                        return None
                    sleep_for = 0.2
                else:
                    ready_t, _, host = heap[0]
                    now = time.monotonic()
                    if ready_t > now:
                        sleep_for = min(0.5, ready_t - now)
                    else:
                        heapq.heappop(heap)
                        dq = host_queues.get(host)
                        if not dq or store.is_host_blocked(host):
                            host_queues.pop(host, None)
                            continue
                        # Find first still-needed candidate in this host's queue
                        chosen = None
                        while dq:
                            cand_row = dq.popleft()
                            cid = int(cand_row.cell)
                            if store.has_cell(cid) or store.district_needs(int(cand_row.district)) <= 0:
                                counters["skipped_filled"] += 1
                                continue
                            chosen = cand_row
                            break
                        if chosen is None:
                            host_queues.pop(host, None)
                            continue
                        inflight_hosts.add(host)
                        counters["sent"] += 1
                        return host, chosen
            if sleep_for > 0:
                time.sleep(sleep_for)
        return None

    def worker():
        sess = get_session()
        while not stop_event.is_set():
            item = pop_next_task()
            if item is None:
                return
            host, r = item
            cid = int(r.cell)
            url = quote_url(str(r.url))
            t_req = time.monotonic()
            extra_cd = 0.0
            buf = None
            status = "error"
            http_code = None
            err_msg = ""
            try:
                with sess.get(url, stream=True, timeout=(10, 15), allow_redirects=True) as resp:
                    http_code = resp.status_code
                    ct = (resp.headers.get("Content-Type") or "").lower()
                    if http_code == 429:
                        status = "rate_limited"
                        extra_cd = 30.0
                    elif http_code >= 400:
                        status = "http_err"
                    elif ct.startswith("text/html") or ct.startswith("application/xhtml"):
                        status = "html"
                    else:
                        b = bytearray()
                        for ch in resp.iter_content(65536):
                            if ch:
                                b.extend(ch)
                                if len(b) >= MAX_BYTES:
                                    break
                        buf = bytes(b)
                        status = "fetched"
            except requests.Timeout:
                status = "timeout"
                err_msg = "timeout"
            except Exception as e:
                status = "error"
                err_msg = f"{type(e).__name__}: {str(e)[:120]}"

            elapsed_ms = int((time.monotonic() - t_req) * 1000)

            # Release host back to heap with strict >= interval spacing BEFORE running ffmpeg decode
            with sched_lock:
                inflight_hosts.discard(host)
                if buf is not None:
                    counters["bytes"] += len(buf)
                dq = host_queues.get(host)
                if dq and not store.is_host_blocked(host):
                    heapq.heappush(heap, (time.monotonic() + a.interval + extra_cd, -len(dq), host))
                else:
                    host_queues.pop(host, None)

            if status == "fetched" and buf is not None:
                ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
                if not ext or len(ext) > 6:
                    ext = ".bin"
                start_s = float(r.start_s) if pd.notna(r.start_s) and len(buf) < MAX_BYTES else 0.0
                with dec_sem:
                    res = decode_audio_to_opus(buf, start_s=start_s, ext_hint=ext)
                if res is not None:
                    wf, opus, sc_u8, dur_s = res
                    saved = store.save_clip(
                        cell_id=cid, tier="S4_web", row_id=int(r.row), audio_id=None,
                        source=str(r.source), licence=str(r.licence), caption=str(r.caption or ""),
                        tax_l1=str(r.tax_l1 or ""), wf=wf, opus=opus, sc_u8=sc_u8, duration_s=dur_s,
                    )
                    store.record_attempt(cell_id=cid, tier="S4_web", host=host, url=url,
                                         status="ok", http_code=http_code, bytes_read=len(buf), elapsed_ms=elapsed_ms)
                    with sched_lock:
                        if saved:
                            counters["ok"] += 1
                else:
                    store.record_attempt(cell_id=cid, tier="S4_web", host=host, url=url,
                                         status="decode_fail", http_code=http_code, bytes_read=len(buf), elapsed_ms=elapsed_ms)
                    with sched_lock:
                        counters["fail"] += 1
            else:
                tripped = store.record_attempt(cell_id=cid, tier="S4_web", host=host, url=url,
                                               status=status, http_code=http_code, error=err_msg, elapsed_ms=elapsed_ms)
                with sched_lock:
                    counters["fail"] += 1
                    if tripped:
                        host_queues.pop(host, None)

    def reporter():
        while not stop_event.wait(30.0):
            store.flush()
            with sched_lock:
                sent = counters["sent"]
                ok = counters["ok"]
                fail = counters["fail"]
                sk = counters["skipped_filled"]
                rx = counters["bytes"]
                rem_h = len(host_queues)
            dt = time.monotonic() - t_start
            rate = sent / max(dt, 1.0)
            print(
                f"[S4 {dt/60:5.1f}m] sent={sent:,} ({rate:.1f}/s) ok={ok:,} fail={fail:,} "
                f"skip={sk:,} rem_hosts={rem_h:,} rx={rx/1e9:.2f}GB | {store.stats_line()}",
                flush=True,
            )

    rep_t = threading.Thread(target=reporter, daemon=True)
    rep_t.start()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
            futs = [pool.submit(worker) for _ in range(a.workers)]
            for fut in futs:
                fut.result()
    finally:
        stop_event.set()
        store.close()
    dt = time.monotonic() - t_start
    print(
        f"S4 COMPLETE in {dt/60:.1f}m: sent={counters['sent']:,} ok={counters['ok']:,} "
        f"fail={counters['fail']:,} rx={counters['bytes']/1e9:.2f} GB.",
        flush=True,
    )


if __name__ == "__main__":
    main()
