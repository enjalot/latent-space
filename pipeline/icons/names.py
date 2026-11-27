"""Icons for the naming track's names (which carry icon_hint words), on the worlds track's hierarchy.

  HF_HOME=/data/hf python pipeline/icons/names.py <dataset> <names dir> [--llm top,sub] [--tag final]

<names dir> holds top.json / sub.json / fine.json: {id: {id, level, parent, size, name, long, keywords, icon_hint}}
(the naming track's format; /data2/hunt-lab/text/naming/<dataset>/final/ when it is delivered).

Method per level:
  hint   (every level, no model call) each icon_hint word is embedded and matched against the pool's icon names;
         the pick is the best match over the hints, earlier hints preferred (cosine - 0.02 per place).
         The naming model has in effect already proposed the icon, so this is "model proposes, embedding finds".
  llm    (levels named in --llm; default top,sub) Haiku chooses from a shortlist of about 30: the 8 best matches of each
         hint plus the best matches of "name. long".
Then siblings are de-duplicated (5 nearest clusters with the same parent, by the hierarchy's 3D positions).

Writes /data2/hunt-lab/text/icons/final/<dataset>/<level>/picks.json (levels top, sub, fine), same record format as
final.py, plus "hint_cosine". With --tag other than "final" the output goes to final/<dataset>-<tag>/ (interim runs).
"""
import json, sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pick, draw, cost, embed as E  # noqa: E402

ROOT = Path('/data2/hunt-lab/text/icons'); WORLDS = Path('/data2/hunt-lab/text/worlds'); SRC = 'pool'


def read(d, lv):
    p = Path(d) / f'{lv}.json'
    if p.exists(): return {int(k): v for k, v in json.loads(p.read_text()).items()}
    p = Path(d) / f'{lv}.jsonl'
    return {int(r['id']): r for r in map(json.loads, p.read_text().splitlines())} if p.exists() else {}


def siblings(dataset, lv, recs):
    """5 nearest clusters with the same parent (any cluster for the top level), from the hierarchy's positions."""
    try: pos = np.load(WORLDS / dataset / 'hierarchy' / f'{lv}.pos.f32.npy')
    except Exception: pos = None
    by = {}
    for i, r in recs.items(): by.setdefault(r.get('parent') if lv != 'top' else 0, []).append(i)
    near = {}
    for ids in by.values():
        if pos is None or len(ids) < 2:
            for i in ids: near[i] = [j for j in ids if j != i][:5]
            continue
        P = pos[ids]; d = ((P[:, None] - P[None]) ** 2).sum(-1); np.fill_diagonal(d, np.inf); o = np.argsort(d, axis=1)[:, :5]
        for a, i in enumerate(ids): near[i] = [ids[b] for b in o[a] if ids[b] != i]
    return near


def main(dataset, ndir, llm_levels=('top', 'sub'), tag='final'):
    cat = pick.catalogue(SRC); out_root = ROOT / 'final' / (dataset if tag == 'final' else f'{dataset}-{tag}')
    for lv in ('top', 'sub', 'fine'):
        recs = read(ndir, lv)
        if not recs: print(lv, 'no names', file=sys.stderr); continue
        ids = sorted(recs); hints = [[h for h in (recs[i].get('icon_hint') or []) if isinstance(h, str) and h.strip()][:3] for i in ids]
        flat = [h.lower().replace('-', ' ') for hs in hints for h in hs]; hv = E.embed(flat) if flat else np.zeros((0, 384), np.float32)
        nv = E.embed([f"{recs[i]['name']}. {recs[i].get('long') or ''}" for i in ids])
        ICON = np.concatenate([np.load(E.EMB / f'{s}.name.f32.npy') for s in E.POOL]); ICONT = np.concatenate([np.load(E.EMB / f'{s}.f32.npy') for s in E.POOL])
        near = siblings(dataset, lv, recs); raw = {}; k = 0; shortlists = {}
        for a, i in enumerate(ids):
            cands = []; best = None
            for hi, h in enumerate(hints[a]):
                s = np.maximum(ICON @ hv[k], ICONT @ hv[k]); k += 1; top = np.argsort(-s)[:8]
                cands += [(int(j), float(s[j]) - .02 * hi) for j in top]
            s = np.maximum(ICON @ nv[a], ICONT @ nv[a]); top = np.argsort(-s)[:12 if hints[a] else 30]; byname = [(int(j), float(s[j]) - .08) for j in top]
            order = []; seen = set()
            for j, sc in sorted(cands, key=lambda x: -x[1]) + byname:   # hint matches first, then the name's own matches
                if cat[j]['name'] not in seen: seen.add(cat[j]['name']); order.append((j, sc))
            shortlists[i] = [j for j, _ in order[:30]]
            j0, c0 = order[0]; fit = 3 if c0 >= .9 else 2 if c0 >= .75 else 1
            raw[str(i)] = dict(icon=cat[j0]['id'], name=cat[j0]['name'], score=fit, alts=[cat[j]['id'] for j, _ in order[1:3]], mod=None, hint_cosine=round(c0, 3))
        method = 'icon_hint words matched to pool icon names by embedding'
        if lv in llm_levels:
            order = ids; bs = [order[x:x + 8] for x in range(0, len(order), 8)]; prompts = []
            for b in bs:
                prompts.append(pick.PROMPT.format(family='', body='\n\n'.join(f"Cluster {chr(65 + n)}: {recs[i]['name']} ({recs[i].get('long') or ''})\n" + ' '.join(f"{q + 1}.{cat[j]['name']}" for q, j in enumerate(shortlists[i])) for n, i in enumerate(b))))
            reps = cost.many(f'names.{dataset}.{lv}', prompts); n = 0
            for b, rep in zip(bs, reps):
                got = pick.parse_lines(rep, len(b))
                for n_, i in enumerate(b):
                    g = got.get(n_); l = shortlists[i]
                    if not g or not (1 <= g[0] <= len(l)): continue
                    p, alts, mod, fit = g; alts = [x for x in alts if 1 <= x <= len(l) and x != p]; n += 1
                    raw[str(i)] = dict(icon=cat[l[p - 1]]['id'], name=cat[l[p - 1]]['name'], score=fit, alts=[cat[l[x - 1]]['id'] for x in alts], mod=cat[l[mod - 1]]['id'] if 1 <= mod <= len(l) and mod != p else None, hint_cosine=raw[str(i)]['hint_cosine'])
            method = f'Haiku pick from a shortlist of 30 built from the icon_hint words and the name ({n} of {len(ids)} answered; the rest fall back to the hint match)'
            print(lv, 'model answered', n, 'of', len(ids), 'spent', cost.spent()['total_usd'], file=sys.stderr)
        rl = [dict(id=i, near=near.get(i, []), size=recs[i].get('size', 0)) for i in ids]; d, moved = pick.dedupe(rl, raw); out = {}
        for i in ids:
            p = d[str(i)]; rec = draw.record(p['icon'])
            out[str(i)] = dict(icon=p['icon'], name=rec['name'], source=rec['source'], alternates=p['alts'], modifier=p.get('mod'), score=p['score'], fallback=p['score'] < 2, duplicate_of_neighbour=bool(p.get('dup')),
                               hint_cosine=raw[str(i)].get('hint_cosine'), cluster=recs[i]['name'])
        o = out_root / lv; o.mkdir(parents=True, exist_ok=True)
        meta = dict(dataset=dataset, level=lv, clusters=len(ids), picked=len(out), method=method + ' -> sibling de-duplication', names=str(ndir), moved_by_dedupe=moved, distinct_icons=len({v['icon'] for v in out.values()}),
                    fallback=sum(v['fallback'] for v in out.values()), duplicates_left=sum(v['duplicate_of_neighbour'] for v in out.values()))
        (o / 'picks.json').write_text(json.dumps(dict(meta=meta, picks=out), indent=0)); print(meta, file=sys.stderr)




def check(dataset_dir, ndir, lv='fine', n=150):
    """Five-way test on the drawing for picks made from the naming track's names: the judge sees the icon (96 px) and the
    names of the node and four siblings (same parent). python names.py check <final dir> <names dir> [level] [n]"""
    import io, random, re
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image
    recs = read(ndir, lv); picks = json.loads((Path(dataset_dir) / lv / 'picks.json').read_text())['picks']; rng = random.Random(0); by = {}
    for i, r in recs.items(): by.setdefault(r.get('parent'), []).append(i)
    ids = [i for i in sorted(recs) if len({recs[j]['name'] for j in by[recs[i].get('parent')]}) >= 5]; rng.shuffle(ids); jobs = []
    for i in ids[:n]:
        others = [j for j in by[recs[i].get('parent')] if recs[j]['name'] != recs[i]['name']]; rng.shuffle(others); cand = []
        for j in others:
            if recs[j]['name'] not in [recs[x]['name'] for x in cand]: cand.append(j)
        cand = cand[:4] + [i]; rng.shuffle(cand); jobs.append((i, cand))
    def one(job):
        i, cand = job; png = draw.raster(picks[str(i)]['icon'], 96, pad=10); im = Image.new('RGB', (116, 116), (16, 20, 30)); im.paste(Image.new('RGB', (116, 116), (240, 232, 214)), (0, 0), Image.open(io.BytesIO(png)).getchannel('A'))
        buf = io.BytesIO(); im.save(buf, 'JPEG', quality=92)
        q = "The picture is a small pictogram that stands for ONE of these five clusters of research papers in a map:\n" + '\n'.join(f"{chr(65 + k)}. {recs[x]['name']} ({recs[x].get('long') or ''})" for k, x in enumerate(cand)) + "\n\nWhich cluster does the pictogram most likely stand for? Answer with one letter (A-E) and nothing else."
        try: rep = cost.call('judge.see.names', q + f"\n[{i}|{picks[str(i)]['icon']}]", image=buf.getvalue())
        except cost.OverBudget: return None
        m = re.search(r'\b([A-E])\b', rep or ''); return (int(cand[ord(m.group(1)) - 65] == i), picks[str(i)]['duplicate_of_neighbour']) if m else None
    with ThreadPoolExecutor(8) as ex: res = [r for r in ex.map(one, jobs) if r is not None]
    out = dict(level=lv, n=len(res), guessed=round(sum(r[0] for r in res) / max(1, len(res)), 3), chance=.2, setting='the node against four siblings of the same parent, judged from the drawing', names=str(ndir), spent=cost.spent()['total_usd'])
    (Path(dataset_dir) / f'check.{lv}.json').write_text(json.dumps(out, indent=1)); print(out)


if __name__ == '__main__':
    a = sys.argv
    if a[1] == 'check': check(a[2], a[3], *(a[4:5] or ['fine']), *(int(x) for x in a[5:6]))
    else: main(a[1], a[2], tuple(a[a.index('--llm') + 1].split(',')) if '--llm' in a else ('top', 'sub'), a[a.index('--tag') + 1] if '--tag' in a else 'final')
