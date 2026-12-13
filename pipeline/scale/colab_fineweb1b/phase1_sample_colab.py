"""Rung 4a Phase 1 (Colab High-RAM CPU): Stream 100M stratified FineWeb-1B sample + q4096 via HTTP Range!

For each assigned super-shard (00..99, ~10 parquet files / ~10M rows each):
  - Opens each parquet file via HfFileSystem HTTP Range (reads ONLY 1 row group's `dense_embedding` column: ~140 MB/file!).
  - Quantizes ~100K vectors/file (~1.0M vectors/super-shard -> ~100M total across 100 shards!) to int8+fp16 scale (~770 MB/shard).
  - Extracts 41 (or 40) deterministic q4096 eval queries per super-shard (4,096 exact global queries across all 1.01B docs!).
  - Uploads atomically to gdrive:fineweb1b/sample_100m/ (~77 GB total, <11% of 750 GB daily Drive quota!).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from huggingface_hub import HfFileSystem


def parse_shards(spec: str, n: int) -> list[int]:
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return sorted(set(x for x in out if 0 <= x < n))


def rclone_cmd(args: list[str], retries: int = 4) -> None:
    last = None
    for att in range(1, retries + 1):
        p = subprocess.run(["rclone", *args], text=True, capture_output=True)
        if p.returncode == 0:
            return
        last = p.stderr[-300:]
        print(f"[rclone retry {att}/{retries}] {args[:3]}: {last}", flush=True)
        time.sleep(min(30, 5 * att))
    raise RuntimeError(f"rclone failed: {args}\n{last}")


def list_done_shards(remote: str) -> set[int]:
    p = subprocess.run(["rclone", "lsf", f"{remote}/sample_100m", "--include", "sample_*.done.json"], text=True, capture_output=True)
    if p.returncode != 0:
        return set()
    done = set()
    for line in p.stdout.splitlines():
        nm = line.strip()
        if nm.startswith("sample_") and nm.endswith(".done.json"):
            try:
                done.add(int(nm[7:9]))
            except ValueError:
                pass
    return done


def fetch_file_rg(repo: str, rev: str, fmeta: dict, file_idx: int, shard_id: int, file_row_offset: int, n_queries: int) -> dict:
    fs = HfFileSystem()
    rpath = fmeta["path"]
    full = f"datasets/{repo}@{rev}/{rpath}"
    n_rg = int(fmeta["num_row_groups"])
    rg_rows = fmeta["rg_rows"]
    rg = (shard_id * 7 + file_idx * 3) % n_rg
    rg_off = sum(rg_rows[:rg])

    last = None
    for att in range(1, 5):
        try:
            with fs.open(full, "rb") as f:
                pf = pq.ParquetFile(f)
                tbl = pf.read_row_group(rg, columns=["dense_embedding"])
                col = tbl.column(0).combine_chunks()
                # Fast zero-copy view of fixed-768 halffloat list values!
                n_r = len(col)
                vals = col.values.to_numpy(zero_copy_only=False).astype(np.float32, copy=False)
                assert len(vals) == n_r * 768, f"Expected {n_r*768}, got {len(vals)}"
                X = vals.reshape(n_r, 768)
                # Ensure exact unit norm
                norms = np.linalg.norm(X, axis=1, keepdims=True)
                X = X / np.maximum(norms, 1e-12)

                # Quantize to int8 + fp16 scale
                mx = np.max(np.abs(X), axis=1).astype(np.float32)
                mx = np.maximum(mx, 1e-6)
                i8 = np.clip(np.rint(X * (127.0 / mx[:, None])), -127, 127).astype(np.int8)
                sc = mx.astype(np.float16)

                q_vecs = np.zeros((0, 768), dtype=np.float32)
                q_grows = np.zeros(0, dtype=np.int64)
                if n_queries > 0:
                    rng = np.random.default_rng(20264096 + shard_id * 1000 + file_idx)
                    loc = np.sort(rng.choice(n_r, min(n_queries, n_r), replace=False))
                    q_vecs = X[loc].astype(np.float32, copy=True)
                    q_grows = (file_row_offset + rg_off + loc).astype(np.int64)
                return {
                    "i8": i8,
                    "sc": sc,
                    "q_vecs": q_vecs,
                    "q_grows": q_grows,
                    "n_rows": n_r,
                    "rg": rg,
                }
        except Exception as e:
            last = e
            time.sleep(min(20, 3 * att))
    raise RuntimeError(f"Failed {rpath} rg={rg}: {last}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--remote", default="gdrive:fineweb1b")
    ap.add_argument("--work", default="/content/fw_p1")
    ap.add_argument("--shards", required=True)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    man_p = work / "manifest.json"
    if not man_p.exists():
        rclone_cmd(["copyto", f"{args.remote}/manifest.json", str(man_p)])
    man = json.loads(man_p.read_text())
    repo = man["repo"]
    rev = man["revision"]
    n_shards = int(man["n_shards"])
    todo = parse_shards(args.shards, n_shards)

    done = list_done_shards(args.remote)
    rem = [s for s in todo if s not in done]
    print(f"Phase 1 Sample: assigned {len(todo)} shards, already done {len(todo)-len(rem)}, remaining {len(rem)}", flush=True)
    if not rem:
        return

    rclone_cmd(["mkdir", f"{args.remote}/sample_100m"])
    t_all = time.monotonic()

    for idx_s, s in enumerate(rem, 1):
        t0 = time.monotonic()
        sh = man["shards"][s]
        files = sh["files"]
        # Distribute exact q4096 quota: 41 queries for shards 0..95, 40 for 96..99 (96*41 + 4*40 = 4096!)
        q_target = 41 if s < 96 else 40
        nf = len(files)
        q_per = [q_target // nf + (1 if i < (q_target % nf) else 0) for i in range(nf)]
        assert sum(q_per) == q_target

        # Compute exact file row offsets inside super-shard
        foffs = []
        cur = int(sh["row_offset"])
        for fm in files:
            foffs.append(cur)
            cur += int(fm["num_rows"])

        results = [None] * nf
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {
                ex.submit(fetch_file_rg, repo, rev, files[i], i, s, foffs[i], q_per[i]): i
                for i in range(nf)
            }
            for fut in concurrent.futures.as_completed(futs):
                i = futs[fut]
                results[i] = fut.result()

        i8 = np.concatenate([r["i8"] for r in results], axis=0)
        sc = np.concatenate([r["sc"] for r in results], axis=0)
        qv = np.concatenate([r["q_vecs"] for r in results], axis=0)
        qg = np.concatenate([r["q_grows"] for r in results], axis=0)
        assert len(qv) == q_target

        sd = work / f"sh_{s:02d}"
        sd.mkdir(parents=True, exist_ok=True)
        np.save(sd / f"sample_{s:02d}.i8.npy", i8)
        np.save(sd / f"sample_{s:02d}.sc.f16.npy", sc)
        np.savez(sd / f"q_{s:02d}.npz", vecs=qv, global_rows=qg)

        t_dl = time.monotonic() - t0
        for fname in (f"sample_{s:02d}.i8.npy", f"sample_{s:02d}.sc.f16.npy", f"q_{s:02d}.npz"):
            rclone_cmd(["copyto", str(sd / fname), f"{args.remote}/sample_100m/{fname}", "--drive-chunk-size=128M"])

        meta = {
            "shard_id": s,
            "n_sample": int(len(i8)),
            "n_queries": int(len(qv)),
            "n_files": nf,
            "dl_s": round(t_dl, 1),
            "wall_s": round(time.monotonic() - t0, 1),
        }
        done_local = sd / f"sample_{s:02d}.done.json"
        done_local.write_text(json.dumps(meta))
        rclone_cmd(["copyto", str(done_local), f"{args.remote}/sample_100m/sample_{s:02d}.done.json"])

        # Cleanup local scratch immediately
        for p in sd.iterdir():
            p.unlink()
        sd.rmdir()

        rate_s = (time.monotonic() - t_all) / idx_s
        eta_m = rate_s * (len(rem) - idx_s) / 60.0
        print(
            f"[p1 {idx_s}/{len(rem)} shard {s:02d}] {len(i8):,} sample vecs + {len(qv)} q | "
            f"dl={t_dl:.1f}s total={time.monotonic()-t0:.1f}s | ETA={eta_m:.1f}m",
            flush=True,
        )


if __name__ == "__main__":
    main()
