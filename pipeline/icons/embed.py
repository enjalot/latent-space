"""Picking method (a): retrieve icons by sentence-embedding similarity between the icon's text (name + tags) and the
cluster's name / key terms. CPU, ONNX (fastembed, BAAI/bge-small-en-v1.5, 384-d); no torch.

  python -I pipeline/icons/embed.py icons      embed every catalogue                      -> emb/<source>.f32.npy
  python -I pipeline/icons/embed.py clusters   embed cluster texts and write shortlists   -> shortlist/<level>.<query>.<source>.json
                                               (30 best icons per cluster: [index in catalogue, cosine])
  python -I pipeline/icons/embed.py probes     subject coverage: best cosine per probe and source -> coverage.json

Query variants: 'name' (the sign only) and 'terms' (sign + top topic names).
"""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ROOT = S.icons; CAT = ROOT / 'catalog'; EMB = ROOT / 'emb'; SL = ROOT / 'shortlist'; CL = ROOT / 'clusters'
SOURCES = ['noto', 'openmoji', 'lucide', 'phosphor', 'tabler', 'material', 'fontawesome', 'game-icons', 'healthicons', 'bioicons', 'reactome']
POOL = ['game-icons', 'noto', 'material']   # one mixed arm: three sets that are all filled single-colour shapes
MODEL = 'BAAI/bge-small-en-v1.5'
_m = None


def embed(texts):
    global _m
    if _m is None:
        from fastembed import TextEmbedding
        _m = TextEmbedding(MODEL, cache_dir=str(ROOT / 'cache' / 'fastembed'), threads=8)
    v = np.array(list(_m.embed(texts, batch_size=256)), dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def catalogue(src):
    if src == 'pool': return [r for s in POOL for r in json.loads((CAT / f'{s}.json').read_text())]
    return json.loads((CAT / f'{src}.json').read_text())


def sims(q, src):
    """Cosine of every query against every icon of a source: the better of (icon name alone) and (name + tags), so a set
    with long tag lists is not marked down against a set that only has names."""
    if src == 'pool': return np.concatenate([sims(q, s) for s in POOL], axis=1)
    return np.maximum(q @ np.load(EMB / f'{src}.f32.npy').T, q @ np.load(EMB / f'{src}.name.f32.npy').T)


def icons():
    EMB.mkdir(exist_ok=True)
    for s in SOURCES:
        c = catalogue(s); v = embed([r['text'] for r in c]); np.save(EMB / f'{s}.f32.npy', v); np.save(EMB / f'{s}.name.f32.npy', embed([r['name'] for r in c])); print(s, v.shape, file=sys.stderr)


def query_text(r, variant):
    return r['name'].replace(' / ', ', ') if variant == 'name' or not r.get('terms') else r['name'].replace(' / ', ', ') + '. ' + ', '.join(r['terms'])


def clusters():
    SL.mkdir(exist_ok=True)
    for lv in ('l1', 'l2', 'topic'):
        recs = json.loads((CL / f'{lv}.json').read_text())
        for variant in ('name', 'terms'):
            q = embed([query_text(r, variant) for r in recs]); np.save(EMB / f'q.{lv}.{variant}.f32.npy', q)
            if lv == 'topic':   # nearest siblings of a topic: by name embedding inside its subfield
                par = np.array([r['parent'] for r in recs]); s = q @ q.T; np.fill_diagonal(s, -9); s[par[:, None] != par[None, :]] -= 5
                o = np.argsort(-s, axis=1)[:, :5]
                for i, r in enumerate(recs): r['near'] = [int(recs[j]['id']) for j in o[i] if par[j] == par[i]]; r['sib'] = r['near'][:4]
                (CL / 'topic.json').write_text(json.dumps(recs))
            for s_ in SOURCES + ['pool']:
                sim = sims(q, s_); top = np.argsort(-sim, axis=1)[:, :30]
                (SL / f'{lv}.{variant}.{s_}.json').write_text(json.dumps({str(r['id']): [[int(j), round(float(sim[i, j]), 4)] for j in top[i]] for i, r in enumerate(recs)}))
        print(lv, len(recs), file=sys.stderr)


def probes():
    """How much of science and of general knowledge each set has a drawing for: best cosine per probe term."""
    topics = json.loads((CL / 'topic.json').read_text()); subf = sorted({r['subfield'] for r in topics}); fields = sorted({r['field'] for r in topics})
    vital = json.loads((ROOT / 'sources/wikipedia-vital/vital3-titles.json').read_text())
    sets = {'openalex fields': fields, 'openalex subfields': subf, 'openalex topics': [r['name'] for r in topics], 'wikipedia vital 1,000': vital}
    out = {}
    for nm, terms in sets.items():
        q = embed(terms); out[nm] = dict(n=len(terms))
        for s in SOURCES + ['pool']:
            best = sims(q, s).max(1)
            out[nm][s] = dict(median=round(float(np.median(best)), 3), **{f'ge{int(b * 100)}': round(float((best >= b).mean()), 3) for b in (.6, .65, .7, .75, .8)})
    (ROOT / 'coverage.json').write_text(json.dumps(out, indent=1)); print(json.dumps({k: {s: v[s]['ge70'] for s in SOURCES + ['pool']} for k, v in out.items()}, indent=1))


if __name__ == '__main__':
    {'icons': icons, 'clusters': clusters, 'probes': probes}[sys.argv[1]]()
