"""Stage S2: Streaming HF tar fetcher for `laion/synthetic_vocal_bursts` (zero raw disk footprint)."""
from __future__ import annotations

import argparse
import concurrent.futures
import tarfile
import time
import urllib.parse
from pathlib import Path

import pandas as pd
import requests

from store import (
    FETCH_ROOT,
    UA,
    QuiltStore,
    decode_audio_to_opus,
    hf_token,
)


def process_tar(
    repo: str,
    tar_name: str,
    df_tar: pd.DataFrame,
    tok: str,
    store: QuiltStore,
    decode_pool: concurrent.futures.ThreadPoolExecutor,
) -> tuple[int, int, int]:
    """Stream one HF tar sequentially, extracting ONLY needed stems and stopping early once all are found."""
    needed_by_stem: dict[str, list] = {}
    for r in df_tar.itertuples(index=False):
        cid = int(r.cell)
        if store.has_cell(cid) or store.district_needs(int(r.district)) <= 0:
            continue
        mid = str(r.media_id)
        stem = mid.split(".tar/", 1)[1] if ".tar/" in mid else mid
        needed_by_stem.setdefault(stem, []).append(r)

    if not needed_by_stem:
        return 0, 0, 0

    url = f"https://huggingface.co/{repo}/resolve/main/{tar_name}"
    ok_n = 0
    fail_n = 0
    bytes_read = 0

    for att in range(1, 4):
        try:
            sess = requests.Session()
            sess.headers.update({"User-Agent": UA, "Authorization": f"Bearer {tok}"})
            # Follow redirect manually so we strip Authorization on CDN host
            r_head = sess.head(url, allow_redirects=True, timeout=25)
            if r_head.status_code == 429 or r_head.status_code >= 500:
                time.sleep(min(60, 5 * (2 ** att)))
                continue
            r_head.raise_for_status()
            final_url = r_head.url
            if urllib.parse.urlparse(final_url).hostname != "huggingface.co":
                sess.headers.pop("Authorization", None)

            t0 = time.monotonic()
            with sess.get(final_url, stream=True, timeout=(25, 120)) as resp:
                resp.raise_for_status()
                resp.raw.decode_content = False
                tf = tarfile.open(fileobj=resp.raw, mode="r|", bufsize=1024 * 1024)
                pending_futs = []
                remaining = set(needed_by_stem.keys())
                for member in tf:
                    if not member.isfile():
                        continue
                    mname = Path(member.name).name
                    stem = Path(mname).stem
                    ext = Path(mname).suffix.lower()
                    if stem in remaining and ext in (".mp3", ".wav", ".flac", ".ogg", ".m4a", ".opus"):
                        fobj = tf.extractfile(member)
                        if fobj is None:
                            continue
                        raw = fobj.read()
                        bytes_read += len(raw)
                        rows_for_stem = needed_by_stem[stem]
                        remaining.discard(stem)
                        # Decode once and apply to any needed cell using this stem
                        fut = decode_pool.submit(decode_audio_to_opus, raw, ext_hint=ext)
                        pending_futs.append((rows_for_stem, len(raw), fut))
                        if not remaining:
                            break
                elapsed_ms = int((time.monotonic() - t0) * 1000)
                for rows_for_stem, rlen, fut in pending_futs:
                    res = fut.result()
                    for r in rows_for_stem:
                        cid = int(r.cell)
                        if store.has_cell(cid) or store.district_needs(int(r.district)) <= 0:
                            continue
                        if res is None:
                            fail_n += 1
                            store.record_attempt(cell_id=cid, tier="S2_hf_tar", host="huggingface.co",
                                                 url=url, status="decode_fail", elapsed_ms=elapsed_ms)
                            continue
                        wf, opus, sc_u8, dur_s = res
                        saved = store.save_clip(
                            cell_id=cid, tier="S2_hf_tar", row_id=int(r.row), audio_id=None,
                            source=str(r.source), licence=str(r.licence), caption=str(r.caption or ""),
                            tax_l1=str(r.tax_l1 or ""), wf=wf, opus=opus, sc_u8=sc_u8, duration_s=dur_s,
                        )
                        if saved:
                            ok_n += 1
                            store.record_attempt(cell_id=cid, tier="S2_hf_tar", host="huggingface.co",
                                                 url=url, status="ok", http_code=200, bytes_read=rlen, elapsed_ms=elapsed_ms)
            sess.close()
            return ok_n, fail_n, bytes_read
        except Exception as e:
            if att == 3:
                first_row = next(iter(needed_by_stem.values()))[0]
                store.record_attempt(cell_id=int(first_row.cell), tier="S2_hf_tar", host="huggingface.co",
                                     url=url, status="error", error=f"{type(e).__name__}: {e}")
                fail_n += sum(len(v) for v in needed_by_stem.values())
                return ok_n, fail_n, bytes_read
            time.sleep(min(30, 5 * att))
    return ok_n, fail_n, bytes_read


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=3, help="Concurrent tar streams")
    ap.add_argument("--decode-workers", type=int, default=6, help="Concurrent ffmpeg decoders")
    ap.add_argument("--max-tars", type=int, default=0)
    a = ap.parse_args()

    q = pd.read_parquet(FETCH_ROOT / "quilt_queue.parquet")
    s2 = q[(q["stage"] == 2) & q["media_id"].str.contains(r"\.tar/", na=False)].drop_duplicates("cell").copy()
    s2["tar_name"] = s2["media_id"].str.split(".tar/").str[0] + ".tar"
    s2["repo"] = s2["landing_url"].str.split("huggingface.co/").str[-1].str.replace("collections/", "datasets/", regex=False)
    print(f"S2 hf_tar queue: {len(s2):,} cells across {s2.groupby(['repo','tar_name']).ngroups} tars", flush=True)

    store = QuiltStore(target_k=6)
    tok = hf_token()
    groups = [(repo, tar_name, g) for (repo, tar_name), g in s2.groupby(["repo", "tar_name"], sort=True)]
    if a.max_tars > 0:
        groups = groups[:a.max_tars]

    t0 = time.monotonic()
    tot_ok = tot_fail = tot_bytes = done_tars = 0
    with (
        concurrent.futures.ThreadPoolExecutor(max_workers=a.decode_workers) as decode_pool,
        concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as tar_pool,
    ):
        futs = {
            tar_pool.submit(process_tar, repo, tar_name, g, tok, store, decode_pool): tar_name
            for repo, tar_name, g in groups
        }
        for fut in concurrent.futures.as_completed(futs):
            ok_n, fail_n, br = fut.result()
            tot_ok += ok_n
            tot_fail += fail_n
            tot_bytes += br
            done_tars += 1
            if done_tars % 10 == 0 or done_tars == len(groups):
                store.flush()
                dt = time.monotonic() - t0
                print(
                    f"[S2 {done_tars}/{len(groups)} tars] +{tot_ok:,} ok, {tot_fail:,} fail, "
                    f"extracted={tot_bytes/1e9:.2f} GB ({dt/60:.1f}m) | {store.stats_line()}",
                    flush=True,
                )
    store.close()
    print(f"S2 COMPLETE: +{tot_ok:,} clips, {tot_fail:,} fails.", flush=True)


if __name__ == "__main__":
    main()
