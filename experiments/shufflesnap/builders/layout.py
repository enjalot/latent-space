"""Validate the common source-to-grid mapping before publishing derived files."""
import numpy as np


def validate_layout(data, source_count):
    w, h = int(data['grid_w']), int(data['grid_h'])
    ids, x, y = data['keep_idx'], data['gx'], data['gy']
    if int(data['n_total']) != source_count or min(w,h) < 1 or max(w,h) > 65535:
        raise ValueError("Grid or source dimensions changed")
    if any(v.shape != (w*h,) or v.dtype.kind not in 'iu' for v in (ids,x,y)):
        raise ValueError("Expected one integer source and destination per grid cell")
    if ids.min()<0 or ids.max()>=source_count or len(np.unique(ids)) != w*h:
        raise ValueError("Invalid source index or repeated cell")
    if x.min()<0 or x.max()>=w or y.min()<0 or y.max()>=h or len(np.unique(y.astype('i8')*w+x)) != w*h:
        raise ValueError("Invalid or repeated destination")
