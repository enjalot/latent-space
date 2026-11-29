"""The clusters the icon experiments run on, from the OpenAlex search-map campaign (read-only inputs).

  python -I pipeline/icons/clusters.py   -> <icons>/clusters/{l1,l2,topic,fine}.json

Levels:
  l1     152 containers (cut L-skel-cos p1 q0). All of them are the panel (the brief asks for 300 a level; this level
         only has 152).
  l2     2,003 sub-containers. Panel: every sub-container of 23 containers drawn at random (seed 0), about 300, so
         each panel cluster's nearest siblings are in the panel too.
  topic  the OpenAlex topic names (a stand-in for fine names until the naming track delivers). Panel: every topic of
         subfields drawn at random until 300 topics.
  fine   the 32,768 finest search-tree nodes, each with its majority topic: the "30,000 uses" case for reuse counts.

Each record: id, name (the label-made sign), terms (top topic names), descr (what the judge sees as the cluster's name),
field (majority field), parent, size, near (5 nearest clusters of the level; map distance for l1 / l2, name embedding
for topics), sib (4 nearest clusters with a different descr, used as hard distractors), panel (bool).
"""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

CAMP = S.openalex_search; S5B = CAMP / 's5b'; CUT = 'L-skel-cos-p1q0'
OUT = S.icons / 'clusters'


def descr(r):
    parts = [p.strip() for p in r['sign'].split(' / ')]
    terms = [t['label'] for t in r['topic'][:3] if t['label'] not in parts]
    return r['sign'], terms


def nearest(C, k, same=None):
    d = ((C[:, None, :] - C[None, :, :]) ** 2).sum(-1); np.fill_diagonal(d, np.inf)
    return np.argsort(d, axis=1)[:, :k]


def level(lv, P, parent_of=None):
    rows = np.load(S5B / f'{lv}-{CUT}.rows.npy').astype(np.int64); labs = json.loads((S5B / f'{lv}-{CUT}.labels.json').read_text()); K = len(labs)
    n = np.bincount(rows, minlength=K); C = np.stack([np.bincount(rows, weights=P[:, j], minlength=K) / np.maximum(n, 1) for j in range(3)], 1)
    order = np.argsort(((C[:, None] - C[None]) ** 2).sum(-1) + np.eye(K) * 1e9, axis=1)
    out = []
    for r in labs:
        name, terms = descr(r); k = r['id']
        out.append(dict(id=k, name=name, terms=terms, descr=name + (' (' + '; '.join(terms[:2]) + ')' if terms else ''), field=r['field'][0]['label'],
                        fields=r['field'][:4], subfields=r['subfield'][:5], topics=r['topic'][:5], size=r['size'], pos=[round(float(x), 4) for x in C[k]],
                        parent=None if parent_of is None else int(parent_of[k])))
    for r in out:
        o = order[r['id']]; r['near'] = [int(j) for j in o[:5]]
        r['sib'] = [int(j) for j in o if out[j]['descr'] != r['descr']][:4]
    return out, rows


def main():
    OUT.mkdir(parents=True, exist_ok=True); rng = np.random.default_rng(0)
    P = np.load(S5B / 'P-unit.f32.npy', mmap_mode='r'); P = np.asarray(P, dtype=np.float64)
    n1 = np.load(S5B / f'l1-{CUT}.nodes.npy').astype(np.int64); n2 = np.load(S5B / f'l2-{CUT}.nodes.npy').astype(np.int64)
    ok = (n1 >= 0) & (n2 >= 0); K2 = int(n2.max()) + 1; par = np.full(K2, -1, np.int64); par[n2[ok]] = n1[ok]
    l1, _ = level('l1', P)
    for r in l1: r['panel'] = True
    l2, rows2 = level('l2', P, par)
    fam = rng.permutation(len(l1)); chosen = set(); n = 0
    for f in fam:
        if n >= 300: break
        chosen.add(int(f)); n += int((par == f).sum())
    for r in l2:
        r['panel'] = r['parent'] in chosen
        sib = [j for j in np.argsort(((np.array([x['pos'] for x in l2]) - np.array(r['pos'])) ** 2).sum(1)) if l2[j]['parent'] == r['parent'] and j != r['id']] if r['panel'] else []
        if r['panel']:   # in the panel, "near" means the nearest clusters of the same container (its siblings)
            r['near'] = [int(j) for j in sib[:5]]; r['sib'] = [int(j) for j in sib if l2[j]['descr'] != r['descr']][:4]
    (OUT / 'l1.json').write_text(json.dumps(l1)); (OUT / 'l2.json').write_text(json.dumps(l2))
    print('l1', len(l1), 'l2', len(l2), 'panel', sum(r['panel'] for r in l2), 'families', len(chosen), file=sys.stderr)

    # topics: names and their field / subfield, from the campaign's label codes
    z = np.load(CAMP / 's3' / 'labels.npz'); names = json.loads((CAMP / 's3' / 'label-names.json').read_text())
    T = len(names['topic']); cnt = np.bincount(z['topic'], minlength=T)
    sub = np.zeros((T, len(names['subfield'])), np.int64); np.add.at(sub, (z['topic'], z['subfield']), 1); fld = np.zeros((T, len(names['field'])), np.int64); np.add.at(fld, (z['topic'], z['field']), 1)
    topics = [dict(id=t, name=names['topic'][t], terms=[], descr=names['topic'][t], field=names['field'][int(fld[t].argmax())], subfield=names['subfield'][int(sub[t].argmax())],
                   parent=int(sub[t].argmax()), size=int(cnt[t])) for t in range(T) if names['topic'][t] and cnt[t] > 0]
    bysub = {}
    for r in topics: bysub.setdefault(r['parent'], []).append(r)
    chosen = set(); n = 0
    for s in rng.permutation(sorted(bysub)):
        if n >= 300: break
        if len(bysub[int(s)]) >= 6: chosen.add(int(s)); n += len(bysub[int(s)])
    for r in topics: r['panel'] = r['parent'] in chosen
    (OUT / 'topic.json').write_text(json.dumps(topics)); print('topics', len(topics), 'panel', n, 'subfields', len(chosen), file=sys.stderr)

    # fine: the 2^15 tree nodes and their majority topic
    order = np.load(CAMP / 's4/tree/order.i32.npy'); st = np.load(CAMP / 's4/tree/node15-start.i64.npy'); en = np.load(CAMP / 's4/tree/node15-end.i64.npy')
    tp = z['topic'][order]; valid = np.array([bool(s) for s in names['topic']]); fine = []
    for i in range(len(st)):
        c = np.bincount(tp[st[i]:en[i]], minlength=T) * valid
        if c.sum() == 0: continue
        j = int(c.argmax()); fine.append(dict(id=i, topic=j, share=round(float(c[j] / c.sum()), 3), size=int(en[i] - st[i])))
    (OUT / 'fine.json').write_text(json.dumps(fine)); print('fine nodes', len(fine), 'distinct majority topics', len({f['topic'] for f in fine}), file=sys.stderr)


if __name__ == '__main__':
    main()
