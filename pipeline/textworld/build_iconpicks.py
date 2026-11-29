"""Icon picks sidecar: the icons track's final picks, cut down to what the page needs, so it never fetches the 10 MB
picks file or an atlas manifest. An icon is addressed by its cell index in a bitmap atlas (cells in a square grid).

  in   <icons>/final/<dataset>/picks.{sub,fine}.json, atlas/<dataset>/{all,region/<top>}/manifest.json
  out  <proto>/iconpicks/<dataset>/sub.json           {cell, cols, icons: [index in all/bitmap32 per cluster id, -1 = fallback]}
       <proto>/iconpicks/<dataset>/region/<top>.json  {cell, cols, start, icons: [index in region/<top>/bitmap64 per fine id from start]}
Picks marked `fallback` get -1 (the page shows a monogram). Run with the cluster venv python (`python` in configs/text.toml; <icons>, <proto>, <worlds> are keys there too)."""
import json, os, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()
for ds in ('openalex', 'wikipedia'):
    A = f'{S.icons}/atlas/{ds}/'; F = f'{S.icons}/final/{ds}/'; O = f'{S.proto}/iconpicks/{ds}/'
    os.makedirs(O + 'region', exist_ok=True)
    H = f'{S.worlds}/{ds}/hierarchy/'
    fine_parent = np.load(H + 'fine.parent.i32.npy'); sub_parent = np.load(H + 'sub.parent.i32.npy'); fine_top = sub_parent[fine_parent]
    man = json.load(open(A + 'all/manifest.json')); sub = json.load(open(F + 'picks.sub.json'))['picks']
    idx = lambda m, p: -1 if (p is None or p.get('fallback') or p['icon'] not in m['icons']) else m['icons'][p['icon']]['i']
    json.dump({'cell': 32, 'cols': man['meta']['bitmap32']['size'][0] // 32, 'icons': [idx(man, sub.get(str(i))) for i in range(len(sub_parent))]}, open(O + 'sub.json', 'w'), separators=(',', ':'))
    fine = json.load(open(F + 'picks.fine.json'))['picks']; nfb = 0
    for t in range(int(sub_parent.max()) + 1):
        ids = np.nonzero(fine_top == t)[0]; m = json.load(open(f'{A}region/{t}/manifest.json'))
        ic = [idx(m, fine.get(str(int(i)))) for i in range(int(ids[0]), int(ids[-1]) + 1)]; nfb += sum(1 for x in ic if x < 0)
        json.dump({'cell': 64, 'cols': m['meta']['bitmap64']['size'][0] // 64, 'start': int(ids[0]), 'icons': ic}, open(f'{O}region/{t}.json', 'w'), separators=(',', ':'))
    print(ds, 'sub without icon', sum(1 for i in range(len(sub_parent)) if idx(man, sub.get(str(i))) < 0), 'fine without icon', nfb, 'sub.json', os.path.getsize(O + 'sub.json'))
