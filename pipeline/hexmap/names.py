"""Family names from member cluster names with the local model (ollama qwen2.5 7b on 127.0.0.1:11434; no paid calls).

  $PY names.py           names the 45 base families (shared by every MONET bundle) and the fixture's 5, then rewrites
                         families.json(.gz) of every bundle; record in studies/map2d/hex-family-names.json
Families of far-novel collections keep the collection's name.
"""
import gzip, json, re, sys, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = Path('/data2/hunt-lab/hexmap'); STUDY = HERE.parents[1] / 'studies' / 'map2d'
MODEL = 'qwen2.5:7b-instruct-q4_K_M'
BUNDLES = ['monet-place-base', 'monet-place-surgery-r6', 'monet-even-base', 'monet-even-surgery-r6', 'monet-leaf-base', 'monet-leaf-surgery-r6']


def ask(prompt):
    body = json.dumps(dict(model=MODEL, prompt=prompt, stream=False, options=dict(temperature=0.2, num_predict=24, seed=0))).encode()
    r = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:11434/api/generate', body, {'Content-Type': 'application/json'}), timeout=120)
    return json.loads(r.read())['response'].strip()


SUFFIX = {'land', 'zone', 'hub', 'realm', 'kingdom', 'region', 'world', 'haven'}


def clean(s):
    s = s.splitlines()[0].strip().strip('"\'.*:').strip()
    s = re.sub(r'^(name|family name|region)\s*[:\-]\s*', '', s, flags=re.I)
    s = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', s)                           # split CamelCase
    ws = [w for w in re.split(r'\s+', s) if w]
    ws = [w for w in ws if w.lower() not in SUFFIX] or ws
    ws = ws[:3]
    while ws and ws[-1].lower() in ('and', '&', 'of', 'the', 'with'):
        ws = ws[:-1]
    return ' '.join(w if w in ('&',) else w[:1].upper() + w[1:] for w in ws)


def norm(s):
    return re.sub(r'[^a-z]', '', s.lower())


def name_families(fams, clusters):
    used, out = [], {}
    for f in fams:
        mem = sorted(f['clusters'], key=lambda k: -clusters[k]['n'])[:20]
        names = '; '.join(clusters[k]['name'] for k in mem)
        base = ('These are names of groups of images that sit together on a map: ' + names +
                '.\nGive this region of the map a short name of two or three words, like a country on an atlas, that covers most '
                'of them. Use plain descriptive words that appear in or summarise the group names; no invented compounds and no words like '
                'Land, Zone, Hub, Realm or Kingdom. Answer with the name only.')
        nm = clean(ask(base))
        tries = 0
        while (norm(nm) in [norm(u) for u in used] or len(nm) < 3) and tries < 6:
            tries += 1
            nm = clean(ask(base + f'\nIt must differ from these names already used: {", ".join(used)}.'))
        used.append(nm); out[f['id']] = nm; print(f['id'], nm, '|', names[:90], flush=True)
    # a one-word or repeated answer gets the family's most distinctive member word (plain word counts) added
    sys.path.insert(0, str(HERE)); import build as B
    import numpy as np
    fam = np.zeros(len(clusters), np.int64) - 1
    for f in fams:
        fam[f['clusters']] = f['id']
    ids = [f['id'] for f in fams]; m = fam >= 0
    wc = B.family_names(np.searchsorted(ids, fam[m]), [c['name'] for c, k in zip(clusters, m) if k], [c['n'] for c, k in zip(clusters, m) if k], len(ids))
    seen = {}
    for i, f in enumerate(fams):
        nm = out[f['id']]; dup = sum(norm(v) == norm(nm) for v in out.values()) > 1
        if len(nm.split()) < 2 or dup:
            for w in wc[i].replace(' & ', ' ').split():
                cand = f'{nm} & {w}'
                if w.lower() not in nm.lower() and norm(cand) not in seen:
                    nm = cand; break
        seen[norm(nm)] = 1; out[f['id']] = nm
    return out


def apply(bundle, names, n_named):
    p = OUT / bundle / 'families.json'; fams = json.loads(p.read_text())
    for f in fams:
        if f['id'] < n_named:
            f['name'] = names[f['id']]
    p.write_text(json.dumps(fams, separators=(',', ':'))); (OUT / bundle / 'families.json.gz').write_bytes(gzip.compress(p.read_bytes(), 9))


if __name__ == '__main__':
    rec = {}
    fb = json.loads((OUT / 'monet-place-base' / 'families.json').read_text()); cb = json.loads((OUT / 'monet-place-base' / 'clusters.json').read_text())
    for b in ('monet-even-base', 'monet-leaf-base'):
        if (OUT / b / 'families.json').exists():
            other = {f['id']: sorted(f['clusters']) for f in json.loads((OUT / b / 'families.json').read_text())}
            assert all(other[f['id']] == sorted(f['clusters']) for f in fb), f'{b} has a different family cut'
    nb = name_families(fb, cb); rec['monet'] = nb
    for b in BUNDLES:
        if (OUT / b).exists():
            apply(b, nb, len(fb))
    ff = json.loads((OUT / 'fixture' / 'families.json').read_text()); cf = json.loads((OUT / 'fixture' / 'clusters.json').read_text())
    nf = name_families(ff, cf); rec['fixture'] = nf; apply('fixture', nf, len(ff))
    (STUDY / 'hex-family-names.json').write_text(json.dumps(rec, indent=1))
