"""Data for the hunt-grid moonshine article (gsv:~/.agent/moonshine/hunt-grid -> /data2/hunt-lab/grid-article/hunt-grid).

Run (CPU only, single process, ~2 min, peak RSS ~3 GB):
  /data/latent-basemap/umap06dev-env/bin/python pipeline/grid-article/build_data.py [blocks] [scale] [interior]

Writes into <article>/public/data/:
  blocks-<name>.bin   little-endian u32 pairs (cell code, count) for every occupied cell, all G concatenated.
                      code = (i*G + j)*G + k.   Index (u32 offset, block count per G) in index.json.
  index.json          {name: {n, label, kind, frame, G: {G: [offset_u32, blocks]}}}
  interior-<block>.bin + interior-<block>.webp + interior.json   (see interior())
and a copy of the derived statistics to studies/grid-article/derived.json.

Sources (all read-only):
  BL block lists      /data2/hunt-lab/grid/results/blocks_<layout>.json  (grid study, uniform mode, G in 6..40)
  scale substrates    /data2/hunt-lab/scale/<name>/coords3d[_tight].f32.npy  (unit cube; cell = min(floor(c*G), G-1))
  interiors           /data2/hunt-lab/grid/results/interior_coords/<block>_3d.npy (raw per-block UMAP, grid study),
                      /data2/hunt-lab/grid/world-v1/{assign.npz, blocks/<id>.bin, thumbs/}
"""
import io, json, struct, sys
from pathlib import Path
import numpy as np

LAB = Path('/home/enjalot/code/latent-hunt-lab')
sys.path.insert(0, str(LAB / 'pipeline/grid'))
OUT = Path('/data2/hunt-lab/grid-article/hunt-grid/public/data')
GRID = Path('/data2/hunt-lab/grid')
SCALE = Path('/data2/hunt-lab/scale')
SCALE_GS = [6, 8, 10, 12, 16, 20, 24, 32, 40, 48]
BL_LAYOUTS = [('old', 'BL 1.08M, existing game layout'), ('c_md00', 'BL, fresh, min_dist 0'), ('c_md03', 'BL, fresh, min_dist 0.3'),
              ('c_md06', 'BL 1.08M, fresh layout (min_dist 0.6)'), ('c_md099', 'BL, fresh, min_dist 0.99')]
SCALE_SETS = [('monet-2m', 'coords3d.f32.npy', 'MONET 2M', 'shared MONET frame (0.1-99.9 pct of the 104M layout)'),
              ('monet-19m', 'coords3d.f32.npy', 'MONET 19M', 'shared MONET frame'),
              ('monet-104m', 'coords3d.f32.npy', 'MONET 104M', 'shared MONET frame'),
              ('openalex-2m', 'coords3d_tight.f32.npy', 'OpenAlex 2M', 'tight frame (1-99 pct, 1.58% of points clipped to faces)'),
              ('openalex-24m', 'coords3d_tight.f32.npy', 'OpenAlex 24M', 'tight frame (1-99 pct)'),
              ('openalex-2m-std', 'coords3d.f32.npy', 'OpenAlex 2M, standard frame', 'standard frame (0.1-99.9 pct), stretched by far islands'),
              ('openalex-24m-std', 'coords3d.f32.npy', 'OpenAlex 24M, standard frame', 'standard frame (0.1-99.9 pct)')]


def load_index():
    p = OUT / 'index.json'
    return json.loads(p.read_text()) if p.exists() else {}


def save_index(ix):
    (OUT / 'index.json').write_text(json.dumps(ix, separators=(',', ':')))


def write_set(ix, name, label, kind, n, frame, per_g):
    """per_g: {G: (codes u32, counts u32)}"""
    off = 0; parts = []; gi = {}
    for G, (code, cnt) in sorted(per_g.items()):
        a = np.empty((len(code), 2), '<u4'); a[:, 0] = code; a[:, 1] = cnt
        parts.append(a.ravel()); gi[str(G)] = [off, int(len(code))]; off += 2 * len(code)
    np.concatenate(parts).tofile(OUT / f'blocks-{name}.bin')
    ix[name] = {'n': int(n), 'label': label, 'kind': kind, 'frame': frame, 'G': gi}
    print(name, n, {g: v[1] for g, v in gi.items()}, flush=True)


def blocks(ix):
    for name, label in BL_LAYOUTS:
        d = json.load(open(GRID / f'results/blocks_{name}.json')); per = {}
        for key, v in d.items():
            mode, G = key.split('/')
            if mode != 'uniform': continue
            G = int(G); a = np.asarray(v['ijkc'], np.int64).reshape(-1, 4)
            assert v['dims'] == [G, G, G]
            per[G] = (((a[:, 0] * G + a[:, 1]) * G + a[:, 2]).astype('<u4'), a[:, 3].astype('<u4'))
        n = int(per[12][1].sum())
        write_set(ix, name, label, 'measured', n, 'grid study frame (robust 0.1-99.9 pct, cubified)', per)


def scale(ix, derived):
    for name, fn, label, frame in SCALE_SETS:
        src = name.replace('-std', '')
        c = np.load(SCALE / src / fn, mmap_mode='r'); n = len(c); per = {}
        acc = {G: np.zeros(G ** 3, np.int64) for G in SCALE_GS}
        for s in range(0, n, 4_000_000):
            x = np.asarray(c[s:s + 4_000_000], np.float32)
            for G in SCALE_GS:
                ijk = np.minimum((x * G).astype(np.int64), G - 1)   # the scale agent's rule
                acc[G] += np.bincount((ijk[:, 0] * G + ijk[:, 1]) * G + ijk[:, 2], minlength=G ** 3)
        rows = []
        for G in SCALE_GS:
            code = np.flatnonzero(acc[G]); cnt = acc[G][code]; per[G] = (code.astype('<u4'), cnt.astype('<u4'))
            k = cnt[cnt >= 10]
            rows.append({'G': G, 'occupied': int(len(cnt)), 'blocks_ge10': int(len(k)), 'median_ge10': float(np.median(k)),
                         'typical': float((cnt.astype(float) ** 2).sum() / cnt.sum()), 'largest': int(cnt.max()),
                         'images_lt10': int(cnt[cnt < 10].sum())})
        derived['scale'][name] = {'n': n, 'coords': str(SCALE / src / fn), 'frame': frame, 'rows': rows}
        write_set(ix, name, label, 'measured', n, frame, per)


def interior(derived):
    """For four blocks of world-v1: both normalisations of the raw 3D interior UMAP (so the page can blend
    alpha itself, exactly as pipeline/grid/interior_norm.py does), the exact within-block 10-NN of up to 1,500
    query images (interior.local_truth), and a 24 px thumbnail atlas of up to 2,025 sampled images.
    interior-<b>.bin: i16 cube[n*3], i16 rank[n*3] (value/32767 in [-1,1]), u32 q[nq], u32 knn[nq*k], u32 sample[S]."""
    from PIL import Image
    from common import pca, SUBSETS
    from interior import normalise, local_truth
    A = np.load(GRID / 'world-v1/assign.npz'); blk = A['block']
    PICK = [(366, 'small'), (230, 'median'), (99, 'typical image’s block'), (62, 'largest')]
    TILE = 24; meta = []
    for bid, role in PICK:
        rows = np.flatnonzero(blk == bid); n = len(rows)
        Y = np.load(GRID / f'results/interior_coords/{bid}_3d.npy'); assert len(Y) == n, (bid, len(Y), n)
        cube = normalise(Y, 'cube'); rank = normalise(Y, 'rank')
        q, knn = local_truth(np.asarray(pca()[rows]))
        # thumbnail byte ranges from the bundle
        buf = (GRID / f'world-v1/blocks/{bid}.bin').read_bytes()
        _, bn, L, g, _ = struct.unpack_from('<4sIIHH', buf, 0); assert bn == n
        o = 16
        def take(dt, count):
            nonlocal o
            a = np.frombuffer(buf, dt, count, o); o += a.nbytes; return a
        brow = take('<u4', n); take('<i2', n * 3); take('<u2', n); take('<u2', L * 3); take('<u4', L + 1); take('<u4', L)
        sub = take('u1', n); th = take('<u4', n); off = take('<u4', n); ln = take('<u2', n)
        pos = {int(r): i for i, r in enumerate(brow)}
        rng = np.random.default_rng(0); S = min(n, 2025)
        samp = np.sort(rng.choice(n, S, replace=False)) if S < n else np.arange(n)
        side = int(np.ceil(np.sqrt(S))); atlas = Image.new('RGB', (side * TILE, int(np.ceil(S / side)) * TILE), (128, 128, 128))
        for t, i in enumerate(samp):
            b = pos[int(rows[i])]
            with open(GRID / f'world-v1/thumbs/bl/{SUBSETS[sub[b]]}/{int(th[b]) // 2048:05d}.blob', 'rb') as f:
                f.seek(int(off[b])); raw = f.read(int(ln[b]))
            im = Image.open(io.BytesIO(raw)).convert('RGB'); w, h = im.size; m = min(w, h)
            im = im.crop(((w - m) // 2, (h - m) // 2, (w - m) // 2 + m, (h - m) // 2 + m)).resize((TILE, TILE), Image.LANCZOS)
            atlas.paste(im, ((t % side) * TILE, (t // side) * TILE))
        atlas.save(OUT / f'interior-{bid}.webp', quality=70, method=6)
        q16 = lambda P: np.round(np.clip(P, -1, 1) * 32767).astype('<i2')
        with open(OUT / f'interior-{bid}.bin', 'wb') as f:
            for a in (q16(cube), q16(rank), q.astype('<u4'), knn.astype('<u4'), samp.astype('<u4')): f.write(a.tobytes())
        meta.append({'block': bid, 'role': role, 'n': n, 'nq': int(len(q)), 'k': int(knn.shape[1]), 'samples': int(S), 'atlasSide': side, 'tile': TILE,
                     'built': {'g': int(g), 'leaves': int(L)}})
        print('interior', bid, n, S, flush=True)
    (OUT / 'interior.json').write_text(json.dumps(meta))
    derived['interior'] = meta


if __name__ == '__main__':
    what = sys.argv[1:] or ['blocks', 'scale', 'interior']
    OUT.mkdir(parents=True, exist_ok=True); ix = load_index()
    dp = LAB / 'studies/grid-article/derived.json'
    derived = json.loads(dp.read_text()) if dp.exists() else {}
    derived.setdefault('scale', {})
    if 'blocks' in what: blocks(ix)
    if 'scale' in what: scale(ix, derived)
    if 'interior' in what: interior(derived)
    save_index(ix); dp.write_text(json.dumps(derived, indent=1))
