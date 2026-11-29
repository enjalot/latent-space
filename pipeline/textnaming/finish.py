"""Step 5: turn one arm's names on a run into the deliverable: a sign-length fix, then names.<level>.json + README.

  finish.py --dataset openalex --run full --arm B3mix

Sign-length fix: any name over 3 words or 24 characters is sent back (15 per call, hosted model, each with its current
length spelled out) to be shortened, up to three rounds; a reply that still breaks the limit is dropped and the name kept
(and counted in the README).
Writes /data2/hunt-lab/text/naming/<dataset>/final/{names.fine.json, names.sub.json, names.top.json, README.md, summary.json}
"""
import argparse, json, time

import arms, data, lm


def too_long(s):
    return len(s) > 24 or len([w for w in s.split() if w != '&']) > 3


def shorten(N, ids, tag, lv, rounds=3):
    """The model cannot count characters: say how long each sign is, check the reply, ask again (up to `rounds`). Returns how many were fixed."""
    todo = list(ids); fixed = 0
    for rnd in range(rounds):
        if not todo: break

        def one(ids):
            why = lambda s: f"{len(s)} characters" + (f", {len([w for w in s.split() if w != '&'])} words" if len([w for w in s.split() if w != '&']) > 3 else '')
            p = ("Each sign below is too long for its board: the limit is 24 characters including spaces, and 3 words ('&' does not count as a word). After each sign is its length now.\n"
                 "Rewrite each one shorter: use a shorter synonym, drop the least informative word, or cut to two words. Keep the subject recognisable; no initials or clipped words.\n"
                 + '\n'.join(f"{i}: \"{N[i]['name']}\" = {why(N[i]['name'])} ({N[i]['long'][:80]})" for i in ids) + '\nReply with only JSON: {"<id>": "<sign of at most 24 characters>", ...}')
            return ids, lm.ask('haiku', p, tag, max_tokens=30 * len(ids) + 60, nodes=len(ids))
        for ids_, j in lm.run_many(one, [todo[k:k + 15] for k in range(0, len(todo), 15)], 8):
            for i in ids_:
                v = j.get(str(i)) if isinstance(j, dict) else None
                if isinstance(v, str) and v.strip() and not too_long(v.strip()): N[i]['was_long'] = N[i]['name']; N[i]['name'] = ' '.join(v.split()); fixed += 1
        todo = [i for i in todo if too_long(N[i]['name'])]; print(lv, 'shorten round', rnd + 1, 'left', len(todo), f'spent ${lm.spent():.3f}', flush=True)
    return fixed


def dedupe_top(R, N, tag):
    """Containers are seen side by side: no two may carry the same sign, neighbours or not. Renames in place; returns how many."""
    by = {}; k = 0
    for i, r in N.items(): by.setdefault(r['name'].lower(), []).append(i)
    for nm, ids in by.items():
        if len(ids) < 2: continue
        p = (f'These {len(ids)} different large regions of a map all got the sign "{N[ids[0]]["name"]}". Give each a distinct sign of at most 3 words and 24 characters that says how it differs from the others.\n'
             + '\n'.join(f"{i}: {N[i]['long']} [key terms: {', '.join(R.by['top'][i]['terms'][:6])}]" for i in ids) + '\nReply with only JSON: {"<id>": "<sign>", ...}')
        j = lm.ask('haiku', p, tag + '-dedupe', max_tokens=200, nodes=len(ids))
        for i in ids:
            v = j.get(str(i)) if isinstance(j, dict) else None
            if isinstance(v, str) and v.strip(): N[i]['was_duplicate'] = N[i]['name']; N[i]['name'] = ' '.join(v.split()); k += 1; print('top duplicate', i, N[i]['was_duplicate'], '->', N[i]['name'], flush=True)
    return k


def only_dedupe(a):
    """Apply the container duplicate fix to an already delivered run (no other step is repeated)."""
    R = arms.Run(a.dataset, a.run); N = R.load('FINAL', 'top'); p = data.NAMING / a.dataset / 'final' / 'names.top.json'; F = json.loads(p.read_text())
    tag = f'{a.dataset}/{a.run}/{a.arm}/shorten'; k = dedupe_top(R, N, tag) + shorten(N, [i for i, r in N.items() if r.get('was_duplicate') and too_long(r['name'])], tag, 'top')
    if k:
        for g in F['groups']: g['name'] = N[g['id']]['name']
        R.save('FINAL', 'top', N); p.write_text(json.dumps(F, ensure_ascii=False, indent=0))


def only_fill(a):
    """Fine nodes the chosen arm left unnamed (a reply that never parsed) take the fine-level arm's name once that arm has been
    rerun for them; they miss the top-down pass and are marked `late`."""
    R = arms.Run(a.dataset, a.run); N = R.load('FINAL', 'fine'); src = R.load(a.fill_from, 'fine'); p = data.NAMING / a.dataset / 'final' / 'names.fine.json'; F = json.loads(p.read_text()); add = []
    for n in R.N['levels']['fine']:
        if n['id'] not in N and n['id'] in src:
            r = dict(src[n['id']]); r['late'] = True; N[n['id']] = r
            add.append(dict(id=n['id'], parent=n['parent'], count=n['size'], name=r['name'], long=r['long'], description=r['long'], keywords=r['keywords'] or n['terms'][:5], icon_hint=r['icon_hint'], terms=n['terms'][:8], neighbours=n['nb']))
    shorten(N, [g['id'] for g in add if too_long(N[g['id']]['name'])], f'{a.dataset}/{a.run}/{a.arm}/shorten', 'fine')
    for g in add: g['name'] = N[g['id']]['name']
    F['groups'] = sorted(F['groups'] + add, key=lambda g: g['id']); R.save('FINAL', 'fine', N); p.write_text(json.dumps(F, ensure_ascii=False, indent=0))
    print('filled', len(add), 'fine nodes; named now', len(F['groups']), 'of', len(R.N['levels']['fine']), [g['name'] for g in add])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dataset', required=True); ap.add_argument('--run', default='full'); ap.add_argument('--arm', required=True); ap.add_argument('--no-fix', action='store_true'); ap.add_argument('--note', default=''); ap.add_argument('--only-dedupe', action='store_true'); ap.add_argument('--only-fill', action='store_true'); ap.add_argument('--fill-from', default='B2q7')
    a = ap.parse_args()
    if a.only_dedupe: return only_dedupe(a)
    if a.only_fill: return only_fill(a)
    R = arms.Run(a.dataset, a.run); out = data.NAMING / a.dataset / 'final'; out.mkdir(parents=True, exist_ok=True); tag = f'{a.dataset}/{a.run}/{a.arm}/shorten'
    stats = {}; models = sorted({b['model'] for t, b in lm.summary()['by_tag'].items() if t.startswith(f'{a.dataset}/{a.run}/')})
    for lv in data.LEVELS:
        N = R.load(a.arm, lv); long_ids = [i for i, r in N.items() if too_long(r['name'])]; fixed = 0 if a.no_fix else shorten(N, long_ids, tag, lv)
        if lv == 'top' and not a.no_fix and dedupe_top(R, N, tag): shorten(N, [i for i, r in N.items() if r.get('was_duplicate') and too_long(r['name'])], tag, lv)
        R.save('FINAL', lv, N)                                  # so judge.py / score.py can score exactly what was delivered
        nodes = R.N['levels'][lv]; left = sum(1 for r in N.values() if too_long(r['name']))
        groups = [dict(id=n['id'], parent=n['parent'], count=n['size'], name=N[n['id']]['name'], long=N[n['id']]['long'], description=N[n['id']]['long'], keywords=N[n['id']]['keywords'] or n['terms'][:5],
                       icon_hint=N[n['id']]['icon_hint'], terms=n['terms'][:8], neighbours=n['nb']) for n in nodes if n['id'] in N]
        stats[lv] = dict(nodes=len(nodes), named=len(groups), too_long_before=len(long_ids), shortened=fixed, too_long_left=left)
        (out / f'names.{lv}.json').write_text(json.dumps(dict(dataset=a.dataset, level=lv, labels=f'/data2/hunt-lab/text/worlds/{a.dataset}/hierarchy ({lv} ids)', arm=a.arm, models=models,
                                                             made=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), groups=groups), ensure_ascii=False, indent=0))
        print(lv, stats[lv], flush=True)
    note = a.note or f"arm {a.arm} over every node of the {a.dataset} hierarchy"
    (out / 'summary.json').write_text(json.dumps(dict(dataset=a.dataset, arm=a.arm, run=a.run, levels=stats, note=note + '; ' + ', '.join(f"{lv}: {s['named']:,} of {s['nodes']:,} named" for lv, s in stats.items())), indent=1))
    (out / 'README.md').write_text(f"""# Final names: {a.dataset}

Made {time.strftime('%Y-%m-%d')} by `gsv:~/code/latent-hunt-lab-text/pipeline/textnaming/` (`prep.py` -> `arms.py --arm {a.arm}` -> `finish.py`), run `{a.run}`.
{note}. Models: {', '.join(models)}. Method and scores: `studies/text/naming/README.md` in the repo.

| file | nodes named | of | signs over the limit before the fix | shortened | still over |
| --- | ---: | ---: | ---: | ---: | ---: |
""" + ''.join(f"| `names.{lv}.json` | {s['named']:,} | {s['nodes']:,} | {s['too_long_before']:,} | {s['shortened']:,} | {s['too_long_left']:,} |\n" for lv, s in stats.items()) + """
Ids are the worlds track's hierarchy ids (`/data2/hunt-lab/text/worlds/<dataset>/hierarchy/`, levels `fine` -> `sub` -> `top`).

Each file: `{ dataset, level, labels, arm, models, made, groups: [...] }`, the image pipeline's `names.json` shape. One group:

| key | what |
| --- | --- |
| `id`, `parent` | node id at this level; id of its parent one level up (`null` at `top`) |
| `count` | rows in the node |
| `name` | the sign: at most 3 words and 24 characters (the table above counts the exceptions) |
| `long`, `description` | one line saying what is in the node (same text under both keys; `description` is the image pipeline's key) |
| `keywords` | about 5 key terms from the model |
| `icon_hint` | 2 or 3 concrete, drawable nouns for an icon picker |
| `terms` | class TF-IDF key terms of the node (no model) |
| `neighbours` | the 5 nearest nodes of the same level by centred mean vector |
""")
    lm.summary(); print('wrote', out)


if __name__ == '__main__':
    main()
