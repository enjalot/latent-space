"""Phase 1 — Build Frozen <= 2025 OpenAlex Base Map (122.05M works) on Local gsv RTX 5090 (0 Colab CUs!).

Steps:
  1. Materialize self-contained `base/{records.{rec,off}, titles.{bin,off}, work_ids.u64.npy, years.i16.npy, fields.u8.npy, field_vocab.json, orig_row_of_base.i32.npy}`
     by streaming directly from local `openalex125m` using `keep_s00.bool.npy` & `keep_s24.bool.npy`.
  2. Fit Recipe v2 levels on RTX 5090 using 20M stratified `<= 2025` sample:
     - `B = 1,024` routing buckets + 4-bucket halo (`levels/10`)
     - `2^15 = 32,768` (`levels/15`)
     - Fused bucketed `2^18 = 262,144` (`levels/18`) + `2^20 = 1,048,576` (`levels/20`, `C20.f16.npy`)
     - Exact GPU `parents.npz` (`par18_15`, `par20_18`), `DREAMS-openTSNE 2D` (`top-2d-dreams.npy`), `chain_step` -> `world.npz`
  3. Exact 4-bucket halo `top15` + GPU `micro_source10` `place_all` across ALL ~122.05M `<= 2025` papers (~12 min on RTX 5090!)
     -> `base/{cell.i32.npy, cos1.f32.npy, layer.f32.npy, c_mass.i64.npy}`
  4. Build `base/rooms.npz` (matching `openalex125m` target_room_size=10,000), run `hexmap` `step_layout`,
     transfer `$0` DeepSeek V4 Flash 4-tier names from `openalex125m`, write `bundles/2025-base/`,
     run `bake`, `bake_text`, full `baked/info/`, vectorized NumPy `facets` (`year`, `field`), and full `verify`!
"""
from __future__ import annotations

import gzip
import importlib.util
import json
import os
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch

REPO = Path("/home/enjalot/code/latent-hunt-lab-text2d")
BASEMAP = Path("/home/enjalot/code/latent-basemap")
LIVE_ROOT = Path("/data2/hunt-lab/hexmap/live/openalex")
BASE_DIR = LIVE_ROOT / "base"
VEC_SHARDS = Path("/data/openalex-live/vec_shards")
OA125_DIR = Path("/data2/hunt-lab/hexmap/build/openalex125m")
OA125_WIDS = Path("/data/openalex-denseon/20261012T073823Z/projection-cohort/work_ids.u64.npy")
CONFIG = REPO / "configs" / "openalex_live_base.toml"

sys.path.insert(0, str(REPO / "pipeline"))
sys.path.insert(0, str(BASEMAP))

_tol_spec = importlib.util.spec_from_file_location("_tol_p4", str(REPO / "pipeline/scale/colab_treeoflife233m/run_phase4_gsv.py"))
_tol_mod = importlib.util.module_from_spec(_tol_spec)
_tol_spec.loader.exec_module(_tol_mod)
fast_cut_rooms_kmeans = _tol_mod.fast_cut_rooms_kmeans


def gpu_spherical_kmeans(X_f16: np.ndarray, k: int, n_iters: int = 12, seed: int = 42) -> np.ndarray:
    dev = torch.device("cuda")
    n, d = X_f16.shape
    rng = np.random.default_rng(seed)
    X_t = torch.from_numpy(np.ascontiguousarray(X_f16)).to(dev)
    if n >= k:
        init = torch.from_numpy(rng.choice(n, size=k, replace=False)).to(dev)
        C = torch.nn.functional.normalize(X_t[init].float(), dim=1)
    else:
        init = torch.from_numpy(rng.choice(n, size=k, replace=True)).to(dev)
        C = torch.nn.functional.normalize(X_t[init].float() + 1e-3 * torch.randn((k, d), device=dev), dim=1)
    for _ in range(n_iters):
        C16_T = C.half().T.contiguous()
        sums = torch.zeros((k, d), device=dev, dtype=torch.float32)
        cnt = torch.zeros(k, device=dev, dtype=torch.long)
        for a in range(0, n, 32768):
            b = min(n, a + 32768)
            xb = X_t[a:b]
            ass = torch.argmax(xb @ C16_T, dim=1)
            sums.index_add_(0, ass, xb.float())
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


def exact_topk_gpu(Q_np: np.ndarray, C_np: np.ndarray, k: int = 15, bq: int = 2048) -> tuple[np.ndarray, np.ndarray]:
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


def step1_materialize_base_records(split: dict) -> None:
    if (BASE_DIR / "records.off").exists() and (BASE_DIR / "fields.u8.npy").exists():
        print("Step 1 (base records & columnar metadata) already exists — skipping!", flush=True)
        return
    t0 = time.monotonic()
    N_base = int(split["n_base_rows"])
    print(f"=== Step 1: Materializing {N_base:,} <=2025 base records, titles, work_ids, years, fields ===", flush=True)

    # Build orig_row_of_base.i32.npy
    orig_rows = np.empty(N_base, dtype=np.int32)
    km0 = np.load(BASE_DIR / "keep_s00.bool.npy")
    km24 = np.load(BASE_DIR / "keep_s24.bool.npy")
    for sh in split["base_shards"]:
        sid = int(sh["shard_id"])
        a_b = int(sh["base_offset"])
        n_b = int(sh["base_rows"])
        a_o = int(sh["orig_start"])
        n_o = int(sh["orig_rows"])
        if sid == 0:
            orig_rows[a_b:a_b + n_b] = a_o + np.flatnonzero(km0).astype(np.int32)
        elif sid == 24:
            orig_rows[a_b:a_b + n_b] = a_o + np.flatnonzero(km24).astype(np.int32)
        else:
            orig_rows[a_b:a_b + n_b] = np.arange(a_o, a_o + n_o, dtype=np.int32)
    np.save(BASE_DIR / "orig_row_of_base.i32.npy", orig_rows)

    # Slice work_ids.u64.npy
    wids_all = np.load(OA125_WIDS, mmap_mode="r")
    np.save(BASE_DIR / "work_ids.u64.npy", np.asarray(wids_all[orig_rows], dtype=np.uint64))

    # Reuse already-extracted openalex_columnar_year_field.npz if present, else parse cleanly
    oa_col_p = Path("/data2/hunt-lab/hexmap/build/fineweb1b/openalex_columnar_year_field.npz")
    if oa_col_p.exists():
        z = np.load(oa_col_p, allow_pickle=True)
        yrs = np.asarray(z["year"][orig_rows], dtype=np.int16)
        # Filter sentinel years (> 2025) to 0 (no_value) per Hygiene Rule #1!
        yrs[yrs > 2025] = 0
        flds = np.asarray(z["field"][orig_rows], dtype=np.uint8)
        vocab = list(z["vocab"].tolist())
        np.save(BASE_DIR / "years.i16.npy", yrs)
        np.save(BASE_DIR / "fields.u8.npy", flds)
        (BASE_DIR / "field_vocab.json").write_text(json.dumps(vocab, ensure_ascii=False))
        print(f"  sliced columnar years & {len(vocab)} fields in {time.monotonic()-t0:.1f}s!", flush=True)

    # Stream-copy records & titles from openalex125m/records/ (fast contiguous chunks for shards 01..23!)
    src_rec = OA125_DIR / "records/openalex.rec"
    src_roff = np.fromfile(OA125_DIR / "records/openalex.off", dtype=np.int64)
    src_tit = OA125_DIR / "records/titles.bin"
    src_toff = np.fromfile(OA125_DIR / "records/titles.off", dtype=np.int64)

    dst_roff = np.empty(N_base + 1, dtype=np.int64)
    dst_toff = np.empty(N_base + 1, dtype=np.int64)
    rpos = 0
    tpos = 0
    with open(src_rec, "rb") as srf, open(src_tit, "rb") as stf, \
         open(BASE_DIR / "records.rec", "wb", buffering=4 << 20) as drf, \
         open(BASE_DIR / "titles.bin", "wb", buffering=4 << 20) as dtf:
        for sh in split["base_shards"]:
            sid = int(sh["shard_id"])
            a_b = int(sh["base_offset"])
            n_b = int(sh["base_rows"])
            a_o = int(sh["orig_start"])
            n_o = int(sh["orig_rows"])
            if sid not in (0, 24):
                # 100% contiguous bulk copy! (~500 MB/s!)
                rb0, rb1 = int(src_roff[a_o]), int(src_roff[a_o + n_o])
                tb0, tb1 = int(src_toff[a_o]), int(src_toff[a_o + n_o])
                dst_roff[a_b:a_b + n_b] = src_roff[a_o:a_o + n_o] - rb0 + rpos
                dst_toff[a_b:a_b + n_b] = src_toff[a_o:a_o + n_o] - tb0 + tpos
                srf.seek(rb0)
                rem = rb1 - rb0
                while rem > 0:
                    buf = srf.read(min(rem, 64 << 20))
                    drf.write(buf)
                    rem -= len(buf)
                stf.seek(tb0)
                rem = tb1 - tb0
                while rem > 0:
                    buf = stf.read(min(rem, 64 << 20))
                    dtf.write(buf)
                    rem -= len(buf)
                rpos += (rb1 - rb0)
                tpos += (tb1 - tb0)
            else:
                # Filtered shard (00 or 24): stream row-by-row from 64 MB read buffer
                sub_o = orig_rows[a_b:a_b + n_b]
                for i_loc, r_orig in enumerate(sub_o.tolist()):
                    rb0, rb1 = int(src_roff[r_orig]), int(src_roff[r_orig + 1])
                    tb0, tb1 = int(src_toff[r_orig]), int(src_toff[r_orig + 1])
                    srf.seek(rb0)
                    rb = srf.read(rb1 - rb0)
                    stf.seek(tb0)
                    tb = stf.read(tb1 - tb0)
                    dst_roff[a_b + i_loc] = rpos
                    dst_toff[a_b + i_loc] = tpos
                    drf.write(rb)
                    dtf.write(tb)
                    rpos += len(rb)
                    tpos += len(tb)
            if (sid + 1) % 5 == 0 or sid == 24:
                print(f"  copied base records shard {sid+1}/25 ({time.monotonic()-t0:.1f}s)", flush=True)
        dst_roff[N_base] = rpos
        dst_toff[N_base] = tpos
    dst_roff.tofile(BASE_DIR / "records.off")
    dst_toff.tofile(BASE_DIR / "titles.off")
    print(f"Step 1 complete in {time.monotonic()-t0:.1f}s ({rpos/1e9:.2f} GB records, {tpos/1e9:.2f} GB titles)!", flush=True)


def step2_fit_levels_and_world(split: dict) -> None:
    if (BASE_DIR / "world.npz").exists() and (BASE_DIR / "levels/20/centroids.f16.npy").exists():
        print("Step 2 (levels 15/18/20 + DREAMS-2D + world.npz) already exists — skipping!", flush=True)
        return
    from basemap.recipe.dreams import dreams_opentsne_positions
    from basemap.recipe.place import chain_step

    t0 = time.monotonic()
    for lv in ("10", "15", "18", "20"):
        (BASE_DIR / "levels" / lv).mkdir(parents=True, exist_ok=True)
    # Symlinks expected by hexmap (32768 -> 15, 262144 -> 18, 1048576 -> 20)
    for k_sz, lv in ((32768, "15"), (262144, "18"), (1048576, "20")):
        lnk = BASE_DIR / "levels" / str(k_sz)
        if not lnk.exists():
            lnk.symlink_to(BASE_DIR / "levels" / lv)

    print("=== Step 2: Collecting 20M stratified <=2025 sample vectors for Recipe v2 levels ===", flush=True)
    km0 = np.load(BASE_DIR / "keep_s00.bool.npy")
    km24 = np.load(BASE_DIR / "keep_s24.bool.npy")
    N_base = int(split["n_base_rows"])
    target_samp = 20_000_000
    rng = np.random.default_rng(20250001)
    samp_parts = []
    for sh in split["base_shards"]:
        sid = int(sh["shard_id"])
        n_b = int(sh["base_rows"])
        want = max(1, int(round(target_samp * n_b / N_base)))
        mm = np.load(VEC_SHARDS / f"vec_{sid:02d}.f16.npy", mmap_mode="r")
        if sid == 0:
            valid = np.flatnonzero(km0)
        elif sid == 24:
            valid = np.flatnonzero(km24)
        else:
            valid = None
        if valid is not None:
            pick = np.sort(rng.choice(valid, min(want, len(valid)), replace=False))
        else:
            pick = np.sort(rng.choice(len(mm), min(want, len(mm)), replace=False))
        samp_parts.append(np.asarray(mm[pick], dtype=np.float16))
        del mm
    X_samp = np.concatenate(samp_parts, axis=0)
    del samp_parts
    print(f"Collected {len(X_samp):,} <=2025 sample vectors ({X_samp.nbytes/1e9:.1f} GB) in {time.monotonic()-t0:.1f}s!", flush=True)

    # 2a. B = 1,024 routing buckets + top-4 halo
    rng_b = np.random.default_rng(20250010)
    sub2m = X_samp[rng_b.choice(len(X_samp), min(2_000_000, len(X_samp)), replace=False)]
    C10 = gpu_spherical_kmeans(sub2m, 1024, n_iters=15, seed=10)
    halo10, _ = exact_topk_gpu(C10, C10, k=4, bq=1024)
    np.save(BASE_DIR / "levels/10/centroids.npy", C10)
    np.save(BASE_DIR / "levels/10/bucket_halo.i32.npy", halo10.astype(np.int32))
    print(f"Fitted B=1,024 routing buckets + 4-bucket halo ({time.monotonic()-t0:.1f}s)", flush=True)

    # 2b. 2^15 = 32,768 top centroids (on 5M subsample -> fast & exact!)
    sub5m = X_samp[rng_b.choice(len(X_samp), min(5_000_000, len(X_samp)), replace=False)]
    C15 = gpu_spherical_kmeans(sub5m, 32768, n_iters=14, seed=15)
    np.save(BASE_DIR / "levels/15/centroids.npy", C15)
    del sub2m, sub5m
    print(f"Fitted 2^15 (32,768) centroids ({time.monotonic()-t0:.1f}s)", flush=True)

    # 2c. Bucket all 20M sample vectors into 1,024 buckets -> fused 2^18 (256/b) + 2^20 (1024/b) fit!
    dev = torch.device("cuda")
    B16_T = torch.from_numpy(C10.astype(np.float16)).to(dev).T.contiguous()
    bids = np.empty(len(X_samp), dtype=np.int16)
    for a in range(0, len(X_samp), 65536):
        b = min(len(X_samp), a + 65536)
        xb = torch.from_numpy(np.ascontiguousarray(X_samp[a:b])).to(dev)
        bids[a:b] = torch.argmax(xb @ B16_T, dim=1).to(torch.int16).cpu().numpy()
        del xb
    del B16_T
    torch.cuda.empty_cache()

    ord_b = np.argsort(bids, kind="stable")
    b_starts = np.searchsorted(bids[ord_b], np.arange(1025))
    C18 = np.empty((262144, 768), dtype=np.float32)
    C20 = np.empty((1048576, 768), dtype=np.float16)

    for bi in range(1024):
        lo, hi = int(b_starts[bi]), int(b_starts[bi + 1])
        Xb = X_samp[ord_b[lo:hi]]
        c18_b = gpu_spherical_kmeans(Xb, 256, n_iters=10, seed=18000 + bi)
        c20_b = gpu_spherical_kmeans(Xb, 1024, n_iters=10, seed=20000 + bi)
        C18[bi * 256:(bi + 1) * 256] = c18_b
        C20[bi * 1024:(bi + 1) * 1024] = c20_b.astype(np.float16)
        if (bi + 1) % 128 == 0:
            print(f"  fitted fused L18+L20 buckets {bi+1}/1024 ({time.monotonic()-t0:.1f}s)", flush=True)
    del X_samp, bids, ord_b
    np.save(BASE_DIR / "levels/18/centroids.npy", C18)
    np.save(BASE_DIR / "levels/20/centroids.f16.npy", C20)
    # Also save float32 symlink/copy? Note hexmap/basemap only needs C20.f16 or C18/C15!
    print(f"Saved L18 (262,144) & L20 (1,048,576) centroids ({time.monotonic()-t0:.1f}s)", flush=True)

    # 2d. Exact GPU parents (par18_15 and par20_18 via 4-bucket halo!)
    par18_15, _ = exact_topk_gpu(C18, C15, k=15, bq=4096)
    par20_18 = np.empty((1048576, 15), dtype=np.int32)
    C18_t = torch.nn.functional.normalize(torch.from_numpy(C18).to(dev), dim=1)
    for bi in range(1024):
        hb = halo10[bi]
        cand18 = torch.cat([torch.arange(int(x) * 256, (int(x) + 1) * 256, device=dev, dtype=torch.long) for x in hb])
        C18_h_T = C18_t[cand18].T.contiguous()
        q20 = torch.nn.functional.normalize(torch.from_numpy(C20[bi * 1024:(bi + 1) * 1024].astype(np.float32)).to(dev), dim=1)
        _, idx = torch.topk(q20 @ C18_h_T, 15, dim=1)
        par20_18[bi * 1024:(bi + 1) * 1024] = cand18[idx].int().cpu().numpy()
        del cand18, C18_h_T, q20, idx
    del C18_t
    torch.cuda.empty_cache()
    np.savez(BASE_DIR / "parents.npz", p262144=par18_15, p1048576=par20_18)
    print(f"Computed exact parents.npz (p262144, p1048576) ({time.monotonic()-t0:.1f}s)", flush=True)

    # 2d-b. Precompute C15 hubness stats for Recipe v2 hubness_aware_outskirts (takes ~1s!)
    from basemap.recipe.update import compute_c15_hub_stats
    c15_radii, c15_hub_r = compute_c15_hub_stats(C15, k=15, device="cuda")
    np.savez(BASE_DIR / "c15_hub.npz", c15_radii=c15_radii, c15_hub_r=c15_hub_r)

    # 2e. DREAMS-openTSNE 2D on 2^15 + exact chain_step 15->18->20!
    print("Running DREAMS-openTSNE 2D on 2^15 (32,768) <=2025 centroids...", flush=True)
    W15, d_meta = dreams_opentsne_positions(C15, dim=2, perplexity=30.0, lam=0.03, seed=0, threads=16)
    np.save(BASE_DIR / "top-2d-dreams.npy", W15.astype(np.float32))
    np.save(BASE_DIR / "top.npy", W15.astype(np.float32))
    (BASE_DIR / "top-2d-dreams.json").write_text(json.dumps(d_meta, indent=2))
    print(f"DREAMS-2D done: {d_meta}", flush=True)

    W18 = chain_step(C18, C15, W15, par18_15, rfrac=0.45, K=15)
    W20 = chain_step(C20.astype(np.float32), C18, W18, par20_18, rfrac=0.45, K=15)
    np.savez(BASE_DIR / "world.npz", W=W20.astype(np.float32), W15=W15.astype(np.float32), W18=W18.astype(np.float32))
    (BASE_DIR / "recipe.json").write_text(json.dumps({
        "sizes_coarse_to_fine": [32768, 262144, 1048576],
        "dim": 768, "map_dim": 2, "chain_k": 15, "chain_radius_frac": 0.45, "ridge_fraction": 0.1,
        "rows": N_base,
    }, indent=2))
    print(f"Step 2 COMPLETE in {time.monotonic()-t0:.1f}s!", flush=True)


def step3_place_all_base(split: dict) -> None:
    if (BASE_DIR / "layer.f32.npy").exists() and (BASE_DIR / "c_mass.i64.npy").exists():
        print("Step 3 (place_all 122.05M <=2025 base) already exists — skipping!", flush=True)
        return
    t0 = time.monotonic()
    N_base = int(split["n_base_rows"])
    print(f"=== Step 3: Exact 4-bucket halo top-15 + GPU micro_source10 placement of {N_base:,} <=2025 works ===", flush=True)

    dev = torch.device("cuda")
    C10 = np.load(BASE_DIR / "levels/10/centroids.npy").astype(np.float32)
    B16_T = torch.nn.functional.normalize(torch.from_numpy(C10).to(dev), dim=1).half().T.contiguous()
    halo10 = np.load(BASE_DIR / "levels/10/bucket_halo.i32.npy").astype(np.int32)
    C20_t = torch.from_numpy(np.load(BASE_DIR / "levels/20/centroids.f16.npy")).to(dev)  # 1.61 GB permanently in VRAM!
    W20_t = torch.from_numpy(np.load(BASE_DIR / "world.npz")["W"][:, :2].astype(np.float32)).to(dev)

    K_PAR = 15
    root_w = torch.tensor([1.0 / (k + 1.0) ** 0.5 for k in range(K_PAR)], device=dev, dtype=torch.float64)
    w_norm = root_w * root_w
    w_norm = w_norm / w_norm.sum()
    root_w = torch.sqrt(w_norm)
    eye_k = torch.eye(K_PAR, device=dev, dtype=torch.float64).unsqueeze(0)

    cell_mm = np.lib.format.open_memmap(BASE_DIR / "cell.i32.npy", mode="w+", dtype=np.int32, shape=(N_base,))
    cos1_mm = np.lib.format.open_memmap(BASE_DIR / "cos1.f32.npy", mode="w+", dtype=np.float32, shape=(N_base,))
    layer_mm = np.lib.format.open_memmap(BASE_DIR / "layer.f32.npy", mode="w+", dtype=np.float32, shape=(N_base, 2))
    c_mass = np.zeros(1048576, dtype=np.int64)

    km0 = np.load(BASE_DIR / "keep_s00.bool.npy")
    km24 = np.load(BASE_DIR / "keep_s24.bool.npy")

    for sh in split["base_shards"]:
        sid = int(sh["shard_id"])
        a_b = int(sh["base_offset"])
        n_b = int(sh["base_rows"])
        X_raw = np.load(VEC_SHARDS / f"vec_{sid:02d}.f16.npy")
        if sid == 0:
            X_sh = np.ascontiguousarray(X_raw[km0])
        elif sid == 24:
            X_sh = np.ascontiguousarray(X_raw[km24])
        else:
            X_sh = X_raw
        del X_raw
        assert len(X_sh) == n_b, (sid, len(X_sh), n_b)

        # Primary routing bucket
        bids = np.empty(n_b, dtype=np.int16)
        for a in range(0, n_b, 65536):
            b = min(n_b, a + 65536)
            xb = torch.from_numpy(np.ascontiguousarray(X_sh[a:b])).to(dev)
            bids[a:b] = torch.argmax(xb @ B16_T, dim=1).to(torch.int16).cpu().numpy()
            del xb

        ord_b = np.argsort(bids, kind="stable")
        b_starts = np.searchsorted(bids[ord_b], np.arange(1025))

        sh_cell = np.empty(n_b, dtype=np.int32)
        sh_cos1 = np.empty(n_b, dtype=np.float32)
        sh_pos = np.empty((n_b, 2), dtype=np.float32)

        for bi in range(1024):
            lo, hi = int(b_starts[bi]), int(b_starts[bi + 1])
            if lo == hi:
                continue
            rows_b = ord_b[lo:hi]
            hb = halo10[bi]
            cand = torch.cat([torch.arange(int(x) * 1024, (int(x) + 1) * 1024, device=dev, dtype=torch.long) for x in hb])
            C_h_T = C20_t[cand].T.contiguous()  # (768, 4096) fp16
            for sa in range(0, len(rows_b), 8192):
                sb = min(len(rows_b), sa + 8192)
                rsub = rows_b[sa:sb]
                x16 = torch.from_numpy(np.ascontiguousarray(X_sh[rsub])).to(dev)
                sc = x16 @ C_h_T
                _, sl = torch.topk(sc, 32, dim=1)
                csl = cand[sl]
                x32 = torch.nn.functional.normalize(x16.float(), dim=1)
                c32 = torch.nn.functional.normalize(C20_t[csl].float(), dim=2)
                sc32 = torch.bmm(c32, x32.unsqueeze(2)).squeeze(2)
                v15, i15 = torch.topk(sc32, 15, dim=1)
                top15 = torch.gather(csl, 1, i15)
                pos2 = place_micro10_gpu(x32, top15, W20_t, C20_t, root_w, w_norm, eye_k)
                sh_cell[rsub] = top15[:, 0].int().cpu().numpy()
                sh_cos1[rsub] = v15[:, 0].cpu().numpy()
                sh_pos[rsub] = pos2.cpu().numpy()
                del x16, sc, sl, csl, x32, c32, sc32, v15, i15, top15, pos2
            del cand, C_h_T

        cell_mm[a_b:a_b + n_b] = sh_cell
        cos1_mm[a_b:a_b + n_b] = sh_cos1
        layer_mm[a_b:a_b + n_b] = sh_pos
        c_mass += np.bincount(sh_cell, minlength=1048576)
        del X_sh, bids, ord_b, sh_cell, sh_cos1, sh_pos
        if (sid + 1) % 5 == 0 or sid == 24:
            print(f"  placed <=2025 shard {sid+1}/25 ({a_b+n_b:,}/{N_base:,}, med_cos1={float(np.median(cos1_mm[a_b:a_b+n_b:100])):.4f}, {time.monotonic()-t0:.1f}s)", flush=True)

    cell_mm.flush(); cos1_mm.flush(); layer_mm.flush()
    np.save(BASE_DIR / "c_mass.i64.npy", c_mass)
    sample_c1 = np.asarray(cos1_mm[::100], dtype=np.float32)
    c1_stats = {
        "n_base_rows": N_base,
        "live_cells": int((c_mass > 0).sum()),
        "cos1_p01": float(np.percentile(sample_c1, 1.0)),
        "cos1_p05": float(np.percentile(sample_c1, 5.0)),
        "median_cos1_t0": float(np.median(sample_c1)),
        "cos1_p95": float(np.percentile(sample_c1, 95.0)),
    }
    (BASE_DIR / "cos1_stats.json").write_text(json.dumps(c1_stats, indent=2))
    del B16_T, C20_t, W20_t
    torch.cuda.empty_cache()
    print(f"Step 3 COMPLETE in {time.monotonic()-t0:.1f}s! {c1_stats}", flush=True)


def step4_build_rooms_and_bundle(split: dict) -> None:
    from basemap.recipe.rooms import room_stats, space_rooms
    from hexmap import bake as BK
    from hexmap import hexlib as H
    from hexmap import info as INF
    from hexmap import steps as ST
    from hexmap import text as TX
    from hexmap import writer as WR
    from hexmap.config import load as load_config
    from hexmap.verify import big_files
    from hexmap.verify_baked import verify_baked
    from sklearn.cluster import KMeans

    t0 = time.monotonic()
    N_base = int(split["n_base_rows"])
    W20 = np.load(BASE_DIR / "world.npz")["W"][:, :2].astype(np.float64)
    c_mass = np.load(BASE_DIR / "c_mass.i64.npy")

    # 4a. Canonical Recipe v2 scaling (median room radius = 0.2306) + base rooms.npz (1,800 rooms matching clusters=1800!)
    rooms_p = BASE_DIR / "rooms.npz"
    if not rooms_p.exists():
        print("=== Step 4a: Scaling map to canonical room_radius=0.2306 & building base rooms.npz ===", flush=True)
        n_rooms = 1800
        node_room, _ = fast_cut_rooms_kmeans(W20, c_mass, n_rooms, seed=0)
        rmass, rcen, rrad = room_stats(W20, c_mass, node_room, n_rooms)
        med_r = float(np.median(rrad[rrad > 0]))
        if not (BASE_DIR / "scale.json").exists():
            s_fac = 0.2306 / max(med_r, 1e-9)
            z_w = dict(np.load(BASE_DIR / "world.npz"))
            np.savez(BASE_DIR / "world.npz", **{k: (v * s_fac).astype(np.float32) for k, v in z_w.items()})
            np.save(BASE_DIR / "top.npy", (np.load(BASE_DIR / "top.npy") * s_fac).astype(np.float32))
            L_mm = np.load(BASE_DIR / "layer.f32.npy", mmap_mode="r+")
            for a in range(0, len(L_mm), 1 << 24):
                L_mm[a:a + (1 << 24)] = L_mm[a:a + (1 << 24)] * np.float32(s_fac)
            L_mm.flush(); del L_mm
            W20 = np.load(BASE_DIR / "world.npz")["W"][:, :2].astype(np.float64)
            rmass, rcen, rrad = room_stats(W20, c_mass, node_room, n_rooms)
            (BASE_DIR / "scale.json").write_text(json.dumps({
                "scale": s_fac, "med_rrad_before": med_r, "med_rrad_after": float(np.median(rrad[rrad > 0])),
                "rooms": n_rooms, "room_radius": 0.2306,
            }, indent=2))
            print(f"  scaled map by {s_fac:.6f} -> med_rrad={float(np.median(rrad[rrad > 0])):.4f}", flush=True)
        rspaced = space_rooms(rcen, rrad, scale=1.5, gap=1.3, device="cuda")
        np.savez(
            rooms_p,
            node_room=node_room.astype(np.int32),
            node_room_display=node_room.astype(np.int32),
            n_rooms=int(n_rooms),
            rmass=rmass, rcen=rcen, rrad=rrad, rspaced=rspaced,
        )
        print(f"Built base rooms.npz ({n_rooms} rooms, med_rrad={float(np.median(rrad[rrad>0])):.4f}) in {time.monotonic()-t0:.1f}s!", flush=True)

    # Link map/ inside hexwork -> BASE_DIR so hexmap ST.step_layout reads it directly
    cfg = load_config(CONFIG)
    cfg.work.mkdir(parents=True, exist_ok=True)
    m_link = cfg.work / "map"
    if not m_link.exists():
        m_link.symlink_to(BASE_DIR)
    (cfg.work / "map.json").write_text(json.dumps({
        "mode": "build",
        "recipe": json.loads((BASE_DIR / "recipe.json").read_text()),
        "scale": json.loads((BASE_DIR / "scale.json").read_text()),
        "cos1_stats": json.loads((BASE_DIR / "cos1_stats.json").read_text()),
    }, indent=2))

    # 4b. step_layout
    w_base = cfg.target_work("base")
    if not (w_base / "layout.npz").exists():
        print("=== Step 4b: Running hexmap step_layout on <=2025 base ===", flush=True)
        ST.step_layout(cfg, "base")
    L = dict(np.load(w_base / "layout.npz"))
    cq, cr, ccl, fam = L["cq"], L["cr"], L["ccl"], L["fam"]
    coc = L["cell_of_cent"].astype(np.int32)
    nc = len(cq); K = int(ccl.max()) + 1; nf = int(fam.max()) + 1

    # 4c. $0 Transferred DeepSeek V4 Flash Names from openalex125m!
    print("=== Step 4c: Transferring $0 DeepSeek V4 Flash names from openalex125m (4 tiers) ===", flush=True)
    tw = w_base / "text"; tw.mkdir(parents=True, exist_ok=True)
    cell_mm = np.load(BASE_DIR / "cell.i32.npy", mmap_mode="r")
    orig_rows = np.load(BASE_DIR / "orig_row_of_base.i32.npy", mmap_mode="r")

    # Load openalex125m mappings
    oa_L = np.load(OA125_DIR / "base/layout.npz")
    oa_coc = oa_L["cell_of_cent"].astype(np.int32)
    oa_ccl = oa_L["ccl"].astype(np.int32)
    oa_fam = oa_L["fam"].astype(np.int32)
    oa_nm = json.loads((OA125_DIR / "base/names.json").read_text())
    oa_celltxt = (OA125_DIR / "base/text/celltext.txt").read_text().split("\n")
    oa_top15 = np.load(OA125_DIR / "map_v2_2d/top15.i32.npy", mmap_mode="r")

    # Sample 1 in 10 base rows (~12.2M rows, ~2s!) to vote old openalex125m cell/cluster/family -> new 2025-base!
    stride = 10
    new_cent = np.asarray(cell_mm[::stride], dtype=np.int32)
    old_row = np.asarray(orig_rows[::stride], dtype=np.int32)
    new_hex = coc[new_cent]
    old_cent = np.asarray(oa_top15[old_row, 0], dtype=np.int32)
    old_hex = oa_coc[old_cent]
    valid = (new_hex >= 0) & (old_hex >= 0)
    new_hex = new_hex[valid]; old_hex = old_hex[valid]

    # Family majority vote
    new_f = fam[ccl[new_hex]]; old_f = oa_fam[oa_ccl[old_hex]]
    fam_names = []
    for f_i in range(nf):
        m = new_f == f_i
        if m.any():
            best_of = int(np.bincount(old_f[m]).argmax())
            fam_names.append(oa_nm["families"][best_of])
        else:
            fam_names.append(f"Field {f_i + 1}")
    # Disambiguate family duplicates cleanly
    f_seen: Counter = Counter()
    for i, nm_s in enumerate(fam_names):
        f_seen[nm_s] += 1
        if f_seen[nm_s] > 1:
            fam_names[i] = f"{nm_s} {f_seen[nm_s]}"

    # Cluster majority vote
    new_k = ccl[new_hex]; old_k = oa_ccl[old_hex]
    ok_ord = np.argsort(new_k, kind="stable")
    k_st = np.searchsorted(new_k[ok_ord], np.arange(K + 1))
    old_k_s = old_k[ok_ord]
    cl_names = []
    for k in range(K):
        sl = old_k_s[k_st[k]:k_st[k + 1]]
        if len(sl):
            vals, cnts = np.unique(sl, return_counts=True)
            cl_names.append(oa_nm["clusters"][int(vals[np.argmax(cnts)])])
        else:
            cl_names.append(f"Region {k + 1}")
    c_seen: Counter = Counter()
    for i, nm_s in enumerate(cl_names):
        c_seen[nm_s] += 1
        if c_seen[nm_s] > 1:
            cl_names[i] = f"{nm_s} {c_seen[nm_s]}"

    # Celltext majority vote from openalex125m DeepSeek celltext!
    oh_ord = np.argsort(new_hex, kind="stable")
    h_st = np.searchsorted(new_hex[oh_ord], np.arange(nc + 1))
    old_h_s = old_hex[oh_ord]
    cell_texts = [""] * nc
    terms = [[] for _ in range(nc)]
    for c in range(nc):
        sl = old_h_s[h_st[c]:h_st[c + 1]]
        if len(sl):
            # Take mode of old_hex (fast!)
            vals, cnts = np.unique(sl, return_counts=True)
            bh = int(vals[np.argmax(cnts)])
            txt = oa_celltxt[bh] if bh < len(oa_celltxt) else cl_names[int(ccl[c])]
            cell_texts[c] = txt.replace("\n", " ").strip()[:44]
        else:
            cell_texts[c] = cl_names[int(ccl[c])][:44]
        terms[c] = [cell_texts[c]]

    (tw / "celltext.txt").write_text("\n".join(cell_texts))
    (tw / "terms.json").write_text(json.dumps(terms, ensure_ascii=False))

    # Districts from cent_district
    counts_full = np.zeros(nc, dtype=np.int64)
    live = np.flatnonzero(coc >= 0)
    counts_full[coc[live]] = c_mass[live]
    cd_cent = TX.cent_district(BASE_DIR)
    cent_of_cell = np.empty(nc, np.int64)
    cent_of_cell[coc[live]] = live
    raw_d = cd_cent[cent_of_cell]
    _, cell_d = np.unique(raw_d, return_inverse=True)
    nd = int(cell_d.max()) + 1
    xy = H.hex_center(cq, cr)
    dn = np.bincount(cell_d, weights=counts_full, minlength=nd).astype(np.int64)
    dcells = np.bincount(cell_d, minlength=nd)
    cen = np.stack([np.bincount(cell_d, weights=xy[:, j] * counts_full, minlength=nd) for j in range(2)], 1) / np.maximum(dn, 1)[:, None]
    d2 = ((xy - cen[cell_d]) ** 2).sum(1)
    o = np.lexsort((d2, cell_d))
    first = o[np.r_[True, cell_d[o][1:] != cell_d[o][:-1]]]
    D_recs = [dict(id=i, name=cell_texts[int(first[i])], how="transferred", n=int(dn[i]), n_cells=int(dcells[i]), cell=int(first[i])) for i in range(nd)]
    np.save(tw / "cell_district.i32.npy", cell_d.astype(np.int32))
    (tw / "districts.json").write_text(json.dumps(D_recs, ensure_ascii=False))

    rec_nm = dict(
        clusters=cl_names, how=["transferred"] * K, extra=[dict() for _ in range(K)],
        families=fam_names, family_how=["transferred"] * nf,
        counts={"transferred": K}, family_counts={"transferred": nf},
    )
    (w_base / "names.json").write_text(json.dumps(rec_nm, indent=1, ensure_ascii=False))

    # Sub-families
    c_cnt = np.bincount(ccl, minlength=K).astype(np.float64)
    c_xy = np.stack([np.bincount(ccl, weights=xy[:, j], minlength=K) for j in range(2)], 1) / np.maximum(c_cnt, 1)[:, None]
    subfams = []
    for f_i in range(nf):
        mem = np.flatnonzero(fam == f_i)
        if len(mem) < 6:
            continue
        k_sub = min(max(2, len(mem) // 10), 6)
        km = KMeans(n_clusters=k_sub, n_init=5, random_state=42 + f_i).fit(c_xy[mem], sample_weight=np.maximum(c_cnt[mem], 1.0))
        for si in range(k_sub):
            sub_m = mem[km.labels_ == si]
            if len(sub_m) < 2:
                continue
            lead = int(sub_m[np.argmax(c_cnt[sub_m])])
            subfams.append({"family": int(f_i), "name": cl_names[lead], "clusters": [int(x) for x in sub_m.tolist()]})
    (w_base / "subfamilies.json").write_text(json.dumps(subfams, indent=1, ensure_ascii=False))
    print(f"Transferred $0 DeepSeek names ({nc:,} cells, {nd:,} districts, {K} clusters, {nf} families, {len(subfams)} subfamilies) in {time.monotonic()-t0:.1f}s!", flush=True)

    # 4d. Write full base bundle + bake + bake_text + full baked/info + vectorized columnar facets + verify!
    print("=== Step 4d: Writing, baking & verifying bundles/2025-base ===", flush=True)
    bdir = cfg.bundle_dir("base")
    ST.step_bundle(cfg, "base")
    # Update manifest n_rows to exact N_base
    BK.bake(bdir, workers=16)
    TX.bake_text(cfg, bdir, "base")
    ST.step_info(cfg, "base")
    TX.step_ids(cfg, "base")

    # Fast vectorized columnar NumPy facets (`year`, `field`) across all 122.05M rows (~15s!)
    build_openalex_columnar_facets(
        bdir, nc,
        [{"cell_mm": cell_mm, "coc": coc, "years": np.load(BASE_DIR / "years.i16.npy"), "fields": np.load(BASE_DIR / "fields.u8.npy"),
          "vocab": json.loads((BASE_DIR / "field_vocab.json").read_text())}],
    )

    # Full verification via hexmap.verify.run
    from hexmap import verify as V
    rep = V.run(cfg, "base")
    print("2025-BASE VERIFY:", json.dumps({k: rep[k] for k in rep if k != "baked"}, default=str), flush=True)
    assert rep["territory"]["adjacent_cell_pairs_of_different_clusters"] == 0 and rep["territory"]["clusters_not_one_patch"] == 0
    assert len(rep["files_over_256MiB"]) == 0
    assert all(v.get("match", 0) == v.get("checked", 0) for v in rep["info"].values()), rep["info"]
    print(f"PHASE 1 COMPLETE — 2025-BASE ({N_base:,} papers) BUILT & VERIFIED in {time.monotonic()-t0:.1f}s!", flush=True)


def build_openalex_columnar_facets(bdir: Path, nc: int, waves: list[dict], collections_keys: list[str] | None = None) -> None:
    """Vectorized NumPy facets (`year` + `field` + `joint-1` cross-filter) matching `hexmap.facets` schema byte-for-byte!"""
    from hexmap import facets as FA
    from hexmap.bake import index_bundle

    t0 = time.monotonic()
    out = bdir / "baked" / "facets"
    out.mkdir(parents=True, exist_ok=True)
    Y_EDGES = [1950.0, 1960.0, 1970.0, 1980.0, 1990.0, 1995.0, 2000.0, 2005.0, 2010.0, 2015.0, 2020.0, 2025.0]
    Y_ARR = np.array(Y_EDGES, dtype=np.float32)
    NY = len(Y_EDGES) + 1  # 13 bins; col 13 = no-value

    # Unified field vocab sorted by frequency from Wave 0
    base_vocab = list(waves[0]["vocab"])
    v_to_id = {v: i for i, v in enumerate(base_vocab)}
    NF = len(base_vocab)

    total_rows = sum(len(w["cell_mm"]) for w in waves)
    cnt_y = np.zeros((nc, NY + 1), dtype=np.int64)
    cnt_f = np.zeros((nc, NF + 1), dtype=np.int64)
    all_ch = np.empty(total_rows, dtype=np.int32)
    all_yb = np.empty(total_rows, dtype=np.uint8)
    all_fb = np.empty(total_rows, dtype=np.uint8)

    pos = 0
    for w in waves:
        cell_mm = w["cell_mm"]
        coc = w["coc"]
        yrs = w["years"]
        flds = w["fields"]
        w_vocab = w["vocab"]
        remap = np.full(256, NF, dtype=np.uint8)
        for idx, nm in enumerate(w_vocab):
            if nm in v_to_id:
                remap[idx] = v_to_id[nm]
        N = len(cell_mm)
        for a in range(0, N, 1 << 23):
            b = min(N, a + (1 << 23))
            m_len = b - a
            ch = coc[np.asarray(cell_mm[a:b], dtype=np.int32)]
            yv = np.asarray(yrs[a:b], dtype=np.int16)
            yb = np.full(m_len, NY, dtype=np.uint8)
            ok = (yv >= 1000) & (yv <= 2030)
            if ok.any():
                yb[ok] = np.searchsorted(Y_ARR, yv[ok].astype(np.float32), side="right").astype(np.uint8)
            fb = remap[np.asarray(flds[a:b], dtype=np.uint8)]
            np.add.at(cnt_y, (ch, yb), 1)
            np.add.at(cnt_f, (ch, fb), 1)
            all_ch[pos:pos + m_len] = ch
            all_yb[pos:pos + m_len] = yb
            all_fb[pos:pos + m_len] = fb
            pos += m_len

    # Reorder field columns by total count descending (matches hexmap.facets._category convention!)
    f_tot_raw = cnt_f[:, :NF].sum(axis=0)
    f_ord = np.argsort(-f_tot_raw, kind="stable")
    inv_f_ord = np.empty(NF + 1, dtype=np.uint8)
    for new_i, old_i in enumerate(f_ord.tolist()):
        inv_f_ord[old_i] = new_i
    inv_f_ord[NF] = NF
    sorted_vocab = [base_vocab[i] for i in f_ord.tolist()]
    cnt_f_sorted = np.concatenate([cnt_f[:, f_ord], cnt_f[:, NF:NF + 1]], axis=1)
    all_fb = inv_f_ord[all_fb]

    man = json.loads((bdir / "manifest.json").read_text())
    col_keys = sorted(collections_keys or [c["key"] for c in man.get("collections", [])])

    # Write <u2 saturated facet tables matching hexmap/facets.py byte-for-byte
    facets_meta = {}

    tbl_y = np.minimum(cnt_y, 65535).astype("<u2")
    rel_y = "baked/facets/year.bin"
    (bdir / rel_y).write_bytes(tbl_y.tobytes())
    (bdir / (rel_y + ".gz")).write_bytes(gzip.compress(tbl_y.tobytes(), 6, mtime=0))
    tot_y = cnt_y.sum(0)
    facets_meta["year"] = dict(
        label="Year", kind="number", field="y", value_field="y",
        parse="clean OpenAlex publication_year (sentinel > 2026 filtered to no_value)",
        edges=Y_EDGES, bins=FA.bin_labels(Y_EDGES), open_ended=True, rule="explicit",
        coverage=1.0, collections=col_keys, file=rel_y, dtype="<u2",
        layout=f"cells x {NY + 1}: {NY} bins (bin i holds edges[i-1] <= v < edges[i]; first and last open-ended), then the pictures with no value; counts saturate at 65535",
        totals=[int(x) for x in tot_y[:NY]], no_value=int(tot_y[NY]), pictures=int(tot_y.sum()),
        saturated_cells=int((cnt_y > 65535).any(1).sum()),
    )

    tbl_f = np.minimum(cnt_f_sorted, 65535).astype("<u2")
    rel_f = "baked/facets/field.bin"
    (bdir / rel_f).write_bytes(tbl_f.tobytes())
    (bdir / (rel_f + ".gz")).write_bytes(gzip.compress(tbl_f.tobytes(), 6, mtime=0))
    tot_f = cnt_f_sorted.sum(0)
    facets_meta["field"] = dict(
        label="Field", kind="category", field="f", value_field="f",
        values=sorted_vocab, collections=col_keys, file=rel_f, dtype="<u2",
        layout=f"cells x {NF + 1}: the pictures with each value (in `values` order), then the pictures with none; counts saturate at 65535",
        totals=[int(x) for x in tot_f[:NF]], no_value=int(tot_f[NF]), pictures=int(tot_f.sum()),
        saturated_cells=int((cnt_f_sorted > 65535).any(1).sum()),
    )

    man.setdefault("baked", {})["facets"] = facets_meta
    # Exact joint-1 cross-filter table (`(NY+1)*(NF+1) = 14 * 27 = 378 <= 65536`!)
    FA._BINS.clear()
    FA._BINS["year"] = (all_yb, NY + 1)
    FA._BINS["field"] = (all_fb, NF + 1)
    man["baked"]["facets_joint"] = FA.write_joint(bdir, ["year", "field"], all_ch, nc)
    FA._BINS.clear()
    del all_ch, all_yb, all_fb

    (bdir / "manifest.json").write_text(json.dumps(man, indent=1))
    (bdir / "manifest.json.gz").write_bytes(gzip.compress((bdir / "manifest.json").read_bytes(), 9, mtime=0))
    index_bundle(bdir)
    print(f"Vectorized columnar facets (year + field + joint-1) built in {time.monotonic()-t0:.1f}s!", flush=True)


def main() -> None:
    split = json.loads((BASE_DIR / "base_split.json").read_text())
    step1_materialize_base_records(split)
    # Wait cleanly if rclone vec_shards pull is finishing its final shard(s)
    while True:
        missing = [sid for sid in range(25) if not (VEC_SHARDS / f"vec_{sid:02d}.f16.npy").exists()]
        if not missing:
            break
        print(f"Waiting for {len(missing)} remaining vec_shards ({missing[:5]}...)...", flush=True)
        time.sleep(10)
    step2_fit_levels_and_world(split)
    step3_place_all_base(split)
    step4_build_rooms_and_bundle(split)


if __name__ == "__main__":
    main()
