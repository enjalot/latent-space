"""Assemble study JSON (studies/grid/*.json) and the static gallery data (~/.agent/hunt-lab/grid-gallery/data + img).
Usage: python make_gallery.py <world_dir> [--no-img]
Reads results/*.json from the studies, the world bundle, and studies/grid/gallery_text.json (hand-written captions).
"""
import os, sys, struct
os.environ.setdefault('OMP_NUM_THREADS', '4')
import numpy as np
from PIL import Image
from common import *
from absorb import absorb, cell_pos, block_tables
from build_world import reps_kmeans, reps_fps, reps_central, reps_random, mosaic

GAL = Path.home() / '.agent/hunt-lab/grid-gallery'
LAYOUTS = [('old', 'existing game layout (min_dist 0, raw)'), ('c_md00', 'fresh, centred, min_dist 0'), ('c_md03', 'fresh, min_dist 0.3'), ('c_md06', 'fresh, min_dist 0.6'), ('c_md099', 'fresh, min_dist 0.99')]
GS = [6, 8, 10, 12, 16, 20, 24, 32, 40]; TS = [5, 10, 20, 50, 100]


def trim(s):
    c = s['count']; v = s.get('vis') or {}; rc = s.get('recall') or {}
    return {'layout': s['layout'], 'mode': s['mode'], 'G': s['G'], 'dims': s['dims'], 'occupied': s['occupied'], 'fill': s['fill'], 'min': c['min'], 'p10': c['p10'], 'med': c['med'], 'mean': c['mean'], 'p90': c['p90'], 'p99': c['p99'], 'max': c['max'],
            'ptw': s['pt_weighted_mean_size'], 'gini': s['gini'], 'top1': s['top1pct_blocks_point_share'],
            'u5b': s['under']['5']['blocks'], 'u10b': s['under']['10']['blocks'], 'u20b': s['under']['20']['blocks'], 'u50b': s['under']['50']['blocks'], 'u100b': s['under']['100']['blocks'],
            'u5p': s['under']['5']['points'], 'u10p': s['under']['10']['points'], 'u20p': s['under']['20']['points'], 'u50p': s['under']['50']['points'], 'u100p': s['under']['100']['points'],
            'n26': s['crowd']['n26_point_mean'], 'n26med': s['crowd']['n26_block_med'], 'n124': s['crowd']['n124_point_mean'], 'buriedPts': s['crowd']['buried_points'], 'buriedBlk': s['crowd']['buried_blocks'], 'isolated': s['crowd']['isolated_blocks'],
            'comps': s['c26']['n'], 'comps6': s['c6']['n'], 'offMain': s['c26']['points_off_main'], 'mainShare': s['c26']['largest_point_share'],
            'recall': rc.get('same_block'), 'recallAdj': rc.get('same_or_adjacent'), 'chance': rc.get('chance_same'), 'cheb': rc.get('mean_cheb_cells'),
            'seen': v.get('seen_med'), 'seenP90': v.get('seen_p90'), 'seenNear': v.get('seen_within3_med'), 'sky': v.get('sky_frac'), 'log2hist': s.get('log2_hist'), 'n': s.get('n', N)}


def read_block(path):
    b = path.read_bytes(); magic, n, L, g, dim = struct.unpack_from('<4sIIHH', b, 0); o = 16
    rows = np.frombuffer(b, '<u4', n, o); o += 4 * n
    xyz = np.frombuffer(b, '<i2', n * 3, o).reshape(n, 3) / 32767; o += 6 * n
    leaf = np.frombuffer(b, '<u2', n, o); o += 2 * n
    cell = np.frombuffer(b, '<u2', L * 3, o).reshape(L, 3); o += 6 * L
    start = np.frombuffer(b, '<u4', L + 1, o); o += 4 * (L + 1)
    rep = np.frombuffer(b, '<u4', L, o)
    return dict(n=n, L=L, g=g, rows=rows, xyz=xyz, leaf=leaf, cell=cell, start=start, rep=rep)


def interior_image(T, blk, size=720):
    """x-y view of the 3D interior: one thumbnail per leaf at the mean position of its points, far leaves first."""
    im = Image.new('RGB', (size, size), '#0e141c'); g = blk['g']; L = blk['L']
    cen = np.stack([blk['xyz'][blk['start'][l]:blk['start'][l + 1]].mean(0) for l in range(L)])
    px = int(max(14, min(96, size / g * 0.95)))
    for l in np.argsort(cen[:, 2]):
        x = (cen[l, 0] + 1) / 2 * (size - px); y = (1 - (cen[l, 1] + 1) / 2) * (size - px)
        im.paste(T.square(int(blk['rep'][l]), px), (int(x), int(y)))
    return im


def main():
    world = Path(sys.argv[1]); imgs = '--no-img' not in sys.argv
    top = json.loads((world / 'top.json').read_text()); cfg = top['config']; rec = {'layout': cfg['layout'], 'mode': cfg['mode'], 'G': cfg['G'], 'T': cfg['T'], 'rule': cfg['rule']}
    (GAL / 'data').mkdir(parents=True, exist_ok=True); (GAL / 'img').mkdir(exist_ok=True)
    have = [(n, l) for n, l in LAYOUTS if (RESULTS / f'sweep_{n}.json').exists()]
    sweep = []; views = {}
    for n, _ in have:
        res = json.loads((RESULTS / f'sweep_{n}.json').read_text()); blk = json.loads((RESULTS / f'blocks_{n}.json').read_text())
        sweep += [trim(s) for s in res]
        for k, v in blk.items():
            mode, G = k.split('/'); G = int(G)
            if (n == rec['layout'] and (mode == 'uniform' or (mode in ('anisorot', 'quantile') and G <= 24))) or (mode == 'uniform' and G == 12):
                views[f'{n}|{mode}|{G}'] = v
    dump(STUDY / 'sweep.json', {'about': 'Study 1+2. One record per (layout, mode, G) on BL N=1,080,814. See studies/grid/README.md for field meanings.', 'layouts': [{'name': n, 'label': l} for n, l in have], 'GS': GS, 'records': sweep})
    # absorption
    ab_rec = json.loads((RESULTS / f"absorb_{rec['layout']}_uniform.json").read_text()); absorbGS = sorted({a['G'] for a in ab_rec})
    allab = []
    for f in sorted(RESULTS.glob('absorb_*.json')): allab += json.loads(f.read_text())
    dump(STUDY / 'absorb.json', {'about': 'Study 3. One record per (layout, mode, G, T, rule).', 'TS': TS, 'records': allab})
    Z = np.asarray(pca()); xyz = layout(rec['layout']); viewGS = [g for g in (8, 12, 16, 24) if g in absorbGS]
    for G in viewGS:
        ijk, dims, pos = cell_pos(xyz, 'uniform', G); f = flat(ijk, dims); tb = block_tables(f, ijk, dims, Z)
        for T in TS:
            a = absorb(f, ijk, dims, Z, pos, T, rec['rule'], tb); c = np.bincount(a['new'], minlength=len(a['cnt'])); s = a['surv']
            views[f'absorb|{G}|{T}'] = {'dims': list(map(int, dims)), 'ijkc': np.concatenate([a['b_ijk'][s], c[s][:, None]], 1).astype(int).ravel().tolist(),
                                        'gone': np.concatenate([a['b_ijk'][~s], a['cnt'][~s][:, None]], 1).astype(int).ravel().tolist()}
    # scale
    scale = []; names = []
    for n in ['monet-2m', 'monet-12m', 'monet-19m', 'monet-104m', 'openalex-2m']:
        p = RESULTS / f'scale_{n}.json'
        if not p.exists(): continue
        names.append(n); scale += [trim(s) for s in json.loads(p.read_text())]
        blk = json.loads((RESULTS / f'scale_blocks_{n}.json').read_text())
        for G in (8, 12, 16):
            if n != 'monet-12m': views[f'scale|{n}|{G}'] = blk[f'uniform/{G}']
    extra = json.loads((RESULTS / 'scale_implied.json').read_text()) if (RESULTS / 'scale_implied.json').exists() else {}
    dump(STUDY / 'scale.json', {'about': 'Study 6. Uniform cubic grid on the scale substrates (measured at each N; MONET substrates share one frame).', 'records': scale, 'implied': extra})
    # interior study
    IS = json.loads((RESULTS / 'interior_summary.json').read_text()) if (RESULTS / 'interior_summary.json').exists() else None
    # images
    blocks = top['blocks']; byn = sorted(blocks, key=lambda b: b['count'])
    D = {'mosaics': [], 'interiors': []}
    if imgs:
        T = Thumbs()
        pick = [byn[int(q * (len(byn) - 1))] for q in (0.02, 0.25, 0.5, 0.75, 0.93, 1.0)]
        assign = np.load(world / 'assign.npz')['block']
        labels = top.get('clusterLabels') or [f'cluster {i}' for i in range(10)]
        for b in pick:
            rw = np.flatnonzero(assign == b['id']); Zb = Z[rw]; out = []
            for label, rows, side, px, note in [
                ('medoid only', [b['medoid']], 1, 256, 'the single most central image; 1 tile'),
                ('random 4×4', reps_random(Zb, rw, 16), 4, 64, '16 uniform random images'),
                ('most central 4×4', reps_central(Zb, rw, 16), 4, 64, '16 nearest the block mean: coherent but repetitive'),
                ('farthest-point 4×4', reps_fps(Zb, rw, 16), 4, 64, 'medoid + farthest-point on the central 90%: shows the edges'),
                ('k-means medoids 4×4 (bundle)', b['reps'], 4, 64, '16 clusters, one medoid each, biggest first'),
                ('k-means medoids 8×8 (bundle)', b['reps64'], 8, 32, '64 clusters at 32 px: a near-LOD option, 4× the bytes')]:
                name = f"mosaic_{b['id']}_{label.split(' ')[0].replace('-', '')}_{side}.webp"; mosaic(T, rows, side, px).save(GAL / 'img' / name, 'WEBP', quality=80)
                out.append({'label': label, 'note': note, 'src': 'img/' + name})
            D['mosaics'].append({'id': b['id'], 'n': b['count'], 'cluster': labels[b['cluster']], 'imgs': out})
        built = [b for b in byn if b.get('interior')]
        for b in [built[int(q * (len(built) - 1))] for q in np.linspace(0, 1, 12)]:
            blk = read_block(world / 'blocks' / f"{b['id']}.bin"); name = f"interior_{b['id']}.webp"; interior_image(T, blk).save(GAL / 'img' / name, 'WEBP', quality=78)
            i = b['interior']; D['interiors'].append({'id': b['id'], 'n': b['count'], 'g': i['g'], 'leaves': i['leaves'], 'leafMed': i['leafMed'], 'leafMax': i['leafMax'], 'src': 'img/' + name})
        dump(GAL / 'data' / 'images.json', D)
    else:
        D = json.loads((GAL / 'data' / 'images.json').read_text())
    text = json.loads((STUDY / 'gallery_text.json').read_text()) if (STUDY / 'gallery_text.json').exists() else {}
    budget = json.loads((STUDY / 'budget.json').read_text()) if (STUDY / 'budget.json').exists() else None
    keep = ('layout', 'mode', 'G', 'occupied', 'fill', 'med', 'ptw', 'max', 'gini', 'u10b', 'u10p', 'n26', 'buriedPts', 'comps', 'recall', 'recallAdj', 'seen', 'sky')
    gal = {'meta': {'n': N, 'rec': rec, 'GS': GS, 'TS': TS, 'layoutCompareG': 12, 'chartLayouts': [n for n in ('old', 'c_md03', 'c_md06') if any(n == h[0] for h in have)], 'modes': ['uniform', 'anisorot', 'quantile'], 'absorbGS': viewGS,
                    'scaleNames': [n for n in names if n != 'monet-12m'], 'scaleGS': GS + [48, 64], 'scaleViewGS': [8, 12, 16], 'scaleViewG': 12},
           'layouts': [{'name': n, 'label': l} for n, l in have], 'sweep': [{k: s[k] for k in keep} for s in sweep], 'views': views,
           'absorb': [a for a in ab_rec if a['G'] in viewGS], 'scale': [{k: s[k] for k in keep} for s in scale],
           'mosaics': D['mosaics'], 'interiors': D['interiors'], 'interiorStudy': (IS or {}).get('table'), 'budget': (budget or {}).get('table'), 'scaleTable': extra.get('table'), 'text': text}
    dump(GAL / 'data' / 'gallery.json', gal)
    print('gallery.json', (GAL / 'data' / 'gallery.json').stat().st_size, 'views', len(views))


if __name__ == '__main__':
    main()
