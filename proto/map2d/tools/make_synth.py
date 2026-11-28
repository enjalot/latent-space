"""Synthetic map2d-1 bundle for building the viewer before the real data exists.

    UV_CACHE_DIR=/data/cache/uv uv run --with numpy --with pillow --with scipy \
        python proto/map2d/tools/make_synth.py /data2/hunt-lab/map2d/viewer-synth

Positions are a mixture of blobs (not a real layout); images are random MONET pool thumbnails from the 128 px store,
so pictures on the page are real but their places mean nothing. Three collections: MONET (base), one that docks beside
the map ("near") and one island in the margin ("far"). Ref packing (my guess at the contract, see manifest):
store << 28 | shard << 14 | row (the pipeline's packing, fixture-2m README).
"""
import io, json, os, sys, time
import numpy as np
from PIL import Image
from scipy.spatial import ConvexHull

OUT = sys.argv[1]
N_BASE, N_NEAR, N_FAR = 90_000, 6_000, 4_000
D, LEAF_MAX, TILE_CELLS, PX = 10, 64, 8, 64
STORE = '/data/latent-craft/releases/monet-thumbs128-20260908a/shards/'
rng = np.random.default_rng(7)

# ---- positions -------------------------------------------------------------------------------------------------
k = 60
cent = rng.uniform(0.2, 0.8, (k, 2)); sd = rng.uniform(0.01, 0.05, k); w = rng.dirichlet(np.ones(k) * 2)
lab = rng.choice(k, N_BASE, p=w)
xy = cent[lab] + rng.normal(size=(N_BASE, 2)) * sd[lab, None]
near = np.array([0.82, 0.45]) + rng.normal(size=(N_NEAR, 2)) * 0.012
far = np.array([0.08, 0.1]) + rng.normal(size=(N_FAR, 2)) * 0.008
xy = np.clip(np.concatenate([xy, near, far]), 0, 1 - 1e-7)
coll = np.concatenate([np.zeros(N_BASE), np.ones(N_NEAR), np.full(N_FAR, 2)]).astype(np.uint8)
N = len(xy)

# ---- images: random MONET rows ------------------------------------------------------------------------------------
man = json.load(open(STORE + '../manifest.json'))
shard_n = np.array([s[0] for s in man['shards']])
shard = rng.choice(np.nonzero(shard_n >= 9990)[0][:2000], N)
row = (rng.random(N) * shard_n[shard]).astype(np.int64)
ref = (shard << 14 | row).astype(np.uint32)   # store 0 (MONET): store << 28 | shard << 14 | row
_off = {}
def thumb(r):
    s, i = (r >> 14) & 0x7FFF, r & 0x3FFF
    if s not in _off: _off[s] = np.fromfile(f'{STORE}{s:04d}.offsets.u64', dtype='<u8')
    o = _off[s]
    with open(f'{STORE}{s:04d}.blob', 'rb') as f:
        f.seek(int(o[i])); b = f.read(int(o[i + 1] - o[i]))
    if not b: return Image.new("RGB", (128, 128), (40, 40, 40))
    return Image.open(io.BytesIO(b)).convert('RGB')
_cache = {}
def square(r, px):
    key = (int(r), px)
    if key not in _cache:
        im = thumb(int(r)); s = min(im.size); l, t = (im.width - s) // 2, (im.height - s) // 2
        _cache[key] = im.crop((l, t, l + s, t + s)).resize((px, px), Image.LANCZOS)
    return _cache[key]

# ---- clusters: k-means on positions -------------------------------------------------------------------------------
kc = 45
c = xy[rng.choice(N, kc, replace=False)]
for _ in range(25):
    a = np.argmin(((xy[:, None] - c[None]) ** 2).sum(-1), 1)
    c = np.array([xy[a == j].mean(0) if (a == j).any() else c[j] for j in range(kc)])
cl = np.argmin(((xy[:, None] - c[None]) ** 2).sum(-1), 1).astype(np.uint16)
words = ('harbour scenes,portrait studies,botanical plates,street photos,maps and charts,coins,ceramics,textiles,'
         'manuscripts,birds,machines,ships,mountains,interiors,sculpture,posters,furniture,jewellery,insects,'
         'architecture,horses,flowers,faces,armour,clocks,boats,trees,glass,lace,stamps,fish,bridges,dogs,'
         'gardens,shells,bottles,keys,masks,chairs,lamps,shoes,hats,books,kites,tiles').split(',')
keys = ['monet', 'near_set', 'far_set']
clusters = []
for j in range(kc):
    m = cl == j; p = xy[m]
    hull = p[ConvexHull(p).vertices] if len(p) >= 3 else p
    if len(hull) > 64: hull = hull[np.linspace(0, len(hull) - 1, 64).astype(int)]
    mix = {keys[q]: int((coll[m] == q).sum()) for q in range(3) if (coll[m] == q).any()}
    arr = sum(v for kk, v in mix.items() if kk != 'monet')
    state = 'new' if arr > 0.5 * m.sum() else ('joined' if arr else 'base')
    idx = np.nonzero(m)[0]
    clusters.append(dict(id=j, name=words[j % len(words)], name_overlap=round(float(rng.uniform(0.15, 0.95)), 3),
                         n=int(m.sum()), cx=float(p[:, 0].mean()), cy=float(p[:, 1].mean()), state=state,
                         collection_mix=mix, polygon=[[round(float(a), 6), round(float(b), 6)] for a, b in hull],
                         rep=[int(r) for r in ref[rng.choice(idx, min(16, len(idx)), replace=False)]]))
in_new = np.array([clusters[j]['state'] == 'new' for j in range(kc)])[cl]

# ---- quadtree -----------------------------------------------------------------------------------------------------
def morton(x, y):
    z = np.zeros_like(x, dtype=np.uint64)
    for b in range(D):
        z |= ((x >> b) & 1).astype(np.uint64) << np.uint64(2 * b) | ((y >> b) & 1).astype(np.uint64) << np.uint64(2 * b + 1)
    return z
gx = (xy[:, 0] * (1 << D)).astype(np.uint64); gy = (xy[:, 1] * (1 << D)).astype(np.uint64)
mz = morton(gx, gy)
order = np.argsort(mz, kind='stable'); mz_s = mz[order]
leaves = []      # (depth, x, y, start, end) over `order`
nodes = {}       # (d, x, y) -> (start, end, is_leaf)
def build(d, x, y, s, e):
    is_leaf = e - s <= LEAF_MAX or d == D
    nodes[(d, x, y)] = (s, e, is_leaf)
    if is_leaf: leaves.append((d, x, y, s, e)); return
    span = 1 << (2 * (D - d - 1))
    base = int(mz_s[s]) // (span * 4) * (span * 4) if e > s else 0
    for q in range(4):
        lo, hi = base + q * span, base + (q + 1) * span
        a, b = np.searchsorted(mz_s[s:e], lo) + s, np.searchsorted(mz_s[s:e], hi) + s
        if b > a: build(d + 1, 2 * x + (q & 1), 2 * y + (q >> 1), a, b)
build(0, 0, 0, 0, N)
print('leaves', len(leaves), 'nodes', len(nodes))

def rep_of(s, e):
    ids = order[s:e]; med = np.median(xy[ids], 0)
    return ids[np.argmin(((xy[ids] - med) ** 2).sum(1))]
def dominant(s, e):
    cc = np.bincount(coll[order[s:e]], minlength=3); arr = cc[1:].sum()
    return int(np.argmax(cc)), int(round(255 * arr / (e - s)))

os.makedirs(OUT, exist_ok=True)
levels = []
for d in range(D + 1):
    ns = [v for kk, v in nodes.items() if kk[0] == d]
    levels.append(dict(depth=d, cells=len(ns), leaves=int(sum(v[2] for v in ns)), rows_in_leaves=int(sum(v[1] - v[0] for v in ns if v[2]))))

# ---- tiles --------------------------------------------------------------------------------------------------------
nt = 0; tbytes = 0
for (z, tx, ty), (s, e, lf) in sorted(nodes.items()):
    if z > D - 3 or lf: continue   # tiles at nodes that are subdivided; a leaf is drawn by its ancestors' tiles
    canvas = Image.new('RGBA', (TILE_CELLS * PX, TILE_CELLS * PX), (0, 0, 0, 0)); recs = []
    todo = [(z, tx, ty)]; draw = []
    while todo:
        d0, x0, y0 = todo.pop()
        for q in range(4):
            ch = (d0 + 1, 2 * x0 + (q & 1), 2 * y0 + (q >> 1))
            if ch not in nodes: continue
            if ch[0] == z + 3 or nodes[ch][2]: draw.append(ch)
            else: todo.append(ch)
    for (d, x, y) in draw:
        cs, ce, clf = nodes[(d, x, y)]
        sh = d - z
        lx, ly = x - (tx << sh), y - (ty << sh)
        size = TILE_CELLS * PX >> sh
        r = rep_of(cs, ce)
        canvas.paste(square(ref[r], size), (lx * size, ly * size))
        dom, share = dominant(cs, ce)
        ids = order[cs:ce]
        flags = (1 if clf else 0) | (2 if share else 0) | (4 if in_new[ids].mean() > 0.5 else 0)
        clu = int(np.bincount(cl[ids]).argmax())
        recs.append(np.array([(d, flags, clu, x, y, ce - cs, ref[r], dom, share, 0)],
                             dtype=[('d', 'u1'), ('f', 'u1'), ('c', '<u2'), ('x', '<u4'), ('y', '<u4'), ('n', '<u4'),
                                    ('r', '<u4'), ('co', 'u1'), ('a', 'u1'), ('z', '<u2')]))
    os.makedirs(f'{OUT}/tiles/{z}/{tx}', exist_ok=True)
    canvas.save(f'{OUT}/tiles/{z}/{tx}/{ty}.webp', quality=78, method=4)
    np.concatenate(recs).tofile(f'{OUT}/tiles/{z}/{tx}/{ty}.bin')
    nt += 1; tbytes += os.path.getsize(f'{OUT}/tiles/{z}/{tx}/{ty}.webp')
print('tiles', nt, tbytes)

# ---- leaves -------------------------------------------------------------------------------------------------------
leaves.sort(key=lambda L: L[3])   # by start in Morton order == spatial Morton order
lk = np.array([(L[0] << 56) | int(morton(np.array([L[1]], np.uint64), np.array([L[2]], np.uint64))[0]) for L in leaves], dtype='<u8')
idx = [0]; buf = io.BytesIO()
for d, x, y, s, e in leaves:
    ids = order[s:e]; cell = 1.0 / (1 << d)
    lx = np.clip((xy[ids, 0] - x * cell) / cell * 65535, 0, 65535).astype('<u2')
    ly = np.clip((xy[ids, 1] - y * cell) / cell * 65535, 0, 65535).astype('<u2')
    rec = np.zeros(len(ids), dtype=[('r', '<u4'), ('x', '<u2'), ('y', '<u2'), ('co', 'u1'), ('z', 'u1'), ('c', '<u2')])
    rec['r'] = ref[ids]; rec['x'] = lx; rec['y'] = ly; rec['co'] = coll[ids]; rec['c'] = cl[ids]
    buf.write(rec.tobytes()); idx.append(buf.tell())
open(f'{OUT}/leaves.bin', 'wb').write(buf.getvalue())
np.array(idx, dtype='<u8').tofile(f'{OUT}/leaves.idx'); lk.tofile(f'{OUT}/leaves.keys.u64')
np.array([int(morton(np.array([L[1]], np.uint64), np.array([L[2]], np.uint64))[0]) << (2 * (D - L[0])) for L in leaves], dtype='<u8').tofile(f'{OUT}/leaves.start.u64')

# ---- overview -----------------------------------------------------------------------------------------------------
H, _, _ = np.histogram2d(xy[:, 1], xy[:, 0], bins=2048, range=[[0, 1], [0, 1]])
v = np.log1p(H); v = (255 * v / v.max()).astype(np.uint8)
Image.fromarray(v).convert('RGB').save(f'{OUT}/overview.webp', quality=80)

json.dump(clusters, open(f'{OUT}/clusters.json', 'w'))
colours = ['#9a9a9a', '#e0a040', '#50b0e0']
manifest = dict(format='map2d-1', name='viewer-synth', n_rows=int(N), max_depth=D, leaf_max=LEAF_MAX, tile_cells=TILE_CELLS,
                thumb_px=PX,
                collections=[dict(id=0, key='monet', name='MONET (synthetic layout)', n=N_BASE, kind='base', colour=colours[0], licence='mixed'),
                             dict(id=1, key='near_set', name='Docking test set', n=N_NEAR, kind='near', colour=colours[1], licence='test'),
                             dict(id=2, key='far_set', name='Island test set', n=N_FAR, kind='far', colour=colours[2], licence='test')],
                thumb_stores=dict(ref='u32: store = ref >>> 28; store 0 (sharded): shard = (ref >>> 14) & 0x3FFF, row = ref & 0x3FFF',
                                  stores=[dict(id=0, key='monet', kind='sharded', px=128, blob='/hunt-lab/data/monet-thumbs128/{shard:04d}.blob',
                                               offsets='/hunt-lab/data/monet-thumbs128/{shard:04d}.offsets.u64')]),
                levels=levels, scores={}, built=dict(command=' '.join(sys.argv), time=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())))
json.dump(manifest, open(f'{OUT}/manifest.json', 'w'), indent=1, default=int)
open(f'{OUT}/README.md', 'w').write(__doc__ + f'\nN={N}, D={D}, leaves={len(leaves)}, tiles={nt}. Viewer-owned scaffold; not a real map.\n')
print('done')
