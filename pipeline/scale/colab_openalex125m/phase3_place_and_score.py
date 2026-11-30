"""Phase 3 (Colab A100/L4): DREAMS-openTSNE 2D + chain + streaming GPU place_all + S1 Metrology Gate.

Produces a complete canonical basemap.recipe 2D map directory (`map_v2_2d/`) ready for
hexmap `mode = "existing"`, plus an apples-to-apples 4,096-query S1 metrology benchmark
comparing our 125.13M 2D map directly against maximerivest's shipped supplied_atlas.f32.npy.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np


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


def _pca_top(V: np.ndarray, dim: int) -> np.ndarray:
    X = np.asarray(V, dtype=np.float64)
    Xc = X - X.mean(axis=0, keepdims=True)
    U, S, _ = np.linalg.svd(Xc, full_matrices=False)
    P = U[:, :dim] * S[:dim]
    for ax in range(dim):
        imax = int(np.argmax(np.abs(P[:, ax])))
        if P[imax, ax] < 0:
            P[:, ax] *= -1.0
    rms = float(np.sqrt(np.mean(P * P)))
    if rms > 1e-12:
        P /= rms
    return P


def run_dreams_opentsne_2d(c15_path: Path, out_npy: Path, perplexity: float = 30.0, lam: float = 0.03, seed: int = 0, threads: int = 8) -> dict:
    """Exact DREAMS-openTSNE 2D implementation from recipe-v2 Stage S2 (s2_umap06_worker.py)."""
    import openTSNE

    V = np.load(c15_path).astype(np.float32)
    V /= np.maximum(np.linalg.norm(V, axis=1, keepdims=True), 1e-12)
    P = _pca_top(V, 2)
    t0 = time.monotonic()

    aff = openTSNE.affinity.PerplexityBasedNN(
        V, perplexity=float(perplexity), metric='cosine', n_jobs=int(threads), random_state=int(seed),
    )
    init_y = (P / max(float(np.std(P[:, 0])), 1e-12)) * 1e-4
    emb = openTSNE.TSNEEmbedding(
        init_y, aff, negative_gradient_method='fft', n_jobs=int(threads), random_state=int(seed),
    )
    P_norm = float(np.linalg.norm(P))

    def _apply_pca_reg(Y_cur: np.ndarray, step_weight: float) -> np.ndarray:
        if lam <= 0.0:
            return Y_cur
        alpha = float(np.linalg.norm(Y_cur)) / max(P_norm, 1e-12)
        return Y_cur - step_weight * lam * (Y_cur - alpha * P)

    emb = emb.optimize(n_iter=250, exaggeration=12, momentum=0.5)
    for _ in range(20):
        emb = emb.optimize(n_iter=25, exaggeration=1, momentum=0.8)
        if lam > 0.0:
            Y_reg = _apply_pca_reg(np.asarray(emb, dtype=np.float64), step_weight=0.5)
            emb = openTSNE.TSNEEmbedding(
                Y_reg, aff, negative_gradient_method='fft', n_jobs=int(threads), random_state=int(seed),
            )

    Y = np.asarray(emb, dtype=np.float64)
    Y -= Y.mean(axis=0, keepdims=True)
    wall_s = round(time.monotonic() - t0, 2)
    np.save(out_npy, Y)
    meta = {
        'method': 'dreams_opentsne_2d',
        'opentsne_version': getattr(openTSNE, '__version__', 'unknown'),
        'dim': 2,
        'n': int(len(V)),
        'perplexity': float(perplexity),
        'lam': float(lam),
        'seed': int(seed),
        'wall_s': wall_s,
    }
    out_npy.with_suffix('.json').write_text(json.dumps(meta, indent=2) + '\n')
    print(f'[DREAMS-2D] {json.dumps(meta)}', flush=True)
    return meta


def place_streamed_gpu(
    manifest: dict,
    top15_mm: np.ndarray,
    W: np.ndarray,
    D: np.ndarray,
    mu: np.ndarray | None,
    remote: str,
    scratch: Path,
    out_layer_p: Path,
    rfrac: float = 0.45,
    ridge_fraction: float = 0.10,
    batch_rows: int = 16384,
) -> float:
    """Exact GPU micro_source10 streaming over the 25 shards (parity < 4e-6 vs CPU place_all)."""
    import torch
    from scipy.spatial import cKDTree

    t0 = time.monotonic()
    N = int(manifest['total_rows'])
    n_shards = int(manifest['n_shards'])
    K = int(top15_mm.shape[1])
    dim = int(W.shape[1])

    W64 = np.asarray(W, dtype=np.float64)
    D32 = np.ascontiguousarray(D, dtype=np.float32)
    tree = cKDTree(np.unique(W64, axis=0))
    gap_all = tree.query(W64, k=2)[0][:, 1].astype(np.float32)

    dev = torch.device('cuda')
    torch.backends.cuda.matmul.allow_tf32 = False
    Wt = torch.from_numpy(np.ascontiguousarray(W64, dtype=np.float32)).to(dev)
    Dt = torch.from_numpy(D32).to(dev)
    gt = torch.from_numpy(gap_all).to(dev)
    mu_t = torch.from_numpy(np.ascontiguousarray(mu, np.float32)).to(dev) if mu is not None else None

    w_rank = 1.0 / (torch.arange(K, device=dev, dtype=torch.float32) + 1.0)
    w_rank = w_rank / w_rank.sum()
    root = torch.sqrt(w_rank)
    eye_k = torch.eye(K, device=dev, dtype=torch.float32).unsqueeze(0)

    layer_mm = np.lib.format.open_memmap(str(out_layer_p), mode='w+', dtype=np.float32, shape=(N, dim))

    ring = scratch / 'place_ring'
    ring.mkdir(parents=True, exist_ok=True)
    pq: queue.Queue = queue.Queue(maxsize=1)
    stop_ev = threading.Event()
    err_box: list[BaseException] = []

    def fetcher():
        try:
            for sid in range(n_shards):
                if stop_ev.is_set():
                    break
                lp = ring / f'vec_{sid:02d}.f16.npy'
                rclone_cmd([
                    'copyto', f'{remote}/shards/vec_{sid:02d}.f16.npy', str(lp),
                    '--multi-thread-streams=4', '--multi-thread-cutoff=64M',
                    '--drive-chunk-size=256M', '--no-traverse', '--retries=5',
                ])
                pq.put((sid, lp))
        except BaseException as exc:
            err_box.append(exc)
        finally:
            pq.put(None)

    th = threading.Thread(target=fetcher, daemon=True)
    th.start()

    try:
        while True:
            item = pq.get()
            if item is None:
                break
            sid, lp = item
            sm = manifest['shards'][sid]
            a_glob, b_glob = int(sm['start_row']), int(sm['end_row'])
            n_s = b_glob - a_glob
            v_mm = np.load(lp, mmap_mode='r')
            I_s = np.asarray(top15_mm[a_glob:b_glob], dtype=np.int32)
            out_s = np.empty((n_s, dim), dtype=np.float32)

            for a in range(0, n_s, batch_rows):
                b = min(n_s, a + batch_rows)
                loc = torch.from_numpy(np.ascontiguousarray(I_s[a:b], dtype=np.int64)).to(dev)
                v = torch.from_numpy(np.ascontiguousarray(v_mm[a:b])).to(dev, dtype=torch.float32)
                if mu_t is not None:
                    v = torch.nn.functional.normalize(v - mu_t, dim=1)
                A = Dt[loc]
                a0 = A[:, 0:1, :]
                da = A - a0
                dq = (v - a0[:, 0, :]).unsqueeze(2)

                hess = torch.bmm(da, da.transpose(1, 2))
                cross_q = torch.bmm(da, dq).squeeze(2)
                diff_q = A - v.unsqueeze(1)
                tr_gram_mean = (diff_q * diff_q).sum(dim=(1, 2)) / float(K)
                del A, a0, da, dq, diff_q, v

                system = hess * (root[None, :, None] * root[None, None, :])
                tr_sys = system.diagonal(dim1=1, dim2=2).sum(dim=1).clamp(min=0.0)
                jitter = 1e-6 * tr_gram_mean.clamp(min=1e-12)
                ridge = torch.maximum(ridge_fraction * tr_sys / max(K - 1, 1), jitter)
                system = system + ridge[:, None, None] * eye_k

                target = Wt[loc]
                c0 = target[:, 0, :]
                relative = target - c0.unsqueeze(1)
                rhs = root[None, :, None] * relative
                coeff = torch.linalg.solve(system, rhs)
                direction = (coeff * (root[None, :] * cross_q).unsqueeze(2)).sum(dim=1)
                scale2 = (w_rank[None, :] * (relative * relative).sum(dim=2)).sum(dim=1).clamp(min=1e-24)
                offset = direction / torch.sqrt(scale2 + (direction * direction).sum(dim=1)).unsqueeze(1)
                radius = rfrac * gt[loc[:, 0]]
                pos = c0 + radius.unsqueeze(1) * offset
                out_s[a:b] = pos.cpu().numpy()
                del loc, hess, cross_q, tr_gram_mean, system, tr_sys, jitter, ridge, target, c0, relative, rhs, coeff, direction, scale2, offset, radius, pos

            layer_mm[a_glob:b_glob] = out_s
            del v_mm, I_s, out_s
            try:
                lp.unlink()
            except OSError:
                pass
            if (sid + 1) % 5 == 0 or (sid + 1) == n_shards:
                print(f'[place_gpu] shard {sid + 1}/{n_shards} ({time.monotonic() - t0:.1f}s)', flush=True)
    finally:
        stop_ev.set()
        while th.is_alive():
            try:
                it = pq.get_nowait()
                if it is not None:
                    try:
                        it[1].unlink()
                    except OSError:
                        pass
            except queue.Empty:
                th.join(timeout=0.1)
    if err_box:
        raise err_box[0]

    layer_mm.flush()
    del layer_mm, Wt, Dt, gt, w_rank, root, eye_k
    torch.cuda.empty_cache()
    wall = round(time.monotonic() - t0, 1)
    print(f'[place_gpu] Finished 125.13M rows in {wall:.1f}s', flush=True)
    return wall


def score_2d_map_gpu(coords: np.ndarray, q_pos: np.ndarray, q_vecs_f16: np.ndarray, truth_ids: np.ndarray, label: str) -> dict:
    """S1 metrology suite on GPU against exact brute-force truth_4096_top1000 (self excluded)."""
    import torch
    from scipy.stats import spearmanr

    t0 = time.monotonic()
    n = len(coords)
    nq = len(q_pos)
    dev = torch.device('cuda')

    # Check finite coords
    finite_ok = bool(np.isfinite(coords).all())

    R = torch.from_numpy(np.ascontiguousarray(coords, np.float32)).to(dev)
    qp_t = torch.from_numpy(np.asarray(q_pos, np.int64)).to(dev)
    Q = R[qp_t].clone()
    R2 = (R * R).sum(dim=1)  # (N,)

    KS = (15, 100, 400, 2000, 10000)
    K_MAX = 10000

    # Truth excluding self (if self is rank 0, drop it)
    truth_no_self = []
    for i in range(nq):
        row = truth_ids[i]
        row = row[row != q_pos[i]]
        truth_no_self.append(row[:999])
    truth_no_self = np.stack(truth_no_self, axis=0)  # (nq, 999)

    wide_t1000 = np.zeros((nq, len(KS)), dtype=np.float32)  # recall of top-15 in map@k AND precision@k in top-1000
    rec15 = np.zeros((nq, len(KS)), dtype=np.float32)
    b_k = {k: np.zeros(nq, dtype=np.float32) for k in (15, 100, 400, 999)}

    CH = 1 << 21  # 2,097,152 rows/chunk
    QB = 128
    for q0 in range(0, nq, QB):
        q1 = min(nq, q0 + QB)
        qb = Q[q0:q1]
        q2 = (qb * qb).sum(dim=1, keepdim=True)
        best_d = torch.full((q1 - q0, K_MAX), float('inf'), device=dev, dtype=torch.float32)
        best_i = torch.full((q1 - q0, K_MAX), -1, device=dev, dtype=torch.int64)
        for a in range(0, n, CH):
            b = min(n, a + CH)
            rb = R[a:b]
            d2 = q2 + R2[a:b].unsqueeze(0) - 2.0 * (qb @ rb.T)
            me = qp_t[q0:q1] - a
            ok = (me >= 0) & (me < (b - a))
            if ok.any():
                d2[torch.nonzero(ok)[:, 0], me[ok]] = float('inf')
            vd, id_loc = torch.topk(d2, K_MAX, dim=1, largest=False)
            id_glob = id_loc.to(torch.int64) + a
            cd = torch.cat([best_d, vd], dim=1)
            ci = torch.cat([best_i, id_glob], dim=1)
            best_d, pick = torch.topk(cd, K_MAX, dim=1, largest=False)
            best_i = torch.gather(ci, 1, pick)
            del d2, vd, id_loc, id_glob, cd, ci, pick

        # Sort ascending by distance
        ord_d = torch.argsort(best_d, dim=1)
        nbrs = torch.gather(best_i, 1, ord_d).cpu().numpy()
        del best_d, best_i, ord_d

        for j in range(q1 - q0):
            qi = q0 + j
            t15 = set(truth_no_self[qi, :15].tolist())
            t100 = set(truth_no_self[qi, :100].tolist())
            t400 = set(truth_no_self[qi, :400].tolist())
            t999 = set(truth_no_self[qi, :999].tolist())
            nb = nbrs[j]

            for ki, k in enumerate(KS):
                nb_k = set(nb[:k].tolist())
                rec15[qi, ki] = len(nb_k & t15) / 15.0
                wide_t1000[qi, ki] = len(nb_k & t999) / float(min(k, 999))
            b_k[15][qi] = len(set(nb[:15].tolist()) & t15) / 15.0
            b_k[100][qi] = len(set(nb[:100].tolist()) & t100) / 100.0
            b_k[400][qi] = len(set(nb[:400].tolist()) & t400) / 400.0
            b_k[999][qi] = len(set(nb[:999].tolist()) & t999) / 999.0

    # Global Shepard Spearman rho on q4096 pairwise distances (4096x4096 upper triangle)
    Qv = q_vecs_f16.astype(np.float32)
    Qv /= np.maximum(np.linalg.norm(Qv, axis=1, keepdims=True), 1e-12)
    rng = np.random.default_rng(0)
    p_a = rng.integers(0, nq, size=200_000)
    p_b = rng.integers(0, nq, size=200_000)
    m = p_a != p_b
    p_a, p_b = p_a[m], p_b[m]
    hd = 1.0 - (Qv[p_a] * Qv[p_b]).sum(axis=1)
    q_xy = coords[q_pos]
    ld = np.linalg.norm(q_xy[p_a] - q_xy[p_b], axis=1)
    rho = float(spearmanr(hd, ld).statistic)

    # Depth-13 quadtree clumping metric (over64%) on normalized [0,1]^2 coords
    c_min = coords.min(axis=0)
    c_span = np.maximum(coords.max(axis=0) - c_min, 1e-9)
    ix = np.clip(((coords[:, 0] - c_min[0]) / c_span[0] * 8192).astype(np.int64), 0, 8191)
    iy = np.clip(((coords[:, 1] - c_min[1]) / c_span[1] * 8192).astype(np.int64), 0, 8191)
    cell_id = (ix << 13) | iy
    _, cnts = np.unique(cell_id, return_counts=True)
    over64_pct = float(cnts[cnts > 64].sum() / n * 100.0)

    del R, Q, R2
    torch.cuda.empty_cache()

    res = {
        'label': label,
        'n_rows': n,
        'n_queries': nq,
        'finite': finite_ok,
        'recall15_at': {str(k): round(float(rec15[:, i].mean() * 100.0), 2) for i, k in enumerate(KS)},
        'overlap_top1000_at': {str(k): round(float(wide_t1000[:, i].mean() * 100.0), 2) for i, k in enumerate(KS)},
        'B15': round(float(b_k[15].mean() * 100.0), 2),
        'B100': round(float(b_k[100].mean() * 100.0), 2),
        'B400': round(float(b_k[400].mean() * 100.0), 2),
        'B999': round(float(b_k[999].mean() * 100.0), 2),
        'shepard_rho': round(rho, 4),
        'depth13_over64_pct': round(over64_pct, 2),
        'wall_s': round(time.monotonic() - t0, 1),
    }
    print(f'[SCORE {label}] {json.dumps(res)}', flush=True)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--remote', default='gdrive:openalex125m')
    ap.add_argument('--work', default='/content/work_p3')
    ap.add_argument('--basemap-repo', default='/content/src/latent-basemap')
    ap.add_argument('--rfrac', type=float, default=0.45)
    ap.add_argument('--threads', type=int, default=8)
    args = ap.parse_args()

    remote = args.remote.rstrip('/')
    work = Path(args.work)
    raw_dir = work / 'raw_map'
    map_dir = work / 'map_v2_2d'
    eval_dir = work / 'eval'
    cohort_dir = work / 'cohort'
    for d in (raw_dir, map_dir, eval_dir, cohort_dir):
        d.mkdir(parents=True, exist_ok=True)

    rclone_cmd(['copyto', f'{remote}/meta/manifest.json', str(work / 'manifest.json')])
    manifest = json.loads((work / 'manifest.json').read_text())

    print('Fetching levels, parents, top15, cos1, eval truth, and supplied_atlas from Drive...', flush=True)
    rclone_cmd(['copy', f'{remote}/map/levels', str(raw_dir / 'levels'), '--transfers=4', '--drive-chunk-size=128M'])
    for fn in ('parents.npz', 'top15.i32.npy', 'cos1.f32.npy'):
        rclone_cmd(['copyto', f'{remote}/map/{fn}', str(raw_dir / fn), '--drive-chunk-size=128M'])
    has_center = bool(subprocess.run(['rclone', 'lsf', f'{remote}/map/center.npy'], capture_output=True, text=True).stdout.strip())
    mu = None
    if has_center:
        rclone_cmd(['copyto', f'{remote}/map/center.npy', str(raw_dir / 'center.npy')])
        rclone_cmd(['copyto', f'{remote}/map/center.json', str(raw_dir / 'center.json')])
        mu = np.load(raw_dir / 'center.npy').astype(np.float32)

    rclone_cmd(['copy', f'{remote}/eval', str(eval_dir), '--transfers=4', '--drive-chunk-size=128M'])
    rclone_cmd(['copyto', f'{remote}/cohort/supplied_atlas.f32.npy', str(cohort_dir / 'supplied_atlas.f32.npy'), '--drive-chunk-size=128M'])

    # Step 3a: DREAMS-openTSNE 2D on 2^15 centroids
    top_dreams_p = map_dir / 'top-2d-dreams.npy'
    dreams_meta = run_dreams_opentsne_2d(raw_dir / 'levels/15/centroids.npy', top_dreams_p, threads=args.threads)

    # Step 3b: Canonical basemap.recipe init + top + chain
    env = dict(os.environ)
    env['PYTHONPATH'] = args.basemap_repo + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    env['OMP_NUM_THREADS'] = str(args.threads)

    def run_rec(*rargs):
        cmd = [sys.executable, '-m', 'basemap.recipe', *map(str, rargs)]
        print('[recipe]', ' '.join(cmd[2:]), flush=True)
        subprocess.run(cmd, check=True, env=env)

    run_rec(
        'init', '--map', map_dir, '--from', raw_dir, '--levels', '15,18,20', '--dim', '2',
        '--top15', raw_dir / 'top15.i32.npy', '--cos1', raw_dir / 'cos1.f32.npy',
        '--parents', raw_dir / 'parents.npz', '--parent-keys', 'par18_15,par20_18',
    )
    if has_center:
        shutil.copy2(raw_dir / 'center.npy', map_dir / 'center.npy')
        shutil.copy2(raw_dir / 'center.json', map_dir / 'center.json')

    run_rec('top', '--map', map_dir, '--positions', top_dreams_p)
    run_rec('chain', '--map', map_dir, '--device', 'cpu')

    # Verify max cell count < 65,535 (uint16 REC cap!)
    top15_mm = np.load(map_dir / 'top15.i32.npy', mmap_mode='r')
    counts = np.zeros(1048576, dtype=np.int64)
    for a in range(0, len(top15_mm), 1 << 24):
        counts += np.bincount(np.asarray(top15_mm[a:a + (1 << 24), 0]), minlength=1048576)
    max_cell_count = int(counts.max())
    live_cells = int((counts > 0).sum())
    print(f'[CELL STATS] live_cells={live_cells:,d}/1,048,576, max_cell_count={max_cell_count:,d}, median={np.median(counts[counts>0]):.1f}', flush=True)
    assert max_cell_count < 65535, f'max_cell_count {max_cell_count} exceeds uint16 limit 65535!'

    # Stream 25 vector shards through exact GPU micro_source10 placement
    W20 = np.load(map_dir / 'world.npz')['W']
    C20 = np.load(raw_dir / 'levels/20/centroids.npy')
    place_s = place_streamed_gpu(
        manifest, top15_mm, W20, C20, mu, remote, work, map_dir / 'layer.f32.npy', rfrac=args.rfrac,
    )

    # Step 3c: Full S1 Metrology Gate vs supplied_atlas.f32.npy on the exact same 4,096 queries!
    q_pos = np.load(eval_dir / 'q4096.i64.npy')
    q_vecs = np.load(eval_dir / 'q4096.f16.npy')
    truth = np.load(eval_dir / 'truth_4096_top1000.i64.npy')

    layer = np.load(map_dir / 'layer.f32.npy')
    score_ours = score_2d_map_gpu(layer, q_pos, q_vecs, truth, label='basemap_dreams2d_125m')
    del layer

    atlas = np.load(cohort_dir / 'supplied_atlas.f32.npy')
    score_atlas = score_2d_map_gpu(atlas, q_pos, q_vecs, truth, label='supplied_atlas_125m')
    del atlas

    report = {
        'dreams_meta': dreams_meta,
        'place_gpu_s': place_s,
        'cell_stats': {
            'live_cells': live_cells,
            'max_cell_count': max_cell_count,
            'median_cell_count': float(np.median(counts[counts > 0])),
        },
        'basemap_dreams2d_125m': score_ours,
        'supplied_atlas_125m': score_atlas,
    }
    (map_dir / 'score_125m.json').write_text(json.dumps(report, indent=2) + '\n')

    # Upload finished Phase 3 map files to Drive
    print('Uploading Phase 3 outputs (recipe.json, top, world.npz, layer.f32.npy, score_125m.json) to Drive...', flush=True)
    flags = ['--transfers=2', '--drive-chunk-size=128M', '--retries=5']
    for fn in ('recipe.json', 'top.npy', 'top-2d-dreams.npy', 'top-2d-dreams.json', 'world.npz', 'layer.f32.npy', 'score_125m.json'):
        p = map_dir / fn
        if p.exists():
            rclone_cmd(['copyto', str(p), f'{remote}/map/{fn}', *flags])
    if (map_dir / 'parents.npz').exists():
        rclone_cmd(['copyto', str(map_dir / 'parents.npz'), f'{remote}/map/parents_recipe.npz', *flags])
    print('Phase 3 complete!', flush=True)


if __name__ == '__main__':
    main()
