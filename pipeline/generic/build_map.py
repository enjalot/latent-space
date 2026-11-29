"""Your own hexagon map from a .npy of vectors and a way to get a thumbnail per row.

    python pipeline/generic/build_map.py --vectors emb.npy --thumbs files:paths.txt --out /srv/maps/my-map \
        --work /scratch/my-map-work [--center] [--names placeholder|words|ollama] [--meta meta.parquet --meta-cols title,date]

It calls the public recipe (`python -m basemap.recipe`, from a latent-basemap checkout given by --basemap) for the map
and the existing hexmap code in this repository (pipeline/hexmap, pipeline/world104 writer, pipeline/map2d thumbnail
reader) for the world, without changing either. Steps (each skips itself when its output exists; --steps picks some):

  prep     unit rows as float16 (optionally a random sample, optionally mean-centred first for anisotropic encoders)
  recipe   centroid levels (spherical e-means), a 2D UMAP of the coarsest level (padded with z = 0, given to the recipe
           as `top --positions`), chain, rows; one scale factor so the median ~10,000-row room has radius 0.2306 (the
           unit the recipe's frozen update settings were set in); `rooms --flat` (needed only for a later `update`)
  score    optional: the recipe's wider score on 1,024 queries
  layout   display clusters (mass-weighted k-means over the finest centroids' 2D positions, about --cells-per-cluster
           cells each), families (k-means over cluster centres), the `leaf` layout: one hexagon per finest centroid with
           rows, compact patch per cluster, patches spaced with one hexagon of water (two between families)
  thumbs   every row's thumbnail re-encoded to WebP (longest side --thumb-px), sharded blobs + u64 offsets in the bundle
  names    cluster and family names: placeholder ("Region 12"), words (most distinctive words of a metadata text
           column), or ollama (a local model writes names from those words and sample titles; text only, no pictures)
  bundle   the hexmap-1 bundle (pipeline/world104/hexout.py write_bundle)
  bake     pipeline/hexmap/bake.py (baked-4 geometry, far pyramids, labels)
  info     optional per-picture fields for the picture panel (--meta), format info-1 (manifest.baked.info)

The bundle is served as static files; the page (proto/hexmap) opens it with #bundle=<name> when it sits under the page's
data root (on gsv: /data2/hunt-lab/hexmap/<name> -> /hunt-lab/data/hexmap/<name>/). Thumbnail URLs written into the
manifest are absolute paths under --url-root.
"""
from __future__ import annotations

import argparse, gzip, json, math, os, subprocess, sys, time, types
from multiprocessing import get_context
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
for sub in ('hexmap', 'map2d', 'world104'):
    p = str(REPO / 'pipeline' / sub)
    if p not in sys.path:
        sys.path.append(p)
sys.path.insert(0, str(HERE))
from adapters import open_meta, open_thumbs  # noqa: E402

T0 = time.monotonic()


def log(*a):
    print(time.strftime('%H:%M:%S'), f'[{time.monotonic() - T0:7.0f}s]', *a, flush=True)


def jdump(p, obj):
    Path(p).write_text(json.dumps(obj, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o)))


def jload(p, default=None):
    p = Path(p); return json.loads(p.read_text()) if p.exists() else default


class Ctx:
    def __init__(self, a):
        self.a = a; self.work = Path(a.work); self.map = self.work / 'map'; self.out = Path(a.out); self.name = self.out.name
        self.work.mkdir(parents=True, exist_ok=True); self.map.mkdir(parents=True, exist_ok=True)
        self.timing_p = self.work / 'timings.json'; self.timing = jload(self.timing_p, {})

    def done(self, step, t, **kw):
        self.timing[step] = dict(seconds=round(time.monotonic() - t, 1), **kw); jdump(self.timing_p, self.timing)

    def recipe(self, *args):
        env = dict(os.environ); root = str(Path(self.a.basemap).resolve())
        env['PYTHONPATH'] = root + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
        env.setdefault('OMP_NUM_THREADS', str(self.a.threads))
        cmd = [self.a.python or sys.executable, '-m', 'basemap.recipe', *map(str, args)]
        log('recipe:', ' '.join(cmd[2:])); subprocess.run(cmd, check=True, env=env)

    @property
    def vectors(self):
        return self.work / 'vectors.f16.npy'


# ------------------------------------------------------------------ prep
def cone(X, m=100_000, seed=0):
    """Norm of the mean of unit vectors over a sample: ~0 isotropic, > ~0.3 an anisotropic cone."""
    idx = np.sort(np.random.default_rng(seed).choice(len(X), min(m, len(X)), replace=False))
    v = np.asarray(X[idx], np.float32); v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
    return float(np.linalg.norm(v.mean(0)))


def step_prep(c):
    a = c.a; t = time.monotonic()
    if c.vectors.exists():
        log('prep exists'); return
    parts = [np.load(p, mmap_mode='r') for p in a.vectors]; n_all = sum(len(p) for p in parts); d = parts[0].shape[1]
    starts = np.cumsum([0] + [len(p) for p in parts])

    def read(lo, hi):
        out = [np.asarray(p[max(lo, s) - s:min(hi, e) - s], np.float32) for p, s, e in zip(parts, starts[:-1], starts[1:]) if max(lo, s) < min(hi, e)]
        return np.concatenate(out)
    rows = np.arange(n_all) if not a.sample or a.sample >= n_all else np.sort(np.random.default_rng(a.seed).choice(n_all, a.sample, replace=False))
    n = len(rows); CH = 65536

    def chunk(i):          # rows[i:i+CH] as float32
        r = rows[i:i + CH]; v = read(int(r[0]), int(r[-1]) + 1); return v[r - r[0]]
    norms = []; mu = np.zeros(d)
    for i in range(0, n, CH):
        v = chunk(i); nv = np.linalg.norm(v, axis=1); norms.append(nv[:64]); mu += (v / np.maximum(nv[:, None], 1e-12)).sum(0)
    mu /= n; cone_before = float(np.linalg.norm(mu)); nn = np.concatenate(norms)
    log(f'{n:,} of {n_all:,} rows, dim {d}; row norms {nn.min():.3f}..{nn.max():.3f}; mean-of-unit-vectors norm {cone_before:.3f}')
    if cone_before > 0.3 and not a.center:
        log('WARNING: anisotropic cone (> 0.3); cosine neighbours will follow the cone, not the content. Consider --center.')
    out = np.lib.format.open_memmap(c.vectors, mode='w+', dtype=np.float16, shape=(n, d))
    for i in range(0, n, CH):
        v = chunk(i); v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        if a.center:
            v -= mu.astype(np.float32); v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)
        out[i:i + len(v)] = v
    out.flush(); del out
    np.save(c.work / 'rows.npy', rows.astype(np.int64))
    if a.center:
        np.save(c.work / 'center-mean.npy', mu)
    cone_after = cone(np.load(c.vectors, mmap_mode='r'))
    jdump(c.work / 'prep.json', dict(sources=[str(p) for p in a.vectors], rows_source=int(n_all), rows=int(n), dim=int(d), sample=bool(len(rows) < n_all),
                                     center=bool(a.center), cone_before=round(cone_before, 4), cone_after=round(cone_after, 4)))
    log(f'prep: cone {cone_before:.3f} -> {cone_after:.3f}'); c.done('prep', t, rows=int(n))


# ------------------------------------------------------------------ recipe
def chain_sizes(n, rows_per_cell):
    fine = 2 ** int(round(math.log2(max(256, n / rows_per_cell))))
    sizes = [fine]
    while sizes[0] // 8 >= 256 and len(sizes) < 3 and sizes[0] > 2048:
        sizes.insert(0, sizes[0] // 8)
    if len(sizes) == 1:
        sizes.insert(0, max(64, fine // 8))
    return sizes


def step_recipe(c):
    a = c.a; m = c.map; n = len(np.load(c.vectors, mmap_mode='r'))
    sizes = [int(s) for s in a.sizes.split(',')] if a.sizes else chain_sizes(n, a.rows_per_cell)
    t = time.monotonic()
    if not (m / 'levels' / str(sizes[-1]) / 'centroids.npy').exists():
        c.recipe('levels', '--map', m, '--vectors', c.vectors, '--sizes', ','.join(map(str, sizes)), '--device', a.device); c.done('levels', t, sizes=sizes)
    rec = jload(m / 'recipe.json'); sizes = rec['sizes_coarse_to_fine']
    t = time.monotonic(); raw = c.work / 'top2d-raw.npy'
    if not raw.exists():
        import umap
        C = np.load(m / 'levels' / str(sizes[0]) / 'centroids.npy').astype(np.float32)
        W = umap.UMAP(n_components=2, metric='cosine', n_neighbors=15, min_dist=0.1, random_state=0, init='spectral').fit_transform(C)
        np.save(raw, np.asarray(W, np.float64)); c.done('umap_top', t, k=len(C))
    scaled = c.work / 'top3d-scaled.npy'
    if not scaled.exists():
        # chain on the raw layout to measure the room scale (positions are linear in the top layout, so one factor fixes it)
        t = time.monotonic(); W = np.load(raw); p0 = c.work / 'top3d-raw.npy'; np.save(p0, np.c_[W, np.zeros(len(W))])
        c.recipe('top', '--map', m, '--positions', p0); c.recipe('chain', '--map', m, '--device', a.device)
        Wf = np.load(m / 'world.npz')['W']; s = room_scale(c, Wf); np.save(scaled, np.load(p0) * s)
        jdump(c.work / 'scale.json', dict(scale=s, rule='median radius of ~10,000-row rooms (recipe rooms.room_stats) = 0.2306, the 3D 19.3M map the frozen update settings were set on'))
        c.done('scale', t, scale=s)
    t = time.monotonic()
    rec = jload(m / 'recipe.json')
    if rec.get('top') != f'positions {scaled}':
        c.recipe('top', '--map', m, '--positions', scaled); c.recipe('chain', '--map', m, '--device', a.device); c.done('top_chain', t)
    W = np.load(m / 'world.npz')['W']; assert np.all(W[:, 2] == 0), 'chain left the plane'
    t = time.monotonic()
    if not (m / 'layer.f32.npy').exists() or np.load(m / 'layer.f32.npy', mmap_mode='r').shape[0] != n:
        c.recipe('rows', '--map', m, '--vectors', c.vectors, '--device', a.device, '--threads', a.threads); c.done('rows', t, rows=n)
    L = np.load(m / 'layer.f32.npy', mmap_mode='r'); assert float(np.abs(L[:, 2]).max()) == 0.0, 'rows left the plane'
    t = time.monotonic()
    if not (m / 'rooms.npz').exists():
        c.recipe('rooms', '--map', m, '--flat', '--device', a.device); c.done('rooms', t)


def room_scale(c, Wf):
    from basemap_import import recipe_rooms
    R = recipe_rooms(c.a.basemap)
    I0 = finest_of_rows(c, Wf) if (c.map / 'top15.i32.npy').exists() else None
    if I0 is None:            # rows not placed yet: mass from a nearest-centroid pass over a sample (cheap, enough for a median)
        mass = sample_mass(c, len(Wf))
    else:
        mass = np.bincount(I0, minlength=len(Wf))
    n = len(np.load(c.vectors, mmap_mode='r')); k = max(4, int(round(n / 10_000)))
    node_room, _ = R.cut_rooms_kmeans(Wf, mass, k, seed=0); _, _, rrad = R.room_stats(Wf, mass, node_room, k)
    return float(0.2306 / np.median(rrad))


def finest_of_rows(c, Wf):
    return np.asarray(np.load(c.map / 'top15.i32.npy', mmap_mode='r')[:, 0])


def sample_mass(c, k, m=200_000):
    rec = jload(c.map / 'recipe.json'); C = np.load(c.map / 'levels' / str(rec['sizes_coarse_to_fine'][-1]) / 'centroids.npy').astype(np.float32)
    X = np.load(c.vectors, mmap_mode='r'); n = len(X); idx = np.sort(np.random.default_rng(0).choice(n, min(m, n), replace=False))
    best = np.concatenate([np.argmax(np.asarray(X[idx[i:i + 8192]], np.float32) @ C.T, axis=1) for i in range(0, len(idx), 8192)])
    return np.bincount(best, minlength=k) * (n / len(idx))


def step_score(c):
    t = time.monotonic()
    if (c.map / 'scores.json').exists():
        log('score exists'); return
    c.recipe('score', '--map', c.map, '--vectors', c.vectors, '--queries', c.a.queries, '--device', c.a.device); c.done('score', t)


# ------------------------------------------------------------------ layout (pipeline/hexmap + pipeline/world104 rules)
_P = {}


def _patch_job(k):
    from build_leaf import patch
    m = _P['m'][k]; return k, (patch(_P['P'][m]) if len(m) else None)


def build_patches(P, ccl, ids, workers):
    """pipeline/world104/leaf.py build_patches (same rule, build_leaf.patch per cluster), without importing w104."""
    cq = np.zeros(len(P), np.int64); cr = np.zeros(len(P), np.int64); disp = np.zeros(len(P))
    o = np.argsort(ccl, kind='stable'); st = np.r_[0, np.cumsum(np.bincount(ccl, minlength=int(ccl.max()) + 1))]
    _P.update(P=P, m={int(k): o[st[k]:st[k + 1]] for k in ids})
    with get_context('fork').Pool(workers) as pool:
        for k, r in pool.imap_unordered(_patch_job, sorted(ids, key=lambda k: -len(_P['m'][int(k)])), chunksize=1):
            if r is not None:
                m = _P['m'][k]; cq[m], cr[m], disp[m] = r
    _P.clear(); return cq, cr, disp


def s0_of(W, ccl, A_HEX):
    """pipeline/world104/leaf.py s0_of: area-matched starting scale (median over up to 200 clusters)."""
    v = []; K = int(ccl.max()) + 1
    for k in np.random.default_rng(0).choice(K, min(200, K), replace=False):
        p = W[ccl == k]
        if len(p) > 2:
            rms = np.sqrt(((p - p.mean(0)) ** 2).sum(1).mean()); v.append(np.sqrt(len(p) * A_HEX / np.pi) / (np.sqrt(2) * rms))
    return float(np.median(v))


def step_layout(c):
    a = c.a; lp = c.work / 'layout.npz'
    if lp.exists():
        log('layout exists'); return
    import hexlib as H
    import place as PL
    from sklearn.cluster import KMeans
    from basemap_import import recipe_rooms
    R = recipe_rooms(a.basemap); t = time.monotonic()
    W3 = np.load(c.map / 'world.npz')['W']; W = W3[:, :2]
    I0 = finest_of_rows(c, W3); mass = np.bincount(I0, minlength=len(W)).astype(np.int64); live = np.flatnonzero(mass > 0)
    K = a.clusters or max(2, int(round(len(live) / a.cells_per_cluster)))
    node_cl, _ = R.cut_rooms_kmeans(W3, mass, K, seed=0)
    u, inv = np.unique(node_cl[live], return_inverse=True); K = len(u)            # ids 0..K-1 over clusters with rows
    node_cl2 = np.full(len(W), -1, np.int64); node_cl2[live] = inv
    cmass = np.bincount(inv, weights=mass[live], minlength=K)
    ccen = np.stack([np.bincount(inv, weights=W[live, j] * mass[live], minlength=K) for j in range(2)], 1) / cmass[:, None]
    nf = a.families or int(np.clip(round(math.sqrt(K)), 2, 60))
    fam = KMeans(nf, n_init=4, random_state=0).fit(ccen, sample_weight=np.maximum(cmass, 1)).labels_.astype(np.int64)
    log(f'{len(live):,} cells ({len(W) - len(live)} centroids without rows), {K} clusters, {nf} families; cluster rows median {np.median(cmass):.0f}')
    P0 = W[live]; ccl = inv
    s0 = s0_of(P0, ccl, H.A_HEX); ids = np.random.default_rng(1).choice(K, min(150, K), replace=False); ladder = {}
    sub = np.flatnonzero(np.isin(ccl, ids)); remap = {int(k): i for i, k in enumerate(ids)}; cl2 = np.array([remap[int(k)] for k in ccl[sub]])
    nk = np.bincount(cl2); Rk = np.sqrt(nk * H.A_HEX / np.pi)
    for f in (0.5, 0.7, 1.0, 1.4, 2.0):
        _, _, disp = build_patches(P0[sub] * s0 * f, cl2, range(len(ids)), a.threads); mv = disp / Rk[cl2]
        ladder[f'{f:g}'] = dict(S=round(s0 * f, 3), median_move_patch_radii=round(float(np.median(mv)), 3))
    best = min(ladder, key=lambda k: ladder[k]['median_move_patch_radii']); S = ladder[best]['S']; log(f'scale ladder {ladder} -> S = {S}')
    cq, cr, disp = build_patches(P0 * S, ccl, range(K), a.threads)
    tq, tr, start, it, cen = PL.space(cq, cr, ccl, fam, K, f=1.3)
    fq, fr = cq + tq[ccl], cr + tr[ccl]
    o = np.lexsort((fq, fr, ccl)); invo = np.empty(len(o), np.int64); invo[o] = np.arange(len(o))
    cell_of_cent = np.full(len(W), -1, np.int64); cell_of_cent[live] = invo
    chk = H.territory_checks(fq[o], fr[o], ccl[o])
    np.savez(lp, S=S, cq=fq[o], cr=fr[o], ccl=ccl[o], cs=np.r_[0, np.cumsum(np.bincount(ccl, minlength=K))], fam=fam, cell_of_cent=cell_of_cent,
             cmass=cmass, site_disp=disp[o], spacing_iterations=it)
    jdump(c.work / 'layout.json', dict(cells=int(len(live)), clusters=K, families=nf, S=S, ladder=ladder, spacing_iterations=int(it), territory_checks=chk,
                                       cells_per_cluster=dict(median=float(np.median(np.bincount(ccl))), min=int(np.bincount(ccl).min()), max=int(np.bincount(ccl).max())),
                                       rows_per_cell=dict(median=float(np.median(mass[live])), p95=float(np.percentile(mass[live], 95)), max=int(mass.max()))))
    c.done('layout', t, cells=int(len(live)), clusters=K)


# ------------------------------------------------------------------ thumbnails
_T = {}


def _thumb_job(span):
    from PIL import Image
    import io
    lo, hi = span; out = []
    if 'src' not in _T:
        _T['src'] = open_thumbs(_T['spec'])
    for i in range(lo, hi):
        b = _T['src'].get(int(_T['rows'][i]))
        if b:
            try:
                im = Image.open(io.BytesIO(b)).convert('RGB'); im.thumbnail((_T['px'], _T['px']), Image.Resampling.LANCZOS)
                bio = io.BytesIO(); im.save(bio, 'WEBP', quality=80, method=4); b = bio.getvalue()
            except Exception:
                b = b''
        out.append(b or b'')
    return lo, out


def step_thumbs(c):
    """Shards of --thumb-shard-rows rows (at most 16,384: the page's sharded ref has 14 bits of row and 14 of shard):
    thumbs/<key>/{shard:04d}.blob + {shard:04d}.offsets.u64 (u64, rows + 1). Keeps every object far under Cloudflare's
    512 MB cache limit (10,000 BL thumbnails at 128 px are about 21 MB)."""
    a = c.a; d = c.out / 'thumbs' / a.key; done_p = d / 'store.json'
    if done_p.exists():
        log('thumbs exist'); return
    assert 0 < a.thumb_shard_rows <= 16384
    d.mkdir(parents=True, exist_ok=True); t = time.monotonic()
    rows = np.load(c.work / 'rows.npy'); src = open_thumbs(a.thumbs)
    assert len(src) >= int(rows.max()) + 1, f'thumbnail source has {len(src)} rows, vectors need {int(rows.max()) + 1}'
    del src
    S = a.thumb_shard_rows; n = len(rows); n_sh = (n + S - 1) // S; assert n_sh <= 16384, f'{n_sh} shards: raise --thumb-shard-rows'
    _T.update(spec=a.thumbs, rows=rows, px=a.thumb_px); spans = [(i, min(i + S, n)) for i in range(0, n, S)]
    tot = 0; empty = 0
    with get_context('fork').Pool(a.threads) as pool:
        for k, (lo, out) in enumerate(pool.imap_unordered(_thumb_job, spans, chunksize=1)):
            sh = lo // S; off = np.zeros(len(out) + 1, np.uint64); off[1:] = np.cumsum([len(b) for b in out])
            (d / f'{sh:04d}.blob').write_bytes(b''.join(out)); off.astype('<u8').tofile(d / f'{sh:04d}.offsets.u64')
            tot += int(off[-1]); empty += sum(1 for b in out if not b)
            if k % 20 == 0:
                log(f'thumbs {k + 1}/{n_sh} shards')
    jdump(done_p, dict(n=int(n), shards=int(n_sh), shard_rows=S, bytes=tot, empty=int(empty), px=a.thumb_px,
                       fmt=f'WebP q80 method 4, longest side {a.thumb_px} (Lanczos)'))
    c.done('thumbs', t, bytes=tot, empty=int(empty), shards=int(n_sh))


def thumb_refs(c, n):
    """ref (store 1, sharded: 1 << 28 | shard << 14 | row) and has-thumbnail per map row."""
    S = jload(c.out / 'thumbs' / c.a.key / 'store.json')['shard_rows']; i = np.arange(n, dtype=np.uint64)
    ref = (np.uint64(1) << np.uint64(28)) | ((i // np.uint64(S)) << np.uint64(14)) | (i % np.uint64(S))
    has = np.concatenate([np.diff(np.fromfile(c.out / 'thumbs' / c.a.key / f'{sh:04d}.offsets.u64', '<u8')) > 0 for sh in range((n + S - 1) // S)])
    assert len(has) == n
    return ref.astype(np.uint32), has


# ------------------------------------------------------------------ names
STOP = set('the a an of and in on for to with from by at as is or be this that de la le les des du et der die das und van von il'.split())


def words_of(texts):
    import re
    out = []
    for s in texts:
        out.append({w for w in re.findall(r"[a-zA-Z][a-zA-Z'-]{2,}", str(s).lower()) if w not in STOP})
    return out


def distinctive(c, K, ccl_of_row, texts, top=3):
    """Per cluster, the words most over-represented among its distinct texts (share of the cluster's distinct texts
    holding the word x idf over clusters; a word must occur in at least 3 distinct texts, so one book with hundreds of
    pictures cannot name a region)."""
    from collections import Counter
    wc = [Counter() for _ in range(K)]
    pairs = sorted(set(zip(np.asarray(ccl_of_row).tolist(), texts)))
    for k, ws in zip([p[0] for p in pairs], words_of([p[1] for p in pairs])):
        wc[k].update(ws)
    df = Counter()
    for k in range(K):
        df.update(wc[k].keys())
    out = []
    for k in range(K):
        nd = max(sum(1 for p in pairs if p[0] == k), 1)
        sc = {w: (n / nd) * math.log(K / df[w]) for w, n in wc[k].items() if n >= max(3, 0.02 * nd) and df[w] < K}
        out.append(sorted(sc, key=lambda w: -sc[w])[:top])
    return out


def ollama(prompt, model, num_predict=16):
    import urllib.request
    body = json.dumps(dict(model=model, prompt=prompt, stream=False, options=dict(temperature=0.2, num_predict=num_predict, seed=0, num_gpu=0))).encode()
    r = urllib.request.urlopen(urllib.request.Request(c_ollama_url(), body, {'Content-Type': 'application/json'}), timeout=900)
    return json.loads(r.read())['response'].strip()


def c_ollama_url():
    return os.environ.get('OLLAMA_URL', 'http://127.0.0.1:11434') + '/api/generate'


def step_names(c):
    a = c.a; p = c.work / 'names.json'
    if p.exists():
        log('names exist'); return
    t = time.monotonic(); L = np.load(c.work / 'layout.npz'); K = len(L['cs']) - 1; fam = L['fam']; nf = int(fam.max()) + 1
    cmass = L['cmass']
    if a.names == 'placeholder' or not a.name_col:
        names = [f'Region {k + 1}' for k in range(K)]; fnames = [f'Family {f + 1}' for f in range(nf)]; how = 'placeholder'
    else:
        import build as B
        W3 = np.load(c.map / 'world.npz')['W']; I0 = finest_of_rows(c, W3); node = L['cell_of_cent'][I0]; ccl_row = L['ccl'][node]
        rows = np.load(c.work / 'rows.npy'); texts = open_meta(a.meta, [a.name_col])[a.name_col].astype(str).values[rows]
        top = distinctive(c, K, ccl_row, texts, top=6)
        if a.names == 'words':
            names = [' & '.join(w.title() for w in tw[:2]) if tw else f'Region {k + 1}' for k, tw in enumerate(top)]; how = f'distinctive words of {a.name_col}'
        else:
            import names as NM
            rng = np.random.default_rng(0); names = []; o = np.argsort(ccl_row, kind='stable'); st = np.searchsorted(ccl_row[o], np.arange(K + 1))
            for k in range(K):
                ex = texts[rng.choice(o[st[k]:st[k + 1]], min(20, st[k + 1] - st[k]), replace=False)]
                prompt = (f'These are {a.item_noun} from one region of a map of {a.collection_name}. Their most distinctive words: {", ".join(top[k])}. '
                          f'Examples: ' + '; '.join(s[:80] for s in ex) + '.\nName this region in two to four plain words, like a place on an atlas, '
                          'describing what the items have in common. Answer with the name only.')
                nm = NM.clean(ollama(prompt, a.ollama_model)) or (' & '.join(w.title() for w in top[k][:2]) or f'Region {k + 1}')
                names.append(nm); log('name', k, nm, '|', ', '.join(top[k]))
            how = f'ollama {a.ollama_model} from distinctive words + 20 sample {a.name_col} values'
        fnames = B.family_names(fam, names, cmass, nf)
        if a.names == 'ollama':
            import names as NM
            NM.MODEL = a.ollama_model; NM.ask = lambda pr: ollama(pr, a.ollama_model, 24)
            fr = [dict(id=f, clusters=[int(k) for k in np.flatnonzero(fam == f)]) for f in range(nf)]
            cr = [dict(name=names[k], n=int(cmass[k])) for k in range(K)]
            fn = NM.name_families(fr, cr); fnames = [fn[f] for f in range(nf)]
    jdump(p, dict(how=how, clusters=names, families=fnames)); c.done('names', t, how=how)


# ------------------------------------------------------------------ bundle
def cluster_reps(order, starts, cs, has, ref, k=9):
    """pipeline/world104/world.py cluster_reps: per cluster, the middle member (with a thumbnail) of each of its k fullest cells."""
    cnt = np.diff(starts); out = []
    for c in range(len(cs) - 1):
        cells = np.arange(cs[c], cs[c + 1]); cells = cells[np.argsort(-cnt[cells], kind='stable')][:k]; r = []
        for i in cells:
            m = order[starts[i]:starts[i + 1]]; ok = m[has[m]] if has[m].any() else m; r.append(int(ref[ok[len(ok) // 2]]))
        out.append(r)
    return out


def step_bundle(c):
    a = c.a
    if (c.out / 'manifest.json').exists() and not a.force_bundle:
        log('bundle exists'); return
    t = time.monotonic()
    # hexout.py imports two names from w104.py (gsv paths, creates gsv folders on import); give it only those two
    sys.modules['w104'] = types.SimpleNamespace(HEX=c.out.parent, log=log)
    import hexout as X
    import build as B
    L = np.load(c.work / 'layout.npz'); nm = jload(c.work / 'names.json')
    cq, cr, ccl, cs, fam = L['cq'], L['cr'], L['ccl'], L['cs'], L['fam']; K = len(cs) - 1; nc = len(cq)
    W3 = np.load(c.map / 'world.npz')['W']; I0 = finest_of_rows(c, W3); row_cell = L['cell_of_cent'][I0]; assert (row_cell >= 0).all()
    pos = np.asarray(np.load(c.map / 'layer.f32.npy', mmap_mode='r')[:, :2]); n = len(pos)
    order, starts = X.member_order(row_cell, nc, pos)
    ref, has = thumb_refs(c, n); coll = np.zeros(n, np.uint8)
    reps = cluster_reps(order, starts, cs, has, ref); nk = np.bincount(ccl, weights=np.diff(starts), minlength=K).astype(np.int64)
    weak = nm['how'] == 'placeholder'
    cl_in = [dict(name=nm['clusters'][k], name_overlap=0.0 if weak else 1.0, state='base', rep=reps[k]) for k in range(K)]
    cl_rec = B.cluster_records(cl_in, ccl, cq, cr, cs, fam, nk, K, [{a.key: int(x)} for x in nk])
    for r in cl_rec:
        r['name_from'] = nm['how']
    fams = B.family_records(fam, nm['families'], cl_rec, cq, cr, ccl, int(fam.max()) + 1)
    url = a.url_root.rstrip('/') + '/' + c.name + f'/thumbs/{a.key}/'; loc = str(c.out / 'thumbs' / a.key) + '/'
    stores = [dict(id=1, key=a.key, kind='sharded', px=a.thumb_px, blob=url + '{shard:04d}.blob', offsets=url + '{shard:04d}.offsets.u64',
                   local_blob=loc + '{shard:04d}.blob', local_offsets=loc + '{shard:04d}.offsets.u64')]
    colls = [dict(id=0, key=a.key, name=a.collection_name, n=int(n), kind='base', colour=a.colour, licence=a.licence, commercial_ok=not a.noncommercial)]
    lay = jload(c.work / 'layout.json'); prep = jload(c.work / 'prep.json'); sc = jload(c.map / 'scores.json')
    X.write_bundle(c.name, cq, cr, ccl, order, starts, pos, ref, coll, has, colls, cl_rec, fams, stores,
                   scores=dict(recipe=sc, layout=lay, prep=prep), built=dict(command='pipeline/generic/build_map.py ' + ' '.join(sys.argv[1:]), S=float(L['S'])),
                   title=a.title or a.collection_name, workers=a.threads,
                   readme=f'{a.collection_name}: {n:,} pictures, `leaf` layout built by pipeline/generic/build_map.py (basemap recipe map with a 2D '
                          f'UMAP top; one hexagon per finest centroid; {K} clusters, {int(fam.max()) + 1} families; names: {nm["how"]}).')
    notes = {'placeholder': 'Regions and families have placeholder names (no naming model was run).'}
    man = jload(c.out / 'manifest.json'); man['names_note'] = notes.get(nm['how'], f"Region and family names: {nm['how']} (no pictures were used).")
    (c.out / 'manifest.json').write_text(json.dumps(man, indent=1)); (c.out / 'manifest.json.gz').write_bytes(gzip.compress((c.out / 'manifest.json').read_bytes(), 9))
    c.done('bundle', t, cells=int(nc), rows=int(n))


def step_bake(c):
    t = time.monotonic()
    if jload(c.out / 'manifest.json', {}).get('baked') and not c.a.force_bundle:
        log('bake exists'); return
    subprocess.run([c.a.python or sys.executable, str(REPO / 'pipeline' / 'hexmap' / 'bake.py'), str(c.out), '--workers', str(min(c.a.threads, 12))], check=True,
                   env={**os.environ, 'BAKE_WORKERS': str(min(c.a.threads, 12))})
    c.done('bake', t)


def step_info(c):
    """Per-picture fields for the picture panel, format `info-1` (studies/map2d/CONTRACT-CHANGES.md, as
    pipeline/hexmap/info104.py writes it): baked/info/cells.bin, 16 bytes per cell (u16 file, u16 0, u32 length,
    u64 offset) into baked/info/f<i>.gzm, where each cell is one gzip member of JSON lines in members.bin order;
    manifest.baked.info = {version, cells, files (URL paths), files_from_base, collections}. Run after bake."""
    a = c.a
    if not a.meta or not a.meta_cols:
        log('info skipped (no --meta / --meta-cols)'); return
    man = jload(c.out / 'manifest.json'); assert man.get('baked'), 'info goes after bake (it writes into manifest.baked)'
    t = time.monotonic(); cols = a.meta_cols.split(',')
    rows = np.load(c.work / 'rows.npy'); df = open_meta(a.meta, cols)
    mem = np.fromfile(c.out / 'members.bin', np.dtype([('ref', '<u4'), ('coll', 'u1'), ('slot', 'u1'), ('res', '<u2')]))
    S = jload(c.out / 'thumbs' / a.key / 'store.json')['shard_rows']; ref = mem['ref'].astype(np.int64)
    src = rows[((ref >> 14) & 0x3FFF) * S + (ref & 0x3FFF)]                 # map row of each member, then its source row
    starts = (np.fromfile(c.out / 'members.idx', '<u8') // 8).astype(np.int64)
    vals = {k: df[k].astype(str).values for k in cols}; d = c.out / 'baked' / 'info'; d.mkdir(parents=True, exist_ok=True)
    for f in d.glob('*'):
        f.unlink()
    url = a.url_root.rstrip('/') + '/' + c.name + '/baked/info/'
    idx = np.zeros(len(starts) - 1, np.dtype([('file', '<u2'), ('res', '<u2'), ('len', '<u4'), ('off', '<u8')]))
    files = []; fh = None; pos = 0; LIMIT = 32 * 2 ** 20; tot = 0
    for i in range(len(starts) - 1):
        if fh is None or pos > LIMIT:
            if fh:
                fh.close()
            files.append(url + f'f{len(files)}.gzm'); fh = open(d / f'f{len(files) - 1}.gzm', 'wb'); pos = 0
        lines = [json.dumps({k: vals[k][r] for k in cols if vals[k][r] not in ('', 'nan', 'None')}, ensure_ascii=False, separators=(',', ':'))
                 for r in src[starts[i]:starts[i + 1]]]
        g = gzip.compress('\n'.join(lines).encode(), 6); fh.write(g)
        idx[i] = (len(files) - 1, 0, len(g), pos); pos += len(g); tot += len(g)
    fh.close(); idx.tofile(d / 'cells.bin')
    labels = dict(kv.split('=', 1) for kv in (a.meta_labels.split(';') if a.meta_labels else []))
    man['baked']['info'] = dict(version='info-1', cells='baked/info/cells.bin', record='16 bytes per cell (cells.bin order): u16 file, u16 reserved, u32 length, u64 offset',
                                files=files, files_from_base=0,
                                collections={a.key: dict(name=a.collection_name, description=a.description or a.collection_name, home=a.home or None, licence=a.licence,
                                                         credit=a.credit or None, fields=[dict(key=k, label=labels.get(k, k.replace('_', ' ').capitalize()), link=False) for k in cols],
                                                         missing=None)})
    man.pop('info', None)
    (c.out / 'manifest.json').write_text(json.dumps(man, indent=1)); (c.out / 'manifest.json.gz').write_bytes(gzip.compress((c.out / 'manifest.json').read_bytes(), 9))
    c.done('info', t, bytes=int(tot), files=len(files))


STEPS = dict(prep=step_prep, recipe=step_recipe, score=step_score, layout=step_layout, thumbs=step_thumbs, names=step_names,
             bundle=step_bundle, bake=step_bake, info=step_info)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--vectors', nargs='+', required=True, help='.npy file(s) of row vectors (any norm; float16/32), read as one array')
    p.add_argument('--thumbs', required=True, help='thumbnail adapter: files:<list.txt> | blob:<blob>,<offsets.u64> | py:<file.py>:<Class> | bl-release:<dir>')
    p.add_argument('--out', required=True, help='bundle directory (its name is the bundle name)')
    p.add_argument('--work', required=True, help='working directory (map, vectors, layout); keep it off small disks')
    p.add_argument('--basemap', default=os.environ.get('BASEMAP_ROOT', str(REPO.parent / 'latent-basemap')), help='latent-basemap checkout')
    p.add_argument('--python', help='interpreter for the recipe and bake (default: this one)')
    p.add_argument('--steps', default='prep,recipe,layout,thumbs,names,bundle,bake,info')
    p.add_argument('--center', action='store_true', help='mean-centre and renormalise (for anisotropic encoders: SigLIP, CLIP, ...)')
    p.add_argument('--sample', type=int, default=0, help='random sample of this many rows (0 = all)'); p.add_argument('--seed', type=int, default=0)
    p.add_argument('--sizes', help='centroid levels, coarse to fine (default from --rows-per-cell)'); p.add_argument('--rows-per-cell', type=float, default=64)
    p.add_argument('--clusters', type=int, default=0); p.add_argument('--cells-per-cluster', type=float, default=110); p.add_argument('--families', type=int, default=0)
    p.add_argument('--device', default='cpu'); p.add_argument('--threads', type=int, default=12); p.add_argument('--queries', type=int, default=1024)
    p.add_argument('--thumb-px', type=int, default=128); p.add_argument('--thumb-shard-rows', type=int, default=10000)
    p.add_argument('--names', default='placeholder', choices=['placeholder', 'words', 'ollama']); p.add_argument('--name-col', help='metadata text column for names')
    p.add_argument('--ollama-model', default='qwen2.5:7b-instruct-q4_K_M'); p.add_argument('--item-noun', default='images')
    p.add_argument('--meta', help='.parquet/.csv, one row per source vector row'); p.add_argument('--meta-cols', help='columns shown in the picture panel')
    p.add_argument('--meta-labels', help='key=Label;key2=Label 2')
    p.add_argument('--key', default='main'); p.add_argument('--collection-name', default='My collection'); p.add_argument('--title')
    p.add_argument('--colour', default='#c8ccd4'); p.add_argument('--licence', default='see source'); p.add_argument('--noncommercial', action='store_true')
    p.add_argument('--description'); p.add_argument('--home'); p.add_argument('--credit')
    p.add_argument('--url-root', default='/hunt-lab/data/hexmap', help='URL path the bundle parent directory is served at (thumbnail URLs are absolute)')
    p.add_argument('--force-bundle', action='store_true')
    a = p.parse_args(argv); c = Ctx(a)
    for s in a.steps.split(','):
        log('step', s); STEPS[s](c)
    log('done', json.dumps(c.timing))


if __name__ == '__main__':
    main()
