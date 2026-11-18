"""MONET worlds for the cluster prototype (plan-hunt-monet-world-20261117, "Lab steps as revised", steps 3 to 6).

  python monet_world.py vocab                       CLIP ViT-B/32 text vectors for the name vocabulary (CPU)
  python monet_world.py v0      [--workers 12]      world-monet-v0: head's map, e-means k=150, capped grid leaves
  python monet_world.py v1 16   [--workers 12]      world-monet-v1-leaf16: chained map, Leiden ~150 > ~2,048 > 2^16 leaves
  python monet_world.py v1 18   [--workers 12]      world-monet-v1-leaf18: the same containers, 2^18 leaves

Inputs: the ruler compute (gsv:/data2/latent-basemap-research/ruler-20261109/m/hunt-monet/, read only) and the pool
(/data2/monet/pool-20m: clip512, prov_shard_idx / prov_local_row, thumbnails through lsvoxel.monet_thumbs).
Rows in a bundle's clusters/<id>.bin are POOL rows (positions in the 19,344,847-row pool), as BL bundles hold BL rows.

Bundle format: as world-v1 (README in the bundle), plus
  top.json  thumbs: "monet"          thumbnails are MONET pool rows (proto-aux refs use the MONET layout)
            levels: 2 | 3            3 = every top-level cluster is a container with  subworld: "<bundle>/sub/<id>"
            clusters[i].twins        { other world: the cluster sharing most images }  (the world switch keeps your place)
  <bundle>/sub/<id>/                 a whole world bundle whose clusters are the container's sub-containers (level 2) and
                                     whose interiors are leaves (level 3). Its top.json has  parent: { world, id }.
A v1 leaf is a centroid leaf (C6): its pictures are its 4 members nearest its mean vector; it is drawn at the grid cell
of its mean position in the sub-container's own cube (moved to the nearest free cell when two would share one).
"""
import os
os.environ.setdefault('OMP_NUM_THREADS', '1')
import argparse, io, json, sys, time
from multiprocessing import get_context
from pathlib import Path
import numpy as np

M = Path('/data2/latent-basemap-research/ruler-20261109/m/hunt-monet')
POOL = Path('/data2/monet/pool-20m')
HEAD = Path('/data2/hunt-lab/scale/monet-19m/coords3d.f32.npy')
ROOT = Path('/data2/hunt-lab/cluster')
WORK = ROOT / 'proto-aux' / 'monet-work'   # vocab and build records (the lab steps write only world-monet-* and proto-aux)
SEED = 20261118
TILE, PAGE = 64, 32
TOP_GRID, TOP_TILE, TOP_SIDE = 4, 32, 16
GRIDS = [1, 2, 3, 4, 5, 6, 8, 10, 12, 14, 16, 20, 24, 28, 32, 40, 48, 64]
PER_LEAF = 4
V0_CAP = 700

sys.path.insert(0, '/home/enjalot/code/latent-scope-3d/pipeline/src')


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def dump(p, o):
    Path(p).parent.mkdir(parents=True, exist_ok=True); Path(p).write_text(json.dumps(o, separators=(',', ':')))


def unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)


def cubify(y, lo=0.5, hi=99.5, pad=0.04):
    a, b = np.percentile(y, lo, axis=0), np.percentile(y, hi, axis=0); c = (a + b) / 2; half = (b - a).max() / 2 * (1 + pad)
    return np.clip((y - c) / max(half, 1e-9), -1, 1)


def cells(y, g):
    idx = np.minimum(((y + 1) / 2 * g).astype(np.int64), g - 1); return idx[:, 0] + g * (idx[:, 1] + g * idx[:, 2])


def oklch(L, C, h):
    a, b = C * np.cos(h), C * np.sin(h)
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3; m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3; s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = np.array([4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_, -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_, -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_])
    rgb = np.clip(rgb, 0, 1); rgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
    return '#' + ''.join(f'{int(round(v * 255)):02x}' for v in rgb)


# ---------------------------------------------------------------- thumbnails
class Thumbs:
    def __init__(self):
        from lsvoxel.monet_thumbs import MonetThumbStore
        self.s = MonetThumbStore(); self.sh = np.load(POOL / 'prov_shard_idx.npy', mmap_mode='r'); self.lr = np.load(POOL / 'prov_local_row.npy', mmap_mode='r')

    def image(self, row, size):
        from PIL import Image
        b = self.s.read(int(self.sh[row]), int(self.lr[row]))
        if not b:
            return Image.new('RGB', (size, size), (24, 20, 18))
        im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; s = min(w, h)
        return im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)).resize((size, size), Image.Resampling.LANCZOS)


_T = {}


def thumbs():
    if 'T' not in _T:
        _T['T'] = Thumbs()
    return _T['T']


def atlas_pages(tiles, path_of):
    from PIL import Image
    per = PAGE * PAGE; pages = (len(tiles) + per - 1) // per; nbytes = 0; th = thumbs()
    for pg in range(pages):
        chunk = tiles[pg * per:(pg + 1) * per]; rws = (len(chunk) + PAGE - 1) // PAGE
        im = Image.new('RGB', (PAGE * TILE, max(rws, 1) * TILE), '#000000')
        for i, r in enumerate(chunk):
            im.paste(th.image(r, TILE), ((i % PAGE) * TILE, (i // PAGE) * TILE))
        p = path_of(pg); im.save(p, 'WEBP', quality=72, method=4); nbytes += p.stat().st_size
    return pages, nbytes


def mosaic(rows, grid, tile, path):
    from PIL import Image
    th = thumbs(); im = Image.new('RGB', (grid * tile,) * 2)
    for i, r in enumerate(rows[:grid * grid]):
        im.paste(th.image(r, tile), ((i % grid) * tile, (i // grid) * tile))
    im.save(path, 'WEBP', quality=75, method=4); return path.stat().st_size


# ---------------------------------------------------------------- inputs (global, read once per process)
_G = {}


def inputs():
    if not _G:
        _G['rows'] = np.load(M / 'rows.npy'); _G['pca'] = np.load(M / 'pca768.f16.npy', mmap_mode='r')
        _G['clip'] = np.load(POOL / 'clip512.f32.npy', mmap_mode='r')
    return _G


def reps(pos, k, seed):
    """k representative members of a group: spherical k-means (20 iterations) on up to 20,000 of its PCA-768 vectors,
    then the member nearest each centroid, largest parts first. pos = positions in rows.npy order (sorted)."""
    G = inputs(); rng = np.random.default_rng(seed); s = np.sort(rng.choice(pos, min(len(pos), 20000), replace=False)) if len(pos) > 20000 else pos
    X = unit(np.asarray(G['pca'][s], np.float32)); k = min(k, len(s))
    C = X[rng.choice(len(X), k, replace=False)].copy()
    for _ in range(20):
        a = (X @ C.T).argmax(1); S = np.zeros_like(C); np.add.at(S, a, X); nr = np.linalg.norm(S, axis=1); lv = nr > 0; C[lv] = S[lv] / nr[lv, None]
    sims = X @ C.T; a = sims.argmax(1); size = np.bincount(a, minlength=k); out = []
    for j in np.argsort(-size):
        m = np.flatnonzero(a == j)
        if len(m):
            out.append(int(G['rows'][s[m[np.argmax(sims[m, j])]]]))
    return out


def sub20k(pos):
    """Up to 20,000 members, seeded: enough for a group's mean vector (names, neighbours) without reading every member."""
    return pos if len(pos) <= 20000 else np.sort(np.random.default_rng(SEED + len(pos)).choice(pos, 20000, replace=False))


def mean_clip(pos):
    G = inputs(); rows = G['rows'][sub20k(pos)]; S = np.zeros(512)
    for a in range(0, len(rows), 65536):
        r = np.sort(rows[a:a + 65536]); S += unit(np.asarray(G['clip'][r], np.float32)).sum(0)
    return S / max(np.linalg.norm(S), 1e-12)


def mean_pca(pos):
    G = inputs(); S = np.zeros(768); pos = sub20k(pos)
    for a in range(0, len(pos), 65536):
        S += np.asarray(G['pca'][np.sort(pos[a:a + 65536])], np.float32).sum(0)
    return S / max(np.linalg.norm(S), 1e-12)


# ---------------------------------------------------------------- names (CLIP ViT-B/32 text, CPU)
VOCAB = '''portrait photo of a man|portrait photo of a woman|child|baby|group of people|crowd|wedding|couple|family photo|selfie|fashion model|clothing on a model|shoes|handbag|jewelry|watch|hat|dress|t-shirt|sportswear
football|basketball|tennis|golf|running|cycling|swimming|surfing|skiing|gym and fitness|yoga|martial arts|motorsport|horse riding
dog|cat|bird|horse|cow or farm animals|fish|insect|butterfly|wild animals|lion or tiger|elephant|reptile|marine life|pets
food dish|dessert|cake|pizza|burger|salad|fruit|vegetables|drinks|coffee|wine|cooking in a kitchen|restaurant|bakery
landscape|mountains|beach|ocean|lake|river|forest|desert|snow|sunset|night sky|flowers|garden|trees|field and farmland|waterfall|clouds
city skyline|street|building exterior|modern architecture|old architecture|church|castle|bridge|house|interior room|living room|bedroom|kitchen interior|bathroom|office|hotel|shop interior|furniture|lamp or lighting
car|truck|motorcycle|bicycle|boat|ship|airplane|train|bus|road
logo|icon|text document|screenshot|website|infographic|chart or graph|map|poster|book cover|magazine page|comic|meme|quote text|label or packaging|product photo|advertisement|business card|sign
illustration|cartoon|anime|digital art|fantasy art|painting|watercolor|sketch|pattern|abstract art|texture|3d render|pixel art|clip art|vector graphic|tattoo|coloring page|calligraphy
electronics|phone|computer|camera|headphones|tools|toys|game|kitchenware|cosmetics|perfume|medicine|plants in pots|craft|knitting|sewing|art supplies
concert|stage performance|festival|party|christmas|halloween|birthday|holiday decoration|sports event|religious ceremony|protest|military|police|science laboratory|hospital|school classroom|construction|factory|farm
black and white photo|vintage photo|aerial view|close-up|macro photo|underwater|astronomy|microscope image|x-ray|blurry photo|ai generated image|synthetic render|stock photo|product on white background'''


def vocab():
    import torch
    from transformers import CLIPModel, CLIPTokenizer
    voc = [v.strip() for line in VOCAB.split('\n') for v in line.split('|') if v.strip()]
    name = 'openai/clip-vit-base-patch32'; tok = CLIPTokenizer.from_pretrained(name, cache_dir='/data/hf/hub', local_files_only=True)
    model = CLIPModel.from_pretrained(name, cache_dir='/data/hf/hub', local_files_only=True).eval(); torch.set_num_threads(8)
    with torch.inference_mode():
        o = model.text_model(**tok([f'a photo of {v}' for v in voc], padding=True, return_tensors='pt')); t = model.text_projection(o.pooler_output)
    t = torch.nn.functional.normalize(t, dim=-1).numpy().astype(np.float32); assert t.shape[1] == 512
    WORK.mkdir(parents=True, exist_ok=True); np.savez(WORK / 'vocab-clip.npz', text=t, vocab=np.array(voc)); log('vocab', len(voc))


def namer():
    z = np.load(WORK / 'vocab-clip.npz'); return z['text'], [str(v) for v in z['vocab']]


def name_of(cm, T, V, avoid=(), k=3):
    s = T @ cm; o = [i for i in np.argsort(-s) if V[i] not in avoid][:k]; return [V[i] for i in o]


# ---------------------------------------------------------------- interiors
def interior_v0(job):
    """v0 (the plan as first written): members at their head-map positions in the cluster's 0.5-99.5 percentile cube, a
    uniform grid at the finest size in GRIDS whose occupied leaves stay within V0_CAP, 4 pictures per leaf (spread from
    the leaf's centre outward, as interior.py)."""
    c, pos, Y, world = job; G = inputs(); y = cubify(Y.astype(np.float64)); n = len(pos)
    g = 1
    for gg in GRIDS:
        if len(np.unique(cells(y, gg))) <= V0_CAP:
            g = gg
    cid = cells(y, g); o = np.argsort(cid, kind='stable'); rows = G['rows'][pos][o]; y = y[o]; cid = cid[o]
    uniq, start, count = np.unique(cid, return_index=True, return_counts=True); leaves = []; tiles = []
    for u, s, cnt in zip(uniq, start, count):
        cen = y[s:s + cnt].mean(0); od = np.argsort(np.linalg.norm(y[s:s + cnt] - cen, axis=1)); pick = od[np.unique(np.linspace(0, cnt - 1, min(PER_LEAF, cnt)).astype(int))]
        leaves.append({'cell': [int(u % g), int(u // g % g), int(u // (g * g))], 'start': int(s), 'count': int(cnt), 'tile': len(tiles), 'tiles': int(len(pick)), 'sample': [int(s + i) for i in pick]})
        tiles.extend(int(rows[s + i]) for i in pick)
    return finish(c, rows, y, g, leaves, tiles, world)


def place_cells(mean, g):
    """Leaf means (cube coords) to distinct grid cells: each to its own cell, or the nearest free one (Chebyshev rings)."""
    want = np.minimum(((mean + 1) / 2 * g).astype(np.int64), g - 1); taken = set(); out = []
    for i in range(len(mean)):  # leaves in id order
        w = tuple(want[i])
        if w in taken:
            best = None
            for r in range(1, g):
                cand = [(w[0] + a, w[1] + b, w[2] + d) for a in range(-r, r + 1) for b in range(-r, r + 1) for d in range(-r, r + 1) if max(abs(a), abs(b), abs(d)) == r]
                cand = [x for x in cand if all(0 <= v < g for v in x) and x not in taken]
                if cand:
                    p = (np.array(cand) + .5) / g * 2 - 1; best = cand[int(np.argmin(np.linalg.norm(p - mean[i], axis=1)))]; break
            w = best
        taken.add(w); out.append(w)
    return np.array(out)


def interior_v1(job):
    """v1 sub-container: members at their chained-map positions in the sub-container's own 0.5-99.5 percentile cube; leaves
    are its centroid leaves, each at the grid cell of its mean position; 4 pictures per leaf (nearest its mean vector)."""
    c, pos, Y, lab, pictures, world = job; G = inputs(); y = cubify(Y.astype(np.float64)); n = len(pos)
    u, inv = np.unique(lab, return_inverse=True); L = len(u)
    g = next((gg for gg in GRIDS if gg ** 3 >= 6 * L), GRIDS[-1]); mean = np.zeros((L, 3)); np.add.at(mean, inv, y); mean /= np.bincount(inv)[:, None]
    cl = place_cells(mean, g); o = np.argsort(inv, kind='stable'); rows = G['rows'][pos][o]; y = y[o]; inv = inv[o]
    start = np.searchsorted(inv, np.arange(L)); count = np.bincount(inv, minlength=L); leaves = []; tiles = []
    for j in range(L):
        s, cnt = int(start[j]), int(count[j]); seg = rows[s:s + cnt]; want = [r for r in pictures[int(u[j])] if r in set(seg.tolist())][:PER_LEAF]
        idx = [s + int(np.flatnonzero(seg == r)[0]) for r in want]
        leaves.append({'cell': [int(x) for x in cl[j]], 'start': s, 'count': cnt, 'tile': len(tiles), 'tiles': len(idx), 'sample': idx, 'leaf': int(u[j])})
        tiles.extend(int(rows[i]) for i in idx)
    return finish(c, rows, y, g, leaves, tiles, world)


def finish(c, rows, y, g, leaves, tiles, world):
    (world / 'clusters').mkdir(parents=True, exist_ok=True); (world / 'atlas').mkdir(parents=True, exist_ok=True)
    pages, ab = atlas_pages(tiles, lambda pg: world / 'atlas' / f'{c}-{pg}.webp')
    with open(world / 'clusters' / f'{c}.bin', 'wb') as f:
        f.write(rows.astype('<u4').tobytes()); f.write(np.round(y * 32767).astype('<i2').tobytes())
    cnt = np.array([l['count'] for l in leaves])
    meta = {'id': int(c), 'count': int(len(rows)), 'grid': int(g), 'leafCount': len(leaves), 'tileSize': TILE, 'tilesPerSide': PAGE, 'atlasPages': pages,
            'atlasTiles': len(tiles), 'perLeaf': PER_LEAF, 'leaves': leaves, 'landmarks': []}
    dump(world / 'clusters' / f'{c}.json', meta)
    return dict(id=int(c), count=int(len(rows)), grid=int(g), leaves=len(leaves), atlasPages=pages, atlasTiles=len(tiles), atlasBytes=ab,
                leafMedian=float(np.median(cnt)), over300=float(cnt[cnt > 300].sum() / max(1, cnt.sum())))


def shape_meta(c, Y, world, g=16):
    """A v1 container is never opened as a cell (it opens its sub-world), but its shell is built from an interior grid:
    its members at chained-map positions in its own cube at g = 16, cells holding at least 0.05% of its rows."""
    y = cubify(Y.astype(np.float64)); cid = cells(y, g); u, cnt = np.unique(cid, return_counts=True); keep = cnt >= max(3, 0.0005 * len(Y))
    leaves = [{'cell': [int(x % g), int(x // g % g), int(x // (g * g))], 'start': 0, 'count': int(k), 'tile': 0, 'tiles': 0, 'sample': []} for x, k in zip(u[keep], cnt[keep])]
    dump(world / 'clusters' / f'{c}.json', {'id': int(c), 'count': int(len(Y)), 'grid': g, 'leafCount': len(leaves), 'tileSize': TILE, 'tilesPerSide': PAGE, 'atlasPages': 0,
                                            'atlasTiles': 0, 'perLeaf': 0, 'leaves': leaves, 'landmarks': [], 'shapeOnly': True})
    return dict(grid=g, leaves=len(leaves))


# ---------------------------------------------------------------- top level of a world
def top_doc(world, name, groups, P, frame_pos, title, n, extra, mos_grid, T, V, parent_names=None, avoid=None, seed=0):
    """groups: [(id, pos)]; P: map coords for rows (rows.npy order); frame_pos: function mapping a group's mean map position
    into the world's [-1,1]^3 scene. Writes mosaics and the top atlas; returns the clusters list."""
    from PIL import Image
    (world / 'mosaic').mkdir(parents=True, exist_ok=True); N = sum(len(p) for _, p in groups); k = len(groups)
    cen = np.array([frame_pos(P[p].mean(0)) for _, p in groups]); cm = [mean_clip(p) for _, p in groups]; vm = np.array([mean_pca(p) for _, p in groups])
    sims = vm @ vm.T; np.fill_diagonal(sims, -9)
    ang = np.arctan2(cen[:, 2], cen[:, 0]); hgt = (cen[:, 1] - cen[:, 1].min()) / max(np.ptp(cen[:, 1]), 1e-9)
    top = Image.new('RGB', (TOP_SIDE * TOP_GRID * TOP_TILE, ((k + TOP_SIDE - 1) // TOP_SIDE) * TOP_GRID * TOP_TILE), '#000000'); th = thumbs(); out = []; mb = 0
    for i, (cid, p) in enumerate(groups):
        r = reps(p, mos_grid * mos_grid, seed + int(cid)); r = (r * (mos_grid * mos_grid // max(1, len(r)) + 1))[:mos_grid * mos_grid]
        mb += mosaic(r, mos_grid, 64, world / 'mosaic' / f'{cid}.webp')
        cell = Image.new('RGB', (TOP_GRID * TOP_TILE,) * 2)
        for j, rr in enumerate(r[:16]):
            cell.paste(th.image(rr, TOP_TILE), ((j % TOP_GRID) * TOP_TILE, (j // TOP_GRID) * TOP_TILE))
        top.paste(cell, ((cid % TOP_SIDE) * TOP_GRID * TOP_TILE, (cid // TOP_SIDE) * TOP_GRID * TOP_TILE))
        av = set(avoid or ()) | ({parent_names} if parent_names else set()); names = name_of(cm[i], T, V, av)
        radius = round(0.065 * (len(p) / (N / k)) ** (1 / 3) * (150 / k) ** (1 / 3), 5)   # BL's median at k = 150, volume by image count
        out.append({'id': int(cid), 'kind': 'cluster', 'count': int(len(p)), 'pos': [round(float(x), 5) for x in cen[i]], 'radius': radius,
                    'axes': [radius] * 3, 'rot': [[1, 0, 0], [0, 1, 0], [0, 0, 1]], 'blob': [1.0] * 42, 'color': oklch(0.60 + 0.20 * hgt[i], 0.11, ang[i]),
                    'label': names[0], 'labels': names, 'cohesion': None, 'reps': [int(x) for x in r[:16]], 'mosaicRows': [int(x) for x in r],
                    'mosaic': f'mosaic/{cid}.webp', 'neighbours': [int(groups[j][0]) for j in np.argsort(-sims[i])[:5]], **extra(cid, p)})
        if i % 25 == 0:
            log(name, 'mosaic', i, '/', k)
    top.save(world / 'top-atlas.webp', 'WEBP', quality=75, method=4)
    return out, mb, (world / 'top-atlas.webp').stat().st_size


def doc(name, title, clusters, n, mos_grid, **kw):
    return {'version': 'world-v1', 'dataset': 'monet-pool-19m', 'thumbs': 'monet', 'n': int(n), 'unassigned': 0, 'k': len(clusters), 'labelsName': name, 'method': title,
            'layout': {'name': 'map', 'fill': 0.08, 'units': 'scene fits [-1,1]^3; radius in the same units'}, 'blobDirections': [[0, 0, 1]] * 42,
            'topAtlas': {'file': 'top-atlas.webp', 'cellPx': TOP_GRID * TOP_TILE, 'cellsPerSide': TOP_SIDE, 'tilesPerCell': TOP_GRID, 'note': 'cluster id i is at column i % cellsPerSide, row floor(i / cellsPerSide)'},
            'mosaic': {'px': mos_grid * 64, 'tilesPerSide': mos_grid}, 'interiorAtlas': {'pattern': 'atlas/<id>-<page>.webp', 'tilePx': 64, 'tilesPerSide': 32}, 'clusters': clusters, **kw}


def groups_of(lab):
    o = np.argsort(lab, kind='stable'); u, st = np.unique(lab[o], return_index=True); st = np.r_[st, len(o)]
    return [(int(u[i]), np.sort(o[st[i]:st[i + 1]])) for i in range(len(u))]


def twins(a, b):
    """For each group of labels a: the group of b holding most of its rows."""
    ka, kb = int(a.max()) + 1, int(b.max()) + 1; C = np.zeros((ka, kb), np.int64); np.add.at(C, (a, b), 1); return C.argmax(1)


def build_v0(workers):
    W = ROOT / 'world-monet-v0'; T, V = namer(); G = inputs(); n = len(G['rows'])
    Ph = np.asarray(np.load(HEAD, mmap_mode='r')[G['rows']], np.float32); lab = np.load(M / 'labels-emeans150.i32.npy'); gr = groups_of(lab)
    t = time.monotonic(); jobs = [(c, p, Ph[p], W) for c, p in gr]; jobs.sort(key=lambda j: -len(j[1])); res = {}
    with get_context('fork').Pool(workers) as pool:
        for r in pool.imap_unordered(interior_v0, jobs):
            res[r['id']] = r; log('v0 interior', len(res), '/', len(jobs), r)
    tw = twins(lab, np.load(M / 'labels-l1.i32.npy'))
    extra = lambda c, p: {'interior': {'bin': f'clusters/{c}.bin', 'meta': f'clusters/{c}.json', 'grid': res[c]['grid'], 'leaves': res[c]['leaves'], 'atlasPages': res[c]['atlasPages'], 'atlasTiles': res[c]['atlasTiles']},
                          'twins': {'world-monet-v1-leaf16': int(tw[c]), 'world-monet-v1-leaf18': int(tw[c])}}
    cl, mb, tb = top_doc(W, 'v0', gr, Ph, lambda m: m * 2 - 1, 'v0', n, extra, 8, T, V, seed=SEED)
    dump(W / 'top.json', doc('monet-v0-emeans150', "e-means k=150 on PCA-768 (2M-row fit) · the 12M parametric head's map · uniform grid leaves (<= 700 per cluster)", cl, n, 8, levels=2))
    stats = dict(world='world-monet-v0', clusters=len(cl), leaves=int(sum(r['leaves'] for r in res.values())), atlasBytes=int(sum(r['atlasBytes'] for r in res.values())),
                 atlasTiles=int(sum(r['atlasTiles'] for r in res.values())), mosaicBytes=mb, topAtlasBytes=tb, rowsInLeavesOver300=float(np.average([r['over300'] for r in res.values()], weights=[r['count'] for r in res.values()])),
                 seconds=time.monotonic() - t)
    dump(WORK / 'build-v0.json', stats); readme(W, 'v0'); log('v0 done', stats)


def build_v1(b, workers):
    b = str(b); name = f'world-monet-v1-leaf{b}'; W = ROOT / name; T, V = namer(); G = inputs(); n = len(G['rows']); t = time.monotonic()
    P = np.load(M / 'map' / 'coords3d.f32.npy'); L1 = np.load(M / 'labels-l1.i32.npy'); L2 = np.load(M / 'labels-l2.i32.npy'); leaf = np.load(M / f'leaf-{b}.i32.npy')
    pictures = {d['id']: d['pictures'] for d in json.loads((M / f'leaves-{b}.json').read_text())['leaf']}
    share = b != '16' and (ROOT / 'world-monet-v1-leaf16' / 'top.json').exists()
    # sub-worlds: one per container
    tw = twins(L1, np.load(M / 'labels-emeans150.i32.npy')); gr1 = groups_of(L1); res2 = {}; subs = {}
    jobs = []
    for c, p in gr1:
        y = cubify(P[p].astype(np.float64)); sub = groups_of(L2[p]); subs[c] = (p, y, sub)
        for s, q in sub:
            jobs.append((s, p[q], y[q], leaf[p[q]], pictures, W / 'sub' / str(c)))
    jobs.sort(key=lambda j: -len(j[1]))
    with get_context('fork').Pool(workers) as pool:
        for r in pool.imap_unordered(interior_v1, jobs):
            res2[r['id']] = r
            if len(res2) % 100 == 0:
                log(name, 'sub-container interiors', len(res2), '/', len(jobs))
    mb2 = tb2 = 0; ylab = {}
    for c, p in gr1:
        _, y, sub = subs[c]; SW = W / 'sub' / str(c)
        if share:  # leaf18 shares the sub-worlds' mosaics and top atlas with leaf16 (identical sub-containers)
            src = ROOT / 'world-monet-v1-leaf16' / 'sub' / str(c); old = json.loads((src / 'top.json').read_text())
            for f in ('mosaic', 'top-atlas.webp'):
                if not (SW / f).exists():
                    os.symlink(src / f, SW / f)
            byid = {x['id']: x for x in old['clusters']}
            cl = [dict(byid[s], interior={'bin': f'clusters/{s}.bin', 'meta': f'clusters/{s}.json', 'grid': res2[s]['grid'], 'leaves': res2[s]['leaves'], 'atlasPages': res2[s]['atlasPages'], 'atlasTiles': res2[s]['atlasTiles']}) for s, _ in sub]
            pname = old['parent']['label']
        else:
            pname = name_of(mean_clip(p), T, V)[0]
            extra = lambda s, q: {'interior': {'bin': f'clusters/{s}.bin', 'meta': f'clusters/{s}.json', 'grid': res2[s]['grid'], 'leaves': res2[s]['leaves'], 'atlasPages': res2[s]['atlasPages'], 'atlasTiles': res2[s]['atlasTiles']}}
            cl, mb, tb = top_sub(SW, name, c, sub, p, y, extra, T, V, pname)
            mb2 += mb; tb2 += tb
        dump(SW / 'top.json', doc(f'monet-v1-l2-{c}', f'sub-containers of container {c}', cl, len(p), 4, levels=3, parent={'world': name, 'id': int(c), 'label': pname, 'twins': {'world-monet-v0': int(tw[c])}}, leafLevel=int(b)))
        ylab[c] = pname
    # top level: the containers
    def extra1(c, p):
        sm = shape_meta(c, P[p], W)
        return {'interior': {'bin': f'clusters/{c}.bin', 'meta': f'clusters/{c}.json', 'grid': sm['grid'], 'leaves': len(subs[c][2]), 'atlasPages': 0, 'atlasTiles': 0},
                'subworld': f'{name}/sub/{c}', 'subCount': len(subs[c][2]), 'twins': {'world-monet-v0': int(tw[c]), f'world-monet-v1-leaf{"18" if b == "16" else "16"}': int(c)}}
    if share:
        old = json.loads((ROOT / 'world-monet-v1-leaf16' / 'top.json').read_text())
        for f in ('mosaic', 'top-atlas.webp'):
            if not (W / f).exists():
                os.symlink(ROOT / 'world-monet-v1-leaf16' / f, W / f)
        cl = [dict(x, **extra1(x['id'], dict(gr1)[x['id']])) for x in old['clusters']]; mb = tb = 0
    else:
        cl, mb, tb = top_doc(W, name, gr1, P, lambda m: m * 2 - 1, name, n, extra1, 8, T, V, seed=SEED)
        for x in cl:  # the container's name is fixed first; its sub-containers were named to differ from it
            x['label'] = ylab[x['id']]; x['labels'] = [ylab[x['id']]] + [v for v in x['labels'] if v != ylab[x['id']]][:2]
    dump(W / 'top.json', doc(f'monet-v1-l1', f'Leiden over centroids (~150 containers > ~2,048 sub-containers > 2^{b} centroid leaves) · the chained map', cl, n, 8, levels=3, leafLevel=int(b)))
    stats = dict(world=name, containers=len(cl), subContainers=len(res2), leaves=int(sum(r['leaves'] for r in res2.values())), atlasBytes=int(sum(r['atlasBytes'] for r in res2.values())),
                 atlasTiles=int(sum(r['atlasTiles'] for r in res2.values())), mosaicBytes=mb + mb2, topAtlasBytes=tb + tb2,
                 leafMedian=float(np.median([r['leafMedian'] for r in res2.values()])), rowsInLeavesOver300=float(np.average([r['over300'] for r in res2.values()], weights=[r['count'] for r in res2.values()])),
                 seconds=time.monotonic() - t, sharedWith='world-monet-v1-leaf16' if share else None)
    dump(WORK / f'build-v1-{b}.json', stats); readme(W, 'v1'); log(name, 'done', stats)


def top_sub(SW, name, c, sub, p, y, extra, T, V, pname):
    """A sub-world's clusters: the container's sub-containers, placed at their mean positions in the container's cube."""
    Pl = y.astype(np.float32); gq = [(s, p[q]) for s, q in sub]

    class _P:  # top_doc reads P[positions]; here positions index the container's own cube (p is sorted)
        def __getitem__(self, pos):
            return Pl[np.searchsorted(p, pos)]
    return top_doc(SW, f'{name}/sub/{c}', gq, _P(), lambda m: m, '', len(p), extra, 4, T, V, parent_names=pname, seed=SEED + 1000 * c)


def readme(W, kind):
    (W / 'README.md').write_text(f"""# {W.name}: a MONET world for the cluster prototype

Made by `latent-hunt-lab/pipeline/cluster/monet_world.py` from the ruler compute in
`gsv:/data2/latent-basemap-research/ruler-20261109/m/hunt-monet/` (plan `latent-labs/guides/plan-hunt-monet-world-20261117.md`).
Same format as `../world-v1/README.md`, with these additions:

- `top.json` `thumbs: "monet"`: the rows in `clusters/<id>.bin` are positions in the 19,344,847-image MONET pool
  (`/data2/monet/pool-20m`), not BL rows. Thumbnails: `proto-aux/<bundle>/refs/<id>.bin` (MONET layout, see proto-aux README).
- `top.json` `levels`: {'2 (containers hold leaves, as world-v1)' if kind == 'v0' else '3. Every top-level cluster is a container with `subworld: "<bundle>/sub/<id>"`: a whole world bundle whose clusters are its sub-containers and whose interiors are leaves. A container itself is never opened as a cell; `clusters/<id>.json` only carries the grid its shell is built from (`shapeOnly`)'}.
- `clusters[i].twins`: for each other MONET world, the cluster sharing most of this one's images (the world switch keeps your place by it).
- Interior leaves: {'a uniform grid on the head map, at the finest size that keeps a cluster within 700 occupied leaves, 4 pictures per leaf' if kind == 'v0' else 'centroid leaves (C6 of the plan), each at the grid cell of its mean position in its sub-container cube; `leaf` is the leaf id in `m/hunt-monet/leaves-<b>.json`; 4 pictures per leaf, its members nearest its mean vector'}.
- Names: CLIP ViT-B/32 text ('a photo of ...', {len(VOCAB.split('|'))} phrases) against each group's mean CLIP vector{'' if kind == 'v0' else '; a sub-container never takes its container name'}.
""")


def add_travel():
    """Step 6 (C8): copy travel_median, spread and home from m/hunt-monet/scores/travel.json into each
    container's and sub-container's record (v0 from head/emeans150; v1 from chain/leiden150 and chain/leiden2048)."""
    t = json.loads((M / 'scores' / 'travel.json').read_text())['cells']
    per = {k: {x['id']: {f: round(float(x[f]), 4) for f in ('travel_median', 'spread', 'home')} for x in t[k]['per_container']} for k in t}
    note = 'travel_median, spread, home: C8 of the plan (m/hunt-monet/scores/travel.json; {cell}); travel is in container spacings on the map, before any spacing apart'

    def patch(f, cell):
        d = json.loads(f.read_text())
        for x in d['clusters']:
            x.update(per[cell][x['id']])
        d['travel'] = note.format(cell=cell); dump(f, d)
    patch(ROOT / 'world-monet-v0' / 'top.json', 'head/emeans150')
    for b in ('16', '18'):
        W = ROOT / f'world-monet-v1-leaf{b}'; patch(W / 'top.json', 'chain/leiden150')
        for SW in sorted((W / 'sub').iterdir()):
            patch(SW / 'top.json', 'chain/leiden2048')
        r = W / 'README.md'; txt = r.read_text()
        if 'travel_median' not in txt:
            r.write_text(txt + '- `clusters[i].travel_median`, `spread`, `home` (top level and every sub-world): how far the members sit from the group\'s center on the map (C8 of the plan; `top.json` `travel` names the cell).\n')
    r = ROOT / 'world-monet-v0' / 'README.md'; txt = r.read_text()
    if 'travel_median' not in txt:
        r.write_text(txt + '- `clusters[i].travel_median`, `spread`, `home`: how far the members sit from the cluster\'s center on the map (C8 of the plan; `top.json` `travel` names the cell).\n')
    log('travel fields added')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('what'); ap.add_argument('arg', nargs='?'); ap.add_argument('--workers', type=int, default=12); a = ap.parse_args()
    if a.what == 'vocab':
        vocab()
    elif a.what == 'v0':
        build_v0(a.workers)
    elif a.what == 'v1':
        build_v1(a.arg, a.workers)
    elif a.what == 'travel':
        add_travel()
