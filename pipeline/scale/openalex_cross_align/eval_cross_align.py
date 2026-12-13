"""Five-Level Cross-Embedding Alignment Sweep & Evaluator (CPU-only on gsv).

Evaluates all 7 arms from plan-cross-embedding-map-alignment-openalex-20261208.md:
  1. A-native                (stability ceiling, B-quality floor)
  2. B-native + Procrustes   (B-quality ceiling, stability floor)
  3. A-same-encoder-seed2    (noise floor / stability ceiling)
  4. keep-fine               (Plato R3 rigid-layout baseline)
  5. A-init (lam=0)          (warm-start only; exag=0, exag=2/100, exag=12/250 -> Rule C2)
  6. A-tether (uniform & pi) (lam in {0.01, 0.03, 0.1, 0.3, 1.0} -> Rule C1 Pareto frontier)
  7. ctrl-shuffled           (permuted row-ID control)

Zero GPU usage (uses gsv multi-core CPU for openTSNE, chain_step, place_all, cKDTree, and sparse overlap).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
from scipy.sparse import coo_matrix
from scipy.spatial import cKDTree
from scipy.stats import spearmanr
from sklearn.cluster import MiniBatchKMeans
from sklearn.metrics import adjusted_mutual_info_score

sys.path.insert(0, "/home/enjalot/code/latent-basemap")
from basemap.recipe.dreams import dreams_opentsne_positions
from basemap.recipe.place import chain_step, place_all

EXP_DIR = Path("/data2/hunt-lab/experiments/cross_align_openalex_20261208")
OA125_WORLD = Path("/data2/hunt-lab/hexmap/build/openalex125m/map_v2_2d/world.npz")


# ---------------------------------------------------------------------------
# Geometry & Procrustes helpers
# ---------------------------------------------------------------------------
def similarity_procrustes(src: np.ndarray, dst: np.ndarray, weights: np.ndarray | None = None) -> tuple[float, np.ndarray, np.ndarray]:
    """Find scale s > 0, orthogonal R (2x2), translation t (2,) minimizing sum w_i ||s (src_i @ R) + t - dst_i||^2."""
    X = np.asarray(src, dtype=np.float64)
    Y = np.asarray(dst, dtype=np.float64)
    if weights is None:
        w = np.ones(len(X), dtype=np.float64)
    else:
        w = np.asarray(weights, dtype=np.float64)
    w = np.maximum(w, 0.0)
    wsum = max(float(w.sum()), 1e-12)
    wn = w / wsum
    mx = (wn[:, None] * X).sum(axis=0)
    my = (wn[:, None] * Y).sum(axis=0)
    Xc = X - mx
    Yc = Y - my
    H = (Xc * wn[:, None]).T @ Yc
    U, S, Vt = np.linalg.svd(H)
    R = U @ Vt
    var_x = float((wn[:, None] * (Xc * Xc)).sum())
    scale = float(S.sum()) / max(var_x, 1e-12)
    t = my - scale * (mx @ R)
    return scale, R, t


def apply_similarity(P: np.ndarray, scale: float, R: np.ndarray, t: np.ndarray) -> np.ndarray:
    return scale * (np.asarray(P, dtype=np.float64) @ R) + t


def compute_overlap_matrix(a_ids: np.ndarray, b_ids: np.ndarray, na: int, nb: int) -> coo_matrix:
    """Fast sparse overlap matrix M[u, v] = |{i : a_ids[i]==u and b_ids[i]==v}|."""
    a = np.asarray(a_ids, dtype=np.int64)
    b = np.asarray(b_ids, dtype=np.int64)
    M = coo_matrix((np.ones(len(a), dtype=np.int64), (a, b)), shape=(na, nb)).tocsr()
    M.sum_duplicates()
    return M


def compute_barycenter_target(
    a_coarse: np.ndarray,
    b_coarse: np.ndarray,
    W_A_coarse: np.ndarray,
    nb: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build coarse overlap M_{uv} and return (P_A, pi_v, s_v, mutual_a, mutual_b)."""
    na = len(W_A_coarse)
    M = compute_overlap_matrix(a_coarse, b_coarse, na, nb)
    Mt = M.T.tocsr()  # (nb, na)

    col_sum = np.asarray(Mt.sum(axis=1)).ravel().astype(np.float64)
    P_A = (Mt @ W_A_coarse) / np.maximum(col_sum[:, None], 1.0)

    # Fill any rare empty B-coarse centroid with global mean of W_A_coarse
    empty = col_sum <= 0
    if empty.any():
        P_A[empty] = W_A_coarse.mean(axis=0)

    # Concentration pi_v and effective split count s_v per B-coarse centroid
    pi_v = np.zeros(nb, dtype=np.float64)
    s_v = np.ones(nb, dtype=np.float64)
    best_a_for_b = np.full(nb, -1, dtype=np.int32)
    for v in range(nb):
        lo, hi = Mt.indptr[v], Mt.indptr[v + 1]
        if hi <= lo:
            continue
        vals = Mt.data[lo:hi].astype(np.float64)
        cols = Mt.indices[lo:hi]
        tot = vals.sum()
        p = vals / tot
        j = int(np.argmax(vals))
        pi_v[v] = float(p[j])
        best_a_for_b[v] = int(cols[j])
        s_v[v] = float(np.exp(-np.sum(p * np.log(np.maximum(p, 1e-30)))))

    # Mutual 1-to-1 coarse centroids (for clean similarity Procrustes frame alignment)
    best_b_for_a = np.full(na, -1, dtype=np.int32)
    for u in range(na):
        lo, hi = M.indptr[u], M.indptr[u + 1]
        if hi > lo:
            j = int(np.argmax(M.data[lo:hi]))
            best_b_for_a[u] = int(M.indices[lo + j])
    mut_a = []
    mut_b = []
    for v in range(nb):
        u = int(best_a_for_b[v])
        if u >= 0 and best_b_for_a[u] == v:
            mut_a.append(u)
            mut_b.append(v)
    return P_A, pi_v, s_v, np.array(mut_a, dtype=np.int32), np.array(mut_b, dtype=np.int32)


# ---------------------------------------------------------------------------
# Level 0 — Intrinsic Vector Space Agreement
# ---------------------------------------------------------------------------
def eval_level0(gt_a: np.ndarray, gt_b: np.ndarray, fields: list[str], query_idx: np.ndarray) -> dict[str, Any]:
    """Compute mKNN@15 and mKNN@100 (raw & null-calibrated) overall and per OpenAlex field."""
    nq = len(gt_a)
    m15 = np.empty(nq, dtype=np.float64)
    m100 = np.empty(nq, dtype=np.float64)
    for i in range(nq):
        sa15 = set(gt_a[i, :15].tolist())
        sb15 = gt_b[i, :15].tolist()
        m15[i] = sum(1 for x in sb15 if x in sa15) / 15.0
        sa100 = set(gt_a[i, :100].tolist())
        sb100 = gt_b[i, :100].tolist()
        m100[i] = sum(1 for x in sb100 if x in sa100) / 100.0

    by_field: dict[str, list[int]] = {}
    for qi, row_i in enumerate(query_idx.tolist()):
        fn = fields[row_i] or "(unknown)"
        by_field.setdefault(fn, []).append(qi)

    field_stats = {}
    for fn, idxs in sorted(by_field.items(), key=lambda kv: -len(kv[1])):
        if len(idxs) < 20:
            continue
        arr = np.array(idxs, dtype=np.int32)
        field_stats[fn] = {
            "n_q": len(idxs),
            "mKNN15": round(float(m15[arr].mean()), 4),
            "mKNN100": round(float(m100[arr].mean()), 4),
        }
    return {
        "mKNN15": round(float(m15.mean()), 4),
        "mKNN100": round(float(m100.mean()), 4),
        "mKNN15_p25": round(float(np.percentile(m15, 25)), 4),
        "mKNN15_p50": round(float(np.percentile(m15, 50)), 4),
        "mKNN15_p75": round(float(np.percentile(m15, 75)), 4),
        "by_field": field_stats,
    }


# ---------------------------------------------------------------------------
# Level 1 — Fine Cell Fission, Fusion & Cohesion
# ---------------------------------------------------------------------------
def eval_level1(a_fine: np.ndarray, b_fine: np.ndarray, na: int, nb: int) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    """Compute bipartite cell purity, fission S_a, fusion M_b, and mutual 1-to-1 match rate."""
    C = compute_overlap_matrix(a_fine, b_fine, na, nb)
    Ct = C.T.tocsr()

    # Row-wise (A cells -> B cells: purity & fission)
    p_a = np.full(na, np.nan, dtype=np.float64)
    S_a = np.full(na, np.nan, dtype=np.float64)
    best_b = np.full(na, -1, dtype=np.int32)
    cnt_a = np.zeros(na, dtype=np.int64)
    for a in range(na):
        lo, hi = C.indptr[a], C.indptr[a + 1]
        if hi <= lo:
            continue
        vals = C.data[lo:hi].astype(np.float64)
        tot = vals.sum()
        cnt_a[a] = int(tot)
        pr = vals / tot
        j = int(np.argmax(vals))
        p_a[a] = float(pr[j])
        best_b[a] = int(C.indices[lo + j])
        S_a[a] = float(np.exp(-np.sum(pr * np.log(np.maximum(pr, 1e-30)))))

    # Column-wise (B cells -> A cells: fusion)
    M_b = np.full(nb, np.nan, dtype=np.float64)
    best_a = np.full(nb, -1, dtype=np.int32)
    cnt_b = np.zeros(nb, dtype=np.int64)
    for b in range(nb):
        lo, hi = Ct.indptr[b], Ct.indptr[b + 1]
        if hi <= lo:
            continue
        vals = Ct.data[lo:hi].astype(np.float64)
        tot = vals.sum()
        cnt_b[b] = int(tot)
        pr = vals / tot
        j = int(np.argmax(vals))
        best_a[b] = int(Ct.indices[lo + j])
        M_b[b] = float(np.exp(-np.sum(pr * np.log(np.maximum(pr, 1e-30)))))

    # Filter to non-empty A cells with >= 5 rows for robust cell statistics
    valid_a = cnt_a >= 5
    valid_b = cnt_b >= 5
    mut = 0
    for a in np.nonzero(valid_a)[0].tolist():
        b = int(best_b[a])
        if b >= 0 and best_a[b] == a:
            mut += 1

    metrics = {
        "n_valid_a": int(valid_a.sum()),
        "n_valid_b": int(valid_b.sum()),
        "purity_p50": round(float(np.median(p_a[valid_a])), 4),
        "purity_mean": round(float(np.mean(p_a[valid_a])), 4),
        "pct_intact_ge05": round(100.0 * float(np.mean(p_a[valid_a] >= 0.5)), 2),
        "pct_intact_ge07": round(100.0 * float(np.mean(p_a[valid_a] >= 0.7)), 2),
        "fission_Sa_p50": round(float(np.median(S_a[valid_a])), 3),
        "fission_Sa_p90": round(float(np.percentile(S_a[valid_a], 90)), 3),
        "pct_fission_ge2": round(100.0 * float(np.mean(S_a[valid_a] >= 2.0)), 2),
        "fusion_Mb_p50": round(float(np.median(M_b[valid_b])), 3),
        "fusion_Mb_p90": round(float(np.percentile(M_b[valid_b], 90)), 3),
        "pct_fusion_ge2": round(100.0 * float(np.mean(M_b[valid_b] >= 2.0)), 2),
        "mutual_1to1_pct": round(100.0 * mut / max(int(valid_a.sum()), 1), 2),
    }
    arrays = {"p_a": p_a, "S_a": S_a, "best_b": best_b, "cnt_a": cnt_a, "valid_a": valid_a}
    return metrics, arrays


# ---------------------------------------------------------------------------
# Rooms & Levels 2, 3, 4 Evaluator
# ---------------------------------------------------------------------------
def build_reference_rooms(X_A: np.ndarray, n_rooms: int = 150, seed: int = 0) -> dict[str, Any]:
    """Fit 150 rooms on Map A positions, compute median room radius r_room and 1-hop room graph."""
    km = MiniBatchKMeans(n_clusters=n_rooms, random_state=seed, batch_size=16384, n_init=3)
    room_a = km.fit_predict(X_A).astype(np.int32)
    centers = km.cluster_centers_.astype(np.float64)

    # Median room radius r_room = median across rooms of each room's median radial distance
    dists = np.linalg.norm(X_A - centers[room_a], axis=1)
    radii = []
    for r in range(n_rooms):
        m = room_a == r
        if m.any():
            radii.append(float(np.median(dists[m])))
    r_room = float(np.median(radii))

    # 1-hop neighborhood graph of rooms (top-6 nearest room centers -> symmetric adjacency + nn5 list)
    rtree = cKDTree(centers)
    _, nbrs = rtree.query(centers, k=min(7, n_rooms))
    adj = [set(nbrs[r, :7].tolist()) for r in range(n_rooms)]
    for r in range(n_rooms):
        for nb in list(adj[r]):
            adj[nb].add(r)
    nn5 = nbrs[:, 1:6].astype(np.int32)
    return {
        "n_rooms": n_rooms,
        "room_a": room_a,
        "centers": centers,
        "tree": rtree,
        "r_room": r_room,
        "adj": adj,
        "nn5": nn5,
    }


def eval_2d_recall(X_pos: np.ndarray, query_idx: np.ndarray, gt_knn100: np.ndarray, threads: int = 16) -> dict[str, float]:
    """Compute B15@15, B100@100, and wide15@100 on the 10,000 queries."""
    tree = cKDTree(np.asarray(X_pos, dtype=np.float64))
    q_pos = np.asarray(X_pos[query_idx], dtype=np.float64)
    _, nbrs = tree.query(q_pos, k=101, workers=threads)  # include self; drop self below

    nq = len(query_idx)
    b15 = 0.0
    b100 = 0.0
    w15 = 0.0
    for i in range(nq):
        qid = int(query_idx[i])
        row_n = [int(x) for x in nbrs[i].tolist() if x != qid][:100]
        s15 = set(row_n[:15])
        s100 = set(row_n)
        gt15 = gt_knn100[i, :15].tolist()
        gt100 = gt_knn100[i, :100].tolist()
        b15 += sum(1 for x in gt15 if x in s15) / 15.0
        w15 += sum(1 for x in gt15 if x in s100) / 15.0
        b100 += sum(1 for x in gt100 if x in s100) / 100.0
    return {
        "B15": round(100.0 * b15 / nq, 3),
        "B100": round(100.0 * b100 / nq, 3),
        "wide15": round(100.0 * w15 / nq, 3),
    }


def eval_arm_levels234(
    X_A: np.ndarray,
    X_B_aligned: np.ndarray,
    W_A_fine: np.ndarray | None,
    W_B_fine_aligned: np.ndarray | None,
    l1_arrays: dict[str, np.ndarray] | None,
    rooms_A: dict[str, Any],
    query_idx: np.ndarray,
    gt_B_knn100: np.ndarray,
    fields: list[str],
    threads: int = 16,
    detailed_fields: bool = False,
) -> dict[str, Any]:
    """Compute Levels 2, 3, and 4 for one aligned candidate map X_B_aligned."""
    r_room = rooms_A["r_room"]
    room_a = rooms_A["room_a"]
    n_rooms = rooms_A["n_rooms"]

    # Level 2A: Per-paper displacement in units of r_room
    d_row = np.linalg.norm(X_B_aligned - X_A, axis=1) / max(r_room, 1e-12)

    # Level 2B: Intact-cell displacement (when fine cell coordinates & L1 matching exist)
    intact_stats: dict[str, Any] = {}
    if W_A_fine is not None and W_B_fine_aligned is not None and l1_arrays is not None:
        valid_intact = l1_arrays["valid_a"] & (l1_arrays["p_a"] >= 0.5) & (l1_arrays["best_b"] >= 0)
        ia = np.nonzero(valid_intact)[0]
        if len(ia) > 0:
            ib = l1_arrays["best_b"][ia]
            d_cell = np.linalg.norm(W_B_fine_aligned[ib] - W_A_fine[ia], axis=1) / max(r_room, 1e-12)
            intact_stats = {
                "n_intact_cells": int(len(ia)),
                "cell_disp_p50_r": round(float(np.median(d_cell)), 3),
                "cell_disp_p90_r": round(float(np.percentile(d_cell, 90)), 3),
                "pct_stay_lt05r": round(100.0 * float(np.mean(d_cell < 0.5)), 2),
                "pct_local_05_15r": round(100.0 * float(np.mean((d_cell >= 0.5) & (d_cell <= 1.5))), 2),
                "pct_jump_gt15r": round(100.0 * float(np.mean(d_cell > 1.5)), 2),
            }

    # Level 2C + Level 3: Room retention, 1-hop retention, jumper decomposition, AMI, global frame fidelity
    _, room_b_of_row = rooms_A["tree"].query(X_B_aligned, k=1, workers=threads)
    room_b_of_row = room_b_of_row.astype(np.int32)
    same_room = room_b_of_row == room_a
    room_kept = 100.0 * float(same_room.mean())

    # Check 1-hop room neighborhood
    adj = rooms_A["adj"]
    # Vectorized via boolean adjacency matrix (150 x 150 = 22.5 KB!)
    adj_mat = np.zeros((n_rooms, n_rooms), dtype=bool)
    for r in range(n_rooms):
        for nb in adj[r]:
            adj_mat[r, nb] = True
    in_1hop = adj_mat[room_a, room_b_of_row]
    room_1hop_kept = 100.0 * float(in_1hop.mean())
    jumpers = ~same_room
    n_jump = int(jumpers.sum())
    pct_jump_adj = round(100.0 * float((jumpers & in_1hop).sum()) / max(n_jump, 1), 2) if n_jump > 0 else 0.0
    pct_jump_far = round(100.0 - pct_jump_adj, 2) if n_jump > 0 else 0.0

    # AMI between Map A rooms and independent 150-room k-means on Map B
    km_b = MiniBatchKMeans(n_clusters=n_rooms, random_state=0, batch_size=16384, n_init=3)
    # Fit on 200K subsample for speed, predict all
    rng_s = np.random.default_rng(0)
    sub = rng_s.choice(len(X_B_aligned), size=min(200_000, len(X_B_aligned)), replace=False)
    km_b.fit(X_B_aligned[sub])
    rooms_b_native = km_b.predict(X_B_aligned)
    ami = float(adjusted_mutual_info_score(room_a[sub], rooms_b_native[sub]))

    # Global frame fidelity: where did each Map-A room's rows move (barycenter in Map B)?
    centers_A = rooms_A["centers"]
    centers_B_of_A = np.zeros_like(centers_A)
    for r in range(n_rooms):
        m = room_a == r
        centers_B_of_A[r] = X_B_aligned[m].mean(axis=0) if m.any() else centers_A[r]
    # Pairwise distances between the 150 room centers
    dA = np.linalg.norm(centers_A[:, None, :] - centers_A[None, :, :], axis=2)
    dB = np.linalg.norm(centers_B_of_A[:, None, :] - centers_B_of_A[None, :, :], axis=2)
    tri = np.triu_indices(n_rooms, k=1)
    rho = float(spearmanr(dA[tri], dB[tri]).statistic)
    # room_nn5_kept
    _, b_nn = cKDTree(centers_B_of_A).query(centers_B_of_A, k=6)
    b_nn5 = b_nn[:, 1:6]
    a_nn5 = rooms_A["nn5"]
    nn5_kept = float(np.mean([len(set(a_nn5[r]).intersection(b_nn5[r])) / 5.0 for r in range(n_rooms)])) * 100.0

    # Level 4: 2D Recall against B's true 768D neighbors
    rec = eval_2d_recall(X_B_aligned, query_idx, gt_B_knn100, threads=threads)

    out: dict[str, Any] = {
        **rec,
        "room_kept": round(room_kept, 2),
        "room_1hop_kept": round(room_1hop_kept, 2),
        "jump_adj_pct": pct_jump_adj,
        "jump_far_pct": pct_jump_far,
        "paper_disp_p50_r": round(float(np.median(d_row)), 3),
        "paper_disp_p75_r": round(float(np.percentile(d_row, 75)), 3),
        "paper_disp_p90_r": round(float(np.percentile(d_row, 90)), 3),
        "paper_disp_p95_r": round(float(np.percentile(d_row, 95)), 3),
        **intact_stats,
        "ami": round(ami, 4),
        "room_spearman": round(rho, 4),
        "room_nn5_kept": round(nn5_kept, 2),
    }

    if detailed_fields:
        by_f: dict[str, list[int]] = {}
        for i, fn in enumerate(fields):
            by_f.setdefault(fn or "(unknown)", []).append(i)
        flb = {}
        for fn, idxs in sorted(by_f.items(), key=lambda kv: -len(kv[1])):
            if len(idxs) < 500:
                continue
            arr = np.array(idxs, dtype=np.int32)
            flb[fn] = {
                "n": len(idxs),
                "room_kept": round(100.0 * float(same_room[arr].mean()), 2),
                "room_1hop_kept": round(100.0 * float(in_1hop[arr].mean()), 2),
                "paper_disp_p50_r": round(float(np.median(d_row[arr])), 3),
                "paper_disp_p90_r": round(float(np.percentile(d_row[arr], 90)), 3),
            }
        out["field_leaderboard"] = flb

    return out


# ---------------------------------------------------------------------------
# Hierarchy & Placement Helpers
# ---------------------------------------------------------------------------
def load_space(track_dir: Path, name: str, seed: int = 0) -> dict[str, Any]:
    hdir = track_dir / f"hier_{name}"
    sdir = hdir / f"seed_{seed}"
    vecs = np.load(track_dir / f"{name}.f16.npy", mmap_mode="r")
    cc = np.load(sdir / "c_coarse.f32.npy")
    cf = np.load(sdir / "c_fine.f32.npy")
    p_fc = np.load(sdir / "p_fine_coarse.i32.npy")
    top15 = np.load(sdir / "top15.i32.npy")
    gt100 = np.load(hdir / "gt_knn100.i32.npy")
    fine_id = top15[:, 0].astype(np.int32)
    coarse_id = p_fc[fine_id, 0].astype(np.int32)
    return {
        "name": f"{name}_s{seed}",
        "vecs": vecs,
        "cc": cc,
        "cf": cf,
        "p_fc": p_fc,
        "top15": top15,
        "fine_id": fine_id,
        "coarse_id": coarse_id,
        "gt100": gt100,
    }


def chain_and_place(space: dict[str, Any], W_coarse: np.ndarray, threads: int = 16) -> tuple[np.ndarray, np.ndarray]:
    """Run Recipe v2 chain_step + place_all from coarse 2D positions W_coarse."""
    W_fine = chain_step(space["cf"], space["cc"], W_coarse, space["p_fc"], rfrac=0.45, K=15)
    vecs = space["vecs"]

    def vec_fn(idx: np.ndarray) -> np.ndarray:
        v = np.asarray(vecs[idx], dtype=np.float32)
        v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        return v

    X_rows = place_all(space["top15"], vec_fn, W_fine, space["cf"], kw={}, threads=threads)
    return W_fine, X_rows


def build_keep_fine_map(
    a_fine: np.ndarray,
    W_A_fine: np.ndarray,
    space_B: dict[str, Any],
    threads: int = 16,
) -> np.ndarray:
    """Plato R3 keep-fine: freeze A's fine positions, average B-vectors per A-fine cell, re-place rows in B."""
    import faiss

    na = len(W_A_fine)
    vecs_B = space_B["vecs"]
    n, d = vecs_B.shape
    sums = np.zeros((na, d), dtype=np.float64)
    cnts = np.zeros(na, dtype=np.int64)
    blk = 100_000
    for a in range(0, n, blk):
        b = min(n, a + blk)
        vb = np.asarray(vecs_B[a:b], dtype=np.float32)
        lab = a_fine[a:b]
        np.add.at(sums, lab, vb)
        np.add.at(cnts, lab, 1)

    alive = cnts > 0
    alive_idx = np.nonzero(alive)[0]
    C_Bf = sums[alive_idx].astype(np.float32)
    C_Bf /= np.maximum(np.linalg.norm(C_Bf, axis=1, keepdims=True), 1e-12)
    W_alive = np.ascontiguousarray(W_A_fine[alive_idx], dtype=np.float64)

    # Exact top-15 nearest keep-fine centroids using faiss CPU multi-threaded IndexFlatIP
    faiss.omp_set_num_threads(threads)
    index = faiss.IndexFlatIP(d)
    index.add(np.ascontiguousarray(C_Bf, dtype=np.float32))
    top15_kf = np.empty((n, 15), dtype=np.int32)
    for a in range(0, n, 50_000):
        b = min(n, a + 50_000)
        vb = np.ascontiguousarray(vecs_B[a:b], dtype=np.float32)
        _, I = index.search(vb, 15)
        top15_kf[a:b] = I.astype(np.int32)

    def vec_fn(idx: np.ndarray) -> np.ndarray:
        v = np.asarray(vecs_B[idx], dtype=np.float32)
        v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        return v

    return place_all(top15_kf, vec_fn, W_alive, C_Bf, kw={}, threads=threads)


# ---------------------------------------------------------------------------
# Pair Sweep Runner
# ---------------------------------------------------------------------------
def run_pair_sweep(
    pair_name: str,
    ref_A: dict[str, Any],
    space_B: dict[str, Any],
    query_idx: np.ndarray,
    fields: list[str],
    out_dir: Path,
    seeds: list[int],
    threads: int = 16,
    ami_ceiling: float | None = None,
) -> dict[str, Any]:
    out_p = out_dir / f"pair_{pair_name}.json"
    if out_p.exists():
        print(f"  [pair {pair_name}] already evaluated -> {out_p.name}", flush=True)
        return json.loads(out_p.read_text())

    t0 = time.monotonic()
    print(f"\n=== Evaluating Pair: {pair_name} ===", flush=True)
    X_A = ref_A["X_A"]
    W_A_coarse = ref_A["W_A_coarse"]
    W_A_fine = ref_A["W_A_fine"]
    a_coarse = ref_A["a_coarse"]
    a_fine = ref_A["a_fine"]
    rooms_A = ref_A["rooms_A"]
    gt_A = ref_A.get("gt100")

    # Level 0 (when gt_A exists)
    level0 = eval_level0(gt_A, space_B["gt100"], fields, query_idx) if gt_A is not None else {"note": "no_gt_A"}
    if "mKNN15" in level0:
        print(f"  [Level 0] mKNN@15={level0['mKNN15']:.4f}, mKNN@100={level0['mKNN100']:.4f}", flush=True)

    # Level 1 (Fine Cell Fission / Fusion)
    na_fine = len(W_A_fine)
    nb_fine = len(space_B["cf"])
    level1, l1_arrays = eval_level1(a_fine, space_B["fine_id"], na_fine, nb_fine)
    print(
        f"  [Level 1] intact>=0.5={level1['pct_intact_ge05']:.1f}%, "
        f"fission_p50={level1['fission_Sa_p50']:.2f}, fusion_p50={level1['fusion_Mb_p50']:.2f}, "
        f"mutual_1to1={level1['mutual_1to1_pct']:.1f}%",
        flush=True,
    )

    # Coarse overlap & Map-A warm-start barycenters P_A
    nb_coarse = len(space_B["cc"])
    P_A, pi_v, s_v, mut_a, mut_b = compute_barycenter_target(a_coarse, space_B["coarse_id"], W_A_coarse, nb_coarse)
    print(
        f"  [Coarse overlap] mutual_1to1={len(mut_a)}/{nb_coarse} ({100*len(mut_a)/nb_coarse:.1f}%), "
        f"med pi_v={np.median(pi_v):.3f}, med s_v={np.median(s_v):.2f}",
        flush=True,
    )

    # Helper to rigidly align a candidate coarse+fine+row layout to Map A on mutual coarse centroids
    def align_and_score(W_c: np.ndarray, detailed_fields: bool = False) -> dict[str, Any]:
        W_f, X_rows = chain_and_place(space_B, W_c, threads=threads)
        if len(mut_a) >= 10:
            s, R, t = similarity_procrustes(W_c[mut_b], W_A_coarse[mut_a])
        else:
            # Fallback for shuffled control or extreme fracture: align on row sample
            sub = np.linspace(0, len(X_A) - 1, 50_000, dtype=np.int64)
            s, R, t = similarity_procrustes(X_rows[sub], X_A[sub])
        W_f_al = apply_similarity(W_f, s, R, t)
        X_al = apply_similarity(X_rows, s, R, t)
        return eval_arm_levels234(
            X_A, X_al, W_A_fine, W_f_al, l1_arrays, rooms_A, query_idx, space_B["gt100"],
            fields, threads=threads, detailed_fields=detailed_fields,
        )

    arms_results: dict[str, Any] = {}

    # 1. A-native (stability ceiling = 100%, B-quality floor)
    a_nat = eval_arm_levels234(
        X_A, X_A, W_A_fine, None, None, rooms_A, query_idx, space_B["gt100"], fields, threads=threads,
    )
    arms_results["A-native"] = a_nat
    print(f"  [A-native] B15={a_nat['B15']:.2f}, B100={a_nat['B100']:.2f}, room_kept={a_nat['room_kept']:.1f}%", flush=True)

    # 2. B-native + Procrustes (3 seeds) -> establishes B15_native & B100_native denominators!
    b_nat_runs = []
    for sd in seeds:
        Wc, _ = dreams_opentsne_positions(
            space_B["cc"], dim=2, lam=0.03, seed=sd, threads=threads, early_exag=12.0, early_exag_iter=250, n_iter=750,
        )
        b_nat_runs.append(align_and_score(Wc, detailed_fields=(sd == seeds[0])))
    b15_nat = float(np.mean([r["B15"] for r in b_nat_runs]))
    b100_nat = float(np.mean([r["B100"] for r in b_nat_runs]))
    arms_results["B-native+Procrustes"] = _aggregate_runs(b_nat_runs, b15_nat, b100_nat, ami_ceiling)
    print(
        f"  [B-native+Procrustes] B15={b15_nat:.2f}, B100={b100_nat:.2f}, "
        f"room_kept={arms_results['B-native+Procrustes']['room_kept']:.1f}%, "
        f"cell_disp={arms_results['B-native+Procrustes'].get('cell_disp_p50_r', -1):.2f}r",
        flush=True,
    )

    # 3. keep-fine (Plato R3 rigid baseline)
    # Note: for denseon_full (1M rows across 1.05M cells), only keep-fine if <= 100K active A-fine cells (or skip if sparse)
    n_active_af = int(len(np.unique(a_fine)))
    if n_active_af <= 120_000:
        X_kf = build_keep_fine_map(a_fine, W_A_fine, space_B, threads=threads)
        kf_res = eval_arm_levels234(
            X_A, X_kf, W_A_fine, None, None, rooms_A, query_idx, space_B["gt100"], fields, threads=threads,
        )
        arms_results["keep-fine"] = _aggregate_runs([kf_res], b15_nat, b100_nat, ami_ceiling)
        print(
            f"  [keep-fine] ratio15={arms_results['keep-fine']['ratio15']:.3f}, "
            f"ratio100={arms_results['keep-fine']['ratio100']:.3f}, "
            f"room_kept={arms_results['keep-fine']['room_kept']:.1f}%",
            flush=True,
        )
    else:
        arms_results["keep-fine"] = {"skipped": f"too_many_active_A_cells ({n_active_af})"}

    # 4. A-init (lam=0) across 3 early exaggeration schedules (Rule C2)
    init_specs = [
        ("A-init_exag0", 0.0, 0, 1.0),
        ("A-init_exag2", 0.0, 100, 2.0),
        ("A-init_exag12", 0.0, 250, 12.0),
    ]
    for arm_name, lam, e_it, e_val in init_specs:
        runs = []
        for sd in seeds:
            Wc, _ = dreams_opentsne_positions(
                space_B["cc"], dim=2, lam=lam, seed=sd, threads=threads,
                init_pos=P_A, tether_target=P_A, early_exag=e_val, early_exag_iter=e_it, n_iter=750,
            )
            runs.append(align_and_score(Wc))
        arms_results[arm_name] = _aggregate_runs(runs, b15_nat, b100_nat, ami_ceiling)
        r = arms_results[arm_name]
        print(
            f"  [{arm_name}] ratio15={r['ratio15']:.3f}, ratio100={r['ratio100']:.3f}, "
            f"room_kept={r['room_kept']:.1f}%, cell_disp={r.get('cell_disp_p50_r', -1):.2f}r",
            flush=True,
        )

    # 5. A-tether (uniform) lam sweep with exag=0 (preserving warm-start frame!) + check exag=2 at lam=0.1
    for lam in (0.01, 0.03, 0.1, 0.3, 1.0, 2.5, 5.0):
        arm_name = f"A-tether_u_lam{lam:g}"
        runs = []
        for sd in seeds:
            Wc, _ = dreams_opentsne_positions(
                space_B["cc"], dim=2, lam=lam, seed=sd, threads=threads,
                init_pos=P_A, tether_target=P_A, early_exag=1.0, early_exag_iter=0, n_iter=750,
            )
            runs.append(align_and_score(Wc, detailed_fields=(sd == seeds[0] and lam in (0.1, 1.0, 2.5))))
        arms_results[arm_name] = _aggregate_runs(runs, b15_nat, b100_nat, ami_ceiling)
        r = arms_results[arm_name]
        print(
            f"  [{arm_name}] ratio15={r['ratio15']:.3f}, ratio100={r['ratio100']:.3f}, "
            f"room_kept={r['room_kept']:.1f}%, cell_disp={r.get('cell_disp_p50_r', -1):.2f}r, "
            f"rho={r['room_spearman']:.3f}",
            flush=True,
        )

    # Also test exag=2 (100 iters) + tether at lam=0.1 to complete Rule C2 check
    runs_e2 = []
    for sd in seeds:
        Wc, _ = dreams_opentsne_positions(
            space_B["cc"], dim=2, lam=0.1, seed=sd, threads=threads,
            init_pos=P_A, tether_target=P_A, early_exag=2.0, early_exag_iter=100, n_iter=750,
        )
        runs_e2.append(align_and_score(Wc))
    arms_results["A-tether_u_lam0.1_exag2"] = _aggregate_runs(runs_e2, b15_nat, b100_nat, ami_ceiling)
    r = arms_results["A-tether_u_lam0.1_exag2"]
    print(f"  [A-tether_u_lam0.1_exag2] ratio15={r['ratio15']:.3f}, ratio100={r['ratio100']:.3f}, room_kept={r['room_kept']:.1f}%", flush=True)

    # 6. A-tether (pi-weighted confidence tether) for lam in {0.03, 0.1, 0.3, 1.0}
    for lam in (0.03, 0.1, 0.3, 1.0):
        arm_name = f"A-tether_pi_lam{lam:g}"
        runs = []
        for sd in seeds:
            Wc, _ = dreams_opentsne_positions(
                space_B["cc"], dim=2, lam=lam, seed=sd, threads=threads,
                init_pos=P_A, tether_target=P_A, tether_weights=pi_v,
                early_exag=1.0, early_exag_iter=0, n_iter=750,
            )
            runs.append(align_and_score(Wc, detailed_fields=(sd == seeds[0] and lam == 0.1)))
        arms_results[arm_name] = _aggregate_runs(runs, b15_nat, b100_nat, ami_ceiling)
        r = arms_results[arm_name]
        print(
            f"  [{arm_name}] ratio15={r['ratio15']:.3f}, ratio100={r['ratio100']:.3f}, "
            f"room_kept={r['room_kept']:.1f}%, cell_disp={r.get('cell_disp_p50_r', -1):.2f}r",
            flush=True,
        )

    # 7. ctrl-shuffled sanity control (permute row IDs before building M_{uv})
    rng_shuf = np.random.default_rng(999)
    a_coarse_shuf = a_coarse[rng_shuf.permutation(len(a_coarse))]
    P_shuf, _, _, _, _ = compute_barycenter_target(a_coarse_shuf, space_B["coarse_id"], W_A_coarse, nb_coarse)
    Wc_shuf, _ = dreams_opentsne_positions(
        space_B["cc"], dim=2, lam=0.1, seed=0, threads=threads,
        init_pos=P_shuf, tether_target=P_shuf, early_exag=1.0, early_exag_iter=0, n_iter=750,
    )
    shuf_res = align_and_score(Wc_shuf)
    arms_results["ctrl-shuffled"] = _aggregate_runs([shuf_res], b15_nat, b100_nat, ami_ceiling)
    r = arms_results["ctrl-shuffled"]
    print(f"  [ctrl-shuffled] ratio15={r['ratio15']:.3f}, ratio100={r['ratio100']:.3f}, room_kept={r['room_kept']:.1f}%", flush=True)

    # Add ratio15/ratio100 to A-native too
    arms_results["A-native"]["ratio15"] = round(arms_results["A-native"]["B15"] / max(b15_nat, 1e-6), 4)
    arms_results["A-native"]["ratio100"] = round(arms_results["A-native"]["B100"] / max(b100_nat, 1e-6), 4)

    result = {
        "pair": pair_name,
        "n_rows": len(X_A),
        "r_room": round(rooms_A["r_room"], 4),
        "seeds": seeds,
        "b15_native": round(b15_nat, 3),
        "b100_native": round(b100_nat, 3),
        "coarse_mutual_1to1_pct": round(100.0 * len(mut_a) / nb_coarse, 2),
        "coarse_pi_median": round(float(np.median(pi_v)), 4),
        "coarse_sv_median": round(float(np.median(s_v)), 3),
        "level0": level0,
        "level1": level1,
        "arms": arms_results,
        "wall_s": round(time.monotonic() - t0, 1),
    }
    out_p.write_text(json.dumps(result, indent=2))
    print(f"=== [Pair {pair_name} DONE] in {result['wall_s']}s -> {out_p.name} ===", flush=True)
    return result


def _aggregate_runs(runs: list[dict[str, Any]], b15_nat: float, b100_nat: float, ami_ceiling: float | None) -> dict[str, Any]:
    """Average numeric metrics across map seeds and compute ratio15, ratio100, and AMI_ratio."""
    out: dict[str, Any] = {"n_seeds": len(runs)}
    keys = [k for k in runs[0].keys() if isinstance(runs[0][k], (int, float))]
    for k in keys:
        vals = [float(r[k]) for r in runs if k in r]
        out[k] = round(float(np.mean(vals)), 4)
        if len(vals) > 1:
            out[k + "_sd"] = round(float(np.std(vals)), 4)
    out["ratio15"] = round(out["B15"] / max(b15_nat, 1e-6), 4)
    out["ratio100"] = round(out["B100"] / max(b100_nat, 1e-6), 4)
    if ami_ceiling and ami_ceiling > 0:
        out["ami_ratio"] = round(out["ami"] / ami_ceiling, 4)
    if "field_leaderboard" in runs[0]:
        out["field_leaderboard"] = runs[0]["field_leaderboard"]
    return out


# ---------------------------------------------------------------------------
# Track Drivers
# ---------------------------------------------------------------------------
def build_ref_from_space(space_A: dict[str, Any], cache_dir: Path, threads: int = 16) -> dict[str, Any]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    wc_p = cache_dir / f"W_coarse_{space_A['name']}.npy"
    wf_p = cache_dir / f"W_fine_{space_A['name']}.npy"
    xa_p = cache_dir / f"X_rows_{space_A['name']}.f32.npy"
    if wc_p.exists() and wf_p.exists() and xa_p.exists():
        W_c = np.load(wc_p)
        W_f = np.load(wf_p)
        X_A = np.load(xa_p).astype(np.float64)
    else:
        print(f"  Building Reference Map A: {space_A['name']}...", flush=True)
        W_c, _ = dreams_opentsne_positions(
            space_A["cc"], dim=2, lam=0.03, seed=0, threads=threads, early_exag=12.0, early_exag_iter=250, n_iter=750,
        )
        W_f, X_A = chain_and_place(space_A, W_c, threads=threads)
        np.save(wc_p, W_c)
        np.save(wf_p, W_f)
        np.save(xa_p, X_A.astype(np.float32))
    rooms_A = build_reference_rooms(X_A, n_rooms=150, seed=0)
    return {
        "W_A_coarse": W_c,
        "W_A_fine": W_f,
        "X_A": X_A,
        "a_coarse": space_A["coarse_id"],
        "a_fine": space_A["fine_id"],
        "rooms_A": rooms_A,
        "gt100": space_A["gt100"],
    }


def eval_track1a(seeds: list[int], threads: int) -> None:
    t1a = EXP_DIR / "track1a"
    out_dir = t1a / "eval"
    out_dir.mkdir(parents=True, exist_ok=True)

    tbl = pq.read_table(t1a / "titles.parquet", columns=["field"])
    fields = tbl["field"].to_pylist()
    query_idx = np.load(t1a / "query_idx.i32.npy")

    sp_d0 = load_space(t1a, "denseon_title", seed=0)
    sp_d1 = load_space(t1a, "denseon_title", seed=1)
    sp_g0 = load_space(t1a, "gte_title", seed=0)
    sp_j0 = load_space(t1a, "jinav5_title", seed=0)

    ref_d0 = build_ref_from_space(sp_d0, out_dir / "ref_maps", threads=threads)

    # 1. Same-encoder noise floor / ceiling: denseon_title (seed 0) -> denseon_title (seed 1)
    ceil_res = run_pair_sweep(
        "1A_denseon_title_seed0_to_seed1", ref_d0, sp_d1, query_idx, fields, out_dir, seeds=seeds, threads=threads,
    )
    ami_ceil = float(ceil_res["arms"]["B-native+Procrustes"]["ami"])
    print(f"[Track 1A AMI ceiling (same-encoder seed2)] = {ami_ceil:.4f}", flush=True)

    # 2. Pure encoder swap on byte-identical titles
    run_pair_sweep("1A_denseon_title_to_gte_title", ref_d0, sp_g0, query_idx, fields, out_dir, seeds=seeds, threads=threads, ami_ceiling=ami_ceil)
    run_pair_sweep("1A_denseon_title_to_jinav5_title", ref_d0, sp_j0, query_idx, fields, out_dir, seeds=seeds, threads=threads, ami_ceiling=ami_ceil)

    # 3. Real-world DenseOn-full (125M map reference) -> DenseOn-title (pure truncation!) & -> GTE-title (Track 2 bridge!)
    world = np.load(OA125_WORLD)
    X_full = np.load(t1a / "denseon_full_pos2d.f32.npy").astype(np.float64)
    ref_full = {
        "W_A_coarse": world["l32768"].astype(np.float64),
        "W_A_fine": world["l1048576"].astype(np.float64),
        "X_A": X_full,
        "a_coarse": np.load(t1a / "denseon_full_c15.i32.npy"),
        "a_fine": np.load(t1a / "denseon_full_c20.i32.npy"),
        "rooms_A": build_reference_rooms(X_full, n_rooms=150, seed=0),
        "gt100": None,
    }
    run_pair_sweep("1A_denseon_full_to_denseon_title", ref_full, sp_d0, query_idx, fields, out_dir, seeds=seeds, threads=threads, ami_ceiling=ami_ceil)
    run_pair_sweep("1A_denseon_full_to_gte_title", ref_full, sp_g0, query_idx, fields, out_dir, seeds=seeds, threads=threads, ami_ceiling=ami_ceil)


def eval_track1b(seeds: list[int], threads: int) -> None:
    t1b = EXP_DIR / "track1b"
    out_dir = t1b / "eval"
    out_dir.mkdir(parents=True, exist_ok=True)

    tbl = pq.read_table(t1b / "texts.parquet", columns=["field"])
    fields = tbl["field"].to_pylist()
    query_idx = np.load(t1b / "query_idx.i32.npy")

    sp_d0 = load_space(t1b, "denseon_abs", seed=0)
    sp_d1 = load_space(t1b, "denseon_abs", seed=1)
    sp_g0 = load_space(t1b, "gte_abs", seed=0)
    sp_j0 = load_space(t1b, "jinav5_abs", seed=0)

    ref_d0 = build_ref_from_space(sp_d0, out_dir / "ref_maps", threads=threads)

    # 1. Same-encoder ceiling on full abstracts
    ceil_res = run_pair_sweep(
        "1B_denseon_abs_seed0_to_seed1", ref_d0, sp_d1, query_idx, fields, out_dir, seeds=seeds, threads=threads,
    )
    ami_ceil = float(ceil_res["arms"]["B-native+Procrustes"]["ami"])
    print(f"[Track 1B AMI ceiling (same-encoder seed2)] = {ami_ceil:.4f}", flush=True)

    # 2. Matched title+abstract encoder swaps
    run_pair_sweep("1B_denseon_abs_to_gte_abs", ref_d0, sp_g0, query_idx, fields, out_dir, seeds=seeds, threads=threads, ami_ceiling=ami_ceil)
    run_pair_sweep("1B_denseon_abs_to_jinav5_abs", ref_d0, sp_j0, query_idx, fields, out_dir, seeds=seeds, threads=threads, ami_ceiling=ami_ceil)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--track", required=True, choices=["1a", "1b", "all"])
    ap.add_argument("--seeds", default="0,1,2")
    ap.add_argument("--threads", type=int, default=16)
    args = ap.parse_args()
    seeds = [int(x) for x in args.seeds.split(",")]
    if args.track in ("1a", "all"):
        eval_track1a(seeds, args.threads)
    if args.track in ("1b", "all"):
        eval_track1b(seeds, args.threads)


if __name__ == "__main__":
    main()
