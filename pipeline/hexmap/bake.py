"""Precomputed geometry and layout for any hexmap-1 bundle: adds <bundle>/baked/ and manifest.baked, changes nothing else.

  PY=/data2/latent-basemap-research/ruler-20261109/env/oct/bin/python
  $PY bake.py <bundle dir or name> [--workers 8]

Reads only the bundle's own manifest.json, cells.bin, clusters.json, families.json. Memory is O(cells) arrays plus one
1024 px tile per pyramid depth. Formats: studies/map2d/CONTRACT-CHANGES.md, "baked-1" (written alongside this file).

Conventions
- zoom z: CSS px per map unit = 2^z (a hexagon of circumradius 1 is sqrt(3) * 2^z px wide on screen).
- vertices: hexagon (q, r) has centre (X, Y) = (2q + r, 3r) on the integer vertex lattice, vertices at
  (X, Y) + (1, 1), (0, 2), (-1, 1), (-1, -1), (0, -2), (1, -1); map units x = X * sqrt(3) / 2, y = Y / 2.
- far pyramid frame: the square [-H, H]^2 in map units, H = smallest power of two >= max |x|, |y| of any cell vertex;
  level t has 2^t x 2^t tiles of 1024 px; tile (x, y) covers map x in [-H + x*s, -H + (x+1)*s), s = 2H / 2^t
  (y likewise); px per map unit = 1024 * 2^t / (2H), i.e. z = log2(1024 * 2^t / (2H)).
"""
from __future__ import annotations

import argparse, gzip, json, math, os, sys, time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import hexlib as H  # noqa: E402
from hexlib import log  # noqa: E402

OUT = Path('/data2/hunt-lab/hexmap')
REC = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep_ref', '<u4'), ('cr', 'u1'), ('cg', 'u1'), ('cb', 'u1'),
                ('flags', 'u1'), ('arrival', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])
BLOCK = 128; LOC = 8; TILE = 1024; VERSION = 'baked-3'
S3 = math.sqrt(3.0)
# neighbour j of hexlib.NB lies at angle ANG[j]; its shared edge runs from vertex ANG-30 to ANG+30 (counter-clockwise)
NB_ANGLE = np.array([0, 180, 60, 240, 300, 120])
VOFF = np.array([(1, 1), (0, 2), (-1, 1), (-1, -1), (0, -2), (1, -1)], np.int64)     # vertices at 30, 90, ..., 330 degrees
EDGE_V = np.array([(((a - 30) % 360 - 30) // 60, ((a + 30) % 360 - 30) // 60) for a in NB_ANGLE], np.int64)
FONTS = dict(cluster=dict(file='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', px=13, line=16, pad=5, tracking=0.0, upper=False,
                          css='600 13px system-ui, sans-serif; line-height 16px'),
             family=dict(file='/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf', px=15, line=19, pad=8, tracking=0.2, upper=True,
                         css='400 15px Georgia, serif; uppercase; letter-spacing 0.2em; line-height 19px'))
SCREENS = dict(desktop=1440, phone=390)
MARGIN = 4.0             # px kept free around every label box
WRAP_AT = 16             # names longer than this (characters) also get a two-line variant


def wgz(p: Path, b: bytes):
    p.write_bytes(b)
    if len(b) > 100_000:
        (p.parent / (p.name + '.gz')).write_bytes(gzip.compress(b, 6))


# ------------------------------------------------------------------ lookup of cells by (q, r)
class Lookup:
    def __init__(self, q, r, vals):
        k = H_key(q, r); self.o = np.argsort(k); self.k = k[self.o]; self.vals = vals

    def get(self, q, r, missing=-1):
        k = H_key(q, r); p = np.minimum(np.searchsorted(self.k, k), len(self.k) - 1); hit = self.k[p] == k
        return np.where(hit, self.vals[self.o[p]], missing), hit


def H_key(q, r):
    return (np.asarray(q, np.int64) + (1 << 20)) * (1 << 21) + (np.asarray(r, np.int64) + (1 << 20))


# ------------------------------------------------------------------ borders
def border_edges(q, r, region_id, block_of, lookup_id):
    """Directed boundary edges (land on the left) of the regions: arrays of start/end vertex keys and integer coords."""
    S, E, I, Bk = [], [], [], []
    X = 2 * q + r; Y = 3 * r
    for j, (dq, dr) in enumerate(H.NB):
        nid, hit = lookup_id.get(q + dq, r + dr)
        m = ~hit | (nid != region_id)
        a, b = EDGE_V[j]
        S.append(np.c_[X[m] + VOFF[a, 0], Y[m] + VOFF[a, 1]]); E.append(np.c_[X[m] + VOFF[b, 0], Y[m] + VOFF[b, 1]])
        I.append(region_id[m]); Bk.append(block_of[m])
    return np.concatenate(S), np.concatenate(E), np.concatenate(I), np.concatenate(Bk)


def vkey(V):
    return (V[:, 0].astype(np.int64) + (1 << 20)) * (1 << 21) + (V[:, 1].astype(np.int64) + (1 << 20))


def link_loops(S, E, I):
    """Order the directed edges into closed loops (same id). Returns a list of edge-index arrays."""
    ks = vkey(S) + (I.astype(np.int64) << 42); ke = vkey(E) + (I.astype(np.int64) << 42)
    o = np.argsort(ks, kind='stable'); kso = ks[o]
    lo = np.searchsorted(kso, ke, 'left'); hi = np.searchsorted(kso, ke, 'right')
    nxt = np.where(hi - lo == 1, o[np.minimum(lo, len(o) - 1)], -1)
    # pinch vertices (two territories' corners meeting, or a territory touching itself): pair outgoing edges in order
    amb = np.flatnonzero(hi - lo > 1)
    used = {}
    for e in amb:
        a, b = lo[e], hi[e]; c = used.get(a, a); nxt[e] = o[c]; used[a] = c + 1
    seen = np.zeros(len(S), bool); loops = []
    for e0 in range(len(S)):
        if seen[e0]:
            continue
        path = []; e = e0
        while e >= 0 and not seen[e]:
            seen[e] = True; path.append(e); e = nxt[e]
        loops.append(np.array(path, np.int64))
    return loops


def pack_polylines(polys):
    """[(id, kind, flags, V int (n, 2))] -> bytes: u32 n, u32 id, u8 flags, u8 kind, u16 reserved, n x (f32 x, f32 y)."""
    out = []
    for pid, kind, flags, V in polys:
        h = np.zeros(1, dtype=[('n', '<u4'), ('id', '<u4'), ('flags', 'u1'), ('kind', 'u1'), ('res', '<u2')])
        h['n'] = len(V); h['id'] = pid; h['flags'] = flags; h['kind'] = kind
        xy = np.c_[V[:, 0] * (S3 / 2), V[:, 1] * 0.5].astype('<f4')
        out.append(h.tobytes()); out.append(xy.tobytes())
    return b''.join(out)


def rdp(P, eps):
    if len(P) < 3:
        return P
    keep = np.zeros(len(P), bool); keep[0] = keep[-1] = True; stack = [(0, len(P) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        d = P[b] - P[a]; L = np.hypot(*d); seg = P[a + 1:b] - P[a]
        dist = np.abs(seg[:, 0] * d[1] - seg[:, 1] * d[0]) / L if L > 0 else np.hypot(seg[:, 0], seg[:, 1])
        i = int(np.argmax(dist))
        if dist[i] > eps:
            keep[a + 1 + i] = True; stack += [(a, a + 1 + i), (a + 1 + i, b)]
    return P[keep]


def borders(c, fam_of_cluster, blk_of_cell, n_blocks):
    """Per-block cluster and family borders, and the simplified far version. Returns bytes per block + far bytes."""
    q = c['q'].astype(np.int64); r = c['r'].astype(np.int64); cl = c['cluster'].astype(np.int64)
    res = {}
    # family regions: land plus every water hexagon next to that family's land (one hexagon out), so 1-hexagon gaps
    # inside a family are filled and the family line runs through the water between families
    fam = fam_of_cluster[cl]
    rq = [q]; rr = [r]; rf = [fam]; rb = [blk_of_cell]
    for dq, dr in H.NB:
        rq.append(q + dq); rr.append(r + dr); rf.append(fam); rb.append(blk_of_cell)
    rq = np.concatenate(rq); rr = np.concatenate(rr); rf = np.concatenate(rf); rb = np.concatenate(rb)
    k = H_key(rq, rr); o = np.lexsort((rf, k)); k, rq, rr, rf, rb = k[o], rq[o], rr[o], rf[o], rb[o]
    first = np.r_[True, k[1:] != k[:-1]]; fq, fr_, ff, fblk = rq[first], rr[first], rf[first], rb[first]   # a water hexagon's edges go to the block of a land cell next to it
    for kind, (qq, rrr, ids, blk) in (('cluster', (q, r, cl, blk_of_cell)), ('family', (fq, fr_, ff, fblk))):
        t = time.monotonic(); lk = Lookup(qq, rrr, ids)
        S, E, I, Bk = border_edges(qq, rrr, ids, blk, lk)
        loops = link_loops(S, E, I)
        per_block = [[] for _ in range(n_blocks)]; far = []
        kcode = 0 if kind == 'cluster' else 1
        for L in loops:
            V = np.r_[S[L], E[L][-1:]]; pid = int(I[L[0]]); bl = Bk[L]
            closed_loop = np.array_equal(V[0], V[-1])
            cut = np.flatnonzero(np.r_[True, bl[1:] != bl[:-1]]); ends = np.r_[cut[1:], len(L)]
            if len(cut) == 1:
                per_block[bl[0]].append((pid, kcode, 1 if closed_loop else 0, V))
            else:
                for a, e in zip(cut, ends):
                    per_block[bl[a]].append((pid, kcode, 2 | 4, np.r_[S[L[a:e]], E[L[e - 1]][None]]))
            P = np.c_[V[:, 0] * (S3 / 2), V[:, 1] * 0.5]
            if len(P) > 8 and (np.ptp(P[:, 0]) + np.ptp(P[:, 1])) > 3:
                Ps = rdp(P[:-1] if closed_loop else P, 1.5)
                far.append((pid, kcode, 1 if closed_loop else 0, np.c_[Ps[:, 0] / (S3 / 2), Ps[:, 1] / 0.5]))
        res[kind] = ([pack_polylines(b) for b in per_block], far, len(S), len(loops))
        log(f'borders {kind}: {len(S):,} edges, {len(loops):,} loops, {time.monotonic() - t:.0f}s')
    far_bytes = pack_far(res['family'][1] + res['cluster'][1])
    return res, far_bytes


def pack_far(polys):
    out = []
    for pid, kind, flags, P in polys:
        h = np.zeros(1, dtype=[('n', '<u4'), ('id', '<u4'), ('flags', 'u1'), ('kind', 'u1'), ('res', '<u2')])
        h['n'] = len(P); h['id'] = pid; h['flags'] = flags; h['kind'] = kind
        out.append(h.tobytes()); out.append(np.c_[P[:, 0] * (S3 / 2), P[:, 1] * 0.5].astype('<f4').tobytes())
    return b''.join(out)


def blk_index(q, r):
    return np.floor_divide(q, BLOCK), np.floor_divide(r, BLOCK)


# ------------------------------------------------------------------ far pyramid
def frame_H(c):
    xy = H.hex_center(c['q'], c['r']); m = float(np.abs(xy).max()) + 1.0
    return float(2 ** math.ceil(math.log2(m)))


def far_pyramid(out, c, newc, Hh, tmax):
    """Deepest level by exact per-pixel hexagon lookup, coarser levels by 2x2 box filtering (premultiplied alpha)."""
    from PIL import Image
    lk = Lookup(c['q'], c['r'], np.arange(len(c)))
    col = np.c_[c['cr'], c['cg'], c['cb']].astype(np.float32)
    add = np.c_[c['arrival'], np.where(newc[c['cluster']], 255, 0), np.where(c['flags'] & 1, 255, 0)].astype(np.float32)
    xy = H.hex_center(c['q'], c['r'])
    n = 1 << tmax; s = 2 * Hh / n; occ = set()
    for ox in (-1.0, 0.0, 1.0):                      # a hexagon's corners can reach a neighbouring tile
        for oy in (-1.0, 0.0, 1.0):
            tx = np.floor((xy[:, 0] + ox + Hh) / s).astype(np.int64); ty = np.floor((xy[:, 1] + oy + Hh) / s).astype(np.int64)
            occ.update(map(tuple, np.unique(np.c_[tx, ty], axis=0).tolist()))
    stats = dict(tiles=0, bytes=0)

    def leaf(x, y):
        if (x, y) not in occ:
            return None
        u = (np.arange(TILE) + 0.5) / TILE * s; X = -Hh + x * s + u; Y = -Hh + y * s + u
        XX, YY = np.meshgrid(X, Y); qq, rr = H.hex_round(np.stack([XX, YY], -1))
        idx, hit = lk.get(qq.ravel(), rr.ravel())
        if not hit.any():
            return None
        rgba = np.zeros((TILE * TILE, 4), np.float32); ad = np.zeros((TILE * TILE, 4), np.float32)
        rgba[hit, :3] = col[idx[hit]]; rgba[hit, 3] = 255; ad[hit, :3] = add[idx[hit]]; ad[hit, 3] = 255
        return rgba.reshape(TILE, TILE, 4), ad.reshape(TILE, TILE, 4)

    def save(t, x, y, img, ad):
        for name, arr, lossless in (('far', img, False), ('far-add', ad, True)):
            p = out / name / str(t); p.mkdir(parents=True, exist_ok=True)
            a = arr.copy(); al = a[..., 3:4]
            a[..., :3] = np.where(al > 0, a[..., :3] / np.maximum(al, 1e-6) * 255, 0)       # un-premultiply
            im = Image.fromarray(np.clip(np.round(a), 0, 255).astype(np.uint8), 'RGBA'); f = p / f'{x}_{y}.webp'
            im.save(f, 'WEBP', lossless=lossless, quality=88 if not lossless else 100, method=4); stats['tiles'] += 1; stats['bytes'] += f.stat().st_size

    def rec(t, x, y):
        if t == tmax:
            r = leaf(x, y)
            if r is None:
                return None
            img, ad = r; img = img.copy(); img[..., :3] *= img[..., 3:4] / 255; ad = ad.copy(); ad[..., :3] *= ad[..., 3:4] / 255
            save(t, x, y, img, ad); return img, ad
        kids = [[rec(t + 1, 2 * x + i, 2 * y + j) for i in (0, 1)] for j in (0, 1)]
        if all(k is None for row in kids for k in row):
            return None
        img = np.zeros((TILE, TILE, 4), np.float32); ad = np.zeros_like(img); h = TILE // 2
        for j in (0, 1):
            for i in (0, 1):
                k = kids[j][i]
                if k is None:
                    continue
                for src, dst in ((k[0], img), (k[1], ad)):
                    d = src.reshape(h, 2, h, 2, 4).mean((1, 3)); dst[j * h:(j + 1) * h, i * h:(i + 1) * h] = d
        save(t, x, y, img, ad); return img, ad

    rec(0, 0, 0)
    return stats


def far_meta_pyramid(out, c, Hh, tmax, c995):
    """far-meta/{t}/{x}_{y}.webp, lossless: R = dominant collection id of the cell, G = round(255 * log1p(count) /
    log1p(count_p995)) clipped, B = arrival share, A = 255 on land. Coarser levels per 2x2: A = 255 * land share,
    G and B = mean over the land pixels, R = the collection of the land pixel with the highest G (ids are never averaged)."""
    from PIL import Image
    lk = Lookup(c['q'], c['r'], np.arange(len(c)))
    g = np.clip(np.round(255 * np.log1p(c['count'].astype(np.float64)) / math.log1p(max(c995, 1))), 0, 255)
    meta = np.c_[c['coll'], g, c['arrival']].astype(np.uint8)
    xy = H.hex_center(c['q'], c['r']); n = 1 << tmax; s = 2 * Hh / n; occ = set()
    for ox in (-1.0, 0.0, 1.0):
        for oy in (-1.0, 0.0, 1.0):
            tx = np.floor((xy[:, 0] + ox + Hh) / s).astype(np.int64); ty = np.floor((xy[:, 1] + oy + Hh) / s).astype(np.int64)
            occ.update(map(tuple, np.unique(np.c_[tx, ty], axis=0).tolist()))
    stats = dict(tiles=0, bytes=0)

    def save(t, x, y, a):
        p = out / 'far-meta' / str(t); p.mkdir(parents=True, exist_ok=True); f = p / f'{x}_{y}.webp'
        Image.fromarray(a, 'RGBA').save(f, 'WEBP', lossless=True, quality=100, method=4); stats['tiles'] += 1; stats['bytes'] += f.stat().st_size

    def rec(t, x, y):
        if t == tmax:
            if (x, y) not in occ:
                return None
            u = (np.arange(TILE) + 0.5) / TILE * s; XX, YY = np.meshgrid(-Hh + x * s + u, -Hh + y * s + u)
            qq, rr = H.hex_round(np.stack([XX, YY], -1)); idx, hit = lk.get(qq.ravel(), rr.ravel())
            if not hit.any():
                return None
            a = np.zeros((TILE * TILE, 4), np.uint8); a[hit, :3] = meta[idx[hit]]; a[hit, 3] = 255; a = a.reshape(TILE, TILE, 4)
            save(t, x, y, a); return a
        kids = [[rec(t + 1, 2 * x + i, 2 * y + j) for i in (0, 1)] for j in (0, 1)]
        if all(k is None for row in kids for k in row):
            return None
        a = np.zeros((TILE, TILE, 4), np.uint8); h = TILE // 2
        for j in (0, 1):
            for i in (0, 1):
                k = kids[j][i]
                if k is None:
                    continue
                q4 = k.reshape(h, 2, h, 2, 4).transpose(0, 2, 1, 3, 4).reshape(h, h, 4, 4).astype(np.float64)
                land = q4[..., 3] > 0; nl = land.sum(-1); al = q4[..., 3].mean(-1)
                gm = np.where(nl > 0, (q4[..., 1] * land).sum(-1) / np.maximum(nl, 1), 0); bm = np.where(nl > 0, (q4[..., 2] * land).sum(-1) / np.maximum(nl, 1), 0)
                best = np.argmax(np.where(land, q4[..., 1], -1), -1); rid = np.take_along_axis(q4[..., 0], best[..., None], -1)[..., 0]
                blk = np.stack([np.where(nl > 0, rid, 0), gm, bm, al], -1)
                a[j * h:(j + 1) * h, i * h:(i + 1) * h] = np.clip(np.round(blk), 0, 255).astype(np.uint8)
        save(t, x, y, a); return a
    rec(0, 0, 0)
    return stats


META3 = dict(count_steps=16, arrival_steps=8, land_steps=4, half_res=True)


def far_meta3(out, tmax):
    """far-meta3/{t}/{x}_{y}.webp: the far-meta tiles at half resolution (512 px for the same area), count quantised to
    16 log steps, arrival share to 8 steps, land share to 4 steps, collection id exact (the land pixel with the highest
    count of each 2x2 wins), lossless WebP. Made from the exact far-meta tiles."""
    from PIL import Image
    from measure_meta import half, q_count
    jobs = []
    for t in range(tmax + 1):
        d = out / 'far-meta3' / str(t); d.mkdir(parents=True, exist_ok=True)
        jobs += [(str(f), str(d / f.name)) for f in sorted((out / 'far-meta' / str(t)).glob('*.webp'))]
    from multiprocessing import get_context
    with get_context('fork').Pool(int(os.environ.get('BAKE_WORKERS', '12'))) as pool:
        sizes = pool.map(_meta3_tile, jobs, chunksize=4)
    return dict(tiles=len(jobs), bytes=int(sum(sizes)))


def _meta3_tile(job):
    from PIL import Image
    from measure_meta import half, q_count
    src, dst = job; a = half(np.asarray(Image.open(src).convert('RGBA')))
    a[..., 1] = q_count(a[..., 1].astype(np.float64), META3['count_steps']); a[..., 2] = q_count(a[..., 2].astype(np.float64), META3['arrival_steps'])
    a[..., 3] = q_count(a[..., 3].astype(np.float64), META3['land_steps']); a[a[..., 3] == 0] = 0
    Image.fromarray(a, 'RGBA').save(dst, 'WEBP', lossless=True, quality=100, method=6); return Path(dst).stat().st_size


def gz_members(parts):
    """Concatenate one gzip member per part; returns bytes and [offset, length] per part (empty part -> length 0)."""
    out = []; offs = []; o = 0
    for p in parts:
        if not p:
            offs.append([o, 0]); continue
        z = gzip.compress(p, 6); out.append(z); offs.append([o, len(z)]); o += len(z)
    return b''.join(out), offs


def find_places(clusters, keys, top=30):
    """Per collection key: up to 30 [cluster id, share of the collection's pictures in it, x, y (its label point)]."""
    tot = {k: 0 for k in keys}
    for cr in clusters:
        for k, v in cr.get('collection_mix', {}).items():
            tot[k] = tot.get(k, 0) + v
    out = {}
    for k in keys:
        rows = [(cr['id'], cr['collection_mix'].get(k, 0) / max(tot[k], 1), cr['label']) for cr in clusters if cr.get('collection_mix', {}).get(k)]
        rows.sort(key=lambda r: -r[1])
        out[k] = [[int(i), round(float(sh), 5), round(float(p[0]), 2), round(float(p[1]), 2)] for i, sh, p in rows[:top]]
    return out


# ------------------------------------------------------------------ labels
def measure(text_lines, kind):
    from PIL import ImageFont
    f = FONTS[kind]; font = ImageFont.truetype(f['file'], f['px'])
    w = 0.0
    for line in text_lines:
        t = line.upper() if f['upper'] else line
        lw = font.getlength(t) + f['tracking'] * f['px'] * max(len(t) - 1, 0)
        w = max(w, lw)
    return w + 2 * f['pad'], f['line'] * len(text_lines) + 2 * f['pad'] * 0.5


def variants(name):
    v = [[name]]
    words = name.split()
    if len(name) > WRAP_AT and len(words) > 1:
        best = min(range(1, len(words)), key=lambda i: abs(len(' '.join(words[:i])) - len(' '.join(words[i:]))))
        v.append([' '.join(words[:best]), ' '.join(words[best:])])
    return v


def fit_zoom(anchor, box, own, lookup, zlo=-8.0, zhi=8.0):
    """Lowest zoom at which the label box centred on `anchor` covers only its own territory's hexagons."""
    w, h = box
    def ok(z):
        # conservative: every hexagon whose centre lies within the box grown by a hexagon's half extents
        # (sqrt(3)/2 across, 1 down) must be the territory's own, so no corner of water or of another territory pokes in
        bw, bh = w / 2 ** z, h / 2 ** z
        x0, x1 = anchor[0] - bw / 2 - S3 / 2, anchor[0] + bw / 2 + S3 / 2; y0, y1 = anchor[1] - bh / 2 - 1.0, anchor[1] + bh / 2 + 1.0
        r0, r1 = int(math.floor(y0 / 1.5)) - 1, int(math.ceil(y1 / 1.5)) + 1
        if (r1 - r0) * (x1 - x0) > 200000:
            return False
        rr = np.arange(r0, r1 + 1); qs = []; rs = []
        for r in rr:
            qa, qb = int(math.floor(x0 / S3 - r / 2)) - 1, int(math.ceil(x1 / S3 - r / 2)) + 1
            qq = np.arange(qa, qb + 1); qs.append(qq); rs.append(np.full(len(qq), r))
        qq = np.concatenate(qs); rr2 = np.concatenate(rs); cxy = H.hex_center(qq, rr2)
        inside = (cxy[:, 0] > x0) & (cxy[:, 0] < x1) & (cxy[:, 1] > y0) & (cxy[:, 1] < y1)
        v, hit = lookup.get(qq[inside], rr2[inside])
        return bool(hit.all() and (v == own).all())
    if not ok(zhi):
        return None
    for _ in range(22):
        m = (zlo + zhi) / 2
        if ok(m):
            zhi = m
        else:
            zlo = m
    return zhi


def place_labels(c, clusters, families, screens):
    """Families first (by size), then clusters (by size); each label's zoom range is cut so that no two labels shown at
    the same zoom overlap (boxes plus MARGIN, in CSS px). One table per screen width."""
    cl_of = c['cluster'].astype(np.int64); lk = Lookup(c['q'], c['r'], cl_of)
    xy = H.hex_center(c['q'], c['r'])
    ncl = len(clusters); bbox = np.zeros((ncl, 4)); bbox[:, :2] = np.inf; bbox[:, 2:] = -np.inf
    np.minimum.at(bbox[:, 0], cl_of, xy[:, 0] - 1); np.minimum.at(bbox[:, 1], cl_of, xy[:, 1] - 1)
    np.maximum.at(bbox[:, 2], cl_of, xy[:, 0] + 1); np.maximum.at(bbox[:, 3], cl_of, xy[:, 1] + 1)
    labs = []
    for f in families:
        fw = max(f['bbox'][2] - f['bbox'][0], 1.0)
        v = variants(f['name']); boxes = [measure(t, 'family') for t in v]; i = int(np.argmin([b[0] for b in boxes])) if len(f['name']) > 28 else 0
        labs.append(dict(kind='family', id=f['id'], text=v[i], anchor=f['label'], box=[round(boxes[i][0], 1), round(boxes[i][1], 1)],
                         size=f['n'], width=fw, fit=-99.0))
    t = time.monotonic()
    for k, cr in enumerate(clusters):
        best = None
        for v in variants(cr['name']):
            b = measure(v, 'cluster'); b = (math.ceil(b[0] * 10) / 10, math.ceil(b[1] * 10) / 10)     # stored box, rounded up, is what is tested
            z = fit_zoom(cr['label'], b, k, lk)
            if z is not None and (best is None or z < best[0] - 1e-9):
                best = (z, v, b)
        w = float(bbox[k, 2] - bbox[k, 0])
        if best is None:
            labs.append(dict(kind='cluster', id=k, text=[cr['name']], anchor=cr['label'], box=list(measure([cr['name']], 'cluster')), size=cr['n'], width=w, fit=None))
        else:
            labs.append(dict(kind='cluster', id=k, text=best[1], anchor=cr['label'], box=[best[2][0], best[2][1]], size=cr['n'], width=w, fit=best[0]))
    log(f'labels: fits in {time.monotonic() - t:.0f}s')
    for sname, sw in screens.items():
        A = np.zeros((len(labs), 6)); na = 0       # accepted: x, y, w, h, zmin, zmax
        order = sorted(range(len(labs)), key=lambda i: (0 if labs[i]['kind'] == 'family' else 1, -labs[i]['size']))
        for i in order:
            L = labs[i]
            if L['fit'] is None:
                L.setdefault('z', {})[sname] = None; continue
            zmax = math.log2(sw / max(L['width'], 1e-6))          # leaves once its land is as wide as the screen
            zmin = L['fit'] if L['kind'] == 'cluster' else -99.0
            ax, ay = L['anchor']; w, h = L['box']; a = A[:na]
            if na:
                dx = np.abs(a[:, 0] - ax); dy = np.abs(a[:, 1] - ay)
                sx = (w + a[:, 2]) / 2 + MARGIN; sy = (h + a[:, 3]) / 2 + MARGIN
                with np.errstate(divide='ignore'):
                    zs = np.log2(np.minimum(np.where(dx > 0, sx / np.maximum(dx, 1e-12), 1e18), np.where(dy > 0, sy / np.maximum(dy, 1e-12), 1e18)))
                for _ in range(200):
                    live = (a[:, 5] > zmin) & (a[:, 4] < zmax) & (zs > zmin)
                    if not live.any():
                        break
                    zmin = float(np.minimum(zs[live], a[live, 5]).max())     # free once the other label has gone or no longer overlaps
                    if zmin >= zmax:
                        break
            if zmin < zmax:
                A[na] = (ax, ay, w, h, zmin, zmax); na += 1; L.setdefault('z', {})[sname] = [math.ceil(zmin * 1e4) / 1e4, math.floor(zmax * 1e4) / 1e4]   # rounded inwards
            else:
                L.setdefault('z', {})[sname] = None
    for L in labs:
        L.pop('fit'); L['width'] = round(L['width'], 2)
    return labs, bbox


# ------------------------------------------------------------------ main
def bake(bdir: Path, workers=8):
    t0 = time.monotonic(); man = json.loads((bdir / 'manifest.json').read_text())
    assert man['format'] == 'hexmap-1'
    c = np.fromfile(bdir / 'cells.bin', REC); clusters = json.loads((bdir / 'clusters.json').read_text()); families = json.loads((bdir / 'families.json').read_text())
    out = bdir / 'baked'; out.mkdir(exist_ok=True); timing = {}
    ids = np.array([cl['id'] for cl in clusters]); fids = np.array([f['id'] for f in families])
    if not (np.array_equal(ids, np.arange(len(ids))) and int(c['cluster'].max()) < len(ids)):
        raise SystemExit(f'bake.py: {bdir.name}: clusters.json ids must be 0..n-1 in order (cells.bin indexes them); found '
                         f'{len(ids)} records, ids {ids.min()}..{ids.max()}, cells reference up to {int(c["cluster"].max())}')
    if not np.array_equal(np.sort(fids), np.arange(len(fids))):
        raise SystemExit(f'bake.py: {bdir.name}: families.json ids must be 0..n-1; found {sorted(fids)[:5]}...')
    families = sorted(families, key=lambda f: f['id'])
    newc = np.array([cl['state'] == 'new' for cl in clusters]); fam_of = np.array([cl['family'] for cl in clusters], np.int64)
    q = c['q'].astype(np.int64); r = c['r'].astype(np.int64)
    # blocks
    bq, br = blk_index(q, r); bk = (br + 32768) * 65536 + (bq + 32768)
    ub, inv = np.unique(bk, return_inverse=True); order = np.argsort(inv, kind='stable')
    cblk = c[order]; wgz(out / 'cells.blk.bin', cblk.tobytes()); wgz(out / 'cells.blk.idx', order.astype('<u4').tobytes())
    counts = np.bincount(inv, minlength=len(ub)); starts = np.r_[0, np.cumsum(counts)]
    assert counts.max() <= 20000
    blq = (ub % 65536) - 32768; blr = (ub // 65536) - 32768
    # borders
    t = time.monotonic(); res, far_b = borders(c, fam_of, inv, len(ub)); timing['borders_s'] = round(time.monotonic() - t, 1)
    files = {}
    for kind in ('cluster', 'family'):
        parts = res[kind][0]; offs = np.r_[0, np.cumsum([len(p) for p in parts])]; wgz(out / f'borders.{kind}.bin', b''.join(parts)); files[kind] = offs
    wgz(out / 'borders.far.bin', far_b)
    # locate: per block a (BLOCK/LOC)^2 grid of LOC x LOC hexagon squares in (q, r), cluster with most cells, 0xFFFF none
    G = BLOCK // LOC; loc = np.full((len(ub), G, G), 0xFFFF, np.uint16)
    gq = np.floor_divide(q - blq[inv] * BLOCK, LOC); gr = np.floor_divide(r - blr[inv] * BLOCK, LOC)
    key = (inv.astype(np.int64) * G * G + gr * G + gq) * 65536 + c['cluster'].astype(np.int64)
    u, cnt = np.unique(key, return_counts=True); sq, cid = u // 65536, u % 65536
    o = np.lexsort((-cnt, sq)); first = np.r_[True, sq[o][1:] != sq[o][:-1]]; win = o[first]
    loc.reshape(-1)[sq[win]] = cid[win]; wgz(out / 'locate.bin', loc.astype('<u2').tobytes())
    # far pyramid
    t = time.monotonic(); Hh = frame_H(c); tmax = max(0, int(math.ceil(math.log2(3.0 / S3 * 2 * Hh / TILE))))
    fs = far_pyramid(out, c, newc, Hh, tmax); timing['far_s'] = round(time.monotonic() - t, 1)
    cnt_all = c['count'].astype(np.float64); c995 = float(np.percentile(cnt_all, 99.5))
    t = time.monotonic(); fm = far_meta_pyramid(out, c, Hh, tmax, c995); timing['far_meta_s'] = round(time.monotonic() - t, 1)
    t = time.monotonic(); fm3 = far_meta3(out, tmax); timing['far_meta3_s'] = round(time.monotonic() - t, 1)
    # per-block gzip members (one small compressed fetch per block)
    gz = {}
    gz['cells'] = gz_members([cblk[starts[i]:starts[i + 1]].tobytes() for i in range(len(ub))])
    gz['idx'] = gz_members([order[starts[i]:starts[i + 1]].astype('<u4').tobytes() for i in range(len(ub))])
    gz['borders_cluster'] = gz_members(res['cluster'][0]); gz['borders_family'] = gz_members(res['family'][0])
    for k, fn in (('cells', 'cells.blk.gzm'), ('idx', 'idx.blk.gzm'), ('borders_cluster', 'borders.cluster.gzm'), ('borders_family', 'borders.family.gzm')):
        (out / fn).write_bytes(gz[k][0])
    # slim startup table + full cluster records on demand
    st_code = {'base': 0, 'joined': 1, 'new': 2}; keys = [cc['key'] for cc in man['collections']]
    recs, roffs = gz_members([json.dumps(cr, separators=(',', ':')).encode() for cr in clusters]); (out / 'clusters.rec.gzm').write_bytes(recs)
    startup = dict(version=VERSION, n_clusters=len(clusters), columns=['family', 'n', 'n_cells', 'state', 'collection', 'weak_name'],
                   family=[int(cr['family']) for cr in clusters], n=[int(cr['n']) for cr in clusters], n_cells=[int(cr['n_cells']) for cr in clusters],
                   state=[st_code[cr['state']] for cr in clusters],
                   collection=[keys.index(max(cr['collection_mix'], key=cr['collection_mix'].get)) if cr.get('collection_mix') else 0 for cr in clusters],
                   weak_name=[1 if float(cr.get('name_overlap', 1.0)) < 0.5 else 0 for cr in clusters],
                   find=find_places(clusters, keys),
                   state_codes=st_code, record='clusters.rec.gzm', record_offsets=roffs,
                   families=[dict(id=f['id'], name=f['name'], n=f['n'], n_clusters=f['n_clusters']) for f in families])
    wgz(out / 'startup.json', json.dumps(startup, separators=(',', ':')).encode())
    # labels + fits
    t = time.monotonic(); labs, cbox = place_labels(c, clusters, families, SCREENS); timing['labels_s'] = round(time.monotonic() - t, 1)
    xy = H.hex_center(q, r); cl = c['cluster'].astype(np.int64); n = np.bincount(cl, minlength=len(clusters))
    cen = np.stack([np.bincount(cl, weights=xy[:, j], minlength=len(clusters)) for j in range(2)], 1) / np.maximum(n, 1)[:, None]
    fits = dict(clusters=[dict(id=k, bbox=[round(float(v), 2) for v in cbox[k]], centre=[round(float(cen[k, 0]), 2), round(float(cen[k, 1]), 2)]) for k in range(len(clusters))],
                families=[])
    for f in families:
        mem = np.array(f['clusters'], np.int64); bb = cbox[mem]; w = n[mem].astype(np.float64)
        fits['families'].append(dict(id=f['id'], bbox=[round(float(bb[:, 0].min()), 2), round(float(bb[:, 1].min()), 2), round(float(bb[:, 2].max()), 2), round(float(bb[:, 3].max()), 2)],
                                     centre=[round(float((cen[mem, 0] * w).sum() / w.sum()), 2), round(float((cen[mem, 1] * w).sum() / w.sum()), 2)]))
    wgz(out / 'labels.json', json.dumps(dict(version=VERSION, zoom='CSS px per map unit = 2^z', fonts=FONTS, margin_px=MARGIN, screens=SCREENS,
                                             labels=labs), separators=(',', ':')).encode())
    wgz(out / 'fits.json', json.dumps(fits, separators=(',', ':')).encode())
    blocks = []
    for i in range(len(ub)):
        sl = slice(starts[i], starts[i + 1]); bc = cblk[sl]; bxy = H.hex_center(bc['q'], bc['r'])
        blocks.append(dict(id=i, bq=int(blq[i]), br=int(blr[i]), bounds=[round(float(bxy[:, 0].min() - 1), 2), round(float(bxy[:, 1].min() - 1), 2),
                                                                           round(float(bxy[:, 0].max() + 1), 2), round(float(bxy[:, 1].max() + 1), 2)],
                           n_cells=int(counts[i]), clusters=sorted(set(int(x) for x in bc['cluster'])),
                           cells=[int(starts[i]) * 20, int(counts[i]) * 20], idx=[int(starts[i]) * 4, int(counts[i]) * 4],
                           borders_cluster=[int(files['cluster'][i]), int(files['cluster'][i + 1] - files['cluster'][i])],
                           borders_family=[int(files['family'][i]), int(files['family'][i + 1] - files['family'][i])],
                           locate=[i * G * G * 2, G * G * 2],
                           gz=dict(cells=gz['cells'][1][i], idx=gz['idx'][1][i], borders_cluster=gz['borders_cluster'][1][i], borders_family=gz['borders_family'][1][i])))
    wgz(out / 'blocks.json', json.dumps(dict(block=BLOCK, locate_cell=LOC, gz_files=dict(cells='cells.blk.gzm', idx='idx.blk.gzm', borders_cluster='borders.cluster.gzm',
                                                                                      borders_family='borders.family.gzm'), blocks=blocks), separators=(',', ':')).encode())
    files_list = sorted(str(p.relative_to(bdir)) for p in out.iterdir() if p.is_file())
    size = sum(p.stat().st_size for p in out.rglob('*') if p.is_file())
    man['baked'] = dict(version=VERSION, block=BLOCK, locate_cell=LOC, far=dict(frame_half=Hh, levels=tmax + 1, tile_px=TILE,
                                                                                z_of_level=[round(math.log2(TILE * 2 ** t / (2 * Hh)), 4) for t in range(tmax + 1)],
                                                                                tiles=fs['tiles'],
                                                                                meta=dict(file='far-meta/{t}/{x}_{y}.webp', lossless=True, tiles=fm['tiles'],
                                                                                          R='dominant collection id (index into manifest.collections)',
                                                                                          G='round(255 * log1p(count) / log1p(count_p995)), clipped', B='arrival share 0-255',
                                                                                          A='255 on land; coarser levels 255 * land share', count_p995=c995,
                                                                                          count_max=int(cnt_all.max()), count_median=float(np.median(cnt_all)))),
                        meta3=dict(file='far-meta3/{t}/{x}_{y}.webp', tile_px=512, lossless=True, **META3, tiles=fm3['tiles'], bytes=fm3['bytes'],
                                   R='dominant collection id, exact (per 2x2 the land pixel with the highest count)',
                                   G='count: far-meta G (255 * log1p(count) / log1p(count_p995)) quantised to 16 steps, value = round(round(15 * G / 255) * 255 / 15)',
                                   B='arrival share: 8 steps, value = round(k * 255 / 7)', A='land share: 4 steps (0, 85, 170, 255)'),
                        startup='baked/startup.json',
                        screens=SCREENS, files=files_list + ['far/{t}/{x}_{y}.webp', 'far-add/{t}/{x}_{y}.webp'], bytes=int(size), timing=dict(**timing, total_s=round(time.monotonic() - t0, 1)),
                        borders=dict(cluster_edges=res['cluster'][2], cluster_loops=res['cluster'][3], family_edges=res['family'][2], family_loops=res['family'][3]))
    (bdir / 'manifest.json').write_text(json.dumps(man, indent=1))
    if (bdir / 'manifest.json.gz').exists():
        (bdir / 'manifest.json.gz').write_bytes(gzip.compress((bdir / 'manifest.json').read_bytes(), 9))
    log(f"baked {bdir.name}: {size / 2**20:.1f} MiB, {man['baked']['timing']}")
    return man['baked']


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('bundle'); ap.add_argument('--workers', type=int, default=8); a = ap.parse_args()
    p = Path(a.bundle); p = p if p.is_dir() else OUT / a.bundle
    bake(p, a.workers)
