"""Sidecar for the cluster prototype's voxel shapes ("metacubes"): the outside of a cluster is the set of cells
its interior occupies, so the shape evokes what is inside and the leaves fill it exactly once you are in.

  /data2/hunt-lab/cluster/proto-aux/shapes/<bundle>/shapes.json   { clusters: [{ g, n, off }] } in top.json order
  /data2/hunt-lab/cluster/proto-aux/shapes/<bundle>/shapes.bin    4 bytes per voxel: u8 x, y, z (cell of the cluster's
        g^3 interior grid) and u8 full: 1..255 = the leaf's image count scaled to the cluster's 95th-percentile leaf,
        0 = a gap filled in (an empty cell with at least 14 of its 26 neighbours occupied)

Usage: /data2/hunt-lab/cluster/venv/bin/python build_shapes.py
"""
import json
from pathlib import Path
import numpy as np

ROOT = Path('/data2/hunt-lab/cluster'); OUT = ROOT / 'proto-aux' / 'shapes'
BUNDLES = ['world-v1', 'world-v1-leiden', 'world-v1-alt', 'world-v1-cleiden', 'world-v1-cleiden-umap', 'world-v1-cleiden-blend', 'world-v1-cleiden-refine']
for bundle in BUNDLES:
    top = json.loads((ROOT / bundle / 'top.json').read_text()); out = OUT / bundle; out.mkdir(parents=True, exist_ok=True)
    index = []; blob = bytearray(); filled = 0
    for c in top['clusters']:
        meta = json.loads((ROOT / bundle / c['interior']['meta']).read_text()); g = meta['grid']
        cells = np.array([l['cell'] for l in meta['leaves']], int).reshape(-1, 3); cnt = np.array([l['count'] for l in meta['leaves']], float)
        occ = np.zeros((g + 2,) * 3, bool); occ[tuple((cells + 1).T)] = True
        nb = sum(np.roll(occ, (a, b, d), (0, 1, 2)) for a in (-1, 0, 1) for b in (-1, 0, 1) for d in (-1, 0, 1)) - occ
        gap = np.argwhere(~occ[1:-1, 1:-1, 1:-1] & (nb[1:-1, 1:-1, 1:-1] >= 14))
        ref = max(1.0, np.quantile(cnt, .95)); full = np.clip(np.round(255 * cnt / ref), 1, 255)
        rec = np.r_[np.c_[cells, full], np.c_[gap, np.zeros(len(gap))]].astype('u1')
        index.append(dict(g=g, n=len(rec), off=len(blob) // 4)); blob += rec.tobytes(); filled += len(gap)
    (out / 'shapes.bin').write_bytes(bytes(blob)); (out / 'shapes.json').write_text(json.dumps(dict(clusters=index), separators=(',', ':')))
    print(bundle, 'voxels', len(blob) // 4, 'of which filled gaps', filled, 'bytes', len(blob))
