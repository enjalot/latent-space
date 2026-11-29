"""Assemble the static gallery at <site>/icons/ from the experiment outputs (<site>, <icons>, <hf_home>: configs/text.toml).

  HF_HOME=<hf_home> python pipeline/icons/build_page.py

Copies experiments/text-lab/icons/{index.html, icons.css, icons.js}, the shared experiments/explainers/gallery.css and the vendored
three.js; writes data/page.json (panel clusters, every arm's pick, the outlines of every icon shown, scores, survey,
failures, atlas numbers) and copies the baked atlas (atlas/all). Nothing on the page loads from outside its folder.
"""
import json, shutil, sys, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import draw, cost  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

REPO = Path(__file__).resolve().parents[2]; ROOT = S.icons; SITE = S.site / 'icons'
CL = ROOT / 'clusters'; PK = ROOT / 'picks'; JD = ROOT / 'judge'; CAT = ROOT / 'catalog'
DOMAIN = {**{f: 'Life' for f in ['Agricultural and Biological Sciences', 'Biochemistry, Genetics and Molecular Biology', 'Immunology and Microbiology', 'Neuroscience', 'Pharmacology, Toxicology and Pharmaceutics']},
          **{f: 'Social' for f in ['Arts and Humanities', 'Business, Management and Accounting', 'Decision Sciences', 'Economics, Econometrics and Finance', 'Psychology', 'Social Sciences']},
          **{f: 'Health' for f in ['Medicine', 'Nursing', 'Veterinary', 'Dentistry', 'Health Professions']}}
ABSTRACT = {'Mathematics', 'Economics, Econometrics and Finance', 'Arts and Humanities', 'Social Sciences', 'Business, Management and Accounting', 'Decision Sciences', 'Psychology'}
SRC_ARMS = [['embed.game-icons', 'game'], ['embed.noto', 'noto'], ['embed.openmoji', 'openmoji'], ['embed.material', 'material'], ['embed.tabler', 'tabler'], ['embed.phosphor', 'phosphor'], ['embed.lucide', 'lucide'], ['embed.fontawesome', 'fa'], ['embed.healthicons', 'health']]
METHOD_ARMS = [['embed.pool', 'embed'], ['llm.pool', 'model'], ['dedupe.pool', 'dedupe'], ['family.pool', 'family'], ['llm.game-icons', 'game'], ['llm.noto', 'noto'], ['emoji', 'emoji'], ['pair-llm.pool', 'pair'], ['pair-field.pool', 'field +']]
LABEL = {'embed': 'embedding match', 'embed-name': 'embedding match, sign only', 'llm': 'model picks from 30', 'dedupe': 'model picks from 30, siblings de-duplicated', 'family': 'model picks a family together',
         'emoji': 'model writes emoji (Noto glyphs)', 'dedupe-emoji': 'model writes emoji, siblings de-duplicated', 'pair-llm': 'pair: pick + modifier', 'pair-emoji': 'pair: two emoji', 'pair-field': 'pair: field icon + pick'}
SRCNAME = {'pool': 'pool (game-icons + Noto + Material)', 'game-icons': 'game-icons', 'noto': 'Noto Emoji', 'openmoji': 'OpenMoji', 'material': 'Material Symbols', 'tabler': 'Tabler', 'phosphor': 'Phosphor', 'lucide': 'Lucide',
           'fontawesome': 'Font Awesome', 'healthicons': 'Health Icons', 'bioicons': 'Bioicons', 'reactome': 'Reactome'}
CONCEPTS = ['microscope', 'DNA', 'atom', 'brain', 'heart', 'book', 'scales of justice', 'money', 'globe', 'plant', 'computer', 'music']


def load(p): return json.loads(p.read_text()) if p.exists() else {}


def arm_label(a):
    m, _, s = a.partition('.'); return f"{SRCNAME.get(s, s)} · {LABEL.get(m, m)}" if s else LABEL.get(m, m)


def main():
    SITE.mkdir(parents=True, exist_ok=True); (SITE / 'data').mkdir(exist_ok=True); (SITE / 'img').mkdir(exist_ok=True)
    for f in ('index.html', 'icons.css', 'icons.js'): shutil.copy(REPO / 'experiments/text-lab/icons' / f, SITE / f)
    shutil.copy(REPO / 'experiments/explainers/gallery.css', SITE / 'gallery.css')
    (SITE / 'vendor/three').mkdir(parents=True, exist_ok=True)
    for f in ('three.module.min.js', 'three.core.min.js', 'LICENSE'): shutil.copy(REPO / 'visualizer/world3d/shared/vendor/three' / f, SITE / 'vendor/three' / f)
    icons = []; index = {}
    def ix(icon_id):
        if icon_id is None: return -1
        if icon_id not in index:
            r = draw.record(icon_id); index[icon_id] = len(icons); icons.append(dict(id=icon_id, name=r['name'], src=SRCNAME.get(r['source'], r['source']), d=draw.path(icon_id)))
        return index[icon_id]
    rel = load(JD / 'relevance.json'); gr = load(JD / 'guess.random.json'); gs = load(JD / 'guess.sibling.json'); fails = load(JD / 'failures.json')
    scores = json.loads((REPO / 'studies/text/icons/scores.json').read_text()); levels = {}; labels = {}
    l2 = json.loads((CL / 'l2.json').read_text())
    for lv, title in (('l1', 'level 1, 152 containers'), ('l2', 'level 2, sub-containers of 27 containers'), ('topic', 'OpenAlex topic names of 16 subfields (stand-in for fine names)')):
        allrecs = json.loads((CL / f'{lv}.json').read_text()); byid = {r['id']: r for r in allrecs}; recs = [r for r in allrecs if r['panel']]
        arms = {a: load(PK / f'{lv}.{a}.json') for a, _ in SRC_ARMS + METHOD_ARMS}; out = []
        for r in recs:
            if lv == 'l1':
                kids = sorted((x for x in l2 if x['parent'] == r['id']), key=lambda x: -x['size']); tot = sum(x['size'] for x in kids) or 1; toc = [[x['name'], round(x['size'] / tot, 3)] for x in kids[:5]]
            elif lv == 'l2': toc = [[t['label'], t['share']] for t in r['topics']]
            else: toc = [[byid[j]['name'], 1] for j in r.get('near', [])]
            sh = [[s['label'], s['share']] for s in r['subfields']] if lv != 'topic' else [[r['subfield'], 1.0]]
            p = {}
            for a, picks in arms.items():
                v = picks.get(str(r['id']))
                if not v: continue
                k = f"{r['id']}|{v['name']}"; p[a] = [ix(v['icon']), ix(v.get('mod')) if a.startswith('pair') else -1, v.get('score', -1), rel.get(lv, {}).get(k, -1), gr.get(lv, {}).get(k, -1), gs.get(lv, {}).get(k, -1)]
            out.append(dict(id=r['id'], name=r['name'], terms=r.get('terms') or ([r['subfield']] if lv == 'topic' else []), field=r['field'], dom=DOMAIN.get(r['field'], 'Physical'), abs=r['field'] in ABSTRACT, size=r['size'], sh=sh, toc=toc, p=p))
        levels[lv] = dict(label=title, clusters=out, failIds=[f['id'] for f in fails.get(lv, [])])
        for a in scores[lv]['arms']: labels[a] = arm_label(a)
        for f in fails.get(lv, []): f['icon'] = ix(f['icon'])
    # one row of twelve subjects per source
    import embed as E
    q = E.embed(CONCEPTS); rows = []; survey = json.loads((CAT / 'survey.json').read_text())
    for s in E.SOURCES:
        cat = E.catalogue(s); top = E.sims(q, s).argmax(1); cells = []
        for j in top:
            r = cat[int(j)]
            if s in ('bioicons', 'reactome'):   # colour illustrations: shown as small pictures, drawn by resvg from the file
                import resvg_py
                name = f"{s}-{abs(hash(r['id'])) % 10**9}.png"; dst = SITE / 'img' / name; name = f"{s}-{''.join(ch if ch.isalnum() else '_' for ch in r['id'])[-60:]}.png"; dst = SITE / 'img' / name
                if not dst.exists():
                    try:
                        if s == 'reactome':
                            sp = ROOT / 'sources/reactome/svg' / (r['id'].split(':')[1] + '.svg'); sp.parent.mkdir(exist_ok=True)
                            if not sp.exists(): sp.write_bytes(urllib.request.urlopen(urllib.request.Request(r['url'], headers={'User-Agent': 'icon-study/0.1 (research script)'}), timeout=60).read())
                        else: sp = ROOT / 'sources' / r['path']
                        dst.write_bytes(bytes(resvg_py.svg_to_bytes(svg_path=str(sp), width=88)))
                    except Exception as e: print('no picture for', r['id'], repr(e)[:80], file=sys.stderr)
                cells.append(dict(name=r['name'], img=f'img/{name}' if dst.exists() else None, i=-1))
            else: cells.append(dict(name=r['name'], i=ix(r['id'])))
        rows.append(dict(src=s, title=survey[s]['title'], cells=cells))
    reuse = load(ROOT / 'final/reuse.json'); R = reuse.get('reuse', {}); man = load(ROOT / 'atlas/all/manifest.json')
    if man:
        dst = SITE / 'atlas/all'; dst.mkdir(parents=True, exist_ok=True)
        for f in (ROOT / 'atlas/all').iterdir(): shutil.copy(f, dst / f.name)
    final_l1 = load(ROOT / 'final/openalex-s5b/l1/picks.json').get('picks', {})
    good = [v['icon'] for v in final_l1.values() if v['score'] == 3]   # one solid silhouette and one line drawing for the size test
    sample = ([i for i in good if i.startswith('game-icons')][:1] + [i for i in good if i.startswith('material')][:1]) or list(man.get('icons', {}))[:2]
    note = (f"The recommended picks need {R['l1']['distinct']} distinct icons for the {R['l1']['uses']} containers, {R['l2']['distinct']} for the {R['l2']['uses']:,} sub-containers and {R['fine']['distinct']:,} for the {R['fine']['uses']:,} fine nodes "
            f"(a fine node takes the icon of its majority OpenAlex topic: {R['fine']['uses_per_icon']} uses per icon; {R['fine']['icons_for']['80']} icons cover 80% of fine nodes). Distance field: {man['meta']['msdf']['em_px']} px per icon, range {man['meta']['msdf']['distance_range_px']} px, "
            f"made by msdfgen through msdf-bmfont-xml from a font built out of the outlines. The page's WebGL panels read atlas/all.") if R and man else 'atlas not built yet'
    by_auth = {}
    for i, m in man.get('icons', {}).items():
        if m['source'] == 'game-icons': by_auth[m['author']] = by_auth.get(m['author'], 0) + 1
    credits = ("Credits. Game-icons.net icons (CC BY 3.0) by " + ', '.join(f"{a} ({n})" for a, n in sorted(by_auth.items(), key=lambda kv: -kv[1])) + ". Noto Emoji © Google, SIL Open Font License 1.1. Material Symbols © Google, Apache 2.0. "
               "OpenMoji (CC BY-SA 4.0), Lucide (ISC), Tabler and Phosphor (MIT), Font Awesome Free (CC BY 4.0), Health Icons (CC0), Bioicons (per-icon licences), Reactome icon library (CC BY 4.0) are shown for comparison only. three.js MIT.")
    s2 = scores['l2']['arms']; best = s2.get('dedupe.pool', {})
    failtext = (f"Guessability by the majority field of the cluster, for the method selected in the bar (falls back to the recommended one). Below: the worst cases of the recommended method on this level: icons the judge rated 0 or 1, or that it could not match even against random clusters, "
                f"each with the two fallbacks that need no drawing (monogram and field swatch). On level 2 the recommended method is guessed {round(100 * (best.get('guess_sibling_abstract') or 0))}% of the time among siblings in abstract fields "
                f"(mathematics, economics, humanities, social sciences, business, decision sciences, psychology; n = {best.get('guess_sibling_abstract_n')}) against {round(100 * (best.get('guess_sibling_concrete') or 0))}% in the others (n = {best.get('guess_sibling_concrete_n')}).")
    page = dict(levels=levels, icons=icons, srcArms=SRC_ARMS, methodArms=METHOD_ARMS, armLabels=labels, scores=scores, survey=survey, coverage=load(ROOT / 'coverage.json'), concepts=dict(terms=CONCEPTS, rows=rows),
                failures=fails, failText=failtext, atlas=dict(shown='all', sets=reuse.get('sets', []), note=note, sample=sample, reuse=R), credits=credits, cost=cost.spent())
    (SITE / 'data/page.json').write_text(json.dumps(page, separators=(',', ':'))); print('page.json', (SITE / 'data/page.json').stat().st_size, 'bytes;', len(icons), 'icon outlines', file=sys.stderr)


def real_names():
    """data/names.json: the picks on the naming track's final names (both datasets): scores, atlas sizes, 48 panel nodes a level."""
    import names as N
    out = dict(datasets={}, icons=[]); index = {}
    def ix(i):
        if i not in index: r = draw.record(i); index[i] = len(out['icons']); out['icons'].append(dict(name=r['name'], src=SRCNAME.get(r['source'], r['source']), d=draw.path(i)))
        return index[i]
    for ds in ('openalex', 'wikipedia'):
        fin = ROOT / 'final' / ds
        if not (fin / 'scores.json').exists(): continue
        D = dict(scores=json.loads((fin / 'scores.json').read_text()), sizes={k: v for k, v in json.loads((ROOT / 'atlas' / ds / 'sizes.json').read_text()).items() if k != 'region'}, levels={}, meta={})
        D['sizes']['region'] = {k: v for k, v in json.loads((ROOT / 'atlas' / ds / 'sizes.json').read_text())['region'].items() if k != 'per_region'}
        for lv in N.LEVELS:
            pk = json.loads((fin / f'picks.{lv}.json').read_text()); P = pk['picks']; J = json.loads((fin / f'judge.{lv}.json').read_text()); recs = N.read(N.NAMING / ds / 'final', lv); D['meta'][lv] = pk['meta']
            D['levels'][lv] = [dict(name=recs[i]['name'], long=recs[i].get('long') or '', hints=N.clean_hints(recs[i]), i=ix(P[str(i)]['icon']), method=P[str(i)]['method'], score=P[str(i)]['score'], fb=P[str(i)]['fallback'],
                                    rel=J['relevance'].get(str(i), -1), seen=J['seen'].get(str(i), -1)) for i in J['panel'][:48]]
        out['datasets'][ds] = D
    (SITE / 'data/names.json').write_text(json.dumps(out, separators=(',', ':'))); print('names.json', (SITE / 'data/names.json').stat().st_size, file=sys.stderr)


if __name__ == '__main__':
    main(); real_names()
