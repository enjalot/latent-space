"""OpenAlex tight-frame variant: 1-99 percentile frame (the default 0.1-99.9 frame is stretched by far-out islands)."""
import json
import numpy as np
from common import *
raw2 = np.load(OUT / 'openalex-2m/raw3d.f32.npy')
fr = compute_frame(raw2, pct=(1, 99))
for s in ['openalex-2m', 'openalex-24m']:
    p = OUT / s / 'raw3d.f32.npy'
    if not p.exists(): continue
    u = to_unit(np.load(p, mmap_mode='r'), fr)
    save(s, 'coords3d_tight.f32.npy', u)
    fr2 = {**fr, 'clipped_frac': float(((u <= 0) | (u >= 1)).any(1).mean()), 'fitted_on': 'openalex-2m'}
    write_json(OUT / s / 'frame_tight.json', fr2)
    print(s, fr2)
