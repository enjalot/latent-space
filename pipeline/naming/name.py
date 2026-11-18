"""Step 3 of naming: a language model names each group from its description and its neighbours' descriptions,
then exact duplicates are renamed against each other. Writes names.json. See README.md."""
import argparse, json, re
from pathlib import Path
from llm import complete, DEFAULT_MODEL

OUT = Path('/data2/hunt-lab/naming')


def ask(provider, model, prompt):
    text, _, _ = complete(provider, model, prompt); m = re.search(r'\{.*\}', text, re.S)
    return json.loads(m.group(0)) if m else {}


def brief(c):
    return f"{c.get('common', '')} Subjects: {', '.join(c.get('subjects', []))}. Medium: {c.get('medium', '')}. Distinctive: {c.get('distinctive', '')}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', required=True); ap.add_argument('--provider', default='openai'); ap.add_argument('--model', default=None); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()
    run = OUT / a.run; S = json.loads((run / 'samples.json').read_text()); groups = S['groups']
    cap = {}
    for g in groups:
        p = run / 'captions' / f"{g['id']}.json"
        if p.exists(): cap[g['id']] = json.loads(p.read_text())['caption']
    names = {}; groups = groups[:a.limit or None]
    part = run / 'names.partial.json'
    if part.exists(): names = {int(k): v for k, v in json.loads(part.read_text()).items()}
    for g in groups:
        if g['id'] not in cap or g['id'] in names: continue
        near = [n for n in g['neighbours'] if n['id'] in cap]
        prompt = ("You are naming one group of images in a large collection so that a person flying through a map of the collection can tell the groups apart.\n\n"
                  f"THE GROUP ({g['count']} images): {brief(cap[g['id']])}\n\nITS NEAREST NEIGHBOUR GROUPS (do not name these; they are here so the name can tell this group apart from them):\n"
                  + '\n'.join(f"- {brief(cap[n['id']])}" for n in near)
                  + "\n\nGive the group a name of 2 to 4 words. The name must say what is specific to this group compared with its neighbours: if they all share a medium or a subject, "
                    "leave that out and name the difference. Use plain words for what is depicted; no quotation marks, no 'collection of', no 'various'.\n"
                    'Reply with only JSON: {"name": "...", "description": "one sentence a visitor would find useful"}')
        names[g['id']] = ask(a.provider, a.model, prompt)
        if len(names) % 25 == 0: part.write_text(json.dumps(names)); print(len(names), 'named', flush=True)
    part.write_text(json.dumps(names))
    # groups that ended up with the same name are renamed together, seeing each other
    by = {}
    for gid, v in names.items(): by.setdefault((v.get('name') or '').strip().lower(), []).append(gid)
    for name, gids in by.items():
        if len(gids) < 2 or not name: continue
        prompt = (f'These {len(gids)} different groups of images were all named "{name}". Give each a distinct name of 2 to 4 words that says how it differs from the others.\n\n'
                  + '\n'.join(f"GROUP {gid}: {brief(cap[gid])}" for gid in gids) + '\n\nReply with only JSON: {"<group id>": "<name>", ...}')
        new = ask(a.provider, a.model, prompt)
        for gid in gids:
            if str(gid) in new: names[gid]['name'] = new[str(gid)]; names[gid]['renamed'] = True
    out = dict(dataset=S['dataset'], labels=S['labels'], models=dict(caption=json.loads((run / 'captions' / f"{groups[0]['id']}.json").read_text())['model'] if cap else None, name=a.model or DEFAULT_MODEL[a.provider], provider=a.provider),
               groups=[dict(id=g['id'], count=g['count'], name=names.get(g['id'], {}).get('name'), description=names.get(g['id'], {}).get('description'),
                            caption=cap.get(g['id']), rows=g['rows'], neighbours=[n['id'] for n in g['neighbours']]) for g in groups])
    (run / 'names.json').write_text(json.dumps(out, indent=1))
    print('named', sum(1 for g in out['groups'] if g['name']), 'of', len(groups), '· distinct names', len({g['name'] for g in out['groups'] if g['name']}))


if __name__ == '__main__':
    main()
