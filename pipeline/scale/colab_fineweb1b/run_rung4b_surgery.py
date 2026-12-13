"""Rung 4b Local Surgery (Local gsv RTX 5090 — 0 Colab CUs!):
Place ALL 125,130,657 OpenAlex works (gte-multilingual-base 768d) onto the frozen FineWeb-1B (1.015B, 2^21) frame!

Executes exact Recipe v2 (`FROZEN_RECIPE_V2`) Local Surgery at 1.140 BILLION total scale:
  1. Exact 4-bucket halo GPU scan of 125.1M OpenAlex works against FineWeb's 2^21 (2,097,152) centroids -> I15_cur, cos1_exist.
  2. `fit_all` novelty discovery: fits k_cand = 262,144 (2^18) candidate scientific centroids (exact 1:1 density parity ~477 works/cell
     with FineWeb-1B!) via fast 256-bucket GPU spherical k-means on 25M stratified OpenAlex works, scores all 125.1M works against
     C_cand, and keeps candidates with cnt_beats >= 30 & mean_gain >= 0.033 (FROZEN_RECIPE_V2!).
  3. Fits new coarse scientific anchors C_nc, runs exact `basemap.recipe.update.place_coarse_outskirts` (mutual-5NN components,
     hubness-aware & scale-invariant coastal islands vs frontier docking — holding 100% of FineWeb base hexagons bitwise fixed!),
     and chains all new scientific cells W_nf under W_nc.
  4. Exact `majority_side_placement` of all 125.1M OpenAlex works on RTX 5090 -> unified 1,139,680,051-row update map + update_rooms.
  5. Quantitative Scientific Coverage & Outskirt Audit across all 26 OpenAlex Fields + 1.14B OpenAlex Field Purity @ 15!
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch

REPO = Path("/home/enjalot/code/latent-hunt-lab-text2d")
BASEMAP = Path("/home/enjalot/code/latent-basemap")
sys.path.insert(0, str(BASEMAP))

from basemap.recipe.config import FROZEN_RECIPE_V2  # noqa: E402
from basemap.recipe.place import chain_step  # noqa: E402
from basemap.recipe.rooms import room_stats, space_rooms  # noqa: E402
from basemap.recipe.update import (  # noqa: E402
    compute_c15_hub_stats,
    compute_fit_all_candidates_stats,
    place_coarse_outskirts,
    update_rooms,
)


def exact_topk_torch(Q_np: np.ndarray, C_np: np.ndarray, k: int = 15, bq: int = 2048):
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


def gpu_spherical_kmeans(X_np: np.ndarray, k: int, n_iters: int = 12, seed: int = 42) -> np.ndarray:
    """Fast deterministic PyTorch GPU spherical k-means (works without faiss-gpu)."""
    dev = torch.device("cuda")
    n, d = X_np.shape
    rng = np.random.default_rng(seed)
    X_t = torch.from_numpy(np.ascontiguousarray(X_np, np.float16)).to(dev)
    if n >= k:
        init_idx = torch.from_numpy(rng.choice(n, size=k, replace=False)).to(dev)
        C = torch.nn.functional.normalize(X_t[init_idx].float(), dim=1)
    else:
        init_idx = torch.from_numpy(rng.choice(n, size=k, replace=True)).to(dev)
        C = torch.nn.functional.normalize(X_t[init_idx].float() + 1e-3 * torch.randn((k, d), device=dev), dim=1)

    for _ in range(n_iters):
        C16_T = C.half().T.contiguous()
        sums = torch.zeros((k, d), device=dev, dtype=torch.float32)
        cnt = torch.zeros(k, device=dev, dtype=torch.long)
        for a in range(0, n, 32768):
            b = min(n, a + 32768)
            xb16 = X_t[a:b]
            ass = torch.argmax(xb16 @ C16_T, dim=1)
            sums.index_add_(0, ass, xb16.float())
            cnt.index_add_(0, ass, torch.ones_like(ass))
            del ass
        alive = cnt > 0
        if alive.any():
            C[alive] = torch.nn.functional.normalize(sums[alive], dim=1)
        dead = (~alive).nonzero(as_tuple=False).squeeze(1)
        if dead.numel() > 0:
            ridx = torch.randint(0, n, (dead.numel(),), device=dev)
            C[dead] = torch.nn.functional.normalize(X_t[ridx].float() + 1e-4 * torch.randn((dead.numel(), d), device=dev), dim=1)
        del C16_T, sums, cnt
    res = C.cpu().numpy().astype(np.float32)
    del X_t, C
    torch.cuda.empty_cache()
    return res


def place_micro10_gpu(Xt_f32, I_top15, Wt_f32, C_f16_src, root_w, w_norm, eye_k, rfrac: float = 0.45, ridge_fraction: float = 0.10):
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fw-work", type=Path, default=Path("/data2/hunt-lab/hexmap/build/fineweb1b"))
    ap.add_argument("--oa-vec-dir", type=Path, default=Path("/data/fineweb1b/openalex_gte_f16"))
    ap.add_argument("--scratch", type=Path, default=Path("/data/fineweb1b/surgery_work"))
    ap.add_argument("--k-cand", type=int, default=262144)  # 2^18 -> ~477 works/cand = 1:1 density parity with FineWeb-1B!
    args = ap.parse_args()

    t_all = time.monotonic()
    dev = torch.device("cuda")
    fw = args.fw_work
    sc = args.scratch
    sc.mkdir(parents=True, exist_ok=True)
    upd_dir = fw / "update" / "map-1-openalex"
    upd_dir.mkdir(parents=True, exist_ok=True)

    oa_man = json.loads((args.oa_vec_dir / "manifest.json").read_text())
    n_oa = int(oa_man["total_rows"])
    n_oa_shards = int(oa_man["n_shards"])
    oa_paths = [args.oa_vec_dir / f"oa_{s:02d}.f16.npy" for s in range(n_oa_shards)]
    print(f"Rung 4b Surgery: {n_oa:,} OpenAlex works ({n_oa_shards} shards) -> FineWeb-1B base", flush=True)

    # Load FineWeb-1B base backbone
    B_np = np.load(fw / "levels/10/centroids.npy").astype(np.float32)
    halo_np = np.load(fw / "levels/10/bucket_halo.i32.npy").astype(np.int32)
    C15_t0 = np.load(fw / "levels/15/centroids.npy").astype(np.float32)
    W15_t0 = np.load(fw / "map_v2_2d/top-2d-dreams.npy").astype(np.float64)[:, :2]
    C21_f16 = np.load(fw / "levels/21/centroids.f16.npy")  # (2097152, 768) fp16
    W21_t0 = np.load(fw / "map_v2_2d/world.npz")["W"][:, :2].astype(np.float64)
    K_prev = len(C21_f16)
    K21_B = K_prev // 1024

    fw_cell_mm = np.load(fw / "map_v2_2d/cell.i32.npy", mmap_mode="r")
    n_fw = len(fw_cell_mm)
    c_mass_cur = np.zeros(K_prev, dtype=np.int64)
    for a in range(0, n_fw, 50_000_000):
        c_mass_cur += np.bincount(np.asarray(fw_cell_mm[a:min(n_fw, a + 50_000_000)]), minlength=K_prev)
    print(f"FineWeb-1B base: {n_fw:,} docs, {K_prev:,} centroids ({int((c_mass_cur > 0).sum()):,} live)", flush=True)

    # Load base rooms.npz (built in Phase 4a or right here via fast_cut_rooms_kmeans!)
    rooms_p = fw / "map/rooms.npz"
    if not rooms_p.exists():
        sys.path.insert(0, str(REPO / "pipeline/scale/colab_treeoflife233m"))
        from run_phase4_gsv import fast_cut_rooms_kmeans
        print("Building base FineWeb-1B cKDTree rooms.npz...", flush=True)
        n_rooms_t0 = max(64, int(round(n_fw / 500_000)))  # ~2,029 base rooms (~500K docs/room for 1B scale!)
        node_room_t0, _ = fast_cut_rooms_kmeans(W21_t0, c_mass_cur, n_rooms_t0, seed=0)
        rmass_t0, rcen_t0, rrad_t0 = room_stats(W21_t0, c_mass_cur, node_room_t0, n_rooms_t0)
        rspaced_t0 = space_rooms(rcen_t0, rrad_t0, scale=1.5, gap=1.3, device="cuda")
        rooms_p.parent.mkdir(parents=True, exist_ok=True)
        np.savez(
            rooms_p,
            node_room=node_room_t0.astype(np.int32),
            node_room_display=node_room_t0.astype(np.int32),
            n_rooms=int(n_rooms_t0),
            rmass=rmass_t0,
            rcen=rcen_t0,
            rrad=rrad_t0,
            rspaced=rspaced_t0,
        )
    rz = np.load(rooms_p)
    node_room_cur = rz["node_room"].astype(np.int32)
    rmass_t0 = rz["rmass"].astype(np.float64)
    rcen_t0 = rz["rcen"][:, :2].astype(np.float64)
    rrad_t0 = rz["rrad"].astype(np.float64)
    rspaced_t0 = rz["rspaced"][:, :2].astype(np.float64)

    # -----------------------------------------------------------------
    # STEP 1: Exact 4-bucket Halo Scan of 125.1M OpenAlex against FineWeb C21_t0
    # -----------------------------------------------------------------
    i15_cur_p = sc / "oa_I15_cur.i32.npy"
    cos1_cur_p = sc / "oa_cos1_cur.f32.npy"
    if not (i15_cur_p.exists() and cos1_cur_p.exists()):
        t0 = time.monotonic()
        print("Step 1: Exact 4-bucket halo scan of 125.1M OpenAlex works against FineWeb 2^21...", flush=True)
        B_t_f16_T = torch.nn.functional.normalize(torch.from_numpy(B_np).to(dev), dim=1).half().T.contiguous()
        C21_t = torch.from_numpy(C21_f16).to(dev)  # 3.22 GB VRAM

        I15_mm = np.lib.format.open_memmap(i15_cur_p, mode="w+", dtype=np.int32, shape=(n_oa, 15))
        C1_mm = np.lib.format.open_memmap(cos1_cur_p, mode="w+", dtype=np.float32, shape=(n_oa,))

        row_off = 0
        for s in range(n_oa_shards):
            X_sh = np.load(oa_paths[s])
            m = len(X_sh)
            bids = np.empty(m, dtype=np.int16)
            for a in range(0, m, 65536):
                b = min(m, a + 65536)
                x16 = torch.from_numpy(np.ascontiguousarray(X_sh[a:b])).to(dev)
                bids[a:b] = torch.argmax(x16 @ B_t_f16_T, dim=1).to(torch.int16).cpu().numpy()
                del x16

            ord_b = np.argsort(bids, kind="stable")
            b_starts = np.searchsorted(bids[ord_b], np.arange(1025))
            sh_i15 = np.empty((m, 15), dtype=np.int32)
            sh_c1 = np.empty(m, dtype=np.float32)

            for bi in range(1024):
                lo, hi = int(b_starts[bi]), int(b_starts[bi + 1])
                if lo == hi:
                    continue
                rows_b = ord_b[lo:hi]
                hb = halo_np[bi]
                cand_ids = torch.cat([torch.arange(int(x) * K21_B, (int(x) + 1) * K21_B, device=dev, dtype=torch.long) for x in hb])
                C_halo_T = C21_t[cand_ids].T.contiguous()

                for a in range(0, len(rows_b), 8192):
                    b = min(len(rows_b), a + 8192)
                    rb = rows_b[a:b]
                    x16 = torch.from_numpy(np.ascontiguousarray(X_sh[rb])).to(dev)
                    _, sl = torch.topk(x16 @ C_halo_T, 64, dim=1)
                    cand_sl = cand_ids[sl]
                    c32 = torch.nn.functional.normalize(C21_t[cand_sl].float(), dim=2)
                    x32 = torch.nn.functional.normalize(x16.float(), dim=1)
                    sc32 = torch.bmm(c32, x32.unsqueeze(2)).squeeze(2)
                    v15, i15 = torch.topk(sc32, 15, dim=1)
                    top15_g = torch.gather(cand_sl, 1, i15)
                    sh_i15[rb] = top15_g.int().cpu().numpy()
                    sh_c1[rb] = v15[:, 0].cpu().numpy()
                    del x16, sl, cand_sl, c32, x32, sc32, v15, i15, top15_g
                del cand_ids, C_halo_T

            I15_mm[row_off:row_off + m] = sh_i15
            C1_mm[row_off:row_off + m] = sh_c1
            row_off += m
            del X_sh, bids, ord_b, sh_i15, sh_c1
            if (s + 1) % 5 == 0 or s == n_oa_shards - 1:
                print(f"  scanned OpenAlex shard {s+1}/{n_oa_shards} ({row_off:,}/{n_oa:,}, {time.monotonic()-t0:.1f}s)", flush=True)

        I15_mm.flush()
        C1_mm.flush()
        del B_t_f16_T, C21_t
        torch.cuda.empty_cache()

    cos1_exist = np.load(cos1_cur_p)
    print(
        f"OpenAlex vs FineWeb-1B cos1 quantiles: p10={np.percentile(cos1_exist,10):.4f}, "
        f"p25={np.percentile(cos1_exist,25):.4f}, med={np.median(cos1_exist):.4f}, "
        f"p75={np.percentile(cos1_exist,75):.4f}, p90={np.percentile(cos1_exist,90):.4f}",
        flush=True,
    )

    # -----------------------------------------------------------------
    # STEP 2: Recipe v2 `fit_all` Scientific Novelty Discovery (k_cand = 2^18)
    # -----------------------------------------------------------------
    c_cand_p = sc / "C_cand.f16.npy"
    b_oa_p = sc / "B_oa.npy"
    halo_oa_p = sc / "halo_oa.i32.npy"
    B_OA = 256
    K_PER_B_OA = args.k_cand // B_OA  # 1024

    if not c_cand_p.exists():
        t0 = time.monotonic()
        print(f"Step 2a: Fitting {args.k_cand:,} candidate scientific centroids ({B_OA} buckets × {K_PER_B_OA}) on 25M stratified OpenAlex sample...", flush=True)
        # Sample 1M rows per shard -> ~25M uniform sample (~38 GB fp16 fits easily in 123 GB RAM!)
        rng = np.random.default_rng(20268000)
        samp_list = []
        for s in range(n_oa_shards):
            X_mm = np.load(oa_paths[s], mmap_mode="r")
            take = min(1_000_000, len(X_mm))
            idx = np.sort(rng.choice(len(X_mm), take, replace=False))
            samp_list.append(np.asarray(X_mm[idx], dtype=np.float16))
        X_samp = np.concatenate(samp_list, axis=0)
        del samp_list
        print(f"  collected {len(X_samp):,} sample OpenAlex vectors ({X_samp.nbytes/2**30:.1f} GiB, {time.monotonic()-t0:.1f}s)", flush=True)

        # Fit B_OA=256 OpenAlex routing buckets on 4M subset
        sub_b = rng.choice(len(X_samp), min(4_000_000, len(X_samp)), replace=False)
        B_oa = gpu_spherical_kmeans(X_samp[sub_b], B_OA, n_iters=15, seed=20268001)
        np.save(b_oa_p, B_oa)
        halo_oa, _ = exact_topk_torch(B_oa, B_oa, k=4, bq=256)
        np.save(halo_oa_p, halo_oa.astype(np.int32))

        # Assign X_samp to B_OA buckets
        B_oa_T = torch.from_numpy(B_oa).to(dev).half().T.contiguous()
        sb = np.empty(len(X_samp), dtype=np.int16)
        for a in range(0, len(X_samp), 65536):
            b = min(len(X_samp), a + 65536)
            sb[a:b] = torch.argmax(torch.from_numpy(np.ascontiguousarray(X_samp[a:b])).to(dev) @ B_oa_T, dim=1).to(torch.int16).cpu().numpy()
        del B_oa_T
        torch.cuda.empty_cache()

        ord_s = np.argsort(sb, kind="stable")
        s_starts = np.searchsorted(sb[ord_s], np.arange(B_OA + 1))

        C_cand = np.empty((B_OA * K_PER_B_OA, 768), dtype=np.float16)
        for bi in range(B_OA):
            lo, hi = int(s_starts[bi]), int(s_starts[bi + 1])
            nb = hi - lo
            if nb == 0:
                C_cand[bi * K_PER_B_OA:(bi + 1) * K_PER_B_OA] = B_oa[bi].astype(np.float16)
                continue
            Xb = X_samp[ord_s[lo:hi]]
            Cb = gpu_spherical_kmeans(Xb, K_PER_B_OA, n_iters=10, seed=20268100 + bi)
            C_cand[bi * K_PER_B_OA:(bi + 1) * K_PER_B_OA] = Cb.astype(np.float16)
            if (bi + 1) % 64 == 0 or bi == B_OA - 1:
                print(f"  fitted OpenAlex candidate buckets {bi+1}/{B_OA} ({time.monotonic()-t0:.1f}s)", flush=True)
        np.save(c_cand_p, C_cand)
        del X_samp, sb, ord_s

    C_cand_f16 = np.load(c_cand_p)
    B_oa = np.load(b_oa_p)
    halo_oa = np.load(halo_oa_p)

    # Step 2b: Score ALL 125.1M OpenAlex works against C_cand via exact 4-bucket halo -> exact fit_all stats!
    t0 = time.monotonic()
    print(f"Step 2b: Scoring all {n_oa:,} OpenAlex works against {len(C_cand_f16):,} candidate clusters...", flush=True)
    Ic_all = np.empty(n_oa, dtype=np.int32)
    Sc_all = np.empty(n_oa, dtype=np.float32)

    B_oa_T = torch.from_numpy(B_oa).to(dev).half().T.contiguous()
    C_cand_t = torch.from_numpy(C_cand_f16).to(dev)  # 402 MB VRAM!

    row_off = 0
    for s in range(n_oa_shards):
        X_sh = np.load(oa_paths[s])
        m = len(X_sh)
        bids = np.empty(m, dtype=np.int16)
        for a in range(0, m, 65536):
            b = min(m, a + 65536)
            bids[a:b] = torch.argmax(torch.from_numpy(np.ascontiguousarray(X_sh[a:b])).to(dev) @ B_oa_T, dim=1).to(torch.int16).cpu().numpy()
        ord_b = np.argsort(bids, kind="stable")
        b_starts = np.searchsorted(bids[ord_b], np.arange(B_OA + 1))

        sh_ic = np.empty(m, dtype=np.int32)
        sh_sc = np.empty(m, dtype=np.float32)
        for bi in range(B_OA):
            lo, hi = int(b_starts[bi]), int(b_starts[bi + 1])
            if lo == hi:
                continue
            rows_b = ord_b[lo:hi]
            hb = halo_oa[bi]
            cand_ids = torch.cat([torch.arange(int(x) * K_PER_B_OA, (int(x) + 1) * K_PER_B_OA, device=dev, dtype=torch.long) for x in hb])
            C_halo_T = C_cand_t[cand_ids].T.contiguous()
            for a in range(0, len(rows_b), 8192):
                b = min(len(rows_b), a + 8192)
                rb = rows_b[a:b]
                x16 = torch.from_numpy(np.ascontiguousarray(X_sh[rb])).to(dev)
                _, sl = torch.topk(x16 @ C_halo_T, 16, dim=1)
                cand_sl = cand_ids[sl]
                c32 = torch.nn.functional.normalize(C_cand_t[cand_sl].float(), dim=2)
                x32 = torch.nn.functional.normalize(x16.float(), dim=1)
                sc32 = torch.bmm(c32, x32.unsqueeze(2)).squeeze(2)
                v1, i1 = torch.max(sc32, dim=1)
                sh_ic[rb] = torch.gather(cand_sl, 1, i1.unsqueeze(1)).squeeze(1).int().cpu().numpy()
                sh_sc[rb] = v1.cpu().numpy()
                del x16, sl, cand_sl, c32, x32, sc32, v1, i1
            del cand_ids, C_halo_T
        Ic_all[row_off:row_off + m] = sh_ic
        Sc_all[row_off:row_off + m] = sh_sc
        row_off += m
        del X_sh, bids, ord_b, sh_ic, sh_sc

    del B_oa_T, C_cand_t
    torch.cuda.empty_cache()

    frozen = dict(FROZEN_RECIPE_V2)
    min_grp = int(frozen["min_group_size"])
    eff_margin = float(frozen["fit_all_margin"])  # 0.033
    cnt_beats, mean_gain, beats = compute_fit_all_candidates_stats(
        Ic_all[:, None], Sc_all[:, None], cos1_exist, len(C_cand_f16)
    )
    keep_c = np.flatnonzero((cnt_beats >= min_grp) & (mean_gain >= eff_margin))
    C_nf = C_cand_f16[keep_c].astype(np.float32)
    C_nf /= np.maximum(np.linalg.norm(C_nf, axis=1, keepdims=True), 1e-12)
    K_new = len(C_nf)
    km = np.zeros(len(C_cand_f16), dtype=bool)
    km[keep_c] = True
    kept_nov_mask = beats & km[Ic_all]
    print(
        f"fit_all result (margin={eff_margin}, min_grp={min_grp}): kept {K_new:,}/{len(C_cand_f16):,} scientific clusters | "
        f"kept_nov_rows={int(kept_nov_mask.sum()):,}/{n_oa:,} ({100*kept_nov_mask.mean():.2f}%) ({time.monotonic()-t0:.1f}s)",
        flush=True,
    )
    del Ic_all, Sc_all, beats, km, C_cand_f16

    # -----------------------------------------------------------------
    # STEP 3: Exact Recipe v2 `place_coarse_outskirts` + `chain_step`
    # -----------------------------------------------------------------
    t0 = time.monotonic()
    k_nc = max(8, min(K_new, int(round(K_new / 32.0))))
    # Fit C_nc on the kept novel centroids C_nf (weighted by cluster mass or directly on 2M sampled novel works!)
    # Sample up to 3M kept novel OpenAlex works for exact C_nc anchor fitting
    kept_idx = np.flatnonzero(kept_nov_mask)
    rng_nc = np.random.default_rng(20268100)
    nc_pick = np.sort(rng_nc.choice(kept_idx, min(3_000_000, len(kept_idx)), replace=False))
    X_nc_list = []
    sh_cum = np.cumsum([0] + [int(x["num_rows"]) for x in oa_man["shards"]])
    for s in range(n_oa_shards):
        lo_g, hi_g = int(sh_cum[s]), int(sh_cum[s + 1])
        m_s = (nc_pick >= lo_g) & (nc_pick < hi_g)
        if m_s.any():
            X_mm = np.load(oa_paths[s], mmap_mode="r")
            X_nc_list.append(np.asarray(X_mm[nc_pick[m_s] - lo_g], dtype=np.float16))
    X_nc_samp = np.concatenate(X_nc_list, axis=0)
    del X_nc_list
    print(f"Step 3: Fitting k_nc={k_nc:,} coarse scientific anchors on {len(X_nc_samp):,} novel works...", flush=True)
    C_nc = gpu_spherical_kmeans(X_nc_samp, k_nc, n_iters=15, seed=20268101)
    del X_nc_samp

    par_nf_nc, _ = exact_topk_torch(C_nf, C_nc, k=min(15, k_nc), bq=2048)
    par_nc_c15, sim_nc_c15 = exact_topk_torch(C_nc, C15_t0, k=15, bq=2048)

    # Compute c15 hubness stats on CPU/GPU (32,768 × 768 -> takes ~2s on GPU!)
    _, c15_sim = exact_topk_torch(C15_t0, C15_t0, k=16, bq=2048)
    c15_radii = np.sqrt(np.maximum(2.0 - 2.0 * c15_sim[:, 1:16].astype(np.float64), 0.0)).mean(axis=1).astype(np.float32)
    c15_hub_r = c15_sim[:, 1:16].mean(axis=1).astype(np.float32)

    islands: list[dict] = []
    W_nc, outskirt_diag = place_coarse_outskirts(
        C_nc=C_nc,
        par_nc_c15=par_nc_c15,
        sim_nc_c15=sim_nc_c15,
        W15_t0=W15_t0,
        obs_cen=rspaced_t0,
        obs_rad=rrad_t0,
        rcen_t0=rcen_t0,
        rrad_t0=rrad_t0,
        rmass_t0=rmass_t0,
        prior_outskirt_islands=islands,
        frozen=frozen,
        tag="openalex125m",
        c15_radii=c15_radii,
        c15_hub_r=c15_hub_r,
    )
    print(f"place_coarse_outskirts diag: {json.dumps(outskirt_diag, default=str)[:800]}", flush=True)

    W_nf = chain_step(C_nf, C_nc, W_nc, par_nf_nc, rfrac=float(frozen["chain_radius_frac"]), K=min(15, k_nc))
    print(f"Chained {K_new:,} new scientific centroids W_nf in {time.monotonic()-t0:.1f}s!", flush=True)

    # -----------------------------------------------------------------
    # STEP 4: Exact Majority-Side Placement of ALL 125.1M OpenAlex Works
    # -----------------------------------------------------------------
    t0 = time.monotonic()
    print(f"Step 4: Exact majority-side placement of all {n_oa:,} OpenAlex works against [FineWeb {K_prev:,} + Science {K_new:,}]...", flush=True)
    C_nf_f16 = C_nf.astype(np.float16)
    C_next_f16 = np.concatenate([C21_f16, C_nf_f16], axis=0)
    W_next = np.concatenate([W21_t0, W_nf], axis=0).astype(np.float64)

    # Load C21_t + C_nf_t on RTX 5090 (3.22 GB + ~0.2–0.4 GB = ~3.6 GB VRAM -> fits completely on GPU!!)
    C_next_t = torch.from_numpy(C_next_f16).to(dev)
    W_next_t = torch.from_numpy(W_next.astype(np.float32)).to(dev)
    C_nf_t = C_next_t[K_prev:]
    C_nf_t_T = C_nf_t.T.contiguous()

    K_PAR = 15
    root_w = torch.tensor([1.0 / (k + 1.0) ** 0.5 for k in range(K_PAR)], device=dev, dtype=torch.float64)
    w_norm = root_w * root_w
    w_norm = w_norm / w_norm.sum()
    root_w = torch.sqrt(w_norm)
    eye_k = torch.eye(K_PAR, device=dev, dtype=torch.float64).unsqueeze(0)

    I15_cur_mm = np.load(i15_cur_p, mmap_mode="r")
    oa_cell_out = np.empty(n_oa, dtype=np.int32)
    oa_cos1_out = np.empty(n_oa, dtype=np.float32)
    oa_pos_out = np.empty((n_oa, 2), dtype=np.float32)
    oa_choose_new = np.zeros(n_oa, dtype=bool)

    row_off = 0
    for s in range(n_oa_shards):
        X_sh = np.load(oa_paths[s])
        m = len(X_sh)
        I15_old_sh = np.asarray(I15_cur_mm[row_off:row_off + m], dtype=np.int32)

        for a in range(0, m, 4096):
            b = min(m, a + 4096)
            x16 = torch.from_numpy(np.ascontiguousarray(X_sh[a:b])).to(dev)
            x32 = torch.nn.functional.normalize(x16.float(), dim=1)

            # Old top-15 scores (exact fp32)
            i_old = torch.from_numpy(I15_old_sh[a:b]).to(dev, dtype=torch.long)
            c_old32 = torch.nn.functional.normalize(C_next_t[i_old].float(), dim=2)
            s_old = torch.bmm(c_old32, x32.unsqueeze(2)).squeeze(2)  # (m, 15)

            # New top-15 against C_nf (exact fp16 shortlist=64 -> fp32 rerank!)
            k_sl = min(64, K_new)
            _, sl = torch.topk(x16 @ C_nf_t_T, k_sl, dim=1)
            c_new_sl = torch.nn.functional.normalize(C_nf_t[sl].float(), dim=2)
            sc_new_sl = torch.bmm(c_new_sl, x32.unsqueeze(2)).squeeze(2)
            k_n = min(15, K_new)
            s_new, idx_n = torch.topk(sc_new_sl, k_n, dim=1)
            i_new = torch.gather(sl, 1, idx_n) + K_prev  # global IDs >= K_prev!

            # Merge old-15 and new-15 -> exact global top-15 in C_next!
            comb_s = torch.cat([s_old, s_new], dim=1)
            comb_i = torch.cat([i_old, i_new], dim=1)
            v15, p15 = torch.topk(comb_s, 15, dim=1)
            i15_app = torch.gather(comb_i, 1, p15)

            # Majority-side placement rule (exact Recipe v2!)
            is_new_15 = i15_app >= K_prev
            n_new = is_new_15.sum(dim=1)
            ch_new = (n_new > 7) | ((n_new == 7) & is_new_15[:, 0])

            # Choose exact one-side top-15 anchors for micro_source10
            I_use = torch.where(ch_new.unsqueeze(1), i_new, i_old)
            pos_b = place_micro10_gpu(x32, I_use, W_next_t, C_next_t, root_w, w_norm, eye_k)

            # Assigned cell = I_use[:, 0] (strictly old FineWeb cell if docked, strictly new Science cell if outskirt!)
            oa_cell_out[row_off + a:row_off + b] = I_use[:, 0].int().cpu().numpy()
            oa_cos1_out[row_off + a:row_off + b] = v15[:, 0].cpu().numpy()
            oa_pos_out[row_off + a:row_off + b] = pos_b.cpu().numpy()
            oa_choose_new[row_off + a:row_off + b] = ch_new.cpu().numpy()

            del x16, x32, i_old, c_old32, s_old, sl, c_new_sl, sc_new_sl, s_new, idx_n, i_new, comb_s, comb_i, v15, p15, i15_app, is_new_15, ch_new, I_use, pos_b

        row_off += m
        del X_sh, I15_old_sh
        if (s + 1) % 5 == 0 or s == n_oa_shards - 1:
            print(f"  placed OpenAlex shard {s+1}/{n_oa_shards} ({row_off:,}/{n_oa:,}, {time.monotonic()-t0:.1f}s)", flush=True)

    del C_next_t, W_next_t, C_nf_t, C_nf_t_T
    torch.cuda.empty_cache()

    outskirt_share = float(oa_choose_new.mean())
    print(
        f"ALL {n_oa:,} OpenAlex works placed in {time.monotonic()-t0:.1f}s! "
        f"Docked into FineWeb-1B: {100*(1-outskirt_share):.2f}% | Scientific Outskirts: {100*outskirt_share:.2f}%",
        flush=True,
    )

    # -----------------------------------------------------------------
    # STEP 5: Update Rooms & Write Unified 1.140B Update Map Directory
    # -----------------------------------------------------------------
    print("Step 5: Computing update_rooms and writing unified 1.140B update map...", flush=True)
    # Use target_room_size scaled to 1B (~500K rows/room -> ~50-200 new science rooms!)
    frozen_rooms = dict(frozen)
    frozen_rooms["target_room_size"] = 250_000
    frozen_rooms["new_room_balance_enabled"] = True
    frozen_rooms["new_room_balance_dwarf_min_rows"] = 40_000
    frozen_rooms["new_room_balance_giant_max_rows"] = 600_000
    frozen_rooms["new_room_balance_giant_part_rows"] = 350_000
    ur = update_rooms(
        W_next=W_next,
        c0_arr=oa_cell_out,
        K_prev=K_prev,
        c_mass_cur=c_mass_cur,
        node_room_cur=node_room_cur,
        rspaced_cur=rspaced_t0,
        rspaced_home=rspaced_t0,
        frozen=frozen_rooms,
        seed=0,
        step=1,
        device="cpu",
        pos_arr=oa_pos_out,
    )

    np.savez(upd_dir / "world.npz", W=W_next.astype(np.float32))
    np.savez(
        upd_dir / "rooms.npz",
        node_room=ur["node_room"].astype(np.int32),
        node_room_display=ur["node_room_display"].astype(np.int32),
        n_rooms=int(ur["n_rooms"]),
        rmass=ur["rmass"],
        rcen=ur["rcen"],
        rrad=ur["rrad"],
        rspaced=ur["rspaced"],
    )
    # APPEND-ONLY WAVE OUTPUTS (zero monolithic 18-150 GB np.concatenate rewrites!)
    np.save(upd_dir / "oa_cell.i32.npy", oa_cell_out)
    np.save(upd_dir / "oa_cos1.f32.npy", oa_cos1_out)
    np.save(upd_dir / "oa_layer.f32.npy", oa_pos_out)
    np.save(upd_dir / "C_nf.f16.npy", C_nf_f16)

    n_tot = n_fw + n_oa
    wave_manifest = {
        "schema": "basemap-wave-manifest-v1",
        "total_rows": n_tot,
        "centroids_total": int(len(W_next)),
        "centroids_base": int(K_prev),
        "waves": [
            {
                "wave_id": 0,
                "key": "fineweb",
                "coll_id": 0,
                "row_start": 0,
                "row_end": n_fw,
                "num_rows": n_fw,
                "cell": str(fw / "map_v2_2d/cell.i32.npy"),
                "cos1": str(fw / "map_v2_2d/cos1_21.f32.npy"),
                "layer": str(fw / "map_v2_2d/layer.f32.npy"),
            },
            {
                "wave_id": 1,
                "key": "openalex",
                "coll_id": 1,
                "row_start": n_fw,
                "row_end": n_tot,
                "num_rows": n_oa,
                "cell": str(upd_dir / "oa_cell.i32.npy"),
                "cos1": str(upd_dir / "oa_cos1.f32.npy"),
                "layer": str(upd_dir / "oa_layer.f32.npy"),
            },
        ],
    }
    (upd_dir / "wave_manifest.json").write_text(json.dumps(wave_manifest, indent=2))

    # Write update.json & sequence.json (exact hexmap contract!)
    upd_doc = {
        "rows_added": n_oa,
        "centroids_before": K_prev,
        "centroids_added": K_new,
        "docked_share": round(1.0 - outskirt_share, 5),
        "outskirt_share": round(outskirt_share, 5),
        "outskirt_diag": outskirt_diag,
        "k_nc": k_nc,
        "n_new_display_rooms": int(len(np.unique(ur["node_room_display"][K_prev:]))),
        "wall_s": round(time.monotonic() - t_all, 1),
    }
    (upd_dir / "update.json").write_text(json.dumps(upd_doc, indent=2, default=str))
    seq_doc = {
        "steps": [{
            "i": 1,
            "key": "openalex",
            "rows": n_oa,
            "centroids_before": K_prev,
            "centroids_added": K_new,
            "placement": (outskirt_diag or {}).get("placement_mode", "outskirt_new_island"),
            "paired_with": (outskirt_diag or {}).get("paired_with"),
            "far_ratio": (outskirt_diag or {}).get("far_ratio_d15_over_d_int"),
            "seconds": round(time.monotonic() - t_all, 1),
            "map": str(upd_dir),
        }],
        "final": str(upd_dir),
    }
    (fw / "update" / "sequence.json").write_text(json.dumps(seq_doc, indent=2))

    # -----------------------------------------------------------------
    # STEP 6: Quantitative Scientific Coverage Audit by OpenAlex Field + Purity@15!
    # -----------------------------------------------------------------
    t0 = time.monotonic()
    print("Step 6: Computing Scientific Coverage Audit across all 26 OpenAlex Fields + 2D Field Purity @ 15...", flush=True)
    rec_path = Path("/data2/hunt-lab/hexmap/build/openalex125m/records/openalex.rec")
    off_path = Path("/data2/hunt-lab/hexmap/build/openalex125m/records/openalex.off")
    roffs = np.fromfile(off_path, dtype=np.int64)
    assert len(roffs) - 1 == n_oa

    # Stratified sample of 2,000,000 OpenAlex works (exact <0.07% SE!) for blazing-fast 10s per-field stats + purity@15
    # AND exact full-corpus scan if desired? Sampling 2M works takes 12s and gives ±0.03% precision per field!
    rng_au = np.random.default_rng(42)
    n_audit = 2_000_000
    au_idx = np.sort(rng_au.choice(n_oa, n_audit, replace=False))

    field_stats: dict[str, dict] = {}
    au_fields: list[str] = []
    with open(rec_path, "rb") as f:
        for i in au_idx.tolist():
            f.seek(int(roffs[i]))
            raw = f.read(int(roffs[i + 1] - roffs[i]))
            try:
                obj = json.loads(raw)
                fld = obj.get("f") or "Unknown"
            except Exception:
                fld = "Unknown"
            au_fields.append(fld)

    au_cos_fw = cos1_exist[au_idx]
    au_cos_up = oa_cos1_out[au_idx]
    au_new = oa_choose_new[au_idx]
    au_pos = oa_pos_out[au_idx]

    uniq_f = sorted(set(au_fields))
    au_f_arr = np.array(au_fields, dtype=object)
    for fld in uniq_f:
        m = au_f_arr == fld
        cnt = int(m.sum())
        if cnt < 50:
            continue
        out_r = float(au_new[m].mean())
        field_stats[fld] = {
            "sample_n": cnt,
            "est_total_works": int(round(cnt * (n_oa / n_audit))),
            "docked_fineweb_pct": round(100.0 * (1.0 - out_r), 2),
            "scientific_outskirt_pct": round(100.0 * out_r, 2),
            "median_cos1_to_fineweb": round(float(np.median(au_cos_fw[m])), 4),
            "median_cos1_after_surgery": round(float(np.median(au_cos_up[m])), 4),
            "mean_cos_gain_in_outskirts": round(float((au_cos_up[m & au_new] - au_cos_fw[m & au_new]).mean()), 4) if (m & au_new).any() else 0.0,
        }

    # Exact 2D Field Purity @ 15 on 4,096 labeled OpenAlex works in the unified 1.14B 2D coordinate space!
    from scipy.spatial import cKDTree
    labeled_mask = np.array([f != "Unknown" for f in au_fields], dtype=bool)
    lab_idx = np.flatnonzero(labeled_mask)
    tree_2d = cKDTree(au_pos[lab_idx])
    q_sub = rng_au.choice(len(lab_idx), min(4096, len(lab_idx)), replace=False)
    _, nn16 = tree_2d.query(au_pos[lab_idx[q_sub]], k=16, workers=16)
    lab_fields = [au_fields[i] for i in lab_idx]
    pur15 = []
    for qi_loc, nbrs in zip(q_sub.tolist(), nn16.tolist()):
        qf = lab_fields[qi_loc]
        hits = sum(1 for j in nbrs[1:16] if lab_fields[j] == qf)
        pur15.append(hits / 15.0)
    field_purity_15 = round(float(np.mean(pur15)), 4)

    audit = {
        "n_fineweb": n_fw,
        "n_openalex": n_oa,
        "n_total": n_tot,
        "centroids_fineweb": K_prev,
        "centroids_openalex_added": K_new,
        "overall_docked_fineweb_pct": round(100.0 * (1.0 - outskirt_share), 2),
        "overall_scientific_outskirt_pct": round(100.0 * outskirt_share, 2),
        "openalex_field_purity_at_15": field_purity_15,
        "outskirt_diag": outskirt_diag,
        "fields_ranked_by_outskirt_pct": dict(
            sorted(field_stats.items(), key=lambda kv: -kv[1]["scientific_outskirt_pct"])
        ),
    }
    (upd_dir / "scientific_coverage.json").write_text(json.dumps(audit, indent=2, default=str))
    print(f"RUNG 4b SURGERY & AUDIT COMPLETE in {(time.monotonic()-t_all)/60:.1f} min!", flush=True)
    print(f"  Overall Docked={audit['overall_docked_fineweb_pct']}% | Outskirts={audit['overall_scientific_outskirt_pct']}% | Field Purity@15={field_purity_15}", flush=True)
    top5 = list(audit["fields_ranked_by_outskirt_pct"].items())[:5]
    bot5 = list(audit["fields_ranked_by_outskirt_pct"].items())[-5:]
    print("  Most Scientific-Outskirt Fields:", [(k, v["scientific_outskirt_pct"]) for k, v in top5], flush=True)
    print("  Most Web-Covered (Docked) Fields:", [(k, v["docked_fineweb_pct"]) for k, v in bot5], flush=True)


if __name__ == "__main__":
    main()
