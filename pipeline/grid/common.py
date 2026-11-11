"""Shared loaders/helpers for Track GRID studies (BL 1.08M, SigLIP2).

Run everything with the read-only env that already has umap 0.6 / sklearn / PIL:
  /data/latent-basemap/umap06dev-env/bin/python pipeline/grid/<script>.py
"""
import io, json, os
from pathlib import Path
import numpy as np

OUT = Path('/data2/hunt-lab/grid')
PREP = OUT / 'prep'
LAYOUTS = OUT / 'layouts'
RESULTS = OUT / 'results'
FIG = OUT / 'figures'
LAB = Path('/home/enjalot/code/latent-hunt-lab')
STUDY = LAB / 'studies/grid'
SOURCE = Path('/data/latent-basemap/substrates/bl-siglip2-1m/substrate.f16.npy')
RELEASE = Path('/data/latent-craft/releases/bl-20260907a')
PACK = RELEASE / 'chunks/bl-siglip2-160-stream-20260907a'
OLD3D = Path('/data/latent-scope-3d/umap/bl/umap-001/coords3d.npy')
SUBSETS = ['covers', 'medium', 'embellishments', 'plates']
N = 1080814


def pca():
    """(N,96) f32, mean-centred + renormalised SigLIP2 -> PCA96 -> unit rows."""
    return np.load(PREP / 'bl_pca96.f32.npy', mmap_mode='r')


def gt():
    """exact cosine kNN (full 1152-d centred space) for a 20K row sample."""
    return np.load(PREP / 'gt_queries.npy'), np.load(PREP / 'gt_knn.npy')


def layout(name):
    if name == 'old':
        return np.load(OLD3D).astype(np.float32)
    return np.load(LAYOUTS / f'{name}.f32.npy')


def old_voxels():
    """Existing game world: per-row (x,y,z) voxel index on the 160^3 grid."""
    v = np.memmap(PACK / 'row_to_voxel.bin', dtype=np.dtype([('chunk', '<u4'), ('local', '<u2'), ('pad', '<u2')]), mode='r')
    c = v['chunk'].astype(np.int64); l = v['local'].astype(np.int64)
    cx, cy, cz = c % 10, (c // 10) % 10, c // 100
    lx, ly, lz = l % 16, (l // 16) % 16, l // 256
    return np.stack([cx * 16 + lx, cy * 16 + ly, cz * 16 + lz], 1)


def robust_frame(xyz, pct=(0.1, 99.9), pad=0.02, cubify=True):
    """Same framing idea as the release (robust_percentile_cubify): returns lo, hi per axis."""
    lo = np.percentile(xyz, pct[0], axis=0); hi = np.percentile(xyz, pct[1], axis=0)
    span = hi - lo
    lo = lo - pad * span; hi = hi + pad * span
    if cubify:
        s = (hi - lo).max(); mid = (hi + lo) / 2
        lo = mid - s / 2; hi = mid + s / 2
    return lo.astype(np.float64), hi.astype(np.float64)


def grid_index(xyz, G, mode='uniform', frame=None):
    """Bin points into a G (int or 3-tuple) grid. mode: 'uniform' (cubified robust frame),
    'tight' (per-axis robust frame, i.e. anisotropic cell shape), 'quantile' (equal-mass edges per axis).
    Returns ijk (N,3) int16 and the per-axis edges list."""
    Gs = (G, G, G) if np.isscalar(G) else tuple(G)
    ijk = np.empty((len(xyz), 3), np.int16); edges = []
    if mode == 'quantile':
        for a in range(3):
            e = np.quantile(xyz[:, a], np.linspace(0, 1, Gs[a] + 1))
            ijk[:, a] = np.clip(np.searchsorted(e, xyz[:, a], side='right') - 1, 0, Gs[a] - 1)
            edges.append(e)
        return ijk, edges
    lo, hi = frame if frame is not None else robust_frame(xyz, cubify=(mode == 'uniform'))
    for a in range(3):
        e = np.linspace(lo[a], hi[a], Gs[a] + 1)
        ijk[:, a] = np.clip(np.floor((xyz[:, a] - lo[a]) / (hi[a] - lo[a]) * Gs[a]), 0, Gs[a] - 1)
        edges.append(e)
    return ijk, edges


def flat(ijk, G):
    Gs = (G, G, G) if np.isscalar(G) else tuple(G)
    return (ijk[:, 0].astype(np.int64) * Gs[1] + ijk[:, 1]) * Gs[2] + ijk[:, 2]


class Thumbs:
    """BL thumbnail bytes by source row (copy of the game's reader)."""
    def __init__(self):
        self.points = np.memmap(PACK / 'point_index.bin', dtype=np.dtype([('subset', 'u1'), ('pad', 'u1'), ('thumb', '<u4'), ('pad2', '<u2')]), mode='r')
        self.offsets = {n: np.memmap(RELEASE / 'thumbs/bl' / n / 'offsets.bin', dtype='<u4', mode='r').reshape(-1, 2) for n in SUBSETS}
        self.files = {}

    def bytes(self, row):
        p = self.points[row]; sub = SUBSETS[int(p['subset'])]; t = int(p['thumb'])
        off, size = self.offsets[sub][t]
        key = (sub, t // 2048)
        if key not in self.files:
            if len(self.files) >= 48:  # bounded handle cache (workers share a 1024-fd limit)
                self.files.pop(next(iter(self.files))).close()
            self.files[key] = (RELEASE / 'thumbs/bl' / sub / f'{t // 2048:05d}.blob').open('rb')
        f = self.files[key]; f.seek(int(off))
        return f.read(int(size))

    def image(self, row):
        from PIL import Image
        return Image.open(io.BytesIO(self.bytes(row))).convert('RGB')

    def square(self, row, px):
        """centre-cropped square thumbnail at px."""
        from PIL import Image, ImageOps
        return ImageOps.fit(self.image(row), (px, px), Image.Resampling.LANCZOS)


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, separators=(',', ':')) + '\n')


def r(x, n=4):
    return round(float(x), n)
