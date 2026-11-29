"""OpenAlex inputs for the pack track.

1. src/openalex/: DOI and work-type columns in candidate-pool store-row order (titles / labels / years already exist
   in that order under <openalex24>/, a key of configs/text.toml).
2. hier/openalex-interim/: a stand-in hierarchy in the worlds track's file layout (pipeline/textworld/hier.py) so the
   builder has one reader. top = s5b L-skel-cos containers (152), sub = its level-2 k-means (2,003), fine ("cell") =
   runs of the s4 nested order inside one sub-container, closed at about 128 works (a cell is a leaf of 50 to 350).
   Rows are indices into the 18,273,675-row search population (s0/chain/rows.i64.npy gives the store row).
"""
import glob, json, sys, time
from pathlib import Path
import numpy as np, pyarrow as pa, pyarrow.parquet as pq, pyarrow.compute as pc
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

B = f'{S.openalex_search}/'
OUT = S.pack
N24 = 24_260_000
t0 = time.time()


def doi():
    d = OUT / 'src/openalex'; d.mkdir(parents=True, exist_ok=True)
    fs = sorted(glob.glob(f'{S.openalex_pool}/metadata/*.parquet'))
    t = pa.concat_tables([pq.read_table(f, columns=['store_row', 'doi', 'type']) for f in fs])
    sr = t['store_row'].to_numpy(); order = np.argsort(sr, kind='stable'); assert (sr[order] == np.arange(N24)).all()
    dois = pc.fill_null(t['doi'].combine_chunks().cast(pa.large_string()), '').take(pa.array(order))
    off = np.frombuffer(dois.buffers()[1], dtype=np.int64, count=N24 + 1).astype(np.uint64)
    (d / 'doi.utf8.bin').write_bytes(np.frombuffer(dois.buffers()[2], dtype=np.uint8)[int(off[0]):int(off[-1])].tobytes())
    np.save(d / 'doi.offsets.u64.npy', off - off[0])
    ty = t['type'].combine_chunks().dictionary_encode(); names = ty.dictionary.to_pylist()
    codes = ty.indices.to_numpy(zero_copy_only=False); codes = np.where(np.isnan(codes), len(names), codes).astype(np.uint8)[order]
    np.save(d / 'type.u8.npy', codes); (d / 'type_names.json').write_text(json.dumps(names + ['(none)']))
    print('doi done', time.time() - t0, 'share with doi', float((np.diff(off) > 0).mean()), flush=True)


def hier(target=128, cap=350):
    d = OUT / 'hier/openalex-interim'; d.mkdir(parents=True, exist_ok=True)
    order = np.load(B + 's4/tree/order.i32.npy'); N = len(order)
    s20 = np.load(B + 's4/tree/node20-start.i64.npy'); e20 = np.load(B + 's4/tree/node20-end.i64.npy')
    node_of_pos = np.zeros(N, np.int32)
    for k in np.flatnonzero(e20 > s20): node_of_pos[s20[k]:e20[k]] = k
    n18 = np.zeros(N, np.int32); s18 = np.load(B + 's4/tree/node18-start.i64.npy'); e18 = np.load(B + 's4/tree/node18-end.i64.npy')
    for k in np.flatnonzero(e18 > s18): n18[s18[k]:e18[k]] = k
    l1 = np.load(B + 's5b/l1-L-skel-cos-p1q0.rows.npy').astype(np.int64); l2 = np.load(B + 's5b/l2-L-skel-cos-p1q0.rows.npy').astype(np.int64)
    # sub -> top (must be a function)
    ks = int(l2.max()) + 1; sub_top = np.full(ks, -1, np.int64); sub_top[l2] = l1; assert (sub_top[l2] == l1).all() and (sub_top >= 0).all()
    # sort tree positions by (top, sub, nested position); rows in tree position p are order[p]
    sub_p = l2[order]; key = np.lexsort((np.arange(N), sub_p, sub_top[sub_p])); rows = order[key]; subs = sub_p[key]; n18s = n18[key]; n20s = node_of_pos[key]
    # cut cells: within a sub, close at a 2^20-node boundary once >= target (or at a 2^18 boundary once >= target/2); hard cap
    cell = np.zeros(N, np.int64); c = 0; size = 0
    chg_sub = np.r_[True, subs[1:] != subs[:-1]]; chg20 = np.r_[True, n20s[1:] != n20s[:-1]]; chg18 = np.r_[True, n18s[1:] != n18s[:-1]]
    for i in range(N):
        if i and (chg_sub[i] or size >= cap or (chg20[i] and size >= target) or (chg18[i] and size >= target // 2)):
            c += 1; size = 0
        cell[i] = c; size += 1
    kf = c + 1; start = np.r_[np.flatnonzero(np.r_[True, cell[1:] != cell[:-1]]), N]; fsize = np.diff(start)
    fine_sub = subs[start[:-1]]
    # merge tails under 40 into the previous cell of the same sub
    keep = np.ones(kf, bool)
    for k in range(1, kf):
        if fsize[k] < 40 and fine_sub[k] == fine_sub[k - 1] and fsize[k - 1] + fsize[k] <= cap: keep[k] = False
    newid = np.cumsum(keep) - 1; cell = newid[cell]; kf = int(newid[-1]) + 1
    start = np.r_[np.flatnonzero(np.r_[True, cell[1:] != cell[:-1]]), N]; fsize = np.diff(start); fine_sub = subs[start[:-1]]
    # renumber subs so children of a top are contiguous (already sorted by top then sub id)
    so = np.lexsort((np.arange(ks), sub_top)); snew = np.empty(ks, np.int64); snew[so] = np.arange(ks)
    fine_sub = snew[fine_sub]; sub_top_n = sub_top[so]; assert (np.diff(fine_sub) >= 0).all()
    kt = int(sub_top_n.max()) + 1
    np.save(d / 'rows.order.i32.npy', rows.astype(np.int32))
    sv = lambda n, a: np.save(d / n, a)
    sv('fine.size.i64.npy', fsize.astype(np.int64)); sv('fine.start.i64.npy', start.astype(np.int64)); sv('fine.parent.i32.npy', fine_sub.astype(np.int32))
    ssize = np.bincount(fine_sub, weights=fsize, minlength=ks).astype(np.int64); sv('sub.size.i64.npy', ssize); sv('sub.start.i64.npy', np.r_[0, np.cumsum(ssize)]); sv('sub.parent.i32.npy', sub_top_n.astype(np.int32))
    tsize = np.bincount(sub_top_n, weights=ssize, minlength=kt).astype(np.int64); sv('top.size.i64.npy', tsize); sv('top.start.i64.npy', np.r_[0, np.cumsum(tsize)])
    sv('sub.child_start.i32.npy', np.searchsorted(fine_sub, np.arange(ks + 1)).astype(np.int32)); sv('top.child_start.i32.npy', np.searchsorted(sub_top_n, np.arange(kt + 1)).astype(np.int32))
    sv('sub.s5b_id.i32.npy', so.astype(np.int32))  # old s5b level-2 id per new sub id (top ids are unchanged s5b level-1 ids)
    q = lambda a: dict(min=int(a.min()), p10=int(np.quantile(a, .1)), median=int(np.median(a)), p90=int(np.quantile(a, .9)), max=int(a.max()))
    meta = dict(dataset='openalex', kind='interim stand-in (pack track), not the worlds track hierarchy', n_rows=int(N),
                rows='index into the 18,273,675-row population; store row = s0/chain/rows.i64.npy[row]',
                levels=dict(fine=dict(k=kf, **q(fsize)), sub=dict(k=ks, **q(ssize)), top=dict(k=kt, **q(tsize))),
                cells_per_top=q(np.diff(np.searchsorted(sub_top_n[fine_sub], np.arange(kt + 1)))), made_by='pipeline/textpack/prep_openalex.py hier')
    (d / 'meta.json').write_text(json.dumps(meta, indent=1)); print(json.dumps(meta, indent=1), time.time() - t0, flush=True)


if __name__ == '__main__':
    for a in sys.argv[1:]: globals()[a]()
