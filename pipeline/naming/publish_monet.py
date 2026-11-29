"""Put the MONET naming runs where the cluster prototype reads them (the format of publish.py, without cores):

  proto-aux/names/world-monet-v0/names.json                       its 150 clusters           (run monet-e150)
  proto-aux/names/world-monet-v1-leaf{16,18}/names.json           the 145 containers         (run monet-l1)
  proto-aux/names/world-monet-v1-leaf{16,18}/sub/<id>/names.json  a container's sub-containers (run monet-l2), with
                                                                  parent: the container's own name

  python publish_monet.py              the 19.3M worlds
  python publish_monet.py monet104     the 103.6M worlds (runs monet104-l1, monet104-l2)
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, sys
from pathlib import Path

NAMING = CFG.naming; ROOT = CFG.cluster; AUX = ROOT / 'proto-aux' / 'names'


def run(name):
    p = NAMING / name / 'names.json'
    if not p.exists(): return None, None
    j = json.loads(p.read_text()); return {g['id']: g for g in j['groups']}, j.get('models')


def write(world, top, names, models, parent=None):
    miss = [c['id'] for c in top['clusters'] if c['id'] not in names or not names[c['id']].get('name')]
    out = dict(version=2, models=models, cores=[],
               clusters=[dict(name=(names.get(c['id']) or {}).get('name') or c['label'], description=(names.get(c['id']) or {}).get('description') or '', named=0, cores=[]) for c in top['clusters']])
    if parent: out['parent'] = parent
    d = AUX / world; d.mkdir(parents=True, exist_ok=True); (d / 'names.json').write_text(json.dumps(out, separators=(',', ':')))
    return len(miss)


def three_levels(bundles, l1, m1, l2, m2):
    for b in bundles:
        top = json.loads((ROOT / b / 'top.json').read_text())
        if l1: print(b, 'containers missing', write(b, top, l1, m1))
        if l2:
            miss = 0
            for c in top['clusters']:
                sub = json.loads((ROOT / b / 'sub' / str(c['id']) / 'top.json').read_text())
                miss += write(f"{b}/sub/{c['id']}", sub, l2, m2, parent=(l1 or {}).get(c['id'], {}).get('name'))
            print(b, 'sub-containers missing', miss)


if 'monet104' in sys.argv[1:]:                    # the 103.6M worlds: runs monet104-l1 and monet104-l2
    l1, m1 = run('monet104-l1'); l2, m2 = run('monet104-l2'); three_levels(('world-monet-104m-leaf18', 'world-monet-104m-leaf20'), l1, m1, l2, m2)
else:
    e150, m0 = run('monet-e150'); l1, m1 = run('monet-l1'); l2, m2 = run('monet-l2')
    if e150:
        print('world-monet-v0 missing', write('world-monet-v0', json.loads((ROOT / 'world-monet-v0' / 'top.json').read_text()), e150, m0))
    three_levels(('world-monet-v1-leaf16', 'world-monet-v1-leaf18'), l1, m1, l2, m2)
