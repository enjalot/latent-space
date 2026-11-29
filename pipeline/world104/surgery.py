"""Local surgery on the 2D 104M map: the arriving collections added one by one with the round 6 frozen settings,
translated to the plane exactly as research/campaigns/2026-11_recipe/map2d_20261128/surgery2d.py did at 19.3M.

  $PY surgery.py run           every collection in SEQ, resumable per step (work/surgery/step-<i>-<key>.npz)
  $PY surgery.py rooms         per collection, the frozen display balance of its new rooms (new clusters)
  $PY surgery.py truth         GPU: exact top 0.1% over base + arrivals for 1,024 MONET queries (of the build's 4,096)
                               and 1,024 per collection (rng 2026 per collection, as round 6)
  $PY surgery.py score         GPU: wider score + B15 per collection at the end of the sequence (basemap.recipe.score)

What is the recipe (basemap.recipe.update.apply_arrival, GPU) and what is 2D (as surgery2d.py):
- positions are 2D carried as 3D with z = 0; z is asserted to stay 0 after every step;
- place_coarse_outskirts is replaced, in this process only, by the plane version below (ring of 256 directions instead
  of a Fibonacci shell, 2D PCA island layout, docking beside a prior island over the outward half-plane);
- the finest level is the 104M build's 2^20 (1,048,576 centroids), the coarsest its 2^15 (rule 1c starts from W15);
- rooms (the spheres new anchors keep out of) are the base's ~10,000-row rooms (base.py rooms) plus each arrival's new
  rooms (max(4, round(new rows / 10,000)) by mass-weighted k-means, seed*100 + step); no spacing (the map stays flat);
- rad_cur is zeros: the frozen fit_all mode never reads it (it is only carried along);
- seed 0 for every arrival, emeans_epochs 5, as round 6.
"""
from __future__ import annotations

import json, os, pickle, sys, time
from pathlib import Path
from typing import Any

os.environ.setdefault('OMP_NUM_THREADS', '20')
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from w104 import N, WORK, FROZEN, log, jdump, Pop, lease  # noqa: E402

SW = WORK / 'surgery'; SW.mkdir(parents=True, exist_ok=True); BW = WORK / 'base'; A = WORK / 'adds'
SEQ = tuple(os.environ.get('W104_SEQ', 'bl,rxrx1,nct_crc,rxrx3,prelinger,gz2,nih_cxr,places365,quickdraw').split(','))
THREADS = int(os.environ.get('W104_THREADS', '20'))


def pad3(W):
    W = np.asarray(W, np.float64); return np.c_[W[:, :2], np.zeros(len(W))]


def _lease(tag):
    return lease(tag, need_mib=9000)


# ------------------------------------------------------------------ the plane version of place_coarse_outskirts (surgery2d.py)
def _ring(m=256):
    a = (np.arange(m) + 0.5) * 2 * np.pi / m; return np.c_[np.cos(a), np.sin(a), np.zeros(m)]


def _local_2d_pca_layout(C_nc, target_nn=0.55, rad_min=1.0, rad_max=2.8):
    k = len(C_nc)
    if k == 1:
        return np.zeros((1, 3)), rad_min
    Cc = np.asarray(C_nc, np.float64) - np.asarray(C_nc, np.float64).mean(0, keepdims=True)
    U, S, _ = np.linalg.svd(Cc, full_matrices=False)
    d_use = min(2, U.shape[1]); pts = np.zeros((k, 3)); pts[:, :d_use] = U[:, :d_use] * S[:d_use]
    for ax in range(d_use):
        i = int(np.argmax(np.abs(pts[:, ax])))
        if pts[i, ax] < 0:
            pts[:, ax] *= -1.0
    pts -= pts.mean(0, keepdims=True)
    dm = np.linalg.norm(pts[:, None] - pts[None], axis=2); np.fill_diagonal(dm, np.inf); nn1 = float(np.median(dm.min(1)))
    if nn1 < 1e-9:
        return _ring(k) * rad_min, rad_min
    pts *= target_nn / nn1; r90 = float(np.percentile(np.linalg.norm(pts, axis=1), 90))
    if r90 > rad_max:
        pts *= rad_max / r90; r90 = rad_max
    elif r90 < rad_min:
        pts *= rad_min / max(r90, 1e-6); r90 = rad_min
    return pts, r90


def _rot2d(src, tgt):
    if len(src) < 3:
        return np.eye(3)
    A_ = src[:, :2] - src[:, :2].mean(0); B_ = tgt[:, :2] - tgt[:, :2].mean(0)
    if np.linalg.norm(A_) < 1e-9 or np.linalg.norm(B_) < 1e-9:
        return np.eye(3)
    U, _, Vt = np.linalg.svd(A_.T @ B_); d = np.sign(np.linalg.det(Vt.T @ U.T))
    R = np.eye(3); R[:2, :2] = Vt.T @ np.diag([1.0, d]) @ U.T; return R


def place_coarse_outskirts_2d(C_nc, par_nc_c15, sim_nc_c15, W15_t0, obs_cen, obs_rad, rcen_t0, rrad_t0, rmass_t0,
                              prior_outskirt_islands, frozen, tag=''):
    """surgery2d.py place_coarse_outskirts_2d, unchanged (start_1c and push_outside_spheres from basemap.recipe)."""
    from basemap.recipe.update import start_1c as _start_1c
    from basemap.recipe.rooms import push_outside_spheres
    far_ratio_thr = float(frozen['far_novel_ratio_thr']); pair_prev_thr = float(frozen['outskirt_pair_prev_ratio_thr'])
    shell_pct = float(frozen['outskirt_shell_pct']); shell_margin = float(frozen['outskirt_shell_margin'])
    t0_clearance = float(frozen['outskirt_t0_clearance']); target_nn = float(frozen['outskirt_target_nn'])
    rad_min, rad_max = map(float, frozen['outskirt_radius_clamp'])
    k_nc = len(C_nc)
    d1_t0 = np.sqrt(np.maximum(2.0 - 2.0 * sim_nc_c15[:, 0].astype(np.float64), 0.0))
    d15_t0 = np.sqrt(np.maximum(2.0 - 2.0 * sim_nc_c15.astype(np.float64), 0.0)).mean(axis=1)
    if k_nc > 1:
        S_int = np.asarray(C_nc, np.float32) @ np.asarray(C_nc, np.float32).T; np.fill_diagonal(S_int, -1.0)
        int_top1 = S_int.max(1).astype(np.float64); d_int = np.sqrt(np.maximum(2.0 - 2.0 * int_top1, 1e-6))
        far_ratio = float(np.median(d15_t0 / d_int)); d1_over_dint = float(np.median(d1_t0 / d_int))
    else:
        int_top1 = np.zeros(k_nc); far_ratio = 0.0; d1_over_dint = 0.0
    diag: dict[str, Any] = {'k_nc': int(k_nc), 'far_ratio_d15_over_d_int': round(far_ratio, 3), 'd1_t0_over_d_int': round(d1_over_dint, 3),
                            'prior_island_ratios': {}}
    W_1c = _start_1c(sim_nc_c15, par_nc_c15, W15_t0)
    if far_ratio < far_ratio_thr:
        W_nc, n_pushed = push_outside_spheres(W_1c, obs_cen, obs_rad, margin=1.2)
        diag.update(placement_mode='interior_1c', paired_with=None, pushed_count=int(n_pushed),
                    landing_center=[round(float(x), 3) for x in W_nc.mean(0)[:2]])
        return W_nc, diag
    com = np.average(rcen_t0, axis=0, weights=np.maximum(rmass_t0, 1.0))
    r_shell = float(np.percentile(np.linalg.norm(rcen_t0 - com, axis=1), shell_pct)); R_out = r_shell + shell_margin
    best_isl = None; best_ratio = float('inf'); best_cos = -1.0
    for isl in prior_outskirt_islands:
        top1_p = (np.asarray(C_nc, np.float32) @ np.asarray(isl['C_nc'], np.float32).T).max(1).astype(np.float64)
        rat = float(np.median(np.sqrt(np.maximum(2.0 - 2.0 * top1_p, 0.0)) / np.maximum(d1_t0, 1e-6)))
        diag['prior_island_ratios'][isl['tag']] = {'cos_med': round(float(np.median(top1_p)), 4), 'd1_prev_over_d1_t0': round(rat, 3)}
        if rat < best_ratio:
            best_ratio, best_cos, best_isl = rat, float(np.median(top1_p)), isl
    local, isl_rad = _local_2d_pca_layout(C_nc, target_nn, rad_min, rad_max)
    if best_isl is not None and best_ratio < pair_prev_thr:
        S_p = np.asarray(C_nc, np.float32) @ np.asarray(best_isl['C_nc'], np.float32).T
        k_p = min(15, len(best_isl['C_nc'])); par_p = np.argpartition(-S_p, kth=k_p - 1, axis=1)[:, :k_p]
        W_proj = _start_1c(np.take_along_axis(S_p, par_p, axis=1), par_p, best_isl['W_nc'])
        local_rot = local @ _rot2d(local, W_proj).T
        base_c = best_isl['center']; u = base_c - com; u /= max(float(np.linalg.norm(u)), 1e-9)
        t = np.array([-u[1], u[0], 0.0])
        dock = float(best_isl['radius']) + isl_rad + 2.2; best_dock = None; best_clear = -1e9
        for a in np.linspace(0.0, np.pi, 36):          # outward half-plane around the matched island
            v = np.cos(a) * t + np.sin(a) * u
            cand = base_c + dock * v
            cl = float((np.linalg.norm(obs_cen - cand[None], axis=1) - obs_rad).min())
            if cl > best_clear:
                best_clear, best_dock = cl, cand
        W_nc, n_pushed = push_outside_spheres(best_dock[None] + local_rot, obs_cen, obs_rad, margin=1.5)
        prior_outskirt_islands.append(dict(tag=tag, C_nc=np.asarray(C_nc, np.float32).copy(), W_nc=W_nc.copy(), center=W_nc.mean(0).copy(),
                                           radius=float(isl_rad), paired_with=best_isl['tag']))
        diag.update(placement_mode='outskirt_paired', paired_with=best_isl['tag'], best_prev_cos=round(best_cos, 4),
                    best_prev_ratio=round(best_ratio, 3), island_radius=round(isl_rad, 3), dock_clearance=round(best_clear, 3),
                    pushed_count=int(n_pushed), landing_center=[round(float(x), 3) for x in W_nc.mean(0)[:2]],
                    dist_to_com=round(float(np.linalg.norm(W_nc.mean(0) - com)), 2))
        return W_nc, diag
    U = _ring(256); cands = com[None] + R_out * U
    t0_clear = np.array([float((np.linalg.norm(rcen_t0 - c, axis=1) - rrad_t0).min()) for c in cands])
    valid = t0_clear >= t0_clearance
    if not valid.any():
        valid = t0_clear >= float(np.percentile(t0_clear, 75))
    pv = W_1c.mean(0) - com; pn = float(np.linalg.norm(pv)); u_pref = pv / pn if pn > 1e-6 else np.array([-0.7071, -0.7071, 0.0])
    align = U @ u_pref
    if not prior_outskirt_islands:
        sc = np.where(valid, 0.70 * align + 0.30 * np.minimum(t0_clear, 10.0) / 10.0, -1e9)
    else:
        pc = np.array([i['center'] for i in prior_outskirt_islands])
        dp = np.linalg.norm(cands[:, None] - pc[None], axis=2).min(1)
        sc = np.where(valid, dp / R_out + 0.12 * align + 0.08 * np.minimum(t0_clear, 10.0) / 10.0, -1e9)
    b = int(np.argmax(sc))
    W_nc, n_pushed = push_outside_spheres(cands[b][None] + local, obs_cen, obs_rad, margin=1.5)
    prior_outskirt_islands.append(dict(tag=tag, C_nc=np.asarray(C_nc, np.float32).copy(), W_nc=W_nc.copy(), center=W_nc.mean(0).copy(),
                                       radius=float(isl_rad), paired_with=None))
    diag.update(placement_mode='outskirt_new_island', paired_with=None, best_prev_ratio=(round(best_ratio, 3) if best_isl else None),
                island_radius=round(isl_rad, 3), t0_surface_clearance=round(float(t0_clear[b]), 3), pushed_count=int(n_pushed),
                landing_center=[round(float(x), 3) for x in W_nc.mean(0)[:2]], dist_to_com=round(float(np.linalg.norm(W_nc.mean(0) - com)), 2),
                r_shell_p95=round(r_shell, 2), r_out_target=round(R_out, 2))
    return W_nc, diag


# ------------------------------------------------------------------ the sequence
def cent(l):
    return np.load(N / 'levels' / str(l) / 'centroids.npy', mmap_mode='r')


def cmd_run():
    import torch
    from basemap.recipe import update as UPD
    from basemap.recipe.config import load_update_settings
    from basemap.recipe.rooms import cut_rooms_kmeans, room_stats
    torch.set_num_threads(THREADS); UPD.place_coarse_outskirts = place_coarse_outskirts_2d     # this process only
    frozen, sha = load_update_settings(FROZEN, strict=True); target_room_size = int(frozen['target_room_size'])
    C20 = np.ascontiguousarray(cent(20), np.float32); K0 = len(C20); C15 = np.ascontiguousarray(cent(15), np.float32)
    W20 = pad3(np.load(BW / 'w20.npy')); W15 = pad3(np.load(BW / 'w15.npy'))
    rz = np.load(BW / 'rooms.npz'); node_room0 = rz['node_room'].astype(np.int32); mass0 = rz['c20_mass'].astype(np.int64)
    rcen0 = pad3(rz['rcen']); rrad0 = rz['rrad']; rmass0 = rz['rmass']; n_r0 = len(rcen0)
    C_cur, W_cur, rad_cur = C20, W20, np.zeros(K0, np.float32); c_mass = mass0.copy(); node_room = node_room0.copy()
    rcen_obs, rrad_obs = rcen0.copy(), rrad0.copy(); islands: list = []; steps = []
    stop = int(os.environ.get('W104_STOP', len(SEQ)))
    for i, ds in enumerate(SEQ, start=1):
        if i > stop:
            log(f'stopping before step {i} ({ds}) as asked'); return
        f = SW / f'step-{i}-{ds}.npz'; ts = time.monotonic(); K_prev = len(C_cur); nr_prev = len(rcen_obs)
        if f.exists():
            z = np.load(f, allow_pickle=False); C_nf, W_nf = z['C_nf'], z['W_nf']; c0 = z['c0']
            islands = pickle.loads((SW / f'islands-{i}.pkl').read_bytes()); steps.append(json.loads((SW / f'step-{i}-{ds}.json').read_text()))
            log(f'step {i} {ds}: loaded')
        else:
            X = np.load(A / ds / 'pca768.f16.npy'); log(f'step {i} {ds}: {len(X):,} rows, {K_prev:,} centroids')
            a = UPD.apply_arrival(X_arr=X, C_cur=C_cur, W_cur=W_cur, rad_cur=rad_cur, C15_t0=C15, W15_t0=W15, obs_cen=rcen_obs, obs_rad=rrad_obs,
                                  frozen=frozen, cos1_p01=0.0, seed=0, tag=ds, emeans_epochs=5, device='cuda', lease=_lease, threads=THREADS,
                                  rcen_t0=rcen0, rrad_t0=rrad0, rmass_t0=rmass0, prior_outskirt_islands=islands)
            assert np.all(a['W_next'][:, 2] == 0) and np.all(a['pos_arr'][:, 2] == 0), 'left the plane'
            assert np.array_equal(a['W_next'][:K_prev], W_cur) and np.array_equal(a['C_next'][:K_prev], C_cur), 'existing centroids changed'
            C_nf = a['C_next'][K_prev:]; W_nf = a['W_next'][K_prev:]; c0 = a['I15_app'][:, 0].astype(np.int64)
            od = a['outskirt_diag']; rec = dict(step=i, arrived=ds, n=int(len(X)), arrival_meta=a['meta'], outskirt_diag=od, maj_side_stats=a['maj_side_stats'],
                                                timings=a['timings'], settings_sha256=sha)
            np.savez(f, C_nf=C_nf, W_nf=W_nf, c0=c0, pos=a['pos_arr'][:, :2].astype(np.float32), kept=a['kept_nov_mask'])
            (SW / f'islands-{i}.pkl').write_bytes(pickle.dumps(islands)); jdump(SW / f'step-{i}-{ds}.json', rec); steps.append(rec)
            log(f"step {i} {ds}: {od['placement_mode'] if od else 'no new centroids'} far_ratio={od['far_ratio_d15_over_d_int'] if od else None} "
                f"paired={od['paired_with'] if od else None} k_nf={a['meta']['k_nf_final']} new_share={a['meta']['new_centroid_share']} ({time.monotonic() - ts:.0f}s)")
            del a, X
        C_cur = np.concatenate([C_cur, C_nf]); W_cur = np.concatenate([W_cur, W_nf]); rad_cur = np.zeros(len(C_cur), np.float32)
        cm = np.zeros(len(C_cur), np.int64); cm[:K_prev] = c_mass; np.add.at(cm, c0, 1); c_mass = cm
        nr = np.full(len(C_cur), -1, np.int32); nr[:K_prev] = node_room
        if len(C_cur) > K_prev:
            kn = max(4, int(round(int(c_mass[K_prev:].sum()) / target_room_size)))
            nl, _ = cut_rooms_kmeans(W_cur[K_prev:], np.maximum(c_mass[K_prev:], 1), kn, seed=0 * 100 + i)
            nr[K_prev:] = nr_prev + nl; n_next = nr_prev + int(nl.max()) + 1
        else:
            n_next = nr_prev
        node_room = nr; _, rcen_obs, rrad_obs = room_stats(W_cur, c_mass, node_room, n_next)
        np.savez(SW / f'state-{i}.npz', node_room=node_room, c_mass=c_mass, K_prev=K_prev, n_rooms_prev=nr_prev, n_rooms=n_next)
    np.save(SW / 'C_new.f32.npy', C_cur[K0:]); np.save(SW / 'W_all.f64.npy', W_cur[:, :2])
    jdump(SW / 'sequence.json', dict(seq=list(SEQ), settings_file=str(FROZEN), settings_sha256=sha, K0=K0, K_end=int(len(C_cur)), n_rooms_base=n_r0,
                                     steps=steps, base_rows_unmoved=True, base_centroids_unmoved=True))
    log('sequence done', len(C_cur) - K0, 'new centroids')


def cmd_rooms():
    """Display clusters for the new centroids: per collection, the frozen balance (round 5) of its k-means rooms."""
    from basemap.recipe.config import load_update_settings
    from basemap.recipe.rooms import balance_new_rooms
    frozen, _ = load_update_settings(FROZEN, strict=True); W = np.load(SW / 'W_all.f64.npy'); K0 = len(cent(20))
    end = np.load(SW / f'state-{len(SEQ)}.npz'); node_room = end['node_room']; c_mass = end['c_mass']
    disp = np.full(len(W), -1, np.int64); cur = 0; info = {}
    for i, ds in enumerate(SEQ, start=1):
        s = np.load(SW / f'state-{i}.npz'); ra, rb = int(s['n_rooms_prev']), int(s['n_rooms']); c = np.flatnonzero((node_room >= ra) & (node_room < rb))
        if len(c) == 0:
            info[ds] = dict(new_clusters=0); continue
        nl, inf = balance_new_rooms((node_room[c] - ra).astype(np.int32), pad3(W[c]), c_mass[c].astype(np.float64), dwarf_min=int(frozen['new_room_balance_dwarf_min_rows']),
                                    giant_max=int(frozen['new_room_balance_giant_max_rows']), giant_part=int(frozen['new_room_balance_giant_part_rows']), seed=0 * 1000 + i * 17)
        disp[c] = cur + nl; k = int(nl.max()) + 1; info[ds] = dict(first=cur, end=cur + k, new_clusters=k, **inf); cur += k
    assert (disp[K0:] >= 0).all() and (disp[:K0] == -1).all()
    np.save(SW / 'new_cluster_of_centroid.i64.npy', disp[K0:]); jdump(SW / 'new-clusters.json', info); log('new clusters', cur, json.dumps(info))


# ------------------------------------------------------------------ truth and score
def queries():
    """(pos in the end map, collection index) of the scored queries: 1,024 of the build's 4,096 MONET queries
    (default_rng(2026).choice), and 1,024 per collection (default_rng(2026) choice per collection, as round 6)."""
    nb = len(np.load(N / 'rows.npy', mmap_mode='r')); qb = np.load(N / 'queries-pos.npy'); rng = np.random.default_rng(2026)
    qm = np.sort(rng.choice(qb, 1024, replace=False)); qp = [qm]; qd = [np.zeros(len(qm), np.int32)]; off = nb; sl = {}
    for i, ds in enumerate(SEQ, start=1):
        n = len(np.load(A / ds / 'pca768.f16.npy', mmap_mode='r')); sl[ds] = (off, off + n)
        ql = np.sort(rng.choice(n, min(1024, n), replace=False)); qp.append(off + ql); qd.append(np.full(len(ql), i, np.int32)); off += n
    return np.concatenate(qp).astype(np.int64), np.concatenate(qd), sl, off


def cmd_truth():
    import torch
    qpos, qds, sl, n_all = queries(); ntop = max(15, n_all // 1000); pop = Pop(); nb = pop.n
    Xa = {ds: np.load(A / ds / 'pca768.f16.npy', mmap_mode='r') for ds in SEQ}

    def vec(p):
        p = np.asarray(p); out = np.empty((len(p), 768), np.float32); m = p < nb
        if m.any():
            out[m] = pop[p[m]]
        for ds, (a, b) in sl.items():
            mm = (p >= a) & (p < b)
            if mm.any():
                out[mm] = Xa[ds][p[mm] - a]
        return out
    Q = vec(qpos); Q /= np.linalg.norm(Q, axis=1, keepdims=True)
    g = lease('truth', need_mib=22000); t = time.monotonic()
    try:
        torch.backends.cuda.matmul.allow_tf32 = False
        QB = 1024; nq = len(Q); Qt = torch.from_numpy(Q).cuda()
        bd = [torch.full((min(QB, nq - a), ntop + 1), -2.0, device='cuda') for a in range(0, nq, QB)]
        bi = [torch.zeros((min(QB, nq - a), ntop + 1), dtype=torch.int32, device='cuda') for a in range(0, nq, QB)]
        CH = 262144

        def chunks():
            for a in range(0, nb, CH):
                yield a, pop.read(a, min(nb, a + CH))
            for ds, (a0, b0) in sl.items():
                for a in range(a0, b0, CH):
                    yield a, np.asarray(Xa[ds][a - a0:min(b0, a + CH) - a0], np.float32)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as ex:
            it = chunks(); fut = ex.submit(next, it, None); k = 0
            while True:
                item = fut.result()
                if item is None:
                    break
                fut = ex.submit(next, it, None); a, x = item
                xt = torch.nn.functional.normalize(torch.from_numpy(x).cuda(), dim=1)
                for j in range(len(bd)):
                    s = Qt[j * QB:j * QB + len(bd[j])] @ xt.T
                    v, ix = torch.topk(torch.cat([bd[j], s], 1), ntop + 1, dim=1)
                    bi[j] = torch.where(ix < ntop + 1, torch.gather(bi[j], 1, ix.clamp(max=ntop)), (ix - (ntop + 1)).to(torch.int32) + a); bd[j] = v
                    del s, v, ix
                k += 1
                if k % 50 == 0:
                    log(f'truth {a:,}/{n_all:,} {time.monotonic() - t:.0f}s')
        ids = torch.cat(bi).cpu().numpy()
    finally:
        g.release()
    tt = np.empty((len(qpos), ntop), np.int32)
    for i in range(len(qpos)):
        r = ids[i][ids[i] != qpos[i]]; tt[i] = r[:ntop]
    np.save(SW / 'truth_end.i32.npy', tt); np.savez(SW / 'queries.npz', qpos=qpos, qds=qds)
    jdump(SW / 'truth.json', dict(queries=int(len(qpos)), ntop=int(ntop), n_all=int(n_all), seconds=round(time.monotonic() - t, 1), slices={k: list(map(int, v)) for k, v in sl.items()}))
    log('truth done', time.monotonic() - t)


def positions_end():
    """2D positions of every row of the end map: base rows (pos.f32.npy), then each collection in SEQ order."""
    P0 = np.load(BW / 'pos.f32.npy', mmap_mode='r'); parts = [np.load(SW / f'step-{i}-{ds}.npz')['pos'] for i, ds in enumerate(SEQ, start=1)]
    n = len(P0) + sum(len(p) for p in parts); out = np.zeros((n, 3), np.float32)
    for a in range(0, len(P0), 1 << 24):
        b = min(len(P0), a + (1 << 24)); out[a:b, :2] = P0[a:b]
    o = len(P0)
    for p in parts:
        out[o:o + len(p), :2] = p; o += len(p)
    return out


def cmd_score():
    from basemap.recipe.score import score_map, summarize
    z = np.load(SW / 'queries.npz'); qpos, qds = z['qpos'], z['qds']; tt = np.load(SW / 'truth_end.i32.npy', mmap_mode='r'); P = positions_end()
    g = lease('score-end', need_mib=12000)
    try:
        sc = score_map(P, qpos, tt)
    finally:
        g.release()
    keys = ['monet'] + list(SEQ); out = {k: summarize(sc, qds == i) for i, k in enumerate(keys)}
    np.savez(SW / 'score-end.npz', **sc); jdump(SW / 'score-end.json', out); log('scores', json.dumps(out))


if __name__ == '__main__':
    {'run': cmd_run, 'rooms': cmd_rooms, 'truth': cmd_truth, 'score': cmd_score}[sys.argv[1]]()
