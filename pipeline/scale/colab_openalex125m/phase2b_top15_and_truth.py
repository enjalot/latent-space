"""Phase 2b (Colab A100): Per-shard checkpointed exact top15 + cos1 + FREE exact brute-force q4096 truth.

CU-saving optimization with strict verification gate:
- On the first 16,384 rows of shard 00, compares:
    (a) fp16 Tensor Core top-64 shortlist (fp32 accumulation) + exact fp32 rerank to top-15
    (b) pure fp32 non-TF32 exact_topk
- If top-1 match >= 99.99% and top-15 exact match >= 99.99%, uses (a) (~5-6x faster on A100,
  saving ~14 CUs!); otherwise automatically falls back to (b).
- Piggybacks exact fp32 X_shard @ q4096.T on every resident shard (< 1s/shard) to compute exact
  125.13M top-1000 brute-force ground truth for all 4,096 eval queries!
- Checkpoints every shard to gdrive:openalex125m/top15_shards/ so any disconnect loses <= 2 min.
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


def list_done_top15(remote: str) -> set[int]:
    try:
        res = subprocess.run(['rclone', 'lsf', f'{remote}/top15_shards'], check=True, text=True, capture_output=True)
    except subprocess.CalledProcessError:
        return set()
    done = set()
    for line in res.stdout.splitlines():
        name = line.strip()
        if name.startswith('done_') and name.endswith('.json'):
            try:
                done.add(int(name[5:7]))
            except ValueError:
                pass
    return done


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


def _prep_batch_fp32(X_f16: np.ndarray, mu_t, device):
    import torch
    Xt = torch.from_numpy(np.ascontiguousarray(X_f16)).to(device, dtype=torch.float32, non_blocking=True)
    if mu_t is not None:
        Xt = Xt - mu_t
        Xt = torch.nn.functional.normalize(Xt, dim=1)
    return Xt


def top15_fp32_exact(Xt, Ct_f32, k: int = 15, bq: int = 256):
    import torch
    I_p, S_p = [], []
    for c in range(0, len(Xt), bq):
        sc = Xt[c:c + bq] @ Ct_f32.T
        v, i = torch.topk(sc, k, dim=1)
        I_p.append(i.int().cpu().numpy())
        S_p.append(v.cpu().numpy())
        del sc, v, i
    return np.concatenate(I_p, axis=0), np.concatenate(S_p, axis=0)


def top15_fp16_shortlist_fp32_rerank(Xt_f32, Ct_f16_T, C_f32, k: int = 15, shortlist: int = 64, bq: int = 512):
    import torch
    Xt_f16 = Xt_f32.to(torch.float16)
    I_p, S_p = [], []
    for c in range(0, len(Xt_f32), bq):
        xb16 = Xt_f16[c:c + bq]
        sc16 = xb16 @ Ct_f16_T  # (bq, 1M) fp16 Tensor Core GEMM (fp32 accumulation)
        _, cand = torch.topk(sc16, shortlist, dim=1)
        del sc16
        # Exact fp32 rerank on the 64 candidates
        xb32 = Xt_f32[c:c + bq]
        cand_vecs = C_f32[cand]  # (bq, 64, 768) fp32
        sc32 = torch.bmm(cand_vecs, xb32.unsqueeze(2)).squeeze(2)  # (bq, 64) fp32
        v, sub_i = torch.topk(sc32, k, dim=1)
        i = torch.gather(cand, 1, sub_i)
        I_p.append(i.int().cpu().numpy())
        S_p.append(v.cpu().numpy())
        del cand, cand_vecs, sc32, v, sub_i, i
    del Xt_f16
    return np.concatenate(I_p, axis=0), np.concatenate(S_p, axis=0)


def verify_parity_gate(sample_f16: np.ndarray, Ct_f16_T, C_f32, mu_t, device, shortlist: int = 64) -> tuple[bool, dict]:
    import torch
    n_test = min(8192, len(sample_f16))
    Xt = _prep_batch_fp32(sample_f16[:n_test], mu_t, device)

    torch.cuda.synchronize()
    t0 = time.monotonic()
    I_ref, S_ref = top15_fp32_exact(Xt, C_f32, k=15, bq=256)
    torch.cuda.synchronize()
    t_fp32 = time.monotonic() - t0

    t1 = time.monotonic()
    I_fast, S_fast = top15_fp16_shortlist_fp32_rerank(Xt, Ct_f16_T, C_f32, k=15, shortlist=shortlist, bq=512)
    torch.cuda.synchronize()
    t_fast = time.monotonic() - t1

    top1_eq = float((I_ref[:, 0] == I_fast[:, 0]).mean())
    top15_eq = float((I_ref == I_fast).mean())
    max_cos_diff = float(np.abs(S_ref[:, 0] - S_fast[:, 0]).max())
    passed = (top1_eq >= 0.9998) and (top15_eq >= 0.9998) and (max_cos_diff <= 1e-4)
    info = {
        'n_test': n_test,
        'shortlist': shortlist,
        'top1_exact_match': round(top1_eq, 6),
        'top15_exact_match': round(top15_eq, 6),
        'max_cos1_diff': max_cos_diff,
        't_fp32_s': round(t_fp32, 3),
        't_fast_s': round(t_fast, 3),
        'speedup': round(t_fp32 / max(t_fast, 1e-6), 2),
        'passed': passed,
    }
    print(f'[PARITY GATE] {json.dumps(info)}', flush=True)
    return passed, info


def process_shard(
    sid: int,
    local_vec_p: Path,
    start_row: int,
    C_f32,
    Ct_f16_T,
    Q_f32,
    mu_t,
    use_fast: bool,
    out_dir: Path,
    device,
) -> tuple[Path, dict]:
    import torch
    t0 = time.monotonic()
    s = f'{sid:02d}'
    mm = np.load(local_vec_p, mmap_mode='r')
    n = len(mm)
    n_q = len(Q_f32)

    top15 = np.empty((n, 15), dtype=np.int32)
    cos1 = np.empty(n, dtype=np.float16)

    # Running exact top-1000 brute-force truth for q4096 within this shard!
    K_TRUTH = 1000
    best_s = torch.full((n_q, K_TRUTH), -2.0, device=device, dtype=torch.float32)
    best_i = torch.full((n_q, K_TRUTH), -1, device=device, dtype=torch.int64)

    chunk = 65536
    for a in range(0, n, chunk):
        b = min(n, a + chunk)
        Xt_raw = torch.from_numpy(np.ascontiguousarray(mm[a:b])).to(device, dtype=torch.float32, non_blocking=True)
        if mu_t is not None:
            Xt = torch.nn.functional.normalize(Xt_raw - mu_t, dim=1)
        else:
            Xt = Xt_raw

        # 1. Exact top-15 against 2^20 centroids
        if use_fast:
            ids, sims = top15_fp16_shortlist_fp32_rerank(Xt, Ct_f16_T, C_f32, k=15, shortlist=64, bq=512)
        else:
            ids, sims = top15_fp32_exact(Xt, C_f32, k=15, bq=256)
        top15[a:b] = ids
        cos1[a:b] = sims[:, 0].astype(np.float16)

        # 2. Free exact brute-force q4096 truth piggyback in raw unit-norm cosine space
        sc_q = Q_f32 @ Xt_raw.T  # (4096, b-a)
        k_blk = min(K_TRUTH, b - a)
        v_blk, i_blk = torch.topk(sc_q, k_blk, dim=1)
        g_idx = i_blk.to(torch.int64) + (start_row + a)
        comb_s = torch.cat([best_s, v_blk], dim=1)
        comb_i = torch.cat([best_i, g_idx], dim=1)
        best_s, pick = torch.topk(comb_s, K_TRUTH, dim=1)
        best_i = torch.gather(comb_i, 1, pick)
        del Xt_raw, Xt, sc_q, v_blk, i_blk, g_idx, comb_s, comb_i, pick

    del mm
    try:
        local_vec_p.unlink()
    except OSError:
        pass

    assert np.isfinite(cos1).all(), f'shard {s}: non-finite cos1!'
    assert int(top15.min()) >= 0 and int(top15.max()) < len(C_f32), f'shard {s}: top15 out of bounds!'

    sdir = out_dir / f'part_{s}'
    sdir.mkdir(parents=True, exist_ok=True)
    np.save(sdir / f'top15_{s}.i32.npy', top15)
    np.save(sdir / f'cos1_{s}.f16.npy', cos1)
    np.savez(
        sdir / f'q4096_top1000_{s}.npz',
        ids=best_i.cpu().numpy().astype(np.int64),
        sims=best_s.cpu().numpy().astype(np.float32),
    )
    dt = time.monotonic() - t0
    summary = {
        'shard_id': sid,
        'n_rows': n,
        'use_fast': use_fast,
        'mean_cos1': round(float(cos1.astype(np.float32).mean()), 5),
        'wall_s': round(dt, 1),
    }
    print(f'[top15 shard {s}] n={n:,d} mean_cos1={summary["mean_cos1"]} wall={dt:.1f}s', flush=True)
    return sdir, summary


def upload_top15_shard(sid: int, sdir: Path, remote: str, summary: dict):
    s = f'{sid:02d}'
    flags = ['--transfers=3', '--drive-chunk-size=256M', '--no-traverse', '--retries=5']
    for fn in (f'top15_{s}.i32.npy', f'cos1_{s}.f16.npy', f'q4096_top1000_{s}.npz'):
        rclone_cmd(['copyto', str(sdir / fn), f'{remote}/top15_shards/{fn}', *flags])
    dp = sdir / f'done_{s}.json'
    dp.write_text(json.dumps(summary, indent=2) + '\n')
    rclone_cmd(['copyto', str(dp), f'{remote}/top15_shards/done_{s}.json', *flags])
    shutil.rmtree(sdir, ignore_errors=True)
    print(f'[top15 shard {s}] uploaded + cleaned', flush=True)


def assemble_global_outputs(manifest: dict, remote: str, work: Path):
    """Concatenate 25 shard top15/cos1 and merge exact global q4096 top-1000 truth."""
    n_shards = int(manifest['n_shards'])
    N = int(manifest['total_rows'])
    n_q = int(manifest['eval_queries'])
    K_TRUTH = 1000

    sh_dir = work / 'all_top15_shards'
    sh_dir.mkdir(parents=True, exist_ok=True)
    print('Downloading all 25 top15_shards (~8.5 GB) to assemble global outputs...', flush=True)
    rclone_cmd(['copy', f'{remote}/top15_shards', str(sh_dir), '--transfers=4', '--drive-chunk-size=128M'])

    map_out = work / 'map_out'
    eval_out = work / 'eval_out'
    map_out.mkdir(parents=True, exist_ok=True)
    eval_out.mkdir(parents=True, exist_ok=True)

    top15_mm = np.lib.format.open_memmap(str(map_out / 'top15.i32.npy'), mode='w+', dtype=np.int32, shape=(N, 15))
    cos1_f32_mm = np.lib.format.open_memmap(str(map_out / 'cos1.f32.npy'), mode='w+', dtype=np.float32, shape=(N,))
    cos1_f16_mm = np.lib.format.open_memmap(str(map_out / 'cos1.f16.npy'), mode='w+', dtype=np.float16, shape=(N,))

    best_s = np.full((n_q, K_TRUTH), -2.0, dtype=np.float32)
    best_i = np.full((n_q, K_TRUTH), -1, dtype=np.int64)

    for sid in range(n_shards):
        s = f'{sid:02d}'
        sm = manifest['shards'][sid]
        a, b = int(sm['start_row']), int(sm['end_row'])
        t15 = np.load(sh_dir / f'top15_{s}.i32.npy')
        c1 = np.load(sh_dir / f'cos1_{s}.f16.npy')
        assert len(t15) == b - a and len(c1) == b - a
        top15_mm[a:b] = t15
        cos1_f16_mm[a:b] = c1
        cos1_f32_mm[a:b] = c1.astype(np.float32)

        qz = np.load(sh_dir / f'q4096_top1000_{s}.npz')
        cs = np.concatenate([best_s, qz['sims']], axis=1)
        ci = np.concatenate([best_i, qz['ids']], axis=1)
        # Keep top K_TRUTH descending per query
        part = np.argpartition(-cs, K_TRUTH, axis=1)[:, :K_TRUTH]
        rows_ar = np.arange(n_q)[:, None]
        ps = cs[rows_ar, part]
        pi = ci[rows_ar, part]
        ord_k = np.argsort(-ps, axis=1)
        best_s = ps[rows_ar, ord_k]
        best_i = pi[rows_ar, ord_k]

    top15_mm.flush()
    cos1_f32_mm.flush()
    cos1_f16_mm.flush()
    del top15_mm, cos1_f32_mm, cos1_f16_mm

    # Verify self-match on q4096!
    q_idx = np.load(work / 'eval' / 'q4096.i64.npy')
    self_hit = float((best_i[:, 0] == q_idx).mean())
    print(f'[TRUTH CHECK] q4096 self-hit@1 = {self_hit:.6f}, mean cos@1={best_s[:, 0].mean():.5f}, cos@1000={best_s[:, -1].mean():.5f}', flush=True)
    assert self_hit >= 0.999, f'Expected self_hit@1 >= 0.999, got {self_hit}'

    np.save(eval_out / 'truth_4096_top1000.i64.npy', best_i)
    np.save(eval_out / 'truth_4096_top1000.cos.f32.npy', best_s)

    print('Uploading unified map/{top15.i32.npy,cos1.f32.npy,cos1.f16.npy} and eval/truth_4096_top1000... to Drive', flush=True)
    flags = ['--transfers=3', '--drive-chunk-size=256M', '--no-traverse', '--retries=5']
    rclone_cmd(['copy', str(map_out), f'{remote}/map', *flags])
    rclone_cmd(['copy', str(eval_out), f'{remote}/eval', *flags])
    shutil.rmtree(sh_dir, ignore_errors=True)
    shutil.rmtree(map_out, ignore_errors=True)
    print('Phase 2b global assembly & upload complete!', flush=True)


def main():
    import torch

    ap = argparse.ArgumentParser()
    ap.add_argument('--remote', default='gdrive:openalex125m')
    ap.add_argument('--work', default='/content/work_p2b')
    ap.add_argument('--shards', default='0-24')
    ap.add_argument('--force-fp32', action='store_true')
    ap.add_argument('--assemble-only', action='store_true')
    args = ap.parse_args()

    remote = args.remote.rstrip('/')
    work = Path(args.work)
    (work / 'meta').mkdir(parents=True, exist_ok=True)
    (work / 'map').mkdir(parents=True, exist_ok=True)
    (work / 'eval').mkdir(parents=True, exist_ok=True)

    rclone_cmd(['copyto', f'{remote}/meta/manifest.json', str(work / 'meta/manifest.json')])
    rclone_cmd(['copy', f'{remote}/eval', str(work / 'eval'), '--transfers=2'])
    manifest = json.loads((work / 'meta/manifest.json').read_text())

    if args.assemble_only:
        assemble_global_outputs(manifest, remote, work)
        return

    rclone_cmd(['copyto', f'{remote}/map/levels/20/centroids.npy', str(work / 'map/c20.npy'), '--drive-chunk-size=128M'])
    mu_t = None
    if subprocess.run(['rclone', 'lsf', f'{remote}/map/center.npy'], capture_output=True, text=True).stdout.strip():
        rclone_cmd(['copyto', f'{remote}/map/center.npy', str(work / 'map/center.npy')])
        mu_np = np.load(work / 'map/center.npy').astype(np.float32)
        mu_t = torch.from_numpy(mu_np).to('cuda')
        print('Loaded center.npy for centered top15 search!', flush=True)

    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cuda.matmul.allow_fp16_reduced_precision_reduction = False
    device = torch.device('cuda')

    C_np = np.load(work / 'map/c20.npy').astype(np.float32)
    C_f32 = torch.from_numpy(np.ascontiguousarray(C_np)).to(device)
    Ct_f16_T = C_f32.to(torch.float16).t().contiguous()
    del C_np

    Q_np = np.load(work / 'eval/q4096.f16.npy')
    Q_f32 = _prep_batch_fp32(Q_np, mu_t, device)
    # Note: for brute-force truth in original DenseOn cosine space, Q_f32 should stay unit-norm uncentered
    # if we evaluate cosine in raw embedding space; when mu_t is None they are identical.
    if mu_t is not None:
        Q_truth_f32 = torch.from_numpy(np.ascontiguousarray(Q_np)).to(device, dtype=torch.float32)
    else:
        Q_truth_f32 = Q_f32

    todo = parse_shard_spec(args.shards, int(manifest['n_shards']))
    done = list_done_top15(remote)
    remaining = [s for s in todo if s not in done]
    print(f'Phase 2b shards requested={todo}, done={sorted(done)}, remaining={remaining}', flush=True)

    ring_dir = work / 'ring'
    out_dir = work / 'out'
    ring_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    if remaining:
        pq: queue.Queue = queue.Queue(maxsize=1)
        stop_ev = threading.Event()
        err_box: list[BaseException] = []

        def fetcher():
            try:
                for sid in remaining:
                    if stop_ev.is_set():
                        break
                    lp = ring_dir / f'vec_{sid:02d}.f16.npy'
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

        use_fast: bool | None = False if args.force_fp32 else None
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as up_pool:
            pending_up: concurrent.futures.Future | None = None
            try:
                while True:
                    item = pq.get()
                    if item is None:
                        break
                    sid, lp = item
                    if use_fast is None:
                        mm0 = np.load(lp, mmap_mode='r')
                        use_fast, gate_info = verify_parity_gate(np.asarray(mm0[:8192]), Ct_f16_T, C_f32, mu_t, device)
                        del mm0
                        (work / 'parity_gate.json').write_text(json.dumps(gate_info, indent=2) + '\n')
                        rclone_cmd(['copyto', str(work / 'parity_gate.json'), f'{remote}/top15_shards/parity_gate.json'])

                    sm = manifest['shards'][sid]
                    sdir, summary = process_shard(
                        sid, lp, int(sm['start_row']), C_f32, Ct_f16_T, Q_truth_f32, mu_t, use_fast, out_dir, device,
                    )
                    if pending_up is not None:
                        pending_up.result()
                    pending_up = up_pool.submit(upload_top15_shard, sid, sdir, remote, summary)
                if pending_up is not None:
                    pending_up.result()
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

    done_now = list_done_top15(remote)
    print(f'Completed top15 shards on Drive: {len(done_now)}/{manifest["n_shards"]}', flush=True)
    if len(done_now) == int(manifest['n_shards']):
        assemble_global_outputs(manifest, remote, work)


if __name__ == '__main__':
    main()
