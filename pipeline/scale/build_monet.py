"""MONET substrates from the existing 104M DINO-12M-head 3D projection. No layout is computed."""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import sys, time
import numpy as np
from common import *
from pca import fit_pca, l2

SRC = f'{CFG.monet_sandbox}/coords.f32.npy'
POOL = f'{CFG.monet_pool}/'
NPOOL = 19_344_847
t0 = time.time()
def log(*a): print(f'[{time.time()-t0:7.1f}s]', *a, flush=True)

raw = np.load(SRC, mmap_mode='r')
N = len(raw)
frame = compute_frame(np.asarray(raw))
log('frame', frame)
unit = to_unit(raw, frame)
clipped = float(((unit <= 0) | (unit >= 1)).any(1).mean())
log('clipped frac', clipped)
THUMB = (f"thumb for (shard, local_row): {CFG.monet_shards}/{{shard:04d}}.offsets.u64 [local_row:local_row+2] "
         "-> byte span in {shard:04d}.blob (256px webp; zero-length = failed decode). Reader: lsvoxel.monet_thumbs.MonetThumbStore "
         f"(~/code/latent-scope-3d/pipeline/src). HTTP: {CFG.lan}:5300 data server route /thumbs/monet/<shard*65536+local_row>.webp if that server is up.")
base = {'layout_source': SRC, 'layout': 'parametric-UMAP MLP head trained on 12M random rows (DINOv2 ViT-g/14 1536 -> PCA768), all 104M projected; frame shared across all monet-* substrates',
        'frame_fitted_on': 'all 103,816,750 rows', 'clipped_frac_104m': clipped, 'thumbs': THUMB}

# --- 104M
save('monet-104m', 'coords3d.f32.npy', unit)
write_json(OUT / 'monet-104m/frame.json', frame)
write_json(OUT / 'monet-104m/meta.json', {**base, 'n': N, 'rows': f'identity into the 104M row order: [0,19344847) = {CFG.monet_pool}, rest = {CFG.monet_complement} (row - 19344847); rows.npy not stored',
    'embeddings': {'pool': POOL + '{clip512.f32,dino1536.f16}.npy', 'complement': f'{CFG.monet_complement}/{{clip512.f32,dino1536.f16}}.npy'},
    'labels': '{pool-20m,pool-complement-88m}/{source,aesthetic,prov_shard_idx,prov_local_row}.npy',
    'voxel_pack_512': f'{CFG.scope3d_data}/chunks/monet-dino-basemap-full-12m-pca768-20260910a-512-web-20260910a'})
log('104m saved')

# --- 19M pool
save('monet-19m', 'coords3d.f32.npy', unit[:NPOOL])
write_json(OUT / 'monet-19m/frame.json', frame)
write_json(OUT / 'monet-19m/meta.json', {**base, 'n': NPOOL, 'rows': 'identity (row i = pool-20m row i); rows.npy not stored',
    'embeddings': POOL + 'dino1536.f16.npy (19344847x1536 f16), clip512.f32.npy (19344847x512 f32)',
    'labels': POOL + '{source.npy (<U22), aesthetic.npy (f32), prov_shard_idx.npy, prov_local_row.npy (i32)}'})

# --- 12M training draw
fp = np.load(f'{CFG.monet_random12m}/full_pos.npy')
save('monet-12m', 'coords3d.f32.npy', unit[fp])
save('monet-12m', 'full_pos.npy', fp)
write_json(OUT / 'monet-12m/frame.json', frame)
write_json(OUT / 'monet-12m/meta.json', {**base, 'n': len(fp), 'what': 'the 12M random rows the layout head was trained on (3.71M pool + 8.29M complement)',
    'rows': f'identity into {CFG.monet_random12m}/pca768-substrate.f16.npy (12Mx768 f16 unit norm); full_pos.npy = position in the 104M row order',
    'embeddings': f'{CFG.monet_random12m}/pca768-substrate.f16.npy'})
log('19m/12m saved')

# --- 2M pool sample
rng = np.random.default_rng(42)
rows = np.sort(rng.choice(NPOOL, 2_000_000, replace=False)).astype(np.int64)
save('monet-2m', 'rows.npy', rows)
save('monet-2m', 'coords3d.f32.npy', unit[rows])
write_json(OUT / 'monet-2m/frame.json', frame)
sh = np.load(POOL + 'prov_shard_idx.npy', mmap_mode='r')[rows].astype(np.uint16)
lr = np.load(POOL + 'prov_local_row.npy', mmap_mode='r')[rows].astype(np.uint16)
save('monet-2m', 'thumb_shard.u16.npy', sh); save('monet-2m', 'thumb_local_row.u16.npy', lr)
save('monet-2m', 'aesthetic.f32.npy', np.load(POOL + 'aesthetic.npy', mmap_mode='r')[rows])
src = np.load(POOL + 'source.npy', mmap_mode='r')[rows]
names, codes = np.unique(src, return_inverse=True)
save('monet-2m', 'source.u8.npy', codes.astype(np.uint8))
write_json(OUT / 'monet-2m/source_names.json', {'names': names.tolist(), 'counts': np.bincount(codes).tolist()})
log('2m labels saved; gathering DINO')
dino = np.load(POOL + 'dino1536.f16.npy', mmap_mode='r')
x = np.empty((len(rows), 1536), np.float16)
for s in range(0, len(rows), 50_000):
    x[s:s + 50_000] = dino[rows[s:s + 50_000]]
    if s % 500_000 == 0: log('gather', s)
samp = rng.choice(len(rows), 300_000, replace=False); samp.sort()
xs = l2(x[samp])
mean_norm_before = float(np.linalg.norm(xs.mean(0)))
mean, comps, evr = fit_pca(xs, 128)
log('pca fit; mean-norm of unit vectors', mean_norm_before, 'explained', evr)
z = np.empty((len(rows), 128), np.float16)
for s in range(0, len(rows), 100_000):
    p = (l2(x[s:s + 100_000]) - mean) @ comps.T
    z[s:s + 100_000] = l2(p)
save('monet-2m', 'pca128.f16.npy', z)
np.savez(OUT / 'monet-2m/pca128-model.npz', mean=mean, components=comps)
write_json(OUT / 'monet-2m/meta.json', {**base, 'n': len(rows), 'sample': 'uniform random 2,000,000 of the 19,344,847 pool rows, numpy default_rng(42), sorted',
    'rows': f'rows.npy (int64) = row in {CFG.monet_pool}/* (== row in the 104M order)',
    'embeddings': POOL + 'dino1536.f16.npy[rows] (also clip512.f32.npy[rows])',
    'pca128': {'file': 'pca128.f16.npy', 'shape': [len(rows), 128], 'recipe': 'DINO 1536 f16 -> L2 normalise -> subtract mean -> PCA 128 (fit on 300K sample) -> L2 renormalise -> f16. cosine = dot.',
               'explained_variance_of_centred': evr, 'mean_norm_of_unit_vectors_before_centring': mean_norm_before, 'model': 'pca128-model.npz'},
    'labels': {'source.u8.npy': 'code into source_names.json', 'aesthetic.f32.npy': 'aesthetic score'},
    'thumb_arrays': 'thumb_shard.u16.npy, thumb_local_row.u16.npy'})
log('done')
