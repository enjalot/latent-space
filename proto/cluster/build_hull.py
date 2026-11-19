"""Sidecar: each cluster's shrink wrap, as the closed shape its surface is drawn around (animation pages and the breach gallery).

Like real shrink wrap it spans the whole cluster: dents and gaps up to a third of the grid are filled (a closing with a
round probe of radius R = max(1, round(g / 3))), pieces that are still separate are tied together by the shortest
bridges between them (a minimum spanning tree over the pieces, each bridge one cell thick, then smoothed by a closing of
radius 1), and sealed holes are filled. It is not a convex hull: a bent cluster stays bent.

  proto-aux/shapes/<bundle>/hull.bin    4 bytes per cell of the closed shape: u8 x, y, z (in a grid of G = g + 2 * pad,
                                        the cluster's own cells shifted by pad) and u8 1 if the cell is one of its own, else 0
  proto-aux/shapes/<bundle>/hull.json   { clusters: [{ g, G, pad, n, off, radius, pieces, bridges, own }] } in top.json order

Usage: /data2/hunt-lab/cluster/venv/bin/python build_hull.py [bundle ...]
"""
import sys, json
from pathlib import Path
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial.distance import cdist

ROOT = Path('/data2/hunt-lab/cluster'); OUT = ROOT / 'proto-aux' / 'shapes'
S26 = np.ones((3, 3, 3), bool)


def closing(s, R):
    grown = ndi.distance_transform_edt(~s) <= R
    return (ndi.distance_transform_edt(grown) > R) | s


for bundle in sys.argv[1:] or ['world-v2-cleiden65k']:
    top = json.loads((ROOT / bundle / 'top.json').read_text()); index = []; blob = bytearray()
    sj = json.loads((OUT / bundle / 'shapes.json').read_text())['clusters']; sb = np.fromfile(OUT / bundle / 'shapes.bin', 'u1').reshape(-1, 4)
    for c, rec in zip(top['clusters'], sj):
        g = rec['g']; cells = sb[rec['off']:rec['off'] + rec['n'], :3].astype(int)          # the shape's cells (leaves and filled gaps)
        R = max(1, round(g / 3)); pad = R + 2; G = g + 2 * pad
        own = np.zeros((G,) * 3, bool); own[tuple((cells + pad).T)] = True
        s = closing(own, R); lab, k = ndi.label(s, S26); bridges = 0
        if k > 1:                                                     # tie the pieces together along the shortest bridges
            pts = [np.argwhere(lab == i + 1) for i in range(k)]; D = np.full((k, k), np.inf); pair = {}
            for a in range(k):
                for b in range(a + 1, k):
                    d = cdist(pts[a], pts[b]); i, j = np.unravel_index(d.argmin(), d.shape); D[a, b] = D[b, a] = d[i, j]; pair[(a, b)] = (pts[a][i], pts[b][j])
            inside = {0}
            while len(inside) < k:
                a, b = min(((a, b) for a in inside for b in range(k) if b not in inside), key=lambda e: D[e])
                p, q = pair[(min(a, b), max(a, b))]; steps = int(np.abs(q - p).max()) * 2 + 1
                for t in np.linspace(0, 1, steps): s[tuple(np.round(p + (q - p) * t).astype(int))] = True
                inside.add(b); bridges += 1
            s = closing(ndi.binary_dilation(s & ~closing(own, R), ndi.generate_binary_structure(3, 1)) | s, 1)
        s = ndi.binary_fill_holes(s); xyz = np.argwhere(s)
        assert xyz.min() >= 0 and xyz.max() < G and ndi.label(s, S26)[1] == 1, (bundle, c['id'])
        index.append(dict(g=g, G=G, pad=pad, n=len(xyz), off=len(blob) // 4, radius=R, pieces=int(k), bridges=bridges, own=int(len(cells))))
        blob += np.c_[xyz, own[tuple(xyz.T)]].astype('u1').tobytes()
    (OUT / bundle / 'hull.bin').write_bytes(bytes(blob)); (OUT / bundle / 'hull.json').write_text(json.dumps(dict(clusters=index), separators=(',', ':')))
    n = np.array([i['n'] for i in index]); o = np.array([i['own'] for i in index])
    print(bundle, len(index), 'clusters; cells in the closed shape / own cells: median', round(float(np.median(n / o)), 2), 'max', round(float((n / o).max()), 2),
          '; clusters needing bridges', sum(1 for i in index if i['bridges']), '; bytes', len(blob))
