"""The deliverable picks and atlases, made with the recommended method: Haiku chooses from the 30 icons retrieved by
embedding from the pool (game-icons + Noto Emoji + Material Symbols), then siblings are de-duplicated.

  python pipeline/icons/final.py picks [source]   picks for EVERY cluster of every OpenAlex level (runs the model on the
                                                  clusters the panel did not cover) -> final/openalex-s5b/<level>/picks.json
  python pipeline/icons/final.py atlas            atlases for 152 / 2,155 / all uses, and the reuse numbers
                                                  -> atlas/<set>/, final/reuse.json

picks.json: {"meta": {...}, "picks": {cluster id: {"icon": id, "name": ..., "source": ..., "alternates": [ids],
             "score": 0-3 (the model's own fit: 3 shows the subject, 2 conventional symbol, 1 loose, 0 nothing fits),
             "modifier": a second icon id or null (draw it small beside the first where neighbours need telling apart),
             "fallback": true when score < 2 (use a monogram or pattern instead),
             "duplicate_of_neighbour": true when one of the 5 nearest clusters shows the same icon and no alternate was free}}}
Level "fine" is the 32,552 finest tree nodes: each takes the icon of its majority OpenAlex topic (score = that topic's
pick score, "share" = how much of the node the topic holds).
"""
import gzip, json, sys
from collections import Counter
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pick, draw, atlas  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

DS = 'openalex-s5b'   # the s5b test clusters (label-made signs); the worlds-track hierarchy with real names is written by names.py
ROOT = S.icons; FIN = ROOT / 'final'; CL = ROOT / 'clusters'; PK = ROOT / 'picks'


def nearest5(recs):
    P = np.array([r['pos'] for r in recs]); d = ((P[:, None] - P[None]) ** 2).sum(-1); np.fill_diagonal(d, np.inf); o = np.argsort(d, axis=1)[:, :5]
    return {r['id']: [int(recs[j]['id']) for j in o[i]] for i, r in enumerate(recs)}


def picks(src='pool'):
    pick.llm_arm(src, everything=True)
    for lv in pick.LEVELS:
        recs = json.loads((CL / f'{lv}.json').read_text()); raw = json.loads((PK / f'{lv}.llm.{src}.json').read_text())
        if lv != 'topic':   # one rule for the whole level: the 5 nearest clusters on the map
            nb = nearest5(recs)
            for r in recs: r['near'] = nb[r['id']]
        emb = json.loads((PK / f'{lv}.embed.{src}.json').read_text())
        for r in recs:   # a cluster the model's answer could not be parsed for takes the embedding match, marked as a weak pick
            if str(r['id']) not in raw: e = emb[str(r['id'])]; raw[str(r['id'])] = dict(icon=e['icon'], name=e['name'], score=1, alts=e['alts'][:2], mod=None)
        d, moved = pick.dedupe(recs, raw); out = {}
        for r in recs:
            p = d.get(str(r['id']))
            if not p: continue
            rec = draw.record(p['icon']); out[str(r['id'])] = dict(icon=p['icon'], name=rec['name'], source=rec['source'], alternates=p['alts'], modifier=p.get('mod'), score=p['score'], fallback=p['score'] < 2, duplicate_of_neighbour=bool(p.get('dup')), cluster=r['name'])
        o = FIN / DS / lv; o.mkdir(parents=True, exist_ok=True)
        meta = dict(dataset=DS, level=lv, clusters=len(recs), picked=len(out), method=f'embedding shortlist of 30 from {src} -> Haiku pick -> sibling de-duplication', moved_by_dedupe=moved,
                    distinct_icons=len({v['icon'] for v in out.values()}), fallback=sum(v['fallback'] for v in out.values()), names='label-made signs from s5b (not the naming track)' if lv != 'topic' else 'OpenAlex topic names')
        (o / 'picks.json').write_text(json.dumps(dict(meta=meta, picks=out), indent=0)); print(meta, file=sys.stderr)
    # fine nodes inherit their majority topic's icon
    tp = json.loads((FIN / DS / 'topic/picks.json').read_text())['picks']; fine = json.loads((CL / 'fine.json').read_text()); out = {}
    for f in fine:
        p = tp.get(str(f['topic']))
        if p: out[str(f['id'])] = dict(icon=p['icon'], name=p['name'], source=p['source'], alternates=p['alternates'], score=p['score'], fallback=p['fallback'], topic=f['topic'], share=f['share'])
    o = FIN / DS / 'fine'; o.mkdir(parents=True, exist_ok=True)
    meta = dict(dataset=DS, level='fine', clusters=len(fine), picked=len(out), method="icon of the node's majority OpenAlex topic", distinct_icons=len({v['icon'] for v in out.values()}), fallback=sum(v['fallback'] for v in out.values()))
    (o / 'picks.json').write_text(json.dumps(dict(meta=meta, picks=out), indent=0)); print(meta, file=sys.stderr)


def atlases():
    P = {lv: json.loads((FIN / f'{DS}/{lv}/picks.json').read_text())['picks'] for lv in ('l1', 'l2', 'topic', 'fine')}
    fields = json.loads((PK / 'field.pool.json').read_text()) if (PK / 'field.pool.json').exists() else {}
    def ids(levels, alts=False):
        c = Counter()
        for lv in levels:
            for v in P[lv].values(): c[v['icon']] += 1
        extra = {a for lv in levels for v in P[lv].values() for a in v['alternates'][:1]} if alts else set()
        return [i for i, _ in c.most_common()] + sorted(extra - set(c)), sum(c.values()), c
    sets = [('containers', 'level 1: 152 containers', ['l1']), ('sub', 'levels 1 + 2: 2,155 clusters', ['l1', 'l2']), ('all', 'levels 1 + 2 + 32,552 fine nodes', ['l1', 'l2', 'fine'])]
    out = dict(sets=[]); reuse = {}
    for key, label, levels in sets:
        il, uses, c = ids(levels)
        if key == 'all': il = il + sorted({v['icon'] for v in fields.values()} - set(il))   # the 26 field icons ride along for pairs
        m = atlas.build(il, ROOT / 'atlas' / key); man = (ROOT / 'atlas' / key / 'manifest.json').read_bytes()
        out['sets'].append(dict(key=key, label=label, uses=uses, distinct=len(il), msdf=m['msdf']['bytes'], msdf_px=m['msdf']['size'][0], b64=m['bitmap64']['bytes'], b32=m['bitmap32']['bytes'], font=m['font']['bytes'],
                                manifest=len(man), manifest_gz=len(gzip.compress(man)), missing=len(m['missing_in_msdf'])))
        print(out['sets'][-1], file=sys.stderr)
    for lv in ('l1', 'l2', 'topic', 'fine'):
        c = Counter(v['icon'] for v in P[lv].values()); n = sum(c.values()); top = c.most_common()
        reuse[lv] = dict(uses=n, distinct=len(c), uses_per_icon=round(n / len(c), 2), top10_share=round(sum(x for _, x in top[:10]) / n, 3), used_once=sum(1 for _, x in top if x == 1),
                         by_source=dict(Counter(i.split(':')[0] for i in c)), most_used=[(draw.record(i)['name'], x) for i, x in top[:8]], fallback=sum(v['fallback'] for v in P[lv].values()))
        # how many icons cover 50 / 80 / 95% of uses
        cum = np.cumsum([x for _, x in top]) / n; reuse[lv]['icons_for'] = {str(q): int(np.searchsorted(cum, q / 100) + 1) for q in (50, 80, 95)}
    out['reuse'] = reuse; (FIN / 'reuse.json').write_text(json.dumps(out, indent=1)); print(json.dumps(reuse, indent=1))


def atlases_names(dataset):
    """Atlases for the picks on the naming track's final names (final/<dataset>/picks.<level>.json), and nothing else.
      atlas/<dataset>/all/           every icon the dataset uses: bitmap64, bitmap32, distance field, font, manifest
      atlas/<dataset>/top/           only the icons of the top-level containers (what is seen from afar): bitmaps + manifest
      atlas/<dataset>/region/<top>/  the icons of one container's sub-containers and fine nodes: bitmaps + manifest
      atlas/<dataset>/sizes.json     byte counts of all of the above"""
    import names as N
    P = {lv: json.loads((FIN / dataset / f'picks.{lv}.json').read_text())['picks'] for lv in ('top', 'sub', 'fine')}
    recs = {lv: N.read(N.NAMING / dataset / 'final', lv) for lv in ('sub', 'fine')}
    def order(pairs):
        c = Counter(pairs); return [i for i, _ in c.most_common()]
    out = ROOT / 'atlas' / dataset; allids = order([v['icon'] for lv in P for v in P[lv].values()] + [v['modifier'] for lv in ('top', 'sub') for v in P[lv].values() if v.get('modifier')])
    m = atlas.build(allids, out / 'all'); man = (out / 'all/manifest.json').read_bytes()
    sizes = dict(dataset=dataset, uses={lv: len(P[lv]) for lv in P}, all=dict(icons=len(allids), bitmap64=m['bitmap64']['bytes'], bitmap32=m['bitmap32']['bytes'], msdf=m['msdf']['bytes'], msdf_px=m['msdf']['size'][0], font=m['font']['bytes'],
                                                                              manifest=len(man), manifest_gz=len(gzip.compress(man))))
    t = atlas.build_bitmaps(order([v['icon'] for v in P['top'].values()] + [v['modifier'] for v in P['top'].values() if v.get('modifier')]), out / 'top')
    sizes['top'] = dict(icons=t['count'], bitmap64=t['bitmap64']['bytes'], bitmap32=t['bitmap32']['bytes'], manifest=(out / 'top/manifest.json').stat().st_size)
    by = {}
    for k, v in P['sub'].items(): by.setdefault(recs['sub'][int(k)]['parent'], []).extend([v['icon']] + ([v['modifier']] if v.get('modifier') else []))
    for k, v in P['fine'].items(): by.setdefault(recs['sub'][recs['fine'][int(k)]['parent']]['parent'], []).append(v['icon'])
    reg = {}
    for top, il in sorted(by.items()):
        r = atlas.build_bitmaps(order(il), out / 'region' / str(top)); reg[str(top)] = dict(icons=r['count'], bitmap64=r['bitmap64']['bytes'], bitmap32=r['bitmap32']['bytes'], manifest=(out / 'region' / str(top) / 'manifest.json').stat().st_size)
    b = sorted(x['bitmap64'] for x in reg.values()); n = sorted(x['icons'] for x in reg.values())
    sizes['region'] = dict(count=len(reg), icons_median=n[len(n) // 2], icons_max=n[-1], bitmap64_median=b[len(b) // 2], bitmap64_max=b[-1], bitmap64_sum=sum(b), bitmap32_median=sorted(x['bitmap32'] for x in reg.values())[len(reg) // 2],
                           bitmap32_sum=sum(x['bitmap32'] for x in reg.values()), manifest_median=sorted(x['manifest'] for x in reg.values())[len(reg) // 2], per_region=reg)
    (out / 'sizes.json').write_text(json.dumps(sizes, indent=1)); print(json.dumps({k: v for k, v in sizes.items() if k != 'region'} | {'region': {k: v for k, v in sizes['region'].items() if k != 'per_region'}}, indent=1))


if __name__ == '__main__':
    if sys.argv[1] == 'picks': picks(*sys.argv[2:3])
    elif sys.argv[1] == 'atlas': atlases_names(sys.argv[2]) if len(sys.argv) > 2 else atlases()
