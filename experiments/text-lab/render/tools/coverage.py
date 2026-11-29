"""Which characters do the titles actually use, and which typefaces have them?
Counts code points over the 2,000,000 OpenAlex titles of /data2/hunt-lab/scale/openalex-2m and over the distinct article
titles of N Wikipedia shards, then for each candidate face reports the share of characters and of whole titles it can draw,
alone and with the Noto Sans + Noto Sans Math fallback. Writes coverage.json and charset.txt (the set the atlases bake).
  venv/bin/python coverage.py   (CPU, about a minute)"""
import json, sys, unicodedata, collections, glob
import numpy as np, pyarrow.parquet as pq
from fontTools.ttLib import TTFont
R = '/data2/hunt-lab/text/render/'
F = R + 'fonts/'
FACES = {'Inter': F + 'inter/extras/ttf/Inter-Regular.ttf', 'IBM Plex Sans Condensed': F + 'IBMPlexSansCondensed-Regular.ttf', 'Overpass': F + 'Overpass-Regular.ttf',
         'Atkinson Hyperlegible Next': F + 'AtkinsonHyperlegibleNext-Regular.ttf', 'Noto Sans': F + 'NotoSans-Regular.ttf', 'Noto Sans Math': F + 'NotoSansMath-Regular.ttf'}
cmaps = {k: set(TTFont(v, lazy=True).getBestCmap()) for k, v in FACES.items()}

def openalex():
    off = np.load('/data2/hunt-lab/scale/openalex-2m/titles.offsets.u64.npy'); blob = open('/data2/hunt-lab/scale/openalex-2m/titles.utf8.bin', 'rb').read()
    return [blob[int(off[i]):int(off[i + 1])].decode('utf8', 'replace') for i in range(len(off) - 1)]
def wikipedia(shards=4):
    seen = dict()
    for p in sorted(glob.glob('/data/chunks/wikipedia-en-chunked-120/train/*.parquet'))[:shards]:
        for t in pq.read_table(p, columns=['title']).column('title').to_pylist(): seen[t] = 1
    return list(seen)

def block(cp):
    if cp < 0x80: return 'ASCII'
    if cp < 0x250: return 'Latin accents (Latin-1, Extended A/B)'
    if 0x370 <= cp < 0x400 or 0x1F00 <= cp < 0x2000: return 'Greek'
    if 0x400 <= cp < 0x530: return 'Cyrillic'
    if 0x2000 <= cp < 0x2070: return 'General punctuation (dashes, quotes, spaces)'
    if 0x2070 <= cp < 0x20D0: return 'Superscripts, subscripts, currency'
    if 0x2100 <= cp < 0x2200: return 'Letterlike, arrows, number forms'
    if 0x2200 <= cp < 0x2300 or 0x27C0 <= cp < 0x27F0 or 0x2980 <= cp < 0x2B00 or 0x1D400 <= cp < 0x1D800: return 'Maths operators and alphanumerics'
    if 0x300 <= cp < 0x370: return 'Combining marks'
    if 0x3040 <= cp < 0x3100 or 0x3400 <= cp < 0xA000 or 0xF900 <= cp < 0xFB00 or 0x20000 <= cp < 0x30000 or 0x3000 <= cp < 0x3040 or 0xFF00 <= cp < 0xFFF0: return 'Chinese / Japanese'
    if 0xAC00 <= cp < 0xD7B0 or 0x1100 <= cp < 0x1200: return 'Korean'
    if 0x590 <= cp < 0x780: return 'Hebrew / Arabic'
    if 0xE00 <= cp < 0xE80: return 'Thai'
    if 0x900 <= cp < 0xE00: return 'Indic'
    return 'Other'

out = {}
counts_all = collections.Counter()
for name, titles in (('openalex-2m', openalex()), ('wikipedia-titles', wikipedia())):
    titles = [unicodedata.normalize('NFC', t) for t in titles]
    cnt = collections.Counter(); 
    for t in titles: cnt.update(t)
    cnt = {ord(c): n for c, n in cnt.items() if not c.isspace() and ord(c) >= 0x20}
    total = sum(cnt.values()); lens = np.array([len(t) for t in titles])
    rec = dict(titles=len(titles), characters=total, distinct=len(cnt), length=dict(median=float(np.median(lens)), p10=float(np.percentile(lens, 10)), p90=float(np.percentile(lens, 90)), p99=float(np.percentile(lens, 99)), max=int(lens.max())))
    bl = collections.Counter(); bd = collections.Counter()
    for cp, n in cnt.items(): bl[block(cp)] += n; bd[block(cp)] += 1
    rec['blocks'] = {k: dict(share=bl[k] / total, distinct=bd[k]) for k in sorted(bl, key=lambda k: -bl[k])}
    rec['faces'] = {}
    for face, cm in cmaps.items():
        for label, have in ((face, cm), (face + ' + Noto Sans + Noto Sans Math', cm | cmaps['Noto Sans'] | cmaps['Noto Sans Math'])):
            if face.startswith('Noto') and label != face: continue
            ok = sum(n for cp, n in cnt.items() if cp in have)
            whole = sum(1 for t in titles if all(ord(c) in have or c.isspace() for c in t))
            rec['faces'][label] = dict(character_share=ok / total, whole_title_share=whole / len(titles), distinct_drawn=sum(1 for cp in cnt if cp in have))
    out[name] = rec; counts_all.update(cnt)
    print(name, json.dumps({k: v for k, v in rec.items() if k != 'faces'}, ensure_ascii=False)[:900]); [print('  ', k, v) for k, v in rec['faces'].items()]

# the baked set: every code point seen at least MIN times in either corpus that the face or the fallback pair can draw,
# plus printable ASCII and a few we always want (ellipsis, dashes, the white square used for anything missing)
MIN = 5
fallback = cmaps['Noto Sans'] | cmaps['Noto Sans Math']
always = set(range(0x20, 0x7F)) | {0x2026, 0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D, 0xB7, 0x25A1, 0xD7, 0x2192}
common = {cp for cp, n in counts_all.items() if n >= MIN and unicodedata.category(chr(cp))[0] != 'M'} | always
charset = sorted(cp for cp in common if cp in fallback or any(cp in cmaps[f] for f in ('Inter', 'IBM Plex Sans Condensed', 'Overpass', 'Atkinson Hyperlegible Next')))
dropped = sorted(((counts_all[cp], cp) for cp in common if cp not in charset), reverse=True)
tot = sum(counts_all.values())
out['charset'] = dict(min_count=MIN, size=len(charset), character_share=sum(counts_all[cp] for cp in charset) / tot,
    seen_at_least_min=len(common), not_drawable=[dict(char=chr(cp), cp=f'U+{cp:04X}', count=n, block=block(cp)) for n, cp in dropped[:40]], not_drawable_blocks=dict(collections.Counter(block(cp) for _, cp in dropped)))
for name in ('openalex-2m', 'wikipedia-titles'): pass
json.dump(out, open(R + 'coverage.json', 'w'), ensure_ascii=False, indent=1)
json.dump(charset, open(R + 'charset.json', 'w'))
print('charset', len(charset), 'share', out['charset']['character_share'], 'dropped blocks', out['charset']['not_drawable_blocks'])
