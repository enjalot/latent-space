"""Step 2 of naming: a vision model describes each group's contact sheet. Resumable: one JSON per group. See README.md."""
import argparse, json, re
from pathlib import Path
from llm import complete, DEFAULT_MODEL

OUT = Path('/data2/hunt-lab/naming')
PROMPT = """This is a contact sheet of 12 images that a clustering algorithm put in one group.
The top two rows are the 8 most typical images of the group. The bottom row is 4 images drawn at random from the rest of it.

Describe the group, not the individual images. Reply with only a JSON object:
{"common": "one or two sentences on what the typical images share: subject, and how they are made or presented",
 "subjects": ["up to 6 short noun phrases for what is depicted"],
 "medium": "the kind of image, e.g. wood engraving, photograph, map, printed text, ornament",
 "distinctive": "what would tell this group apart from other groups of similar material",
 "spread": "does the bottom row fit the top rows? one short sentence"}
Say only what you can see. If the images share little, say so in "common"."""


def parse(text):
    m = re.search(r'\{.*\}', text, re.S)
    return json.loads(m.group(0)) if m else {'common': text.strip()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', required=True); ap.add_argument('--provider', default='openai'); ap.add_argument('--model', default=None); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()
    run = OUT / a.run; (run / 'captions').mkdir(exist_ok=True)
    groups = json.loads((run / 'samples.json').read_text())['groups']
    done = 0; tin = tout = 0
    for g in groups[:a.limit or None]:
        out = run / 'captions' / f"{g['id']}.json"
        if out.exists(): continue
        try:
            text, i, o = complete(a.provider, a.model, PROMPT, (run / 'sheets' / f"{g['id']}.jpg").read_bytes())
        except Exception as e:                       # one bad group must not stop the run; rerun to retry it
            print('group', g['id'], 'failed:', type(e).__name__, str(e)[:160]); continue
        if not text: print('group', g['id'], 'no reply'); continue
        out.write_text(json.dumps(dict(id=g['id'], provider=a.provider, model=a.model or DEFAULT_MODEL[a.provider], caption=parse(text), usage=dict(input=i, output=o)), indent=1))
        tin += i; tout += o; done += 1
        if done % 25 == 0: print(done, 'captioned', flush=True)
    print('captioned', done, 'groups; tokens in', tin, 'out', tout)


if __name__ == '__main__':
    main()
