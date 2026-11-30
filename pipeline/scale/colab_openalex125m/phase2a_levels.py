"""Phase 2a (Colab A100): Fit 2^15, 2^18, 2^20 spherical GPU e-means centroids + exact parents.npz.

- 2^15 (32,768) and 2^18 (262,144) fit on the 20M uniform non-retracted sample (~2 min total).
- 2^20 (1,048,576) streams all 25 shards (125,060,161 non-retracted rows) via a 2-shard prefetch
  buffer on /content/scratch so peak disk stays < 35 GB.
- Supports --center (controlled by Recipe v2 Stage S3-C verdict before launch).
- Each level checkpoints directly to Drive so disconnects never lose completed levels.
"""
from __future__ import annotations

import argparse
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


def remote_exists(remote_path: str) -> bool:
    res = subprocess.run(['rclone', 'lsf', remote_path], text=True, capture_output=True)
    return res.returncode == 0 and bool(res.stdout.strip())


def unit_norm(x: np.ndarray, mu: np.ndarray | None = None) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if mu is not None:
        x = x - mu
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


def fit_emeans_on_sample(sample_files: list[Path], k: int, seed: int, epochs: int, mu: np.ndarray | None):
    import torch
    from faiss.contrib.e_means import Emeans

    mmaps = [np.load(p, mmap_mode='r') for p in sample_files]
    lens = [len(m) for m in mmaps]
    cum = np.cumsum([0] + lens)
    n = int(cum[-1])
    d = int(mmaps[0].shape[1])

    def gather_sample(rows: np.ndarray) -> np.ndarray:
        rows = np.asarray(rows, np.int64)
        out = np.empty((len(rows), d), np.float32)
        sids = np.searchsorted(cum[1:], rows, side='right')
        for s in np.unique(sids):
            mask = sids == s
            loc = rows[mask] - cum[s]
            o = np.argsort(loc)
            tmp = np.asarray(mmaps[s][loc[o]], np.float32)
            inv = np.empty_like(o)
            inv[o] = np.arange(len(o))
            out[mask] = tmp[inv]
        return unit_norm(out, mu)

    def read_block(a: int, b: int) -> np.ndarray:
        s0 = int(np.searchsorted(cum[1:], a, side='right'))
        parts = []
        cur = a
        s = s0
        while cur < b:
            end_s = min(b, int(cum[s + 1]))
            parts.append(np.asarray(mmaps[s][cur - int(cum[s]):end_s - int(cum[s])], np.float32))
            cur = end_s
            s += 1
        arr = parts[0] if len(parts) == 1 else np.concatenate(parts, axis=0)
        return unit_norm(arr, mu)

    rng = np.random.default_rng(seed)
    t0 = time.monotonic()
    torch.cuda.reset_peak_memory_stats()
    em = Emeans(d, k, nepochs=epochs, seed=seed, spherical=True)

    init_idx = np.sort(rng.choice(n, k, replace=False))
    start_parts = [gather_sample(init_idx[a:a + 65536]) for a in range(0, k, 65536)]
    start = np.concatenate(start_parts, axis=0)
    em.begin(n, torch.from_numpy(np.ascontiguousarray(start, np.float32)).to('cuda'))
    del start, start_parts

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
        print(f'[emeans k={k}] epoch {e + 1}/{epochs} ({time.monotonic() - t0:.1f}s)', flush=True)

    C = em.finalize().float().cpu().numpy()
    peak = int(torch.cuda.max_memory_allocated())
    torch.cuda.empty_cache()
    C /= np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-12)
    assert np.isfinite(C).all() and len(C) == k
    return C.astype(np.float32), {'k': k, 'n': n, 'epochs': epochs, 'wall_s': round(time.monotonic() - t0, 1), 'peak_gib': round(peak / 1e9, 2)}


def fit_emeans_20_streamed(
    manifest: dict,
    flags_all: np.ndarray,
    start_c20: np.ndarray,
    remote: str,
    scratch: Path,
    seed: int,
    epochs: int,
    mu: np.ndarray | None,
):
    """Stream all 25 shards (non-retracted rows only) through a 2-shard prefetch ring for 2^20 e-means."""
    import torch
    from faiss.contrib.e_means import Emeans

    k, d = start_c20.shape
    n_train = int(manifest['non_retracted_rows'])
    n_shards = int(manifest['n_shards'])

    t0 = time.monotonic()
    torch.cuda.reset_peak_memory_stats()
    em = Emeans(d, k, nepochs=epochs, seed=seed, spherical=True)
    em.begin(n_train, torch.from_numpy(np.ascontiguousarray(start_c20, np.float32)).to('cuda'))
    del start_c20

    BLOCK = 65536
    B = int(em.recipe['batch_size'])
    P = 1 << 18
    rng = np.random.default_rng(seed)
    mu_t = torch.from_numpy(np.ascontiguousarray(mu, np.float32)).to('cuda') if mu is not None else None

    shard_dir = scratch / 'c20_ring'
    shard_dir.mkdir(parents=True, exist_ok=True)

    for e, nrows in enumerate(em.recipe['epoch_rows']):
        t_ep = time.monotonic()
        order = rng.permutation(n_shards).tolist()
        rs = np.random.default_rng(seed + 100 + e)

        # Prefetch queue of maxsize=1 (at most 1 downloading + 1 queued + 1 active = <=3 shards on disk)
        pq: queue.Queue = queue.Queue(maxsize=1)
        stop_ev = threading.Event()
        err_box: list[BaseException] = []

        def fetcher():
            try:
                for sid in order:
                    if stop_ev.is_set():
                        break
                    local_p = shard_dir / f'vec_{sid:02d}.f16.npy'
                    rclone_cmd([
                        'copyto', f'{remote}/shards/vec_{sid:02d}.f16.npy', str(local_p),
                        '--multi-thread-streams=4', '--multi-thread-cutoff=64M',
                        '--drive-chunk-size=256M', '--no-traverse', '--retries=5',
                    ])
                    pq.put((sid, local_p))
            except BaseException as exc:
                err_box.append(exc)
            finally:
                pq.put(None)

        th = threading.Thread(target=fetcher, daemon=True)
        th.start()

        fed = 0
        inb = 0
        buf = []
        done_shards = 0
        g_cuda = torch.Generator(device='cuda')
        g_cuda.manual_seed(int(seed + 1000 + e))
        try:
            while True:
                item = pq.get()
                if item is None:
                    break
                sid, local_p = item
                sm = manifest['shards'][sid]
                a_glob, b_glob = int(sm['start_row']), int(sm['end_row'])
                keep = (flags_all[a_glob:b_glob] & 2) == 0
                arr = np.load(local_p)
                try:
                    local_p.unlink()
                except OSError:
                    pass
                if not keep.all():
                    arr = np.ascontiguousarray(arr[keep])
                n_s = len(arr)
                nblk = (n_s + BLOCK - 1) // BLOCK
                for bj in rs.permutation(nblk):
                    if fed >= nrows:
                        break
                    ba = int(bj) * BLOCK
                    bb = min(n_s, ba + BLOCK)
                    xt = torch.from_numpy(arr[ba:bb]).to('cuda', dtype=torch.float32, non_blocking=True)
                    if mu_t is not None:
                        xt = xt - mu_t
                    xt = torch.nn.functional.normalize(xt, dim=1)
                    perm = torch.randperm(len(xt), generator=g_cuda, device='cuda')
                    xt = xt[perm]
                    buf.append(xt)
                    while buf and fed < nrows:
                        cur = torch.cat(buf, dim=0) if len(buf) > 1 else buf[0]
                        buf = []
                        take = min(B - inb, nrows - fed, len(cur), P)
                        piece, rest = cur[:take], cur[take:]
                        r = em.accumulate(piece)
                        inb += take
                        fed += take
                        if inb == B or fed == nrows:
                            em.update(r)
                            inb = 0
                        if len(rest):
                            buf = [rest]
                del arr
                done_shards += 1
                if done_shards % 5 == 0 or done_shards == n_shards:
                    print(
                        f'[emeans 2^20] ep {e + 1}/{epochs} shard {done_shards}/{n_shards} '
                        f'fed={fed:,d}/{nrows:,d} ({time.monotonic() - t_ep:.0f}s)',
                        flush=True,
                    )
                if fed >= nrows:
                    stop_ev.set()
                    break
        finally:
            stop_ev.set()
            while th.is_alive():
                try:
                    item = pq.get_nowait()
                    if item is not None:
                        try:
                            item[1].unlink()
                        except OSError:
                            pass
                except queue.Empty:
                    th.join(timeout=0.1)
            for leftover in shard_dir.glob('vec_*.npy'):
                try:
                    leftover.unlink()
                except OSError:
                    pass

        if err_box:
            raise err_box[0]
        em.end_epoch()
        print(f'[emeans 2^20] finished epoch {e + 1}/{epochs} total={time.monotonic() - t0:.1f}s', flush=True)

    C = em.finalize().float().cpu().numpy()
    peak = int(torch.cuda.max_memory_allocated())
    torch.cuda.empty_cache()
    C /= np.maximum(np.linalg.norm(C, axis=1, keepdims=True), 1e-12)
    assert np.isfinite(C).all() and len(C) == k
    return C.astype(np.float32), {'k': k, 'n': n_train, 'epochs': epochs, 'wall_s': round(time.monotonic() - t0, 1), 'peak_gib': round(peak / 1e9, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--remote', default='gdrive:openalex125m')
    ap.add_argument('--work', default='/content/work_p2a')
    ap.add_argument('--center', action='store_true', help='Center vectors using sample mean before fitting levels')
    ap.add_argument('--epochs', type=int, default=3)
    ap.add_argument('--seed', type=int, default=0)
    args = ap.parse_args()

    remote = args.remote.rstrip('/')
    work = Path(args.work)
    meta_dir = work / 'meta'
    cohort_dir = work / 'cohort'
    sample_dir = work / 'sample_shards'
    map_dir = work / 'map'
    for d in (meta_dir, cohort_dir, sample_dir, map_dir):
        d.mkdir(parents=True, exist_ok=True)

    rclone_cmd(['copyto', f'{remote}/meta/manifest.json', str(meta_dir / 'manifest.json')])
    rclone_cmd(['copyto', f'{remote}/cohort/flags.u8.npy', str(cohort_dir / 'flags.u8.npy')])
    manifest = json.loads((meta_dir / 'manifest.json').read_text())
    flags_all = np.load(cohort_dir / 'flags.u8.npy')
    n_shards = int(manifest['n_shards'])

    # Download sample_shards (30.7 GB total) only if not already cached locally
    sample_files = [sample_dir / f'sample_{i:02d}.f16.npy' for i in range(n_shards)]
    if not all(p.exists() for p in sample_files):
        print('Downloading sample_shards (30.7 GB) from Drive...', flush=True)
        t_s = time.monotonic()
        rclone_cmd(['copy', f'{remote}/sample_shards', str(sample_dir), '--transfers=4', '--drive-chunk-size=256M'])
        assert all(p.exists() for p in sample_files)
        print(f'Downloaded {len(sample_files)} sample shards in {time.monotonic() - t_s:.1f}s', flush=True)
    else:
        print('Reusing 25 local sample_shards already on /content!', flush=True)

    mu = None
    if args.center:
        print('Computing corpus mean vector from 20M sample (--center enabled)...', flush=True)
        acc = np.zeros(768, dtype=np.float64)
        cnt = 0
        for p in sample_files:
            a = np.load(p, mmap_mode='r')
            for i in range(0, len(a), 131072):
                acc += np.asarray(a[i:i + 131072], np.float64).sum(axis=0)
            cnt += len(a)
        mu = (acc / cnt).astype(np.float32)
        np.save(map_dir / 'center.npy', mu)
        (map_dir / 'center.json').write_text(json.dumps({'n': cnt, 'norm': float(np.linalg.norm(mu))}, indent=2) + '\n')
        rclone_cmd(['copyto', str(map_dir / 'center.npy'), f'{remote}/map/center.npy'])
        rclone_cmd(['copyto', str(map_dir / 'center.json'), f'{remote}/map/center.json'])
        print(f'Saved center.npy (norm={np.linalg.norm(mu):.5f})', flush=True)

    meta_out = {'center': bool(args.center), 'epochs': args.epochs, 'seed': args.seed, 'levels': {}}

    # Level 15 (32,768)
    l15_p = map_dir / 'levels' / '15' / 'centroids.npy'
    l15_p.parent.mkdir(parents=True, exist_ok=True)
    if remote_exists(f'{remote}/map/levels/15/centroids.npy'):
        print('Fetching existing levels/15/centroids.npy from Drive...', flush=True)
        rclone_cmd(['copyto', f'{remote}/map/levels/15/centroids.npy', str(l15_p)])
        C15 = np.load(l15_p)
    else:
        C15, rec15 = fit_emeans_on_sample(sample_files, 32768, seed=args.seed, epochs=args.epochs, mu=mu)
        np.save(l15_p, C15)
        meta_out['levels']['15'] = rec15
        rclone_cmd(['copyto', str(l15_p), f'{remote}/map/levels/15/centroids.npy', '--drive-chunk-size=128M'])
        print(f'Uploaded levels/15/centroids.npy: {rec15}', flush=True)

    # Level 18 (262,144)
    l18_p = map_dir / 'levels' / '18' / 'centroids.npy'
    l18_p.parent.mkdir(parents=True, exist_ok=True)
    if remote_exists(f'{remote}/map/levels/18/centroids.npy'):
        print('Fetching existing levels/18/centroids.npy from Drive...', flush=True)
        rclone_cmd(['copyto', f'{remote}/map/levels/18/centroids.npy', str(l18_p)])
        C18 = np.load(l18_p)
    else:
        C18, rec18 = fit_emeans_on_sample(sample_files, 262144, seed=args.seed + 1, epochs=args.epochs, mu=mu)
        np.save(l18_p, C18)
        meta_out['levels']['18'] = rec18
        rclone_cmd(['copyto', str(l18_p), f'{remote}/map/levels/18/centroids.npy', '--drive-chunk-size=128M'])
        print(f'Uploaded levels/18/centroids.npy: {rec18}', flush=True)

    # Level 20 (1,048,576)
    l20_p = map_dir / 'levels' / '20' / 'centroids.npy'
    l20_p.parent.mkdir(parents=True, exist_ok=True)
    if remote_exists(f'{remote}/map/levels/20/centroids.npy'):
        print('Fetching existing levels/20/centroids.npy from Drive...', flush=True)
        rclone_cmd(['copyto', f'{remote}/map/levels/20/centroids.npy', str(l20_p)])
        C20 = np.load(l20_p)
        shutil.rmtree(sample_dir, ignore_errors=True)
    else:
        # Draw 1,048,576 uniform random init rows from sample_20m, then free sample_shards disk!
        rng_init = np.random.default_rng(args.seed + 2)
        mmaps = [np.load(p, mmap_mode='r') for p in sample_files]
        lens = [len(m) for m in mmaps]
        cum = np.cumsum([0] + lens)
        init_idx = np.sort(rng_init.choice(int(cum[-1]), 1048576, replace=False))
        start_c20 = np.empty((1048576, 768), dtype=np.float32)
        sids = np.searchsorted(cum[1:], init_idx, side='right')
        for s in range(n_shards):
            mask = sids == s
            if mask.any():
                loc = init_idx[mask] - int(cum[s])
                start_c20[mask] = unit_norm(np.asarray(mmaps[s][loc], np.float32), mu)
        del mmaps
        shutil.rmtree(sample_dir, ignore_errors=True)
        print('Prepared 2^20 init centroids & freed sample_shards disk.', flush=True)

        C20, rec20 = fit_emeans_20_streamed(
            manifest, flags_all, start_c20, remote, work, seed=args.seed + 2, epochs=args.epochs, mu=mu,
        )
        np.save(l20_p, C20)
        meta_out['levels']['20'] = rec20
        rclone_cmd(['copyto', str(l20_p), f'{remote}/map/levels/20/centroids.npy', '--drive-chunk-size=128M'])
        print(f'Uploaded levels/20/centroids.npy: {rec20}', flush=True)

    # Exact parents.npz (par18_15, par20_18)
    print('Computing exact parents.npz (par18_15, par20_18)...', flush=True)
    t_par = time.monotonic()
    par18_15, _ = exact_topk_gpu(C18, C15, k=15)
    par20_18, _ = exact_topk_gpu(C20, C18, k=15)
    par_p = map_dir / 'parents.npz'
    np.savez(par_p, par18_15=par18_15.astype(np.int32), par20_18=par20_18.astype(np.int32))
    meta_out['parents_s'] = round(time.monotonic() - t_par, 1)
    rclone_cmd(['copyto', str(par_p), f'{remote}/map/parents.npz', '--drive-chunk-size=128M'])

    meta_p = map_dir / 'levels_meta.json'
    meta_p.write_text(json.dumps(meta_out, indent=2) + '\n')
    rclone_cmd(['copyto', str(meta_p), f'{remote}/map/levels_meta.json'])
    print(f'Phase 2a complete! {json.dumps(meta_out)}', flush=True)


if __name__ == '__main__':
    main()
