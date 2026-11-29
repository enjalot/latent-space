"""Naming quality pass for the two 104M bundles (monet104-leaf-base, monet104-leaf-surgery).

  V=/data2/hunt-lab/cluster/venv/bin/python
  $V rename104.py families      family drafts (member names + a contact sheet), then one sibling pass over all
  $V rename104.py clusters      weak cluster names (name_overlap < 0.5, largest first) until the budget is spent
  $V rename104.py apply         mechanical fixes + the new names into both bundles' clusters.json / families.json

Model: anthropic/claude-haiku-5.5 through OpenRouter (pipeline/naming/llm.py). Budget: 3.00 USD for the whole pass,
counted from OpenRouter's reported cost, ledger in /data2/hunt-lab/hexmap/work/naming104/ledger.jsonl; the run stops
before a call would pass CAP. Pictures from non-commercial collections (places365, rxrx1, rxrx3, gz2) are never put on
a sheet; groups made only of those keep the names from their own labels.
"""
import io, json, re, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / 'naming')); sys.path.insert(0, str(HERE.parent / 'map2d'))
import llm  # noqa: E402
from bake import REC  # noqa: E402

OUT = Path('/data2/hunt-lab/hexmap'); BASE = OUT / 'monet104-leaf-base'; SURG = OUT / 'monet104-leaf-surgery'
RUN = OUT / 'work' / 'naming104'; RUN.mkdir(parents=True, exist_ok=True); LEDGER = RUN / 'ledger.jsonl'
MODEL = 'anthropic/claude-haiku-5.5'; CAP = 3.00; STOP_AT = 2.85
NC = {'places365', 'rxrx1', 'rxrx3', 'gz2'}
_lock = threading.Lock()


def spent():
    if not LEDGER.exists():
        return 0.0
    return sum(json.loads(l).get('cost') or 0.0 for l in LEDGER.read_text().splitlines() if l.strip())


def call(kind, gid, text, jpeg=None, mt=1500):
    with _lock:
        if spent() >= STOP_AT:
            raise RuntimeError('budget')
    t = time.monotonic(); out, ti, to = llm.complete('openrouter', MODEL, text, jpeg, max_tokens=mt)
    cost = getattr(llm.LAST, 'cost', None)
    if cost is None:                                   # fall back to list price if the provider did not report it
        cost = ti * 1e-6 + to * 5e-6
    with _lock:
        with open(LEDGER, 'a') as f:
            f.write(json.dumps(dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), kind=kind, id=gid, model=MODEL, tokens_in=ti, tokens_out=to,
                                    cost=cost, seconds=round(time.monotonic() - t, 2))) + '\n')
    return out


def parse(txt):
    m = re.search(r'\{.*\}|\[.*\]', txt, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None


class Thumbs:
    def __init__(self, bundle):
        from bundle import ThumbReader  # round 1 reader (pipeline/map2d)
        man = json.loads((bundle / 'manifest.json').read_text()); st = []
        for s in man['thumb_stores']['stores']:
            s = dict(s)
            for k in ('blob', 'offsets'):
                s['local_' + k] = '/data2/hunt-lab/' + s[k][len('/hunt-lab/data/'):]
            st.append(s)
        self.keys = [s['key'] for s in man['thumb_stores']['stores']]; self.rd = ThumbReader(st)

    def ok(self, ref):
        return self.keys[int(ref) >> 28] not in NC

    def sheet(self, refs, cols=4, px=128):
        ims = []
        for r in refs:
            with _lock:                                  # the reader's file-handle cache is not thread-safe
                b = self.rd.read(int(r))
            if b:
                im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; s = min(w, h)
                ims.append(im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)).resize((px, px)))
        rows = (len(ims) + cols - 1) // cols; S = Image.new('RGB', (cols * px, rows * px), (255, 255, 255))
        for i, im in enumerate(ims):
            S.paste(im, ((i % cols) * px, (i // cols) * px))
        b = io.BytesIO(); S.save(b, 'JPEG', quality=82); return b.getvalue()


def sample_refs(cells, sel, n, thumbs, seed):
    """n representative refs from the cells in `sel`, drawn in proportion to their picture counts, licence-safe only."""
    idx = np.flatnonzero(sel); idx = idx[[thumbs.ok(r) for r in cells['rep_ref'][idx]]]
    if len(idx) == 0:
        return []
    w = cells['count'][idx].astype(np.float64); rng = np.random.default_rng(seed)
    pick = rng.choice(idx, size=min(n, len(idx)), replace=False, p=w / w.sum()); return [int(x) for x in cells['rep_ref'][pick]]


FAMILY_PROMPT = """These 16 pictures are a sample from one region of a large picture map. The region holds {k} groups of pictures; their
current names and picture counts, largest first:
{members}

Name the whole region for a map seen from far away. Rules: two or three words; broad, plain and true of most of the region
(good examples: "Food", "Cars and racing", "Interiors", "Landscapes and coasts", "People at events"); no proper nouns, places,
brands or styles unless the whole region really is one; nothing that describes only one of its groups; no poetic words.
Reply with JSON only: {{"name": "...", "covers": "one short line: what most of the region is"}}"""

SIBLING_PROMPT = """Below are the {n} regions of one picture map, each with a draft name, what it covers, and its largest groups. Make the final
list of region names, read together like the countries on an atlas:
- every name distinct, and no two that a reader would confuse ("Home interiors" and "Rooms and interiors");
- all at the same level of generality (broad, plain, true of most of the region), two or three words, no proper nouns;
- keep a draft that already does this; change only what needs changing.
{rows}
Reply with JSON only: [{{"id": 0, "name": "..."}}, ...] covering every id."""

CLUSTER_PROMPT = """These pictures are a sample from one group on a picture map. Its current name, which may be wrong: "{old}".
Neighbouring groups on the map are called: {nbrs}.
Give the group a short name (two to four words) that is true of most of these pictures and tells it apart from its neighbours.
Plain words, no "photos of", no brands. Reply with JSON only: {{"name": "..."}}"""


def cmd_families():
    cells = np.fromfile(BASE / 'cells.bin', REC); cl = json.loads((BASE / 'clusters.json').read_text()); fam = json.loads((BASE / 'families.json').read_text())
    th = Thumbs(BASE); famof = np.array([c['family'] for c in cl]); dfile = RUN / 'family-drafts.json'
    drafts = json.loads(dfile.read_text()) if dfile.exists() else {}

    def one(f):
        if str(f['id']) in drafts:
            return
        mem = sorted(f['clusters'], key=lambda k: -cl[k]['n'])
        members = '\n'.join(f"- {cl[k]['name']} ({cl[k]['n']:,})" for k in mem[:40])
        refs = sample_refs(cells, famof[cells['cluster']] == f['id'], 16, th, f['id'])
        sheet = th.sheet(refs); out = None
        for _ in range(3):                               # a reply that is not JSON is asked again
            out = parse(call('family', f['id'], FAMILY_PROMPT.format(k=len(mem), members=members), sheet))
            if out and out.get('name'):
                break
        with _lock:
            drafts[str(f['id'])] = dict(name=out['name'].strip(), covers=out.get('covers', ''), old=f['name']); dfile.write_text(json.dumps(drafts, indent=1))
        print(f['id'], f['name'], '->', out['name'], flush=True)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, fam))
    rows = '\n'.join(f"- id {f['id']}: draft \"{drafts[str(f['id'])]['name']}\"; covers: {drafts[str(f['id'])]['covers']}; largest groups: "
                     + '; '.join(cl[k]['name'] for k in sorted(f['clusters'], key=lambda k: -cl[k]['n'])[:6]) for f in fam)
    final = None
    for _ in range(3):
        final = parse(call('family-siblings', -1, SIBLING_PROMPT.format(n=len(fam), rows=rows), mt=8000))
        if isinstance(final, list) and len(final) == len(fam):
            break
    names = {int(x['id']): x['name'].strip() for x in final}
    assert set(names) == {f['id'] for f in fam}, 'sibling pass missed ids'
    assert len({n.lower() for n in names.values()}) == len(names), 'sibling pass left duplicates'
    (RUN / 'family-names.json').write_text(json.dumps({str(f['id']): dict(old=f['name'], draft=drafts[str(f['id'])]['name'], name=names[f['id']],
                                                                          covers=drafts[str(f['id'])]['covers']) for f in fam}, indent=1))
    print('spent', round(spent(), 4))


def cmd_clusters():
    cells = np.fromfile(SURG / 'cells.bin', REC); cl = json.loads((SURG / 'clusters.json').read_text())
    fits = json.loads((SURG / 'baked' / 'fits.json').read_text())['clusters']; cen = np.array([f['centre'] for f in fits])
    th = Thumbs(SURG); nfile = RUN / 'cluster-names.json'; done = json.loads(nfile.read_text()) if nfile.exists() else {}
    def nc_only(c):
        return all(k in NC for k in c['collection_mix'])
    weak = [c for c in cl if (c['name_overlap'] < 0.5 or c['name'].startswith('British Library:') or c['name'].startswith('Prelinger:')) and not nc_only(c)]
    weak.sort(key=lambda c: -c['n']); print(len(weak), 'weak, licence-safe clusters; spent so far', round(spent(), 4), flush=True)
    from scipy.spatial import cKDTree
    tree = cKDTree(cen)

    def one(c):
        if str(c['id']) in done:
            return
        _, nb = tree.query(cen[c['id']], k=7); nbrs = ', '.join(f'"{cl[j]["name"]}"' for j in nb[1:7])
        refs = sample_refs(cells, cells['cluster'] == c['id'], 12, th, c['id'])
        if len(refs) < 4:
            return
        try:
            sheet = th.sheet(refs); out = None
            for _ in range(2):
                out = parse(call('cluster', c['id'], CLUSTER_PROMPT.format(old=re.sub(r'^[^:]+: ', '', c['name']), nbrs=nbrs), sheet))
                if out and out.get('name'):
                    break
        except RuntimeError:
            return
        if not out or not out.get('name'):
            return
        with _lock:
            done[str(c['id'])] = dict(old=c['name'], name=out['name'].strip()); nfile.write_text(json.dumps(done, indent=1))
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, weak))
    print('renamed', len(done), 'spent', round(spent(), 4))


PREFIX = {'bl': 'British Library', 'prelinger': 'Prelinger', 'quickdraw': 'Sketches', 'nct_crc': 'Histology', 'nih_cxr': 'Chest X-rays'}


def fix_mechanical(name):
    m = re.match(r'^(Places: )(.*)$', name)
    if m:                                               # Places365 folder letters: "t ticket booth, b bank vault"
        return m.group(1) + ', '.join(re.sub(r'^[a-z] ', '', p.strip()) for p in m.group(2).split(','))
    return name


def cmd_apply():
    fam_names = json.loads((RUN / 'family-names.json').read_text()); cn = json.loads((RUN / 'cluster-names.json').read_text()) if (RUN / 'cluster-names.json').exists() else {}
    import gzip
    rec = dict(families_renamed=len(fam_names), clusters_renamed=0, mechanical=0)
    for b in (BASE, SURG):
        cl = json.loads((b / 'clusters.json').read_text()); fam = json.loads((b / 'families.json').read_text())
        for c in cl:
            new = c['name']
            if str(c['id']) in cn:
                key = max(c['collection_mix'], key=c['collection_mix'].get)
                new = cn[str(c['id'])]['name'] if key == 'monet' else f"{PREFIX.get(key, key)}: {cn[str(c['id'])]['name']}"
                c.setdefault('name_old', c['name']); c['name_source'] = 'haiku-2026-11-29'; c['name_weak'] = False
            else:
                f2 = fix_mechanical(new)
                if f2 != new:
                    c.setdefault('name_old', c['name']); new = f2
                    if b == SURG:
                        rec['mechanical'] += 1
                c['name_weak'] = bool(c['name_overlap'] < 0.5) and not all(k in NC for k in c['collection_mix'])
            c['name'] = new
        for f in fam:
            if str(f['id']) in fam_names:
                f.setdefault('name_old', f['name']); f['name'] = fam_names[str(f['id'])]['name']
        for fn, obj in (('clusters.json', cl), ('families.json', fam)):
            (b / fn).write_text(json.dumps(obj, separators=(',', ':'))); (b / (fn + '.gz')).write_bytes(gzip.compress((b / fn).read_bytes(), 9))
        if b == SURG:
            rec['clusters_renamed'] = sum(1 for c in cl if c.get('name_source')); rec['still_weak'] = sum(1 for c in cl if c['name_weak'])
            import collections
            d = collections.Counter((c['family'], c['name']) for c in cl); rec['identical_names_in_a_family'] = dict(groups=sum(1 for v in d.values() if v > 1), clusters=sum(v for v in d.values() if v > 1))
    b0 = json.loads((BASE / 'clusters.json').read_text()); s0 = json.loads((SURG / 'clusters.json').read_text())
    rec['base_names_identical'] = all(b0[i]['name'] == s0[i]['name'] for i in range(len(b0)))
    fb = json.loads((BASE / 'families.json').read_text()); fs = json.loads((SURG / 'families.json').read_text())
    rec['base_family_names_identical'] = all(fb[i]['name'] == fs[i]['name'] for i in range(len(fb)))
    rec['spent_usd'] = round(spent(), 4); rec['calls'] = sum(1 for _ in LEDGER.read_text().splitlines()) if LEDGER.exists() else 0
    (RUN / 'apply.json').write_text(json.dumps(rec, indent=1)); print(json.dumps(rec))


DEDUPE_PROMPT = """These pictures are a sample from one group on a picture map. {k} groups next to each other in the same region all carry
the name "{name}". The other names nearby: {nbrs}.
Give this group its own short name (two to four words), true of most of these pictures, close in spirit to "{name}" but
telling it apart from the other groups with that name. Plain words. Reply with JSON only: {{"name": "..."}}"""


def cmd_dedupe():
    """Identical names inside one family get told apart (licence-safe clusters); groups made only of non-commercial
    collections keep their shared label by design."""
    import collections
    cells = np.fromfile(SURG / 'cells.bin', REC); cl = json.loads((SURG / 'clusters.json').read_text()); th = Thumbs(SURG)
    nfile = RUN / 'cluster-names.json'; done = json.loads(nfile.read_text()) if nfile.exists() else {}; dd = RUN / 'dedupe.json'
    marks = json.loads(dd.read_text()) if dd.exists() else {}
    groups = collections.defaultdict(list)
    for c in cl:
        groups[(c['family'], c['name'])].append(c)
    todo = [(g, c) for g in groups.values() if len(g) > 1 and not all(all(k in NC for k in c['collection_mix']) for c in g) for c in g]
    print(len(todo), 'clusters in', sum(1 for g in groups.values() if len(g) > 1), 'duplicate groups', flush=True)

    def one(gc):
        g, c = gc
        if str(c['id']) in marks:
            return
        if all(k in NC for k in c['collection_mix']):
            return
        refs = sample_refs(cells, cells['cluster'] == c['id'], 12, th, c['id'] + 7)
        if len(refs) < 4:
            return
        nm = re.sub(r'^[^:]+: ', '', c['name']); fam_names = sorted({x['name'] for x in cl if x['family'] == c['family'] and x['name'] != c['name']})[:20]
        try:
            out = None
            for _ in range(2):
                out = parse(call('dedupe', c['id'], DEDUPE_PROMPT.format(k=len(g), name=nm, nbrs=', '.join(f'"{n}"' for n in fam_names)), th.sheet(refs)))
                if out and out.get('name'):
                    break
        except RuntimeError:
            return
        if out and out.get('name'):
            with _lock:
                done[str(c['id'])] = dict(old=c['name'], name=out['name'].strip()); marks[str(c['id'])] = out['name'].strip()
                nfile.write_text(json.dumps(done, indent=1)); dd.write_text(json.dumps(marks, indent=1))
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, todo))
    print('deduped', len(marks), 'spent', round(spent(), 4))


if __name__ == '__main__':
    {'families': cmd_families, 'clusters': cmd_clusters, 'dedupe': cmd_dedupe, 'apply': cmd_apply}[sys.argv[1]]()
