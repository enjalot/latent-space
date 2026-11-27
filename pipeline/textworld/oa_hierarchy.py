"""OpenAlex naming hierarchy from existing artifacts (nothing new is clustered except tidy-up merges).

top   the s5b level-1 cut D-map-bal (139 containers; 3D k-means over 16,384 micro-cells with map-aware balance)
sub   s5b level 2 under it (2,002), then the minimum-size merge E3 recommends: a sub-container under 0.3 x the mean
      sub-container size joins the nearest centre (3D) in the same container, smallest first, into non-dwarfs only
fine  the 2^15 tree nodes of s4/tree (vector-space centroids), split where they cross a sub-container boundary; pieces
      under MINF works join the piece in the same sub-container whose mean vector is closest (cosine)

usage: oa_hierarchy.py build | text
"""
import glob, json, sys, time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import hier  # noqa: E402

R = Path('/data2/latent-basemap-research'); OAS = R / 'openalex-search-20261122'; S5B = OAS / 's5b'; Q19 = R / 'ruler-20261109/i/q19'; QC = R / 'ruler-20261109/q25/openalex-chain'
CENT20 = R / 'ruler-20261109/g/t2/openalex/emeans-k1048576-n6000000/centroids.npy'; META = Path('/data/openalex-denseon/20261012T073823Z/candidate-pool/metadata')
OUT = hier.ROOT / 'openalex' / 'hierarchy'; CUT = 'D-map-bal'; K20 = 1 << 20; MINF = 100


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    fine20 = np.ascontiguousarray(np.load(Q19 / 'top15-k20.i32.npy', mmap_mode='r')[:, 0]).astype(np.int64); N = len(fine20); mass = np.bincount(fine20, minlength=K20).astype(np.float64); live = mass > 0
    p18 = np.load(QC / 'par-20-18.i32.npy', mmap_mode='r')[:, 0].astype(np.int64); p15 = np.load(QC / 'par-18-15.i32.npy', mmap_mode='r')[:, 0].astype(np.int64); t15 = p15[p18]
    top = np.load(S5B / f'l1-{CUT}.nodes.npy').astype(np.int64); sub = np.load(S5B / f'l2-{CUT}.nodes.npy').astype(np.int64); W = np.load(QC / 'world-k20.npy').astype(np.float64)
    # --- sub-container minimum-size merge (node level, mass-weighted centres in the chain's world frame) ---
    ks = int(sub.max()) + 1; sm = np.bincount(sub, weights=mass, minlength=ks); sc = np.stack([np.bincount(sub, weights=W[:, j] * mass, minlength=ks) for j in range(3)], 1) / np.maximum(sm, 1)[:, None]
    stop = np.zeros(ks, np.int64); stop[sub[live]] = top[live]; thr = 0.3 * sm[sm > 0].mean(); dwarf = (sm < thr) & (sm > 0); remap = np.arange(ks); merged = 0; kept = 0
    for s in np.flatnonzero(dwarf)[np.argsort(sm[dwarf])]:
        cand = np.flatnonzero((stop == stop[s]) & ~dwarf & (sm > 0))
        if not len(cand):
            kept += 1; continue
        remap[s] = cand[np.argmin(((sc[cand] - sc[s]) ** 2).sum(1))]; merged += 1
    sub = remap[sub]; sub[~live] = -1; log(f'sub merge: threshold {thr:.0f} works, {merged} merged, {kept} dwarfs kept (container of dwarfs only)')
    # --- fine: 2^15 tree nodes split at sub boundaries ---
    nest_before = _nest(t15[live], sub[live], mass[live])
    key = t15 * (ks + 1) + sub; u, piece = np.unique(key[live], return_inverse=True); kp = len(u); pl = np.full(K20, -1, np.int64); pl[live] = piece
    psub = (u % (ks + 1)).astype(np.int64); pm = np.bincount(piece, weights=mass[live], minlength=kp)
    log('loading 2^20 centroids'); V = hier.unit(np.load(CENT20)); gsum = (V * mass[:, None].astype(np.float32)).sum(0, dtype=np.float64); gmean = gsum / mass.sum(); log('cone: norm of the mass-weighted mean of unit centroids', round(float(np.linalg.norm(gmean)), 4))
    lv = np.flatnonzero(live); S = hier.groupsum(piece, V[lv], kp, mass[lv]); U = hier.unit(S)
    frag = pm < MINF; pmap = np.arange(kp); nfrag = int(frag.sum()); o = np.argsort(psub, kind='stable'); st = np.searchsorted(psub[o], np.arange(ks + 1))
    for s in np.unique(psub[frag]):
        mem = o[st[s]:st[s + 1]]; f = mem[frag[mem]]; big = mem[~frag[mem]]
        if not len(big):
            big = mem[[np.argmax(pm[mem])]]; f = f[f != big[0]]
        if len(f):
            pmap[f] = big[np.argmax(U[f] @ U[big].T, 1)]
    piece2 = np.unique(pmap, return_inverse=True)[1]; kf = int(piece2.max()) + 1; nodefine = np.full(K20, -1, np.int64); nodefine[live] = piece2[piece]
    S2 = np.zeros((kf, S.shape[1])); np.add.at(S2, piece2, S); fine_sub = np.zeros(kf, np.int64); fine_sub[piece2] = psub
    used = np.unique(fine_sub); sidx = np.full(ks, -1, np.int64); sidx[used] = np.arange(len(used)); fine_sub = sidx[fine_sub]; sub_top = stop[used]
    row_fine = nodefine[fine20]; assert row_fine.min() >= 0
    row_fine, fine_sub, sub_top, fo, so = hier.renumber(row_fine, fine_sub, sub_top); S2 = S2[fo]
    # cohesion: mass-weighted cosine of each 2^20 centroid to its fine mean, against the unsplit 2^15 tree nodes
    newf = np.empty(kf, np.int64); newf[fo] = np.arange(kf); nf = newf[nodefine[lv]]; coh = float(((V[lv] * hier.unit(S2)[nf]).sum(1) * mass[lv]).sum() / mass.sum())
    S15 = hier.groupsum(t15[lv], V[lv], 1 << 15, mass[lv]); coh15 = float(((V[lv] * hier.unit(S15)[t15[lv]]).sum(1) * mass[lv]).sum() / mass.sum()); del V
    P = np.load(OAS / 's0/chain/layer-k20.f32.npy', mmap_mode='r')
    meta = dict(dataset='openalex', made=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), level1_cut=CUT, row_id='i = index into ruler-20261109/i/q19/rows.i64.npy (same i as the Lance table, s3/labels.npz and every s4/s5b per-row file)',
                sub_merge=dict(rule='under 0.3 x mean sub size joins nearest 3D centre in the same container, smallest first, into non-dwarfs only', threshold_works=float(thr), merged=merged, dwarfs_kept=kept, k_before=int((sm > 0).sum())),
                fine=dict(source='s4/tree 2^15 nodes (parents of the 2^20 centroids) split at sub-container boundaries', nesting_of_unsplit_2p15_nodes_in_sub=nest_before, pieces=kp, fragments_under_min=nfrag, min_works=MINF,
                          cohesion_cos_centroid_to_fine_mean=round(coh, 4), cohesion_unsplit_2p15=round(coh15, 4)),
                mean_vectors='unit direction of the sum of the 2^20 centroid unit vectors (768-d DenseOn) weighted by rows per centroid; NOT centred', cone_norm=round(float(np.linalg.norm(gmean)), 4), centred=False)
    m = hier.write(OUT, row_fine, fine_sub, sub_top, P, S2, meta, 'the Q25 chain map frame of s0/chain/layer-k20.f32.npy (raw map units); node position = mean of its rows')
    np.save(OUT / 'global_mean.f32.npy', gmean.astype(np.float32)); log(json.dumps(m['levels'])); labels()


def _nest(child, parent, w):
    c = np.unique(child, return_inverse=True)[1]; p = np.unique(parent, return_inverse=True)[1]; kc = c.max() + 1; kp = p.max() + 1
    pair, inv = np.unique(c * kp + p, return_inverse=True); pw = np.bincount(inv, weights=w); pc = pair // kp; mx = np.zeros(kc); np.maximum.at(mx, pc, pw); tot = np.bincount(pc, weights=pw, minlength=kc); sh = mx / tot
    return dict(rows_in_majority_parent=round(float(mx.sum() / tot.sum()), 4), nodes_fully_inside=round(float((sh > .9999).mean()), 4), nodes_under_80pct=round(float((sh < .8).mean()), 4), share_p01=round(float(np.quantile(sh, .01)), 3))


def labels():
    """Majority field / subfield / topic per node at every level (ids index s3/label-names.json; 0 = unlabelled, excluded)."""
    h = hier.Hierarchy('openalex'); z = np.load(OAS / 's3/labels.npz'); names = json.loads((OAS / 's3/label-names.json').read_text()); rf = np.asarray(h.fine); lab = dict(fine=rf, sub=np.asarray(h.parent['fine'])[rf]); lab['top'] = np.asarray(h.parent['sub'])[lab['sub']]
    (OUT / 'label-names.json').write_text(json.dumps(names))
    for lv in hier.LEVELS:
        k = len(h.size[lv]); out = {}
        for nm in ('field', 'subfield', 'topic'):
            L = len(names[nm]); pair, cnt = np.unique(lab[lv].astype(np.int64) * L + z[nm], return_counts=True); a, b = pair // L, pair % L; ok = b > 0; a, b, cnt = a[ok], b[ok], cnt[ok]
            tot = np.bincount(a, weights=cnt, minlength=k); o = np.lexsort((-cnt, a)); first = o[np.r_[True, a[o][1:] != a[o][:-1]]]; maj = np.zeros(k, np.int32); sh = np.zeros(k, np.float32); maj[a[first]] = b[first]; sh[a[first]] = cnt[first] / tot[a[first]]
            out[nm] = maj; out[nm + '_share'] = sh
        np.savez(OUT / f'{lv}.labels.npz', **out)
    log('labels written')


def text():
    """titles in row order i: text/titles.utf8.bin + text/titles.offsets.u64.npy (N+1)."""
    import pyarrow.parquet as pq
    Rw = np.load(Q19 / 'rows.i64.npy'); N = len(Rw); inv = np.full(int(Rw.max()) + 1, -1, np.int64); inv[Rw] = np.arange(N); T = [None] * N; n = 0
    for f in sorted(glob.glob(str(META / '*.parquet'))):
        t = pq.read_table(f, columns=['title', 'store_row']); sr = t['store_row'].to_numpy().astype(np.int64); ok = sr <= Rw.max(); i = np.where(ok, inv[np.minimum(sr, Rw.max())], -1); tl = t['title'].to_pylist()
        for j in np.flatnonzero(i >= 0):
            T[i[j]] = tl[j]; n += 1
    log('titles matched', n, 'of', N); (OUT / 'text').mkdir(exist_ok=True); off = np.zeros(N + 1, np.uint64); p = 0
    with open(OUT / 'text/titles.utf8.bin', 'wb') as fh:
        for i, s in enumerate(T):
            b = (s or '').replace('\n', ' ').encode(); fh.write(b); p += len(b); off[i + 1] = p
    np.save(OUT / 'text/titles.offsets.u64.npy', off); log('title bytes', p, 'empty', sum(1 for s in T if not s))


if __name__ == '__main__':
    globals()[sys.argv[1]](*sys.argv[2:])
