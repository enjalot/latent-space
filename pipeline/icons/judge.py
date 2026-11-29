"""Does the pick work? Two judgements by Haiku, both blind to which arm produced the icon.

  python pipeline/icons/judge.py relevance    0-3 for every distinct (cluster, icon name) pair of the panel
                                              -> judge/relevance.json  {level: {"cluster id|icon name": score}}
  python pipeline/icons/judge.py guess        guessability: the judge sees five cluster names (A-E) and a shuffled list
                                              of icon names that belong to those five clusters, and says which cluster
                                              each icon stands for. Chance is 20%.
                                              -> judge/guess.<setting>.json {level: {"cluster id|icon name": 1 or 0}}
      settings: random   the five clusters are drawn at random from the level's panel
                sibling  the five clusters are neighbours (same container / same subfield / adjacent on the map)
  python pipeline/icons/judge.py see <random|sibling> <arm>... the same five-way question, but the judge is shown the DRAWING (a 96 px
                                              white-on-dark picture, one call each), not its name. 150 clusters a level.
                                              -> judge/see.<setting>.json

The judge only ever sees the icon's name (or, for emoji, the Unicode name; for a pair, "first + second"), never tags.
"""
import json, os, random, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cost  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ROOT = S.icons; CL = ROOT / 'clusters'; PK = ROOT / 'picks'; JD = ROOT / 'judge'
LEVELS = tuple(os.environ.get('ICON_LEVELS', 'l1,l2,topic').split(','))


def panel(lv): return [r for r in json.loads((CL / f'{lv}.json').read_text()) if r['panel']]


def arms(lv): return {p.name[len(lv) + 1:-5]: json.loads(p.read_text()) for p in sorted(PK.glob(f'{lv}.*.json'))}


# arms the judge is asked about (the embedding arms of the two colour-illustration sets, and the derived variants of minor
# sources, are left out to stay inside the budget); the sibling setting is asked for a shorter list
JUDGED = ['embed.' + s for s in ('game-icons', 'noto', 'openmoji', 'material', 'tabler', 'phosphor', 'lucide', 'fontawesome', 'healthicons', 'pool')] + ['embed-name.pool'] + \
    ['llm.' + s for s in ('game-icons', 'noto', 'openmoji', 'material', 'tabler', 'pool')] + ['family.game-icons', 'family.pool', 'emoji', 'dedupe.pool', 'dedupe.game-icons', 'dedupe.noto', 'dedupe-emoji',
                                                                                            'pair-llm.pool', 'pair-llm.game-icons', 'pair-emoji', 'pair-field.pool']
SIBLING = [a for a in JUDGED if not a.startswith('embed.') or a.split('.')[1] in ('game-icons', 'noto', 'material', 'pool')]


def pairs(lv, only=JUDGED):
    """Every distinct icon name proposed for each panel cluster, over the judged arms."""
    out = {}
    for arm, picks in arms(lv).items():
        if arm not in only: continue
        for r in panel(lv):
            p = picks.get(str(r['id']))
            if p and p.get('name'): out.setdefault(r['id'], set()).add(p['name'])
    return out


def load(p): return json.loads(p.read_text()) if p.exists() else {}


REL = """Each line pairs a cluster of research papers with the NAME of a small pictogram proposed to stand for it. Rate how well a drawing of that pictogram would represent the cluster:
3 = shows the cluster's subject directly; 2 = a clear, conventional symbol for it; 1 = loose association, could mean many other things; 0 = unrelated or misleading.
Answer one line per item and nothing else: <item number>|<rating>

{body}"""


def relevance():
    JD.mkdir(exist_ok=True); res = load(JD / 'relevance.json')
    for lv in LEVELS:
        by = {r['id']: r for r in panel(lv)}; got = res.setdefault(lv, {})
        todo = [(c, n) for c, ns in sorted(pairs(lv).items()) for n in sorted(ns) if f'{c}|{n}' not in got]
        random.Random(0).shuffle(todo); bs = [todo[i:i + 40] for i in range(0, len(todo), 40)]
        reps = cost.many('judge.relevance', [REL.format(body='\n'.join(f"{i + 1}. cluster: {by[c]['descr']} || pictogram: {n}" for i, (c, n) in enumerate(b))) for b in bs])
        for b, rep in zip(bs, reps):
            for m in re.finditer(r'^\s*(\d+)\s*\|\s*([0-3])', rep or '', re.M):
                i = int(m.group(1)) - 1
                if 0 <= i < len(b): got[f'{b[i][0]}|{b[i][1]}'] = int(m.group(2))
        (JD / 'relevance.json').write_text(json.dumps(res)); print(lv, 'pairs rated', len(got), 'new', len(todo), 'spent', cost.spent()['total_usd'], file=sys.stderr)


def groups(lv, setting):
    recs = panel(lv); by = {r['id']: r for r in recs}; rng = random.Random(1)
    if setting == 'random':
        ids = [r['id'] for r in recs]; rng.shuffle(ids); chunks = [ids[i:i + 5] for i in range(0, len(ids), 5)]
    else:
        fams = {}
        for r in recs: fams.setdefault(r.get('parent'), []).append(r['id'])
        chunks = []
        for fam in fams.values():   # walk each family along nearest neighbours so a chunk of five is a tight neighbourhood
            left = list(fam); cur = left.pop(0); path = [cur]
            while left:
                nxt = next((j for j in by[cur]['near'] + by[cur].get('sib', []) if j in left), None)
                if nxt is None: nxt = min(left, key=lambda j: sum((a - b) ** 2 for a, b in zip(by[j].get('pos', [0]), by[cur].get('pos', [0]))))
                left.remove(nxt); path.append(nxt); cur = nxt
            chunks += [path[i:i + 5] for i in range(0, len(path), 5)]
    out = []
    for ch in chunks:
        ask = list(ch); cand = []
        for c in ch:
            if by[c]['descr'] not in [by[x]['descr'] for x in cand]: cand.append(c)
        pool = [r['id'] for r in recs]; rng.shuffle(pool)
        prefer = [j for c in ch for j in by[c]['near'] if j in by] if setting == 'sibling' else []
        for j in prefer + pool:
            if len(cand) >= 5: break
            if j not in cand and by[j]['descr'] not in [by[x]['descr'] for x in cand]: cand.append(j)
        rng.shuffle(cand); out.append((cand, [c for c in ask if c in cand]))
    return out, by


GUESS = """Five clusters of research papers in a map:
{cands}

Below are names of small pictograms. Each pictogram was chosen to stand for ONE of these five clusters. For each pictogram, say which cluster a person seeing that drawing would most likely think it stands for.
Answer one line per pictogram and nothing else: <pictogram number>|<cluster letter>

{body}"""


def guess(setting):
    JD.mkdir(exist_ok=True); res = load(JD / f'guess.{setting}.json')
    for lv in LEVELS:
        got = res.setdefault(lv, {}); gs, by = groups(lv, setting); pr = pairs(lv, JUDGED if setting == 'random' else SIBLING); prompts = []; keys = []; rng = random.Random(2)
        for cand, ask in gs:
            items = [(c, n) for c in ask for n in sorted(pr.get(c, [])) if f'{c}|{n}' not in got]; rng.shuffle(items)
            for i in range(0, len(items), 40):
                b = items[i:i + 40]
                prompts.append(GUESS.format(cands='\n'.join(f"{chr(65 + k)}. {by[c]['descr']}" for k, c in enumerate(cand)), body='\n'.join(f"{k + 1}. {n}" for k, (_, n) in enumerate(b)))); keys.append((cand, b))
        reps = cost.many(f'judge.guess.{setting}', prompts)
        for (cand, b), rep in zip(keys, reps):
            for m in re.finditer(r'^\s*(\d+)\s*\|\s*([A-E])', rep or '', re.M):
                i = int(m.group(1)) - 1
                if 0 <= i < len(b): got[f'{b[i][0]}|{b[i][1]}'] = int(cand[ord(m.group(2)) - 65] == b[i][0])
        (JD / f'guess.{setting}.json').write_text(json.dumps(res)); print(lv, setting, 'answers', len(got), 'calls', len(prompts), 'spent', cost.spent()['total_usd'], file=sys.stderr)


SEE = """The picture is a small pictogram that stands for ONE of these five clusters of research papers in a map:
{cands}

Which cluster does the pictogram most likely stand for? Answer with one letter (A-E) and nothing else."""


def see(arm_names, setting='random', per_level=100):
    """The judge looks at the drawing itself."""
    import io
    from PIL import Image
    sys.path.insert(0, str(Path(__file__).resolve().parent)); import draw
    JD.mkdir(exist_ok=True); res = load(JD / f'see.{setting}.json')
    from concurrent.futures import ThreadPoolExecutor
    for lv in LEVELS:
        got = res.setdefault(lv, {}); gs, by = groups(lv, setting); A = arms(lv); jobs = []; seen = set()
        asked = [(cand, c) for cand, ask in gs for c in ask][:per_level]
        for cand, c in asked:
            for arm in arm_names:
                p = A.get(arm, {}).get(str(c))
                if not p or p.get('mod') and arm.startswith('pair'): continue
                key = f"{c}|{p['icon']}"
                if key in got or key in seen: continue
                seen.add(key); jobs.append((key, cand, c, p['icon']))
        def one(j):
            key, cand, c, icon = j
            try: png = draw.raster(icon, 96, pad=10)
            except Exception as e:
                print('cannot draw', icon, repr(e)[:80], file=sys.stderr); return key, None
            im = Image.new('RGB', (116, 116), (16, 20, 30)); im.paste(Image.new('RGB', (116, 116), (240, 232, 214)), (0, 0), Image.open(io.BytesIO(png)).getchannel('A'))
            buf = io.BytesIO(); im.save(buf, 'JPEG', quality=92)
            try: rep = cost.call('judge.see', SEE.format(cands='\n'.join(f"{chr(65 + k)}. {by[x]['descr']}" for k, x in enumerate(cand))) + f'\n[{key}]', image=buf.getvalue())
            except cost.OverBudget: return key, None
            m = re.search(r'\b([A-E])\b', rep or ''); return key, (int(cand[ord(m.group(1)) - 65] == c) if m else None)
        with ThreadPoolExecutor(6) as ex:
            for key, v in ex.map(one, jobs):
                if v is not None: got[key] = v
        (JD / f'see.{setting}.json').write_text(json.dumps(res)); print(lv, 'seen', len(got), 'new', len(jobs), 'spent', cost.spent()['total_usd'], file=sys.stderr)


if __name__ == '__main__':
    if sys.argv[1] == 'relevance': relevance()
    elif sys.argv[1] == 'guess': guess('random'); guess('sibling')
    elif sys.argv[1] == 'see': see(sys.argv[3:], setting=sys.argv[2], per_level=int(os.environ.get('ICON_SEE_N', 150)))
