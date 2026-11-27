"""What the vectors themselves can do on the judge panel: each held-out item goes to the option whose node mean vector is
nearest (cosine, centred). No names involved; this is the ceiling a perfect sign could approach, given how the clusters
overlap. Writes runs/<run>/ceiling.json.

  ceiling.py --dataset openalex --run sub12
"""
import argparse, json

import numpy as np

import data


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--dataset', required=True); ap.add_argument('--run', required=True); a = ap.parse_args()
    d = data.load(a.dataset); P = json.loads((data.NAMING / a.dataset / 'packs' / a.run / 'panel.json').read_text()); out = {}
    for lv, items in P.items():
        M = d.mean(lv); rows = np.array([i['row'] for i in items]); Z = d.vectors(rows)
        if d.gmean is not None and a.dataset == 'openalex': Z = data.unit(Z - d.gmean[None])
        ok = sum(int(i['options'][int(np.argmax(M[i['options']] @ z))] == i['node']) for i, z in zip(items, Z))
        out[lv] = dict(n=len(items), accuracy=round(ok / len(items), 4)); print(lv, out[lv])
    (data.NAMING / a.dataset / 'runs' / a.run / 'ceiling.json').write_text(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()
