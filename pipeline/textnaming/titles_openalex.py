"""One-off: OpenAlex titles (and year) in map row order i (0..18,273,674), as one memory-mappable Arrow file.

  /data2/hunt-lab/cluster/venv/bin/python titles_openalex.py
  -> /data2/hunt-lab/text/naming/openalex/titles.arrow   columns: title (large_string), year (int16); row k is map row i = k
Map row i -> store row comes from the ruler's rows.i64.npy; the metadata parquets carry store_row.
"""
import glob
import numpy as np, pyarrow as pa, pyarrow.parquet as pq

POOL = '/data/openalex-denseon/20261012T073823Z/candidate-pool/metadata'
ROWS = '/data2/latent-basemap-research/ruler-20261109/i/q19/rows.i64.npy'
OUT = '/data2/hunt-lab/text/naming/openalex/titles.arrow'

R = np.load(ROWS); N = len(R); o = np.argsort(R); want = R[o]
titles = np.empty(N, object); year = np.zeros(N, np.int16); got = 0
for k, f in enumerate(sorted(glob.glob(POOL + '/*.parquet'))):
    t = pq.read_table(f, columns=['title', 'year', 'store_row']); sr = t['store_row'].to_numpy().astype(np.int64)
    pos = np.searchsorted(want, sr); pos[pos >= N] = 0; ok = want[pos] == sr
    i = o[pos[ok]]; tl = np.array(t['title'].to_pylist(), object)[ok]; titles[i] = tl
    year[i] = np.nan_to_num(t['year'].to_numpy(zero_copy_only=False).astype(np.float64)[ok]).astype(np.int16); got += int(ok.sum())
    if k % 50 == 0: print(k, got, flush=True)
print('matched', got, 'of', N)
tb = pa.table({'title': pa.array([x or '' for x in titles], pa.large_string()), 'year': pa.array(year)})
with pa.OSFile(OUT, 'wb') as s, pa.ipc.new_file(s, tb.schema) as w: w.write_table(tb)
print('wrote', OUT)
