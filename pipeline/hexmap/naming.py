"""Cluster and family names. `[naming] order` lists the sources tried, first that answers wins, per cluster:

  file         names saved by `python -m hexmap export-names` (`names_file`, `names_file_update`), by cluster id: for
               rebuilding the same map without its earlier bundles.
  carry        names of an earlier bundle (`carry_from`; `carry_from_update` for the update target) by membership: the earlier cluster holding most of this
               cluster's pictures, when it holds at least `carry_min_share` (0.5) of them. Free; no model.
  labels       for new clusters of a collection whose records have a `label` field: "<short name>: <two most common labels>".
  api          a vision model on a contact sheet of the cluster (OpenRouter chat API; key from the environment variable
               `key_env`). Only pictures of collections with `send_to_api = true` are sent. Spending stops at `cap_usd`;
               every call is written to `ledger` with its reported cost. Off unless `api.enabled = true`.
  ollama       a local text model (`ollama.url`, `ollama.model`) from the labels of the cluster's records.
  placeholder  "Region N".
Families: carry by member clusters, then `api` (family prompt) when enabled, then the plain word counts of their
clusters' names. Families of collections placed as islands are named after the collection.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

import numpy as np

from .hexlib import log
from .writer import MEM, REC, family_word_names

_lock = threading.Lock()


# ------------------------------------------------------------------ carry over by membership
def identity(old_store_kind, refs):
    return (refs & ((1 << 28) - 1)).astype(np.int64) if old_store_kind == 'sharded' else (refs & 0x0FFFFFFF).astype(np.int64)


def old_membership(bdir: Path):
    """{collection key: (sorted identities, cluster of each)} and the earlier bundle's clusters/families."""
    man = json.loads((bdir / 'manifest.json').read_text()); cells = np.fromfile(bdir / 'cells.bin', REC)
    from .writer import Members
    M = Members(bdir, man); mem = M.all(); idx = M.idx // MEM.itemsize
    cl_of_member = np.repeat(cells['cluster'].astype(np.int64), np.diff(idx))
    stores = {s['id']: s for s in man['thumb_stores']['stores']}; store = (mem['ref'] >> 28).astype(np.int64); out = {}
    for sid, s in stores.items():
        m = store == sid
        if not m.any():
            continue
        ident = identity(s['kind'], mem['ref'][m].astype(np.int64)); o = np.argsort(ident, kind='stable')
        out[s['key']] = (ident[o], cl_of_member[m][o])
    cl = json.loads((bdir / 'clusters.json').read_text()); fam = json.loads((bdir / 'families.json').read_text())
    return out, cl, fam


def carry(ctx, bdir, min_share=0.5):
    """Per new cluster: (name, share, old id) or None; per new family the same by member clusters."""
    old, ocl, ofam = old_membership(bdir); K = ctx['K']; Ko = len(ocl)
    M = np.zeros((K, Ko + 1), np.int64)                      # last column: pictures with no earlier cluster
    for ci, c in enumerate(ctx['collections']):
        rows = np.flatnonzero(ctx['coll'] == ci)
        if not len(rows):
            continue
        cl_new = ctx['cl_of_row'][rows]
        if c['key'] not in old:
            np.add.at(M[:, Ko], cl_new, 1); continue
        ids, ocls = old[c['key']]; ident = ctx['ident'][rows]; p = np.minimum(np.searchsorted(ids, ident), len(ids) - 1); hit = ids[p] == ident
        np.add.at(M, (cl_new[hit], ocls[p[hit]]), 1); np.add.at(M[:, Ko], cl_new[~hit], 1)
    best = M[:, :Ko].argmax(1); share = M[np.arange(K), best] / np.maximum(M.sum(1), 1); out = []
    for k in range(K):
        out.append((ocl[best[k]]['name'], float(share[k]), int(best[k]), ocl[best[k]]) if share[k] >= min_share else None)
    ofam_of = np.array([c['family'] for c in ocl]); fam_names = {f['id']: f['name'] for f in ofam}; fout = {}
    for f in np.unique(ctx['fam']):
        mem = np.flatnonzero(ctx['fam'] == f); w = M[mem, :Ko].sum(0); fw = np.bincount(ofam_of, weights=w, minlength=max(fam_names) + 1)
        if fw.sum() > 0 and fw.max() / max(M[mem].sum(), 1) >= min_share:
            fout[int(f)] = (fam_names[int(fw.argmax())], float(fw.max() / M[mem].sum()), int(fw.argmax()))
    return out, fout


# ------------------------------------------------------------------ model calls
def _key(env):
    v = os.environ.get(env)
    if not v:
        raise RuntimeError(f'naming api: environment variable {env} is not set')
    return v


_spent: dict = {}          # ledger path -> running total (read once per process, then added to: a long run makes many calls)


def spent(ledger: Path):
    k = str(ledger)
    if k not in _spent:
        _spent[k] = sum(json.loads(l).get('cost') or 0.0 for l in ledger.read_text().splitlines() if l.strip()) if ledger.exists() else 0.0
    return _spent[k]


def api_call(a: dict, kind, gid, text, jpeg=None, max_tokens=600):
    ledger = Path(a['ledger'])
    with _lock:
        if spent(ledger) >= float(a['cap_usd']) * 0.95:
            raise RuntimeError(f"naming api: spending cap {a['cap_usd']} USD reached (ledger {ledger})")
    content = [{'type': 'text', 'text': text}]
    for j in ([jpeg] if isinstance(jpeg, (bytes, bytearray)) else (jpeg or [])):          # one picture, or a list of them
        if j:
            content.append({'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + base64.standard_b64encode(j).decode()}})
    body = json.dumps(dict(model=a['model'], max_tokens=max_tokens, messages=[{'role': 'user', 'content': content}], usage={'include': True}, **(a.get('extra_body') or {}))).encode()
    req = urllib.request.Request(a.get('url', 'https://openrouter.ai/api/v1/chat/completions'), body,
                                 {'Content-Type': 'application/json', 'Authorization': f"Bearer {_key(a.get('key_env', 'OPENROUTER_KEY'))}"})
    t = time.monotonic()
    r = None
    for attempt in range(4):
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=180).read())
            break
        except urllib.error.HTTPError as e:                         # the body says why (never contains the key)
            if e.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(2.0 * (2 ** attempt))
                continue
            raise RuntimeError(f'naming api: HTTP {e.code}: {e.read()[:300]!r}') from None
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt < 3:
                time.sleep(2.0 * (2 ** attempt))
                continue
            raise
    u = r.get('usage') or {}
    cost = u.get('cost'); cost = cost if cost is not None else u.get('prompt_tokens', 0) * 1e-6 + u.get('completion_tokens', 0) * 5e-6
    with _lock:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with open(ledger, 'a') as f:
            spent(ledger); _spent[str(ledger)] += cost or 0.0
            f.write(json.dumps(dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), kind=kind, id=gid, model=a['model'], tokens_in=u.get('prompt_tokens'),
                                    tokens_out=u.get('completion_tokens'), cost=cost, seconds=round(time.monotonic() - t, 2))) + '\n')
    return r['choices'][0]['message']['content'] or ''


def ollama_call(o: dict, prompt):
    body = json.dumps(dict(model=o.get('model', 'qwen2.5:7b-instruct-q4_K_M'), prompt=prompt, stream=False,
                           options=dict(temperature=0.2, num_predict=24, seed=0, num_gpu=int(o.get('num_gpu', 0))))).encode()
    r = urllib.request.urlopen(urllib.request.Request(o.get('url', 'http://localhost:11434').rstrip('/') + '/api/generate', body,
                                                      {'Content-Type': 'application/json'}), timeout=900)
    return json.loads(r.read())['response'].strip()


def parse(txt):
    m = re.search(r'\{.*\}|\[.*\]', txt, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None


def clean(s):
    s = s.splitlines()[0].strip().strip('"\'.*:').strip() if s else ''
    s = re.sub(r'^(name|region)\s*[:\-]\s*', '', s, flags=re.I); ws = s.split()[:5]
    return ' '.join(w[:1].upper() + w[1:] for w in ws)


def sheet(reader, refs, cols=4, px=128):
    from PIL import Image
    ims = []
    for r in refs:
        with _lock:
            b = reader.read(int(r))
        if b:
            im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; s = min(w, h)
            ims.append(im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)).resize((px, px)))
    if not ims:
        return None
    rows = (len(ims) + cols - 1) // cols; S = Image.new('RGB', (cols * px, rows * px), (255, 255, 255))
    for i, im in enumerate(ims):
        S.paste(im, ((i % cols) * px, (i // cols) * px))
    b = io.BytesIO(); S.save(b, 'JPEG', quality=82); return b.getvalue()


CLUSTER_PROMPT = """These pictures are a sample from one group on a picture map{hint}.
Neighbouring groups on the map are called: {nbrs}.
Give the group a short name (two to four words) that is true of most of these pictures and tells it apart from its neighbours.
Plain words, no "photos of", no brands.{avoid} Reply with JSON only: {{"name": "..."}}"""
FAMILY_PROMPT = """These 16 pictures are a sample from one region of a large picture map. The region holds {k} groups; their names, largest first:
{members}
Name the whole region for a map seen from far away: two or three plain words, true of most of the region, no proper nouns.{avoid}
Reply with JSON only: {{"name": "...", "covers": "one short line: what most of the region is"}}"""
SIBLING_PROMPT = """Below are the {n} regions of one picture map, each with a draft name, what it covers, and its largest groups. Make the final
list of region names, read together like the countries on an atlas:
- every name distinct, and no two that a reader would confuse;
- all at the same level of generality (broad, plain, true of most of the region), two or three words, no proper nouns;
- keep a draft that already does this; change only what needs changing.{avoid}
{rows}
Reply with JSON only: [{{"id": 0, "name": "..."}}, ...] covering every id."""


def dedupe_labels(ctx, out, how, rows_of):
    """Label-made names that repeat within a collection get the most common value of the collection's next label
    fields (`meta.label_more`, in order) appended, then a range (numbers) or an ordinal, until every one is distinct."""
    o, st = rows_of; groups: dict = {}
    for k in range(ctx['K']):
        if how[k] == 'labels':
            groups.setdefault((int(ctx['cluster_collection'][k]), out[k]), []).append(k)
    for (ci, name), ks in groups.items():
        if len(ks) < 2:
            continue
        c = ctx['collections'][ci]; more = list((c.get('meta') or {}).get('label_more', [])); lab = ctx['labels'][ci]; names = {k: name for k in ks}
        for field in more:
            dup = [k for k in ks if sum(names[j] == names[k] for j in ks) > 1]
            if not dup:
                break
            for k in dup:
                rows = o[st[k]:st[k + 1]]; rows = rows[ctx['coll'][rows] == ci][:4000]; vals = [x for x in lab(ctx['local'][rows], field) if x]
                if not vals:
                    continue
                nums = []
                for v in vals:
                    try:
                        nums.append(float(v))
                    except ValueError:
                        nums = None; break
                if nums:
                    lo, hi = min(nums), max(nums); add = f'{field} {lo:g}' if lo == hi else f'{field} {lo:g}-{hi:g}'
                else:
                    add = Counter(vals).most_common(1)[0][0].replace('_', ' ')
                names[k] = f'{names[k]}; {add}'
        rep = {n for n in names.values() if sum(v == n for v in names.values()) > 1}; seen: dict = {}
        for k in sorted(ks, key=lambda j: -int(ctx['n_per_cluster'][j])):     # what still repeats is numbered, largest first
            if names[k] in rep:
                seen[names[k]] = seen.get(names[k], 0) + 1; names[k] = f'{names[k]} {seen[names[k]]}'
        for k in ks:
            out[k] = names[k]


def api_families(nm, ctx, names, reader, work, skip=()):
    """Family names from a vision model: a draft per family (16 pictures drawn by count from its clusters, allowed
    collections only, plus its member names), then one text-only sibling pass over all drafts together."""
    from concurrent.futures import ThreadPoolExecutor
    a = dict(nm['api']); a.setdefault('ledger', str(work / 'naming-ledger.jsonl')); a.setdefault('cap_usd', 0.0)
    ok_coll = np.array([bool(c.get('send_to_api', False)) for c in ctx['collections']]); fam = ctx['fam']; n = ctx['n_per_cluster']
    ids = [f for f in range(int(fam.max()) + 1) if f not in skip]; drafts = {}

    avoid_txt = f"\n{a['avoid'].strip()}" if a.get('avoid') else ''

    def one(f):
        mem = sorted(np.flatnonzero(fam == f).tolist(), key=lambda k: -n[k])
        refs = [r for k in mem for r in ctx['rep_refs'][k][:4] if ok_coll[int(r) >> 28]]
        rng = np.random.default_rng(f); refs = list(rng.choice(refs, min(16, len(refs)), replace=False)) if refs else []
        members = '\n'.join(f'- {names[k]} ({int(n[k]):,})' for k in mem[:40])
        for _ in range(3):
            r = parse(api_call(a, 'family', f, FAMILY_PROMPT.format(k=len(mem), members=members, avoid=avoid_txt), sheet(reader, refs) if refs else None))
            if r and r.get('name'):
                with _lock:
                    drafts[f] = dict(name=r['name'].strip()[:1].upper() + r['name'].strip()[1:], covers=r.get('covers', ''), groups='; '.join(names[k] for k in mem[:6]))
                return
    with ThreadPoolExecutor(int(a.get('parallel', 6))) as ex:
        list(ex.map(one, ids))
    rows = '\n'.join(f"- id {f}: draft \"{d['name']}\"; covers: {d['covers']}; largest groups: {d['groups']}" for f, d in sorted(drafts.items()))
    final = None
    for _ in range(3):
        final = parse(api_call(a, 'family-siblings', -1, SIBLING_PROMPT.format(n=len(drafts), rows=rows, avoid=avoid_txt), max_tokens=4000))
        if isinstance(final, list) and {int(x['id']) for x in final} >= set(drafts):
            break
    out = {f: d['name'] for f, d in drafts.items()}
    if isinstance(final, list):
        out.update({int(x['id']): x['name'].strip()[:1].upper() + x['name'].strip()[1:] for x in final if int(x['id']) in drafts and x.get('name')})
    (work / 'family-drafts.json').write_text(json.dumps(dict(drafts={str(k): v for k, v in drafts.items()}, final={str(k): v for k, v in out.items()}), indent=1))
    log(f"family names by api: {len(out)}; spent {spent(Path(a['ledger'])):.4f} USD")
    return out


# ------------------------------------------------------------------ the step
def name_all(cfg, ctx, reader, work: Path):
    """ctx: K, fam (per cluster), cl_of_row, coll, ident, ref, has, collections (dicts with key/name/short/send_to_api/
    placement), cluster_state, cluster_collection (dominant collection index), neighbours (per cluster, ids),
    labels (callable(rows) -> list[str] or None per collection), n_per_cluster, island_family (family -> collection)."""
    nm = cfg.sec('naming'); order = nm.get('order') or [nm['mode']]; K = ctx['K']; out = [None] * K; how = [None] * K; extra = [dict() for _ in range(K)]
    fam_out = {}; fam_how = {}
    for k, (name, ex) in (ctx.get('prefill') or {}).items():      # fixed names (an update keeps its base's)
        out[k], how[k] = name, 'base'; extra[k].update(ex)
    for f, name in (ctx.get('prefill_families') or {}).items():
        fam_out[f], fam_how[f] = name, 'base'
    nf_path = nm.get('names_file_update') if ctx.get('target') == 'update' else nm.get('names_file')
    if 'file' in order and nf_path:                          # names saved from an earlier build of this map, by id
        F = json.loads(Path(nf_path).read_text())
        for c in F['clusters']:
            k = int(c['id'])
            if k < K and out[k] is None:
                out[k] = c['name']; how[k] = 'file'; extra[k].update({x: c[x] for x in ('name_overlap', 'name_weak', 'name_how') if x in c})
        for f in F.get('families', []):
            fam_out.setdefault(int(f['id']), f['name']); fam_how.setdefault(int(f['id']), 'file')
        log(f'names from {nf_path}: {sum(h == "file" for h in how)}/{K} clusters')
    src = nm.get('carry_from_update') if ctx.get('target') == 'update' else nm.get('carry_from')
    if 'carry' in order and src:
        cc, fc = carry(ctx, Path(src), float(nm.get('carry_min_share', 0.5)))
        for k, v in enumerate(cc):
            if v is not None and out[k] is None:
                out[k], how[k] = v[0], 'carry'; extra[k].update(name_overlap=round(v[1], 4), name_from=f'carry:{v[2]}')
                if 'name_weak' in v[3] or v[3].get('name_overlap', 1.0) < 0.5:         # an earlier weak name stays marked weak
                    extra[k]['name_weak'] = int(v[3].get('name_weak', 1))
        for f, v in fc.items():
            if f not in fam_out:
                fam_out[f], fam_how[f] = v[0], 'carry'
        log(f'names carried: {sum(h == "carry" for h in how)}/{K} clusters, {len(fam_out)} families')
    rows_of = None
    for src in order:
        todo = [k for k in range(K) if out[k] is None]
        if not todo:
            break
        if src == 'labels':
            o = np.argsort(ctx['cl_of_row'], kind='stable'); st = np.searchsorted(ctx['cl_of_row'][o], np.arange(K + 1)); rows_of = (o, st)
            for k in todo:
                ci = int(ctx['cluster_collection'][k]); lab = ctx['labels'][ci]; c = ctx['collections'][ci]
                if lab is None or c.get('role') == 'base':
                    continue
                rows = o[st[k]:st[k + 1]]; rows = rows[ctx['coll'][rows] == ci]
                if len(rows) > 4000:
                    rows = np.random.default_rng(k).choice(rows, 4000, replace=False)
                top = [w for w, _ in Counter(x for x in lab(ctx['local'][rows]) if x).most_common(2)]
                if top:
                    out[k] = f"{c.get('short', c['name'])}: " + ', '.join(t.replace('_', ' ') for t in top); how[k] = 'labels'; extra[k]['name_overlap'] = 1.0
            dedupe_labels(ctx, out, how, rows_of)
        elif src == 'api' and nm.get('api', {}).get('enabled'):
            if not os.environ.get(nm['api'].get('key_env', 'OPENROUTER_KEY')):
                log(f"naming api: {nm['api'].get('key_env', 'OPENROUTER_KEY')} not set; {len(todo)} clusters left to the next source"); continue
            a = dict(nm['api']); a.setdefault('ledger', str(work / 'naming-ledger.jsonl')); a.setdefault('cap_usd', 0.0)
            ok_coll = np.array([bool(c.get('send_to_api', False)) for c in ctx['collections']])
            from concurrent.futures import ThreadPoolExecutor
            avoid_txt = f" {a['avoid'].strip()}" if a.get('avoid') else ''
            def one(k):
                cells = ctx['cells_of_cluster'][k]; sel = [r for r in ctx['rep_refs'][k] if ok_coll[int(r) >> 28]]
                if len(sel) < 4:
                    return
                hint = f' (its current name, which may be wrong: "{out[k]}")' if out[k] else ''
                nbrs = ', '.join(x for x in (out[j] or '' for j in ctx['neighbours'][k][:6]) if x) or 'unknown'
                for _ in range(3):
                    r = parse(api_call(a, 'cluster', k, CLUSTER_PROMPT.format(hint=hint, nbrs=nbrs, avoid=avoid_txt), sheet(reader, sel[:12])))
                    if r and r.get('name'):
                        with _lock:
                            out[k] = r['name'].strip()[:1].upper() + r['name'].strip()[1:]; how[k] = 'api'; extra[k].update(name_overlap=1.0, name_from=a['model'])
                        return
            with ThreadPoolExecutor(int(a.get('parallel', 6))) as ex:
                list(ex.map(one, todo))
            log(f"names by api: {sum(h == 'api' for h in how)}; spent {spent(Path(a['ledger'])):.4f} USD (cap {a['cap_usd']})")
        elif src == 'ollama':
            for k in todo:
                ci = int(ctx['cluster_collection'][k]); lab = ctx['labels'][ci]
                if lab is None:
                    continue
                o, st = rows_of or (None, None)
                if o is None:
                    o = np.argsort(ctx['cl_of_row'], kind='stable'); st = np.searchsorted(ctx['cl_of_row'][o], np.arange(K + 1)); rows_of = (o, st)
                rows = o[st[k]:st[k + 1]]; rows = rows[ctx['coll'][rows] == ci][:2000]
                top = [w for w, _ in Counter(x for x in lab(ctx['local'][rows]) if x).most_common(12)]
                if top:
                    out[k] = clean(ollama_call(nm.get('ollama', {}), 'These are labels of items in one region of a picture map: ' + '; '.join(top) +
                                               '.\nName the region in two to four plain words. Answer with the name only.')); how[k] = 'ollama'
        elif src == 'placeholder':
            for k in todo:
                out[k] = f'Region {k + 1}'; how[k] = 'placeholder'; extra[k]['name_weak'] = 1
    for k in range(K):
        if out[k] is None:
            out[k] = f'Region {k + 1}'; how[k] = 'placeholder'; extra[k]['name_weak'] = 1
    # families
    nf = int(ctx['fam'].max()) + 1; words = family_word_names(ctx['fam'], out, ctx['n_per_cluster'], nf); fnames = []
    a_ = nm.get('api', {})
    if a_.get('enabled') and a_.get('families') and os.environ.get(a_.get('key_env', 'OPENROUTER_KEY')):
        fam_out.update(api_families(nm, ctx, out, reader, work, skip=set(fam_out) | set(ctx.get('island_family', {}))))
        fam_how.update({f: 'api' for f in fam_out if f not in fam_how})
    for f in range(nf):
        if f in ctx.get('island_family', {}):
            fnames.append(ctx['collections'][ctx['island_family'][f]]['name']); fam_how[f] = 'collection'
        elif f in fam_out:
            fnames.append(fam_out[f])
        else:
            fnames.append(words[f]); fam_how[f] = 'words'
    rec = dict(clusters=out, how=how, extra=extra, families=fnames, family_how=[fam_how.get(f) for f in range(nf)],
               counts=dict(Counter(how)), family_counts=dict(Counter(fam_how.values())))
    (work / 'names.json').write_text(json.dumps(rec, indent=1)); log(f"names: {rec['counts']}, families {rec['family_counts']}")
    return rec
