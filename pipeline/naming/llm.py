"""The two model calls the naming steps make, behind one function, so a run can use either provider.

  complete(provider, model, text, image_jpeg=None) -> (reply text, input tokens, output tokens)

provider 'openai' reads OPENAI_API_KEY; 'anthropic' reads ANTHROPIC_API_KEY (or an `ant auth login` profile).
"""
import base64

DEFAULT_MODEL = {'openai': 'gpt-5.4-mini', 'anthropic': 'claude-haiku-5-5'}
_clients = {}


def complete(provider, model, text, image_jpeg=None, max_tokens=4000):
    model = model or DEFAULT_MODEL[provider]
    b64 = base64.standard_b64encode(image_jpeg).decode() if image_jpeg else None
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
