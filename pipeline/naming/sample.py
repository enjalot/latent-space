"""Step 1 of naming: pick the images that stand for each group and make a contact sheet. See README.md."""
import argparse, json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'cluster'))
import common as C

OUT = Path('/data2/hunt-lab/naming')
NEAR, FAR, CELL = 8, 4, 256


def bl():
    return dict(n=C.N, z=C.load_z(128), thumbs=C.Thumbs())


DATASETS = {'bl': bl}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--labels', required=True); ap.add_argument('--run', required=True); ap.add_argument('--dataset', default='bl')
    ap.add_argument('--min', type=int, default=30, help='groups smaller than this are skipped')
    a = ap.parse_args()
    from PIL import Image
    d = DATASETS[a.dataset](); z = d['z']; lab = np.load(a.labels); assert len(lab) == d['n'], (len(lab), d['n'])
    run = OUT / a.run; (run / 'sheets').mkdir(parents=True, exist_ok=True)
    ids = [int(g) for g in np.unique(lab[lab >= 0]) if (lab == g).sum() >= a.min]
    order = np.argsort(lab, kind='stable'); sorted_lab = lab[order]
    med = np.zeros((len(ids), z.shape[1]), np.float32); groups = []; rng = np.random.default_rng(7)
    for gi, g in enumerate(ids):
        m = order[np.searchsorted(sorted_lab, g):np.searchsorted(sorted_lab, g, 'right')]
        Z = np.asarray(z[np.sort(m)], np.float32); m = np.sort(m)
        c = np.median(Z, 0); c /= np.linalg.norm(c) + 1e-9; med[gi] = c           # the group's MEDIAN vector: typical, not pulled by strays
        sim = Z @ c; near = np.argsort(-sim)[:NEAR]
        rest = np.setdiff1d(np.arange(len(m)), near); far = rng.choice(rest, min(FAR, len(rest)), replace=False) if len(rest) else np.array([], int)
        rows = [int(m[i]) for i in near] + [int(m[i]) for i in far]
        sheet = Image.new('RGB', (4 * CELL, 3 * CELL), (20, 18, 16))
        for k, r in enumerate(rows):
            sheet.paste(d['thumbs'].image(r, CELL - 6), ((k % 4) * CELL + 3, (k // 4) * CELL + 3))
        sheet.save(run / 'sheets' / f'{g}.jpg', quality=85)
        groups.append(dict(id=g, count=int(len(m)), rows=rows, near=NEAR, medianSim=round(float(np.median(sim)), 3)))
        if gi % 50 == 0: print(gi, '/', len(ids), flush=True)
    S = med @ med.T; np.fill_diagonal(S, -2)
    for gi, grp in enumerate(groups):
        o = np.argsort(-S[gi])[:5]; grp['neighbours'] = [dict(id=ids[j], sim=round(float(S[gi, j]), 3)) for j in o]
    (run / 'samples.json').write_text(json.dumps(dict(dataset=a.dataset, labels=a.labels, layout=f'{NEAR} nearest the median (rows 1-2), {FAR} random others (row 3)', groups=groups), indent=1))
    print('wrote', run / 'samples.json', len(groups), 'groups')


if __name__ == '__main__':
    main()
