"""CPU-only bridge from saved ShuffleSnap assignments to the interactive HexMap.
No embedding model or new assignment. Validates identity before writing a sidecar.
"""
import argparse
import gzip
import json
from pathlib import Path
import numpy as np

CELL = np.dtype('i2,i2,u2,u2,u4,3u1,V5')
META = np.dtype('i2,i2,u2,u2')
THUMB = np.dtype('u4,u4,u2,u2')


def build(root, name, audit):
    folder = root/'shufflesnap'
    tiled = folder/'tiled'/name
    source = root/name
    cfg = json.loads((tiled/'manifest.json').read_text())
    w, h = cfg['gridW'], cfg['gridH']
    a = np.load(folder/'out'/f'{name}_layout_quality_a1.00.npz')
    idx = a['keep_idx']
    pos = a['gy'].astype(np.int64)*w + a['gx']
    cells = np.fromfile(source/'cells.bin', dtype=CELL)
    assert len(cells) == int(a['n_total'])
    assert len(idx) == w*h == cfg['nCells'] and len(np.unique(idx)) == len(idx)
    assert idx.min() >= 0 and idx.max() < len(cells)
    assert 0 <= a['gx'].min() and a['gx'].max() < w and 0 <= a['gy'].min() and a['gy'].max() < h
    assert np.array_equal(np.sort(pos), np.arange(w*h))
    grid = np.empty(w*h, dtype=CELL)
    grid[pos] = cells[idx]
    meta = np.fromfile(tiled/'meta.bin', dtype=META)
    for col in META.names:
        np.testing.assert_array_equal(grid[col], meta[col])
    result = dict(source=name, cells=len(cells), retained=len(idx), omitted=len(cells)-len(idx),
                  grid=[w,h], regions=len(np.unique(meta['f2'])), summed_counts=int(meta['f3'].sum()))
    refs = grid['f4']
    thumbs = np.fromfile(tiled/'thumbs.bin', dtype=THUMB)
    assert len(thumbs) == w*h and np.all(thumbs['f1'] > 0)
    np.testing.assert_array_equal(thumbs['f2'], (refs >> 14) & 16383)
    np.testing.assert_array_equal(thumbs['f3'], refs >> 28)
    if audit:
        from PIL import Image
        assert name == 'relaion514m'
        store = root/'stores'/name/'relaion'
        assert np.all(thumbs['f3'] == 0)
        by_shard = np.argsort(thumbs['f2'], kind='stable')
        for ix in np.split(by_shard, np.flatnonzero(np.diff(thumbs['f2'][by_shard]))+1):
            stem = store/f"{int(thumbs['f2'][ix[0]]):04d}"
            offs = np.fromfile(stem.with_suffix('.offsets.u64'), '<u8')
            row = refs[ix] & 16383
            np.testing.assert_array_equal(offs[row], thumbs['f0'][ix])
            np.testing.assert_array_equal(offs[row+1]-offs[row], thumbs['f1'][ix])
            assert offs[-1] == stem.with_suffix('.blob').stat().st_size
        result['checked_ranges'] = len(thumbs)
        count = 0
        for l in cfg['pyramid']['levels']:
            for ty in range(l['ny']):
                for tx in range(l['nx']):
                    with Image.open(tiled/'tiles'/str(l['z'])/f'{tx}_{ty}.jpg') as im:
                        im.load()
                        assert im.size == (min(512,l['w']-tx*512), min(512,l['h']-ty*512))
                    count += 1
        result['decoded_tiles'] = count
        # Recheck excluded cells against actual atlas alpha, independently of cached layout.
        missing = np.ones(len(cells), dtype=bool)
        missing[idx] = False
        omitted = cells[missing]
        result['omitted_members'] = int(omitted['f3'].sum())
        q, r = omitted['f0'], omitted['f1']
        sheet = (q.astype(np.int64)//16)*65536 + r//16
        order = np.argsort(sheet)
        valid = 0
        for ix in np.split(order,np.flatnonzero(np.diff(sheet[order]))+1):
            file = source/'atlas'/'32'/f'{q[ix[0]]//16}_{r[ix[0]]//16}.webp'
            if not file.exists():
                continue
            with Image.open(file) as im:
                if 'A' not in im.getbands():
                    valid += len(ix)
                else:
                    mask = np.asarray(im.getchannel('A')).reshape(16,32,16,32).max((1,3))
                    valid += int(np.count_nonzero(mask[r[ix]%16,q[ix]%16]))
        result['omitted_with_atlas_pixels'] = valid
    a2 = meta.reshape(h,w)
    for gap in [1,8,32]:
        pairs = [(a2[:,gap:],a2[:,:-gap]),(a2[gap:],a2[:-gap])]
        n = sum(x.size for x,y in pairs)
        same = close = 0
        for x,y in pairs:
            q = x['f0'].astype(int)-y['f0']
            r = x['f1'].astype(int)-y['f1']
            same += np.count_nonzero(x['f2']==y['f2'])
            close += np.count_nonzero(np.maximum.reduce([abs(q),abs(r),abs(q+r)])<=1)
        result[str(gap)] = dict(pairs=n, same_region=same/n, adjacent_hex=close/n)
    # Grid order encodes both destination coordinates, no per-point grid buffer.
    points = np.zeros(w*h, dtype='i2,i2,3u1,u1')
    points['f0'],points['f1'],points['f2'] = grid['f0'],grid['f1'],grid['f5']
    payload = gzip.compress(points.tobytes(), compresslevel=2, mtime=0)
    result['bytes'] = len(payload)
    path = tiled/'overview-v1.bin.gz'
    tmp = path.with_suffix('.tmp')
    tmp.write_bytes(payload)
    tmp.replace(path)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path('/data2/hunt-lab/hexmap'))
    parser.add_argument('--audit-relaion',action='store_true')
    args = parser.parse_args()
    for name in ['monet104-plus8','treeoflife233m','relaion514m']:
        print(json.dumps(build(args.root,name,args.audit_relaion and name=='relaion514m')),flush=True)
