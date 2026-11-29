"""Finer k steps + per-cluster lists on the 2M scale substrates.

  python scale_extra.py monet-2m|openalex-2m

e-means (2 epochs, spherical, seed 1) at k = 50/75/100/150/200/300 on pca128; labels already made by the
cluster study (k = 50/150/300, Lloyd, two-level, EVoC) are reused so numbers match studies/cluster.
Per arm: sizes, sizeList, cluster positions in the dataset's existing 3D layout (member mean), cohesion,
neighbour preservation (exact 15-NN in PCA-128, 20K queries). OpenAlex: purity vs field/subfield/topic
and each cluster's top fields / majority subfield / majority topic + 3 titles nearest the centroid.
MONET: each cluster's source mix. Saves unit centroids for full_assign.py.
Writes studies/cluster-article/scale-extra-<ds>.json, work/<ds>/{labels,centroids}.
"""
import sys
import time
from cfg import *
import numpy as np
import faiss
from common import unit, size_stats, centroids_of, cohesion, neighbour_preservation, relabel_by_size, dump, SEED
from methods import run_emeans

ds = sys.argv[1]
faiss.omp_set_num_threads(12)
src = SCALE / ds
out = OUT_WORK / ds
out.mkdir(parents=True, exist_ok=True)
z = np.ascontiguousarray(np.load(src / 'pca128.f16.npy', mmap_mode='r'), dtype=np.float32)
n = len(z)
oa = ds.startswith('openalex')
coords = np.load(src / ('coords3d_tight.f32.npy' if oa else 'coords3d.f32.npy')).astype(np.float64)
rng = np.random.default_rng(SEED)
q = np.sort(rng.choice(n, 20000, replace=False))
ix = faiss.IndexFlatIP(128); ix.add(z)
_, knn = ix.search(z[q], 16)
knn = np.stack([r[r != qi][:15] for r, qi in zip(knn, q)])
del ix
truth, vocab = {}, None
if oa:
    import json
    vocab = json.loads((src / 'label_vocab.json').read_text())
    for name in ('field', 'subfield', 'topic'):
        truth[name] = np.load(next(src.glob(f'{name}.u*.npy'))).astype(np.int64)
    off = np.load(src / 'titles.offsets.u64.npy'); blob = np.memmap(src / 'titles.utf8.bin', dtype=np.uint8)
else:
    import json
    source = np.load(src / 'source.u8.npy').astype(np.int64)
    source_names = json.loads((src / 'source_names.json').read_text())['names']


def title(i):
    return bytes(blob[int(off[i]):int(off[i + 1])]).decode('utf8', 'replace')[:140]


def describe(lab, k, cent):
    per = []
    m = lab >= 0
    if oa:
        cts = {}
        for name, tv in truth.items():
            ct = np.zeros((k, int(tv.max()) + 1), np.int64)
            np.add.at(ct, (lab[m], tv[m]), 1)
            cts[name] = ct
        for c in range(k):
            tot = max(int(cts['field'][c].sum()), 1)
            f = cts['field'][c]
            top = np.argsort(-f)[:3]
            sf = int(cts['subfield'][c].argmax()); tp = int(cts['topic'][c].argmax())
            per.append({'fields': [[int(t), round(float(f[t] / tot), 4)] for t in top],
                        'subfield': [sf, round(float(cts['subfield'][c][sf] / tot), 4)],
                        'topic': [tp, round(float(cts['topic'][c][tp] / tot), 4)]})
        pur = {name: round(float(ct.max(1).sum() / ct.sum()), 4) for name, ct in cts.items()}
        return per, pur
    ct = np.zeros((k, len(source_names)), np.int64)
    np.add.at(ct, (lab[m], source[m]), 1)
    for c in range(k):
        top = np.argsort(-ct[c])[:2]
        per.append({'sources': [[int(t), round(float(ct[c][t] / max(ct[c].sum(), 1)), 4)] for t in top]})
    return per, None


arms = []


def record(name, method, lab, extra, titles=False):
    lab = relabel_by_size(np.asarray(lab))
    k = int(lab.max()) + 1
    cent = centroids_of(z, lab, k)
    coh, _ = cohesion(z, lab, cent)
    np_all, np_as = neighbour_preservation(lab, q, knn)
    pos = np.stack([coords[lab == c].mean(0) for c in range(k)])
    per, pur = describe(lab, k, cent)
    if titles and oa:
        ixc = faiss.IndexFlatIP(128); ixc.add(z)
        _, near = ixc.search(cent, 3)
        for c in range(k):
            per[c]['titles'] = [title(int(i)) for i in near[c]]
    arm = {'name': name, 'method': method, 'k': k, 'sizes': size_stats(lab), 'sizeList': np.bincount(lab[lab >= 0], minlength=k).tolist(),
           'pos': np.round(pos, 4).tolist(), 'cohesion': round(coh, 4), 'nbrPreservation': round(np_all, 4),
           'nbrPreservationAssigned': round(np_as, 4), 'perCluster': per, **extra}
    if pur:
        arm['purity'] = pur
    arms.append(arm)
    print(name, k, arm['sizes'], arm['nbrPreservation'], pur, extra, flush=True)
    return lab, cent


prior = CLUSTER_WORK / 'scale' / ds
for k in KS:
    p = prior / f'emeans_k{k}.i32.npy'
    if p.exists():
        lab, extra = np.load(p), {'reused': True}
    else:
        _, _, lab, meta = run_emeans(z, k, 1, 2, 12)
        extra = {'reused': False, 'trainSeconds': meta['trainSeconds'], 'trainCpuSeconds': meta['trainCpuSeconds']}
    lab, cent = record(f'emeans_k{k}', 'emeans', lab, extra, titles=True)
    np.save(out / f'emeans_k{k}.i32.npy', lab)
    np.save(out / f'emeans_k{k}.centroids.f32.npy', cent)
for p in sorted(prior.glob('*.i32.npy')):
    nm = p.name[:-8]
    if nm.startswith('emeans') or (nm.startswith('evoc') and 'L4' not in nm):
        continue
    method = 'evoc+nearest' if nm.endswith('__nearest') else nm.split('_')[0]
    record(nm, method, np.load(p), {'reused': True})
doc = {'dataset': ds, 'n': n, 'layout': 'coords3d_tight' if oa else 'coords3d', 'arms': arms,
       'note': 'neighbour preservation vs exact 15-NN in PCA-128 (20K queries); pos = member mean in the existing 3D layout, unit cube'}
if oa:
    doc['vocab'] = {'field': vocab['field']['names'], 'subfield': vocab['subfield']['names'], 'topic': vocab['topic']['names'],
                    'fieldShare': (np.bincount(truth['field'], minlength=len(vocab['field']['names'])) / n).round(4).tolist()}
else:
    doc['vocab'] = {'source': source_names}
dump(OUT_STUDY / f'scale-extra-{ds}.json', doc)
