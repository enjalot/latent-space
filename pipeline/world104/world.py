"""Bundles of the 104M leaf world, its update, and the measures.

  $PY world.py bundle-base        /data2/hunt-lab/hexmap/monet104-leaf-base/
  $PY world.py measure-base       the 20M table's measures -> work/leaf/measure-base.json
  $PY world.py layout-surgery     new cells and patches, nudged into water (work/leaf/leaf-surgery.npz, stress record)
  $PY world.py bundle-surgery     /data2/hunt-lab/hexmap/monet104-leaf-surgery/
  $PY world.py verify             base cells identical in both bundles apart from count and flags -> work/leaf/verify.json

Surgery layout (pipeline/hexmap/build_leaf.py cmd_surgery, with the nudge replaced): an arriving row whose nearest
centroid (I15_app[:, 0]) existed before joins that centroid's cell; every new centroid with rows is a new cell; new
centroids belong to new clusters only (the update's rooms, balanced per collection with the frozen display rule). Each
new cluster's patch is built like the base ones, starts at the uniform expansion of its centre (the place the base
spacing would have put it) and moves to the nearest translation, by map distance, where no other cluster's cell is
within one hexagon and no other family's within two. Placed patches never move. The search is an FFT correlation of
the occupancy grid with the patch's footprint over a window that doubles until a translation is found.
"""
import json, os, sys, time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'hexmap')); sys.path.insert(0, str(HERE.parent / 'map2d'))
from w104 import N, WORK, HEX, OUT, log, jdump, global_prov  # noqa: E402
import hexlib as H  # noqa: E402
import hexout as X  # noqa: E402
from leaf import build_patches, base_inputs, LW, BW, F  # noqa: E402

SW = WORK / 'surgery'; A = WORK / 'adds'
BASE_NAME = 'monet104-leaf-base'; SURG_NAME = os.environ.get('W104_SURG_NAME', 'monet104-leaf-surgery')
URL = '/hunt-lab/data/hexmap'
SEQ = tuple(os.environ.get('W104_SEQ', 'bl,rxrx1,nct_crc,rxrx3,prelinger,gz2,nih_cxr,places365,quickdraw').split(','))
COLOURS = {'monet': '#c8ccd4', 'bl': '#e0a458', 'rxrx1': '#5fb3e0', 'nct_crc': '#d46a9a', 'rxrx3': '#3f7fd4', 'prelinger': '#e8d36a',
           'gz2': '#9b7be0', 'nih_cxr': '#5fd4a0', 'places365': '#e07a5f', 'quickdraw': '#f2f2f2'}


def monet_store():
    return dict(id=0, key='monet', kind='sharded', px=128, blob='/hunt-lab/data/monet-thumbs128/{shard:04d}.blob',
                offsets='/hunt-lab/data/monet-thumbs128/{shard:04d}.offsets.u64',
                local_blob='/data/latent-craft/releases/monet-thumbs128-20260908a/shards/{shard:04d}.blob',
                local_offsets='/data/latent-craft/releases/monet-thumbs128-20260908a/shards/{shard:04d}.offsets.u64')


def add_store(i, k):
    return dict(id=i, key=k, kind='single', px=128, blob=f'{URL}/world104/thumbs/{k}.blob', offsets=f'{URL}/world104/thumbs/{k}.offsets.u64',
                local_blob=str(OUT / 'thumbs' / f'{k}.blob'), local_offsets=str(OUT / 'thumbs' / f'{k}.offsets.u64'))


def monet_rows():
    """ref (u32), has_thumb (bool) of every base row in storage order."""
    from bundle import monet_ref
    p = WORK / 'monet-ref.u32.npy'
    if not p.exists():
        rows = np.load(N / 'rows.npy'); sh, lr = global_prov(); np.save(p, monet_ref(sh[rows], lr[rows]))
    return np.load(p), np.load(N / 'thumb-len.u32.npy') > 0


def cluster_reps(order, starts, cl_of_cell, cs, has, ref, k=9):
    """Per cluster, the middle member (in slot order, with a thumbnail) of each of its k fullest cells."""
    cnt = np.diff(starts); out = []
    for c in range(len(cs) - 1):
        cells = np.arange(cs[c], cs[c + 1]); cells = cells[np.argsort(-cnt[cells], kind='stable')][:k]; r = []
        for i in cells:
            m = order[starts[i]:starts[i + 1]]; ok = m[has[m]] if has[m].any() else m; r.append(int(ref[ok[len(ok) // 2]]))
        out.append(r)
    return out


def coll_table(keys, counts, modes=None):
    from adds import INFO
    out = []
    for i, k in enumerate(keys):
        if k == 'monet':
            out.append(dict(id=0, key='monet', name='MONET (all 103.6M)', n=int(counts[0]), kind='base', colour=COLOURS['monet'], licence='see source'))
        else:
            pl = (modes or {}).get(k, 'docked')
            out.append(dict(id=i, key=k, name=INFO[k]['name'], n=int(counts[i]), kind='near' if pl == 'docked' else 'far', placement=pl, colour=COLOURS[k],
                            licence=INFO[k]['licence'], commercial_ok=INFO[k]['commercial']))
    return out


# ------------------------------------------------------------------ base bundle
def cmd_bundle_base():
    import build as B
    L = np.load(LW / 'leaf-base.npz'); names = json.loads((LW / 'names-base.json').read_text()); fam = np.load(LW / 'fam-base.npy'); K = len(names)
    cq, cr, ccl, cs = L['cq'], L['cr'], L['ccl'], L['cs']; nc = len(cq)
    c20 = np.load(BW / 'c20_of_row.i32.npy'); row_cell = L['cell_of_cent'][c20]; assert (row_cell >= 0).all(); del c20
    pos = np.load(BW / 'pos.f32.npy'); ref, has = monet_rows(); coll = np.zeros(len(pos), np.uint8)
    t = time.monotonic(); order, starts = X.member_order(row_cell, nc, pos); log(f'member order {time.monotonic() - t:.0f}s')
    np.save(LW / 'row_cell-base.i32.npy', row_cell.astype(np.int32))
    reps = cluster_reps(order, starts, ccl, cs, has, ref); n = np.bincount(ccl, weights=np.diff(starts), minlength=K).astype(np.int64)
    cl_in = [dict(name=r['name'], name_overlap=r['name_overlap'], state='base', rep=reps[k]) for k, r in enumerate(names)]
    cl_rec = B.cluster_records(cl_in, ccl, cq, cr, cs, fam, n, K, [{'monet': int(x)} for x in n])
    for c, r in zip(cl_rec, names):
        c['name_from'] = r['name_from']
    fams = B.family_records(fam, B.family_names(fam, [r['name'] for r in names], n, int(fam.max()) + 1), cl_rec, cq, cr, ccl, int(fam.max()) + 1)
    rd = lambda p: json.loads(p.read_text()) if p.exists() else {}
    sc = rd(BW / 'score.json') or rd(BW / 'score-cpu.json'); rooms = rd(BW / 'rooms.json')
    X.write_bundle(BASE_NAME, cq, cr, ccl, order, starts, pos, ref, coll, has, coll_table(['monet'], [len(pos)]), cl_rec, fams, [monet_store()],
                   scores=dict(score_2d=sc.get('2d'), score_3d=sc.get('3d'), rooms=rooms, S=float(L['S']), f=float(L['f']), spacing_iterations=int(L['spacing_iterations'])),
                   built=dict(command='pipeline/world104/world.py bundle-base', S=float(L['S']), f=float(L['f'])), title='MONET 103.6M',
                   readme=f'MONET, all 103,649,675 world rows of the ruler 104M build, `leaf` layout: one hexagon per 2^20 centroid with rows '
                          f'(count = its mass) at the hexagon of a compact patch of its cluster nearest its 2D map position (2D UMAP of the '
                          f'2^15 centroids, chained to 2^18 and 2^20 by the 3D recipe\'s rule); {K:,} clusters (mass-weighted k-means over the '
                          f'2^20 positions), names carried from world-monet-104m-voronoi-flat by row overlap; patches spaced rigidly '
                          f'(expansion {float(L["f"]):g}, then one-hexagon steps), one hexagon of water, two between {int(fam.max()) + 1} families.')


# ------------------------------------------------------------------ measures
def umeyama2(A_, B_):
    ma, mb = A_.mean(0), B_.mean(0); Ac, Bc = A_ - ma, B_ - mb; U, S, Vt = np.linalg.svd(Bc.T @ Ac / len(A_))
    d = np.sign(np.linalg.det(U @ Vt)); D = np.diag([1, d]); R = U @ D @ Vt; s = np.trace(np.diag(S) @ D) / (Ac ** 2).sum(1).mean()
    return s * (Ac @ R.T) + mb


def keep5(A_, B_):
    from scipy.spatial import cKDTree
    _, ia = cKDTree(A_).query(A_, k=6); _, ib = cKDTree(B_).query(B_, k=6)
    return float(np.mean([len(set(x[1:]) & set(y[1:])) / 5 for x, y in zip(ia, ib)]))


def same_or_adjacent(cq, cr, q, tt, ks=(15, 100)):
    out = {}
    for k in ks:
        nb = tt[:, :k]; d = H.hex_dist(cq[nb], cr[nb], cq[q][:, None], cr[q][:, None]); out[f'k{k}'] = round(100 * float((d <= 1).mean()), 2)
    return out


def cmd_measure_base():
    c = np.fromfile(HEX / BASE_NAME / 'cells.bin', X.REC); K = int(c['cluster'].max()) + 1; L = np.load(LW / 'leaf-base.npz')
    row_cell = np.load(LW / 'row_cell-base.i32.npy'); pos = np.load(BW / 'pos.f32.npy', mmap_mode='r')
    q = np.load(N / 'queries-pos.npy'); tt = np.asarray(np.load(N / 'true-top.i32.npy', mmap_mode='r')[:, :100])
    xy = H.hex_center(c['q'], c['r']); ncl = np.bincount(c['cluster'], minlength=K)
    tc = np.stack([np.bincount(c['cluster'], weights=xy[:, j], minlength=K) for j in range(2)], 1) / ncl[:, None]
    _, _, _, ccen, cmass = base_inputs(); R = np.sqrt(ncl * H.A_HEX / np.pi)
    fit = umeyama2(ccen, tc); disp = np.hypot(*(tc - fit).T) / R
    cq_r, cr_r = c['q'].astype(np.int64)[row_cell], c['r'].astype(np.int64)[row_cell]
    keep_hex = same_or_adjacent(cq_r, cr_r, q, tt)
    # the 2D map read the same way: a hexagon grid over row positions with about as many occupied hexagons as cells
    S = float(L['S'])
    for _ in range(8):
        hq, hr = H.hex_round(np.asarray(pos, np.float64) * S); nocc = len(np.unique(hq * 1000003 + hr))
        if abs(nocc / len(c) - 1) < 0.01:
            break
        S *= (len(c) / nocc) ** 0.6
    keep_r1 = same_or_adjacent(hq, hr, q, tt); del hq, hr
    cnt = c['count'].astype(np.int64); w = xy[:, 0].max() - xy[:, 0].min() + np.sqrt(3); h = xy[:, 1].max() - xy[:, 1].min() + 2
    chk = H.territory_checks(c['q'].astype(np.int64), c['r'].astype(np.int64), c['cluster'].astype(np.int64))
    t = np.hypot(*(H.hex_center(L['tq'], L['tr']) - H.hex_center(L['tq0'], L['tr0'])).T) / R
    sd = L['site_disp']; Rc = R[L['ccl']]
    m = dict(cells=int(len(c)), clusters=K, families=int(L['fam'].max()) + 1, cluster_5nn_kept=round(keep5(ccen, tc), 4),
             displacement_cluster_radii=dict(median=round(float(np.median(disp)), 2), p95=round(float(np.percentile(disp, 95)), 2)),
             neighbours_same_or_adjacent_hex=keep_hex, map2d_same_reading=dict(**keep_r1, occupied_hexes=int(nocc), scale=round(S, 2)),
             hexagons_across=int(round(w / np.sqrt(3))), hexagons_down=int(round(h / 1.5)), land_share_of_bbox=round(float(len(c) * H.A_HEX / (w * h)), 4),
             pictures_per_cell=dict(median=float(np.median(cnt)), p05=float(np.percentile(cnt, 5)), p95=float(np.percentile(cnt, 95)), max=int(cnt.max()), min=int(cnt.min()),
                                    over_500=int((cnt > 500).sum())),
             territory_cells=dict(min=int(ncl.min()), median=float(np.median(ncl)), p95=float(np.percentile(ncl, 95)), max=int(ncl.max())),
             site_move_hexagons=dict(median=round(float(np.median(sd)), 2), p95=round(float(np.percentile(sd, 95)), 2), max=round(float(sd.max()), 2)),
             site_move_patch_radii_median=round(float(np.median(sd / Rc)), 3),
             spacing_push_beyond_uniform_expansion_radii=dict(median=round(float(np.median(t)), 2), p95=round(float(np.percentile(t, 95)), 2), max=round(float(t.max()), 2)),
             **chk)
    jdump(LW / 'measure-base.json', m); log('measure', json.dumps(m))


# ------------------------------------------------------------------ surgery layout
RING1 = H.NB; RING2 = np.array([(dq, dr) for dq in range(-2, 3) for dr in range(-2, 3) if max(abs(dq), abs(dr), abs(dq + dr)) == 2], np.int64)
D1 = np.r_[[[0, 0]], RING1]; D2 = np.r_[D1, RING2]


class Occ:
    """Occupancy of the axial grid: owner cluster and family per hexagon (-1 = water)."""
    def __init__(self, qlo, qhi, rlo, rhi):
        self.q0, self.r0 = int(qlo), int(rlo); self.own = np.full((int(qhi - qlo) + 1, int(rhi - rlo) + 1), -1, np.int32); self.fam = self.own.copy()

    def put(self, q, r, k, f):
        self.own[q - self.q0, r - self.r0] = k; self.fam[q - self.q0, r - self.r0] = f

    def find(self, pq, pr, f, tq, tr, R0=48):
        """Translation (dq, dr) nearest (tq, tr) by map distance where patch cells (pq, pr) keep the water rule."""
        from scipy.signal import fftconvolve
        pq = pq - pq.min(); pr = pr - pr.min()
        fp1 = np.zeros((pq.max() + 3, pr.max() + 3)); fp2 = np.zeros((pq.max() + 5, pr.max() + 5))
        for d in D1:
            fp1[pq + 1 + d[0], pr + 1 + d[1]] = 1
        for d in D2:
            fp2[pq + 2 + d[0], pr + 2 + d[1]] = 1
        R = R0; tries = 0
        while True:
            tries += 1
            # window of translations [tq - R, tq + R] x [tr - R, tr + R]; footprint origin at (t - 2) in grid space
            a0, b0 = tq - R - 2 - self.q0, tr - R - 2 - self.r0; a1, b1 = a0 + 2 * R + fp2.shape[0], b0 + 2 * R + fp2.shape[1]
            if a0 < 0 or b0 < 0 or a1 > self.own.shape[0] or b1 > self.own.shape[1]:
                self.grow(max(-a0, -b0, a1 - self.own.shape[0], b1 - self.own.shape[1], 0) + 64); continue
            win_o = (self.own[a0:a1, b0:b1] >= 0).astype(np.float32); win_f = ((self.fam[a0:a1, b0:b1] >= 0) & (self.fam[a0:a1, b0:b1] != f)).astype(np.float32)
            c2 = fftconvolve(win_f, fp2[::-1, ::-1], mode='valid')                     # (2R+1, 2R+1): translation offsets
            c1 = fftconvolve(win_o[1:-1, 1:-1], fp1[::-1, ::-1], mode='valid')
            ok = (c1[:2 * R + 1, :2 * R + 1] < 0.5) & (c2[:2 * R + 1, :2 * R + 1] < 0.5)
            if ok.any():
                dq, dr = np.nonzero(ok); dq = dq - R; dr = dr - R; d = np.hypot(*H.hex_center(dq, dr).T); j = int(np.argmin(d))
                return tq + int(dq[j]), tr + int(dr[j]), float(d[j]), tries, float(ok[max(0, R - 6):R + 7, max(0, R - 6):R + 7].mean())
            R *= 2

    def grow(self, m):
        o = np.full((self.own.shape[0] + 2 * m, self.own.shape[1] + 2 * m), -1, np.int32); f = o.copy()
        o[m:-m, m:-m] = self.own; f[m:-m, m:-m] = self.fam; self.own, self.fam = o, f; self.q0 -= m; self.r0 -= m


def arrivals():
    """Per collection in SEQ: c0 (nearest centroid in the end table), positions, and the global row range."""
    nb = len(np.load(N / 'rows.npy', mmap_mode='r')); out = []; off = nb
    for i, ds in enumerate(SEQ, start=1):
        z = np.load(SW / f'step-{i}-{ds}.npz'); n = len(z['c0']); out.append(dict(key=ds, c0=z['c0'], pos=z['pos'], a=off, b=off + n)); off += n
    return nb, out


def local_name(ds, labels, nearest_base_name):
    from collections import Counter
    pretty = {'bl': 'British Library', 'rxrx1': 'RxRx1', 'nct_crc': 'Histology', 'rxrx3': 'RxRx3', 'prelinger': 'Prelinger', 'gz2': 'Galaxies',
              'nih_cxr': 'Chest X-rays', 'places365': 'Places', 'quickdraw': 'Sketches'}[ds]
    top = [w for w, _ in Counter(labels).most_common(2)]
    clean = lambda s: s.replace('_', ' ').replace('/', ' ').strip()
    if ds in ('bl', 'prelinger', 'rxrx1', 'rxrx3', 'nih_cxr'):
        return f'{pretty}: {nearest_base_name}' if ds in ('bl', 'prelinger') else f'{pretty}: {clean(top[0])}'
    return f'{pretty}: ' + ', '.join(clean(t) for t in top)


def cmd_layout_surgery():
    import pandas as pd
    from scipy.spatial import cKDTree
    t0 = time.monotonic(); L = np.load(LW / 'leaf-base.npz'); S = float(L['S']); names = json.loads((LW / 'names-base.json').read_text()); K_b = len(names)
    bq, br, bcl = L['cq'], L['cr'], L['ccl']; fam_b = L['fam']; n_fam_b = int(fam_b.max()) + 1
    W = np.load(SW / 'W_all.f64.npy'); K0 = len(L['cell_of_cent']); ncl_of_new = np.load(SW / 'new_cluster_of_centroid.i64.npy')
    nb, arr = arrivals(); seqj = json.loads((SW / 'sequence.json').read_text()); modes = {s['arrived']: (s['outskirt_diag'] or {}).get('placement_mode', 'none') for s in seqj['steps']}
    c0_all = np.concatenate([a['c0'] for a in arr]); mass_new = np.bincount(c0_all[c0_all >= K0] - K0, minlength=len(W) - K0)
    live_new = np.flatnonzero(mass_new > 0); log(f'new centroids {len(W) - K0:,}, with rows {len(live_new):,}')
    ncl = ncl_of_new[live_new]; Kn = int(ncl_of_new.max()) + 1
    # which collection each new cluster belongs to (by rows)
    coll_rows = np.zeros((Kn, len(SEQ)), np.int64)
    for i, a in enumerate(arr):
        m = a['c0'] >= K0
        if m.any():
            np.add.at(coll_rows[:, i], ncl_of_new[a['c0'][m] - K0], 1)
    coll_of_new = coll_rows.argmax(1)
    P = W[K0:][live_new] * S; t = time.monotonic(); cq, cr, disp = build_patches(P, ncl, range(Kn)); log(f'new patches {time.monotonic() - t:.0f}s')
    xy = H.hex_center(cq, cr); nc_n = np.bincount(ncl, minlength=Kn)
    cen_n = np.stack([np.bincount(ncl, weights=xy[:, j], minlength=Kn) for j in range(2)], 1) / np.maximum(nc_n, 1)[:, None]
    iq, ir = H.hex_round((F - 1) * (cen_n - L['base_mean']))
    # families: docked collections -> family of the nearest base cluster (pre-spacing centres); islands -> one family per collection
    xyb = H.hex_center(L['pre_q'], L['pre_r']); nbc = np.bincount(bcl, minlength=K_b)
    cen_b = np.stack([np.bincount(bcl, weights=xyb[:, j], minlength=K_b) for j in range(2)], 1) / nbc[:, None]
    _, nearest = cKDTree(cen_b).query(cen_n, k=1)
    far = [k for k in SEQ if modes.get(k, '').startswith('outskirt')]
    fam_n = np.array([n_fam_b + far.index(SEQ[c]) if SEQ[c] in far else fam_b[nearest[k]] for k, c in enumerate(coll_of_new)])
    # occupancy of the base and the nudge, in arrival order then cluster id
    xy_all = H.hex_center(bq, br); qlo, qhi = min(bq.min(), (cq + iq[ncl]).min()) - 256, max(bq.max(), (cq + iq[ncl]).max()) + 256
    rlo, rhi = min(br.min(), (cr + ir[ncl]).min()) - 256, max(br.max(), (cr + ir[ncl]).max()) + 256
    occ = Occ(qlo, qhi, rlo, rhi); occ.put(bq, br, bcl, fam_b[bcl])
    order = np.lexsort((np.arange(Kn), coll_of_new)); by = {k: np.flatnonzero(ncl == k) for k in range(Kn)}
    tq = np.zeros(Kn, np.int64); tr = np.zeros(Kn, np.int64); moved = np.zeros(Kn); tries = np.zeros(Kn, np.int64); free_near = np.zeros(Kn); t = time.monotonic()
    for j, k in enumerate(order):
        idx = by[int(k)]; mq, mr = int(cq[idx].min()), int(cr[idx].min())
        # find() places the patch shifted to start at (0, 0): its offset u = translation + (mq, mr)
        a, b, d, tr_, fr = occ.find(cq[idx], cr[idx], int(fam_n[k]), int(iq[k]) + mq, int(ir[k]) + mr)
        tq[k] = a - mq; tr[k] = b - mr; moved[k] = d; tries[k] = tr_; free_near[k] = fr
        occ.put(cq[idx] + tq[k], cr[idx] + tr[k], K_b + k, fam_n[k])
        if j % 50 == 0:
            log(f'nudge {j}/{Kn} ({time.monotonic() - t:.0f}s)')
    R_hex = np.sqrt(nc_n * H.A_HEX / np.pi); moved_r = moved / R_hex
    fq, fr = cq + tq[ncl], cr + tr[ncl]
    o = np.lexsort((fq, fr, ncl)); inv = np.empty(len(o), np.int64); inv[o] = np.arange(len(o))
    cell_of_new = np.full(len(W) - K0, -1, np.int64); cell_of_new[live_new] = len(bq) + inv
    np.savez(LW / 'leaf-surgery.npz', cq=np.r_[bq, fq[o]], cr=np.r_[br, fr[o]], ccl=np.r_[bcl, K_b + ncl[o]], fam=np.r_[fam_b, fam_n], tq=tq, tr=tr, iq=iq, ir=ir,
             moved_r=moved_r, tries=tries, free_near=free_near, cell_of_new=cell_of_new, coll_of_new=coll_of_new, n_cells_base=len(bq), K_b=K_b, nearest=nearest,
             new_site_disp=disp[o])
    log(f'surgery layout {time.monotonic() - t0:.0f}s')


def _st(x):
    x = np.asarray(x, np.float64)
    return dict(median=round(float(np.median(x)), 2), p95=round(float(np.percentile(x, 95)), 2), max=round(float(x.max()), 2)) if len(x) else None


def stress(Ls, L, arr, row_cell, nb, nb_cells, K0, K_b):
    """Per collection: placement, share in new clusters, how far new clusters moved from their dock, how full joined
    cells got, and whether the water search had to widen. Written to work/leaf/stress.json."""
    seqj = json.loads((SW / 'sequence.json').read_text()); steps = {s['arrived']: s for s in seqj['steps']}
    base_cnt = np.bincount(row_cell[:nb], minlength=nb_cells); cnt_prev = base_cnt.copy(); coll_new = Ls['coll_of_new']; out = {}
    R_all = Ls['moved_r']; tries = Ls['tries']; free = Ls['free_near']
    for i, a in enumerate(arr):
        rc = row_cell[a['a']:a['b']]; joined = rc < nb_cells; g = np.bincount(rc[joined], minlength=nb_cells); cnt = cnt_prev + g
        od = steps[a['key']]['outskirt_diag'] or {}; m = coll_new == i
        out[a['key']] = dict(rows=int(a['b'] - a['a']), placement=od.get('placement_mode'), paired_with=od.get('paired_with'), far_ratio=od.get('far_ratio_d15_over_d_int'),
                             new_centroids=steps[a['key']]['arrival_meta']['k_nf_final'], share_in_new_clusters=round(float((~joined).mean()), 4), new_clusters=int(m.sum()),
                             new_cells=int(np.isin(Ls['ccl'][nb_cells:] - K_b, np.flatnonzero(m)).sum()),
                             move_from_dock_cluster_radii=_st(R_all[m]), searches_widened=int((tries[m] > 1).sum()), max_widenings=int(tries[m].max()) if m.any() else 0,
                             free_water_share_near_dock_median=round(float(np.median(free[m])), 3) if m.any() else None,
                             joined_rows=int(joined.sum()), base_cells_gaining=int((g > 0).sum()), gain_per_gaining_cell=_st(g[g > 0]),
                             fullest_base_cell_after=int(cnt.max()), base_cells_over_500_after=int((cnt > 500).sum()), base_cells_over_1000_after=int((cnt > 1000).sum()))
        cnt_prev = cnt; log('stress', a['key'], json.dumps(out[a['key']]))
    out['_all'] = dict(fullest_base_cell_before=int(base_cnt.max()), fullest_base_cell_after=int(cnt_prev.max()), new_clusters=int(len(coll_new)),
                       move_from_dock_cluster_radii=_st(R_all), searches_widened=int((tries > 1).sum()))
    jdump(LW / 'stress.json', out); return out


def cmd_bundle_surgery():
    import build as B
    import pandas as pd
    Ls = np.load(LW / 'leaf-surgery.npz'); L = np.load(LW / 'leaf-base.npz'); names = json.loads((LW / 'names-base.json').read_text())
    K_b = int(Ls['K_b']); nb_cells = int(Ls['n_cells_base']); K0 = len(L['cell_of_cent'])
    cq, cr, ccl, fam = Ls['cq'], Ls['cr'], Ls['ccl'], Ls['fam']; K = int(ccl.max()) + 1; nc = len(cq)
    nb, arr = arrivals(); n_all = arr[-1]['b']
    row_cell = np.empty(n_all, np.int64); row_cell[:nb] = np.load(LW / 'row_cell-base.i32.npy')
    pos = np.empty((n_all, 2), np.float32); pos[:nb] = np.load(BW / 'pos.f32.npy')
    ref = np.empty(n_all, np.uint32); coll = np.zeros(n_all, np.uint8); has = np.ones(n_all, bool)
    r0, h0 = monet_rows(); ref[:nb] = r0; has[:nb] = h0; del r0, h0
    from bundle import single_ref
    labels = {}
    # the 121 base centroids without base rows have no cell; an arrival nearest one joins the cell of the nearest live
    # base centroid of the same cluster on the map (counted in stress.json as joined_via_empty_centroid)
    coc = L['cell_of_cent'].copy(); dead = np.flatnonzero(coc < 0)
    if len(dead):
        from scipy.spatial import cKDTree
        W20 = np.load(BW / 'w20.npy'); ncl0 = np.load(BW / 'clusters.npz')['node_cl']
        for d in dead:
            cand = np.flatnonzero((ncl0 == ncl0[d]) & (L['cell_of_cent'] >= 0)); coc[d] = L['cell_of_cent'][cand[np.argmin(((W20[cand] - W20[d]) ** 2).sum(1))]]
    via_dead = {}
    for i, a in enumerate(arr, start=1):
        c0 = a['c0']; old = c0 < K0; rc = np.empty(len(c0), np.int64); rc[old] = coc[c0[old]]; rc[~old] = Ls['cell_of_new'][c0[~old] - K0]
        via_dead[a['key']] = int(np.isin(c0[old], dead).sum())
        assert (rc >= 0).all(); row_cell[a['a']:a['b']] = rc; pos[a['a']:a['b']] = a['pos']; coll[a['a']:a['b']] = i
        ref[a['a']:a['b']] = single_ref(i, np.arange(len(c0))); off = np.fromfile(OUT / 'thumbs' / f"{a['key']}.offsets.u64", '<u8'); has[a['a']:a['b']] = np.diff(off) > 0
        labels[a['key']] = pd.read_parquet(A / a['key'] / 'meta.parquet')['label'].astype(str).values
    st = stress(Ls, L, arr, row_cell, nb, nb_cells, K0, K_b)
    for k, v in via_dead.items():
        st[k]['joined_via_empty_centroid'] = v
    jdump(LW / 'stress.json', st)
    t = time.monotonic(); order, starts = X.member_order(row_cell, nc, pos, n_base=nb); log(f'member order {time.monotonic() - t:.0f}s')
    np.save(LW / 'row_cell-surgery.i32.npy', row_cell.astype(np.int32))
    cs = np.r_[0, np.cumsum(np.bincount(ccl, minlength=K))]; reps = cluster_reps(order, starts, ccl, cs, has, ref)
    keys = ['monet'] + list(SEQ); cell_of = np.repeat(np.arange(nc), np.diff(starts))
    M = np.zeros((K, len(keys)), np.int64); np.add.at(M, (ccl[cell_of], coll[order].astype(np.int64)), 1); n = M.sum(1)
    mix = [{keys[c]: int(M[k, c]) for c in range(len(keys)) if M[k, c]} for k in range(K)]
    cl_in = [dict(name=r['name'], name_overlap=r['name_overlap'], state='base', rep=reps[k]) for k, r in enumerate(names)]
    # new clusters: local names from their collection's labels (zero API calls); near ones also carry the nearest base name
    for k in range(K_b, K):
        cells = np.arange(cs[k], cs[k + 1]); rows = order[starts[cells[0]]:starts[cells[-1] + 1]]; ci = int(np.bincount(coll[rows]).argmax()); ds = keys[ci]
        lab = labels[ds][rows[coll[rows] == ci] - arr[ci - 1]['a']]
        nm = local_name(ds, lab, names[int(Ls['nearest'][k - K_b])]['name'])
        cl_in.append(dict(name=nm, name_overlap=1.0, state='new', rep=reps[k]))
    cl_rec = B.cluster_records(cl_in, ccl, cq, cr, cs, fam, n, K, mix)
    for c, r in zip(cl_rec, names):
        c['name_from'] = r['name_from']
    # families: base names from the base bundle (named there), far collections by name
    fb = {f['id']: f['name'] for f in json.loads((HEX / BASE_NAME / 'families.json').read_text())}
    seqj = json.loads((SW / 'sequence.json').read_text()); modes = {s['arrived']: (s['outskirt_diag'] or {}).get('placement_mode', 'none') for s in seqj['steps']}
    far = [k for k in SEQ if modes.get(k, '').startswith('outskirt')]
    from adds import INFO
    fnames = [fb[i] for i in range(len(fb))] + [INFO[k]['name'] for k in far]
    fams = B.family_records(fam, fnames, cl_rec, cq, cr, ccl, int(fam.max()) + 1)
    base_rec = np.fromfile(HEX / BASE_NAME / 'cells.bin', X.REC); assert len(base_rec) == nb_cells
    rep_from = (nb_cells, base_rec['rep_ref'], np.c_[base_rec['cr'], base_rec['cg'], base_rec['cb']], base_rec['packing'])
    stores = [monet_store()] + [add_store(i, k) for i, k in enumerate(SEQ, start=1)]
    counts = [nb] + [a['b'] - a['a'] for a in arr]
    nm = {k: ('island' if modes.get(k) == 'outskirt_new_island' else 'beside an earlier island' if modes.get(k) == 'outskirt_paired' else 'docked') for k in SEQ}
    X.write_bundle(SURG_NAME, cq, cr, ccl, order, starts, pos, ref, coll, has, coll_table(keys, counts, nm), cl_rec, fams, stores,
                   scores=dict(update=json.loads((LW / 'stress.json').read_text()) if (LW / 'stress.json').exists() else None,
                               end=json.loads((SW / 'score-end.json').read_text()) if (SW / 'score-end.json').exists() else None),
                   built=dict(command='pipeline/world104/world.py bundle-surgery', sequence=list(SEQ)), base_rows=nb, rep_from=rep_from,
                   title=f'MONET 103.6M plus {(n_all - nb) / 1e6:.1f}M from {len(SEQ)} collections',
                   readme=f'{BASE_NAME} plus {n_all - nb:,} arriving pictures from {len(SEQ)} collections, added one by one by local surgery (round 6 '
                          f'frozen settings in the plane): arrivals whose nearest centroid existed join that cell; new centroids are new cells in new '
                          f'clusters, laid out like the base and moved to the nearest place with water around them. Base cells unchanged apart from '
                          f'count and flags. One family per far-novel collection. Thumbnails of the arrivals: `/hunt-lab/data/hexmap/world104/thumbs/`.')


def cmd_verify():
    a = np.fromfile(HEX / BASE_NAME / 'cells.bin', X.REC); s = np.fromfile(HEX / SURG_NAME / 'cells.bin', X.REC); nb = len(a); s0 = s[:nb]
    ia = np.fromfile(HEX / BASE_NAME / 'members.idx', '<u8').astype(np.int64); is_ = np.fromfile(HEX / SURG_NAME / 'members.idx', '<u8').astype(np.int64)
    ma = np.memmap(HEX / BASE_NAME / 'members.bin', X.MEM, 'r'); ms = np.memmap(HEX / SURG_NAME / 'members.bin', X.MEM, 'r')
    joined = s0['count'] != a['count']; la = (ia[1:] - ia[:-1]) // 8
    # base members first and in the same order in every base cell: compare the base prefix of each cell, vectorised
    gidx = np.repeat(is_[:nb] // 8, la) + (np.arange(int(la.sum())) - np.repeat(np.r_[0, np.cumsum(la)[:-1]], la))
    same = np.array_equal(np.asarray(ma['ref']), np.asarray(ms['ref'][gidx])) and np.array_equal(np.asarray(ma['slot']), np.asarray(ms['slot'][gidx]))
    fields = {f: int((s0[f] != a[f]).sum()) for f in X.REC.names}
    other = {f: int((s0[f][~joined] != a[f][~joined]).sum()) for f in X.REC.names}
    rec = dict(base_cells=nb, same_q_r_cluster_rep_colour_packing=bool(all((s0[f] == a[f]).all() for f in ('q', 'r', 'cluster', 'rep_ref', 'cr', 'cg', 'cb', 'packing'))),
               base_members_identical_and_first=bool(same), cells_arrivals_joined=int(joined.sum()), fields_differing_all_base_cells=fields,
               fields_differing_in_cells_no_arrival_joined=other, bytes_identical_in_cells_no_arrival_joined=bool(np.array_equal(s0[~joined].tobytes(), a[~joined].tobytes())))
    # no new-cluster cell shares a hexagon with, or touches, a base cell; no two clusters touch anywhere
    key = lambda q, r: (q.astype(np.int64) + 40000) * 100000 + (r.astype(np.int64) + 40000)
    kb = np.sort(key(a['q'], a['r'])); new = s[nb:]; hits = 0
    for dq, dr in np.r_[[[0, 0]], H.NB]:
        k2 = key(new['q'] + dq, new['r'] + dr); p = np.minimum(np.searchsorted(kb, k2), len(kb) - 1); hits += int((kb[p] == k2).sum())
    chk = H.territory_checks(s['q'].astype(np.int64), s['r'].astype(np.int64), s['cluster'].astype(np.int64))
    rec.update(new_cells_on_or_touching_base_cells=hits, duplicate_hexagons=int(len(s) - len(np.unique(key(s['q'], s['r'])))), **chk)
    jdump(LW / 'verify.json', rec); log('verify', json.dumps(rec))


if __name__ == '__main__':
    {'bundle-base': cmd_bundle_base, 'measure-base': cmd_measure_base, 'layout-surgery': cmd_layout_surgery, 'bundle-surgery': cmd_bundle_surgery,
     'verify': cmd_verify}[sys.argv[1]]()
