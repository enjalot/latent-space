"""Copy study JSON to the served figure directory and write the gallery index.json.

  python publish.py

Served at http://gsv.local:8800/hunt-lab/data/cluster/figures/json/.
"""
import shutil
from common import *

OUT = FIG / 'json'
OUT.mkdir(parents=True, exist_ok=True)
TITLES = {
    'emeans_k150_e2_s1': 'e-means, k = 150 (recommended)',
    'leiden_r4_balanced': 'Leiden + balancing, 171 clusters (challenger)',
    'emeans_k100_e2_s1': 'e-means, k = 100',
    'emeans_k200_e2_s1': 'e-means, k = 200',
    'emeans_k50_e2_s1': 'e-means, k = 50',
    'emeans_k300_e2_s1': 'e-means, k = 300',
    'lloyd_k150_i25_s1': 'Lloyd k-means, k = 150',
    'twolevel_k150_m4096_s1': 'two-level (4,096 micro → Ward), k = 150',
    'emeans_k150_balanced': 'e-means k = 150, giants split + dwarfs merged',
}


def title(name):
    if name in TITLES:
        return TITLES[name]
    if name.startswith('evoc'):
        base, _, handling = name.partition('__')
        return f'EVoC {base.replace("evoc_", "")}' + (f' + {handling}' if handling else ' (clusters only, noise left out)')
    return name


for p in sorted(STUDY.glob('*.json')):
    shutil.copy(p, OUT / p.name)


def listing(prefix):
    names = [p.name[len(prefix) + 1:-5] for p in sorted(STUDY.glob(f'{prefix}-*.json'))]
    names.sort(key=lambda n: (n not in TITLES, list(TITLES).index(n) if n in TITLES else 0, n))
    return [{'name': n, 'title': title(n)} for n in names]


# trim interior previews to the clusters the gallery shows (rank fractions over size)
for p in sorted(STUDY.glob('interiors-*.json')):
    name = p.name[len('interiors-'):-5]
    src = FIG / f'interior-previews-{name}.json'
    if src.exists():
        cl = sorted(json.loads(p.read_text())['clusters'], key=lambda c: -c['count'])
        keep = {str(cl[round(f * (len(cl) - 1))]['id']) for f in (0, .03, .1, .25, .4, .55, .7, .85, .95, 1)}
        full = json.loads(src.read_text())
        dump(OUT / f'interior-previews-{name}.json', {k: v for k, v in full.items() if k in keep})

idx = {'sheets': listing('sheets'), 'layouts': listing('layout'), 'interiors': listing('interiors'),
       'scale': [p.name[6:-5] for p in sorted(STUDY.glob('scale-*.json')) if 'extrapolation' not in p.name]}
noise = sorted(STUDY.glob('noise-*.json'))
if noise:
    idx['noise'] = noise[0].name[6:-5]
layers = []
for p in sorted((WORK / 'labels').glob('evoc_*.layers.json')):
    run = p.name[:-len('.layers.json')]
    for l in json.loads(p.read_text())['layers']:
        m = json.loads((WORK / 'labels' / f'{run}_L{l["layer"]}.json').read_text())
        layers.append({'run': run, 'name': f'{run}_L{l["layer"]}', 'layer': l['layer'], 'k': l['k'], 'noiseShare': l['noiseShare'],
                       'median': m['sizes']['median'], 'max': m['sizes']['max'], 'fitSeconds': m.get('fitSeconds')})
idx['evocLayers'] = layers
extra = STUDY / 'index-extra.json'
if extra.exists():
    idx.update(json.loads(extra.read_text()))
dump(OUT / 'index.json', idx)
