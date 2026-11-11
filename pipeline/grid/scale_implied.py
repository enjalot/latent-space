"""Study 6b: what the recommended design parameters imply at 2M / 19M / 104M.
MEASURED rows: uniform G^3 grid on the scale agent's MONET substrates (one shared frame; layout = parametric-UMAP head, clumpy like
the existing BL layout) and OpenAlex-2M. EXTRAPOLATED rows ('flat'): the per-block shares of the BL fresh layout (c_md06) multiplied
up to N, i.e. "if a flattened layout of the same shape existed at that N" - no such layout has been fitted.
Interior model (measured on BL, study 4b): blend alpha 0.5; occupied leaf cells ~= PHI * g^3 with PHI = 0.39 at a 12-image leaf
and 0.63 at a 48-image leaf.  -> results/scale_implied.json"""
import numpy as np
from common import *
from sweep import bin_points
SCALE = Path('/data2/hunt-lab/scale'); GSEL = [8, 12, 16, 24, 32, 48, 64]
L1, PHI1, GMAX1 = 12, 0.39, 20      # browsable leaves, recommended recipe
L2, PHI2, GMAX2 = 48, 0.63, 24      # 'deep leaves': the most a two-level world can be stretched
CAP1 = GMAX1 ** 3 * PHI1 * L1; CAP2 = GMAX2 ** 3 * PHI2 * L2
gneed = lambda n: int(np.ceil((n / (L1 * PHI1)) ** (1 / 3)))
def levels(n, g=GMAX1):   # interior levels needed so leaves hold ~L1 images, each level a g^3 grid at PHI1 fill
    return int(max(1, np.ceil(np.log(max(n / L1, 1.0001)) / np.log(PHI1 * g ** 3))))
def row(name, kind, N, G, c):
    c = c[c >= 10].astype(np.float64); ptw = (c ** 2).sum() / c.sum()
    return {'dataset': name, 'kind': kind, 'N': int(N), 'G': G, 'blocks': int(len(c)), 'median': int(np.median(c)), 'typical': int(ptw), 'largest': int(c.max()),
            'g_typical': gneed(ptw), 'g_largest': gneed(c.max()), 'share_over_cap_L12_g20': r(c[c > CAP1].sum() / c.sum()), 'blocks_over_cap_L12_g20': int((c > CAP1).sum()),
            'share_over_cap_L48_g24': r(c[c > CAP2].sum() / c.sum()), 'blocks_over_cap_L48_g24': int((c > CAP2).sum()), 'levels_typical': 1 + levels(ptw), 'levels_largest': 1 + levels(c.max())}
rows = []
bl = {}
for G in GSEL:
    ijk, dims = bin_points(layout('c_md06'), G, 'uniform'); bl[G] = np.bincount(flat(ijk, dims)); bl[G] = bl[G][bl[G] > 0]
    rows.append(row('BL c_md06', 'measured', N, G, bl[G]))
for name in ['monet-2m', 'monet-19m', 'monet-104m', 'openalex-2m']:
    C = np.load(SCALE / name / 'coords3d.f32.npy', mmap_mode='r'); n = len(C)
    for G in GSEL:
        cnt = np.zeros(G ** 3, np.int64)
        for s in range(0, n, 8_000_000):
            q = np.minimum((np.asarray(C[s:s + 8_000_000]) * G).astype(np.int64), G - 1); cnt += np.bincount((q[:, 0] * G + q[:, 1]) * G + q[:, 2], minlength=G ** 3)
        rows.append(row(name, 'measured', n, G, cnt[cnt > 0])); print(rows[-1], flush=True)
for NN, lab in [(2_000_000, '2M'), (19_344_847, '19M'), (103_816_750, '104M')]:
    for G in GSEL:
        rows.append(row(f'flat ×{lab}', 'extrapolated', NN, G, bl[G] * (NN / N)))
f = lambda x: f'{x:,}'; pc = lambda v: f'{100 * v:.0f}%'
table = {'title': f'Same design at scale: blocks with ≥10 images; interior leaf target {L1} images, inner grid ≤ {GMAX1} (two-level capacity {int(CAP1):,} images per block; stretched to {L2}-image leaves and g ≤ {GMAX2}: {int(CAP2):,})',
         'cols': ['dataset', 'kind', 'G', 'blocks', 'median block', 'typical image\'s block', 'largest block', 'inner g for typical / largest', 'images beyond 2-level capacity', '…with deep leaves', 'levels needed typical / largest'],
         'rows': [[q['dataset'], q['kind'], q['G'], f(q['blocks']), f(q['median']), f(q['typical']), f(q['largest']), f"{q['g_typical']} / {q['g_largest']}", pc(q['share_over_cap_L12_g20']), pc(q['share_over_cap_L48_g24']), f"{q['levels_typical']} / {q['levels_largest']}"]
                  for q in rows if q['G'] in (12, 24, 48) and q['dataset'] != 'flat ×2M']}
dump(RESULTS / 'scale_implied.json', {'model': {'L1': L1, 'PHI1': PHI1, 'GMAX1': GMAX1, 'CAP1': CAP1, 'L2': L2, 'PHI2': PHI2, 'GMAX2': GMAX2, 'CAP2': CAP2}, 'rows': rows, 'table': table})
for q in table['rows']: print(q)
