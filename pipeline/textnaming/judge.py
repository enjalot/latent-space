"""Step 3: the discrimination test. A held-out item of node X is shown with the names of X and its 4 nearest nodes of
the same level (shuffled); the judge picks one. Accuracy against the 20% chance line, on the fixed panel of prep.py.

  judge.py --dataset openalex --run sub12 --arm B1 [--field name|long|both|kw] [--levels fine,sub,top]

The judge is MODELS['judge'] (a different vendor from the namer, temperature 0). It never sees which arm it is scoring.
Answers are cached by (row, the five strings shown), so arms that share names at a level are not paid for twice.
A node the arm failed to name counts as a wrong answer.
Writes /data2/hunt-lab/text/naming/<dataset>/runs/<run>/<arm>/judge.<field>.json
"""
import argparse, hashlib, json, threading

import arms, data, lm

LET = 'ABCDE'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dataset', required=True); ap.add_argument('--run', required=True); ap.add_argument('--arm', required=True)
    ap.add_argument('--field', default='name'); ap.add_argument('--levels', default='fine,sub,top'); ap.add_argument('--parallel', type=int, default=16); ap.add_argument('--model', default='judge')
    a = ap.parse_args(); R = arms.Run(a.dataset, a.run); P = json.loads((data.NAMING / a.dataset / 'packs' / a.run / 'panel.json').read_text())
    cache_p = R.out / f'judge-cache.{a.model}.jsonl'; cache = {}; lock = threading.Lock()
    if cache_p.exists():
        for line in cache_p.open():
            try: r = json.loads(line); cache[r['k']] = r['a']
            except Exception: pass
    fh = cache_p.open('a'); out = {}; what = {'openalex': 'paper title', 'wikipedia': 'passage of a Wikipedia article'}[a.dataset]
    for lv in a.levels.split(','):
        names = R.load(a.arm, lv)
        if not names: continue
        named = set(names)
        if any(i['node'] not in named for i in P[lv]) and len(named) < 0.9 * len({i['node'] for i in P[lv]}):          # an arm run on part of the nodes: score that part only
            items = [i for i in P[lv] if all(o in named for o in i['options'])]
        else: items = P[lv]

        def text(i):
            n = names.get(i)
            if not n: return None
            if a.field == 'kw': return f"{n['name']} ({', '.join(n.get('keywords', [])[:4])})"          # the sign with a small second line of key terms
            return n['name'] if a.field == 'name' else n['long'] if a.field == 'long' else f"{n['name']}: {n['long']}"

        def one(it):
            opts = [text(o) for o in it['options']]
            if opts[it['options'].index(it['node'])] is None: return dict(ok=False, missing=True)
            opts = [o or '(unnamed)' for o in opts]; item = data.show(R.T[str(it['row'])], 400)
            key = hashlib.md5(json.dumps([it['row'], opts]).encode()).hexdigest()
            if key in cache: ans = cache[key]
            else:
                prompt = (f"Here is a {what} from a large map of documents:\n\n\"{item}\"\n\nThe map is divided into regions, each with a sign. Which sign is this item most likely filed under?\n"
                          + '\n'.join(f"{LET[k]}. {o}" for k, o in enumerate(opts)) + "\n\nReply with one letter only.")
                ans = (lm.ask(a.model, prompt, f'{a.dataset}/{a.run}/judge', max_tokens=3, temperature=0, want_json=False) or '').strip()[:1].upper()
                if ans in list(LET):                               # a failed call is not remembered: the next run asks again
                    with lock: cache[key] = ans; fh.write(json.dumps(dict(k=key, a=ans)) + '\n')
            return dict(ok=ans == LET[it['options'].index(it['node'])], ans=ans)
        res = lm.run_many(one, items, a.parallel); fh.flush(); n = len(res); ok = sum(r['ok'] for r in res); p = ok / max(n, 1)
        out[lv] = dict(n=n, correct=ok, accuracy=round(p, 4), se=round((p * (1 - p) / max(n, 1)) ** .5, 4), missing=sum(1 for r in res if r.get('missing')), invalid=sum(1 for r in res if not r.get('missing') and r.get('ans') not in list(LET)))
        print(a.arm, a.field, lv, out[lv], f'spent ${lm.spent():.3f}', flush=True)
    p = R.out / a.arm / (f'judge.{a.field}.json' if a.model == 'judge' else f'judge.{a.field}.{a.model}.json')
    old = json.loads(p.read_text()) if p.exists() else {}; old.update(out); p.write_text(json.dumps(old, indent=1)); lm.summary()      # levels not judged this time keep their earlier result


if __name__ == '__main__':
    main()
