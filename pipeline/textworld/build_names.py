"""Names sidecar for the text-world prototype, from the naming track's finals.

  in   <naming>/<dataset>/final/names.{top,sub,fine}.json        (hierarchy ids)
       <pack>/hier/world-<dataset>-v1/fine.hfine.i32.npy         (naming fine id of each cell)
  out  <proto>/names/world-<dataset>-v1.json (+ .gz)   before flight: per region and per cluster
           { top: [[name, long, terms]], sub: [[name, long, terms]] }   (terms: up to 3 key terms, one string)
       <proto>/names/world-<dataset>-v1.pack.json      for `pipeline/textpack/build.py --names`:
           { top: [...], sub: [...], fine: [name per CELL of the tiles] }
<naming>, <pack>, <proto>: keys of configs/text.toml (pipeline/textsettings.py).
Run: <python> pipeline/textworld/build_names.py"""
import json, gzip, os, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()
OUT = f'{S.proto}/names/'
os.makedirs(OUT, exist_ok=True)
for ds in ('openalex', 'wikipedia'):
    lv = {l: {g['id']: g for g in json.load(open(f'{S.naming}/{ds}/final/names.{l}.json'))['groups']} for l in ('top', 'sub', 'fine')}
    def terms(g, name):
        seen, out = set(w.lower() for w in name.replace('&', ' ').split()), []
        for t in (g.get('terms') or []) + (g.get('keywords') or []):
            t = str(t).strip()
            if t and t.lower() not in seen and not any(t.lower() in s or s in t.lower() for s in seen):
                out.append(t); seen.add(t.lower())
            if len(out) == 3: break
        return ' · '.join(out)
    def rows(l):
        n = max(lv[l]) + 1
        return [[lv[l][i]['name'], lv[l][i].get('long') or '', terms(lv[l][i], lv[l][i]['name'])] if i in lv[l] else ['', '', ''] for i in range(n)]
    side = {'source': f'naming track final/ ({ds}), arm B3mix', 'top': rows('top'), 'sub': rows('sub')}
    p = f'{OUT}world-{ds}-v1.json'
    s = json.dumps(side, ensure_ascii=False, separators=(',', ':'))
    open(p, 'w').write(s); gzip.open(p + '.gz', 'wt', compresslevel=9).write(s)
    hf = np.load(f'{S.pack}/hier/world-{ds}-v1/fine.hfine.i32.npy')
    pack = {'top': [r[0] for r in side['top']], 'sub': [r[0] for r in side['sub']], 'fine': [lv['fine'][int(f)]['name'] if int(f) in lv['fine'] else '' for f in hf]}
    json.dump(pack, open(f'{OUT}world-{ds}-v1.pack.json', 'w'), ensure_ascii=False)
    print(ds, len(side['top']), len(side['sub']), len(pack['fine']), os.path.getsize(p + '.gz'))
