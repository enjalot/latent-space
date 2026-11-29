"""Language-model calls for the text naming study, with a cost ledger and a hard spend stop.

  ask(model_key, prompt, tag, ...) -> parsed JSON dict (or raw text with json=False)
  run_many(fn, items, parallel)    -> results in order, on a thread pool

Models (MODELS below): 'haiku' is the hosted namer, 'judge' the hosted judge (a different vendor, temperature 0),
'q7' / 'q32' are the local qwen2.5 models through the ollama service at `ollama_url` (configs/text.toml).
The OpenRouter key comes from pipeline/naming/llm.py's reader (environment or its .env file); it is never printed.

Every call appends one line to <naming>/logs/ledger.jsonl (tag, model, tokens, dollars, seconds).
cost.json beside it is the running summary, rewritten every 25 calls and at exit. Hosted calls stop (BudgetStop) once
the ledger's dollars reach STOP_AT.
"""
import atexit, json, os, re, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'naming'))
import llm as _llm  # noqa: E402  (provider code shared with the image naming pipeline)
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ROOT = S.naming
LEDGER = ROOT / 'logs' / 'ledger.jsonl'; COST = ROOT / 'cost.json'
STOP_AT = 10.0                                     # dollars; the task's hard cap is 12
MODELS = {
    'haiku': ('openrouter', 'anthropic/claude-haiku-5.5'),
    'judge': ('openrouter', 'google/gemini-2.5-flash-lite'),
    'q7': ('ollama', 'qwen2.5:7b-instruct-q4_K_M'),
    'q32': ('ollama', 'qwen2.5:32b-instruct-q4_K_M'),
}
CTX = {'qwen2.5:32b-instruct-q4_K_M': 2048}        # per request slot; the service runs 8 slots, and 8 x 8192 pushed the 32b model off the GPU (50 s per call)
PRICE = {'anthropic/claude-haiku-5.5': (0.10, 0.50), 'google/gemini-2.5-flash-lite': (0.10, 0.40)}   # dollars per million tokens, OpenRouter list 2026-11-27 (fallback when a reply carries no cost)


class BudgetStop(RuntimeError):
    pass


class Refused(RuntimeError):
    """The hosted provider's content filter returned nothing (seen on biology titles about toxins and pathogens)."""


_lock = threading.Lock(); _spent = None; _n = 0; REFUSED = []


def _load_spent():
    s = 0.0
    if LEDGER.exists():
        for line in LEDGER.open():
            try: s += json.loads(line).get('usd', 0) or 0
            except Exception: pass
    return s


def summary():
    """Totals per tag from the ledger; also written to cost.json."""
    by = {}; tot = dict(calls=0, tokens_in=0, tokens_out=0, usd=0.0, seconds=0.0)
    if LEDGER.exists():
        for line in LEDGER.open():
            try: r = json.loads(line)
            except Exception: continue
            b = by.setdefault(r['tag'], dict(model=r['model'], calls=0, tokens_in=0, tokens_out=0, usd=0.0, seconds=0.0, nodes=0, first=r['t'], last=r['t']))
            for d in (b, tot):
                d['calls'] += 1; d['tokens_in'] += r['in']; d['tokens_out'] += r['out']; d['usd'] += r.get('usd', 0) or 0; d['seconds'] += r['s']
            b['nodes'] += r.get('nodes', 1); b['last'] = r['t']
    out = dict(updated=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), stop_at_usd=STOP_AT, hard_cap_usd=12.0, total=tot, by_tag=by)
    COST.write_text(json.dumps(out, indent=1)); return out


atexit.register(lambda: summary() if _n else None)


def _record(tag, model, tin, tout, usd, secs, nodes):
    global _spent, _n
    with _lock:
        if _spent is None: _spent = _load_spent()
        _spent += usd; _n += 1
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with LEDGER.open('a') as f: f.write(json.dumps(dict(t=round(time.time(), 2), tag=tag, model=model, **{'in': tin, 'out': tout}, usd=round(usd, 7), s=round(secs, 3), nodes=nodes)) + '\n')
        if _n % 25 == 0: summary()


def spent():
    global _spent
    with _lock:
        if _spent is None: _spent = _load_spent()
        return _spent


def _openrouter(model, prompt, max_tokens, temperature):
    from openai import OpenAI
    client = _llm._clients.get('openrouter') or _llm._clients.setdefault('openrouter', OpenAI(base_url='https://openrouter.ai/api/v1', api_key=_llm._openrouter_key(), max_retries=4, timeout=90))
    kw = dict(temperature=temperature) if temperature is not None else {}
    r = client.chat.completions.create(model=model, max_tokens=max_tokens, messages=[{'role': 'user', 'content': prompt}], extra_body={'usage': {'include': True}, 'reasoning': {'enabled': False}}, **kw)   # no hidden reasoning: it ate the token budget on longer prompts
    u = r.usage
    if u is None or not r.choices: raise RuntimeError('provider returned no usage / no choices')
    cost = getattr(u, 'cost', None)
    if r.choices[0].finish_reason == 'content_filter' and not r.choices[0].message.content: raise Refused(model)
    if cost is None: p = PRICE.get(model, (0, 0)); cost = (u.prompt_tokens * p[0] + u.completion_tokens * p[1]) / 1e6
    return r.choices[0].message.content or '', u.prompt_tokens, u.completion_tokens, float(cost)


def _ollama(model, prompt, max_tokens, temperature, want_json):
    body = dict(model=model, messages=[{'role': 'user', 'content': prompt}], stream=False, keep_alive='20m',
                options=dict(temperature=0.3 if temperature is None else temperature, num_predict=max_tokens, num_ctx=CTX.get(model, 8192)))
    # no format='json': ollama's grammar-constrained decoding cost about 2 s per call here (0.4 s without); the prompt asks for JSON and parse() takes it
    req = urllib.request.Request(S.ollama_url.rstrip('/') + '/api/chat', json.dumps(body).encode(), {'Content-Type': 'application/json'})
    r = json.loads(urllib.request.urlopen(req, timeout=600).read())
    return r['message']['content'], r.get('prompt_eval_count', 0), r.get('eval_count', 0), 0.0


def parse(text):
    m = re.search(r'\{.*\}', text, re.S)
    if not m: return {}
    try: return json.loads(m.group(0))
    except Exception:
        try: return json.loads(re.sub(r',\s*([}\]])', r'\1', m.group(0)))
        except Exception: return {}


def ask(model_key, prompt, tag, max_tokens=600, temperature=None, want_json=True, nodes=1, tries=4):
    provider, model = MODELS[model_key]
    for k in range(tries):
        if provider == 'openrouter' and spent() >= STOP_AT: raise BudgetStop(f'ledger at ${spent():.2f}, stop is ${STOP_AT}')
        t = time.time()
        try:
            text, tin, tout, usd = _openrouter(model, prompt, max_tokens, temperature) if provider == 'openrouter' else _ollama(model, prompt, max_tokens, temperature, want_json)
        except BudgetStop: raise
        except Refused:
            REFUSED.append(tag); return {} if want_json else ''
        except Exception as e:
            if k == tries - 1: print('call failed:', tag, type(e).__name__, str(e)[:160], flush=True); return {} if want_json else ''
            time.sleep(2 + 4 * k); continue                # provider errors and rate limits: back off and try again
        _record(tag, model, tin, tout, usd, time.time() - t, nodes)
        if not want_json: return text
        j = parse(text)
        if j: return j
    return {}


def run_many(fn, items, parallel=8):
    with ThreadPoolExecutor(parallel) as ex: return list(ex.map(fn, items))


if __name__ == '__main__':
    print(json.dumps(summary(), indent=1))
