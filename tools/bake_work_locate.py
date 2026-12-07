"""Bake a work locator (work-locate-1, the format search.js reads) for a text bundle that has per-member work ids
(manifest.baked.ids: 5-byte ids in members order) but no locator: every work id, sorted, with its cell and (q, r).

    uv run --no-project --with numpy python tools/bake_work_locate.py <bundle> <bundle>/baked/work_locate baked/work_locate

Records (12 bytes): u40 work id, u24 cell (index in cells.bin), i16 q, i16 r; blocks of 2048 records; blocks.u64 holds
each block's first id; shards of 8192 blocks. index.json names files by <url prefix>/..., so the locator can live
outside the bundle (the page takes it from the map's config) or inside it (prefix 'baked/work_locate/').
"""
import json, os, sys, time
import numpy as np

src, out, prefix = sys.argv[1], sys.argv[2], sys.argv[3].rstrip('/') + '/'
os.makedirs(out, exist_ok=True)
t0 = time.time()
M = json.load(open(os.path.join(src, 'manifest.json')))
I = M['baked']['ids']; rb = I.get('record_bytes', 5)
raw = np.concatenate([np.fromfile(os.path.join(src, s['file']), dtype=np.uint8) for s in I['shards']])
n = raw.size // rb; raw = raw[: n * rb].reshape(n, rb)
wid = np.zeros(n, dtype=np.uint64)
for k in range(rb): wid |= raw[:, k].astype(np.uint64) << np.uint64(8 * k)
del raw
idx = np.fromfile(os.path.join(src, 'members.idx'), dtype='<u8') // 8          # member start of each cell, plus the end
assert idx[-1] == n, (idx[-1], n)
cells = np.fromfile(os.path.join(src, 'cells.bin'), dtype=np.uint8).reshape(-1, 20)
q = cells[:, 0:2].copy().view('<i2').ravel(); r = cells[:, 2:4].copy().view('<i2').ravel()
counts = np.diff(idx).astype(np.int64)
cell = np.repeat(np.arange(counts.size, dtype=np.uint32), counts)
print(f'{n:,} ids, {counts.size:,} cells, read in {time.time() - t0:.0f}s', flush=True)
order = np.argsort(wid, kind='stable'); wid = wid[order]; cell = cell[order]; del order
nz = wid > 0; wid = wid[nz]; cell = cell[nz]
dup = int((wid[1:] == wid[:-1]).sum())
print(f'sorted in {time.time() - t0:.0f}s; {dup:,} duplicate ids (the first kept by the page\'s binary search)', flush=True)
N = wid.size
rec = np.zeros((N, 12), dtype=np.uint8)
for k in range(5): rec[:, k] = (wid >> np.uint64(8 * k)) & np.uint64(255)
for k in range(3): rec[:, 5 + k] = (cell >> np.uint32(8 * k)) & np.uint32(255)
rec[:, 8:10] = q[cell].astype('<i2').view(np.uint8).reshape(-1, 2)
rec[:, 10:12] = r[cell].astype('<i2').view(np.uint8).reshape(-1, 2)
BR, SB = 2048, 8192
nb = (N + BR - 1) // BR
wid[::BR].astype('<u8').tofile(os.path.join(out, 'blocks.u64'))
shards = []
for s in range((nb + SB - 1) // SB):
    a, b = s * SB * BR, min(N, (s + 1) * SB * BR); f = f's{s}.bin'
    rec[a:b].tofile(os.path.join(out, f))
    shards.append({'file': prefix + f, 'bytes': (b - a) * 12, 'block_start': s * SB, 'blocks': (b - a + BR - 1) // BR, 'records': b - a})
json.dump({'version': 'work-locate-1', 'n_works': int(N), 'record_bytes': 12, 'block_records': BR, 'block_bytes': BR * 12,
           'n_blocks': int(nb), 'min_work_id': int(wid[0]), 'max_work_id': int(wid[-1]), 'blocks_file': prefix + 'blocks.u64',
           'shards': shards, 'source': {'bundle': M.get('name'), 'n_rows': M.get('n_rows')}},
          open(os.path.join(out, 'index.json'), 'w'), indent=1)
print(f'{N:,} works in {nb:,} blocks, {len(shards)} shards, {time.time() - t0:.0f}s', flush=True)
