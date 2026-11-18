"""The two model calls the naming steps make, behind one function, so a run can use any provider.

  complete(provider, model, text, image_jpeg=None) -> (reply text, input tokens, output tokens)
  LAST holds the cost in dollars of the most recent call when the provider reports it (OpenRouter does).

provider 'openrouter' reads OPENROUTER_KEY (or OPENROUTER_API_KEY) from the environment or ~/code/.env;
'openai' reads OPENAI_API_KEY; 'anthropic' reads ANTHROPIC_API_KEY (or an `ant auth login` profile).
"""
import base64, os, threading
from pathlib import Path

DEFAULT_MODEL = {'openrouter': 'anthropic/claude-haiku-5.5', 'openai': 'gpt-5.4-mini', 'anthropic': 'claude-haiku-5-5'}
_clients = {}
LAST = threading.local()


def _openrouter_key():
    for k in ('OPENROUTER_KEY', 'OPENROUTER_API_KEY'):
        if os.environ.get(k): return os.environ[k]
    env = Path.home() / 'code' / '.env'
    for line in env.read_text().splitlines() if env.exists() else []:
        line = line.strip().removeprefix('export ')
        if line.startswith(('OPENROUTER_KEY=', 'OPENROUTER_API_KEY=')): return line.split('=', 1)[1].strip().strip('"\'')
    raise RuntimeError('no OPENROUTER_KEY in the environment or ~/code/.env')


def complete(provider, model, text, image_jpeg=None, max_tokens=4000):
    model = model or DEFAULT_MODEL[provider]
    b64 = base64.standard_b64encode(image_jpeg).decode() if image_jpeg else None; LAST.cost = None
    if provider == 'openrouter':
        from openai import OpenAI
        client = _clients.get('openrouter') or _clients.setdefault('openrouter', OpenAI(base_url='https://openrouter.ai/api/v1', api_key=_openrouter_key()))
        content = [{'type': 'text', 'text': text}]
        if b64: content.append({'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{b64}'}})
        r = client.chat.completions.create(model=model, max_tokens=max_tokens, messages=[{'role': 'user', 'content': content}], extra_body={'usage': {'include': True}})
        LAST.cost = getattr(r.usage, 'cost', None) if r.usage else None
        return r.choices[0].message.content or '', r.usage.prompt_tokens, r.usage.completion_tokens
    if provider == 'openai':
        from openai import OpenAI
        client = _clients.setdefault('openai', OpenAI())
        content = [{'type': 'text', 'text': text}]
        if b64: content.append({'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{b64}'}})
        r = client.chat.completions.create(model=model, max_completion_tokens=max_tokens, response_format={'type': 'json_object'},
                                           messages=[{'role': 'user', 'content': content}])
        return r.choices[0].message.content or '', r.usage.prompt_tokens, r.usage.completion_tokens
    if provider == 'anthropic':
        import anthropic
        client = _clients.setdefault('anthropic', anthropic.Anthropic())
        content = ([{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': b64}}] if b64 else []) + [{'type': 'text', 'text': text}]
        r = client.messages.create(model=model, max_tokens=max_tokens, messages=[{'role': 'user', 'content': content}])
        if r.stop_reason == 'refusal': return '', r.usage.input_tokens, r.usage.output_tokens
        return ''.join(b.text for b in r.content if b.type == 'text'), r.usage.input_tokens, r.usage.output_tokens
    raise ValueError(provider)
