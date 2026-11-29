"""Icons for the naming track's final names, on the worlds track's hierarchy (levels top / sub / fine).

  HF_HOME=<hf_home> python pipeline/icons/names.py picks <dataset> [--llm top,sub] [--limit sub=500]
  python pipeline/icons/names.py judge <dataset>          relevance, guess against siblings, drawing check on a fixed panel

Names: <naming>/<dataset>/final/names.<level>.json ({groups: [{id, parent, count, name, long,
keywords, icon_hint, neighbours}]}), or an interim directory with <level>.json keyed by id.

Method per node (recorded as "method" in every pick):
  hint   no model call. Each icon_hint word is embedded and matched against the pool's icon names (game-icons + Noto
         Emoji + Material Symbols); the pick is the best match over the hints, earlier hints preferred (cosine - 0.02 per
         place). Alternates are the best matches of the other hints. A node without usable hints is matched by its name.
  model  Haiku chooses from a shortlist of about 30 (the 8 best matches of each hint, then matches of "name. long").
         Used for the levels in --llm, largest nodes first, at most --limit nodes of a level, and only while the budget
         lasts; a node the model did not answer for keeps its hint pick.
Then, at every level, siblings are de-duplicated: a node whose icon is already used by one of its 5 nearest siblings
(same parent; 3D positions of the hierarchy) takes its first free alternate. Icons on the block-list of double-meaning
names (zodiac "cancer") are never used. fallback = fit under 2 of 3 (for hint picks: cosine under 0.75).

Writes <icons>/final/<dataset>/picks.<level>.json   (<hf_home>, <naming>, <icons>: keys of configs/text.toml):
  {meta, picks: {hierarchy id: {icon, name, source, alternates, modifier, score, fallback, duplicate_of_neighbour,
                                method, hint_cosine, cluster}}}
"""
import json, random, re, sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pick, draw, cost, embed as E  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ROOT = S.icons; WORLDS = S.worlds; NAMING = S.naming; SRC = 'pool'
LEVELS = ('top', 'sub', 'fine')


def read(d, lv):
    d = Path(d)
    for p in (d / f'names.{lv}.json', d / f'{lv}.json'):
        if p.exists():
            j = json.loads(p.read_text())
            return {int(g['id']): g for g in j['groups']} if 'groups' in j else {int(k): v for k, v in j.items()}
    p = d / f'{lv}.jsonl'
    return {int(r['id']): r for r in map(json.loads, p.read_text().splitlines())} if p.exists() else {}


def siblings(dataset, lv, recs):
    """5 nearest nodes with the same parent (any node for the top level), by the hierarchy's 3D positions."""
    try: pos = np.load(WORLDS / dataset / 'hierarchy' / f'{lv}.pos.f32.npy')
    except Exception: pos = None
    by = {}
    for i, r in recs.items(): by.setdefault(r.get('parent') if lv != 'top' else 0, []).append(i)
    near = {}
    for ids in by.values():
        if pos is None or len(ids) < 2:
            for i in ids: near[i] = [j for j in ids if j != i][:5]
            continue
        P = pos[ids].astype(np.float64); d = ((P[:, None] - P[None]) ** 2).sum(-1); np.fill_diagonal(d, np.inf); o = np.argsort(d, axis=1)[:, :5]
        for a, i in enumerate(ids): near[i] = [ids[b] for b in o[a] if ids[b] != i]
    return near


def clean_hints(r): return [h.lower().replace('-', ' ').replace('_', ' ').strip() for h in (r.get('icon_hint') or []) if isinstance(h, str) and h.strip()][:3]


def picks(dataset, llm_levels=('top', 'sub'), limit=None, ndir=None, out=None):
    limit = limit or {}; ndir = ndir or NAMING / dataset / 'final'; out = Path(out) if out else ROOT / 'final' / dataset; out.mkdir(parents=True, exist_ok=True)
    cat = pick.catalogue(SRC); ICON = np.concatenate([np.load(E.EMB / f'{s}.name.f32.npy') for s in E.POOL]); ICONT = np.concatenate([np.load(E.EMB / f'{s}.f32.npy') for s in E.POOL])
    blocked = np.array([c['name'] in pick.BLOCK_NAMES for c in cat])
    def best(vecs, k):   # for each text vector: the k best icons (index, cosine), distinct names, block-list left out
        res = []
        for s0 in range(0, len(vecs), 2000):
            S = np.maximum(vecs[s0:s0 + 2000] @ ICON.T, vecs[s0:s0 + 2000] @ ICONT.T); S[:, blocked] = -1; top = np.argsort(-S, axis=1)[:, :k * 3]
            for a in range(len(S)):
                seen = set(); l = []
                for j in top[a]:
                    if cat[j]['name'] not in seen: seen.add(cat[j]['name']); l.append((int(j), float(S[a, j])))
                    if len(l) == k: break
                res.append(l)
        return res
    for lv in LEVELS:
        recs = read(ndir, lv)
        if not recs: print(lv, 'no names', file=sys.stderr); continue
        ids = sorted(recs); hints = {i: clean_hints(recs[i]) for i in ids}; uniq = sorted({h for hs in hints.values() for h in hs}); hb = dict(zip(uniq, best(E.embed(uniq), 8))) if uniq else {}
        use_llm = [i for i in sorted(ids, key=lambda i: -(recs[i].get('count') or recs[i].get('size') or 0))][:limit.get(lv, len(ids))] if lv in llm_levels else []
        need_name = sorted(set(use_llm) | {i for i in ids if not hints[i]}); nb = dict(zip(need_name, best(E.embed([f"{recs[i]['name']}. {recs[i].get('long') or ''}" for i in need_name]), 30))) if need_name else {}
        near = siblings(dataset, lv, recs); raw = {}; shortlists = {}; fits = {}
        for i in ids:
            cands = [(j, c - .02 * hi, hi) for hi, h in enumerate(hints[i]) for j, c in hb[h]]
            firsts = sorted([min((x for x in cands if x[2] == hi), key=lambda x: -x[1]) for hi in range(len(hints[i]))], key=lambda x: -x[1])   # the best match of each hint
            order = []; seen = set()
            for j, c, _ in firsts + sorted(cands, key=lambda x: -x[1]) + [(j, c - .08, 9) for j, c in nb.get(i, [])]:
                if cat[j]['name'] not in seen: seen.add(cat[j]['name']); order.append((j, c))
            if not order: order = nb.get(i) or [(0, 0.0)]
            shortlists[i] = [j for j, _ in order[:30]]; fit = lambda c: 3 if c >= .9 else 2 if c >= .75 else 1
            fits[i] = {cat[j]['id']: (fit(c), round(c, 3)) for j, c in order}; j0, c0 = order[0]
            raw[str(i)] = dict(icon=cat[j0]['id'], name=cat[j0]['name'], score=fit(c0), alts=[cat[j]['id'] for j, _ in order[1:5]], mod=None, method='hint' if hints[i] else 'name match')
        answered = 0
        if use_llm:
            bs = [use_llm[x:x + 8] for x in range(0, len(use_llm), 8)]
            prompts = [pick.PROMPT.format(family='', body='\n\n'.join(f"Cluster {chr(65 + n)}: {recs[i]['name']} ({recs[i].get('long') or ''})\n" + ' '.join(f"{q + 1}.{cat[j]['name']}" for q, j in enumerate(shortlists[i])) for n, i in enumerate(b))) for b in bs]
            for b, rep in zip(bs, cost.many(f'names.{dataset}.{lv}', prompts)):
                got = pick.parse_lines(rep, len(b))
                for n_, i in enumerate(b):
                    g = got.get(n_); l = shortlists[i]
                    if not g or not (1 <= g[0] <= len(l)): continue
                    p, alts, mod, fit_ = g; alts = [x for x in alts if 1 <= x <= len(l) and x != p]; answered += 1
                    raw[str(i)] = dict(icon=cat[l[p - 1]]['id'], name=cat[l[p - 1]]['name'], score=fit_, alts=[cat[l[x - 1]]['id'] for x in alts], mod=cat[l[mod - 1]]['id'] if 1 <= mod <= len(l) and mod != p else None, method='model')
            print(lv, 'model asked', len(use_llm), 'answered', answered, 'spent', cost.spent()['total_usd'], file=sys.stderr)
        before = sum(1 for i in ids if any(str(j) in raw and raw[str(j)]['icon'] == raw[str(i)]['icon'] for j in near.get(i, [])))
        d, moved = pick.dedupe([dict(id=i, near=near.get(i, []), size=recs[i].get('count') or 0) for i in ids], raw); res = {}
        for i in ids:
            p = d[str(i)]; rec = draw.record(p['icon']); r0 = raw[str(i)]; f = fits[i].get(p['icon'], (1, None))
            score = r0['score'] if not p['moved'] else (min(r0['score'], 2) if r0['method'] == 'model' else f[0])   # a hint pick moved to an alternate is rated by that alternate's own match
            res[str(i)] = dict(icon=p['icon'], name=rec['name'], source=rec['source'], alternates=p['alts'], modifier=p.get('mod'), score=score, fallback=score < 2, duplicate_of_neighbour=bool(p.get('dup')),
                               method=r0['method'], hint_cosine=f[1], cluster=recs[i]['name'])
        m = dict(dataset=dataset, level=lv, nodes=len(ids), names=str(ndir), by_method={k: sum(1 for v in res.values() if v['method'] == k) for k in ('model', 'hint', 'name match')},
                 model_rule=(f"the {len(use_llm)} largest nodes of the level were sent to the model; {answered} answered" if use_llm else 'no model calls at this level'),
                 collided_with_a_sibling_before=before, moved_by_dedupe=moved, duplicates_left=sum(v['duplicate_of_neighbour'] for v in res.values()), distinct_icons=len({v['icon'] for v in res.values()}),
                 fallback=sum(v['fallback'] for v in res.values()), pool='game-icons + Noto Emoji mono + Material Symbols')
        (out / f'picks.{lv}.json').write_text(json.dumps(dict(meta=m, picks=res), indent=0)); print(m, file=sys.stderr)


# ---------------- judging on the real names ----------------
def panel(dataset, lv, recs):
    """Same sizes as the earlier panels: every top node; about 300 sub / fine nodes as whole families of random parents."""
    if lv == 'top': return sorted(recs)
    by = {}; rng = random.Random(0)
    for i, r in recs.items(): by.setdefault(r['parent'], []).append(i)
    ps = [p for p in sorted(by) if len({recs[i]['name'] for i in by[p]}) >= 5]; rng.shuffle(ps); out = []
    for p in ps:
        if len(out) >= 300: break
        out += sorted(by[p])
    return out


def judge(dataset, see_n=100000, text_guess=False):
    from concurrent.futures import ThreadPoolExecutor
    import io
    from PIL import Image
    ndir = NAMING / dataset / 'final'; fin = ROOT / 'final' / dataset; scores = {}
    for lv in LEVELS:
        recs = read(ndir, lv); P = json.loads((fin / f'picks.{lv}.json').read_text())['picks']; near = siblings(dataset, lv, recs); pan = panel(dataset, lv, recs); rng = random.Random(1)
        d = lambda i: f"{recs[i]['name']} ({recs[i].get('long') or ''})"
        # relevance, 0-3
        bs = [pan[x:x + 40] for x in range(0, len(pan), 40)]; rel = {}
        for b, rep in zip(bs, cost.many(f'judge.names.rel', [__import__('judge').REL.format(body='\n'.join(f"{k + 1}. cluster: {d(i)} || pictogram: {P[str(i)]['name']}" for k, i in enumerate(b))) for b in bs])):
            for m in re.finditer(r'^\s*(\d+)\s*\|\s*([0-3])', rep or '', re.M):
                if 0 < int(m.group(1)) <= len(b): rel[b[int(m.group(1)) - 1]] = int(m.group(2))
        # five-way guess against four siblings, one icon per question (ten questions a call, each with its own five names)
        qs = []
        for i in pan:
            others = []
            for j in near.get(i, []) + [j for j in recs if recs[j].get('parent') == recs[i].get('parent')][:40]:
                if j != i and recs[j]['name'] != recs[i]['name'] and recs[j]['name'] not in [recs[x]['name'] for x in others]: others.append(j)
                if len(others) == 4: break
            if len(others) < 4: continue
            cand = others + [i]; rng.shuffle(cand); qs.append((i, cand))
        bs = [qs[x:x + 10] for x in range(0, len(qs), 10)] if text_guess else []; guess = {}   # the name-based version costs more per question than showing the drawing; off by default
        pr = ["Each question lists five clusters of research papers or encyclopedia passages (A-E) and the NAME of one small pictogram chosen to stand for one of them. Say which cluster a person seeing that drawing would most likely think it stands for.\nAnswer one line per question and nothing else: <question number>|<letter>\n\n" +
              '\n\n'.join(f"Question {k + 1}. Pictogram: {P[str(i)]['name']}\n" + '\n'.join(f"{chr(65 + q)}. {d(x)}" for q, x in enumerate(c)) for k, (i, c) in enumerate(b)) for b in bs]
        for b, rep in zip(bs, cost.many('judge.names.guess', pr)):
            for m in re.finditer(r'^\s*(?:Question\s*)?(\d+)\s*\|\s*([A-E])', rep or '', re.M):
                if 0 < int(m.group(1)) <= len(b): i, c = b[int(m.group(1)) - 1]; guess[i] = int(c[ord(m.group(2)) - 65] == i)
        # the same question from the drawing, a sample
        def one(q):
            i, c = q
            try:
                png = draw.raster(P[str(i)]['icon'], 96, pad=10); im = Image.new('RGB', (116, 116), (16, 20, 30)); im.paste(Image.new('RGB', (116, 116), (240, 232, 214)), (0, 0), Image.open(io.BytesIO(png)).getchannel('A'))
                buf = io.BytesIO(); im.save(buf, 'JPEG', quality=92)
                rep = cost.call('judge.names.see', "The picture is a small pictogram that stands for ONE of these five clusters in a map:\n" + '\n'.join(f"{chr(65 + k)}. {d(x)}" for k, x in enumerate(c)) + f"\n\nWhich cluster does the pictogram most likely stand for? Answer with one letter (A-E) and nothing else.\n[{i}|{P[str(i)]['icon']}]", image=buf.getvalue())
            except Exception: return i, None
            m = re.search(r'\b([A-E])\b', rep or ''); return i, (int(c[ord(m.group(1)) - 65] == i) if m else None)
        smp = list(qs); random.Random(2).shuffle(smp)
        with ThreadPoolExecutor(8) as ex: seen = {i: v for i, v in ex.map(one, smp[:see_n]) if v is not None}
        differs = lambda idl: round(sum(all(P[str(j)]['icon'] != P[str(i)]['icon'] for j in near.get(i, [])) for i in idl) / max(1, len(idl)), 3)
        sh = lambda vals: round(sum(vals) / len(vals), 3) if vals else None
        row = dict(nodes=len(recs), panel=len(pan), rated=len(rel), coverage=sh([rel[i] >= 2 for i in rel]), relevance=round(sum(rel.values()) / max(1, len(rel)), 2), differs_panel=differs(pan), differs_all=differs(sorted(recs)),
                   distinct_icons_all=len({v['icon'] for v in P.values()}), guess_sibling=sh(list(guess.values())), guess_n=len(guess), seen_sibling=sh(list(seen.values())), seen_n=len(seen),
                   fallback_all=round(sum(v['fallback'] for v in P.values()) / len(P), 3))
        for meth in ('model', 'hint'):
            ii = [i for i in pan if P[str(i)]['method'] == meth]
            row[meth] = dict(panel=len(ii), coverage=sh([rel[i] >= 2 for i in ii if i in rel]), guess_sibling=sh([guess[i] for i in ii if i in guess]), guess_n=sum(1 for i in ii if i in guess), seen_sibling=sh([seen[i] for i in ii if i in seen]), seen_n=sum(1 for i in ii if i in seen))
        scores[lv] = row; print(dataset, lv, row, 'spent', cost.spent()['total_usd'], file=sys.stderr)
        (fin / f'judge.{lv}.json').write_text(json.dumps(dict(relevance={str(k): v for k, v in rel.items()}, guess={str(k): v for k, v in guess.items()}, seen={str(k): v for k, v in seen.items()}, panel=pan)))
    (fin / 'scores.json').write_text(json.dumps(scores, indent=1)); return scores


if __name__ == '__main__':
    a = sys.argv
    if a[1] == 'picks':
        lim = dict((k, int(v)) for k, v in (x.split('=') for x in a[a.index('--limit') + 1].split(','))) if '--limit' in a else {}
        llm = tuple(x for x in a[a.index('--llm') + 1].split(',') if x != 'none') if '--llm' in a else ('top', 'sub')
        picks(a[2], llm, lim, a[a.index('--names') + 1] if '--names' in a else None, a[a.index('--out') + 1] if '--out' in a else None)
    elif a[1] == 'judge': judge(a[2])
