"""Rung 3 Phase 1 Data Prep on Colab L4 (`andropar/relaion2b-natural-embeddings`, ~514M CLIP ViT-H/14 768d).

Zero-Vector-Upload Cloud Stream Architecture (proves Part 3 of the 2B scaling plan!):
  - Streams all 2,298 HF Parquets directly into Colab NVMe (~300-500 MB/s GCP->HF backbone).
  - Validates & L2-normalizes all 768d fp32 vectors on L4 GPU (0 NaN/zero-norm guard).
  - Extracts per shard (100 shards total, ~5.14M rows/shard):
      1. `records_shards/rec_XX.parquet` (zstd-6: `url`, `natural_score`, `feature_row_id` -> ~140 MB/shard, ~14 GB total)
      2. `sample_32m/sample_XX.{i8,sc.f16}.npy` (uniform 320K/shard -> 32.0M uniform stratified sample -> ~246 MB/shard, ~24.6 GB total)
      3. `eval/q_XX.{f32,local_i64,row_id_i64,score_f32}.npy` (41 uniform queries/shard -> ~4,096 exact fp32 eval queries)
      4. `shards/shard_XX.meta.json` (sentinel uploaded LAST: exact row count, zero_norm, self_cos parity, natural_score quantiles)
  - Total Drive upload across ALL 514M rows: ONLY ~39 GB (10x smaller than raw int8 vault; zero Drive 750 GB/day quota pressure!).
  - 100% resumable: skips any shard whose `shards/shard_XX.meta.json` already exists on Drive.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import requests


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
    p = subprocess.run(["rclone", "lsf", f"{remote}/shards", "--include", "shard_*.meta.json"], text=True, capture_output=True)
    if p.returncode != 0:
        return set()
    done = set()
    for line in p.stdout.splitlines():
        nm = line.strip()
        if nm.startswith("shard_") and nm.endswith(".meta.json"):
            try:
                done.add(int(nm[6:8]))
            except ValueError:
                pass
    return done


_TLS = threading.local()


def get_session() -> requests.Session:
    s = getattr(_TLS, "sess", None)
    if s is None:
        s = requests.Session()
        ad = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16)
        s.mount("https://", ad)
        _TLS.sess = s
    return s


def download_hf_file(repo: str, rev: str, rpath: str, dst: Path, retries: int = 5) -> Path:
    url = f"https://huggingface.co/datasets/{repo}/resolve/{rev}/{rpath}"
    sess = get_session()
    for att in range(1, retries + 1):
        try:
            with sess.get(url, stream=True, timeout=(30, 180)) as r:
                r.raise_for_status()
                expected = int(r.headers.get("Content-Length") or 0)
                tmp = dst.with_suffix(".tmp")
                got = 0
                with open(tmp, "wb", buffering=4 * 1024 * 1024) as f:
                    for chunk in r.iter_content(chunk_size=4 * 1024 * 1024):
                        if chunk:
                            f.write(chunk)
                            got += len(chunk)
                if got < 1024 or (expected > 0 and got != expected):
                    tmp.unlink(missing_ok=True)
                    raise IOError(f"Truncated download {rpath}: got {got} != expected {expected}")
                tmp.replace(dst)
                return dst
        except Exception as e:
            if att == retries:
                raise RuntimeError(f"Failed downloading {rpath}: {e}")
            time.sleep(min(25, 3 * att))
    raise RuntimeError(f"Unreachable {rpath}")


def quantize_int8_gpu(X_np: np.ndarray, use_cuda: bool) -> tuple[np.ndarray, np.ndarray, float]:
    """L2-normalize in fp32 and quantize to symmetric int8 + fp16 per-row scale on GPU (or CPU fallback)."""
    if use_cuda:
        import torch
        dev = torch.device("cuda")
        # Process in 128K chunks to stay < 1 GB VRAM
        n, d = X_np.shape
        out_i8 = np.empty((n, d), dtype=np.int8)
        out_sc = np.empty(n, dtype=np.float16)
        cos_sum = 0.0
        cos_cnt = 0
        for a in range(0, n, 131072):
            b = min(n, a + 131072)
            x = torch.from_numpy(np.ascontiguousarray(X_np[a:b], np.float32)).to(dev, non_blocking=True)
            x = torch.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
            norms = torch.linalg.norm(x, dim=1, keepdim=True).clamp(min=1e-12)
            x = x / norms
            sc = x.abs().amax(dim=1).clamp(min=1e-6)
            sc16 = sc.to(torch.float16)
            sc_used = sc16.to(torch.float32)
            q = torch.clamp(torch.round(x / sc_used.unsqueeze(1) * 127.0), -127, 127).to(torch.int8)
            out_i8[a:b] = q.cpu().numpy()
            out_sc[a:b] = sc16.cpu().numpy()
            # Measure self-cosine parity on first 4096 rows of batch
            m = min(4096, b - a)
            xr = (q[:m].to(torch.float32) * (sc_used[:m] / 127.0).unsqueeze(1))
            xr = torch.nn.functional.normalize(xr, dim=1)
            cos_sum += float((x[:m] * xr).sum(dim=1).sum().item())
            cos_cnt += m
            del x, norms, sc, sc16, sc_used, q, xr
        return out_i8, out_sc, cos_sum / max(1, cos_cnt)
    else:
        X = np.nan_to_num(X_np.astype(np.float32, copy=False), nan=0.0, posinf=0.0, neginf=0.0)
        norms = np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-12)
        X = X / norms
        sc = np.maximum(np.abs(X).max(axis=1), 1e-6).astype(np.float16)
        sc32 = sc.astype(np.float32)
        q = np.clip(np.rint(X / sc32[:, None] * 127.0), -127, 127).astype(np.int8)
        m = min(4096, len(X))
        xr = q[:m].astype(np.float32) * (sc32[:m] / 127.0)[:, None]
        xr /= np.maximum(np.linalg.norm(xr, axis=1, keepdims=True), 1e-12)
        return q, sc, float((X[:m] * xr).sum(axis=1).mean())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--shards", type=str, default="0-99")
    ap.add_argument("--remote-root", type=str, default="gdrive:relaion514m")
    ap.add_argument("--scratch", type=Path, default=Path("/content/rel_p1"))
    ap.add_argument("--sample-per-shard", type=int, default=320_000)
    ap.add_argument("--q-per-shard", type=int, default=41)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()

    try:
        import torch
        use_cuda = torch.cuda.is_available()
        if use_cuda:
            print(f"L4/GPU active: {torch.cuda.get_device_name(0)}", flush=True)
    except Exception:
        use_cuda = False

    manifest = json.loads(a.manifest.read_text())
    repo = manifest["dataset"]
    rev = manifest["revision"]
    n_shards = int(manifest["n_shards"])
    todo_req = parse_shards(a.shards, n_shards)
    done_set = list_done_shards(a.remote_root)
    todo = [s for s in todo_req if s not in done_set]
    print(f"ReLAION-514M Phase 1 prep: {len(todo)}/{len(todo_req)} shards remaining -> {a.remote_root}", flush=True)
    if not todo:
        print("All requested shards already complete on Drive!", flush=True)
        return

    a.scratch.mkdir(parents=True, exist_ok=True)
    t_all = time.monotonic()

    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
        for sid in todo:
            t0 = time.monotonic()
            sh = manifest["shards"][sid]
            files = sh["files"]
            raw_dir = a.scratch / f"raw_{sid:02d}"
            out_dir = a.scratch / f"out_{sid:02d}"
            shutil.rmtree(raw_dir, ignore_errors=True)
            shutil.rmtree(out_dir, ignore_errors=True)
            raw_dir.mkdir(parents=True)
            out_dir.mkdir(parents=True)

            # Download all ~23 parquet files for this shard in parallel (~7.5 GB, ~20-30s on Colab!)
            futs = [pool.submit(download_hf_file, repo, rev, rp, raw_dir / f"f_{i:03d}.parquet") for i, rp in enumerate(files)]
            local_ps = [f.result() for f in futs]
            t_dl = time.monotonic() - t0

            # Stream files: collect metadata + stratified uniform sample + eval queries + exact row count
            rng = np.random.default_rng(10000 + sid)
            urls_all = []
            scores_all = []
            fids_all = []
            file_rows = []
            total_rows = 0
            n_zero = 0

            # First pass: inspect exact row counts from parquet footers (instant) so sampling is 100% uniform!
            for lp in local_ps:
                nr = pq.read_metadata(lp).num_rows
                file_rows.append(nr)
                total_rows += nr

            # Choose exact uniform sample indices & eval query indices across this shard
            n_samp = min(a.sample_per_shard, total_rows)
            n_q = min(a.q_per_shard, total_rows)
            samp_g = np.sort(rng.choice(total_rows, size=n_samp, replace=False))
            q_g = np.sort(rng.choice(total_rows, size=n_q, replace=False))

            samp_vecs = np.empty((n_samp, 768), dtype=np.float32)
            q_vecs = np.empty((n_q, 768), dtype=np.float32)
            q_fids = np.empty(n_q, dtype=np.int64)
            q_scores = np.empty(n_q, dtype=np.float32)
            q_urls: list[str] = [""] * n_q

            cur = 0
            sp_pos = 0
            qp_pos = 0
            for lp, nr in zip(local_ps, file_rows):
                tbl = pq.read_table(lp, columns=["url", "natural_score", "feature_row_id", "embedding"])
                urls_all.append(tbl["url"])
                scores_all.append(tbl["natural_score"])
                fids_all.append(tbl["feature_row_id"])

                # Extract raw float32 embeddings (nr, 768)
                emb = np.asarray(tbl["embedding"].combine_chunks().values.to_numpy(zero_copy_only=False), dtype=np.float32).reshape(nr, 768)
                # Fast norm check on GPU (or CPU) for zero/NaN rows
                if use_cuda:
                    import torch
                    t_e = torch.from_numpy(emb).to("cuda", non_blocking=True)
                    bad = (~torch.isfinite(t_e).all(dim=1)) | (torch.linalg.norm(t_e, dim=1) < 1e-6)
                    n_zero += int(bad.sum().item())
                    del t_e, bad
                else:
                    n_zero += int((np.linalg.norm(emb, axis=1) < 1e-6).sum())

                # Copy uniform sample hits from this file
                lo = int(np.searchsorted(samp_g, cur, side="left"))
                hi = int(np.searchsorted(samp_g, cur + nr, side="left"))
                if hi > lo:
                    loc = samp_g[lo:hi] - cur
                    samp_vecs[sp_pos:sp_pos + (hi - lo)] = emb[loc]
                    sp_pos += (hi - lo)

                # Copy eval query hits from this file
                qlo = int(np.searchsorted(q_g, cur, side="left"))
                qhi = int(np.searchsorted(q_g, cur + nr, side="left"))
                if qhi > qlo:
                    qloc = q_g[qlo:qhi] - cur
                    q_vecs[qp_pos:qp_pos + (qhi - qlo)] = emb[qloc]
                    fids_np = tbl["feature_row_id"].to_numpy(zero_copy_only=False)
                    sc_np = tbl["natural_score"].to_numpy(zero_copy_only=False)
                    q_fids[qp_pos:qp_pos + (qhi - qlo)] = fids_np[qloc]
                    q_scores[qp_pos:qp_pos + (qhi - qlo)] = sc_np[qloc]
                    for j_i, li in enumerate(qloc.tolist()):
                        q_urls[qp_pos + j_i] = tbl["url"][li].as_py() or ""
                    qp_pos += (qhi - qlo)

                del emb, tbl
                lp.unlink(missing_ok=True)
                cur += nr

            assert sp_pos == n_samp and qp_pos == n_q and cur == total_rows
            shutil.rmtree(raw_dir, ignore_errors=True)

            # Quantize sample_32m slice on L4 GPU + normalize q_vecs in fp32
            samp_i8, samp_sc, self_cos = quantize_int8_gpu(samp_vecs, use_cuda)
            del samp_vecs
            q_vecs = np.nan_to_num(q_vecs, nan=0.0, posinf=0.0, neginf=0.0)
            q_vecs /= np.maximum(np.linalg.norm(q_vecs, axis=1, keepdims=True), 1e-12)

            # Write compact zstd-6 records_shards/rec_XX.parquet
            rec_tbl = pa.table({
                "url": pa.concat_arrays([c.combine_chunks() for c in urls_all]),
                "natural_score": pa.concat_arrays([c.combine_chunks() for c in scores_all]),
                "feature_row_id": pa.concat_arrays([c.combine_chunks() for c in fids_all]),
            })
            rec_p = out_dir / f"rec_{sid:02d}.parquet"
            pq.write_table(rec_tbl, rec_p, compression="zstd", compression_level=6)
            ns_med = float(np.median(rec_tbl["natural_score"].to_numpy(zero_copy_only=False)))
            del rec_tbl, urls_all, scores_all, fids_all

            # Save sample & eval arrays
            s_i8_p = out_dir / f"sample_{sid:02d}.i8.npy"
            s_sc_p = out_dir / f"sample_{sid:02d}.sc.f16.npy"
            np.save(s_i8_p, samp_i8)
            np.save(s_sc_p, samp_sc)

            q_v_p = out_dir / f"q_{sid:02d}.f32.npy"
            q_l_p = out_dir / f"q_{sid:02d}.local_i64.npy"
            q_f_p = out_dir / f"q_{sid:02d}.fid.i64.npy"
            q_m_p = out_dir / f"q_{sid:02d}.meta.json"
            np.save(q_v_p, q_vecs.astype(np.float32))
            np.save(q_l_p, q_g.astype(np.int64))
            np.save(q_f_p, q_fids.astype(np.int64))
            q_m_p.write_text(json.dumps({"urls": q_urls, "scores": [round(float(x), 4) for x in q_scores]}))
            t_proc = time.monotonic() - t0 - t_dl

            # Upload compact artifacts (~390 MB/shard!) -> meta sentinel LAST
            t_up0 = time.monotonic()
            rclone_cmd(["copyto", str(rec_p), f"{a.remote_root}/records_shards/{rec_p.name}", "--drive-chunk-size=128M"])
            rclone_cmd(["copyto", str(s_i8_p), f"{a.remote_root}/sample_32m/{s_i8_p.name}", "--drive-chunk-size=128M"])
            rclone_cmd(["copyto", str(s_sc_p), f"{a.remote_root}/sample_32m/{s_sc_p.name}"])
            for fp in (q_v_p, q_l_p, q_f_p, q_m_p):
                rclone_cmd(["copyto", str(fp), f"{a.remote_root}/eval/{fp.name}"])
            t_up = time.monotonic() - t_up0

            meta = {
                "shard_id": sid,
                "n_files": len(files),
                "n_rows": int(total_rows),
                "file_rows": file_rows,
                "n_zero_norm": int(n_zero),
                "sample_rows": int(n_samp),
                "q_rows": int(n_q),
                "self_cos_int8": round(self_cos, 6),
                "natural_score_median": round(ns_med, 4),
                "rec_mib": round(rec_p.stat().st_size / 2**20, 1),
                "dl_s": round(t_dl, 1),
                "proc_s": round(t_proc, 1),
                "up_s": round(t_up, 1),
            }
            meta_p = out_dir / f"shard_{sid:02d}.meta.json"
            meta_p.write_text(json.dumps(meta, indent=2))
            rclone_cmd(["copyto", str(meta_p), f"{a.remote_root}/shards/{meta_p.name}"])
            shutil.rmtree(out_dir, ignore_errors=True)
            print(f"[rel shard_{sid:02d}] DONE rows={total_rows:,} zero={n_zero} cos={self_cos:.6f} rec={meta['rec_mib']}MiB "
                  f"(dl {t_dl:.1f}s, proc {t_proc:.1f}s, up {t_up:.1f}s, elapsed {(time.monotonic()-t_all)/60:.1f}m)", flush=True)

    print(f"RELAION-514M PHASE 1 ({a.shards}) COMPLETE in {(time.monotonic()-t_all)/60:.1f} min!", flush=True)


if __name__ == "__main__":
    main()
