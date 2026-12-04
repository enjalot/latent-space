"""Rung 3 Phase 2b+3 FUSED (Colab L4/A100): Zero-Vector-Upload HF->GPU Stream Placement onto 2^21 (2,097,152) Halo Leaves!

Streams native fp32 CLIP ViT-H/14 embeddings directly from HuggingFace into Colab NVMe (~33s/shard, prefetched in background),
and executes on GPU in ONE single pass per shard (~15s GPU time -> ~35s wall/shard = ~60 min for ALL 514M photos on 1 L4!!):
  1. Primary routing into B=1,024 buckets.
  2. 3-Neighbor Halo Exact fp32 top-15 search across each bucket's 4-bucket halo (4 × 2,048 = 8,192 candidate leaves!).
  3. Exact GPU `micro_source10` 2D placement against the 2^21 (2,097,152) chained world coordinates.
  4. Piggybacked exact fp32 brute-force top-1000 truth for all 4,096 eval queries across all 514M photos!
  5. Atomic per-shard checkpoint to `gdrive:relaion514m/placed_shards/` (~180 MB/shard, ~18 GB total!).

Also includes `--mode finalize` to merge all 100 shards -> `layer.f32.npy`, `cell.i32.npy`, `cos1.f32.npy`,
`top10_medoids.npz` (2,097,152 × 10), exact 514M `truth_514m.npz`, and exact S1 Metrology `score_514m.json`!
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import requests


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


_TLS = threading.local()


def get_session() -> requests.Session:
    s = getattr(_TLS, "sess", None)
    if s is None:
        s = requests.Session()
        ad = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16)
        s.mount("https://", ad)
        _TLS.sess = s
    return s


def download_hf_file(repo: str, rev: str, rpath: str, dst: Path, retries: int = 5) -> Path:
    url = f"https://huggingface.co/datasets/{repo}/resolve/{rev}/{rpath}"
    sess = get_session()
    for att in range(1, retries + 1):
        try:
            with sess.get(url, stream=True, timeout=(30, 180)) as r:
                r.raise_for_status()
                expected = int(r.headers.get("Content-Length") or 0)
                tmp = dst.with_suffix(".tmp")
                got = 0
                with open(tmp, "wb", buffering=4 * 1024 * 1024) as f:
                    for chunk in r.iter_content(chunk_size=4 * 1024 * 1024):
                        if chunk:
                            f.write(chunk)
                            got += len(chunk)
                if got < 1024 or (expected > 0 and got != expected):
                    tmp.unlink(missing_ok=True)
                    raise IOError(f"Truncated {rpath}: {got} != {expected}")
                tmp.replace(dst)
                return dst
        except Exception as e:
            if att == retries:
                raise RuntimeError(f"Failed {rpath}: {e}")
            time.sleep(min(25, 3 * att))
    raise RuntimeError(f"Unreachable {rpath}")


def place_batch_gpu(Xt, I_top15, Wt, C21_f16, gt, root_w, eye_k, rfrac: float = 0.45, ridge_fraction: float = 0.10):
    """Exact GPU micro_source10 against 2^21 fp16-stored unit centroids (promoted to fp64 for Gram solve)."""
    import torch
    K = I_top15.shape[1]
    I64 = I_top15.long()
    base_idx = I64[:, 0]
    w0 = Wt[base_idx]
    Ck64 = torch.nn.functional.normalize(C21_f16[I64].to(torch.float64), dim=2)
    Wk64 = Wt[I64].to(torch.float64)
    X64 = Xt.to(torch.float64)

    w = (root_w * root_w).to(torch.float64)
    rw = root_w.to(torch.float64)
    c_bar = torch.einsum("k,bkd->bd", w, Ck64)
    w_bar = torch.einsum("k,bkm->bm", w, Wk64)
    U = (Ck64 - c_bar.unsqueeze(1)) * rw.view(1, K, 1)
    V = (Wk64 - w_bar.unsqueeze(1)) * rw.view(1, K, 1)

    G = torch.bmm(U, U.transpose(1, 2))
    tr = torch.diagonal(G, dim1=1, dim2=2).sum(dim=1).clamp(min=1e-12)
    lam = (ridge_fraction * tr / float(K)).view(-1, 1, 1)
    A = torch.linalg.solve(G + lam * eye_k.to(torch.float64), V)

    dx = X64 - c_bar
    rhs = torch.bmm(U, dx.unsqueeze(2)).squeeze(2)
    pred = w_bar + torch.bmm(rhs.unsqueeze(1), A).squeeze(1)

    delta = pred - w0.to(torch.float64)
    dnorm = torch.linalg.norm(delta, dim=1, keepdim=True)
    rad = (rfrac * gt[base_idx]).to(torch.float64).unsqueeze(1)
    scale = torch.minimum(torch.ones_like(dnorm), rad / dnorm.clamp(min=1e-12))
    return (w0.to(torch.float64) + delta * scale).to(torch.float32)


def run_worker(args):
    import torch
    from scipy.spatial import cKDTree

    work = args.work
    work.mkdir(parents=True, exist_ok=True)
    remote = args.remote_root
    manifest = json.loads(args.manifest.read_text())
    repo, rev = manifest["dataset"], manifest["revision"]

    rclone_cmd(["copyto", f"{remote}/shards_index.json", str(work / "shards_index.json")])
    shards_index = json.loads((work / "shards_index.json").read_text())
    n_shards = int(shards_index["n_shards"])
    todo_req = parse_shards(args.shards, n_shards)
    done_set = list_done_shards(remote)
    todo = [s for s in todo_req if s not in done_set]
    print(f"ReLAION-514M Halo-2M Worker ({args.shards}): {len(todo)}/{len(todo_req)} shards remaining", flush=True)
    if not todo:
        return

    # Download backbone once (~3.5 GB total!)
    for rem_sub, loc_nm in [
        ("levels/10/centroids.npy", "buckets.npy"),
        ("levels/10/bucket_halo.i32.npy", "bucket_halo.i32.npy"),
        ("levels/21/centroids.f16.npy", "c21.f16.npy"),
        ("map_v2_2d/world.npz", "world.npz"),
        ("eval/q4096.f32.npy", "q4096.f32.npy"),
    ]:
        lp = work / loc_nm
        if not lp.exists():
            rclone_cmd(["copyto", f"{remote}/{rem_sub}", str(lp), "--multi-thread-streams=4"])

    B_np = np.load(work / "buckets.npy").astype(np.float32)
    halo_np = np.load(work / "bucket_halo.i32.npy").astype(np.int32)   # (1024, 4)
    C21_np = np.load(work / "c21.f16.npy")                              # (2097152, 768) fp16
    W_np = np.load(work / "world.npz")["W"].astype(np.float64)          # (2097152, 2)
    Q_np = np.load(work / "q4096.f32.npy").astype(np.float32)
    Q_np /= np.maximum(np.linalg.norm(Q_np, axis=1, keepdims=True), 1e-12)
    L_PER_B = len(C21_np) // len(B_np)                                  # 2048

    tree = cKDTree(np.unique(W_np, axis=0))
    gap_np = tree.query(W_np, k=2)[0][:, 1].astype(np.float32)

    dev = torch.device("cuda")
    torch.backends.cuda.matmul.allow_tf32 = False
    Bt_T = torch.nn.functional.normalize(torch.from_numpy(np.ascontiguousarray(B_np)).to(dev), dim=1).T.contiguous()
    C21_f16 = torch.from_numpy(np.ascontiguousarray(C21_np)).to(dev)    # 3.22 GB VRAM!
    Wt = torch.from_numpy(np.ascontiguousarray(W_np, np.float32)).to(dev)
    gt = torch.from_numpy(gap_np).to(dev)
    Qt_T = torch.from_numpy(np.ascontiguousarray(Q_np)).to(dev).T.contiguous()

    K = 15
    w_rank = 1.0 / (torch.arange(K, device=dev, dtype=torch.float32) + 1.0)
    w_rank = w_rank / w_rank.sum()
    root_w = torch.sqrt(w_rank)
    eye_k = torch.eye(K, device=dev, dtype=torch.float32).unsqueeze(0)

    ring = work / "ring"
    out_dir = work / "out"
    ring.mkdir(exist_ok=True)
    out_dir.mkdir(exist_ok=True)

    # Background 1-shard HF prefetcher (8 parallel connections)
    pq_buf: queue.Queue = queue.Queue(maxsize=1)
    err_box: list[BaseException] = []

    def fetcher():
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                for sid in todo:
                    sdir = ring / f"s_{sid:02d}"
                    shutil.rmtree(sdir, ignore_errors=True)
                    sdir.mkdir(parents=True)
                    files = manifest["shards"][sid]["files"]
                    futs = [pool.submit(download_hf_file, repo, rev, rp, sdir / f"f_{i:03d}.parquet") for i, rp in enumerate(files)]
                    lps = [f.result() for f in futs]
                    pq_buf.put((sid, sdir, lps))
        except BaseException as exc:
            err_box.append(exc)
        finally:
            pq_buf.put(None)

    th = threading.Thread(target=fetcher, daemon=True)
    th.start()

    nq = len(Q_np)
    TOPQ = 1000
    t_all = time.monotonic()

    while True:
        item = pq_buf.get()
        if item is None:
            break
        sid, sdir, lps = item
        t0 = time.monotonic()
        start_row = int(shards_index["shards"][sid]["start_row"])
        sn_exp = int(shards_index["shards"][sid]["n_rows"])

        cell_out = np.empty(sn_exp, dtype=np.int32)
        cos1_out = np.empty(sn_exp, dtype=np.float32)
        xy_out = np.empty((sn_exp, 2), dtype=np.float32)
        q_best_s = torch.full((nq, TOPQ), -2.0, device=dev, dtype=torch.float32)
        q_best_i = torch.full((nq, TOPQ), -1, device=dev, dtype=torch.int64)

        cur = 0
        try:
            # Process 1 Parquet file (~223K rows) at a time -> peak RAM < 2 GB, peak VRAM < 8 GB!
            for lp in lps:
                tbl = pq.read_table(lp, columns=["embedding"])
                nr = tbl.num_rows
                emb = np.asarray(tbl["embedding"].combine_chunks().values.to_numpy(zero_copy_only=False), dtype=np.float32).reshape(nr, 768)
                del tbl
                lp.unlink(missing_ok=True)

                Xt = torch.from_numpy(np.ascontiguousarray(emb)).to(dev, non_blocking=True)
                del emb
                Xt = torch.nan_to_num(Xt, nan=0.0, posinf=0.0, neginf=0.0)
                Xt = torch.nn.functional.normalize(Xt, dim=1)

                # 1. Piggyback exact fp32 brute-force q4096 top-1000 (< 0.15s for 223K rows!)
                for qa in range(0, nr, 32768):
                    qb = min(nr, qa + 32768)
                    sc_q = (Xt[qa:qb] @ Qt_T).T
                    kt = min(TOPQ, qb - qa)
                    bv, bi = torch.topk(sc_q, kt, dim=1)
                    bi_g = bi.to(torch.int64) + (start_row + cur + qa)
                    comb_s = torch.cat([q_best_s, bv], dim=1)
                    comb_i = torch.cat([q_best_i, bi_g], dim=1)
                    q_best_s, sub = torch.topk(comb_s, TOPQ, dim=1)
                    q_best_i = torch.gather(comb_i, 1, sub)
                    del sc_q, bv, bi, bi_g, comb_s, comb_i, sub

                # 2. Primary bucket routing (B=1,024) & grouped 3-neighbor halo exact fp32 top-15!
                bids = torch.argmax(Xt @ Bt_T, dim=1)
                ord_b = torch.argsort(bids)
                bids_s = bids[ord_b].cpu().numpy()
                Xt_s = Xt[ord_b]
                del Xt, bids

                starts = np.searchsorted(bids_s, np.arange(len(B_np) + 1))
                I15_s = torch.empty((nr, K), device=dev, dtype=torch.int32)
                S15_s = torch.empty((nr, K), device=dev, dtype=torch.float32)

                for bi in range(len(B_np)):
                    lo, hi = int(starts[bi]), int(starts[bi + 1])
                    if hi <= lo:
                        continue
                    hb = halo_np[bi]  # 4 bucket ids
                    cand_ids = torch.cat([
                        torch.arange(int(h) * L_PER_B, (int(h) + 1) * L_PER_B, device=dev, dtype=torch.int64)
                        for h in hb
                    ])  # (8192,)
                    C_halo = torch.nn.functional.normalize(C21_f16[cand_ids].to(torch.float32), dim=1)  # (8192, 768)
                    sc = Xt_s[lo:hi] @ C_halo.T  # exact fp32!
                    v, idx_loc = torch.topk(sc, K, dim=1)
                    I15_s[lo:hi] = cand_ids[idx_loc].to(torch.int32)
                    S15_s[lo:hi] = v
                    del cand_ids, C_halo, sc, v, idx_loc

                # 3. Exact GPU micro_source10 placement in 16K sub-batches
                xy_s = torch.empty((nr, 2), device=dev, dtype=torch.float32)
                for pa in range(0, nr, 16384):
                    pb = min(nr, pa + 16384)
                    xy_s[pa:pb] = place_batch_gpu(Xt_s[pa:pb], I15_s[pa:pb], Wt, C21_f16, gt, root_w, eye_k)

                # Unsort back to exact original file row order
                inv_ord = ord_b.cpu().numpy()
                cell_out[cur + inv_ord] = I15_s[:, 0].cpu().numpy()
                cos1_out[cur + inv_ord] = S15_s[:, 0].cpu().numpy()
                xy_out[cur + inv_ord] = xy_s.cpu().numpy()
                del Xt_s, I15_s, S15_s, xy_s, ord_b
                cur += nr
        finally:
            shutil.rmtree(sdir, ignore_errors=True)

        assert cur == sn_exp, f"shard {sid} row mismatch {cur} vs {sn_exp}"

        # Save & upload shard outputs atomically (~180 MB)
        s_cell_p = out_dir / f"shard_{sid:02d}.cell.i32.npy"
        s_cos1_p = out_dir / f"shard_{sid:02d}.cos1.f32.npy"
        s_xy_p = out_dir / f"shard_{sid:02d}.xy.f32.npy"
        s_q_p = out_dir / f"shard_{sid:02d}.q1000.npz"
        s_done_p = out_dir / f"shard_{sid:02d}.done.json"

        np.save(s_cell_p, cell_out)
        np.save(s_cos1_p, cos1_out)
        np.save(s_xy_p, xy_out)
        np.savez(s_q_p, I=q_best_i.cpu().numpy(), S=q_best_s.cpu().numpy())

        for fp in (s_cell_p, s_cos1_p, s_xy_p, s_q_p):
            rclone_cmd(["copyto", str(fp), f"{remote}/placed_shards/{fp.name}", "--drive-chunk-size=128M"])
            fp.unlink(missing_ok=True)

        wall = round(time.monotonic() - t0, 1)
        s_done_p.write_text(json.dumps({"shard_id": sid, "n_rows": sn_exp, "start_row": start_row, "wall_s": wall}, indent=2))
        rclone_cmd(["copyto", str(s_done_p), f"{remote}/placed_shards/{s_done_p.name}"])
        s_done_p.unlink(missing_ok=True)
        print(f"[rel shard_{sid:02d}] HALO-2M FUSED DONE ({sn_exp:,} rows in {wall}s, elapsed {(time.monotonic()-t_all)/60:.1f}m)", flush=True)

    th.join()
    if err_box:
        raise err_box[0]
    print(f"RELAION-514M WORKER ({args.shards}) ALL DONE in {(time.monotonic()-t_all)/60:.1f} min!", flush=True)


def run_finalize(args):
    """Merge all 100 shards -> layer.f32.npy, cell.i32.npy, cos1.f32.npy, top10_medoids.npz (2^21 × 10),
    exact 514M truth_514m.npz, and exact S1 Metrology score_514m.json!"""
    from scipy.spatial import cKDTree
    from scipy.spatial.distance import pdist
    from scipy.stats import spearmanr

    work = args.work / "finalize"
    work.mkdir(parents=True, exist_ok=True)
    remote = args.remote_root
    rclone_cmd(["copyto", f"{remote}/shards_index.json", str(work / "shards_index.json")])
    si = json.loads((work / "shards_index.json").read_text())
    n_shards = int(si["n_shards"])
    N = int(si["total_rows"])

    pdir = work / "placed_shards"
    edir = work / "eval"
    pdir.mkdir(exist_ok=True)
    edir.mkdir(exist_ok=True)
    print(f"Downloading all {n_shards} placed shards (~18 GB) + eval...", flush=True)
    rclone_cmd(["copy", f"{remote}/placed_shards", str(pdir), "--transfers=8", "--multi-thread-streams=4"])
    rclone_cmd(["copy", f"{remote}/eval", str(edir), "--include", "q4096*", "--transfers=4"])

    layer_p = work / "layer.f32.npy"
    cell_p = work / "cell.i32.npy"
    cos1_p = work / "cos1.f32.npy"
    layer_mm = np.lib.format.open_memmap(layer_p, mode="w+", dtype=np.float32, shape=(N, 2))
    cell_mm = np.lib.format.open_memmap(cell_p, mode="w+", dtype=np.int32, shape=(N,))
    cos1_mm = np.lib.format.open_memmap(cos1_p, mode="w+", dtype=np.float32, shape=(N,))

    q_gids = np.load(edir / "q4096.i64.npy")
    nq = len(q_gids)
    TOPQ = 1000
    best_I = np.full((nq, TOPQ), -1, dtype=np.int64)
    best_S = np.full((nq, TOPQ), -2.0, dtype=np.float32)

    for s in range(n_shards):
        sr = int(si["shards"][s]["start_row"])
        nr = int(si["shards"][s]["n_rows"])
        layer_mm[sr:sr + nr] = np.load(pdir / f"shard_{s:02d}.xy.f32.npy")
        cell_mm[sr:sr + nr] = np.load(pdir / f"shard_{s:02d}.cell.i32.npy")
        cos1_mm[sr:sr + nr] = np.load(pdir / f"shard_{s:02d}.cos1.f32.npy")
        qz = np.load(pdir / f"shard_{s:02d}.q1000.npz")
        cS = np.concatenate([best_S, qz["S"]], axis=1)
        cI = np.concatenate([best_I, qz["I"]], axis=1)
        part = np.argpartition(-cS, TOPQ, axis=1)[:, :TOPQ]
        rows_ar = np.arange(nq)[:, None]
        pS, pI = cS[rows_ar, part], cI[rows_ar, part]
        ord_s = np.argsort(-pS, axis=1)
        best_S, best_I = pS[rows_ar, ord_s], pI[rows_ar, ord_s]

    layer_mm.flush(); cell_mm.flush(); cos1_mm.flush()
    np.savez(edir / "truth_514m.npz", I=best_I, S=best_S, q_gids=q_gids)
    self_hit1 = float((best_I[:, 0] == q_gids).mean())
    print(f"Exact 514M brute-force truth merged! self-hit@1={self_hit1:.6f}, median cos@1000={float(np.median(best_S[:, -1])):.5f}", flush=True)

    M = 1 << 21
    counts = np.bincount(cell_mm, minlength=M)
    live = int((counts > 0).sum())
    max_cnt = int(counts.max())
    med_cnt = float(np.median(counts[counts > 0]))
    print(f"Live 2^21 cells: {live:,}/{M:,}, max_count={max_cnt:,}, median={med_cnt:.1f}", flush=True)

    # Top-10 medoids per live cell (for representative-only thumbnail fetching!)
    t_med = time.monotonic()
    KMED = 10
    med_rows = np.full((M, KMED), -1, dtype=np.int64)
    med_cos = np.full((M, KMED), -2.0, dtype=np.float32)
    CHUNK = 15_000_000
    for a in range(0, N, CHUNK):
        b = min(N, a + CHUNK)
        cc = np.asarray(cell_mm[a:b], dtype=np.int32)
        cs = np.asarray(cos1_mm[a:b], dtype=np.float32)
        order = np.lexsort((-cs, cc))
        cc_s, cs_s, rg_s = cc[order], cs[order], order.astype(np.int64) + a
        uniq_c, first_idx, cnt_c = np.unique(cc_s, return_index=True, return_counts=True)
        for ci, fi, cn in zip(uniq_c, first_idx, cnt_c):
            take = min(KMED, int(cn))
            new_r, new_s = rg_s[fi:fi + take], cs_s[fi:fi + take]
            cur_s = med_cos[ci]
            if new_s[0] <= cur_s[-1]:
                continue
            comb_s = np.concatenate([cur_s, new_s])
            comb_r = np.concatenate([med_rows[ci], new_r])
            ord2 = np.argsort(-comb_s)[:KMED]
            med_cos[ci], med_rows[ci] = comb_s[ord2], comb_r[ord2]
    np.savez(work / "top10_medoids.npz", rows=med_rows, cos1=med_cos, counts=counts)
    print(f"Top-10 medoids extracted for 2^21 cells in {time.monotonic()-t_med:.1f}s!", flush=True)

    # S1 Metrology on 514M 2D map! (Use chunked 2D exact search on GPU/CPU to keep RAM < 16 GB!)
    print("Scoring 514M 2D map (S1 Metrology: B@k, recall15@k, Shepard rho)...", flush=True)
    gt_I = np.where(best_I[:, :1] == q_gids[:, None], best_I[:, 1:], best_I[:, :-1])
    Y_q = np.asarray(layer_mm[q_gids], dtype=np.float32)

    # Exact 2D top-10,001 via chunked GPU L2 distance (zero 30GB cKDTree RAM spike; runs in ~12s on L4!)
    import torch
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    Yq_t = torch.from_numpy(np.ascontiguousarray(Y_q)).to(dev)
    Yq_n2 = (Yq_t * Yq_t).sum(dim=1, keepdim=True)  # (nq, 1)
    KMAP = 10001
    m_best_d = torch.full((nq, KMAP), 1e30, device=dev, dtype=torch.float32)
    m_best_i = torch.full((nq, KMAP), -1, device=dev, dtype=torch.int64)
    for a in range(0, N, 65536):
        b = min(N, a + 65536)
        yb = torch.from_numpy(np.ascontiguousarray(layer_mm[a:b])).to(dev)
        yb_n2 = (yb * yb).sum(dim=1).unsqueeze(0)  # (1, bn)
        d2 = (Yq_n2 + yb_n2 - 2.0 * (Yq_t @ yb.T)).clamp(min=0.0)
        kt = min(KMAP, b - a)
        dv, di = torch.topk(-d2, kt, dim=1)
        di_g = di.to(torch.int64) + a
        comb_d = torch.cat([m_best_d, -dv], dim=1)
        comb_i = torch.cat([m_best_i, di_g], dim=1)
        nv, sub = torch.topk(-comb_d, KMAP, dim=1)
        m_best_d = -nv
        m_best_i = torch.gather(comb_i, 1, sub)
        del yb, yb_n2, d2, dv, di, di_g, comb_d, comb_i, nv, sub
    map_I_all = m_best_i.cpu().numpy()
    map_I = np.empty((nq, 10000), dtype=np.int64)
    for i in range(nq):
        row = map_I_all[i]
        row = row[row != q_gids[i]]
        map_I[i] = row[:10000]

    def b_at_k(k):
        return round(100.0 * float(np.mean([len(set(gt_I[i, :k].tolist()) & set(map_I[i, :k].tolist())) / float(k) for i in range(nq)])), 3)

    def recall15_at(k):
        return round(100.0 * float(np.mean([len(set(gt_I[i, :15].tolist()) & set(map_I[i, :k].tolist())) / 15.0 for i in range(nq)])), 3)

    Q_vec = np.load(edir / "q4096.f32.npy")
    sub_idx = np.arange(min(1024, nq))
    cos_d = 1.0 - (Q_vec[sub_idx] @ Q_vec[sub_idx].T)
    iu = np.triu_indices(len(sub_idx), k=1)
    shep_rho = float(spearmanr(cos_d[iu], pdist(Y_q[sub_idx])).statistic)

    score = {
        "dataset": si["dataset"],
        "total_rows": N,
        "fine_cells_capacity": M,
        "live_cells": live,
        "max_cell_count": max_cnt,
        "median_cell_count": round(med_cnt, 1),
        "self_hit1": round(self_hit1, 6),
        "B@15": b_at_k(15),
        "B@100": b_at_k(100),
        "B@400": b_at_k(400),
        "B@1000": b_at_k(999),
        "recall15@100": recall15_at(100),
        "recall15@400": recall15_at(400),
        "recall15@2000": recall15_at(2000),
        "recall15@10000": recall15_at(10000),
        "shepard_rho_1024": round(shep_rho, 4),
    }
    print(f"[SCORE 514M] {json.dumps(score, indent=2)}", flush=True)
    (work / "score_514m.json").write_text(json.dumps(score, indent=2))
    np.save(work / "q4096_map15.i64.npy", map_I[:, :15].astype(np.int64))

    for fp, rem_sub in [
        (layer_p, "map_v2_2d/layer.f32.npy"),
        (cell_p, "map_v2_2d/cell.i32.npy"),
        (cos1_p, "map_v2_2d/cos1.f32.npy"),
        (work / "top10_medoids.npz", "map_v2_2d/top10_medoids.npz"),
        (work / "score_514m.json", "map_v2_2d/score_514m.json"),
        (work / "q4096_map15.i64.npy", "map_v2_2d/q4096_map15.i64.npy"),
        (edir / "truth_514m.npz", "eval/truth_514m.npz"),
    ]:
        rclone_cmd(["copyto", str(fp), f"{remote}/{rem_sub}", "--drive-chunk-size=128M"])
    print("RELAION-514M PHASE 2b+3 FINALIZE COMPLETE!", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["worker", "finalize"], required=True)
    ap.add_argument("--manifest", type=Path, required=True)
    ap.add_argument("--shards", type=str, default="0-99")
    ap.add_argument("--remote-root", type=str, default="gdrive:relaion514m")
    ap.add_argument("--work", type=Path, default=Path("/content/work_rel_p2b"))
    a = ap.parse_args()
    if a.mode == "worker":
        run_worker(a)
    else:
        run_finalize(a)


if __name__ == "__main__":
    main()
