"""Small data files the four pages read (geometry and strings only; nothing here is a design claim).
  shells.json   8 cuboid shells of the British Library Voronoi world (wrap2 tight shell + room + leaf cells), as geometry
  names.json    OpenAlex container signs: 152 (level 1) and 2,003 (level 2) from the s5b label-made signs
  cells.json    two rooms of 320 cells: OpenAlex (one subfield, 10 titles per cell, grouped by topic) and Wikipedia
                (article titles, 10 per cell in file order) plus the text of the first passage
  scale/        100,000 OpenAlex titles with map positions, and 2,000 sign positions (k-means of those positions) named
                by the commonest topic among their members
  venv/bin/python build_data.py"""
import json, glob, os, re, collections
import numpy as np, pyarrow.parquet as pq
R = '/data2/hunt-lab/text/render/'; OUT = R + 'pagedata/'; os.makedirs(OUT + 'scale', exist_ok=True)
rng = np.random.default_rng(7)

# ---- shells -------------------------------------------------------------------------------------------------------------
W = '/data2/hunt-lab/cluster/proto-aux/shapes/world-v3-voronoi/'
w2 = json.load(open(W + 'wrap2.json')); blob = np.fromfile(W + 'wrap2.bin', dtype=np.uint8).reshape(-1, 4)
sh = json.load(open(W + 'shapes.json')); sblob = np.fromfile(W + 'shapes.bin', dtype=np.uint8).reshape(-1, 4)
recs = []
for i, (c, s) in enumerate(zip(w2['clusters'], sh['clusters'])):
    t = blob[c['t']['off']:c['t']['off'] + c['t']['n'], :3]; ext = t.max(0) - t.min(0) + 1
    recs.append(dict(i=i, n=int(c['n']), G=c['t']['G'], faces=int(c['t']['n']), ext=ext.tolist(), flat=float(ext.min() / ext.max())))
# eight that differ: the biggest, the smallest, the flattest, the most cubic, the tallest, the widest, and two near the median
by = lambda k: sorted(recs, key=k)
picks = []
for r in (by(lambda r: -r['faces'])[0], by(lambda r: r['faces'])[3], by(lambda r: r['flat'])[0], by(lambda r: -r['flat'])[0], by(lambda r: -r['ext'][1] / max(r['ext'][0], r['ext'][2]))[0],
          by(lambda r: -max(r['ext'][0], r['ext'][2]) / r['ext'][1])[0], *by(lambda r: abs(r['faces'] - np.median([q['faces'] for q in recs])))[:6]):
    if r['i'] not in [p['i'] for p in picks] and len(picks) < 8: picks.append(r)
shells = []
for r in picks:
    c, s = w2['clusters'][r['i']], sh['clusters'][r['i']]
    cut = lambda q: blob[q['off']:q['off'] + q['n'], :3].flatten().tolist()
    shells.append(dict(index=r['i'], leaves=int(c['n']), g=int(c['g']), shell=dict(G=c['t']['G'], pad=c['t']['pad'], cells=cut(c['t'])), room=dict(G=c['r']['G'], pad=c['r']['pad'], cells=cut(c['r'])),
                       leafCells=sblob[s['off']:s['off'] + s['n']].flatten().tolist()))
json.dump(dict(source='world-v3-voronoi wrap2 (British Library), used as geometry only', shells=shells), open(OUT + 'shells.json', 'w'), separators=(',', ':'))
print('shells', [(s['index'], s['leaves'], s['shell']['G'], len(s['shell']['cells']) // 3) for s in shells])

# ---- names --------------------------------------------------------------------------------------------------------------
S5 = '/data2/latent-basemap-research/openalex-search-20261122/s5b/'
names = {}
for lvl in ('l1', 'l2'):
    d = json.load(open(S5 + f'{lvl}-L-skel-cos-p1q0.labels.json'))
    names[lvl] = [dict(sign=x['sign'], size=x['size'], field=x['field'][0]['label'], topic=x['topic'][0]['label']) for x in d]
final = '/data2/hunt-lab/text/naming/openalex/final/'
names['source'] = 'label-made signs, /data2/latent-basemap-research/openalex-search-20261122/s5b/l{1,2}-L-skel-cos-p1q0.labels.json'
json.dump(names, open(OUT + 'names.json', 'w'), ensure_ascii=False, separators=(',', ':'))
L = np.array([len(x['sign']) for x in names['l1']]); print('names l1', len(L), 'chars median', np.median(L), 'p90', np.percentile(L, 90), 'max', L.max(), '| l2', len(names['l2']))

# ---- cells --------------------------------------------------------------------------------------------------------------
A = '/data2/hunt-lab/scale/openalex-2m/'
off = np.load(A + 'titles.offsets.u64.npy'); tb = np.memmap(A + 'titles.utf8.bin', dtype=np.uint8, mode='r')
title = lambda i: bytes(tb[int(off[i]):int(off[i + 1])]).decode('utf8', 'replace')
vocab = json.load(open(A + 'label_vocab.json')); sub = np.load(A + 'subfield.u16.npy'); topic = np.load(A + 'topic.u16.npy')
NC, PER = 320, 10
target = [i for i, n in enumerate(vocab['subfield']['names']) if n == 'Ecology'] or [int(np.bincount(sub).argmax())]
rows = np.flatnonzero(sub == target[0]); rows = rows[np.argsort(topic[rows], kind='stable')]
step = len(rows) // (NC * PER); rows = rows[::max(1, step)][:NC * PER]
oa = [dict(topic=vocab['topic']['names'][int(topic[rows[k * PER]])], titles=[title(int(r)) for r in rows[k * PER:(k + 1) * PER]]) for k in range(NC)]
def clean(t): t = re.sub(r'^\[CLS\]\s*|\s*\[SEP\]$', '', t); t = re.sub(r' ##', '', t); t = re.sub(r" ([,.;:!?)%'])", r'\1', t); return re.sub(r"([(']) ", r'\1', t)
tab = pq.read_table(sorted(glob.glob('/data/chunks/wikipedia-en-chunked-120/train/*.parquet'))[7], columns=['title', 'chunk_text', 'chunk_index']).slice(200000, 400000).to_pydict()
seen, wk = {}, []
for t, x, ci in zip(tab['title'], tab['chunk_text'], tab['chunk_index']):
    if t not in seen: seen[t] = clean(x)[:260]
arts = list(seen.items())[:NC * PER]
wk = [dict(topic=arts[k * PER][0], titles=[a[0] for a in arts[k * PER:(k + 1) * PER]], passage=arts[k * PER][1]) for k in range(NC)]
json.dump(dict(openalex=dict(what=f"OpenAlex, subfield {vocab['subfield']['names'][target[0]]}: {NC} cells of {PER} titles, in topic order", cells=oa),
               wikipedia=dict(what=f'Wikipedia: {NC} cells of {PER} article titles in file order, with the first passage of the first', cells=wk)), open(OUT + 'cells.json', 'w'), ensure_ascii=False, separators=(',', ':'))
print('cells', len(oa), len(wk), oa[0]['titles'][:2], wk[0]['titles'][:3], wk[0]['passage'][:80])

# ---- scale --------------------------------------------------------------------------------------------------------------
N, K = 100_000, 2000
xyz = np.load(A + 'coords3d_tight.f32.npy', mmap_mode='r')[:N].astype(np.float32)
ts = [title(i).encode() for i in range(N)]; o = np.zeros(N + 1, np.uint32); o[1:] = np.cumsum([len(t) for t in ts])
open(OUT + 'scale/titles.utf8.bin', 'wb').write(b''.join(ts)); o.tofile(OUT + 'scale/titles.offsets.u32'); xyz.tofile(OUT + 'scale/xyz.f32')
cen = xyz[rng.choice(N, K, replace=False)].copy()
for it in range(12):
    d = ((xyz ** 2).sum(1)[:, None] - 2 * xyz @ cen.T + (cen ** 2).sum(1)[None]); a = d.argmin(1)
    for k in range(K):
        m = a == k
        if m.any(): cen[k] = xyz[m].mean(0)
a.astype(np.uint16).tofile(OUT + 'scale/assign.u16')
tp = topic[:N]; signs = []
for k in range(K):
    m = np.flatnonzero(a == k); best = collections.Counter(tp[m].tolist()).most_common(1)
    signs.append(dict(p=[round(float(v), 5) for v in cen[k]], n=int(len(m)), name=vocab['topic']['names'][best[0][0]] if best else 'empty'))
json.dump(dict(what='2,000 k-means centres of the 100,000 title positions (openalex-2m coords3d_tight rows 0..99,999); each named by the commonest OpenAlex topic among its members', signs=signs), open(OUT + 'scale/signs.json', 'w'), ensure_ascii=False, separators=(',', ':'))
print('scale', N, K, 'title bytes', int(o[-1]), 'sign chars median', np.median([len(s['name']) for s in signs]))
