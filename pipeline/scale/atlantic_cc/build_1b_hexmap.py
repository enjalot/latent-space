"""Build Recipe v2 2D Map + Hexmap Bundle for Full Atlantic-CC v1.0 (1.065B docs, 2^21 = 2.10M hexes)!

Prepared for local gsv RTX 5090 execution once GPU is free (0 Colab CUs, 0 network upload):
  --phase prep : (100% CPU, ~2s)
      Verifies all 2,510 committed shards (A1 on /data + A2/A3 symlinked from /archive) and builds
      `/data2/hunt-lab/hexmap/build/atlantic1b/map_v2_2d/a3_1b_index.json` + validates config & disk headroom.

  --phase gpu  : (gsv RTX 5090, ~1.5-2.0h total, 100% shard-level resumable!)
      1. Collect 32M stratified sample in compact int8+fp16 (~24.6 GB RAM) across all 2,510 shards (~45s).
      2. Fit B=1,024 routing buckets -> 2^15 (32,768) -> fused bucketed 2^18 (262,144) & 2^21 (2,097,152) centroids.
      3. Compute exact GPU parents (`parents.npz`), DREAMS-openTSNE 2D (16 CPU threads), `chain_step` -> `world.npz`.
      4. Stream-place ALL 2,510 shards (1,065,291,603 docs) through 4-bucket halo top-15 (8,192 candidates)
         + GPU `micro_source10` placement with background shard prefetch & resumable `placed_done.npy` bitmap ->
         `cell.i32.npy` (4.26 GB), `cos1.f32.npy` (4.26 GB), `layer.f32.npy` (8.52 GB), `c_mass.i64.npy`.
      5. Scale to canonical room_radius=0.2306 & build `rooms.npz` (2,400 rooms, `space_rooms` on GPU).
      --> GPU IS IMMEDIATELY FREE after `--phase gpu`!

  --phase cpu  : (100% CPU, ~40-60m, zero GPU)
      6. `hexmap` `step_layout` (`2,097,152` cells -> 2,400 clusters -> 50 families).
      7. Select balanced top-64 medoids per cell (clean + guaranteed contaminated gold overlay).
      8. Prefetched streaming pass over all 2,510 `meta.parquet` files for:
           - Full-corpus vectorized facets (`year`, `domain`, `quality`, `duplication`, `eval_match`) across 1.065B docs
           - Medoid preview records + top-6 label samples for `$0` `top_domain · H1_keyphrase` 4-tier names
      9. Write medoid-capped `hexmap` bundle `/data2/hunt-lab/hexmap/atlantic1b`, run `bake`, `bake_text`,
         bucketed `baked/info/`, vectorized columnar `facets`, and full read-back verification!
      10. Optionally (`--register-viewer`) symlink into `/data2/hunt-lab/hexmap/serve-text/hunt-lab/data/hexmap/atlantic1b`
          and add an entry to `/data2/hunt-lab/hexmap/serve-text/hexmap/config.js`.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import importlib.util
import json
import os
import shutil
import struct
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[3]
BASEMAP = Path("/home/enjalot/code/latent-basemap")
SHARDS_ROOT = Path("/data/atlantic-cc/rung_a1/shards")  # A1 local + A2/A3 symlinked from /archive
WORK_ROOT = Path("/data2/hunt-lab/hexmap/build/atlantic1b")
MAP_DIR = WORK_ROOT / "map_v2_2d"
BUNDLE_DIR = Path("/data2/hunt-lab/hexmap/atlantic1b")
CONFIG = REPO / "configs/atlantic1b_gsv.toml"
SERVE_DATA = Path("/data2/hunt-lab/hexmap/serve-text/hunt-lab/data/hexmap")
VIEWER_CONFIG_JS = Path("/data2/hunt-lab/hexmap/serve-text/hexmap/config.js")

N_SHARDS_EXPECTED = 2510
DIM = 768
N_BUCKETS = 1024
L15_K = 32768
L18_PER_B = 256
L18_K = N_BUCKETS * L18_PER_B          # 262,144 (2^18)
L21_PER_B = 2048
L21_K = N_BUCKETS * L21_PER_B          # 2,097,152 (2^21)
N_ROOMS = 2400

sys.path.insert(0, str(REPO / "pipeline"))
sys.path.insert(0, str(BASEMAP))

QUALITY_VOCAB = ["Elite (≥0.95)", "High (0.85–0.95)", "Good (0.70–0.85)", "Mid (0.50–0.70)", "Stage-3 Rescue (<0.50)"]
DUP_VOCAB = ["Unique (1)", "2–5 copies", "6–25 copies", "26–100 copies", "100+ syndicated"]


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def dequant_i8_to_f16(v_i8: np.ndarray, s_f16: np.ndarray) -> np.ndarray:
    """Dequantize int8 + fp16 scale -> unit-normalized float16."""
    v = np.asarray(v_i8, dtype=np.float32) * np.asarray(s_f16, dtype=np.float32)[:, None]
    norms = np.linalg.norm(v, axis=1, keepdims=True)
    v /= np.maximum(norms, 1e-12)
    return v.astype(np.float16)


def load_shard_f16(shard_dir: Path, rows: int, dim: int = DIM, pick: np.ndarray | None = None) -> np.ndarray:
    """Read int8 + fp16 scale from shard_dir and return normalized float16."""
    if pick is not None:
        v_mm = np.memmap(shard_dir / "vec_i8.bin", dtype=np.int8, mode="r", shape=(rows, dim))
        s_mm = np.memmap(shard_dir / "vec_scale.f16", dtype=np.float16, mode="r", shape=(rows,))
        return dequant_i8_to_f16(v_mm[pick], s_mm[pick])
    v = np.fromfile(shard_dir / "vec_i8.bin", dtype=np.int8).reshape(rows, dim)
    s = np.fromfile(shard_dir / "vec_scale.f16", dtype=np.float16)
    return dequant_i8_to_f16(v, s)


def load_shard_i8_sample(shard_dir: Path, rows: int, pick: np.ndarray, dim: int = DIM) -> tuple[np.ndarray, np.ndarray]:
    """Read raw int8 + fp16 scale subset (half the RAM of fp16!)."""
    v_mm = np.memmap(shard_dir / "vec_i8.bin", dtype=np.int8, mode="r", shape=(rows, dim))
    s_mm = np.memmap(shard_dir / "vec_scale.f16", dtype=np.float16, mode="r", shape=(rows,))
    return np.array(v_mm[pick], dtype=np.int8, copy=True), np.array(s_mm[pick], dtype=np.float16, copy=True)


def load_shard_i8_blocks(shard_dir: Path, rows: int, spans: list[tuple[int, int]], dim: int = DIM) -> tuple[np.ndarray, np.ndarray]:
    """HDD-friendly stratified block reader: issues `len(spans)` sequential preads instead of 12,750 4KB mmap seeks."""
    total = sum(ln for _, ln in spans)
    v_out = np.empty((total, dim), dtype=np.int8)
    s_out = np.empty(total, dtype=np.float16)
    fd_v = os.open(shard_dir / "vec_i8.bin", os.O_RDONLY)
    fd_s = os.open(shard_dir / "vec_scale.f16", os.O_RDONLY)
    try:
        pos = 0
        for st, ln in spans:
            vb = os.pread(fd_v, ln * dim, st * dim)
            sb = os.pread(fd_s, ln * 2, st * 2)
            v_out[pos:pos + ln] = np.frombuffer(vb, dtype=np.int8).reshape(ln, dim)
            s_out[pos:pos + ln] = np.frombuffer(sb, dtype=np.float16)
            pos += ln
    finally:
        os.close(fd_v)
        os.close(fd_s)
    return v_out, s_out


def build_1b_index(verify_files: bool = False) -> dict:
    idx_p = MAP_DIR / "a3_1b_index.json"
    if idx_p.exists() and not verify_files:
        return json.loads(idx_p.read_text())
    MAP_DIR.mkdir(parents=True, exist_ok=True)
    shards = []
    offset = 0
    n_clean = 0
    n_contam = 0
    for sid in range(N_SHARDS_EXPECTED):
        sd = SHARDS_ROOT / f"shard_{sid:06d}"
        mp = sd / "manifest.json"
        if not mp.exists():
            raise FileNotFoundError(f"Missing shard manifest: {mp}")
        m = json.loads(mp.read_text())
        rows = int(m["rows"])
        is_c = m["split"] == "contaminated"
        if verify_files:
            vp = sd / "vec_i8.bin"
            sp = sd / "vec_scale.f16"
            metap = sd / "meta.parquet"
            for p in (vp, sp, metap):
                if not p.exists():
                    raise FileNotFoundError(f"Missing {p}")
            if vp.stat().st_size != rows * DIM:
                raise ValueError(f"Size mismatch on {vp}: got {vp.stat().st_size}, expected {rows * DIM}")
            if sp.stat().st_size != rows * 2:
                raise ValueError(f"Size mismatch on {sp}: got {sp.stat().st_size}, expected {rows * 2}")
        shards.append({
            "shard_id": sid,
            "rung": m.get("rung", "A1" if sid < 259 else ("A2" if sid < 759 else "A3")),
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
    # Sanity: contaminated shards must be contiguous prefix [0..n_contam) just like A1!
    first_clean = next(i for i, s in enumerate(shards) if not s["is_contaminated"])
    assert all(s["is_contaminated"] for s in shards[:first_clean]), "Non-contiguous contaminated shards!"
    assert all(not s["is_contaminated"] for s in shards[first_clean:]), "Contaminated shard after clean shards!"
    assert offset > 0, f"Invalid row count {offset:,}"

    idx = {
        "n_shards": len(shards),
        "n_total": offset,
        "n_clean": n_clean,
        "n_contam": n_contam,
        "n_contam_shards": first_clean,
        "dim": DIM,
        "shards": shards,
    }
    idx_p.write_text(json.dumps(idx, indent=2) + "\n")
    print(
        f"Built a3_1b_index.json: {len(shards):,} shards | total={offset:,} "
        f"(clean={n_clean:,}, contam={n_contam:,} across first {first_clean} shards)",
        flush=True,
    )
    return idx


def phase_prep() -> None:
    """100% CPU preflight: verify all 2,510 shards, config, disk headroom, and write a3_1b_index.json."""
    t0 = time.monotonic()
    idx = build_1b_index(verify_files=True)
    from hexmap.config import load as load_config
    cfg = load_config(CONFIG)
    du = shutil.disk_usage("/data2")
    free_gb = du.free / 1e9
    assert free_gb >= 80.0, f"Need >=80 GB free on /data2, found {free_gb:.1f} GB"
    # Confirm config row counts match disk manifests exactly!
    c_map = {c.key: int(c.get("rows", 0)) for c in cfg.collections}
    assert c_map["atlantic_clean"] == idx["n_clean"], (c_map["atlantic_clean"], idx["n_clean"])
    assert c_map["atlantic_contam"] == idx["n_contam"], (c_map["atlantic_contam"], idx["n_contam"])
    print(
        f"[PREP OK in {time.monotonic()-t0:.1f}s]\n"
        f"  Config : {CONFIG} (levels={cfg.sec('recipe')['levels']}, clusters={cfg.sec('layout')['clusters']}, families={cfg.sec('layout')['families']})\n"
        f"  Shards : {idx['n_shards']:,} verified on disk/archive ({idx['n_total']:,} docs: {idx['n_clean']:,} clean + {idx['n_contam']:,} contam)\n"
        f"  Disk   : /data2 free={free_gb:.1f} GB (est. build+bundle ~40 GB)\n"
        f"  Ready  : run `--phase gpu` when gsv RTX 5090 is free, then `--phase cpu`.",
        flush=True,
    )


def phase_gpu(sample_rows: int = 32_000_000) -> None:
    """All GPU work on RTX 5090 (~1.5-2.0h, resumable): fit 2^21 levels, DREAMS-2D, place 1.065B docs, space 2,400 rooms."""
    import torch

    oa_p1 = _load_mod("_oa_p1", REPO / "pipeline/scale/openalex_live/phase1_build_base.py")
    tol_p4 = _load_mod("_tol_p4", REPO / "pipeline/scale/colab_treeoflife233m/run_phase4_gsv.py")
    from basemap.recipe.dreams import dreams_opentsne_positions
    from basemap.recipe.place import chain_step
    from basemap.recipe.rooms import room_stats, space_rooms

    gpu_spherical_kmeans = oa_p1.gpu_spherical_kmeans
    exact_topk_gpu = oa_p1.exact_topk_gpu
    place_micro10_gpu = oa_p1.place_micro10_gpu
    fast_cut_rooms_kmeans = tol_p4.fast_cut_rooms_kmeans

    idx = build_1b_index(verify_files=False)
    N = int(idx["n_total"])
    for lvl in (10, 15, 18, 21):
        (MAP_DIR / f"levels/{lvl}").mkdir(parents=True, exist_ok=True)

    # 1. Fit levels + world.npz on stratified int8 sample (~24.6 GB RAM for 32M -> fits easily in 123 GB!)
    if not (MAP_DIR / "world.npz").exists():
        t0 = time.monotonic()
        print(
            f"=== [GPU 1/3] Collecting {sample_rows:,} stratified int8 sample across {idx['n_shards']:,} shards ({N:,} total) ===",
            flush=True,
        )
        rng = np.random.default_rng(20261212)
        n_blocks = 8
        nvme_tasks = []
        hdd_tasks = []
        sample_offset = 0
        for si, sh in enumerate(idx["shards"]):
            rows = sh["rows"]
            take = min(max(256, int(round(sample_rows * rows / N))), rows)
            sd = SHARDS_ROOT / f"shard_{sh['shard_id']:06d}"
            spans: list[tuple[int, int]] = []
            base_b = take // n_blocks
            rem_b = take % n_blocks
            seg = rows // n_blocks
            if seg >= base_b + 2:
                for bi in range(n_blocks):
                    ln = base_b + (1 if bi < rem_b else 0)
                    lo = bi * seg
                    hi = (rows if bi == n_blocks - 1 else (bi + 1) * seg) - ln
                    st = int(rng.integers(lo, max(lo + 1, hi + 1)))
                    spans.append((st, ln))
            else:
                st = int(rng.integers(0, max(1, rows - take + 1)))
                spans.append((st, take))
            actual_take = sum(ln for _, ln in spans)
            item = (sample_offset, actual_take, sd, rows, spans)
            sample_offset += actual_take
            if sd.is_symlink():
                hdd_tasks.append(item)
            else:
                nvme_tasks.append(item)

        X_i8 = np.empty((sample_offset, DIM), dtype=np.int8)
        X_sc = np.empty((sample_offset,), dtype=np.float16)
        done_samp = 0

        def _read_block_item(item):
            s_off, a_take, sd, rows, spans = item
            vi8, sf16 = load_shard_i8_blocks(sd, rows, spans)
            return s_off, a_take, vi8, sf16

        if nvme_tasks:
            with ThreadPoolExecutor(max_workers=8) as ex:
                for s_off, a_take, vi8, sf16 in ex.map(_read_block_item, nvme_tasks):
                    X_i8[s_off:s_off + a_take] = vi8
                    X_sc[s_off:s_off + a_take] = sf16
                    done_samp += 1
            print(f"  sampled {done_samp}/{len(idx['shards'])} NVMe shards ({time.monotonic()-t0:.1f}s)", flush=True)

        # Strictly single-threaded sequential reads on /archive spinning HDD to prevent multi-thread seek thrashing!
        for item in hdd_tasks:
            s_off, a_take, vi8, sf16 = _read_block_item(item)
            X_i8[s_off:s_off + a_take] = vi8
            X_sc[s_off:s_off + a_take] = sf16
            done_samp += 1
            if done_samp % 500 == 0 or done_samp == len(idx["shards"]):
                print(f"  sampled {done_samp}/{len(idx['shards'])} shards ({time.monotonic()-t0:.1f}s)", flush=True)

        del nvme_tasks, hdd_tasks
        ns = len(X_i8)
        print(f"  Sample ready: {ns:,} x {DIM} int8 ({X_i8.nbytes/1e9:.2f} GB RAM) in {time.monotonic()-t0:.1f}s", flush=True)

        # B=1,024 routing buckets + exact 4-bucket halo
        if not (MAP_DIR / "levels/10/centroids.npy").exists():
            sel2m = rng.choice(ns, min(2_000_000, ns), replace=False)
            sub2m = dequant_i8_to_f16(X_i8[sel2m], X_sc[sel2m])
            C10 = gpu_spherical_kmeans(sub2m, N_BUCKETS, n_iters=14, seed=10)
            halo10, _ = exact_topk_gpu(C10, C10, k=4, bq=1024)
            np.save(MAP_DIR / "levels/10/centroids.npy", C10)
            np.save(MAP_DIR / "levels/10/bucket_halo.i32.npy", halo10.astype(np.int32))
            del sub2m, sel2m
            print(f"  Fitted B={N_BUCKETS} routing buckets ({time.monotonic()-t0:.1f}s)", flush=True)
        else:
            C10 = np.load(MAP_DIR / "levels/10/centroids.npy")
            halo10 = np.load(MAP_DIR / "levels/10/bucket_halo.i32.npy")

        # 2^15 = 32,768 top centroids on 4M subsample (~6.1 GB fp16 -> fits easily on 32 GB RTX 5090!)
        if not (MAP_DIR / "levels/15/centroids.npy").exists():
            sel4m = rng.choice(ns, min(4_000_000, ns), replace=False)
            sub4m = dequant_i8_to_f16(X_i8[sel4m], X_sc[sel4m])
            C15 = gpu_spherical_kmeans(sub4m, L15_K, n_iters=14, seed=15)
            np.save(MAP_DIR / "levels/15/centroids.npy", C15)
            del sub4m, sel4m
            print(f"  Fitted 2^15 ({L15_K:,}) centroids ({time.monotonic()-t0:.1f}s)", flush=True)
        else:
            C15 = np.load(MAP_DIR / "levels/15/centroids.npy")

        # Bucket 32M int8 sample into 1,024 buckets -> fused 2^18 (256/b) + 2^21 (2,048/b)
        dev = torch.device("cuda")
        if not (MAP_DIR / "levels/21/centroids.f16.npy").exists():
            B16_T = torch.nn.functional.normalize(torch.from_numpy(C10.astype(np.float32)).to(dev), dim=1).half().T.contiguous()
            bids = np.empty(ns, dtype=np.int16)
            for a in range(0, ns, 65536):
                b = min(ns, a + 65536)
                xb = torch.from_numpy(dequant_i8_to_f16(X_i8[a:b], X_sc[a:b])).to(dev)
                bids[a:b] = torch.argmax(xb @ B16_T, dim=1).to(torch.int16).cpu().numpy()
                del xb
            del B16_T
            torch.cuda.empty_cache()

            ord_b = np.argsort(bids, kind="stable")
            b_starts = np.searchsorted(bids[ord_b], np.arange(N_BUCKETS + 1))
            C18 = np.empty((L18_K, DIM), dtype=np.float32)
            C21 = np.empty((L21_K, DIM), dtype=np.float16)
            for bi in range(N_BUCKETS):
                lo, hi = int(b_starts[bi]), int(b_starts[bi + 1])
                b_idx = ord_b[lo:hi]
                if len(b_idx) < L21_PER_B:
                    b_idx = rng.choice(ns, max(L21_PER_B * 2, 4096), replace=False)
                Xb = dequant_i8_to_f16(X_i8[b_idx], X_sc[b_idx])
                C18[bi * L18_PER_B:(bi + 1) * L18_PER_B] = gpu_spherical_kmeans(Xb, L18_PER_B, n_iters=10, seed=18000 + bi)
                C21[bi * L21_PER_B:(bi + 1) * L21_PER_B] = gpu_spherical_kmeans(Xb, L21_PER_B, n_iters=10, seed=21000 + bi).astype(np.float16)
                if (bi + 1) % 128 == 0:
                    print(f"  fitted L18+L21 buckets {bi+1}/{N_BUCKETS} ({time.monotonic()-t0:.1f}s)", flush=True)
            del bids, ord_b
            np.save(MAP_DIR / "levels/18/centroids.npy", C18)
            np.save(MAP_DIR / "levels/21/centroids.f16.npy", C21)
        else:
            C18 = np.load(MAP_DIR / "levels/18/centroids.npy")
            C21 = np.load(MAP_DIR / "levels/21/centroids.f16.npy")
        del X_i8, X_sc

        # Exact GPU parents (18 -> 15 exact, 21 -> 18 exact within 4-bucket halo)
        if not (MAP_DIR / "parents.npz").exists():
            par18_15, _ = exact_topk_gpu(C18, C15, k=15, bq=4096)
            par21_18 = np.empty((L21_K, 15), dtype=np.int32)
            C18_t = torch.nn.functional.normalize(torch.from_numpy(C18).to(dev), dim=1)
            for bi in range(N_BUCKETS):
                hb = halo10[bi]
                cand18 = torch.cat([
                    torch.arange(int(x) * L18_PER_B, (int(x) + 1) * L18_PER_B, device=dev, dtype=torch.long)
                    for x in hb
                ])
                C18_h_T = C18_t[cand18].T.contiguous()
                q21 = torch.nn.functional.normalize(
                    torch.from_numpy(C21[bi * L21_PER_B:(bi + 1) * L21_PER_B].astype(np.float32)).to(dev), dim=1
                )
                _, i_p = torch.topk(q21 @ C18_h_T, 15, dim=1)
                par21_18[bi * L21_PER_B:(bi + 1) * L21_PER_B] = cand18[i_p].int().cpu().numpy()
                del cand18, C18_h_T, q21, i_p
            del C18_t
            torch.cuda.empty_cache()
            np.savez(MAP_DIR / "parents.npz", p262144=par18_15, p2097152=par21_18)
            print(f"  Computed parents.npz ({time.monotonic()-t0:.1f}s)", flush=True)
        else:
            pz = np.load(MAP_DIR / "parents.npz")
            par18_15, par21_18 = pz["p262144"], pz["p2097152"]

        # DREAMS-openTSNE 2D on 2^15 + chain_step 15 -> 18 -> 21
        print(f"  Running DREAMS-openTSNE 2D on 2^15 ({L15_K:,}) centroids...", flush=True)
        W15, d_meta = dreams_opentsne_positions(C15, dim=2, perplexity=30.0, lam=0.03, seed=0, threads=16)
        np.save(MAP_DIR / "top-2d-dreams.npy", W15.astype(np.float32))
        np.save(MAP_DIR / "top.npy", W15.astype(np.float32))
        (MAP_DIR / "top-2d-dreams.json").write_text(json.dumps(d_meta, indent=2))
        W18 = chain_step(C18, C15, W15, par18_15, rfrac=0.45, K=15)
        W21 = chain_step(C21.astype(np.float32), C18, W18, par21_18, rfrac=0.45, K=15)
        np.savez(MAP_DIR / "world.npz", W=W21.astype(np.float32), W15=W15.astype(np.float32), W18=W18.astype(np.float32))
        (MAP_DIR / "recipe.json").write_text(json.dumps({
            "sizes_coarse_to_fine": [L15_K, L18_K, L21_K],
            "dim": DIM, "map_dim": 2, "chain_k": 15, "chain_radius_frac": 0.45, "ridge_fraction": 0.1,
            "rows": N,
        }, indent=2))
        print(f"=== [GPU 1/3] Levels (2^21={L21_K:,}) & world.npz COMPLETE in {time.monotonic()-t0:.1f}s ===", flush=True)

    # 2. Resumable stream-placement of ALL 1,065,291,603 docs across 2,510 shards (~80-100 min on RTX 5090!)
    if not (MAP_DIR / "c_mass.i64.npy").exists():
        t0 = time.monotonic()
        done_p = MAP_DIR / "placed_done.npy"
        if done_p.exists() and (MAP_DIR / "cell.i32.npy").exists():
            placed_done = np.load(done_p)
            cell_mm = np.load(MAP_DIR / "cell.i32.npy", mmap_mode="r+")
            cos1_mm = np.load(MAP_DIR / "cos1.f32.npy", mmap_mode="r+")
            layer_mm = np.load(MAP_DIR / "layer.f32.npy", mmap_mode="r+")
            print(f"=== [GPU 2/3] Resuming placement: {int(placed_done.sum())}/{len(placed_done)} shards already done ===", flush=True)
        else:
            placed_done = np.zeros(len(idx["shards"]), dtype=bool)
            cell_mm = np.lib.format.open_memmap(MAP_DIR / "cell.i32.npy", mode="w+", dtype=np.int32, shape=(N,))
            cos1_mm = np.lib.format.open_memmap(MAP_DIR / "cos1.f32.npy", mode="w+", dtype=np.float32, shape=(N,))
            layer_mm = np.lib.format.open_memmap(MAP_DIR / "layer.f32.npy", mode="w+", dtype=np.float32, shape=(N, 2))
            np.save(done_p, placed_done)
            print(
                f"=== [GPU 2/3] Exact 4-bucket halo top-15 (8,192 cands) + GPU micro_source10 placement of {N:,} docs ===",
                flush=True,
            )

        dev = torch.device("cuda")
        C10 = np.load(MAP_DIR / "levels/10/centroids.npy").astype(np.float32)
        B16_T = torch.nn.functional.normalize(torch.from_numpy(C10).to(dev), dim=1).half().T.contiguous()
        halo10 = np.load(MAP_DIR / "levels/10/bucket_halo.i32.npy").astype(np.int32)
        C21_t = torch.from_numpy(np.load(MAP_DIR / "levels/21/centroids.f16.npy")).to(dev)
        W21_t = torch.from_numpy(np.load(MAP_DIR / "world.npz")["W"][:, :2].astype(np.float32)).to(dev)

        K_PAR = 15
        root_w = torch.tensor([1.0 / (k + 1.0) ** 0.5 for k in range(K_PAR)], device=dev, dtype=torch.float64)
        w_norm = root_w * root_w
        w_norm = w_norm / w_norm.sum()
        root_w = torch.sqrt(w_norm)
        eye_k = torch.eye(K_PAR, device=dev, dtype=torch.float64).unsqueeze(0)

        todo = [si for si in range(len(idx["shards"])) if not placed_done[si]]
        docs_done_this_run = 0

        def _prefetch_shard(si: int):
            sh = idx["shards"][si]
            return load_shard_f16(SHARDS_ROOT / f"shard_{sh['shard_id']:06d}", sh["rows"])

        with ThreadPoolExecutor(max_workers=1) as io_ex:
            fut = io_ex.submit(_prefetch_shard, todo[0]) if todo else None
            for ti, si in enumerate(todo):
                X_sh = fut.result()
                if ti + 1 < len(todo):
                    fut = io_ex.submit(_prefetch_shard, todo[ti + 1])
                sh = idx["shards"][si]
                a_b = sh["offset"]
                n_b = sh["rows"]

                bids = np.empty(n_b, dtype=np.int16)
                for a in range(0, n_b, 65536):
                    b = min(n_b, a + 65536)
                    xb = torch.from_numpy(np.ascontiguousarray(X_sh[a:b])).to(dev)
                    bids[a:b] = torch.argmax(xb @ B16_T, dim=1).to(torch.int16).cpu().numpy()
                    del xb

                ord_b = np.argsort(bids, kind="stable")
                b_starts = np.searchsorted(bids[ord_b], np.arange(N_BUCKETS + 1))
                sh_cell = np.empty(n_b, dtype=np.int32)
                sh_cos1 = np.empty(n_b, dtype=np.float32)
                sh_pos = np.empty((n_b, 2), dtype=np.float32)

                for bi in range(N_BUCKETS):
                    lo, hi = int(b_starts[bi]), int(b_starts[bi + 1])
                    if lo == hi:
                        continue
                    rows_b = ord_b[lo:hi]
                    hb = halo10[bi]
                    cand = torch.cat([
                        torch.arange(int(x) * L21_PER_B, (int(x) + 1) * L21_PER_B, device=dev, dtype=torch.long)
                        for x in hb
                    ])
                    C_h_T = C21_t[cand].T.contiguous()
                    for sa in range(0, len(rows_b), 4096):
                        sb = min(len(rows_b), sa + 4096)
                        rsub = rows_b[sa:sb]
                        x16 = torch.from_numpy(np.ascontiguousarray(X_sh[rsub])).to(dev)
                        sc = x16 @ C_h_T
                        _, sl = torch.topk(sc, 32, dim=1)
                        csl = cand[sl]
                        x32 = torch.nn.functional.normalize(x16.float(), dim=1)
                        c32 = torch.nn.functional.normalize(C21_t[csl].float(), dim=2)
                        sc32 = torch.bmm(c32, x32.unsqueeze(2)).squeeze(2)
                        v15, i15 = torch.topk(sc32, 15, dim=1)
                        top15 = torch.gather(csl, 1, i15)
                        pos2 = place_micro10_gpu(x32, top15, W21_t, C21_t, root_w, w_norm, eye_k)
                        sh_cell[rsub] = top15[:, 0].int().cpu().numpy()
                        sh_cos1[rsub] = v15[:, 0].cpu().numpy()
                        sh_pos[rsub] = pos2.cpu().numpy()
                        del x16, sc, sl, csl, x32, c32, sc32, v15, i15, top15, pos2
                    del cand, C_h_T

                cell_mm[a_b:a_b + n_b] = sh_cell
                cos1_mm[a_b:a_b + n_b] = sh_cos1
                layer_mm[a_b:a_b + n_b] = sh_pos
                placed_done[si] = True
                docs_done_this_run += n_b
                del X_sh, bids, ord_b, sh_cell, sh_cos1, sh_pos

                if (ti + 1) % 25 == 0 or ti == len(todo) - 1:
                    cell_mm.flush(); cos1_mm.flush(); layer_mm.flush()
                    np.save(done_p, placed_done)
                    dt = max(time.monotonic() - t0, 1e-6)
                    rate = docs_done_this_run / dt
                    rem_shards = int((~placed_done).sum())
                    eta_m = (rem_shards * (N / len(idx["shards"])) / max(rate, 1.0)) / 60.0
                    print(
                        f"  placed {int(placed_done.sum())}/{len(idx['shards'])} shards | "
                        f"rate={rate:,.0f} docs/s | med_cos1={float(np.median(cos1_mm[a_b:a_b+n_b:100])):.4f} | "
                        f"ETA={eta_m:.1f}m ({dt/60:.1f}m elapsed)",
                        flush=True,
                    )

        assert placed_done.all(), f"Incomplete shards: {int((~placed_done).sum())}"
        cell_mm.flush(); cos1_mm.flush(); layer_mm.flush()

        # Recompute exact c_mass across all 1.065B rows (safe across any resume!)
        c_mass = np.zeros(L21_K, dtype=np.int64)
        for a in range(0, N, 1 << 24):
            b = min(N, a + (1 << 24))
            c_mass += np.bincount(np.asarray(cell_mm[a:b], dtype=np.int32), minlength=L21_K)
        np.save(MAP_DIR / "c_mass.i64.npy", c_mass)

        sc_samp = np.asarray(cos1_mm[::500], dtype=np.float32)
        c1_stats = {
            "n_rows": N,
            "live_cells": int((c_mass > 0).sum()),
            "cos1_p05": round(float(np.percentile(sc_samp, 5.0)), 4),
            "median_cos1": round(float(np.median(sc_samp)), 4),
            "cos1_p95": round(float(np.percentile(sc_samp, 95.0)), 4),
        }
        (MAP_DIR / "cos1_stats.json").write_text(json.dumps(c1_stats, indent=2))
        del B16_T, C21_t, W21_t
        torch.cuda.empty_cache()
        print(f"=== [GPU 2/3] Placement COMPLETE in {(time.monotonic()-t0)/60:.1f}m! {c1_stats} ===", flush=True)

    # 3. Canonical scaling (med room radius = 0.2306) & rooms.npz (2,400 rooms, space_rooms on GPU ~10s!)
    if not (MAP_DIR / "rooms.npz").exists():
        t0 = time.monotonic()
        print(f"=== [GPU 3/3] Scaling to room_radius=0.2306 & building rooms.npz ({N_ROOMS:,} rooms) ===", flush=True)
        W21 = np.load(MAP_DIR / "world.npz")["W"][:, :2].astype(np.float64)
        c_mass = np.load(MAP_DIR / "c_mass.i64.npy")
        node_room, _ = fast_cut_rooms_kmeans(W21, c_mass, N_ROOMS, seed=0)
        rmass, rcen, rrad = room_stats(W21, c_mass, node_room, N_ROOMS)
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
            W21 = np.load(MAP_DIR / "world.npz")["W"][:, :2].astype(np.float64)
            rmass, rcen, rrad = room_stats(W21, c_mass, node_room, N_ROOMS)
            (MAP_DIR / "scale.json").write_text(json.dumps({
                "scale": s_fac, "med_rrad_before": med_r, "med_rrad_after": float(np.median(rrad[rrad > 0])),
                "rooms": N_ROOMS, "room_radius": 0.2306,
            }, indent=2))
        rspaced = space_rooms(rcen, rrad, scale=1.5, gap=1.3, device="cuda")
        np.savez(
            MAP_DIR / "rooms.npz",
            node_room=node_room.astype(np.int32),
            node_room_display=node_room.astype(np.int32),
            n_rooms=int(N_ROOMS),
            rmass=rmass, rcen=rcen, rrad=rrad, rspaced=rspaced,
        )
        torch.cuda.empty_cache()
        print(f"=== [GPU 3/3] rooms.npz DONE in {time.monotonic()-t0:.1f}s! GPU IS NOW FREE! ===", flush=True)


def phase_cpu(register_viewer: bool = False) -> None:
    """100% CPU build of 2.10M hexmap layout, balanced medoids, 1.065B facets, $0 names, bake, info & verify!"""
    fw_p4 = _load_mod("_fw_p4", REPO / "pipeline/scale/colab_fineweb1b/run_phase4_gsv.py")
    from hexmap import bake as BK
    from hexmap import facets as FA
    from hexmap import info as INF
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
    idx = build_1b_index(verify_files=False)
    N = int(idx["n_total"])
    n_contam = int(idx["n_contam"])
    n_clean = int(idx["n_clean"])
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

    # 1. hexmap step_layout (2^21 = 2.10M cells -> 2,400 clusters -> 50 families)
    w_base = cfg.target_work("base")
    if not (w_base / "layout.npz").exists():
        print("=== [CPU 1/6] Running hexmap step_layout (2.10M cells -> 2,400 clusters -> 50 families) ===", flush=True)
        ST.step_layout(cfg, "base")
    L = dict(np.load(w_base / "layout.npz"))
    cq, cr, ccl, fam = L["cq"], L["cr"], L["ccl"], L["fam"]
    coc = L["cell_of_cent"].astype(np.int32)
    nc = len(cq)
    print(f"  Layout loaded: {nc:,} live hex cells, {int(ccl.max())+1} clusters, {int(fam.max())+1} families ({time.monotonic()-t0:.1f}s)", flush=True)

    # 2. Balanced top-64 medoid selection per cell (clean + guaranteed contaminated gold overlay)
    print("=== [CPU 2/6] Selecting balanced top-64 medoids per cell across 1.065B rows ===", flush=True)
    cell_mm = np.load(MAP_DIR / "cell.i32.npy", mmap_mode="r")
    cos1_mm = np.load(MAP_DIR / "cos1.f32.npy", mmap_mode="r")

    cl_r, cl_c, cl_s, cl_cnt = fw_p4.select_top_medoids_wave(
        cell_mm[n_contam:], cos1_mm[n_contam:], coc, nc, k_cap=64
    )
    cl_r = cl_r.astype(np.int64) + np.int64(n_contam)
    co_r, co_c, co_s, co_cnt = fw_p4.select_top_medoids_wave(
        cell_mm[:n_contam], cos1_mm[:n_contam], coc, nc, k_cap=32
    )
    co_r = co_r.astype(np.int64)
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

    med_cell = np.repeat(np.arange(nc, dtype=np.int32), np.diff(sel_starts))
    med_slot = np.arange(n_med, dtype=np.int64) - np.repeat(sel_starts[:-1], np.diff(sel_starts))
    ord_ref = np.argsort(sel_ref, kind="stable")
    sorted_refs = sel_ref[ord_ref].astype(np.int64, copy=False)

    # 3. Prefetched streaming over all 2,510 meta.parquet shards: vocab pass + facets/medoids pass
    print(f"=== [CPU 3/6] Streaming all {idx['n_shards']:,} meta.parquet shards (vocab + medoids + 1.065B facets) ===", flush=True)
    dom_tot = Counter()
    ev_tot = Counter()

    def _read_vocab_cols(sh):
        sd = SHARDS_ROOT / f"shard_{sh['shard_id']:06d}"
        pp = sd / "meta.parquet"
        cols = ["domain", "decon_matches"] if sh["is_contaminated"] else ["domain"]
        t_d = pq.read_table(pp, columns=cols, use_threads=not sd.is_symlink())
        d_vc = t_d["domain"].value_counts().to_pylist()
        e_vc = t_d["decon_matches"].value_counts().to_pylist() if sh["is_contaminated"] else None
        return d_vc, e_vc

    # Top-48 domains from 131.18M stratified NVMe shards (shards 0..258 span all 2013-2026 crawls + 100% of contam!)
    vocab_shards = [sh for sh in idx["shards"] if not (SHARDS_ROOT / f"shard_{sh['shard_id']:06d}").is_symlink() or sh["is_contaminated"]]
    if len(vocab_shards) < 100:
        vocab_shards = idx["shards"]
    with ThreadPoolExecutor(max_workers=8 if len(vocab_shards) < 500 else 1) as ex:
        for si, (d_vc, e_vc) in enumerate(ex.map(_read_vocab_cols, vocab_shards)):
            for item in d_vc:
                v = item["values"]
                if v:
                    dom_tot[v] += int(item["counts"])
            if e_vc is not None:
                for item in e_vc:
                    v = item["values"]
                    if v:
                        ev_tot[resolve_decon_match(v)[0]] += int(item["counts"])
            if (si + 1) % 250 == 0 or si == len(vocab_shards) - 1:
                print(f"  vocab scanned {si+1}/{len(vocab_shards)} stratified NVMe shards ({time.monotonic()-t0:.1f}s)", flush=True)

    dom_vocab = [k for k, _ in dom_tot.most_common(48)]
    dom_to_id = {d: i for i, d in enumerate(dom_vocab)}
    ev_vocab = build_priority_ev_vocab(dict(ev_tot), max_values=32, min_tier12_slots=24)
    ev_to_id = {e: i for i, e in enumerate(ev_vocab)}
    dom_to_sec = {d: s for d in dom_tot for s in (classify_domain(d)[0],) if s >= 0}
    print(f"  Vocab ready ({time.monotonic()-t0:.1f}s): top domains={dom_vocab[:6]} | top evals={ev_vocab[:6]} | sec_mapped={len(dom_to_sec):,}", flush=True)

    Y_EDGES = [2013.0, 2015.0, 2017.0, 2019.0, 2021.0, 2023.0, 2025.0]
    Y_ARR = np.array(Y_EDGES, dtype=np.float32)
    NY = len(Y_EDGES) + 1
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

    bk_dir = WORK_ROOT / "medoid_buckets"
    n_bk = 128
    bk_div = (nc + n_bk - 1) // n_bk
    reuse_medoids_and_names = (bk_dir / f"b_{n_bk - 1:03d}.bin").exists() and (w_base / "names.json").exists()
    if reuse_medoids_and_names:
        print("  Reusing existing 128 medoid_buckets + 4-tier names (columnar-only facet pass)!", flush=True)
        label_samples = None
        bk_files = None
    else:
        label_samples: list[list[tuple[str, str, str]]] = [[] for _ in range(nc)]
        shutil.rmtree(bk_dir, ignore_errors=True)
        bk_dir.mkdir(parents=True, exist_ok=True)
        bk_files = [open(bk_dir / f"b_{bi:03d}.bin", "wb") for bi in range(n_bk)]

    def _read_meta_shard(sh):
        sd = SHARDS_ROOT / f"shard_{sh['shard_id']:06d}"
        pp = sd / "meta.parquet"
        if reuse_medoids_and_names:
            cols = ["domain", "year", "pooled_prob", "exact_copies"] + (["decon_matches"] if sh["is_contaminated"] else [])
        else:
            cols = ["url", "domain", "year", "h1", "snippet", "pooled_prob", "exact_copies", "decon_matches"]
        return pq.read_table(pp, columns=cols, use_threads=not sd.is_symlink())

    # Single-worker 1-ahead prefetch so /archive HDD reads sequentially while main thread aggregates facets & medoids!
    with ThreadPoolExecutor(max_workers=1) as io_ex:
        fut_m = io_ex.submit(_read_meta_shard, idx["shards"][0])
        for si, sh in enumerate(idx["shards"]):
            tbl = fut_m.result()
            if si + 1 < len(idx["shards"]):
                fut_m = io_ex.submit(_read_meta_shard, idx["shards"][si + 1])
            a_b = sh["offset"]
            n_b = sh["rows"]
            is_c = sh["is_contaminated"]
            ch_sh = coc[np.asarray(cell_mm[a_b:a_b + n_b], dtype=np.int32)]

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

            dm_list = None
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
                            _, disp_ev, _, lt_lbl = resolve_decon_match(dm_list[loc])
                            rec_d["ev"] = disp_ev
                            rec_d["lt"] = lt_lbl
                        else:
                            rec_d["dup"] = DUP_VOCAB[int(dupb[loc])]
                        jb = json.dumps(rec_d, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                        bi = c_i // bk_div
                        bk_files[bi].write(struct.pack("<II", m_idx, len(jb)))
                        bk_files[bi].write(jb)

            if (si + 1) % 200 == 0 or si == idx["n_shards"] - 1:
                print(f"  streamed {si+1}/{idx['n_shards']} meta shards ({(time.monotonic()-t0)/60:.1f}m)", flush=True)

    if bk_files is not None:
        for bf in bk_files:
            bf.close()

    # 4. Build $0 4-tier names (top_domain · H1_keyphrase)
    if not reuse_medoids_and_names:
        print("=== [CPU 4/6] Building $0 4-tier names (2.10M cells, districts, 2,400 clusters, 50 families) ===", flush=True)
        fw_p4.build_medoid_celltext_and_names(cfg, "base", L, counts_full, label_samples, prev_work=None)
        del label_samples

    # 5. Write medoid-capped hexmap bundle + bake + bake_text + bucketed baked/info/
    print("=== [CPU 5/6] Writing hexmap bundle, baking LODs, text & bucketed baked/info/ ===", flush=True)
    cs = list(cfg.collections)
    collections_tab = ST.collections_table(cfg, cs, [n_clean, n_contam], "base")
    fw_p4.write_medoid_text_bundle(
        cfg, "base", BUNDLE_DIR,
        title=cfg.map["title"], readme=cfg.map["readme"],
        L=L, counts_full=counts_full, coll_counts_cell=coll_counts_cell,
        sel_coll=sel_coll, sel_ref=sel_ref, sel_starts=sel_starts,
        collections_tab=collections_tab,
    )
    BK.bake(BUNDLE_DIR, workers=16)
    TX.bake_text(cfg, BUNDLE_DIR, "base")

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
        b_path = bk_dir / f"b_{bi:03d}.bin"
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

    # 6. Write exact full-corpus vectorized columnar facets across all 1.065B docs!
    print("=== [CPU 6/6] Writing full-corpus vectorized facets (1.065B docs) & finalizing manifest ===", flush=True)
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

    big = [p for p in BUNDLE_DIR.rglob("*") if p.is_file() and p.stat().st_size > 256 * (1 << 20)]
    assert not big, f"Files > 256 MiB: {big}"
    rng_v = np.random.default_rng(7)
    for ci in rng_v.choice(nc, size=50, replace=False):
        rec0 = INF.read_back(BUNDLE_DIR, man, int(ci), 0)
        assert isinstance(rec0, dict) and "t" in rec0, f"Bad info read_back at cell {ci}: {rec0}"

    if register_viewer:
        if not SERVE_DATA.exists() or not VIEWER_CONFIG_JS.exists():
            print(f"  [WARN] Viewer directory/config missing ({SERVE_DATA} / {VIEWER_CONFIG_JS}); skipping --register-viewer.", flush=True)
        else:
            link_p = SERVE_DATA / "atlantic1b"
            if not link_p.exists() and not link_p.is_symlink():
                link_p.symlink_to(BUNDLE_DIR)
            js_txt = VIEWER_CONFIG_JS.read_text()
            if "'atlantic1b'" not in js_txt:
                anchor = "{ id: 'atlantic100m', label: 'Atlantic-CC 131M Web', bundle: 'atlantic100m', noun: ['document', 'documents'] },"
                add = (
                    anchor + "\n"
                    "    { id: 'atlantic1b', label: 'Atlantic-CC 1.06B Web', bundle: 'atlantic1b', noun: ['document', 'documents'] },"
                )
                if anchor in js_txt:
                    VIEWER_CONFIG_JS.write_text(js_txt.replace(anchor, add, 1))
                    print(f"  Registered atlantic1b in {VIEWER_CONFIG_JS}!", flush=True)

    tot_gb = sum(p.stat().st_size for p in BUNDLE_DIR.rglob("*") if p.is_file()) / 1e9
    print(
        f"=== ATLANTIC-1B HEXMAP BUNDLE COMPLETE & VERIFIED in {(time.monotonic()-t0)/60:.1f}m! ===\n"
        f"  Bundle : {BUNDLE_DIR} ({tot_gb:.2f} GB, {len(info_files_meta)} info files, 0 files >256MiB)\n"
        f"  Docs   : {N:,} total ({n_clean:,} clean + {n_contam:,} eval-contaminated gold overlay)\n"
        f"  Cells  : {nc:,} hexes | {int(ccl.max())+1:,} clusters | {int(fam.max())+1} families | 7 full-corpus facets!",
        flush=True,
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["prep", "gpu", "cpu", "all"], required=True)
    ap.add_argument("--sample-rows", type=int, default=32_000_000, help="Stratified int8 sample rows for GPU level fitting")
    ap.add_argument("--register-viewer", action="store_true", help="Symlink & register atlantic1b in serve-text viewer config.js")
    args = ap.parse_args()
    if args.phase == "prep":
        phase_prep()
    if args.phase in ("gpu", "all"):
        phase_gpu(sample_rows=args.sample_rows)
    if args.phase in ("cpu", "all"):
        phase_cpu(register_viewer=args.register_viewer)


if __name__ == "__main__":
    main()
