"""Rewrite lod{1,2,3}.bin and their sheets of existing hexmap-1 bundles with the exact rule (build.write_lods).

  $PY relod.py <bundle> [...]
"""
import gzip, json, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import build as B  # noqa: E402

REC = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rep_ref', '<u4'), ('cr', 'u1'), ('cg', 'u1'), ('cb', 'u1'),
                ('flags', 'u1'), ('arrival', 'u1'), ('coll', 'u1'), ('packing', 'u1'), ('res', 'u1')])

for name in sys.argv[1:]:
    out = B.OUT / name; man = json.loads((out / 'manifest.json').read_text())
    keys = [c['key'] for c in man['collections']]; rec = np.fromfile(out / 'cells.bin', REC)
    man['lod'] = B.write_lods(out, rec, B.stores_for(name, keys), 20)
    (out / 'manifest.json').write_text(json.dumps(man, indent=1))
    for f in ('manifest.json', 'lod1.bin', 'lod2.bin', 'lod3.bin'):
        (out / (f + '.gz')).write_bytes(gzip.compress((out / f).read_bytes(), 9))
    B.log('relod', name)
