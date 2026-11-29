"""bl-1m: reuse the existing BL 3D UMAP + the release frame; verify against row_to_voxel.bin."""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json
import numpy as np
from common import *

PACK = f'{CFG.bl_release}/chunks/bl-siglip2-160-stream-20260907a'
raw = np.load(f'{CFG.scope3d_data}/umap/bl/umap-001/coords3d.npy')
man = json.load(open(PACK + '/manifest.json'))
frame = man['world']['frame']
unit = to_unit(raw, frame)
v = np.memmap(PACK + '/row_to_voxel.bin', dtype=np.dtype([('chunk', '<u4'), ('local', '<u2'), ('pad', '<u2')]), mode='r')
ch, lo = v['chunk'].astype(np.int64), v['local'].astype(np.int64)
vox = np.stack([(ch % 10) * 16 + lo % 16, (ch // 10 % 10) * 16 + lo // 16 % 16, (ch // 100) * 16 + lo // 256], 1).astype(np.uint8)
mine = np.minimum((unit.astype(np.float64) * 160).astype(np.int64), 159)
agree = float((mine == vox).all(1).mean())
print('voxel agreement with row_to_voxel.bin', agree, 'occupied', len(np.unique(vox.astype(np.int64) @ [1, 160, 25600])))
save('bl-1m', 'coords3d.f32.npy', unit)
save('bl-1m', 'voxel160.u8.npy', vox)
write_json(OUT / 'bl-1m/frame.json', frame)
write_json(OUT / 'bl-1m/meta.json', {
    'n': len(unit), 'coords_source': f'{CFG.scope3d_data}/umap/bl/umap-001/coords3d.npy',
    'layout': 'umap 0.6dev CPU n_neighbors=25 min_dist=0 cosine seed=42 on raw SigLIP2 1152-d',
    'frame_source': PACK + '/manifest.json world.frame',
    'embeddings': str(CFG.bl_substrate), 'rows': 'identity (row i = embedding row i); rows.npy not stored',
    'voxel160': 'integer (x,y,z) at 160^3 decoded from row_to_voxel.bin (chunk x-fastest in 10^3, local x-fastest in 16^3)',
    'voxel160_matches_coords_frac': agree,
    'thumbs': f"{CFG.scope3d_data}/points/bl/points.parquet row i -> (subset, global_idx) -> {CFG.bl_release}/thumbs/bl/<subset>/ (reader: game scripts/build-clusters.py)"})
