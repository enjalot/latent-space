"""Phase 2a (Colab A100): Build unified eval/q4096 + shards_index, fit 2^15 / 2^18 / 2^20 spherical GPU
e-means centroids, compute exact parents.npz, run DREAMS-openTSNE 2D + basemap.recipe chain, and build
the Recipe v2 nested-4m client index.

100% checkpointed per stage to gdrive:treeoflife233m/.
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
import pyarrow as pa
import pyarrow.parquet as pq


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


def remote_exists(remote_path: str) -> bool:
    p = subprocess.run(['rclone', 'lsf', remote_path], text=True, capture_output=True)
    return p.returncode == 0 and bool(p.stdout.strip())


def dequant_unit(i8: np.ndarray, sc: np.ndarray) -> np.ndarray:
    x = i8.astype(np.float32) * (sc.astype(np.float32) / 127.0)[:, None]
    nrm = np.linalg.norm(x, axis=1, keepdims=True)
    return x / np.maximum(nrm, 1e-12)


def exact_topk_gpu(X: np.ndarray, C: np.ndarray, k: int = 15, block_q: int = 1024, device: str = 'cuda'):
    import torch
    torch.backends.cuda.matmul.allow_tf32 = False
    Ct = torch.from_numpy(np.ascontiguousarray(C, np.float32)).to(device)
    m_c = len(C)
    bq = max(64, min(block_q, (256 * 1024 * 1024) // max(m_c, 1)))
    ids = np.empty((len(X), k), np.int32)
    sims = np.empty((len(X), k), np.float32)
    for a in range(0, len(X), 65536):
        b = min(len(X), a + 65536)
        Xt = torch.from_numpy(np.ascontiguousarray(X[a:b], np.float32)).to(device)
        I_p, S_p = [], []
        for c in range(0, len(Xt), bq):
            sc = Xt[c:c + bq] @ Ct.T
            v, i = torch.topk(sc, k, dim=1)
            I_p.append(i.int().cpu().numpy())
            S_p.append(v.cpu().numpy())
            del sc, v, i
        ids[a:b] = np.concatenate(I_p, axis=0)
        sims[a:b] = np.concatenate(S_p, axis=0)
        del Xt
    del Ct
    torch.cuda.empty_cache()
    return ids, sims


def fit_emeans_on_sample(sample_dir: Path, n_shards: int, k: int, seed: int, epochs: int):
    import torch
    from faiss.contrib.e_means import Emeans

    i8_mms = [np.load(sample_dir / f'sample_{s:02d}.i8.npy', mmap_mode='r') for s in range(n_shards)]
    sc_mms = [np.load(sample_dir / f'sample_{s:02d}.sc.f16.npy', mmap_mode='r') for s in range(n_shards)]
    lens = [len(m) for m in i8_mms]
    cum = np.cumsum([0] + lens)
    n = int(cum[-1])
    d = int(i8_mms[0].shape[1])

    def gather(rows: np.ndarray) -> np.ndarray:
        rows = np.asarray(rows, np.int64)
        out = np.empty((len(rows), d), np.float32)
        sids = np.searchsorted(cum[1:], rows, side='right')
        for s in np.unique(sids):
            mask = sids == s
            loc = rows[mask] - cum[s]
            o = np.argsort(loc)
            tmp = dequant_unit(np.asarray(i8_mms[s][loc[o]]), np.asarray(sc_mms[s][loc[o]]))
            inv = np.empty_like(o)
            inv[o] = np.arange(len(o))
            out[mask] = tmp[inv]
        return out

    def read_block(a: int, b: int) -> np.ndarray:
        s = int(np.searchsorted(cum[1:], a, side='right'))
        parts = []
        cur = a
        while cur < b:
            end_s = min(b, int(cum[s + 1]))
            lo, hi = cur - int(cum[s]), end_s - int(cum[s])
            parts.append(dequant_unit(np.asarray(i8_mms[s][lo:hi]), np.asarray(sc_mms[s][lo:hi])))
            cur = end_s
            s += 1
        return parts[0] if len(parts) == 1 else np.concatenate(parts, axis=0)

    rng = np.random.default_rng(seed)
    t0 = time.monotonic()
    torch.cuda.reset_peak_memory_stats()
    em = Emeans(d, k, nepochs=epochs, seed=seed, spherical=True)

    init_idx = np.sort(rng.choice(n, k, replace=False))
    start = np.concatenate([gather(init_idx[a:a + 65536]) for a in range(0, k, 65536)], axis=0)
    em.begin(n, torch.from_numpy(np.ascontiguousarray(start, np.float32)).to('cuda'))
    del start

    BLOCK = 65536
    nblk = (n + BLOCK - 1) // BLOCK
    B = int(em.recipe['batch_size'])
    P = 1 << 18

    for e, nrows in enumerate(em.recipe['epoch_rows']):
        fed = 0
        inb = 0
        buf = []
        rs = np.random.default_rng(seed + 7 + e)
        for j in rng.permutation(nblk):
            a = int(j) * BLOCK
            x = read_block(a, min(n, a + BLOCK))
            x = x[rs.permutation(len(x))]
            buf.append(x)
            while buf and fed < nrows:
                cur = np.concatenate(buf) if len(buf) > 1 else buf[0]
                buf = []
                take = min(B - inb, nrows - fed, len(cur), P)
                piece, rest = cur[:take], cur[take:]
                r = em.accumulate(torch.from_numpy(np.ascontiguousarray(piece, np.float32)).to('cuda'))
                inb += take
                fed += take
                if inb == B or fed == nrows:
                    em.update(r)
                    inb = 0
                if len(rest):
                    buf = [rest]
            if fed >= nrows:
                break
        em.end_epoch()
        print(f'[emeans sample k={k}] epoch {e+1}/{epochs} ({time.monotonic()-t0:.1f}s)', flush=True)

    C = em.finalize().float().cpu().numpy()
    peak = int(torch.cuda.max_memory_allocated())
    torch.cuda.empty_cache()
    C /= np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-12)
    assert np.isfinite(C).all() and len(C) == k
    return C.astype(np.float32), {'k': k, 'n': n, 'epochs': epochs, 'wall_s': round(time.monotonic()-t0, 1), 'peak_gib': round(peak/1e9, 2)}


def fit_emeans_stream_full(
    shards_index: dict,
    sample_dir: Path,
    remote: str,
    scratch: Path,
    k: int,
    seed: int,
    epochs: int = 2,
):
    """Stream all 47 int8+scale shards from Drive with 1-shard prefetch buffer (< 12 GB disk)."""
    import torch
    from faiss.contrib.e_means import Emeans

    n_shards = int(shards_index['n_shards'])
    n_total = int(shards_index['total_rows'])
    d = int(shards_index['dim'])

    # Initialize centroids uniformly from sample_20m (already uniform across all 47 shards!)
    i8_mms = [np.load(sample_dir / f'sample_{s:02d}.i8.npy', mmap_mode='r') for s in range(n_shards)]
    sc_mms = [np.load(sample_dir / f'sample_{s:02d}.sc.f16.npy', mmap_mode='r') for s in range(n_shards)]
    cum = np.cumsum([0] + [len(m) for m in i8_mms])
    n_samp = int(cum[-1])
    rng = np.random.default_rng(seed)
    init_idx = np.sort(rng.choice(n_samp, k, replace=False))

    def gather_init(rows):
        out = np.empty((len(rows), d), np.float32)
        sids = np.searchsorted(cum[1:], rows, side='right')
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
    em = Emeans(d, k, nepochs=epochs, seed=seed, spherical=True)
    start = np.concatenate([gather_init(init_idx[a:a + 65536]) for a in range(0, k, 65536)], axis=0)
    em.begin(n_total, torch.from_numpy(np.ascontiguousarray(start, np.float32)).to('cuda'))
    del start, i8_mms, sc_mms

    B = int(em.recipe['batch_size'])
    P = 1 << 18
    BLOCK = 65536
    ring = scratch / 'c20_ring'
    ring.mkdir(parents=True, exist_ok=True)

    for e, nrows in enumerate(em.recipe['epoch_rows']):
        shard_order = rng.permutation(n_shards).tolist()
        q: queue.Queue = queue.Queue(maxsize=1)
        stop_ev = threading.Event()
        err_box: list[BaseException] = []

        def fetcher(order_list):
            try:
                for sid in order_list:
                    if stop_ev.is_set():
                        break
                    p_i8 = ring / f'shard_{sid:02d}.i8.npy'
                    p_sc = ring / f'shard_{sid:02d}.sc.f16.npy'
                    rclone_cmd(['copyto', f'{remote}/shards/shard_{sid:02d}.i8.npy', str(p_i8),
                                '--multi-thread-streams=4', '--multi-thread-cutoff=64M', '--no-traverse'])
                    rclone_cmd(['copyto', f'{remote}/shards/shard_{sid:02d}.sc.f16.npy', str(p_sc),
                                '--multi-thread-streams=4', '--multi-thread-cutoff=64M', '--no-traverse'])
                    q.put((sid, p_i8, p_sc))
            except BaseException as exc:
                err_box.append(exc)
            finally:
                q.put(None)

        th = threading.Thread(target=fetcher, args=(shard_order,), daemon=True)
        th.start()

        fed = 0
        inb = 0
        buf = []
        rs = np.random.default_rng(seed + 100 + e)
        done_shards = 0
        while True:
            item = q.get()
            if item is None:
                break
            sid, p_i8, p_sc = item
            try:
                mm_i8 = np.load(p_i8, mmap_mode='r')
                mm_sc = np.load(p_sc, mmap_mode='r')
                sn = len(mm_i8)
                nblk = (sn + BLOCK - 1) // BLOCK
                for bj in rs.permutation(nblk):
                    a = int(bj) * BLOCK
                    b = min(sn, a + BLOCK)
                    x = dequant_unit(np.asarray(mm_i8[a:b]), np.asarray(mm_sc[a:b]))
                    x = x[rs.permutation(len(x))]
                    buf.append(x)
                    while buf and fed < nrows:
                        cur = np.concatenate(buf) if len(buf) > 1 else buf[0]
                        buf = []
                        take = min(B - inb, nrows - fed, len(cur), P)
                        piece, rest = cur[:take], cur[take:]
                        r = em.accumulate(torch.from_numpy(np.ascontiguousarray(piece, np.float32)).to('cuda'))
                        inb += take
                        fed += take
                        if inb == B or fed == nrows:
                            em.update(r)
                            inb = 0
                        if len(rest):
                            buf = [rest]
                    if fed >= nrows:
                        break
                del mm_i8, mm_sc
            finally:
                p_i8.unlink(missing_ok=True)
                p_sc.unlink(missing_ok=True)
            done_shards += 1
            if done_shards % 10 == 0 or done_shards == n_shards:
                print(f'[emeans full k={k}] epoch {e+1}/{epochs} shard {done_shards}/{n_shards} fed={fed:,}/{nrows:,} ({time.monotonic()-t0:.1f}s)', flush=True)
            if fed >= nrows:
                stop_ev.set()
                break

        th.join()
        if err_box:
            raise err_box[0]
        em.end_epoch()
        print(f'[emeans full k={k}] epoch {e+1}/{epochs} COMPLETE ({time.monotonic()-t0:.1f}s)', flush=True)

    shutil.rmtree(ring, ignore_errors=True)
    C = em.finalize().float().cpu().numpy()
    peak = int(torch.cuda.max_memory_allocated())
    torch.cuda.empty_cache()
    C /= np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-12)
    assert np.isfinite(C).all() and len(C) == k
    return C.astype(np.float32), {'k': k, 'n': n_total, 'epochs': epochs, 'wall_s': round(time.monotonic()-t0, 1), 'peak_gib': round(peak/1e9, 2)}


def build_shards_index_and_eval(remote: str, work: Path, manifest: dict) -> dict:
    n_shards = int(manifest['n_shards'])
    meta_dir = work / 'shard_metas'
    eval_dir = work / 'eval'
    meta_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)

    print('Downloading 47 shard metas & eval query slices...', flush=True)
    rclone_cmd(['copy', f'{remote}/shards', str(meta_dir), '--include', 'shard_*.meta.json', '--transfers=8'])
    rclone_cmd(['copy', f'{remote}/eval', str(eval_dir), '--include', 'q_*', '--transfers=8'])

    metas = [json.loads((meta_dir / f'shard_{s:02d}.meta.json').read_text()) for s in range(n_shards)]
    start = 0
    shard_rows = []
    q_vecs_list, q_gids_list, q_tax_list = [], [], []
    for s, m in enumerate(metas):
        nr = int(m['n_rows'])
        shard_rows.append({'shard_id': s, 'start_row': start, 'n_rows': nr, 'n_zero_norm': int(m.get('n_zero_norm', 0))})
        qv = np.load(eval_dir / f'q_{s:02d}.f32.npy')
        ql = np.load(eval_dir / f'q_{s:02d}.local_i64.npy')
        qt = pq.read_table(eval_dir / f'q_{s:02d}_taxa.parquet')
        q_vecs_list.append(qv)
        q_gids_list.append(ql + start)
        q_tax_list.append(qt)
        start += nr

    Q_all = np.concatenate(q_vecs_list, axis=0)
    G_all = np.concatenate(q_gids_list, axis=0)
    T_all = pa.concat_tables(q_tax_list)
    # Trim/select exact 4,096 deterministic queries
    rng = np.random.default_rng(4096)
    target_q = min(4096, len(Q_all))
    keep = np.sort(rng.choice(len(Q_all), size=target_q, replace=False))
    Q = Q_all[keep].astype(np.float32)
    G = G_all[keep].astype(np.int64)
    T = T_all.take(pa.array(keep))

    np.save(eval_dir / 'q4096.f32.npy', Q)
    np.save(eval_dir / 'q4096.i64.npy', G)
    pq.write_table(T, eval_dir / 'q4096_taxa.parquet', compression='zstd')

    shards_index = {
        'dataset': manifest['dataset'],
        'config': manifest['config'],
        'revision': manifest['revision'],
        'dim': int(manifest['dim']),
        'n_shards': n_shards,
        'total_rows': int(start),
        'eval_queries': int(target_q),
        'shards': shard_rows,
    }
    (work / 'shards_index.json').write_text(json.dumps(shards_index, indent=2))
    rclone_cmd(['copyto', str(work / 'shards_index.json'), f'{remote}/shards_index.json'])
    for fn in ('q4096.f32.npy', 'q4096.i64.npy', 'q4096_taxa.parquet'):
        rclone_cmd(['copyto', str(eval_dir / fn), f'{remote}/eval/{fn}'])
    print(f'Unified shards_index: total_rows={start:,}, q4096={target_q}', flush=True)
    return shards_index


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', type=Path, required=True)
    ap.add_argument('--basemap-repo', type=Path, required=True, help='Path to recipe-v2 latent-basemap checkout')
    ap.add_argument('--remote-root', type=str, default='gdrive:treeoflife233m')
    ap.add_argument('--work', type=Path, default=Path('/content/work_p2a'))
    ap.add_argument('--c20-source', choices=['full', 'sample'], default='full')
    ap.add_argument('--c20-epochs', type=int, default=2)
    a = ap.parse_args()

    sys.path.insert(0, str(a.basemap_repo))
    from basemap.recipe.dreams import dreams_opentsne_positions
    from basemap.recipe.client import build_client_index

    a.work.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(a.manifest.read_text())
    shards_index = build_shards_index_and_eval(a.remote_root, a.work, manifest)
    n_shards = int(shards_index['n_shards'])

    sample_dir = a.work / 'sample_20m'
    sample_dir = a.work / 'sample_20m'
    sample_dir.mkdir(parents=True, exist_ok=True)
    need_sample = not all(remote_exists(f'{a.remote_root}/levels/{e}/centroids.npy') for e in ('15', '18', '20'))
    if need_sample:
        print('Downloading sample_20m (~15.4 GiB) from Drive...', flush=True)
        rclone_cmd(['copy', f'{a.remote_root}/sample_20m', str(sample_dir), '--transfers=8', '--multi-thread-streams=4'])
    else:
        print('All 3 centroid levels (15, 18, 20) already exist on Drive — skipping sample_20m download!', flush=True)

    lev_dir = a.work / 'levels'
    for exp_s in ('15', '18', '20'):
        (lev_dir / exp_s).mkdir(parents=True, exist_ok=True)

    # 1. Fit 2^15 and 2^18 on sample_20m (~2-3 min total)
    level_recs = {}
    for exp_s, k, seed in [('15', 1 << 15, 0), ('18', 1 << 18, 1)]:
        out_p = lev_dir / exp_s / 'centroids.npy'
        rem_p = f'{a.remote_root}/levels/{exp_s}/centroids.npy'
        if remote_exists(rem_p):
            print(f'[level {exp_s}] exists on Drive — downloading...', flush=True)
            rclone_cmd(['copyto', rem_p, str(out_p)])
        else:
            C, rec = fit_emeans_on_sample(sample_dir, n_shards, k=k, seed=seed, epochs=3)
            np.save(out_p, C)
            level_recs[exp_s] = rec
            rclone_cmd(['copyto', str(out_p), rem_p, '--drive-chunk-size=128M'])
            print(f'[level {exp_s}] uploaded ({json.dumps(rec)})', flush=True)

    # 2. Fit 2^20 (1,048,576) — full 233M stream or sample_20m
    out_20 = lev_dir / '20' / 'centroids.npy'
    rem_20 = f'{a.remote_root}/levels/20/centroids.npy'
    if remote_exists(rem_20):
        print('[level 20] exists on Drive — downloading...', flush=True)
        rclone_cmd(['copyto', rem_20, str(out_20), '--multi-thread-streams=4'])
    else:
        if a.c20_source == 'full':
            C20, rec20 = fit_emeans_stream_full(shards_index, sample_dir, a.remote_root, a.work, k=1 << 20, seed=2, epochs=a.c20_epochs)
        else:
            C20, rec20 = fit_emeans_on_sample(sample_dir, n_shards, k=1 << 20, seed=2, epochs=3)
        np.save(out_20, C20)
        level_recs['20'] = rec20
        rclone_cmd(['copyto', str(out_20), rem_20, '--drive-chunk-size=128M'])
        print(f'[level 20] uploaded ({json.dumps(rec20)})', flush=True)

    # 3. Exact top-15 parents_init.npz (2^20 -> 2^18 -> 2^15) on GPU
    map_dir = a.work / 'map_v2_2d'
    if map_dir.exists():
        shutil.rmtree(map_dir)
    C15 = np.load(lev_dir / '15' / 'centroids.npy')
    C18 = np.load(lev_dir / '18' / 'centroids.npy')
    C20 = np.load(lev_dir / '20' / 'centroids.npy')
    print('Computing exact top-15 parents.npz on GPU...', flush=True)
    p18_to_15, _ = exact_topk_gpu(C18, C15, k=15)
    p20_to_18, _ = exact_topk_gpu(C20, C18, k=15)
    parents_tmp = a.work / 'parents_init.npz'
    np.savez(
        parents_tmp,
        p262144=p18_to_15.astype(np.int32),
        p1048576=p20_to_18.astype(np.int32),
    )

    # 4. DREAMS-openTSNE 2D top layout + basemap.recipe init / top / chain
    print('Running DREAMS-openTSNE 2D (Recipe v2 default: perplexity=30, lam=0.03)...', flush=True)
    W_top, dreams_meta = dreams_opentsne_positions(C15, dim=2, perplexity=30.0, lam=0.03, seed=0, threads=os.cpu_count() or 8)
    top_dreams_tmp = a.work / 'top-2d-dreams.npy'
    np.save(top_dreams_tmp, W_top.astype(np.float64))
    print(f'[DREAMS-2D] {json.dumps(dreams_meta)}', flush=True)

    env = dict(os.environ, PYTHONPATH=str(a.basemap_repo))
    subprocess.run([sys.executable, '-m', 'basemap.recipe', 'init',
                    '--map', str(map_dir), '--from', str(a.work), '--levels', '15,18,20',
                    '--parents', str(parents_tmp), '--parent-keys', 'p262144,p1048576',
                    '--dim', '2'], check=True, env=env)
    shutil.copy2(top_dreams_tmp, map_dir / 'top-2d-dreams.npy')
    (map_dir / 'top-2d-dreams.json').write_text(json.dumps(dreams_meta, indent=2))
    subprocess.run([sys.executable, '-m', 'basemap.recipe', 'top',
                    '--map', str(map_dir), '--positions', str(map_dir / 'top-2d-dreams.npy'),
                    '--dim', '2'], check=True, env=env)
    subprocess.run([sys.executable, '-m', 'basemap.recipe', 'chain',
                    '--map', str(map_dir), '--device', 'cuda'], check=True, env=env)

    # 5. Build Recipe v2 client index
    print('Building Recipe v2 client index...', flush=True)
    try:
        cmeta = build_client_index(map_dir, threads=os.cpu_count() or 8)
        print(f'[client index] {json.dumps(cmeta)}', flush=True)
        cdir = map_dir / 'client'
        if cdir.exists():
            rclone_cmd(['copy', str(cdir), f'{a.remote_root}/client_nested4m', '--transfers=4', '--drive-chunk-size=128M'])
    except Exception as e:
        print(f'[client index note] {e}', flush=True)

    # 6. Upload map_v2_2d backbone files to Drive
    for fn in ('recipe.json', 'top.npy', 'top-2d-dreams.npy', 'top-2d-dreams.json', 'world.npz', 'parents.npz'):
        fp = map_dir / fn
        if fp.exists():
            rclone_cmd(['copyto', str(fp), f'{a.remote_root}/map_v2_2d/{fn}', '--drive-chunk-size=128M'])
    (a.work / 'phase2a_summary.json').write_text(json.dumps({'levels': level_recs, 'dreams': dreams_meta}, indent=2))
    rclone_cmd(['copyto', str(a.work / 'phase2a_summary.json'), f'{a.remote_root}/map_v2_2d/phase2a_summary.json'])
    print('PHASE 2a COMPLETE!', flush=True)


if __name__ == '__main__':
    main()
