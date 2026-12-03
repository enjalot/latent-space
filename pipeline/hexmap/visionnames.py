"""Names for a picture map's regions and families from what the pictures show: a vision model reads a contact sheet
of pictures spread across each region, with a summary of the region's own metadata as a hint, then one text pass per
family makes sibling names distinct and names the family from its regions.

It reads a built bundle only (cells, members, thumbnail stores, per-picture records), so it works on any picture map
whatever made its current names. Nothing in the bundle is changed: the result is a names file plus a review page
(old name, new name, the sheet the model saw) for a person to judge.

    python -m hexmap.visionnames --bundle <bundle dir> --families 20,21 --out <dir> --subject "organisms (TreeOfLife)" \
        --hint taxonomy --cap-usd 3            # --hint urls for web pictures; --families all for the whole map

Placeholders: a web crawl's dead links often answer with one stock picture ("no image"). Before sampling, thumbnails
are hashed over a sample of the store's shards; a picture seen `--dup-min` times or more is never put on a sheet, and
neither is a second copy of a picture already on the sheet.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import io
import json
import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import numpy as np

from . import hexlib as H
from . import naming as NM
from .hexlib import log
from .writer import MEM, Members

_IO = threading.Lock()          # file handles are shared by the worker threads: one read at a time
REC = np.dtype([('q', '<i2'), ('r', '<i2'), ('cluster', '<u2'), ('count', '<u2'), ('rest', 'V12')])
INFO = np.dtype([('file', '<u2'), ('res', '<u2'), ('len', '<u4'), ('off', '<u8')])

REGION_PROMPT = '''These {n} pictures are a sample spread across one region of a map of {subject}. The map puts pictures that look alike together, so a region is defined by what its pictures share (the subject, the setting, the kind of shot). That is often broader than any single {unit}.
{hint}
Its current automatic name, which is often too narrow or simply wrong: "{old}".

Name the region as a map would: 2 to 4 plain words, at most 28 characters, true of most of the sample and no broader than it needs to be. If one {unit} clearly makes up more than half, its common name is right. Otherwise name the group or the scene the pictures share (for example "Birds in flight", "Savanna mammals", "Pressed plant specimens", "Used cars for sale"). No "photos of", no web addresses, no brand unless nearly every picture is that brand.
Reply with JSON only: {{"name": "...", "covers": "one short line on what most pictures show", "confidence": "high" | "medium" | "low"}}'''

SIBLING_PROMPT = '''These are the {n} regions of one area of a map of {subject}, each with a draft name, what it covers and a hint from its metadata.
{rows}

Make the final names, read together like neighbouring districts on a map: every name distinct and none a reader would confuse; each as specific as its contents allow (when two regions hold the same kind of thing, say what differs: the setting, the kind of shot, the sub-group); 2 to 4 plain words, at most 28 characters. Keep a draft that already works.
Then name the whole area in 2 or 3 plain words (at most 26 characters) for a reader seeing the map from far away: what its regions have in common, broad and true of most of them.
Reply with JSON only: {{"area": "...", "regions": [{{"id": 0, "name": "..."}}, ...]}} with every id.'''

URL_STOP = set('''www http https com net org jpg jpeg png gif webp img image images photo photos pics pic picture pictures media static cdn
upload uploads content wp files file assets asset cache thumb thumbs thumbnail thumbnails large medium small full original resize resized
resizer crop cropped width height quality format auto fit max min size sizes src data public storage default main product products prod
item items detail details gallery galleries album albums article articles news blog post posts page pages view views index html php aspx
the and for with from that this una des les der die und del los las'''.split())


# ------------------------------------------------------------------ the bundle
class Bundle:
    def __init__(self, bdir: Path):
        self.dir = bdir; self.man = json.loads((bdir / 'manifest.json').read_text()); self.cells = np.fromfile(bdir / 'cells.bin', REC)
        self.clusters = json.loads((bdir / 'clusters.json').read_text()); self.families = json.loads((bdir / 'families.json').read_text())
        self.M = Members(bdir, self.man); self.xy = H.hex_center(self.cells['q'], self.cells['r'])
        self.stores = {s['id']: s for s in self.man['thumb_stores']['stores']}; self.fd: dict = {}
        self.info = self.man['baked'].get('info'); self.fields = None
        if self.info:
            self.itab = np.memmap(bdir / self.info['cells'], INFO, 'r')
            self.fields = next(iter(self.info['collections'].values())).get('fields', [])

    def _fd(self, p):
        fd = self.fd.get(p)
        if fd is None:
            if len(self.fd) > 300:
                for v in self.fd.values():
                    os.close(v)
                self.fd.clear()
            fd = self.fd[p] = os.open(p, os.O_RDONLY)
        return fd

    def _path(self, tmpl, shard):
        return str((self.dir / tmpl.format(shard=shard)).resolve()) if not tmpl.startswith('/') else tmpl.format(shard=shard)

    def thumb(self, ref):
        """Thumbnail bytes of a member ref, or b'' (a ref past the store's shards has no thumbnail: sparse stores)."""
        ref = int(ref)
        if ref & 0x80000000:
            return b''
        s = self.stores.get(ref >> 28); shard, row = (ref >> 14) & 0x3FFF, ref & 0x3FFF
        if s is None or (s.get('shards') is not None and shard >= s['shards']):
            return b''
        try:
            with _IO:
                o = np.frombuffer(os.pread(self._fd(self._path(s['offsets'], shard)), 16, row * 8), '<u8')
                return os.pread(self._fd(self._path(s['blob'], shard)), int(o[1] - o[0]), int(o[0])) if len(o) == 2 and o[1] > o[0] else b''
        except FileNotFoundError:
            return b''

    def records(self, cell):
        if not self.info:
            return []
        e = self.itab[cell]
        if not e['len']:
            return []
        url = self.info['files'][int(e['file'])]; p = str((self.dir / url).resolve()) if not url.startswith('/') else url
        with _IO:
            z = os.pread(self._fd(p), int(e['len']), int(e['off']))
        out = []
        for line in gzip.decompress(z).decode('utf-8', 'replace').split('\n'):
            try:
                out.append(json.loads(line))
            except ValueError:
                out.append({})
        return out


def dup_hashes(B: Bundle, every: int, dup_min: int, cache: Path):
    """Hashes of thumbnails seen `dup_min` times or more in a sample of the store's shards (every `every`-th)."""
    if cache.exists():
        return set(json.loads(cache.read_text())['hashes'])
    t0 = time.monotonic(); cnt: Counter = Counter(); n = 0
    for s in B.stores.values():
        for shard in range(0, int(s.get('shards') or 0), every):
            try:
                off = np.fromfile(B._path(s['offsets'], shard), '<u8'); blob = Path(B._path(s['blob'], shard)).read_bytes()
            except FileNotFoundError:
                continue
            for i in range(len(off) - 1):
                if off[i + 1] > off[i]:
                    cnt[hashlib.md5(blob[int(off[i]):int(off[i + 1])]).hexdigest()[:16]] += 1; n += 1
    bad = {h: c for h, c in cnt.items() if c >= dup_min}
    cache.write_text(json.dumps(dict(sampled=n, every=every, dup_min=dup_min, thumbs_in_repeats=int(sum(bad.values())), hashes=sorted(bad, key=bad.get, reverse=True),
                                     top=sorted(bad.items(), key=lambda x: -x[1])[:20])))
    log(f'placeholders: {n:,} thumbnails hashed, {len(bad):,} pictures repeat {dup_min}+ times ({sum(bad.values()):,} thumbnails, {100 * sum(bad.values()) / max(n, 1):.2f}%), {time.monotonic() - t0:.0f}s')
    return set(bad)


# ------------------------------------------------------------------ sampling a region
def spread(xy, k, seed=0):
    """k indices spread over the points: the one nearest the centre, then farthest-point picks."""
    n = len(xy)
    if n <= k:
        return list(range(n))
    c = xy.mean(0); first = int(np.argmin(((xy - c) ** 2).sum(1))); pick = [first]; d = ((xy - xy[first]) ** 2).sum(1)
    for _ in range(k - 1):
        j = int(np.argmax(d)); pick.append(j); d = np.minimum(d, ((xy - xy[j]) ** 2).sum(1))
    return pick


def sample_region(B: Bundle, c, bad: set, n_img=16, n_cells=40):
    """Up to n_img pictures from cells spread over the region (one a cell, no placeholder, no repeat) and the records of
    the sampled cells' members (the hint is made from them)."""
    cells = np.arange(c['cell_start'], c['cell_start'] + c['n_cells']); order = spread(B.xy[cells], min(n_cells, len(cells)))
    imgs = []; seen = set(); recs = []; skipped = Counter()
    for j in order:
        cell = int(cells[j])
        with _IO:
            mem = B.M.cell(cell)
        r = B.records(cell)
        recs.extend(r[:60])
        if len(imgs) >= n_img:
            continue
        for ref in mem['ref'][:24]:
            b = B.thumb(ref)
            if not b:
                continue
            h = hashlib.md5(b).hexdigest()[:16]
            if h in bad:
                skipped['placeholder'] += 1; continue
            if h in seen:
                skipped['repeat'] += 1; continue
            seen.add(h); imgs.append(b); break
    return imgs, recs, dict(skipped)


def sheet(imgs, cols=4, px=160):
    from PIL import Image
    ims = []
    for b in imgs:
        try:
            im = Image.open(io.BytesIO(b)).convert('RGB')
        except Exception:
            continue
        w, h = im.size; s = min(w, h)
        ims.append(im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)).resize((px, px)))
    if not ims:
        return None, 0
    rows = (len(ims) + cols - 1) // cols; S = Image.new('RGB', (cols * px, rows * px), (255, 255, 255))
    for i, im in enumerate(ims):
        S.paste(im, ((i % cols) * px, (i // cols) * px))
    out = io.BytesIO(); S.save(out, 'JPEG', quality=80); return out.getvalue(), len(ims)


# ------------------------------------------------------------------ hints from the records
def top(counter, n, total=None, pct=True):
    total = total or sum(counter.values()) or 1
    return ', '.join(f'{k} {100 * v / total:.0f}%' if pct else str(k) for k, v in counter.most_common(n) if k)


def hint_taxonomy(recs, keys):
    """Shares by rank among the sampled records. keys: record fields for (class, order, family, common name)."""
    n = len(recs) or 1; out = []
    for label, k in zip(('Classes', 'Orders', 'Families'), keys[:3]):
        c = Counter(r.get(k) for r in recs if r.get(k)); out.append(f'{label}: {top(c, 4, n)}')
    c = Counter(r.get(keys[3]) for r in recs if r.get(keys[3])); lead = c.most_common(1)[0][1] / n if c else 0
    out.append(f'Most common organisms: {top(c, 6, n)} ({len(c)} different in the sample; the commonest is {100 * lead:.0f}% of it)')
    return 'What the labels of its pictures say (shares in a sample):\n' + '\n'.join(out), dict(lead=round(lead, 3), kinds=len(c))


def hint_urls(recs, key='u'):
    hosts: Counter = Counter(); words: Counter = Counter(); n = 0
    for r in recs:
        u = r.get(key)
        if not u:
            continue
        n += 1; p = urlparse(str(u)); hosts[p.netloc.lower().removeprefix('www.')] += 1
        for w in set(re.findall(r'[a-z]{3,}', p.path.lower())):
            if w not in URL_STOP and len(w) <= 14:
                words[w] += 1
    words = Counter({w: c for w, c in words.items() if c >= max(3, 0.01 * n)})
    lead = hosts.most_common(1)[0][1] / max(n, 1) if hosts else 0
    return ('Hints from the web addresses of its pictures (weak: file names are noisy): frequent words: ' + (top(words, 14, n, pct=False) or 'none') +
            f'. Sites: {top(hosts, 4, n)}.'), dict(lead_host=round(lead, 3), hosts=len(hosts))


# ------------------------------------------------------------------ the run
def run(a):
    bdir = Path(a.bundle); out = Path(a.out); (out / 'sheets').mkdir(parents=True, exist_ok=True); B = Bundle(bdir)
    api = dict(model=a.model, key_env='OPENROUTER_KEY', cap_usd=a.cap_usd, ledger=str(out / 'ledger.jsonl'), extra_body={'reasoning': {'enabled': False}})
    bad = dup_hashes(B, a.dup_every, a.dup_min, out / 'placeholders.json') if a.dup_every > 0 else set()
    fams = [f['id'] for f in B.families] if a.families == 'all' else [int(x) for x in a.families.split(',')]
    tax_keys = a.tax_keys.split(','); unit = 'species' if a.hint == 'taxonomy' else 'product or site'
    todo = [c for c in B.clusters if c['family'] in fams]; res = {}; t0 = time.monotonic()
    done_p = out / 'regions.json'
    if done_p.exists():
        res = {int(k): v for k, v in json.loads(done_p.read_text()).items()}

    def one(c):
        k = c['id']
        if k in res and res[k].get('draft'):
            return
        imgs, recs, skipped = sample_region(B, c, bad, a.images, a.cells); jpg, n = sheet(imgs)
        hint, hstat = (hint_taxonomy(recs, tax_keys) if a.hint == 'taxonomy' else hint_urls(recs)) if recs else ('', {})
        r = dict(id=k, family=c['family'], old=c['name'], n=c['n'], n_cells=c['n_cells'], images=n, skipped=skipped, hint=hint, hstat=hstat)
        if jpg is None:
            r.update(draft=None, covers='no pictures to show', confidence='none'); res[k] = r; return
        (out / 'sheets' / f'{k}.jpg').write_bytes(jpg)
        for _ in range(3):
            try:
                j = NM.parse(NM.api_call(api, 'region', k, REGION_PROMPT.format(n=n, subject=a.subject, unit=unit, hint=hint, old=c['name']), jpg, max_tokens=200))
            except RuntimeError as e:
                if 'spending cap' in str(e):
                    return
                log(f'region {k}: {str(e)[:140]}'); time.sleep(2); continue
            except OSError as e:
                log(f'region {k}: {str(e)[:140]}'); time.sleep(2); continue
            if isinstance(j, dict) and j.get('name'):
                r.update(draft=' '.join(str(j['name']).split()), covers=str(j.get('covers', ''))[:200], confidence=str(j.get('confidence', ''))); break
        res[k] = r

    with ThreadPoolExecutor(a.parallel) as ex:
        for i, _ in enumerate(ex.map(one, todo)):
            if i % 50 == 49:
                done_p.write_text(json.dumps(res, ensure_ascii=False)); log(f'{i + 1}/{len(todo)} regions, {NM.spent(Path(api["ledger"])):.3f} USD, {time.monotonic() - t0:.0f}s')
    done_p.write_text(json.dumps(res, ensure_ascii=False))

    # one text pass per family: distinct region names, and the family's own name from them
    fam_res = {}
    for f in fams:
        mem = sorted((r for r in res.values() if r['family'] == f and r.get('draft')), key=lambda r: -r['n'])
        if not mem:
            continue
        rows = '\n'.join(f"- id {r['id']}: draft \"{r['draft']}\" ({r['n']:,} pictures); covers: {r['covers']}; hint: {r['hint'].splitlines()[-1][:160] if r['hint'] else ''}" for r in mem)
        fin = None
        for _ in range(3):
            try:
                fin = NM.parse(NM.api_call(api, 'family', f, SIBLING_PROMPT.format(n=len(mem), subject=a.subject, rows=rows), max_tokens=60 * len(mem) + 300))
            except (RuntimeError, OSError) as e:
                log(f'family {f}: {str(e)[:140]}'); time.sleep(2); continue
            if isinstance(fin, dict) and isinstance(fin.get('regions'), list) and {int(x['id']) for x in fin['regions'] if 'id' in x} >= {r['id'] for r in mem}:
                break
            fin = None
        old = next(x['name'] for x in B.families if x['id'] == f)
        for r in mem:
            r['name'] = r['draft']
        if fin:
            for x in fin['regions']:
                if int(x['id']) in res and x.get('name'):
                    res[int(x['id'])]['name'] = ' '.join(str(x['name']).split())
        fam_res[f] = dict(id=f, old=old, name=(fin or {}).get('area') or old, regions=len(mem))
    spent = NM.spent(Path(api['ledger'])); calls = sum(1 for _ in open(api['ledger'])) if Path(api['ledger']).exists() else 0
    names = dict(bundle=bdir.name, model=a.model, made=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), usd=round(spent, 4), calls=calls,
                 families=list(fam_res.values()), clusters=[dict(id=r['id'], name=r.get('name') or r['old'], old=r['old'], covers=r.get('covers'), confidence=r.get('confidence'),
                                                              images=r['images'], skipped=r['skipped'], hstat=r['hstat']) for r in sorted(res.values(), key=lambda r: r['id']) if r['family'] in fams])
    (out / 'names.json').write_text(json.dumps(names, ensure_ascii=False, indent=1)); done_p.write_text(json.dumps(res, ensure_ascii=False))
    review(out, B, res, fam_res, names)
    log(f"{len(names['clusters'])} regions in {len(fam_res)} families: {spent:.3f} USD in {calls} calls ({spent / max(len(names['clusters']), 1):.4f} USD a region), {time.monotonic() - t0:.0f}s")


def review(out: Path, B: Bundle, res, fam_res, names):
    """index.html: per family, every region's sheet with its old and new name."""
    e = html.escape; parts = [f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{e(B.man.get('title', B.dir.name))}: names from pictures</title>"
                              "<style>body{font:14px/1.4 system-ui,sans-serif;background:#14181c;color:#e6e1d6;margin:16px}h1{font-size:18px}h2{font-size:16px;margin:28px 0 8px;border-top:1px solid #333;padding-top:14px}"
                              ".g{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}.c{background:#1c2227;border-radius:8px;padding:10px}.c img{width:100%;border-radius:4px;display:block}"
                              ".o{color:#9aa3ad;text-decoration:line-through}.n{font-weight:700;font-size:16px;color:#f0c25a}.m{color:#9aa3ad;font-size:12px}.low{color:#f08a5a}</style>"
                              f"<h1>{e(B.man.get('title', B.dir.name))}: region names from pictures (pilot)</h1><p class=m>{names['calls']} calls, {names['usd']:.3f} USD, model {e(names['model'])}. "
                              "Struck through: the current name. Each sheet is what the model saw.</p>"]
    for f, fr in fam_res.items():
        parts.append(f"<h2><span class=o>{e(fr['old'])}</span> → <span class=n>{e(fr['name'])}</span> <span class=m>{fr['regions']} regions</span></h2><div class=g>")
        for r in sorted((r for r in res.values() if r['family'] == f), key=lambda r: -r['n']):
            img = f"<img loading=lazy src='sheets/{r['id']}.jpg'>" if r.get('images') else '<div class=m>no pictures</div>'
            sk = ', '.join(f'{v} {k}' for k, v in (r.get('skipped') or {}).items())
            parts.append(f"<div class=c>{img}<div class=o>{e(r['old'])}</div><div class=n>{e(r.get('name') or '—')}</div><div class=m>{e(r.get('covers') or '')}</div>"
                         f"<div class='m {'low' if r.get('confidence') == 'low' else ''}'>{r['n']:,} pictures · {r['images']} shown · confidence {e(str(r.get('confidence')))}{' · skipped ' + e(sk) if sk else ''}</div></div>")
        parts.append('</div>')
    (out / 'index.html').write_text('\n'.join(parts))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--bundle', required=True); ap.add_argument('--out', required=True); ap.add_argument('--families', default='all')
    ap.add_argument('--subject', default='pictures'); ap.add_argument('--hint', choices=['taxonomy', 'urls'], default='urls')
    ap.add_argument('--tax-keys', default='c,o,f,t', help='record fields for class, order, family, common name')
    ap.add_argument('--model', default='anthropic/claude-haiku-5.5'); ap.add_argument('--cap-usd', type=float, default=2.0)
    ap.add_argument('--images', type=int, default=16); ap.add_argument('--cells', type=int, default=40); ap.add_argument('--parallel', type=int, default=6)
    ap.add_argument('--dup-every', type=int, default=8, help='hash every n-th store shard to find placeholder pictures (0 = off)'); ap.add_argument('--dup-min', type=int, default=5)
    run(ap.parse_args())
