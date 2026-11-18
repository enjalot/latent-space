"""Put a naming run where the cluster prototype reads it: /data2/hunt-lab/cluster/proto-aux/names/<bundle>/names.json

  python publish.py            # every BL bundle: its clusters' names, plus the EVoC cores (named the same way) inside each cluster

{ version: 2, models, clusters: [{ name, description, named, cores: [[core id, images], ...] }],   in top.json order
  cores: [{ name, description, images, pos }] }
"named" is the share of the cluster's images that sit in any core; cores are the stable dense places (names.py).
"""
import json
from pathlib import Path

NAMING = Path('/data2/hunt-lab/naming'); ROOT = Path('/data2/hunt-lab/cluster'); AUX = ROOT / 'proto-aux' / 'names'
RUN = {'world-v1': 'bl-world-v1', 'world-v1-leiden': 'bl-world-v1-leiden', 'world-v1-alt': 'bl-world-v1-alt',
       'world-v1-cleiden': 'bl-cleiden', 'world-v1-cleiden-umap': 'bl-cleiden', 'world-v1-cleiden-blend': 'bl-cleiden', 'world-v1-cleiden-refine': 'bl-cleiden'}
cores_run = json.loads((NAMING / 'bl-cores' / 'names.json').read_text()); core_name = {g['id']: g for g in cores_run['groups']}
study = json.loads(Path('/home/enjalot/code/latent-hunt-lab/studies/cluster/names.json').read_text())      # cores: images, map position
for bundle, run in RUN.items():
    names = {g['id']: g for g in json.loads((NAMING / run / 'names.json').read_text())['groups']}
    top = json.loads((ROOT / bundle / 'top.json').read_text())
    old = json.loads((AUX / bundle / 'names.json').read_text())                  # names.py: which cores each cluster holds
    if old.get('version') == 2: mapping = [dict(named=c['named'], cores=c['cores']) for c in old['clusters']]
    else: mapping = old['clusters']
    out = dict(version=2, models=cores_run['models'],
               clusters=[dict(name=names[c['id']]['name'], description=names[c['id']]['description'], named=m['named'], cores=m['cores']) for c, m in zip(top['clusters'], mapping)],
               cores=[dict(name=(core_name.get(c['id']) or {}).get('name') or c['name'], description=(core_name.get(c['id']) or {}).get('description'), images=c['images'], pos=c['pos']) for c in study['cores']])
    (AUX / bundle / 'names.json').write_text(json.dumps(out, separators=(',', ':')))
    print(bundle, len(out['clusters']), 'clusters,', len(out['cores']), 'cores,', (AUX / bundle / 'names.json').stat().st_size // 1024, 'KB')
