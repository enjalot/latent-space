"""OpenAlex measurements for the pack track: title lengths and truncation, block encodings x compressors x block size,
tile granularity for a flight, totals. Writes studies/text/pack/results/openalex.json.

    python pipeline/textpack/measure_openalex.py [hierarchy dir]
"""
import json, sys, time, zlib, gzip
from collections import Counter
from pathlib import Path
import numpy as np, brotli, zstandard as zstd
sys.path.insert(0, str(Path(__file__).parent))
from common import *

HD = sys.argv[1] if len(sys.argv) > 1 else PACK / 'hier/openalex-interim'
RES = Path(__file__).resolve().parents[2] / 'studies/text/pack/results'; RES.mkdir(parents=True, exist_ok=True)
h = Hier(HD); oa = OpenAlex(); rng = np.random.default_rng(20261127); t0 = time.time(); R = dict(hierarchy=str(HD), n=h.n, cells=h.kf, subs=h.ks, tops=h.kt)
log = lambda *a: print(round(time.time() - t0), *a, flush=True)

# ------------------------------------------------------------------ A. lengths and truncation (2,000,000 uniform titles)
NA = 2_000_000
rows = np.sort(rng.choice(h.n, NA, replace=False)); raw = oa.t.many(oa.store(rows)); ts = [clean_title(x) for x in raw]
L = np.array([len(t) for t in ts]); B = np.array([len(t.encode()) for t in ts])
A = dict(n=NA, chars=dict(mean=float(L.mean()), **{f'p{p}': int(np.percentile(L, p)) for p in (1, 10, 25, 50, 75, 90, 99)}, max=int(L.max())), bytes_mean=float(B.mean()),
         hist=np.bincount(np.minimum(L, 300) // 10, minlength=31).tolist(), empty=float((L == 0).mean()), had_markup=float(np.mean([a != b for a, b in zip(raw, ts)])),
         all_caps=float(np.mean([t.isupper() for t in ts])), non_ascii=float(np.mean([not t.isascii() for t in ts])))
cp = Counter(); title_max = np.zeros(NA, np.int32)
for i, t in enumerate(ts):
    if not t.isascii(): cp.update(set(t)); title_max[i] = max(map(ord, t))
    else: cp.update(set(t)); title_max[i] = 127
# glyph coverage: how many distinct characters (most common first) are needed so that X% of titles are fully drawable
rank = {c: i for i, (c, _) in enumerate(cp.most_common())}; need = np.array([max((rank[c] for c in set(t)), default=0) for t in ts])
A['glyphs'] = dict(distinct=len(cp), **{f'cover_{str(q).replace(".", "_")}': int(np.percentile(need, q)) + 1 for q in (95, 99, 99.5, 99.9)},
                   latin_only=float((title_max < 0x250).mean()), latin_greek_punct=float(np.mean([all(ord(c) < 0x250 or 0x370 <= ord(c) < 0x400 or 0x2000 <= ord(c) < 0x2070 for c in t) for t in ts[:200000]])))
A['trunc'] = {}
for lim in (24, 40, 60, 80):
    how = Counter(shorten(t, lim)[1] for t in ts[:500000] if t); n = sum(how.values())
    A['trunc'][lim] = dict(whole=how['whole'] / n, subtitle=how['subtitle'] / n, boiler=how['boiler'] / n, cut=how['cut'] / n, mean_chars=float(np.mean([len(shorten(t, lim)[0]) for t in ts[:100000]])))
A['examples'] = [dict(title=t, **{str(l): shorten(t, l) for l in (24, 40, 60)}) for t in [ts[i] for i in rng.choice(NA, 400, replace=False)] if 40 < len(t) < 160][:24]
R['lengths'] = A; log('A done', A['chars'], A['trunc'])

# global vocabulary (token-id arm) from the same 2M sample
wc = Counter(w for t in ts for w in t.split(' ')); vocab = [w for w, _ in wc.most_common(65534)]; enc_global = make_enc_global(vocab)
vocab_bytes = '\n'.join(vocab).encode(); R['global_vocab'] = dict(words=len(vocab), raw=len(vocab_bytes), gzip9=len(gzip.compress(vocab_bytes, 9)), brotli11=len(brotli.compress(vocab_bytes, quality=11)),
                                                                 token_coverage=float(sum(wc[w] for w in vocab) / sum(wc.values())))
del raw

# ------------------------------------------------------------------ B. encodings x compressors x block size
tops = sorted(rng.choice(h.kt, 12, replace=False).tolist()); R['sample_tops'] = tops
cell_titles = {}; cell_rows = {}
def titles_of(c):
    if c not in cell_titles: cell_rows[c] = h.rows(c); cell_titles[c] = oa.titles(cell_rows[c])
    return cell_titles[c]
ENC = dict(nl=enc_nl, off32=enc_off32, len16=enc_len16, lenprefix=enc_lp, sorted_nl=enc_sorted, front=enc_front, tile_dict=enc_dict, global_ids=enc_global)
# train dictionaries on cells of other containers
train_tops = [t for t in range(h.kt) if t not in tops][:8]; samples = []
for t in train_tops:
    cs = list(h.top_cells(t)); samples += [enc_nl(oa.titles(h.rows(c))) for c in cs[::max(1, len(cs) // 400)]]
zd = zstd.train_dictionary(112 * 1024, samples); zdict32 = zd.as_bytes()[-32768:]
R['dictionary'] = dict(zstd_dict_bytes=len(zd.as_bytes()), trained_on_cells=len(samples), deflate_preset_bytes=len(zdict32))
COMP = {
    'none': lambda b: len(b),
    'gzip-6': lambda b: len(deflate_raw(b, 6)) + 18, 'gzip-9': lambda b: len(deflate_raw(b, 9)) + 18, 'deflate-raw-9': lambda b: len(deflate_raw(b, 9)),
    'brotli-5': lambda b: len(brotli.compress(b, quality=5)), 'brotli-11': lambda b: len(brotli.compress(b, quality=11, mode=brotli.MODE_TEXT)),
    'zstd-3': lambda b: len(zstd.ZstdCompressor(level=3).compress(b)), 'zstd-19': lambda b: len(zstd.ZstdCompressor(level=19).compress(b)),
    'zstd-19+dict': lambda b: len(zstd.ZstdCompressor(level=19, dict_data=zd).compress(b)), 'deflate-9+preset': lambda b: len(deflate_raw(b, 9, zdict32)),
}
btops = tops[:2]; n_items = 0; groups = dict(cell=[], sub=[], container=[])
for t in btops:
    allc = []
    for s in h.subs(t):
        sub_ts = []
        for c in h.cells(s): tt = titles_of(c); groups['cell'].append(tt); sub_ts += tt
        groups['sub'].append(sub_ts); allc += sub_ts
    groups['container'].append(allc); n_items += len(allc)
Bres = dict(n_titles=n_items, containers=btops, blocks={g: len(v) for g, v in groups.items()}, bytes_per_title={})
for g, blocks in groups.items():
    for en, ef in ENC.items():
        enc = [ef(b) for b in blocks]
        for cn, cf in COMP.items():
            if '+' in cn and g != 'cell' and en != 'nl': continue
            if cn in ('brotli-11', 'zstd-19') and g != 'cell' and en not in ('nl', 'front', 'global_ids'): continue
            Bres['bytes_per_title'][f'{g}|{en}|{cn}'] = sum(cf(b) for b in enc) / n_items
        log('B', g, en)
R['encodings'] = Bres; (RES / 'openalex.partial.json').write_text(json.dumps(R))
# block size curve: nl blocks of k consecutive cells, deflate-raw-9 / brotli-11 / zstd-19
flat = groups['cell']; curve = {}
for k in (1, 2, 4, 8, 16, 32, 64, 256):
    blocks = [enc_nl(sum(flat[i:i + k], [])) for i in range(0, len(flat), k)]
    curve[k] = {cn: sum(COMP[cn](b) for b in blocks) / n_items for cn in ('deflate-raw-9', 'brotli-11', 'zstd-19')}; curve[k]['mean_titles'] = n_items / len(blocks)
R['block_size_curve'] = curve; log('curve', curve); (RES / 'openalex.partial.json').write_text(json.dumps(R))

# ------------------------------------------------------------------ C. the tiers' real payloads and tile granularity
sys.path.insert(0, str(Path(__file__).parent))
import build as bld
src = bld.OpenAlexWorld(h, oa)
def payloads(top):
    """raw payload bytes per cell for the three tiers of one container"""
    out = []
    for s in h.subs(top):
        for c in h.cells(s):
            info = src.cell(c); out.append(dict(sub=s, cell=c, n=info['n'], pv=bld.preview_payload([info]), nm=(info['name'] + '\n').encode() + b'\0' * 6, tt=bld.titles_payload(info), rc=bld.records_payload(info)))
    return out
gz = lambda b: len(deflate_raw(b, 9)); br = lambda b: len(brotli.compress(b, quality=11)); br5 = lambda b: len(brotli.compress(b, quality=5))
P = {t: payloads(t) for t in tops}; log('payloads')
def layout_sizes(top, tier):
    """compressed sizes under each granularity for one container: dict layout -> list of (unit key, bytes)"""
    cells = P[top]; key = tier; res = {}
    res['container'] = {('c', top): dict(gz=gz(b''.join(c[key] for c in cells)), br=br(b''.join(c[key] for c in cells)), raw=sum(len(c[key]) for c in cells))}
    res['sub'] = {}
    for s in h.subs(top):
        b = b''.join(c[key] for c in cells if c['sub'] == s); res['sub'][('s', s)] = dict(gz=gz(b), br=br(b), raw=len(b))
    res['cell'] = {('f', c['cell']): dict(gz=gz(c[key]), br=br(c[key]), raw=len(c[key])) for c in cells}
    return res
S = {t: {tier: layout_sizes(t, tier) for tier in ('pv', 'tt', 'rc')} for t in tops}; log('layout sizes')
# per item / per cell storage by tier and granularity
stor = {}
items = sum(c['n'] for t in tops for c in P[t]); ncell = sum(len(P[t]) for t in tops)
for tier in ('pv', 'tt', 'rc'):
    for g in ('container', 'sub', 'cell'):
        for cdc in ('raw', 'gz', 'br'):
            tot = sum(v[cdc] for t in tops for v in S[t][tier][g].values()); nfiles = sum(len(S[t][tier][g]) for t in tops)
            stor[f'{tier}|{g}|{cdc}'] = dict(bytes_per_item=tot / items, bytes_per_cell=tot / ncell, files_per_million_items=nfiles / items * 1e6,
                                             disk_per_item_4k=sum(-(-v[cdc] // 4096) * 4096 for t in tops for v in S[t][tier][g].values()) / items)
R['storage'] = dict(sample_items=items, sample_cells=ncell, sample_containers=len(tops), by=stor,
                    names_only=dict(raw=sum(len(c['nm']) for t in tops for c in P[t]) / ncell, gz=sum(gz(b''.join(c['nm'] for c in P[t])) for t in tops) / ncell))
# flights: enter 1 container, look at 30 cells (runs inside 3 neighbouring sub-containers), peek 5 of them, open 3 items in 2 of the peeked cells
def flight(top, r):
    subs = list(h.subs(top)); s0 = int(r.integers(0, max(1, len(subs) - 2))); ss = subs[s0:s0 + 3]; look = []
    for s in ss:
        cs = list(h.cells(s)); a = int(r.integers(0, max(1, len(cs) - 10))); look += cs[a:a + 10]
    look = look[:30]; peek = list(r.choice(look, min(5, len(look)), replace=False)); opened = [peek[0], peek[0], peek[1 % len(peek)]]
    return dict(top=top, look=look, peek=peek, open=opened)
LAY = {}
def add(name, req, wire): d = LAY.setdefault(name, dict(requests=[], bytes=[])); d['requests'].append(req); d['bytes'].append(wire)
r = np.random.default_rng(7)
for it in range(240):
    top = tops[it % len(tops)]; f = flight(top, r); cells = {c['cell']: c for c in P[top]}; sub_of = lambda c: cells[c]['sub']
    for cdc in ('gz', 'br', 'raw'):
        # one file per container per tier: 1 + 1 + 1 requests, whole files
        add(f'file per container|{cdc}', 3, sum(S[top][t]['container'][('c', top)][cdc] for t in ('pv', 'tt', 'rc')))
        # one file per sub-container per tier: previews for every sub of the container on entry (all its cells are in view), titles / records per sub touched
        nsub = len(list(h.subs(top))); ps = {sub_of(c) for c in f['peek']}; os_ = {sub_of(c) for c in f['open']}
        add(f'file per sub-container|{cdc}', nsub + len(ps) + len(os_), sum(v[cdc] for v in S[top]['pv']['sub'].values()) + sum(S[top]['tt']['sub'][('s', s)][cdc] for s in ps) + sum(S[top]['rc']['sub'][('s', s)][cdc] for s in os_))
        # one file per leaf per tier: a preview file for each cell of the container (entering shows them all), titles per peeked, records per opened cell
        add(f'file per leaf|{cdc}', len(cells) + len(f['peek']) + len(set(f['open'])), sum(v[cdc] for v in S[top]['pv']['cell'].values()) + sum(S[top]['tt']['cell'][('f', c)][cdc] for c in f['peek']) + sum(S[top]['rc']['cell'][('f', c)][cdc] for c in set(f['open'])))
        add(f'file per leaf, previews only for the 30 looked at|{cdc}', len(f['look']) + len(f['peek']) + len(set(f['open'])), sum(S[top]['pv']['cell'][('f', c)][cdc] for c in f['look']) + sum(S[top]['tt']['cell'][('f', c)][cdc] for c in f['peek']) + sum(S[top]['rc']['cell'][('f', c)][cdc] for c in set(f['open'])))
    # packed (recommended): one preview pack per container fetched whole (cell table + per-sub title blocks, each deflated; index inside), titles / records packs read by range per cell
    pvpack = 8 + 4 * (nsub + 2) + gz(bld.cells_table([dict(n=c['n'], name=c['nm'].split(b'\n')[0].decode(), icon=0, sub=0, tt=0, rc=0) for c in P[top]])) + sum(S[top]['pv']['sub'][('s', s)]['gz'] for s in h.subs(top))
    add('packed blocks by range (recommended)|gz', 1 + len(f['peek']) + len(set(f['open'])), pvpack + sum(S[top]['tt']['cell'][('f', c)]['gz'] for c in f['peek']) + sum(S[top]['rc']['cell'][('f', c)]['gz'] for c in set(f['open'])))
    # uncompressed files read by byte range (offset index fetched once per tier)
    add('uncompressed, byte ranges|raw', 3 + 1 + len(f['peek']) + len(set(f['open'])), 3 * 4 * (len(cells) + 1) + S[top]['pv']['container'][('c', top)]['raw'] + sum(S[top]['tt']['cell'][('f', c)]['raw'] for c in f['peek']) + sum(S[top]['rc']['cell'][('f', c)]['raw'] for c in set(f['open'])))
R['flight'] = {k: dict(requests_median=float(np.median(v['requests'])), requests_p90=float(np.percentile(v['requests'], 90)), bytes_median=float(np.median(v['bytes'])), bytes_p90=float(np.percentile(v['bytes'], 90))) for k, v in LAY.items()}
R['flight_spec'] = 'enter 1 container (all its cells get a preview), look at 30 cells in 3 neighbouring sub-containers, peek 5 of them, open 3 items in 2 of the peeked cells; 240 flights over 12 random containers'
R['seconds'] = round(time.time() - t0); (RES / 'openalex.json').write_text(json.dumps(R, indent=1)); (RES / 'openalex.partial.json').unlink(missing_ok=True); log('done')
