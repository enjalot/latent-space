"""Assemble per-row labels + titles for the whole OpenAlex candidate pool (24.26M), in store-row order."""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import glob, time, json
import numpy as np, pyarrow as pa, pyarrow.parquet as pq, pyarrow.compute as pc
from common import *
B = f'{CFG.openalex}/candidate-pool/'
N = 24_260_000
t0 = time.time()
fs = sorted(glob.glob(B + 'metadata/*.parquet'))
tabs = [pq.read_table(f, columns=['store_row', 'title', 'field', 'subfield', 'topic', 'year']) for f in fs]
t = pa.concat_tables(tabs); del tabs
print('read', t.num_rows, time.time() - t0, flush=True)
sr = t['store_row'].to_numpy()
order = np.argsort(sr, kind='stable')
assert t.num_rows == N and (sr[order] == np.arange(N)).all(), 'store_row must be a permutation of the pool'
d = OUT / 'openalex-24m'; d.mkdir(exist_ok=True)
vocab = {}
for col, dt in [('field', np.uint8), ('subfield', np.uint16), ('topic', np.uint16)]:
    a = t[col].combine_chunks().dictionary_encode()
    names = a.dictionary.to_pylist()
    codes = a.indices.to_numpy(zero_copy_only=False)
    null = np.isnan(codes) if codes.dtype.kind == 'f' else np.zeros(len(codes), bool)
    codes = np.where(null, len(names), codes).astype(np.int64)
    if null.any(): names = names + ['(none)']
    # re-code so ids are sorted by name (stable across runs)
    perm = np.argsort(np.array(names, dtype=object)); inv = np.empty(len(perm), np.int64); inv[perm] = np.arange(len(perm))
    names = [names[i] for i in perm]; codes = inv[codes][order]
    assert len(names) <= np.iinfo(dt).max + 1
    save('openalex-24m', f'{col}.{np.dtype(dt).name[0]}{np.dtype(dt).itemsize*8}.npy'.replace('.u', '.u'), codes.astype(dt))
    vocab[col] = {'names': names, 'counts': np.bincount(codes, minlength=len(names)).tolist()}
    print(col, len(names), time.time() - t0, flush=True)
save('openalex-24m', 'year.i16.npy', t['year'].to_numpy(zero_copy_only=False)[order].astype(np.int16))
# topic -> subfield -> field hierarchy (majority parent)
tp = np.load(d / 'topic.u16.npy'); sf = np.load(d / 'subfield.u16.npy'); fd = np.load(d / 'field.u8.npy')
def parent(child, par, nc, npar):
    m = np.zeros((nc, npar), np.int64); np.add.at(m, (child, par), 1); return m.argmax(1).tolist()
vocab['topic_to_subfield'] = parent(tp, sf, len(vocab['topic']['names']), len(vocab['subfield']['names']))
vocab['subfield_to_field'] = parent(sf, fd, len(vocab['subfield']['names']), len(vocab['field']['names']))
write_json(d / 'label_vocab.json', vocab)
# titles: utf8 blob + u64 offsets (N+1), store-row order
titles = pc.fill_null(t['title'].combine_chunks().cast(pa.large_string()), '').take(pa.array(order))
if isinstance(titles, pa.ChunkedArray): titles = titles.combine_chunks()
off = np.frombuffer(titles.buffers()[1], dtype=np.int64, count=N + 1, offset=titles.offset * 8).astype(np.uint64)
blob = np.frombuffer(titles.buffers()[2], dtype=np.uint8)[int(off[0]):int(off[-1])]
off = off - off[0]
save('openalex-24m', 'titles.offsets.u64.npy', off)
(d / 'titles.utf8.bin').write_bytes(blob.tobytes())
print('titles bytes', len(blob), time.time() - t0, flush=True)
# 2M subset (store rows 260000..2259999) for convenience
s, e = 260_000, 2_260_000
for f in ['field.u8.npy', 'subfield.u16.npy', 'topic.u16.npy', 'year.i16.npy']:
    save('openalex-2m', f, np.load(d / f)[s:e])
save('openalex-2m', 'titles.offsets.u64.npy', off[s:e + 1] - off[s])
(OUT / 'openalex-2m/titles.utf8.bin').write_bytes(blob[int(off[s]):int(off[e])].tobytes())
write_json(OUT / 'openalex-2m/label_vocab.json', vocab)
for i in [0, 1, 1_999_999]:
    print(i, bytes(blob[int(off[s + i]):int(off[s + i + 1])]).decode(), '|', vocab['field']['names'][fd[s + i]], '|', vocab['topic']['names'][tp[s + i]])
print('done', time.time() - t0)
