"""Totals, level costs and budgets from the built tiles. Writes studies/text/pack/results/totals.json (and copies each
world's build totals to results/build-<world>.json) for the page and the notes.

    python pipeline/textpack/totals.py
"""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()
T = S.pack / 'tiles'; RES = Path(__file__).resolve().parents[2] / 'studies/text/pack/results'
def fb(b): return f'{b:.0f} B' if b < 1000 else f'{b / 1e3:.1f} KB' if b < 1e6 else f'{b / 1e6:.1f} MB' if b < 1e9 else f'{b / 1e9:.2f} GB'
def load(w):
    p = T / w / 'build.json'
    if not p.exists(): return None
    b = json.loads(p.read_text()); (RES / f'build-{w}.json').write_text(json.dumps(dict(world=w, totals=b['totals'], tops=[{k: v for k, v in t.items() if k != 'raw'} for t in b['tops']])))
    return b
def col(b, label, scale=1.0, extra=None):
    t = b['totals']; d = dict(label=label, items=round(t['items'] * scale), cells=round(t['cells'] * scale), manifest=t['manifest_gz'], labels=t['labels_gz'], names=t['head'] * scale, previews=t['pv'] * scale, titles=t['tt'] * scale,
                              records=t['rc'] * scale if t['rc'] else None, passages=None)
    d.update(extra or {}); d['total'] = sum(d[k] or 0 for k in ('manifest', 'labels', 'previews', 'titles', 'records', 'passages')); return d
def med(b, f): return float(np.median([f(t) for t in b['tops']]))

oa = load('world-openalex-v1'); oi = load('openalex-interim'); ws = load('wikipedia-standin'); ww = load('world-wikipedia-v1'); wk = json.loads((RES / 'wikipedia.json').read_text()) if (RES / 'wikipedia.json').exists() else None
pj = T / 'wikipedia-passages/p/passages.json'; ps = json.loads(pj.read_text()) if pj.exists() else None
N_WIKI, N_OA125 = 41_969_857, 125_000_000
cols = [col(oa, f"OpenAlex 18.27M (bundle world-openalex-v1, {oa['totals']['cells']:,} cells of about {oa['totals']['items'] / oa['totals']['cells']:.0f})"),
        col(oi, f"OpenAlex 18.27M, cells of about {oi['totals']['items'] / oi['totals']['cells']:.0f} (interim cut, {oi['totals']['cells']:,} cells)"),
        col(oa, 'OpenAlex 125M (scaled)', N_OA125 / oa['totals']['items'])]
pas = dict(passages=sum(r['seg'] + r['idx'] for r in ps['shards'])) if ps else {}
wiki_basis = 'no Wikipedia tiles built'
if ww:
    cols.append(col(ww, f"Wikipedia 4M sample (bundle world-wikipedia-v1, {ww['totals']['cells']:,} cells; passage store for all 41.97M)", 1.0, pas))
    wiki_basis = f"the worlds track's bundle world-wikipedia-v1, a uniform sample of {ww['totals']['items']:,} passages in {ww['totals']['cells']:,} cells; the passage store holds all 41,969,857"
if ws:
    cols.append(col(ws, 'Wikipedia 41.97M (previews and titles scaled from a stand-in cut at true density; passages as built)', N_WIKI / ws['totals']['items'], pas))
tiers = [dict(key='manifest', label='before flight: names and icon ids of containers and sub-containers (gzip JSON)'), dict(key='labels', label='label names and link pattern (once)'),
         dict(key='names', label='cell names, icons, sizes: the cell tables of all containers (part of the next row)'), dict(key='previews', label='preview packs: cell tables + 3 lines per cell'),
         dict(key='titles', label='titles packs: every item, one block per cell'), dict(key='records', label='records packs (DOI, type)'), dict(key='passages', label='passage store (article order, blocks of 16)'), dict(key='total', label='all tiers')]
o = oa['totals']; per_cell_tt = o['tt'] / o['cells']; per_cell_rc = o['rc'] / o['cells']
wl = dict(l1='not built yet', l2='', l3='', l4='')
if ww or ws:
    w = (ww or ws)['totals']; blk = ps and sum(r['seg'] for r in ps['shards']) / sum(r['blocks'] for r in ps['shards'])
    wl = dict(l1=f"{fb(w['manifest_gz'])} ({fb(w['manifest'])} before gzip), 1 request",
              l2=f"{w['pv'] / w['cells']:.0f} B per cell ({w['head'] / w['cells']:.0f} B names only): median {fb(med(ww or ws, lambda t: t['pv']))} per container",
              l3=f"{fb(w['tt'] / w['cells'])} per cell, {w['tt'] / w['items']:.1f} B per passage (article title and the first 90 characters of each passage)",
              l4=(f"2 requests the first time in a region: a 4 KB index page, then a block of 16 passages, {fb(blk)} (the passage, its neighbours); 1 request after" if blk else 'passage store not built'))
levels = [
    dict(level='1. Before flight', text=f"names and icon ids of {o and oa['totals']['tops_built']} containers and {len(json.loads((T / 'world-openalex-v1/manifest.json').read_text())['subs']['name']):,} sub-containers", form='one JSON file, gzip; plain strings and 16-bit ids',
         openalex=f"{fb(o['manifest_gz'])} ({fb(o['manifest'])} before gzip), 1 request", wikipedia=wl['l1']),
    dict(level='2. Entering a container', text='per cell: name, icon id, size; up to 3 preview lines of 60 characters', form='one preview pack per container: cell table, then a block of lines per sub-container; whole on the web, cell table first and lines by range on a phone',
         openalex=f"median {fb(med(oa, lambda t: t['pv']))} per container (largest {fb(max(t['pv'] for t in oa['tops']))}); names only {fb(med(oa, lambda t: t['head']))}; {o['pv'] / o['cells']:.0f} B per cell, {o['head'] / o['cells']:.1f} B of it the name row", wikipedia=wl['l2']),
    dict(level='3. Aiming at a cell (peek)', text='every item of the cell: full title, year, topic (Wikipedia: article title, first words, position)', form='one byte range of the container\'s titles pack; one deflate block per cell',
         openalex=f"{fb(per_cell_tt)} per cell, {o['tt'] / o['items']:.1f} B per title ({o['raw']['tt'] / o['items']:.0f} B before compression)", wikipedia=wl['l3']),
    dict(level='4. Opening an item', text='the rest of the record: DOI link and type (Wikipedia: the passage and its neighbours in the article)', form='one byte range of the records pack (OpenAlex) or of the passage store (Wikipedia)',
         openalex=f"{fb(per_cell_rc)} per cell ({o['rc'] / o['items']:.1f} B per work); later opens in the same cell cost nothing. Label names {fb(o['labels_gz'])} once", wikipedia=wl['l4'])]
budget = [
    dict(what='before flight', phone=f"{fb(o['manifest_gz'])} (manifest)", web=f"{fb(o['manifest_gz'])} (manifest); optionally every cell name in the world, {fb(o['head'])} more", desktop='everything below is local'),
    dict(what='entering a container', phone=f"cell table only: median {fb(med(oa, lambda t: t['head']))}, 1 request", web=f"whole preview pack: median {fb(med(oa, lambda t: t['pv']))}, 1 request", desktop='read from disk'),
    dict(what='approaching cells', phone=f"preview lines of one sub-container by range: median {fb(med(oa, lambda t: (t['pv'] - t['head']) / t['subs']))}, 1 request per sub-container neared", web='already loaded', desktop='read from disk'),
    dict(what='peeking at a cell', phone=f"{fb(per_cell_tt)}, 1 request", web=f"{fb(per_cell_tt)}, 1 request; neighbours of the aimed cell can be fetched ahead", desktop='read from disk'),
    dict(what='opening an item', phone=f"{fb(per_cell_rc)} (+ {fb(o['labels_gz'])} label names once)", web='the same', desktop='read from disk'),
    dict(what='in the background', phone='nothing', web=f"all preview packs of the world: {fb(o['pv'])} (OpenAlex 18.27M), so every cell of every container has its name and lines without a request", desktop='n/a'),
    dict(what='total held / stored', phone='24 MB cache cap in the loader (about 2,000 peeked cells)', web=f"previews {fb(o['pv'])} + cache; titles ({fb(o['tt'])}) and records ({fb(o['rc'])}) stream", desktop=f"everything: {fb(o['pv'] + o['tt'] + o['rc'])} for OpenAlex 18.27M, most of a 1 GB bundle"),
]
handoff = [
    dict(track='Render', text="Import visualizer/text/texttiles.js. Call open() before flight for container and sub-container names; container(top) on entering for the cell table (name, icon id, size per cell, in bundle leaf order); previews(top, s) for the lines on cell faces; titles(top, cell) for the peek list; record(top, cell, i) for the opened card. locate(sub, leaf) maps a bundle's ids to (top, cell). Strings arrive whole and already shortened to 60 characters for previews; lay them out from the shared glyph atlas. Characters outside the atlas need a fallback (draw that line once into a canvas texture)."),
    dict(track='Worlds', text="Nothing changes in the bundle. After a bundle is (re)built run pipeline/textpack/bundle.py <bundle> and build.py --all (36 seconds for OpenAlex). The builder takes the bundle's leaves as cells and each leaf's `sample` rows as its preview lines, so keep `sample` ordered nearest-first. For Wikipedia the passage store is built once for all 41,969,857 passages and needs only the global passage row of each hierarchy row (rows.global), so a larger sample or the full corpus reuses it."),
    dict(track='Naming and icons', text="Hand the builder one JSON: {top, sub, fine: [names], top_icon, sub_icon, fine_icon: [ids]} indexed by hierarchy id (--names). Names go into the manifest (containers, sub-containers) and the cell tables (cells); until then cells carry their majority topic and containers their majority subfields. A cell name costs about its length in bytes before compression, so there is no pressure to shorten names for transfer."),
]
not_done = [
    'Nothing was run on a real phone or on a CDN bucket of our own: the R2 and CloudFront behaviour is from requests to the existing public buckets, and decode times are from headless Chromium with software rendering on ' + S.host + '.',
    'No WebGL text was drawn here: GPU sizes for text are computed (16 bytes per glyph instance, the render track\'s atlas dimensions), and picture sizes are from tiles rendered with Pillow, not from the game.',
    'The token-id encoding and brotli blocks (each about a fifth off the titles tier) were measured but not built into the format.',
    'Preview lines are the bundle\'s rows nearest each leaf centre, shortened; whether those are the most telling titles was not judged.',
]
if ww: not_done.append('The Wikipedia bundle is a 4,000,000-passage sample, so its cells are about a tenth as dense as a full world: the 41.97M column is scaled from a separate stand-in cut at full density (48 neighbourhoods), not from a full hierarchy.')
if not ww: not_done.append('The Wikipedia tiles are built on a stand-in cut (48 neighbourhoods), because the worlds track\'s Wikipedia hierarchy and bundle were not ready; the passage store is complete and does not depend on the hierarchy.')
out = dict(datasets=cols, tiers=tiers, levels=levels, budget=budget, handoff=handoff, not_done=not_done, openalex=dict(cells=o['cells'], items=o['items']), wikipedia=dict(basis=wiki_basis),
           note='Scaled columns multiply bytes by the number of items; names of containers are not scaled. Cache-control and CDN overheads are not included.')
(RES / 'totals.json').write_text(json.dumps(out, indent=1)); print(json.dumps([{k: (fb(v) if isinstance(v, (int, float)) and k not in ('items', 'cells') else v) for k, v in c.items()} for c in cols], indent=1)); print(json.dumps(levels, indent=1))
