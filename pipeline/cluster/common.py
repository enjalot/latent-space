"""Shared readers + metrics for the cluster track (BL 1.08M SigLIP2).

Paths are read-only except WORK (/data2/hunt-lab/cluster). CPU only.
Run everything with /data2/hunt-lab/cluster/venv/bin/python (see README).
"""
import os
os.environ.setdefault('OMP_NUM_THREADS', '12')
os.environ.setdefault('NUMBA_NUM_THREADS', '12')
import io
import json
from pathlib import Path
import numpy as np

ROOT = Path('/data2/hunt-lab/cluster')
WORK = ROOT / 'work'
FIG = ROOT / 'figures'
LAB = Path('/home/enjalot/code/latent-hunt-lab')
STUDY = LAB / 'studies/cluster'
GALLERY = Path('/home/enjalot/.agent/hunt-lab/cluster-gallery')
SOURCE = Path('/data/latent-basemap/substrates/bl-siglip2-1m/substrate.f16.npy')
RELEASE = Path('/data/latent-craft/releases/bl-20260907a')
PACK = RELEASE / 'chunks/bl-siglip2-160-stream-20260907a'
COORDS3D = Path('/data2/hunt-lab/scale/bl-1m/coords3d.f32.npy')  # N x 3 in [0,1]^3 (scale agent)
TEXT_MODEL = Path('/data/latent-craft/experiments/bl-search-20260907b/text-model')
SUBSETS = ['covers', 'medium', 'embellishments', 'plates']
N = 1_080_814
SEED = 20261111


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)


def load_z(d=128):
    """De-coned, PCA-reduced, renormalised vectors (N x d float32)."""
    z = np.load(WORK / 'z128.f32.npy', mmap_mode='r')
    if d == 128:
        return np.ascontiguousarray(z)
    return unit(np.ascontiguousarray(z[:, :d])).astype(np.float32)


def load_full():
    """Mean-centred, renormalised full 1152-d vectors as float16 memmap."""
    return np.load(WORK / 'xc.f16.npy', mmap_mode='r')


def load_coords():
    return np.load(COORDS3D)


def load_eval():
    """20K query rows + their exact 15-NN in the full centred 1152-d space."""
    e = np.load(WORK / 'eval20k.npz')
    return e['rows'], e['knn_full'], e['knn_z128']


class Thumbs:
    """BL 256px WebP thumbnails by substrate row (copied from the game's readers)."""

    def __init__(self):
        self.points = np.memmap(PACK / 'point_index.bin', dtype=np.dtype(
            [('subset', 'u1'), ('pad', 'u1'), ('thumb', '<u4'), ('pad2', '<u2')]), mode='r')
        self.offsets = {s: np.memmap(RELEASE / 'thumbs/bl' / s / 'offsets.bin', dtype='<u4', mode='r').reshape(-1, 2)
                        for s in SUBSETS}
        self.files = {}

    def locate(self, row):
        p = self.points[row]
        s = SUBSETS[int(p['subset'])]
        t = int(p['thumb'])
        off, size = self.offsets[s][t]
        return s, t, int(off), int(size)

    def bytes(self, row):
        s, t, off, size = self.locate(int(row))
        path = RELEASE / 'thumbs/bl' / s / f'{t // 2048:05d}.blob'
        f = self.files.get(path)
        if f is None:
            f = self.files[path] = path.open('rb')
        f.seek(off)
        return f.read(size)

    def image(self, row, size=None):
        from PIL import Image
        im = Image.open(io.BytesIO(self.bytes(row))).convert('RGB')
        if size:
            im = cover(im, size)
        return im


def cover(im, size):
    """Centre-crop to a square of `size` px."""
    from PIL import Image
    w, h = im.size
    s = min(w, h)
    im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
    return im.resize((size, size), Image.Resampling.LANCZOS)


def sheet(thumbs, rows, cols, cell=96, pad=2, bg='#14171f'):
    from PIL import Image
    n = len(rows)
    r = (n + cols - 1) // cols
    out = Image.new('RGB', (cols * (cell + pad) + pad, r * (cell + pad) + pad), bg)
    for i, row in enumerate(rows):
        out.paste(thumbs.image(row, cell), (pad + (i % cols) * (cell + pad), pad + (i // cols) * (cell + pad)))
    return out


# ---------------------------------------------------------------- metrics

def gini(sizes):
    s = np.sort(np.asarray(sizes, dtype=np.float64))
    n = len(s)
    if n == 0 or s.sum() == 0:
        return 0.0
    return float((2 * np.arange(1, n + 1) - n - 1).dot(s) / (n * s.sum()))


def size_stats(labels):
    lab = labels[labels >= 0]
    sizes = np.bincount(lab)
    sizes = sizes[sizes > 0]
    return {'k': int(len(sizes)), 'min': int(sizes.min()), 'p10': int(np.percentile(sizes, 10)),
            'median': int(np.median(sizes)), 'p90': int(np.percentile(sizes, 90)), 'max': int(sizes.max()),
            'mean': float(sizes.mean()), 'gini': round(gini(sizes), 4),
            'maxOverMedian': round(float(sizes.max() / np.median(sizes)), 2),
            'noiseShare': round(float((labels < 0).mean()), 4),
            'under1000': int((sizes < 1000).sum()), 'over20000': int((sizes > 20000).sum())}


def centroids_of(z, labels, k=None):
    k = int(labels.max()) + 1 if k is None else k
    c = np.zeros((k, z.shape[1]), dtype=np.float64)
    m = labels >= 0
    np.add.at(c, labels[m], z[m])
    return unit(c).astype(np.float32)


def cohesion(z, labels, cent=None):
    """Mean cosine of assigned points to their own (unit) centroid, + per-cluster values."""
    cent = centroids_of(z, labels) if cent is None else cent
    m = labels >= 0
    sim = np.einsum('ij,ij->i', z[m], cent[labels[m]])
    per = np.bincount(labels[m], weights=sim, minlength=len(cent)) / np.maximum(np.bincount(labels[m], minlength=len(cent)), 1)
    return float(sim.mean()), per


def neighbour_preservation(labels, rows, knn):
    """Share of a query's true kNN that carry the query's label. Noise (-1) never matches.
    Returns (over all queries, over assigned queries only)."""
    lq = labels[rows]
    ln = labels[knn]
    same = (ln == lq[:, None]) & (lq[:, None] >= 0)
    assigned = lq >= 0
    return float(same.mean()), float(same[assigned].mean()) if assigned.any() else 0.0


def relabel_by_size(labels):
    """Cluster ids sorted by size descending; noise stays -1."""
    out = labels.copy()
    m = labels >= 0
    sizes = np.bincount(labels[m])
    order = np.argsort(-sizes, kind='stable')
    remap = np.empty(len(sizes), dtype=np.int64)
    remap[order] = np.arange(len(sizes))
    out[m] = remap[labels[m]]
    # drop empty ids
    k = int((sizes > 0).sum())
    out[out >= k] = -1
    return out.astype(np.int32)


def dump(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, separators=(',', ':')) + '\n')
    print('wrote', path, Path(path).stat().st_size, 'bytes', flush=True)
