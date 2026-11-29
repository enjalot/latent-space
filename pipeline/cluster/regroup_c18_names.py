"""E3 naming audit (plan-cluster-cuts-c18-20261122.md, Experiment 2 step 2), by the criterion fixed in e3-c18-cuts.md before
any name was read:

  python regroup_c18_names.py categorize        one of 11 categories per named sub-container of today's world (labels-l2,
                                                world-monet-v1-leaf16-flat names), Haiku 5.5 via OpenRouter, batches of 60
  python regroup_c18_names.py audit <cut> ...   per container: category shares from its images' labels-l2; a join is >= 2
                                                categories each >= 15% with at least one pair not in ADJACENT
Cuts are row-label files: <cluster>/work/e3/<cut>.npy (or work/e/<cut>.npy over sub-containers).
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, re, sys, time
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'naming'))
M = CFG.ruler_m; OUT = CFG.cluster / 'work/e3'; E = CFG.cluster / 'work/e'
FLAT = CFG.cluster; CATS = ['people and portraits', 'animals', 'nature and landscape', 'architecture and interiors', 'vehicles', 'food and drink',
                                                'products and objects', 'fashion and apparel', 'art, illustration, graphics, text and maps', 'events, crowds and sports', 'technology and screens']
ADJACENT = {frozenset(p) for p in [(3, 6), (0, 7), (0, 9), (2, 3), (5, 6), (6, 10)]}
SHARE = 0.15


def l2_names():
    top = json.loads((FLAT / 'world-monet-v1-leaf16-flat' / 'top.json').read_text())['clusters']; nm = json.loads((FLAT / 'proto-aux' / 'names' / 'world-monet-v1-leaf16-flat' / 'names.json').read_text())['clusters']
    return {c['id']: (n.get('name') or c['label'], n.get('description', '')) for c, n in zip(top, nm)}


def categorize():
    from llm import complete, LAST
    p = OUT / 'l2-categories.json'; done = json.loads(p.read_text()) if p.exists() else {'cats': {}, 'cost': 0.0}
    names = l2_names(); todo = [i for i in sorted(names) if str(i) not in done['cats']]
    for a in range(0, len(todo), 60):
        ids = todo[a:a + 60]
        txt = ('Assign each image group below to exactly one category by what its images depict. Categories (use the number):\n' + '\n'.join(f'{k}: {c}' for k, c in enumerate(CATS)) +
               '\n\nGroups (id: name - description):\n' + '\n'.join(f'{i}: {names[i][0]} - {names[i][1][:160]}' for i in ids) +
               '\n\nReply with only a JSON object mapping each id to its category number, e.g. {"12": 3, "40": 0}.')
        for attempt in range(3):
            out, _, _ = complete('openrouter', 'anthropic/claude-haiku-5.5', txt, max_tokens=2000); done['cost'] += LAST.cost or 0
            try:
                m = json.loads(re.search(r'\{.*\}', out, re.S).group(0)); got = {str(int(k)): int(v) for k, v in m.items() if int(k) in ids and 0 <= int(v) < len(CATS)}
                if len(got) >= len(ids) * 0.9:
                    done['cats'].update(got); break
            except Exception as err:
                print('retry', a, err)
        p.write_text(json.dumps(done, indent=1)); print(time.strftime('%H:%M:%S'), 'categorized', len(done['cats']), 'cost', round(done['cost'], 4), flush=True)
    missing = [i for i in names if str(i) not in done['cats']]; print('missing', missing)


def audit(cuts):
    cat = json.loads((OUT / 'l2-categories.json').read_text())['cats']; L2 = np.load(M / 'labels-l2.i32.npy').astype(np.int64)
    c_of = np.full(int(L2.max()) + 1, -1); [c_of.__setitem__(int(k), v) for k, v in cat.items()]; rc = c_of[L2]; names = l2_names(); res = json.loads((OUT / 'audit.json').read_text()) if (OUT / 'audit.json').exists() else {}
    for cut in cuts:
        f = OUT / f'{cut}.npy'; row = np.load(f).astype(np.int64) if f.exists() else np.load(E / f'{cut}.npy').astype(np.int64)[L2]
        K = int(row.max()) + 1; ok = rc >= 0; nc = len(CATS); tab = np.bincount(row[ok] * nc + rc[ok], minlength=K * nc).reshape(K, nc).astype(float); tab /= tab.sum(1, keepdims=True)
        ns = int(L2.max()) + 1; sub = np.bincount(row * ns + L2, minlength=K * ns).reshape(K, ns).astype(float); joins = []
        for c in range(K):
            big = [j for j in range(len(CATS)) if tab[c, j] >= SHARE]
            bad = [(a, b) for i, a in enumerate(big) for b in big[i + 1:] if frozenset((a, b)) not in ADJACENT]
            if bad:
                top = np.argsort(-sub[c])[:5]
                joins.append(dict(container=c, cats={CATS[j]: round(float(tab[c, j]), 2) for j in big}, top_subs=[(names[int(s)][0], round(float(sub[c, s] / sub[c].sum()), 2)) for s in top]))
        res[cut] = dict(k=K, joins=len(joins), share=round(100 * len(joins) / K, 1), list=joins); print(cut, K, 'joins', len(joins), f'{100 * len(joins) / K:.1f}%', flush=True)
    (OUT / 'audit.json').write_text(json.dumps(res, indent=1))


if __name__ == '__main__':
    categorize() if sys.argv[1] == 'categorize' else audit(sys.argv[2:])
