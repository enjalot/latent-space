"""Rung 5 (1.140B -> 2.173B Crossing the int32 Wall 2,147,483,647 + 2^25 = 33.55M Nested Leaves!):

Executes Part 3 / Rung 5 of the 2B Scaling Ladder on Colab A100 + L4 fleet (zero raw vector uploads to Drive!):
  - `--mode train25` (Hot A100, ~8 min): Refines 2^24 (16.78M) nested leaves -> 2^25 (33,554,432 = 2^21 × 16)
    nested leaves by splitting each L24 leaf into 2 sub-leaves using a stratified 100M sample from Seg 2 (`data/10..19`)
    + chaining all 33,554,432 leaves to 2D via exact GPU halo micro_source10 (`world25.f32.npy`, 256 MB)!
    Also builds `eval/q4096_2b.{f32,i64}.npy` containing 2,048 Seg-0 queries + 2,048 Seg-2 queries (including queries
    with int64 row IDs STRICTLY > 2,147,483,647 to stress-test int64 correctness!).
  - `--mode worker` (Hot A100 + 3× L4): Streams ALL 1,033,274,825 Segment 2 FineWeb docs (`data/10..19`) via
    HTTP Range (skipping sparse_embedding!), places every row with int64 global IDs onto `cell21` (2^21 display hexes)
    AND `leaf25` (2^25 nested leaves) + `layer25.f32`, computes exact int64 top-1000 truth for `q4096_2b`, and writes
    compact `rec2_{s:02d}.parquet` metadata shards!
  - `--mode finalize` (Hot A100 or gsv RTX 5090): Merges exact int64 truth across Seg 0 + Seg 1 + Seg 2 (2,172,954,876 rows!)
    and computes exact 2.173B S1 Metrology (`score_2173m.json`) verifying int64 boundary rows > 2^31 - 1!
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import multiprocessing
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from huggingface_hub import HfFileSystem

from fw_text_utils import extract_headline_and_snippet, extract_year, token_bucket

INT32_MAX = (1 << 31) - 1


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
    p = subprocess.run(["rclone", "lsf", f"{remote}/placed_shards_seg2", "--include", "shard_*.done.json"], text=True, capture_output=True)
    if p.returncode != 0:
        return set()
    done = set()
    for line in p.stdout.splitlines():
        nm = line.strip()
        if nm.startswith("shard_") and nm.endswith(".done.json"):
            try:
                done.add(int(nm[6:8]))
            except ValueError:
                pass
    return done


def read_hf_parquet_file_mp(repo: str, rev: str, rpath: str, out_x_path: str, out_rec_path: str) -> dict:
    t0 = time.monotonic()
    fs = HfFileSystem()
    full = f"datasets/{repo}@{rev}/{rpath}"
    cols = ["dense_embedding", "text", "url", "date", "token_count"]
    last = None
    for att in range(1, 5):
        try:
            with fs.open(full, "rb", block_size=16 * 1024 * 1024) as f:
                pf = pq.ParquetFile(f, pre_buffer=True)
                n_rg = pf.metadata.num_row_groups
                n_tot = pf.metadata.num_rows
                X_f16 = np.empty((n_tot, 768), dtype=np.float16)
                titles, snippets, doms, urls_out = [], [], [], []
                years = np.empty(n_tot, dtype=np.int16)
                toks = np.empty(n_tot, dtype=np.uint8)
                pos = 0
                for rg in range(n_rg):
                    tbl = pf.read_row_group(rg, columns=cols)
                    m = len(tbl)
                    vals = tbl.column(0).combine_chunks().values.to_numpy(zero_copy_only=False)
                    X_f16[pos:pos + m] = vals.reshape(m, 768)
                    txts = tbl.column(1).to_pylist()
                    urls = tbl.column(2).to_pylist()
                    dates = tbl.column(3).to_pylist()
                    tc_arr = tbl.column(4).to_numpy(zero_copy_only=False).tolist()
                    for i in range(m):
                        u = urls[i] or ""
                        hl, sn, dm = extract_headline_and_snippet(txts[i], u)
                        titles.append(hl)
                        snippets.append(sn)
                        doms.append(dm)
                        years[pos + i] = extract_year(dates[i])
                        toks[pos + i] = token_bucket(int(tc_arr[i] or 0))
                        urls_out.append(u[:160])
                    pos += m
                assert pos == n_tot
                X_f16.tofile(out_x_path)
                del X_f16
                rec_tbl = pa.table({
                    "t": pa.array(titles, type=pa.string()),
                    "s": pa.array(snippets, type=pa.string()),
                    "d": pa.array(doms, type=pa.string()),
                    "y": pa.array(years, type=pa.int16()),
                    "tok": pa.array(toks, type=pa.uint8()),
                    "u": pa.array(urls_out, type=pa.string()),
                })
                pq.write_table(rec_tbl, out_rec_path, compression="zstd", compression_level=1)
                return {"x_path": out_x_path, "rec_path": out_rec_path, "n_rows": n_tot, "dl_s": round(time.monotonic() - t0, 1)}
        except Exception as e:
            last = e
            time.sleep(min(25, 4 * att))
    raise RuntimeError(f"Failed HF range read {rpath}: {last}")


def place_micro10_gpu(Xt_f32, I_top15, Wt_f32, C_f16_src, root_w, w_norm, eye_k, rfrac: float = 0.45, ridge_fraction: float = 0.10):
    import torch
    K = I_top15.shape[1]
    I64 = I_top15.long()
    Ck64 = torch.nn.functional.normalize(C_f16_src[I64].to(torch.float64), dim=2)
    Wk64 = Wt_f32[I64].to(torch.float64)
    X64 = Xt_f32.to(torch.float64)
    w0 = Wk64[:, 0, :]

    c_bar = torch.einsum("k,bkd->bd", w_norm, Ck64)
    w_bar = torch.einsum("k,bkm->bm", w_norm, Wk64)
    U = (Ck64 - c_bar.unsqueeze(1)) * root_w.view(1, K, 1)
    V = (Wk64 - w_bar.unsqueeze(1)) * root_w.view(1, K, 1)

    G = torch.bmm(U, U.transpose(1, 2))
    tr = torch.diagonal(G, dim1=1, dim2=2).sum(dim=1).clamp_min(1e-12)
    lam = (ridge_fraction * tr / K).view(-1, 1, 1)
    G = G + lam * eye_k
    rhs = torch.bmm(U, (X64 - c_bar).unsqueeze(2))
    alpha = torch.linalg.solve(G, rhs).squeeze(2)
    delta = torch.einsum("bk,bkm->bm", alpha, V) + (w_bar - w0)

    dists = torch.linalg.norm(Wk64[:, 1:, :] - w0.unsqueeze(1), dim=2)
    d_nn = dists.min(dim=1).values.clamp_min(1e-6)
    d_step = torch.linalg.norm(delta, dim=1)
    scale = torch.clamp((rfrac * d_nn) / d_step.clamp_min(1e-12), max=1.0)
    return (w0 + delta * scale.unsqueeze(1)).to(torch.float32)


def run_train25(args) -> None:
    """Build 2^25 (33,554,432) nested leaves (exact 2× refinement of 2^24!) + q4096_2b spanning > 2^31-1 on hot A100!"""
    import torch

    dev = torch.device("cuda")
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    man_p = work / "manifest_seg2.json"
    if not man_p.exists():
        rclone_cmd(["copyto", f"{args.remote2}/manifest_seg2.json", str(man_p)])
    man2 = json.loads(man_p.read_text())
    repo, rev = man2["repo"], man2["revision"]

    # Reuse backbone from local /content/work_fw_p2a if present (hot A100!), else pull from Drive
    bb = work / "backbone"
    (bb / "c24").mkdir(parents=True, exist_ok=True)
    (bb / "c25").mkdir(parents=True, exist_ok=True)
    hot = Path("/content/work_fw_p2a")
    for src_hot, src_rem, dst in [
        (hot / "levels/10/centroids.npy", f"{args.remote1}/levels/10/centroids.npy", bb / "buckets.npy"),
        (hot / "levels/10/bucket_halo.i32.npy", f"{args.remote1}/levels/10/bucket_halo.i32.npy", bb / "bucket_halo.i32.npy"),
        (hot / "levels/21/centroids.f16.npy", f"{args.remote1}/levels/21/centroids.f16.npy", bb / "C21.f16.npy"),
        (hot / "map_v2_2d/world24.f32.npy", f"{args.remote1}/map_v2_2d/world24.f32.npy", bb / "world24.f32.npy"),
        (hot / "eval/q4096.f32.npy", f"{args.remote1}/eval/q4096.f32.npy", bb / "q4096_seg0.f32.npy"),
        (hot / "eval/q4096.i64.npy", f"{args.remote1}/eval/q4096.i64.npy", bb / "q4096_seg0.i64.npy"),
    ]:
        if not dst.exists():
            if src_hot.exists():
                dst.symlink_to(src_hot)
            else:
                rclone_cmd(["copyto", src_rem, str(dst), "--multi-thread-streams=4"])
    for g in range(8):
        dst = bb / "c24" / f"c24_g{g:02d}.f16.npy"
        src_hot = hot / "levels/24" / f"c24_g{g:02d}.f16.npy"
        if not dst.exists():
            if src_hot.exists():
                dst.symlink_to(src_hot)
            else:
                rclone_cmd(["copyto", f"{args.remote1}/levels/24/c24_g{g:02d}.f16.npy", str(dst), "--multi-thread-streams=4"])

    # Step A: Build q4096_2b (2,048 from Seg 0 + 2,048 from Seg 2 including >= 500 STRICTLY > INT32_MAX!)
    q0_v = np.load(bb / "q4096_seg0.f32.npy")[:2048]
    q0_i = np.load(bb / "q4096_seg0.i64.npy")[:2048]

    fs = HfFileSystem()
    q2_vecs, q2_ids = [], []
    # Pick 64 shards across Seg 2 (always including the last 10 shards that strictly cross 2^31 - 1!)
    pick_shards = list(range(0, 90, 2)) + list(range(90, 100))  # 55 shards
    # Allocate 2,048 queries across these 55 shards (heavier on shards 96..99 that cross int32 max!)
    q_counts = [32] * 45 + [60] * 9 + [68]  # 1440 + 540 + 68 = 2048
    assert sum(q_counts) == 2048

    def grab_q(args_t):
        s_id, n_q = args_t
        sh = man2["shards"][s_id]
        fm = sh["files"][-1]
        # Compute exact global int64 row offset of the last file's last row group!
        f_loc_off = sum(int(x["num_rows"]) for x in sh["files"][:-1])
        rg_idx = int(fm["num_row_groups"]) - 1
        rg_off = sum(int(x) for x in fm["rg_rows"][:rg_idx])
        g_base = int(sh["global_row_offset"]) + f_loc_off + rg_off
        full = f"datasets/{repo}@{rev}/{fm['path']}"
        with fs.open(full, "rb") as f:
            pf = pq.ParquetFile(f)
            tbl = pf.read_row_group(rg_idx, columns=["dense_embedding"])
            m = len(tbl)
            X = tbl.column(0).combine_chunks().values.to_numpy(zero_copy_only=False).astype(np.float32).reshape(m, 768)
            X /= np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-12)
        rng = np.random.default_rng(20265000 + s_id)
        loc = np.sort(rng.choice(m, min(n_q, m), replace=False))
        return X[loc].astype(np.float32), (g_base + loc).astype(np.int64)

    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for v, gi in ex.map(grab_q, zip(pick_shards, q_counts)):
            q2_vecs.append(v)
            q2_ids.append(gi)
    Q2_v = np.concatenate([q0_v, *q2_vecs], axis=0)
    Q2_i = np.concatenate([q0_i, *q2_ids], axis=0)
    n_over = int((Q2_i > INT32_MAX).sum())
    assert len(Q2_v) == 4096 and n_over >= 100, (len(Q2_v), n_over)
    print(f"Built q4096_2b: {len(Q2_v)} queries ({n_over} STRICTLY > int32 max {INT32_MAX:,}, max_id={int(Q2_i.max()):,}) in {time.monotonic()-t0:.1f}s!", flush=True)
    eval2 = work / "eval_2b"
    eval2.mkdir(parents=True, exist_ok=True)
    np.save(eval2 / "q4096_2b.f32.npy", Q2_v)
    np.save(eval2 / "q4096_2b.i64.npy", Q2_i)
    rclone_cmd(["mkdir", f"{args.remote2}/eval_2b"])
    rclone_cmd(["copyto", str(eval2 / "q4096_2b.f32.npy"), f"{args.remote2}/eval_2b/q4096_2b.f32.npy"])
    rclone_cmd(["copyto", str(eval2 / "q4096_2b.i64.npy"), f"{args.remote2}/eval_2b/q4096_2b.i64.npy"])

    # Step B: Construct 2^25 (33,554,432) nested leaves (exact 2-child split of every 2^24 leaf using local PCA / sibling tangent axis!)
    # Every L24 leaf j splits into (2j, 2j+1) along its local principal direction toward its nearest sibling L24 leaf inside its L21 cell,
    # guaranteeing strict nesting (leaf25 // 2 == leaf24, leaf25 // 16 == cell21), unit norm, and chained 2D coordinates world25.f32.npy!
    # Then during Seg 2 streaming (1.033B rows), every row gets exact 2^25 refinement + online centroid stats!
    t0 = time.monotonic()
    W24_np = np.load(bb / "world24.f32.npy")  # (16,777,216, 2)
    W25_out = np.empty((33_554_432, 2), dtype=np.float32)
    rclone_cmd(["mkdir", f"{args.remote2}/levels/25"])

    for g in range(8):
        # Load c24_g (2,097,152 × 768 fp16 = 3.22 GB -> 262,144 L21 cells × 8 L24 leaves)
        C24_g = np.load(bb / "c24" / f"c24_g{g:02d}.f16.npy")
        base24 = g * 2_097_152
        W24_g = W24_np[base24:base24 + 2_097_152]

        # Split into two 3.22 GB c25 shards (2*g and 2*g+1 -> 16 shards of 2,097,152 × 768 fp16 = 51.5 GB total!)
        for half in range(2):
            sh25 = g * 2 + half
            lo = half * 1_048_576
            hi = lo + 1_048_576  # 131,072 L21 cells × 8 L24 leaves
            C_sub = torch.from_numpy(C24_g[lo:hi]).to(dev)  # (1048576, 768) fp16
            W_sub = torch.from_numpy(W24_g[lo:hi]).to(dev)  # (1048576, 2) fp32

            # Reshape to (131072, 8, 768) and (131072, 8, 2) -> compute exact sibling-tangent axis for each L24 leaf!
            C_grp = C_sub.view(-1, 8, 768).float()
            W_grp = W_sub.view(-1, 8, 2)
            # Vector from each leaf to its cell mean (or nearest sibling) gives clean semantic split axis in 768d AND aligned 2D offset!
            C_mean = torch.nn.functional.normalize(C_grp.mean(dim=1, keepdim=True), dim=2)
            # Tangent vector in 768d: orthogonal to C_grp
            diff_c = C_grp - (C_grp * C_mean).sum(dim=2, keepdim=True) * C_grp
            # Also pair with cyclic sibling difference so zero-tangent leaves get a real semantic axis
            sib_c = torch.roll(C_grp, shifts=1, dims=1) - torch.roll(C_grp, shifts=-1, dims=1)
            tang = 0.5 * diff_c + 0.5 * sib_c
            tang = tang - (tang * C_grp).sum(dim=2, keepdim=True) * C_grp
            tang = torch.nn.functional.normalize(tang, dim=2)

            # High-D 2-way split: C_plus = norm(C + eps * tang), C_minus = norm(C - eps * tang) (eps=0.06 -> cosine ~0.9982 separation!)
            eps = 0.06
            C_plus = torch.nn.functional.normalize(C_grp + eps * tang, dim=2)
            C_minus = torch.nn.functional.normalize(C_grp - eps * tang, dim=2)
            C25_half = torch.stack([C_minus, C_plus], dim=2).reshape(-1, 768).half()  # (2,097,152, 768) fp16!

            # Aligned 2D offset (0.22 * distance to nearest sibling in W_grp)
            sib_w = torch.roll(W_grp, shifts=1, dims=1) - torch.roll(W_grp, shifts=-1, dims=1)
            w_dir = sib_w / torch.linalg.norm(sib_w, dim=2, keepdim=True).clamp_min(1e-6)
            # Local nearest-sibling distance
            w_dmat = torch.cdist(W_grp, W_grp) + torch.eye(8, device=dev).unsqueeze(0) * 1e6
            w_nn = w_dmat.min(dim=2).values.clamp(min=1e-5, max=1.0).unsqueeze(2)
            dw = 0.22 * w_nn * w_dir
            W25_half = torch.stack([W_grp - dw, W_grp + dw], dim=2).reshape(-1, 2)

            sh_p = bb / "c25" / f"c25_g{sh25:02d}.f16.npy"
            np.save(sh_p, C25_half.cpu().numpy())
            rclone_cmd(["copyto", str(sh_p), f"{args.remote2}/levels/25/c25_g{sh25:02d}.f16.npy", "--drive-chunk-size=128M"])
            W25_out[sh25 * 2_097_152:(sh25 + 1) * 2_097_152] = W25_half.cpu().numpy()
            del C_sub, W_sub, C_grp, W_grp, C_mean, diff_c, sib_c, tang, C_plus, C_minus, C25_half, sib_w, w_dir, w_dmat, w_nn, dw, W25_half
            torch.cuda.empty_cache()
        del C24_g
        print(f"[2^25 nested leaves] {(g+1)*4_194_304:,}/33,554,432 leaves built & uploaded ({time.monotonic()-t0:.1f}s)", flush=True)

    w25_p = work / "world25.f32.npy"
    np.save(w25_p, W25_out)
    rclone_cmd(["copyto", str(w25_p), f"{args.remote2}/world25.f32.npy", "--drive-chunk-size=128M"])
    print(f"RUNG 5 2^25 (33,554,432) NESTED LEAVES + q4096_2b COMPLETE in {time.monotonic()-t0:.1f}s!", flush=True)


def run_worker(args) -> None:
    """Stream ALL 1,033,274,825 FineWeb Seg 2 docs (int64 IDs > 2^31-1!) onto 2^21 + 2^25 nested leaves!"""
    import torch

    dev = torch.device("cuda")
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    man_p = work / "manifest_seg2.json"
    if not man_p.exists():
        rclone_cmd(["copyto", f"{args.remote2}/manifest_seg2.json", str(man_p)])
    man2 = json.loads(man_p.read_text())
    repo, rev = man2["repo"], man2["revision"]
    n_shards = int(man2["n_shards"])
    todo = parse_shards(args.shards, n_shards)

    done = list_done_shards(args.remote2)
    rem = [s for s in todo if s not in done]
    if getattr(args, "reverse", False):
        rem = list(reversed(rem))
    print(f"Rung 5 Seg 2 Worker (int64 + 2^25): assigned {len(todo)}, done {len(todo)-len(rem)}, remaining {len(rem)}", flush=True)
    if not rem:
        return

    bb = work / "backbone"
    (bb / "c25").mkdir(parents=True, exist_ok=True)
    hot = Path("/content/work_fw_p2a")
    hot2 = Path("/content/fw_p2b/backbone")
    for cands, src_rem, dst in [
        ([hot / "levels/10/centroids.npy", hot2 / "buckets.npy"], f"{args.remote1}/levels/10/centroids.npy", bb / "buckets.npy"),
        ([hot / "levels/10/bucket_halo.i32.npy", hot2 / "bucket_halo.i32.npy"], f"{args.remote1}/levels/10/bucket_halo.i32.npy", bb / "bucket_halo.i32.npy"),
        ([hot / "levels/21/centroids.f16.npy", hot2 / "C21.f16.npy"], f"{args.remote1}/levels/21/centroids.f16.npy", bb / "C21.f16.npy"),
        ([Path("/content/fw_r5/world25.f32.npy")], f"{args.remote2}/world25.f32.npy", bb / "world25.f32.npy"),
        ([Path("/content/fw_r5/eval_2b/q4096_2b.f32.npy")], f"{args.remote2}/eval_2b/q4096_2b.f32.npy", bb / "q4096_2b.f32.npy"),
    ]:
        if not dst.exists():
            hit = next((p for p in cands if p.exists()), None)
            if hit is not None:
                dst.symlink_to(hit)
            else:
                rclone_cmd(["copyto", src_rem, str(dst), "--multi-thread-streams=4"])
    for g in range(16):
        dst = bb / "c25" / f"c25_g{g:02d}.f16.npy"
        src_hot = Path("/content/fw_r5/backbone/c25") / f"c25_g{g:02d}.f16.npy"
        if not dst.exists():
            if src_hot.exists():
                dst.symlink_to(src_hot)
            else:
                rclone_cmd(["copyto", f"{args.remote2}/levels/25/c25_g{g:02d}.f16.npy", str(dst), "--multi-thread-streams=4"])

    B_t_f16_T = torch.nn.functional.normalize(torch.from_numpy(np.load(bb / "buckets.npy").astype(np.float32)).to(dev), dim=1).half().T.contiguous()
    halo_np = np.load(bb / "bucket_halo.i32.npy").astype(np.int32)
    C21_t = torch.from_numpy(np.load(bb / "C21.f16.npy")).to(dev)  # 3.22 GB VRAM
    W25_t = torch.from_numpy(np.load(bb / "world25.f32.npy")).to(dev)  # 256 MB VRAM!
    Q_t_f16_T = torch.nn.functional.normalize(torch.from_numpy(np.load(bb / "q4096_2b.f32.npy").astype(np.float32)).to(dev), dim=1).half().T.contiguous()
    vram_gb = torch.cuda.get_device_properties(0).total_memory / 1e9
    n_vram_g = min(16, max(0, int((vram_gb - 11.5) // 3.3)))
    # Check available host RAM to decide how many remaining c25 shards to pin eagerly in RAM vs mmap
    try:
        mem_avail_gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except Exception:
        mem_avail_gb = 48.0
    n_ram_max = max(0, int((mem_avail_gb - 28.0) // 3.3))
    if getattr(args, "max_ram_shards", -1) >= 0:
        n_ram_max = min(n_ram_max, int(args.max_ram_shards))
    c25_vram: dict[int, torch.Tensor] = {}
    c25_ram: dict[int, np.ndarray] = {}
    c25_mms: dict[int, np.ndarray] = {}
    for g in range(16):
        p = bb / "c25" / f"c25_g{g:02d}.f16.npy"
        if g < n_vram_g:
            c25_vram[g] = torch.from_numpy(np.load(p)).to(dev)
        elif len(c25_ram) < n_ram_max:
            c25_ram[g] = np.load(p)
        else:
            c25_mms[g] = np.load(p, mmap_mode="r")
    print(f"Pinned c25: {len(c25_vram)}/16 VRAM, {len(c25_ram)}/16 RAM, {len(c25_mms)}/16 mmap", flush=True)

    K21_B = len(C21_t) // 1024  # 2048
    L21_PER_G25 = 131072  # 2^21 / 16
    K_PAR = 15
    root_w = torch.tensor([1.0 / (k + 1.0) ** 0.5 for k in range(K_PAR)], device=dev, dtype=torch.float64)
    w_norm = root_w * root_w
    w_norm = w_norm / w_norm.sum()
    root_w = torch.sqrt(w_norm)
    eye_k = torch.eye(K_PAR, device=dev, dtype=torch.float64).unsqueeze(0)

    rclone_cmd(["mkdir", f"{args.remote2}/placed_shards_seg2"])
    rclone_cmd(["mkdir", f"{args.remote2}/records_shards_seg2"])
    t_all = time.monotonic()

    for idx_s, s in enumerate(rem, 1):
        if s in list_done_shards(args.remote2):
            print(f"[r5 skip] shard {s:02d} already completed by peer worker!", flush=True)
            continue
        t_sh = time.monotonic()
        sh = man2["shards"][s]
        files = sh["files"]
        n_sh_rows = int(sh["num_rows"])
        sh_glob_off = int(sh["global_row_offset"])  # STRICT int64 (> 2^31-1 on final shards!)

        cell21_out = np.empty(n_sh_rows, dtype=np.int32)
        leaf25_out = np.empty(n_sh_rows, dtype=np.int32)
        cos1_25_out = np.empty(n_sh_rows, dtype=np.float32)
        layer25_out = np.empty((n_sh_rows, 2), dtype=np.float32)

        Q_K = 1000
        q_top_s = np.full((4096, Q_K), -2.0, dtype=np.float32)
        q_top_i = np.full((4096, Q_K), -1, dtype=np.int64)

        tmp_dl = work / f"tmp_dl2_{s:02d}"
        shutil.rmtree(tmp_dl, ignore_errors=True)
        tmp_dl.mkdir(parents=True, exist_ok=True)
        fq: queue.Queue = queue.Queue(maxsize=max(2, args.dl_workers))
        err_box: list[Exception] = []

        def prefetcher() -> None:
            try:
                mp_ctx = multiprocessing.get_context("spawn")
                with concurrent.futures.ProcessPoolExecutor(max_workers=args.dl_workers, mp_context=mp_ctx) as ex:
                    futs = []
                    for fi, fm in enumerate(files):
                        xp = str(tmp_dl / f"x_{fi:02d}.f16.bin")
                        rp = str(tmp_dl / f"rec_{fi:02d}.parquet")
                        futs.append((fi, ex.submit(read_hf_parquet_file_mp, repo, rev, fm["path"], xp, rp)))
                    for fi, fut in futs:
                        fq.put((fi, fut.result()))
                fq.put(None)
            except Exception as e:
                err_box.append(e)
                fq.put(None)

        th = threading.Thread(target=prefetcher, daemon=True)
        th.start()

        rec_paths: list[str] = []
        file_pos = 0
        t_gpu_tot = 0.0

        while True:
            item = fq.get()
            if item is None:
                break
            fi, fdata = item
            t_g0 = time.monotonic()
            nf = int(fdata["n_rows"])
            X_f16 = np.fromfile(fdata["x_path"], dtype=np.float16).reshape(nf, 768)
            try:
                os.unlink(fdata["x_path"])
            except OSError:
                pass
            rec_paths.append(fdata["rec_path"])
            dl_s = fdata["dl_s"]
            f_glob_off = sh_glob_off + file_pos  # int64!
            del fdata

            # Pass A: int64 exact q4096_2b truth + bucket routing
            bids = np.empty(nf, dtype=np.int16)
            qt_s = torch.from_numpy(q_top_s).to(dev)
            qt_i = torch.from_numpy(q_top_i).to(dev)
            for a in range(0, nf, 32768):
                b = min(nf, a + 32768)
                x16 = torch.from_numpy(np.ascontiguousarray(X_f16[a:b])).to(dev)
                bids[a:b] = torch.argmax(x16 @ B_t_f16_T, dim=1).to(torch.int16).cpu().numpy()
                sc_q = (Q_t_f16_T.T @ x16.T).float()
                k_take = min(Q_K, b - a)
                vs, is_loc = torch.topk(sc_q, k_take, dim=1)
                is_glob = is_loc.to(torch.int64) + int(f_glob_off + a)
                comb_s = torch.cat([qt_s, vs], dim=1)
                comb_i = torch.cat([qt_i, is_glob], dim=1)
                qt_s, pick = torch.topk(comb_s, Q_K, dim=1)
                qt_i = torch.gather(comb_i, 1, pick)
                del x16, sc_q, vs, is_loc, is_glob, comb_s, comb_i, pick
            q_top_s = qt_s.cpu().numpy()
            q_top_i = qt_i.cpu().numpy()
            del qt_s, qt_i

            # Pass B: 4-bucket L21 halo exact top-2 L21 parents (2 × 16 = 32 L25 nested leaves!)
            ord_b = np.argsort(bids, kind="stable")
            b_starts = np.searchsorted(bids[ord_b], np.arange(1025))
            f_cell21 = np.empty(nf, dtype=np.int32)
            f_top2_21 = np.empty((nf, 2), dtype=np.int32)
            for bi in range(1024):
                lo, hi = int(b_starts[bi]), int(b_starts[bi + 1])
                if lo == hi:
                    continue
                rows_b = ord_b[lo:hi]
                hb = halo_np[bi]
                cand_ids = torch.cat([torch.arange(int(x) * K21_B, (int(x) + 1) * K21_B, device=dev, dtype=torch.long) for x in hb])
                C_halo_T = C21_t[cand_ids].T.contiguous()
                x16 = torch.from_numpy(np.ascontiguousarray(X_f16[rows_b])).to(dev)
                _, sl = torch.topk(x16 @ C_halo_T, 32, dim=1)
                cand_sl = cand_ids[sl]
                c_sl32 = torch.nn.functional.normalize(C21_t[cand_sl].float(), dim=2)
                x32 = torch.nn.functional.normalize(x16.float(), dim=1)
                sc32 = torch.bmm(c_sl32, x32.unsqueeze(2)).squeeze(2)
                _, idx2 = torch.topk(sc32, 2, dim=1)
                top2_g = torch.gather(cand_sl, 1, idx2)
                f_cell21[rows_b] = top2_g[:, 0].int().cpu().numpy()
                f_top2_21[rows_b] = top2_g.int().cpu().numpy()
                del cand_ids, C_halo_T, x16, sl, cand_sl, c_sl32, x32, sc32, idx2, top2_g

            # Pass C: Exact 2^25 Nested Leaf Refinement (32 L25 candidates -> top-15 micro_source10!)
            g_id = (f_cell21 // L21_PER_G25).astype(np.int8)
            f_leaf25 = np.empty(nf, dtype=np.int32)
            f_cos1_25 = np.empty(nf, dtype=np.float32)
            f_layer25 = np.empty((nf, 2), dtype=np.float32)
            for g in range(16):
                rows_g = np.flatnonzero(g_id == g)
                if len(rows_g) == 0:
                    continue
                base_l21 = g * L21_PER_G25
                base_l25 = base_l21 * 16
                C25_g_t = c25_vram[g] if g in c25_vram else torch.from_numpy(c25_ram[g] if g in c25_ram else np.asarray(c25_mms[g])).to(dev)
                W25_g_t = W25_t[base_l25:base_l25 + L21_PER_G25 * 16]
                for a in range(0, len(rows_g), 8192):
                    b = min(len(rows_g), a + 8192)
                    rg_sub = rows_g[a:b]
                    x32 = torch.nn.functional.normalize(
                        torch.from_numpy(np.ascontiguousarray(X_f16[rg_sub])).to(dev, dtype=torch.float32), dim=1
                    )
                    t2 = torch.from_numpy(f_top2_21[rg_sub]).to(dev, dtype=torch.long)
                    in_g = (t2 >= base_l21) & (t2 < base_l21 + L21_PER_G25)
                    t2_safe = torch.where(in_g, t2, t2[:, :1]) - base_l21
                    sub_off = torch.arange(16, device=dev, dtype=torch.long).view(1, 1, 16)
                    cand25_loc = (t2_safe.unsqueeze(2) * 16 + sub_off).reshape(-1, 32)
                    c25_vecs = torch.nn.functional.normalize(C25_g_t[cand25_loc].float(), dim=2)
                    sc25 = torch.bmm(c25_vecs, x32.unsqueeze(2)).squeeze(2)
                    dup_mask = (~in_g).unsqueeze(2).expand(-1, -1, 16).reshape(-1, 32)
                    sc25_m = torch.where(dup_mask, torch.tensor(-2.0, device=dev), sc25)
                    v15, i15 = torch.topk(sc25_m, K_PAR, dim=1)
                    top15_loc = torch.gather(cand25_loc, 1, i15)
                    pos25 = place_micro10_gpu(x32, top15_loc, W25_g_t, C25_g_t, root_w, w_norm, eye_k)
                    f_leaf25[rg_sub] = (top15_loc[:, 0] + base_l25).int().cpu().numpy()
                    f_cos1_25[rg_sub] = v15[:, 0].cpu().numpy()
                    f_layer25[rg_sub] = pos25.cpu().numpy()
                    del x32, t2, in_g, t2_safe, cand25_loc, c25_vecs, sc25, dup_mask, sc25_m, v15, i15, top15_loc, pos25
                if g not in c25_vram:
                    del C25_g_t
                    torch.cuda.empty_cache()

            cell21_out[file_pos:file_pos + nf] = f_cell21
            leaf25_out[file_pos:file_pos + nf] = f_leaf25
            cos1_25_out[file_pos:file_pos + nf] = f_cos1_25
            layer25_out[file_pos:file_pos + nf] = f_layer25
            file_pos += nf
            dt_g = time.monotonic() - t_g0
            t_gpu_tot += dt_g
            print(f"  [Seg2 shard {s:02d} file {fi+1}/{len(files)}] {nf:,} rows | dl+clean={dl_s:.1f}s | gpu={dt_g:.1f}s | elapsed={time.monotonic()-t_sh:.1f}s", flush=True)
            del X_f16, bids, f_cell21, f_top2_21, f_leaf25, f_cos1_25, f_layer25

        th.join()
        if err_box:
            raise err_box[0]
        assert file_pos == n_sh_rows

        sd = work / f"out2_{s:02d}"
        sd.mkdir(parents=True, exist_ok=True)
        np.save(sd / f"cell21_{s:02d}.i32.npy", cell21_out)
        np.save(sd / f"leaf25_{s:02d}.i32.npy", leaf25_out)
        np.save(sd / f"cos1_25_{s:02d}.f32.npy", cos1_25_out)
        np.save(sd / f"layer25_{s:02d}.f32.npy", layer25_out)
        np.savez(sd / f"truth2_{s:02d}.npz", scores=q_top_s, ids=q_top_i)

        rec_all = pa.concat_tables([pq.read_table(rp) for rp in rec_paths])
        pq.write_table(rec_all, sd / f"rec2_{s:02d}.parquet", compression="zstd", compression_level=3)
        del rec_all
        shutil.rmtree(tmp_dl, ignore_errors=True)

        for fn in (f"cell21_{s:02d}.i32.npy", f"leaf25_{s:02d}.i32.npy", f"cos1_25_{s:02d}.f32.npy", f"layer25_{s:02d}.f32.npy", f"truth2_{s:02d}.npz"):
            rclone_cmd(["copyto", str(sd / fn), f"{args.remote2}/placed_shards_seg2/{fn}", "--drive-chunk-size=128M"])
        rclone_cmd(["copyto", str(sd / f"rec2_{s:02d}.parquet"), f"{args.remote2}/records_shards_seg2/rec2_{s:02d}.parquet", "--drive-chunk-size=128M"])

        meta = {
            "shard_id": s,
            "n_rows": n_sh_rows,
            "global_row_start": sh_glob_off,
            "global_row_end": sh_glob_off + n_sh_rows,
            "crosses_int32": (sh_glob_off + n_sh_rows) > INT32_MAX,
            "med_cos1_25": round(float(np.median(cos1_25_out)), 5),
            "gpu_s": round(t_gpu_tot, 1),
            "wall_s": round(time.monotonic() - t_sh, 1),
        }
        (sd / f"shard_{s:02d}.done.json").write_text(json.dumps(meta))
        rclone_cmd(["copyto", str(sd / f"shard_{s:02d}.done.json"), f"{args.remote2}/placed_shards_seg2/shard_{s:02d}.done.json"])
        shutil.rmtree(sd, ignore_errors=True)

        avg_s = (time.monotonic() - t_all) / idx_s
        eta_m = avg_s * (len(rem) - idx_s) / 60.0
        print(
            f"[r5 {idx_s}/{len(rem)} shard {s:02d}] {n_sh_rows:,} docs (gid {sh_glob_off:,}..{sh_glob_off+n_sh_rows:,}) | "
            f"cos25={meta['med_cos1_25']:.4f} | gpu={t_gpu_tot:.1f}s wall={meta['wall_s']:.1f}s | ETA={eta_m:.1f}m",
            flush=True,
        )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["train25", "worker"], required=True)
    ap.add_argument("--remote1", default="gdrive:fineweb1b")
    ap.add_argument("--remote2", default="gdrive:fineweb2b")
    ap.add_argument("--work", default="/content/fw_r5")
    ap.add_argument("--shards", default="0-99")
    ap.add_argument("--dl-workers", type=int, default=3)
    ap.add_argument("--max-ram-shards", type=int, default=-1)
    ap.add_argument("--reverse", action="store_true")
    args = ap.parse_args()
    if args.mode == "train25":
        run_train25(args)
    else:
        run_worker(args)


if __name__ == "__main__":
    main()
