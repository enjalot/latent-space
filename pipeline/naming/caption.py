"""Step 2 of naming: a vision model describes each group's contact sheet. Resumable: one JSON per group. See README.md."""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse, json, re
from pathlib import Path
from llm import complete, DEFAULT_MODEL

OUT = CFG.naming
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
    ap.add_argument('--run', required=True); ap.add_argument('--provider', default='openrouter'); ap.add_argument('--model', default=None)
    ap.add_argument('--tag', default='', help='keep this model\'s captions apart: captions/<tag>/'); ap.add_argument('--ids', default='', help='comma-separated group ids (default all)')
    ap.add_argument('--parallel', type=int, default=6)
    a = ap.parse_args()
    import time
    from concurrent.futures import ThreadPoolExecutor
    from llm import LAST
    run = OUT / a.run; cdir = run / 'captions' / a.tag if a.tag else run / 'captions'; cdir.mkdir(parents=True, exist_ok=True)
    groups = json.loads((run / 'samples.json').read_text())['groups']; want = {int(x) for x in a.ids.split(',') if x}
    todo = [g for g in groups if (not want or g['id'] in want) and not (cdir / f"{g['id']}.json").exists()]
    model = a.model or DEFAULT_MODEL[a.provider]

    def one(g):
        t = time.time()
        try:
            text, i, o = complete(a.provider, model, PROMPT, (run / 'sheets' / f"{g['id']}.jpg").read_bytes())
        except Exception as e:                       # one bad group must not stop the run; rerun to retry it
            return f"group {g['id']} failed: {type(e).__name__} {str(e)[:160]}"
        if not text: return f"group {g['id']} no reply"
        (cdir / f"{g['id']}.json").write_text(json.dumps(dict(id=g['id'], provider=a.provider, model=model, caption=parse(text), seconds=round(time.time() - t, 2),
                                                             cost=LAST.cost, usage=dict(input=i, output=o)), indent=1))
        return None

    t0 = time.time()
    with ThreadPoolExecutor(a.parallel) as ex:
        for msg in ex.map(one, todo):
            if msg: print(msg, flush=True)
    recs = [json.loads((cdir / f"{g['id']}.json").read_text()) for g in todo if (cdir / f"{g['id']}.json").exists()]
    print(model, 'captioned', len(recs), 'of', len(todo), '· wall %.0f s · median %.1f s per call · cost $%.4f · tokens in %d out %d' % (
        time.time() - t0, sorted(r['seconds'] for r in recs)[len(recs) // 2] if recs else 0, sum(r['cost'] or 0 for r in recs), sum(r['usage']['input'] for r in recs), sum(r['usage']['output'] for r in recs)))


if __name__ == '__main__':
    main()
