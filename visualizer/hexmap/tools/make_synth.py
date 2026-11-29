"""Synthetic hexmap-1 bundle (before baking) for testing the visualizer: python make_synth.py <out dir>  (numpy, pillow)

Territories are grown on a pointy-top axial grid from random centres (one hexagon of water between clusters, two
between families). Pictures are generated (coloured shapes with a number) into a single-blob store inside the bundle,
so nothing outside the repository is needed. Collections: a base, one docking test set and one island set.
Bake it with pipeline/hexmap/bake.py; tools/make_test_bundle.sh does all of it.
"""
import io, json, math, os, sys, time
import numpy as np
from PIL import Image, ImageDraw

OUT = sys.argv[1]
rng = np.random.default_rng(11)
NB = [(1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1)]
center = lambda q, r: (math.sqrt(3) * (q + r / 2), 1.5 * r)
def hexdist(a, b): dq, dr = a[0] - b[0], a[1] - b[1]; return (abs(dq) + abs(dr) + abs(dq + dr)) // 2
def axial(x, y):
    r = y / 1.5; q = x / math.sqrt(3) - r / 2
    rq, rr, rs = round(q), round(r), round(-q - r)
    dq, dr, ds = abs(rq - q), abs(rr - r), abs(rs + q + r)
    if dq > dr and dq > ds: rq = -rr - rs
    elif dr > ds: rr = -rq - rs
    return int(rq), int(rr)

# ---- families and clusters ------------------------------------------------------------------------------------
S = float(os.environ.get('SYNTH_SCALE', 4))          # map size: x4 gives ~50K cells, enough for every zoom rung
NF, NC = int(12 * S ** .5), int(150 * S)
fam_c = [(rng.uniform(-60, 60) * S, rng.uniform(-45, 45) * S) for _ in range(NF)]
clusters = []
for k in range(NC):
    f = k % NF if k < NC - 2 else NF        # last two: a docking new cluster and an island family
    if f < NF: x, y = fam_c[f][0] + rng.normal() * 9 * S ** .5, fam_c[f][1] + rng.normal() * 9 * S ** .5
    elif k == NC - 2: x, y = 75 * S, 0           # docks at the east edge
    else: x, y = -95 * S, 60 * S                     # island out at sea
    clusters.append(dict(id=k, fam=f if k != NC - 2 else int(np.argmax([c[0] for c in fam_c])), x=x, y=y,
                         quota=int(rng.integers(4, 70) * S ** .5), coll=0 if k < NC - 2 else (1 if k == NC - 2 else 2)))
clusters[-1]['fam'] = NF
owner, fam_of = {}, {}
frontier = {c['id']: [axial(c['x'], c['y'])] for c in clusters}
cells_of = {c['id']: [] for c in clusters}
def free(cell, c):
    if cell in owner: return False
    for d in range(1, 3):
        pass
    q, r = cell
    for dq in range(-2, 3):
        for dr in range(-2, 3):
            o = (q + dq, r + dr)
            if o == cell or o not in owner or hexdist(o, cell) > 2: continue
            oc = owner[o]
            if oc == c['id']: continue
            if hexdist(o, cell) == 1: return False                      # one water hexagon between clusters
            if clusters[oc]['fam'] != c['fam']: return False            # two between families
    return True
active = True
while active:
    active = False
    for c in clusters:
        if len(cells_of[c['id']]) >= c['quota']: continue
        fr = frontier[c['id']]
        cx, cy = c['x'], c['y']
        fr.sort(key=lambda h: (center(*h)[0] - cx) ** 2 + (center(*h)[1] - cy) ** 2)
        while fr and not free(fr[0], c): fr.pop(0)
        if not fr:
            continue
        h = fr.pop(0); owner[h] = c['id']; cells_of[c['id']].append(h); active = True
        for dq, dr in NB:
            n = (h[0] + dq, h[1] + dr)
            if n not in owner and n not in fr: fr.append(n)
clusters = [c for c in clusters if cells_of[c['id']]]
print('cells', len(owner), 'clusters', len(clusters))

# ---- thumbnails: a pool of generated pictures in one single-blob store inside the bundle (no external data) ------
K = 600
os.makedirs(f'{OUT}/thumbs', exist_ok=True)
pool, offs = [], [0]
for i in range(K):
    c0 = tuple(int(v) for v in rng.integers(30, 225, 3)); c1 = tuple(int(v) for v in rng.integers(30, 225, 3))
    im = Image.new('RGB', (128, 128), c0); d = ImageDraw.Draw(im)
    for _ in range(3):
        x0, y0 = (int(v) for v in rng.integers(0, 96, 2)); r = int(rng.integers(16, 48))
        (d.ellipse if rng.random() < .5 else d.rectangle)([x0, y0, x0 + r, y0 + r], fill=c1)
    d.text((6, 6), str(i), fill=(255, 255, 255))
    buf = io.BytesIO(); im.save(buf, 'WEBP', quality=80); pool.append(im); offs.append(offs[-1] + buf.tell())
    with open(f'{OUT}/thumbs/synth.blob', 'ab' if i else 'wb') as f: f.write(buf.getvalue())
np.array(offs, dtype='<u8').tofile(f'{OUT}/thumbs/synth.offsets.u64')
def rand_refs(n): return (np.uint32(1 << 28) | rng.integers(0, K, n).astype(np.uint32)).astype(np.uint32)
def square(ref, px): return pool[int(ref) & 0x0FFFFFFF].resize((px, px), Image.LANCZOS)

# ---- cells, members -------------------------------------------------------------------------------------------
os.makedirs(OUT, exist_ok=True)
rec = []; members = io.BytesIO(); idx = [0]; cl_out = []; n_rows = 0
rec_dt = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep', '<u4'), ('cr', 'u1'), ('cg', 'u1'),
                   ('cb', 'u1'), ('flags', 'u1'), ('share', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])
words = ('harbour scenes,portrait studies,botanical plates,street photos,maps and charts,coins,ceramics,textiles,'
         'manuscripts,birds,machines,ships,mountains,interiors,sculpture,posters,furniture,jewellery,insects,'
         'architecture,horses,flowers,faces,armour,clocks,boats,trees,glass,lace,stamps,fish,bridges,dogs').split(',')
fam_words = ['THE NORTH', 'OLD OBJECTS', 'PEOPLE', 'PLACES', 'NATURE', 'MADE THINGS', 'PRINT', 'SPORT', 'FOOD', 'SCREENS',
             'ANIMALS', 'ART', 'ISLAND TEST SET']
for c in clusters:
    hs = sorted(cells_of[c['id']], key=lambda h: (h[1], h[0]))
    start = len(rec); tot = 0; mix = {}
    for h in hs:
        n = int(rng.integers(40, 90)) if rng.random() > 0.04 else int(rng.integers(200, 3000)); refs = rand_refs(n); tot += n
        m = np.zeros(n, dtype=[('ref', '<u4'), ('coll', 'u1'), ('slot', 'u1'), ('res', '<u2')])
        m['ref'] = refs; m['coll'] = c['coll']; m['slot'] = np.arange(n)
        members.write(m.tobytes()); idx.append(members.tell())
        col = np.asarray(square(refs[0], 8)).reshape(-1, 3).mean(0).astype(np.uint8)
        new = c['coll'] != 0
        rec.append((h[0], h[1], c['id'], n, refs[0], col[0], col[1], col[2], (1 if new else 0) | (2 if new else 0),
                    255 if new else 0, c['coll'], int(rng.integers(0, 256)), 0))
    key = ['base', 'near_set', 'far_set'][c['coll']]
    xs = [center(*h) for h in hs]
    lab = min(xs, key=lambda p: sum((p[0] - u) ** 2 + (p[1] - v) ** 2 for u, v in xs))
    cl_out.append(dict(id=c['id'], name=words[c['id'] % len(words)] + ('' if c['id'] < len(words) else f' {c["id"] // len(words) + 1}'),
                       name_overlap=round(float(rng.uniform(0.2, 0.95)), 3), family=c['fam'], n=tot, n_cells=len(hs), cell_start=start,
                       state='new' if c['coll'] else 'base', collection_mix={key: tot}, label=[round(lab[0], 3), round(lab[1], 3)],
                       rep=[int(r[4]) for r in rec[start:start + 8]]))
    n_rows += tot
cells = np.array(rec, dtype=rec_dt)
cells.tofile(f'{OUT}/cells.bin')
open(f'{OUT}/members.bin', 'wb').write(members.getvalue()); np.array(idx, dtype='<u8').tofile(f'{OUT}/members.idx')
json.dump(cl_out, open(f'{OUT}/clusters.json', 'w'))
fams = []
for f in range(NF + 1):
    cs = [c for c in cl_out if c['family'] == f]
    if not cs: continue
    pts = [center(int(q), int(r)) for c in cs for q, r in zip(cells['q'][c['cell_start']:c['cell_start'] + c['n_cells']], cells['r'][c['cell_start']:c['cell_start'] + c['n_cells']])]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    fams.append(dict(id=f, name=fam_words[f] if f < len(fam_words) - 1 and f < NF else (fam_words[-1] if f == NF else f'FAMILY {f}'), n=sum(c['n'] for c in cs), n_clusters=len(cs), clusters=[c['id'] for c in cs],
                     label=[round(float(np.mean(xs)), 3), round(float(np.mean(ys)), 3)], bbox=[min(xs), min(ys), max(xs), max(ys)]))
json.dump(fams, open(f'{OUT}/families.json', 'w'))

# ---- atlas ----------------------------------------------------------------------------------------------------
blocks = {}
for i, c in enumerate(cells): blocks.setdefault((int(c['q']) // 16, int(c['r']) // 16), []).append(i)
for px in (32, 96):
    os.makedirs(f'{OUT}/atlas/{px}', exist_ok=True)
    for (bq, br), ids in blocks.items():
        sheet = Image.new('RGBA', (16 * px, 16 * px), (0, 0, 0, 0))
        for i in ids:
            c = cells[i]; sheet.paste(square(c['rep'], px), ((int(c['q']) - 16 * bq) * px, (int(c['r']) - 16 * br) * px))
        sheet.save(f'{OUT}/atlas/{px}/{bq}_{br}.webp', quality=78)
# ---- preview levels: cells grouped by the coarse hexagon (cube-round of (q, r) / 2^L) within one cluster -------
def cround(qf, rf):
    sf = -qf - rf; q, r, s_ = math.floor(qf + .5), math.floor(rf + .5), math.floor(sf + .5)
    dq, dr, ds = abs(q - qf), abs(r - rf), abs(s_ - sf)
    if dq > dr and dq > ds: q = -r - s_
    elif dr > ds: r = -q - s_
    return int(q), int(r)
lod_meta = []
for L in (1, 2, 3):
    f = 2 ** L; groups = {}
    for i, c in enumerate(cells): groups.setdefault((int(c['cluster']), *cround(int(c['q']) / f, int(c['r']) / f)), []).append(i)
    keys = sorted(groups, key=lambda k: (k[0], k[2], k[1]))
    recs = []
    for (cl, Q, R) in keys:
        ids = groups[(cl, Q, R)]
        cx, cy = center(Q * f, R * f)
        best = min(ids, key=lambda i: ((center(int(cells['q'][i]), int(cells['r'][i]))[0] - cx) ** 2 + (center(int(cells['q'][i]), int(cells['r'][i]))[1] - cy) ** 2, -int(cells['count'][i])))
        b = cells[best]; tot = min(65535, int(cells['count'][ids].astype(np.int64).sum()))
        recs.append((Q, R, cl, tot, b['rep'], b['cr'], b['cg'], b['cb'], int(np.bitwise_or.reduce(cells['flags'][ids])), int(cells['share'][ids].max()), b['coll'], b['packing'], 0))
    arr = np.array(recs, dtype=rec_dt); arr.tofile(f'{OUT}/lod{L}.bin')
    os.makedirs(f'{OUT}/atlas/96/L{L}', exist_ok=True)
    for s0 in range(0, len(arr), 256):
        sheet = Image.new('RGBA', (16 * 96, 16 * 96), (0, 0, 0, 0))
        for g in range(s0, min(len(arr), s0 + 256)): sheet.paste(square(arr['rep'][g], 96), ((g % 16) * 96, ((g // 16) % 16) * 96))
        sheet.save(f'{OUT}/atlas/96/L{L}/{s0 // 256}.webp', quality=78)
    lod_meta.append(dict(level=L, n=len(arr), file=f'lod{L}.bin', sheets=(len(arr) + 255) // 256, px=96,
                         grouping='cube-round(q / 2^L, r / 2^L) with floor(x + 0.5), within the cell cluster'))
    print('lod', L, len(arr))
X = [center(int(c['q']), int(c['r'])) for c in cells]
bounds = [min(p[0] for p in X) - 2, min(p[1] for p in X) - 2, max(p[0] for p in X) + 2, max(p[1] for p in X) + 2]
manifest = dict(format='hexmap-1', name=os.path.basename(OUT.rstrip('/')), title='Synthetic test map', n_rows=int(n_rows), n_cells=len(cells), n_clusters=len(cl_out), n_families=len(fams),
                cell_target=64, bounds=bounds,
                grid=dict(orientation='pointy', radius=1, axial='x = sqrt(3)*(q + r/2), y = 1.5*r'),
                collections=[dict(id=0, key='base', name='Synthetic base', n=0, kind='base', colour='#c8ccd4', licence='test data'),
                             dict(id=1, key='near_set', name='Docking test set', n=0, kind='near', colour='#e0a458', licence='test'),
                             dict(id=2, key='far_set', name='Island test set', n=0, kind='far', colour='#5fb3e0', licence='test')],
                thumb_stores=dict(ref='u32: store = ref >>> 28; store 1 (single): row = ref & 0x0FFFFFFF',
                                  stores=[dict(id=1, key='synth', kind='single', px=128, blob='thumbs/synth.blob', offsets='thumbs/synth.offsets.u64')]),
                atlas=dict(block=16, sizes=[32, 96], blocks=[list(b) for b in blocks]), lod=lod_meta, scores={},
                built=dict(command=' '.join(sys.argv), utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())))
for col in manifest['collections']: col['n'] = int(cells['count'][cells['coll'] == col['id']].astype(np.int64).sum())
json.dump(manifest, open(f'{OUT}/manifest.json', 'w'), indent=1)
open(f'{OUT}/README.md', 'w').write(__doc__ + f'\n{len(cells)} cells, {len(cl_out)} clusters, {len(fams)} families, {n_rows} pictures. Viewer-owned scaffold.\n')
print('done', len(cells), n_rows, len(blocks))
