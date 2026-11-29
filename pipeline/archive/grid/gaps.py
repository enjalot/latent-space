"""Study 2b: how much of a coarse block world can the player see, as a function of how much of its cell each block fills.
Blocks are drawn as cubes of side s (fraction of the cell); rays only stop inside the central s-cube. Viewpoints: an empty cell
next to a count-weighted block ('outside'), and the centre of a count-weighted block treated as dissolved ('inside': the player
has tunnelled in / the block has shrunk away, as the game's clearance field does).
Usage: python gaps.py <layout>:<G> [...] -> results/gaps.json"""
import sys
import numpy as np
from common import *
from sweep import bin_points, fib

def run(occ, counts3, s, where, rng, nview=120, nray=600, step=0.1):
    dims = np.array(occ.shape); ii = np.argwhere(occ); w = counts3[occ].astype(float); w /= w.sum(); pad = np.pad(occ, 1)
    offs = np.array([[a, b, c] for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) if (a, b, c) != (0, 0, 0)]); V = []; own = []
    for b in rng.choice(len(ii), size=nview * 6, p=w):
        if where == 'inside': V.append(ii[b] + .5); own.append(ii[b])
        else:
            cand = ii[b] + offs; free = ~pad[cand[:, 0] + 1, cand[:, 1] + 1, cand[:, 2] + 1]
            if free.any(): V.append(cand[rng.choice(np.flatnonzero(free))] + .5); own.append([-9, -9, -9])
        if len(V) == nview: break
    V = np.array(V); own = np.array(own); D = fib(nray); nv = len(V)
    hit = np.full((nv, nray), -1, np.int64); alive = np.ones((nv, nray), bool); lo = (1 - s) / 2
    for k in range(1, int(1.75 * dims.max() / step)):
        p = V[:, None, :] + D[None] * (k * step); c = np.floor(p).astype(np.int32); fr = p - c
        inb = ((c >= 0) & (c < dims)).all(2); cc = np.clip(c, 0, dims - 1)
        h = alive & inb & occ[cc[..., 0], cc[..., 1], cc[..., 2]] & ((fr >= lo) & (fr <= 1 - lo)).all(2) & ~(cc == own[:, None, :]).all(2)
        if h.any(): hit[h] = (cc[..., 0][h] * dims[1] + cc[..., 1][h]) * dims[2] + cc[..., 2][h]; alive &= ~h
    seen = np.array([len(np.unique(x[x >= 0])) for x in hit]); total = int(occ.sum())
    return {'seen_med': r(np.median(seen), 1), 'seen_p90': r(np.percentile(seen, 90), 1), 'seen_share_of_world': r(np.median(seen) / total, 3), 'sky_frac': r((hit < 0).mean(), 3)}

out = []
for spec in sys.argv[1:]:
    name, G = spec.split(':'); G = int(G); ijk, dims = bin_points(layout(name), G, 'uniform')
    counts3 = np.bincount(flat(ijk, dims), minlength=int(np.prod(dims))).reshape(dims); occ = counts3 >= 10
    for where in ('outside', 'inside'):
        for s in (1.0, 0.85, 0.7, 0.55, 0.4):
            o = run(occ, counts3, s, where, np.random.default_rng(G)); o.update(layout=name, G=G, blocks=int(occ.sum()), s=s, where=where); out.append(o); print(o, flush=True)
dump(RESULTS / 'gaps.json', out)
