"""Build the static naming gallery: ~/.agent/hunt-lab/text-lab/naming/ (index.html, naming.js, gallery.css, data-<dataset>.json).

  /data2/hunt-lab/cluster/venv/bin/python page/build.py            (run from pipeline/textnaming)

data-<dataset>.json: the comparison subtree (run sub12): the tree, every arm's names per node, five sample titles per node,
and scores.json. Nothing here is secret: titles and Wikipedia passages only.
"""
import json, shutil, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE.parent))
import arms, data  # noqa: E402

OUT = Path.home() / '.agent/hunt-lab/text-lab/naming'
ORDER = ['B0L', 'B0T', 'B1', 'B2', 'B2t', 'B2b8', 'B3', 'B2q7', 'B2q32', 'B3mix', 'B4', 'B4mix', 'FINAL']
LABEL = {'B0L': 'B0 label majority', 'B0T': 'B0 key terms', 'B1': 'B1 top-down direct', 'B2': 'B2 bottom-up', 'B2t': 'B2 + a few titles', 'B2b8': 'B2, 8 nodes per call', 'B3': 'B3 bottom-up + top-down',
         'B2q7': 'B2 local 7b', 'B2q32': 'B2 local 32b (fine only)', 'B3mix': 'B3 local fine, hosted above', 'B4': 'B4 = B3 + test and repair', 'B4mix': 'B4 on local fine names', 'FINAL': 'Final (full run)'}


def main():
    OUT.mkdir(parents=True, exist_ok=True); built = []
    for ds in ('openalex', 'wikipedia'):
        if not (data.NAMING / ds / 'runs' / 'sub12').exists(): continue
        R = arms.Run(ds, 'sub12'); present = [a for a in ORDER if (R.out / a / 'fine.json').exists()]
        names = {a: {lv: {str(i): [r['name'], r['long'], r.get('icon_hint', []), r.get('was')] for i, r in R.load(a, lv).items()} for lv in data.LEVELS} for a in present}
        fdir = data.NAMING / ds / 'final'
        if (fdir / 'names.fine.json').exists():                    # the delivered names, for the nodes of the comparison subtree
            names['FINAL'] = {}
            for lv in data.LEVELS:
                want = set(R.by[lv]); names['FINAL'][lv] = {str(g['id']): [g['name'], g['long'], g.get('icon_hint', []), None] for g in json.loads((fdir / f'names.{lv}.json').read_text())['groups'] if g['id'] in want}
            present.append('FINAL')
        tree = []
        for t in R.N['levels']['top']:
            subs = []
            for s in t['children']:
                sn = R.by['sub'][s]; subs.append(dict(id=s, size=sn['size'], terms=sn['terms'][:6], titles=R.titles(sn['near'][:5]), fine=[dict(id=f, size=R.by['fine'][f]['size'], titles=[x[:160] for x in R.titles(R.by['fine'][f]['near'][:3] + R.by['fine'][f]['rand'][:2])]) for f in sn['children']]))
            tree.append(dict(id=t['id'], size=t['size'], titles=R.titles(t['near'][:5]), subs=subs))
        sc = json.loads((R.out / 'scores.json').read_text()) if (R.out / 'scores.json').exists() else {}
        cl = R.out / 'ceiling.json'; sc['ceiling'] = json.loads(cl.read_text()) if cl.exists() else {}
        fs = data.NAMING / ds / 'runs' / 'full' / 'scores.json'; sc['full'] = json.loads(fs.read_text()) if fs.exists() else None
        fin = data.NAMING / ds / 'final' / 'summary.json'
        d = dict(dataset=ds, arms=[dict(key=a, label=LABEL.get(a, a)) for a in present], tree=tree, names=names, scores=sc, final=json.loads(fin.read_text()) if fin.exists() else None)
        (OUT / f'data-{ds}.json').write_text(json.dumps(d, separators=(',', ':'))); built.append(ds); print(ds, present, round((OUT / f'data-{ds}.json').stat().st_size / 1e6, 2), 'MB')
    for f in ('index.html', 'naming.js', 'naming.css'): shutil.copy(HERE / f, OUT / f)
    shutil.copy(HERE.parent.parent.parent / 'experiments/explainers/gallery.css', OUT / 'gallery.css')
    (OUT / 'datasets.json').write_text(json.dumps(built)); print('wrote', OUT)


if __name__ == '__main__':
    main()
