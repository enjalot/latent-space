"""Step 1 (CPU, no network): everything the namers and the judge need, for a set of top containers.

  prep.py --dataset openalex --run sub12            # the fixed comparison subtree (12 containers picked by rule)
  prep.py --dataset openalex --run full --tops all  # every node of the hierarchy

Writes <naming>/<dataset>/packs/<run>/   (<naming>: `naming` in configs/text.toml)
  nodes.json   per level: id, size, parent, children, near / rand (row ids for the namer), near2 / rand2 (a second
               sample seed, for the stability test), terms (class TF-IDF key terms), labels (OpenAlex), nb (the 5
               nearest nodes of the same level inside the run, by centred mean vector)
  texts.json   row id -> {title, text} for every row referenced
  panel.json   per level: the judge panel, >= 1,000 held-out items {row, node, options (node + its 4 nearest, shuffled)}

Samples: NEAR rows nearest the node's MEDIAN vector (computed on at most CAP members) plus RAND random others, as in
the image pipeline. A fixed tenth of all rows (data.held) is never sampled for naming; the judge panel is drawn from it.
"""
import argparse, json, time
from pathlib import Path

import numpy as np

import data

NEAR, RAND, CAP, NB = 8, 12, 400, 5
PANEL = 1000


def pick_tops(d, n_seeds=3, per=4):
    """The comparison subtree: farthest-point seeds over the top containers (starting from the largest), each with its
    nearest (per-1) unclaimed containers. Deterministic."""
    M = d.mean('top'); size = np.asarray(d.h.size['top']); seeds = [int(np.argmax(size))]
    while len(seeds) < n_seeds: seeds.append(int(np.argmin((M @ M[seeds].T).max(1))))
    taken = set(seeds); groups = []
    for s in seeds:
        g = [s]
        for j in np.argsort(-(M @ M[s])):
            if len(g) == per: break
            if int(j) not in taken: g.append(int(j)); taken.add(int(j))
        groups.append(g)
    return [t for g in groups for t in g]


def key_terms(docs, top=10):
    """Class-based TF-IDF: one document per node (its sampled titles joined); terms that are frequent in the node and rare across nodes."""
    from sklearn.feature_extraction.text import CountVectorizer
    cv = CountVectorizer(ngram_range=(1, 2), stop_words='english', min_df=2, max_df=0.5, token_pattern=r'(?u)\b[^\W\d_][\w\-]{2,}\b', max_features=400000, dtype=np.float32)
    X = cv.fit_transform(docs).tocsr(); vocab = np.array(cv.get_feature_names_out()).astype(str); two = np.char.find(vocab, ' ') >= 0; tot = np.asarray(X.sum(1)).ravel() + 1e-9; f = np.asarray(X.sum(0)).ravel()
    idf = np.log1p(tot.mean() / f); out = []
    for i in range(X.shape[0]):
        r = X[i]; sc = (r.data / tot[i]) * idf[r.indices]; sc = sc * np.where(two[r.indices], 1.3, 1.0)   # a small push for two-word terms: they read better on a sign
        o = np.argsort(-sc)[:top * 3]; picked = []
        for j in o:
            t = vocab[r.indices[j]]
            if any(t in p or p in t for p in picked): continue
            picked.append(t)
            if len(picked) == top: break
        out.append(picked)
    return out


def patch_labels(dataset, run):
    """Add (or refresh) the `labels` field of an existing pack without touching its samples."""
    d = data.load(dataset); p = data.NAMING / dataset / 'packs' / run / 'nodes.json'; N = json.loads(p.read_text())
    for lv in data.LEVELS:
        for n in N['levels'][lv]: n['labels'] = d.label_shares(lv, n['id'])
        print('labels', lv, len(N['levels'][lv]), flush=True)
    p.write_text(json.dumps(N))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dataset', required=True); ap.add_argument('--run', required=True); ap.add_argument('--tops', default='', help="comma list, 'all', or empty for the rule-picked 12")
    ap.add_argument('--tfidf-cap', type=int, default=200); ap.add_argument('--tfidf-chars', type=int, default=2000, help='characters of each item used for key terms (the full Wikipedia run ran out of memory at 200 whole passages x 15,055 nodes)'); ap.add_argument('--cap', type=int, default=CAP); ap.add_argument('--no-panel', action='store_true'); ap.add_argument('--patch-labels', action='store_true')
    a = ap.parse_args(); t0 = time.time()
    if a.patch_labels: return patch_labels(a.dataset, a.run)
    d = data.load(a.dataset); h = d.h
    tops = list(range(d.k['top'])) if a.tops == 'all' else [int(x) for x in a.tops.split(',')] if a.tops else pick_tops(d)
    ids = d.subtree(tops); out = data.NAMING / a.dataset / 'packs' / a.run; out.mkdir(parents=True, exist_ok=True)
    print('tops', tops, {lv: len(ids[lv]) for lv in data.LEVELS}, flush=True)
    nodes = {}; need = set(); rng = np.random.default_rng(11); rng2 = np.random.default_rng(23); docs_rows = {}
    for lv in data.LEVELS:
        M = d.mean(lv)[ids[lv]]; S = M @ M.T; np.fill_diagonal(S, -2); L = []
        for gi, k in enumerate(ids[lv]):
            k = int(k); rows = h.rows(lv, k); m = rows[~data.held(rows)]
            rec = dict(id=k, size=int(len(rows)), parent=int(d.parent[lv][k]) if lv in data.PARENT else None,
                       children=[int(c) for c in h.children(lv, k)] if lv in data.CHILD else None, nb=[int(ids[lv][j]) for j in np.argsort(-S[gi])[:NB]])
            for tag, r in (('', rng), ('2', rng2)):
                c = np.sort(r.choice(m, a.cap, replace=False)) if len(m) > a.cap else np.sort(m)
                if not len(c): rec['near' + tag] = []; rec['rand' + tag] = []; continue
                Z = d.vectors(c); med = data.unit(np.median(Z, 0)); near = np.argsort(-(Z @ med))[:NEAR]; rest = np.setdiff1d(np.arange(len(c)), near)
                far = r.choice(rest, min(RAND, len(rest)), replace=False) if len(rest) else np.array([], int)
                rec['near' + tag] = [int(c[i]) for i in near]; rec['rand' + tag] = [int(c[i]) for i in far]; need.update(rec['near' + tag]); need.update(rec['rand' + tag])
            docs_rows[(lv, k)] = np.sort(rng.choice(m, a.tfidf_cap, replace=False)) if len(m) > a.tfidf_cap else m
            rec['labels'] = d.label_shares(lv, k, rows)                 # OpenAlex: field / subfield / topic shares; Wikipedia: the articles holding most passages
            L.append(rec)
            if gi % 500 == 0: print(lv, gi, '/', len(ids[lv]), round(time.time() - t0), 's', flush=True)
        nodes[lv] = L
    # key terms: one pass over the texts of the sampled members
    for lv in data.LEVELS:
        allr = np.concatenate([docs_rows[(lv, n['id'])] for n in nodes[lv]]); cut = np.r_[0, np.cumsum([len(docs_rows[(lv, n['id'])]) for n in nodes[lv]])]
        its = d.items(allr); txt = [(it['title'] + ' ' + it['text'])[:a.tfidf_chars] for it in its]; del its
        if a.dataset == 'wikipedia': txt = [x.lower() for x in txt]
        docs = [' . '.join(txt[cut[i]:cut[i + 1]]) or 'empty' for i in range(len(nodes[lv]))]
        if len(docs) >= 4:
            for n, t in zip(nodes[lv], key_terms(docs)): n['terms'] = t
        else:
            for n in nodes[lv]: n['terms'] = []
        print('terms', lv, round(time.time() - t0), 's', flush=True)
    # the judge panel: held-out rows, spread evenly over the nodes of each level
    panel = {}
    if not a.no_panel:
        prng = np.random.default_rng(5)
        for lv in data.LEVELS:
            L = nodes[lv]; per = int(np.ceil(PANEL * 1.25 / len(L))); cand = []
            for n in L:
                rows = h.rows(lv, n['id']); hr = rows[data.held(rows)]
                if len(hr): cand += [(int(r), n['id']) for r in prng.choice(hr, min(per * 3, len(hr)), replace=False)]
            its = d.items([c[0] for c in cand]); byn = {}; items = []
            for (r, k), it in zip(cand, its):
                if len(it['title']) + len(it['text']) < 25 or len(byn.setdefault(k, [])) >= per: continue
                byn[k].append(r); need.add(r)
            nb = {n['id']: n['nb'][:4] for n in L}; flat = [(r, k) for k, rs in byn.items() for r in rs]; prng.shuffle(flat)
            if len(L) > PANEL: flat = flat[:max(PANEL, len(flat) // per)]
            for r, k in flat[:max(PANEL, min(len(flat), 1200))]:
                opts = [k] + nb[k]; prng.shuffle(opts); items.append(dict(row=r, node=k, options=[int(x) for x in opts]))
            panel[lv] = items; print('panel', lv, len(items), 'items over', len({i['node'] for i in items}), 'nodes', flush=True)
    need = np.array(sorted(need), np.int64); its = d.items(need)
    (out / 'texts.json').write_text(json.dumps({int(r): it for r, it in zip(need, its)}))
    (out / 'nodes.json').write_text(json.dumps(dict(dataset=a.dataset, run=a.run, tops=tops, near=NEAR, rand=RAND, cap=a.cap, levels=nodes)))
    if panel: (out / 'panel.json').write_text(json.dumps(panel))
    print('wrote', out, round(time.time() - t0), 's')


if __name__ == '__main__':
    main()
