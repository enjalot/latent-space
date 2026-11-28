"""hexmap-1 bundles from round 1's 2D map (gsv:/data2/hunt-lab/map2d/work/). No new placement.

  PY=/data2/latent-basemap-research/ruler-20261109/env/oct/bin/python
  $PY build.py fixture      /data2/hunt-lab/hexmap/fixture/          (200 neighbouring clusters of the surgery map, laid out together)
  $PY build.py base         /data2/hunt-lab/hexmap/monet-hex-base/   (19.3M MONET; layout saved to work/base-layout.npz)
  $PY build.py surgery      /data2/hunt-lab/hexmap/monet-hex-surgery-r6/ (base layout unchanged + the round 1 surgery arrivals)
  $PY build.py verify       base cells identical in both bundles (studies/map2d/hex-verify.json)
  $PY build.py measure      cartogram cost and map shape (studies/map2d/hex-measure.json)

Inputs (round 1): work/base-unit.f64.npy and work/surgery-unit.f64.npy (unit-square positions of every row; base rows
first), work/base/umap15/row_room.i32.npy and work/surgery/umap15/row_room_arrivals.i32.npy (cluster of each row),
monet2d-base / monet2d-surgery-r6 clusters.json (names, overlap, state) and manifest.json (collections, stores).
"""
from __future__ import annotations

import gzip, io, json, os, re, sys, time
from collections import Counter
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'map2d'))
import hexlib as H  # noqa: E402
from hexlib import log  # noqa: E402
from bundle import ThumbReader, single_ref  # noqa: E402  (round 1 exporter: thumbnail refs and reader)
from common import monet_refs, monet_store, arrival_store, FORWARD_SEQ, SURGWORK3D  # noqa: E402

R1 = Path('/data2/hunt-lab/map2d'); R1W = R1 / 'work'
OUT = Path('/data2/hunt-lab/hexmap'); WORK = OUT / 'work'
STUDY = HERE.parents[1] / 'studies' / 'map2d'
ATLAS_PX = (32, 96); BLOCK = 16


# ------------------------------------------------------------------ inputs
def load(kind):
    man = json.loads((R1 / ('monet2d-base' if kind == 'base' else 'monet2d-surgery-r6') / 'manifest.json').read_text())
    cl = json.loads((R1 / ('monet2d-base' if kind == 'base' else 'monet2d-surgery-r6') / 'clusters.json').read_text())
    lab0 = np.load(R1W / 'base' / 'umap15' / 'row_room.i32.npy').astype(np.int64); N0 = len(lab0)
    ref0 = monet_refs()
    if kind == 'base':
        U = np.load(R1W / 'base-unit.f64.npy'); return dict(U=U, lab=lab0, ref=ref0, coll=np.zeros(N0, np.uint8), N0=N0,
                                                                             clusters=cl, collections=man['collections'], keys=['monet'])
    U = np.load(R1W / 'surgery-unit.f64.npy')
    lab = np.concatenate([lab0, np.load(R1W / 'surgery' / 'umap15' / 'row_room_arrivals.i32.npy').astype(np.int64)])
    am = json.loads((R1W / 'surgery' / 'umap15' / 'arrival_manifest.json').read_text())
    coll = np.zeros(len(lab), np.uint8); ref = np.empty(len(lab), np.uint32); ref[:N0] = ref0
    for i, k in enumerate(FORWARD_SEQ, start=1):
        a, e = am['arrived_slices'][k]; coll[a:e] = i; ref[a:e] = single_ref(i, np.arange(e - a))
    return dict(U=U, lab=lab, ref=ref, coll=coll, N0=N0, clusters=cl, collections=man['collections'], keys=['monet'] + list(FORWARD_SEQ),
                am=am, n_r0=am['n_monet_rooms'])


def stores_for(bundle, keys):
    st = [monet_store()]
    for i, k in enumerate(keys[1:], start=1):
        st.append(arrival_store(i, k, bundle))
        s = st[-1]; s['offsets'] = s['offsets'].replace('/hunt-lab/data/map2d/', '/hunt-lab/data/hexmap/')
        s['local_offsets'] = str(OUT / bundle / 'thumbs' / f'{k}.offsets.u64')
    return st


def write_arrival_offsets(bundle, keys, am):
    if len(keys) == 1:
        return
    (OUT / bundle / 'thumbs').mkdir(parents=True, exist_ok=True); N0 = am['n_monet_rows']
    off = np.load(SURGWORK3D / 'ref-off.u32.npy').astype(np.uint64); ln = np.load(SURGWORK3D / 'ref-len.u16.npy').astype(np.uint64)
    for k in keys[1:]:
        a, e = am['arrived_slices'][k]; o = off[a - N0:e - N0]; l = ln[a - N0:e - N0]
        np.r_[o, o[-1] + l[-1]].astype('<u8').tofile(OUT / bundle / 'thumbs' / f'{k}.offsets.u64')


def centres_of(U, lab, K, rows=None):
    if rows is None:
        rows = np.arange(len(lab))
    l = lab[rows]; n = np.bincount(l, minlength=K).astype(np.float64)
    P = np.asarray(U[rows] if not isinstance(rows, slice) else U[rows], np.float64)
    c = np.stack([np.bincount(l, weights=P[:, j], minlength=K) for j in range(2)], 1) / np.maximum(n, 1)[:, None]
    return c, n.astype(np.int64)


# ------------------------------------------------------------------ families
STOP = set('a an and the of in on with for to by at from or as is are its it this that their his her de la le el des di images image photo photos photograph photographs picture pictures various other mixed misc'.split())


def family_cut(C, n, k, seed=0):
    from sklearn.cluster import KMeans
    km = KMeans(k, n_init=4, random_state=seed).fit(C, sample_weight=np.maximum(n, 1))
    return km.labels_.astype(np.int64)


def family_names(fam, names, n, k):
    words = [Counter() for _ in range(k)]; df = Counter()
    for f, nm, m in zip(fam, names, n):
        ws = [w for w in re.findall(r"[a-z][a-z'-]+", nm.lower()) if w not in STOP and len(w) > 2]
        for w in set(ws):
            words[f][w] += m
    for f in range(k):
        for w in words[f]:
            df[w] += 1
    out = []
    for f in range(k):
        sc = {w: c / (1 + df[w]) ** 0.7 for w, c in words[f].items()}
        top = sorted(sc, key=lambda w: -sc[w])[:2]
        out.append(' & '.join(t.title() for t in top) if top else f'Family {f}')
    return out


# ------------------------------------------------------------------ layout
def layout(C_r1, n, fam, n_fam):
    """Cartogram + growth for a set of clusters laid out together. Returns cells and the disc centres."""
    Q = H.quotas(n); R = H.disc_radius(Q)
    s = H.initial_scale(C_r1, R); C0 = (C_r1 - C_r1.mean(0)) * s
    t = time.monotonic(); C1, it = H.separate(C0, R, fam); log(f'separate: {it} iterations, {time.monotonic() - t:.0f}s, scale {s:.1f}')
    half = int(np.abs(C1).max() / 1.5 + R.max() + 200)
    g = H.Grid(half); t = time.monotonic()
    terr, stuck = H.grow(g, C1, Q, fam, np.arange(len(n))); log(f'grow: {len(terr)} territories, {len(stuck)} stuck, {time.monotonic() - t:.0f}s')
    return dict(Q=Q, R=R, scale=s, shift=C_r1.mean(0), C1=C1, grid=g, terr=terr, stuck=stuck)


def assign_rows(U, lab, rows, terr, K, workers=16):
    """Cell (index into the bundle's cell list) of each row in `rows`, by co-bisection per cluster."""
    order = np.argsort(lab[rows], kind='stable'); rows = rows[order]
    st = np.r_[0, np.cumsum(np.bincount(lab[rows], minlength=K))]
    cell_q, cell_r, cell_cl, cell_start = [], [], [], np.zeros(K + 1, np.int64)
    for k in range(K):
        q, r = terr[k]; o = np.lexsort((q, r)); cell_q.append(q[o]); cell_r.append(r[o]); cell_cl.append(np.full(len(q), k))
        cell_start[k + 1] = cell_start[k] + len(q)
    cq = np.concatenate(cell_q); cr = np.concatenate(cell_r); ccl = np.concatenate(cell_cl)
    Hc = H.hex_center(cq, cr); row_cell = np.full(len(lab), -1, np.int64)
    for k in range(K):
        rk = rows[st[k]:st[k + 1]]
        if len(rk) == 0:
            continue
        P = np.asarray(U[np.sort(rk)], np.float64); rk = np.sort(rk)
        loc = H.cobisect(P, Hc[cell_start[k]:cell_start[k + 1]])
        row_cell[rk] = cell_start[k] + loc
    return cq, cr, ccl, cell_start, row_cell


# ------------------------------------------------------------------ bundle files
_RD = None


def _block_job(job):
    from PIL import Image
    (bq, br), items, out, stores, sub = job
    global _RD
    if _RD is None:
        _RD = ThumbReader(stores)
    rd = _RD; sheets = {px: Image.new('RGBA', (BLOCK * px, BLOCK * px), (0, 0, 0, 0)) for px in ATLAS_PX}
    cols = []
    for ci, q, r, ref in items:
        b = rd.read(int(ref)); rgb = (60, 60, 60)
        if b:
            im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; s = min(w, h)
            im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
            for px in ATLAS_PX:
                sheets[px].paste(im.resize((px, px), Image.Resampling.LANCZOS), ((q - BLOCK * bq) * px, (r - BLOCK * br) * px))
            rgb = tuple(int(v) for v in np.asarray(im.resize((8, 8), Image.Resampling.BOX), np.float64).reshape(-1, 3).mean(0))
        cols.append((ci, rgb))
    for px in ATLAS_PX:
        p = out / 'atlas' / str(px) / sub if sub else out / 'atlas' / str(px); p.mkdir(parents=True, exist_ok=True)
        sheets[px].save(p / f'{bq}_{br}.webp', 'WEBP', quality=74, method=4)
    return cols


def write_bundle(name, D, cq, cr, ccl, cell_start, members, U, clusters, families, stores, scores, built, readme, extra_flags=None,
                 workers=20, layout='even'):
    out = OUT / name; out.mkdir(parents=True, exist_ok=True); t0 = time.monotonic()
    nc = len(cq); ref, coll = D['ref'], D['coll']
    counts = np.array([len(m) for m in members], np.int64)
    assert counts.max() < 65536
    # representative = member nearest the median position of the cell's base members (all members if none)
    reps = np.empty(nc, np.int64); pack = np.empty(nc, np.float64); arr = np.empty(nc, np.int64); dom = np.empty(nc, np.uint8)
    for i, m in enumerate(members):
        P = np.asarray(U[m], np.float64); base = coll[m] == 0; Pb = P[base] if base.any() else P
        med = np.median(Pb, 0); mb = m[base] if base.any() else m
        reps[i] = mb[int(np.argmin(((Pb - med) ** 2).sum(1)))]       # a base picture when the cell has one (base cells keep their rep)
        pack[i] = np.sqrt(((Pb - Pb.mean(0)) ** 2).sum(1)).mean() if len(Pb) > 1 else 0.0
        c = np.bincount(coll[m], minlength=8); arr[i] = len(m) - c[0]; dom[i] = int(np.argmax(c))
    # packing rank against the base cells' distribution (cells holding base pictures), so base cells keep their byte
    hasb = np.array([bool((coll[m] == 0).any()) for m in members]); ref_d = np.sort(pack[hasb]) if hasb.any() else np.sort(pack)
    rank = np.searchsorted(ref_d, pack, side='left')
    packing = np.clip(np.round(255 * (1 - rank / max(len(ref_d) - 1, 1))), 0, 255).astype(np.uint8)
    # atlas + colours
    bq = np.floor_divide(cq, BLOCK); br = np.floor_divide(cr, BLOCK); bk = (bq + 32768) * 65536 + (br + 32768)
    o = np.argsort(bk, kind='stable'); st = np.flatnonzero(np.r_[True, bk[o][1:] != bk[o][:-1]]); en = np.r_[st[1:], nc]
    jobs = [((int(bq[o[a]]), int(br[o[a]])), [(int(i), int(cq[i]), int(cr[i]), int(ref[reps[i]])) for i in o[a:b]], out, stores, '') for a, b in zip(st, en)]
    rgb = np.zeros((nc, 3), np.uint8); t = time.monotonic()
    with get_context('fork').Pool(workers) as pool:
        for cols in pool.imap_unordered(_block_job, jobs, chunksize=4):
            for ci, c in cols:
                rgb[ci] = c
    log(f'atlas: {len(jobs)} blocks in {time.monotonic() - t:.0f}s')
    rec = np.zeros(nc, dtype=[('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep_ref', '<u4'), ('cr', 'u1'), ('cg', 'u1'),
                              ('cb', 'u1'), ('flags', 'u1'), ('arrival', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])
    assert rec.itemsize == 20 and np.abs(cq).max() < 32768 and np.abs(cr).max() < 32768
    newc = np.array([c['state'] == 'new' for c in clusters])
    rec['q'] = cq; rec['r'] = cr; rec['cluster'] = ccl; rec['count'] = counts; rec['rep_ref'] = ref[reps]
    rec['cr'], rec['cg'], rec['cb'] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    rec['flags'] = (arr > 0) * 1 | newc[ccl] * 2; rec['arrival'] = np.clip(np.round(255 * arr / counts), 0, 255); rec['coll'] = dom; rec['packing'] = packing
    rec.tofile(out / 'cells.bin')
    # members
    idx = np.zeros(nc + 1, np.uint64); mm = []
    for i, m in enumerate(members):
        r8 = np.zeros(len(m), dtype=[('ref', '<u4'), ('coll', 'u1'), ('slot', 'u1'), ('res', '<u2')])
        r8['ref'] = ref[m]; r8['coll'] = coll[m]; r8['slot'] = np.minimum(np.arange(len(m)), 255); mm.append(r8)
        idx[i + 1] = idx[i] + len(m) * 8
    np.concatenate(mm).tofile(out / 'members.bin'); idx.astype('<u8').tofile(out / 'members.idx')
    xy = H.hex_center(cq, cr)
    bounds = dict(xmin=float(xy[:, 0].min() - 1), xmax=float(xy[:, 0].max() + 1), ymin=float(xy[:, 1].min() - 1), ymax=float(xy[:, 1].max() + 1))
    blocks = sorted({(int(a), int(b)) for a, b in zip(bq, br)})
    man = dict(format='hexmap-1', name=name, layout=layout, n_rows=int(counts.sum()), n_cells=int(nc), n_clusters=len(clusters), n_families=len(families),
               cell_target=H.CELL_TARGET, bounds=bounds, grid=dict(orientation='pointy', radius=1, axial='x = sqrt(3)*(q + r/2), y = 1.5*r'),
               collections=D['collections'], thumb_stores={'ref': 'as map2d-1: store = ref >>> 28; store 0 sharded (shard = (ref >>> 14) & 0x3FFF, '
                                                                   'row = ref & 0x3FFF); store s > 0 single (row = ref & 0x0FFFFFFF); bytes = blob[off[row] .. off[row+1])',
                                                            'stores': [{k: v for k, v in s.items() if not k.startswith('local_')} for s in stores]},
               atlas=dict(block=BLOCK, sizes=list(ATLAS_PX), blocks=blocks), cells_per_picture_stats=dict(
                   min=int(counts.min()), p05=float(np.percentile(counts, 5)), median=float(np.median(counts)), p95=float(np.percentile(counts, 95)), max=int(counts.max())),
               scores=scores, built=dict(**built, utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())))
    man['lod'] = write_lods(out, rec, stores, workers)
    (out / 'manifest.json').write_text(json.dumps(man, indent=1))
    (out / 'clusters.json').write_text(json.dumps(clusters, separators=(',', ':')))
    (out / 'families.json').write_text(json.dumps(families, separators=(',', ':')))
    for f in ('manifest.json', 'clusters.json', 'families.json', 'cells.bin', 'lod1.bin', 'lod2.bin', 'lod3.bin'):
        (out / (f + '.gz')).write_bytes(gzip.compress((out / f).read_bytes(), 9))
    (out / 'README.md').write_text(f"""# {name} (hexmap-1)

{readme}

Format `hexmap-1` (studies/map2d/BRIEF-HEX.md + CONTRACT-CHANGES.md "hexmap-1"). Built by
`latent-hunt-lab/pipeline/hexmap/build.py`; command in `manifest.built`.

- {man['n_rows']:,} pictures in {nc:,} cells of {len(clusters):,} clusters in {len(families)} families. Pictures per cell:
  {man['cells_per_picture_stats']}.
- `cells.bin(.gz)`: 20-byte records (i16 q, i16 r, u16 cluster, u16 count, u32 rep_ref, u8 r g b, u8 flags (1 arrivals,
  2 new cluster), u8 arrival_share, u8 collection, u8 packing (255 = tightest on the round 1 map, by rank), u8 reserved),
  sorted by cluster then (r, q); `clusters[k].cell_start`/`n_cells` give the run.
- `members.idx` (u64 byte offsets, cells + 1) / `members.bin` (8 bytes: u32 ref, u8 collection, u8 slot, u16 reserved),
  in slot order (Morton order of round 1 positions inside the cell; base pictures before joined arrivals).
- `atlas/{{32,96}}/{{bq}}_{{br}}.webp`: 16x16 sheets of square thumbnails, bq = floor(q/16), br = floor(r/16), cell at
  column q - 16*bq, row r - 16*br; transparent where no cell.
- `clusters.json`, `families.json`: see the contract; `label` is the centre of the cell deepest inside the territory.
- `thumbs/<key>.offsets.u64`: offsets into the arrival blobs (as round 1).
""")
    log(f'bundle {name}: {time.monotonic() - t0:.0f}s')
    return man, rec


def _page_job(job):
    """One lod sheet page: up to 256 records, slot = index % 256, laid out 16 x 16."""
    from PIL import Image
    page, items, out, stores, sub = job
    global _RD
    if _RD is None:
        _RD = ThumbReader(stores)
    sheets = {px: Image.new('RGBA', (BLOCK * px, BLOCK * px), (0, 0, 0, 0)) for px in ATLAS_PX}
    for slot, ref in items:
        b = _RD.read(int(ref))
        if not b:
            continue
        im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; s = min(w, h)
        im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
        for px in ATLAS_PX:
            sheets[px].paste(im.resize((px, px), Image.Resampling.LANCZOS), ((slot % BLOCK) * px, (slot // BLOCK) * px))
    for px in ATLAS_PX:
        p = out / 'atlas' / str(px) / sub; p.mkdir(parents=True, exist_ok=True)
        sheets[px].save(p / f'p{page}.webp', 'WEBP', quality=74, method=4)
    return page


def write_lods(out, rec, stores, workers, levels=(1, 2, 3)):
    """Coarser levels for the continent preview: cells grouped by (cluster, coarse hexagon) with hexlib.coarse (the
    exact rule in CONTRACT-CHANGES). Record layout as cells.bin, sorted by cluster then (r, q) at the level. Sheets are
    addressed by record index: page = i // 256, slot = i % 256."""
    import shutil
    info = []
    xy = H.hex_center(rec['q'], rec['r']); cnt = rec['count'].astype(np.int64)
    for L in levels:
        Q, R = H.coarse(rec['q'], rec['r'], L)
        key = (rec['cluster'].astype(np.int64) << 34) | ((R + 65536) << 17) | (Q + 65536)
        o = np.lexsort((-cnt, key)); ks = key[o]; st = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1]]); en = np.r_[st[1:], len(o)]
        g = np.zeros(len(st), rec.dtype)
        cen = H.hex_center(Q, R) * (1 << L)
        for gi, (a, b) in enumerate(zip(st, en)):
            m = o[a:b]; d = ((xy[m] - cen[m[0]]) ** 2).sum(1)
            j = m[np.lexsort((-cnt[m], np.round(d, 6)))[0]]
            w = cnt[m]; g[gi] = rec[j]
            g[gi]['q'] = Q[j]; g[gi]['r'] = R[j]; g[gi]['count'] = min(int(w.sum()), 65535)
            g[gi]['flags'] = np.bitwise_or.reduce(rec['flags'][m]); tw = max(int(w.sum()), 1)
            g[gi]['arrival'] = int(round(float((rec['arrival'][m] * w).sum()) / tw))
            g[gi]['coll'] = int(np.argmax(np.bincount(rec['coll'][m], weights=w, minlength=8)))
            g[gi]['packing'] = int(round(float(rec['packing'][m].mean())))
        g.tofile(out / f'lod{L}.bin')
        for px in ATLAS_PX:
            shutil.rmtree(out / 'atlas' / str(px) / f'L{L}', ignore_errors=True)
        n_pages = (len(g) + 255) // 256
        jobs = [(p, [(i - p * 256, int(g['rep_ref'][i])) for i in range(p * 256, min(len(g), (p + 1) * 256))], out, stores, f'L{L}') for p in range(n_pages)]
        with get_context('fork').Pool(workers) as pool:
            for _ in pool.imap_unordered(_page_job, jobs, chunksize=4):
                pass
        shared = int(len(g) - len(np.unique(np.c_[g['q'], g['r']], axis=0)))
        info.append(dict(level=L, records=int(len(g)), pages=int(n_pages), file=f'lod{L}.bin', atlas=f'atlas/{{px}}/L{L}/p{{page}}.webp',
                         addressing='page = i // 256, slot = i % 256, column = slot % 16, row = slot // 16', coarse_hexagons_shared_by_clusters=shared))
        log(f'lod {L}: {len(g):,} groups, {n_pages} pages, {shared} coarse hexagons shared')
    return info


def cluster_records(cl_in, ccl, cq, cr, cell_start, fam, n, K, clusters_mix):
    best, _ = H.label_points(cq, cr, ccl, K); xy = H.hex_center(cq, cr); out = []
    for k in range(K):
        c = cl_in[k]
        out.append(dict(id=k, name=c['name'], name_overlap=c['name_overlap'], family=int(fam[k]), n=int(n[k]),
                        n_cells=int(cell_start[k + 1] - cell_start[k]), cell_start=int(cell_start[k]), state=c['state'],
                        collection_mix=clusters_mix[k], label=[round(float(xy[best[k], 0]), 3), round(float(xy[best[k], 1]), 3)], rep=c['rep'][:9]))
    return out


def family_records(fam, names, cl_rec, cq, cr, ccl, n_fam):
    xy = H.hex_center(cq, cr); fam_of_cell = fam[ccl]; out = []
    for f in range(n_fam):
        m = fam_of_cell == f
        if not m.any():
            continue
        p = xy[m]; c = np.average(p, axis=0, weights=None); i = int(np.argmin(((p - c) ** 2).sum(1)))
        members = [r['id'] for r in cl_rec if r['family'] == f]
        out.append(dict(id=f, name=names[f], n=int(sum(cl_rec[k]['n'] for k in members)), n_clusters=len(members),
                        label=[round(float(p[i, 0]), 3), round(float(p[i, 1]), 3)],
                        bbox=[round(float(p[:, 0].min() - 1), 2), round(float(p[:, 1].min() - 1), 2), round(float(p[:, 0].max() + 1), 2), round(float(p[:, 1].max() + 1), 2)],
                        clusters=members))
    return out


def members_of(row_cell, nc, rows_first=None, U=None):
    """Rows per cell in slot order (Morton over round 1 positions), base rows first."""
    o = np.argsort(row_cell, kind='stable'); rc = row_cell[o]; st = np.searchsorted(rc, np.arange(nc + 1))
    mem = []
    for i in range(nc):
        m = o[st[i]:st[i + 1]]
        if len(m) > 1:
            if rows_first is None:
                m = m[np.argsort(H.morton_rank(np.asarray(U[m], np.float64)), kind='stable')]
            else:                        # base pictures in their own order (as in the base bundle), then arrivals in theirs
                a, b = m[m < rows_first], m[m >= rows_first]
                a = a[np.argsort(H.morton_rank(np.asarray(U[a], np.float64)), kind='stable')] if len(a) > 1 else a
                b = b[np.argsort(H.morton_rank(np.asarray(U[b], np.float64)), kind='stable')] if len(b) > 1 else b
                m = np.r_[a, b]
        mem.append(m)
    return mem


def mix(lab, coll, keys, K):
    M = np.zeros((K, len(keys)), np.int64); np.add.at(M, (lab, coll.astype(np.int64)), 1)
    return [{keys[c]: int(M[k, c]) for c in range(len(keys)) if M[k, c]} for k in range(K)]


# ------------------------------------------------------------------ drivers
def cmd_fixture():
    D = load('surgery'); U = D['U']; lab = D['lab']; cl = D['clusters']; K_all = len(cl)
    C_all, n_all = centres_of(U, lab, K_all)
    seed = next(k for k, c in enumerate(cl) if c['state'] == 'new' and c['collection_mix'].get('bl250k'))
    near = np.argsort(((C_all - C_all[seed]) ** 2).sum(1))[:200]; near = np.sort(near)
    remap = np.full(K_all, -1, np.int64); remap[near] = np.arange(len(near))
    rows = np.flatnonzero(remap[lab] >= 0); lab_f = remap[lab]
    K = len(near); C, n = C_all[near], n_all[near]
    n_fam = 5; fam = family_cut(C, n, n_fam)
    L = layout(C, n, fam, n_fam)
    labf = np.where(lab_f >= 0, lab_f, 0)
    cq, cr, ccl, cs, row_cell = assign_rows(U, labf, rows, L['terr'], K)
    mem = members_of(row_cell[rows], len(cq), U=None if False else _Sub(U, rows))
    mem = [rows[m] for m in mem]
    cin = [dict(cl[k], state=cl[k]['state']) for k in near]
    cl_rec = cluster_records(cin, ccl, cq, cr, cs, fam, n, K, mix(labf[rows], D['coll'][rows], D['keys'], K))
    fams = family_records(fam, family_names(fam, [c['name'] for c in cin], n, n_fam), cl_rec, cq, cr, ccl, n_fam)
    name = 'fixture'; write_arrival_offsets(name, D['keys'], D['am'])
    D2 = dict(D, collections=D['collections'])
    write_bundle(name, D2, cq, cr, ccl, cs, mem, U, cl_rec, fams, stores_for(name, D['keys']),
                 scores=dict(note='fixture: not measured', stuck=len(L['stuck'])), built=dict(command='pipeline/hexmap/build.py fixture'),
                 readme='Fixture: the 200 clusters of the round 1 surgery map nearest a new British Library cluster, laid out together '
                        '(base, joined and new clusters alike); 5 families. Not for measurement.')


class _Sub:
    """U restricted to `rows`, indexable by positions 0..len(rows)-1."""
    def __init__(self, U, rows):
        self.U, self.rows = U, rows

    def __getitem__(self, i):
        return np.asarray(self.U[self.rows[i]])


if __name__ == '__main__':
    if os.environ.get('HEX_TRACE'):
        import faulthandler; faulthandler.dump_traceback_later(int(os.environ['HEX_TRACE']), repeat=True)
    OUT.mkdir(parents=True, exist_ok=True); WORK.mkdir(parents=True, exist_ok=True)
    {'fixture': cmd_fixture}[sys.argv[1]]()
