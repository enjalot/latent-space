"""Study 2: grid-size sweep over top-level layouts and binning modes.
Usage: python sweep.py <layout> [<layout> ...]    (layout 'old' = existing umap-001 coords3d)
Writes results/sweep_<layout>.json (stats) and results/blocks_<layout>.json (per-config block lists for previews).
Modes:
  uniform   G^3 cubic cells over the cubified robust frame (what the game does today at G=160)
  aniso     cubic cells, G along the longest axis, fewer along the shorter axes (tight box)
  anisorot  aniso after rotating the layout onto its principal axes
  stretch   G^3 non-cubic cells over the per-axis tight frame
  quantile  G^3 cells with equal-mass (quantile) edges per axis, drawn as a regular lattice
"""
import sys, time
import numpy as np
from scipy import ndimage
from common import *

GS = [6, 8, 10, 12, 16, 20, 24, 32, 40]
MODES = ['uniform', 'aniso', 'anisorot', 'stretch', 'quantile']
TS = [5, 10, 20, 50, 100]
K = 15


def bin_points(xyz, G, mode):
    if mode == 'anisorot':
        c = xyz - xyz.mean(0); _, _, vt = np.linalg.svd(c[::50], full_matrices=False); xyz = c @ vt.T
    if mode == 'quantile':
        ijk = np.empty((len(xyz), 3), np.int16)
        for a in range(3):
            e = np.quantile(xyz[:, a], np.linspace(0, 1, G + 1)); ijk[:, a] = np.clip(np.searchsorted(e, xyz[:, a], side='right') - 1, 0, G - 1)
        return ijk, (G, G, G)
    lo, hi = robust_frame(xyz, cubify=(mode == 'uniform'))
    if mode in ('aniso', 'anisorot'):
        cell = (hi - lo).max() / G; dims = tuple(int(np.ceil((hi[a] - lo[a]) / cell - 1e-9)) for a in range(3))
        mid = (hi + lo) / 2; lo = mid - np.array(dims) * cell / 2; hi = mid + np.array(dims) * cell / 2
    else:
        dims = (G, G, G)
    ijk = np.empty((len(xyz), 3), np.int16)
    for a in range(3):
        ijk[:, a] = np.clip(np.floor((xyz[:, a] - lo[a]) / (hi[a] - lo[a]) * dims[a]), 0, dims[a] - 1)
    return ijk, dims


def fib(n):
    i = np.arange(n) + .5; phi = np.arccos(1 - 2 * i / n); th = np.pi * (1 + 5 ** .5) * i
    return np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], 1)


def visibility(occ, counts3, rng, nview=150, nray=600, step=0.2):
    """Player hovering in an empty cell next to a (count-weighted) occupied block: which blocks are first-hit by rays?"""
    dims = np.array(occ.shape); pad = np.pad(occ, 1)
    ii = np.argwhere(occ); w = counts3[occ].astype(np.float64); w /= w.sum()
    offs = np.array([[a, b, c] for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) if (a, b, c) != (0, 0, 0)])
    views = []
    for b in rng.choice(len(ii), size=nview * 4, p=w):
        cand = ii[b] + offs; free = ~pad[cand[:, 0] + 1, cand[:, 1] + 1, cand[:, 2] + 1]
        if free.any(): views.append(cand[rng.choice(np.flatnonzero(free))] + .5)
        if len(views) == nview: break
    if not views: return None
    V = np.array(views); D = fib(nray); nv = len(V)
    hit = np.full((nv, nray), -1, np.int64); hd = np.zeros((nv, nray), np.float32); alive = np.ones((nv, nray), bool)
    maxs = int(1.75 * dims.max() / step)
    for s in range(1, maxs):
        p = np.floor(V[:, None, :] + D[None] * (s * step)).astype(np.int32)
        inb = ((p >= 0) & (p < dims)).all(2)
        pc = np.clip(p, 0, dims - 1)
        h = alive & inb & occ[pc[..., 0], pc[..., 1], pc[..., 2]]
        if h.any():
            hit[h] = (pc[..., 0][h] * dims[1] + pc[..., 1][h]) * dims[2] + pc[..., 2][h]; hd[h] = s * step; alive &= ~h
        if not alive.any(): break
    seen = np.array([len(np.unique(x[x >= 0])) for x in hit])
    near = np.array([len(np.unique(x[(x >= 0) & (d <= 3)])) for x, d in zip(hit, hd)])
    return {'views': nv, 'seen_med': r(np.median(seen), 1), 'seen_p90': r(np.percentile(seen, 90), 1), 'seen_within3_med': r(np.median(near), 1),
            'sky_frac': r((hit < 0).mean(), 3), 'hit_dist_med_cells': r(np.median(hd[hit >= 0]), 2) if (hit >= 0).any() else None}


def stats(ijk, dims, q, knn, rng, with_vis=True):
    f = flat(ijk, dims); ncell = int(np.prod(dims))
    cnt = np.bincount(f, minlength=ncell); counts3 = cnt.reshape(dims); occ = counts3 > 0
    c = cnt[cnt > 0]; cs = np.sort(c)
    out = {'dims': list(map(int, dims)), 'cells': ncell, 'occupied': int(occ.sum()), 'fill': r(occ.mean()),
           'count': {'min': int(cs[0]), 'p10': r(np.percentile(c, 10), 1), 'med': r(np.median(c), 1), 'mean': r(c.mean(), 1), 'p90': r(np.percentile(c, 90), 1),
                     'p99': r(np.percentile(c, 99), 1), 'max': int(cs[-1])},
           'pt_weighted_mean_size': r((c.astype(np.float64) ** 2).sum() / c.sum(), 1),
           'gini': r(1 - 2 * ((np.cumsum(cs) / cs.sum()).sum() - .5) / len(cs)),
           'top1pct_blocks_point_share': r(cs[-max(1, len(cs) // 100):].sum() / cs.sum()),
           'under': {str(T): {'blocks': r((c < T).mean()), 'points': r(c[c < T].sum() / c.sum(), 5)} for T in TS}}
    # crowding
    k3 = np.ones((3, 3, 3)); n26 = ndimage.convolve(occ.astype(np.int32), k3, mode='constant') - occ
    k5 = np.ones((5, 5, 5)); n124 = ndimage.convolve(occ.astype(np.int32), k5, mode='constant') - occ
    k6 = ndimage.generate_binary_structure(3, 1).astype(np.int32); n6 = ndimage.convolve(occ.astype(np.int32), k6, mode='constant') - occ
    wt = counts3[occ] / counts3[occ].sum()
    out['crowd'] = {'n26_block_med': r(np.median(n26[occ]), 1), 'n26_point_mean': r((n26[occ] * wt).sum(), 2), 'n124_block_med': r(np.median(n124[occ]), 1), 'n124_point_mean': r((n124[occ] * wt).sum(), 1),
                    'buried_blocks': r((n6[occ] == 6).mean()), 'buried_points': r(wt[n6[occ] == 6].sum()), 'isolated_blocks': r((n26[occ] == 0).mean())}
    # components
    for name, st in (('c26', np.ones((3, 3, 3))), ('c6', None)):
        lab, n = ndimage.label(occ, structure=st)
        pts = ndimage.sum(counts3, lab, index=np.arange(1, n + 1)); blk = np.bincount(lab[occ])[1:]
        out[name] = {'n': int(n), 'largest_point_share': r(pts.max() / pts.sum()), 'largest_block_share': r(blk.max() / blk.sum()), 'points_off_main': int(pts.sum() - pts.max())}
    # neighbour preservation (true 15-NN in full embedding space -> block co-membership)
    lg = np.floor(np.log2(c)).astype(int)
    out['log2_hist'] = {'blocks': np.bincount(lg).tolist(), 'points': np.bincount(lg, weights=c).astype(np.int64).tolist()}
    if q is not None:
      fq = f[q]; fn = f[knn[:, :K]]
      same = (fn == fq[:, None]).mean()
      d = np.abs(ijk[knn[:, :K]].astype(np.int32) - ijk[q][:, None, :].astype(np.int32)).max(2)
      out['recall'] = {'same_block': r(same), 'same_or_adjacent': r((d <= 1).mean()), 'chance_same': r((c.astype(np.float64) ** 2).sum() / c.sum() ** 2, 5), 'mean_cheb_cells': r(d.mean(), 3)}
    if with_vis:
        out['vis'] = visibility(occ, counts3, rng)
    ii = np.argwhere(occ)
    blocks = np.concatenate([ii, counts3[occ][:, None]], 1).astype(int).ravel().tolist()
    return out, blocks


if __name__ == '__main__':
    q, knn = gt()
    for name in sys.argv[1:]:
        xyz = layout(name); res = []; blk = {}
        for mode in MODES:
            for G in GS:
                t = time.time(); rng = np.random.default_rng(G)
                ijk, dims = bin_points(xyz, G, mode)
                s, b = stats(ijk, dims, q, knn, rng)
                s.update(layout=name, mode=mode, G=G); res.append(s); blk[f'{mode}/{G}'] = {'dims': s['dims'], 'ijkc': b}
                print(name, mode, G, s['occupied'], s['fill'], s['count']['med'], s['recall']['same_block'], round(time.time() - t, 1), flush=True)
        if name == 'old':  # the existing game world for reference: its own 160^3 voxelisation
            ijk = old_voxels().astype(np.int16); s, b = stats(ijk, (160, 160, 160), q, knn, np.random.default_rng(0), with_vis=True)
            s.update(layout='old', mode='game160', G=160); res.append(s)
        dump(RESULTS / f'sweep_{name}.json', res); dump(RESULTS / f'blocks_{name}.json', blk)
