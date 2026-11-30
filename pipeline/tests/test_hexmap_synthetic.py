"""End-to-end on synthetic data, CPU, a couple of minutes: build a base map, add a docked and an island batch, bake,
write per-picture records, verify.

    BASEMAP_ROOT=<latent-basemap checkout with --dim 2> python -m pytest -q pipeline/tests/test_hexmap_synthetic.py
"""
from __future__ import annotations

import json
import os
import textwrap
from pathlib import Path

import numpy as np
import pytest

BASEMAP = os.environ.get('BASEMAP_ROOT')
pytestmark = pytest.mark.skipif(not BASEMAP, reason='set BASEMAP_ROOT to a latent-basemap checkout with --dim 2')

ADAPTER = '''
import io, numpy as np
from PIL import Image
class Colours:
    """A 24 px swatch per row whose colour follows the row's first three vector coordinates."""
    def __init__(self, n, path):
        self.v = np.load(path, mmap_mode="r"); self.n = n
    def __len__(self):
        return self.n
    def get(self, i):
        c = (np.clip(np.asarray(self.v[i, :3], np.float32) * 400 + 128, 0, 255)).astype(np.uint8)
        b = io.BytesIO(); Image.new("RGB", (24, 24), tuple(int(x) for x in c)).save(b, "PNG"); return b.getvalue()
'''


def make(tmp: Path, seed=0):
    rng = np.random.default_rng(seed); d = 64; h = d // 2
    def unit(x):
        return x / np.linalg.norm(x, axis=1, keepdims=True)
    centres = np.zeros((40, d)); centres[:, :h] = rng.normal(size=(40, h)); centres = unit(centres)
    def batch(C, n, s):
        return unit(C[rng.integers(0, len(C), n)] + s * rng.normal(size=(n, d))).astype(np.float16)
    base = batch(centres, 24000, 0.05)
    near = centres[:6].copy(); near[:, :h] += 0.3 * rng.normal(size=(6, h))
    docked = np.r_[batch(unit(near), 1500, 0.05), batch(centres[6:12], 1000, 0.05)]   # beside base regions (new) and inside them (joined)
    f0 = rng.normal(size=h); far = np.zeros((5, d)); far[:, h:] = f0 + 0.15 * np.linalg.norm(f0) * rng.normal(size=(5, h)) / np.sqrt(h)
    # a tight group in a subspace no base row is in: far from the base (cosine ~0), close to itself
    island = batch(unit(far), 2500, 0.03)
    out = {}
    for k, x in (('base', base), ('docked', docked), ('island', island)):
        np.save(tmp / f'{k}.npy', x)
        (tmp / f'{k}.py').write_text(ADAPTER + f'\nclass T(Colours):\n    def __init__(self):\n        super().__init__({len(x)}, "{tmp / (k + ".npy")}")\n')
        import pandas as pd
        pd.DataFrame(dict(label=[f'{k}-{i % 7}' for i in range(len(x))], idx=np.arange(len(x)))).to_parquet(tmp / f'{k}.parquet')
        out[k] = len(x)
    return out


def config(tmp: Path) -> Path:
    def coll(k, role, colour):
        return textwrap.dedent(f'''
        [[collections]]
        key = "{k}"
        name = "Synthetic {k}"
        short = "{k}"
        role = "{role}"
        colour = "{colour}"
        licence = "CC0 (synthetic)"
        licence_status = "clear"
        fields = [{{key = "l", label = "label", link = false}}, {{key = "i", label = "row", link = false}}]
        vectors = {{kind = "npy", files = ["{k}.npy"]}}
        thumbs = {{kind = "py", adapter = "{k}.py:T", encode = "webp"}}
        meta = {{kind = "table", path = "{k}.parquet", columns = {{l = "label", i = "idx"}}, label = "l"}}
        ''')
    txt = textwrap.dedent(f'''
    [map]
    name = "synth-base"
    title = "Synthetic"
    out = "bundles"
    work = "work"
    threads = 4
    device = "cpu"

    [recipe]
    basemap = "{BASEMAP}"
    mode = "build"
    top = "dreams"

    [layout]
    cells_per_cluster = 40
    scale_ladder = [0.7, 1.0, 1.4]
    ladder_clusters = 20

    [naming]
    order = ["labels", "placeholder"]

    [update]
    name = "synth-plus2"
    ''') + coll('base', 'base', '#c8ccd4') + coll('docked', 'addition', '#e0a458') + coll('island', 'addition', '#5fb3e0')
    p = tmp / 'synth.toml'; p.write_text(txt); return p


def test_synthetic(tmp_path):
    from hexmap.__main__ import main
    n = make(tmp_path); cfg = config(tmp_path)
    main(['map,layout,stores,names,bundle,bake,info,verify', '--config', str(cfg)])
    main(['map,layout,stores,names,bundle,bake,info,verify', '--config', str(cfg), '--target', 'update'])
    vb = json.loads((tmp_path / 'work' / 'base' / 'verify.json').read_text()); vu = json.loads((tmp_path / 'work' / 'update' / 'verify.json').read_text())
    seq = json.loads((tmp_path / 'work' / 'update' / 'sequence.json').read_text())
    modes = {s['key']: s['placement'] for s in seq['steps']}
    assert modes['island'].startswith('outskirt'), modes
    assert not modes['docked'].startswith('outskirt'), modes
    for v in (vb, vu):
        assert v['territory']['adjacent_cell_pairs_of_different_clusters'] == 0 and v['territory']['clusters_not_one_patch'] == 0
        assert v['files_over_256MiB'] == []
        assert all(x['match'] == x['checked'] for x in v['info'].values()), v['info']
    b = vu['base_vs_update']
    assert b['new_cells'] > 0 and b['base_cells_joined'] > 0 and b['new_cells_touching_or_on_base_cells'] == 0 and b['base_members_not_first_in_order'] == 0
    assert all(b[f'base_cells_changed_{f}'] == 0 for f in ('q', 'r', 'cluster', 'rep_ref', 'cr', 'cg', 'cb', 'packing'))
    man = json.loads((tmp_path / 'bundles' / 'synth-plus2' / 'manifest.json').read_text())
    assert man['format'] == 'hexmap-2' and man['n_rows'] == sum(n.values()) and man['baked']['info']['files_from_base'] >= 1
