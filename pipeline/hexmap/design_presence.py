"""Set presence (`presence-1`): per far texel, which groups of each set occur at all (16 bits), and for timeline sets a
2-bit strength per month. Needs the `sets` step first. Format: docs/hexmap-format.md, "Set presence and timeline
strength".
"""
from __future__ import annotations

import json, math, shutil, zlib

import numpy as np

from . import hexlib as H
from .design import TILE, Bundle, build_pyramid, pixel_centres, quad, save_webp, log


def set_counts(b: Bundle, S):
    """(n_cells, G + 1) int64 from the set's per-block file"""
    G = len(S['groups']); dt = S.get('dtype', '<u2'); si = json.loads((b.out / 'sets.json').read_text())['sets'][S['key']]
    blocks = json.loads((b.dir / 'baked' / 'blocks.json').read_text())['blocks']; idx = np.fromfile(b.dir / 'baked' / 'cells.blk.idx', '<u4')
    raw = (b.dir / S['files']['cells']).read_bytes(); M = np.zeros((len(b.c), G + 1), np.int64)
    for bl, (o, ln) in zip(blocks, si['blocks']):
        cells = idx[bl['idx'][0] // 4:(bl['idx'][0] + bl['idx'][1]) // 4]
        if len(cells):
            M[cells] = np.frombuffer(zlib.decompress(raw[o:o + ln], 31), dt).reshape(len(cells), G + 1)
    return M


def presence(b: Bundle, workers=12):
    D = b.man['design']; sets_ = D.get('sets') or []
    if not sets_:
        return None
    bits, keys = [], []
    strength = None
    for S in sets_:
        G = len(S['groups']); assert G <= 16, f'{S["key"]}: {G} groups'
        M = set_counts(b, S); w = (1 << np.arange(G, dtype=np.uint32)); bits.append(((M[:, :G] > 0).astype(np.uint32) * w).sum(1).astype(np.uint16)); keys.append(S['key'])
        if S.get('timeline') and G <= 12:
            thr, lev = [], np.zeros((len(b.c), G), np.uint8)
            for g in range(G):
                v = M[:, g]; nz = v[v > 0]
                t1, t2 = (float(np.percentile(nz, 33.3)), float(np.percentile(nz, 66.7))) if len(nz) else (0.0, 0.0)
                thr.append([t1, t2]); lev[:, g] = np.where(v == 0, 0, np.where(v <= t1, 1, np.where(v <= t2, 2, 3)))
            strength = dict(key=S['key'], G=G, lev=lev, thresholds=thr)
    B = np.stack(bits, 1)                                   # (n, sets) uint16
    for k in keys:
        shutil.rmtree(b.out / 'sets' / f'{k}-presence', ignore_errors=True)
    shutil.rmtree(b.out / 'sets' / 'collection-strength', ignore_errors=True)
    T = b.tmax; nT = 1 << T; s = 2 * b.Hh / nT; lk = b.lookup(); nS = len(keys); Gs = strength['G'] if strength else 0
    xy = H.hex_center(b.c['q'], b.c['r']); occ = set()
    for ox in (-1.0, 0.0, 1.0):
        for oy in (-1.0, 0.0, 1.0):
            tx = np.floor((xy[:, 0] + ox + b.Hh) / s).astype(np.int64); ty = np.floor((xy[:, 1] + oy + b.Hh) / s).astype(np.int64)
            occ.update(map(tuple, np.unique(np.c_[tx, ty], axis=0).tolist()))
    # carried per texel: presence bits per set (uint16), strength per month (uint8), land (uint8 0/1); one uint16 array
    C = nS + Gs + 1
    V = np.zeros((len(b.c), C), np.uint16); V[:, :nS] = B
    if strength:
        V[:, nS:nS + Gs] = strength['lev']
    V[:, -1] = 1

    def leaf(x, y):
        X, Y, _ = pixel_centres(b.Hh, T, x, y); XX, YY = np.meshgrid(X, Y)
        qq, rr = H.hex_round(np.stack([XX, YY], -1)); idx, hit = lk.get(qq.ravel(), rr.ravel())
        if not hit.any():
            return None
        a = np.zeros((TILE * TILE, C), np.uint16); a[hit] = V[idx[hit]]; return a.reshape(TILE, TILE, C)

    def red(k):
        h = TILE // 2; q4 = k.reshape(h, 2, h, 2, C)
        o = np.empty((h, h, C), np.uint16)
        o[..., :nS] = q4[..., :nS][:, 0, :, 0] | q4[..., :nS][:, 0, :, 1] | q4[..., :nS][:, 1, :, 0] | q4[..., :nS][:, 1, :, 1]   # OR
        o[..., nS:] = q4[..., nS:].max((1, 3))                                                                                       # max
        return o

    def reduce4(kids):
        return quad(kids, red, 0, (C,), np.uint16)

    def save(t, x, y, a):
        land = a[..., -1] > 0
        if not land.any():
            return 0
        n = 0; A = np.where(land, 255, 0).astype(np.uint8)
        for i, k in enumerate(keys):
            m = a[..., i]; rgba = np.stack([(m & 255).astype(np.uint8), (m >> 8).astype(np.uint8), np.zeros_like(A), A], -1)
            n += save_webp(b.out / 'sets' / f'{k}-presence' / str(t) / f'{x}_{y}.webp', rgba, 'RGBA', lossless=True, quality=100, method=6)
        if strength:
            v = np.zeros(land.shape, np.uint32)
            for g in range(Gs):
                v |= a[..., nS + g].astype(np.uint32) << (2 * g)
            rgba = np.stack([(v & 255).astype(np.uint8), ((v >> 8) & 255).astype(np.uint8), ((v >> 16) & 255).astype(np.uint8), A], -1)
            n += save_webp(b.out / 'sets' / 'collection-strength' / str(t) / f'{x}_{y}.webp', rgba, 'RGBA', lossless=True, quality=100, method=6)
        return n

    st = build_pyramid(T, occ, leaf, reduce4, save, split=min(2, T), workers=min(workers, 12))
    def size(d):
        return int(sum(p.stat().st_size for p in d.rglob('*.webp'))), len(list(d.rglob('*.webp')))
    meta = dict(version='presence-1', sets={}, strength=None,
                rule='bit g of R | G << 8: some cell under the texel holds group g (coarser: OR of the 2 x 2); A 255 on land')
    for S in sets_:
        by, nt = size(b.out / 'sets' / f'{S["key"]}-presence')
        meta['sets'][S['key']] = dict(file=f'baked/design/sets/{S["key"]}-presence/{{t}}/{{x}}_{{y}}.webp', groups=len(S['groups']), tiles=nt, bytes=by)
    if strength:
        by, nt = size(b.out / 'sets' / 'collection-strength')
        meta['strength'] = dict(set=strength['key'], file='baked/design/sets/collection-strength/{t}/{x}_{y}.webp', tiles=nt, bytes=by,
                                thresholds=[[round(a_, 2), round(b_, 2)] for a_, b_ in strength['thresholds']],
                                rule='2 bits per month m at bit 2m of R | G << 8 | B << 16: 0 none, 1 few (<= 33rd percentile of that month\'s nonzero cell counts), '
                                     '2 some (<= 67th), 3 many; coarser: the largest of the 2 x 2')
    log(f'{b.dir.name}: presence {", ".join(f"{k} {v["bytes"] / 2**20:.2f} MiB" for k, v in meta["sets"].items())}'
        + (f'; strength {meta["strength"]["bytes"] / 2**20:.2f} MiB' if strength else ''))
    return meta


def check(b: Bundle, n=400, seed=0):
    """at three levels, sampled land texels: each bit = OR over the cells under the texel (the cells covering its
    deepest-level pixel centres) of 'count > 0', from the per-cell counts; strength likewise (max of levels)"""
    from PIL import Image
    D = b.man['design']; P = D['presence']; rng = np.random.default_rng(seed); T = b.tmax; lk = b.lookup(); out = {}
    for S in D['sets']:
        G = len(S['groups']); M = set_counts(b, S); bits = ((M[:, :G] > 0) * (1 << np.arange(G))).sum(1).astype(np.int64)
        stren = None
        if P.get('strength') and P['strength']['set'] == S['key']:
            thr = P['strength']['thresholds']
            stren = np.stack([np.where(M[:, g] == 0, 0, np.where(M[:, g] <= thr[g][0], 1, np.where(M[:, g] <= thr[g][1], 2, 3))) for g in range(G)], 1)
        res = {}
        for t in sorted({T, max(0, T - 1), max(0, T - 3)}):
            ids = D['present'][f'presence:{S["key"]}'][str(t)]; ok = tot = sok = 0
            for i in rng.choice(ids, min(8, len(ids)), replace=False):
                x, y = i % (1 << t), i // (1 << t)
                a = np.asarray(Image.open(b.out / 'sets' / f'{S["key"]}-presence' / str(t) / f'{x}_{y}.webp').convert('RGBA')).astype(np.int64)
                sa = np.asarray(Image.open(b.out / 'sets' / 'collection-strength' / str(t) / f'{x}_{y}.webp').convert('RGBA')).astype(np.int64) if stren is not None else None
                land = np.argwhere(a[..., 3] > 0)
                for (py, px) in land[rng.choice(len(land), min(n // 8, len(land)), replace=False)]:
                    sh = T - t; k = 1 << sh; s_ = 2 * b.Hh / (TILE << T)
                    X0 = -b.Hh + ((x * TILE + px) * k) * s_; Y0 = -b.Hh + ((y * TILE + py) * k) * s_
                    g = (np.arange(k) + 0.5) * s_; XX, YY = np.meshgrid(X0 + g, Y0 + g)
                    qq, rr = H.hex_round(np.stack([XX, YY], -1)); idx, hit = lk.get(qq.ravel(), rr.ravel()); cells = np.unique(idx[hit])
                    want = int(np.bitwise_or.reduce(bits[cells])) if len(cells) else 0
                    ok += int((a[py, px, 0] | a[py, px, 1] << 8) == want); tot += 1
                    if sa is not None:
                        v = sa[py, px, 0] | sa[py, px, 1] << 8 | sa[py, px, 2] << 16
                        got = [(v >> (2 * gg)) & 3 for gg in range(G)]; sok += int(got == stren[cells].max(0).tolist())
            res[f'level_{t}'] = dict(texels=tot, presence_ok=ok, **({'strength_ok': sok} if stren is not None else {}))
        out[S['key']] = res
    return out
