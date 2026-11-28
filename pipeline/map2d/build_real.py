"""monet2d-base and monet2d-surgery-r6 bundles from the latent-basemap map2d run.

  PY=/data2/latent-basemap-research/ruler-20261109/env/oct/bin/python
  $PY build_real.py frame   <cand>     the shared frame (base map + outskirts ring), work/frame-<cand>.json
  $PY build_real.py base    <cand>     /data2/hunt-lab/map2d/monet2d-base/
  $PY build_real.py surgery <cand>     /data2/hunt-lab/map2d/monet2d-surgery-r6/
  $PY build_real.py verify             base rows: same positions and same cells in both bundles

Inputs: /data2/hunt-lab/map2d/work/base/<cand>/ (latent-basemap experiments/map2d_20261128/base2d.py) and
/data2/hunt-lab/map2d/work/surgery/<cand>/ (surgery2d.py).
Frame: centred on the mass-weighted centre of the base rooms; half side = max(base extent, R_out + 12) * 1.02, where
R_out = 95th percentile room distance + 5.0 is the round 6 outskirts radius, so islands fit and base cells never move.
"""
import json, sys, time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bundle import Rows, single_ref, write_bundle, log, Q  # noqa: E402
from clusters import carry_names, cluster_table  # noqa: E402
from common import (OUT, WORK, E3, FORWARD_SEQ, SURGWORLD3D, SURGWORK3D, R6_END, collections_table, monet_refs, monet_store,  # noqa: E402
                    arrival_store, names3d_base, to_unit)

MAXD = int(__import__('os').environ.get('MAP2D_MAXD', '13'))


def frame(cand):
    b = WORK / 'base' / cand; rz = np.load(b / 'rooms.npz'); pos = np.load(b / 'pos.f32.npy', mmap_mode='r')
    com = np.average(rz['rcen'], axis=0, weights=np.maximum(rz['rmass'], 1.0))
    r_out = float(np.percentile(np.linalg.norm(rz['rcen'] - com, axis=1), 95)) + 5.0
    ext = 0.0
    for a in range(0, len(pos), 1 << 22):
        ext = max(ext, float(np.abs(np.asarray(pos[a:a + (1 << 22)], np.float64) - com).max()))
    half = max(ext, r_out + 12.0) * 1.02           # ring + a paired island docked outside it (2.8 + 2.8 + 2.2) + its spread
    fr = dict(centre=[float(com[0]), float(com[1])], side=2 * half, margin_rule='half = max(base extent, R_out + 12) * 1.02 (outskirts ring + room for an island docked beside an island)',
              base_extent=ext, r_out=r_out, cand=cand, note='unit = (p - centre) / side + 0.5; x right, y down = map axis 1')
    (WORK / f'frame-{cand}.json').write_text(json.dumps(fr, indent=1)); log('frame', fr); return fr


def base_scores(cand):
    s2 = json.loads((WORK / 'base' / cand / 'summary.json').read_text())
    s3 = json.loads((WORK / 'base' / '3d' / 'summary.json').read_text())
    others = {c: json.loads((WORK / 'base' / c / 'summary.json').read_text())['score_old'] for c in ('umap15', 'umap50', 'umap15md8')
              if (WORK / 'base' / c / 'summary.json').exists()}
    return dict(queries='t0_monet19m/q_old (1,536) against truth_t0 (exact top 0.1%, 19,334)', chosen=cand, map2d=s2['score_old'],
                map3d_cpu=s3['cpu_ckdtree'], map3d_recorded=s3['gpu_recorded'], candidates=others)


def label3d_base():
    l3, names = names3d_base(); return np.asarray(l3), names


def cmd_base(cand):
    t0 = time.monotonic(); name = 'monet2d-base'; fr = json.loads((WORK / f'frame-{cand}.json').read_text())
    b = WORK / 'base' / cand
    U = to_unit(np.load(b / 'pos.f32.npy').astype(np.float64), fr)
    lab = np.load(b / 'row_room.i32.npy').astype(np.int64); K = int(lab.max()) + 1
    ref = monet_refs(); coll = np.zeros(len(U), np.uint8)
    l3, names3 = label3d_base()
    names, best, share = carry_names(lab, l3, names3, K)
    recs, cst = cluster_table(U, lab, ref, coll, ['monet'], names, [f'3d:world-monet-v1-e3dbal-flat:{x}' for x in best], share, ['base'] * K, K)
    np.save(WORK / f'base-names-{cand}.npy', np.c_[best, share])
    rows = Rows(xy=U, ref=ref, coll=coll, cluster=lab.astype(np.uint16), new_cluster=np.zeros(K, bool))
    scores = dict(**base_scores(cand), clusters=cst)
    man, T = write_bundle(OUT / name, rows, recs, collections_table(['monet'], [len(U)]), [monet_store()], name=name, leaf_max=64,
                          max_depth=MAXD, scores=scores, frame=fr,
                          built=dict(command=f'pipeline/map2d/build_real.py base {cand}', placement='latent-basemap experiments/map2d_20261128/base2d.py place ' + cand),
                          readme_extra=f'MONET 19,334,153 rows in 2D: top layout {cand} of the 2^15 centroids, 2^18 and rows chained '
                                       'exactly as the 3D t0_monet19m map; {K:,} clusters cut by k-means on the 2^18 placement centroids '
                                       '(~10,000 rows each); names carried from the 3D rooms of world-monet-v1-e3dbal-flat by row overlap.')
    np.save(WORK / 'base-unit.f64.npy', U)
    log(f'base bundle {time.monotonic() - t0:.0f}s')


def cmd_surgery(cand):
    t0 = time.monotonic(); name = 'monet2d-surgery-r6'; fr = json.loads((WORK / f'frame-{cand}.json').read_text())
    b = WORK / 'base' / cand; s = WORK / 'surgery' / cand
    am = json.loads((s / 'arrival_manifest.json').read_text()); N0 = am['n_monet_rows']; n_r0 = am['n_monet_rooms']; K = am['n_total_rooms']
    P = np.concatenate([np.load(b / 'pos.f32.npy'), np.load(s / 'pos_arrivals.f32.npy')]).astype(np.float64)
    U = to_unit(P, fr)
    lab = np.concatenate([np.load(b / 'row_room.i32.npy'), np.load(s / 'row_room_arrivals.i32.npy')]).astype(np.int64)
    n_arr = len(P) - N0
    coll = np.zeros(len(P), np.uint8); ref = np.empty(len(P), np.uint32); ref[:N0] = monet_refs()
    keys = ['monet'] + list(FORWARD_SEQ); counts = [N0]
    (OUT / name / 'thumbs').mkdir(parents=True, exist_ok=True)
    off = np.load(SURGWORK3D / 'ref-off.u32.npy').astype(np.uint64); ln = np.load(SURGWORK3D / 'ref-len.u16.npy').astype(np.uint64)
    stores = [monet_store()]
    for i, k in enumerate(FORWARD_SEQ, start=1):
        a, e = am['arrived_slices'][k]; coll[a:e] = i; ref[a:e] = single_ref(i, np.arange(e - a)); counts.append(e - a)
        o = off[a - N0:e - N0]; l = ln[a - N0:e - N0]; assert (o[1:] == o[:-1] + l[:-1]).all()
        np.r_[o, o[-1] + l[-1]].astype('<u8').tofile(OUT / name / 'thumbs' / f'{k}.offsets.u64'); stores.append(arrival_store(i, k, name))
    nf = {k: ('near' if m == 'interior_1c' else 'far') for k, m in am['placement_modes'].items()}
    # names: base clusters exactly as the base bundle; new clusters from the 3D surgery world's rooms by row overlap
    bn = np.load(WORK / f'base-names-{cand}.npy'); top3 = json.loads((SURGWORLD3D / 'top.json').read_text())['clusters']
    names3 = {int(c['id']): c['label'] for c in top3}
    c0_3d = np.load(R6_END / 'c0_arrivals.i32.npy'); rr_3d = np.load(R6_END / 'row_room_arrivals.i32.npy')
    node_l2 = np.load(E3 / 'node-l2.npy'); K0 = 262144
    l3_arr = np.where(rr_3d >= 1933, 1805 + (rr_3d - 1933), node_l2[np.minimum(c0_3d, K0 - 1)]).astype(np.int64)
    l3_arr[(rr_3d < 1933) & (c0_3d >= K0)] = -1
    l3 = np.concatenate([np.load(E3 / 'l2.i32.npy'), l3_arr]); l3 = np.where(l3 < 0, len(names3), l3); names3[len(names3)] = 'unnamed'
    names, best, share = carry_names(lab, l3, names3, K)
    for k in range(n_r0):                         # base clusters keep the base bundle's name and overlap (base rows only)
        best[k] = int(bn[k, 0]); share[k] = bn[k, 1]; names[k] = names3[int(best[k])]
    has_arr = np.bincount(lab[N0:], minlength=K) > 0
    state = ['new' if k >= n_r0 else ('joined' if has_arr[k] else 'base') for k in range(K)]
    recs, cst = cluster_table(U, lab, ref, coll, keys, names, [f'3d:surgery-r6-e3dbal-flat:{x}' for x in best], share, state, K)
    srec = json.loads((s / 'sequence_forward_2d.json').read_text())
    r3 = json.loads((R6_END.parent / 'sequence_forward_r6.json').read_text())
    scores = dict(base=base_scores(cand), surgery_2d=srec['end_scores_by_dataset'], surgery_3d=r3['end_scores_by_dataset'],
                  per_collection_2d=srec['per_collection'], placement_modes=am['placement_modes'],
                  per_collection_3d={st['arrived']: dict(new_centroid_share=st['arrival_meta']['new_centroid_share'], mode=st['outskirt_diag']['placement_mode'])
                                     for st in r3['steps']}, clusters=cst)
    rows = Rows(xy=U, ref=ref, coll=coll, cluster=lab.astype(np.uint16), new_cluster=np.array([st == 'new' for st in state]))
    write_bundle(OUT / name, rows, recs, collections_table(keys, counts, nf), stores, name=name, leaf_max=64, max_depth=MAXD, scores=scores,
                 frame=fr, built=dict(command=f'pipeline/map2d/build_real.py surgery {cand}', surgery='latent-basemap experiments/map2d_20261128/surgery2d.py ' + cand),
                 readme_extra=f'monet2d-base plus the seven round 6 arrivals ({n_arr:,} rows, {K - n_r0} new clusters), placed by the round 6 '
                              'frozen settings translated to the plane (surgery2d.py). No base row moved; same frame as monet2d-base, so '
                              'base rows sit in the same cells. Arrival thumbnails are the 3D surgery world\'s 256 px blobs.')
    np.save(WORK / 'surgery-unit.f64.npy', U)
    log(f'surgery bundle {time.monotonic() - t0:.0f}s')


def cmd_verify():
    """Read both bundles' leaves.bin back and compare every base row's cell at max depth and its position inside it."""
    out = {}
    def load(name):
        man = json.loads((OUT / name / 'manifest.json').read_text())
        rec = np.fromfile(OUT / name / 'leaves.bin', dtype=[('ref', '<u4'), ('x', '<u2'), ('y', '<u2'), ('coll', 'u1'), ('res', 'u1'), ('cluster', '<u2')])
        keys = np.fromfile(OUT / name / 'leaves.keys.u64', '<u8'); idx = np.fromfile(OUT / name / 'leaves.idx', '<u8') // 12
        from bundle import demorton
        d = (keys >> np.uint64(56)).astype(np.int64); mk = keys & np.uint64((1 << 56) - 1); lx, ly = demorton(mk)
        cnt = np.diff(idx.astype(np.int64)); D = np.repeat(d, cnt); X = np.repeat(lx.astype(np.int64), cnt); Y = np.repeat(ly.astype(np.int64), cnt)
        # absolute position in units of 2^-(max_depth+16)
        M = man['max_depth']; sh = M - D
        ax = (X << (sh + 16)) + (rec['x'].astype(np.int64) << sh); ay = (Y << (sh + 16)) + (rec['y'].astype(np.int64) << sh)
        base = rec['coll'] == 0; o = np.argsort(rec['ref'][base], kind='stable')
        return man, rec['ref'][base][o], ax[base][o], ay[base][o], D[base][o]
    m1, r1, x1, y1, d1 = load('monet2d-base'); m2, r2, x2, y2, d2 = load('monet2d-surgery-r6')
    assert m1['max_depth'] == m2['max_depth'] and m1['frame'] == m2['frame']
    same_refs = bool(np.array_equal(r1, r2))
    M = m1['max_depth']; dm = np.minimum(d1, d2) if same_refs else None
    def cell(a, d):
        return a >> (M + 16 - d)
    eq_depth = (d1 == d2) if same_refs else None
    out = dict(base_rows=int(len(r1)), refs_identical=same_refs, unique_refs=int(len(np.unique(r1))),
               cells_identical_at_common_depth=bool(same_refs and np.array_equal(cell(x1, dm), cell(x2, dm)) and np.array_equal(cell(y1, dm), cell(y2, dm))),
               offsets_identical_where_same_leaf_depth=bool(same_refs and np.array_equal(x1[eq_depth], x2[eq_depth]) and np.array_equal(y1[eq_depth], y2[eq_depth])),
               rows_with_same_leaf_depth=int(eq_depth.sum()) if same_refs else None,
               unit_positions_bitwise_identical=bool(np.array_equal(np.load(WORK / 'base-unit.f64.npy'), np.load(WORK / 'surgery-unit.f64.npy', mmap_mode='r')[:len(r1)])),
               note='cells compared at the shallower of the two leaf depths (exact from leaves.bin), offsets compared where the leaf '
                    'depth is the same; plus the unit-square positions both bundles were built from, bitwise.')
    (Path(__file__).resolve().parents[2] / 'studies' / 'map2d' / 'verify-base-cells.json').write_text(json.dumps(out, indent=1)); log('verify', out)


if __name__ == '__main__':
    cmd = sys.argv[1]
    {'frame': lambda: frame(sys.argv[2]), 'base': lambda: cmd_base(sys.argv[2]), 'surgery': lambda: cmd_surgery(sys.argv[2]), 'verify': cmd_verify}[cmd]()
