"""A small raster of cluster ids for a ShuffleSnap grid, for drawing region borders in the viewer when zoomed out.

    python experiments/shufflesnap/cluster_raster.py <tiled grid folder> [--max 1400]

Reads meta.bin (8 bytes per square: q, r int16; cluster id, count uint16), takes one square per f x f block (f the
smallest step that brings the longer side to --max or less) and writes cluster-raster.u16 (little-endian uint16, row by
row; 65535 = an empty square) and cluster-raster.json ({w, h, f}). A few megabytes at most; rebuilt in seconds.
"""
import argparse, json, pathlib
import numpy as np

ap = argparse.ArgumentParser(); ap.add_argument('grid'); ap.add_argument('--max', type=int, default=1400)
a = ap.parse_args(); d = pathlib.Path(a.grid); m = json.loads((d / 'manifest.json').read_text())
W, H = m['gridW'], m['gridH']
meta = np.memmap(d / 'meta.bin', dtype=np.dtype([('q', '<i2'), ('r', '<i2'), ('cid', '<u2'), ('count', '<u2')]), mode='r', shape=(H, W))
f = max(1, -(-max(W, H) // a.max))
sub = meta[f // 2::f, f // 2::f]
cid = np.where(sub['count'] > 0, sub['cid'], 65535).astype('<u2')
(d / 'cluster-raster.u16').write_bytes(cid.tobytes())
(d / 'cluster-raster.json').write_text(json.dumps({'w': int(cid.shape[1]), 'h': int(cid.shape[0]), 'f': f}))
print(d.name, cid.shape, 'f', f, 'clusters', len(np.unique(cid)), 'empty', int((cid == 65535).sum()))
