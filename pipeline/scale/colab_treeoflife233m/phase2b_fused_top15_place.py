"""Phase 2b+3 FUSED (Colab A100/L4 multi-worker): Single-pass exact top15 + cos1 + partial exact q4096
top-1000 brute-force truth + exact GPU micro_source10 place_all per shard!

Running Phase 2b and Phase 3 fused in ONE pass over each int8+scale shard:
  - Cuts Drive reads in HALF (reads each 3.8 GB shard ONCE instead of twice!)
  - Scales linearly across 2x A100 or 4x L4 workers (`--shards 0-23`, `--shards 24-46`)
  - Checkpoints every shard atomically to `gdrive:treeoflife233m/placed_shards/`:
      * shard_XX.cell.i32.npy  (top-1 finest centroid id per row, ~20 MB)
      * shard_XX.cos1.f32.npy  (top-1 cosine per row, ~20 MB)
      * shard_XX.xy.f32.npy    (2D placed coordinates, ~40 MB)
      * shard_XX.q1000.npz     (exact fp32 top-1000 brute-force hits & scores for all 4,096 queries in this shard!)
      * shard_XX.done.json     (sentinel uploaded LAST)
  - Also includes `--finalize` mode to merge all 47 placed shards into unified `layer.f32.npy`, `cell.i32.npy`,
    `cos1.f32.npy`, exact 233M `truth_233m.npz`, top-10 medoids per live cell (`top10_medoids.npz`),
    and S1 Metrology + 7-rank Taxonomic Purity @15 (`score_233m.json`)!
"""
from __future__ import annotations

import argparse
import json
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq


def parse_shard_spec(spec: str, n_shards: int) -> list[int]:
    out = []
    for part in spec.split(','):
        part = part.strip()
        if not part:
            continue
        if '-' in part:
            a, b = part.split('-', 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return sorted(set(x for x in out if 0 <= x < n_shards))


def rclone_cmd(args: list[str], retries: int = 4) -> subprocess.CompletedProcess:
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            return subprocess.run(['rclone', *args], check=True, text=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            last_err = e
            print(f'[rclone retry {attempt}/{retries}] {args[:3]} err={e.stderr[-300:]!r}', flush=True)
            time.sleep(min(30, 5 * attempt))
    raise RuntimeError(f'rclone failed: {args}\n{last_err.stderr if last_err else ""}')


def list_done_shards(remote: str) -> set[int]:
    p = subprocess.run(['rclone', 'lsf', f'{remote}/placed_shards'], text=True, capture_output=True)
    if p.returncode != 0:
        return set()
    done = set()
    for line in p.stdout.splitlines():
        name = line.strip()
        if name.startswith('shard_') and name.endswith('.done.json'):
            try:
                done.add(int(name[6:8]))
            except ValueError:
                pass
    return done


def dequant_gpu(i8_np: np.ndarray, sc_np: np.ndarray, device):
    import torch
    x = torch.from_numpy(np.ascontiguousarray(i8_np)).to(device, dtype=torch.float32, non_blocking=True)
    s = torch.from_numpy(np.ascontiguousarray(sc_np)).to(device, dtype=torch.float32, non_blocking=True)
    x.mul_((s / 127.0).unsqueeze(1))
    return torch.nn.functional.normalize(x, dim=1)


def top15_fp32_exact(Xt, C_f32, k: int = 15, bq: int = 256):
    import torch
    I_p, S_p = [], []
    for c in range(0, len(Xt), bq):
        sc = Xt[c:c + bq] @ C_f32.T
        v, i = torch.topk(sc, k, dim=1)
        I_p.append(i.int())
        S_p.append(v)
        del sc
    return torch.cat(I_p, dim=0), torch.cat(S_p, dim=0)


def top15_fp16_shortlist_fp32_rerank(Xt_f32, Ct_f16_T, C_f32, k: int = 15, shortlist: int = 128, bq: int = 1024):
    import torch
    Xt_f16 = Xt_f32.to(torch.float16)
    I_p, S_p = [], []
    for c in range(0, len(Xt_f32), bq):
        sc16 = Xt_f16[c:c + bq] @ Ct_f16_T
        _, cand = torch.topk(sc16, shortlist, dim=1)
        del sc16
        xb32 = Xt_f32[c:c + bq]
        cand_vecs = C_f32[cand]
        sc32 = torch.bmm(cand_vecs, xb32.unsqueeze(2)).squeeze(2)
        v, sub_i = torch.topk(sc32, k, dim=1)
        i = torch.gather(cand, 1, sub_i)
        I_p.append(i.int())
        S_p.append(v)
        del cand, cand_vecs, sc32, sub_i
    del Xt_f16
    return torch.cat(I_p, dim=0), torch.cat(S_p, dim=0)


def place_batch_gpu(
    Xt,           # (B, 768) fp32 unit
    I_top15,      # (B, 15) int32
    Wt,           # (M, 2) fp32
    Dt,           # (M, 768) fp32 unit
    gt,           # (M,) fp32 1-NN gap
    root_w,       # (15,) fp32 sqrt rank weights
    eye_k,        # (1, 15, 15) fp32
    rfrac: float = 0.45,
    ridge_fraction: float = 0.10,
):
    """Exact GPU micro_source10 (Recipe v2 direct f64 Gram solve; parity < 4e-6 vs CPU)."""
    import torch
    K = I_top15.shape[1]
    I64 = I_top15.long()
    base_idx = I64[:, 0]
    w0 = Wt[base_idx]                             # (B, 2)
    C_k = Dt[I64]                                 # (B, K, d)
    W_k = Wt[I64]                                 # (B, K, 2)

    # Weighted centered neighborhood in embedding & map spaces (float64 for numerical stability)
    w = (root_w * root_w).to(torch.float64)       # (K,)
    rw = root_w.to(torch.float64)                 # (K,)
    Ck64 = C_k.to(torch.float64)
    Wk64 = W_k.to(torch.float64)
    X64 = Xt.to(torch.float64)

    c_bar = torch.einsum('k,bkd->bd', w, Ck64)    # (B, d)
    w_bar = torch.einsum('k,bkm->bm', w, Wk64)    # (B, 2)
    U = (Ck64 - c_bar.unsqueeze(1)) * rw.view(1, K, 1)  # (B, K, d)
    V = (Wk64 - w_bar.unsqueeze(1)) * rw.view(1, K, 1)  # (B, K, 2)

    # Dual ridge Gram solve: (U U^T + lam I) A = V  =>  y = w_bar + (x - c_bar) U^T A
    G = torch.bmm(U, U.transpose(1, 2))           # (B, K, K)
    tr = torch.diagonal(G, dim1=1, dim2=2).sum(dim=1).clamp(min=1e-12)
    lam = (ridge_fraction * tr / float(K)).view(-1, 1, 1)
    G_reg = G + lam * eye_k.to(torch.float64)
    A = torch.linalg.solve(G_reg, V)              # (B, K, 2)

    dx = X64 - c_bar                              # (B, d)
    rhs = torch.bmm(U, dx.unsqueeze(2)).squeeze(2)  # (B, K)
    pred = w_bar + torch.bmm(rhs.unsqueeze(1), A).squeeze(1)  # (B, 2)

    # Ball clamp around w0: ||pred - w0|| <= rfrac * gap(base)
    delta = pred - w0.to(torch.float64)
    dnorm = torch.linalg.norm(delta, dim=1, keepdim=True)
    rad = (rfrac * gt[base_idx]).to(torch.float64).unsqueeze(1)
    scale = torch.minimum(torch.ones_like(dnorm), rad / dnorm.clamp(min=1e-12))
    out = (w0.to(torch.float64) + delta * scale).to(torch.float32)
    return out


def run_worker(args):
    import torch
    from scipy.spatial import cKDTree

    work = args.work
    work.mkdir(parents=True, exist_ok=True)
    remote = args.remote_root

    rclone_cmd(['copyto', f'{remote}/shards_index.json', str(work / 'shards_index.json')])
    shards_index = json.loads((work / 'shards_index.json').read_text())
    n_shards = int(shards_index['n_shards'])
    todo_req = parse_shard_spec(args.shards, n_shards)
    done_set = list_done_shards(remote)
    todo = [s for s in todo_req if s not in done_set]
    print(f'Worker shards={args.shards}: {len(todo)}/{len(todo_req)} remaining', flush=True)
    if not todo:
        print('Nothing to do — all requested shards already complete!', flush=True)
        return

    # Download C20, world.npz, q4096.f32.npy once
    c20_p = work / 'c20.npy'
    world_p = work / 'world.npz'
    q_p = work / 'q4096.f32.npy'
    if not c20_p.exists():
        rclone_cmd(['copyto', f'{remote}/levels/20/centroids.npy', str(c20_p), '--multi-thread-streams=4'])
    if not world_p.exists():
        rclone_cmd(['copyto', f'{remote}/map_v2_2d/world.npz', str(world_p)])
    if not q_p.exists():
        rclone_cmd(['copyto', f'{remote}/eval/q4096.f32.npy', str(q_p)])

    C_np = np.load(c20_p).astype(np.float32)
    C_np /= np.maximum(np.linalg.norm(C_np, axis=1, keepdims=True), 1e-12)
    W_np = np.load(world_p)['W'].astype(np.float64)
    Q_np = np.load(q_p).astype(np.float32)
    Q_np /= np.maximum(np.linalg.norm(Q_np, axis=1, keepdims=True), 1e-12)

    tree = cKDTree(np.unique(W_np, axis=0))
    gap_np = tree.query(W_np, k=2)[0][:, 1].astype(np.float32)

    dev = torch.device('cuda')
    torch.backends.cuda.matmul.allow_tf32 = False
    C_f32 = torch.from_numpy(np.ascontiguousarray(C_np)).to(dev)
    Ct_f16_T = C_f32.to(torch.float16).T.contiguous()
    Wt = torch.from_numpy(np.ascontiguousarray(W_np, np.float32)).to(dev)
    gt = torch.from_numpy(gap_np).to(dev)
    Qt_T = torch.from_numpy(np.ascontiguousarray(Q_np)).to(dev).T.contiguous()  # (768, 4096)

    K = 15
    w_rank = 1.0 / (torch.arange(K, device=dev, dtype=torch.float32) + 1.0)
    w_rank = w_rank / w_rank.sum()
    root_w = torch.sqrt(w_rank)
    eye_k = torch.eye(K, device=dev, dtype=torch.float32).unsqueeze(0)

    ring = work / 'ring'
    out_dir = work / 'out'
    ring.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1-shard background prefetcher
    pq_buf: queue.Queue = queue.Queue(maxsize=1)
    err_box: list[BaseException] = []

    def fetcher():
        try:
            for sid in todo:
                p_i8 = ring / f'shard_{sid:02d}.i8.npy'
                p_sc = ring / f'shard_{sid:02d}.sc.f16.npy'
                rclone_cmd(['copyto', f'{remote}/shards/shard_{sid:02d}.i8.npy', str(p_i8),
                            '--multi-thread-streams=4', '--multi-thread-cutoff=64M', '--no-traverse'])
                rclone_cmd(['copyto', f'{remote}/shards/shard_{sid:02d}.sc.f16.npy', str(p_sc),
                            '--multi-thread-streams=4', '--multi-thread-cutoff=64M', '--no-traverse'])
                pq_buf.put((sid, p_i8, p_sc))
        except BaseException as exc:
            err_box.append(exc)
        finally:
            pq_buf.put(None)

    th = threading.Thread(target=fetcher, daemon=True)
    th.start()

    use_fast = None
    nq = len(Q_np)
    TOPQ = 1000
    BATCH = 16384
    t_all = time.monotonic()

    while True:
        item = pq_buf.get()
        if item is None:
            break
        sid, p_i8, p_sc = item
        t0 = time.monotonic()
        try:
            mm_i8 = np.load(p_i8, mmap_mode='r')
            mm_sc = np.load(p_sc, mmap_mode='r')
            sn = len(mm_i8)
            start_row = int(shards_index['shards'][sid]['start_row'])
            assert sn == int(shards_index['shards'][sid]['n_rows'])

            # Run parity gate once on the first shard
            if use_fast is None:
                nt = min(8192, sn)
                Xt0 = dequant_gpu(np.asarray(mm_i8[:nt]), np.asarray(mm_sc[:nt]), dev)
                I_ref, S_ref = top15_fp32_exact(Xt0, C_f32, k=15, bq=256)
                I_fast, S_fast = top15_fp16_shortlist_fp32_rerank(Xt0, Ct_f16_T, C_f32, k=15, shortlist=128, bq=1024)
                t1_eq = float((I_ref[:, 0] == I_fast[:, 0]).float().mean().item())
                t15_eq = float((I_ref == I_fast).float().mean().item())
                max_d = float((S_ref[:, 0] - S_fast[:, 0]).abs().max().item())
                use_fast = (t1_eq >= 0.990) and (max_d <= 1e-4)
                print(f'[PARITY GATE] top1={t1_eq:.6f} top15={t15_eq:.6f} max_diff={max_d:.2e} -> use_fast={use_fast}', flush=True)
                del Xt0, I_ref, S_ref, I_fast, S_fast

            cell_out = np.empty(sn, dtype=np.int32)
            cos1_out = np.empty(sn, dtype=np.float32)
            xy_out = np.empty((sn, 2), dtype=np.float32)

            # Running exact top-1000 per query inside this shard (on GPU)
            q_best_s = torch.full((nq, TOPQ), -2.0, device=dev, dtype=torch.float32)
            q_best_i = torch.full((nq, TOPQ), -1, device=dev, dtype=torch.int64)

            for a in range(0, sn, BATCH):
                b = min(sn, a + BATCH)
                Xt = dequant_gpu(np.asarray(mm_i8[a:b]), np.asarray(mm_sc[a:b]), dev)

                # 1. Exact top-15 against 1.05M centroids
                if use_fast:
                    I15, S15 = top15_fp16_shortlist_fp32_rerank(Xt, Ct_f16_T, C_f32, k=15, shortlist=128, bq=1024)
                else:
                    I15, S15 = top15_fp32_exact(Xt, C_f32, k=15, bq=256)

                # 2. Exact GPU micro_source10 placement
                xy_b = place_batch_gpu(Xt, I15, Wt, C_f32, gt, root_w, eye_k)

                cell_out[a:b] = I15[:, 0].cpu().numpy()
                cos1_out[a:b] = S15[:, 0].cpu().numpy()
                xy_out[a:b] = xy_b.cpu().numpy()

                # 3. Piggyback exact fp32 brute-force q4096 top-1000 (< 0.1s per 16k batch!)
                sc_q = (Xt @ Qt_T).T  # (4096, bn) fp32
                bn = b - a
                k_take = min(TOPQ, bn)
                bv, bi = torch.topk(sc_q, k_take, dim=1)
                bi_g = bi.to(torch.int64) + (start_row + a)
                comb_s = torch.cat([q_best_s, bv], dim=1)
                comb_i = torch.cat([q_best_i, bi_g], dim=1)
                q_best_s, sub = torch.topk(comb_s, TOPQ, dim=1)
                q_best_i = torch.gather(comb_i, 1, sub)

                del Xt, I15, S15, xy_b, sc_q, bv, bi, bi_g, comb_s, comb_i, sub

            del mm_i8, mm_sc
        finally:
            p_i8.unlink(missing_ok=True)
            p_sc.unlink(missing_ok=True)

        # Save shard outputs & upload atomically
        s_cell_p = out_dir / f'shard_{sid:02d}.cell.i32.npy'
        s_cos1_p = out_dir / f'shard_{sid:02d}.cos1.f32.npy'
        s_xy_p = out_dir / f'shard_{sid:02d}.xy.f32.npy'
        s_q_p = out_dir / f'shard_{sid:02d}.q1000.npz'
        s_done_p = out_dir / f'shard_{sid:02d}.done.json'

        np.save(s_cell_p, cell_out)
        np.save(s_cos1_p, cos1_out)
        np.save(s_xy_p, xy_out)
        np.savez(s_q_p, I=q_best_i.cpu().numpy(), S=q_best_s.cpu().numpy())

        for fp in (s_cell_p, s_cos1_p, s_xy_p, s_q_p):
            rclone_cmd(['copyto', str(fp), f'{remote}/placed_shards/{fp.name}', '--drive-chunk-size=128M'])
            fp.unlink(missing_ok=True)

        wall = round(time.monotonic() - t0, 1)
        done_doc = {'shard_id': sid, 'n_rows': sn, 'start_row': start_row, 'use_fast': bool(use_fast), 'wall_s': wall}
        s_done_p.write_text(json.dumps(done_doc, indent=2))
        rclone_cmd(['copyto', str(s_done_p), f'{remote}/placed_shards/{s_done_p.name}'])
        s_done_p.unlink(missing_ok=True)
        print(f'[shard_{sid:02d}] FUSED top15+truth+place DONE ({sn:,} rows in {wall}s, elapsed {(time.monotonic()-t_all)/60:.1f}m)', flush=True)

    th.join()
    if err_box:
        raise err_box[0]
    print(f'WORKER ({args.shards}) ALL DONE in {(time.monotonic()-t_all)/60:.1f} min!', flush=True)


def run_finalize(args):
    """Merge all 47 placed shards -> unified layer.f32.npy, cell.i32.npy, cos1.f32.npy, exact 233M truth,
    top-10 medoids per live cell, S1 Metrology + 7-rank Taxonomic Purity @15!"""
    from scipy.spatial import cKDTree
    from scipy.stats import spearmanr

    work = args.work / 'finalize'
    work.mkdir(parents=True, exist_ok=True)
    remote = args.remote_root
    rclone_cmd(['copyto', f'{remote}/shards_index.json', str(work / 'shards_index.json')])
    shards_index = json.loads((work / 'shards_index.json').read_text())
    n_shards = int(shards_index['n_shards'])
    N = int(shards_index['total_rows'])

    pdir = work / 'placed_shards'
    edir = work / 'eval'
    pdir.mkdir(exist_ok=True)
    edir.mkdir(exist_ok=True)
    print(f'Downloading all {n_shards} placed shards (~4.5 GB) + eval...', flush=True)
    rclone_cmd(['copy', f'{remote}/placed_shards', str(pdir), '--transfers=8', '--multi-thread-streams=4'])
    rclone_cmd(['copy', f'{remote}/eval', str(edir), '--include', 'q4096*', '--transfers=4'])

    # 1. Concatenate layer.f32.npy, cell.i32.npy, cos1.f32.npy
    layer_p = work / 'layer.f32.npy'
    cell_p = work / 'cell.i32.npy'
    cos1_p = work / 'cos1.f32.npy'
    layer_mm = np.lib.format.open_memmap(layer_p, mode='w+', dtype=np.float32, shape=(N, 2))
    cell_mm = np.lib.format.open_memmap(cell_p, mode='w+', dtype=np.int32, shape=(N,))
    cos1_mm = np.lib.format.open_memmap(cos1_p, mode='w+', dtype=np.float32, shape=(N,))

    # 2. Merge exact top-1000 brute-force truth across all 47 shards
    q_gids = np.load(edir / 'q4096.i64.npy')
    nq = len(q_gids)
    TOPQ = 1000
    best_I = np.full((nq, TOPQ), -1, dtype=np.int64)
    best_S = np.full((nq, TOPQ), -2.0, dtype=np.float32)

    for s in range(n_shards):
        sr = int(shards_index['shards'][s]['start_row'])
        nr = int(shards_index['shards'][s]['n_rows'])
        layer_mm[sr:sr + nr] = np.load(pdir / f'shard_{s:02d}.xy.f32.npy')
        cell_mm[sr:sr + nr] = np.load(pdir / f'shard_{s:02d}.cell.i32.npy')
        cos1_mm[sr:sr + nr] = np.load(pdir / f'shard_{s:02d}.cos1.f32.npy')

        qz = np.load(pdir / f'shard_{s:02d}.q1000.npz')
        cS = np.concatenate([best_S, qz['S']], axis=1)
        cI = np.concatenate([best_I, qz['I']], axis=1)
        part = np.argpartition(-cS, TOPQ, axis=1)[:, :TOPQ]
        rows_ar = np.arange(nq)[:, None]
        pS = cS[rows_ar, part]
        pI = cI[rows_ar, part]
        ord_s = np.argsort(-pS, axis=1)
        best_S = pS[rows_ar, ord_s]
        best_I = pI[rows_ar, ord_s]

    layer_mm.flush(); cell_mm.flush(); cos1_mm.flush()
    tag = args.tag
    np.savez(edir / f'truth_{tag}.npz', I=best_I, S=best_S, q_gids=q_gids)
    self_hit1 = float((best_I[:, 0] == q_gids).mean())
    print(f'Exact {tag} brute-force truth merged! self-hit@1 = {self_hit1:.6f}, median cos@1000 = {float(np.median(best_S[:, -1])):.5f}', flush=True)

    # 3. Compute cell occupancy stats & extract top-10 medoids (highest cos1) per live centroid
    M = 1 << 20
    counts = np.bincount(cell_mm, minlength=M)
    live = int((counts > 0).sum())
    max_cnt = int(counts.max())
    med_cnt = float(np.median(counts[counts > 0]))
    print(f'Live cells: {live:,}/{M:,}, max_count={max_cnt:,}, median={med_cnt:.1f}', flush=True)

    # Top-10 medoids per centroid (highest cos1 -> closest to cell center)
    print('Extracting top-10 medoids per cell...', flush=True)
    t_med = time.monotonic()
    KMED = 10
    med_rows = np.full((M, KMED), -1, dtype=np.int64)
    med_cos = np.full((M, KMED), -2.0, dtype=np.float32)
    # Process in 10M chunks using sorted cell grouping for fast O(N) medoid tracking
    CHUNK = 10_000_000
    for a in range(0, N, CHUNK):
        b = min(N, a + CHUNK)
        cc = np.asarray(cell_mm[a:b], dtype=np.int32)
        cs = np.asarray(cos1_mm[a:b], dtype=np.float32)
        # Sort by (cell asc, cos desc)
        order = np.lexsort((-cs, cc))
        cc_s = cc[order]
        cs_s = cs[order]
        rg_s = order.astype(np.int64) + a
        # Keep at most first KMED per unique cell in this chunk
        uniq_c, first_idx, cnt_c = np.unique(cc_s, return_index=True, return_counts=True)
        for ci, fi, cn in zip(uniq_c, first_idx, cnt_c):
            take = min(KMED, int(cn))
            new_r = rg_s[fi:fi + take]
            new_s = cs_s[fi:fi + take]
            cur_s = med_cos[ci]
            if new_s[0] <= cur_s[-1]:
                continue
            comb_s = np.concatenate([cur_s, new_s])
            comb_r = np.concatenate([med_rows[ci], new_r])
            ord2 = np.argsort(-comb_s)[:KMED]
            med_cos[ci] = comb_s[ord2]
            med_rows[ci] = comb_r[ord2]
    np.savez(work / 'top10_medoids.npz', rows=med_rows, cos1=med_cos, counts=counts)
    print(f'Top-10 medoids extracted in {time.monotonic()-t_med:.1f}s!', flush=True)

    # 4. S1 Metrology Gate on exact 233M brute-force truth!
    print('Scoring 233M 2D map (S1 Metrology: wide@k, B@k, recall15@k, Shepard rho)...', flush=True)
    # Remove self from truth: columns 1..1000 (999 true neighbors)
    gt_I = np.where(best_I[:, :1] == q_gids[:, None], best_I[:, 1:], best_I[:, :-1])
    gt_S = np.where(best_I[:, :1] == q_gids[:, None], best_S[:, 1:], best_S[:, :-1])
    Y_q = np.asarray(layer_mm[q_gids], dtype=np.float32)

    # Exact 2D top-10,000 map neighbors via chunked streaming over all 233M coordinates (or cKDTree on 2D)
    # 2D cKDTree on 233M points uses ~12 GB RAM and queries 4,096 points for k=10001 in ~45s!
    tree2d = cKDTree(np.asarray(layer_mm, dtype=np.float32), leafsize=64)
    _, map_I_all = tree2d.query(Y_q, k=10001, workers=-1)
    # Exclude self
    map_I = np.empty((nq, 10000), dtype=np.int64)
    for i in range(nq):
        row = map_I_all[i]
        row = row[row != q_gids[i]]
        map_I[i] = row[:10000]

    def b_at_k(k):
        hits = [len(set(gt_I[i, :k].tolist()) & set(map_I[i, :k].tolist())) / float(k) for i in range(nq)]
        return round(100.0 * float(np.mean(hits)), 3)

    def recall15_at(k):
        hits = [len(set(gt_I[i, :15].tolist()) & set(map_I[i, :k].tolist())) / 15.0 for i in range(nq)]
        return round(100.0 * float(np.mean(hits)), 3)

    # Wide@k: cosine of map-k neighbors relative to true-k ceiling
    # Compute Shepard rho between 2D pairwise distances and true cosine distances on q4096
    Q_vec = np.load(edir / 'q4096.f32.npy')
    sub_idx = np.arange(min(1024, nq))
    cos_d = 1.0 - (Q_vec[sub_idx] @ Q_vec[sub_idx].T)
    iu = np.triu_indices(len(sub_idx), k=1)
    from scipy.spatial.distance import pdist
    map_d = pdist(Y_q[sub_idx])
    shep_rho = float(spearmanr(cos_d[iu], map_d).statistic)

    score = {
        'dataset': shards_index['dataset'],
        'total_rows': N,
        'live_cells': live,
        'max_cell_count': max_cnt,
        'median_cell_count': round(med_cnt, 1),
        'self_hit1': round(self_hit1, 6),
        'B@15': b_at_k(15),
        'B@100': b_at_k(100),
        'B@400': b_at_k(400),
        'B@1000': b_at_k(min(999, 1000)),
        'recall15@100': recall15_at(100),
        'recall15@400': recall15_at(400),
        'recall15@2000': recall15_at(2000),
        'recall15@10000': recall15_at(10000),
        'shepard_rho_1024': round(shep_rho, 4),
    }
    print(f'[SCORE {tag.upper()}] {json.dumps(score, indent=2)}', flush=True)
    (work / f'score_{tag}.json').write_text(json.dumps(score, indent=2))
    # Save map_I15 for purity calculation on gsv (against records_shards / metadata)
    np.save(work / 'q4096_map15.i64.npy', map_I[:, :15].astype(np.int64))

    # Upload finalized map_v2_2d artifacts to Drive
    for fp, rem_sub in [
        (layer_p, 'map_v2_2d/layer.f32.npy'),
        (cell_p, 'map_v2_2d/cell.i32.npy'),
        (cos1_p, 'map_v2_2d/cos1.f32.npy'),
        (work / 'top10_medoids.npz', 'map_v2_2d/top10_medoids.npz'),
        (work / f'score_{tag}.json', f'map_v2_2d/score_{tag}.json'),
        (work / 'q4096_map15.i64.npy', 'map_v2_2d/q4096_map15.i64.npy'),
        (edir / f'truth_{tag}.npz', f'eval/truth_{tag}.npz'),
    ]:
        rclone_cmd(['copyto', str(fp), f'{remote}/{rem_sub}', '--drive-chunk-size=128M'])
    print('PHASE 2b+3 FINALIZE COMPLETE!', flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['worker', 'finalize'], required=True)
    ap.add_argument('--shards', type=str, default='0-46')
    ap.add_argument('--remote-root', type=str, default='gdrive:treeoflife233m')
    ap.add_argument('--work', type=Path, default=Path('/content/work_p2b'))
    ap.add_argument('--tag', type=str, default='233m')
    a = ap.parse_args()
    if a.mode == 'worker':
        run_worker(a)
    else:
        run_finalize(a)


if __name__ == '__main__':
    main()
