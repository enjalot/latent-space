"""Study 3: small-block absorption. Blocks with < T points give their points to surviving blocks.
Rules (see RULES): whole-block-by-layout-centroid vs per-point-by-embedding vs per-point-by-position, each
restricted to the 26-neighbourhood (with any-distance fallback when no neighbour survives) or any distance.
Usage: python absorb.py <layout> <mode> [G ...]  -> results/absorb_<layout>_<mode>.json
"""
import sys, time
import numpy as np
from scipy.spatial import cKDTree
from common import *
from sweep import bin_points

RULES = ['block_centroid_26', 'block_centroid_any', 'point_embed_26', 'point_embed_any', 'point_pos_any']
TS = [5, 10, 20, 50, 100]


def block_tables(f, ijk, dims, Z):
    """per occupied block: id (flat), count, ijk, mean position (cell units, from member ijk is useless -> use centre), mean embedding."""
    ids, inv, cnt = np.unique(f, return_inverse=True, return_counts=True)
    from scipy import sparse
    S = np.asarray(sparse.csr_matrix((np.ones(len(f), np.float32), (inv, np.arange(len(f)))), shape=(len(ids), len(f))) @ Z, dtype=np.float64)
    M = (S / np.maximum(np.linalg.norm(S, axis=1, keepdims=True), 1e-12)).astype(np.float32)
    b_ijk = np.stack([ids // (dims[1] * dims[2]), (ids // dims[2]) % dims[1], ids % dims[2]], 1)
    return ids, inv, cnt, b_ijk, M


def absorb(f, ijk, dims, Z, pos, T, rule, tables=None):
    """pos: (N,3) continuous position in cell units. Returns dict with new block index per point (index into occupied-block table),
    tables, moved mask, fallback mask."""
    ids, inv, cnt, b_ijk, M = tables or block_tables(f, ijk, dims, Z)
    surv = cnt >= T; sidx = np.flatnonzero(surv)
    cen = np.zeros((len(ids), 3)); np.add.at(cen, inv, pos); cen /= cnt[:, None]
    new = inv.copy(); moved = ~surv[inv]; mrows = np.flatnonzero(moved)
    fallback = np.zeros(len(f), bool)
    if len(mrows) == 0 or len(sidx) == 0:
        return dict(ids=ids, inv=inv, cnt=cnt, b_ijk=b_ijk, M=M, surv=surv, new=new, moved=moved, fallback=fallback, cen=cen)
    grid = np.full(dims, -1, np.int64); grid[b_ijk[:, 0], b_ijk[:, 1], b_ijk[:, 2]] = np.arange(len(ids))
    gp = np.pad(grid, 1, constant_values=-1)
    offs = np.array([[a, b, c] for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) if (a, b, c) != (0, 0, 0)])
    small = np.flatnonzero(~surv)
    nb = gp[(b_ijk[small, 0][:, None] + offs[:, 0] + 1), (b_ijk[small, 1][:, None] + offs[:, 1] + 1), (b_ijk[small, 2][:, None] + offs[:, 2] + 1)]  # (S,26) block idx or -1
    nb_ok = (nb >= 0) & surv[np.maximum(nb, 0)]
    has = nb_ok.any(1)
    tree_c = cKDTree(cen[sidx])
    small_pos = np.full(len(ids), -1); small_pos[small] = np.arange(len(small))
    if rule.startswith('block_centroid'):
        target = np.empty(len(small), np.int64)
        _, j = tree_c.query(cen[small]); target[:] = sidx[j]
        if rule.endswith('_26'):
            d = np.linalg.norm(cen[np.maximum(nb, 0)] - cen[small][:, None, :], axis=2); d[~nb_ok] = np.inf
            best = nb[np.arange(len(small)), d.argmin(1)]
            target[has] = best[has]
        new[mrows] = target[small_pos[inv[mrows]]]
        if rule.endswith('_26'): fallback[mrows] = ~has[small_pos[inv[mrows]]]
    elif rule == 'point_pos_any':
        _, j = tree_c.query(pos[mrows]); new[mrows] = sidx[j]
    elif rule == 'point_embed_any':
        Zm = np.asarray(Z[mrows]); Ms = M[sidx]
        for s in range(0, len(mrows), 20000):
            new[mrows[s:s + 20000]] = sidx[(Zm[s:s + 20000] @ Ms.T).argmax(1)]
    elif rule == 'point_embed_26':
        Zm = np.asarray(Z[mrows]); sp = small_pos[inv[mrows]]
        cand = nb[sp]; ok = nb_ok[sp]
        sim = np.einsum('nd,nkd->nk', Zm, M[np.maximum(cand, 0)]); sim[~ok] = -9
        new[mrows] = cand[np.arange(len(mrows)), sim.argmax(1)]
        fb = ~has[sp]
        if fb.any():
            new[mrows[fb]] = sidx[(Zm[fb] @ M[sidx].T).argmax(1)]
        fallback[mrows] = fb
    return dict(ids=ids, inv=inv, cnt=cnt, b_ijk=b_ijk, M=M, surv=surv, new=new, moved=moved, fallback=fallback, cen=cen)


def measure(a, Z, pos, q, knn, T, rule):
    inv, new, moved, cnt, surv, b_ijk, M = a['inv'], a['new'], a['moved'], a['cnt'], a['surv'], a['b_ijk'], a['M']
    mrows = np.flatnonzero(moved); out = {'T': T, 'rule': rule, 'blocks_before': int(len(cnt)), 'survivors': int(surv.sum()), 'small_blocks': int((~surv).sum()),
                                           'moved_points': int(len(mrows)), 'moved_share': r(len(mrows) / len(inv), 5), 'fallback_share_of_moved': r(a['fallback'][mrows].mean()) if len(mrows) else 0}
    if len(mrows) == 0: return out
    centre = b_ijk + .5
    d = np.linalg.norm(pos[mrows] - centre[new[mrows]], axis=1)
    cheb = np.abs(b_ijk[new[mrows]] - b_ijk[inv[mrows]]).max(1)
    out['disp_cells'] = {'mean': r(d.mean(), 3), 'p90': r(np.percentile(d, 90), 3), 'max': r(d.max(), 2), 'non_adjacent_share': r((cheb > 1).mean())}
    Zm = np.asarray(Z[mrows])
    cos_new = np.einsum('nd,nd->n', Zm, M[new[mrows]]); cos_old = np.einsum('nd,nd->n', Zm, M[inv[mrows]])
    # native baseline: mean cosine of native points of receiving blocks to their block mean
    recv = np.unique(new[mrows]); isrecv = np.zeros(len(cnt), bool); isrecv[recv] = True
    nat = np.flatnonzero(isrecv[inv] & ~moved)
    if len(nat) > 400000: nat = np.random.default_rng(0).choice(nat, 400000, replace=False)
    cos_nat = np.einsum('nd,nd->n', np.asarray(Z[np.sort(nat)]), M[inv[np.sort(nat)]])
    # purity of receiving blocks after: recompute means with newcomers
    from scipy import sparse
    allr = np.flatnonzero(isrecv[new]); Za = np.asarray(Z[allr])
    S = np.asarray(sparse.csr_matrix((np.ones(len(allr), np.float32), (new[allr], np.arange(len(allr)))), shape=(len(cnt), len(allr))) @ Za, dtype=np.float64); Mn = S / np.maximum(np.linalg.norm(S, axis=1, keepdims=True), 1e-12)
    cos_after = np.einsum('nd,nd->n', Za, Mn[new[allr]])
    before_b = np.bincount(inv[np.sort(nat)], weights=cos_nat, minlength=len(cnt))[recv] / np.maximum(np.bincount(inv[np.sort(nat)], minlength=len(cnt))[recv], 1)
    after_b = np.bincount(new[allr], weights=cos_after, minlength=len(cnt))[recv] / np.bincount(new[allr], minlength=len(cnt))[recv]
    out['purity'] = {'moved_cos_to_new_block': r(cos_new.mean()), 'moved_cos_to_own_small_block': r(cos_old.mean()), 'native_cos_to_block': r(cos_nat.mean()),
                     'recv_blocks': int(len(recv)), 'recv_block_cos_before': r(before_b.mean()), 'recv_block_cos_after': r(after_b.mean()),
                     'recv_block_drop_mean': r((before_b - after_b).mean(), 5), 'recv_block_drop_max': r((before_b - after_b).max(), 4)}
    nq = new[q]; nn = new[knn[:, :15]]; oq = inv[q]; on = inv[knn[:, :15]]
    mq = moved[q]
    out['recall'] = {'same_block_before': r((on == oq[:, None]).mean()), 'same_block_after': r((nn == nq[:, None]).mean()),
                     'moved_queries': int(mq.sum()), 'moved_same_block_before': r((on[mq] == oq[mq][:, None]).mean()) if mq.any() else None,
                     'moved_same_block_after': r((nn[mq] == nq[mq][:, None]).mean()) if mq.any() else None}
    c2 = np.bincount(new, minlength=len(cnt)); c2 = c2[c2 > 0]
    out['count_after'] = {'min': int(c2.min()), 'med': r(np.median(c2), 1), 'mean': r(c2.mean(), 1), 'max': int(c2.max())}
    return out


def cell_pos(xyz, mode, G):
    """continuous position in cell units consistent with bin_points (uniform/aniso modes)."""
    ijk, dims = bin_points(xyz, G, mode)
    if mode == 'anisorot':
        c = xyz - xyz.mean(0); _, _, vt = np.linalg.svd(c[::50], full_matrices=False); xyz = c @ vt.T
    lo, hi = robust_frame(xyz, cubify=(mode == 'uniform'))
    if mode in ('aniso', 'anisorot'):
        cell = (hi - lo).max() / G; mid = (hi + lo) / 2; lo = mid - np.array(dims) * cell / 2; hi = mid + np.array(dims) * cell / 2
    pos = (xyz - lo) / (hi - lo) * np.array(dims)
    pos = np.clip(pos, 0, np.array(dims) - 1e-4)
    return ijk, dims, pos


if __name__ == '__main__':
    name, mode = sys.argv[1], sys.argv[2]; Gs = [int(g) for g in sys.argv[3:]] or [8, 10, 12, 16, 20, 24, 32]
    Z = np.asarray(pca()); q, knn = gt(); xyz = layout(name); res = []
    for G in Gs:
        ijk, dims, pos = cell_pos(xyz, mode, G); f = flat(ijk, dims); tb = block_tables(f, ijk, dims, Z)
        for T in TS:
            for rule in RULES:
                t = time.time(); a = absorb(f, ijk, dims, Z, pos, T, rule, tb); m = measure(a, Z, pos, q, knn, T, rule); m.update(layout=name, mode=mode, G=G); res.append(m)
                print(G, T, rule, m.get('survivors'), m.get('moved_share'), m.get('disp_cells'), m.get('purity', {}).get('moved_cos_to_new_block'), round(time.time() - t, 1), flush=True)
    dump(RESULTS / f'absorb_{name}_{mode}.json', res)
