"""Renumber cluster and family ids of a synthetic hexmap-1 bundle to 0..n-1 (the pipeline's baker assumes dense ids).
    python3 proto/hexmap/tools/densify_ids.py <bundle dir>   (numpy)"""
import json, sys
import numpy as np
D = sys.argv[1]
cl = json.load(open(f'{D}/clusters.json')); fa = json.load(open(f'{D}/families.json'))
cmap = {c['id']: i for i, c in enumerate(cl)}; fmap = {f['id']: i for i, f in enumerate(fa)}
lut = np.zeros(65536, np.uint16)
for o, n in cmap.items(): lut[o] = n
for c in cl: c['id'] = cmap[c['id']]; c['family'] = fmap[c['family']]
for f in fa:
    f['id'] = fmap[f['id']]
    if 'clusters' in f: f['clusters'] = [cmap[k] for k in f['clusters'] if k in cmap]
raw = np.fromfile(f'{D}/cells.bin', dtype=np.uint8).reshape(-1, 20)
ids = raw[:, 4:6].copy().view('<u2').ravel(); raw[:, 4:6] = lut[ids].astype('<u2').view(np.uint8).reshape(-1, 2)
raw.tofile(f'{D}/cells.bin')
json.dump(cl, open(f'{D}/clusters.json', 'w')); json.dump(fa, open(f'{D}/families.json', 'w'))
for k in ('manifest.json', ):
    m = json.load(open(f'{D}/{k}')); m.pop('baked', None); m['n_clusters'] = len(cl); m['n_families'] = len(fa); json.dump(m, open(f'{D}/{k}', 'w'), indent=1)
print('ok', len(cl), len(fa))
