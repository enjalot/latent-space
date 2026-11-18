"""Labels (cluster id per image) of a world bundle, for sample.py:  python bundle_labels.py world-v1 -> /data2/hunt-lab/naming/labels/<bundle>.i32.npy"""
import json, sys
from pathlib import Path
import numpy as np
ROOT = Path('/data2/hunt-lab/cluster'); b = sys.argv[1]; top = json.loads((ROOT / b / 'top.json').read_text())
lab = np.full(top['n'] + top.get('unassigned', 0), -1, np.int32)
for c in top['clusters']:
    n = json.loads((ROOT / b / c['interior']['meta']).read_text())['count']
    lab[np.fromfile(ROOT / b / c['interior']['bin'], dtype='<u4', count=n)] = c['id']
out = Path('/data2/hunt-lab/naming/labels'); out.mkdir(parents=True, exist_ok=True); np.save(out / f'{b}.i32.npy', lab); print(out / f'{b}.i32.npy', int((lab >= 0).sum()))
