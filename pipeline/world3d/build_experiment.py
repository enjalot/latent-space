"""The experiment sidecar of a world: named groups of clusters the page can dim or highlight (owner, 2026-11-26).

  python build_experiment.py surgery-r5-seq-e3dbal-flat --base world-monet-v1-e3dbal-flat --title "Local surgery R5"

A world built by adding data to another world (the local-surgery worlds) is compared with its base, cluster by cluster:
  original   clusters of the base, unchanged
  arrivals   clusters of the base that hold more images than they did (new images joined them)
  new        clusters the base does not have; also one group per arriving collection (labels[0] / labels[1] of the cluster)
Writes proto-aux/experiment/<world>/experiment.json:
  { title, base, note, groups: [{ key, label, parent?, clusters: [index in top.json, ...], images, added? }] }
The page (visualizer/world3d/experiment.js) shows one row per group in the settings panel when this file exists, and nothing
when it does not. Any other experiment can write the same file by hand or with its own script: the groups are just lists.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse, json
from pathlib import Path

ROOT = CFG.cluster; AUX = ROOT / 'proto-aux'

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('world'); ap.add_argument('--base', required=True); ap.add_argument('--title', default=''); ap.add_argument('--note', default=''); a = ap.parse_args()
    cs = json.loads((ROOT / a.world / 'top.json').read_text())['clusters']; base = {c['id']: c['count'] for c in json.loads((ROOT / a.base / 'top.json').read_text())['clusters']}
    orig, arr, new, by = [], [], [], {}; added = 0
    for i, c in enumerate(cs):
        if c['id'] not in base:
            new.append(i); k = (c['labels'][1] if len(c.get('labels', [])) > 1 else 'new', c['labels'][0] if c.get('labels') else 'new'); by.setdefault(k, []).append(i)
        elif c['count'] > base[c['id']]:
            arr.append(i); added += c['count'] - base[c['id']]
        else:
            orig.append(i)
    n = lambda idx: int(sum(cs[i]['count'] for i in idx))
    groups = [dict(key='original', label='Original clusters', clusters=orig, images=n(orig)),
              dict(key='arrivals', label='Original clusters with new arrivals', clusters=arr, images=n(arr), added=int(added)),
              dict(key='new', label='New rooms', clusters=new, images=n(new))]
    groups += [dict(key=f'new:{k}', label=lab, parent='new', clusters=idx, images=n(idx)) for (k, lab), idx in sorted(by.items(), key=lambda kv: -len(kv[1]))]
    out = AUX / 'experiment' / a.world; out.mkdir(parents=True, exist_ok=True)
    (out / 'experiment.json').write_text(json.dumps(dict(title=a.title or a.world, base=a.base, note=a.note, groups=groups), separators=(',', ':')))
    print(a.world, {g['key']: (len(g['clusters']), g['images']) for g in groups})
