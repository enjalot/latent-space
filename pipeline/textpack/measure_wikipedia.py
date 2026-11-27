"""Wikipedia measurements for the pack track. Writes studies/text/pack/results/wikipedia.json and the stand-in hierarchy
hier/wikipedia-standin/ (4 containers x 12 sub-containers x 64 cells from exp/wiki-sample, true density).

    python pipeline/textpack/measure_wikipedia.py
"""
import json, re, sys, time
from collections import Counter
from pathlib import Path
import numpy as np, brotli, zstandard as zstd, pyarrow.parquet as pq
sys.path.insert(0, str(Path(__file__).parent))
from common import *
import build as bld

RES = Path(__file__).resolve().parents[2] / 'studies/text/pack/results'; RES.mkdir(parents=True, exist_ok=True)
t0 = time.time(); log = lambda *a: print(round(time.time() - t0), *a, flush=True); R = {}
W = bld.Wiki(); N = int(W.base[-1]); R['n'] = N
gz = lambda b: len(deflate_raw(b, 9)); br = lambda b: len(brotli.compress(b, quality=11)); zs = lambda b: len(zstd.ZstdCompressor(level=19).compress(b))

# ---------------------------------------------------------------- W0 recovery and whole-corpus counts
st = [json.loads((PACK / f'src/wikipedia/{i:02d}/stats.json').read_text()) for i in range(41)]
R['corpus'] = dict(passages=sum(s['rows'] for s in st), articles=sum(s['articles'] for s in st), segment_bytes=sum(s['seg_bytes'] for s in st), passage_bytes=sum(s['passage_bytes'] for s in st),
                   title_bytes=sum(s['title_bytes'] for s in st), tokens=sum(s['tokens'] for s in st), recovery_seconds_cpu=sum(s['seconds'] for s in st),
                   dump='gsv:/data/chunks/_wiki_download/20231101.en (41 parquet files, 11 GB, already on disk; nothing downloaded)')
ppa = np.concatenate([np.diff(np.asarray(s['astart'])) for s in W.sh]); tl = np.concatenate([np.diff(np.asarray(s['title'].o)) for s in W.sh])
R['articles'] = dict(n=len(ppa), passages_per_article=dict(mean=float(ppa.mean()), p50=int(np.median(ppa)), p90=int(np.percentile(ppa, 90)), p99=int(np.percentile(ppa, 99)), max=int(ppa.max()), one_passage=float((ppa == 1).mean()),
                                                           passages_in_articles_over_20=float(ppa[ppa > 20].sum() / ppa.sum())),
                     title_bytes=dict(mean=float(tl.mean()), p50=int(np.median(tl)), p90=int(np.percentile(tl, 90)), p99=int(np.percentile(tl, 99)), max=int(tl.max()),
                                      **{f'fit_{k}': float((tl <= k).mean()) for k in (24, 40, 60, 80)}))
log('corpus', R['corpus'], R['articles'])

# ---------------------------------------------------------------- W1 what the lower-cased chunk text costs (first 200,000 rows of shard 0)
M = 200_000; ch = pq.ParquetFile('/data/chunks/wikipedia-en-chunked-120/train/data-00000-of-00041.parquet').read_row_group(0, columns=['chunk_text']).slice(0, M)['chunk_text'].to_pylist()
orig = [W.passage(i) for i in range(M)]
art = re.compile(r" (- |' |\( | \)|, | \.|\" )")
def detok(s):
    s = s.replace('[CLS] ', '').replace(' [SEP]', ''); s = re.sub(r' ([,.;:!?%)\]])', r'\1', s); s = re.sub(r'([(\[$]) ', r'\1', s); s = re.sub(r"(\w) - (\w)", r'\1-\2', s); s = re.sub(r"(\w) ' (s|t|re|ve|ll|d|m)\b", r"\1'\2", s); return s
plen = np.array([len(x) for x in orig])
Q = dict(n=M, chars=dict(mean=float(plen.mean()), p10=int(np.percentile(plen, 10)), p50=int(np.median(plen)), p90=int(np.percentile(plen, 90))), bytes_mean=float(np.mean([len(x.encode()) for x in orig])),
         capitals_per_passage=float(np.mean([sum(c.isupper() for c in x) for x in orig])), passages_with_non_ascii=float(np.mean([not x.isascii() for x in orig])),
         non_ascii_letters_per_passage=float(np.mean([sum((not c.isascii()) and c.isalpha() for c in x) for x in orig])),
         chunk_is_raw_text=float(np.mean([not c.startswith('[CLS]') and c == o for c, o in zip(ch, orig)])), chunk_has_unk=float(np.mean(['[UNK]' in c for c in ch])),
         chunk_spacing_artifacts_per_passage=float(np.mean([len(re.findall(r" [,.;:!?)\]'\-] | \( ", c)) for c in ch[:50000]])),
         newlines_per_passage=float(np.mean([x.count('\n') for x in orig])),
         examples=[dict(chunk=ch[i][:260], cleaned=cap(detok(ch[i]))[:260], original=orig[i][:260]) for i in (1, 40, 1203, 90011, 150003)])
R['display_quality'] = Q; log('quality', {k: v for k, v in Q.items() if k != 'examples'})

# ---------------------------------------------------------------- W4 passage store: block size x codec, overlap kept or cut (first 200,000 rows of shard 0)
sh = W.sh[0]; seg = [bytes(sh['seg'].b[int(sh['seg'].o[i]):int(sh['seg'].o[i + 1])]) for i in range(M)]; full = [x.encode() for x in orig]
PS = {}
for K in (1, 4, 16, 64, 256):
    for nm, src in (('segments', seg), ('passages_with_overlap', full)):
        blocks = [b'\0'.join(src[a:a + K]) for a in range(0, M, K)]
        PS[f'{K}|{nm}'] = dict(raw=sum(map(len, blocks)) / M, deflate9=sum(map(gz, blocks)) / M, **(dict(brotli11=sum(map(br, blocks[::8])) * 8 / M, zstd19=sum(map(zs, blocks[::8])) * 8 / M) if K >= 1 else {}), block_deflate9=sum(map(gz, blocks)) / len(blocks))
    log('store', K, PS[f'{K}|segments'])
lower = [c.encode() for c in ch]; PS['lowercased_chunks_16'] = dict(raw=sum(map(len, lower)) / M, deflate9=sum(gz(b'\0'.join(lower[a:a + 16])) for a in range(0, M, 16)) / M)
R['passage_store'] = PS

# ---------------------------------------------------------------- stand-in hierarchy (true density) and cell statistics
rows = np.load(PACK / 'exp/wiki-sample/rows.i64.npy'); cell = np.load(PACK / 'exp/wiki-sample/cell.i16.npy'); S, K = rows.shape; KC = int(cell.max()) + 1
d = PACK / 'hier/wikipedia-standin'; d.mkdir(parents=True, exist_ok=True); order = []; fstart = [0]; fparent = []
for s in range(S):
    for c in range(KC):
        r = np.sort(rows[s][cell[s] == c])
        if len(r) == 0: continue
        for a in range(0, len(r), 350):   # hard cap of 350 like the OpenAlex cells
            order.append(r[a:a + 350]); fstart.append(fstart[-1] + len(r[a:a + 350])); fparent.append(s)
order = np.concatenate(order); fparent = np.array(fparent, np.int32); sparent = (np.arange(S) // 12).astype(np.int32); kt = int(sparent.max()) + 1
np.save(d / 'rows.order.i32.npy', order.astype(np.int32)); np.save(d / 'fine.start.i64.npy', np.array(fstart, np.int64)); np.save(d / 'fine.size.i64.npy', np.diff(fstart)); np.save(d / 'fine.parent.i32.npy', fparent)
ss = np.bincount(fparent, weights=np.diff(fstart), minlength=S).astype(np.int64); np.save(d / 'sub.size.i64.npy', ss); np.save(d / 'sub.start.i64.npy', np.r_[0, np.cumsum(ss)]); np.save(d / 'sub.parent.i32.npy', sparent)
tsz = np.bincount(sparent, weights=ss, minlength=kt).astype(np.int64); np.save(d / 'top.size.i64.npy', tsz); np.save(d / 'top.start.i64.npy', np.r_[0, np.cumsum(tsz)])
np.save(d / 'sub.child_start.i32.npy', np.searchsorted(fparent, np.arange(S + 1)).astype(np.int32)); np.save(d / 'top.child_start.i32.npy', np.searchsorted(sparent, np.arange(kt + 1)).astype(np.int32))
fs = np.diff(fstart)
(d / 'meta.json').write_text(json.dumps(dict(dataset='wikipedia', kind='stand-in (pack track): 48 exact 8,192-neighbour balls around random passages as sub-containers, k-means 64 inside as cells; rows = global passage row',
                                             n_rows=int(len(order)), levels=dict(fine=dict(k=len(fparent), min=int(fs.min()), median=int(np.median(fs)), max=int(fs.max())), sub=dict(k=S), top=dict(k=kt))), indent=1))
h = Hier(d); world = bld.WikipediaWorld(h); log('standin', h.kf, 'cells')
C = dict(cells=h.kf, items=int(h.n), cell_size=dict(min=int(fs.min()), p10=int(np.percentile(fs, 10)), median=int(np.median(fs)), p90=int(np.percentile(fs, 90)), max=int(fs.max())))
acc = Counter(); enc = dict(titles_repeated=[], titles_deduped=[], deduped_plus_snippet=[], deduped_plus_snippet_plus_row=[], with_full_passage=[]); pv = dict(names=[], titles3=[], titles3_snip=[]); infos = []
distinct = []; topshare = []; repeated = []; cellpass = []
for c in range(h.kf):
    info = world.cell(c); infos.append(info); n = info['n']; cnt = np.bincount(info['art_ix']); distinct.append(len(cnt) / n); topshare.append(cnt.max() / n); repeated.append(cnt[cnt > 1].sum() / n)
    tt = [info['arts'][i] for i in info['art_ix']]; passages = [W.passage(int(r)) for r in info['rows']]
    enc['titles_repeated'].append('\n'.join(tt).encode()); enc['titles_deduped'].append(bld.u16(info['art_ix']) + '\n'.join(info['arts']).encode())
    enc['deduped_plus_snippet'].append(bld.u16(info['art_ix']) + '\n'.join(info['arts'] + info['snips']).encode()); enc['deduped_plus_snippet_plus_row'].append(bld.titles_payload(info))
    enc['with_full_passage'].append(bld.u16(info['art_ix']) + '\n'.join(info['arts']).encode() + b'\0' + b'\0'.join(p.encode() for p in passages)); cellpass.append(b'\0'.join(p.encode() for p in passages))
    pv['names'].append((info['name'] + '\n').encode()); pv['titles3'].append('\n'.join(info['preview']).encode() + b'\n')
    first = {}
    for i, a in enumerate(info['art_ix']): first.setdefault(a, i)
    pv['titles3_snip'].append('\n'.join(f"{info['arts'][a]}\t{bld.snippet(passages[first[a]], 60)}" for a in range(min(3, len(info['arts'])))).encode() + b'\n')
items = int(h.n)
C['articles_per_cell'] = dict(distinct_share_mean=float(np.mean(distinct)), distinct_share_p10=float(np.percentile(distinct, 10)), distinct_share_p90=float(np.percentile(distinct, 90)),
                              top_article_share_mean=float(np.mean(topshare)), passages_whose_article_repeats=float(np.average(repeated, weights=fs)))
C['peek_bytes_per_item'] = {k: dict(raw=sum(map(len, v)) / items, deflate9=sum(map(gz, v)) / items, brotli11=sum(map(br, v)) / items, zstd19=sum(map(zs, v)) / items) for k, v in enc.items()}
C['passages_in_cell_order'] = dict(deflate9_per_passage=sum(map(gz, cellpass)) / items, block_bytes_median=float(np.median(list(map(gz, cellpass)))))
# previews per sub-container block (like the builder) and per cell
subs = [list(h.cells(s)) for s in range(h.ks)]
C['preview_bytes_per_cell'] = {k: dict(raw=sum(map(len, v)) / h.kf, deflate9_per_sub_block=sum(gz(b''.join(v[c] for c in cs)) for cs in subs) / h.kf, deflate9_per_cell=sum(map(gz, v)) / h.kf) for k, v in pv.items()}
C['preview_title_fit'] = {str(k): float(np.mean([len(t) <= k for i in infos for t in i['arts'][:3]])) for k in (24, 40, 60)}
C['examples'] = [dict(name=i['name'], n=i['n'], articles=len(i['arts']), preview=i['preview'], items=[(i['arts'][a], s) for a, s in list(zip(i['art_ix'], i['snips']))[:6]]) for i in infos[5::397]][:8]
R['cells'] = C; log('cells', {k: v for k, v in C.items() if k != 'examples'})
R['seconds'] = round(time.time() - t0); (RES / 'wikipedia.json').write_text(json.dumps(R, indent=1)); log('done')
