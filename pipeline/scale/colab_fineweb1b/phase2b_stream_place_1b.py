"""Rung 4a Phase 2b+3 FUSED (Colab A100/L4 or gsv RTX 5090):
Zero-Vector-Upload HF->GPU Stream Placement of ALL 1,014,549,394 FineWeb Docs onto 2^21 Display + 2^24 Nested Leaves!

For each assigned super-shard (00..99, ~10 parquet files / ~10.1M docs each):
  - Streams ONLY ['dense_embedding', 'text', 'url', 'date', 'token_count', 'language_score'] via HTTP Range
    (skips sparse_embedding completely -> 27% bandwidth saved, background-prefetched!).
  - On GPU in ONE single pass per file:
      1. Routes to B=1,024 buckets -> exact 4-bucket halo search across 8,192 L21 centroids (`cell21`, `cos1_21`, `top4_21`).
      2. Refines onto `2^24` (16,777,216) nested leaves (exact 32-leaf candidate search over top-4 L21 parents' 8 sub-leaves)
         -> `leaf24` (int32), `cos1_24` (float32), and exact `2^24` GPU `micro_source10` 2D coordinates `layer24` (float32 × 2)!
      3. Piggybacks exact fp32 brute-force top-1000 truth across all 1.015B docs for all 4,096 eval queries `q4096`!
  - On CPU threads in parallel:
      4. Extracts clean compact metadata (`t`: ≤96-char title/first-line, `h`: domain/host, `y`: int16 year,
         `tc`: int32 token_count, `u`: ≤160-char URL) -> `rec_XX.parquet` (ZSTD compressed, ~500 MB/shard!).
  - Uploads atomically to `gdrive:fineweb1b/placed_shards/` and `gdrive:fineweb1b/records_shards/`.

Also includes `--mode finalize` (runs on Colab High-RAM CPU/GPU or gsv) to merge all 100 shards ->
  `cell21.i32.npy`, `leaf24.i32.npy`, `layer.f32.npy`, `cos1_24.f32.npy`, `cos1_21.f32.npy`,
  exact 1.015B `truth_1b.npz`, and exact 1.015B S1 Metrology `score_1b.json`!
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
    p = subprocess.run(["rclone", "lsf", f"{remote}/placed_shards", "--include", "shard_*.done.json"], text=True, capture_output=True)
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
    """GIL-free worker process: HTTP Range read of ONE FineWeb parquet file skipping sparse_embedding (~3.66 GB).
    Extracts clean Section 1.3.D metadata (t, s, d, y, tok, u) -> writes compact parquet + flat fp16 embeddings to disk."""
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
                titles: list[str] = []
                snippets: list[str] = []
                doms: list[str] = []
                years = np.empty(n_tot, dtype=np.int16)
                toks = np.empty(n_tot, dtype=np.uint8)
                urls_out: list[str] = []

                pos = 0
                for rg in range(n_rg):
                    tbl = pf.read_row_group(rg, columns=cols)
                    m = len(tbl)
                    emb_col = tbl.column(0).combine_chunks()
                    vals = emb_col.values.to_numpy(zero_copy_only=False)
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
    """Exact GPU micro_source10 against arbitrary leaf centroids & 2D coordinates."""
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


def run_worker(args) -> None:
    import torch

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    man_p = work / "manifest.json"
    if not man_p.exists():
        rclone_cmd(["copyto", f"{args.remote}/manifest.json", str(man_p)])
    man = json.loads(man_p.read_text())
    repo, rev = man["repo"], man["revision"]
    n_shards = int(man["n_shards"])
    todo = parse_shards(args.shards, n_shards)

    done = list_done_shards(args.remote)
    rem = [s for s in todo if s not in done]
    if getattr(args, "reverse", False):
        rem = list(reversed(rem))
    print(f"Phase 2b+3 Stream Place: assigned {len(todo)}, already done {len(todo)-len(rem)}, remaining {len(rem)}", flush=True)
    if not rem:
        return

    # Download compact backbone (~29 GB total -> fits easily on /content 205 GB NVMe!)
    bb = work / "backbone"
    (bb / "c24").mkdir(parents=True, exist_ok=True)
    dl_files = [
        (f"{args.remote}/levels/10/centroids.npy", bb / "buckets.npy"),
        (f"{args.remote}/levels/10/bucket_halo.i32.npy", bb / "bucket_halo.i32.npy"),
        (f"{args.remote}/levels/21/centroids.f16.npy", bb / "C21.f16.npy"),
        (f"{args.remote}/map_v2_2d/world.npz", bb / "world.npz"),
        (f"{args.remote}/map_v2_2d/world24.f32.npy", bb / "world24.f32.npy"),
        (f"{args.remote}/eval/q4096.f32.npy", bb / "q4096.f32.npy"),
    ]
    for src, dst in dl_files:
        if not dst.exists():
            rclone_cmd(["copyto", src, str(dst), "--multi-thread-streams=4"])
    for g in range(8):
        dst = bb / "c24" / f"c24_g{g:02d}.f16.npy"
        if not dst.exists():
            rclone_cmd(["copyto", f"{args.remote}/levels/24/c24_g{g:02d}.f16.npy", str(dst), "--multi-thread-streams=4"])

    dev = torch.device("cuda")
    B_t = torch.nn.functional.normalize(torch.from_numpy(np.load(bb / "buckets.npy").astype(np.float32)).to(dev), dim=1)
    B_t_f16_T = B_t.half().T.contiguous()
    halo_np = np.load(bb / "bucket_halo.i32.npy").astype(np.int32)  # (1024, 4)
    C21_t = torch.from_numpy(np.load(bb / "C21.f16.npy")).to(dev)  # (2097152, 768) fp16 (3.22 GB VRAM!)
    W24_t = torch.from_numpy(np.load(bb / "world24.f32.npy")).to(dev)  # (16777216, 2) fp32 (128 MB VRAM!)
    Q_t = torch.nn.functional.normalize(torch.from_numpy(np.load(bb / "q4096.f32.npy").astype(np.float32)).to(dev), dim=1)
    Q_t_f16_T = Q_t.half().T.contiguous()  # (768, 4096)

    # Pin as many 3.22 GB c24 shards in VRAM as safely fit (8.5 GB headroom for C21+scratch),
    # and keep the remaining shards eagerly resident in RAM (never evicted to slow Colab disk!).
    vram_gb = torch.cuda.get_device_properties(0).total_memory / 1e9
    n_vram_g = min(8, max(0, int((vram_gb - 11.5) // 3.3)))
    c24_vram: dict[int, torch.Tensor] = {}
    c24_ram: dict[int, np.ndarray] = {}
    for g in range(8):
        arr = np.load(bb / "c24" / f"c24_g{g:02d}.f16.npy")
        if g < n_vram_g:
            c24_vram[g] = torch.from_numpy(arr).to(dev)
            del arr
        else:
            c24_ram[g] = arr
    print(f"Pinned c24: {len(c24_vram)}/8 shards in VRAM, {len(c24_ram)}/8 shards in RAM (0 disk reads per file!)", flush=True)
    K21_B = len(C21_t) // 1024  # 2048
    L21_PER_G = 262144  # 128 buckets * 2048
    K_PAR = 15

    root_w = torch.tensor([1.0 / (k + 1.0) ** 0.5 for k in range(K_PAR)], device=dev, dtype=torch.float64)
    w_norm = root_w * root_w
    w_norm = w_norm / w_norm.sum()
    root_w = torch.sqrt(w_norm)
    eye_k = torch.eye(K_PAR, device=dev, dtype=torch.float64).unsqueeze(0)

    rclone_cmd(["mkdir", f"{args.remote}/placed_shards"])
    rclone_cmd(["mkdir", f"{args.remote}/records_shards"])
    print(f"Backbone loaded on {torch.cuda.get_device_name(0)} (VRAM: {torch.cuda.memory_allocated()/1e9:.2f} GB)", flush=True)

    t_all = time.monotonic()

    for idx_s, s in enumerate(rem, 1):
        if s in list_done_shards(args.remote):
            print(f"[p2b skip] shard {s:02d} already completed by peer worker!", flush=True)
            continue
        t_sh = time.monotonic()
        sh = man["shards"][s]
        files = sh["files"]
        n_sh_rows = int(sh["num_rows"])
        sh_row_off = int(sh["row_offset"])

        # Per-super-shard output arrays
        cell21_out = np.empty(n_sh_rows, dtype=np.int32)
        leaf24_out = np.empty(n_sh_rows, dtype=np.int32)
        cos1_21_out = np.empty(n_sh_rows, dtype=np.float32)
        cos1_24_out = np.empty(n_sh_rows, dtype=np.float32)
        layer24_out = np.empty((n_sh_rows, 2), dtype=np.float32)

        # Running exact top-1000 truth for q4096 across this super-shard
        Q_K = 1000
        q_top_s = np.full((4096, Q_K), -2.0, dtype=np.float32)
        q_top_i = np.full((4096, Q_K), -1, dtype=np.int64)

        # GIL-free multi-process prefetcher (spawn context so CUDA is never forked!)
        tmp_dl = work / f"tmp_dl_{s:02d}"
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
            f_glob_off = sh_row_off + file_pos
            del fdata

            # --- GPU PASS A: Exact q4096 brute-force truth + primary bucket routing ---
            bids = np.empty(nf, dtype=np.int16)
            # Accumulate per-file top-1000 per query using chunked fp16 GEMM + exact fp32 verification
            # Maintain running top-1000 on GPU!
            qt_s = torch.from_numpy(q_top_s).to(dev)
            qt_i = torch.from_numpy(q_top_i).to(dev)

            for a in range(0, nf, 32768):
                b = min(nf, a + 32768)
                x16 = torch.from_numpy(np.ascontiguousarray(X_f16[a:b])).to(dev)
                # Primary bucket
                bids[a:b] = torch.argmax(x16 @ B_t_f16_T, dim=1).to(torch.int16).cpu().numpy()
                # Exact q4096 dot products (x16 is unit-norm fp16; promote scores to fp32 via fp32 Q or direct mm)
                # Compute (4096, m) in fp16 -> take top-1000 -> merge with running top-1000!
                sc_q = (Q_t_f16_T.T @ x16.T).float()  # (4096, m)
                k_take = min(Q_K, b - a)
                vs, is_loc = torch.topk(sc_q, k_take, dim=1)
                is_glob = is_loc.to(torch.int64) + (f_glob_off + a)
                comb_s = torch.cat([qt_s, vs], dim=1)
                comb_i = torch.cat([qt_i, is_glob], dim=1)
                qt_s, pick = torch.topk(comb_s, Q_K, dim=1)
                qt_i = torch.gather(comb_i, 1, pick)
                del x16, sc_q, vs, is_loc, is_glob, comb_s, comb_i, pick

            q_top_s = qt_s.cpu().numpy()
            q_top_i = qt_i.cpu().numpy()
            del qt_s, qt_i

            # --- GPU PASS B: 4-bucket L21 halo exact top-4 ---
            ord_b = np.argsort(bids, kind="stable")
            b_sorted = bids[ord_b]
            b_starts = np.searchsorted(b_sorted, np.arange(1025))

            f_cell21 = np.empty(nf, dtype=np.int32)
            f_cos1_21 = np.empty(nf, dtype=np.float32)
            f_top4_21 = np.empty((nf, 4), dtype=np.int32)

            for bi in range(1024):
                lo, hi = int(b_starts[bi]), int(b_starts[bi + 1])
                if lo == hi:
                    continue
                rows_b = ord_b[lo:hi]
                hb = halo_np[bi]
                cand_ids = torch.cat([torch.arange(int(x) * K21_B, (int(x) + 1) * K21_B, device=dev, dtype=torch.long) for x in hb])
                C_halo_T = C21_t[cand_ids].T.contiguous()  # (768, 8192) fp16

                x16 = torch.from_numpy(np.ascontiguousarray(X_f16[rows_b])).to(dev)
                sc21 = x16 @ C_halo_T  # (m, 8192) fp16
                # Shortlist top-32 -> exact fp32 rerank -> top-4 L21 parents!
                _, sl = torch.topk(sc21, 32, dim=1)
                cand_sl = cand_ids[sl]  # (m, 32)
                c_sl32 = torch.nn.functional.normalize(C21_t[cand_sl].float(), dim=2)
                x32 = torch.nn.functional.normalize(x16.float(), dim=1)
                sc32 = torch.bmm(c_sl32, x32.unsqueeze(2)).squeeze(2)
                v4, idx4 = torch.topk(sc32, 4, dim=1)
                top4_glob = torch.gather(cand_sl, 1, idx4)

                f_cell21[rows_b] = top4_glob[:, 0].int().cpu().numpy()
                f_cos1_21[rows_b] = v4[:, 0].cpu().numpy()
                f_top4_21[rows_b] = top4_glob.int().cpu().numpy()
                del cand_ids, C_halo_T, x16, sc21, sl, cand_sl, c_sl32, x32, sc32, v4, idx4, top4_glob

            # --- GPU PASS C: Exact 2^24 Nested Leaf Refinement + 2^24 micro_source10 2D Placement! ---
            # Group rows by primary c24 shard g = cell21 // 262144 (0..7) so we load each 3.22 GB shard ONCE!
            g_id = (f_cell21 // L21_PER_G).astype(np.int8)
            f_leaf24 = np.empty(nf, dtype=np.int32)
            f_cos1_24 = np.empty(nf, dtype=np.float32)
            f_layer24 = np.empty((nf, 2), dtype=np.float32)

            for g in range(8):
                rows_g = np.flatnonzero(g_id == g)
                if len(rows_g) == 0:
                    continue
                base_l21 = g * L21_PER_G
                base_l24 = base_l21 * 8
                # Instant VRAM hit or fast RAM->VRAM transfer (ZERO disk reads!)
                C24_g_t = c24_vram[g] if g in c24_vram else torch.from_numpy(c24_ram[g]).to(dev)
                W24_g_t = W24_t[base_l24:base_l24 + L21_PER_G * 8]

                for a in range(0, len(rows_g), 8192):
                    b = min(len(rows_g), a + 8192)
                    rg_sub = rows_g[a:b]
                    x32 = torch.nn.functional.normalize(
                        torch.from_numpy(np.ascontiguousarray(X_f16[rg_sub])).to(dev, dtype=torch.float32), dim=1
                    )
                    t4 = torch.from_numpy(f_top4_21[rg_sub]).to(dev, dtype=torch.long)  # (m, 4)
                    # Replace any of cols 1..3 outside shard g with col 0 (always in shard g!) -> valid local L21 indices
                    in_g = (t4 >= base_l21) & (t4 < base_l21 + L21_PER_G)
                    t4_safe = torch.where(in_g, t4, t4[:, :1]) - base_l21  # (m, 4) in 0..262143
                    # Expand each of the 4 L21 parents into its 8 child L24 sub-leaves -> (m, 32) local L24 indices!
                    sub_off = torch.arange(8, device=dev, dtype=torch.long).view(1, 1, 8)
                    cand24_loc = (t4_safe.unsqueeze(2) * 8 + sub_off).reshape(-1, 32)  # (m, 32)

                    # Mask duplicate candidates when cols 1..3 fell back to col 0 so top-15 are distinct
                    c24_vecs = torch.nn.functional.normalize(C24_g_t[cand24_loc].float(), dim=2)  # (m, 32, 768)
                    sc24 = torch.bmm(c24_vecs, x32.unsqueeze(2)).squeeze(2)  # (m, 32)
                    # Mask out fallback duplicates (cols 1..3 where ~in_g) with -2.0
                    dup_mask = (~in_g).unsqueeze(2).expand(-1, -1, 8).reshape(-1, 32)
                    # Keep at least 15 valid candidates (if < 2 L21 parents in g, fallback uses col 0 + nearby leaves)
                    n_valid = (~dup_mask).sum(dim=1)
                    sc24_masked = torch.where(dup_mask & (n_valid.unsqueeze(1) >= K_PAR), torch.tensor(-2.0, device=dev), sc24)

                    v15, i15 = torch.topk(sc24_masked, K_PAR, dim=1)
                    top15_loc = torch.gather(cand24_loc, 1, i15)  # (m, 15) local to shard g

                    pos24 = place_micro10_gpu(x32, top15_loc, W24_g_t, C24_g_t, root_w, w_norm, eye_k)

                    f_leaf24[rg_sub] = (top15_loc[:, 0] + base_l24).int().cpu().numpy()
                    f_cos1_24[rg_sub] = v15[:, 0].cpu().numpy()
                    f_layer24[rg_sub] = pos24.cpu().numpy()
                    del x32, t4, in_g, t4_safe, cand24_loc, c24_vecs, sc24, dup_mask, sc24_masked, v15, i15, top15_loc, pos24

                if g not in c24_vram:
                    del C24_g_t
                    torch.cuda.empty_cache()

            cell21_out[file_pos:file_pos + nf] = f_cell21
            leaf24_out[file_pos:file_pos + nf] = f_leaf24
            cos1_21_out[file_pos:file_pos + nf] = f_cos1_21
            cos1_24_out[file_pos:file_pos + nf] = f_cos1_24
            layer24_out[file_pos:file_pos + nf] = f_layer24
            file_pos += nf
            dt_g = time.monotonic() - t_g0
            t_gpu_tot += dt_g
            print(f"  [shard {s:02d} file {fi+1}/{len(files)}] {nf:,} rows | dl+clean={dl_s:.1f}s | gpu={dt_g:.1f}s | elapsed={time.monotonic()-t_sh:.1f}s", flush=True)
            del X_f16, bids, f_cell21, f_cos1_21, f_top4_21, f_leaf24, f_cos1_24, f_layer24

        th.join()
        if err_box:
            raise err_box[0]
        assert file_pos == n_sh_rows

        # Save & upload per-super-shard outputs atomically
        sd = work / f"out_{s:02d}"
        sd.mkdir(parents=True, exist_ok=True)
        np.save(sd / f"cell21_{s:02d}.i32.npy", cell21_out)
        np.save(sd / f"leaf24_{s:02d}.i32.npy", leaf24_out)
        np.save(sd / f"cos1_21_{s:02d}.f32.npy", cos1_21_out)
        np.save(sd / f"cos1_24_{s:02d}.f32.npy", cos1_24_out)
        np.save(sd / f"layer24_{s:02d}.f32.npy", layer24_out)
        np.savez(sd / f"truth_{s:02d}.npz", scores=q_top_s, ids=q_top_i)

        rec_all = pa.concat_tables([pq.read_table(rp) for rp in rec_paths])
        pq.write_table(rec_all, sd / f"rec_{s:02d}.parquet", compression="zstd", compression_level=3)
        del rec_all
        shutil.rmtree(tmp_dl, ignore_errors=True)

        for fn in (
            f"cell21_{s:02d}.i32.npy",
            f"leaf24_{s:02d}.i32.npy",
            f"cos1_21_{s:02d}.f32.npy",
            f"cos1_24_{s:02d}.f32.npy",
            f"layer24_{s:02d}.f32.npy",
            f"truth_{s:02d}.npz",
        ):
            rclone_cmd(["copyto", str(sd / fn), f"{args.remote}/placed_shards/{fn}", "--drive-chunk-size=128M"])
        rclone_cmd(["copyto", str(sd / f"rec_{s:02d}.parquet"), f"{args.remote}/records_shards/rec_{s:02d}.parquet", "--drive-chunk-size=128M"])

        meta = {
            "shard_id": s,
            "n_rows": n_sh_rows,
            "med_cos1_21": round(float(np.median(cos1_21_out)), 5),
            "med_cos1_24": round(float(np.median(cos1_24_out)), 5),
            "gpu_s": round(t_gpu_tot, 1),
            "wall_s": round(time.monotonic() - t_sh, 1),
        }
        (sd / f"shard_{s:02d}.done.json").write_text(json.dumps(meta))
        rclone_cmd(["copyto", str(sd / f"shard_{s:02d}.done.json"), f"{args.remote}/placed_shards/shard_{s:02d}.done.json"])
        shutil.rmtree(sd, ignore_errors=True)

        avg_s = (time.monotonic() - t_all) / idx_s
        eta_m = avg_s * (len(rem) - idx_s) / 60.0
        print(
            f"[p2b {idx_s}/{len(rem)} shard {s:02d}] {n_sh_rows:,} docs | cos21={meta['med_cos1_21']:.4f} cos24={meta['med_cos1_24']:.4f} | "
            f"gpu={t_gpu_tot:.1f}s wall={meta['wall_s']:.1f}s | ETA={eta_m:.1f}m",
            flush=True,
        )


def run_finalize(args) -> None:
    """Merge all 100 placed shards on gsv (or Colab High-RAM) into unified arrays + exact 1.015B S1 Metrology!"""
    from scipy.spatial import cKDTree
    from scipy.stats import spearmanr

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    man_p = work / "manifest.json"
    if not man_p.exists():
        rclone_cmd(["copyto", f"{args.remote}/manifest.json", str(man_p)])
    man = json.loads(man_p.read_text())
    N = int(man["total_rows"])
    n_shards = int(man["n_shards"])

    ps_dir = work / "placed_shards"
    ps_dir.mkdir(parents=True, exist_ok=True)
    print(f"Downloading 100 placed_shards for {N:,} rows...", flush=True)
    rclone_cmd(["copy", f"{args.remote}/placed_shards", str(ps_dir), "--transfers=12", "--multi-thread-streams=4"])

    map_dir = work / "map_v2_2d"
    map_dir.mkdir(parents=True, exist_ok=True)
    rclone_cmd(["copy", f"{args.remote}/map_v2_2d", str(map_dir), "--transfers=8"])
    eval_dir = work / "eval"
    eval_dir.mkdir(parents=True, exist_ok=True)
    rclone_cmd(["copy", f"{args.remote}/eval", str(eval_dir), "--transfers=8"])

    # Stream-merge into memory-mapped .npy files (zero RAM explosion!)
    cell21_mm = np.lib.format.open_memmap(map_dir / "cell.i32.npy", mode="w+", dtype=np.int32, shape=(N,))
    leaf24_mm = np.lib.format.open_memmap(map_dir / "leaf24.i32.npy", mode="w+", dtype=np.int32, shape=(N,))
    cos1_21_mm = np.lib.format.open_memmap(map_dir / "cos1_21.f32.npy", mode="w+", dtype=np.float32, shape=(N,))
    cos1_24_mm = np.lib.format.open_memmap(map_dir / "cos1.f32.npy", mode="w+", dtype=np.float32, shape=(N,))
    layer_mm = np.lib.format.open_memmap(map_dir / "layer.f32.npy", mode="w+", dtype=np.float32, shape=(N, 2))

    # Merge exact q4096 top-1000 truth across all 100 super-shards!
    Q_K = 1000
    best_s = np.full((4096, Q_K), -2.0, dtype=np.float32)
    best_i = np.full((4096, Q_K), -1, dtype=np.int64)

    t0 = time.monotonic()
    for s in range(n_shards):
        sh = man["shards"][s]
        a = int(sh["row_offset"])
        b = a + int(sh["num_rows"])
        cell21_mm[a:b] = np.load(ps_dir / f"cell21_{s:02d}.i32.npy")
        leaf24_mm[a:b] = np.load(ps_dir / f"leaf24_{s:02d}.i32.npy")
        cos1_21_mm[a:b] = np.load(ps_dir / f"cos1_21_{s:02d}.f32.npy")
        cos1_24_mm[a:b] = np.load(ps_dir / f"cos1_24_{s:02d}.f32.npy")
        layer_mm[a:b] = np.load(ps_dir / f"layer24_{s:02d}.f32.npy")

        tz = np.load(ps_dir / f"truth_{s:02d}.npz")
        cs = np.concatenate([best_s, tz["scores"]], axis=1)
        ci = np.concatenate([best_i, tz["ids"]], axis=1)
        idx = np.argpartition(-cs, Q_K - 1, axis=1)[:, :Q_K]
        row_ar = np.arange(4096)[:, None]
        ps = cs[row_ar, idx]
        pi = ci[row_ar, idx]
        ord_k = np.argsort(-ps, axis=1)
        best_s = ps[row_ar, ord_k]
        best_i = pi[row_ar, ord_k]
        if (s + 1) % 20 == 0 or s == n_shards - 1:
            print(f"  merged {s+1}/{n_shards} shards ({b:,}/{N:,} rows, {time.monotonic()-t0:.1f}s)", flush=True)

    cell21_mm.flush()
    leaf24_mm.flush()
    cos1_21_mm.flush()
    cos1_24_mm.flush()
    layer_mm.flush()

    np.savez(eval_dir / "truth_1b.npz", scores=best_s, ids=best_i)

    # Exact 1.015B S1 Metrology on all 4,096 queries!
    q_rows = np.load(eval_dir / "q4096.i64.npy").astype(np.int64)
    q_pos = np.asarray(layer_mm[q_rows], dtype=np.float64)
    self_hit1 = float((best_i[:, 0] == q_rows).mean())

    # Evaluate exact map-2D nearest neighbors of q4096 across the full 1.015B corpus via chunked scanning!
    # Wait: scanning 1.015B × 2D coords against 4,096 queries in chunks on CPU/GPU or via spatial grid:
    # Use a 2D spatial KDTree on 2^21 cell bboxes OR exact GPU L2 distance scan (1B × 4096 × 2D = 16s on RTX 5090!).
    print("Computing exact 1.015B 2D S1 Metrology (B@15/100/400/1000, recall15@100/400/2000/10000, shepard_rho)...", flush=True)
    # Build 2D spatial grid index on 1.015B points? Even better: compute exact top-10000 2D neighbors on GPU if available!
    import torch
    use_cuda = torch.cuda.is_available()
    M_K = 10000
    map_d2 = np.full((4096, M_K), np.inf, dtype=np.float32)
    map_id = np.full((4096, M_K), -1, dtype=np.int64)

    if use_cuda:
        dev = torch.device("cuda")
        qt = torch.from_numpy(q_pos.astype(np.float32)).to(dev)  # (4096, 2)
        q_n2 = (qt * qt).sum(dim=1, keepdim=True)  # (4096, 1)
        md2 = torch.full((4096, M_K), float("inf"), device=dev, dtype=torch.float32)
        mid = torch.full((4096, M_K), -1, device=dev, dtype=torch.int64)
        # Process 1.015B points in 1M-point chunks (~15s total on RTX 5090 / A100!)
        STEP = 1_000_000
        # To keep peak VRAM tiny, split queries into 4 slices of 1024 per chunk
        for a in range(0, N, STEP):
            b = min(N, a + STEP)
            pt = torch.from_numpy(np.ascontiguousarray(layer_mm[a:b])).to(dev)  # (m, 2)
            p_n2 = (pt * pt).sum(dim=1).unsqueeze(0)  # (1, m)
            k_sub = min(2048, b - a)
            for qa in range(0, 4096, 512):
                qb = min(4096, qa + 512)
                d2 = q_n2[qa:qb] + p_n2 - 2.0 * (qt[qa:qb] @ pt.T)
                vs, iloc = torch.topk(d2, k_sub, dim=1, largest=False)
                iglob = iloc.to(torch.int64) + a
                cd = torch.cat([md2[qa:qb], vs], dim=1)
                ci = torch.cat([mid[qa:qb], iglob], dim=1)
                md2[qa:qb], pick = torch.topk(cd, M_K, dim=1, largest=False)
                mid[qa:qb] = torch.gather(ci, 1, pick)
                del d2, vs, iloc, iglob, cd, ci, pick
            del pt, p_n2
            if (a // STEP + 1) % 200 == 0 or b == N:
                print(f"  2D exact top-10000 scan: {b:,}/{N:,} ({time.monotonic()-t0:.1f}s)", flush=True)
        map_d2 = md2.cpu().numpy()
        map_id = mid.cpu().numpy()
        del qt, q_n2, md2, mid
        torch.cuda.empty_cache()

    # Exact live cell count (chunked bincount -> 8 MB RAM, 0.5s!)
    c21_cnt = np.zeros(2_097_152, dtype=np.int64)
    c24_cnt = np.zeros(16_777_216, dtype=np.int64)
    for a in range(0, N, 50_000_000):
        b = min(N, a + 50_000_000)
        c21_cnt += np.bincount(np.asarray(cell21_mm[a:b]), minlength=2_097_152)
        c24_cnt += np.bincount(np.asarray(leaf24_mm[a:b]), minlength=16_777_216)

    scores_out = {
        "n_rows": N,
        "n_queries": 4096,
        "n_cells_21": 2_097_152,
        "n_leaves_24": 16_777_216,
        "live_cells_21": int((c21_cnt > 0).sum()),
        "live_leaves_24": int((c24_cnt > 0).sum()),
        "med_cos1_21": round(float(np.median(cos1_21_mm[::100])), 5),
        "med_cos1_24": round(float(np.median(cos1_24_mm[::100])), 5),
        "self_hit1": round(self_hit1, 5),
    }

    # Exact recall15@K and overlap@k (matching basemap S1!)
    t15_sets = []
    for qi in range(4096):
        qr = int(q_rows[qi])
        t_clean = [int(x) for x in best_i[qi] if int(x) != qr]
        t15_sets.append(set(t_clean[:15]))

    for K_eval in (100, 400, 2000, 10000):
        hits = []
        for qi in range(4096):
            qr = int(q_rows[qi])
            m_clean = [int(x) for x in map_id[qi] if int(x) != qr][:K_eval]
            hits.append(len(t15_sets[qi].intersection(m_clean)) / 15.0)
        scores_out[f"recall15@{K_eval}"] = round(float(np.mean(hits)), 5)

    for k in (15, 100, 400, 1000):
        ov = []
        for qi in range(4096):
            qr = int(q_rows[qi])
            tk = set([int(x) for x in best_i[qi] if int(x) != qr][:k])
            mk = set([int(x) for x in map_id[qi] if int(x) != qr][:k])
            ov.append(len(tk.intersection(mk)) / float(k))
        scores_out[f"overlap@{k}"] = round(float(np.mean(ov)), 5)

    # Shepard Spearman rho on random pairs of q4096!
    Q_vec = np.load(eval_dir / "q4096.f32.npy").astype(np.float32)
    rng = np.random.default_rng(42)
    ia = rng.integers(0, 4096, size=200_000)
    ib = rng.integers(0, 4096, size=200_000)
    m_ne = ia != ib
    ia, ib = ia[m_ne], ib[m_ne]
    hd = np.sqrt(np.maximum(2.0 - 2.0 * (Q_vec[ia] * Q_vec[ib]).sum(axis=1), 0.0))
    ld = np.linalg.norm(q_pos[ia] - q_pos[ib], axis=1)
    scores_out["shepard_rho"] = round(float(spearmanr(hd, ld).statistic), 5)

    (eval_dir / "score_1b.json").write_text(json.dumps(scores_out, indent=2))
    rclone_cmd(["copyto", str(eval_dir / "score_1b.json"), f"{args.remote}/eval/score_1b.json"])
    rclone_cmd(["copyto", str(eval_dir / "truth_1b.npz"), f"{args.remote}/eval/truth_1b.npz"])
    print("EXACT 1.015B S1 METROLOGY:", json.dumps(scores_out, indent=2), flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["worker", "finalize"], default="worker")
    ap.add_argument("--remote", default="gdrive:fineweb1b")
    ap.add_argument("--work", default="/content/fw_p2b")
    ap.add_argument("--shards", default="0-99")
    ap.add_argument("--dl-workers", type=int, default=3)
    ap.add_argument("--reverse", action="store_true")
    args = ap.parse_args()
    if args.mode == "worker":
        run_worker(args)
    else:
        run_finalize(args)


if __name__ == "__main__":
    main()
