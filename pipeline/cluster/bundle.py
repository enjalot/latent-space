"""World bundle top level: top.json, per-cluster mosaics, the single top atlas.

  python bundle.py <labels-name> --world DIR --layout force [--motes-from K] [--title ...]

Needs (run first): layout.py <name>, sheets.py <name>, interior.py <name> --world DIR.
"""
import argparse
import numpy as np
from PIL import Image
from common import *
from sheets import fps

MOSAIC_GRID, MOSAIC_TILE = 8, 64       # per-cluster mosaic: 8x8 x 64px = 512px
TOP_GRID, TOP_TILE, TOP_SIDE = 4, 32, 16   # top atlas: each cluster 4x4 x 32px = 128px, 16 per side


def oklch(L, C, h):
    a, b = C * np.cos(h), C * np.sin(h)
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = np.array([4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
                    -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
                    -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_])
    rgb = np.clip(rgb, 0, 1)
    rgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
    return '#' + ''.join(f'{int(round(v * 255)):02x}' for v in rgb)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('--world', required=True)
    ap.add_argument('--layout', default='force')
    ap.add_argument('--motes-from', type=int, default=None, help='cluster ids >= this are wilderness motes')
    ap.add_argument('--method', default='')
    a = ap.parse_args()
    world = Path(a.world)
    (world / 'mosaic').mkdir(parents=True, exist_ok=True)
    labels = np.load(WORK / 'labels' / f'{a.name}.i32.npy')
    z = load_z(128)
    k = int(labels.max()) + 1
    lay = json.loads((STUDY / f'layout-{a.name}.json').read_text())
    geo = lay['geometry'][a.layout]
    sh = {c['id']: c for c in json.loads((STUDY / f'sheets-{a.name}.json').read_text())['clusters']}
    inter = {c['id']: c for c in json.loads((STUDY / f'interiors-{a.name}.json').read_text())['clusters']}
    cent = centroids_of(z, labels, k)
    pos = np.array(geo['pos'])
    th = Thumbs()
    rng = np.random.default_rng(SEED)
    order = np.argsort(labels, kind='stable')
    bounds = np.searchsorted(labels[order], np.arange(k + 1))

    # colour: hue from the angle around the vertical axis of a fresh centroid UMAP-like frame (the layout itself),
    # lightness from height, so neighbouring clusters share a hue family
    ang = np.arctan2(pos[:, 2], pos[:, 0])
    hgt = (pos[:, 1] - pos[:, 1].min()) / max(np.ptp(pos[:, 1]), 1e-9)
    colors = [oklch(0.60 + 0.20 * hgt[c], 0.11, ang[c]) for c in range(k)]

    top = Image.new('RGB', (TOP_SIDE * TOP_GRID * TOP_TILE, ((k + TOP_SIDE - 1) // TOP_SIDE) * TOP_GRID * TOP_TILE), '#000000')
    clusters = []
    for c in range(k):
        members = order[bounds[c]:bounds[c + 1]]
        sims = z[members] @ cent[c]
        o = np.argsort(-sims)
        core = o[:max(64, int(len(o) * 0.75))]
        if len(core) > 4000:
            core = np.concatenate([core[:1], rng.choice(core[1:], 3999, replace=False)])
        reps64 = members[core[fps(z[members[core]], 0, min(64, len(core)))]]
        if len(reps64) < 64:
            reps64 = np.resize(reps64, 64)
        mos = Image.new('RGB', (MOSAIC_GRID * MOSAIC_TILE,) * 2)
        for i, r in enumerate(reps64):
            mos.paste(th.image(r, MOSAIC_TILE), ((i % MOSAIC_GRID) * MOSAIC_TILE, (i // MOSAIC_GRID) * MOSAIC_TILE))
        mos.save(world / 'mosaic' / f'{c}.webp', 'WEBP', quality=75, method=4)
        cell = Image.new('RGB', (TOP_GRID * TOP_TILE,) * 2)
        for i, r in enumerate(reps64[:16]):
            cell.paste(th.image(r, TOP_TILE), ((i % TOP_GRID) * TOP_TILE, (i // TOP_GRID) * TOP_TILE))
        top.paste(cell, ((c % TOP_SIDE) * TOP_GRID * TOP_TILE, (c // TOP_SIDE) * TOP_GRID * TOP_TILE))
        zs = sh[c].get('zeroShot') or []
        it = inter[c]
        clusters.append({
            'id': c, 'kind': 'mote' if a.motes_from is not None and c >= a.motes_from else 'cluster',
            'count': int(len(members)), 'pos': geo['pos'][c], 'radius': geo['radius'][c],
            'axes': geo['axes'][c], 'rot': geo['rot'][c], 'blob': geo['blob'][c], 'color': colors[c],
            'label': zs[0]['text'] if zs else None, 'labels': [t['text'] for t in zs],
            'cohesion': sh[c]['cohesion'], 'reps': [int(r) for r in reps64[:16]], 'mosaicRows': [int(r) for r in reps64],
            'mosaic': f'mosaic/{c}.webp', 'neighbours': lay['embeddingNeighbours'][c],
            'interior': {'bin': f'clusters/{c}.bin', 'meta': f'clusters/{c}.json', 'grid': it['grid'], 'leaves': it['leaf']['occupied'],
                         'atlasPages': it['atlasPages'], 'atlasTiles': it['atlasTiles']}})
        if c % 25 == 0:
            print('mosaic', c, '/', k, flush=True)
    top.save(world / 'top-atlas.webp', 'WEBP', quality=75, method=4)
    doc = {'version': 'world-v1', 'dataset': 'bl-siglip2-1m', 'n': int((labels >= 0).sum()), 'unassigned': int((labels < 0).sum()),
           'k': k, 'labelsName': a.name, 'method': a.method,
           'layout': {'name': a.layout, 'fill': lay['geometryFill'], 'units': 'scene fits [-1,1]^3; radius/axes/blob in the same units'},
           'blobDirections': lay['blobDirections'],
           'topAtlas': {'file': 'top-atlas.webp', 'cellPx': TOP_GRID * TOP_TILE, 'cellsPerSide': TOP_SIDE, 'tilesPerCell': TOP_GRID,
                        'note': 'cluster id i is at column i % cellsPerSide, row floor(i / cellsPerSide)'},
           'mosaic': {'px': MOSAIC_GRID * MOSAIC_TILE, 'tilesPerSide': MOSAIC_GRID},
           'interiorAtlas': {'pattern': 'atlas/<id>-<page>.webp', 'tilePx': 64, 'tilesPerSide': 32},
           'clusters': clusters}
    dump(world / 'top.json', doc)


if __name__ == '__main__':
    main()
