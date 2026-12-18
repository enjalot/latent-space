"""A small raster of cluster ids for a ShuffleSnap grid, for drawing region borders in the viewer when zoomed out.

    python experiments/shufflesnap/cluster_raster.py <tiled grid folder> [--max 1400]

Reads meta.bin (8 bytes per square: q, r int16; cluster id, count uint16), takes one square per f x f block (f the
smallest step that brings the longer side to --max or less) and writes borders-v1/raster.u16 (little-endian uint16, row by
row; 65535 = an empty square) and borders-v1/raster.json ({w, h, f}); when f > 1 also borders-v1/tiles/ (every square). A few megabytes at most; rebuilt in seconds.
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
out = d / 'borders-v1'; out.mkdir(exist_ok=True)
(out / 'raster.u16').write_bytes(cid.tobytes())
info = {'w': int(cid.shape[1]), 'h': int(cid.shape[0]), 'f': f}
if f > 1:
    # every square's cluster, for exact borders close in: tiles of T x T squares with one extra row and column (the
    # neighbours across the tile's right and lower edge), gzip of little-endian uint16
    import gzip
    T = 1024; nx, ny = -(-W // T), -(-H // T); (out / 'tiles').mkdir(exist_ok=True); total = 0
    full = np.where(meta['count'] > 0, meta['cid'], 65535).astype('<u2')
    for ty in range(ny):
        for tx in range(nx):
            t = np.full((T + 1, T + 1), 65535, '<u2'); blk = full[ty * T:ty * T + T + 1, tx * T:tx * T + T + 1]
            t[:blk.shape[0], :blk.shape[1]] = blk
            # past the grid's edge repeat the last row / column, so no border is drawn there
            if blk.shape[0] < T + 1: t[blk.shape[0]:, :] = t[blk.shape[0] - 1, :]
            if blk.shape[1] < T + 1: t[:, blk.shape[1]:] = t[:, blk.shape[1] - 1:blk.shape[1]]
            b = gzip.compress(t.tobytes(), 6); (out / 'tiles' / f'{ty}_{tx}.u16.gz').write_bytes(b); total += len(b)
    info['tiles'] = {'size': T, 'nx': nx, 'ny': ny, 'pattern': 'tiles/{ty}_{tx}.u16.gz'}
    print('  tiles', nx * ny, f'{total / 1e6:.1f} MB')
(out / 'raster.json').write_text(json.dumps(info))
print(d.name, cid.shape, 'f', f, 'clusters', len(np.unique(cid)), 'empty', int((cid == 65535).sum()))
