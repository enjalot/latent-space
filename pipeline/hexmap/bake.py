"""Precomputed geometry and layout for any hexmap bundle: adds <bundle>/baked/ and manifest.baked, changes nothing else.

  python -m hexmap bake --config map.toml        (or: python -m hexmap.bake <bundle dir> [--workers 8])

Reads only the bundle's own manifest.json, cells.bin, clusters.json, families.json. Memory is O(cells) arrays plus one
1024 px tile per pyramid depth. Format: docs/hexmap-format.md ("Baked files").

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

from . import hexlib as H
from .hexlib import log

FONT_DIR = Path(os.environ.get('HEXMAP_FONTS') or Path(__file__).resolve().parent / 'fonts')   # DejaVu, bundled (LICENSE-DejaVu.txt)

REC = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep_ref', '<u4'), ('cr', 'u1'), ('cg', 'u1'), ('cb', 'u1'),
                ('flags', 'u1'), ('arrival', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])
BLOCK = 128; LOC = 8; TILE = 1024; VERSION = 'baked-5'
S3 = math.sqrt(3.0)
# neighbour j of hexlib.NB lies at angle ANG[j]; its shared edge runs from vertex ANG-30 to ANG+30 (counter-clockwise)
NB_ANGLE = np.array([0, 180, 60, 240, 300, 120])
VOFF = np.array([(1, 1), (0, 2), (-1, 1), (-1, -1), (0, -2), (1, -1)], np.int64)     # vertices at 30, 90, ..., 330 degrees
EDGE_V = np.array([(((a - 30) % 360 - 30) // 60, ((a + 30) % 360 - 30) // 60) for a in NB_ANGLE], np.int64)
FONTS = dict(cluster=dict(file='DejaVuSans-Bold.ttf', px=13, line=16, pad=5, tracking=0.0, upper=False,
                          css='600 13px system-ui, sans-serif; line-height 16px'),
             family=dict(file='DejaVuSerif.ttf', px=15, line=19, pad=8, tracking=0.2, upper=True,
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


# far-meta3 quantisation (studies/map2d/hex-meta-options.json measured the options)
def q_count(G, steps):
    return (np.round(G / 255 * (steps - 1)) * (255 / (steps - 1))).round().astype(np.uint8)


def half(a):
    """2x2 -> 1: A = land share, G and B = mean over land, R = collection of the land pixel with the highest G."""
    h = a.shape[0] // 2; q4 = a.reshape(h, 2, h, 2, 4).transpose(0, 2, 1, 3, 4).reshape(h, h, 4, 4).astype(np.float64)
    land = q4[..., 3] > 0; nl = land.sum(-1)
    g = np.where(nl > 0, (q4[..., 1] * land).sum(-1) / np.maximum(nl, 1), 0); b = np.where(nl > 0, (q4[..., 2] * land).sum(-1) / np.maximum(nl, 1), 0)
    best = np.argmax(np.where(land, q4[..., 1], -1), -1); rid = np.take_along_axis(q4[..., 0], best[..., None], -1)[..., 0]
    return np.clip(np.round(np.stack([np.where(nl > 0, rid, 0), g, b, q4[..., 3].mean(-1)], -1)), 0, 255).astype(np.uint8)




META3 = dict(count_steps=16, arrival_steps=8, land_steps=4, half_res=True)


def far_meta3(out, tmax):
    """far-meta3/{t}/{x}_{y}.webp: the far-meta tiles at half resolution (512 px for the same area), count quantised to
    16 log steps, arrival share to 8 steps, land share to 4 steps, collection id exact (the land pixel with the highest
    count of each 2x2 wins), lossless WebP. Made from the exact far-meta tiles."""
    from PIL import Image
    jobs = []
    for t in range(tmax + 1):
        d = out / 'far-meta3' / str(t); d.mkdir(parents=True, exist_ok=True)
        jobs += [(str(f), str(d / f.name)) for f in sorted((out / 'far-meta' / str(t)).glob('*.webp'))]
    from multiprocessing import get_context
    with get_context('fork').Pool(_WORKERS[0]) as pool:
        sizes = pool.map(_meta3_tile, jobs, chunksize=4)
    return dict(tiles=len(jobs), bytes=int(sum(sizes)))


def _meta3_tile(job):
    from PIL import Image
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
    f = FONTS[kind]; font = ImageFont.truetype(str(FONT_DIR / f['file']), f['px'])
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
# ------------------------------------------------------------------ baked-4 label rules
Z_THUMB = math.log2(14 / S3)          # the viewer shows thumbnails once a hexagon is about 14 CSS px wide
SCREEN_H = dict(desktop=900, phone=800)


def variants3(name):
    """1, 2 and 3 line versions of a name (breaks at spaces, lines as even as possible)."""
    words = name.split(); out = [[name]]
    if len(words) >= 2 and len(name) > 12:
        i = min(range(1, len(words)), key=lambda i: max(len(' '.join(words[:i])), len(' '.join(words[i:]))))
        out.append([' '.join(words[:i]), ' '.join(words[i:])])
    if len(words) >= 3 and len(name) > 22:
        best = None
        for i in range(1, len(words) - 1):
            for j in range(i + 1, len(words)):
                ls = [' '.join(words[:i]), ' '.join(words[i:j]), ' '.join(words[j:])]; m = max(map(len, ls))
                if best is None or m < best[0]:
                    best = (m, ls)
        out.append(best[1])
    return out


def cell_depth(q, r, cl):
    nbr = H.neighbour_index(q, r); same = np.where(nbr >= 0, cl[np.maximum(nbr, 0)] == cl[:, None], False)
    depth = np.zeros(len(cl), np.int64); cur = np.ones(len(cl), bool); d = 0
    while cur.any():
        d += 1; depth[cur] = d; alive = np.where(nbr >= 0, cur[np.maximum(nbr, 0)], False); cur = cur & (same & alive).all(1)
    return depth


def alt_anchors(xy, depth, idx, k=4):
    """Up to k points well inside one territory (cells at least 60% as deep as its deepest), spread by farthest-point sampling."""
    d = depth[idx]; dm = d.max(); cand = idx[d >= max(1, int(math.ceil(0.6 * dm)))]
    if len(cand) == 0:
        cand = idx[d == dm]
    P = xy[cand]; first = int(np.argmax(depth[cand])); pick = [first]; dist = np.hypot(*(P - P[first]).T)
    while len(pick) < k:
        j = int(np.argmax(dist))
        if dist[j] < 3 * S3 * max(dm, 2):          # nothing far enough away to be worth another anchor
            break
        pick.append(j); dist = np.minimum(dist, np.hypot(*(P - P[j]).T))
    return P[pick]


def place_labels4(c, clusters, families, screens):
    """baked-4 rules. Clusters: shown from the zoom at which the box fits inside the territory (best of 1, 2, 3 lines)
    to Z_THUMB, no thinning (each box is inside its own land, so cluster names cannot overlap); none if it only fits at
    or after Z_THUMB. Families: none in the whole-map view; start (per screen) at the first zoom where, in a view centred
    on the map, at least a third of the families whose anchors are on screen can be shown without overlap (greedy by
    size); end when a third of the family's clusters show their names, when the family is as wide as the screen, or at
    the first zoom where a shown cluster name would overlap it, whichever is first."""
    q = c['q'].astype(np.int64); r = c['r'].astype(np.int64); cl = c['cluster'].astype(np.int64); lk = Lookup(q, r, cl)
    xy = H.hex_center(q, r); K = len(clusters)
    bbox = np.zeros((K, 4)); bbox[:, :2] = np.inf; bbox[:, 2:] = -np.inf
    np.minimum.at(bbox[:, 0], cl, xy[:, 0] - 1); np.minimum.at(bbox[:, 1], cl, xy[:, 1] - 1); np.maximum.at(bbox[:, 2], cl, xy[:, 0] + 1); np.maximum.at(bbox[:, 3], cl, xy[:, 1] + 1)
    depth = cell_depth(q, r, cl); o = np.argsort(cl, kind='stable'); st = np.r_[0, np.cumsum(np.bincount(cl, minlength=K))]
    labs = []; t = time.monotonic()
    for k, cr in enumerate(clusters):
        idx = o[st[k]:st[k + 1]]; anchors = alt_anchors(xy, depth, idx) if len(idx) else np.array([cr['label']])
        best = None
        for v in variants3(cr['name']):
            b = measure(v, 'cluster'); b = (math.ceil(b[0] * 10) / 10, math.ceil(b[1] * 10) / 10)
            z = fit_zoom([float(anchors[0, 0]), float(anchors[0, 1])], b, k, lk)
            if z is not None and (best is None or z < best[0] - 1e-9):
                best = (z, v, b)
        if best is None or best[0] >= Z_THUMB:
            v = variants3(cr['name'])[0]; b = measure(v, 'cluster')
            labs.append(dict(kind='cluster', id=k, text=v, anchor=[round(float(anchors[0, 0]), 3), round(float(anchors[0, 1]), 3)], box=[math.ceil(b[0] * 10) / 10, math.ceil(b[1] * 10) / 10],
                             size=cr['n'], width=round(float(bbox[k, 2] - bbox[k, 0]), 2), z={s: None for s in screens}, anchors=[]))
            continue
        z0, v, b = best; alts = []
        for a in anchors:
            za = fit_zoom([float(a[0]), float(a[1])], b, k, lk)
            if za is not None and za < Z_THUMB:
                alts.append([round(float(a[0]), 3), round(float(a[1]), 3), math.ceil(za * 1e4) / 1e4])
        rng = [math.ceil(z0 * 1e4) / 1e4, math.floor(Z_THUMB * 1e4) / 1e4]
        labs.append(dict(kind='cluster', id=k, text=v, anchor=[round(float(anchors[0, 0]), 3), round(float(anchors[0, 1]), 3)], box=list(b), size=cr['n'],
                         width=round(float(bbox[k, 2] - bbox[k, 0]), 2), z={s: rng for s in screens}, anchors=alts))
    log(f'labels4: clusters in {time.monotonic() - t:.0f}s')
    # families
    cz = np.array([L['z']['desktop'][0] if L['z']['desktop'] else np.inf for L in labs])
    C = np.array([[L['anchor'][0], L['anchor'][1], L['box'][0], L['box'][1], cz[i]] for i, L in enumerate(labs)])
    mx0, my0, mx1, my1 = xy[:, 0].min() - 1, xy[:, 1].min() - 1, xy[:, 0].max() + 1, xy[:, 1].max() + 1; mcx, mcy = (mx0 + mx1) / 2, (my0 + my1) / 2
    fl = []
    for f in families:
        mem = np.array(f['clusters'], np.int64); fz = np.sort(cz[mem]); third = fz[min(len(fz) - 1, max(0, int(math.ceil(len(fz) / 3)) - 1))]
        v = variants3(f['name'])[:2]; boxes = [measure(tv, 'family') for tv in v]; i = 0 if boxes[0][0] < 260 or len(v) == 1 else 1
        fb = [math.ceil(boxes[i][0] * 10) / 10, math.ceil(boxes[i][1] * 10) / 10]
        fw = max(f['bbox'][2] - f['bbox'][0], 1.0)
        fl.append(dict(kind='family', id=f['id'], text=v[i], anchor=f['label'], box=fb, size=f['n'], width=round(fw, 2), takeover=float(third), z={}))
    order = sorted(range(len(fl)), key=lambda i: -fl[i]['size'])
    for sname, sw in screens.items():
        sh = SCREEN_H[sname]; zw = math.log2(min(sw / (mx1 - mx0), sh / (my1 - my0)))
        def accepted_share(z):
            hw, hh = sw / 2 / 2 ** z, sh / 2 / 2 ** z; on = [i for i in order if abs(fl[i]['anchor'][0] - mcx) < hw and abs(fl[i]['anchor'][1] - mcy) < hh]
            acc = []
            for i in on:
                ax, ay = fl[i]['anchor']; w, h = fl[i]['box']
                if all(abs(ax - bx) * 2 ** z >= (w + bw) / 2 + MARGIN or abs(ay - by) * 2 ** z >= (h + bh) / 2 + MARGIN for bx, by, bw, bh in acc):
                    acc.append((ax, ay, w, h))
            return len(acc) / max(len(on), 1), len(on)
        zs = zw + 0.3
        while zs < Z_THUMB:
            share, n_on = accepted_share(zs)
            if share >= 1 / 3 and n_on > 0:
                break
            zs += 0.05
        A = []
        for i in order:
            L = fl[i]; ax, ay = L['anchor']; w, h = L['box']
            zmin = zs; zmax = min(L['takeover'], math.log2(sw / L['width']), Z_THUMB)
            # cluster names that would overlap: cut the family's end at the first such zoom
            dx = np.abs(C[:, 0] - ax); dy = np.abs(C[:, 1] - ay); sx = (w + C[:, 2]) / 2 + MARGIN; sy = (h + C[:, 3]) / 2 + MARGIN
            with np.errstate(divide='ignore'):
                zsep = np.log2(np.minimum(np.where(dx > 0, sx / np.maximum(dx, 1e-12), 1e18), np.where(dy > 0, sy / np.maximum(dy, 1e-12), 1e18)))
            clash = (C[:, 4] < zsep) & (C[:, 4] < zmax)
            if clash.any():
                zmax = min(zmax, max(zmin, float(C[clash, 4].min())))
            for (bx, by, bw, bh, a0, a1) in A:           # families among themselves, larger first
                if a1 <= zmin or a0 >= zmax:
                    continue
                ddx, ddy = abs(ax - bx), abs(ay - by); zsp = math.log2(min(((w + bw) / 2 + MARGIN) / ddx if ddx > 0 else 1e18, ((h + bh) / 2 + MARGIN) / ddy if ddy > 0 else 1e18))
                if zsp > zmin:
                    zmin = min(zsp, a1) if a1 > zmin else zmin
            # a second pass in case zmin moved past another accepted label's start
            ok = True
            for (bx, by, bw, bh, a0, a1) in A:
                if a1 <= zmin or a0 >= zmax:
                    continue
                ddx, ddy = abs(ax - bx), abs(ay - by); zsp = math.log2(min(((w + bw) / 2 + MARGIN) / ddx if ddx > 0 else 1e18, ((h + bh) / 2 + MARGIN) / ddy if ddy > 0 else 1e18))
                if zsp > zmin:
                    ok = False
            if ok and zmin < zmax:
                A.append((ax, ay, w, h, zmin, zmax)); L['z'][sname] = [math.ceil(zmin * 1e4) / 1e4, math.floor(zmax * 1e4) / 1e4]
            else:
                L['z'][sname] = None
        log(f'labels4 {sname}: families start at z {zs:.2f} (whole map {zw:.2f}), {sum(1 for L in fl if L["z"][sname])} of {len(fl)} shown')
    for L in fl:
        L.pop('takeover')
    nolab = [L for L in labs if L['z']['desktop'] is None]
    stats = dict(z_thumb=round(Z_THUMB, 4), clusters_without_label=len(nolab), share_of_pictures_without_label=round(sum(L['size'] for L in nolab) / max(sum(L['size'] for L in labs), 1), 4),
                 lines={n: sum(1 for L in labs if len(L['text']) == n and L['z']['desktop']) for n in (1, 2, 3)},
                 alt_anchors_median=float(np.median([len(L['anchors']) for L in labs if L['z']['desktop']] or [0])))
    return fl + labs, bbox, stats


def family_outlines(c, fam_of_cluster, n_fam, margin=6.0, max_v=300, max_parts=3):
    """Per family: a smooth hull around its territories. Cells are rasterised (resolution ~1/600 of the family's
    size), closed with the smallest radius R (doubling from 6 map units, at most 15% of the family's diagonal) that
    leaves at most `max_parts` pieces, opened back to `margin` outside the land, holes filled, Chaikin-smoothed,
    simplified to <= max_v vertices in all. Rings in map units, outer boundaries only."""
    import contourpy
    from scipy import ndimage as ndi
    xy = H.hex_center(c['q'], c['r']); fam = fam_of_cluster[c['cluster'].astype(np.int64)]; out = []

    def disk(rpx):
        rpx = max(1, int(round(rpx))); return np.hypot(*np.mgrid[-rpx:rpx + 1, -rpx:rpx + 1]) <= rpx
    for f in range(n_fam):
        P = xy[fam == f]
        if len(P) == 0:
            out.append(dict(id=f, rings=[], vertices=0)); continue
        diag = float(np.hypot(*(P.max(0) - P.min(0)))) + 2; res = max(1.0, diag / 600)
        R = 6.0; pad = int(math.ceil(0.15 * diag / res)) + 8
        x0, y0 = P.min(0) - pad * res
        ix = ((P[:, 0] - x0) / res).astype(int); iy = ((P[:, 1] - y0) / res).astype(int)
        G0 = np.zeros((iy.max() + pad + 2, ix.max() + pad + 2), bool); G0[iy, ix] = True
        G0 = ndi.binary_dilation(G0, disk(1.5 / res))          # hexagon extent
        while True:
            G = ndi.binary_dilation(G0, disk(R / res)); _, nl = ndi.label(G)
            if nl <= max_parts or R >= 0.15 * diag:
                break
            R *= 1.6
        G = ndi.binary_erosion(G, disk(max(R - margin, 0) / res)) if R > margin else G
        G = ndi.binary_fill_holes(G | ndi.binary_dilation(G0, disk(margin / res)))
        lab, nl = ndi.label(G); sz = np.bincount(lab.ravel()); sz[0] = 0
        rings = []
        for i in [i for i in range(1, nl + 1) if sz[i] >= 0.02 * sz.max()]:
            ls = contourpy.contour_generator(z=np.pad((lab == i).astype(np.float64), 1)).lines(0.5)
            if not ls:
                continue
            Rr = max(ls, key=len)[:-1]; Rr = np.c_[(Rr[:, 0] - 1) * res + x0, (Rr[:, 1] - 1) * res + y0]
            for _ in range(2):
                Q = np.roll(Rr, -1, 0); Rr = np.stack([0.75 * Rr + 0.25 * Q, 0.25 * Rr + 0.75 * Q], 1).reshape(-1, 2)
            rings.append((Rr, sz[i]))
        tot = sum(a for _, a in rings) or 1; final = []
        for Rr, a in rings:
            budget = max(8, int(max_v * a / tot)); eps = res * 0.5; Rs = rdp(np.vstack([Rr, Rr[:1]]), eps)
            while len(Rs) - 1 > budget:
                eps *= 1.4; Rs = rdp(np.vstack([Rr, Rr[:1]]), eps)
            final.append([[round(float(x), 2), round(float(y), 2)] for x, y in Rs[:-1]])
        out.append(dict(id=f, rings=final, vertices=sum(len(r) for r in final), closing_radius=round(R, 1)))
    return out


_WORKERS = [8]


def bake(bdir: Path, workers=8):
    _WORKERS[0] = int(workers)
    t0 = time.monotonic(); man = json.loads((bdir / 'manifest.json').read_text())
    assert man['format'] in ('hexmap-1', 'hexmap-2'), man['format']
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
                   weak_name=[1 if cr.get('name_weak', float(cr.get('name_overlap', 1.0)) < 0.5) else 0 for cr in clusters],
                   find=find_places(clusters, keys),
                   state_codes=st_code, record='clusters.rec.gzm', record_offsets=roffs,
                   families=[dict(id=f['id'], name=f['name'], n=f['n'], n_clusters=f['n_clusters']) for f in families])
    wgz(out / 'startup.json', json.dumps(startup, separators=(',', ':')).encode())
    # labels + fits
    t = time.monotonic(); labs, cbox, label_stats = place_labels4(c, clusters, families, SCREENS); timing['labels_s'] = round(time.monotonic() - t, 1)
    t = time.monotonic(); outl = family_outlines(c, fam_of, len(families)); timing['outlines_s'] = round(time.monotonic() - t, 1)
    wgz(out / 'family-outlines.json', json.dumps(dict(version=VERSION, margin_map_units=6.0, families=outl), separators=(',', ':')).encode())
    xy = H.hex_center(q, r); cl = c['cluster'].astype(np.int64); n = np.bincount(cl, minlength=len(clusters))
    cen = np.stack([np.bincount(cl, weights=xy[:, j], minlength=len(clusters)) for j in range(2)], 1) / np.maximum(n, 1)[:, None]
    fits = dict(clusters=[dict(id=k, bbox=[round(float(v), 2) for v in cbox[k]], centre=[round(float(cen[k, 0]), 2), round(float(cen[k, 1]), 2)]) for k in range(len(clusters))],
                families=[])
    for f in families:
        mem = np.array(f['clusters'], np.int64); bb = cbox[mem]; w = n[mem].astype(np.float64)
        fits['families'].append(dict(id=f['id'], bbox=[round(float(bb[:, 0].min()), 2), round(float(bb[:, 1].min()), 2), round(float(bb[:, 2].max()), 2), round(float(bb[:, 3].max()), 2)],
                                     centre=[round(float((cen[mem, 0] * w).sum() / w.sum()), 2), round(float((cen[mem, 1] * w).sum() / w.sum()), 2)]))
    wgz(out / 'labels.json', json.dumps(dict(version=VERSION, zoom='CSS px per map unit = 2^z', fonts=FONTS, margin_px=MARGIN, screens=SCREENS, z_thumb=Z_THUMB, stats=label_stats,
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
                        labels=label_stats, family_outlines='baked/family-outlines.json',
                        startup='baked/startup.json',
                        screens=SCREENS, files=files_list + ['far/{t}/{x}_{y}.webp', 'far-add/{t}/{x}_{y}.webp'], bytes=int(size), timing=dict(**timing, total_s=round(time.monotonic() - t0, 1)),
                        borders=dict(cluster_edges=res['cluster'][2], cluster_loops=res['cluster'][3], family_edges=res['family'][2], family_loops=res['family'][3]))
    (bdir / 'manifest.json').write_text(json.dumps(man, indent=1))
    if (bdir / 'manifest.json.gz').exists():
        (bdir / 'manifest.json.gz').write_bytes(gzip.compress((bdir / 'manifest.json').read_bytes(), 9))
    log(f"baked {bdir.name}: {size / 2**20:.1f} MiB, {man['baked']['timing']}")
    index_bundle(bdir)
    return json.loads((bdir / 'manifest.json').read_text())['baked']


# files the page fetches whole (preferring a .gz copy beside them): every one gets its .gz, whatever its size
WHOLE = ('manifest.json', 'clusters.json', 'families.json', 'cells.bin', 'lod1.bin', 'lod2.bin', 'lod3.bin', 'lod4.bin',
         'baked/startup.json', 'baked/fits.json', 'baked/labels.json', 'baked/blocks.json', 'baked/locate.bin', 'baked/borders.far.bin',
         'baked/family-outlines.json')
PYRAMIDS = ('far', 'far-add', 'far-meta', 'far-meta3')


def index_bundle(bdir: Path):
    """baked-5: `manifest.baked.present` says which optional files exist, so the page never asks for one that does not:
    `far`, `far-add`, `far-meta`, `far-meta3`: {level: [y * 2^level + x, ...] sorted} of the tiles written (only tiles
    with land exist); `gz`: the files (relative to the bundle) that have a `.gz` copy beside them. Writes missing or
    stale `.gz` copies of whole-fetched files first. Changes no other file."""
    bdir = Path(bdir); man = json.loads((bdir / 'manifest.json').read_text()); bk = man['baked']; out = bdir / 'baked'
    for rel in WHOLE:
        f = bdir / rel
        g = bdir / (rel + '.gz')
        if f.exists() and rel != 'manifest.json' and (not g.exists() or gzip.decompress(g.read_bytes()) != f.read_bytes()):   # missing or stale
            (bdir / (rel + '.gz')).write_bytes(gzip.compress(f.read_bytes(), 6))
    present = {}
    for py in PYRAMIDS:
        d = out / py
        if not d.is_dir():
            continue
        lv = {}
        for t in sorted(int(x.name) for x in d.iterdir() if x.is_dir()):
            ids = []
            for f in (d / str(t)).glob('*.webp'):
                x, y = map(int, f.stem.split('_')); ids.append(y * (1 << t) + x)
            lv[str(t)] = sorted(ids)
        present[py] = lv
    present['gz'] = sorted(rel for rel in WHOLE if (bdir / (rel + '.gz')).exists()) + (['manifest.json'] if (bdir / 'manifest.json.gz').exists() else [])
    present['gz'] = sorted(set(present['gz']))
    bk['present'] = present; bk['version'] = VERSION
    (bdir / 'manifest.json').write_text(json.dumps(man, indent=1)); (bdir / 'manifest.json.gz').write_bytes(gzip.compress((bdir / 'manifest.json').read_bytes(), 9))
    n = sum(len(v) for py in PYRAMIDS for v in present.get(py, {}).values())
    log(f'{bdir.name}: index of {n} far tiles in {len([p for p in PYRAMIDS if p in present])} pyramids, {len(present["gz"])} gz copies '
        f'({len(json.dumps(present)) / 1024:.1f} KiB in the manifest)')
    return present


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('bundle'); ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--index-only', action='store_true', help='only write manifest.baked.present (and missing .gz copies) for an already baked bundle')
    a = ap.parse_args(); p = Path(a.bundle); assert p.is_dir(), f'{p}: not a bundle folder'
    index_bundle(p) if a.index_only else bake(p, a.workers)
