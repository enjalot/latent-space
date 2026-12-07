"""Region name overrides (`names-1`): clean names for regions added by surgery, without touching the bundle's files.

    python -m hexmap.design names <bundle> --model deepseek/deepseek-v4-flash --cap 0.5 [--ids 1800-1843]

For each region (default: every cluster with state "new"): its works' titles, topics and fields from the bundle's own
per-picture records, and the names of the regions around it, go to a text model (OpenRouter; key OPENROUTER_KEY, every
call in `baked/design/names-ledger.jsonl` under a spending cap) for a draft; then one pass over all drafts with their
neighbours makes them distinct and at the map's level of generality. Labels for the renamed regions are recomputed by
bake.place_labels (the bundle's own rules) with the new names; every label entry that differs from the bundle's
`labels.json` is written to the override. Format: docs/hexmap-format.md, "Region names".
"""
from __future__ import annotations

import gzip, json, re, time, zlib
from collections import Counter
from pathlib import Path

import numpy as np

from . import hexlib as H
from .design import Bundle, write_json_gz, log

DRAFT = '''You are naming one region on a map of {n_map:,} scholarly works (OpenAlex). Works about similar things sit together.
This region holds {n:,} works, all added in 2026. In a sample of its works:
- topics: {topics}
- fields: {fields}
- kinds of work: {types}

Titles picked at random from the region:
{titles}

Regions around it on the map are called: {neighbours}.

Name the region the way this map names regions: 2 to 5 words, at most 30 characters, Title Case, a plain noun phrase saying what the works are about, as specific as the titles allow and at the same level of generality as the names around it. If the titles share one subject, name it. If they are a mix with no single subject, name what they do share (their kind, language, approach or style, for example "Independent Physics Preprints" or "Ecological Monitoring Datasets"); never join two unrelated subjects with "&". No dates, no months, no numbers, no "emerging", "new", "studies", "research" or "topics", and not a copy of a neighbour's name.
Reply with JSON only: {{"name": "...", "covers": "one short line on what is inside"}}'''

SIBLINGS = '''These are draft names for {k} regions added to a map of scholarly works in 2026, each with what it covers, its kinds of work, topics, and the names of the regions around it.
{rows}

Some of these regions hold genuinely the same subject (the same kind of works about the same thing, split across months). Group those together: one group, one name. Every other region gets its own name. Readers must tell different subjects apart by name alone, and each name must fit beside its neighbours.
Rules for every name: 2 to 5 words, at most 30 characters, Title Case, plain words a general reader understands (no acronyms other than AI or DNA), saying what the works are about, or for a mixed region what they share (kind, language, approach); never two unrelated subjects joined by "&" or "and"; use words like "Preprints" or "Datasets" only when the kind of work is what sets the region apart; no dates, numbers or "emerging"; no two groups with the same or nearly the same name.
Reply with JSON only: a list of groups [{{"ids": [<id>, ...], "name": "..."}}, ...] in which every id appears exactly once.'''

QUALIFY = '''These {k} regions of a map of scholarly works share the name "{name}". Each must be told apart by a short qualifier taken from what its own works are about.
{rows}

For each region give a qualifier of 1 or 2 plain words naming the subject that sets its works apart from the others in this list: a thing, organism group, habitat, place, field or method (for example "Birds", "Freshwater", "Fungi", "Lattice Models", "Cryptography"), never a vague adjective ("Recent", "Broad", "General", "Mixed", "Filtered", "Dominant", "Other"). Title Case, no acronyms other than AI or DNA, no dates or numbers, not a word already in the name; every qualifier different.
Reply with JSON only: a list [{{"id": <id>, "qualifier": "..."}}, ...] with every id.'''

VAGUE = re.compile(r'\b(recent|broad|general|mixed|filtered|dominant|other|various|misc\w*|negative|ethical|software|primar\w*)\b', re.I)
BAD = re.compile(r'\d{4}|#\d|\bmixed\b|\bmiscellaneous\b|\bvarious\b|\bemerging\b|\bnew\b|\bstudies\b|\bresearch\b|\btopics\b', re.I)


def _cap(s):
    s = ' '.join(str(s).split()).strip('"\'. *'); return s[:1].upper() + s[1:]


def records(b: Bundle, cells, rng, per_cell=6, limit=400):
    """a count-weighted spatial sample of the per-picture records of `cells` (baked/info)"""
    info = b.man['baked']['info']; idx = np.fromfile(b.dir / 'baked' / 'info' / 'cells.bin', np.dtype([('file', '<u2'), ('res', '<u2'), ('len', '<u4'), ('off', '<u8')]))
    cells = np.asarray(cells, np.int64)
    if len(cells) > 1:
        w = b.c['count'][cells].astype(np.float64); live = w > 0
        order = rng.choice(cells[live], size=int(live.sum()), replace=False, p=w[live] / w[live].sum()) if live.any() else rng.permutation(cells)
    else:
        order = cells
    out = []
    for c in order:
        e = idx[c]
        if not e['len']:
            continue
        with open((b.dir / info['files'][int(e['file'])]).resolve(), 'rb') as f:
            f.seek(int(e['off'])); raw = zlib.decompress(f.read(int(e['len'])), 31)
        lines = raw.decode('utf-8').splitlines()
        for l in rng.choice(lines, min(per_cell, len(lines)), replace=False):
            out.append(json.loads(l))
        if len(out) >= limit:
            break
    return out


def neighbours_of(b: Bundle, ids, clusters, r=8):
    """cluster ids within r hexagons of each region's cells (other than itself), most shared cells first"""
    from scipy.spatial import cKDTree
    xy = H.hex_center(b.c['q'], b.c['r']); cl = b.c['cluster'].astype(np.int64); tree = cKDTree(xy); out = {}
    for k in ids:
        mine = np.flatnonzero(cl == k); near = tree.query_ball_point(xy[mine], r=r * 1.75)
        cnt = Counter(int(cl[j]) for lst in near for j in lst if cl[j] != k)
        out[k] = [j for j, _ in cnt.most_common(10)]
    return out


def adjacent(b: Bundle, a, c):
    cl = b.c['cluster'].astype(np.int64); nb = H.neighbour_index(b.c['q'].astype(np.int64), b.c['r'].astype(np.int64)); mine = np.flatnonzero(cl == a)
    o = nb[mine]; return bool(((o >= 0) & (cl[np.maximum(o, 0)] == c)).any())


def names(b: Bundle, model='deepseek/deepseek-v4-flash', cap=0.5, ids=None, workers=8, reuse=True):
    from concurrent.futures import ThreadPoolExecutor
    from . import naming as NM
    from .bake import place_labels, SCREENS
    clusters = json.loads((b.dir / 'clusters.json').read_text()); families = json.loads((b.dir / 'families.json').read_text())
    ids = ids or [c['id'] for c in clusters if c['state'] == 'new']; old = {k: clusters[k]['name'] for k in ids}
    cl = b.c['cluster'].astype(np.int64); n_map = int(b.man['n_rows'])
    a = dict(model=model, cap_usd=cap, ledger=str(b.out / 'names-ledger.jsonl'), key_env='OPENROUTER_KEY',
             extra_body={'reasoning': {'enabled': False}})          # as configs/openalex125m_gsv.toml: no hidden reasoning (empty replies otherwise)
    NB = neighbours_of(b, ids, clusters); facts = {}
    for k in ids:
        rng = np.random.default_rng(k); recs = records(b, np.flatnonzero(cl == k), rng)
        nr = max(len(recs), 1); tp = Counter(r.get('tp') or '(none)' for r in recs); fd = Counter(r.get('f') or '(none)' for r in recs); ty = Counter(r.get('ty') or '(none)' for r in recs)
        titles = [r['t'] for r in recs if r.get('t')]; titles = [titles[i] for i in rng.choice(len(titles), min(30, len(titles)), replace=False)] if titles else []
        pct = lambda C, n_: '; '.join(f'{t} {100 * c / nr:.0f}%' for t, c in C.most_common(n_))
        facts[k] = dict(n=int(clusters[k]['n']), topics=tp.most_common(6), fields=fd.most_common(3), titles=titles, tp_s=pct(tp, 6), fd_s=pct(fd, 3), ty_s=pct(ty, 4),
                        neighbours=[clusters[j]['name'] for j in NB[k] if j not in ids][:8])
    drafts, covers = {}, {}
    prev = json.loads((b.out / 'names.json').read_text()) if (b.out / 'names.json').exists() and reuse else {}
    if prev.get('drafts') and set(map(int, prev['drafts'])) >= set(ids):
        drafts.update({int(k): v for k, v in prev['drafts'].items() if not BAD.search(v)}); covers.update({int(k): v for k, v in prev.get('covers', {}).items()})
        if len(drafts) < len(ids):
            prev.pop('groups_reply', None)              # a draft changed: group again

    def draft(k):
        F = facts[k]
        p = DRAFT.format(n_map=n_map, n=F['n'], topics=F['tp_s'], fields=F['fd_s'], types=F['ty_s'], titles='\n'.join('- ' + t[:140] for t in F['titles']),
                         neighbours='; '.join(F['neighbours']) or 'none')
        for _ in range(3):
            r = NM.parse(NM.api_call(a, 'region', k, p, max_tokens=600))
            if isinstance(r, dict) and r.get('name') and not BAD.search(r['name']):
                drafts[k] = _cap(r['name']); covers[k] = str(r.get('covers', ''))[:160]; return
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(draft, [k for k in ids if k not in drafts]))
    missing = [k for k in ids if k not in drafts]
    assert not missing, f'no draft for {missing}'
    # same subject: the same top topic; adjacent pairs are reported (a finding about the surgery), not renamed alike
    top = {k: next((t for t, c in facts[k]['topics'] if t != '(none)' and c >= 0.25 * max(1, sum(x for _, x in facts[k]['topics']))), None) for k in ids}; same = {}      # a top topic only when it holds a good share
    for k in ids:
        for j in ids:
            if j > k and top[k] and top[k] == top[j]:
                same.setdefault(k, []).append(j); same.setdefault(j, []).append(k)
    rows = '\n'.join(f'- id {k}: draft "{drafts[k]}" ({facts[k]["n"]:,} works); covers: {covers.get(k, "")}; kinds: {facts[k]["ty_s"]}; top topics: {facts[k]["tp_s"]}; '
                     f'around it: {"; ".join(facts[k]["neighbours"][:5])}' + (f'; same subject as ids {same[k]}' if k in same else '') for k in ids)
    r = prev.get('groups_reply') if prev.get('groups_reply') else None
    for _ in range(0 if r else 3):
        r = NM.parse(NM.api_call(a, 'region-groups', -1, SIBLINGS.format(k=len(ids), rows=rows), max_tokens=6000))
        if isinstance(r, list) and sorted(int(i) for x in r for i in (x.get('ids') or [])) == sorted(ids) and all(x.get('name') for x in r):
            break
        r = None
    groups_reply = r; final = dict(drafts); grouped = []
    for x in r or []:
        nm_ = _cap(x['name'])
        if BAD.search(nm_):
            continue
        for i in x['ids']:
            final[int(i)] = nm_
        if len(x['ids']) > 1:
            grouped.append(sorted(int(i) for i in x['ids']))
    log(f'{b.dir.name}: names: {"groups pass applied" if r else "groups pass failed: drafts kept"}; same-subject groups {grouped}')
    # repeats: genuinely the same subject and not adjacent -> a plain distinguisher (where it is); adjacent -> reported
    groups = {}
    for k in ids:
        groups.setdefault(final[k], []).append(k)
    findings = []; quals = {}
    base_names = {c['name'] for c in clusters if c['id'] not in ids}
    for nm, ks in groups.items():
        if nm in base_names:
            findings.append(dict(kind='same name as an existing region', name=nm, ids=ks))
        if len(ks) < 2:
            continue
        adj = [(p, q) for i, p in enumerate(ks) for q in ks[i + 1:] if adjacent(b, p, q)]
        comp = {k: k for k in ks}                          # adjacent regions of one subject keep one name (a surgery finding)

        def root(k):
            while comp[k] != k:
                k = comp[k]
            return k
        for p_, q_ in adj:
            comp[root(p_)] = root(q_)
        parts = {}
        for k in ks:
            parts.setdefault(root(k), []).append(k)
        if adj:
            findings.append(dict(kind='same subject, adjacent regions (one territory split by the surgery)', name=nm, ids=ks, adjacent_pairs=adj))
        if len(parts) < 2:
            continue
        # separate places: a qualifier from each one's own works (one model call per group), the same for an adjacent part
        reps = {r_: members for r_, members in parts.items()}
        rows_q = '\n'.join(f'- id {r_}: {facts[r_]["n"]:,} works; covers: {covers.get(r_, "")}; topics: {facts[r_]["tp_s"]}; titles: ' + ' | '.join(t[:90] for t in facts[r_]['titles'][:8]) for r_ in reps)
        q = (prev.get('qualifiers') or {}).get(nm)
        for _ in range(0 if q else 3):
            q = NM.parse(NM.api_call(a, 'region-qualify', -1, QUALIFY.format(k=len(reps), name=nm, rows=rows_q), max_tokens=1500))
            if isinstance(q, list) and {int(x['id']) for x in q if 'id' in x} >= set(reps) and len({_cap(x.get('qualifier', '')) for x in q}) == len(q) \
                    and not any(VAGUE.search(str(x.get('qualifier', ''))) for x in q):
                break
            q = None
        quals[nm] = q
        qmap = {int(x['id']): _cap(x['qualifier']) for x in q or []}
        for r_, members in reps.items():
            tag = qmap.get(r_) or families[clusters[r_]['family']]['name']
            for k in members:
                final[k] = f'{nm}: {tag}'
            findings.append(dict(kind='same subject in separate places (none adjacent): a qualifier from their works', name=nm, ids=members, as_=final[members[0]]))

    # labels: the bundle's own rules with the new names; keep every entry that differs from labels.json
    t0 = time.monotonic(); cl2 = [dict(c) for c in clusters]
    for k in ids:
        cl2[k]['name'] = final[k]
    sf = b.dir / 'subfamilies.json'
    labs, _, stats = place_labels(b.c, cl2, sorted(families, key=lambda f: f['id']), SCREENS, subfamilies=json.loads(sf.read_text()) if sf.exists() else None)
    L0 = json.loads((b.dir / 'baked' / 'labels.json').read_text())['labels']
    key = lambda l: (l['kind'], l['id'])
    old_by = {key(l): l for l in L0}; changed = [l for l in labs if old_by.get(key(l)) != l]
    log(f'{b.dir.name}: names: {len(ids)} regions renamed; labels recomputed in {time.monotonic() - t0:.0f} s, {len(changed)} entries differ '
        f'({sum(1 for l in changed if l["kind"] == "cluster" and l["id"] in ids)} renamed, {sum(1 for l in changed if not (l["kind"] == "cluster" and l["id"] in ids))} others)')
    spent = NM.spent(Path(a['ledger']))
    out = dict(version='names-1', model=model, spent_usd=round(spent, 4), ledger='baked/design/names-ledger.jsonl',
               regions=[dict(id=k, name=final[k], was=old[k], covers=covers.get(k, ''), top_topic=top[k], works=facts[k]['n'],
                            topics=[[t, round(c / max(1, sum(x for _, x in facts[k]['topics'])), 3)] for t, c in facts[k]['topics'] if t != '(none)']) for k in ids],
               labels=changed, findings=findings, drafts={str(k): v for k, v in drafts.items()}, covers={str(k): v for k, v in covers.items()},
               groups_reply=groups_reply, qualifiers=quals)
    write_json_gz(b.out / 'names.json', out)
    return out, dict(file='baked/design/names.json', version='names-1', regions=len(ids), labels=len(changed), model=model, spent_usd=round(spent, 4),
                     rule='apply over clusters.json names (regions[].id -> name) and over baked/labels.json (labels[]: replace the entry of the same kind and id)')


def retitle_timeline(b: Bundle, final):
    """timeline.json: region names in regions_born, top_regions and topics follow the override"""
    p = b.out / 'timeline.json'
    if not p.exists():
        return 0
    T = json.loads(p.read_text()); n = 0
    N = json.loads((b.out / 'names.json').read_text()); tps = {r['id']: dict(r.get('topics') or []) for r in N['regions']}
    CC = T['clusters']['counts']; pts = {}
    for e in T['months']:
        for r in (e.get('regions_born') or []) + (e.get('top_regions') or []):
            pts[r['id']] = r['point']
    for e in T['months']:                 # the build's topics, matched to renamed regions by the topics their works carry (>= 10% of a sample)
        m = e['m']
        for t in e.get('topics') or []:
            keep = [r for r in t['regions'] if r['id'] not in tps]
            hit = sorted((k for k, d in tps.items() if d.get(t['topic'], 0) >= 0.1 and CC[k][m] > 0), key=lambda k: -CC[k][m])
            t['regions'] = keep + [dict(id=k, name=final[k], point=pts.get(k), works=int(CC[k][m])) for k in hit[:5]]
    for e in T['months']:
        for lst in [e.get('regions_born') or [], e.get('top_regions') or []] + [t['regions'] for t in e.get('topics') or []]:
            for r in lst:
                if r['id'] in final and r['name'] != final[r['id']]:
                    r['name'] = final[r['id']]; n += 1
    T['names'] = 'baked/design/names.json'
    write_json_gz(p, T); return n
