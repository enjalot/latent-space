"""Every language-model call of the icons track goes through call(): OpenRouter Haiku via pipeline/naming/llm.py,
answers cached by prompt (a rerun costs nothing), every call logged with its token counts, and a hard stop before the
budget is passed.

  <icons>/llm/calls.jsonl   one line per paid call: tag, tokens in / out, dollars
  <icons>/llm/cost.json     running total and the split by tag
  <icons>/llm/cache/        answers by prompt hash
(<icons>: `icons` in configs/text.toml)
"""
import hashlib, json, os, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'naming'))
import llm  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

DIR = S.icons / 'llm'; CAP = 4.0; STOP_AT = 3.95; MODEL = 'anthropic/claude-haiku-5.5'
PRICE_IN, PRICE_OUT = 1.0e-6, 5.0e-6   # only used if the provider does not report a cost
_lock = threading.Lock()


class OverBudget(RuntimeError): pass


def spent():
    """Totals recomputed from calls.jsonl (appended one line per paid call, so two processes cannot lose each other's spend)."""
    s = dict(total_usd=0.0, calls=0, tokens_in=0, tokens_out=0, by_tag={}, cap_usd=CAP, model=MODEL); p = DIR / 'calls.jsonl'
    for line in p.read_text().splitlines() if p.exists() else []:
        c = json.loads(line); s['total_usd'] += c['usd']; s['calls'] += 1; s['tokens_in'] += c['tokens_in']; s['tokens_out'] += c['tokens_out']
        t = s['by_tag'].setdefault(c['tag'], dict(usd=0.0, calls=0, tokens_in=0, tokens_out=0)); t['usd'] = round(t['usd'] + c['usd'], 6); t['calls'] += 1; t['tokens_in'] += c['tokens_in']; t['tokens_out'] += c['tokens_out']
    s['total_usd'] = round(s['total_usd'], 6); return s


def call(tag, prompt, max_tokens=4000, image=None):
    (DIR / 'cache').mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256((MODEL + '\n' + prompt).encode() + (image or b'')).hexdigest()[:24]; cp = DIR / 'cache' / f'{key}.json'
    if cp.exists(): return json.loads(cp.read_text())['reply']
    with _lock:
        if spent()['total_usd'] >= STOP_AT: raise OverBudget(f"spent {spent()['total_usd']:.3f} of {CAP}")
    for attempt in range(4):
        try:
            reply, tin, tout = llm.complete('openrouter', MODEL, prompt, image_jpeg=image, max_tokens=max_tokens); break
        except Exception as e:  # network or rate limit: wait and retry
            if attempt == 3: raise
            time.sleep(3 * (attempt + 1))
    cost = getattr(llm.LAST, 'cost', None); cost = float(cost) if cost is not None else tin * PRICE_IN + tout * PRICE_OUT
    with _lock:
        with open(DIR / 'calls.jsonl', 'a') as f: f.write(json.dumps(dict(t=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), tag=tag, key=key, tokens_in=tin, tokens_out=tout, usd=round(cost, 6))) + '\n')
        (DIR / 'cost.json').write_text(json.dumps(spent(), indent=1))
    if reply.strip(): cp.write_text(json.dumps(dict(tag=tag, prompt=prompt, reply=reply)))   # an empty answer (the model ran out of tokens while thinking) is not kept
    return reply


def many(tag, prompts, max_tokens=4000, threads=int(os.environ.get('ICON_LLM_THREADS', 6))):
    """Run prompts in parallel, keeping order. Stops cleanly (returns None for the rest) when the budget is reached."""
    from concurrent.futures import ThreadPoolExecutor
    def one(p):
        try: return call(tag, p, max_tokens)
        except OverBudget as e:
            print('BUDGET STOP', e, file=sys.stderr); return None
    with ThreadPoolExecutor(threads) as ex: return list(ex.map(one, prompts))
