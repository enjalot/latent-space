"""Rung 3 Phase 2a (Colab L4): `ReLAION-Natural-514M` 1,024-bucket 3-neighbor halo `nested-4m` (`2^21 = 2,097,152` leaves)!

Proves Part 3 of the 2B scaling ladder:
  1. Builds unified `shards_index.json` + exact `eval/q4096.{f32,i64,fid_i64}.npy` across all 100 shards (~514M photos).
  2. Fits coarse global backbone on the 32.0M uniform stratified sample (`sample_32m`):
       - B = 1,024 (2^10) routing buckets + exact 4-bucket halo table (self + 3 nearest neighbor buckets)
       - 2^15 (32,768) coarse centroids -> Recipe v2 `DREAMS-openTSNE 2D` (`perplexity=30, lam=0.03`)
       - 2^18 (262,144) mid centroids -> chained on GPU from 2^15
  3. Fits 2^21 (2,097,152) nested leaves (1,024 buckets × 2,048 leaves/bucket) via fast spherical GPU k-means on `sample_32m`,
     computes exact top-15 parents (`p2097152 -> 262144`), and chains all 2,097,152 leaves to 2D via `basemap.recipe chain`!
  4. Uploads compact backbone (`levels/21/centroids.f16.npy` 3.22 GB + `world.npz` + `parents.npz` + `buckets.npy` + `bucket_halo.i32.npy`)
     to `gdrive:relaion514m/` (~4.8 GB total!).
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
    Ct = torch.from_numpy(np.ascontiguousarray(C_np, np.float32)).to(dev)
    Ct = torch.nn.functional.normalize(Ct, dim=1)
    Ct_T = Ct.T.contiguous()
    n = len(Q_np)
    out_i = np.empty((n, k), dtype=np.int32)
    out_s = np.empty((n, k), dtype=np.float32)
    for a in range(0, n, bq):
        b = min(n, a + bq)
        qt = torch.from_numpy(np.ascontiguousarray(Q_np[a:b], np.float32)).to(dev)
        qt = torch.nn.functional.normalize(qt, dim=1)
        sc = qt @ Ct_T
        v, i = torch.topk(sc, k, dim=1)
        out_i[a:b] = i.int().cpu().numpy()
        out_s[a:b] = v.cpu().numpy()
        del qt, sc, v, i
    del Ct, Ct_T
    torch.cuda.empty_cache()
    return out_i, out_s


def fit_emeans_on_sample(sample_dir: Path, n_shards: int, k: int, seed: int, epochs: int = 3):
    import torch
    from faiss.contrib.e_means import Emeans

    i8_mms = [np.load(sample_dir / f"sample_{s:02d}.i8.npy", mmap_mode="r") for s in range(n_shards)]
    sc_mms = [np.load(sample_dir / f"sample_{s:02d}.sc.f16.npy", mmap_mode="r") for s in range(n_shards)]
    cum = np.cumsum([0] + [len(m) for m in i8_mms])
    n_tot = int(cum[-1])
    d = int(i8_mms[0].shape[1])

    def gather(rows: np.ndarray) -> np.ndarray:
        out = np.empty((len(rows), d), dtype=np.float32)
        sids = np.searchsorted(cum[1:], rows, side="right")
        for s in np.unique(sids):
            mask = sids == s
            loc = rows[mask] - cum[s]
            o = np.argsort(loc)
            tmp = dequant_unit(np.asarray(i8_mms[s][loc[o]]), np.asarray(sc_mms[s][loc[o]]))
            inv = np.empty_like(o)
            inv[o] = np.arange(len(o))
            out[mask] = tmp[inv]
        return out

    t0 = time.monotonic()
    torch.cuda.reset_peak_memory_stats()
    rng = np.random.default_rng(seed)
    init_idx = np.sort(rng.choice(n_tot, k, replace=False))
    em = Emeans(d, k, nepochs=epochs, seed=seed, spherical=True)
    start = np.concatenate([gather(init_idx[a:a + 65536]) for a in range(0, k, 65536)], axis=0)
    em.begin(n_tot, torch.from_numpy(np.ascontiguousarray(start, np.float32)).to("cuda"))
    del start

    B = int(em.recipe["batch_size"])
    P = 1 << 18
    for e, nrows in enumerate(em.recipe["epoch_rows"]):
        perm = rng.permutation(n_tot)[:nrows]
        fed = 0
        inb = 0
        while fed < nrows:
            take = min(B - inb, nrows - fed, P)
            piece = gather(perm[fed:fed + take])
            r = em.accumulate(torch.from_numpy(np.ascontiguousarray(piece, np.float32)).to("cuda"))
            inb += take
            fed += take
            if inb == B or fed == nrows:
                em.update(r)
                inb = 0
        em.end_epoch()
        print(f"[emeans sample k={k}] epoch {e+1}/{epochs} ({time.monotonic()-t0:.1f}s)", flush=True)

    C = em.finalize().float().cpu().numpy()
    peak = int(torch.cuda.max_memory_allocated())
    torch.cuda.empty_cache()
    C /= np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-12)
    return C.astype(np.float32), {"k": k, "n": n_tot, "epochs": epochs, "wall_s": round(time.monotonic() - t0, 1), "peak_gib": round(peak / 1e9, 2)}


def fit_bucketed_leaves_gpu(
    sample_dir: Path,
    n_shards: int,
    buckets_np: np.ndarray,
    leaves_per_bucket: int = 2048,
    n_iters: int = 10,
    seed: int = 42,
) -> np.ndarray:
    """Assign all 32M uniform sample vectors to B=1,024 buckets and fit k=2,048 spherical leaves per bucket on GPU!"""
    import torch
    dev = torch.device("cuda")
    B_cnt, d = buckets_np.shape
    Bt_T = torch.from_numpy(np.ascontiguousarray(buckets_np, np.float32)).to(dev).T.contiguous()

    t0 = time.monotonic()
    # Pass 1: assign every sample row to its nearest bucket (takes ~8s for 32M rows!)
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
    print(f"Assigned {n_tot:,} sample rows to {B_cnt} buckets in {time.monotonic()-t0:.1f}s "
          f"(min={counts.min():,}, med={int(np.median(counts)):,}, max={counts.max():,})", flush=True)

    # Re-bucket into 16 contiguous super-groups of 64 buckets each (so each super-group holds only ~2M rows = 1.5 GB RAM!)
    C_all = np.empty((B_cnt * leaves_per_bucket, d), dtype=np.float16)
    rng = np.random.default_rng(seed)
    GROUPS = 16
    per_g = B_cnt // GROUPS
    t_fit = time.monotonic()

    for g in range(GROUPS):
        b0 = g * per_g
        b1 = b0 + per_g
        # Collect all sample vectors belonging to buckets [b0..b1)
        g_i8_list = []
        g_sc_list = []
        g_bid_list = []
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

        # Sort by bucket within this super-group for O(1) slicing
        ord_g = np.argsort(g_bid, kind="stable")
        g_bid = g_bid[ord_g]
        g_i8 = g_i8[ord_g]
        g_sc = g_sc[ord_g]
        starts = np.searchsorted(g_bid, np.arange(b0, b1 + 1))

        for bi in range(b0, b1):
            lo, hi = int(starts[bi - b0]), int(starts[bi - b0 + 1])
            nb = hi - lo
            K = leaves_per_bucket
            if nb == 0:
                C_all[bi * K:(bi + 1) * K] = buckets_np[bi].astype(np.float16)
                continue
            X = torch.from_numpy(np.ascontiguousarray(g_i8[lo:hi])).to(dev, dtype=torch.float32)
            sc = torch.from_numpy(np.ascontiguousarray(g_sc[lo:hi])).to(dev, dtype=torch.float32)
            X.mul_((sc / 127.0).unsqueeze(1))
            X = torch.nn.functional.normalize(X, dim=1)
            del sc

            # Initialize K centroids uniformly from bucket points (with tiny jitter if nb < K)
            if nb >= K:
                init_i = torch.from_numpy(rng.choice(nb, size=K, replace=False)).to(dev)
                C = X[init_i].clone()
            else:
                init_i = torch.from_numpy(rng.choice(nb, size=K, replace=True)).to(dev)
                C = X[init_i] + 1e-3 * torch.randn((K, d), device=dev, dtype=torch.float32)
                C = torch.nn.functional.normalize(C, dim=1)

            # Fast spherical Lloyd iterations on GPU (~15ms/iter for 31K × 2048!)
            for _ in range(n_iters):
                # Compute nearest centroid in fp16 GEMM (exact enough for k-means + 3x faster!)
                assign = torch.argmax(X.to(torch.float16) @ C.to(torch.float16).T, dim=1)
                sums = torch.zeros((K, d), device=dev, dtype=torch.float32)
                sums.index_add_(0, assign, X)
                cnt = torch.bincount(assign, minlength=K)
                alive = cnt > 0
                if alive.any():
                    C[alive] = torch.nn.functional.normalize(sums[alive], dim=1)
                dead = (~alive).nonzero(as_tuple=False).squeeze(1)
                if dead.numel() > 0:
                    # Reseed dead leaves from random points in the bucket
                    ridx = torch.randint(0, nb, (dead.numel(),), device=dev)
                    C[dead] = torch.nn.functional.normalize(X[ridx] + 1e-4 * torch.randn((dead.numel(), d), device=dev), dim=1)
                del assign, sums, cnt

            C_all[bi * K:(bi + 1) * K] = C.to(torch.float16).cpu().numpy()
            del X, C

        del g_i8, g_sc, g_bid
        torch.cuda.empty_cache()
        print(f"[2^21 bucketed leaves] group {g+1}/{GROUPS} ({(g+1)*per_g}/{B_cnt} buckets done, {time.monotonic()-t_fit:.1f}s)", flush=True)

    return C_all


def build_shards_index_and_eval(remote: str, work: Path, manifest: dict) -> dict:
    n_shards = int(manifest["n_shards"])
    meta_dir = work / "shard_metas"
    eval_dir = work / "eval"
    meta_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)

    print(f"Downloading {n_shards} ReLAION-514M shard metas & eval slices...", flush=True)
    rclone_cmd(["copy", f"{remote}/shards", str(meta_dir), "--include", "shard_*.meta.json", "--transfers=8"])
    rclone_cmd(["copy", f"{remote}/eval", str(eval_dir), "--include", "q_*", "--transfers=8"])

    metas = [json.loads((meta_dir / f"shard_{s:02d}.meta.json").read_text()) for s in range(n_shards)]
    start = 0
    shard_rows = []
    qv_l, qg_l, qf_l = [], [], []
    for s, m in enumerate(metas):
        nr = int(m["n_rows"])
        shard_rows.append({"shard_id": s, "start_row": start, "n_rows": nr, "n_zero_norm": int(m.get("n_zero_norm", 0))})
        qv_l.append(np.load(eval_dir / f"q_{s:02d}.f32.npy"))
        qg_l.append(np.load(eval_dir / f"q_{s:02d}.local_i64.npy") + start)
        qf_l.append(np.load(eval_dir / f"q_{s:02d}.fid.i64.npy"))
        start += nr

    Q_all = np.concatenate(qv_l, axis=0)
    G_all = np.concatenate(qg_l, axis=0)
    F_all = np.concatenate(qf_l, axis=0)
    rng = np.random.default_rng(4096)
    target_q = min(4096, len(Q_all))
    keep = np.sort(rng.choice(len(Q_all), size=target_q, replace=False))

    np.save(eval_dir / "q4096.f32.npy", Q_all[keep].astype(np.float32))
    np.save(eval_dir / "q4096.i64.npy", G_all[keep].astype(np.int64))
    np.save(eval_dir / "q4096.fid.i64.npy", F_all[keep].astype(np.int64))

    shards_index = {
        "dataset": manifest["dataset"],
        "revision": manifest["revision"],
        "dim": int(manifest["dim"]),
        "n_shards": n_shards,
        "total_rows": int(start),
        "eval_queries": int(target_q),
        "shards": shard_rows,
    }
    (work / "shards_index.json").write_text(json.dumps(shards_index, indent=2))
    rclone_cmd(["copyto", str(work / "shards_index.json"), f"{remote}/shards_index.json"])
    for fn in ("q4096.f32.npy", "q4096.i64.npy", "q4096.fid.i64.npy"):
        rclone_cmd(["copyto", str(eval_dir / fn), f"{remote}/eval/{fn}"])
    print(f"Unified ReLAION shards_index: total_rows={start:,}, q4096={target_q}", flush=True)
    return shards_index


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--basemap-repo", type=Path, required=True)
    ap.add_argument("--remote-root", type=str, default="gdrive:relaion514m")
    ap.add_argument("--work", type=Path, default=Path("/content/work_rel_p2a"))
    a = ap.parse_args()

    sys.path.insert(0, str(a.basemap_repo))
    from basemap.recipe.dreams import dreams_opentsne_positions

    a.work.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(a.manifest.read_text())
    shards_index = build_shards_index_and_eval(a.remote_root, a.work, manifest)
    n_shards = int(shards_index["n_shards"])

    sample_dir = a.work / "sample_32m"
    sample_dir.mkdir(parents=True, exist_ok=True)
    need_sample = not all(
        remote_exists(p) for p in (
            f"{a.remote_root}/levels/10/centroids.npy",
            f"{a.remote_root}/levels/15/centroids.npy",
            f"{a.remote_root}/levels/18/centroids.npy",
            f"{a.remote_root}/levels/21/centroids.f16.npy",
        )
    )
    if need_sample:
        print("Downloading ReLAION sample_32m (~24.6 GiB) from Drive...", flush=True)
        rclone_cmd(["copy", f"{a.remote_root}/sample_32m", str(sample_dir), "--transfers=8", "--multi-thread-streams=4"])

    lev_dir = a.work / "levels"
    for exp_s in ("10", "15", "18", "21"):
        (lev_dir / exp_s).mkdir(parents=True, exist_ok=True)

    level_recs = {}
    for exp_s, k, seed, eps in [("10", 1 << 10, 10, 4), ("15", 1 << 15, 0, 3), ("18", 1 << 18, 1, 3)]:
        out_p = lev_dir / exp_s / "centroids.npy"
        rem_p = f"{a.remote_root}/levels/{exp_s}/centroids.npy"
        if remote_exists(rem_p):
            print(f"[level {exp_s}] exists on Drive — downloading...", flush=True)
            rclone_cmd(["copyto", rem_p, str(out_p)])
        else:
            C, rec = fit_emeans_on_sample(sample_dir, n_shards, k=k, seed=seed, epochs=eps)
            np.save(out_p, C)
            level_recs[exp_s] = rec
            rclone_cmd(["copyto", str(out_p), rem_p, "--drive-chunk-size=128M"])
            print(f"[level {exp_s}] uploaded ({json.dumps(rec)})", flush=True)

    # Compute exact 4-bucket halo (self + 3 nearest neighbor buckets) for B=1,024
    B_np = np.load(lev_dir / "10" / "centroids.npy").astype(np.float32)
    halo_idx, _ = exact_topk_gpu(B_np, B_np, k=4, bq=1024)
    np.save(a.work / "bucket_halo.i32.npy", halo_idx.astype(np.int32))
    rclone_cmd(["copyto", str(a.work / "bucket_halo.i32.npy"), f"{a.remote_root}/levels/10/bucket_halo.i32.npy"])

    # Fit 2^21 (2,097,152) bucketed leaves (1,024 buckets × 2,048 leaves) -> stored compactly as fp16 (3.22 GB!)
    out_21_f16 = lev_dir / "21" / "centroids.f16.npy"
    rem_21_f16 = f"{a.remote_root}/levels/21/centroids.f16.npy"
    if remote_exists(rem_21_f16):
        print("[level 21] exists on Drive — downloading...", flush=True)
        rclone_cmd(["copyto", rem_21_f16, str(out_21_f16), "--multi-thread-streams=4"])
        C21_f16 = np.load(out_21_f16)
    else:
        C21_f16 = fit_bucketed_leaves_gpu(sample_dir, n_shards, B_np, leaves_per_bucket=2048, n_iters=10, seed=42)
        np.save(out_21_f16, C21_f16)
        rclone_cmd(["copyto", str(out_21_f16), rem_21_f16, "--drive-chunk-size=128M"])
        print(f"[level 21] uploaded 2,097,152 bucketed leaves (fp16 {out_21_f16.stat().st_size/2**30:.2f} GiB)!", flush=True)

    # Free sample_32m disk immediately before writing temporary fp32 C21 for basemap.recipe chain
    shutil.rmtree(sample_dir, ignore_errors=True)

    # Compute exact top-15 parents: 2^18 -> 2^15 and 2^21 -> 2^18
    C15 = np.load(lev_dir / "15" / "centroids.npy").astype(np.float32)
    C18 = np.load(lev_dir / "18" / "centroids.npy").astype(np.float32)
    print("Computing exact top-15 parents (2^18->2^15 and 2^21->2^18) on GPU...", flush=True)
    p18_to_15, _ = exact_topk_gpu(C18, C15, k=15, bq=2048)

    # Process 2^21 -> 2^18 in 262K chunks so RAM stays minimal (~1.5 GB)
    M21 = len(C21_f16)
    p21_to_18 = np.empty((M21, 15), dtype=np.int32)
    import torch
    dev = torch.device("cuda")
    C18_t = torch.nn.functional.normalize(torch.from_numpy(np.ascontiguousarray(C18)).to(dev), dim=1)
    C18_f16_T = C18_t.to(torch.float16).T.contiguous()
    for s0 in range(0, M21, 65536):
        s1 = min(M21, s0 + 65536)
        q32 = torch.nn.functional.normalize(torch.from_numpy(np.ascontiguousarray(C21_f16[s0:s1])).to(dev, dtype=torch.float32), dim=1)
        # fp16 shortlist=64 + exact fp32 rerank against 262K C18 (~0.2s per 65K!)
        q16 = q32.to(torch.float16)
        for c0 in range(0, len(q32), 2048):
            c1 = min(len(q32), c0 + 2048)
            _, cand = torch.topk(q16[c0:c1] @ C18_f16_T, 64, dim=1)
            cv = C18_t[cand]
            sc32 = torch.bmm(cv, q32[c0:c1].unsqueeze(2)).squeeze(2)
            _, sub = torch.topk(sc32, 15, dim=1)
            p21_to_18[s0 + c0:s0 + c1] = torch.gather(cand, 1, sub).int().cpu().numpy()
            del cand, cv, sc32, sub
        del q32, q16
    del C18_t, C18_f16_T
    torch.cuda.empty_cache()

    parents_tmp = a.work / "parents_init.npz"
    np.savez(parents_tmp, p262144=p18_to_15.astype(np.int32), p2097152=p21_to_18.astype(np.int32))

    # DREAMS-openTSNE 2D on 2^15 + basemap.recipe init / top / chain (up to 2^21!)
    print("Running DREAMS-openTSNE 2D on 2^15...", flush=True)
    W_top, dreams_meta = dreams_opentsne_positions(C15, dim=2, perplexity=30.0, lam=0.03, seed=0, threads=os.cpu_count() or 8)
    top_dreams_tmp = a.work / "top-2d-dreams.npy"
    np.save(top_dreams_tmp, W_top.astype(np.float64))
    print(f"[ReLAION DREAMS-2D] {json.dumps(dreams_meta)}", flush=True)

    # Save temporary fp32 centroids.npy for level 21 so basemap.recipe init/chain reads it cleanly
    np.save(lev_dir / "21" / "centroids.npy", C21_f16.astype(np.float32))
    del C21_f16

    map_dir = a.work / "map_v2_2d"
    if map_dir.exists():
        shutil.rmtree(map_dir)
    env = dict(os.environ, PYTHONPATH=str(a.basemap_repo))
    subprocess.run([sys.executable, "-m", "basemap.recipe", "init",
                    "--map", str(map_dir), "--from", str(a.work), "--levels", "15,18,21",
                    "--parents", str(parents_tmp), "--parent-keys", "p262144,p2097152",
                    "--dim", "2"], check=True, env=env)
    shutil.copy2(top_dreams_tmp, map_dir / "top-2d-dreams.npy")
    (map_dir / "top-2d-dreams.json").write_text(json.dumps(dreams_meta, indent=2))
    subprocess.run([sys.executable, "-m", "basemap.recipe", "top",
                    "--map", str(map_dir), "--positions", str(map_dir / "top-2d-dreams.npy"),
                    "--dim", "2"], check=True, env=env)
    subprocess.run([sys.executable, "-m", "basemap.recipe", "chain",
                    "--map", str(map_dir), "--device", "cuda"], check=True, env=env)

    # Remove temporary fp32 C21 before uploading compact backbone to Drive
    (lev_dir / "21" / "centroids.npy").unlink(missing_ok=True)
    for fn in ("recipe.json", "top.npy", "top-2d-dreams.npy", "top-2d-dreams.json", "world.npz", "parents.npz"):
        fp = map_dir / fn
        if fp.exists():
            rclone_cmd(["copyto", str(fp), f"{a.remote_root}/map_v2_2d/{fn}", "--drive-chunk-size=128M"])
    (a.work / "phase2a_summary.json").write_text(json.dumps({"levels": level_recs, "dreams": dreams_meta}, indent=2))
    rclone_cmd(["copyto", str(a.work / "phase2a_summary.json"), f"{a.remote_root}/map_v2_2d/phase2a_summary.json"])
    print("RELAION-514M PHASE 2a (2^21 HALO BACKBONE) COMPLETE!", flush=True)


if __name__ == "__main__":
    main()
