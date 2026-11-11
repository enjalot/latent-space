"""Trim the grid / scale study JSON to what the article's figures read -> <article>/src/data/study.json (static import).
No new numbers: every value is copied from studies/grid/*.json or studies/grid-article/derived.json.
  python3 pipeline/grid-article/build_study.py"""
import json
from pathlib import Path
LAB = Path('/home/enjalot/code/latent-hunt-lab'); S = LAB / 'studies/grid'
OUT = Path('/data2/hunt-lab/grid-article/hunt-grid/src/data/study.json')
L = lambda f: json.load(open(S / f))
sw = L('sweep.json'); ab = L('absorb.json'); gaps = L('gaps.json'); it = L('interior.json'); bud = L('budget.json'); sc = L('scale.json')
KEEP = ['layout', 'G', 'occupied', 'fill', 'med', 'ptw', 'max', 'gini', 'u10b', 'u10p', 'n26', 'buriedPts', 'comps', 'offMain', 'recall', 'recallAdj', 'seen', 'sky', 'log2hist']
sweep = [{k: r.get(k) for k in KEEP} for r in sw['records'] if r['mode'] == 'uniform']
game = [{k: r.get(k) for k in KEEP} for r in sw['records'] if r['mode'] == 'game160']
absorb = [{'layout': r['layout'], 'G': r['G'], 'T': r['T'], 'rule': r['rule'], 'before': r['blocks_before'], 'survivors': r['survivors'],
           'moved': r['moved_points'], 'share': r['moved_share'], 'fallback': r['fallback_share_of_moved'],
           'dispMean': r['disp_cells']['mean'], 'dispMax': r['disp_cells']['max'], 'nonAdj': r['disp_cells']['non_adjacent_share'],
           'cosNew': r['purity']['moved_cos_to_new_block'], 'cosNative': r['purity']['native_cos_to_block'], 'drop': r['purity']['recv_block_drop_mean']}
          for r in ab['records'] if r.get('mode', 'uniform') == 'uniform']
norm = [r for r in it['norm'] if r['dim'] == 3]
derived = json.load(open(LAB / 'studies/grid-article/derived.json'))
out = {'n': 1080814, 'layouts': sw['layouts'], 'GS': sw['GS'], 'sweep': sweep, 'game': game, 'absorb': absorb, 'gaps': gaps,
       'interiorNorm': norm, 'interiorRecipes': [r for r in it['recipes'] if r['dim'] == 3], 'budget': {'worlds': bud['worlds'], 'game': bud['game']},
       'scaleModel': sc['implied']['model'], 'scaleImplied': sc['implied']['rows'], 'scaleDerived': derived['scale']}
OUT.parent.mkdir(parents=True, exist_ok=True); OUT.write_text(json.dumps(out, separators=(',', ':')))
print(OUT, OUT.stat().st_size, len(sweep), len(game), len(absorb))
