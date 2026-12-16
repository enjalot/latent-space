"""Build Recipe v2 2D Map + Hexmap Preview Bundle for Atlantic-CC Rung A1 (131.18M docs)!

Split cleanly into two phases so `gsv` RTX 5090 embedding only pauses for ~15 minutes:
  --phase gpu : (RTX 5090, ~15 min total!)
      1. Build `a1_index.json` over all 259 committed A1 shards (10 contaminated + 249 clean = 131.18M docs).
      2. Collect 16M stratified sample directly from `shard_NNNNNN/{vec_i8.bin,vec_scale.f16}` (~30s).
      3. Fit B=1,024 routing buckets -> 2^15 (32,768) -> fused bucketed 2^18 (262,144) & 2^20 (1,048,576) centroids.
      4. Compute exact GPU parents (`parents.npz`), DREAMS-openTSNE 2D, `chain_step` -> `world.npz`.
      5. Stream all 259 A1 shards through 4-bucket halo top-15 + GPU `micro_source10` placement -> `cell.i32.npy`,
         `cos1.f32.npy`, `layer.f32.npy`, `c_mass.i64.npy`.
      6. Scale to canonical room_radius=0.2306 & build `rooms.npz` (1,800 rooms, `space_rooms` on GPU).
      --> IMMEDIATELY after `--phase gpu`, resume `gsv` embedding with `atlctl resume`!

  --phase cpu : (100% CPU, ~15-20 min while gsv RTX 5090 + Colab A100 embed Rung A2!)
      7. `hexmap` `step_layout` (`1,048,576` cells -> 1,800 clusters -> 45 families).
      8. Select balanced top-64 medoids per cell (clean + guaranteed contaminated medoids!).
      9. Single parallel streaming pass over all 259 `meta.parquet` files to gather:
           - Full-corpus vectorized facets (`year`, `domain`, `quality`, `duplication`, `eval_match`) across all 131.18M docs
           - Medoid preview records + top-6 label samples for `$0` `top_domain · H1_keyphrase` 4-tier names
      10. Write medoid-capped `hexmap` bundle `/data2/hunt-lab/hexmap/atlantic100m`, run `bake`, `bake_text`,
          bucketed `baked/info/`, vectorized columnar `facets` + `facets_joint`, and full verification!
"""
from __future__ import annotations

import argparse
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
import pyarrow.parquet as pq
import torch

REPO = Path(__file__).resolve().parents[3]
BASEMAP = Path("/home/enjalot/code/latent-basemap")
A1_SHARDS = Path("/data/atlantic-cc/rung_a1/shards")
WORK_ROOT = Path("/data2/hunt-lab/hexmap/build/atlantic100m")
MAP_DIR = WORK_ROOT / "map_v2_2d"
BUNDLE_DIR = Path("/data2/hunt-lab/hexmap/atlantic100m")
CONFIG = REPO / "configs/atlantic100m_gsv.toml"

sys.path.insert(0, str(REPO / "pipeline"))
sys.path.insert(0, str(BASEMAP))


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_shard_f16(shard_dir: Path, rows: int, dim: int = 768, pick: np.ndarray | None = None) -> np.ndarray:
    """Dequantize int8 + fp16 scale directly to normalized float16."""
    v_mm = np.memmap(shard_dir / "vec_i8.bin", dtype=np.int8, mode="r", shape=(rows, dim))
    s_mm = np.memmap(shard_dir / "vec_scale.f16", dtype=np.float16, mode="r", shape=(rows,))
    if pick is not None:
        v = np.asarray(v_mm[pick], dtype=np.float32)
        s = np.asarray(s_mm[pick], dtype=np.float32)[:, None]
    else:
        v = np.asarray(v_mm, dtype=np.float32)
        s = np.asarray(s_mm, dtype=np.float32)[:, None]
    v *= s
    norms = np.linalg.norm(v, axis=1, keepdims=True)
    v /= np.maximum(norms, 1e-12)
    return v.astype(np.float16)


def build_a1_index() -> dict:
    idx_p = MAP_DIR / "a1_index.json"
    if idx_p.exists():
        return json.loads(idx_p.read_text())
    MAP_DIR.mkdir(parents=True, exist_ok=True)
    shards = []
    offset = 0
    n_clean = 0
    n_contam = 0
    for sid in range(259):
        sd = A1_SHARDS / f"shard_{sid:06d}"
        m = json.loads((sd / "manifest.json").read_text())
        rows = int(m["rows"])
        is_c = m["split"] == "contaminated"
        shards.append({
            "shard_id": sid,
            "split": m["split"],
            "is_contaminated": is_c,
            "crawl": m["crawl"],
            "rows": rows,
            "offset": offset,
        })
        offset += rows
        if is_c:
            n_contam += rows
        else:
            n_clean += rows
    idx = {
        "n_shards": len(shards),
        "n_total": offset,
        "n_clean": n_clean,
        "n_contam": n_contam,
        "dim": 768,
        "shards": shards,
    }
    idx_p.write_text(json.dumps(idx, indent=2) + "\n")
    print(f"Built a1_index.json: {len(shards)} shards | total={offset:,} (clean={n_clean:,}, contam={n_contam:,})", flush=True)
    return idx


def phase_gpu() -> None:
    """All GPU work on RTX 5090 (~15 min): fit levels, DREAMS-2D, place all 131.18M docs, scale & space rooms."""
    oa_p1 = _load_mod("_oa_p1", REPO / "pipeline/scale/openalex_live/phase1_build_base.py")
    tol_p4 = _load_mod("_tol_p4", REPO / "pipeline/scale/colab_treeoflife233m/run_phase4_gsv.py")
    from basemap.recipe.dreams import dreams_opentsne_positions
    from basemap.recipe.place import chain_step
    from basemap.recipe.rooms import room_stats, space_rooms

    gpu_spherical_kmeans = oa_p1.gpu_spherical_kmeans
    exact_topk_gpu = oa_p1.exact_topk_gpu
    place_micro10_gpu = oa_p1.place_micro10_gpu
    fast_cut_rooms_kmeans = tol_p4.fast_cut_rooms_kmeans

    idx = build_a1_index()
    N = int(idx["n_total"])
    for lvl in (10, 15, 18, 20):
        (MAP_DIR / f"levels/{lvl}").mkdir(parents=True, exist_ok=True)

    # 1. Fit levels + world.npz on 16M stratified sample (~4 min!)
    if not (MAP_DIR / "world.npz").exists():
        t0 = time.monotonic()
        print(f"=== [GPU 1/3] Collecting 16M stratified sample across 259 A1 shards ({N:,} total) ===", flush=True)
        rng = np.random.default_rng(20261208)
        target_samp = 16_000_000
        parts = []
        for sh in idx["shards"]:
            sid = sh["shard_id"]
            rows = sh["rows"]
            take = max(1000, int(round(target_samp * rows / N)))
            take = min(take, rows)
            pick = np.sort(rng.choice(rows, size=take, replace=False))
            parts.append(load_shard_f16(A1_SHARDS / f"shard_{sid:06d}", rows, pick=pick))
        X_samp = np.concatenate(parts, axis=0)
        del parts
        print(f"  Sample ready: {len(X_samp):,} x 768 fp16 ({X_samp.nbytes/1e9:.1f} GB) in {time.monotonic()-t0:.1f}s", flush=True)

        # B=1,024 routing buckets + top-4 halo
        sub2m = X_samp[rng.choice(len(X_samp), min(2_000_000, len(X_samp)), replace=False)]
        C10 = gpu_spherical_kmeans(sub2m, 1024, n_iters=14, seed=10)
        halo10, _ = exact_topk_gpu(C10, C10, k=4, bq=1024)
        np.save(MAP_DIR / "levels/10/centroids.npy", C10)
        np.save(MAP_DIR / "levels/10/bucket_halo.i32.npy", halo10.astype(np.int32))
        del sub2m
        print(f"  Fitted B=1,024 routing buckets ({time.monotonic()-t0:.1f}s)", flush=True)

        # 2^15 = 32,768 top centroids on 4M subsample
        sub4m = X_samp[rng.choice(len(X_samp), min(4_000_000, len(X_samp)), replace=False)]
        C15 = gpu_spherical_kmeans(sub4m, 32768, n_iters=14, seed=15)
        np.save(MAP_DIR / "levels/15/centroids.npy", C15)
        del sub4m
        print(f"  Fitted 2^15 (32,768) centroids ({time.monotonic()-t0:.1f}s)", flush=True)

        # Bucket 16M sample into 1,024 buckets -> fused 2^18 (256/b) + 2^20 (1024/b)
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
            if len(Xb) < 1024:
                Xb = X_samp[rng.choice(len(X_samp), 2048, replace=False)]
            C18[bi * 256:(bi + 1) * 256] = gpu_spherical_kmeans(Xb, 256, n_iters=10, seed=18000 + bi)
            C20[bi * 1024:(bi + 1) * 1024] = gpu_spherical_kmeans(Xb, 1024, n_iters=10, seed=20000 + bi).astype(np.float16)
            if (bi + 1) % 256 == 0:
                print(f"  fitted L18+L20 buckets {bi+1}/1024 ({time.monotonic()-t0:.1f}s)", flush=True)
        del X_samp, bids, ord_b
        np.save(MAP_DIR / "levels/18/centroids.npy", C18)
        np.save(MAP_DIR / "levels/20/centroids.f16.npy", C20)

        # Exact GPU parents
        par18_15, _ = exact_topk_gpu(C18, C15, k=15, bq=4096)
        par20_18 = np.empty((1048576, 15), dtype=np.int32)
        C18_t = torch.nn.functional.normalize(torch.from_numpy(C18).to(dev), dim=1)
        for bi in range(1024):
            hb = halo10[bi]
            cand18 = torch.cat([torch.arange(int(x) * 256, (int(x) + 1) * 256, device=dev, dtype=torch.long) for x in hb])
            C18_h_T = C18_t[cand18].T.contiguous()
            q20 = torch.nn.functional.normalize(torch.from_numpy(C20[bi * 1024:(bi + 1) * 1024].astype(np.float32)).to(dev), dim=1)
            _, i_p = torch.topk(q20 @ C18_h_T, 15, dim=1)
            par20_18[bi * 1024:(bi + 1) * 1024] = cand18[i_p].int().cpu().numpy()
            del cand18, C18_h_T, q20, i_p
        del C18_t
        torch.cuda.empty_cache()
        np.savez(MAP_DIR / "parents.npz", p262144=par18_15, p1048576=par20_18)
        print(f"  Computed parents.npz ({time.monotonic()-t0:.1f}s)", flush=True)

        # DREAMS-openTSNE 2D on 2^15 + chain_step 15 -> 18 -> 20
        print("  Running DREAMS-openTSNE 2D on 2^15 (32,768) centroids...", flush=True)
        W15, d_meta = dreams_opentsne_positions(C15, dim=2, perplexity=30.0, lam=0.03, seed=0, threads=16)
        np.save(MAP_DIR / "top-2d-dreams.npy", W15.astype(np.float32))
        np.save(MAP_DIR / "top.npy", W15.astype(np.float32))
        (MAP_DIR / "top-2d-dreams.json").write_text(json.dumps(d_meta, indent=2))
        W18 = chain_step(C18, C15, W15, par18_15, rfrac=0.45, K=15)
        W20 = chain_step(C20.astype(np.float32), C18, W18, par20_18, rfrac=0.45, K=15)
        np.savez(MAP_DIR / "world.npz", W=W20.astype(np.float32), W15=W15.astype(np.float32), W18=W18.astype(np.float32))
        (MAP_DIR / "recipe.json").write_text(json.dumps({
            "sizes_coarse_to_fine": [32768, 262144, 1048576],
            "dim": 768, "map_dim": 2, "chain_k": 15, "chain_radius_frac": 0.45, "ridge_fraction": 0.1,
            "rows": N,
        }, indent=2))
        print(f"=== [GPU 1/3] Levels & world.npz COMPLETE in {time.monotonic()-t0:.1f}s ===", flush=True)

    # 2. Stream-place ALL 131.18M docs across 259 A1 shards (~10 min on RTX 5090!)
    if not (MAP_DIR / "c_mass.i64.npy").exists():
        t0 = time.monotonic()
        print(f"=== [GPU 2/3] Exact 4-bucket halo top-15 + GPU micro_source10 placement of {N:,} docs ===", flush=True)
        dev = torch.device("cuda")
        C10 = np.load(MAP_DIR / "levels/10/centroids.npy").astype(np.float32)
        B16_T = torch.nn.functional.normalize(torch.from_numpy(C10).to(dev), dim=1).half().T.contiguous()
        halo10 = np.load(MAP_DIR / "levels/10/bucket_halo.i32.npy").astype(np.int32)
        C20_t = torch.from_numpy(np.load(MAP_DIR / "levels/20/centroids.f16.npy")).to(dev)
        W20_t = torch.from_numpy(np.load(MAP_DIR / "world.npz")["W"][:, :2].astype(np.float32)).to(dev)

        K_PAR = 15
        root_w = torch.tensor([1.0 / (k + 1.0) ** 0.5 for k in range(K_PAR)], device=dev, dtype=torch.float64)
        w_norm = (root_w * root_w)
        w_norm = w_norm / w_norm.sum()
        root_w = torch.sqrt(w_norm)
        eye_k = torch.eye(K_PAR, device=dev, dtype=torch.float64).unsqueeze(0)

        cell_mm = np.lib.format.open_memmap(MAP_DIR / "cell.i32.npy", mode="w+", dtype=np.int32, shape=(N,))
        cos1_mm = np.lib.format.open_memmap(MAP_DIR / "cos1.f32.npy", mode="w+", dtype=np.float32, shape=(N,))
        layer_mm = np.lib.format.open_memmap(MAP_DIR / "layer.f32.npy", mode="w+", dtype=np.float32, shape=(N, 2))
        c_mass = np.zeros(1048576, dtype=np.int64)

        for si, sh in enumerate(idx["shards"]):
            sid = sh["shard_id"]
            a_b = sh["offset"]
            n_b = sh["rows"]
            X_sh = load_shard_f16(A1_SHARDS / f"shard_{sid:06d}", n_b)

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
                C_h_T = C20_t[cand].T.contiguous()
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
            if (si + 1) % 25 == 0 or si == len(idx["shards"]) - 1:
                print(
                    f"  placed {si+1}/{len(idx['shards'])} shards ({a_b+n_b:,}/{N:,} docs, "
                    f"med_cos1={float(np.median(cos1_mm[a_b:a_b+n_b:100])):.4f}, {time.monotonic()-t0:.1f}s)",
                    flush=True,
                )

        cell_mm.flush(); cos1_mm.flush(); layer_mm.flush()
        np.save(MAP_DIR / "c_mass.i64.npy", c_mass)
        sc_samp = np.asarray(cos1_mm[::100], dtype=np.float32)
        c1_stats = {
            "n_rows": N,
            "live_cells": int((c_mass > 0).sum()),
            "cos1_p05": round(float(np.percentile(sc_samp, 5.0)), 4),
            "median_cos1": round(float(np.median(sc_samp)), 4),
            "cos1_p95": round(float(np.percentile(sc_samp, 95.0)), 4),
        }
        (MAP_DIR / "cos1_stats.json").write_text(json.dumps(c1_stats, indent=2))
        del B16_T, C20_t, W20_t
        torch.cuda.empty_cache()
        print(f"=== [GPU 2/3] Placement COMPLETE in {time.monotonic()-t0:.1f}s! {c1_stats} ===", flush=True)

    # 3. Canonical scaling (med room radius = 0.2306) & rooms.npz (1,800 rooms, space_rooms on GPU ~5s!)
    if not (MAP_DIR / "rooms.npz").exists():
        t0 = time.monotonic()
        print("=== [GPU 3/3] Scaling to room_radius=0.2306 & building rooms.npz (1,800 rooms) ===", flush=True)
        W20 = np.load(MAP_DIR / "world.npz")["W"][:, :2].astype(np.float64)
        c_mass = np.load(MAP_DIR / "c_mass.i64.npy")
        n_rooms = 1800
        node_room, _ = fast_cut_rooms_kmeans(W20, c_mass, n_rooms, seed=0)
        rmass, rcen, rrad = room_stats(W20, c_mass, node_room, n_rooms)
        med_r = float(np.median(rrad[rrad > 0]))
        if not (MAP_DIR / "scale.json").exists():
            s_fac = 0.2306 / max(med_r, 1e-9)
            z_w = dict(np.load(MAP_DIR / "world.npz"))
            np.savez(MAP_DIR / "world.npz", **{k: (v * s_fac).astype(np.float32) for k, v in z_w.items()})
            np.save(MAP_DIR / "top.npy", (np.load(MAP_DIR / "top.npy") * s_fac).astype(np.float32))
            L_mm = np.load(MAP_DIR / "layer.f32.npy", mmap_mode="r+")
            for a in range(0, len(L_mm), 1 << 24):
                L_mm[a:a + (1 << 24)] = L_mm[a:a + (1 << 24)] * np.float32(s_fac)
            L_mm.flush(); del L_mm
            W20 = np.load(MAP_DIR / "world.npz")["W"][:, :2].astype(np.float64)
            rmass, rcen, rrad = room_stats(W20, c_mass, node_room, n_rooms)
            (MAP_DIR / "scale.json").write_text(json.dumps({
                "scale": s_fac, "med_rrad_before": med_r, "med_rrad_after": float(np.median(rrad[rrad > 0])),
                "rooms": n_rooms, "room_radius": 0.2306,
            }, indent=2))
        rspaced = space_rooms(rcen, rrad, scale=1.5, gap=1.3, device="cuda")
        np.savez(
            MAP_DIR / "rooms.npz",
            node_room=node_room.astype(np.int32),
            node_room_display=node_room.astype(np.int32),
            n_rooms=int(n_rooms),
            rmass=rmass, rcen=rcen, rrad=rrad, rspaced=rspaced,
        )
        torch.cuda.empty_cache()
        print(f"=== [GPU 3/3] rooms.npz DONE in {time.monotonic()-t0:.1f}s! GPU IS NOW FREE! ===", flush=True)


def quality_bucket_label(pp: float, mp: float) -> tuple[int, str]:
    # 0: Elite (>=0.95), 1: High (0.85-0.95), 2: Good (0.70-0.85), 3: Borderline (0.50-0.70), 4: Stage-3 Rescue (<0.50), 5: Unknown
    if np.isnan(pp):
        return 5, "Unknown"
    if pp >= 0.95:
        return 0, "Elite (≥0.95)"
    if pp >= 0.85:
        return 1, "High (0.85–0.95)"
    if pp >= 0.70:
        return 2, "Good (0.70–0.85)"
    if pp >= 0.50:
        return 3, "Mid (0.50–0.70)"
    return 4, "Stage-3 Rescue (<0.50)"


QUALITY_VOCAB = ["Elite (≥0.95)", "High (0.85–0.95)", "Good (0.70–0.85)", "Mid (0.50–0.70)", "Stage-3 Rescue (<0.50)"]
DUP_VOCAB = ["Unique (1)", "2–5 copies", "6–25 copies", "26–100 copies", "100+ syndicated"]


def dup_bucket(ec: int) -> int:
    if ec <= 1:
        return 0
    if ec <= 5:
        return 1
    if ec <= 25:
        return 2
    if ec <= 100:
        return 3
    return 4


def phase_cpu() -> None:
    """100% CPU build of hexmap layout, balanced medoids, full-corpus facets, $0 names, bake, info & verify!"""
    fw_p4 = _load_mod("_fw_p4", REPO / "pipeline/scale/colab_fineweb1b/run_phase4_gsv.py")
    from hexmap import bake as BK
    from hexmap import facets as FA
    from hexmap import steps as ST
    from hexmap import text as TX
    from hexmap.bake import index_bundle
    from hexmap.config import load as load_config
    from scale.atlantic_cc.decon_taxonomy import (
        LEAK_TIER_VOCAB,
        build_priority_ev_vocab,
        resolve_decon_match,
    )
    from scale.atlantic_cc.metadata_clean import (
        SECTOR_VOCAB,
        classify_domain,
        clean_h1_and_snippet,
    )

    os.nice(10)
    t0 = time.monotonic()
    idx = build_a1_index()
    N = int(idx["n_total"])
    cfg = load_config(CONFIG)
    cfg.work.mkdir(parents=True, exist_ok=True)
    m_link = cfg.work / "map"
    if not m_link.exists() and not m_link.is_symlink():
        m_link.symlink_to(MAP_DIR)
    (cfg.work / "map.json").write_text(json.dumps({
        "mode": "build",
        "recipe": json.loads((MAP_DIR / "recipe.json").read_text()),
        "scale": json.loads((MAP_DIR / "scale.json").read_text()),
        "cos1_stats": json.loads((MAP_DIR / "cos1_stats.json").read_text()),
    }, indent=2))

    # 1. hexmap step_layout
    w_base = cfg.target_work("base")
    if not (w_base / "layout.npz").exists():
        print("=== [CPU 1/6] Running hexmap step_layout (1.05M cells -> 1,800 clusters -> 45 families) ===", flush=True)
        ST.step_layout(cfg, "base")
    L = dict(np.load(w_base / "layout.npz"))
    cq, cr, ccl, fam = L["cq"], L["cr"], L["ccl"], L["fam"]
    coc = L["cell_of_cent"].astype(np.int32)
    nc = len(cq)
    print(f"  Layout loaded: {nc:,} live hex cells, {int(ccl.max())+1} clusters, {int(fam.max())+1} families ({time.monotonic()-t0:.1f}s)", flush=True)

    # 2. Balanced top-64 medoid selection per cell (coll 0 = clean [0..248], coll 1 = contam [0..9]!)
    # Note: in a1_index.json, shards 0..9 are contam (first n_contam rows), shards 10..258 are clean!
    print("=== [CPU 2/6] Selecting balanced top-64 medoids per cell (clean + guaranteed contaminated overlay) ===", flush=True)
    cell_mm = np.load(MAP_DIR / "cell.i32.npy", mmap_mode="r")
    cos1_mm = np.load(MAP_DIR / "cos1.f32.npy", mmap_mode="r")
    n_contam = int(idx["n_contam"])
    n_clean = int(idx["n_clean"])

    # Clean rows live at [n_contam .. N); contam rows live at [0 .. n_contam)
    cl_r, cl_c, cl_s, cl_cnt = fw_p4.select_top_medoids_wave(
        cell_mm[n_contam:], cos1_mm[n_contam:], coc, nc, k_cap=64
    )
    cl_r = cl_r.astype(np.int64) + np.int64(n_contam)
    co_r, co_c, co_s, co_cnt = fw_p4.select_top_medoids_wave(
        cell_mm[:n_contam], cos1_mm[:n_contam], coc, nc, k_cap=32
    )
    co_r = co_r.astype(np.int64)
    # Merge: up to 64 medoids per cell; mixed cells get up to 32 contaminated medoids + 32 clean!
    sel_coll, sel_ref, sel_starts, _ = fw_p4.merge_balanced_medoids(
        [(0, cl_r, cl_c, cl_s), (1, co_r, co_c, co_s)],
        nc=nc, cap_pure=64, cap_mixed=64, quota_each=32,
    )
    sel_ref = sel_ref.astype(np.int64, copy=False)
    counts_full = (cl_cnt + co_cnt).astype(np.int64)
    coll_counts_cell = np.stack([cl_cnt, co_cnt], axis=1).astype(np.int64)
    n_med = len(sel_ref)
    print(
        f"  Selected {n_med:,} total medoids across {nc:,} cells "
        f"(cells with contaminated docs: {int((co_cnt > 0).sum()):,}) in {time.monotonic()-t0:.1f}s",
        flush=True,
    )

    # Map each selected global row_id -> (medoid_idx, hex_cell, slot_in_cell) for O(1) lookup while streaming 259 parquets!
    med_cell = np.repeat(np.arange(nc, dtype=np.int32), np.diff(sel_starts))
    med_slot = np.arange(n_med, dtype=np.int64) - np.repeat(sel_starts[:-1], np.diff(sel_starts))
    # Sort selected global row_ids so each shard can find its medoids with fast binary search!
    ord_ref = np.argsort(sel_ref, kind="stable")
    sorted_refs = sel_ref[ord_ref].astype(np.int64, copy=False)

    # 3. Pass 1 over 259 meta.parquet files: find top-48 domains + top-32 eval_match vocab, AND collect medoid records + label_samples!
    print("=== [CPU 3/6] Streaming all 259 meta.parquet shards (medoids + label samples + full-corpus vocab/facets) ===", flush=True)
    # First quick domain/eval_match vocab pass (only reading `domain` + `decon_matches` columns = ~20s!)
    dom_tot = Counter()
    ev_tot = Counter()
    for sh in idx["shards"]:
        sid = sh["shard_id"]
        pp = A1_SHARDS / f"shard_{sid:06d}/meta.parquet"
        t_d = pq.read_table(pp, columns=["domain", "decon_matches"] if sh["is_contaminated"] else ["domain"])
        vc_d = t_d["domain"].value_counts()
        for item in vc_d.to_pylist():
            v = item["values"]
            if v:
                dom_tot[v] += int(item["counts"])
        if sh["is_contaminated"]:
            vc_e = t_d["decon_matches"].value_counts()
            for item in vc_e.to_pylist():
                v = item["values"]
                if v:
                    ev_tot[resolve_decon_match(v)[0]] += int(item["counts"])
    dom_vocab = [k for k, _ in dom_tot.most_common(48)]
    dom_to_id = {d: i for i, d in enumerate(dom_vocab)}
    ev_vocab = build_priority_ev_vocab(dict(ev_tot), max_values=32, min_tier12_slots=24)
    ev_to_id = {e: i for i, e in enumerate(ev_vocab)}
    dom_to_sec = {d: s for d in dom_tot for s in (classify_domain(d)[0],) if s >= 0}
    print(f"  Vocab ready ({time.monotonic()-t0:.1f}s): top domains={dom_vocab[:6]} | top evals={ev_vocab[:6]} | sec_mapped={len(dom_to_sec):,}", flush=True)

    # Full-corpus facet count tables (exact across all 131.18M docs!)
    Y_EDGES = [2013.0, 2015.0, 2017.0, 2019.0, 2021.0, 2023.0, 2025.0]
    Y_ARR = np.array(Y_EDGES, dtype=np.float32)
    NY = len(Y_EDGES) + 1  # 8 bins + 1 no-value
    NS = len(SECTOR_VOCAB)
    ND = len(dom_vocab)
    NQ = len(QUALITY_VOCAB)
    NDUP = len(DUP_VOCAB)
    NLT = len(LEAK_TIER_VOCAB)
    NEV = len(ev_vocab)

    cnt_y = np.zeros((nc, NY + 1), dtype=np.int64)
    cnt_sec = np.zeros((nc, NS + 1), dtype=np.int64)
    cnt_d = np.zeros((nc, ND + 1), dtype=np.int64)
    cnt_q = np.zeros((nc, NQ + 1), dtype=np.int64)
    cnt_dup = np.zeros((nc, NDUP + 1), dtype=np.int64)
    cnt_lt = np.zeros((nc, NLT + 1), dtype=np.int64)
    cnt_ev = np.zeros((nc, NEV + 1), dtype=np.int64)

    # Lightweight per-cell top-6 label samples for $0 domain + H1 keyphrase naming
    bk_dir = WORK_ROOT / "medoid_buckets"
    n_bk = 64
    bk_div = (nc + n_bk - 1) // n_bk
    reuse_medoids_and_names = (bk_dir / f"b_{n_bk - 1:02d}.bin").exists() and (w_base / "names.json").exists()
    if reuse_medoids_and_names:
        print("  Reusing existing 64 medoid_buckets + 4-tier names (running fast columnar-only facet pass ~45s)!", flush=True)
        label_samples = None
        bk_files = None
    else:
        label_samples: list[list[tuple[str, str, str]]] = [[] for _ in range(nc)]
        shutil.rmtree(bk_dir, ignore_errors=True)
        bk_dir.mkdir(parents=True, exist_ok=True)
        bk_files = [open(bk_dir / f"b_{bi:02d}.bin", "wb") for bi in range(n_bk)]
    import struct

    for si, sh in enumerate(idx["shards"]):
        sid = sh["shard_id"]
        a_b = sh["offset"]
        n_b = sh["rows"]
        is_c = sh["is_contaminated"]
        pp = A1_SHARDS / f"shard_{sid:06d}/meta.parquet"

        ch_sh = coc[np.asarray(cell_mm[a_b:a_b + n_b], dtype=np.int32)]
        want_cols = ["domain", "year", "pooled_prob", "exact_copies"] + (["decon_matches"] if is_c else [])
        if not reuse_medoids_and_names:
            want_cols = ["url", "domain", "year", "h1", "snippet", "pooled_prob", "modernbert_prob", "exact_copies", "decon_matches"]
        tbl = pq.read_table(pp, columns=want_cols)

        # Vectorized facet accumulation for this shard!
        yrs = tbl["year"].to_numpy(zero_copy_only=False).astype(np.int16)
        yb = np.full(n_b, NY, dtype=np.uint8)
        ok_y = (yrs >= 2000) & (yrs <= 2030)
        if ok_y.any():
            yb[ok_y] = np.searchsorted(Y_ARR, yrs[ok_y].astype(np.float32), side="right").astype(np.uint8)
        np.add.at(cnt_y, (ch_sh, yb), 1)

        pps = tbl["pooled_prob"].to_numpy(zero_copy_only=False).astype(np.float32)
        qb = np.full(n_b, NQ, dtype=np.uint8)
        ok_p = ~np.isnan(pps)
        if ok_p.any():
            v = pps[ok_p]
            qtmp = np.full(len(v), 4, dtype=np.uint8)
            qtmp[v >= 0.50] = 3
            qtmp[v >= 0.70] = 2
            qtmp[v >= 0.85] = 1
            qtmp[v >= 0.95] = 0
            qb[ok_p] = qtmp
        np.add.at(cnt_q, (ch_sh, qb), 1)

        ecs = tbl["exact_copies"].to_numpy(zero_copy_only=False).astype(np.int64)
        dupb = np.full(n_b, 4, dtype=np.uint8)
        dupb[ecs <= 100] = 3
        dupb[ecs <= 25] = 2
        dupb[ecs <= 5] = 1
        dupb[ecs <= 1] = 0
        np.add.at(cnt_dup, (ch_sh, dupb), 1)

        dom_list = tbl["domain"].to_pylist()
        db = np.fromiter((dom_to_id.get(x, ND) for x in dom_list), dtype=np.uint8, count=n_b)
        np.add.at(cnt_d, (ch_sh, db), 1)
        secb = np.fromiter((dom_to_sec.get(x, NS) for x in dom_list), dtype=np.uint8, count=n_b)
        np.add.at(cnt_sec, (ch_sh, secb), 1)

        if is_c:
            dm_list = tbl["decon_matches"].to_pylist()
            ev_res = [resolve_decon_match(x) for x in dm_list]
            evb = np.fromiter((ev_to_id.get(r[0], NEV) for r in ev_res), dtype=np.uint8, count=n_b)
            ltb = np.fromiter((r[2] for r in ev_res), dtype=np.uint8, count=n_b)
            np.add.at(cnt_ev, (ch_sh, evb), 1)
            np.add.at(cnt_lt, (ch_sh, ltb), 1)

        if not reuse_medoids_and_names:
            lo_m = int(np.searchsorted(sorted_refs, a_b, side="left"))
            hi_m = int(np.searchsorted(sorted_refs, a_b + n_b, side="left"))
            if hi_m > lo_m:
                h1_list = tbl["h1"].to_pylist()
                sn_list = tbl["snippet"].to_pylist()
                u_list = tbl["url"].to_pylist()
                dm_list_m = tbl["decon_matches"].to_pylist() if is_c else None

                for pos_m in range(lo_m, hi_m):
                    g_row = int(sorted_refs[pos_m])
                    m_idx = int(ord_ref[pos_m])
                    loc = g_row - a_b
                    c_i = int(med_cell[m_idx])
                    sl_i = int(med_slot[m_idx])
                    dom_s = (dom_list[loc] or "").strip()[:80]
                    u_s = (u_list[loc] or "")[:360]
                    h1_c, sn_c = clean_h1_and_snippet(h1_list[loc], sn_list[loc], u_s, dom_s)
                    sec_idx, sec_lbl, brand_lbl = classify_domain(dom_s)
                    if sl_i < 6:
                        label_samples[c_i].append((h1_c, brand_lbl or dom_s, ""))
                    q_idx = int(qb[loc])
                    q_str = QUALITY_VOCAB[q_idx] if q_idx < NQ else "Unknown"
                    rec_d = {
                        "t": h1_c or brand_lbl or dom_s or "Untitled",
                        "s": sn_c,
                        "d": dom_s,
                        "sec": sec_lbl if sec_idx >= 0 else "Other",
                        "y": int(yrs[loc]),
                        "q": q_str,
                        "u": u_s,
                    }
                    if is_c:
                        _, disp_ev, _, lt_lbl = resolve_decon_match(dm_list_m[loc])
                        rec_d["ev"] = disp_ev
                        rec_d["lt"] = lt_lbl
                    else:
                        rec_d["dup"] = DUP_VOCAB[int(dupb[loc])]
                    jb = json.dumps(rec_d, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    bi = c_i // bk_div
                    bk_files[bi].write(struct.pack("<II", m_idx, len(jb)))
                    bk_files[bi].write(jb)

        if (si + 1) % 30 == 0 or si == len(idx["shards"]) - 1:
            print(f"  streamed {si+1}/259 meta shards ({time.monotonic()-t0:.1f}s)", flush=True)

    if bk_files is not None:
        for bf in bk_files:
            bf.close()

    # 4. Build $0 4-tier names (top_domain · H1_keyphrase)
    if not reuse_medoids_and_names:
        print("=== [CPU 4/6] Building $0 4-tier names (cells, districts, 1,800 clusters, 45 families) ===", flush=True)
        fw_p4.build_medoid_celltext_and_names(cfg, "base", L, counts_full, label_samples, prev_work=None)
        del label_samples

    # 5. Write medoid-capped hexmap bundle + bake + bake_text + bucketed baked/info/
    print("=== [CPU 5/6] Writing hexmap bundle, baking LODs, text & bucketed baked/info/ ===", flush=True)
    cs = list(cfg.collections)
    collections_tab = ST.collections_table(cfg, cs, [int(n_clean), int(n_contam)], "base")
    fw_p4.write_medoid_text_bundle(
        cfg, "base", BUNDLE_DIR,
        title=cfg.map["title"], readme=cfg.map["readme"],
        L=L, counts_full=counts_full, coll_counts_cell=coll_counts_cell,
        sel_coll=sel_coll, sel_ref=sel_ref, sel_starts=sel_starts,
        collections_tab=collections_tab,
    )
    BK.bake(BUNDLE_DIR, workers=16)
    TX.bake_text(cfg, BUNDLE_DIR, "base")

    # Write baked/info/ matching hexmap/info.py BYTE-FOR-BYTE (info-1: cells.bin 16B/cell + f{j}.gzm JSONL)!
    from hexmap import info as INF
    info_dir = BUNDLE_DIR / "baked/info"
    shutil.rmtree(info_dir, ignore_errors=True)
    info_dir.mkdir(parents=True, exist_ok=True)
    target_mib = int(cfg.sec("info").get("file_mib", 64)) * (1 << 20)
    info_files_meta: list[str] = []
    table = np.zeros(nc, INF.TABLE)
    fh = None
    pos_f = 0

    def open_next_info():
        nonlocal fh, pos_f
        if fh is not None:
            fh.close()
        j = len(info_files_meta)
        rel = f"baked/info/f{j}.gzm"
        info_files_meta.append(rel)
        fh = open(BUNDLE_DIR / rel, "wb")
        pos_f = 0

    t_inf0 = time.monotonic()
    for bi in range(n_bk):
        c_lo = bi * bk_div
        c_hi = min(nc, (bi + 1) * bk_div)
        if c_lo >= c_hi:
            continue
        b_path = bk_dir / f"b_{bi:02d}.bin"
        raw_b = b_path.read_bytes()
        b_path.unlink()
        rec_by_mid: dict[int, bytes] = {}
        pos = 0
        n_raw = len(raw_b)
        while pos < n_raw:
            m_id, ln = struct.unpack_from("<II", raw_b, pos)
            pos += 8
            rec_by_mid[m_id] = raw_b[pos:pos + ln]
            pos += ln
        del raw_b

        for ci in range(c_lo, c_hi):
            a_m, b_m = int(sel_starts[ci]), int(sel_starts[ci + 1])
            parts_j = [rec_by_mid.get(m_id, b"{}") for m_id in range(a_m, b_m)]
            comp = gzip.compress(b"\n".join(parts_j), compresslevel=5, mtime=0)
            if fh is None or pos_f + len(comp) > target_mib:
                open_next_info()
            fh.write(comp)
            table[ci] = (len(info_files_meta) - 1, 0, len(comp), pos_f)
            pos_f += len(comp)
        del rec_by_mid

    if fh is not None:
        fh.close()
    shutil.rmtree(bk_dir, ignore_errors=True)
    table.tofile(info_dir / "cells.bin")
    info_bytes = sum(p.stat().st_size for p in info_dir.iterdir())

    coll_info = {c.key: ST.collection_info(c) for c in cs}
    man = json.loads((BUNDLE_DIR / "manifest.json").read_text())
    man.setdefault("baked", {})["info"] = {
        "version": "info-1",
        "cells": "baked/info/cells.bin",
        "record": "16 bytes per cell (cells.bin order): u16 file, u16 reserved, u32 length, u64 offset",
        "files": info_files_meta,
        "files_from_base": 0,
        "member": "gzip of UTF-8 text: one JSON object per line, line i = member i of the cell in members order",
        "collections": coll_info,
        "bytes": int(info_bytes),
        "seconds": round(time.monotonic() - t_inf0, 1),
        "cells_reusing_base": 0,
    }

    # 6. Write exact full-corpus vectorized columnar facets (Year, Domain, Quality, Duplication, Eval Benchmark)!
    print("=== [CPU 6/6] Writing full-corpus vectorized facets (131.18M docs) & finalizing manifest ===", flush=True)
    f_dir = BUNDLE_DIR / "baked/facets"
    f_dir.mkdir(parents=True, exist_ok=True)
    all_col_keys = ["atlantic_clean", "atlantic_contam"]
    facets_meta = {}

    def save_facet_bin(key: str, cnt: np.ndarray, meta_d: dict):
        tbl_u2 = np.minimum(cnt, 65535).astype("<u2")
        rel = f"baked/facets/{key}.bin"
        (BUNDLE_DIR / rel).write_bytes(tbl_u2.tobytes())
        (BUNDLE_DIR / (rel + ".gz")).write_bytes(gzip.compress(tbl_u2.tobytes(), 6, mtime=0))
        tot = cnt.sum(0)
        n_bins = cnt.shape[1] - 1
        meta_d.update({
            "file": rel, "dtype": "<u2",
            "totals": [int(x) for x in tot[:n_bins]],
            "no_value": int(tot[n_bins]),
            "pictures": int(tot.sum()),
            "saturated_cells": int((cnt > 65535).any(1).sum()),
        })
        facets_meta[key] = meta_d

    save_facet_bin("year", cnt_y, {
        "label": "Crawl Year", "kind": "number", "field": "y", "value_field": "y",
        "edges": Y_EDGES, "bins": FA.bin_labels(Y_EDGES), "open_ended": True, "rule": "explicit",
        "coverage": 1.0, "collections": all_col_keys,
        "layout": f"cells x {NY+1}: {NY} bins, then no-value; saturates at 65535",
    })
    save_facet_bin("sector", cnt_sec, {
        "label": "Web Sector", "kind": "category", "field": "sec", "value_field": "sec",
        "values": SECTOR_VOCAB, "collections": all_col_keys,
        "layout": f"cells x {NS+1}: 12 Web Sectors, then other/unregistered; saturates at 65535",
    })
    save_facet_bin("domain", cnt_d, {
        "label": "Domain", "kind": "category", "field": "d", "value_field": "d",
        "values": dom_vocab, "collections": all_col_keys,
        "layout": f"cells x {ND+1}: top {ND} domains, then other/none; saturates at 65535",
    })
    save_facet_bin("quality", cnt_q, {
        "label": "Curation Quality", "kind": "category", "field": "q", "value_field": "q",
        "values": QUALITY_VOCAB, "collections": all_col_keys,
        "layout": f"cells x {NQ+1}: Generative Curation pooled_prob tiers, then unknown; saturates at 65535",
    })
    save_facet_bin("duplication", cnt_dup, {
        "label": "Exact Copies", "kind": "category", "field": "dup", "value_field": "dup",
        "values": DUP_VOCAB, "collections": all_col_keys,
        "layout": f"cells x {NDUP+1}: exact_copies tiers, then none; saturates at 65535",
    })
    save_facet_bin("leak_tier", cnt_lt, {
        "label": "Contamination Tier", "kind": "category", "field": "lt", "value_field": "lt",
        "values": LEAK_TIER_VOCAB, "collections": ["atlantic_contam"],
        "layout": f"cells x {NLT+1}: Tier 1..4 contamination severity, then none; saturates at 65535",
    })
    save_facet_bin("eval_match", cnt_ev, {
        "label": "Eval Benchmark", "kind": "category", "field": "ev", "value_field": "ev",
        "values": ev_vocab, "collections": ["atlantic_contam"],
        "layout": f"cells x {NEV+1}: Tier-prioritized decon_matches benchmark labels, then other; saturates at 65535",
    })

    man["baked"]["facets"] = facets_meta
    (BUNDLE_DIR / "manifest.json").write_text(json.dumps(man, indent=1))
    (BUNDLE_DIR / "manifest.json.gz").write_bytes(gzip.compress((BUNDLE_DIR / "manifest.json").read_bytes(), 9, mtime=0))
    index_bundle(BUNDLE_DIR)

    # Quick sanity verification using canonical hexmap.info.read_back!
    big = [p for p in BUNDLE_DIR.rglob("*") if p.is_file() and p.stat().st_size > 256 * (1 << 20)]
    assert not big, f"Files > 256 MiB: {big}"
    rng_v = np.random.default_rng(7)
    for ci in rng_v.choice(nc, size=50, replace=False):
        rec0 = INF.read_back(BUNDLE_DIR, man, int(ci), 0)
        assert isinstance(rec0, dict) and "t" in rec0, f"Bad info read_back at cell {ci}: {rec0}"

    tot_gb = sum(p.stat().st_size for p in BUNDLE_DIR.rglob("*") if p.is_file()) / 1e9
    print(
        f"=== ATLANTIC-100M HEXMAP BUNDLE COMPLETE & VERIFIED in {(time.monotonic()-t0)/60:.1f}m! ===\n"
        f"  Bundle : {BUNDLE_DIR} ({tot_gb:.2f} GB, {len(info_files_meta)} info files, 0 files >256MiB)\n"
        f"  Docs   : {N:,} total ({n_clean:,} clean + {n_contam:,} eval-contaminated gold overlay)\n"
        f"  Cells  : {nc:,} hexes | 1,800 clusters | 45 families | 7 full-corpus facets!",
        flush=True,
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["gpu", "cpu", "all"], required=True)
    args = ap.parse_args()
    if args.phase in ("gpu", "all"):
        phase_gpu()
    if args.phase in ("cpu", "all"):
        phase_cpu()


if __name__ == "__main__":
    main()
