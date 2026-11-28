"""Regenerate the PCA-768 vectors of the 104M build's segment C (25,733,252 complement rows), deleted from the ruler
folder on 2026-11-20, into /data2/hunt-lab/hexmap/world104/work/pca768-c.f16.npy.

  $PY vectors.py regen [procs]     the ruler's N2 operation (n1.py n2, copied unchanged apart from the target path),
                                   every row's BLAKE2b-128 digest checked against the stored receipt
  $PY vectors.py check             1,000 rows of every segment read back through common.Pop; norms; digest summary

Operation (n1.py): float32 DINOv2-1536 row; y = (x - mean) @ components (frozen MONET PCA model, sha-checked);
y /= norm(y) + 1e-12; little-endian float16. Blocks of 20,000 source rows padded to 20,000 so BLAS sums are identical.
"""
import hashlib, json, os, sys, time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from w104 import N, NPOOL, NALL, D, COMP, WORK, log, check_disk, Pop  # noqa: E402

PCAREC = Path('/data2/latent-basemap-research/benchmark-20261019/datasets/monet-dino-pca768/identity/pca-vector-digest-receipt.json')
TARGET = WORK / 'pca768-c.f16.npy'; REC = WORK / 'pca768-c.json'


def _pca_init():
    global _PC
    r = json.loads(PCAREC.read_text()); tr = r['pca_transform']; model = np.load(tr['model_path'])
    mean = np.ascontiguousarray(model['mean'], np.float32); comps = np.ascontiguousarray(model['components'], np.float32)
    assert hashlib.sha256(mean.tobytes()).hexdigest() == tr['mean_sha256'] and hashlib.sha256(comps.tobytes()).hexdigest() == tr['components_sha256']
    _PC = dict(mean=mean, comps=comps, dig=np.load(r['digests']['path'], mmap_mode='r'), src=np.load(COMP / 'dino1536.f16.npy', mmap_mode='r'))


def _pca_block(args):
    from threadpoolctl import threadpool_limits
    a, b, want = args; BLK = 20000
    with threadpool_limits(limits=4):
        raw = np.asarray(_PC['src'][a - NPOOL:b - NPOOL], np.float32)[want - a]; m = len(raw)
        pad = np.zeros((BLK, 1536), np.float32); pad[:m] = raw
        y = (pad - _PC['mean']) @ _PC['comps']; y /= np.linalg.norm(y, axis=1, keepdims=True) + np.float32(1e-12)
    v = np.ascontiguousarray(y[:m].astype('<f2'))
    h = np.array([np.void(hashlib.blake2b(memoryview(x).cast('B'), digest_size=16).digest()) for x in v], dtype='V16')
    return a, v, int((h != np.asarray(_PC['dig'][want])).sum())


def regen(procs=6):
    from multiprocessing import get_context
    if REC.exists():
        log('done already', REC.read_text()); return
    rows = np.load(N / 'pca-c-rows.npy'); n = len(rows); assert rows.min() >= NPOOL
    check_disk(n * D * 2 / 2 ** 30 + 1)
    BLK = 20000; tasks = []
    for a in range(NPOOL, NALL, BLK):
        lo, hi = np.searchsorted(rows, [a, min(NALL, a + BLK)])
        if hi > lo:
            tasks.append((a, min(NALL, a + BLK), rows[lo:hi]))
    pos = {t[0]: int(np.searchsorted(rows, t[2][0])) for t in tasks}
    with open(TARGET, 'wb') as f:
        np.lib.format.write_array_header_1_0(f, {'descr': '<f2', 'fortran_order': False, 'shape': (n, D)}); base = f.tell(); f.truncate(base + n * D * 2)
    fd = os.open(TARGET, os.O_WRONLY); t0 = time.monotonic(); done = bad = 0
    try:
        with get_context('spawn').Pool(int(procs), initializer=_pca_init) as pool:
            for k, (a, v, nb) in enumerate(pool.imap_unordered(_pca_block, tasks, chunksize=4)):
                os.pwrite(fd, v.tobytes(), base + pos[a] * D * 2); done += len(v); bad += nb
                if k % 200 == 199:
                    os.fdatasync(fd); log('regen', done, n, 'digest mismatches', bad, round(time.monotonic() - t0), 's')
        os.fdatasync(fd)
    finally:
        os.close(fd)
    assert done == n and bad == 0, (done, n, bad)
    rec = dict(rows=n, dim=D, dtype='float16', order='pca-c-rows.npy (global order)', operation='ruler n1.py n2, unchanged', procs=int(procs),
               digest_mismatches=bad, digest_checked=n, digests=str(PCAREC), bytes=TARGET.stat().st_size, seconds=round(time.monotonic() - t0, 1))
    REC.write_text(json.dumps(rec, indent=1)); log('regen done', rec)


def check():
    p = Pop(); rng = np.random.default_rng(0); out = {}
    for nm, lo, hi in (('A', 0, p.na), ('B', p.na, p.na + p.nb), ('C', p.na + p.nb, p.n)):
        idx = np.sort(rng.choice(np.arange(lo, hi), 1000, replace=False)); x = p[idx]; nr = np.linalg.norm(x, axis=1)
        out[nm] = dict(rows=int(hi - lo), norm_min=float(nr.min()), norm_max=float(nr.max()))
    # the build's own record of each row's cosine to its nearest 2^20 centroid, recomputed on 2,000 random rows
    C20 = np.load(N / 'levels' / '20' / 'centroids.npy', mmap_mode='r'); I = np.load(N / 'top15-20.i32.npy', mmap_mode='r'); cos1 = np.load(N / 'cos1-20.f16.npy', mmap_mode='r')
    idx = np.sort(rng.choice(p.n, 2000, replace=False)); x = p[idx]; i0 = np.asarray(I[idx, 0])
    c = (x * np.asarray(C20[i0], np.float32)).sum(1); out['cos1_20_recomputed_max_abs_diff'] = float(np.abs(c - np.asarray(cos1[idx], np.float32)).max())
    cC = idx >= p.na + p.nb; out['cos1_20_max_abs_diff_segment_C'] = float(np.abs(c[cC] - np.asarray(cos1[idx[cC]], np.float32)).max()) if cC.any() else None
    (WORK / 'vectors-check.json').write_text(json.dumps(out, indent=1)); log('check', out)


if __name__ == '__main__':
    {'regen': lambda: regen(int(sys.argv[2]) if len(sys.argv) > 2 else 6), 'check': check}[sys.argv[1]]()
