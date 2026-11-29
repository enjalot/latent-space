"""How much does the frame percentile matter? Occupancy at G=16/32 for tighter frames (clipped points pile on faces)."""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json
import numpy as np
from common import *
res = {}
for s, src in [('bl-1m', f'{CFG.scope3d_data}/umap/bl/umap-001/coords3d.npy'), ('monet-2m', None), ('openalex-2m', str(OUT / 'openalex-2m/raw3d.f32.npy'))]:
    if src is None:  # un-normalise the shared-frame coords (clipping there touched 1.3e-6 of rows)
        raw = np.load(OUT / 'monet-2m/coords3d.f32.npy').astype(np.float64)
    else:
        raw = np.load(src)
    res[s] = []
    for pct in [(0.1, 99.9), (0.5, 99.5), (1, 99), (2.5, 97.5)]:
        fr = compute_frame(raw, pct=pct)
        u = to_unit(raw, fr)
        row = {'pct': list(pct), 'clipped_frac': float(((u <= 0) | (u >= 1)).any(1).mean()), 'raw_span_xyz': [fr['raw_extent'][i + 1] - fr['raw_extent'][i] for i in (0, 2, 4)]}
        for G in (16, 32):
            o = occupancy_from_ids(cell_ids(u, G), G)
            row[f'G{G}'] = {k: o[k] for k in ('occupied', 'occupied_frac', 'cells_ge10', 'median', 'max', 'gini_occupied')}
        res[s].append(row); print(s, row, flush=True)
write_json(f'{settings.REPO}/studies/scale/frame_sensitivity.json', res)
