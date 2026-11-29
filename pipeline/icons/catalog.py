"""Read every downloaded icon set (as data only: nothing from the downloads is imported or run) and write one
catalogue per source: id, human name, the text used for retrieval (name + tags + category), where the drawing is,
its licence and author.

  python -I pipeline/icons/catalog.py            -> <icons>/catalog/<source>.json, survey.json

Sources live in <icons>/sources/<source>/ (<icons>: `icons` in configs/text.toml) (see the README there for the download commands).
"""
import json, re, sys
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ROOT = S.icons; SRC = ROOT / 'sources'; OUT = ROOT / 'catalog'

# what each source is, its licence and what the licence asks of us
INFO = {
    'noto': dict(title='Noto Emoji (monochrome font)', kind='emoji', licence='OFL-1.1', url='https://github.com/google/fonts/tree/main/ofl/notoemoji',
                 duty='Keep the OFL text with the font or anything derived from its outlines; do not sell the font alone. No credit line needed in the app.', style='filled glyphs, one colour'),
    'openmoji': dict(title='OpenMoji 16 (black line set)', kind='emoji', licence='CC-BY-SA-4.0', url='https://openmoji.org',
                     duty='Credit "OpenMoji, the open-source emoji and icon project. License: CC BY-SA 4.0" and share any changed drawings under the same licence.', style='2 px line art on a 72 grid'),
    'lucide': dict(title='Lucide', kind='interface', licence='ISC (parts MIT, from Feather)', url='https://lucide.dev', duty='Keep the licence notice in the source distribution. No visible credit needed.', style='2 px strokes on a 24 grid'),
    'phosphor': dict(title='Phosphor Icons', kind='interface', licence='MIT', url='https://phosphoricons.com', duty='Keep the licence notice. No visible credit needed.', style='six weights; regular used here'),
    'tabler': dict(title='Tabler Icons', kind='interface', licence='MIT', url='https://tabler.io/icons', duty='Keep the licence notice. No visible credit needed.', style='2 px strokes on a 24 grid, plus a filled subset'),
    'material': dict(title='Material Symbols (outlined, weight 400)', kind='interface', licence='Apache-2.0', url='https://fonts.google.com/icons', duty='Keep the licence and notice. No visible credit needed.', style='filled paths on a 960 grid'),
    'fontawesome': dict(title='Font Awesome Free 7 (solid)', kind='interface', licence='CC-BY-4.0 (icons)', url='https://fontawesome.com', duty='Credit Font Awesome with a link to its licence (the comment embedded in each file counts when files ship unchanged; a baked atlas needs a credit line).', style='solid glyphs'),
    'game-icons': dict(title='Game-icons.net', kind='pictographic', licence='CC-BY-3.0 (two authors CC0)', url='https://game-icons.net', duty='Credit each author whose icon is used, e.g. "Icons by Lorc, Delapouite and contributors, game-icons.net, CC BY 3.0". The manifest carries the author per icon.', style='solid silhouettes on a 512 grid'),
    'healthicons': dict(title='Health Icons', kind='science', licence='CC0-1.0', url='https://healthicons.org', duty='None (public domain dedication).', style='filled and outline, 48 grid'),
    'bioicons': dict(title='Bioicons', kind='science', licence='mixed per icon: CC0, CC-BY 3.0/4.0, CC-BY-SA 3.0/4.0, MIT, BSD', url='https://bioicons.com', duty='Per icon: credit the author for CC-BY; CC-BY-SA also forces the same licence on changed drawings. Multi-colour illustrations.', style='colour illustrations'),
    'reactome': dict(title='Reactome icon library', kind='science', licence='CC-BY-4.0', url='https://reactome.org/icon-lib', duty='Credit Reactome and the designer named per icon.', style='colour illustrations of proteins, compounds, cell parts'),
}


def clean(s): return re.sub(r'\s+', ' ', re.sub(r'[-_]+', ' ', s)).strip()


def lucide():
    p = SRC / 'lucide/pkg/package'; tags = json.loads((p / 'tags.json').read_text())
    for f in sorted((p / 'icons').glob('*.svg')):
        n = f.stem; yield dict(name=clean(n), tags=tags.get(n, []), path=str(f.relative_to(SRC)))


def phosphor():
    p = SRC / 'phosphor/pkg/package'; src = (p / 'dist/index.mjs').read_text(); meta = {}
    for m in re.finditer(r'name: "([^"]+)",\s*pascal_name: "[^"]+",\s*categories: \[([^\]]*)\],.*?tags: \[([^\]]*)\]', src, re.S):
        meta[m.group(1)] = (re.findall(r'e\.(\w+)', m.group(2)), [t for t in re.findall(r'"([^"]+)"', m.group(3)) if '*' not in t])
    for f in sorted((p / 'assets/regular').glob('*.svg')):
        n = f.stem; cats, tags = meta.get(n, ([], []))
        if 'BRAND' in cats: continue
        yield dict(name=clean(n), tags=tags, cat=' '.join(c.lower() for c in cats), path=str(f.relative_to(SRC)))


def tabler():
    p = SRC / 'tabler/pkg/package'; meta = json.loads((p / 'icons.json').read_text())
    for n, m in sorted(meta.items()):
        if n.startswith('brand-') or m.get('category') == 'Brand' or 'outline' not in m['styles']: continue
        yield dict(name=clean(n), tags=[str(t) for t in m.get('tags', [])], cat=m.get('category') or '', path=str((p / 'icons/outline' / f'{n}.svg').relative_to(SRC)))


def material():
    p = SRC / 'material-symbols'; meta = {i['name']: i for i in json.loads((p / 'meta/icons.json').read_text())['icons'] if 'Material Symbols Outlined' not in i.get('unsupported_families', [])}
    for f in sorted((p / 'pkg/package/outlined').glob('*.svg')):
        n = f.stem
        if n.endswith('-fill'): continue
        m = meta.get(n.replace('-', '_'), {})
        yield dict(name=clean(n), tags=[t for t in m.get('tags', []) if len(t) > 2][:14], cat=' '.join(m.get('categories', [])), path=str(f.relative_to(SRC)))


def fontawesome():
    import yaml
    p = SRC / 'fontawesome/pkg/package'; meta = yaml.safe_load((p / 'metadata/icons.yml').read_text())
    for n, m in sorted(meta.items()):
        if 'solid' not in m.get('styles', []): continue
        yield dict(name=clean(m.get('label') or n).lower(), tags=[str(t) for t in (m.get('search') or {}).get('terms', [])][:14], path=str((p / 'svgs/solid' / f'{n}.svg').relative_to(SRC)))


def game_icons():
    p = SRC / 'game-icons/repo/icons-master'
    for f in sorted(p.glob('*/*.svg')):
        if re.fullmatch(r'abstract-\d+', f.stem): continue   # 121 unnamed abstract shapes: no subject to retrieve by (kept in mind as patterns)
        yield dict(key=f'{f.parent.name}/{f.stem}', name=clean(f.stem), tags=[], author=f.parent.name, path=str(f.relative_to(SRC)),
                   licence='CC0-1.0' if f.parent.name in ('viscious-speed', 'zeromancer') else 'CC-BY-3.0')


def healthicons():
    p = SRC / 'healthicons/pkg/package/public/icons'
    for m in json.loads((p / 'meta-data.json').read_text()):
        f = p / 'svg/filled' / f"{m['path']}.svg"
        if f.exists(): yield dict(key=m['path'], name=m['title'].lower(), tags=[t for t in m['tags'] if ':' not in t], cat=m['category'], path=str(f.relative_to(SRC)))


def openmoji():
    p = SRC / 'openmoji'
    for m in json.loads((p / 'openmoji.json').read_text()):
        if m['skintone'] or m['group'] in ('flags', 'extras-unicode', 'component') or m['subgroups'] in ('brand', 'flags', 'subdivision-flag', 'regional-indicator'): continue
        f = p / 'black' / f"{m['hexcode']}.svg"
        if not f.exists(): continue
        tags = [t.strip() for t in (m['tags'] + ',' + m['openmoji_tags']).split(',') if t.strip()]
        yield dict(key=m['hexcode'], name=m['annotation'].lower(), tags=tags[:14], cat=m['subgroups'].replace('-', ' '), emoji=m['emoji'], author=m['openmoji_author'], path=str(f.relative_to(SRC)))


def noto():
    from fontTools.ttLib import TTFont
    cmap = TTFont(SRC / 'noto-emoji/NotoEmoji-wght.ttf').getBestCmap()
    for m in json.loads((SRC / 'emojibase/pkg/package/en/data.json').read_text()):
        cps = [int(h, 16) for h in m['hexcode'].split('-') if h != 'FE0F']
        if len(cps) != 1 or cps[0] not in cmap or m.get('group') in (None, 2, 9): continue   # single code points only; no components, no flags
        yield dict(key=m['hexcode'], name=m['label'].lower(), tags=m.get('tags', [])[:14], emoji=m['emoji'], glyph=cmap[cps[0]], path='noto-emoji/NotoEmoji-wght.ttf')


def bioicons():
    p = SRC / 'bioicons/repo/bioicons-main/static/icons'
    for m in json.loads((p / 'icons.json').read_text()):
        f = p / m['license'] / m['category'] / m['author'] / f"{m['name']}.svg"
        if m['category'] in ('Machine_Learning',): continue   # product logos
        yield dict(key=f"{m['category']}/{m['author']}/{m['name']}", name=clean(m['name']).lower(), tags=[], cat=clean(m['category']).lower(), author=m['author'], licence=m['license'], path=str(f.relative_to(SRC)) if f.exists() else None)


def reactome():
    d = json.loads((SRC / 'reactome/icons-meta.json').read_text())
    for m in (x for r in d['results'] for x in r['entries']):
        yield dict(key=m['stId'], name=re.sub(r'<[^>]+>', '', m['name']), tags=[re.sub(r'<[^>]+>', '', m.get('summation') or '')[:80]], cat=' '.join(m.get('iconCategories', [])).replace('_', ' '),
                   author=m.get('iconDesignerName'), path=None, url=f"https://reactome.org/icon/{m['stId']}.svg")


READERS = {'noto': noto, 'openmoji': openmoji, 'lucide': lucide, 'phosphor': phosphor, 'tabler': tabler, 'material': material, 'fontawesome': fontawesome,
           'game-icons': game_icons, 'healthicons': healthicons, 'bioicons': bioicons, 'reactome': reactome}


def main():
    OUT.mkdir(exist_ok=True); survey = {}
    for src, fn in READERS.items():
        rows = []
        for r in fn():
            key = r.pop('key', None) or r['name'].replace(' ', '-'); r['id'] = f'{src}:{key}'; r['source'] = src
            tags = [t for t in dict.fromkeys(clean(str(t)).lower() for t in r.get('tags', [])) if t and t != r['name']]
            r['tags'] = tags; r['text'] = r['name'] + ('. ' + ', '.join(tags[:12]) if tags else '') + (f" ({r['cat'].lower()})" if r.get('cat') else '')
            r.setdefault('licence', INFO[src]['licence']); rows.append(r)
        (OUT / f'{src}.json').write_text(json.dumps(rows))
        survey[src] = dict(INFO[src], icons=len(rows), with_tags=sum(1 for r in rows if r['tags']), with_drawing=sum(1 for r in rows if r.get('path')),
                           licences=dict(Counter(r['licence'] for r in rows)) if src in ('bioicons', 'game-icons') else None,
                           authors=len({r.get('author') for r in rows if r.get('author')}) or None)
        print(src, survey[src]['icons'], 'icons;', survey[src]['with_tags'], 'with tags', file=sys.stderr)
    (OUT / 'survey.json').write_text(json.dumps(survey, indent=1))


if __name__ == '__main__':
    main()
