"""Step 2: the naming arms, all on the same nodes of one pack (prep.py). One record per node:
  {id, level, parent, size, name (sign form), long (one line), keywords, icon_hint}

  arms.py --dataset openalex --run sub12 --arm B1            # see ARMS for the list
  arms.py --dataset openalex --run sub12 --arm B3 --levels fine

Arms (see studies/text/naming/README.md for the reasoning):
  B0L   no model: OpenAlex label-majority sign (s5b's rule)                       B0T   no model: class TF-IDF key terms
  B0A   no model, Wikipedia: the one or two articles holding the most passages (not scored: in the 1-in-10 passage sample no
        article holds a node; median top-article share of a fine node is 2%)
  B1    top-down direct: titles near the median + random, against the 5 nearest neighbours' terms and titles
  B2    bottom-up: fine from titles + key terms; sub from its children's names (by size); top from its subs' names
  B2t   as B2 but sub / top also see 6 titles                                      B2b8  as B2 but fine nodes named 8 siblings per call
  B3    B2, then top-down: every sibling group is revisited with the parent's name so siblings differ and do not repeat it
  B2q7 / B2q32   B2 with the local qwen2.5 7b / 32b for every level
  B3mix  fine by the local model, sub / top and the top-down pass by the hosted model
  B4    B3, then test-and-repair: the namer model is shown 6 of the node's own (not held-out) titles with the node's sign and
        its 4 nearest neighbours' signs; a node whose titles are mostly filed under a neighbour is renamed, seeing the confusion
  B2s2  B2's fine step on the second sample seed (stability test; 200 nodes)

Results: /data2/hunt-lab/text/naming/<dataset>/runs/<run>/<arm>/<level>.json  ({id: record}); each call's reply is also
appended to <level>.jsonl so a stopped run resumes.
"""
import argparse, json, time
from pathlib import Path

import data, lm

SIGN = ('Reply with only JSON:\n{"name": "<the sign: at most 3 words and at most 24 characters>", "long": "<one line, at most 80 characters, saying what is in here>", '
        '"keywords": ["<5 short key terms>"], "icon_hint": ["<2 or 3 concrete, drawable nouns (an object, animal, tool, body part, place) that could stand for it as a small pictogram>"]}')
RULES = ('The name goes on a sign in a 3D world and is read from a distance: at most 3 words and 24 characters, Title Case, plain words a general reader knows, '
         "no punctuation except & and hyphens, no filler such as 'studies', 'research', 'issues', 'various', 'and more'. Name the subject matter itself. "
         'Prefer the specific thing over the broad field.')

ARMS = {
    'B1': dict(fine='direct', upper='direct', model='haiku'),
    'B2': dict(fine='titles', upper='names', model='haiku'),
    'B2t': dict(fine='B2', upper='names+titles', model='haiku'),
    'B2b8': dict(fine='batch', upper='names', model='haiku'),
    'B3': dict(base='B2', topdown='haiku'),
    'B2q7': dict(fine='titles', upper='names', model='q7'),
    'B2q32': dict(fine='titles', upper=None, model='q32'),          # fine level only: the 32b model is too slow to be the bulk namer
    'B3mix': dict(fine='B2q7', upper='names', model='haiku', topdown='haiku'),
    'B3mix32': dict(fine='B2q32', upper='names', model='haiku', topdown='haiku'),
    'B4': dict(base='B3', repair='haiku'),
    'B4mix': dict(base='B3mix', repair='haiku'),
    'B2s2': dict(fine='titles', upper=None, model='haiku', seed2=True, limit=200),
    'B2q7s2': dict(fine='titles', upper=None, model='q7', seed2=True, limit=200),
}


class Run:
    def __init__(self, dataset, run):
        self.dataset = dataset; self.run = run; p = data.NAMING / dataset / 'packs' / run
        self.N = json.loads((p / 'nodes.json').read_text()); self.T = json.loads((p / 'texts.json').read_text()); self.out = data.NAMING / dataset / 'runs' / run
        self.by = {lv: {n['id']: n for n in self.N['levels'][lv]} for lv in data.LEVELS}
        self.corpus = {'openalex': 'a map of 18 million scholarly works (OpenAlex), shown as paper titles', 'wikipedia': 'a map of 42 million passages of English Wikipedia'}[dataset]
        self.what = {'openalex': 'paper titles', 'wikipedia': 'passages (article title: passage)'}[dataset]; self.snip = 220 if dataset == 'openalex' else 260

    def titles(self, rows):
        return [data.show(self.T[str(r)], self.snip) for r in rows if str(r) in self.T and (self.T[str(r)]['title'] or self.T[str(r)]['text'])]

    def load(self, arm, lv):
        p = self.out / arm / f'{lv}.json'
        return {int(k): v for k, v in json.loads(p.read_text()).items()} if p.exists() else {}

    def partial(self, arm, lv):
        p = self.out / arm / f'{lv}.jsonl'; got = {}
        if p.exists():
            for line in p.open():
                try: r = json.loads(line); got[int(r['id'])] = r
                except Exception: pass
        return got

    def save(self, arm, lv, recs):
        (self.out / arm).mkdir(parents=True, exist_ok=True); (self.out / arm / f'{lv}.json').write_text(json.dumps({int(k): v for k, v in recs.items()}, indent=0))


def clean(j, node, lv):
    if not isinstance(j, dict) or not isinstance(j.get('name'), str) or not j['name'].strip(): return None
    ls = lambda v: [str(x).strip() for x in v if str(x).strip()][:6] if isinstance(v, list) else [x.strip() for x in str(v or '').split(',') if x.strip()][:6]
    return dict(id=node['id'], level=lv, parent=node['parent'], size=node['size'], name=' '.join(j['name'].split()).strip(' ."\''), long=' '.join(str(j.get('long') or '').split()),
                keywords=ls(j.get('keywords')), icon_hint=ls(j.get('icon_hint'))[:3])


def sample_block(R, n, seed2=False, k_near=8, k_rand=12):
    near = n['near2' if seed2 else 'near'][:k_near]; rand = n['rand2' if seed2 else 'rand'][:k_rand]
    return '\n'.join('- ' + t for t in R.titles(near + rand))


def p_direct(R, lv, n, seed2=False):
    nb = [R.by[lv][i] for i in n['nb']]
    return (f"You are naming one region of {R.corpus}, so that a person flying through the map can tell regions apart.\n\n"
            f"THE REGION ({n['size']:,} items; a sample of its {R.what}):\n{sample_block(R, n, seed2)}\nIts key terms: {', '.join(n['terms'])}\n\n"
            "ITS NEAREST NEIGHBOUR REGIONS (do not name these; they are here so the name can tell this region apart from them):\n"
            + '\n'.join(f"- key terms: {', '.join(b['terms'][:6])}. Examples: " + ' | '.join(t[:90] for t in R.titles(b['near'][:3])) for b in nb)
            + f"\n\n{RULES} The name must say what is specific to this region compared with its neighbours.\n{SIGN}")


def p_titles(R, lv, n, seed2=False):
    return (f"You are naming one small region of {R.corpus}, so that a person flying through the map can tell regions apart.\n\n"
            f"THE REGION ({n['size']:,} items; a sample of its {R.what}):\n{sample_block(R, n, seed2)}\nIts key terms: {', '.join(n['terms'])}\n\n{RULES}\n{SIGN}")


def p_batch(R, lv, group):
    blocks = [f"REGION {n['id']} ({n['size']:,} items). Key terms: {', '.join(n['terms'][:8])}\n{sample_block(R, n, False, 6, 6)}" for n in group]
    return (f"You are naming {len(group)} small neighbouring regions of {R.corpus}, so that a person flying through the map can tell them apart.\n\n" + '\n\n'.join(blocks)
            + f"\n\n{RULES} No two regions may share a name.\nReply with only JSON, one entry per region id:\n"
              '{"<region id>": {"name": "<at most 3 words, 24 characters>", "long": "<one line, at most 80 characters>", "keywords": ["<5 key terms>"], "icon_hint": ["<2 or 3 concrete, drawable nouns>"]}, ...}')


def child_lines(R, lv, n, names, limit=60):
    ch = sorted((R.by[data.CHILD[lv]][c] for c in n['children']), key=lambda c: -c['size'])[:limit]; tot = sum(c['size'] for c in ch) or 1
    return '\n'.join(f"- {100 * c['size'] / tot:.0f}%  {names[c['id']]['name']}: {names[c['id']]['long']}" for c in ch if c['id'] in names)


def p_names(R, lv, n, names, with_titles=False):
    extra = f"\nA few of its {R.what}:\n{sample_block(R, n, False, 6, 0)}\n" if with_titles else ''
    return (f"You are naming one {'large region' if lv == 'top' else 'region'} of {R.corpus}, so that a person flying through the map can tell regions apart.\n\n"
            f"THE REGION ({n['size']:,} items) is made of these parts (share of the region, the part's name, what is in it):\n{child_lines(R, lv, n, names)}\n{extra}\n"
            f"Name the whole region: what the larger parts have in common. Do not just copy the largest part's name unless it covers most of the region; do not list parts.\n{RULES}\n{SIGN}")


def p_top_revisit(R, n, names, sub_names):
    return (f"These are the largest regions of {R.corpus}. Each has a draft name. Revisit ONE of them.\n\n"
            f"THE REGION: \"{names[n['id']]['name']}\" ({names[n['id']]['long']}). Its parts:\n{child_lines(R, 'top', n, sub_names, 25)}\n\n"
            "ITS NEAREST NEIGHBOUR REGIONS (already named):\n" + '\n'.join(f"- \"{names[i]['name']}\": {names[i]['long']}" for i in n['nb'] if i in names)
            + f"\n\nIf the draft name could be confused with a neighbour's, or is vaguer than its parts allow, give a better one; otherwise keep it.\n{RULES}\n"
              'Reply with only JSON: {"name": "...", "long": "<one line, at most 80 characters>"}')


def p_sib_revisit(R, plv, parent, pname, kids, names, others):
    lines = '\n'.join(f"{c['id']}: \"{names[c['id']]['name']}\" - {names[c['id']]['long']} [key terms: {', '.join(c['terms'][:5])}] ({c['size']:,} items)" for c in kids)
    oth = ('\nOther parts of the same region, already named (do not reuse these names): ' + '; '.join(others) + '\n') if others else ''
    return (f"A region of {R.corpus} is named \"{pname['name']}\" ({pname['long']}). Below are {len(kids)} of its parts with draft names, made without seeing each other.\n\n{lines}\n{oth}\n"
            "Give each part its final name. Rules: (1) no two parts may share a name or differ only by word order; (2) a part must not repeat the region's name, and should drop words that every part "
            "shares with the region, since the visitor already knows they are inside it; (3) each name says what is specific to that part; (4) keep a draft name that already does this.\n"
            f"{RULES}\nReply with only JSON, one entry per id: {{\"<id>\": {{\"name\": \"...\", \"long\": \"<one line, at most 80 characters>\"}}, ...}}")


def label_sign(lab):
    if not lab or not lab.get('subfield'): return None
    t = lab['topic'][0] if lab['topic'] else ['', 0]; s = lab['subfield'][0]
    if t[1] >= .5: return t[0], 'topic'
    if s[1] >= .5: return s[0], 'subfield'
    parts = [x[0] for x in lab['subfield'][:3] if x[1] >= .15] or [s[0]]; return ' / '.join(parts), 'subfields'


def no_model(R, arm):
    for lv in data.LEVELS:
        recs = {}
        for n in R.N['levels'][lv]:
            if arm == 'B0A':
                ar = (n.get('labels') or {}).get('article') or []
                if not ar: continue
                parts = [t for t, s in ar[:2] if s >= .15] or [ar[0][0]]
                recs[n['id']] = dict(id=n['id'], level=lv, parent=n['parent'], size=n['size'], name=' / '.join(parts), long='; '.join(f"{t} {100 * s:.0f}%" for t, s in ar[:3]), keywords=[t for t, s in ar[:4]], icon_hint=[]); continue
            if arm == 'B0L':
                s = label_sign(n.get('labels'))
                if not s: continue
                name = s[0]; long = '; '.join(f"{a} {100 * b:.0f}%" for a, b in n['labels']['topic'][:3]); kw = [a for a, b in n['labels']['topic'][:4]]
            else:
                if not n['terms']: continue
                name = ' '.join(w.capitalize() for w in ' '.join(n['terms'][:2]).split()); long = ', '.join(n['terms'][:6]); kw = n['terms'][:6]
            recs[n['id']] = dict(id=n['id'], level=lv, parent=n['parent'], size=n['size'], name=name, long=long, keywords=kw, icon_hint=[])
        R.save(arm, lv, recs)
    print(arm, 'done')


def name_level(R, arm, lv, nodes, prompt_fn, model, parallel, tag):
    got = R.partial(arm, lv); todo = [n for n in nodes if n['id'] not in got]; f = (R.out / arm); f.mkdir(parents=True, exist_ok=True); fh = (f / f'{lv}.jsonl').open('a'); t0 = time.time()

    def one(n):
        r = clean(lm.ask(model, prompt_fn(n), tag, max_tokens=300), n, lv)
        if r is None and lm.MODELS[model][0] == 'openrouter':          # refused by the hosted content filter, or a broken reply: the local model names it
            r = clean(lm.ask('q7', prompt_fn(n), tag + '-fallback', max_tokens=300), n, lv)
            if r: r['fallback'] = 'q7'
        return r
    for i in range(0, len(todo), 200):
        for r in lm.run_many(one, todo[i:i + 200], parallel):
            if r: got[r['id']] = r; fh.write(json.dumps(r) + '\n')
        fh.flush(); print(arm, lv, min(i + 200, len(todo)), '/', len(todo), f'{time.time() - t0:.0f}s  spent ${lm.spent():.3f}', flush=True)
    R.save(arm, lv, {n['id']: got[n['id']] for n in nodes if n['id'] in got}); return got


def name_batch(R, arm, lv, nodes, model, parallel, tag, size=8):
    got = R.partial(arm, lv); f = (R.out / arm); f.mkdir(parents=True, exist_ok=True); fh = (f / f'{lv}.jsonl').open('a'); byp = {}
    for n in nodes:
        if n['id'] not in got: byp.setdefault(n['parent'], []).append(n)
    groups = [g[i:i + size] for g in byp.values() for i in range(0, len(g), size)]

    def one(g):
        j = lm.ask(model, p_batch(R, lv, g), tag, max_tokens=140 * len(g) + 100, nodes=len(g)); out = []
        for n in g:
            r = clean(j.get(str(n['id'])), n, lv) if isinstance(j, dict) else None
            if r is None: r = clean(lm.ask(model, p_titles(R, lv, n), tag + '-single', max_tokens=300), n, lv)     # a region the batch dropped is named alone
            if r: out.append(r)
        return out
    for i in range(0, len(groups), 50):
        for rs in lm.run_many(one, groups[i:i + 50], parallel):
            for r in rs: got[r['id']] = r; fh.write(json.dumps(r) + '\n')
        fh.flush(); print(arm, lv, 'batches', min(i + 50, len(groups)), '/', len(groups), f'spent ${lm.spent():.3f}', flush=True)
    R.save(arm, lv, {n['id']: got[n['id']] for n in nodes if n['id'] in got}); return got


def topdown(R, arm, names, model, parallel, tag):
    """names: {level: {id: record}} from the bottom-up pass; returns revised copies and saves them under `arm`."""
    new = {lv: {k: dict(v) for k, v in names[lv].items()} for lv in data.LEVELS}
    # 1. top containers against their neighbours
    def top_one(n):
        if n['id'] not in names['top']: return None
        j = lm.ask(model, p_top_revisit(R, n, names['top'], names['sub']), tag + '-top', max_tokens=200); return n['id'], j
    for r in lm.run_many(top_one, R.N['levels']['top'], parallel):
        if r and isinstance(r[1], dict) and isinstance(r[1].get('name'), str) and r[1]['name'].strip():
            old = new['top'][r[0]]; nm = ' '.join(r[1]['name'].split()).strip(' ."\'')
            if nm.lower() != old['name'].lower(): old['was'] = old['name']; old['name'] = nm; old['long'] = ' '.join(str(r[1].get('long') or old['long']).split())
    R.save(arm, 'top', new['top'])
    # 2. each sibling group under its (final) parent name: subs under tops, then fine under subs
    for plv, clv in (('top', 'sub'), ('sub', 'fine')):
        jobs = []
        for p in R.N['levels'][plv]:
            if p['id'] not in new[plv]: continue
            kids = [R.by[clv][c] for c in p['children'] if c in names[clv]]
            for i in range(0, len(kids), 30):
                jobs.append((p, kids[i:i + 30], [names[clv][c['id']]['name'] for c in kids[:i] + kids[i + 30:]][:60]))

        def sib_one(job):
            p, kids, others = job
            if len(kids) < 2 and not others: return kids, {}
            return kids, lm.ask(model, p_sib_revisit(R, plv, p, new[plv][p['id']], kids, names[clv], others), tag + '-' + clv, max_tokens=60 * len(kids) + 100, nodes=len(kids))
        for i in range(0, len(jobs), 100):
            for kids, j in lm.run_many(sib_one, jobs[i:i + 100], parallel):
                for c in kids:
                    v = j.get(str(c['id'])) if isinstance(j, dict) else None
                    if isinstance(v, str): v = dict(name=v)
                    if isinstance(v, dict) and isinstance(v.get('name'), str) and v['name'].strip():
                        old = new[clv][c['id']]; nm = ' '.join(v['name'].split()).strip(' ."\'')
                        if nm.lower() != old['name'].lower(): old['was'] = old['name']; old['name'] = nm; old['long'] = ' '.join(str(v.get('long') or old['long']).split())
            print(arm, 'top-down', clv, min(i + 100, len(jobs)), '/', len(jobs), f'spent ${lm.spent():.3f}', flush=True)
        R.save(arm, clv, new[clv])
    return new


def repair(R, arm, names, model, parallel, tag, k_test=6, fail_at=3):
    """Test every sign on the node's own sample titles against its 4 nearest neighbours' signs; rename the ones that lose.
    The test uses titles the namer may already have seen (never the held-out panel) and the namer's model, not the judge's."""
    new = {lv: {k: dict(v) for k, v in names[lv].items()} for lv in data.LEVELS}; stats = {}
    for lv in ('top', 'sub', 'fine'):
        nodes = [n for n in R.N['levels'][lv] if n['id'] in names[lv]]; cur = names[lv]

        def test(n):
            opts = [n['id']] + [i for i in n['nb'][:4] if i in cur]; tl = R.titles((n['rand'][:k_test] + n['near'])[:k_test])
            if len(opts) < 2 or not tl: return n, None
            order = sorted(opts, key=lambda i: (i * 7919) % 101); let = 'ABCDE'
            p = (f"A map of {R.corpus} is divided into regions, each with a sign:\n" + '\n'.join(f"{let[k]}. {cur[i]['name']}" for k, i in enumerate(order))
                 + f"\n\nFor each of these {len(tl)} items, which sign is it most likely filed under?\n" + '\n'.join(f"{k + 1}. {t[:200]}" for k, t in enumerate(tl))
                 + '\n\nReply with only JSON: {"answers": ["<one letter per item, in order>"]}')
            j = lm.ask(model, p, f'{tag}-test-{lv}', max_tokens=80); ans = j.get('answers') if isinstance(j, dict) else None
            if not isinstance(ans, list) or len(ans) != len(tl): return n, None
            wrong = [(t, cur[order[let.index(a)]]['name']) for t, a in zip(tl, [str(x).strip()[:1].upper() for x in ans]) if a in let[:len(order)] and order[let.index(a)] != n['id']]
            return n, wrong

        def fix(job):
            n, wrong = job; nbn = [cur[i]['name'] for i in n['nb'][:5] if i in cur]
            p = (f"A region of {R.corpus} carries the sign \"{cur[n['id']]['name']}\" ({cur[n['id']]['long']}). Readers shown the sign next to its neighbours' signs filed some of the region's own items under a neighbour:\n"
                 + '\n'.join(f"- \"{t[:150]}\" was filed under \"{w}\"" for t, w in wrong[:5]) + f"\n\nA sample of the region ({n['size']:,} items):\n{sample_block(R, n)}\nIts key terms: {', '.join(n['terms'])}\n\n"
                 f"Neighbours' signs (they stay as they are): {'; '.join(nbn)}\n\nWrite a new sign for the region that its own items would be filed under, and that could not be mistaken for a neighbour's. "
                 f"If the region is a mix, name the mix (for example 'Bats & Shrews') rather than one part.\n{RULES}\n{SIGN}")
            return n, clean(lm.ask(model, p, f'{tag}-fix-{lv}', max_tokens=300), n, lv)
        res = lm.run_many(test, nodes, parallel); bad = [(n, w) for n, w in res if w and len(w) >= fail_at]; fixed = 0
        for n, r in lm.run_many(fix, bad, parallel):
            if r and r['name'].lower() != cur[n['id']]['name'].lower():
                r['was'] = cur[n['id']]['name']; new[lv][n['id']] = r; fixed += 1
        stats[lv] = dict(tested=sum(1 for _, w in res if w is not None), failed=len(bad), renamed=fixed); R.save(arm, lv, new[lv]); print(arm, 'repair', lv, stats[lv], f'spent ${lm.spent():.3f}', flush=True)
    (R.out / arm / 'repair.json').write_text(json.dumps(stats)); return new


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dataset', required=True); ap.add_argument('--run', required=True); ap.add_argument('--arm', required=True); ap.add_argument('--parallel', type=int, default=8)
    a = ap.parse_args(); R = Run(a.dataset, a.run); arm = a.arm; tag = f'{a.dataset}/{a.run}/{arm}'; t0 = time.time()
    if arm in ('B0L', 'B0T', 'B0A'): return no_model(R, arm)
    cfg = ARMS[arm]; L = R.N['levels']
    if 'base' in cfg:
        names = {lv: R.load(cfg['base'], lv) for lv in data.LEVELS}
    else:
        names = {}; model = cfg['model']; fine = L['fine'][:cfg['limit']] if cfg.get('limit') else L['fine']
        if cfg['fine'] == 'direct': names['fine'] = name_level(R, arm, 'fine', fine, lambda n: p_direct(R, 'fine', n), model, a.parallel, tag + '/fine')
        elif cfg['fine'] == 'titles': names['fine'] = name_level(R, arm, 'fine', fine, lambda n: p_titles(R, 'fine', n, cfg.get('seed2', False)), model, a.parallel, tag + '/fine')
        elif cfg['fine'] == 'batch': names['fine'] = name_batch(R, arm, 'fine', fine, model, a.parallel, tag + '/fine')
        else: names['fine'] = R.load(cfg['fine'], 'fine'); R.save(arm, 'fine', names['fine'])                    # reuse another arm's fine names
        for lv in ('sub', 'top'):
            if cfg['upper'] is None: break
            if cfg['upper'] == 'direct': names[lv] = name_level(R, arm, lv, L[lv], lambda n, lv=lv: p_direct(R, lv, n), model, a.parallel, f'{tag}/{lv}')
            else: names[lv] = name_level(R, arm, lv, L[lv], lambda n, lv=lv: p_names(R, lv, n, names[data.CHILD[lv]], cfg['upper'] == 'names+titles'), model, a.parallel, f'{tag}/{lv}')
    if cfg.get('topdown'): topdown(R, arm, names, cfg['topdown'], a.parallel, tag + '/topdown')
    if cfg.get('repair'): repair(R, arm, names, cfg['repair'], a.parallel, tag + '/repair')
    print(arm, 'done in', round(time.time() - t0), 's; ledger total $%.3f' % lm.spent()); lm.summary()


if __name__ == '__main__':
    main()
