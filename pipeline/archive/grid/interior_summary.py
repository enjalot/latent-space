"""Aggregate study 4 (results/interior_study.json: UMAP recipe sweep) and 4b (results/interior_norm.json: normalisation blend,
leaf target, 3D vs 2D) -> results/interior_summary.json (gallery tables) + studies/grid/interior.json (article data)."""
import math
import numpy as np
from collections import defaultdict
from common import *
res = json.loads((RESULTS / 'interior_study.json').read_text()); nrm = json.loads((RESULTS / 'interior_norm.json').read_text())
pc = lambda v: f'{100 * v:.0f}%'
# 4: recipe sweep, compared on the rank-normalised layout where every recipe reaches the same leaf size
def gstar(rec, target=12): return min(rec['g'], key=lambda s: abs(math.log(s['leaf_mean'] / target)))
agg = defaultdict(list)
for x in res:
    if x['n'] >= 300 and x['norm'] == 'rank': agg[(x['dim'], x['nn'], x['min_dist'])].append((x, gstar(x)))
recipes = []
for k, v in sorted(agg.items(), key=lambda kv: (-kv[0][0], kv[0][1], kv[0][2])):
    S = [s for _, s in v]; m = lambda f: float(np.mean([f(s) for s in S]))
    recipes.append({'dim': k[0], 'nn': k[1], 'min_dist': k[2], 'blocks': len(v), 'leaf_mean': r(m(lambda s: s['leaf_mean']), 1), 'recall_same': r(m(lambda s: s['recall_same'])), 'recall_adj': r(m(lambda s: s['recall_adj'])),
                    'fill': r(m(lambda s: s['fill'])), 'leaf_max_over_mean': r(m(lambda s: s['leaf_max'] / s['leaf_mean']), 1), 'wall_s_mean': r(np.mean([x['wall_s'] for x, _ in v]), 1)})
# 4b: blend x target x dim
norm = []
for tgt in sorted({x['target'] for x in nrm}):
    for dim in (3, 2):
        for al in sorted({x['alpha'] for x in nrm}):
            S = [x for x in nrm if x['target'] == tgt and x['dim'] == dim and x['alpha'] == al and x['n'] >= 300]; m = lambda k: float(np.mean([x[k] for x in S]))
            norm.append({'target': tgt, 'dim': dim, 'alpha': al, 'blocks': len(S), 'g_mean': r(m('g'), 1), 'g_max': int(max(x['g'] for x in S)), 'leaf_mean': r(m('leaf_mean'), 1), 'leaf_med': r(m('leaf_med'), 1), 'leaf_p90': r(m('leaf_p90'), 1),
                         'leaf_max_over_mean': r(np.mean([x['leaf_max'] / x['leaf_mean'] for x in S]), 1), 'fill': r(m('fill')), 'recall_same': r(m('recall_same')), 'recall_adj': r(m('recall_adj')),
                         'missed_target': int(sum(abs(math.log(x['leaf_mean'] / tgt)) > 0.5 for x in S))})
per_block = [x for x in nrm if x['dim'] == 3 and x['alpha'] == 0.5 and x['target'] == 12]; per_block.sort(key=lambda x: x['n'])
table = {'cols': ['leaf target', 'interior', 'blend α (0 = UMAP shape, 1 = equal mass)', 'inner g (mean / max)', 'median leaf', 'p90 leaf', 'largest ÷ mean', 'cells used', 'same-leaf recall', 'same or adjacent', 'blocks that miss the target'],
         'rows': [[q['target'], f"{q['dim']}D", q['alpha'], f"{q['g_mean']} / {q['g_max']}", q['leaf_med'], q['leaf_p90'], q['leaf_max_over_mean'], pc(q['fill']), pc(q['recall_same']), pc(q['recall_adj']), q['missed_target']] for q in norm if q['target'] in (12, 48)]}
table['rec'] = next(i for i, q in enumerate([q for q in norm if q['target'] in (12, 48)]) if (q['target'], q['dim'], q['alpha']) == (12, 3, 0.5))
table['gcols'] = ['UMAP recipe (rank-normalised, leaf ≈ 12)', 'n_neighbors', 'min_dist', 'same-leaf recall', 'same or adjacent', 'cells used', 'largest ÷ mean leaf', 'fit time s (mean, 1 thread)']
table['grows'] = [[f"{q['dim']}D", q['nn'], q['min_dist'], pc(q['recall_same']), pc(q['recall_adj']), pc(q['fill']), q['leaf_max_over_mean'], q['wall_s_mean']] for q in recipes]
out = {'about': 'Study 4/4b on 40 blocks (10..25,476 images) stratified by log size from c_md06/G=12/T=10; pooled rows use the 23 blocks with >=300 images. Local truth = exact cosine 10-NN inside the block (block-centred PCA96).',
       'recipes': recipes, 'norm': norm, 'per_block_rec': per_block, 'recommended': {'dim': 3, 'n_neighbors': 15, 'min_dist': 0.3, 'alpha': 0.5, 'leaf_target': 12, 'gmax': 20}, 'table': table}
dump(RESULTS / 'interior_summary.json', out); dump(STUDY / 'interior.json', {k: out[k] for k in out if k != 'table'})
for q in recipes: print(q)
