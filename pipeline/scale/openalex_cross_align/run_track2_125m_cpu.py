"""Track 2 — Full 125,130,657 OpenAlex Cross-Embedding Alignment (DenseOn-full -> GTE-title) on gsv CPU.

Zero GPU usage, zero Colab CUs (uses centroids fitted on Colab L4 by run_track2_l4.py):
  1. Streams all 26 shards of /data/fineweb1b/openalex_gte_f16/ (125,130,657 x 768 fp16) and assigns
     every work to its coarse (32,768) and fine (1,048,576) GTE centroids via HNSW(32K) + bucketed
     exact BLAS child refinement (~30 min total on 24 CPU cores).
  2. Builds the exact 125M coarse overlap matrix M_{uv} (32,768 x 32,768) against openalex125m Map A
     and aligns GTE's 32K -> 262K -> 1M hierarchy with winning A-tether DREAMS-openTSNE (plus B-native+Procrustes).
  3. Computes full 125M Levels 1–4 diagnostics across all 125,130,657 works & 1,048,576 cells:
       - Per-cell purity p_a, fission split count S_a, fusion M_b, mutual 1-to-1 match rate
       - Intact-cell displacement d_a (stay / local shift / continental jump)
       - 1,800-cluster retention & named Cluster-to-Cluster Jump Arcs (using base/names.json)
       - 150-room retention, AMI, room_spearman, room_nn5_kept, and 10K-query 2D recall (ratio15, ratio100)
  4. Saves compact Consensus & Fracture arrays + track2_125m_summary.json under /data2/.../track2/.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import faiss
import numpy as np
from scipy.sparse import coo_matrix
from scipy.spatial import cKDTree
from scipy.stats import spearmanr
from sklearn.cluster import MiniBatchKMeans
from sklearn.metrics import adjusted_mutual_info_score

sys.path.insert(0, "/home/enjalot/code/latent-basemap")
from basemap.recipe.dreams import dreams_opentsne_positions
from basemap.recipe.place import chain_step

from eval_cross_align import (
    apply_similarity,
    compute_barycenter_target,
    compute_overlap_matrix,
    eval_2d_recall,
    eval_level1,
    similarity_procrustes,
)

OA125_DIR = Path("/data2/hunt-lab/hexmap/build/openalex125m")
GTE_DIR = Path("/data/fineweb1b/openalex_gte_f16")
EXP_DIR = Path("/data2/hunt-lab/experiments/cross_align_openalex_20261208")
T2_DIR = EXP_DIR / "track2"
T1A_DIR = EXP_DIR / "track1a"


def load_centroids_f32(stem: str) -> np.ndarray:
    """Load centroids from f32, f16, or symmetric int8+scale."""
    p_f32 = T2_DIR / f"{stem}.f32.npy"
    if p_f32.exists():
        return np.load(p_f32).astype(np.float32)
    p_f16 = T2_DIR / f"{stem}.f16.npy"
    if p_f16.exists():
        return np.load(p_f16).astype(np.float32)
    q = np.load(T2_DIR / f"{stem}.i8.npy")
    sc = np.load(T2_DIR / f"{stem}.scale.f16.npy").astype(np.float32)
    C = q.astype(np.float32) * sc[:, None]
    C /= np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-12)
    return C


def assign_125m_cpu(threads: int = 24) -> None:
    """Assign all 125,130,657 GTE-title works to (b_coarse, b_fine, b_cos1) on CPU."""
    bc_p = T2_DIR / "b_coarse.i32.npy"
    bf_p = T2_DIR / "b_fine.i32.npy"
    cos_p = T2_DIR / "b_cos1.f16.npy"
    if bc_p.exists() and bf_p.exists() and cos_p.exists():
        print("[Track 2 assign] Already exists on disk, skipping.", flush=True)
        return

    t0 = time.monotonic()
    print("=== Track 2 Step 1: Assigning all 125,130,657 GTE works on CPU ===", flush=True)
    c32 = load_centroids_f32("c_32768")
    c1m = load_centroids_f32("c_1048576")  # (1,048,576, 768) float32 (~3.2 GB)
    p_262_32 = np.load(T2_DIR / "p_262144_32768.i32.npy")[:, 0]
    p_1m_262 = np.load(T2_DIR / "p_1048576_262144.i32.npy")[:, 0]
    f_to_c32 = p_262_32[p_1m_262].astype(np.int32)  # (1,048,576,) -> 0..32767

    # Group fine centroid indices by their coarse parent (CSR-style bounds for fast lookup)
    f_order = np.argsort(f_to_c32, kind="mergesort")
    f_bounds = np.searchsorted(f_to_c32[f_order], np.arange(32769))
    c1m_sorted = np.ascontiguousarray(c1m[f_order], dtype=np.float32)  # 3.2 GB in RAM (gsv has 92 GB free!)
    del c1m

    # Build HNSW over 32,768 coarse centroids
    faiss.omp_set_num_threads(threads)
    t_h = time.monotonic()
    hnsw = faiss.IndexHNSWFlat(768, 32, faiss.METRIC_INNER_PRODUCT)
    hnsw.hnsw.efConstruction = 100
    hnsw.add(np.ascontiguousarray(c32))
    hnsw.hnsw.efSearch = 96
    print(f"  Built HNSW(32,768) in {time.monotonic()-t_h:.1f}s", flush=True)

    # Quick recall audit on first 2,000 rows of shard 0
    s0 = np.load(GTE_DIR / "oa_00.f16.npy", mmap_mode="r")[:2000].astype(np.float32)
    _, Ih = hnsw.search(s0, 1)
    flat = faiss.IndexFlatIP(768)
    flat.add(np.ascontiguousarray(c32))
    _, Ie = flat.search(s0, 1)
    hnsw_rec1 = float((Ih[:, 0] == Ie[:, 0]).mean())
    del flat, s0
    print(f"  HNSW coarse recall@1 on matched GTE vectors: {hnsw_rec1:.4f}", flush=True)

    man = json.loads((GTE_DIR / "manifest.json").read_text())
    total_rows = int(man["total_rows"])
    b_coarse = np.empty(total_rows, dtype=np.int32)
    b_fine = np.empty(total_rows, dtype=np.int32)
    b_cos1 = np.empty(total_rows, dtype=np.float16)

    for sh in man["shards"]:
        sid = int(sh["shard_id"])
        rs, re = int(sh["row_start"]), int(sh["row_end"])
        n_sh = re - rs
        ts = time.monotonic()
        V_sh = np.array(np.load(GTE_DIR / f"oa_{sid:02d}.f16.npy", mmap_mode="r"), dtype=np.float32)

        # 1. Coarse assignment via multi-threaded HNSW
        c_sh = np.empty(n_sh, dtype=np.int32)
        for a in range(0, n_sh, 250_000):
            b = min(n_sh, a + 250_000)
            _, I = hnsw.search(V_sh[a:b], 1)
            c_sh[a:b] = I[:, 0].astype(np.int32)
        b_coarse[rs:re] = c_sh

        # 2. Bucketed exact fine child refinement (V_bucket @ C_children.T)
        r_order = np.argsort(c_sh, kind="mergesort")
        r_bounds = np.searchsorted(c_sh[r_order], np.arange(32769))
        f_sh = np.empty(n_sh, dtype=np.int32)
        cos_sh = np.empty(n_sh, dtype=np.float32)
        for u in range(32768):
            rlo, rhi = int(r_bounds[u]), int(r_bounds[u + 1])
            if rhi <= rlo:
                continue
            flo, fhi = int(f_bounds[u]), int(f_bounds[u + 1])
            r_idx = r_order[rlo:rhi]
            if fhi <= flo:
                # Rare coarse cell with 0 fine children -> fallback to 0
                f_sh[r_idx] = 0
                cos_sh[r_idx] = 0.0
                continue
            sims = V_sh[r_idx] @ c1m_sorted[flo:fhi].T
            best_j = np.argmax(sims, axis=1)
            f_sh[r_idx] = f_order[flo + best_j]
            cos_sh[r_idx] = sims[np.arange(len(r_idx)), best_j]
        b_fine[rs:re] = f_sh
        b_cos1[rs:re] = cos_sh.astype(np.float16)
        del V_sh

        dt_s = time.monotonic() - ts
        elap = time.monotonic() - t0
        print(
            f"  [shard {sid:02d}/25] {re:,}/{total_rows:,} | {dt_s:.1f}s ({n_sh/dt_s:,.0f} rows/s) | "
            f"med_cos1={float(np.median(cos_sh)):.4f} | total={elap/60:.1f}m",
            flush=True,
        )

    np.save(bc_p, b_coarse)
    np.save(bf_p, b_fine)
    np.save(cos_p, b_cos1)
    (T2_DIR / "assign_meta.json").write_text(json.dumps({
        "total_rows": total_rows,
        "hnsw_recall1": round(hnsw_rec1, 5),
        "median_cos1": round(float(np.median(b_cos1[::100].astype(np.float32))), 5),
        "active_coarse": int(len(np.unique(b_coarse))),
        "active_fine": int(len(np.unique(b_fine))),
        "wall_s": round(time.monotonic() - t0, 1),
    }, indent=2))
    print(f"[Track 2 assign DONE] {total_rows:,} works assigned in {(time.monotonic()-t0)/60:.1f}m", flush=True)


def run_125m_alignment_and_eval(lams: list[float], threads: int = 24) -> None:
    t0 = time.monotonic()
    print("\n=== Track 2 Step 2: Full 125M Alignment & 5-Level Audit ===", flush=True)

    # Load Map A (openalex125m DenseOn-full)
    world_A = np.load(OA125_DIR / "map_v2_2d/world.npz")
    W_A_c32 = world_A["l32768"].astype(np.float64)
    W_A_c1m = world_A["l1048576"].astype(np.float64)
    parents_A = np.load(OA125_DIR / "map_v2_2d/parents.npz")
    pA_20_18 = parents_A["p1048576"][:, 0].astype(np.int32)
    pA_18_15 = parents_A["p262144"][:, 0].astype(np.int32)
    c20_to_c15_A = pA_18_15[pA_20_18]

    lz = np.load(OA125_DIR / "base/layout.npz")
    node_cl_A = lz["node_cl"].astype(np.int32)  # (1,048,576,) -> 0..1799
    n_cl = int(node_cl_A.max()) + 1
    names_raw = json.loads((OA125_DIR / "base/names.json").read_text())
    cl_list = names_raw["clusters"] if isinstance(names_raw, dict) and "clusters" in names_raw else names_raw
    cl_names = {i: str(v.get("name") if isinstance(v, dict) else v) for i, v in enumerate(cl_list)}

    # Load all 125.1M fine & coarse IDs for Map A and Space B
    top15_A = np.load(OA125_DIR / "map_v2_2d/top15.i32.npy", mmap_mode="r")
    n_total = len(top15_A)
    a_fine = np.empty(n_total, dtype=np.int32)
    for a in range(0, n_total, 5_000_000):
        b = min(n_total, a + 5_000_000)
        a_fine[a:b] = top15_A[a:b, 0]
    a_coarse = c20_to_c15_A[a_fine]

    b_coarse = np.load(T2_DIR / "b_coarse.i32.npy")
    b_fine = np.load(T2_DIR / "b_fine.i32.npy")
    assert len(b_coarse) == n_total and len(b_fine) == n_total

    # Level 1 across ALL 125,130,657 works & 1,048,576 x 1,048,576 fine cells!
    t_l1 = time.monotonic()
    l1_metrics, l1_arrays = eval_level1(a_fine, b_fine, 1048576, 1048576)
    print(
        f"  [125M Level 1 ({time.monotonic()-t_l1:.1f}s)] intact>=0.5={l1_metrics['pct_intact_ge05']:.1f}%, "
        f"fission_p50={l1_metrics['fission_Sa_p50']:.2f}, fusion_p50={l1_metrics['fusion_Mb_p50']:.2f}, "
        f"mutual_1to1={l1_metrics['mutual_1to1_pct']:.1f}%",
        flush=True,
    )
    np.save(T2_DIR / "cell_purity_pa.f32.npy", l1_arrays["p_a"].astype(np.float32))
    np.save(T2_DIR / "cell_fission_Sa.f32.npy", l1_arrays["S_a"].astype(np.float32))
    np.save(T2_DIR / "cell_best_b.i32.npy", l1_arrays["best_b"].astype(np.int32))

    # Build 125M coarse overlap M_{uv} (32,768 x 32,768) -> warm-start P_A
    P_A, pi_v, s_v, mut_a, mut_b = compute_barycenter_target(a_coarse, b_coarse, W_A_c32, 32768)
    print(
        f"  [125M Coarse overlap] mutual_1to1={len(mut_a)}/32768 ({100*len(mut_a)/32768:.1f}%), "
        f"med pi_v={np.median(pi_v):.3f}, med s_v={np.median(s_v):.2f}",
        flush=True,
    )

    # Compute cluster centers (1,800) and macro-rooms (150) on Map A fine cells (mass-weighted)
    cell_mass_A = l1_arrays["cnt_a"].astype(np.float64)
    cl_centers_A = np.zeros((n_cl, 2), dtype=np.float64)
    cl_radii = []
    for c in range(n_cl):
        m = (node_cl_A == c) & (cell_mass_A > 0)
        if m.any():
            w = cell_mass_A[m]
            ctr = (W_A_c1m[m] * w[:, None]).sum(axis=0) / w.sum()
            cl_centers_A[c] = ctr
            d = np.linalg.norm(W_A_c1m[m] - ctr, axis=1)
            cl_radii.append(float(np.median(d)))
    r_cluster = float(np.median(cl_radii))
    cl_tree_A = cKDTree(cl_centers_A)
    _, cl_nbrs = cl_tree_A.query(cl_centers_A, k=7)
    cl_adj = np.zeros((n_cl, n_cl), dtype=bool)
    for c in range(n_cl):
        for nb in cl_nbrs[c]:
            cl_adj[c, nb] = True
            cl_adj[nb, c] = True

    # 150 macro-rooms on Map A (directly comparable to Track 1!)
    km150 = MiniBatchKMeans(n_clusters=150, random_state=0, batch_size=32768, n_init=3)
    km150.fit(W_A_c1m, sample_weight=np.maximum(cell_mass_A, 1.0))
    room150_centers = km150.cluster_centers_.astype(np.float64)
    room150_tree = cKDTree(room150_centers)
    _, r150_of_cell_A = room150_tree.query(W_A_c1m, k=1, workers=threads)
    r150_radii = []
    for r in range(150):
        m = (r150_of_cell_A == r) & (cell_mass_A > 0)
        if m.any():
            r150_radii.append(float(np.median(np.linalg.norm(W_A_c1m[m] - room150_centers[r], axis=1))))
    r_room150 = float(np.median(r150_radii))
    _, r150_nn = room150_tree.query(room150_centers, k=7)
    r150_adj = np.zeros((150, 150), dtype=bool)
    for r in range(150):
        for nb in r150_nn[r]:
            r150_adj[r, nb] = True
            r150_adj[nb, r] = True
    r150_nn5 = r150_nn[:, 1:6]
    print(f"  Map A scales: r_cluster(1800)={r_cluster:.4f}, r_room(150)={r_room150:.4f}", flush=True)

    # Load Space B centroids & parent links for chaining
    c32_B = load_centroids_f32("c_32768")
    c262_B = load_centroids_f32("c_262144")
    c1m_B = load_centroids_f32("c_1048576")
    p_262_32_B = np.load(T2_DIR / "p_262144_32768.i32.npy")
    p_1m_262_B = np.load(T2_DIR / "p_1048576_262144.i32.npy")

    # Track 1A 1M subset row_ids + exact GTE 10K kNN@100 for Level 4 recall scoring on the 125M map!
    t1a_row_ids = np.load(T1A_DIR / "row_ids.i64.npy")
    t1a_qidx = np.load(T1A_DIR / "query_idx.i32.npy")
    t1a_gt100 = np.load(T1A_DIR / "hier_gte_title/gt_knn100.i32.npy")
    b_fine_1m = b_fine[t1a_row_ids]

    # Precompute 2M-row uniform subsample indices for fast 125M per-paper displacement & room retention
    rng = np.random.default_rng(42)
    sub2m = np.sort(rng.choice(n_total, size=2_000_000, replace=False))
    af_sub = a_fine[sub2m]
    bf_sub = b_fine[sub2m]
    cl_a_sub = node_cl_A[af_sub]
    r150_a_sub = r150_of_cell_A[af_sub]
    X_A_sub = W_A_c1m[af_sub]

    arms_to_run = [
        ("B-native+Procrustes", dict(lam=0.03, init_pos=None, tether_target=None, early_exag=12.0, early_exag_iter=250)),
    ]
    for lam in lams:
        arms_to_run.append(
            (f"A-tether_u_lam{lam:g}", dict(lam=lam, init_pos=P_A, tether_target=P_A, early_exag=1.0, early_exag_iter=0))
        )

    results: dict[str, Any] = {}
    b15_nat = None
    b100_nat = None
    best_win_name = f"A-tether_u_lam{lams[-1]:g}" if len(lams) == 1 else f"A-tether_u_lam{1.0:g}"

    for arm_name, kw in arms_to_run:
        ta = time.monotonic()
        print(f"\n  --- Running 125M Arm: {arm_name} ---", flush=True)
        W_c32, meta_d = dreams_opentsne_positions(
            c32_B, dim=2, seed=0, threads=threads, n_iter=750, **kw,
        )
        W_c262 = chain_step(c262_B, c32_B, W_c32, p_262_32_B, rfrac=0.45, K=15)
        W_c1m = chain_step(c1m_B, c262_B, W_c262, p_1m_262_B, rfrac=0.45, K=15)

        s, R, t = similarity_procrustes(W_c32[mut_b], W_A_c32[mut_a])
        W_c32_al = apply_similarity(W_c32, s, R, t)
        W_c1m_al = apply_similarity(W_c1m, s, R, t)

        # Level 2: Intact-cell displacement across all 1,048,576 cells (in r_room150 and r_cluster units)
        valid_intact = l1_arrays["valid_a"] & (l1_arrays["p_a"] >= 0.5) & (l1_arrays["best_b"] >= 0)
        ia = np.nonzero(valid_intact)[0]
        ib = l1_arrays["best_b"][ia]
        d_cell_raw = np.linalg.norm(W_c1m_al[ib] - W_A_c1m[ia], axis=1)
        d_cell_r150 = d_cell_raw / r_room150
        d_cell_rcl = d_cell_raw / r_cluster

        # Full-corpus 2M-row subsample displacement & cluster/room retention
        X_B_sub = W_c1m_al[bf_sub]
        d_row_r150 = np.linalg.norm(X_B_sub - X_A_sub, axis=1) / r_room150
        _, cl_b_sub = cl_tree_A.query(X_B_sub, k=1, workers=threads)
        _, r150_b_sub = room150_tree.query(X_B_sub, k=1, workers=threads)
        cl_kept = 100.0 * float((cl_b_sub == cl_a_sub).mean())
        cl_1hop = 100.0 * float(cl_adj[cl_a_sub, cl_b_sub].mean())
        r150_kept = 100.0 * float((r150_b_sub == r150_a_sub).mean())
        r150_1hop = 100.0 * float(r150_adj[r150_a_sub, r150_b_sub].mean())

        # Global 150-room Spearman rho & nn5_kept
        r150_B_centers = np.zeros_like(room150_centers)
        for r in range(150):
            m = r150_a_sub == r
            r150_B_centers[r] = X_B_sub[m].mean(axis=0) if m.any() else room150_centers[r]
        dA = np.linalg.norm(room150_centers[:, None, :] - room150_centers[None, :, :], axis=2)
        dB = np.linalg.norm(r150_B_centers[:, None, :] - r150_B_centers[None, :, :], axis=2)
        tri = np.triu_indices(150, k=1)
        rho150 = float(spearmanr(dA[tri], dB[tri]).statistic)
        _, b_nn = cKDTree(r150_B_centers).query(r150_B_centers, k=6)
        nn5_kept = float(np.mean([len(set(r150_nn5[r]).intersection(b_nn[r, 1:6])) / 5.0 for r in range(150)])) * 100.0

        # AMI on 200K subsample
        km_b = MiniBatchKMeans(n_clusters=150, random_state=0, batch_size=16384, n_init=3)
        sub200 = X_B_sub[:200_000]
        rb_nat = km_b.fit_predict(sub200)
        ami150 = float(adjusted_mutual_info_score(r150_a_sub[:200_000], rb_nat))

        # Level 4: 2D Recall on the 1M Track 1A GTE subset placed at their 125M fine cell positions (+ tiny jitter for tie-break)
        rng_j = np.random.default_rng(0)
        X_1m_pos = W_c1m_al[b_fine_1m] + rng_j.normal(0.0, 1e-6, size=(len(b_fine_1m), 2))
        rec = eval_2d_recall(X_1m_pos, t1a_qidx, t1a_gt100, threads=threads)
        if b15_nat is None:
            b15_nat, b100_nat = rec["B15"], rec["B100"]

        arm_res: dict[str, Any] = {
            **rec,
            "ratio15": round(rec["B15"] / max(b15_nat, 1e-6), 4),
            "ratio100": round(rec["B100"] / max(b100_nat, 1e-6), 4),
            "n_intact_cells": int(len(ia)),
            "cell_disp_p50_r150": round(float(np.median(d_cell_r150)), 3),
            "cell_disp_p90_r150": round(float(np.percentile(d_cell_r150, 90)), 3),
            "pct_stay_lt05r150": round(100.0 * float(np.mean(d_cell_r150 < 0.5)), 2),
            "pct_local_05_15r150": round(100.0 * float(np.mean((d_cell_r150 >= 0.5) & (d_cell_r150 <= 1.5))), 2),
            "pct_jump_gt15r150": round(100.0 * float(np.mean(d_cell_r150 > 1.5)), 2),
            "cell_disp_p50_r1800": round(float(np.median(d_cell_rcl)), 3),
            "paper_disp_p50_r150": round(float(np.median(d_row_r150)), 3),
            "paper_disp_p90_r150": round(float(np.percentile(d_row_r150, 90)), 3),
            "room150_kept": round(r150_kept, 2),
            "room150_1hop_kept": round(r150_1hop, 2),
            "cluster1800_kept": round(cl_kept, 2),
            "cluster1800_1hop_kept": round(cl_1hop, 2),
            "ami150": round(ami150, 4),
            "room150_spearman": round(rho150, 4),
            "room150_nn5_kept": round(nn5_kept, 2),
            "dreams_wall_s": meta_d["wall_s"],
            "arm_wall_s": round(time.monotonic() - ta, 1),
        }
        results[arm_name] = arm_res
        print(
            f"  [{arm_name}] ratio15={arm_res['ratio15']:.3f}, ratio100={arm_res['ratio100']:.3f}, "
            f"room150_kept={r150_kept:.1f}%, cl1800_kept={cl_kept:.1f}%, "
            f"cell_disp={arm_res['cell_disp_p50_r150']:.2f}r, rho={rho150:.3f} ({arm_res['arm_wall_s']}s)",
            flush=True,
        )

        # Save per-cell overlay & top Named Cluster-to-Cluster Jump Arcs for the primary winning arm!
        if arm_name == best_win_name:
            np.save(T2_DIR / f"W_c32_{arm_name}.npy", W_c32_al)
            np.save(T2_DIR / f"W_c1m_{arm_name}.f32.npy", W_c1m_al.astype(np.float32))
            disp_all = np.full(1048576, np.nan, dtype=np.float32)
            disp_all[ia] = d_cell_r150.astype(np.float32)
            np.save(T2_DIR / "cell_disp_r150.f32.npy", disp_all)

            # Top Cluster-to-Cluster Jump Arcs (non-adjacent jumps > 1 hop across all 2M sampled works)
            far_jump = (cl_b_sub != cl_a_sub) & (~cl_adj[cl_a_sub, cl_b_sub])
            pairs_j = Counter(zip(cl_a_sub[far_jump].tolist(), cl_b_sub[far_jump].tolist()))
            scale_factor = n_total / len(sub2m)
            arcs = []
            for (ca, cb), cnt in pairs_j.most_common(50):
                dist_r = float(np.linalg.norm(cl_centers_A[cb] - cl_centers_A[ca]) / r_room150)
                arcs.append({
                    "from_cl": int(ca),
                    "from_name": cl_names.get(int(ca), f"cluster_{ca}"),
                    "to_cl": int(cb),
                    "to_name": cl_names.get(int(cb), f"cluster_{cb}"),
                    "est_works_125m": int(round(cnt * scale_factor)),
                    "dist_r150": round(dist_r, 2),
                })
            (T2_DIR / "jump_arcs_top50.json").write_text(json.dumps(arcs, indent=2))

            # Most & least stable named clusters (out of 1,800)
            cl_stats = []
            for c in range(n_cl):
                m = cl_a_sub == c
                n_c = int(m.sum())
                if n_c < 200:
                    continue
                cl_stats.append({
                    "cl": int(c),
                    "name": cl_names.get(int(c), f"cluster_{c}"),
                    "est_works_125m": int(round(n_c * scale_factor)),
                    "cl_kept_pct": round(100.0 * float((cl_b_sub[m] == c).mean()), 2),
                    "cl_1hop_pct": round(100.0 * float(cl_adj[c, cl_b_sub[m]].mean()), 2),
                    "disp_p50_r150": round(float(np.median(d_row_r150[m])), 3),
                })
            cl_stats.sort(key=lambda x: -x["cl_kept_pct"])
            (T2_DIR / "cluster_stability_1800.json").write_text(json.dumps({
                "most_stable_25": cl_stats[:25],
                "most_fractured_25": list(reversed(cl_stats[-25:])),
            }, indent=2))

    summary = {
        "track": "2_full_125m",
        "n_works": n_total,
        "r_room150": round(r_room150, 4),
        "r_cluster1800": round(r_cluster, 4),
        "coarse_mutual_1to1_pct": round(100.0 * len(mut_a) / 32768, 2),
        "coarse_pi_median": round(float(np.median(pi_v)), 4),
        "coarse_sv_median": round(float(np.median(s_v)), 3),
        "level1": l1_metrics,
        "arms": results,
        "wall_s": round(time.monotonic() - t0, 1),
    }
    (T2_DIR / "track2_125m_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\n=== [Track 2 Full 125M COMPLETE] in {(time.monotonic()-t0)/60:.1f}m -> {T2_DIR / 'track2_125m_summary.json'} ===", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lams", default="0.3,1.0,2.5")
    ap.add_argument("--threads", type=int, default=24)
    args = ap.parse_args()
    lams = [float(x) for x in args.lams.split(",")]
    assign_125m_cpu(threads=args.threads)
    run_125m_alignment_and_eval(lams=lams, threads=args.threads)


if __name__ == "__main__":
    main()
