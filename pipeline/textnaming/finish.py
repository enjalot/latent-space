"""Step 5: turn one arm's names on a run into the deliverable: a sign-length fix, then names.<level>.json + README.

  finish.py --dataset openalex --run full --arm B3mix

Sign-length fix: any name over 3 words or 24 characters is sent back (20 per call, hosted model) to be shortened; a reply
that still breaks the limit is dropped and the original kept (and counted in the README).
Writes /data2/hunt-lab/text/naming/<dataset>/final/{names.fine.json, names.sub.json, names.top.json, README.md, summary.json}
"""
import argparse, json, time

import arms, data, lm


def too_long(s):
    return len(s) > 24 or len([w for w in s.split() if w != '&']) > 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dataset', required=True); ap.add_argument('--run', default='full'); ap.add_argument('--arm', required=True); ap.add_argument('--no-fix', action='store_true'); ap.add_argument('--note', default='')
    a = ap.parse_args(); R = arms.Run(a.dataset, a.run); out = data.NAMING / a.dataset / 'final'; out.mkdir(parents=True, exist_ok=True); tag = f'{a.dataset}/{a.run}/{a.arm}/shorten'
    stats = {}; models = sorted({b['model'] for t, b in lm.summary()['by_tag'].items() if t.startswith(f'{a.dataset}/{a.run}/')})
    for lv in data.LEVELS:
        N = R.load(a.arm, lv); long_ids = [i for i, r in N.items() if too_long(r['name'])]; fixed = 0
        if long_ids and not a.no_fix:
            def one(ids):
                p = ("These signs are too long for their boards. Shorten each to at most 3 words and at most 24 characters, keeping its meaning (drop filler words, use & for 'and'; never abbreviate into initials).\n"
                     + '\n'.join(f"{i}: \"{N[i]['name']}\" ({N[i]['long'][:90]})" for i in ids) + '\nReply with only JSON: {"<id>": "<short sign>", ...}')
                return ids, lm.ask('haiku', p, tag, max_tokens=30 * len(ids) + 60, nodes=len(ids))
            for ids, j in lm.run_many(one, [long_ids[k:k + 20] for k in range(0, len(long_ids), 20)], 8):
                for i in ids:
                    v = j.get(str(i)) if isinstance(j, dict) else None
                    if isinstance(v, str) and v.strip() and not too_long(v.strip()): N[i]['was_long'] = N[i]['name']; N[i]['name'] = ' '.join(v.split()); fixed += 1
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
