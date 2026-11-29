"""Normalise OpenAlex 3D projections into substrates. usage: finish_openalex.py 2m|24m"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import sys, json, time
import numpy as np
from common import *
from pca import fit_pca, l2
B = f'{CFG.openalex}/'
which = sys.argv[1]
EMB = B + 'candidate-pool/embeddings.f16.npy'
base = {'layout': 'CPU inference of the existing 3D parametric-UMAP head trained on 12M uniform pool rows (' + B + 'training/uniform-12000000/native-3d/model.pt); no new fit. '
                  'Known quality of these heads (latent-labs basemap log): 15-NN retention is low (single-digit %), field/subfield/topic neighbourhood retention ~85/69/52% in 3D.',
        'embeddings': EMB + ' (24,260,000 x 768 f16, lightonai/DenseOn, unit norm)',
        'frame_fitted_on': 'openalex-2m (uniform sample); reused for openalex-24m',
        'titles': 'titles.utf8.bin + titles.offsets.u64.npy (N+1): title i = blob[off[i]:off[i+1]].decode()',
        'labels': 'field.u8.npy, subfield.u16.npy, topic.u16.npy (codes into label_vocab.json names; vocab also has topic_to_subfield / subfield_to_field), year.i16.npy'}
if which == '2m':
    raw = np.load(OUT / 'openalex-2m/raw3d.f32.npy')
    frame = compute_frame(raw)
    unit = to_unit(raw, frame)
    write_json(OUT / 'openalex-2m/frame.json', frame)
    save('openalex-2m', 'coords3d.f32.npy', unit)
    rows = np.arange(260_000, 2_260_000, dtype=np.int64)
    save('openalex-2m', 'rows.npy', rows)
    emb = np.load(EMB, mmap_mode='r')
    rng = np.random.default_rng(42)
    samp = np.sort(rng.choice(len(rows), 300_000, replace=False))
    xs = l2(emb[rows[0]:rows[-1] + 1][samp])
    mn = float(np.linalg.norm(xs.mean(0)))
    mean, comps, evr = fit_pca(xs, 128)
    z = np.empty((len(rows), 128), np.float16)
    for s in range(0, len(rows), 100_000):
        z[s:s + 100_000] = l2((l2(emb[rows[0] + s:rows[0] + min(s + 100_000, len(rows))]) - mean) @ comps.T)
    save('openalex-2m', 'pca128.f16.npy', z)
    np.savez(OUT / 'openalex-2m/pca128-model.npz', mean=mean, components=comps)
    write_json(OUT / 'openalex-2m/meta.json', {**base, 'n': len(rows),
        'sample': 'candidate-pool store rows 260,000..2,259,999 = first 2M of the uniform-random priority order (a uniform sample of the in-search-index, not-retracted OpenAlex works); contiguous, so embeddings[260000:2260000] is the matrix',
        'rows': 'rows.npy (int64) into candidate-pool/embeddings.f16.npy', 'clipped_frac': float(((unit <= 0) | (unit >= 1)).any(1).mean()),
        'pca128': {'file': 'pca128.f16.npy', 'shape': list(z.shape), 'recipe': 'L2 normalise -> subtract mean -> PCA 128 (fit on 300K sample) -> L2 renormalise -> f16. cosine = dot.',
                   'explained_variance_of_centred': evr, 'mean_norm_of_unit_vectors_before_centring': mn, 'model': 'pca128-model.npz'}})
    print('2m done', evr, mn)
else:
    raw = np.load(OUT / 'openalex-24m/raw3d.f32.npy', mmap_mode='r')
    frame = json.load(open(OUT / 'openalex-2m/frame.json'))
    unit = to_unit(raw, frame)
    a = np.load(OUT / 'openalex-2m/coords3d.f32.npy', mmap_mode='r')
    assert np.abs(unit[260_000:2_260_000] - a).max() < 1e-4
    write_json(OUT / 'openalex-24m/frame.json', frame)
    save('openalex-24m', 'coords3d.f32.npy', unit)
    write_json(OUT / 'openalex-24m/meta.json', {**base, 'n': len(unit), 'rows': 'identity (row i = candidate-pool store row i); rows.npy not stored. Rows 0..259,999 are the evaluation panel (250K reference + 10K queries), 260,000+ the uniform priority pool; the head was trained on rows 260,000..12,259,999',
        'clipped_frac': float(((unit <= 0) | (unit >= 1)).any(1).mean())})
    print('24m done')
