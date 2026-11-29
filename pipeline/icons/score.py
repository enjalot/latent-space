"""The score table: every arm (source x picking method) on the fixed panel of each level.

  python -I pipeline/icons/score.py   -> studies/text/icons/scores.json, scores.md; <icons>/judge/failures.json

Per level and arm, over the panel clusters (N in the table):
  coverage    share of clusters whose icon the judge rated 2 or 3 of 3 (2 = clear conventional symbol). No pick = not covered.
  relevance   mean rating, 0-3
  differs     share of clusters whose icon differs from the icons of all 5 nearest sibling clusters
  icons       number of distinct icons the arm used
  guess       share of five-way questions the judge answered right from the icon's NAME alone; chance 20%.
              random = four random other clusters; sibling = four neighbouring clusters
  seen        the same five-way question answered from the DRAWING (only arms and clusters that were shown)
"""
import json, sys
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ROOT = S.icons; CL = ROOT / 'clusters'; PK = ROOT / 'picks'; JD = ROOT / 'judge'
OUT = Path(__file__).resolve().parents[2] / 'studies/text/icons'
LEVELS = ('l1', 'l2', 'topic')
SHOWN = {'seen': ['dedupe.pool', 'llm.game-icons', 'llm.noto', 'llm.material', 'llm.tabler', 'llm.openmoji', 'emoji', 'embed.pool'], 'seen_sibling': ['dedupe.pool', 'llm.game-icons', 'emoji']}
ABSTRACT = {'Mathematics', 'Economics, Econometrics and Finance', 'Arts and Humanities', 'Social Sciences', 'Business, Management and Accounting', 'Decision Sciences', 'Psychology'}


def load(p): return json.loads(p.read_text()) if p.exists() else {}


def ident(p, pair=False): return (p['icon'], p.get('mod')) if pair and p.get('mod') else (p['icon'],)


def main():
    rel = load(JD / 'relevance.json'); g = {s: load(JD / f'guess.{s}.json') for s in ('random', 'sibling')}; see = load(JD / 'see.random.json'); see_sib = load(JD / 'see.sibling.json')
    scores = {}; fails = {}
    for lv in LEVELS:
        recs = [r for r in json.loads((CL / f'{lv}.json').read_text()) if r['panel']]; N = len(recs); scores[lv] = dict(n=N, arms={})
        for p in sorted(PK.glob(f'{lv}.*.json')):
            arm = p.name[len(lv) + 1:-5]; picks = json.loads(p.read_text()); row = dict(n=N); have = [r for r in recs if str(r['id']) in picks]
            if not have: continue
            pr = arm.startswith('pair')
            rs = [rel.get(lv, {}).get(f"{r['id']}|{picks[str(r['id'])]['name']}") for r in have]; rs = [x for x in rs if x is not None]
            row['picked'] = len(have); row['rated'] = len(rs)
            if len(rs) < .9 * len(have): rs = []   # this arm was not sent to the judge (only chance overlaps with other arms)
            row['coverage'] = round(sum(x >= 2 for x in rs) / N * (len(have) / max(1, len(rs))), 3) if rs else None
            row['direct'] = round(sum(x == 3 for x in rs) / N * (len(have) / max(1, len(rs))), 3) if rs else None
            row['relevance'] = round(sum(rs) / len(rs), 2) if rs else None
            for grp, test in (('abstract', lambda r: r['field'] in ABSTRACT), ('concrete', lambda r: r['field'] not in ABSTRACT)):
                b = [rel.get(lv, {}).get(f"{r['id']}|{picks[str(r['id'])]['name']}") for r in have if test(r)]; b = [x for x in b if x is not None] if rs else []
                row[f'direct_{grp}'] = round(sum(x == 3 for x in b) / len(b), 3) if b else None; row[f'coverage_{grp}'] = round(sum(x >= 2 for x in b) / len(b), 3) if b else None
            d = [all(str(j) not in picks or ident(picks[str(j)], pr) != ident(picks[str(r['id'])], pr) for j in r['near']) for r in have]
            row['differs'] = round(sum(d) / len(d), 3); row['icons'] = len({ident(picks[str(r['id'])], pr) for r in have})
            for s in ('random', 'sibling'):
                a = [g[s].get(lv, {}).get(f"{r['id']}|{picks[str(r['id'])]['name']}") for r in have]; a = [x for x in a if x is not None]; full = len(a) >= .9 * len(have)
                if not full: a = []
                row[f'guess_{s}'] = round(sum(a) / len(a), 3) if a else None; row[f'guess_{s}_n'] = len(a)
                for grp, test in (('abstract', lambda r: r['field'] in ABSTRACT), ('concrete', lambda r: r['field'] not in ABSTRACT)):
                    a = [g[s].get(lv, {}).get(f"{r['id']}|{picks[str(r['id'])]['name']}") for r in have if test(r)]; a = [x for x in a if x is not None] if full else []
                    row[f'guess_{s}_{grp}'] = round(sum(a) / len(a), 3) if a else None; row[f'guess_{s}_{grp}_n'] = len(a)
            for sname, sd in (('seen', see), ('seen_sibling', see_sib)):
                if arm not in SHOWN[sname]: continue   # only the arms whose drawings were actually put to the judge
                a = [sd.get(lv, {}).get(f"{r['id']}|{picks[str(r['id'])]['icon']}") for r in have]; a = [x for x in a if x is not None]
                if len(a) < 100: continue
                row[sname] = round(sum(a) / len(a), 3); row[sname + '_n'] = len(a)
                for grp, test in (('abstract', lambda r: r['field'] in ABSTRACT), ('concrete', lambda r: r['field'] not in ABSTRACT)):
                    b = [sd.get(lv, {}).get(f"{r['id']}|{picks[str(r['id'])]['icon']}") for r in have if test(r)]; b = [x for x in b if x is not None]
                    row[f'{sname}_{grp}'] = round(sum(b) / len(b), 3) if b else None; row[f'{sname}_{grp}_n'] = len(b)
            scores[lv]['arms'][arm] = row
        # per field, for the arms that matter: where icons break down
        byf = defaultdict(lambda: defaultdict(list))
        for arm in ('dedupe.pool', 'llm.pool', 'llm.game-icons', 'emoji'):
            picks = load(PK / f'{lv}.{arm}.json')
            for r in recs:
                p = picks.get(str(r['id']))
                if not p: continue
                x = g['sibling'].get(lv, {}).get(f"{r['id']}|{p['name']}"); y = rel.get(lv, {}).get(f"{r['id']}|{p['name']}")
                if x is not None and y is not None: byf[arm][r['field']].append((x, y))
        scores[lv]['by_field'] = {arm: {f: dict(n=len(v), guess_sibling=round(sum(x for x, _ in v) / len(v), 3), relevance=round(sum(y for _, y in v) / len(v), 2), direct=round(sum(y == 3 for _, y in v) / len(v), 3), weak=round(sum(y <= 1 for _, y in v) / len(v), 3)) for f, v in sorted(fs.items())} for arm, fs in byf.items()}
        # worst cases of the recommended arm
        arm = 'dedupe.pool'; picks = load(PK / f'{lv}.{arm}.json'); fl = []
        for r in recs:
            p = picks.get(str(r['id']))
            if not p: continue
            y = rel.get(lv, {}).get(f"{r['id']}|{p['name']}"); xr = g['random'].get(lv, {}).get(f"{r['id']}|{p['name']}"); xs = g['sibling'].get(lv, {}).get(f"{r['id']}|{p['name']}")
            if y is not None and (y <= 1 or xr == 0): fl.append(dict(id=r['id'], descr=r['descr'], field=r['field'], icon=p['icon'], name=p['name'], relevance=y, guess_random=xr, guess_sibling=xs))
        fails[lv] = sorted(fl, key=lambda x: (x['relevance'], x['guess_random'] or 0, x['guess_sibling'] or 0))
    OUT.mkdir(parents=True, exist_ok=True); (OUT / 'scores.json').write_text(json.dumps(scores, indent=1)); (JD / 'failures.json').write_text(json.dumps(fails, indent=1))
    md = []
    for lv in LEVELS:
        md.append(f"\n### {lv} (panel N = {scores[lv]['n']})\n\n| arm | coverage | relevance | differs from 5 nearest | distinct icons | guess, random | guess, sibling | guess sibling: abstract / concrete fields | seen drawing, random | seen drawing, sibling | seen sibling: abstract / concrete |\n| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | --- |")
        for arm, r in sorted(scores[lv]['arms'].items(), key=lambda kv: -(kv[1].get('guess_sibling') or 0)):
            pc = lambda v: '' if v is None else f'{100 * v:.0f}%'
            md.append(f"| {arm} | {pc(r['coverage'])} | {r['relevance'] if r['relevance'] is not None else ''} | {pc(r['differs'])} | {r['icons']} | {pc(r['guess_random'])} | {pc(r['guess_sibling'])} | {pc(r['guess_sibling_abstract'])} (n={r['guess_sibling_abstract_n']}) / {pc(r['guess_sibling_concrete'])} (n={r['guess_sibling_concrete_n']}) | {pc(r.get('seen'))}{' (n=%d)' % r['seen_n'] if r.get('seen_n') else ''} | {pc(r.get('seen_sibling'))}{' (n=%d)' % r['seen_sibling_n'] if r.get('seen_sibling_n') else ''} | {(pc(r.get('seen_sibling_abstract')) + ' (n=%d) / ' % r['seen_sibling_abstract_n'] + pc(r.get('seen_sibling_concrete')) + ' (n=%d)' % r['seen_sibling_concrete_n']) if r.get('seen_sibling_n') else ''} |")
    (OUT / 'scores.md').write_text('\n'.join(md) + '\n'); print('\n'.join(md))


if __name__ == '__main__':
    main()
