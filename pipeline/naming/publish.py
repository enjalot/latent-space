"""Put a naming run where the cluster prototype reads it: <cluster>/proto-aux/names/<bundle>/names.json

  python publish.py            # every BL bundle: its clusters' names, plus the EVoC cores (named the same way) inside each cluster

{ version: 2, models, clusters: [{ name, description, named, cores: [[core id, images], ...] }],   in top.json order
  cores: [{ name, description, images, pos }] }
"named" is the share of the cluster's images that sit in any core; cores are the stable dense places (names.py).
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, sys
from pathlib import Path
import numpy as np

NAMING = CFG.naming; ROOT = CFG.cluster; AUX = ROOT / 'proto-aux' / 'names'
RUN = {'world-v3-voronoi': 'bl-world-v3-voronoi', 'world-v1': 'bl-world-v1', 'world-v1-leiden': 'bl-world-v1-leiden', 'world-v1-alt': 'bl-world-v1-alt',
       'world-v2-cleiden65k': 'bl-world-v2-cleiden65k', 'world-v1-cleiden': 'bl-cleiden', 'world-v1-cleiden-umap': 'bl-cleiden', 'world-v1-cleiden-blend': 'bl-cleiden', 'world-v1-cleiden-refine': 'bl-cleiden'}
cores_run = json.loads((NAMING / 'bl-cores' / 'names.json').read_text()); core_name = {g['id']: g for g in cores_run['groups']}
study = json.loads(Path(f'{settings.REPO}/studies/cluster/names.json').read_text())      # cores: images, map position
core_of = np.load(ROOT / 'work' / 'names' / 'core_of_image.i32.npy')
for bundle, run in RUN.items():
    if sys.argv[1:] and bundle not in sys.argv[1:]: continue
    names = {g['id']: g for g in json.loads((NAMING / run / 'names.json').read_text())['groups']}
    top = json.loads((ROOT / bundle / 'top.json').read_text())
    # which cores each cluster holds, straight from the bundle's member lists
    mapping = []
    for c in top['clusters']:
        n = json.loads((ROOT / bundle / c['interior']['meta']).read_text())['count']; li = core_of[np.fromfile(ROOT / bundle / c['interior']['bin'], dtype='<u4', count=n)]
        u, k = np.unique(li[li >= 0], return_counts=True); o = np.argsort(-k)[:4]
        mapping.append(dict(named=round(float((li >= 0).mean()), 3), cores=[[int(u[j]), int(k[j])] for j in o]))
    (AUX / bundle).mkdir(parents=True, exist_ok=True)
    out = dict(version=2, models=cores_run['models'],
               clusters=[dict(name=names[c['id']]['name'], description=names[c['id']]['description'], named=m['named'], cores=m['cores']) for c, m in zip(top['clusters'], mapping)],
               cores=[dict(name=(core_name.get(c['id']) or {}).get('name') or c['name'], description=(core_name.get(c['id']) or {}).get('description'), images=c['images'], pos=c['pos']) for c in study['cores']])
    (AUX / bundle / 'names.json').write_text(json.dumps(out, separators=(',', ':')))
    print(bundle, len(out['clusters']), 'clusters,', len(out['cores']), 'cores,', (AUX / bundle / 'names.json').stat().st_size // 1024, 'KB')
