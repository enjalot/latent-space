"""Paths, collections and thumbnail stores shared by the map2d drivers. Paths are this machine's (gsv)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

OUT = Path('/data2/hunt-lab/map2d')
WORK = OUT / 'work'
URL = '/hunt-lab/data/map2d'
M1 = Path('/data2/latent-basemap-research/ruler-20261109/m/hunt-monet')
POOL = Path('/data2/monet/pool-20m')
SURG = Path('/data2/latent-basemap-research/local-surgery-20261123')
T0 = SURG / 't0_monet19m'
R6_END = SURG / 'r6_outskirts' / 'forward_end_state'
CLUSTER = Path('/data2/hunt-lab/cluster')
WORLD3D = CLUSTER / 'world-monet-v1-e3dbal-flat'          # named 3D rooms of the base map (1,805)
SURGWORLD3D = CLUSTER / 'surgery-r6-e3dbal-flat'          # named 3D rooms incl. the 86 new ones; arrival thumbnail blobs
SURGWORK3D = CLUSTER / 'work' / 'surgery' / 'surgery-r6-e3dbal-flat'
E3 = CLUSTER / 'work' / 'e3w' / 'dbal'
THUMBS128 = Path('/data/latent-craft/releases/monet-thumbs128-20260908a/shards')   # served at /hunt-lab/data/monet-thumbs128/

FORWARD_SEQ = ('bl250k', 'rxrx1', 'nct_crc', 'rxrx3', 'prelinger', 'gz2', 'nih_cxr')
COLL_NAMES = {'monet': 'MONET pool', 'bl250k': 'British Library 250K', 'rxrx1': 'RxRx1 (cell microscopy)',
              'nct_crc': 'NCT-CRC-HE (histology)', 'rxrx3': 'RxRx3 (cell microscopy)', 'prelinger': 'Prelinger film frames',
              'gz2': 'Galaxy Zoo 2', 'nih_cxr': 'NIH chest X-rays'}
COLOURS = {'monet': '#c8ccd4', 'bl250k': '#e0a458', 'rxrx1': '#5fb3e0', 'nct_crc': '#d46a9a', 'rxrx3': '#3f7fd4',
           'prelinger': '#e8d36a', 'gz2': '#9b7be0', 'nih_cxr': '#5fd4a0'}
NONCOMMERCIAL = {'rxrx1', 'rxrx3', 'gz2'}
ARRIVAL_SHARD = {k: 65529 + i for i, k in enumerate(FORWARD_SEQ)}     # surgery world's blobs, one per collection


def monet_store():
    return dict(id=0, key='monet', kind='sharded', px=128,
                blob='/hunt-lab/data/monet-thumbs128/{shard:04d}.blob',
                offsets='/hunt-lab/data/monet-thumbs128/{shard:04d}.offsets.u64',
                local_blob=str(THUMBS128 / '{shard:04d}.blob'), local_offsets=str(THUMBS128 / '{shard:04d}.offsets.u64'))


def arrival_store(i: int, key: str, bundle: str):
    sh = ARRIVAL_SHARD[key]
    return dict(id=i, key=key, kind='single', px=256,
                blob=f'/hunt-lab/data/cluster/{SURGWORLD3D.name}/thumbs-{sh}.blob',
                offsets=f'{URL}/{bundle}/thumbs/{key}.offsets.u64',
                local_blob=str(SURGWORLD3D / f'thumbs-{sh}.blob'), local_offsets=str(OUT / bundle / 'thumbs' / f'{key}.offsets.u64'))


def collections_table(keys, counts, near_far: dict | None = None):
    out = []
    for i, k in enumerate(keys):
        out.append(dict(id=i, key=k, name=COLL_NAMES[k], n=int(counts[i]),
                        kind='base' if k == 'monet' else (near_far or {}).get(k, 'near'), colour=COLOURS[k],
                        licence='non-commercial' if k in NONCOMMERCIAL else 'see source'))
    return out


def monet_refs():
    """Thumbnail ref of each hunt-monet row (m1 order = the order of pca768.f16.npy and of pos_t0)."""
    from bundle import monet_ref
    rows = np.load(M1 / 'rows.npy', mmap_mode='r')
    sh = np.load(POOL / 'prov_shard_idx.npy', mmap_mode='r'); lr = np.load(POOL / 'prov_local_row.npy', mmap_mode='r')
    r = np.asarray(rows)
    return monet_ref(np.asarray(sh[r]), np.asarray(lr[r]))


def names3d_base():
    """Row -> named 3D room of the base world (world-monet-v1-e3dbal-flat), and room id -> name."""
    top = json.loads((WORLD3D / 'top.json').read_text())
    names = {int(c['id']): c['label'] for c in top['clusters']}
    return np.load(E3 / 'l2.i32.npy', mmap_mode='r'), names


def frame_from(xy_base: np.ndarray, margin: float):
    """Square frame around the base map: centre of its bounding box, side = longest extent * (1 + 2 * margin)."""
    lo = xy_base.min(0); hi = xy_base.max(0); c = (lo + hi) / 2; side = float((hi - lo).max()) * (1 + 2 * margin)
    return dict(centre=[float(c[0]), float(c[1])], side=side, margin=margin, note='unit = (p - centre) / side + 0.5; y down = map axis 1')


def to_unit(xy: np.ndarray, fr: dict) -> np.ndarray:
    u = (np.asarray(xy, np.float64) - np.asarray(fr['centre'])) / fr['side'] + 0.5
    assert (u > 0).all() and (u < 1).all(), 'rows outside the frame'
    return u
