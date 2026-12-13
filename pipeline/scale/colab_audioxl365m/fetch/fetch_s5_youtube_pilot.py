"""Stage S5: Ultra-polite YouTube Pilot (Pilot A: 3,000 cells, or K=6 quilt YouTube cells) with hard safety brake.

Safety & rate-limit protections:
  - 1-2 workers max, jittered 3.0-5.0s sleep after every video fetch (~12-20 videos/min)
  - Groups multiple target cells sharing one youtube_id into ONE yt-dlp --download-sections call
  - Hard circuit breaker: HALTS IMMEDIATELY on 3 consecutive bot-check/429 errors OR >5% rate-limit rate
    over a rolling 40-video window (protects host IP reputation)
  - Every successful clip is stored straight into fetch_quilt/ (zero wasted downloads)
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import random
import re
import subprocess
import tempfile
import time
from collections import Counter, deque
from pathlib import Path

import numpy as np
import pandas as pd

from store import (
    BUILD_ROOT,
    FETCH_ROOT,
    FFMPEG,
    NODE,
    SHM_TMP,
    SP_ROOT,
    YTDLP,
    QuiltStore,
    decode_audio_to_opus,
)

RATE_LIMIT_RE = re.compile(
    r"(?:429|too many requests|sign in to confirm|not a bot|captcha|rate limit|temporarily blocked)",
    re.IGNORECASE,
)


def classify_yt_error(stderr: str) -> tuple[str, bool]:
    s = stderr.lower()
    if RATE_LIMIT_RE.search(s):
        return "bot_or_429", True
    if "private video" in s:
        return "private", False
    if "video unavailable" in s or "this video is unavailable" in s or "has been removed" in s or "account associated" in s or "terminated" in s:
        return "unavailable", False
    if "sign in to confirm your age" in s or "age-restricted" in s:
        return "age_restricted", False
    if "not available in your country" in s or "geo" in s:
        return "geo_blocked", False
    if "copyright" in s or "blocked it" in s:
        return "copyright", False
    if "live event" in s or "premiere" in s or "members-only" in s:
        return "restricted", False
    return "other_ytdlp", False


def select_pilot_targets(mode: str, n_cells: int, seed: int, store: QuiltStore) -> pd.DataFrame:
    if mode == "coverage":
        from coverage_queue import coverage_targets
        return coverage_targets(store)
    cand = pd.read_parquet(SP_ROOT / "candidates.parquet")
    yt = cand[cand["fetch_class"] == "youtube"].copy()
    if mode == "pilot_a":
        # Exact plan.md Pilot A: seeded random 3,000 cells from all YouTube-listed cells, first shared-order candidate
        first_yt = yt.sort_values(["cell", "rank"]).drop_duplicates("cell")
        rng = np.random.default_rng(seed)
        all_cells = np.sort(first_yt["cell"].to_numpy())
        picked = set(rng.choice(all_cells, size=min(n_cells, len(all_cells)), replace=False).tolist())
        sub = first_yt[first_yt["cell"].isin(picked)].copy()
        # Filter out cells already filled OR already attempted in S5_pilot_a (resumable without retrying dead vids)
        tried = {int(r[0]) for r in store.conn.execute("SELECT DISTINCT cell_id FROM attempts WHERE tier='S5_pilot_a'")}
        sub = sub[~sub["cell"].map(lambda c: store.has_cell(int(c)) or int(c) in tried)].copy()
        return sub
    elif mode == "quilt_shared":
        # Prioritize YouTube cells strictly needed for K=6 using exact LIVE store.district_needs(d),
        # enforcing max 1 clip per (district, youtube_id) across all runs for acoustic diversity!
        q = pd.read_parquet(FETCH_ROOT / "quilt_queue.parquet")
        qy = q[q["stage"] == 5].sort_values(["cell", "rank"]).drop_duplicates("cell").copy()
        # Exclude cells already filled or permanently failed (allow retrying previous bot_or_429 after cool-off)
        tried_perm = {
            int(r[0]) for r in store.conn.execute(
                "SELECT DISTINCT cell_id FROM attempts "
                "WHERE tier IN ('S5_pilot_a','S5_quilt_shared') AND status != 'bot_or_429'"
            )
        }
        # Also track (district, youtube_id) pairs already present in clips so a district never repeats a video
        used_dv: set[tuple[int, str]] = set()
        for d_id, url_s in store.conn.execute(
            "SELECT c.district, a.url FROM clips c JOIN attempts a ON c.cell_id = a.cell_id "
            "WHERE a.host = 'www.youtube.com' AND a.status = 'ok'"
        ):
            if url_s and "v=" in url_s:
                used_dv.add((int(d_id), url_s.split("v=", 1)[1].split("&", 1)[0]))

        qy = qy[~qy["cell"].map(lambda c: store.has_cell(int(c)) or int(c) in tried_perm)].copy()
        qy = qy[qy["district"].map(lambda d: store.district_needs(int(d)) > 0)].copy()
        if used_dv:
            qy = qy[~qy.apply(lambda r: (int(r["district"]), str(r["youtube_id"])) in used_dv, axis=1)].copy()
        # Enforce max 1 cell per (district, youtube_id) within this batch
        qy = qy.sort_values("score", ascending=False).drop_duplicates(["district", "youtube_id"])
        qy["vdeg"] = qy.groupby("youtube_id")["cell"].transform("size")
        qy = qy.sort_values(["vdeg", "youtube_id", "score"], ascending=[False, True, False])
        return qy
    else:
        raise ValueError(f"Unknown mode: {mode}")


def source_window(row) -> float:
    start = float(row.start_s) if pd.notna(row.start_s) and float(row.start_s) >= 0 else 0.0
    end = float(row.end_s) if pd.notna(row.end_s) else start + 8.0
    return min(8.0, end - start) if end > start else 8.0


def use_full_download(rows, mode: str = 'auto') -> bool:
    """Late timestamps need range downloads, not the first 160 MiB of a long stream.

    Retain shared-stream reuse for six or more samples in the first 30 minutes.
    The explicit shared mode is retained for controlled comparisons.
    """
    if mode == 'sections' or len(rows) < 6:
        return False
    if mode == 'shared':
        return True
    return all((float(r.start_s) if pd.notna(r.start_s) and float(r.start_s) >= 0 else 0.0)
               + source_window(r) <= 1800 for r in rows)


def fetch_video_sections(vid: str, rows: list, td: Path) -> tuple[dict[int, tuple[Path, int]], str]:
    """Download one or more short time sections from a single YouTube video in one yt-dlp call."""
    # Deduplicate/prepare sections (each section is 8s window starting at start_s)
    sec_args = []
    sec_ranges = []
    for i, r in enumerate(rows):
        s0 = float(r.start_s) if pd.notna(r.start_s) and float(r.start_s) >= 0 else 0.0
        e_raw = float(r.end_s) if pd.notna(r.end_s) and float(r.end_s) > s0 else s0 + 8.0
        s1 = min(s0 + 8.0, e_raw)
        sec_args.extend(["--download-sections", f"*{s0:.1f}-{s1:.1f}"])
        sec_ranges.append((int(r.cell), s0, s1))

    # Multi-section output template uses section_number when >1 section
    if len(rows) == 1:
        out_tpl = str(td / f"{vid}_s1.%(ext)s")
    else:
        out_tpl = str(td / f"{vid}_s%(autonumber)d.%(ext)s")

    cmd = [
        YTDLP,
        "--no-playlist",
        "--quiet",
        "--no-warnings",
        "--socket-timeout", "20",
        "--retries", "1",
        "--fragment-retries", "1",
        "--js-runtimes", f"node:{NODE}",
        "--ffmpeg-location", FFMPEG,
        "-f", "bestaudio[ext=webm]/bestaudio[ext=m4a]/bestaudio",
        *sec_args,
        "-o", out_tpl,
        f"https://www.youtube.com/watch?v={vid}",
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=min(240, 75 + 20 * len(rows)))
    except subprocess.TimeoutExpired:
        return {}, "timeout"

    if p.returncode != 0:
        err = (p.stderr or p.stdout or "").strip()
        return {}, err or f"rc={p.returncode}"

    files = sorted(td.glob(f"{vid}_s*.*"))
    out_map: dict[int, tuple[Path, int]] = {}
    if len(rows) == 1 and files:
        out_map[int(rows[0].cell)] = (files[0], files[0].stat().st_size)
    else:
        # Match autonumber files (1-based) back to rows
        for f in files:
            m = re.search(r"_s0*(\d+)\.", f.name)
            if m:
                idx = int(m.group(1)) - 1
                if 0 <= idx < len(rows):
                    out_map[int(rows[idx].cell)] = (f, f.stat().st_size)
    return out_map, ""


def fetch_video_full_audio(vid: str, td: Path) -> tuple[Path | None, int, str]:
    """Download a compact (~48-64kbps) audio-only stream ONCE into /dev/shm when a video serves >=6 districts."""
    out_tpl = str(td / f"{vid}_full.%(ext)s")
    cmd = [
        YTDLP,
        "--no-playlist",
        "--quiet",
        "--no-warnings",
        "--socket-timeout", "25",
        "--retries", "1",
        "--fragment-retries", "1",
        "--max-filesize", "160M",
        "--js-runtimes", f"node:{NODE}",
        "--ffmpeg-location", FFMPEG,
        # Output is 20kbps mono Opus, so 48-70kbps audio is 3-4x smaller & faster than 160kbps bestaudio
        "-f", "bestaudio[abr<=70]/worstaudio[abr>=32]/bestaudio",
        "-o", out_tpl,
        f"https://www.youtube.com/watch?v={vid}",
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        return None, 0, "timeout"
    if p.returncode != 0:
        err = (p.stderr or p.stdout or "").strip()
        return None, 0, err or f"rc={p.returncode}"
    files = sorted(td.glob(f"{vid}_full.*"))
    if not files:
        return None, 0, "no_output_file"
    return files[0], files[0].stat().st_size, ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["pilot_a", "quilt_shared", "coverage"], default="pilot_a")
    ap.add_argument("--n-cells", type=int, default=3000, help="Target cells for pilot_a")
    ap.add_argument("--max-videos", type=int, default=200, help="Hard cap on distinct videos in this run")
    ap.add_argument("--sleep-min", type=float, default=3.0, help="Min jittered sleep (s) between videos")
    ap.add_argument("--sleep-max", type=float, default=5.0, help="Max jittered sleep (s) between videos")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--shard-base", type=int, default=1000)
    ap.add_argument("--download-mode", choices=['auto', 'shared', 'sections'], default='auto',
                    help='Auto seeks requested sections for timestamps beyond the first 30 minutes')
    ap.add_argument("--dry-run", action="store_true", help="Report the bounded queue without downloading")
    a = ap.parse_args()

    store = QuiltStore(target_k=6, shard_base=a.shard_base)
    targets = select_pilot_targets(a.mode, a.n_cells, a.seed, store)

    # Group by youtube_id (preserving order)
    vid_groups: list[tuple[str, list]] = []
    seen_vids: dict[str, int] = {}
    for r in targets.itertuples(index=False):
        vid = str(r.youtube_id)
        if vid not in seen_vids:
            seen_vids[vid] = len(vid_groups)
            vid_groups.append((vid, [r]))
        else:
            vid_groups[seen_vids[vid]][1].append(r)

    if a.max_videos > 0:
        vid_groups = vid_groups[:a.max_videos]

    tot_target_cells = sum(len(rows) for _, rows in vid_groups)
    print(
        f"YouTube {a.mode}: running {len(vid_groups):,} distinct videos covering {tot_target_cells:,} cells "
        f"(sleep={a.sleep_min}-{a.sleep_max}s, hard-halt on 3 consec bot/429 or >5% rate-limit)",
        flush=True,
    )

    if a.dry_run:
        print(json.dumps({"videos": len(vid_groups), "cells": tot_target_cells,
                          "max_cells_per_video": max((len(r) for _, r in vid_groups), default=0),
                          "download_mode": a.download_mode,
                          "full_stream_videos": sum(use_full_download(rows, a.download_mode) for _, rows in vid_groups)}))
        store.close()
        return

    stats = Counter()
    consec_rl = 0
    recent_rl: deque[int] = deque(maxlen=40)
    halted_reason = None
    vid_times: list[float] = []
    clip_bytes: list[int] = []
    t0 = time.monotonic()

    with (
        tempfile.TemporaryDirectory(prefix="ytpilot_", dir=SHM_TMP) as td_s,
        concurrent.futures.ThreadPoolExecutor(max_workers=6) as dec_pool,
    ):
        td = Path(td_s)
        for v_idx, (vid, rows) in enumerate(vid_groups, 1):
            if a.mode == "quilt_shared":
                rows = [r for r in rows if not store.has_cell(int(r.cell)) and store.district_needs(int(r.district)) > 0]
            else:
                rows = [r for r in rows if not store.has_cell(int(r.cell))]
            if not rows:
                continue

            tv = time.monotonic()
            url = f"https://www.youtube.com/watch?v={vid}"
            use_full = use_full_download(rows, a.download_mode)
            stats['full_stream_videos' if use_full else 'section_videos'] += 1
            full_fp: Path | None = None
            full_sz = 0
            file_map: dict[int, tuple[Path, int]] = {}
            if use_full:
                full_fp, full_sz, err = fetch_video_full_audio(vid, td)
            else:
                file_map, err = fetch_video_sections(vid, rows, td)
            dt_v = time.monotonic() - tv
            vid_times.append(dt_v)

            if err:
                cls_err, is_rl = classify_yt_error(err)
                stats[f"vid_fail:{cls_err}"] += 1
                stats["vids_failed"] += 1
                for r in rows:
                    store.record_attempt(
                        cell_id=int(r.cell), tier=f"S5_{a.mode}", host="www.youtube.com",
                        url=url, status=cls_err, error=err[-180:], elapsed_ms=int(dt_v * 1000),
                    )
                    stats["cells_failed"] += 1
                if is_rl:
                    consec_rl += 1
                    recent_rl.append(1)
                else:
                    consec_rl = 0
                    recent_rl.append(0)
            elif use_full and full_fp is not None:
                consec_rl = 0
                recent_rl.append(0)
                futs = [
                    (r, dec_pool.submit(
                        decode_audio_to_opus,
                        full_fp,
                        start_s=float(r.start_s) if pd.notna(r.start_s) else 0.0, return_start=True,
                        window_s=source_window(r),
                    ))
                    for r in rows
                ]
                v_ok = 0
                per_cell_raw = full_sz // max(1, len(rows))
                for r, fut in futs:
                    cid = int(r.cell)
                    res = fut.result()
                    if res is None:
                        stats["cells_decode_fail"] += 1
                        store.record_attempt(
                            cell_id=cid, tier=f"S5_{a.mode}", host="www.youtube.com",
                            url=url, status="decode_fail", bytes_read=per_cell_raw, elapsed_ms=int(dt_v * 1000),
                        )
                        continue
                    wf, opus, sc_u8, dur_s, preview_start = res
                    saved = store.save_clip(
                        cell_id=cid, tier=f"S5_{a.mode}", row_id=int(r.row), audio_id=None,
                        source=str(r.source), licence=str(r.licence), caption=str(r.caption or ""),
                        tax_l1=str(r.tax_l1 or ""), wf=wf, opus=opus, sc_u8=sc_u8, duration_s=dur_s, preview_start_s=preview_start,
                    )
                    if saved:
                        v_ok += 1
                        clip_bytes.append(per_cell_raw)
                        stats["cells_ok"] += 1
                        store.record_attempt(
                            cell_id=cid, tier=f"S5_{a.mode}", host="www.youtube.com",
                            url=url, status="ok", http_code=200, bytes_read=per_cell_raw, elapsed_ms=int(dt_v * 1000),
                        )
                full_fp.unlink(missing_ok=True)
                if v_ok > 0:
                    stats["vids_ok"] += 1
                else:
                    stats["vids_failed"] += 1
            else:
                consec_rl = 0
                recent_rl.append(0)
                v_ok = 0
                for r in rows:
                    cid = int(r.cell)
                    pair = file_map.get(cid)
                    if not pair:
                        stats["cells_missing_section"] += 1
                        store.record_attempt(
                            cell_id=cid, tier=f"S5_{a.mode}", host="www.youtube.com",
                            url=url, status="missing_section", elapsed_ms=int(dt_v * 1000),
                        )
                        continue
                    fp, raw_sz = pair
                    res = decode_audio_to_opus(fp, return_start=True)
                    section_start = float(r.start_s) if pd.notna(r.start_s) and float(r.start_s) >= 0 else 0.0
                    fp.unlink(missing_ok=True)
                    if res is None:
                        stats["cells_decode_fail"] += 1
                        store.record_attempt(
                            cell_id=cid, tier=f"S5_{a.mode}", host="www.youtube.com",
                            url=url, status="decode_fail", bytes_read=raw_sz, elapsed_ms=int(dt_v * 1000),
                        )
                        continue
                    wf, opus, sc_u8, dur_s, preview_start = res
                    preview_start += section_start
                    saved = store.save_clip(
                        cell_id=cid, tier=f"S5_{a.mode}", row_id=int(r.row), audio_id=None,
                        source=str(r.source), licence=str(r.licence), caption=str(r.caption or ""),
                        tax_l1=str(r.tax_l1 or ""), wf=wf, opus=opus, sc_u8=sc_u8, duration_s=dur_s, preview_start_s=preview_start,
                    )
                    if saved:
                        v_ok += 1
                        clip_bytes.append(raw_sz)
                        stats["cells_ok"] += 1
                        store.record_attempt(
                            cell_id=cid, tier=f"S5_{a.mode}", host="www.youtube.com",
                            url=url, status="ok", http_code=200, bytes_read=raw_sz, elapsed_ms=int(dt_v * 1000),
                        )
                if v_ok > 0:
                    stats["vids_ok"] += 1
                else:
                    stats["vids_failed"] += 1

            # Clean any leftover temp files for this video
            for leftover in td.glob(f"{vid}_*"):
                leftover.unlink(missing_ok=True)

            # Hard circuit-breaker check
            if consec_rl >= 3:
                halted_reason = f"3 consecutive rate-limit/bot-check errors (last: {err[-120:]})"
                print(f"[YT HALT] {halted_reason}", flush=True)
                break
            if len(recent_rl) >= 20 and sum(recent_rl) / len(recent_rl) > 0.05:
                halted_reason = f"Rolling rate-limit/bot rate exceeded 5% ({sum(recent_rl)}/{len(recent_rl)})"
                print(f"[YT HALT] {halted_reason}", flush=True)
                break

            if v_idx % 5 == 0 or v_idx == len(vid_groups):
                store.flush()
                v_done = stats["vids_ok"] + stats["vids_failed"]
                rate_ok = 100.0 * stats["vids_ok"] / max(1, v_done)
                dt_all = time.monotonic() - t0
                print(
                    f"[YT {v_idx}/{len(vid_groups)} vids | {dt_all/60:.1f}m] "
                    f"vids_ok={stats['vids_ok']}/{v_done} ({rate_ok:.1f}%) "
                    f"cells_ok={stats['cells_ok']:,} med_s={np.median(vid_times):.1f}s "
                    f"rl_win={sum(recent_rl)}/{len(recent_rl)} | {store.stats_line()}",
                    flush=True,
                )

            if v_idx < len(vid_groups):
                time.sleep(random.uniform(a.sleep_min, a.sleep_max))

    store.close()
    v_done = stats["vids_ok"] + stats["vids_failed"]
    report = {
        "mode": a.mode,
        "download_mode": a.download_mode,
        "videos_attempted": v_done,
        "videos_ok": stats["vids_ok"],
        "videos_failed": stats["vids_failed"],
        "video_success_pct": round(100.0 * stats["vids_ok"] / max(1, v_done), 2),
        "cells_ok": stats["cells_ok"],
        "cells_failed": stats["cells_failed"] + stats["cells_decode_fail"] + stats["cells_missing_section"],
        "median_video_s": round(float(np.median(vid_times)), 2) if vid_times else 0.0,
        "median_raw_kb": round(float(np.median(clip_bytes)) / 1024.0, 1) if clip_bytes else 0.0,
        "total_raw_mb": round(sum(clip_bytes) / 1e6, 2),
        "wall_s": round(time.monotonic() - t0, 1),
        "halted_reason": halted_reason,
        "breakdown": dict(stats),
    }
    rep_p = FETCH_ROOT / f"youtube_{a.mode}_report.json"
    rep_p.write_text(json.dumps(report, indent=2) + "\n")
    print("YOUTUBE REPORT:", json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
