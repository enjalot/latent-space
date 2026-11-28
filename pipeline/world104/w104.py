"""world104: the 2D hexagon world of the full MONET corpus (103.6M) plus several million additions by local surgery.

Paths are this machine's (gsv). Read-only inputs: the ruler campaign's 104M build (N), the 3D 104M world (W3D), the
surgery campaign's embedded collections (SURG). Everything written goes under OUT (working files) or the bundles in
/data2/hunt-lab/hexmap/monet104-leaf-{base,surgery}/.

  PY=/data2/latent-basemap-research/ruler-20261109/env/oct/bin/python   (numpy, torch cu128, scipy, sklearn, umap, transformers)
"""
from __future__ import annotations

import json, os, subprocess, sys, time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
STUDY = REPO / 'studies' / 'map2d'
BASEMAP = Path('/home/enjalot/code/latent-basemap')          # read and import only
if str(BASEMAP) not in sys.path:
    sys.path.insert(0, str(BASEMAP))

RULER = Path('/data2/latent-basemap-research/ruler-20261109')
N = RULER / 'n' / 'monet-104m'                                # the 104M build (read only)
M1 = RULER / 'm' / 'hunt-monet'
H2 = RULER / 'h' / 'h2'
POOL = Path('/data2/monet/pool-20m'); COMP = Path('/data2/monet/pool-complement-88m')
NPOOL = 19344847; NALL = 103816750; D = 768
SURG = Path('/data2/latent-basemap-research/local-surgery-20261123')
FROZEN = SURG / 'frozen-settings-r6-outskirts.json'
PCA_MODEL = Path('/data2/monet/random-dino-6m/pca768-model.npz')
DINO_DIR = SURG / 's0' / 'models' / 'dinov2-giant'
BL_THUMBS = Path('/data/images/british-library-book-images/thumbs')
W3D = Path('/data2/hunt-lab/cluster/world-monet-104m-voronoi-flat')
E3W104 = Path('/data2/hunt-lab/cluster/work/e3w104')
THUMBS128 = Path('/data/latent-craft/releases/monet-thumbs128-20260908a/shards')   # all 103,816,750 rows; served at /hunt-lab/data/monet-thumbs128/

HEX = Path('/data2/hunt-lab/hexmap')
OUT = HEX / 'world104'; WORK = OUT / 'work'; LOGS = OUT / 'logs'; RAW = OUT / 'raw'
for p in (WORK, LOGS, RAW):
    p.mkdir(parents=True, exist_ok=True)
THREADS = int(os.environ.get('W104_THREADS', '24'))


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def free_gib(p):
    s = os.statvfs(p); return round(s.f_bavail * s.f_frsize / 2 ** 30, 1)


def check_disk(need_gib, path='/data2', floor_gib=150):
    f = free_gib(path)
    assert f - need_gib > floor_gib, f'{path}: {f} GiB free, need {need_gib} GiB above a {floor_gib} GiB floor'
    return f


def work_gib():
    r = subprocess.run(['du', '-sb', str(OUT)], capture_output=True, text=True); return round(int(r.stdout.split()[0]) / 2 ** 30, 1)


def jdump(p, obj):
    Path(p).write_text(json.dumps(obj, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o)))


# ------------------------------------------------------------------ GPU lease (the campaigns' lease, imported read-only)
GPU_CAP_GIB = 26


def lease(tag, need_mib=20000, limit_s=3600):
    """Exclusive GPU lease (basemap's GpuLease, the file the other campaigns use), then wait until nvidia-smi shows
    need_mib free, then cap torch's allocator. Release with .release(); exit the process to free memory."""
    from basemap.legacy.rounds.run_controller import GpuLease
    g = GpuLease(timeout=None, controller_id=f'world104-{tag}'); g.acquire(); log('lease taken', tag)
    t = time.monotonic()
    while True:
        free = int(subprocess.run(['nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits'], capture_output=True, text=True, check=True).stdout.split()[0])
        apps = subprocess.run(['nvidia-smi', '--query-compute-apps=pid,used_memory', '--format=csv,noheader,nounits'], capture_output=True, text=True, check=True).stdout
        own = sum(int(m) for pid, m in (ln.split(',') for ln in apps.strip().splitlines() if ln.strip()) if int(pid) == os.getpid())
        if free + own >= need_mib:
            break
        if time.monotonic() - t > limit_s:
            g.release(); raise RuntimeError(f'GPU busy: {free} MiB free')
        time.sleep(5)
    torch = sys.modules.get('torch')
    if torch is not None and torch.cuda.is_available():
        torch.cuda.set_per_process_memory_fraction(min(1.0, GPU_CAP_GIB * 1024 ** 3 / torch.cuda.get_device_properties(0).total_memory))
    return g


# ------------------------------------------------------------------ the 104M rows' vectors
class Pop:
    """World rows (storage order, rows.npy) as float32 PCA-768, read in place: segment A (Q3 head + H2 tail) and B (M1's
    pool copy) from the ruler campaign, segment C from this project's regenerated copy (vectors.py; the campaign's copy
    was deleted 2026-11-20). Same reader as ruler_20261109/n1.py Pop."""
    def __init__(self, C=None):
        self.a = np.load(N / 'seg-a-rolepos.npy'); self.b = np.load(N / 'seg-b-m1pos.npy'); self.c = np.load(N / 'seg-c-filepos.npy')
        self.na, self.nb, self.nc = len(self.a), len(self.b), len(self.c); self.n = self.na + self.nb + self.nc; self.dim = D
        self.head = np.load(RULER / 'f/q3/monet-ref19m.f16.npy', mmap_mode='r'); self.tail = np.load(H2 / 'ref-tail.f16.npy', mmap_mode='r'); self.HEAD = len(self.head)
        self.B = np.load(M1 / 'pca768.f16.npy', mmap_mode='r'); self.C = np.load(C or (WORK / 'pca768-c.f16.npy'), mmap_mode='r')

    def _rng(self, store, idx):
        if not len(idx):
            return np.zeros((0, D), np.float32)
        lo, hi = int(idx[0]), int(idx[-1]) + 1
        return np.asarray(store[lo:hi], np.float32)[np.asarray(idx) - lo]

    def _a(self, rp):
        h = rp < self.HEAD; out = []
        if h.any():
            out.append(self._rng(self.head, rp[h]))
        if (~h).any():
            out.append(self._rng(self.tail, rp[~h] - self.HEAD))
        return np.concatenate(out) if len(out) > 1 else out[0]

    def read(self, a, b):
        out = []; na, nab = self.na, self.na + self.nb
        if a < na:
            out.append(self._a(np.asarray(self.a[a:min(b, na)])))
        if b > na and a < nab:
            out.append(self._rng(self.B, np.asarray(self.b[max(a, na) - na:min(b, nab) - na])))
        if b > nab:
            out.append(self._rng(self.C, np.asarray(self.c[max(a, nab) - nab:b - nab])))
        return np.concatenate(out) if len(out) > 1 else out[0]

    def __getitem__(self, idx):
        idx = np.asarray(idx).ravel(); o = np.argsort(idx, kind='stable'); s = idx[o]; out = np.empty((len(idx), D), np.float32)
        na, nab = self.na, self.na + self.nb
        for lo, hi, f in ((0, na, lambda x: self._gather_a(self.a[x])), (na, nab, lambda x: np.asarray(self.B[self.b[x - na]], np.float32)),
                          (nab, self.n, lambda x: np.asarray(self.C[self.c[x - nab]], np.float32))):
            m = (s >= lo) & (s < hi)
            if m.any():
                out[o[m]] = f(s[m])
        return out

    def _gather_a(self, rp):
        out = np.empty((len(rp), D), np.float32); h = rp < self.HEAD
        if h.any():
            out[h] = self.head[rp[h]]
        if (~h).any():
            out[~h] = self.tail[rp[~h] - self.HEAD]
        return out


def global_prov():
    """Thumbnail key of every global MONET row: (shard, local row) in the 128 px store, pool then complement."""
    sh = np.concatenate([np.load(POOL / 'prov_shard_idx.npy'), np.load(COMP / 'prov_shard_idx.npy')])
    lr = np.concatenate([np.load(POOL / 'prov_local_row.npy'), np.load(COMP / 'prov_local_row.npy')])
    assert len(sh) == NALL; return sh, lr
