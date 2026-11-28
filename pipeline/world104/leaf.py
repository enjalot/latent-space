"""`leaf` layout of the 103.6M MONET world: one hexagon per 2^20 centroid (the finest level rows were placed around),
each at the hexagon of its cluster's compact patch nearest its 2D map position; patches spaced rigidly with water.

  $PY leaf.py names       display clusters' names carried from the 3D 104M world by row overlap; 45 families (k-means over
                          cluster centres, mass-weighted), named later by names.py
  $PY leaf.py scale       grid scale: median site move (patch radii) on 150 random clusters for a ladder of scales
  $PY leaf.py base        layout -> work/leaf/leaf-base.npz
  $PY leaf.py bundle      the monet104-leaf-base bundle
  $PY leaf.py measure     the 20M table's measures -> work/leaf/measure-base.json

Method per cluster (pipeline/hexmap/build_leaf.py, unchanged): a compact connected patch of exactly as many hexagons as
it has live centroids, grown nearest-first from the hexagon nearest the centroids' median, by distance to the nearest
centroid; centroids assigned to the patch's hexagons minimising total squared displacement (linear_sum_assignment).
Spacing (pipeline/hexmap/place.py space, unchanged): uniform expansion F = 1.3 about the mean, then one-hexagon steps
until one water hexagon separates clusters and two separate families.
"""
import json, os, sys, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'hexmap')); sys.path.insert(0, str(HERE.parent / 'map2d'))
from w104 import N, WORK, E3W104, W3D, log, jdump  # noqa: E402
import hexlib as H  # noqa: E402
import place as PL  # noqa: E402
from build_leaf import patch  # noqa: E402

BW = WORK / 'base'; LW = WORK / 'leaf'; LW.mkdir(parents=True, exist_ok=True)
F = float(os.environ.get('LEAF_F', '1.3')); N_FAM = int(os.environ.get('W104_FAM', '45'))


def base_inputs():
    W = np.load(BW / 'w20.npy'); mass = np.load(BW / 'c20_mass.i64.npy'); cz = np.load(BW / 'clusters.npz')
    return W, mass, cz['node_cl'].astype(np.int64), cz['ccen'], cz['cmass']


# ------------------------------------------------------------------ names and families
def cmd_names():
    from sklearn.cluster import KMeans
    W, mass, node_cl, ccen, cmass = base_inputs(); K = int(node_cl.max()) + 1
    c20 = np.load(BW / 'c20_of_row.i32.npy', mmap_mode='r'); l3 = np.load(E3W104 / 'l2.i32.npy', mmap_mode='r'); n = len(c20)
    # the 3D world's names: proto-aux names.json (clusters in top.json order; made 2026-11-23 for that world, reused here,
    # no new calls); top.json's own labels are CLIP vocabulary placeholders (174 distinct)
    top = json.loads((W3D / 'top.json').read_text()); nm = json.loads((W3D.parent / 'proto-aux' / 'names' / W3D.name / 'names.json').read_text())['clusters']
    names3 = {int(c['id']): nm[i]['name'] for i, c in enumerate(top['clusters'])}; K3 = max(names3) + 1
    M = np.zeros(K * K3, np.int64)
    for a in range(0, n, 1 << 24):
        M += np.bincount(node_cl[np.asarray(c20[a:a + (1 << 24)])] * K3 + np.asarray(l3[a:a + (1 << 24)]), minlength=K * K3)
    M = M.reshape(K, K3); best = M.argmax(1); share = M[np.arange(K), best] / np.maximum(M.sum(1), 1)
    km = KMeans(N_FAM, n_init=4, random_state=0).fit(ccen, sample_weight=np.maximum(cmass, 1)); fam = km.labels_.astype(np.int64)
    rec = [dict(id=k, name=names3[int(best[k])], name_from=int(best[k]), name_overlap=round(float(share[k]), 4), n=int(M[k].sum()), family=int(fam[k])) for k in range(K)]
    jdump(LW / 'names-base.json', rec); np.save(LW / 'fam-base.npy', fam)
    o = np.array([r['name_overlap'] for r in rec])
    log(f'names: median overlap {np.median(o):.3f}, below 50% {(o < 0.5).mean():.3f}, distinct names {len(set(r["name"] for r in rec))} / {K}')


# ------------------------------------------------------------------ patches
_P = {}


def _patch_job(k):
    m = _P['m'][k]; return k, (patch(_P['P'][m]) if len(m) else None)


def build_patches(P, ccl, ids, workers=24):
    """Patches for clusters `ids` in parallel. Returns cq, cr, disp aligned with P."""
    cq = np.zeros(len(P), np.int64); cr = np.zeros(len(P), np.int64); disp = np.zeros(len(P))
    o = np.argsort(ccl, kind='stable'); st = np.r_[0, np.cumsum(np.bincount(ccl, minlength=int(ccl.max()) + 1))]
    _P.update(P=P, m={int(k): o[st[k]:st[k + 1]] for k in ids})
    with get_context('fork').Pool(workers) as pool:
        for k, r in pool.imap_unordered(_patch_job, sorted(ids, key=lambda k: -len(_P['m'][int(k)])), chunksize=1):
            if r is not None:
                m = _P['m'][k]; cq[m], cr[m], disp[m] = r
    _P.clear(); return cq, cr, disp


def s0_of(W, ccl):
    """Area-matched scale: the S at which a cluster's patch (n hexagons, radius sqrt(n * A_hex / pi)) is as wide as the
    disc its centroids spread over (radius sqrt(2) x their RMS distance from their mean), median over 200 clusters.
    (The 2^20 centroids sit in tight clumps around their 2^18 parents, so nearest-neighbour spacing is no guide.)"""
    v = []
    for k in np.random.default_rng(0).choice(int(ccl.max()) + 1, 200, replace=False):
        p = W[ccl == k]
        if len(p) > 2:
            rms = np.sqrt(((p - p.mean(0)) ** 2).sum(1).mean()); v.append(np.sqrt(len(p) * H.A_HEX / np.pi) / (np.sqrt(2) * rms))
    return float(np.median(v))


def cmd_scale():
    W, mass, node_cl, _, _ = base_inputs(); live = np.flatnonzero(mass > 0); P0 = W[live]; ccl = node_cl[live]
    s0 = s0_of(P0, ccl); ids = np.random.default_rng(1).choice(int(ccl.max()) + 1, 150, replace=False); res = {}
    for f in (0.35, 0.5, 0.7, 1.0, 1.4, 2.0, 2.8):
        sel = np.isin(ccl, ids); sub = np.flatnonzero(sel); remap = {int(k): i for i, k in enumerate(ids)}
        cl2 = np.array([remap[int(k)] for k in ccl[sub]]); t = time.monotonic()
        _, _, disp = build_patches(P0[sub] * s0 * f, cl2, range(len(ids)))
        nk = np.bincount(cl2); R = np.sqrt(nk * H.A_HEX / np.pi); mv = disp / R[cl2]
        res[f'{f:g}'] = dict(S=round(s0 * f, 2), median_move_patch_radii=round(float(np.median(mv)), 3), p95=round(float(np.percentile(mv, 95)), 3),
                             median_move_hexagons=round(float(np.median(disp)), 2), seconds=round(time.monotonic() - t, 1))
        log('scale', f, res[f'{f:g}'])
    best = min(res, key=lambda k: res[k]['median_move_patch_radii'])
    jdump(LW / 'scale.json', dict(s0=s0, ladder=res, chosen=best, S=res[best]['S'], rule='minimum median site move in patch radii, 150 random clusters'))


def cmd_base():
    t0 = time.monotonic(); W, mass, node_cl, ccen, cmass = base_inputs(); K = int(node_cl.max()) + 1
    S = float(os.environ.get('LEAF_S') or json.loads((LW / 'scale.json').read_text())['S']); fam = np.load(LW / 'fam-base.npy')
    live = np.flatnonzero(mass > 0); ccl = node_cl[live]; P = W[live] * S; log(f'S = {S:.2f} hexagons per map unit, {len(live):,} cells, {K} clusters')
    cq, cr, disp = build_patches(P, ccl, range(K)); log(f'patches: {time.monotonic() - t0:.0f}s')
    tq, tr, start, it, cen = PL.space(cq, cr, ccl, fam, K, f=F); log(f'spacing: {it} iterations, {time.monotonic() - t0:.0f}s')
    fq, fr = cq + tq[ccl], cr + tr[ccl]
    o = np.lexsort((fq, fr, ccl)); inv = np.empty(len(o), np.int64); inv[o] = np.arange(len(o))
    cell_of_cent = np.full(len(mass), -1, np.int64); cell_of_cent[live] = inv
    np.savez(LW / 'leaf-base.npz', S=S, f=F, cq=fq[o], cr=fr[o], ccl=ccl[o], cs=np.r_[0, np.cumsum(np.bincount(ccl, minlength=K))], tq=tq, tr=tr, tq0=start[0], tr0=start[1],
             fam=fam, cent_of_cell=live[o], cell_of_cent=cell_of_cent, pre_q=cq[o], pre_r=cr[o], base_mean=cen[np.bincount(ccl, minlength=K) > 0].mean(0), site_disp=disp[o],
             spacing_iterations=it)
    log(f'leaf base layout {time.monotonic() - t0:.0f}s')


if __name__ == '__main__':
    {'names': cmd_names, 'scale': cmd_scale, 'base': cmd_base}[sys.argv[1]]()
