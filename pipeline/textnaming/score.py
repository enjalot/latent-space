"""Step 4: one table for every arm at every level.

  score.py --dataset openalex --run sub12 [--arms B0L,B0T,B1,...] [--no-agree]

Per arm and level:
  discrimination  from judge.py (accuracy on the fixed panel, chance 20%), for the sign and, where judged, the long line
  label agreement (OpenAlex) over nodes where one topic or subfield holds >= 50%: the judge model grades the sign against that
                  label: 2 same subject, 1 related (a part of it, or broader), 0 different. Reported: share graded 2, share >= 1.
  duplicates      exact (case-insensitive) and near (same stemmed word set, or Jaccard >= 0.67) among siblings and overall
  repeats parent  the name equals the parent's, or holds every content word of the parent's name
  readable        share of up to 300 signs per level the judge says a general reader would understand as a subject name
  length          characters and words; share over 24 characters or over 3 words
  cost            from the call ledger: calls, tokens, dollars and summed call seconds per 1,000 nodes
Stability (B2 against B2s2, and the local pair): share of nodes whose name is identical, and share the judge says mean the same.
Writes runs/<run>/scores.json and scores.md.
"""
import argparse, hashlib, json, re, threading

import numpy as np

import arms, data, lm

STOP = set('the of and in for a an to on at by with from as its their & studies research'.split())


def stem(w):
    for s in ('ies', 'es', 's', 'ing', 'al', 'ic'):
        if w.endswith(s) and len(w) - len(s) >= 4: return w[:-len(s)]
    return w


def toks(name):
    return frozenset(stem(w) for w in re.findall(r"[a-z0-9]+", name.lower()) if w not in STOP)


def near(a, b):
    if not a or not b: return False
    return a == b or len(a & b) / len(a | b) >= 0.67


def dup_stats(names, groups):
    """names {id: str}; groups: list of id lists to compare inside. Returns share of ids with an exact / near duplicate in their group."""
    ex = nr = n = 0
    for g in groups:
        g = [i for i in g if i in names]; low = [names[i].lower().strip() for i in g]; tk = [toks(names[i]) for i in g]; n += len(g)
        cnt = {}
        for x in low: cnt[x] = cnt.get(x, 0) + 1
        for a in range(len(g)):
            if cnt[low[a]] > 1: ex += 1; nr += 1; continue
            if len(g) <= 400 and any(near(tk[a], tk[b]) for b in range(len(g)) if b != a): nr += 1
    return (round(ex / n, 4), round(nr / n, 4)) if n else (None, None)


def near_overall(names):
    """Share of names whose stemmed word set occurs more than once at the level (the cheap near-duplicate for thousands of names)."""
    c = {}
    for v in names.values(): c[toks(v)] = c.get(toks(v), 0) + 1
    return round(sum(1 for v in names.values() if c[toks(v)] > 1) / max(len(names), 1), 4)


class Judge:
    def __init__(self, R, kind):
        self.p = R.out / f'{kind}-cache.jsonl'; self.c = {}; self.lock = threading.Lock()
        if self.p.exists():
            for line in self.p.open():
                try: r = json.loads(line); self.c[r['k']] = r['a']
                except Exception: pass
        self.fh = self.p.open('a')

    def ask(self, key, prompt, tag):
        k = hashlib.md5(json.dumps(key).encode()).hexdigest()
        if k in self.c: return self.c[k]
        a = (lm.ask('judge', prompt, tag, max_tokens=3, temperature=0, want_json=False) or '').strip()[:1]
        if a:
            with self.lock: self.c[k] = a; self.fh.write(json.dumps(dict(k=k, a=a)) + '\n')
        return a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dataset', required=True); ap.add_argument('--run', required=True); ap.add_argument('--arms', default=''); ap.add_argument('--no-agree', action='store_true')
    a = ap.parse_args(); R = arms.Run(a.dataset, a.run); tagp = f'{a.dataset}/{a.run}'
    armlist = a.arms.split(',') if a.arms else sorted(p.name for p in R.out.iterdir() if p.is_dir() and (p / 'fine.json').exists())
    led = lm.summary()['by_tag']; out = dict(dataset=a.dataset, run=a.run, nodes={lv: len(R.N['levels'][lv]) for lv in data.LEVELS}, arms={}, stability={})
    J = Judge(R, 'agree'); RJ = Judge(R, 'readable'); corpus = 'scholarly papers' if a.dataset == 'openalex' else 'Wikipedia'
    for arm in armlist:
        A = {}
        names = {lv: R.load(arm, lv) for lv in data.LEVELS}
        for lv in data.LEVELS:
            N = names[lv]
            if not N: continue
            nm = {i: r['name'] for i, r in N.items()}; L = np.array([len(x) for x in nm.values()]); W = np.array([len([w for w in x.split() if w != '&']) for x in nm.values()])          # '&' is not counted as a word
            r = dict(named=len(N), of=len(R.N['levels'][lv]), chars_median=float(np.median(L)), chars_p90=float(np.quantile(L, .9)), chars_max=int(L.max()), over24=round(float((L > 24).mean()), 4),
                     words_mean=round(float(W.mean()), 2), over3words=round(float((W > 3).mean()), 4))
            sib = {}
            for i, rec in N.items(): sib.setdefault(rec['parent'], []).append(i)
            r['dup_sibling_exact'], r['dup_sibling_near'] = dup_stats(nm, list(sib.values())) if lv != 'top' else dup_stats(nm, [list(nm)])
            low = {}
            for x in nm.values(): low[x.lower()] = low.get(x.lower(), 0) + 1
            r['dup_overall_exact'] = round(sum(1 for x in nm.values() if low[x.lower()] > 1) / len(nm), 4); r['dup_overall_near'] = near_overall(nm); r['distinct'] = len(low)
            if lv in data.PARENT and names.get(data.PARENT[lv]):
                P = names[data.PARENT[lv]]; pairs = [(nm[i], P[rec['parent']]['name']) for i, rec in N.items() if rec['parent'] in P]
                r['parent_equal'] = round(sum(1 for c, p in pairs if c.lower() == p.lower()) / max(len(pairs), 1), 4)
                r['parent_contained'] = round(sum(1 for c, p in pairs if toks(p) and toks(p) <= toks(c)) / max(len(pairs), 1), 4)
            for f in ('name', 'long', 'both', 'kw'):
                p = R.out / arm / f'judge.{f}.json'
                if p.exists():
                    j = json.loads(p.read_text()).get(lv)
                    if j: r['judge_' + f] = j
            # label agreement
            if a.dataset == 'openalex' and not a.no_agree and arm != 'B0L':
                todo = []
                for n in R.N['levels'][lv]:
                    lab = n.get('labels') or {}; t = (lab.get('topic') or [['', 0]])[0]; s = (lab.get('subfield') or [['', 0]])[0]
                    dom = t if t[1] >= .5 else s if s[1] >= .5 else None
                    if dom and n['id'] in nm: todo.append((nm[n['id']], dom[0]))

                def one(x):
                    return J.ask(x, f"A region of a map of {corpus} carries the sign \"{x[0]}\". Most of the works in it belong to the official category \"{x[1]}\".\n"
                                    "Grade the sign against the category: 2 = the same subject (or a clear synonym), 1 = related: a part of it, or a broader subject that contains it, 0 = a different subject.\nReply with one digit only.", tagp + '/agree')
                if len(todo) > 1500: rr = np.random.default_rng(4); todo = [todo[i] for i in rr.choice(len(todo), 1500, replace=False)]      # a fixed sample on full-hierarchy runs
                g = lm.run_many(one, todo, 16); g = [int(x) if x in ('0', '1', '2') else 0 for x in g]
                if g: r['label_agree'] = dict(n=len(g), same=round(sum(x == 2 for x in g) / len(g), 4), related_or_same=round(sum(x >= 1 for x in g) / len(g), 4))
            # does the sign read as a name at all? (key-term signs can score on the test by sharing rare words with the titles)
            if not a.no_agree:
                rs = np.random.default_rng(3); pick = sorted(nm)[:]; rs.shuffle(pick); pick = pick[:300]

                def rd(i):
                    return RJ.ask(nm[i], f"This text is painted on a sign marking a region of a map of {corpus}: \"{nm[i]}\"\nWould a general reader understand from the sign alone what kind of content is there? "
                                         "Answer Y if it reads as a clear, well-formed name of a subject; N if it is a jumble of terms, a person's name, a fragment or jargon only a specialist could decode.\nReply Y or N only.", tagp + '/readable').upper()
                g = lm.run_many(rd, pick, 16); r['readable'] = dict(n=len(g), yes=round(sum(x == 'Y' for x in g) / max(len(g), 1), 4))
            # cost
            c = dict(calls=0, tokens_in=0, tokens_out=0, usd=0.0, seconds=0.0, wall=0.0, model=None); chain = [arm]
            while chain[-1] in arms.ARMS:                                  # an arm built on another arm pays for that arm's calls too
                cf = arms.ARMS[chain[-1]]; nxt = cf.get('base') or (cf.get('fine') if lv == 'fine' and cf.get('fine') in arms.ARMS else None)
                if not nxt: break
                chain.append(nxt)
            for tag, b in led.items():
                if any(tag in (f'{tagp}/{x}/{lv}', f'{tagp}/{x}/{lv}-single', f'{tagp}/{x}/topdown-{lv}', f'{tagp}/{x}/repair-test-{lv}', f'{tagp}/{x}/repair-fix-{lv}') for x in chain):
                    for k in ('calls', 'tokens_in', 'tokens_out', 'usd', 'seconds'): c[k] += b[k]
                    c['wall'] += b['last'] - b['first']; c['model'] = b['model'] if c['model'] in (None, b['model']) else 'mixed'
            if c['calls']:
                k = 1000 / len(N); r['cost'] = dict(model=c['model'], calls=c['calls'], per_1000_nodes=dict(calls=round(c['calls'] * k), tokens_in=round(c['tokens_in'] * k), tokens_out=round(c['tokens_out'] * k), usd=round(c['usd'] * k, 4), call_seconds=round(c['seconds'] * k)))
            A[lv] = r
        out['arms'][arm] = A; print(arm, {lv: (A[lv].get('judge_name', {}).get('accuracy'), A[lv]['chars_median'], A[lv]['dup_sibling_exact']) for lv in A}, flush=True)
    # stability
    S = Judge(R, 'stability')
    for base, alt in (('B2', 'B2s2'), ('B2q7', 'B2q7s2'), ('B2q32', 'B2q32s2')):
        x, y = R.load(base, 'fine'), R.load(alt, 'fine'); ids = [i for i in y if i in x]
        if not ids: continue

        def one(i):
            u, v = x[i]['name'], y[i]['name']
            if u.lower() == v.lower(): return 'Y'
            return S.ask([u, v], f"Two signs were written for the same region of a map of {corpus}:\nA. {u}\nB. {v}\nWould a visitor expect the same content behind both (same subject, perhaps worded differently)? Reply Y or N only.", tagp + '/stability').upper()
        g = lm.run_many(one, ids, 16)
        out['stability'][base] = dict(n=len(ids), identical=round(sum(x[i]['name'].lower() == y[i]['name'].lower() for i in ids) / len(ids), 4), same_meaning=round(sum(v == 'Y' for v in g) / len(ids), 4),
                                      same_word_set=round(sum(near(toks(x[i]['name']), toks(y[i]['name'])) for i in ids) / len(ids), 4))
    (R.out / 'scores.json').write_text(json.dumps(out, indent=1)); print(json.dumps(out['stability'])); lm.summary()


if __name__ == '__main__':
    main()
