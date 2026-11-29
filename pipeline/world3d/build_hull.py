"""Sidecar: each cluster's shrink wrap, as the closed shape its surface is drawn around (animation pages and the breach gallery).

Like real shrink wrap it spans the whole cluster: dents and gaps up to a third of the grid are filled (a closing with a
round probe of radius R = max(1, round(g / 3))), pieces that are still separate are tied together by the shortest
bridges between them (a minimum spanning tree over the pieces, each bridge one cell thick, then smoothed by a closing of
radius 1), and sealed holes are filled. It is not a convex hull: a bent cluster stays bent.

  proto-aux/shapes/<bundle>/hull.bin    4 bytes per cell of the closed shape: u8 x, y, z (in a grid of G = g + 2 * pad,
                                        the cluster's own cells shifted by pad) and u8 1 if the cell is one of its own, else 0
  proto-aux/shapes/<bundle>/hull.json   { clusters: [{ g, G, pad, n, off, radius, pieces, bridges, own }] } in top.json order

  proto-aux/shapes/<bundle>/wrap2.bin   the prototype's shells, 4 bytes per cell (x, y, z, light: the fullest leaf within 3 cells,
                                        1..255): per cluster first the TIGHT shell, the closed shape's own outer cells in a
                                        grid of g + 2 (pad 1), whose outward faces are what you see from outside; then the
                                        ROOM shell, a one-cell skin two cubes off the closed shape in a grid of g + 8 (pad 4),
                                        the glass wall once you are inside
  proto-aux/shapes/<bundle>/wrap2.json  { room: 2, clusters: [{ g, n, t: { G, pad, n, off }, r: { G, pad, n, off } }] }

Usage: <python> build_hull.py [bundle ...]
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import sys, json
from pathlib import Path
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial.distance import cdist

ROOT = CFG.cluster; OUT = ROOT / 'proto-aux' / 'shapes'
S26 = np.ones((3, 3, 3), bool)
ROOM = 2          # how many cubes off the closed shape the prototype's inside wall sits


def closing(s, R):
    grown = ndi.distance_transform_edt(~s) <= R
    return (ndi.distance_transform_edt(grown) > R) | s


for bundle in [a for a in sys.argv[1:] if not a.startswith('--')] or ['world-v2-cleiden65k']:
    top = json.loads((ROOT / bundle / 'top.json').read_text()); index = []; blob = bytearray(); index2 = []; blob2 = bytearray()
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
        # the prototype's two shells for this cluster (wrap2): what is drawn from outside, and the room you are in once inside
        base = np.zeros((g + 8,) * 3, bool); base[tuple((xyz - pad + 4).T)] = True                       # the closed shape with 4 cells of margin
        full = np.zeros((g + 8,) * 3); full[tuple((cells + 4).T)] = sb[rec['off']:rec['off'] + rec['n'], 3]; near = ndi.maximum_filter(full, size=7)
        edge = np.argwhere(base & ~ndi.binary_erosion(base, ndi.generate_binary_structure(3, 1)))        # tight: the closed shape's own outer cells
        grown = ndi.binary_fill_holes(ndi.binary_dilation(base, S26, iterations=ROOM)); skin = np.argwhere(ndi.binary_dilation(grown, S26) & ~grown)   # room: one cell of skin, ROOM cubes off
        assert skin.min() >= 0 and skin.max() < g + 8
        t_rec = np.c_[edge - 3, np.clip(near[tuple(edge.T)], 1, 255)].astype('u1'); r_rec = np.c_[skin, near[tuple(skin.T)]].astype('u1')      # tight grid: g + 2 (pad 1); room grid: g + 8 (pad 4)
        index2.append(dict(g=g, n=int(rec['n']), t=dict(G=g + 2, pad=1, n=len(t_rec), off=len(blob2) // 4), r=dict(G=g + 8, pad=4, n=len(r_rec), off=(len(blob2) + t_rec.nbytes) // 4)))
        blob2 += t_rec.tobytes() + r_rec.tobytes()
    (OUT / bundle / 'wrap2.bin').write_bytes(bytes(blob2)); (OUT / bundle / 'wrap2.json').write_text(json.dumps(dict(room=ROOM, clusters=index2), separators=(',', ':')))
    (OUT / bundle / 'hull.bin').write_bytes(bytes(blob)); (OUT / bundle / 'hull.json').write_text(json.dumps(dict(clusters=index), separators=(',', ':')))
    n = np.array([i['n'] for i in index]); o = np.array([i['own'] for i in index])
    if '--quiet' not in sys.argv: print(bundle, len(index), 'clusters; cells in the closed shape / own cells: median', round(float(np.median(n / o)), 2), 'max', round(float((n / o).max()), 2),
          '; clusters needing bridges', sum(1 for i in index if i['bridges']), '; bytes', len(blob))
