"""A flat text world for the cluster prototype, from a naming hierarchy (no pictures anywhere).

  python text_world.py <openalex|wikipedia> <bundle name> --leaf 75 [--stats-only] [--workers 8]

Same format as the flat MONET worlds (pipeline/cluster/monet_flat.py, monet_world.py interior_v1; world-v1/README.md):
the top level of the bundle is every SUB-container of the hierarchy (cluster id = hierarchy sub id, `container` = its
hierarchy top id), each with an interior of leaves. What differs, because there are no thumbnails:
  top.json   thumbs: null, no topAtlas / mosaic / interiorAtlas; reps = 16 rows nearest the cluster's centre;
             containers: the hierarchy's top level (id, count, pos, sub range); text: where titles / passages are
  interior   leaves carry tile 0 / tiles 0; sample = up to 4 rows nearest the leaf's centre; fine = hierarchy fine id
A leaf is cut INSIDE a fine node: its rows cut on their map positions into max(1, round(size / leaf)) equal parts (recursive split across the widest axis), so a
leaf has one fine name, one sub-container and one container. Leaves sit at the grid cell of their mean position in the
sub-container's own cube (0.5-99.5 percentile, monet_world.cubify / place_cells; grid g = smallest with g^3 >= 6 x leaves).
Row ids in clusters/<id>.bin are hierarchy row ids.
"""
import argparse, gzip, json, os, sys, time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import hier  # noqa: E402

ROOT = hier.ROOT; GRIDS = [1, 2, 3, 4, 5, 6, 8, 10, 12, 14, 16, 20, 24, 28, 32, 40, 48, 64]
OAS = Path('/data2/latent-basemap-research/openalex-search-20261122')
POS = dict(openalex=OAS / 's0/chain/layer-k20.f32.npy', wikipedia=ROOT / 'wikipedia/hierarchy/rows.pos.f32.npy')
_G = {}


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def dump(p, o, gz=False):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True); b = json.dumps(o, separators=(',', ':')).encode(); p.write_bytes(b)
    if gz:
        Path(str(p) + '.gz').write_bytes(gzip.compress(b, 6))
    return len(b)


# ---- copied from pipeline/cluster/monet_world.py (cubify, place_cells, oklch), unchanged
def cubify(y, lo=0.5, hi=99.5, pad=0.04):
    a, b = np.percentile(y, lo, axis=0), np.percentile(y, hi, axis=0); c = (a + b) / 2; half = (b - a).max() / 2 * (1 + pad)
    return np.clip((y - c) / max(half, 1e-9), -1, 1)


def place_cells(mean, g):
    want = np.minimum(((mean + 1) / 2 * g).astype(np.int64), g - 1); taken = set(); out = []
    for i in range(len(mean)):
        w = tuple(want[i])
        if w in taken:
            best = None
            for r in range(1, g):
                cand = [(w[0] + a, w[1] + b, w[2] + d) for a in range(-r, r + 1) for b in range(-r, r + 1) for d in range(-r, r + 1) if max(abs(a), abs(b), abs(d)) == r]
                cand = [x for x in cand if all(0 <= v < g for v in x) and x not in taken]
                if cand:
                    p = (np.array(cand) + .5) / g * 2 - 1; best = cand[int(np.argmin(np.linalg.norm(p - mean[i], axis=1)))]; break
            w = best
        taken.add(w); out.append(w)
    return np.array(out)


def oklch(L, C, h):
    a, b = C * np.cos(h), C * np.sin(h)
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3; m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3; s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = np.array([4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_, -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_, -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_])
    rgb = np.clip(rgb, 0, 1); rgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
    return '#' + ''.join(f'{int(round(v * 255)):02x}' for v in rgb)


def kd_parts(y, k):
    """Balanced spatial cut of 3D points into k parts: recursive split across the widest axis, sizes in proportion to the
    parts on each side (so every part has n / k rows give or take one). Labels 0..k-1."""
    lab = np.zeros(len(y), np.int64); stack = [(np.arange(len(y)), k, 0)]
    while stack:
        idx, parts, base = stack.pop()
        if parts <= 1 or len(idx) <= 1:
            lab[idx] = base; continue
        ax = int(np.ptp(y[idx], axis=0).argmax()); left = parts // 2; cut = int(round(len(idx) * left / parts)); o = idx[np.argsort(y[idx, ax], kind='stable')]
        stack.append((o[:cut], left, base)); stack.append((o[cut:], parts - left, base + left))
    return np.unique(lab, return_inverse=True)[1]


def interior(s):
    """One sub-container. Returns its stats and, per row (in the written order), the leaf index."""
    h, P, leaf_target, world, lab = _G['h'], _G['P'], _G['leaf'], _G['world'], _G['lab']; rows = h.rows('sub', s).astype(np.int64); n = len(rows)
    y = cubify(np.asarray(P[np.sort(rows)], np.float64)); rows = np.sort(rows); fine = np.asarray(h.fine[rows]).astype(np.int64)
    o = np.argsort(fine, kind='stable'); rows, y, fine = rows[o], y[o], fine[o]; uf, st = np.unique(fine, return_index=True); st = np.r_[st, n]; leaf = np.empty(n, np.int64); nxt = 0; lfine = []
    for i, f in enumerate(uf):
        a = kd_parts(y[st[i]:st[i + 1]], max(1, int(round((st[i + 1] - st[i]) / leaf_target)))); leaf[st[i]:st[i + 1]] = nxt + a; k = int(a.max()) + 1; lfine += [int(f)] * k; nxt += k
    L = nxt; o = np.argsort(leaf, kind='stable'); rows, y, leaf = rows[o], y[o], leaf[o]; start = np.searchsorted(leaf, np.arange(L)); count = np.bincount(leaf, minlength=L)
    mean = np.stack([np.bincount(leaf, weights=y[:, j], minlength=L) for j in range(3)], 1) / count[:, None]; g = next((gg for gg in GRIDS if gg ** 3 >= 6 * L), GRIDS[-1])
    stats = dict(id=int(s), count=int(n), grid=int(g), leaves=int(L), leafMedian=float(np.median(count)), leafMin=int(count.min()), leafMax=int(count.max()))
    if world is None:
        return stats, count
    cl = place_cells(mean, g); leaves = []
    for j in range(L):
        a, c = int(start[j]), int(count[j]); d = np.linalg.norm(y[a:a + c] - mean[j], axis=1); pick = np.argsort(d)[:4]
        rec = {'cell': [int(x) for x in cl[j]], 'start': a, 'count': c, 'tile': 0, 'tiles': 0, 'sample': [a + int(i) for i in pick], 'fine': lfine[j]}
        if lab is not None:
            for nm in ('field', 'subfield'):
                rec[nm] = int(np.bincount(lab[nm][rows[a:a + c]]).argmax())
        leaves.append(rec)
    with open(world / 'clusters' / f'{s}.bin', 'wb') as f:
        f.write(rows.astype('<u4').tobytes()); f.write(np.round(y * 32767).astype('<i2').tobytes())
    meta = {'id': int(s), 'count': int(n), 'grid': int(g), 'leafCount': L, 'tileSize': 0, 'tilesPerSide': 0, 'atlasPages': 0, 'atlasTiles': 0, 'perLeaf': 0, 'leaves': leaves, 'landmarks': []}
    jb = dump(world / 'clusters' / f'{s}.json', meta); d = np.linalg.norm(y - np.median(y, 0), axis=1); stats.update(jsonBytes=jb, jsonGz=len(gzip.compress(json.dumps(meta, separators=(',', ':')).encode(), 6)), binBytes=n * 10, reps=[int(r) for r in rows[np.argsort(d)[:16]]])
    return stats, count


def build(dataset, name, leaf, workers, stats_only):
    h = hier.Hierarchy(dataset); N = h.meta['n_rows']; ks = len(h.size['sub']); kt = len(h.size['top']); world = None if stats_only else ROOT / name; t0 = time.time()
    Praw = np.load(POS[dataset], mmap_mode='r'); smp = np.asarray(Praw[::max(1, N // 2_000_000)], np.float64); lo, hi = np.quantile(smp, .001, 0), np.quantile(smp, .999, 0); cen = (lo + hi) / 2; scale = (hi - lo).max()
    lab = None
    if dataset == 'openalex':
        z = np.load(OAS / 's3/labels.npz'); lab = dict(field=z['field'], subfield=z['subfield'])
    if world is not None:
        assert not (world / 'top.json').exists(), f'{name} exists: nothing is overwritten'; (world / 'clusters').mkdir(parents=True)
    _G.update(h=h, P=Praw, leaf=leaf, world=world, lab=lab); res = {}; counts = {}
    with get_context('fork').Pool(workers) as pool:
        for st, cnt in pool.imap_unordered(interior, sorted(range(ks), key=lambda s: -int(h.size['sub'][s])), chunksize=4):
            res[st['id']] = st; counts[st['id']] = cnt
            if len(res) % 300 == 0:
                log(name, 'interiors', len(res), '/', ks, round(time.time() - t0), 's')
    lc = np.concatenate([counts[s] for s in range(ks)]); per = np.array([res[s]['leaves'] for s in range(ks)]); grids = np.array([res[s]['grid'] for s in range(ks)])
    q = lambda a: dict(min=float(np.min(a)), p10=float(np.quantile(a, .1)), median=float(np.median(a)), p90=float(np.quantile(a, .9)), max=float(np.max(a)))
    stats = dict(world=name, dataset=dataset, n=int(N), leafTarget=leaf, containers=int(kt), subContainers=int(ks), leaves=int(len(lc)), leafSize=q(lc), rowsInLeavesOver2xTarget=round(float(lc[lc > 2 * leaf].sum() / lc.sum()), 4),
                 leavesUnderQuarterTarget=round(float((lc < leaf / 4).mean()), 4), leavesPerSubContainer=q(per), grid=q(grids), seconds=round(time.time() - t0))
    if stats_only:
        (ROOT / 'stats').mkdir(exist_ok=True); dump(ROOT / 'stats' / f'{dataset}-leaf{leaf}.json', stats); log(json.dumps(stats)); return
    # ---- top.json
    unitp = lambda p: np.clip((np.asarray(p, np.float64) - cen) / scale + .5, 0, 1) * 2 - 1
    spos = unitp(h.pos['sub']); tpos = unitp(h.pos['top']); sizes = np.asarray(h.size['sub']); M = h.mean('sub'); sims = M @ M.T; np.fill_diagonal(sims, -9); parent = np.asarray(h.parent['sub'])
    ang = np.arctan2(spos[:, 2], spos[:, 0]); hgt = (spos[:, 1] - spos[:, 1].min()) / max(np.ptp(spos[:, 1]), 1e-9); labels, extra, tlabels, textra = placeholder_names(dataset, h); leaf_start = np.r_[0, np.cumsum(per)]
    clusters = []; hulls = []; names = []
    for s in range(ks):
        r = res[s]; rows = h.rows('sub', s); d = np.linalg.norm(unitp(np.asarray(Praw[np.sort(rows[:: max(1, len(rows) // 4000)])])) - spos[s], axis=1)
        x = {'id': s, 'kind': 'cluster', 'count': int(sizes[s]), 'color': oklch(0.60 + 0.20 * hgt[s], 0.11, ang[s]), 'label': labels[s][0], 'labels': labels[s], 'reps': r['reps'], 'mosaicRows': [], 'mosaic': None,
             'neighbours': [int(j) for j in np.argsort(-sims[s])[:5]], 'interior': {'bin': f'clusters/{s}.bin', 'meta': f'clusters/{s}.json', 'grid': r['grid'], 'leaves': r['leaves'], 'atlasPages': 0, 'atlasTiles': 0, 'leafStart': int(leaf_start[s])},
             'pos': [round(float(v), 5) for v in spos[s]], 'radius': round(float((sizes[s] / N * 0.08 * 8 / 4.19) ** (1 / 3)), 5), 'axes': [1, 1, 1], 'rot': [[1, 0, 0], [0, 1, 0], [0, 0, 1]], 'blob': None, 'container': int(parent[s]),
             'fine': [int(h.child_start['sub'][s]), int(h.child_start['sub'][s + 1])], **extra[s]}
        clusters.append(x); names.append(dict(name=labels[s][0], description='', named=0, cores=[]))
        hulls.append(dict(c=x['pos'], r=round(max(float(np.quantile(d, .3)), 1e-3), 5), inr=0.5, v=[1, 0, 0, -1, 0, 0, 0, 1, 0, 0, 0, 1], f=[0, 2, 3, 1, 3, 2, 0, 1, 2, 0, 3, 1], purity=0, coverage=0.3))
    containers = [dict(id=c, count=int(h.size['top'][c]), pos=[round(float(v), 5) for v in tpos[c]], label=tlabels[c], sub=[int(h.child_start['top'][c]), int(h.child_start['top'][c + 1])], **textra[c]) for c in range(kt)]
    doc = dict(version='world-v1', dataset=dataset, thumbs=None, n=int(N), unassigned=0, k=ks, labelsName=name, levels=2, leafTarget=leaf,
               method=f'flat text world: the {ks:,} sub-containers of the {dataset} naming hierarchy at the top level, placed at the mean map position of their rows; leaves = rows of one fine node cut on map position into equal parts of about {leaf} rows',
               layout=dict(name='map', fill=0.08, units='scene fits [-1,1]^3; radius in the same units'), frame=dict(note='scene = clip((map - centre) / scale + 0.5, 0, 1) * 2 - 1', centre=[float(v) for v in cen], scale=float(scale)),
               hierarchy=f'../{dataset}/hierarchy/', text=dict(rows='hierarchy row ids', titles='hierarchy/text/titles.*' + (' by article (hierarchy/rows.article.i32.npy)' if dataset == 'wikipedia' else ' by row'),
                                                               passages='hierarchy/text/passages.* by row' if dataset == 'wikipedia' else None),
               blobDirections=[[0, 0, 1]] * 42, containers=containers, clusters=clusters)
    if dataset == 'openalex':
        doc['labelNames'] = {k: v for k, v in json.loads((h.dir / 'label-names.json').read_text()).items() if k in ('field', 'subfield')}
    tb = dump(world / 'top.json', doc, gz=True); aux = ROOT / 'proto-aux'; dump(aux / 'map' / name / 'hulls.json', dict(stats=dict(keep=0.3, note='placeholders: position and core radius only'), hulls=hulls), gz=True)
    dump(aux / 'names' / name / 'names.json', dict(version=2, models=None, cores=[], clusters=names), gz=True)
    np.save(world / 'leaf.size.i32.npy', lc.astype(np.int32)); np.save(world / 'sub.leaf_start.i32.npy', leaf_start.astype(np.int32))
    jb = np.array([res[s]['jsonBytes'] for s in range(ks)]); jg = np.array([res[s]['jsonGz'] for s in range(ks)]); bb = np.array([res[s]['binBytes'] for s in range(ks)])
    stats.update(topJson=tb, topJsonGz=(world / 'top.json.gz').stat().st_size, perEnteredContainer=dict(json=q(jb), jsonGz=q(jg), bin=q(bb), total=q(jb + bb), totalWithGzJson=q(jg + bb)), interiorBytesAll=int((jb + bb).sum()), seconds=round(time.time() - t0))
    dump(world / 'build.json', stats); log(json.dumps(stats))


def placeholder_names(dataset, h):
    """Signs until the naming track publishes: OpenAlex = s5b's label rule (majority subfield, or the two largest); Wikipedia =
    the three article titles with the most passages in the node."""
    ks = len(h.size['sub']); kt = len(h.size['top'])
    if dataset == 'openalex':
        nm = json.loads((h.dir / 'label-names.json').read_text()); out = {}
        for lv, k in (('sub', ks), ('top', kt)):
            z = np.load(h.dir / f'{lv}.labels.npz'); out[lv] = ([[nm['subfield'][z['subfield'][i]], nm['topic'][z['topic'][i]], nm['field'][z['field'][i]]] for i in range(k)],
                                                                 [dict(field=int(z['field'][i]), fieldShare=round(float(z['field_share'][i]), 3), subfield=int(z['subfield'][i]), subfieldShare=round(float(z['subfield_share'][i]), 3), topic=int(z['topic'][i]), topicShare=round(float(z['topic_share'][i]), 3)) for i in range(k)])
        return out['sub'][0], out['sub'][1], [x[0] for x in out['top'][0]], out['top'][1]
    from rowtext import RowText
    t = RowText(dataset); art = np.asarray(t._article); res = {}
    for lv, k in (('sub', ks), ('top', kt)):
        L = []
        for i in range(k):
            a, c = np.unique(art[h.rows(lv, i)], return_counts=True); L.append(t.titles.get(a[np.argsort(-c)[:3]]))
        res[lv] = L
    return res['sub'], [{} for _ in range(ks)], [' / '.join(x[:2]) for x in res['top']], [{} for _ in range(kt)]


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('dataset'); ap.add_argument('name'); ap.add_argument('--leaf', type=int, default=75); ap.add_argument('--workers', type=int, default=8); ap.add_argument('--stats-only', action='store_true')
    a = ap.parse_args(); os.environ.setdefault('OMP_NUM_THREADS', '1'); build(a.dataset, a.name, a.leaf, a.workers, a.stats_only)
