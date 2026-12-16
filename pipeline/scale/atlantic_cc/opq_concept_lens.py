"""CPU OPQ+RVQ 16,384-Atom Concept Dictionary for Atlantic-CC (jina-v5-nano-clustering, 768d).

Fits an S=8 subspace x 2-stage (Coarse OPQ K=1,024 + Fine RVQ K=1,024 = 16,384 atoms, d_sub=96)
dictionary strictly on CPU (`CUDA_VISIBLE_DEVICES=""`) over 250,000 stratified NVMe vectors
(200K clean from shards 000010..000258 + 50K contaminated from shards 000000..000009).
"""
from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
from sklearn.cluster import MiniBatchKMeans

SHARDS_DIR = Path("/data/atlantic-cc/rung_a1/shards")
ASSETS_DIR = Path("/data/atlantic-cc/assets_v1")
WORK_DIR = ASSETS_DIR / "work_shards"


def load_stratified_vectors(
    n_clean: int = 200_000,
    n_contam: int = 50_000,
    seed: int = 20261214,
) -> tuple[np.ndarray, list[dict[str, Any]]]:
    """Sample stratified normalized fp32 vectors + metadata from the 259 NVMe A1 shards."""
    rng = np.random.default_rng(seed)
    contam_sids = list(range(0, 10))
    clean_sids = list(range(10, 259))

    def _plan_split(sids: list[int], total_target: int) -> list[tuple[int, int, np.ndarray]]:
        manifests = []
        tot_rows = 0
        for sid in sids:
            m = json.loads((SHARDS_DIR / f"shard_{sid:06d}/manifest.json").read_text())
            r = int(m["rows"])
            manifests.append((sid, r))
            tot_rows += r
        plan = []
        acc = 0
        for idx, (sid, r) in enumerate(manifests):
            if idx == len(manifests) - 1:
                take = max(1, total_target - acc)
            else:
                take = max(1, int(round(total_target * r / tot_rows)))
            take = min(take, r)
            acc += take
            pick = np.sort(rng.choice(r, size=take, replace=False))
            plan.append((sid, r, pick))
        return plan

    plan_co = _plan_split(contam_sids, n_contam)
    plan_cl = _plan_split(clean_sids, n_clean)
    all_plan = [(sid, r, pick, True) for sid, r, pick in plan_co] + [
        (sid, r, pick, False) for sid, r, pick in plan_cl
    ]

    def _read_one(item):
        sid, r, pick, is_c = item
        sd = SHARDS_DIR / f"shard_{sid:06d}"
        v_mm = np.memmap(sd / "vec_i8.bin", dtype=np.int8, mode="r", shape=(r, 768))
        s_mm = np.memmap(sd / "vec_scale.f16", dtype=np.float16, mode="r", shape=(r,))
        v = np.asarray(v_mm[pick], dtype=np.float32) * np.asarray(s_mm[pick], dtype=np.float32)[:, None]
        v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)

        cols = ["domain", "year", "h1", "snippet", "url"] + (["decon_matches"] if is_c else [])
        tbl = pq.read_table(sd / "meta.parquet", columns=cols).take(pick.tolist())
        doms = tbl["domain"].to_pylist()
        yrs = tbl["year"].to_pylist()
        h1s = tbl["h1"].to_pylist()
        sns = tbl["snippet"].to_pylist()
        urls = tbl["url"].to_pylist()
        dms = tbl["decon_matches"].to_pylist() if is_c else [None] * len(pick)
        meta = [
            {
                "shard_id": sid,
                "row_in_shard": int(pick[j]),
                "is_contam": is_c,
                "domain": doms[j] or "",
                "year": int(yrs[j]) if yrs[j] is not None else 0,
                "h1": (h1s[j] or "").strip()[:140],
                "snippet": (sns[j] or "").strip()[:240],
                "url": (urls[j] or "")[:200],
                "decon": dms[j] or "",
            }
            for j in range(len(pick))
        ]
        return v, meta

    vecs = []
    metas: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for v, m in ex.map(_read_one, all_plan):
            vecs.append(v)
            metas.extend(m)
    X = np.concatenate(vecs, axis=0).astype(np.float32, copy=False)
    return X, metas


def _fit_subspace_kmeans(
    X_sub: np.ndarray,
    K: int = 1024,
    n_init: int = 1,
    max_iter: int = 25,
    batch_size: int = 8192,
    seed: int = 0,
) -> tuple[np.ndarray, np.ndarray]:
    """Fit K centroids on (N, d_sub) and repair any empty clusters so 0% dead atoms."""
    km = MiniBatchKMeans(
        n_clusters=K,
        init="k-means++",
        n_init=n_init,
        max_iter=max_iter,
        batch_size=batch_size,
        reassignment_ratio=0.02,
        random_state=seed,
    )
    km.fit(X_sub)
    C = km.cluster_centers_.astype(np.float32)

    # Exact assignment + dead-atom repair + 2 Lloyd refinement steps
    N = len(X_sub)
    labels = np.empty(N, dtype=np.int32)
    dists = np.empty(N, dtype=np.float32)
    c_n2 = np.sum(C * C, axis=1)
    for a in range(0, N, 32768):
        b = min(N, a + 32768)
        xb = X_sub[a:b]
        x_n2 = np.sum(xb * xb, axis=1, keepdims=True)
        d2 = np.maximum(x_n2 + c_n2[None, :] - 2.0 * (xb @ C.T), 0.0)
        idx = np.argmin(d2, axis=1)
        labels[a:b] = idx
        dists[a:b] = d2[np.arange(b - a), idx]

    counts = np.bincount(labels, minlength=K)
    dead = np.flatnonzero(counts == 0)
    if len(dead) > 0:
        worst = np.argsort(-dists)[: len(dead)]
        C[dead] = X_sub[worst]
        c_n2 = np.sum(C * C, axis=1)
        for a in range(0, N, 32768):
            b = min(N, a + 32768)
            xb = X_sub[a:b]
            d2 = np.maximum(np.sum(xb * xb, axis=1, keepdims=True) + c_n2[None, :] - 2.0 * (xb @ C.T), 0.0)
            labels[a:b] = np.argmin(d2, axis=1)

    # 2 Lloyd polish passes
    for _ in range(2):
        C_new = np.zeros_like(C)
        cnt = np.bincount(labels, minlength=K)
        np.add.at(C_new, labels, X_sub)
        live = cnt > 0
        C_new[live] /= cnt[live, None]
        if not live.all():
            dead = np.flatnonzero(~live)
            C_new[dead] = C[dead]
        C = C_new
        c_n2 = np.sum(C * C, axis=1)
        for a in range(0, N, 32768):
            b = min(N, a + 32768)
            xb = X_sub[a:b]
            d2 = np.maximum(np.sum(xb * xb, axis=1, keepdims=True) + c_n2[None, :] - 2.0 * (xb @ C.T), 0.0)
            labels[a:b] = np.argmin(d2, axis=1)
    return C, labels


def _assign_subspace(X_sub: np.ndarray, C: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    N = len(X_sub)
    labels = np.empty(N, dtype=np.int32)
    dists = np.empty(N, dtype=np.float32)
    c_n2 = np.sum(C * C, axis=1)
    for a in range(0, N, 32768):
        b = min(N, a + 32768)
        xb = X_sub[a:b]
        d2 = np.maximum(np.sum(xb * xb, axis=1, keepdims=True) + c_n2[None, :] - 2.0 * (xb @ C.T), 0.0)
        idx = np.argmin(d2, axis=1)
        labels[a:b] = idx
        dists[a:b] = d2[np.arange(b - a), idx]
    return labels, dists


def fit_opq_rvq(
    X_train: np.ndarray,
    X_val: np.ndarray,
    S: int = 8,
    K: int = 1024,
    opq_iters: int = 3,
    seed: int = 20261214,
) -> dict[str, Any]:
    """Fit S=8 x 2-stage (Coarse OPQ K=1024 + Fine RVQ K=1024 = 16,384 atoms) on CPU."""
    t0 = time.monotonic()
    N, D = X_train.shape
    d_sub = D // S
    assert D == S * d_sub

    rng = np.random.default_rng(seed)
    # Initial orthogonal rotation via balanced SVD / random orthogonal or identity + PCA eigenvalue balancing
    # Start with identity so Matryoshka subspaces remain interpretable, then refine via OPQ Procrustes!
    R = np.eye(D, dtype=np.float32)

    # OPQ alternating optimization on 64K subsample for speed (~25s total)
    sub_idx = rng.choice(N, size=min(64_000, N), replace=False)
    X_sub_opq = X_train[sub_idx]
    for it in range(opq_iters):
        Z = X_sub_opq @ R
        Z_hat = np.empty_like(Z)
        for s in range(S):
            a, b = s * d_sub, (s + 1) * d_sub
            Cs, lbs = _fit_subspace_kmeans(Z[:, a:b], K=K, max_iter=15, seed=seed + it * 10 + s)
            Z_hat[:, a:b] = Cs[lbs]
        # Procrustes orthogonal rotation update: min_R || X R - Z_hat ||_F
        U, _, Vt = np.linalg.svd(X_sub_opq.T @ Z_hat, full_matrices=False)
        R = (U @ Vt).astype(np.float32)
        recon_cos = float(np.mean(np.sum(Z * (Z_hat / np.maximum(np.linalg.norm(Z_hat, axis=1, keepdims=True), 1e-12)), axis=1)))
        print(f"  [OPQ iter {it+1}/{opq_iters}] 64K coarse recon cos = {recon_cos:.4f} ({time.monotonic()-t0:.1f}s)", flush=True)

    # Full Stage 1 (Coarse OPQ) fit on all X_train
    print(f"  Fitting Stage 1 Coarse OPQ (S={S}, K={K}) on {N:,} vectors...", flush=True)
    Z_tr = X_train @ R
    Z_hat1_tr = np.empty_like(Z_tr)
    C_coarse = np.empty((S, K, d_sub), dtype=np.float32)
    codes1_tr = np.empty((N, S), dtype=np.int32)
    for s in range(S):
        a, b = s * d_sub, (s + 1) * d_sub
        Cs, lbs = _fit_subspace_kmeans(Z_tr[:, a:b], K=K, max_iter=25, seed=seed + 100 + s)
        C_coarse[s] = Cs
        codes1_tr[:, s] = lbs
        Z_hat1_tr[:, a:b] = Cs[lbs]
    print(f"  Stage 1 Coarse OPQ complete ({time.monotonic()-t0:.1f}s)", flush=True)

    # Stage 2 (Fine RVQ) fit on residuals Z_tr - Z_hat1_tr
    print(f"  Fitting Stage 2 Fine RVQ (S={S}, K={K}) on residuals...", flush=True)
    res_tr = Z_tr - Z_hat1_tr
    Z_hat2_tr = np.empty_like(Z_tr)
    C_fine = np.empty((S, K, d_sub), dtype=np.float32)
    codes2_tr = np.empty((N, S), dtype=np.int32)
    for s in range(S):
        a, b = s * d_sub, (s + 1) * d_sub
        Cs, lbs = _fit_subspace_kmeans(res_tr[:, a:b], K=K, max_iter=25, seed=seed + 200 + s)
        C_fine[s] = Cs
        codes2_tr[:, s] = lbs
        Z_hat2_tr[:, a:b] = Cs[lbs]
    print(f"  Stage 2 Fine RVQ complete ({time.monotonic()-t0:.1f}s)", flush=True)

    # Evaluate on held-out X_val
    Z_val = X_val @ R
    codes1_val = np.empty((len(X_val), S), dtype=np.int32)
    codes2_val = np.empty((len(X_val), S), dtype=np.int32)
    Z_hat1_val = np.empty_like(Z_val)
    Z_hat2_val = np.empty_like(Z_val)
    for s in range(S):
        a, b = s * d_sub, (s + 1) * d_sub
        lb1, _ = _assign_subspace(Z_val[:, a:b], C_coarse[s])
        codes1_val[:, s] = lb1
        Z_hat1_val[:, a:b] = C_coarse[s][lb1]
        lb2, _ = _assign_subspace(Z_val[:, a:b] - Z_hat1_val[:, a:b], C_fine[s])
        codes2_val[:, s] = lb2
        Z_hat2_val[:, a:b] = C_fine[s][lb2]

    def _metrics(Z_true: np.ndarray, Z_rec: np.ndarray) -> tuple[float, float]:
        mse = float(np.mean(np.sum((Z_true - Z_rec) ** 2, axis=1)))
        var = float(np.mean(np.sum((Z_true - Z_true.mean(axis=0, keepdims=True)) ** 2, axis=1)))
        ev = 1.0 - mse / max(var, 1e-12)
        Zn = Z_true / np.maximum(np.linalg.norm(Z_true, axis=1, keepdims=True), 1e-12)
        Rn = Z_rec / np.maximum(np.linalg.norm(Z_rec, axis=1, keepdims=True), 1e-12)
        cos = float(np.mean(np.sum(Zn * Rn, axis=1)))
        return cos, ev

    c_cos, c_ev = _metrics(Z_val, Z_hat1_val)
    f_cos, f_ev = _metrics(Z_val, Z_hat1_val + Z_hat2_val)

    # Check dead atoms across all 16,384 atoms
    dead1 = sum(int((np.bincount(codes1_tr[:, s], minlength=K) == 0).sum()) for s in range(S))
    dead2 = sum(int((np.bincount(codes2_tr[:, s], minlength=K) == 0).sum()) for s in range(S))
    dead1_val = sum(int((np.bincount(codes1_val[:, s], minlength=K) == 0).sum()) for s in range(S))

    metrics = {
        "S": S,
        "K_per_stage": K,
        "total_atoms": S * K * 2,
        "d_sub": d_sub,
        "n_train": N,
        "n_val": len(X_val),
        "val_coarse_cos": round(c_cos, 4),
        "val_coarse_explained_var": round(c_ev, 4),
        "val_coarse_plus_fine_cos": round(f_cos, 4),
        "val_coarse_plus_fine_explained_var": round(f_ev, 4),
        "dead_atoms_train": dead1 + dead2,
        "dead_atoms_train_pct": round(100.0 * (dead1 + dead2) / (S * K * 2), 4),
        "dead_coarse_atoms_val": dead1_val,
        "fit_seconds": round(time.monotonic() - t0, 1),
    }
    print(f"  [METRICS] {metrics}", flush=True)
    return {
        "R": R,
        "C_coarse": C_coarse,
        "C_fine": C_fine,
        "codes1_tr": codes1_tr,
        "codes2_tr": codes2_tr,
        "codes1_val": codes1_val,
        "codes2_val": codes2_val,
        "metrics": metrics,
    }


def export_200_atom_eval_batches(
    res: dict[str, Any],
    X_all: np.ndarray,
    metas: list[dict[str, Any]],
    train_idx: np.ndarray,
    val_idx: np.ndarray,
    n_atoms: int = 200,
    seed: int = 20261214,
) -> list[dict[str, Any]]:
    """Select 200 stratified Coarse OPQ atoms (140 general + 60 contam-enriched) with 80/20 snippets for subagent auto-interp + F1."""
    rng = np.random.default_rng(seed)
    R = res["R"]
    C_coarse = res["C_coarse"]
    S, K, d_sub = C_coarse.shape

    # Reconstruct full codes1 on all 250K vectors
    Z_all = X_all @ R
    codes1_all = np.empty((len(X_all), S), dtype=np.int32)
    dists1_all = np.empty((len(X_all), S), dtype=np.float32)
    for s in range(S):
        a, b = s * d_sub, (s + 1) * d_sub
        lb, d2 = _assign_subspace(Z_all[:, a:b], C_coarse[s])
        codes1_all[:, s] = lb
        dists1_all[:, s] = d2

    is_contam = np.array([m["is_contam"] for m in metas], dtype=bool)
    base_contam_rate = float(is_contam.mean())

    atom_stats = []
    for s in range(S):
        cnt = np.bincount(codes1_all[:, s], minlength=K)
        cnt_c = np.bincount(codes1_all[is_contam, s], minlength=K)
        for k in range(K):
            n_tot = int(cnt[k])
            n_co = int(cnt_c[k])
            if n_tot < 20:
                continue
            rate = n_co / n_tot
            enrich = rate / max(base_contam_rate, 1e-6)
            atom_stats.append({
                "atom_id": f"s{s}_k{k}",
                "subspace": s,
                "code": k,
                "count": n_tot,
                "contam_count": n_co,
                "contam_enrichment": round(enrich, 3),
            })

    # Pick 60 top contamination-enriched atoms (min count >= 25) and 140 top general atoms across subspaces
    contam_cands = sorted(
        [a for a in atom_stats if a["contam_count"] >= 10],
        key=lambda x: (-x["contam_enrichment"], -x["contam_count"]),
    )
    picked_ids = set()
    picked = []
    for a in contam_cands:
        if len(picked) >= 60:
            break
        picked.append({**a, "stratum": "contam_enriched"})
        picked_ids.add(a["atom_id"])

    # Spread 140 general atoms evenly across the 8 subspaces (~17-18 per subspace)
    by_s = {s: sorted([a for a in atom_stats if a["subspace"] == s and a["atom_id"] not in picked_ids], key=lambda x: -x["count"]) for s in range(S)}
    per_s = 140 // S
    rem = 140 - per_s * S
    for s in range(S):
        quota = per_s + (1 if s < rem else 0)
        # Take stratified across top frequency ranks (ranks 0..100)
        pool = by_s[s][:120]
        step = max(1, len(pool) // max(quota, 1))
        chosen = pool[::step][:quota]
        for a in chosen:
            picked.append({**a, "stratum": "general_web"})
            picked_ids.add(a["atom_id"])

    # Build observed (12 pos) + heldout (3 pos + 3 neg) snippets for each of the 200 atoms
    n_all = len(X_all)
    catalog_input = []
    for a in picked[:n_atoms]:
        s = a["subspace"]
        k = a["code"]
        mask = codes1_all[:, s] == k
        pos_idx = np.flatnonzero(mask)
        # Sort positive examples closest to centroid in subspace s
        pos_ord = pos_idx[np.argsort(dists1_all[pos_idx, s])]
        # Take top 60 closest and sample 15 evenly so we get clean representative diversity
        top_pool = pos_ord[: min(60, len(pos_ord))]
        if len(top_pool) >= 15:
            sel_pos = top_pool[np.linspace(0, len(top_pool) - 1, 15, dtype=int)]
        else:
            sel_pos = top_pool

        neg_pool = np.flatnonzero(~mask)
        sel_neg = rng.choice(neg_pool, size=3, replace=False)

        def _fmt(idx_arr):
            out_l = []
            for ii in idx_arr.tolist():
                m = metas[ii]
                out_l.append({
                    "domain": m["domain"],
                    "h1": m["h1"],
                    "snippet": m["snippet"][:180],
                    "is_contam": m["is_contam"],
                    "decon": m["decon"][:60] if m["decon"] else "",
                })
            return out_l

        obs_pos = _fmt(sel_pos[:12])
        val_pos = _fmt(sel_pos[12:15])
        val_neg = _fmt(sel_neg)

        catalog_input.append({
            **a,
            "observed_pos": obs_pos,
            "heldout_eval": [
                {"item_id": f"p{j}", "true_pos": True, **x} for j, x in enumerate(val_pos)
            ] + [
                {"item_id": f"n{j}", "true_pos": False, **x} for j, x in enumerate(val_neg)
            ],
        })

    # Shuffle heldout_eval order for blind confirmation scoring? Keep ground truth separate for scoring!
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    (WORK_DIR / "opq_atoms_200_full.json").write_text(json.dumps(catalog_input, indent=1, ensure_ascii=False))
    n_b = 5
    bsz = (len(catalog_input) + n_b - 1) // n_b
    for b in range(n_b):
        # Strip true_pos from heldout_eval in the blind batch passed to subagents!
        blind = []
        for it in catalog_input[b * bsz : (b + 1) * bsz]:
            ev = []
            for e in it["heldout_eval"]:
                ec = dict(e)
                ec.pop("true_pos", None)
                ev.append(ec)
            rng.shuffle(ev)
            blind.append({
                "atom_id": it["atom_id"],
                "subspace": it["subspace"],
                "code": it["code"],
                "count": it["count"],
                "contam_enrichment": it["contam_enrichment"],
                "stratum": it["stratum"],
                "observed_pos": it["observed_pos"],
                "heldout_blind": ev,
            })
        (WORK_DIR / f"opq_atoms_batch_{b}.json").write_text(json.dumps(blind, indent=1, ensure_ascii=False))
    print(f"Exported {len(catalog_input)} stratified OPQ atoms into {n_b} blind auto-interp+F1 batches.", flush=True)
    return catalog_input


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-clean", type=int, default=200_000)
    ap.add_argument("--n-contam", type=int, default=50_000)
    ap.add_argument("--seed", type=int, default=20261214)
    args = ap.parse_args()

    os.nice(10)
    t0 = time.monotonic()
    print(f"=== Loading {args.n_clean:,} clean + {args.n_contam:,} contam NVMe vectors on CPU ===", flush=True)
    X, metas = load_stratified_vectors(args.n_clean, args.n_contam, args.seed)
    N = len(X)
    rng = np.random.default_rng(args.seed)
    perm = rng.permutation(N)
    n_val = int(round(0.10 * N))
    val_idx = perm[:n_val]
    train_idx = perm[n_val:]
    print(f"  Loaded {N:,} x 768 vectors in {time.monotonic()-t0:.1f}s (train={len(train_idx):,}, val={len(val_idx):,})", flush=True)

    res = fit_opq_rvq(X[train_idx], X[val_idx], S=8, K=1024, opq_iters=3, seed=args.seed)

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    npz_path = ASSETS_DIR / "opq_rvq_16k_jina_clust.npz"
    np.savez_compressed(
        npz_path,
        R=res["R"],
        C_coarse=res["C_coarse"],
        C_fine=res["C_fine"],
    )
    print(f"  Saved weights to {npz_path} ({npz_path.stat().st_size/1e6:.1f} MB)", flush=True)

    export_200_atom_eval_batches(res, X, metas, train_idx, val_idx, n_atoms=200, seed=args.seed)

    meta_json = {
        "model_id": "jinaai/jina-embeddings-v5-text-nano-clustering",
        "metrics": res["metrics"],
        "weights_path": str(npz_path),
        "atoms_labeled_count": 0,
        "atoms": [],
    }
    (ASSETS_DIR / "opq_rvq_16k_jina_clust.json").write_text(json.dumps(meta_json, indent=2))


if __name__ == "__main__":
    main()
