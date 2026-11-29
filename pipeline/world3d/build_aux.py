"""Sidecar data for the cluster prototype (does not touch the world bundles).

  <cluster>/proto-aux/<bundle>/refs/<id>.bin   per cluster, in the order of clusters/<id>.bin:
        u32 off[n]  u16 len[n]  u8 shard[n]  u8 subset[n]     (little-endian, 8 bytes per image)
        -> the image's 256 px WebP is bytes [off, off+len) of thumbs/bl/<SUBSETS[subset]>/<shard:05d>.blob
  visualizer/world3d/targets.json   the grid prototype's 12 hunt rows located in every cluster bundle
        { bundle: [{ row, cluster, leaf, index, onTile, leafCount, subset, shard, off, len }] }   index = position in clusters/<cluster>.bin

Usage: <python> build_aux.py
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, os, sys
from pathlib import Path
import numpy as np

RELEASE = CFG.bl_release
PACK = RELEASE / 'chunks/bl-siglip2-160-stream-20260907a'
SUBSETS = ['covers', 'medium', 'embellishments', 'plates']
ROOT = CFG.cluster; AUX = ROOT / 'proto-aux'
HERE = Path(__file__).resolve().parent; REPO = HERE.parents[1]
VIEWER = REPO / 'visualizer' / 'world3d'      # targets.json is read by the page, so it is written beside it
BUNDLES = sys.argv[1:] or ['world-v1', 'world-v1-leiden', 'world-v1-alt', 'world-v1-cleiden', 'world-v1-cleiden-umap', 'world-v1-cleiden-blend', 'world-v1-cleiden-refine', 'world-v2-cleiden65k']   # name bundles on the command line to build only those

points = np.memmap(PACK / 'point_index.bin', dtype=np.dtype([('subset', 'u1'), ('pad', 'u1'), ('thumb', '<u4'), ('pad2', '<u2')]), mode='r')
offsets = {i: np.memmap(RELEASE / 'thumbs/bl' / n / 'offsets.bin', dtype='<u4', mode='r').reshape(-1, 2) for i, n in enumerate(SUBSETS)}
shard_rows = json.loads((RELEASE / 'thumbs/bl/manifest.json').read_text())['shard_rows']
grid_targets = json.loads((REPO / 'experiments' / 'grid' / 'targets.json').read_text())
rows_wanted = [t['row'] for t in next(iter(grid_targets.values()))]

targets = {}
for bundle in BUNDLES:
    top = json.loads((ROOT / bundle / 'top.json').read_text())
    out = AUX / bundle / 'refs'; out.mkdir(parents=True, exist_ok=True)
    found = {}; total = 0
    for c in top['clusters']:
        meta = json.loads((ROOT / bundle / c['interior']['meta']).read_text()); n = meta['count']
        rows = np.fromfile(ROOT / bundle / c['interior']['bin'], dtype='<u4', count=n)
        p = points[rows]; subset = p['subset'].astype('u1'); thumb = p['thumb'].astype(np.int64)
        off = np.zeros(n, '<u4'); ln = np.zeros(n, '<u4')
        for s in range(4):
            m = subset == s
            if m.any(): o = offsets[s][thumb[m]]; off[m] = o[:, 0]; ln[m] = o[:, 1]
        assert ln.max() < 65536 and (thumb // shard_rows).max() < 256
        with open(out / f"{c['id']}.bin", 'wb') as f:
            f.write(off.tobytes()); f.write(ln.astype('<u2').tobytes()); f.write((thumb // shard_rows).astype('u1').tobytes()); f.write(subset.tobytes())
        total += n
        for r in rows_wanted:
            hit = np.where(rows == r)[0]
            if len(hit):
                i = int(hit[0])
                for l, leaf in enumerate(meta['leaves']):
                    if leaf['start'] <= i < leaf['start'] + leaf['count']:
                        found[r] = dict(row=r, cluster=c['id'], leaf=l, index=i, onTile=i in leaf['sample'], leafCount=leaf['count'],
                                        subset=int(subset[i]), shard=int(thumb[i] // shard_rows), off=int(off[i]), len=int(ln[i])); break
    assert total == top['n'], (total, top['n'])
    targets[bundle] = [found[r] for r in rows_wanted]
    print(bundle, 'refs for', total, 'images;', [(t['cluster'], t['leaf'], t['onTile']) for t in targets[bundle]])
(VIEWER / 'targets.json').write_text(json.dumps(targets, indent=1))
link = AUX / 'thumbs'
if not link.exists(): os.symlink(RELEASE / 'thumbs', link)
(AUX / 'README.md').write_text(f"""# proto-aux — sidecar data for the cluster prototype

Made by `pipeline/world3d/build_aux.py` (cluster-proto agent). Served at `{CFG.lan_data}/cluster/proto-aux/`.
Nothing here changes the world bundles (`../world-v1*`); it only lets a browser fetch one full 256 px BL thumbnail by HTTP range.

| path | what |
| --- | --- |
| `<bundle>/refs/<id>.bin` | per cluster, same order as the bundle's `clusters/<id>.bin`: `u32 off[n]`, `u16 len[n]`, `u8 shard[n]`, `u8 subset[n]` (little-endian, 8 bytes per image) |
| `thumbs` | symlink to the BL release thumbnails (`{CFG.bl_release}/thumbs`) |

Image i of a cluster is bytes `[off, off+len)` of `thumbs/bl/<subset name>/<shard as 5 digits>.blob`, subset names in order
`covers, medium, embellishments, plates`. Total 8.6 MB per bundle (1,080,814 x 8 bytes).
""")
