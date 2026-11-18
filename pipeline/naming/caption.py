"""Step 2 of naming: a vision model describes each group's contact sheet. Resumable: one JSON per group. See README.md."""
import argparse, base64, json, re
from pathlib import Path
import anthropic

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
    ap.add_argument('--run', required=True); ap.add_argument('--model', default='claude-haiku-5-5'); ap.add_argument('--limit', type=int, default=0)
    a = ap.parse_args()
    run = OUT / a.run; (run / 'captions').mkdir(exist_ok=True)
    groups = json.loads((run / 'samples.json').read_text())['groups']
    client = anthropic.Anthropic()                      # ANTHROPIC_API_KEY, or an `ant auth login` profile
    done = 0; tin = tout = 0
    for g in groups[:a.limit or None]:
        out = run / 'captions' / f"{g['id']}.json"
        if out.exists(): continue
        data = base64.standard_b64encode((run / 'sheets' / f"{g['id']}.jpg").read_bytes()).decode()
        try:
            r = client.messages.create(model=a.model, max_tokens=1500, messages=[{'role': 'user', 'content': [
                {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': data}}, {'type': 'text', 'text': PROMPT}]}])
        except anthropic.RateLimitError:
            raise
        except anthropic.APIStatusError as e:
            print('group', g['id'], 'failed:', e.status_code, e.message); continue
        if r.stop_reason == 'refusal':
            print('group', g['id'], 'declined'); continue
        text = ''.join(b.text for b in r.content if b.type == 'text')
        out.write_text(json.dumps(dict(id=g['id'], model=a.model, caption=parse(text), usage=dict(input=r.usage.input_tokens, output=r.usage.output_tokens)), indent=1))
        tin += r.usage.input_tokens; tout += r.usage.output_tokens; done += 1
        if done % 25 == 0: print(done, 'captioned', flush=True)
    print('captioned', done, 'groups; tokens in', tin, 'out', tout)


if __name__ == '__main__':
    main()
