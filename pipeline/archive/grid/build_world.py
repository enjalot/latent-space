"""Build a two-level world bundle (top.json + per-block interiors + thumbnail textures).
Usage: python build_world.py <out_dir> <layout> <mode> <G> <T> <rule> [--leaf 12] [--gmax 16] [--nn 15] [--md 0.3] [--region N] [--stage top|interiors|all]
See world-v1/README.md (written by this script) for the schema.
"""
import os, sys, time, struct, argparse
os.environ.setdefault('NUMBA_NUM_THREADS', '1'); os.environ.setdefault('OMP_NUM_THREADS', '1'); os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
import warnings; warnings.filterwarnings('ignore')
import numpy as np
from common import *
from absorb import absorb, cell_pos, block_tables
from interior import fit_interior, normalise, leaf_cells, local_centre

PALETTE = ['#b26f63', '#b97f93', '#86557a', '#c99ac6', '#9d8fd0', '#6560a8', '#4a8c86', '#92c4ad', '#7e9a68', '#4f6e55']  # the game's cluster palette


def blend(Y, alpha):
    """interior normalisation (study 4b): alpha 0 = shape-preserving cube frame, 1 = per-axis rank transform (equal mass)."""
    return ((1 - alpha) * normalise(Y, 'cube') + alpha * normalise(Y, 'rank')).astype(np.float32)


def inner_g(P, leaf, gmax):
    """adaptive leaf grid: the g in [1, gmax] whose mean occupied leaf is closest (log) to `leaf` images."""
    best = (9e9, 1); n = len(P)
    for g in range(1, gmax + 1):
        f, _ = leaf_cells(P, g); m = n / len(np.unique(f)); d = abs(np.log(m / leaf))
        if d < best[0]: best = (d, g)
        if m < leaf / 1.5: break
    return best[1]


def reps_kmeans(Zb, rows, k, seed=0):
    """summarise a block: k-means in embedding space, one medoid per cluster, biggest cluster first."""
    from sklearn.cluster import KMeans
    n = len(rows)
    X = Zb
    if n <= k:
        m = X.mean(0); return rows[np.argsort(-(X @ m))].tolist()
    sel = np.arange(n) if n <= 4000 else np.sort(np.random.default_rng(seed).choice(n, 4000, replace=False))
    km = KMeans(n_clusters=k, n_init=1, max_iter=25, random_state=seed).fit(X[sel])
    c = km.cluster_centers_ / np.linalg.norm(km.cluster_centers_, axis=1, keepdims=True)
    out = []
    for j in np.argsort(-np.bincount(km.labels_, minlength=k)):
        mem = sel[km.labels_ == j]
        if len(mem): out.append(int(rows[mem[np.argmax(X[mem] @ c[j])]]))
    return out


def reps_fps(Zb, rows, k, trim=0.9):
    """medoid + farthest-point sampling (cosine) over the most central `trim` share of the block."""
    m = Zb.mean(0); m /= np.linalg.norm(m); s = Zb @ m; order = np.argsort(-s); keep = order[:max(k, int(len(order) * trim))]
    X = Zb[keep]; pick = [0]; d = 1 - X @ X[0]
    while len(pick) < min(k, len(keep)):
        j = int(np.argmax(d)); pick.append(j); d = np.minimum(d, 1 - X @ X[j])
    return rows[keep[pick]].tolist()


def reps_central(Zb, rows, k):
    m = Zb.mean(0); return rows[np.argsort(-(Zb @ m))[:k]].tolist()


def reps_random(Zb, rows, k, seed=0):
    return np.random.default_rng(seed).choice(rows, min(k, len(rows)), replace=False).tolist()


def mosaic(thumbs, rows, side, px):
    from PIL import Image
    im = Image.new('RGB', (side * px, side * px), '#101820'); rows = list(rows)
    if not rows: return im
    for i in range(side * side):
        im.paste(thumbs.square(rows[i % len(rows)], px), ((i % side) * px, (i // side) * px))
    return im


_T = None
def _interior(job):
    """worker: one block interior -> blocks/<id>.bin + atlas32/<id>.webp + atlas64/<id>.webp"""
    global _T
    from PIL import Image
    out, bid, rows, a = job
    if _T is None: _T = Thumbs()
    t = time.time(); Zb = np.asarray(pca()[rows]); n = len(rows)
    Y = fit_interior(Zb, a['nn'], a['md'], 3, seed=0); P = blend(Y, a['alpha'])
    g = inner_g(P, a['leaf'], a['gmax']); f, ijk = leaf_cells(P, g)
    order = np.argsort(f, kind='stable'); rows = rows[order]; P = P[order]; f = f[order]; ijk = ijk[order]; Zb = Zb[order]
    cells, start = np.unique(f, return_index=True); L = len(cells); leaf = np.searchsorted(cells, f).astype(np.uint16)
    bounds = np.append(start, n).astype(np.uint32)
    X = local_centre(Zb); rep = np.empty(L, np.uint32)
    for l in range(L):
        s, e = bounds[l], bounds[l + 1]; m = X[s:e].mean(0); rep[l] = rows[s + int(np.argmax(X[s:e] @ m))]
    pt = _T.points[rows]; sub = pt['subset'].astype(np.uint8); th = pt['thumb'].astype(np.uint32)
    off = np.empty(n, np.uint32); ln = np.empty(n, np.uint16)
    for si, name in enumerate(SUBSETS):
        mk = sub == si
        if mk.any(): o = _T.offsets[name][th[mk]]; off[mk] = o[:, 0]; ln[mk] = o[:, 1]
    with open(out / 'blocks' / f'{bid}.bin', 'wb') as fh:
        fh.write(struct.pack('<4sIIHH', b'HLB1', n, L, g, 3))
        fh.write(rows.astype('<u4').tobytes()); fh.write(np.round(P * 32767).astype('<i2').tobytes()); fh.write(leaf.astype('<u2').tobytes())
        fh.write(ijk[bounds[:-1]].astype('<u2').tobytes()); fh.write(bounds.astype('<u4').tobytes()); fh.write(rep.astype('<u4').tobytes())
        fh.write(sub.tobytes()); fh.write(th.astype('<u4').tobytes()); fh.write(off.astype('<u4').tobytes()); fh.write(ln.astype('<u2').tobytes())
    side = int(np.ceil(np.sqrt(L))); sizes = {}
    tiles = [_T.square(int(x), 64) for x in rep]
    for px in (32, 64):
        im = Image.new('RGB', (side * px, side * px), '#101820')
        for i, tl in enumerate(tiles):
            im.paste(tl if px == 64 else tl.resize((32, 32), Image.Resampling.LANCZOS), ((i % side) * px, (i // side) * px))
        p = out / f'atlas{px}' / f'{bid}.webp'; im.save(p, 'WEBP', quality=70, method=4); sizes[px] = p.stat().st_size
    c = np.diff(bounds)
    return {'id': int(bid), 'g': g, 'leaves': int(L), 'leafMed': float(np.median(c)), 'leafMean': round(float(c.mean()), 1), 'leafP90': float(np.percentile(c, 90)), 'leafMax': int(c.max()), 'fill': round(L / g ** 3, 3), 'atlasSide': side,
            'binBytes': (out / 'blocks' / f'{bid}.bin').stat().st_size, 'atlas32Bytes': sizes[32], 'atlas64Bytes': sizes[64], 'wall': round(time.time() - t, 2)}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('out'); ap.add_argument('layout'); ap.add_argument('mode'); ap.add_argument('G', type=int); ap.add_argument('T', type=int); ap.add_argument('rule')
    ap.add_argument('--leaf', type=float, default=12); ap.add_argument('--gmax', type=int, default=20); ap.add_argument('--alpha', type=float, default=0.5); ap.add_argument('--nn', type=int, default=15); ap.add_argument('--md', type=float, default=0.3)
    ap.add_argument('--region', type=int, default=0, help='only build interiors for the N blocks nearest the densest block (0 = all)')
    ap.add_argument('--stage', default='all')
    a = ap.parse_args(); out = Path(a.out)
    for d in ('blocks', 'atlas32', 'atlas64', 'mosaics'): (out / d).mkdir(parents=True, exist_ok=True)
    from PIL import Image
    from sklearn.cluster import KMeans
    Z = np.asarray(pca()); xyz = layout(a.layout)
    ijk, dims, pos = cell_pos(xyz, a.mode, a.G); f = flat(ijk, dims)
    ab = absorb(f, ijk, dims, Z, pos, a.T, a.rule)
    surv = np.flatnonzero(ab['surv']); remap = np.full(len(ab['cnt']), -1); remap[surv] = np.arange(len(surv))
    block = remap[ab['new']].astype(np.int32); assert (block >= 0).all(); B = len(surv)
    np.savez(out / 'assign.npz', block=block, moved=ab['moved'], ijk=ab['b_ijk'][surv], dims=np.array(dims))
    order = np.argsort(block, kind='stable'); bounds = np.searchsorted(block[order], np.arange(B + 1))
    rows_of = [order[bounds[b]:bounds[b + 1]] for b in range(B)]
    cnt = np.diff(bounds); native = ab['cnt'][surv]
    # block mean embeddings after absorption -> cluster hint (k=10 spherical k-means, like the game's distant tints)
    M = np.stack([Z[r_].mean(0) for r_ in rows_of]); M /= np.linalg.norm(M, axis=1, keepdims=True)
    km = KMeans(n_clusters=10, n_init=8, random_state=0).fit(M, sample_weight=np.sqrt(cnt)); lab = km.labels_
    rank = np.argsort(-np.bincount(lab, weights=cnt, minlength=10)); rl = np.empty(10, int); rl[rank] = np.arange(10); lab = rl[lab]
    bijk = ab['b_ijk'][surv]; centre = bijk + .5 - np.array(dims) / 2
    if a.stage in ('all', 'top'):
        T = Thumbs(); blocks = []; t0 = time.time()
        side = int(np.ceil(np.sqrt(B))); atlas4 = Image.new('RGB', (side * 128, side * 128), '#101820'); atlas8 = Image.new('RGB', (side * 256, side * 256), '#101820'); atlas1 = Image.new('RGB', (side * 64, side * 64), '#101820')
        for b in range(B):
            rw = rows_of[b]; Zb = Z[rw]; r16 = reps_kmeans(Zb, rw, 16); r64 = reps_kmeans(Zb, rw, 64)
            m = Zb.mean(0); med = int(rw[np.argmax(Zb @ m)]); coh = float((Zb @ (m / np.linalg.norm(m))).mean())
            m4 = mosaic(T, r16, 4, 32); m8 = mosaic(T, r64, 8, 32); m4.save(out / 'mosaics' / f'{b}.webp', 'WEBP', quality=75, method=4)
            mosaic(T, r16, 4, 64).save(out / 'mosaics' / f'{b}_256.webp', 'WEBP', quality=75, method=4)
            atlas4.paste(m4, ((b % side) * 128, (b // side) * 128)); atlas8.paste(m8, ((b % side) * 256, (b // side) * 256)); atlas1.paste(T.square(med, 64), ((b % side) * 64, (b // side) * 64))
            blocks.append({'id': b, 'ijk': bijk[b].tolist(), 'center': [round(float(x), 3) for x in centre[b]], 'size': 1, 'count': int(cnt[b]), 'native': int(native[b]), 'absorbed': int(cnt[b] - native[b]),
                           'medoid': med, 'reps': r16, 'reps64': r64, 'cluster': int(lab[b]), 'color': PALETTE[lab[b]], 'coherence': round(coh, 3)})
            if b % 50 == 0: print('top', b, B, round(time.time() - t0), flush=True)
        tex = {}
        for name, im in (('top-mosaic-4x4-32.webp', atlas4), ('top-mosaic-8x8-32.webp', atlas8), ('top-medoid-64.webp', atlas1)):
            im.save(out / name, 'WEBP', quality=75, method=4); tex[name] = (out / name).stat().st_size
        top = {'version': 1, 'dataset': 'bl-siglip2-1m', 'n': int(len(block)), 'config': {'layout': a.layout, 'mode': a.mode, 'G': a.G, 'T': a.T, 'rule': a.rule,
               'inner': {'umap': {'n_neighbors': a.nn, 'min_dist': a.md, 'metric': 'cosine', 'input': 'PCA96, block-local mean-centred'}, 'leafTarget': a.leaf, 'gmax': a.gmax, 'norm': 'blend', 'alpha': a.alpha}},
               'dims': list(map(int, dims)), 'atlasSide': side, 'textures': tex, 'palette': PALETTE, 'thumbs': {'base': 'thumbs/bl', 'subsets': SUBSETS, 'shardRows': 2048}, 'blocks': blocks}
        dump(out / 'top.json', top)
    if a.stage in ('all', 'interiors'):
        from multiprocessing import Pool
        top = json.loads((out / 'top.json').read_text()); ids = np.arange(B)
        if a.region:
            seed = int(np.argmax(cnt)); ids = np.argsort(np.linalg.norm(centre - centre[seed], axis=1))[:a.region]
        jobs = sorted([(out, int(b), rows_of[b], {'nn': a.nn, 'md': a.md, 'leaf': a.leaf, 'gmax': a.gmax, 'alpha': a.alpha}) for b in ids], key=lambda j: -len(j[2]))
        done = {}; t0 = time.time()
        with Pool(12) as p:
            for o in p.imap_unordered(_interior, jobs):
                done[o['id']] = o
                if len(done) % 25 == 0: print('interiors', len(done), len(jobs), round(time.time() - t0), flush=True)
        for b in top['blocks']:
            b['interior'] = done.get(b['id'])
        top['config']['inner'].update(leafTarget=a.leaf, gmax=a.gmax, alpha=a.alpha, norm='blend')
        top['interiorRegion'] = sorted(int(x) for x in ids) if a.region else 'all'
        dump(out / 'top.json', top)
    print('done', flush=True)


if __name__ == '__main__':
    main()
