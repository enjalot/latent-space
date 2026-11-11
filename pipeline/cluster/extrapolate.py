"""Study 6 extrapolations -> studies/cluster/scale-extrapolation.json.

Uses measured CPU-seconds from scale-<ds>.json (2M rows, 128-d) and the BL interior timings.
Every number here is an extrapolation and is labelled with its basis.
"""
import numpy as np
from common import *

TARGETS = [('monet-2m', 'monet-19m', 19_344_847), ('monet-2m', 'monet-104m', 103_816_750), ('openalex-2m', 'openalex-24m', 24_260_000)]
LEAF = 74
rows = []
for src, name, n in TARGETS:
    p = STUDY / f'scale-{src}.json'
    if not p.exists():
        continue
    d = json.loads(p.read_text())
    arm = {a['name']: a for a in d['arms']}
    f = n / d['n']
    ram = n * 128 * 4 / 2 ** 30
    for k in (150, 300):
        for m, label in (('emeans', 'e-means, 2 epochs'), ('lloyd', 'Lloyd, 25 iterations')):
            a = arm.get(f'{m}_k{k}')
            if not a or a.get('trainCpuSeconds') is None:
                continue
            cpu = a['trainCpuSeconds'] * f
            rows.append({'dataset': name, 'n': n, 'method': label, 'k': k, 'cpuHours': round(cpu / 3600, 2),
                         'wall': f'{cpu / 3600 / 12 * 60:.0f}–{a["trainSeconds"] * f / 60:.0f} min',
                         'memory': f'{ram:.0f} GB in RAM (f32), or {ram / 2:.0f} GB f16 memmap streamed in batches' if ram > 20 else f'{ram:.1f} GB in RAM',
                         'perCluster': round(n / k),
                         'basis': f'{a["trainCpuSeconds"]} CPU-s / {a["trainSeconds"]} s wall measured at N={d["n"]:,}, k={k}; cost taken as linear in N'})
    ev = [a for a in d['arms'] if a['method'] == 'evoc' and a.get('fitSeconds')]
    if ev:
        a = ev[0]
        rows.append({'dataset': name, 'n': n, 'method': 'EVoC on a 2M sample + nearest-centroid assignment of the rest', 'k': '≈150',
                     'cpuHours': round((a.get('fitCpuSeconds', 0) + arm['emeans_k150']['trainCpuSeconds'] / 2 * f) / 3600, 2),
                     'wall': f'{a["fitSeconds"] / 60:.0f} min fit + one assignment pass', 'memory': 'fit: 2M sample only',
                     'perCluster': round(n / 150),
                     'basis': f'fit {a["fitSeconds"]} s measured at 2M; a direct fit above 16.7M rows is blocked by float32 row ids (lit note 0271, not re-verified here)'})

# interior: UMAP time power law from the BL interiors
it = json.loads((STUDY / 'interiors-emeans_k150_e2_s1.json').read_text())['clusters']
x = np.log([c['count'] for c in it])
y = np.log([max(c['umapSeconds'], 0.1) for c in it])
b, a = np.polyfit(x, y, 1)
lx = np.log([c['count'] for c in it])
ll = np.log([c['leaf']['occupied'] for c in it])
lb, la = np.polyfit(lx, ll, 1)


def umap_s(n):
    return float(np.exp(a) * n ** b)


interior = []
for n, k in [(1_080_814, 150), (2_000_000, 150), (19_344_847, 150), (19_344_847, 1000), (103_816_750, 150), (103_816_750, 1000), (103_816_750, 14_000)]:
    per = n / k
    leaves = per / LEAF
    l2 = np.sqrt(per / LEAF)
    if leaves <= 400:
        verdict = 'interior works as on BL: a few hundred leaves, every image reachable'
    else:
        verdict = (f'interior too big to browse flat: show a sample ({LEAF * 150:,} of {per:,.0f} images per cluster at 150 leaves, '
                   f'{LEAF * 150 / per:.1%}), or grow leaves to {per / 150:,.0f} images, or add a third level ({l2:.0f} sub-clusters × {l2:.0f} leaves)')
    if k > 400:
        verdict = f'top level is {k:,} things, not 100–200 (needs its own grouping above it); ' + verdict
    interior.append({'n': n, 'k': k, 'perCluster': round(per), 'leaves': round(leaves),
                     'umap': f'{umap_s(per):,.0f} s each, {umap_s(per) * k / 3600:.1f} CPU-h for all' if per < 60000 else
                             f'extrapolated {umap_s(per) / 60:,.0f} min each ({umap_s(per) * k / 3600:,.0f} CPU-h for all); in practice sample ≤50K per interior',
                     'verdict': verdict})
dump(STUDY / 'scale-extrapolation.json', {
    'rows': rows,
    'note': 'CPU-hours scale the measured 2M runs linearly in N (assignment cost is N·k·d per epoch). The wall range is from ideal 12-thread scaling to the wall time actually measured on a machine at load ≈ 70. '
            'Not included: producing the PCA-128 copy (one pass over the raw embeddings: 319 GB of DINO-1536 f16 for 104M rows). Nothing here was run above 2M.',
    'interior': interior,
    'interiorNote': f'Leaves at {LEAF} images each. Interior UMAP time is a power law fitted on the 150 BL interiors (seconds ≈ {np.exp(a):.4f} · n^{b:.2f}, n from 2.6K to 20.8K, one thread, loaded machine) '
                    f'and is an extrapolation beyond 21K. Measured occupied leaves on BL ≈ {np.exp(la):.2f} · n^{lb:.2f}. '
                    f'Capacity of a two-level world at 150 clusters × 150 leaves × {LEAF} images = {150 * 150 * LEAF:,} images; three levels of 150 hold {150 ** 3 * LEAF:,}.',
    'umapPowerLaw': {'a': float(np.exp(a)), 'b': float(b)}, 'leafPowerLaw': {'a': float(np.exp(la)), 'b': float(lb)}})
