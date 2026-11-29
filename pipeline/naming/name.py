"""Step 3 of naming: a language model names each group from its description and its neighbours' descriptions,
then exact duplicates are renamed against each other. Writes names.json. See README.md."""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse, json, re
from pathlib import Path
from llm import complete, DEFAULT_MODEL

OUT = CFG.naming


def brief(c):
    return f"{c.get('common', '')} Subjects: {', '.join(c.get('subjects', []))}. Medium: {c.get('medium', '')}. Distinctive: {c.get('distinctive', '')}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', required=True); ap.add_argument('--provider', default='openrouter'); ap.add_argument('--model', default=None)
    ap.add_argument('--captions', default='', help='which captions to name from: captions/<tag>/'); ap.add_argument('--tag', default='', help='write names.<tag>.json')
    ap.add_argument('--parallel', type=int, default=6)
    a = ap.parse_args()
    import time
    from concurrent.futures import ThreadPoolExecutor
    from llm import LAST
    run = OUT / a.run; S = json.loads((run / 'samples.json').read_text()); cdir = run / 'captions' / a.captions if a.captions else run / 'captions'
    cap = {}; capmodel = None
    for g in S['groups']:
        p = cdir / f"{g['id']}.json"
        if p.exists(): j = json.loads(p.read_text()); cap[g['id']] = j['caption']; capmodel = j['model']
    groups = [g for g in S['groups'] if g['id'] in cap]; model = a.model or DEFAULT_MODEL[a.provider]
    stats = dict(cost=0.0, seconds=[]); names = {}

    def call(prompt):
        t = time.time(); text, _, _ = complete(a.provider, model, prompt); m = re.search(r'\{.*\}', text, re.S)
        stats['seconds'].append(time.time() - t); stats['cost'] += LAST.cost or 0
        return json.loads(m.group(0)) if m else {}

    def one(g):
        near = [n for n in g['neighbours'] if n['id'] in cap]
        prompt = ("You are naming one group of images in a large collection so that a person flying through a map of the collection can tell the groups apart.\n\n"
                  f"THE GROUP ({g['count']} images): {brief(cap[g['id']])}\n\nITS NEAREST NEIGHBOUR GROUPS (do not name these; they are here so the name can tell this group apart from them):\n"
                  + '\n'.join(f"- {brief(cap[n['id']])}" for n in near)
                  + "\n\nGive the group a name of 2 to 4 words. The name must say what is specific to this group compared with its neighbours: if they all share a medium or a subject, "
                    "leave that out and name the difference. Use plain words for what is depicted; no quotation marks, no 'collection of', no 'various'.\n"
                    'Reply with only JSON: {"name": "...", "description": "one sentence a visitor would find useful"}')
        try: return g['id'], call(prompt)
        except Exception as e: print('group', g['id'], 'failed:', type(e).__name__, str(e)[:160], flush=True); return g['id'], {}

    t0 = time.time()
    with ThreadPoolExecutor(a.parallel) as ex:
        for gid, v in ex.map(one, groups): names[gid] = v
    # groups that ended up with the same name are renamed together, seeing each other
    by = {}
    for gid, v in names.items(): by.setdefault((v.get('name') or '').strip().lower(), []).append(gid)
    for name, gids in by.items():
        if len(gids) < 2 or not name: continue
        prompt = (f'These {len(gids)} different groups of images were all named "{name}". Give each a distinct name of 2 to 4 words that says how it differs from the others.\n\n'
                  + '\n'.join(f"GROUP {gid}: {brief(cap[gid])}" for gid in gids) + '\n\nReply with only JSON: {"<group id>": "<name>", ...}')
        new = call(prompt)
        for gid in gids:
            if str(gid) in new: names[gid]['name'] = new[str(gid)]; names[gid]['renamed'] = True
    sec = sorted(stats['seconds'])
    out = dict(dataset=S['dataset'], labels=S['labels'], models=dict(caption=capmodel, name=model, provider=a.provider),
               cost=round(stats['cost'], 5), wallSeconds=round(time.time() - t0, 1), medianSeconds=round(sec[len(sec) // 2], 2) if sec else None,
               groups=[dict(id=g['id'], count=g['count'], name=names.get(g['id'], {}).get('name'), description=names.get(g['id'], {}).get('description'),
                            renamed=names.get(g['id'], {}).get('renamed', False), caption=cap.get(g['id']), rows=g['rows'], neighbours=[n['id'] for n in g['neighbours']]) for g in groups])
    (run / (f'names.{a.tag}.json' if a.tag else 'names.json')).write_text(json.dumps(out, indent=1))
    print(model, 'on', capmodel, 'captions: named', sum(1 for g in out['groups'] if g['name']), 'of', len(groups), '· distinct', len({g['name'] for g in out['groups'] if g['name']}),
          '· wall %.0f s · median %.1f s · cost $%.4f' % (out['wallSeconds'], out['medianSeconds'] or 0, out['cost']))


if __name__ == '__main__':
    main()
