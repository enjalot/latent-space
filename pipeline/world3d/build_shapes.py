"""Sidecar for the cluster prototype's voxel shapes ("metacubes"): the outside of a cluster is the set of cells
its interior occupies, so the shape evokes what is inside and the leaves fill it exactly once you are in.

  <cluster>/proto-aux/shapes/<bundle>/shapes.json   { clusters: [{ g, n, off }] } in top.json order
  <cluster>/proto-aux/shapes/<bundle>/shapes.bin    4 bytes per voxel: u8 x, y, z (cell of the cluster's
        g^3 interior grid) and u8 full: 1..255 = the leaf's image count scaled to the cluster's 95th-percentile leaf,
        0 = a gap filled in (an empty cell with at least 14 of its 26 neighbours occupied)

  .../shapes.json also has per cluster  w: { G, n, off, pad }  and  wrap.bin (same 4-byte records) is the
        shrinkwrapped shell: the leaves are closed (dilate then erode, 6-connected, smallest radius that leaves one
        piece), holes filled, grown by two cells of air, and the shell is the one-cell skin around that. Cells are in a
        grid of G = g + 2*pad with the leaves offset by pad; full = the fullest leaf within 3 cells (0 = none near).

Usage: <python> build_shapes.py
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import sys, json
from pathlib import Path
import numpy as np
from scipy import ndimage as ndi

ROOT = CFG.cluster; OUT = ROOT / 'proto-aux' / 'shapes'
BUNDLES = sys.argv[1:] or ['world-v1', 'world-v1-leiden', 'world-v1-alt', 'world-v1-cleiden', 'world-v1-cleiden-umap', 'world-v1-cleiden-blend', 'world-v1-cleiden-refine', 'world-v2-cleiden65k']   # name bundles on the command line to build only those
for bundle in BUNDLES:
    top = json.loads((ROOT / bundle / 'top.json').read_text()); out = OUT / bundle; out.mkdir(parents=True, exist_ok=True)
    index = []; blob = bytearray(); filled = 0; wblob = bytearray(); PAD = 3; S6 = ndi.generate_binary_structure(3, 1); S26 = np.ones((3, 3, 3), bool)
    for c in top['clusters']:
        meta = json.loads((ROOT / bundle / c['interior']['meta']).read_text()); g = meta['grid']
        cells = np.array([l['cell'] for l in meta['leaves']], int).reshape(-1, 3); cnt = np.array([l['count'] for l in meta['leaves']], float)
        occ = np.zeros((g + 2,) * 3, bool); occ[tuple((cells + 1).T)] = True
        nb = sum(np.roll(occ, (a, b, d), (0, 1, 2)) for a in (-1, 0, 1) for b in (-1, 0, 1) for d in (-1, 0, 1)) - occ
        gap = np.argwhere(~occ[1:-1, 1:-1, 1:-1] & (nb[1:-1, 1:-1, 1:-1] >= 14))
        ref = max(1.0, np.quantile(cnt, .95)); full = np.clip(np.round(255 * cnt / ref), 1, 255)
        rec = np.r_[np.c_[cells, full], np.c_[gap, np.zeros(len(gap))]].astype('u1')
        G = g + 2 * PAD; big = np.zeros((G + 2 * g,) * 3, bool); o = PAD + g                 # extra margin so closing never meets a border
        big[tuple((cells + o).T)] = True; closed = big
        for r in range(1, g + 1):
            closed = ndi.binary_erosion(ndi.binary_dilation(big, S6, iterations=r), S6, iterations=r) | big
            if ndi.label(closed, S6)[1] == 1: break
        solid = ndi.binary_dilation(ndi.binary_fill_holes(closed), S26, iterations=2)       # two cells of air around the leaves
        skin = (ndi.binary_dilation(solid, S6) & ~solid)[g:g + G, g:g + G, g:g + G]
        dens = np.zeros((G,) * 3); dens[tuple((cells + PAD).T)] = full
        near = ndi.maximum_filter(dens, size=7)
        sk = np.argwhere(skin); wrec = np.c_[sk, near[tuple(sk.T)]].astype('u1')
        index.append(dict(g=g, n=len(rec), off=len(blob) // 4, w=dict(G=G, n=len(wrec), off=len(wblob) // 4, pad=PAD, closing=r)))
        blob += rec.tobytes(); wblob += wrec.tobytes(); filled += len(gap)
    (out / 'wrap.bin').write_bytes(bytes(wblob)); (out / 'shapes.bin').write_bytes(bytes(blob)); (out / 'shapes.json').write_text(json.dumps(dict(clusters=index), separators=(',', ':')))
    print(bundle, 'shell voxels', len(wblob) // 4, 'closing radius median/max', int(np.median([i['w']['closing'] for i in index])), max(i['w']['closing'] for i in index), 'voxels', len(blob) // 4, 'of which filled gaps', filled, 'bytes', len(blob))
