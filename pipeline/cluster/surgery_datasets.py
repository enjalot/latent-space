"""The collections added to the MONET map by the local-surgery campaign: one table, used by every surgery world builder.

Each collection has a thumbnail shard id (65529..65535: a world keeps its own blob per collection, <world>/thumbs-<shard>.blob,
so every blob stays well under the 4 GiB a u32 offset can address), a display colour and name, whether its licence allows
commercial use (non-commercial collections are never sent to an external naming API: they are named from their own labels by
local_metadata_name), and the parquet holding its image paths and label column.
Moved here from r4_d4_seq_hunt_world.py, which still exports both names.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
from pathlib import Path
import numpy as np

SURGERY_DATA = CFG.surgery

# Shard IDs 65529..65535 map 1-to-1 to the 7 arriving datasets so every blob stays << 4 GiB (uint32 off)
DS_CONFIG = {
    'bl250k':    {'shard': 65529, 'color': '#22d3ee', 'commercial_ok': True,  'pretty': 'British Library',       'meta': SURGERY_DATA / 's0' / 'bl250k' / 'meta.parquet',               'lcol': 'subset'},
    'rxrx1':     {'shard': 65530, 'color': '#a855f7', 'commercial_ok': False, 'pretty': 'RxRx1 Cell Painting',   'meta': SURGERY_DATA / 's0' / 'rxrx1' / 'meta.parquet',                'lcol': 'cell_type'},
    'nct_crc':   {'shard': 65531, 'color': '#f43f5e', 'commercial_ok': True,  'pretty': 'Colorectal Histology',  'meta': SURGERY_DATA / 'r3' / 'holdouts' / 'nct_crc' / 'meta.parquet', 'lcol': 'label'},
    'rxrx3':     {'shard': 65532, 'color': '#f97316', 'commercial_ok': False, 'pretty': 'RxRx3-core Microscopy', 'meta': SURGERY_DATA / 's0' / 'rxrx3' / 'meta.parquet',                'lcol': 'perturbation_type'},
    'prelinger': {'shard': 65533, 'color': '#eab308', 'commercial_ok': True,  'pretty': 'Prelinger Film Frames', 'meta': SURGERY_DATA / 'r2' / 'b5_fresh' / 'prelinger' / 'meta.parquet', 'lcol': 'film_id'},
    'gz2':       {'shard': 65534, 'color': '#38bdf8', 'commercial_ok': False, 'pretty': 'Galaxy Zoo 2',          'meta': SURGERY_DATA / 'r3' / 'holdouts' / 'gz2' / 'meta.parquet',     'lcol': 'label'},
    'nih_cxr':   {'shard': 65535, 'color': '#10b981', 'commercial_ok': True,  'pretty': 'NIH Chest X-Rays',      'meta': SURGERY_DATA / 'r3' / 'holdouts' / 'nih_cxr' / 'meta.parquet', 'lcol': 'label'},
}


def local_metadata_name(ds_name: str, room_idx_in_ds: int, lab_vals: list[str], count: int) -> dict:
    """Strictly local metadata naming for non-commercial datasets (RxRx1, RxRx3, GZ2) — ZERO external API calls!"""
    vals, cnts = np.unique(lab_vals, return_counts=True)
    top = sorted(zip(cnts, vals), reverse=True)[:3]
    pretty_ds = DS_CONFIG[ds_name]['pretty']
    top_lbl = str(top[0][1]).replace('_', ' ').title()
    top_pct = int(round(100.0 * top[0][0] / max(len(lab_vals), 1)))
    if ds_name == 'gz2':
        name = f'{top_lbl} Galaxies'
        if room_idx_in_ds > 0:
            name = f'{top_lbl} Galaxies {room_idx_in_ds + 1}'
        desc = f'Galaxy Zoo 2 SDSS telescope images ({count:,} galaxies), {top_pct}% {top_lbl.lower()} morphology (local metadata name; non-commercial).'
    elif ds_name == 'rxrx1':
        name = f'{top_lbl} Cell Assay {room_idx_in_ds + 1}'
        desc = f'RxRx1 fluorescence microscopy ({count:,} wells), {top_pct}% {top_lbl} cell line (local metadata name; non-commercial).'
    else:
        name = f'RxRx3 {top_lbl} {room_idx_in_ds + 1}'
        desc = f'RxRx3-core 6-channel Cell Painting ({count:,} wells), {top_pct}% {top_lbl} perturbations (local metadata name; non-commercial).'
    return {'name': name, 'description': desc, 'source': 'local_metadata'}
