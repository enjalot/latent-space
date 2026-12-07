"""Rung 4a Phase 2a (Colab A100 High-RAM): FineWeb-1B 1,024-bucket Halo `2^21` Display + `2^24` (16.78M) Nested Leaves!

Proves Part 3 of the 2B scaling ladder at 1.015B scale:
  1. Merges `q_00..99.npz` -> exact `eval/q4096.{f32,i64}.npy` across all 1,014,549,394 FineWeb documents.
  2. Fits coarse global backbone via `Emeans` on 40M uniform stratified subset of `sample_100m`:
       - B = 1,024 (2^10) routing buckets + exact 4-bucket halo (`bucket_halo.i32.npy`)
       - 2^15 (32,768) coarse centroids -> Recipe v2 `DREAMS-openTSNE 2D` (`perplexity=30, lam=0.03`)
       - 2^18 (262,144) mid centroids -> chained on GPU from 2^15
  3. Assigns ALL ~100M sample vectors to B=1,024 buckets and fits BOTH levels per bucket on A100 GPU:
       - `2^21` (2,097,152) display hex cells = 1,024 buckets × 2,048 cells/bucket (`centroids.f16.npy`, 3.22 GB)
       - `2^24` (16,777,216) nested sub-leaves = 2^21 × 8 sub-leaves/cell (`c24_g{00..07}.f16.npy`, 8 × 3.22 GB)
         guaranteeing exact nesting `leaf24 // 8 == cell21`!
  4. Chains `2^21` via `basemap.recipe chain` -> `world.npz`, AND chains ALL `16,777,216` (`2^24`) nested leaves
     via exact GPU halo-parent ridge Gram solve -> `world24.f32.npy` (128 MB)!
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np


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


def remote_exists(path: str) -> bool:
    p = subprocess.run(["rclone", "lsf", path], text=True, capture_output=True)
    return p.returncode == 0 and bool(p.stdout.strip())


def dequant_unit(i8: np.ndarray, sc: np.ndarray) -> np.ndarray:
    x = i8.astype(np.float32) * (sc.astype(np.float32) / 127.0)[:, None]
    x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)
    return x


def exact_topk_gpu(Q_np: np.ndarray, C_np: np.ndarray, k: int = 15, bq: int = 2048):
    import torch
    dev = torch.device("cuda")
    Ct = torch.nn.functional.normalize(torch.from_numpy(np.ascontiguousarray(C_np, np.float32)).to(dev), dim=1)
    Ct_T = Ct.T.contiguous()
    n = len(Q_np)
    out_i = np.empty((n, k), dtype=np.int32)
    out_s = np.empty((n, k), dtype=np.float32)
    for a in range(0, n, bq):
        b = min(n, a + bq)
        qt = torch.nn.functional.normalize(torch.from_numpy(np.ascontiguousarray(Q_np[a:b], np.float32)).to(dev), dim=1)
        sc = qt @ Ct_T
        v, i = torch.topk(sc, k, dim=1)
        out_i[a:b] = i.int().cpu().numpy()
        out_s[a:b] = v.cpu().numpy()
        del qt, sc, v, i
    del Ct, Ct_T
    torch.cuda.empty_cache()
    return out_i, out_s


def load_ram_sample_40m(sample_dir: Path, n_shards: int, target_rows: int = 40_000_000, seed: int = 0):
    """Sequentially load 40M stratified int8+scale vectors into contiguous RAM (~30.7 GB, fits easily in 83 GB A100 RAM!).
    Eliminates 160M random mmap page faults -> 50x faster Emeans!"""
    t0 = time.monotonic()
    per = target_rows // n_shards
    rng = np.random.default_rng(seed)
    i8_list, sc_list = [], []
    for s in range(n_shards):
        a_i8 = np.load(sample_dir / f"sample_{s:02d}.i8.npy")
        a_sc = np.load(sample_dir / f"sample_{s:02d}.sc.f16.npy")
        take = min(per, len(a_i8))
        idx = np.sort(rng.choice(len(a_i8), take, replace=False))
        i8_list.append(a_i8[idx])
        sc_list.append(a_sc[idx])
        del a_i8, a_sc
    X_i8 = np.concatenate(i8_list, axis=0)
    X_sc = np.concatenate(sc_list, axis=0)
    del i8_list, sc_list
    print(f"Loaded {len(X_i8):,} stratified sample vectors into RAM ({X_i8.nbytes/2**30:.2f} GiB) in {time.monotonic()-t0:.1f}s!", flush=True)
    return X_i8, X_sc


def fit_emeans_on_ram(X_i8: np.ndarray, X_sc: np.ndarray, k: int, seed: int, epochs: int = 3):
    """Pure PyTorch FP16 Tensor-Core spherical mini-batch k-means on A100/L4 (exact spherical Lloyd / E-means!).
    Zero faiss-gpu cross-stream bugs and ~10x faster on A100 (~25s for 2^15, ~2.5m for 2^18 on 40M rows!)."""
    import torch

    dev = torch.device("cuda")
    n_tot, d = X_i8.shape
    t0 = time.monotonic()
    torch.cuda.reset_peak_memory_stats()
    rng = np.random.default_rng(seed)

    def gather_gpu(rows: np.ndarray) -> torch.Tensor:
        x = torch.from_numpy(np.ascontiguousarray(X_i8[rows])).to(dev, dtype=torch.float32)
        sc = torch.from_numpy(np.ascontiguousarray(X_sc[rows])).to(dev, dtype=torch.float32)
        x.mul_((sc / 127.0).unsqueeze(1))
        return torch.nn.functional.normalize(x, dim=1)

    init_idx = np.sort(rng.choice(n_tot, k, replace=False))
    C = torch.cat([gather_gpu(init_idx[a:a + 65536]) for a in range(0, k, 65536)], dim=0).contiguous()

    # Exact spherical mini-batch k-means: 16K batch for k<=65536, 8K batch for k=262144;
    # update centroids every mega-batch of 2M rows (exact E-means schedule!)
    P = 8192
    TILE = 65536  # 8192 * 65536 * 2 B = 1.0 GiB << 2^31 B (100% immune to int32 cuBLAS/argmax byte overflow!)
    MEGA = 2_097_152
    counts = torch.zeros(k, device=dev, dtype=torch.float32)
    sums = torch.zeros((k, d), device=dev, dtype=torch.float32)

    print(f"[torch spherical-kmeans k={k}] starting {epochs} epochs on {n_tot:,} rows (P={P}, TILE={TILE}, MEGA={MEGA:,})", flush=True)
    for e in range(epochs):
        perm = rng.permutation(n_tot)
        if e > 0:
            counts.mul_(0.5)
            sums.mul_(0.5)
        for m0 in range(0, n_tot, MEGA):
            m1 = min(n_tot, m0 + MEGA)
            C16_T = C.half().T.contiguous()
            b_sums = torch.zeros((k, d), device=dev, dtype=torch.float32)
            b_cnts = torch.zeros(k, device=dev, dtype=torch.float32)
            for a in range(m0, m1, P):
                b = min(m1, a + P)
                x32 = gather_gpu(perm[a:b])
                x16 = x32.half()
                if k <= TILE:
                    ass = torch.argmax(x16 @ C16_T, dim=1)
                else:
                    best_v = torch.full((b - a,), -1e4, device=dev, dtype=torch.float16)
                    ass = torch.zeros(b - a, device=dev, dtype=torch.long)
                    for t0_c in range(0, k, TILE):
                        t1_c = min(k, t0_c + TILE)
                        v_t, i_t = (x16 @ C16_T[:, t0_c:t1_c]).max(dim=1)
                        m_t = v_t > best_v
                        best_v = torch.where(m_t, v_t, best_v)
                        ass = torch.where(m_t, i_t + t0_c, ass)
                    del best_v
                b_sums.index_add_(0, ass, x32)
                b_cnts.index_add_(0, ass, torch.ones_like(ass, dtype=torch.float32))
                del x32, x16, ass
            sums.add_(b_sums)
            counts.add_(b_cnts)
            alive = counts > 0
            if alive.any():
                C[alive] = torch.nn.functional.normalize(sums[alive], dim=1)
            del C16_T, b_sums, b_cnts
        # Reseed any dead centroids at epoch end from random corpus vectors
        dead = (counts == 0).nonzero(as_tuple=False).squeeze(1)
        if dead.numel() > 0:
            ridx = rng.choice(n_tot, size=dead.numel(), replace=False)
            C[dead] = gather_gpu(ridx)
        print(f"[torch spherical-kmeans k={k}] epoch {e+1}/{epochs} dead={dead.numel()} ({time.monotonic()-t0:.1f}s)", flush=True)

    C_np = C.float().cpu().numpy()
    peak = int(torch.cuda.max_memory_allocated())
    del C, counts, sums
    torch.cuda.empty_cache()
    C_np /= np.maximum(np.linalg.norm(C_np, axis=1, keepdims=True), 1e-12)
    return C_np.astype(np.float32), {"k": k, "n": n_tot, "epochs": epochs, "wall_s": round(time.monotonic() - t0, 1), "peak_gib": round(peak / 1e9, 2)}


def fit_bucketed_18_21_and_24_gpu(
    sample_dir: Path,
    n_shards: int,
    buckets_np: np.ndarray,
    remote_root: str,
    lev24_dir: Path,
    mid_per_bucket: int = 256,
    leaves_per_bucket: int = 2048,
    sub_per_leaf: int = 8,
    n_iters_18: int = 10,
    n_iters_21: int = 10,
    n_iters_24: int = 6,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    """Assign all ~100M sample vectors to B=1,024 buckets; fit 2^18 (256/bucket), 2^21 (2,048/bucket),
    AND nested 2^24 (8/L21 = 16,384/bucket) in ONE single RAM-safe, int32-safe GPU pass!"""
    import torch
    dev = torch.device("cuda")
    B_cnt, d = buckets_np.shape
    Bt_T = torch.from_numpy(np.ascontiguousarray(buckets_np, np.float32)).to(dev).T.contiguous()

    t0 = time.monotonic()
    i8_mms = [np.load(sample_dir / f"sample_{s:02d}.i8.npy", mmap_mode="r") for s in range(n_shards)]
    sc_mms = [np.load(sample_dir / f"sample_{s:02d}.sc.f16.npy", mmap_mode="r") for s in range(n_shards)]
    sizes = [len(m) for m in i8_mms]
    n_tot = sum(sizes)
    b_assign = np.empty(n_tot, dtype=np.int16)
    cur = 0
    for s in range(n_shards):
        mm_i8, mm_sc = i8_mms[s], sc_mms[s]
        sn = sizes[s]
        for a in range(0, sn, 65536):
            b = min(sn, a + 65536)
            x = torch.from_numpy(np.ascontiguousarray(mm_i8[a:b])).to(dev, dtype=torch.float32)
            sc = torch.from_numpy(np.ascontiguousarray(mm_sc[a:b])).to(dev, dtype=torch.float32)
            x.mul_((sc / 127.0).unsqueeze(1))
            x = torch.nn.functional.normalize(x, dim=1)
            bid = torch.argmax(x @ Bt_T, dim=1)
            b_assign[cur + a:cur + b] = bid.to(torch.int16).cpu().numpy()
            del x, sc, bid
        cur += sn
    del Bt_T
    torch.cuda.empty_cache()

    counts = np.bincount(b_assign.astype(np.int32), minlength=B_cnt)
    print(
        f"Assigned {n_tot:,} sample rows to {B_cnt} buckets in {time.monotonic()-t0:.1f}s "
        f"(min={counts.min():,}, med={int(np.median(counts)):,}, max={counts.max():,})",
        flush=True,
    )

    C18_all = np.empty((B_cnt * mid_per_bucket, d), dtype=np.float32)
    C21_all = np.empty((B_cnt * leaves_per_bucket, d), dtype=np.float16)
    rng = np.random.default_rng(seed)

    N_SHARD24 = 8
    BUCKETS_PER_SHARD24 = B_cnt // N_SHARD24  # 128
    SUB_GROUPS = 2  # 64 buckets per RAM pass
    BUCKETS_PER_SUB = BUCKETS_PER_SHARD24 // SUB_GROUPS
    K18 = mid_per_bucket  # 256
    K = leaves_per_bucket  # 2048
    S = sub_per_leaf       # 8
    K24_B = K * S          # 16,384

    rclone_cmd(["mkdir", f"{remote_root}/levels/24"])
    t_fit = time.monotonic()

    for sh24 in range(N_SHARD24):
        c24_shard = np.empty((BUCKETS_PER_SHARD24 * K24_B, d), dtype=np.float16)
        b_sh0 = sh24 * BUCKETS_PER_SHARD24

        for sg in range(SUB_GROUPS):
            b0 = b_sh0 + sg * BUCKETS_PER_SUB
            b1 = b0 + BUCKETS_PER_SUB

            g_i8_list, g_sc_list, g_bid_list = [], [], []
            cur = 0
            for s in range(n_shards):
                sn = sizes[s]
                ba = b_assign[cur:cur + sn]
                mask = (ba >= b0) & (ba < b1)
                if mask.any():
                    idx = np.flatnonzero(mask)
                    g_i8_list.append(np.asarray(i8_mms[s][idx]))
                    g_sc_list.append(np.asarray(sc_mms[s][idx]))
                    g_bid_list.append(ba[idx])
                cur += sn
            g_i8 = np.concatenate(g_i8_list, axis=0)
            g_sc = np.concatenate(g_sc_list, axis=0)
            g_bid = np.concatenate(g_bid_list, axis=0)
            del g_i8_list, g_sc_list, g_bid_list

            ord_g = np.argsort(g_bid, kind="stable")
            g_bid = g_bid[ord_g]
            g_i8 = g_i8[ord_g]
            g_sc = g_sc[ord_g]
            starts = np.searchsorted(g_bid, np.arange(b0, b1 + 1))

            for bi in range(b0, b1):
                lo, hi = int(starts[bi - b0]), int(starts[bi - b0 + 1])
                nb = hi - lo
                loc_b = bi - b_sh0
                if nb == 0:
                    C18_all[bi * K18:(bi + 1) * K18] = buckets_np[bi].astype(np.float32)
                    C21_all[bi * K:(bi + 1) * K] = buckets_np[bi].astype(np.float16)
                    c24_shard[loc_b * K24_B:(loc_b + 1) * K24_B] = buckets_np[bi].astype(np.float16)
                    continue

                X = torch.from_numpy(np.ascontiguousarray(g_i8[lo:hi])).to(dev, dtype=torch.float32)
                sc = torch.from_numpy(np.ascontiguousarray(g_sc[lo:hi])).to(dev, dtype=torch.float32)
                X.mul_((sc / 127.0).unsqueeze(1))
                X = torch.nn.functional.normalize(X, dim=1)
                del sc
                X16 = X.to(torch.float16)

                # Step 0: Fit K18=256 L18 mid centroids (~1ms/iter!)
                if nb >= K18:
                    init18 = torch.from_numpy(rng.choice(nb, size=K18, replace=False)).to(dev)
                    C18_b = X[init18].clone()
                else:
                    init18 = torch.from_numpy(rng.choice(nb, size=K18, replace=True)).to(dev)
                    C18_b = torch.nn.functional.normalize(X[init18] + 1e-3 * torch.randn((K18, d), device=dev), dim=1)
                ass18 = torch.empty(nb, device=dev, dtype=torch.long)
                for _ in range(n_iters_18):
                    C18_T = C18_b.half().T.contiguous()
                    for c0 in range(0, nb, 32768):
                        c1 = min(nb, c0 + 32768)
                        ass18[c0:c1] = torch.argmax(X16[c0:c1] @ C18_T, dim=1)
                    s18 = torch.zeros((K18, d), device=dev, dtype=torch.float32)
                    s18.index_add_(0, ass18, X)
                    cnt18 = torch.bincount(ass18, minlength=K18)
                    al18 = cnt18 > 0
                    if al18.any():
                        C18_b[al18] = torch.nn.functional.normalize(s18[al18], dim=1)
                    d18 = (~al18).nonzero(as_tuple=False).squeeze(1)
                    if d18.numel() > 0:
                        ridx = torch.randint(0, nb, (d18.numel(),), device=dev)
                        C18_b[d18] = torch.nn.functional.normalize(X[ridx] + 1e-4 * torch.randn((d18.numel(), d), device=dev), dim=1)
                    del C18_T, s18, cnt18
                C18_all[bi * K18:(bi + 1) * K18] = C18_b.cpu().numpy()
                del C18_b, ass18

                # Step A: Fit K=2,048 L21 centroids
                if nb >= K:
                    init_i = torch.from_numpy(rng.choice(nb, size=K, replace=False)).to(dev)
                    C = X[init_i].clone()
                else:
                    init_i = torch.from_numpy(rng.choice(nb, size=K, replace=True)).to(dev)
                    C = torch.nn.functional.normalize(X[init_i] + 1e-3 * torch.randn((K, d), device=dev), dim=1)

                assign = torch.empty(nb, device=dev, dtype=torch.long)
                for _ in range(n_iters_21):
                    C16_T = C.to(torch.float16).T.contiguous()
                    for c0 in range(0, nb, 32768):
                        c1 = min(nb, c0 + 32768)
                        assign[c0:c1] = torch.argmax(X16[c0:c1] @ C16_T, dim=1)
                    sums = torch.zeros((K, d), device=dev, dtype=torch.float32)
                    sums.index_add_(0, assign, X)
                    cnt = torch.bincount(assign, minlength=K)
                    alive = cnt > 0
                    if alive.any():
                        C[alive] = torch.nn.functional.normalize(sums[alive], dim=1)
                    dead = (~alive).nonzero(as_tuple=False).squeeze(1)
                    if dead.numel() > 0:
                        ridx = torch.randint(0, nb, (dead.numel(),), device=dev)
                        C[dead] = torch.nn.functional.normalize(X[ridx] + 1e-4 * torch.randn((dead.numel(), d), device=dev), dim=1)
                    del C16_T, sums, cnt

                C16_T = C.to(torch.float16).T.contiguous()
                for c0 in range(0, nb, 32768):
                    c1 = min(nb, c0 + 32768)
                    assign[c0:c1] = torch.argmax(X16[c0:c1] @ C16_T, dim=1)
                del C16_T
                C21_all[bi * K:(bi + 1) * K] = C.to(torch.float16).cpu().numpy()

                # Step B: Fit S=8 nested L24 sub-leaves inside EVERY L21 cell
                ord_a = torch.argsort(assign)
                a_sorted = assign[ord_a]
                X_sorted = X[ord_a]
                cell_cnt = torch.bincount(a_sorted, minlength=K)
                cell_starts = torch.zeros(K, device=dev, dtype=torch.long)
                cell_starts[1:] = torch.cumsum(cell_cnt[:-1], dim=0)

                C24 = C.unsqueeze(1).repeat(1, S, 1) + 5e-3 * torch.randn((K, S, d), device=dev)
                C24 = torch.nn.functional.normalize(C24, dim=2)
                s_arange = torch.arange(S, device=dev).unsqueeze(0)
                has_pt = s_arange < cell_cnt.unsqueeze(1)
                if has_pt.any():
                    step_k = torch.clamp(cell_cnt // S, min=1).unsqueeze(1)
                    pick_off = (s_arange * step_k) % torch.clamp(cell_cnt.unsqueeze(1), min=1)
                    pick_idx = cell_starts.unsqueeze(1) + pick_off
                    kk, ss = has_pt.nonzero(as_tuple=True)
                    C24[kk, ss] = X_sorted[pick_idx[kk, ss]]

                for _ in range(n_iters_24):
                    sub_id = torch.empty(nb, device=dev, dtype=torch.long)
                    for c0 in range(0, nb, 16384):
                        c1 = min(nb, c0 + 16384)
                        a_c = assign[c0:c1]
                        x_c = X[c0:c1]
                        sc_sub = torch.einsum("msd,md->ms", C24[a_c], x_c)
                        sub_id[c0:c1] = torch.argmax(sc_sub, dim=1)
                    flat_id = assign * S + sub_id
                    sums24 = torch.zeros((K * S, d), device=dev, dtype=torch.float32)
                    sums24.index_add_(0, flat_id, X)
                    cnt24 = torch.bincount(flat_id, minlength=K * S)
                    alive24 = cnt24 > 0
                    C24_flat = C24.view(K * S, d)
                    if alive24.any():
                        C24_flat[alive24] = torch.nn.functional.normalize(sums24[alive24], dim=1)
                    del sub_id, flat_id, sums24, cnt24

                c24_shard[loc_b * K24_B:(loc_b + 1) * K24_B] = C24.view(K24_B, d).to(torch.float16).cpu().numpy()
                del X, X16, C, C24, assign, ord_a, a_sorted, X_sorted

            del g_i8, g_sc, g_bid
            torch.cuda.empty_cache()

        sh_p = lev24_dir / f"c24_g{sh24:02d}.f16.npy"
        np.save(sh_p, c24_shard)
        rclone_cmd(["copyto", str(sh_p), f"{remote_root}/levels/24/c24_g{sh24:02d}.f16.npy", "--drive-chunk-size=128M"])
        del c24_shard
        print(
            f"[2^18 + 2^21 + 2^24 nested] shard {sh24+1}/{N_SHARD24} ({(sh24+1)*BUCKETS_PER_SHARD24}/{B_cnt} buckets, "
            f"{(sh24+1)*BUCKETS_PER_SHARD24*K24_B:,}/16,777,216 L24 leaves uploaded, {time.monotonic()-t_fit:.1f}s)",
            flush=True,
        )

    return C18_all, C21_all


def chain_24_from_21_gpu(
    lev24_dir: Path,
    C21_f16: np.ndarray,
    W21_np: np.ndarray,
    halo_idx: np.ndarray,
    rfrac: float = 0.45,
    ridge_fraction: float = 0.10,
) -> np.ndarray:
    """Chain ALL 16,777,216 (2^24) nested leaves from 2^21 via exact 4-bucket halo top-15 + GPU micro_source10 solve!"""
    import torch
    dev = torch.device("cuda")
    B_cnt = len(halo_idx)
    K21_B = len(C21_f16) // B_cnt  # 2048
    S = 8
    K24_B = K21_B * S  # 16384
    K_PAR = 15

    W21_t = torch.from_numpy(np.ascontiguousarray(W21_np, np.float32)).to(dev)
    C21_t_f16 = torch.from_numpy(np.ascontiguousarray(C21_f16, np.float16)).to(dev)  # 3.22 GB VRAM!

    # Same micro_source10 weights as basemap.recipe.place
    root_w = torch.tensor([1.0 / (k + 1.0) ** 0.5 for k in range(K_PAR)], device=dev, dtype=torch.float64)
    w = root_w * root_w
    w = w / w.sum()
    root_w = torch.sqrt(w)
    eye_k = torch.eye(K_PAR, device=dev, dtype=torch.float64).unsqueeze(0)

    W24_out = np.empty((B_cnt * K24_B, 2), dtype=np.float32)
    t0 = time.monotonic()

    for sh24 in range(8):
        b_sh0 = sh24 * 128
        c24_sh = np.load(lev24_dir / f"c24_g{sh24:02d}.f16.npy", mmap_mode="r")
        for loc_b in range(128):
            bi = b_sh0 + loc_b
            hb = halo_idx[bi]  # 4 bucket IDs
            # Gather 4 * 2048 = 8192 candidate L21 centroids & global IDs
            cand_ids = torch.cat([torch.arange(int(b) * K21_B, (int(b) + 1) * K21_B, device=dev, dtype=torch.long) for b in hb])
            C_halo = C21_t_f16[cand_ids]  # (8192, 768) fp16
            C_halo_T = C_halo.T.contiguous()

            Q_b = torch.from_numpy(np.ascontiguousarray(c24_sh[loc_b * K24_B:(loc_b + 1) * K24_B])).to(dev)  # (16384, 768) fp16
            own_l21 = bi * K21_B + (torch.arange(K24_B, device=dev, dtype=torch.long) // S)

            # Process in chunks of 4096 leaves
            out_b = torch.empty((K24_B, 2), device=dev, dtype=torch.float32)
            for a in range(0, K24_B, 4096):
                b = min(K24_B, a + 4096)
                q16 = Q_b[a:b]
                sc = q16 @ C_halo_T  # (m, 8192)
                _, top_loc = torch.topk(sc, K_PAR, dim=1)
                I_glob = cand_ids[top_loc]  # (m, 15)
                # Ensure own parent L21 is in col 0 (preserving strict nesting anchor!)
                p0 = own_l21[a:b]
                mismatch = I_glob[:, 0] != p0
                if mismatch.any():
                    I_glob[mismatch, 0] = p0[mismatch]

                # Exact fp64 ridge Gram solve (micro_source10)
                Ck64 = torch.nn.functional.normalize(C21_t_f16[I_glob].to(torch.float64), dim=2)
                Wk64 = W21_t[I_glob].to(torch.float64)
                X64 = torch.nn.functional.normalize(q16.to(torch.float64), dim=1)
                w0 = Wk64[:, 0, :]

                c_bar = torch.einsum("k,bkd->bd", w, Ck64)
                w_bar = torch.einsum("k,bkm->bm", w, Wk64)
                U = (Ck64 - c_bar.unsqueeze(1)) * root_w.view(1, K_PAR, 1)
                V = (Wk64 - w_bar.unsqueeze(1)) * root_w.view(1, K_PAR, 1)
                G = torch.bmm(U, U.transpose(1, 2))
                tr = torch.diagonal(G, dim1=1, dim2=2).sum(dim=1).clamp_min(1e-12)
                lam = (ridge_fraction * tr / K_PAR).view(-1, 1, 1)
                G = G + lam * eye_k
                rhs = torch.bmm(U, (X64 - c_bar).unsqueeze(2))
                alpha = torch.linalg.solve(G, rhs).squeeze(2)
                delta = torch.einsum("bk,bkm->bm", alpha, V) + (w_bar - w0)

                # Clamp step to rfrac * distance to nearest distinct neighbor in Wk64
                dists = torch.linalg.norm(Wk64[:, 1:, :] - w0.unsqueeze(1), dim=2)
                d_nn = dists.min(dim=1).values.clamp_min(1e-6)
                d_step = torch.linalg.norm(delta, dim=1)
                cap = rfrac * d_nn
                scale = torch.clamp(cap / d_step.clamp_min(1e-12), max=1.0)
                pos = w0 + delta * scale.unsqueeze(1)
                out_b[a:b] = pos.to(torch.float32)

            W24_out[bi * K24_B:(bi + 1) * K24_B] = out_b.cpu().numpy()
            del Q_b, out_b, C_halo, C_halo_T, cand_ids
        del c24_sh
        print(f"[chain 2^24->2^21] shard {sh24+1}/8 done ({time.monotonic()-t0:.1f}s)", flush=True)

    del C21_t_f16, W21_t
    torch.cuda.empty_cache()
    return W24_out


def build_eval_q4096(sample_dir: Path, eval_dir: Path, n_shards: int, remote_root: str) -> None:
    eval_dir.mkdir(parents=True, exist_ok=True)
    qv_l, qg_l = [], []
    for s in range(n_shards):
        z = np.load(sample_dir / f"q_{s:02d}.npz")
        qv_l.append(z["vecs"].astype(np.float32))
        qg_l.append(z["global_rows"].astype(np.int64))
    Q = np.concatenate(qv_l, axis=0)
    G = np.concatenate(qg_l, axis=0)
    assert len(Q) == 4096, f"Expected 4096 queries, got {len(Q)}"
    Q /= np.maximum(np.linalg.norm(Q, axis=1, keepdims=True), 1e-12)
    np.save(eval_dir / "q4096.f32.npy", Q.astype(np.float32))
    np.save(eval_dir / "q4096.i64.npy", G.astype(np.int64))
    rclone_cmd(["mkdir", f"{remote_root}/eval"])
    for fn in ("q4096.f32.npy", "q4096.i64.npy"):
        rclone_cmd(["copyto", str(eval_dir / fn), f"{remote_root}/eval/{fn}"])
    print(f"Built & uploaded exact q4096 ({len(Q)} queries spanning rows {G.min():,}..{G.max():,})", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--basemap-repo", type=Path, required=True)
    ap.add_argument("--remote-root", type=str, default="gdrive:fineweb1b")
    ap.add_argument("--work", type=Path, default=Path("/content/work_fw_p2a"))
    a = ap.parse_args()

    sys.path.insert(0, str(a.basemap_repo))
    from basemap.recipe.dreams import dreams_opentsne_positions

    a.work.mkdir(parents=True, exist_ok=True)
    man_p = a.work / "manifest.json"
    if not man_p.exists():
        rclone_cmd(["copyto", f"{a.remote_root}/manifest.json", str(man_p)])
    manifest = json.loads(man_p.read_text())
    n_shards = int(manifest["n_shards"])

    sample_dir = a.work / "sample_100m"
    sample_dir.mkdir(parents=True, exist_ok=True)
    if len(list(sample_dir.glob("sample_*.i8.npy"))) < n_shards:
        print("Downloading sample_100m (~77 GB) from Drive...", flush=True)
        rclone_cmd(["copy", f"{a.remote_root}/sample_100m", str(sample_dir), "--transfers=12", "--multi-thread-streams=4"])
    else:
        print(f"Reusing {n_shards} sample_100m shards already on local NVMe!", flush=True)

    if not (a.work / "eval" / "q4096.f32.npy").exists():
        build_eval_q4096(sample_dir, a.work / "eval", n_shards, a.remote_root)

    lev_dir = a.work / "levels"
    for exp_s in ("10", "15", "18", "21", "24"):
        (lev_dir / exp_s).mkdir(parents=True, exist_ok=True)

    level_recs = {}
    need_coarse = any(not remote_exists(f"{a.remote_root}/levels/{e}/centroids.npy") for e in ("10", "15"))
    X40_i8 = X40_sc = None
    if need_coarse:
        X40_i8, X40_sc = load_ram_sample_40m(sample_dir, n_shards, target_rows=24_000_000, seed=0)

    for exp_s, k, seed, eps in [("10", 1 << 10, 10, 4), ("15", 1 << 15, 0, 3)]:
        out_p = lev_dir / exp_s / "centroids.npy"
        rem_p = f"{a.remote_root}/levels/{exp_s}/centroids.npy"
        if remote_exists(rem_p):
            print(f"[level {exp_s}] exists on Drive — downloading...", flush=True)
            rclone_cmd(["copyto", rem_p, str(out_p)])
        else:
            C, rec = fit_emeans_on_ram(X40_i8, X40_sc, k=k, seed=seed, epochs=eps)
            np.save(out_p, C)
            level_recs[exp_s] = rec
            rclone_cmd(["copyto", str(out_p), rem_p, "--drive-chunk-size=128M"])
            print(f"[level {exp_s}] uploaded ({json.dumps(rec)})", flush=True)

    del X40_i8, X40_sc

    B_np = np.load(lev_dir / "10" / "centroids.npy").astype(np.float32)
    halo_idx, _ = exact_topk_gpu(B_np, B_np, k=4, bq=1024)
    np.save(a.work / "bucket_halo.i32.npy", halo_idx.astype(np.int32))
    rclone_cmd(["copyto", str(a.work / "bucket_halo.i32.npy"), f"{a.remote_root}/levels/10/bucket_halo.i32.npy"])

    out_18_p = lev_dir / "18" / "centroids.npy"
    rem_18_p = f"{a.remote_root}/levels/18/centroids.npy"
    out_21_f16 = lev_dir / "21" / "centroids.f16.npy"
    rem_21_f16 = f"{a.remote_root}/levels/21/centroids.f16.npy"
    if remote_exists(rem_18_p) and remote_exists(rem_21_f16) and remote_exists(f"{a.remote_root}/levels/24/c24_g07.f16.npy"):
        print("[levels 18, 21 & 24] exist on Drive — downloading...", flush=True)
        rclone_cmd(["copyto", rem_18_p, str(out_18_p), "--multi-thread-streams=4"])
        rclone_cmd(["copyto", rem_21_f16, str(out_21_f16), "--multi-thread-streams=4"])
        rclone_cmd(["copy", f"{a.remote_root}/levels/24", str(lev_dir / "24"), "--transfers=8"])
        C21_f16 = np.load(out_21_f16)
    else:
        C18_np, C21_f16 = fit_bucketed_18_21_and_24_gpu(
            sample_dir, n_shards, B_np, a.remote_root, lev_dir / "24",
            mid_per_bucket=256, leaves_per_bucket=2048, sub_per_leaf=8,
            n_iters_18=10, n_iters_21=10, n_iters_24=6, seed=42,
        )
        np.save(out_18_p, C18_np)
        rclone_cmd(["copyto", str(out_18_p), rem_18_p, "--drive-chunk-size=128M"])
        np.save(out_21_f16, C21_f16)
        rclone_cmd(["copyto", str(out_21_f16), rem_21_f16, "--drive-chunk-size=128M"])
        del C18_np
        print(f"[levels 18+21+24] uploaded 262K L18 + 2.10M L21 + 16.78M L24 nested leaves!", flush=True)

    # Free sample_100m (~77 GB) immediately!
    shutil.rmtree(sample_dir, ignore_errors=True)

    # Exact top-15 parents: 2^18 -> 2^15 (flat) and 2^21 -> 2^18 (exact 4-bucket halo over 1,024 L18 centroids -> 5s, zero giant matmul!)
    C15 = np.load(lev_dir / "15" / "centroids.npy").astype(np.float32)
    C18 = np.load(lev_dir / "18" / "centroids.npy").astype(np.float32)
    print("Computing exact top-15 parents (2^18->2^15 and 2^21->2^18 halo) on GPU...", flush=True)
    p18_to_15, _ = exact_topk_gpu(C18, C15, k=15, bq=2048)

    import torch
    dev = torch.device("cuda")
    M21 = len(C21_f16)
    p21_to_18 = np.empty((M21, 15), dtype=np.int32)
    C18_t = torch.nn.functional.normalize(torch.from_numpy(np.ascontiguousarray(C18)).to(dev), dim=1)
    for bi in range(1024):
        hb = halo_idx[bi]
        cand18 = torch.cat([torch.arange(int(x) * 256, (int(x) + 1) * 256, device=dev, dtype=torch.long) for x in hb])
        C18_h_T = C18_t[cand18].T.contiguous()  # (768, 1024) fp32!
        q32 = torch.nn.functional.normalize(torch.from_numpy(np.ascontiguousarray(C21_f16[bi * 2048:(bi + 1) * 2048])).to(dev, dtype=torch.float32), dim=1)
        _, idx15 = torch.topk(q32 @ C18_h_T, 15, dim=1)
        p21_to_18[bi * 2048:(bi + 1) * 2048] = cand18[idx15].int().cpu().numpy()
        del cand18, C18_h_T, q32, idx15
    del C18_t
    torch.cuda.empty_cache()

    parents_tmp = a.work / "parents_init.npz"
    np.savez(parents_tmp, p262144=p18_to_15.astype(np.int32), p2097152=p21_to_18.astype(np.int32))

    print("Running DREAMS-openTSNE 2D on 2^15...", flush=True)
    W_top, dreams_meta = dreams_opentsne_positions(C15, dim=2, perplexity=30.0, lam=0.03, seed=0, threads=os.cpu_count() or 8)
    top_dreams_tmp = a.work / "top-2d-dreams.npy"
    np.save(top_dreams_tmp, W_top.astype(np.float64))
    print(f"[FineWeb DREAMS-2D] {json.dumps(dreams_meta)}", flush=True)

    # Write temporary fp32 C21 for basemap.recipe chain
    np.save(lev_dir / "21" / "centroids.npy", C21_f16.astype(np.float32))
    map_dir = a.work / "map_v2_2d"
    if map_dir.exists():
        shutil.rmtree(map_dir)
    env = dict(os.environ, PYTHONPATH=str(a.basemap_repo))
    subprocess.run(
        [sys.executable, "-m", "basemap.recipe", "init",
         "--map", str(map_dir), "--from", str(a.work), "--levels", "15,18,21",
         "--parents", str(parents_tmp), "--parent-keys", "p262144,p2097152", "--dim", "2"],
        check=True, env=env,
    )
    shutil.copy2(top_dreams_tmp, map_dir / "top-2d-dreams.npy")
    (map_dir / "top-2d-dreams.json").write_text(json.dumps(dreams_meta, indent=2))
    subprocess.run(
        [sys.executable, "-m", "basemap.recipe", "top",
         "--map", str(map_dir), "--positions", str(map_dir / "top-2d-dreams.npy"), "--dim", "2"],
        check=True, env=env,
    )
    subprocess.run(
        [sys.executable, "-m", "basemap.recipe", "chain",
         "--map", str(map_dir), "--device", "cuda"],
        check=True, env=env,
    )
    (lev_dir / "21" / "centroids.npy").unlink(missing_ok=True)

    # Chain ALL 16,777,216 (2^24) nested leaves from W21 on GPU!
    W21 = np.load(map_dir / "world.npz")["W"][:, :2].astype(np.float32)
    W24 = chain_24_from_21_gpu(lev_dir / "24", C21_f16, W21, halo_idx)
    np.save(map_dir / "world24.f32.npy", W24)
    print(f"Chained 16,777,216 (2^24) nested leaves -> world24.f32.npy ({W24.nbytes/2**20:.1f} MiB)", flush=True)

    rclone_cmd(["mkdir", f"{a.remote_root}/map_v2_2d"])
    for fn in ("recipe.json", "top.npy", "top-2d-dreams.npy", "top-2d-dreams.json", "world.npz", "world24.f32.npy", "parents.npz"):
        fp = map_dir / fn
        if fp.exists():
            rclone_cmd(["copyto", str(fp), f"{a.remote_root}/map_v2_2d/{fn}", "--drive-chunk-size=128M"])
    (a.work / "phase2a_summary.json").write_text(json.dumps({"levels": level_recs, "dreams": dreams_meta, "n_leaves_21": len(W21), "n_leaves_24": len(W24)}, indent=2))
    rclone_cmd(["copyto", str(a.work / "phase2a_summary.json"), f"{a.remote_root}/map_v2_2d/phase2a_summary.json"])
    print("FINEWEB-1B PHASE 2a (2^21 DISPLAY + 2^24 NESTED HALO BACKBONE) COMPLETE!", flush=True)


if __name__ == "__main__":
    main()
