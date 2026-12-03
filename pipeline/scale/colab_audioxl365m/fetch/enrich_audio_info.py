"""Ultra-gentle, low-RAM enrichment of `audioxl365m/baked/info/f*.gzm` shards.

For every row in every cell (all 365M rows across 38 shards, ~2.4 GB total):
  1. Attaches exact timestamped YouTube URLs (`https://www.youtube.com/watch?v=<ytid>&t=<start>s`)
     from mmap'd `sample_plan/rows/{ytid.S11.npy, start.f32.npy}` (zero extra RAM!).
  2. Adds `&t=<start>s` to existing YouTube medoid URLs if missing.
  3. Hoists rich-caption medoid rows to the top of each cell's NDJSON so the first rows visible
     in the expanded cell drawer have real captions and clickable links.

Designed to stay out of the way of priority campaigns on gsv:
  - Uses mmap'd numpy arrays (~0.5 GB RAM)
  - 2 workers max (run under `nice -n 19 ionice -c3`)
  - Resumable per-shard atomic write + final atomic `cells.bin` update
"""
from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "pipeline"))
from hexmap.writer import MEM, Members  # noqa: E402

BUILD = Path("/data2/hunt-lab/hexmap/build/audioxl365m")
BUNDLE = Path("/data2/hunt-lab/hexmap/audioxl365m")
INFO_DIR = BUNDLE / "baked" / "info"
OUT_TMP = BUILD / "info_enriched_tmp"


def enrich_shard(sh_idx: int, rel_file: str, cell_ids: np.ndarray, old_offs: np.ndarray, old_lens: np.ndarray) -> tuple[int, list[tuple[int, int, int]], int]:
    """Rewrite one f<sh>.gzm shard into OUT_TMP, returning new (cell_id, off, ln) tuples."""
    src_p = BUNDLE / rel_file
    dst_p = OUT_TMP / Path(rel_file).name
    meta_p = OUT_TMP / f"{Path(rel_file).stem}.idx.npy"

    # Skip if already completed in an earlier run
    if dst_p.exists() and meta_p.exists():
        arr = np.load(meta_p)
        return sh_idx, [(int(r[0]), int(r[1]), int(r[2])) for r in arr], 0

    man = json.loads((BUNDLE / "manifest.json").read_text())
    M = Members(BUNDLE, man)
    ytid = np.load(BUILD / "sample_plan/rows/ytid.S11.npy", mmap_mode="r")
    start_s = np.load(BUILD / "sample_plan/rows/start.f32.npy", mmap_mode="r")

    new_meta = []
    added_links = 0
    off_cur = 0
    tmp_dst = dst_p.with_suffix(".gzm.part")

    with src_p.open("rb") as fin, tmp_dst.open("wb", buffering=4 * 1024 * 1024) as fout:
        for cid, old_off, old_ln in zip(cell_ids.tolist(), old_offs.tolist(), old_lens.tolist()):
            fin.seek(old_off)
            raw = gzip.decompress(fin.read(old_ln)).decode("utf-8")
            lines = [ln for ln in raw.splitlines() if ln]
            mem_refs = M.cell(cid)["ref"]
            n_m = len(mem_refs)

            recs = []
            for i, ln in enumerate(lines):
                r = json.loads(ln)
                if i < n_m:
                    gid = int(mem_refs[i])
                    yt_b = bytes(ytid[gid]).rstrip(b"\x00")
                    if yt_b:
                        st = float(start_s[gid])
                        t_part = f"&t={int(st)}s" if (np.isfinite(st) and st >= 1.0) else ""
                        u_cur = r.get("u")
                        if not u_cur:
                            r["u"] = f"https://www.youtube.com/watch?v={yt_b.decode('ascii')}{t_part}"
                            added_links += 1
                        elif "youtube.com/watch?v=" in u_cur and "&t=" not in u_cur and t_part:
                            r["u"] = u_cur + t_part
                # Clean rich-caption priority key: medoids with real caption first
                t_val = r.get("t", "")
                l3_val = r.get("l3", "")
                is_rich = bool(t_val) and (not l3_val or not str(t_val).startswith(str(l3_val)))
                has_u = bool(r.get("u"))
                prio = 0 if (is_rich and has_u) else (1 if is_rich else (2 if has_u else 3))
                recs.append((prio, i, r))

            recs.sort(key=lambda x: (x[0], x[1]))
            out_ndjson = "\n".join(json.dumps(x[2], ensure_ascii=False, separators=(",", ":")) for x in recs).encode("utf-8")
            gz_bytes = gzip.compress(out_ndjson, compresslevel=5, mtime=0)
            fout.write(gz_bytes)
            ln_new = len(gz_bytes)
            new_meta.append((cid, off_cur, ln_new))
            off_cur += ln_new

    tmp_dst.replace(dst_p)
    np.save(meta_p, np.array(new_meta, dtype=np.int64))
    return sh_idx, new_meta, added_links


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2, help="Max worker processes (keep <=2 to leave CPU for priority jobs)")
    a = ap.parse_args()

    t0 = time.monotonic()
    OUT_TMP.mkdir(parents=True, exist_ok=True)
    man = json.loads((BUNDLE / "manifest.json").read_text())
    files = man["baked"]["info"]["files"]
    idx_dt = np.dtype([("sh", "<u2"), ("res", "<u2"), ("ln", "<u4"), ("off", "<u8")])
    old_idx = np.fromfile(INFO_DIR / "cells.bin", dtype=idx_dt)
    nc = len(old_idx)
    print(f"Enriching {len(files)} baked/info shards ({nc:,} cells) with {a.workers} gentle workers...", flush=True)

    # Group cells by shard preserving offset order
    jobs = []
    for sh_i, rel_f in enumerate(files):
        cids = np.flatnonzero(old_idx["sh"] == sh_i)
        o = np.argsort(old_idx["off"][cids])
        cids = cids[o]
        jobs.append((sh_i, rel_f, cids, old_idx["off"][cids].copy(), old_idx["ln"][cids].copy()))

    new_idx = old_idx.copy()
    tot_links = 0
    done = 0
    with concurrent.futures.ProcessPoolExecutor(max_workers=a.workers) as pool:
        futs = [pool.submit(enrich_shard, *j) for j in jobs]
        for fut in concurrent.futures.as_completed(futs):
            sh_i, meta_rows, added = fut.result()
            for cid, off_n, ln_n in meta_rows:
                new_idx[cid] = (sh_i, 0, ln_n, off_n)
            tot_links += added
            done += 1
            if done % 4 == 0 or done == len(jobs):
                print(f"  [info {done}/{len(jobs)} shards] +{tot_links:,} timestamped links ({(time.monotonic()-t0)/60:.1f}m)", flush=True)

    # Atomically install all enriched shards + new cells.bin
    for sh_i, rel_f in enumerate(files):
        src_tmp = OUT_TMP / Path(rel_f).name
        dst_live = BUNDLE / rel_f
        os.replace(src_tmp, dst_live)
    tmp_idx = INFO_DIR / "cells.bin.new"
    new_idx.tofile(tmp_idx)
    os.replace(tmp_idx, INFO_DIR / "cells.bin")
    # Clean up per-shard temp idx files
    for p in OUT_TMP.glob("*.idx.npy"):
        p.unlink(missing_ok=True)
    print(f"INFO ENRICHMENT COMPLETE in {(time.monotonic()-t0)/60:.1f}m: +{tot_links:,} timestamped YouTube links installed!", flush=True)


if __name__ == "__main__":
    main()
