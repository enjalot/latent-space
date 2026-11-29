"""Byte counts of a text world as the prototype would fetch it: sizes.py <bundle> -> <bundle>/sizes.json (and printed)."""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

R = S.worlds; b = sys.argv[1]; W = R / b; A = R / 'proto-aux'; sz = lambda p: p.stat().st_size if p.exists() else 0
top = json.loads((W / 'top.json').read_text()); build = json.loads((W / 'build.json').read_text())
before = {'top.json.gz': sz(W / 'top.json.gz'), 'shapes.json.gz': sz(A / 'shapes' / b / 'shapes.json.gz'), 'shapes.bin.gz': sz(A / 'shapes' / b / 'shapes.bin.gz'), 'wrap2.json.gz': sz(A / 'shapes' / b / 'wrap2.json.gz'),
          'wrap2.bin.gz': sz(A / 'shapes' / b / 'wrap2.bin.gz'), 'hulls.json.gz': sz(A / 'map' / b / 'hulls.json.gz'), 'names.json.gz': sz(A / 'names' / b / 'names.json.gz')}
raw = {'top.json': sz(W / 'top.json'), 'shapes.json': sz(A / 'shapes' / b / 'shapes.json'), 'shapes.bin': sz(A / 'shapes' / b / 'shapes.bin'), 'wrap2.json': sz(A / 'shapes' / b / 'wrap2.json'), 'wrap2.bin': sz(A / 'shapes' / b / 'wrap2.bin'),
       'hulls.json': sz(A / 'map' / b / 'hulls.json'), 'names.json': sz(A / 'names' / b / 'names.json')}
j2 = json.loads((A / 'shapes' / b / 'wrap2.json').read_text())['clusters']
out = dict(world=b, n=top['n'], containers=len(top['containers']), subContainers=top['k'], leaves=build['leaves'], leafSize=build['leafSize'], leavesPerSubContainer=build['leavesPerSubContainer'], grid=build['grid'],
           bytesBeforeFlight=dict(total=sum(before.values()), files=before, uncompressedTotal=sum(raw.values()), note='everything the prototype fetches before the first frame except pictures (there are none); gzip copies as fetchGz reads them'),
           bytesPerEnteredContainer=build['perEnteredContainer'], interiorBytesAll=build['interiorBytesAll'],
           shellCubes=dict(tight=int(sum(c['t']['n'] for c in j2)), room=int(sum(c['r']['n'] for c in j2)), tightPerShellMedian=float(np.median([c['t']['n'] for c in j2]))), layout=top.get('tilesLayout', {}).get('stats'), cubeEdge=top.get('tilesLayout', {}).get('cubeEdge'))
(W / 'sizes.json').write_text(json.dumps(out, indent=1)); print(json.dumps(out))
