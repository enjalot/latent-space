"""A flyable world from a local-surgery run: the base world plus the arriving collections. One builder for every round.

  python surgery_world.py --state <forward_end_state dir> --dst <world name> [--base world-monet-v1-e3dbal-flat]
                          [--names-from <earlier surgery world> ...] [--compare <world>] [--stage all] [--workers 16]

Stages (run in this order by `--stage all`; each can be run alone once the ones before it have):
  place    where each new room sits in the base world's scene and in its spaced layout (the adopted round 6 rule)
  rooms    thumbnails of every arriving image, and the interior of every new room (interior.py)
  joined   arriving images that the update placed in rooms the map already had are added to those rooms
  top      top.json (base clusters with their new counts, then the new rooms), names, surface atlases, placeholder hulls
  aux      voxel shapes and shrink-wrap shells for every cluster, gzip copies of the startup files, experiment groups
  tiles    picture tiles for both budgets (pipeline/world3d/build_tiles.py)
  compare  against another world built from the same state: positions, room membership, names

It replaces the per-round builders r2_b6_* .. r6_outskirts_hunt_world.py (kept for the record; see README-surgery.md).
What it does differently from them, on purpose:
- images that joined existing rooms are in those rooms (the round builders symlinked every original cluster unchanged and
  left those images in no room at all);
- shapes, shells and tiles are made by the same tools as every other world (build_monet_aux.shapes, build_hull.py,
  build_tiles.py) instead of being appended by hand to the base world's files;
- no dedicated viewer copy: the prototype opens any world by #world=<name>;
- the layout it stores is marked `pinned`, so the page uses it whatever the spacing knobs say (the base world's rooms stay
  exactly where the base world's stored layout has them, which is the point of an update).

Placement (round 6, `placement_modes` in the run's arrival_manifest.json; a collection without a mode is `interior_1c`):
  interior_1c            near-novel: at the distance-weighted position of the 5 nearest base rooms, plus its offset from
                         them carried through a similarity transform fitted on all base rooms
  outskirt_new_island,   far-novel: straight through that similarity transform, which keeps the island the campaign
  outskirt_paired        seeded outside the map where it was put
Then overlaps are removed with every base room hard-pinned (latent-basemap: r2_b2_creep_24r.space_rooms_r2, gap 1.35).

Inputs: the run's end state (arrival_manifest.json, pos_arrivals, row_room_arrivals, c0_arrivals, rcen), the base world
and its sidecars, work/e3w/dbal/node-{l2,leaf}.npy (which cluster and leaf each fine centroid belongs to), the map before
the update (t0_monet19m/pos_t0), the collections table (surgery_datasets.py). Paths are this machine's.
Rows of arriving images are arrival indices (0-based over the collections in arrival order); they are told from MONET pool
rows by their thumbnail shard (65529..65535, one blob per collection in the world's folder).
"""
from __future__ import annotations
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402

import argparse, gzip, io, json, math, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(CFG.basemap)); sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parents[1] / 'pipeline' / 'world3d'))
from surgery_datasets import DS_CONFIG, SURGERY_DATA, local_metadata_name  # noqa: E402

ROOT = CFG.cluster; AUX = ROOT / 'proto-aux'; T0 = SURGERY_DATA / 't0_monet19m'; E3 = ROOT / 'work' / 'e3w' / 'dbal'
M = CFG.ruler_m
PCA = {ds: Path(str(cfg['meta']).replace('meta.parquet', 'pca768.f16.npy')) for ds, cfg in DS_CONFIG.items()}      # the frozen PCA-768 vectors sit beside each collection's table
BLEND = 0.5            # interior.py's equal-mass blend for new rooms (round 5)
_CTX: dict = {}


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def link(target: Path, at: Path):
    at.parent.mkdir(parents=True, exist_ok=True)
    if at.is_symlink() or at.exists():
        at.unlink()
    os.symlink(Path(target).resolve(), at)


def cover(im, px):
    from PIL import Image
    w, h = im.size; s = min(w, h); return im.crop(((w - s) // 2, (h - s) // 2, (w + s) // 2, (h + s) // 2)).resize((px, px), Image.Resampling.LANCZOS)


def umeyama(A, B):
    """Similarity transform B ~ scale * ((A - ma) @ R.T) + mb with a proper rotation."""
    ma, mb = A.mean(0), B.mean(0); Ac, Bc = A - ma, B - mb; U, S, Vt = np.linalg.svd((Ac.T @ Bc) / len(A))
    D = np.diag([1.0, 1.0, np.sign(np.linalg.det(Vt.T @ U.T))]); R = Vt.T @ D @ U.T
    return float(np.trace(np.diag(S) @ D) / max((Ac ** 2).sum() / len(A), 1e-12)), R, ma, mb


class Run:
    """Everything a stage needs about one run, loaded on first use."""

    def __init__(self, a):
        self.state = Path(a.state); self.base = a.base; self.dst = a.dst; self.W = ROOT / a.dst; self.work = ROOT / 'work' / 'surgery' / a.dst; self.work.mkdir(parents=True, exist_ok=True)
        self.man = json.loads((self.state / 'arrival_manifest.json').read_text()); self.N0 = int(self.man['n_monet_rows']); self.K0 = int(self.man['n_monet_rooms']); self.order = self.man['order']
        self.top0 = json.loads((ROOT / a.base / 'top.json').read_text()); self.n_orig = len(self.top0['clusters']); self.workers = a.workers; self.names_from = a.names_from
        self.local = {ds: (ab[0] - self.N0, ab[1] - self.N0) for ds, ab in self.man['arrived_slices'].items()}

    def rr(self):
        return np.load(self.state / 'row_room_arrivals.i32.npy')

    def rooms(self):
        return json.loads((self.work / 'rooms.json').read_text())

    def tables(self):
        """image path, label and shard of every arriving row"""
        if 'paths' not in _CTX:
            import pyarrow.parquet as pq
            paths, labels, shards = [], [], []
            for ds in self.order:
                cfg = DS_CONFIG[ds]; tb = pq.read_table(cfg['meta'], columns=['path', cfg['lcol']]); p = tb['path'].to_pylist()
                assert len(p) == self.local[ds][1] - self.local[ds][0], ds; paths += p; labels += [str(x) for x in tb[cfg['lcol']].to_pylist()]; shards += [cfg['shard']] * len(p)
            _CTX.update(paths=paths, labels=labels, shards=np.asarray(shards, np.uint16))
        return _CTX['paths'], _CTX['labels'], _CTX['shards']


# ---------------------------------------------------------------- place
def place(R: Run):
    from scipy.spatial import cKDTree
    from experiments.local_surgery_20261123.r2_b2_creep_24r import space_rooms_r2
    t = time.monotonic(); rr = R.rr(); rcen = np.load(R.state / 'rcen.f64.npy'); modes = R.man.get('placement_modes', {}); rooms = []
    for ds in R.order:
        ra, rb = R.man['arrived_rooms'][ds]; la, lb = R.local[ds]
        for rid in range(ra, rb):
            rows = np.flatnonzero(rr == rid)
            if len(rows) and ((rows >= la) & (rows < lb)).any():
                rooms.append(dict(room=int(rid), dataset=ds, mode=modes.get(ds, 'interior_1c'), count=int(len(rows)), centre=rcen[rid].tolist()))
    cl = R.top0['clusters']; n0 = R.n_orig
    # the base clusters' centres in the campaign's map units (a tenth of the rows is plenty), and where they sit in the base world
    p0 = np.load(T0 / 'pos_t0.f32.npy')[::10]; l2 = np.load(E3 / 'l2.i32.npy')[::10]; cnt = np.maximum(np.bincount(l2, minlength=n0).astype(np.float64), 1)
    h2 = np.stack([np.bincount(l2, weights=p0[:, j], minlength=n0) / cnt for j in range(3)], 1)
    scene = np.array([c['pos'] for c in cl], np.float64); lay = np.array(R.top0['tilesLayout']['positions'], np.float64)
    s_sc, R_sc, ma, mb_sc = umeyama(h2, scene); s_ly, R_ly, _, mb_ly = umeyama(h2, lay); tree = cKDTree(h2)
    k = len(rooms); ps = np.zeros((k, 3)); pl = np.zeros((k, 3)); near = np.zeros((k, 5), np.int32)
    for i, rm in enumerate(rooms):
        hc = np.asarray(rm['centre']); d5, i5 = tree.query(hc, k=5); near[i] = [int(cl[int(j)]['id']) for j in i5]
        if rm['mode'] == 'interior_1c':
            w = 1.0 / np.maximum(d5, 1e-4) ** 2; w /= w.sum(); off = hc - (w[:, None] * h2[i5]).sum(0)
            ps[i] = (w[:, None] * scene[i5]).sum(0) + (off @ R_sc.T) * s_sc; pl[i] = (w[:, None] * lay[i5]).sum(0) + (off @ R_ly.T) * s_ly
        else:
            ps[i] = s_sc * ((hc - ma) @ R_sc.T) + mb_sc; pl[i] = s_ly * ((hc - ma) @ R_ly.T) + mb_ly
    per = sum(4.19 * c['radius'] ** 3 for c in cl) / sum(c['count'] for c in cl); S = float(R.top0['tilesLayout']['spread'])
    r_old = np.array([(c['count'] * per / 4.19) ** (1 / 3) * S * 1.75 for c in cl]); r_new = np.array([(rm['count'] * per / 4.19) ** (1 / 3) for rm in rooms])
    pin = np.zeros(n0 + k, bool); pin[:n0] = True
    spaced = space_rooms_r2(np.vstack([lay, pl]), np.concatenate([r_old, r_new * S * 1.75]), scale=1.0, gap=1.35, fixed_mask=pin, hard_pin=True, max_iter=500)
    assert np.array_equal(spaced[:n0], lay), 'a base room moved'
    (R.work / 'rooms.json').write_text(json.dumps(rooms, indent=1)); np.savez(R.work / 'place.npz', scene=ps, radius=r_new, near=near, layout=spaced)
    log('place', k, 'new rooms', {m: sum(1 for r in rooms if r['mode'] == m) for m in sorted({r['mode'] for r in rooms})}, round(time.monotonic() - t, 1), 's')


# ---------------------------------------------------------------- rooms
def _vectors(rows, order, local):
    out = np.empty((len(rows), 768), np.float32)
    for ds in order:
        la, lb = local[ds]; m = (rows >= la) & (rows < lb)
        if m.any():
            out[m] = np.asarray(np.load(PCA[ds], mmap_mode='r')[rows[m] - la], np.float32)
    return out


def _interior(job):
    """One new room: its layout and leaves (interior.py), leaf-picture atlas, interior files, thumbnail refs, mosaic."""
    os.environ['OMP_NUM_THREADS'] = '1'; os.environ['NUMBA_NUM_THREADS'] = '1'
    import interior as I
    from PIL import Image
    i, cid, ds, rows = job; C = _CTX; t = time.monotonic(); W = C['W']; paths = C['paths']
    res = I.build_room_interior_from_vectors(cid_out=cid, rows=rows, xg=_vectors(rows, C['order'], C['local']), seed=20261126 + cid, mode='umap', alpha=BLEND,
                                             global_coords=C['pos'][rows].astype(np.float64), target_leaf=I.TARGET_LEAF, per_leaf=I.PER_LEAF)
    rs = res['rows_s'].astype(np.int32); tiles = res['tiles']; per = I.PAGE * I.PAGE; pages = max(1, math.ceil(len(tiles) / per))

    def tile(g, px):
        try:
            with Image.open(paths[int(g)]) as im:
                return cover(im.convert('RGB'), px)
        except Exception:
            return Image.new('RGB', (px, px), (28, 24, 22))
    for pg in range(pages):
        chunk = tiles[pg * per:(pg + 1) * per]; sheet = Image.new('RGB', (I.PAGE * I.TILE, max(1, (len(chunk) + I.PAGE - 1) // I.PAGE) * I.TILE), (20, 16, 14))
        for k, g in enumerate(chunk):
            sheet.paste(tile(g, I.TILE), ((k % I.PAGE) * I.TILE, (k // I.PAGE) * I.TILE))
        sheet.save(W / 'atlas' / f'{cid}-{pg}.webp', format='WEBP', quality=76, method=4)
    with open(W / 'clusters' / f'{cid}.bin', 'wb') as f:
        f.write(rs.astype('<u4').tobytes()); f.write(np.clip(np.round(res['y_s'] * 32767.0), -32767, 32767).astype('<i2').tobytes())
    meta = dict(id=int(cid), count=int(len(rs)), grid=int(res['grid']), leafCount=len(res['leaves']), tileSize=I.TILE, tilesPerSide=I.PAGE, atlasPages=int(pages), atlasTiles=int(len(tiles)),
                perLeaf=I.PER_LEAF, leaves=res['leaves'], landmarks=res['landmarks'])
    (W / 'clusters' / f'{cid}.json').write_text(json.dumps(meta, separators=(',', ':')))
    with open(C['refs'] / f'{cid}.bin', 'wb') as f:
        f.write(C['off'][rs].astype('<u4').tobytes()); f.write(C['len'][rs].astype('<u2').tobytes()); f.write(C['shards'][rs].astype('<u2').tobytes())
    reps = []; seen = set()
    for lv in sorted(res['leaves'], key=lambda x: -x['count']):
        for si in lv['sample']:
            g = int(rs[si])
            if g not in seen and len(reps) < 64:
                seen.add(g); reps.append(g)
    while len(reps) < 64:
        reps += reps[:64 - len(reps)]
    mos = Image.new('RGB', (256, 256), (20, 16, 14))
    for k, g in enumerate(reps[:16]):
        mos.paste(tile(g, 64), ((k % 4) * 64, (k // 4) * 64))
    mos.save(W / 'mosaic' / f'{cid}.webp', format='WEBP', quality=82)
    return dict(i=i, cid=int(cid), dataset=ds, count=int(len(rs)), grid=int(res['grid']), leaves=len(res['leaves']), atlasPages=int(pages), atlasTiles=int(len(tiles)), reps=reps[:64],
                fallback=bool(res['used_fallback']), seconds=round(time.monotonic() - t, 1))


def rooms(R: Run):
    from PIL import Image
    t = time.monotonic(); W = R.W; assert not (W / 'top.json').exists(), f'{R.dst} exists: nothing is overwritten'
    for d in ('clusters', 'atlas', 'mosaic'):
        (W / d).mkdir(parents=True, exist_ok=True)
    refs = AUX / R.dst / 'refs'; refs.mkdir(parents=True, exist_ok=True); paths, labels, shards = R.tables(); rr = R.rr(); new = R.rooms()
    for c in R.top0['clusters']:              # every base cluster starts as a link; `joined` rewrites the ones that gain images
        for rel in (c['interior']['bin'], c['interior']['meta'], c['mosaic']):
            link(ROOT / R.base / rel, W / rel)
        for p in range(c['interior']['atlasPages']):
            link(ROOT / R.base / 'atlas' / f"{c['id']}-{p}.webp", W / 'atlas' / f"{c['id']}-{p}.webp")
        link(AUX / R.base / 'refs' / f"{c['id']}.bin", refs / f"{c['id']}.bin")
    # thumbnails: every arriving image that is in a room of this world (a new room, or an existing one it joined)
    first = min(R.man['arrived_rooms'][ds][0] for ds in R.order); keep = set(r['room'] for r in new); used = np.flatnonzero((rr < R.K0) | np.isin(rr, list(keep)))
    assert (rr[used] < R.K0).sum() + sum(r['count'] for r in new) == len(used) and first >= R.K0
    off = np.zeros(len(rr), np.uint32); ln = np.zeros(len(rr), np.uint16)

    def pack(i):
        try:
            with Image.open(paths[i]) as im:
                im = cover(im.convert('RGB'), 256)
        except Exception:
            im = Image.new('RGB', (256, 256), (28, 24, 22))
        for q in (76, 50, 30):
            buf = io.BytesIO(); im.save(buf, format='WEBP', quality=q)
            if buf.tell() <= 65535:
                break
        return buf.getvalue()[:65535]
    for ds in R.order:
        la, lb = R.local[ds]; u = used[(used >= la) & (used < lb)]; cur = 0
        with open(W / f"thumbs-{DS_CONFIG[ds]['shard']}.blob", 'wb') as f, ThreadPoolExecutor(R.workers) as ex:
            for i, raw in zip(u, ex.map(pack, [int(x) for x in u], chunksize=128)):
                off[i] = cur; ln[i] = len(raw); f.write(raw); cur += len(raw)
        assert cur < 2 ** 32; log('thumbnails', ds, len(u), f'{cur / 1e6:.0f} MB', round(time.monotonic() - t), 's')
    np.save(R.work / 'ref-off.u32.npy', off); np.save(R.work / 'ref-len.u16.npy', ln)
    _CTX.update(W=W, refs=refs, pos=np.load(R.state / 'pos_arrivals.f32.npy'), order=R.order, local=R.local, off=off, len=ln)
    jobs = sorted([(i, R.n_orig + i, r['dataset'], np.flatnonzero(rr == r['room']).astype(np.int32)) for i, r in enumerate(new)], key=lambda j: -len(j[3])); out = {}
    with get_context('fork').Pool(R.workers) as pool:
        for res in pool.imap_unordered(_interior, jobs, chunksize=1):
            out[res['i']] = res
            if len(out) % 10 == 0 or len(out) == len(jobs):
                log('interiors', len(out), '/', len(jobs), round(time.monotonic() - t), 's')
    (R.work / 'interiors.json').write_text(json.dumps([out[i] for i in range(len(new))])); log('rooms done', dict(fallbacks=sum(r['fallback'] for r in out.values()), seconds=round(time.monotonic() - t)))


# ---------------------------------------------------------------- joined
def joined(R: Run):
    """Arrivals placed in rooms that existed: into the cluster and leaf of the fine centroid they were placed on, at the
    cluster's own cube applied to their map position (the cube is an affine map of map position, fitted on its members)."""
    t = time.monotonic(); W = R.W; rr = R.rr(); c0 = np.load(R.state / 'c0_arrivals.i32.npy'); pos = np.load(R.state / 'pos_arrivals.f32.npy'); _, _, shards = R.tables()
    off = np.load(R.work / 'ref-off.u32.npy'); ln = np.load(R.work / 'ref-len.u16.npy'); J = np.flatnonzero(rr < R.K0); assert (c0[J] < 262144).all()
    jc = np.load(E3 / 'node-l2.npy')[c0[J]]; jl = np.load(E3 / 'node-leaf.npy')[c0[J]]; assert (jc >= 0).all() and (jl >= 0).all()
    rows_all = np.load(M / 'rows.npy'); pos_of = np.full(int(rows_all.max()) + 1, -1, np.int32); pos_of[rows_all] = np.arange(len(rows_all), dtype=np.int32); del rows_all
    p0 = np.load(T0 / 'pos_t0.f32.npy', mmap_mode='r'); order = np.argsort(jc, kind='stable'); b = np.r_[0, np.flatnonzero(np.diff(jc[order])) + 1, len(order)]
    by = {c['id']: c for c in R.top0['clusters']}; gained = {}; ds_of = np.zeros(len(rr), np.int16)
    for k, ds in enumerate(R.order):
        ds_of[R.local[ds][0]:R.local[ds][1]] = k
    for bi in range(len(b) - 1):
        sel = order[b[bi]:b[bi + 1]]; cid = int(jc[sel[0]]); c = by[cid]; src = ROOT / R.base
        meta = json.loads((src / c['interior']['meta']).read_text()); n = meta['count']; raw = (src / c['interior']['bin']).read_bytes()
        rows = np.frombuffer(raw, '<u4', n); xyz = np.frombuffer(raw, '<i2', n * 3, n * 4).reshape(n, 3)
        rf = (AUX / R.base / 'refs' / f'{cid}.bin').read_bytes(); roff = np.frombuffer(rf, '<u4', n); rlen = np.frombuffer(rf, '<u2', n, n * 4); rsh = np.frombuffer(rf, '<u2', n, n * 6)
        o = np.argsort(pos_of[rows]); mp = np.empty((n, 3)); mp[o] = np.asarray(p0[pos_of[rows][o]], np.float64)
        coef, *_ = np.linalg.lstsq(np.c_[mp, np.ones(n)], xyz.astype(np.float64), rcond=None)
        nx = np.clip(np.round(np.c_[pos[J[sel]].astype(np.float64), np.ones(len(sel))] @ coef), -32767, 32767).astype('<i2')
        at = {l['leaf']: k for k, l in enumerate(meta['leaves'])}; want = np.array([at[int(x)] for x in jl[sel]]); remap = np.zeros(n, np.int64); cur = 0; Rw, X, O, L, S = [], [], [], [], []
        for k, l in enumerate(meta['leaves']):
            a, e = l['start'], l['start'] + l['count']; add = J[sel[want == k]]; remap[a:e] = cur + np.arange(e - a)
            Rw += [rows[a:e], add.astype('<u4')]; X += [xyz[a:e], nx[want == k]]; O += [roff[a:e], off[add]]; L += [rlen[a:e], ln[add]]; S += [rsh[a:e], shards[add]]
            l['start'] = int(cur); l['count'] = int(e - a + len(add)); l['sample'] = [int(remap[i]) for i in l['sample']]; l['joined'] = int(len(add)); cur += e - a + len(add)
        meta['count'] = int(cur); meta['joined'] = int(len(sel))
        for rel in (c['interior']['bin'], c['interior']['meta']):
            (W / rel).unlink()
        with open(W / c['interior']['bin'], 'wb') as f:
            f.write(np.concatenate(Rw).astype('<u4').tobytes()); f.write(np.concatenate(X).astype('<i2').tobytes())
        (W / c['interior']['meta']).write_text(json.dumps(meta, separators=(',', ':')))
        rp = AUX / R.dst / 'refs' / f'{cid}.bin'; rp.unlink()
        with open(rp, 'wb') as f:
            f.write(np.concatenate(O).astype('<u4').tobytes()); f.write(np.concatenate(L).astype('<u2').tobytes()); f.write(np.concatenate(S).astype('<u2').tobytes())
        gained[cid] = dict(joined=int(len(sel)), by={R.order[k]: int(v) for k, v in enumerate(np.bincount(ds_of[J[sel]], minlength=len(R.order))) if v})
    (R.work / 'gained.json').write_text(json.dumps(gained)); log('joined', len(J), 'images into', len(gained), 'clusters', round(time.monotonic() - t), 's')


# ---------------------------------------------------------------- top
def names_for(R: Run, new, room_rows, labels):
    """Names of the new rooms with no API call: collections whose licence forbids sending images out are named from their
    own labels; the others take the name an earlier world (--names-from) gave the room sharing most images, else a number."""
    earlier = {}
    for w in R.names_from:
        t = json.loads((ROOT / w / 'top.json').read_text())['clusters']; nm = json.loads((AUX / 'names' / w / 'names.json').read_text())['clusters']
        for i, c in enumerate(t):
            if c['id'] >= R.n_orig and len(c.get('labels', [])) > 1:
                earlier.setdefault(c['labels'][1], []).append((f"{w}:{c['id']}", set(np.fromfile(ROOT / w / 'clusters' / f"{c['id']}.bin", '<u4', c['count']).tolist()), nm[i]))
    out = {}; idx = {}; roman = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII']
    for i, r in enumerate(new):
        ds = r['dataset']; k = idx.get(ds, 0); idx[ds] = k + 1; r['_k'] = k
        if not DS_CONFIG[ds]['commercial_ok']:
            out[i] = dict(local_metadata_name(ds, k, [labels[int(x)] for x in room_rows[i]], len(room_rows[i])), source='labels')
    for ds in R.order:
        mine = [i for i, r in enumerate(new) if r['dataset'] == ds and i not in out]; old = earlier.get(ds, []); sets = {i: set(room_rows[i].tolist()) for i in mine}
        pairs = sorted(((sets[i] == s, len(sets[i] & s) / max(1, len(sets[i] | s)), len(sets[i] & s), i, j) for i in mine for j, (_, s, _) in enumerate(old)), reverse=True)
        took = {}; used = set()
        for ex, jac, ov, i, j in pairs:
            if i not in took and j not in used:
                took[i] = (j, jac); used.add(j)
        for ex, jac, ov, i, j in pairs:
            took.setdefault(i, (j, jac))
        seen = {}
        for i in mine:
            if i in took:
                j, jac = took[i]; base = old[j][2]['name']; seen[base] = seen.get(base, 0) + 1
                out[i] = dict(name=base if seen[base] == 1 else f'{base} {roman[min(seen[base] - 1, 7)]}', description=old[j][2].get('description', ''), source=f'{old[j][0]} (overlap {jac:.2f})')
            else:
                out[i] = dict(name=f"{DS_CONFIG[ds]['pretty']} {new[i]['_k'] + 1}", description='', source='numbered')
    return out


def top(R: Run):
    from PIL import Image
    t = time.monotonic(); W = R.W; new = R.rooms(); res = json.loads((R.work / 'interiors.json').read_text()); pz = np.load(R.work / 'place.npz'); rr = R.rr(); _, labels, _ = R.tables()
    gained = json.loads((R.work / 'gained.json').read_text()) if (R.work / 'gained.json').exists() else {}; room_rows = [np.flatnonzero(rr == r['room']) for r in new]; nm = names_for(R, new, room_rows, labels)
    clusters = []
    for c in R.top0['clusters']:
        g = gained.get(str(c['id'])) or gained.get(c['id']); clusters.append(dict(c, count=c['count'] + g['joined'], joined=g['joined']) if g else dict(c))
    for i, r in enumerate(new):
        cfg = DS_CONFIG[r['dataset']]; x = res[i]; cid = R.n_orig + i
        clusters.append(dict(id=cid, kind='cluster', count=int(r['count']), color=cfg['color'], label=nm[i]['name'], labels=[cfg['pretty'], r['dataset']], reps=x['reps'][:16], mosaicRows=x['reps'][:16], mosaic=f'mosaic/{cid}.webp',
                             neighbours=[int(v) for v in pz['near'][i]], interior=dict(bin=f'clusters/{cid}.bin', meta=f'clusters/{cid}.json', grid=x['grid'], leaves=x['leaves'], atlasPages=x['atlasPages'], atlasTiles=x['atlasTiles']),
                             pos=[round(float(v), 5) for v in pz['scene'][i]], radius=round(float(pz['radius'][i]), 5), axes=[1, 1, 1], rot=[[1, 0, 0], [0, 1, 0], [0, 0, 1]], blob=[1.0] * 42, container=999, arrived=r['dataset'], placement=r['mode']))
    n = len(clusters); cols = math.ceil(math.sqrt(n))

    def atlas(cell, path):
        sheet = Image.new('RGB', (cols * cell, math.ceil(n / cols) * cell), (20, 16, 14))
        for i, c in enumerate(clusters):
            sheet.paste(Image.open(W / c['mosaic']).convert('RGB').resize((cell, cell), Image.Resampling.LANCZOS), ((i % cols) * cell, (i // cols) * cell))
        path.parent.mkdir(parents=True, exist_ok=True); sheet.save(path, quality=80, method=4); return sheet.size, path.stat().st_size
    atlas(64, W / 'top-atlas.webp'); fsz, fb = atlas(128, AUX / 'faces' / R.dst / 'faces.webp')
    (AUX / 'faces' / R.dst / 'faces.json').write_text(json.dumps(dict(cellPx=128, cols=cols, tiles=4, width=fsz[0], height=fsz[1], bytes=fb)))
    doc = dict(R.top0); joined_n = sum(g['joined'] for g in gained.values()); doc.update(n=int(sum(c['count'] for c in clusters)), k=n, clusters=clusters, dataset='monet-pool-19m', surgery=dict(base=R.base, state=str(R.state), settings=R.man.get('settings_file'),
               settingsSha256=R.man.get('settings_sha256'), order=R.order, newRooms=len(new), joined=int(joined_n), namesFrom=R.names_from),
               method=f"{R.base} with {len(R.order)} collections added by local surgery: {len(new)} new rooms, and {joined_n:,} arriving images in the {len(gained):,} existing rooms they joined",
               topAtlas=dict(file='top-atlas.webp', cellPx=64, cellsPerSide=cols, tilesPerCell=4, note='cluster i of top.json is at column i % cellsPerSide'))
    lay = dict(R.top0['tilesLayout']); lay.update(world=R.dst, positions=[[round(float(v), 4) for v in p] for p in pz['layout']], pinned=True,
                                                  note=f'base rooms exactly where {R.base} has them; new rooms placed by surgery_world.py and spaced with the base rooms pinned'); doc['tilesLayout'] = lay
    s = json.dumps(doc, separators=(',', ':')); (W / 'top.json').write_text(s); (W / 'top.json.gz').write_bytes(gzip.compress(s.encode(), 6))
    base_names = json.loads((AUX / 'names' / R.base / 'names.json').read_text())['clusters']; allnames = base_names + [dict(name=nm[i]['name'], description=nm[i].get('description', ''), named=1, cores=[], source=nm[i]['source']) for i in range(len(new))]
    d = AUX / 'names' / R.dst; d.mkdir(parents=True, exist_ok=True); s = json.dumps(dict(version=2, models=dict(name='base world names; new rooms: labels or names reused from ' + ', '.join(R.names_from)), cores=[], clusters=allnames), separators=(',', ':'))
    (d / 'names.json').write_text(s); (d / 'names.json.gz').write_bytes(gzip.compress(s.encode(), 6))
    hulls = json.loads((AUX / 'map' / R.base / 'hulls.json').read_text())['hulls'] + [dict(c=[round(float(v), 5) for v in pz['scene'][i]], r=round(max(float(pz['radius'][i]) * 0.5, 1e-3), 5), inr=0.5, v=[1, 0, 0, -1, 0, 0, 0, 1, 0, 0, 0, 1],
                                                                                         f=[0, 2, 3, 1, 3, 2, 0, 1, 2, 0, 3, 1], purity=0, coverage=0.3) for i in range(len(new))]
    d = AUX / 'map' / R.dst; d.mkdir(parents=True, exist_ok=True); (d / 'hulls.json').write_text(json.dumps(dict(stats=dict(keep=0.3, note='placeholders: position and core radius only'), hulls=hulls), separators=(',', ':')))
    (W / 'README.md').write_text(f"# {R.dst}\n\nMade by `latent-hunt-lab/pipeline/cluster/surgery_world.py` from `../{R.base}` and the local-surgery run in `{CFG.host}:{R.state}`.\n{doc['method']}.\nThumbnails of arriving images: `thumbs-<shard>.blob` (one per collection). Build record: `{CFG.host}:{R.work}`.\n")
    log('top', dict(clusters=n, images=doc['n'], joined=joined_n, names={k: sum(1 for v in nm.values() if v['source'].split(':')[0] == k or (k == 'reused' and ':' in v['source'])) for k in ('labels', 'numbered', 'reused')}, seconds=round(time.monotonic() - t)))


# ---------------------------------------------------------------- aux, tiles
def aux(R: Run):
    import build_monet_aux as A
    t = time.monotonic(); log('shapes', A.shapes(R.dst)); proto = HERE.parents[1] / 'pipeline' / 'world3d'
    for cmd in ([sys.executable, str(proto / 'build_hull.py'), R.dst, '--quiet'], [sys.executable, str(proto / 'build_experiment.py'), R.dst, '--base', R.base, '--title', 'Local surgery',
                '--note', json.loads((R.W / 'top.json').read_text())['method']]):
        r = subprocess.run(cmd, capture_output=True, text=True); print(r.stdout[-600:], r.stderr[-600:]); assert r.returncode == 0, cmd
    for f in (AUX / 'shapes' / R.dst / 'shapes.bin', AUX / 'shapes' / R.dst / 'wrap2.bin'):
        Path(str(f) + '.gz').write_bytes(gzip.compress(f.read_bytes(), 6))
    log('aux done', round(time.monotonic() - t), 's')


def tiles(R: Run):
    for tier in ('web', 'mobile'):
        r = subprocess.run([sys.executable, str(HERE.parents[1] / 'pipeline' / 'world3d' / 'build_tiles.py'), tier, '--world', R.dst, '--out', R.dst, '--workers', str(R.workers)], capture_output=True, text=True)
        print(r.stdout[-300:], r.stderr[-800:]); assert r.returncode == 0, tier


# ---------------------------------------------------------------- compare
def compare(R: Run, other):
    """Against another world built from the same run: are the new rooms in the same places, with the same images and names?"""
    a = json.loads((R.W / 'top.json').read_text()); b = json.loads((ROOT / other / 'top.json').read_text()); na = json.loads((AUX / 'names' / R.dst / 'names.json').read_text())['clusters']; nb = json.loads((AUX / 'names' / other / 'names.json').read_text())['clusters']
    ca, cb = a['clusters'][R.n_orig:], b['clusters'][R.n_orig:]; out = dict(other=other, newRooms=[len(ca), len(cb)])
    if len(ca) == len(cb):
        out['scenePosMaxDiff'] = float(max(np.abs(np.array(x['pos']) - np.array(y['pos'])).max() for x, y in zip(ca, cb))); out['layoutMaxDiff'] = float(np.abs(np.array(a['tilesLayout']['positions']) - np.array(b['tilesLayout']['positions'])).max())
        same = 0; leaves = []
        for x, y in zip(ca, cb):
            ra = np.sort(np.fromfile(R.W / 'clusters' / f"{x['id']}.bin", '<u4', x['count'])); rb = np.sort(np.fromfile(ROOT / other / 'clusters' / f"{y['id']}.bin", '<u4', y['count'])); same += bool(len(ra) == len(rb) and (ra == rb).all()); leaves.append((x['interior']['leaves'], y['interior']['leaves']))
        out['roomsWithIdenticalImages'] = same; out['namesIdentical'] = sum(1 for i in range(R.n_orig, len(na)) if na[i]['name'] == nb[i]['name']); out['leavesPerRoomMedian'] = [float(np.median([l[0] for l in leaves])), float(np.median([l[1] for l in leaves]))]
        out['roomsWithSameLeafCount'] = sum(1 for l in leaves if l[0] == l[1])
    out['baseCountsChanged'] = sum(1 for x, y in zip(a['clusters'][:R.n_orig], b['clusters'][:R.n_orig]) if x['count'] != y['count'])
    (R.work / f'compare-{other}.json').write_text(json.dumps(out, indent=1)); log('compare', json.dumps(out))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--state', required=True); ap.add_argument('--dst', required=True); ap.add_argument('--base', default='world-monet-v1-e3dbal-flat'); ap.add_argument('--names-from', nargs='*', default=[])
    ap.add_argument('--compare', default=''); ap.add_argument('--stage', default='all', choices=['all', 'place', 'rooms', 'joined', 'top', 'aux', 'tiles', 'compare']); ap.add_argument('--workers', type=int, default=16)
    a = ap.parse_args(); R = Run(a)
    for name, fn in (('place', place), ('rooms', rooms), ('joined', joined), ('top', top), ('aux', aux), ('tiles', tiles)):
        if a.stage in ('all', name):
            fn(R)
    if a.compare and a.stage in ('all', 'compare'):
        compare(R, a.compare)
