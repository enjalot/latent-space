"""Shared helpers for the hunt-lab scale substrates (CPU only)."""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, os
from pathlib import Path
import numpy as np

OUT = CFG.scale
GRIDS = [8, 10, 12, 16, 20, 24, 32, 40, 64, 80, 160]


def compute_frame(coords, pct=(0.1, 99.9), pad_frac=0.02):
    """latent-craft rule (lsvoxel/frame.py): per-axis percentile + pad, then cubify."""
    raw = []
    for ax in range(3):
        a0, a1 = np.percentile(coords[:, ax], pct)
        pad = pad_frac * (a1 - a0) or 1.0
        raw += [float(a0 - pad), float(a1 + pad)]
    side = max(raw[1] - raw[0], raw[3] - raw[2], raw[5] - raw[4])
    ext = []
    for ax in range(3):
        c = (raw[2 * ax] + raw[2 * ax + 1]) / 2
        ext += [c - side / 2, c + side / 2]
    return {'extent': ext, 'raw_extent': raw, 'method': 'robust_percentile_cubify',
            'extent_pct': list(pct), 'pad_frac': pad_frac}


def to_unit(coords, frame, step=4_000_000):
    """raw coords -> [0,1]^3 float32, clipped (float64 arithmetic like lsvoxel)."""
    e = frame['extent']
    lo = np.array(e[0::2]); span = np.array(e[1::2]) - lo
    out = np.empty((len(coords), 3), np.float32)
    for s in range(0, len(coords), step):
        u = (np.asarray(coords[s:s + step], np.float64) - lo) / span
        out[s:s + step] = np.clip(u, 0.0, 1.0)
    return out


def cell_ids(unit, G, step=8_000_000):
    """x-fastest linear cell id at resolution G for unit-cube coords."""
    out = np.empty(len(unit), np.int64)
    for s in range(0, len(unit), step):
        # float64 so that c*G matches the lsvoxel binning at the cell edges
        q = np.minimum((np.asarray(unit[s:s + step], np.float64) * G).astype(np.int64), G - 1)
        out[s:s + step] = q[:, 0] + G * (q[:, 1] + G * q[:, 2])
    return out


def gini(counts):
    c = np.sort(np.asarray(counts, np.float64))
    n = len(c)
    if n == 0 or c.sum() == 0:
        return 0.0
    return float((2 * np.arange(1, n + 1) - n - 1).dot(c) / (n * c.sum()))


def occupancy_stats(counts_occupied, G, thresh=10):
    c = np.asarray(counts_occupied)
    n = int(c.sum())
    small = c < thresh
    return {
        'G': G, 'cells_total': G ** 3, 'occupied': int(len(c)),
        'occupied_frac': len(c) / G ** 3, 'points': n,
        'min': int(c.min()), 'median': float(np.median(c)), 'mean': float(c.mean()),
        'p90': float(np.percentile(c, 90)), 'p99': float(np.percentile(c, 99)), 'max': int(c.max()),
        'cells_lt10_share': float(small.mean()), 'points_in_lt10_share': float(c[small].sum() / n),
        'cells_ge10': int((~small).sum()),
        'gini_occupied': gini(c),
        'largest_cell_point_share': float(c.max() / n),
    }


def occupancy_from_ids(ids, G):
    _, counts = np.unique(ids, return_counts=True)
    return occupancy_stats(counts, G)


def save(dirname, name, arr):
    d = OUT / dirname; d.mkdir(parents=True, exist_ok=True)
    tmp = d / (name + '.tmp.npy')
    np.save(tmp, arr); os.replace(tmp, d / name)
    return str(d / name)


def write_json(path, obj):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(obj, indent=1)); os.replace(tmp, path)
