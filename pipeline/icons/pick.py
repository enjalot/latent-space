"""The picking methods. Every arm writes picks/<level>.<arm>.json: {cluster id: {icon, name, alts, score, mod?}}.

  python pipeline/icons/pick.py embed                 (a)  best embedding match, every source, query = sign + key terms
                                                           (arms embed.<source>) and sign only (embed-name.<source>)
  python pipeline/icons/pick.py llm <source> [all]    (b)  Haiku chooses from the 30 retrieved; also returns two
                                                           alternates, a modifier icon (d) and a 0-3 fit
  python pipeline/icons/pick.py family <source> [all] (b') the same call, but each call holds one family of sibling
                                                           clusters and asks for a different icon for each
  python pipeline/icons/pick.py emoji [all]           (c)  Haiku writes emoji directly (kept only if Noto Emoji has the glyph)
  python pipeline/icons/pick.py derive                (d)  pairs, and the sibling de-duplicated variants of (b)

'all' runs every cluster of the level instead of the panel. Levels: l1, l2, topic.
Pairs:  pair-llm.<source>    the pick + the modifier the model named in the same call
        pair-field.<source>  the icon of the cluster's majority field (26 of them, picked once by the model) + the pick
De-duplication (dedupe.<source>): walk the clusters in order of fit; a cluster whose pick is already used by one of its
5 nearest siblings takes the first of the model's two alternates that is free; if neither is free the duplicate stays.
"""
import json, re, sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cost  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ROOT = S.icons; CAT = ROOT / 'catalog'; SL = ROOT / 'shortlist'; CL = ROOT / 'clusters'; PK = ROOT / 'picks'
LEVELS = ('l1', 'l2', 'topic'); POOL = ['game-icons', 'noto', 'material']
ALL_SOURCES = ['noto', 'openmoji', 'lucide', 'phosphor', 'tabler', 'material', 'fontawesome', 'game-icons', 'healthicons', 'bioicons', 'reactome', 'pool']


def catalogue(src):
    return [r for s in POOL for r in json.loads((CAT / f'{s}.json').read_text())] if src == 'pool' else json.loads((CAT / f'{src}.json').read_text())


def clusters(lv, everything=False):
    recs = json.loads((CL / f'{lv}.json').read_text())
    return recs if everything else [r for r in recs if r['panel']]


def shortlist(lv, src, variant='terms'):
    return json.loads((SL / f'{lv}.{variant}.{src}.json').read_text())


def save(lv, arm, picks):
    PK.mkdir(exist_ok=True); p = PK / f'{lv}.{arm}.json'; old = json.loads(p.read_text()) if p.exists() else {}
    old.update(picks); p.write_text(json.dumps(old)); print(lv, arm, len(picks), 'picked,', len(old), 'in file', file=sys.stderr)


def embed_arms():
    for lv in LEVELS:
        recs = clusters(lv, True)
        for src in ALL_SOURCES:
            cat = catalogue(src)
            for variant, arm in (('terms', 'embed'), ('name', 'embed-name')):
                if variant == 'name' and (lv == 'topic' or src not in ('game-icons', 'noto', 'pool')): continue
                sl = shortlist(lv, src, variant); out = {}
                for r in recs:
                    seen = []; top = []
                    for j, s in sl[str(r['id'])]:   # distinct names only (sets hold near-duplicates: "dna", "dna 2")
                        if cat[j]['name'] not in seen: seen.append(cat[j]['name']); top.append((j, s))
                    out[str(r['id'])] = dict(icon=cat[top[0][0]]['id'], name=cat[top[0][0]]['name'], score=top[0][1], alts=[cat[j]['id'] for j, _ in top[1:4]])
                save(lv, f'{arm}.{src}', out)


PROMPT = """You choose a pictogram for clusters of research papers shown in a 3D map. A person who sees ONLY the pictogram (small, one colour) should be able to guess what the cluster is about.

For each cluster below, choose from that cluster's OWN numbered list of available icons (names only; the drawing shows what the name says).
Prefer an icon that depicts the subject itself or a widely known symbol of it. Avoid generic icons (book, gear, chart) when a specific one fits.
{family}
Answer with exactly one line per cluster and nothing else:
<cluster letter>|<pick>|<alternate>,<alternate>|<modifier>|<fit>
- pick: number of the best icon. alternates: the two next best, different in meaning from the pick if possible.
- modifier: a second icon from the same list that adds the most important aspect of the cluster the pick misses (0 if none).
- fit: 3 = shows the subject directly; 2 = clear conventional symbol for it; 1 = loose association; 0 = nothing in the list fits.

{body}"""
FAMILY = "The clusters in this message sit next to each other in the map: give each one a DIFFERENT pick, so neighbours can be told apart.\n"


def parse_lines(reply, n):
    out = {}
    for line in (reply or '').splitlines():
        m = re.match(r'\s*([A-Z])\s*\|\s*(\d+)\s*\|\s*([\d,\s]*)\|\s*(\d+)\s*\|\s*(\d)', line)
        if m: out[ord(m.group(1)) - 65] = (int(m.group(2)), [int(x) for x in re.findall(r'\d+', m.group(3))], int(m.group(4)), int(m.group(5)))
    return out


def batches(recs, family, size=8):
    if not family: return [recs[i:i + size] for i in range(0, len(recs), size)]
    by = {}; ids = {r['id'] for r in recs}; out = []
    if recs and recs[0].get('parent') is not None:
        for r in recs: by.setdefault(r['parent'], []).append(r)
    else:   # level 1 has no parent: chain nearest neighbours into groups
        left = {r['id']: r for r in recs}
        while left:
            r = next(iter(left.values())); g = [left.pop(r['id'])]
            for j in r['near'] + r.get('sib', []):
                if j in left and len(g) < size: g.append(left.pop(j))
            by[r['id']] = g
    for g in by.values(): out += [g[i:i + size] for i in range(0, len(g), size)]
    return out


def llm_arm(src, everything=False, family=False):
    cat = catalogue(src); tag = ('family.' if family else 'llm.') + src
    for lv in LEVELS:
        recs = clusters(lv, everything); sl = shortlist(lv, src); bs = batches(recs, family); prompts = []; lists = []
        for b in bs:
            body = []; ls = []
            for i, r in enumerate(b):
                seen = []; l = []
                for j, s in sl[str(r['id'])]:
                    if cat[j]['name'] not in seen: seen.append(cat[j]['name']); l.append(j)
                ls.append(l); body.append(f"Cluster {chr(65 + i)}: {r['descr']}\n" + ' '.join(f"{k + 1}.{cat[j]['name']}" for k, j in enumerate(l)))
            prompts.append(PROMPT.format(family=FAMILY if family else '', body='\n\n'.join(body))); lists.append(ls)
        replies = cost.many(tag, prompts); out = {}; bad = 0
        for b, ls, rep in zip(bs, lists, replies):
            got = parse_lines(rep, len(b))
            for i, r in enumerate(b):
                l = ls[i]; g = got.get(i)
                if not g or not (1 <= g[0] <= len(l)): bad += 1; continue
                pick, alts, mod, fit = g; alts = [a for a in alts if 1 <= a <= len(l) and a != pick]
                out[str(r['id'])] = dict(icon=cat[l[pick - 1]]['id'], name=cat[l[pick - 1]]['name'], score=fit, alts=[cat[l[a - 1]]['id'] for a in alts],
                                         mod=cat[l[mod - 1]]['id'] if 1 <= mod <= len(l) and mod != pick else None, rest=[cat[j]['id'] for j in l[:12]])
        save(lv, tag, out); print('  unparsed', bad, 'spent so far', cost.spent()['total_usd'], file=sys.stderr)


EMOJI = """You label clusters of research papers in a 3D map with emoji. A person who sees ONLY the emoji (drawn small, in one colour) should be able to guess what the cluster is about.

For each cluster give the three best single emoji, best first (plain Unicode emoji, no flags, no skin tones, no joined sequences), then one modifier emoji that adds the most important aspect the first misses, then a fit number: 3 = shows the subject directly; 2 = clear conventional symbol; 1 = loose association; 0 = no emoji fits.
Answer with exactly one line per cluster and nothing else:
<cluster number>|<emoji><emoji><emoji>|<modifier emoji>|<fit>

{body}"""


def emoji_arm(everything=False):
    cat = json.loads((CAT / 'noto.json').read_text()); by = {r['emoji'].replace('️', ''): r for r in cat}
    for lv in LEVELS:
        recs = clusters(lv, everything); bs = [recs[i:i + 10] for i in range(0, len(recs), 10)]   # 25 a call ran out of answer tokens
        replies = cost.many('emoji', [EMOJI.format(body='\n'.join(f"{i + 1}. {r['descr']}" for i, r in enumerate(b))) for b in bs]); out = {}; lost = 0; n = 0
        for b, rep in zip(bs, replies):
            for line in (rep or '').splitlines():
                m = re.match(r'\s*(\d+)\s*\|([^|]*)\|([^|]*)\|\s*(\d)', line)
                if not m or not (1 <= int(m.group(1)) <= len(b)): continue
                r = b[int(m.group(1)) - 1]; n += 1
                chars = [c for c in m.group(2).replace('️', '').replace('‍', '').strip() if not c.isspace()]
                have = [by[c] for c in chars if c in by]; first_ok = bool(chars) and chars[0] in by
                mods = [by[c] for c in m.group(3).replace('️', '').strip() if c in by]
                if not have: lost += 1; continue
                out[str(r['id'])] = dict(icon=have[0]['id'], name=have[0]['name'], score=int(m.group(4)), alts=[h['id'] for h in have[1:]], mod=mods[0]['id'] if mods and mods[0]['id'] != have[0]['id'] else None,
                                         first_in_font=first_ok, raw=m.group(2).strip())
        save(lv, 'emoji', out); print('  answered', n, 'none of the three in the Noto font', lost, 'spent', cost.spent()['total_usd'], file=sys.stderr)


FIELD = """Choose one pictogram for each broad field of research, from the field's own numbered list of available icons (names only). A person seeing only the pictogram should guess the field. Answer one line per field and nothing else: <letter>|<pick number>

{body}"""


def field_icons(src):
    """One icon per OpenAlex field (26), picked by the model from the 30 retrieved by embedding."""
    p = PK / f'field.{src}.json'
    if p.exists(): return json.loads(p.read_text())
    sys.path.insert(0, str(Path(__file__).resolve().parent)); import embed as E
    fields = sorted({r['field'] for r in clusters('topic', True)}); cat = catalogue(src); sim = E.sims(E.embed(fields), src); out = {}
    for s in range(0, len(fields), 13):
        fs = fields[s:s + 13]; ls = []
        for i, f in enumerate(fs):
            seen = []; l = []
            for j in np.argsort(-sim[s + i])[:40]:
                if cat[j]['name'] not in seen and len(l) < 30: seen.append(cat[j]['name']); l.append(int(j))
            ls.append(l)
        rep = cost.call('field.' + src, FIELD.format(body='\n\n'.join(f"Field {chr(65 + i)}: {f}\n" + ' '.join(f"{k + 1}.{cat[j]['name']}" for k, j in enumerate(l)) for i, (f, l) in enumerate(zip(fs, ls)))))
        for m in re.finditer(r'([A-Z])\s*\|\s*(\d+)', rep):
            i = ord(m.group(1)) - 65
            if i < len(fs) and 1 <= int(m.group(2)) <= len(ls[i]): c = cat[ls[i][int(m.group(2)) - 1]]; out[fs[i]] = dict(icon=c['id'], name=c['name'])
    PK.mkdir(exist_ok=True); p.write_text(json.dumps(out, indent=1)); return out


# icons whose NAME fits but whose DRAWING means something else: "cancer" is the zodiac crab sign in both Noto Emoji and
# game-icons, and the model (which only reads names) gave it to oncology clusters. Found by looking; there may be more.
BLOCK_NAMES = {'aries', 'taurus', 'gemini', 'cancer', 'leo', 'virgo', 'libra', 'scorpio', 'scorpius', 'sagittarius', 'capricorn', 'aquarius', 'pisces', 'ophiuchus'}
_names = {}


def icon_name(icon_id):
    if not _names:
        for s in set(ALL_SOURCES) - {'pool'}:
            for r in json.loads((CAT / f'{s}.json').read_text()): _names[r['id']] = r['name']
    return _names[icon_id]


def dedupe(recs, picks):
    """Greedy: clusters in order of fit (best first, then larger); a pick already used by a nearer sibling is swapped
    for the first free alternate the model named; with none free the duplicate stays (flag 'dup': show a modifier or the name)."""
    out = {}; by = {str(r['id']): r for r in recs}; order = sorted((k for k in picks if k in by), key=lambda k: (-picks[k]['score'], -by[k].get('size', 0)))
    moved = 0
    for k in order:
        p = picks[k]; taken = {out[str(j)]['icon'] for j in by[k].get('near', []) if str(j) in out}
        cands = [p['icon']] + p.get('alts', [])   # only the model's own alternates: falling back to the rest of the retrieved list gave wrong icons (fish biology -> 'psychology')
        ok = [c for c in cands if icon_name(c) not in BLOCK_NAMES]; cands = ok or cands
        free = [c for c in dict.fromkeys(cands) if c not in taken]
        icon = free[0] if free else cands[0]; moved += icon != p['icon']
        out[k] = dict(icon=icon, score=p['score'], alts=[c for c in dict.fromkeys(cands) if c != icon][:3], moved=icon != p['icon'], first=p['icon'], dup=not free, mod=p.get('mod'))
    return out, moved


def derive():
    names = {}
    for s in set(ALL_SOURCES) - {'pool'}:
        for r in json.loads((CAT / f'{s}.json').read_text()): names[r['id']] = r['name']
    for lv in LEVELS:
        recs = clusters(lv, True)
        for p in sorted(PK.glob(f'{lv}.llm.*.json')) + sorted(PK.glob(f'{lv}.family.*.json')) + [PK / f'{lv}.emoji.json']:
            if not p.exists(): continue
            arm = p.name[len(lv) + 1:-5]; src = arm.split('.', 1)[1] if '.' in arm else 'noto'; picks = json.loads(p.read_text())
            if arm.startswith('llm.') and (PK / f'{lv}.embed.{src}.json').exists():   # a panel cluster whose answer could not be parsed takes the embedding match as a weak pick
                emb = json.loads((PK / f'{lv}.embed.{src}.json').read_text()); picks = dict(picks)
                for r in recs:
                    if r['panel'] and str(r['id']) not in picks: e = emb[str(r['id'])]; picks[str(r['id'])] = dict(icon=e['icon'], name=e['name'], score=1, alts=e['alts'][:2], mod=None)
            if arm.startswith('llm.') or arm == 'emoji':
                save(lv, f'pair-llm.{src}' if arm != 'emoji' else 'pair-emoji', {k: dict(icon=v['icon'], mod=v['mod'], name=v['name'] + (' + ' + names[v['mod']] if v.get('mod') else ''), score=v['score'], alts=v['alts']) for k, v in picks.items()})
                d, moved = dedupe(recs, picks)
                for v in d.values(): v['name'] = names[v['icon']]
                save(lv, f'dedupe.{src}' if arm != 'emoji' else 'dedupe-emoji', d); print('   moved', moved, file=sys.stderr)
            if arm.startswith('llm.') and src in ('game-icons', 'pool', 'noto'):
                fi = field_icons(src); by = {str(r['id']): r for r in recs}
                save(lv, f'pair-field.{src}', {k: dict(icon=v['icon'], mod=fi.get(by[k]['field'], {}).get('icon'), name=fi.get(by[k]['field'], {}).get('name', '?') + ' + ' + v['name'], score=v['score'], alts=v['alts']) for k, v in picks.items()})


if __name__ == '__main__':
    cmd = sys.argv[1]; everything = 'all' in sys.argv[2:]
    if cmd == 'embed': embed_arms()
    elif cmd == 'llm': llm_arm(sys.argv[2], everything)
    elif cmd == 'family': llm_arm(sys.argv[2], everything, family=True)
    elif cmd == 'emoji': emoji_arm(everything)
    elif cmd == 'derive': derive()
