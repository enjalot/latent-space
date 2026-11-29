"""Score what the reader read against what was drawn. Accuracy of a row = 1 - edit distance / length (letters and digits
only, case ignored). A technique is called readable at a size when its mean accuracy over the rows at that size (3 title
sets x 2 grounds = 6 rows) is at least 0.9; its smallest readable size is the smallest size from which every larger
size is readable too. Writes ocr/summary-<tag>.json and pagedata/ocr-summary.json (what techniques.html shows).
  venv/bin/python ocr_score.py [tag ...]"""
import json, re, sys, collections
import numpy as np
R = '/data2/hunt-lab/text/render/'; tags = sys.argv[1:] or ['base']
def lev(a, b):
    p = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        q = [i]
        for j, y in enumerate(b, 1): q.append(min(p[j] + 1, q[j - 1] + 1, p[j - 1] + (x != y)))
        p = q
    return p[-1]
norm = lambda s: re.sub(r'[^a-z0-9]', '', s.lower())
SIZES = [6, 8, 10, 12, 16, 24]; summary = {}
for tag in tags:
    d = json.load(open(R + f'ocr/read-{tag}.json')); acc = collections.defaultdict(list)
    for r in d:
        t, o = norm(r['text']), norm(r['read']); a = max(0.0, 1 - lev(t, o) / max(1, len(t)))
        acc[(r['id'], f"{r['axis']}{r['tilt']}", r['cap'])].append(a); acc[(r['id'], f"{r['axis']}{r['tilt']}", r['cap'], r['ground'])].append(a)
    ids = list(dict.fromkeys(r['id'] for r in d)); views = list(dict.fromkeys(f"{r['axis']}{r['tilt']}" for r in d)); grounds = list(dict.fromkeys(r['ground'] for r in d)); table = {}
    for i in ids:
        table[i] = {}
        for v in views:
            means = {c: float(np.mean(acc[(i, v, c)])) for c in SIZES}; ok = None
            for c in sorted(SIZES, reverse=True):
                if means[c] >= 0.9: ok = c
                else: break
            table[i][v] = dict(smallest=ok, accuracy={str(c): round(means[c], 3) for c in SIZES})
            for g in grounds: table[i][v][g] = {str(c): round(float(np.mean(acc[(i, v, c, g)])), 3) for c in SIZES}
    summary[tag] = dict(views=views, techniques=ids, grounds=grounds, rows_per_cell=len(acc[(ids[0], views[0], 6)]), table=table)
    json.dump(summary[tag], open(R + f'ocr/summary-{tag}.json', 'w'), indent=1)
    print(tag, 'rows per cell', summary[tag]['rows_per_cell']); print(f"{'technique':18s}" + ''.join(f'{v:>9s}' for v in views) + '   mean accuracy at 6 / 8 / 10 px, face-on')
    for i in ids: print(f'{i:18s}' + ''.join(f"{str(table[i][v]['smallest'] or '>24'):>9s}" for v in views) + '   ' + ' / '.join(f"{table[i][views[0]]['accuracy'][c]:.2f}" for c in ('6', '8', '10')))
json.dump(dict(reader='Tesseract 5 (tesseract.js), English, one line per image; rows flattened to face-on and enlarged to 32 px capitals', threshold=0.9, sizes=SIZES, runs=summary), open(R + 'pagedata/ocr-summary.json', 'w'))
