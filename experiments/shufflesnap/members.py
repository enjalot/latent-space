"""Check native byte ranges against the actual members of the source hex."""
import bisect
import json
import numpy as np


def reader(base, store, refs, meta):
    # Reverse the existing byte ranges and check each recovered ref against the
    # source cell's actual member list. A production writer would carry refs directly.
    cells = np.memmap(base/'cells.bin', mode='r', dtype='i2,i2,u2,u2,V12')
    cell_keys = cells['f0'].astype('i8') * 65536 + cells['f1']
    order = cell_keys.argsort()
    keys = cell_keys[order]
    idx = np.memmap(base/'members.idx', mode='r', dtype='<u8') // 8
    shards = json.loads((base/'manifest.json').read_text())['files']['members']['shards']
    members = [np.memmap(base/s['url'], mode='r', dtype='<u4', shape=(s['bytes']//8,2)) for s in shards]
    starts = np.cumsum([0]+[len(m) for m in members]).tolist()

    def source(x, y):
        off, n, shard, sid = map(int, refs[y,x])
        assert n and sid == 0
        stem = store / f'{shard:04d}'
        offsets = np.fromfile(stem.with_suffix('.offsets.u64'), dtype='<u8')
        row = int(offsets.searchsorted(off, side='right')) - 1
        assert 0 <= row < 16384 and offsets[row] == off and offsets[row+1] == off+n
        q, r, cluster, count = map(int, meta[y,x])
        key = q*65536 + r
        i = order[keys.searchsorted(key)]
        assert cell_keys[i] == key and cells[i]['f2'] == cluster
        lo, hi = map(int, idx[i:i+2])
        candidates = []
        while lo < hi:
            j = bisect.bisect_right(starts, lo)-1
            end = min(hi, starts[j+1])
            part = members[j][lo-starts[j]:end-starts[j],0]
            candidates.extend(part[(part & 0x0fffffff) == ((shard << 14) | row)])
            lo = end
        assert len(candidates) == 1
        with stem.with_suffix('.blob').open('rb') as f:
            f.seek(off)
            data = f.read(n)
        assert len(data) == n
        return int(candidates[0]), data

    return source
