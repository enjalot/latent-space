"""Per-work records of an OpenAlex row set, in its row order, from the candidate pool's metadata parquets
(columns title, doi, year, type, field, topic, store_row). Fields: t title, y year, d DOI (link), f field, tp topic, ty type (left
out for articles); empty values left out. Also writes titles.bin / titles.off (u64) for the naming steps.

    python configs/prep/openalex_records.py <pool metadata dir> <rows.i64.npy: store row of row i> <out dir>
"""
import glob, json, sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

meta, rows_p, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
rows = np.load(rows_p); n = len(rows); inv = np.full(int(rows.max()) + 1, -1, np.int64); inv[rows] = np.arange(n)
recs = [b'{}'] * n; titles = [b''] * n; seen = 0
for k, f in enumerate(sorted(glob.glob(f'{meta}/*.parquet'))):
    t = pq.read_table(f, columns=['title', 'doi', 'year', 'type', 'field', 'topic', 'store_row']).to_pydict(); sr = np.asarray(t['store_row'], np.int64)
    ok = sr <= rows.max(); i_of = np.where(ok, inv[np.minimum(sr, len(inv) - 1)], -1)
    for j in np.flatnonzero(i_of >= 0).tolist():
        d = dict(t=t['title'][j], y=t['year'][j], d=t['doi'][j], f=t['field'][j], tp=t['topic'][j], ty=t['type'][j])
        if d['ty'] == 'article':
            d['ty'] = None
        if d['d']:
            d['d'] = d['d'] if d['d'].startswith('http') else 'https://doi.org/' + d['d']
        i = int(i_of[j]); recs[i] = json.dumps({a: b for a, b in d.items() if b not in (None, '')}, ensure_ascii=False, separators=(',', ':')).encode()
        titles[i] = (d['t'] or '').encode(); seen += 1
    if k % 50 == 0:
        print(k, seen, flush=True)
assert seen == n, (seen, n)
out.mkdir(parents=True, exist_ok=True)
for name, items in (('openalex', recs), ('titles', titles)):
    off = np.zeros(n + 1, np.uint64); np.cumsum([len(r) for r in items], out=off[1:])
    with open(out / (name + ('.rec' if name == 'openalex' else '.bin')), 'wb') as fh:
        for a in range(0, n, 1 << 20):
            fh.write(b''.join(items[a:a + (1 << 20)]))
    off.tofile(out / (name + '.off')); print(name, n, 'records', int(off[-1]), 'bytes')
