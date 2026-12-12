"""Small, read-only MONET experiment. Use the existing ShuffleSnap venv, NumPy only."""
import argparse
from members import reader
import json
import struct
from pathlib import Path

import numpy as np

parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, default=Path('/data2/hunt-lab'))
parser.add_argument('--out', type=Path, required=True, help='private sample directory')
args = parser.parse_args()
base = args.root / 'hexmap/monet104-base'
grid = args.root / 'hexmap/shufflesnap/tiled/monet104m'
store = args.root / 'monet-thumbs128'
manifest = json.loads((grid/'manifest.json').read_text())
W, H = manifest['gridW'], manifest['gridH']
meta = np.memmap(grid/'meta.bin', mode='r', dtype='i2,i2,u2,u2', shape=(H,W))
refs = np.memmap(grid/'thumbs.bin', mode='r', dtype='u4,u4,u2,u2', shape=(H,W))

# Independent uniform grid samples with positive horizontal and vertical offsets.
rng = np.random.default_rng(42)
report = dict(layout=json.loads((grid/'layout_meta.json').read_text()), locality={}, pages={})
for gap in (1, 8, 32, 128, 512):
    y = rng.integers(H-gap, size=100_000)
    x = rng.integers(W-gap, size=len(y))
    a = np.tile(meta[y,x], 2)
    b = np.concatenate([meta[y,x+gap], meta[y+gap,x]])
    q = a['f0'].astype(int) - b['f0']
    r = a['f1'].astype(int) - b['f1']
    d = np.maximum.reduce([abs(q), abs(r), abs(q+r)])
    report['locality'][gap] = dict(same_hex=float(np.mean(d == 0)), within_one=float(np.mean(d <= 1)),
                                 same_region=float(np.mean(a['f2'] == b['f2'])),
                                 hex_distance_p50_p95_p99=np.percentile(d, [50,95,99]).tolist())

X, Y, side = 4992, 4992, 32
source = reader(base, store, refs, meta)
sample = {(x,y): source(X+x,Y+y) for y in range(side) for x in range(side)}
report['unique_refs'] = len({ref for ref, _ in sample.values()})
report['sample'] = [X,Y,side]
args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
# Page-local relative byte offsets. One file per sample size simulates a local shard.
# The small page directory models the part of a hierarchical index already fetched.
for size in (4,8,16):
    data = bytearray()
    pages = {}
    for y in range(0,side,size):
        for x in range(0,side,size):
            header, body = bytearray(b'SSP1'), bytearray()
            header.extend(struct.pack('<IIHH', X+x, Y+y, size, size))
            for j in range(y,y+size):
                for i in range(x,x+size):
                    ref, blob = sample[i,j]
                    header.extend(struct.pack('<III', ref, len(body), len(blob)))
                    body.extend(blob)
            pages[x,y] = (len(data), len(header)+len(body))
            data.extend(header+body)
    path = args.out/f'pages-{size}.bin'
    path.write_bytes(data)
    directory = {f'{X+x},{Y+y}': p for (x,y),p in pages.items()}
    path.with_suffix('.json').write_text(json.dumps(directory))
    with path.open('rb') as f:
        for (x,y),(start,n) in pages.items():
            f.seek(start)
            page = f.read(n)
            assert struct.unpack_from('<4sIIHH',page) == (b'SSP1',X+x,Y+y,size,size)
            for k in range(size*size):
                ref, off, count = struct.unpack_from('<III',page,16+k*12)
                p = 16+12*size*size+off
                assert (ref,page[p:p+count]) == sample[x+k%size,y+k//size]
    def compare(points):
        p = {(x//size*size,y//size*size) for x,y in points}
        rows = {(y,(x+X)//64) for x,y in points}
        return dict(direct_reads=len(points)+len(rows), direct_bytes=sum(len(sample[k][1]) for k in points)+768*len(rows),
                    page_reads=len(p), page_bytes=sum(pages[k][1] for k in p))
    report['pages'][size] = dict(full=compare(sample), viewport=compare([(x,y) for y in range(6,15) for x in range(5,20)]),
                                pan=compare([(x,y) for y in range(6,15) for x in range(5,32)]), pick=compare([(5,6)]))
print(json.dumps(report,indent=2))
