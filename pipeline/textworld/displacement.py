"""How far leaves sit from where their rows are, inside the interiors of a text world: displacement.py <bundle>.
A leaf wants the grid cell of its rows' mean position; when that cell is taken it moves to the nearest free one."""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

W = S.worlds / sys.argv[1]; top = json.loads((W / 'top.json').read_text()); own = []; disp = []; occ = []; rng = np.random.default_rng(0)
for c in [top['clusters'][i] for i in rng.choice(len(top['clusters']), min(300, len(top['clusters'])), replace=False)]:
    m = json.loads((W / c['interior']['meta']).read_text()); n = m['count']; g = m['grid']; xyz = np.frombuffer((W / c['interior']['bin']).read_bytes(), '<i2', n * 3, n * 4).reshape(-1, 3) / 32767; want = set()
    for l in m['leaves']:
        mu = xyz[l['start']:l['start'] + l['count']].mean(0); w = np.minimum(((mu + 1) / 2 * g).astype(int), g - 1); want.add(tuple(w)); d = np.abs(np.array(l['cell']) - w).max(); own.append(d == 0); disp.append(d)
    occ.append(len(want) / len(m['leaves']))
out = dict(world=sys.argv[1], sub_containers_sampled=len(occ), leaves=len(own), leaves_in_their_own_cell=round(float(np.mean(own)), 3), displacement_cells=dict(mean=round(float(np.mean(disp)), 2), p90=float(np.quantile(disp, .9)), max=int(np.max(disp))),
           distinct_wanted_cells_per_leaf_median=round(float(np.median(occ)), 3))
(W / 'displacement.json').write_text(json.dumps(out, indent=1)); print(json.dumps(out))
