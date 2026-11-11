"""Collect what the hunt-cluster article's figures read into its public/data directory.

  python build_assets.py

Everything is copied or trimmed from the cluster study (studies/cluster, /data2/hunt-lab/cluster) and
from this directory's own outputs (studies/cluster-article). Nothing is recomputed here except:
 - which ids of the EVoC "motes" arm are motes (majority of members unlabelled under the confident rule)
 - a 3,500-image uniform sample of BL map positions with each image's state under each noise handling
 - distinct zero-shot names per k (counted from the study's sheets-*.json)
Safe to re-run; skips inputs that do not exist yet.
"""
import json
import shutil
from cfg import *
import numpy as np
from common import load_coords, N

ART = Path('/data2/hunt-lab/cluster-article/hunt-cluster/public/data')
ART.mkdir(parents=True, exist_ok=True)
ST = Path('/home/enjalot/code/latent-hunt-lab/studies/cluster')
FIG = Path('/data2/hunt-lab/cluster/figures')
WORLD = Path('/data2/hunt-lab/cluster/world-v1')
LAB = CLUSTER_WORK / 'labels'


def put(name, obj):
    p = ART / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, separators=(',', ':')))
    print(name, p.stat().st_size)


def copy(src, name):
    p = ART / name
    p.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, p)


# ---- methods
m = json.loads((ST / 'methods.json').read_text())
keep = {}
for a in m['arms']:
    n = a['name']
    ok = (a['method'] in ('emeans', 'lloyd', 'twolevel') and n.endswith('_s1') and a['k'] in (50, 100, 150, 200, 300) and '_e1_' not in n and '_e5_' not in n) \
        or n in ('evoc_s1_L4', 'evoc_s1_L4__nearest', 'evoc_s1_L4__knn-vote', 'evoc_s1_L4__confident', 'evoc_s1_L4__motes', 'evoc_s1_L4__keep',
                 'leiden_r4.0_s1', 'leiden_r4_balanced', 'emeans_k150_balanced')
    if ok:
        keep[n] = {k: a.get(k) for k in ('name', 'method', 'k', 'sizes', 'sizeList', 'pos', 'cohesion', 'nbrPreservation', 'nbrPreservationAssigned', 'seconds')}
conf = np.load(LAB / 'evoc_s1_L4__confident.i32.npy')
motes = np.load(LAB / 'evoc_s1_L4__motes.i32.npy')
k_m = int(motes.max()) + 1
in_mote = np.bincount(motes[conf < 0], minlength=k_m) > 0.5 * np.bincount(motes, minlength=k_m)
keep['evoc_s1_L4__motes']['isMote'] = in_mote.astype(int).tolist()
print('motes', int(in_mote.sum()), 'of', k_m)
put('methods.json', {'n': m['n'], 'arms': keep, 'stability': m['stability'], 'prep': m['prep']})

# ---- noise
nz = json.loads((ST / 'noise-evoc_s1_L4.json').read_text())
rng = np.random.default_rng(7)
rows = np.sort(rng.choice(N, 3500, replace=False))
coords = load_coords()[rows]
core = np.load(LAB / 'evoc_s1_L4.i32.npy')[rows] >= 0
state = {}
for h, f in (('keep', 'evoc_s1_L4__keep'), ('nearest', 'evoc_s1_L4__nearest'), ('knn-vote', 'evoc_s1_L4__knn-vote'), ('confident', 'evoc_s1_L4__confident'), ('motes', 'evoc_s1_L4__motes')):
    lab = np.load(LAB / f'{f}.i32.npy')[rows]
    s = np.where(lab < 0, 0, np.where(core, 1, 2))
    if h == 'motes':
        s = np.where((lab >= 0) & in_mote[np.maximum(lab, 0)], 3, s)
    state[h] = ''.join(map(str, s.tolist()))
nz['sample'] = {'n': len(rows), 'xyz': np.round(coords, 3).tolist(), 'state': state, 'codes': ['outside every cluster', 'core member', 'noise moved into a cluster', 'in a stray group']}
put('noise.json', nz)
for f in (FIG / 'noise/evoc_s1_L4').glob('*.webp'):
    copy(f, f'noise/{f.name}')

# ---- sheets (surface sampling) + names per k
sh = json.loads((ST / 'sheets-emeans_k150_e2_s1.json').read_text())
PICK = [9, 19, 59, 69, 89, 119]
strategies = ['density', 'nearest', 'random', 'diverse']
by_id = {c['id']: c for c in sh['clusters']}
out = {'k': sh['k'], 'strategies': strategies,
       'mean': {s: round(float(np.mean([c['coverage'][s] for c in sh['clusters']])), 4) for s in strategies},
       'wins': {s: int(sum(max(c['coverage'], key=c['coverage'].get) == s for c in sh['clusters'])) for s in strategies},
       'clusters': [{'id': i, 'count': by_id[i]['count'], 'cohesion': by_id[i]['cohesion'], 'name': by_id[i]['zeroShot'][0]['text'], 'coverage': by_id[i]['coverage']} for i in PICK],
       'all': [{'id': c['id'], 'count': c['count'], 'coverage': c['coverage']} for c in sh['clusters']]}
names = {}
for k in (50, 100, 150, 200, 300):
    s = json.loads((ST / f'sheets-emeans_k{k}_e2_s1.json').read_text())
    tx = [c['zeroShot'][0]['text'] for c in s['clusters']]
    cnt = {}
    for t in tx:
        cnt[t] = cnt.get(t, 0) + 1
    names[k] = {'distinct': len(cnt), 'unique': sum(1 for v in cnt.values() if v == 1), 'top': sorted(cnt.items(), key=lambda kv: -kv[1])[:3]}
out['namesByK'] = names
put('sheets.json', out)
for i in PICK:
    for s in strategies:
        copy(FIG / f'sheets/emeans_k150_e2_s1/{i}-{s}.webp', f'sheets/{i}-{s}.webp')

# ---- layout + world top level
top = json.loads((WORLD / 'top.json').read_text())
lay = json.loads((ST / 'layout-emeans_k150_e2_s1.json').read_text())
lay['clusters'] = [{'id': c['id'], 'count': c['count'], 'label': c['label']} for c in top['clusters']]
lay['topAtlas'] = top['topAtlas']
put('layout.json', lay)
copy(WORLD / 'top-atlas.webp', 'world/top-atlas.webp')

# ---- interiors
it = json.loads((ST / 'interiors-emeans_k150_e2_s1.json').read_text())
lab_of = {c['id']: c['label'] for c in top['clusters']}
SHOW = [149, 75, 0, 1]
put('interiors.json', {k: it[k] for k in ('k', 'targetLeaf', 'perLeaf', 'leaves', 'atlasTiles', 'atlasBytes', 'wallSeconds', 'cpuSeconds')} | {
    'show': SHOW,
    'clusters': [{'id': c['id'], 'count': c['count'], 'grid': c['grid'], 'leaves': c['leaf']['occupied'], 'leafMedian': c['leaf']['median'], 'leafMax': c['leaf']['max'],
                  'under8': c['leaf']['under8'], 'knn3d': c['preservation']['knn3d'], 'sameLeaf': c['preservation']['sameLeaf'],
                  'sameOrAdjacentLeaf': c['preservation']['sameOrAdjacentLeaf'], 'landmarks': c['landmarks'], 'label': lab_of.get(c['id'], '')} for c in it['clusters']]})
for i in SHOW:
    meta = json.loads((WORLD / f'clusters/{i}.json').read_text())
    meta['leaves'] = [{'cell': l['cell'], 'count': l['count'], 'tile': l['tile'], 'tiles': l['tiles']} for l in meta['leaves']]
    put(f'world/clusters/{i}.json', meta)
    copy(WORLD / f'mosaic/{i}.webp', f'world/mosaic/{i}.webp')
    for p in range(meta['atlasPages']):
        copy(WORLD / f'atlas/{i}-{p}.webp', f'world/atlas/{i}-{p}.webp')

# ---- scale
copy(ST / 'scale-extrapolation.json', 'scale-extrapolation.json')
for ds in ('monet-2m', 'openalex-2m'):
    s = json.loads((ST / f'scale-{ds}.json').read_text())
    put(f'scale-timing-{ds}.json', {'n': s['n'], 'arms': [{k: a.get(k) for k in ('name', 'method', 'k', 'trainSeconds', 'trainCpuSeconds', 'fitSeconds', 'fitCpuSeconds', 'nbrPreservation')} | ({'truth': a['truth']} if 'truth' in a else {}) for a in s['arms']], 'stability': s.get('stability')})
for f in ('scale-extra-monet-2m.json', 'scale-extra-openalex-2m.json', 'full-assign-monet-19m.json', 'full-assign-openalex-24m.json', 'full-assign-monet-104m.json', 'bl-k-sweep.json', 'monet-atlas.json'):
    if (OUT_STUDY / f).exists():
        copy(OUT_STUDY / f, f)
        print(f, (ART / f).stat().st_size)
    else:
        print('MISSING (not built yet):', f)
import os
put('available.json', {'files': sorted(f.name for f in ART.glob('*.json'))})
