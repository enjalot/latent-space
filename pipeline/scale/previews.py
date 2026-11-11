"""Log-density projections (xy, xz, yz) of each substrate -> /data2/hunt-lab/scale/previews/<name>.png"""
import numpy as np
from PIL import Image
from common import *
(OUT / 'previews').mkdir(exist_ok=True)
R = 384
for s in ['bl-1m', 'monet-2m', 'monet-19m', 'monet-104m', 'openalex-2m', 'openalex-24m']:
    p = OUT / s / 'coords3d.f32.npy'
    if not p.exists(): continue
    c = np.load(p, mmap_mode='r')
    panels = []
    for a, b in [(0, 1), (0, 2), (1, 2)]:
        h = np.zeros(R * R, np.int64)
        for st in range(0, len(c), 8_000_000):
            q = np.minimum((np.asarray(c[st:st + 8_000_000]) * R).astype(np.int64), R - 1)
            h += np.bincount(q[:, a] + R * (R - 1 - q[:, b]), minlength=R * R)
        v = np.log1p(h.reshape(R, R)); v = v / v.max()
        panels.append((255 * v ** 0.8).astype(np.uint8))
    img = np.concatenate([np.pad(x, 4, constant_values=40) for x in panels], 1)
    Image.fromarray(img).save(OUT / 'previews' / f'{s}.png')
    print(s)
