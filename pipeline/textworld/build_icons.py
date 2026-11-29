"""Icon sidecar for the text-world prototype: the icons track's picks for the 4,516 OpenAlex topics, repacked into one
small atlas in the render library's font-atlas format, so textlayer.js can draw them as glyphs in its icon batch.

  in   <icons>/atlas/all/{msdf.png, manifest.json}       (icons track: 1,538 icons, 4096 px, RGB msdf)
       <icons>/final/openalex-s5b/topic/picks.json       (icons track: one pick + alternates per topic id)
  out  <proto>/icons/openalex-{clusters,topics}.{png,json}   (+ README.md, build.json)
<icons>, <proto>, <worlds>, <python>: keys of configs/text.toml (pipeline/textsettings.py).

A topic whose pick is not in the atlas takes its first alternate that is; else it has no icon (the page falls back).
The png is RGBA: RGB as baked, alpha = the median of the three (stands in for the true-distance channel the library's
halo reads). Run: <python> pipeline/textworld/build_icons.py"""
import json, os, sys
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

SRC = f'{S.icons}/'
OUT = f'{S.proto}/icons/'
os.makedirs(OUT, exist_ok=True)
man = json.load(open(SRC + 'atlas/all/manifest.json'))
picks = json.load(open(SRC + 'final/openalex-s5b/topic/picks.json'))['picks']
Image.MAX_IMAGE_PIXELS = None
src = np.asarray(Image.open(SRC + 'atlas/all/msdf.png').convert('RGB'))
icons = man['icons']
topic_icon, missing = {}, 0
for tid, p in picks.items():
    cand = [p['icon']] + list(p.get('alternates') or [])
    hit = next((c for c in cand if c in icons), None)
    if hit is None:
        missing += 1
        continue
    topic_icon[int(tid)] = hit
def pack(name, topics, what):
    """one atlas + json holding the icons of the given topic ids"""
    used = []
    for t in sorted(topics):
        k = topic_icon.get(t)
        if k is not None and k not in used:
            used.append(k)
    index = {k: i for i, k in enumerate(used)}
    PAD, W = 1, 1024
    x = y = rowh = 0
    place, rects = [], [icons[k]['msdf'] for k in used]
    for (sx, sy, w, h) in rects:
        if x + w + PAD > W:
            x, y, rowh = 0, y + rowh + PAD, 0
        place.append((x, y)); x += w + PAD; rowh = max(rowh, h)
    H = y + rowh
    out = np.zeros((H, W, 4), np.uint8)
    glyphs = []
    for k, (sx, sy, w, h), (dx, dy) in zip(used, rects, place):
        rgb = src[sy:sy + h, sx:sx + w]
        out[dy:dy + h, dx:dx + w, :3] = rgb
        out[dy:dy + h, dx:dx + w, 3] = np.median(rgb, axis=2)
        l, b, r, t = icons[k]['plane']
        glyphs += [0xE000 + index[k], 1.0, l, b, r, t, dx + 0.5, dy + 0.5, dx + w - 0.5, dy + h - 0.5]
    Image.fromarray(out).save(OUT + name + '.png', optimize=True)
    meta = man['meta']['msdf']
    j = {'name': what, 'type': 'mtsdf', 'size': meta['em_px'], 'range': meta['distance_range_px'], 'w': W, 'h': H,
         'ascender': 1, 'descender': 0, 'lineHeight': 1, 'capHeight': 1, 'xHeight': 1, 'glyphs': glyphs, 'kerning': [],
         'topic': {str(t): index[topic_icon[t]] for t in sorted(topics) if t in topic_icon},
         'icons': [{'id': k, 'name': icons[k]['name'], 'source': icons[k]['source'], 'licence': icons[k].get('licence')} for k in used]}
    json.dump(j, open(OUT + name + '.json', 'w'), separators=(',', ':'))
    return {'icons': len(used), 'topics': len(j['topic']), 'size': [W, H], 'png': os.path.getsize(OUT + name + '.png'), 'json': os.path.getsize(OUT + name + '.json')}

top = json.load(open(f'{S.worlds}/world-openalex-v1/top.json'))
outside = {c['topic'] for c in top['clusters']} | {c['topic'] for c in top['containers']}
res = {'openalex-clusters': pack('openalex-clusters', outside, 'OpenAlex icons for the majority topics of the clusters and regions of world-openalex-v1 (icons track picks, repacked)'),
       'openalex-topics': pack('openalex-topics', set(topic_icon), 'OpenAlex topic icons, all topics (icons track picks, repacked)')}
json.dump({'made_from': 'icons track atlas/all + final/openalex-s5b/topic/picks.json', 'topics_without_icon': missing, **res}, open(OUT + 'build.json', 'w'), indent=1)
open(OUT + 'README.md', 'w').write(f"""# Icon sidecar of the text-world prototype (`{S.host}:{S.proto}/icons/`)

Made by `pipeline/textworld/build_icons.py` (cluster venv python) from the icons track's
`atlas/all` and `final/openalex-s5b/topic/picks.json`. Nothing new was picked or drawn here: this is a repack, keyed by
OpenAlex topic id (the world's clusters, regions and cells each carry a majority topic).

| file | what |
| --- | --- |
| `openalex-clusters.{{png,json}}` | fetched before flight: the {res['openalex-clusters']['icons']} icons of the {res['openalex-clusters']['topics']} topics that are the majority topic of a cluster or region of `world-openalex-v1`. {res['openalex-clusters']['size']} px, {res['openalex-clusters']['png']:,} + {res['openalex-clusters']['json']:,} bytes |
| `openalex-topics.{{png,json}}` | fetched on entering the first cluster: all {res['openalex-topics']['icons']} icons, {res['openalex-topics']['topics']:,} topics ({missing} topics have no icon in the atlas). {res['openalex-topics']['size']} px, {res['openalex-topics']['png']:,} + {res['openalex-topics']['json']:,} bytes |
| `build.json` | the counts above |

Format: the render library's font-atlas JSON (`glyphs`: 10 numbers per icon, code point 0xE000 + index; 40 px per em,
distance range 6 px) plus `topic` {{topic id: icon index}} and `icons` (id, name, source, licence per index).
The png is RGBA: RGB = the baked multi-channel field, alpha = median of RGB.
""")
print(json.dumps(res))
