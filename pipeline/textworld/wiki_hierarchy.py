"""Wikipedia naming hierarchy, built from scratch on a uniform sample of passages (recipe of studies/cluster + s5b).

  sample   4,000,000 of the 41,969,857 passages (seed 20261127, sorted global row ids) + 4,096 held-out query passages;
           vectors (MiniLM 384-d, unit), article id / chunk index per row, titles by article, passage text by row
  layer    cone check (centre + renormalise only if the mean norm is over 0.3); fine centroids by faiss e-means
           (spherical, K = 65,536, 2 epochs, exact reassignment); every row's exact 15 nearest centroids;
           centroid mean vectors; one 3D UMAP of the centroids (cosine, 15 neighbours, min_dist 0.1, seed 7);
           rows placed around their 15 nearest centroids (pipeline/cluster/centroid_layer.py: micro_source10, radius 0.45)
  cut      containers: mass-weighted 3D k-means of the centroids on map position, k = 150, map-aware balance (s5b D-map-bal,
           regroup_c18.cut_nodes); sub-containers: 3D k-means of the centroids inside each container,
           max(2, round(2000 x mass / N)) parts, then the minimum-size merge (under 0.3 x mean joins the nearest centre in the
           same container); fine: spherical k-means of the centroid vectors inside each sub-container,
           round(mass / FINE_ROWS) parts, parts under FINE_MIN rows joined to the most similar part. A row follows its nearest centroid, so everything nests.
  score    true-15, true-32 (share of a query's exact nearest sample passages in the query's own container) and home
           (share of passages whose nearest container centre is their own), as s5b.score; plus fill / one piece / wrap
  write    hierarchy files (schema: HIERARCHY-SCHEMA.md)
"""
import glob, json, os, re, sys, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import hier  # noqa: E402

EMB = Path('/data/embeddings/wikipedia-en-chunked-120-all-MiniLM-L6-v2/train'); CHK = Path('/data/chunks/wikipedia-en-chunked-120/train')
D = hier.ROOT / 'wikipedia'; W = D / 'work'; OUT = D / 'hierarchy'; SEED = 20261127; NS = 4_000_000; NQ = 4096; K = 65536; EPOCHS = 2; FINE_ROWS = 250; FINE_MIN = 50; THREADS = 8


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def detok(s):
    """WordPiece output back to readable text (lower-case stays; this is lossy tokenizer output, not the article source)."""
    s = s.replace('[CLS]', '').replace('[SEP]', '').strip()
    s = re.sub(r' ([,.;:!?%)\]])', r'\1', s); s = re.sub(r'([(\[$]) ', r'\1', s); s = re.sub(r" ' (s|t|re|ve|m|ll|d)\b", r"'\1", s); s = re.sub(r'(\w) - (\w)', r'\1-\2', s); s = re.sub(r'(\d) , (\d)', r'\1,\2', s)
    return re.sub(r'\s+', ' ', s)


def sample():
    import pyarrow.parquet as pq
    W.mkdir(parents=True, exist_ok=True); (OUT / 'text').mkdir(parents=True, exist_ok=True)
    es = sorted(glob.glob(str(EMB / '*.npy'))); ps = sorted(glob.glob(str(CHK / '*.parquet'))); assert len(es) == len(ps) == 41
    n = np.array([np.load(e, mmap_mode='r').shape[0] for e in es]); off = np.r_[0, np.cumsum(n)]; N = int(off[-1]); assert N == 41969857, N
    rng = np.random.default_rng(SEED); pick = rng.choice(N, NS + NQ, replace=False); g = np.sort(pick[:NS]); q = np.sort(pick[NS:])
    X = np.lib.format.open_memmap(W / 'X.f16.npy', 'w+', np.float16, (NS, 384)); Q = np.empty((NQ, 384), np.float32)
    shard = np.searchsorted(off, g, 'right') - 1; local = g - off[shard]; art_id = np.empty(NS, np.int64); chunk = np.empty(NS, np.int32); titles = {}; a_first = []; art = np.empty(NS, np.int32)
    pf = open(OUT / 'text/passages.utf8.bin', 'wb'); poff = np.zeros(NS + 1, np.uint64); p = 0; qtext = []; qtitle = []
    for s in range(41):
        E = np.load(es[s], mmap_mode='r'); m = np.flatnonzero(shard == s); lr = local[m]; X[m] = E[lr]; qm = np.flatnonzero((q >= off[s]) & (q < off[s + 1])); ql = q[qm] - off[s]; Q[qm] = E[ql]
        t = pq.read_table(ps[s], columns=['chunk_index', 'chunk_text', 'id', 'title']); assert t.num_rows == n[s], (s, t.num_rows, n[s])
        tk = t.take(lr); ci = tk['chunk_index'].to_numpy(); ids = tk['id'].to_pylist(); tl = tk['title'].to_pylist(); tx = tk['chunk_text'].to_pylist(); chunk[m] = ci
        for j, i in enumerate(m):
            wid = int(ids[j]); art_id[i] = wid
            if wid not in titles:
                titles[wid] = len(a_first); a_first.append((wid, tl[j]))
            art[i] = titles[wid]; b = detok(tx[j]).encode(); pf.write(b); p += len(b); poff[i + 1] = p
        tq = t.take(ql); qtext += [detok(x) for x in tq['chunk_text'].to_pylist()]; qtitle += tq['title'].to_pylist(); del t
        log('shard', s, len(m), 'rows', len(a_first), 'articles')
    pf.close(); X.flush(); np.save(OUT / 'text/passages.offsets.u64.npy', poff)
    toff = np.zeros(len(a_first) + 1, np.uint64); p = 0
    with open(OUT / 'text/titles.utf8.bin', 'wb') as f:
        for i, (_, tt) in enumerate(a_first):
            b = (tt or '').encode(); f.write(b); p += len(b); toff[i + 1] = p
    np.save(OUT / 'text/titles.offsets.u64.npy', toff); np.save(OUT / 'articles.wiki_id.i64.npy', np.array([a for a, _ in a_first], np.int64))
    np.save(OUT / 'rows.global.i64.npy', g); np.save(OUT / 'rows.shard.i16.npy', shard.astype(np.int16)); np.save(OUT / 'rows.shard_row.i32.npy', local.astype(np.int32))
    np.save(OUT / 'rows.article.i32.npy', art); np.save(OUT / 'rows.chunk.i32.npy', chunk)
    np.savez(W / 'queries.npz', Q=hier.unit(Q), rows=q); (W / 'queries-text.json').write_text(json.dumps([dict(row=int(r), title=t, text=x) for r, t, x in zip(q, qtitle, qtext)]))
    per = np.bincount(art); log('done', dict(rows=NS, articles=len(a_first), passages_per_article_in_sample=dict(median=float(np.median(per)), p90=float(np.quantile(per, .9)), max=int(per.max())), passage_bytes=int(poff[-1])))


def vectors():
    """Unit float32 rows, centred if the cone says so. Returns (X, mean or None, cone)."""
    X = hier.unit(np.load(W / 'X.f16.npy')); m = X.mean(0, dtype=np.float64); cone = float(np.linalg.norm(m)); centre = cone > 0.3
    if centre:
        X = hier.unit(X - m.astype(np.float32))
    return X, m, cone, centre


_G = {}


def _block(args):
    a, b = args
    from threadpoolctl import threadpool_limits
    from experiments.openalex_windows_20261024.source_micro_core import source_chart, TRI
    with threadpool_limits(limits=1):
        X, I, Wc, Dv, tree = _G['X'], _G['I'], _G['W'], _G['D'], _G['tree']; out = np.empty((b - a, 3))
        for s in range(a, b, 2048):
            e = min(s + 2048, b); loc = np.asarray(I[s:e]); x = np.asarray(X[s:e], np.float32); center = Wc[loc[:, 0]]; radius = .45 * tree.query(center, k=2)[0][:, 1]
            z = Dv[loc].astype(np.float64) - x[:, None, :].astype(np.float64); gram = np.einsum('bid,bjd->bij', z, z, optimize=False)[:, TRI[0], TRI[1]].astype(np.float32)
            out[s - a:e - a] = center + radius[:, None] * source_chart(gram, Wc[loc], np.ones((len(loc), 15), bool), .1)
        return a, out


def layer():
    import faiss
    from faiss.contrib.e_means import NumpyEmeans
    faiss.omp_set_num_threads(THREADS); X, m, cone, centre = vectors(); log('cone (norm of the mean unit vector)', round(cone, 4), 'centred' if centre else 'not centred'); rec = dict(cone=cone, centred=bool(centre), k=K, epochs=EPOCHS)
    np.save(W / 'global_mean.f32.npy', m.astype(np.float32))
    if not (W / 'top15.i32.npy').exists():
        t = time.time(); em = NumpyEmeans(384, K, nepochs=EPOCHS, spherical=True, seed=1); cent, _ = em.train(X); rec['emeansSeconds'] = round(time.time() - t, 1); log('e-means', rec['emeansSeconds'], 's')
        C = hier.unit(np.asarray(cent)); ix = faiss.IndexFlatIP(384); ix.add(C); top = np.empty((NS, 15), np.int32)
        for a in range(0, NS, 100000):
            top[a:a + 100000] = ix.search(X[a:a + 100000], 15)[1]
        assign = top[:, 0].astype(np.int64); live = np.bincount(assign, minlength=K) > 0; remap = np.cumsum(live) - 1; log('live centroids', int(live.sum()), 'top15', round(time.time() - t), 's')
        if not live.all():                                    # dead centroids leave the lookup: redo top-15 over the live ones
            C = C[live]; ix = faiss.IndexFlatIP(384); ix.add(C)
            for a in range(0, NS, 100000):
                top[a:a + 100000] = ix.search(X[a:a + 100000], 15)[1]
            assign = top[:, 0].astype(np.int64)
        S = hier.groupsum(assign, X, len(C)); np.save(W / 'centroids.f32.npy', C); np.save(W / 'cvec.f32.npy', hier.unit(S)); np.save(W / 'csum.f64.npy', S); np.save(W / 'top15.i32.npy', top)
    C = np.load(W / 'centroids.f32.npy'); top = np.load(W / 'top15.i32.npy'); Dv = np.load(W / 'cvec.f32.npy'); rec['live'] = len(C)
    if not (W / 'centroid3d.f32.npy').exists():
        import umap
        t = time.time(); Wc = umap.UMAP(n_components=3, n_neighbors=15, min_dist=0.1, metric='cosine', random_state=7, n_jobs=THREADS).fit_transform(C); rec['umapSeconds'] = round(time.time() - t, 1)
        np.save(W / 'centroid3d.f32.npy', Wc.astype(np.float32)); log('umap', rec['umapSeconds'], 's')
    Wc = np.load(W / 'centroid3d.f32.npy').astype(np.float64)
    from scipy.spatial import cKDTree
    sys.path.insert(0, '/home/enjalot/code/latent-basemap'); t = time.time(); _G.update(X=X, I=top, W=Wc, D=Dv, tree=cKDTree(np.unique(Wc, axis=0))); pos = np.empty((NS, 3))
    with get_context('fork').Pool(THREADS) as pool:
        for s, v in pool.imap_unordered(_block, [(s, min(s + 32768, NS)) for s in range(0, NS, 32768)]):
            pos[s:s + len(v)] = v
    assert np.isfinite(pos).all(); rec['placeSeconds'] = round(time.time() - t, 1); np.save(W / 'coords3d.f32.npy', pos.astype(np.float32)); (W / 'layer.json').write_text(json.dumps(rec, indent=1)); log('placed', rec)


def e3():
    os.environ.setdefault('E3_THREADS', str(THREADS)); sys.dont_write_bytecode = True; sys.path.append(str(HERE.parent / 'cluster'))
    import regroup_c18 as R
    R.THREADS = THREADS; return R


def cut():
    R = e3(); C = np.load(W / 'cvec.f32.npy').astype(np.float64); S = np.load(W / 'csum.f64.npy'); assign = np.load(W / 'top15.i32.npy')[:, 0].astype(np.int64); kc = len(C); mass = np.bincount(assign, minlength=kc).astype(np.float64)
    P = np.load(W / 'coords3d.f32.npy').astype(np.float64); pos = np.stack([np.bincount(assign, weights=P[:, j], minlength=kc) for j in range(3)], 1) / mass[:, None]   # node position = mean of its rows (as E3's 2^18 nodes)
    t = time.time(); l1, info = R.cut_nodes(dict(arm='D', bal=True), dict(pos=pos, V=C, mass=mass), 150); k1 = int(l1.max()) + 1; log('level 1', k1, info)
    l2 = np.full(kc, -1, np.int64); nxt = 0; total = mass.sum()
    for c in range(k1):
        m = np.flatnonzero(l1 == c); kk = min(max(2, int(round(2000 * mass[m].sum() / total))), len(m)); a, _ = R.kmeans3d(pos[m], mass[m], kk, n_init=2); a = np.unique(a, return_inverse=True)[1]; l2[m] = nxt + a; nxt += int(a.max()) + 1
    ks = nxt; sm = np.bincount(l2, weights=mass, minlength=ks); sc = np.stack([np.bincount(l2, weights=pos[:, j] * mass, minlength=ks) for j in range(3)], 1) / sm[:, None]; stop = np.zeros(ks, np.int64); stop[l2] = l1
    thr = 0.3 * sm.mean(); dwarf = sm < thr; remap = np.arange(ks); merged = kept = 0
    for s in np.flatnonzero(dwarf)[np.argsort(sm[dwarf])]:
        cand = np.flatnonzero((stop == stop[s]) & ~dwarf)
        if not len(cand):
            kept += 1; continue
        remap[s] = cand[np.argmin(((sc[cand] - sc[s]) ** 2).sum(1))]; merged += 1
    l2 = np.unique(remap[l2], return_inverse=True)[1]; ks2 = int(l2.max()) + 1; log('level 2', ks, '->', ks2, 'threshold', round(thr), 'merged', merged, 'kept', kept)
    # fine: spherical k-means of the centroid mean vectors inside each sub-container
    fine = np.full(kc, -1, np.int64); nxt = 0; rng = np.random.default_rng(SEED); nmerged = 0
    for s in range(ks2):
        m = np.flatnonzero(l2 == s); parts = min(len(m), max(1, int(round(mass[m].sum() / FINE_ROWS))))
        if parts == 1:
            a = np.zeros(len(m), np.int64)
        else:
            V = C[m]; w = mass[m]; best = None
            for _ in range(2):
                Kc = V[rng.choice(len(m), parts, replace=False, p=w / w.sum())].copy()
                for _ in range(20):
                    a = (V @ Kc.T).argmax(1); Sx = np.zeros_like(Kc); np.add.at(Sx, a, S[m]); nr = np.linalg.norm(Sx, axis=1); lv = nr > 0; Kc[lv] = Sx[lv] / nr[lv, None]
                a = (V @ Kc.T).argmax(1); obj = float(((V * Kc[a]).sum(1) * w).sum())
                if best is None or obj > best[0]:
                    best = (obj, a)
            a = np.unique(best[1], return_inverse=True)[1]; pm = np.bincount(a, weights=w); small = pm < FINE_MIN
            if small.any() and len(pm) > 1:                    # a part under FINE_MIN rows joins the most similar part of the same sub-container
                Sp = np.zeros((len(pm), S.shape[1])); np.add.at(Sp, a, S[m]); U = Sp / np.maximum(np.linalg.norm(Sp, axis=1, keepdims=True), 1e-12); big = np.flatnonzero(~small)
                if not len(big):
                    big = np.array([int(pm.argmax())])
                to = np.arange(len(pm)); sm_ = np.setdiff1d(np.flatnonzero(small), big); to[sm_] = big[(U[sm_] @ U[big].T).argmax(1)]; nmerged += len(sm_); a = np.unique(to[a], return_inverse=True)[1]
        fine[m] = nxt + a; nxt += int(a.max()) + 1
    kf = nxt; fsub = np.zeros(kf, np.int64); fsub[fine] = l2; stop2 = np.zeros(ks2, np.int64); stop2[l2] = l1
    np.savez(W / 'cut.npz', l1=l1, l2=l2, fine=fine, fine_sub=fsub, sub_top=stop2, pos=pos, mass=mass)
    rec = dict(level1=dict(k=k1, **{k: (float(v) if isinstance(v, (np.floating, np.integer)) else v) for k, v in info.items()}), level2=dict(k_before=ks, k=ks2, threshold_rows=float(thr), merged=merged, dwarfs_kept=kept), fine=dict(k=kf, target_rows=FINE_ROWS, min_rows=FINE_MIN, merged_under_min=nmerged), seconds=round(time.time() - t, 1))
    (W / 'cut.json').write_text(json.dumps(rec, indent=1)); log(rec)


_SH = {}


def _shape_job(i):
    import regroup
    Y = _SH['P'][_SH['order'][_SH['st'][i]:_SH['st'][i + 1]]]
    try:
        return regroup.shape(Y)
    except ValueError:
        return dict(fill=0.0, aspect=1.0, pieces=0, wrap=float('nan'), cells=0)


def score():
    """s5b.score on this sample. Two query panels: 'held-out' (4,096 passages outside the sample; the query's container is
    that of its nearest fine centroid, as OpenAlex's queries) and 'member' (4,096 sample passages; own container; the BL
    studies' neighbour preservation). Truth = exact cosine top 32 among the 4,000,000 sample passages."""
    import faiss
    from scipy.spatial import cKDTree
    R = e3(); faiss.omp_set_num_threads(THREADS); X, m, cone, centre = vectors(); z = np.load(W / 'cut.npz'); assign = np.load(W / 'top15.i32.npy')[:, 0].astype(np.int64); C = np.load(W / 'centroids.f32.npy')
    Q = np.load(W / 'queries.npz')['Q']; Q = hier.unit(Q - m.astype(np.float32)) if centre else Q; rng = np.random.default_rng(SEED + 1); mem = np.sort(rng.choice(NS, NQ, replace=False))
    ix = faiss.IndexFlatIP(384); ix.add(X); _, th = ix.search(Q, 32); _, tm = ix.search(X[mem], 33); tm = np.array([r[r != i][:32] for r, i in zip(tm, mem)]); del ix
    qc = np.argmax(Q @ C.T, 1); np.savez(W / 'truth.npz', heldout=th, member=tm, member_rows=mem, heldout_centroid=qc)
    Praw = np.load(W / 'coords3d.f32.npy').astype(np.float64); lo, hi = np.quantile(Praw, .001, 0), np.quantile(Praw, .999, 0); P = np.clip((Praw - (lo + hi) / 2) / (hi - lo).max() + .5, 0, 1); out = {}
    for nm, node in (('top', z['l1']), ('sub', z['l2']), ('fine', z['fine'])):
        row = node[assign]; Kk = int(row.max()) + 1; own_h = node[qc]; own_m = row[mem]; order = np.argsort(row, kind='stable'); st = np.searchsorted(row[order], np.arange(Kk + 1)); size = np.diff(st)
        Cn = np.stack([np.median(P[order[st[i]:st[i + 1]]], axis=0) for i in range(Kk)]); home = float((cKDTree(Cn).query(P, k=1, workers=THREADS)[1] == row).mean()); s = np.sort(size).astype(np.float64)
        rec = dict(k=Kk, true15_heldout=round(100 * float((row[th[:, :15]] == own_h[:, None]).mean()), 2), true32_heldout=round(100 * float((row[th] == own_h[:, None]).mean()), 2),
                   true15_member=round(100 * float((row[tm[:, :15]] == own_m[:, None]).mean()), 2), true32_member=round(100 * float((row[tm] == own_m[:, None]).mean()), 2), home=round(100 * home, 2),
                   size_min=int(size.min()), size_median=int(np.median(size)), size_max=int(size.max()), gini=round(float((2 * np.arange(1, Kk + 1) - Kk - 1) @ s / (Kk * s.sum())), 3))
        if nm != 'fine':
            _SH.update(P=P, order=order, st=st)
            with get_context('fork').Pool(THREADS) as pool:
                shp = pool.map(_shape_job, range(Kk), chunksize=max(1, Kk // (THREADS * 4)))
            rec.update(fill_median=round(100 * float(np.median([x['fill'] for x in shp])), 2), one_piece_share=round(100 * float(np.mean([x['pieces'] == 1 for x in shp])), 1), wrap_median=round(float(np.nanmedian([x['wrap'] for x in shp])), 2))
        out[nm] = rec; log(nm, rec)
    # the map itself: share of a query's true 15 among its 15 nearest rows on the map is not scored here (no query positions)
    (W / 'scores.json').write_text(json.dumps(dict(n=NS, queries=NQ, cone=cone, centred=bool(centre), levels=out), indent=1))


def write():
    z = np.load(W / 'cut.npz'); assign = np.load(W / 'top15.i32.npy')[:, 0].astype(np.int64); S = np.load(W / 'csum.f64.npy'); P = np.load(W / 'coords3d.f32.npy'); lay = json.loads((W / 'layer.json').read_text()); cj = json.loads((W / 'cut.json').read_text())
    kf = int(z['fine'].max()) + 1; Sf = np.zeros((kf, S.shape[1])); np.add.at(Sf, z['fine'], S); row_fine, fine_sub, sub_top, fo, so = hier.renumber(z['fine'][assign], z['fine_sub'], z['sub_top']); Sf = Sf[fo]
    newf = np.empty(kf, np.int64); newf[fo] = np.arange(kf); np.save(OUT / 'centroid.fine.i32.npy', newf[z['fine']].astype(np.int32)); np.save(OUT / 'rows.centroid.i32.npy', assign.astype(np.int32))
    np.save(OUT / 'rows.pos.f32.npy', P); np.save(OUT / 'global_mean.f32.npy', np.load(W / 'global_mean.f32.npy'))
    sc = json.loads((W / 'scores.json').read_text()) if (W / 'scores.json').exists() else None
    meta = dict(dataset='wikipedia', made=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), sample=dict(of=41969857, n=NS, seed=SEED, rows='rows.global.i64.npy'), row_id='position in the 4,000,000-passage sample (rows.global.i64.npy gives the row in the 41,969,857-passage corpus)',
                cone_norm=lay['cone'], centred=lay['centred'], layer=lay, cut=cj, scores=sc, mean_vectors='unit direction of the sum of the node\'s row vectors (384-d MiniLM unit rows' + (', centred' if lay['centred'] else ', not centred') + ')')
    m = hier.write(OUT, row_fine, fine_sub, sub_top, P, Sf, meta, 'the 3D UMAP of the 65,536 fine centroids (raw UMAP units); rows.pos.f32.npy has every row; node position = mean of its rows'); log(json.dumps(m['levels']))


if __name__ == '__main__':
    globals()[sys.argv[1]](*sys.argv[2:])
