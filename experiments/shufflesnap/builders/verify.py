"""Reproduce the staged binary indexes without rebuilding any imagery."""
from pathlib import Path
from tempfile import TemporaryDirectory
import filecmp
import json
import numpy as np
from build_tiles import REC, build_thumb_and_meta_tables
from layout import validate_layout


def verify(root, name):
    bundle = root/name
    base = root/'shufflesnap'
    cells = np.fromfile(bundle/'cells.bin', REC)
    manifest = json.loads((bundle/'manifest.json').read_text())
    with np.load(base/'out'/f'{name}_layout_quality_a1.00.npz') as data, TemporaryDirectory() as tmp:
        validate_layout(data, len(cells))
        build_thumb_and_meta_tables(bundle, manifest, cells, data['keep_idx'], data['gx'], data['gy'],
                                    int(data['grid_w']), int(data['grid_h']), Path(tmp))
        for file in ('thumbs.bin','meta.bin'):
            if not filecmp.cmp(Path(tmp)/file,base/'tiled'/name/file,shallow=False):
                raise ValueError(f"{name} {file} differs")


if __name__ == '__main__':
    for name in ['monet104-plus8','treeoflife233m','relaion514m']:
        verify(Path('/data2/hunt-lab/hexmap'),name)
        print(name, 'OK')
