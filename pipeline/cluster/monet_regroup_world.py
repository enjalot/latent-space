"""A three-level MONET world from a regrouping of the flat world's 2,049 sub-containers (hunt tiles plan, E1 / E2 step 4).

  python monet_regroup_world.py <cut name> <world name>
      cut: <cluster>/work/e/<cut>.npy (container per sub-container id, regroup.py)
      e.g. python monet_regroup_world.py e2-D-map-150 world-monet-v1-leaf16-e2map150

Nothing below the containers is recomputed: sub-container entries, interiors, interior atlases, mosaics, thumbnail refs,
shapes and names come from world-monet-v1-leaf16-flat (which links into world-monet-v1-leaf16's sub-worlds). New:
  top level   one record per container: median map position of its images, a shell grid from its members' map positions
              (monet_world.shape_meta), a mosaic of 64 of its sub-containers' pictures, nearest containers by mean vector
  sub/<c>/    a world of the container's sub-containers, each placed at the mean of its images in the container's own cube
Names for the containers come from the naming pipeline when its run exists (publish step), else the largest member's name.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, math, os, sys, time
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import monet_world as mw  # noqa: E402

ROOT = CFG.cluster; AUX = ROOT / 'proto-aux'; FLAT = 'world-monet-v1-leaf16-flat'
M = CFG.ruler_m


def link(target, at):
    at.parent.mkdir(parents=True, exist_ok=True)
    if at.is_symlink() or at.exists():
        at.unlink()
    os.symlink(Path(target).resolve(), at)


def main(cutname, dst):
    t0 = time.time(); D = ROOT / dst; F = ROOT / FLAT
    cut = np.load(ROOT / 'work' / 'e' / f'{cutname}.npy'); flat = json.loads((F / 'top.json').read_text()); byid = {c['id']: c for c in flat['clusters']}
    fidx = {c['id']: i for i, c in enumerate(flat['clusters'])}
    sj = json.loads((AUX / 'shapes' / FLAT / 'shapes.json').read_text())['clusters']; sb = (AUX / 'shapes' / FLAT / 'shapes.bin').read_bytes(); wb = (AUX / 'shapes' / FLAT / 'wrap.bin').read_bytes()
    j2 = json.loads((AUX / 'shapes' / FLAT / 'wrap2.json').read_text())['clusters']; b2 = (AUX / 'shapes' / FLAT / 'wrap2.bin').read_bytes()
    names = json.loads((AUX / 'names' / FLAT / 'names.json').read_text())['clusters']
    P = np.load(M / 'map' / 'coords3d.f32.npy'); L2 = np.load(M / 'labels-l2.i32.npy'); row_c = cut[L2]; K = int(cut.max()) + 1
    nodes = np.load(ROOT / 'work' / 'e' / 'nodes.npz'); V = nodes['V']; mass = nodes['mass']
    order = np.argsort(row_c, kind='stable'); st = np.searchsorted(row_c[order], np.arange(K + 1)); N = len(L2)
    Cv = np.zeros((K, V.shape[1])); np.add.at(Cv, cut, V * mass[:, None]); Cv /= np.linalg.norm(Cv, axis=1, keepdims=True); sims = Cv @ Cv.T; np.fill_diagonal(sims, -9)
    tops = []; ylab = {}
    for c in range(K):
        p = order[st[c]:st[c + 1]]; Y = P[p].astype(np.float64); subs = [int(s) for s in np.flatnonzero(cut == c)]; subs.sort(key=lambda s: -byid[s]['count'])
        sm = mw.shape_meta(c, Y, D)                                                    # clusters/<c>.json (shapeOnly shell grid)
        # mosaic: 64 pictures, round robin over the sub-containers by size (each sub's own mosaic rows, best first)
        pools = [list(byid[s].get('mosaicRows', [])) for s in subs]; rows = []
        while len(rows) < 64 and any(pools):
            for q in pools:
                if q and len(rows) < 64:
                    rows.append(q.pop(0))
        (D / 'mosaic').mkdir(parents=True, exist_ok=True); mw.mosaic(rows, 8, 64, D / 'mosaic' / f'{c}.webp')
        pos = Y.mean(0) * 2 - 1; count = int(len(p))
        big = names[fidx[subs[0]]]; ylab[c] = big.get('name') or byid[subs[0]]['label']
        tops.append(dict(id=c, kind='cluster', count=count, pos=[round(float(v), 5) for v in pos], radius=round(0.065 * (count / (N / K)) ** (1 / 3) * (150 / K) ** (1 / 3), 5), axes=[1, 1, 1],
                         rot=[[1, 0, 0], [0, 1, 0], [0, 0, 1]], blob=[1.0] * 42, color=mw.oklch(0.60 + 0.20 * float((pos[1] + 1) / 2), 0.11, float(np.arctan2(pos[2], pos[0]))),
                         label=ylab[c], labels=[ylab[c]], reps=rows[:16], mosaicRows=rows, mosaic=f'mosaic/{c}.webp', neighbours=[int(j) for j in np.argsort(-sims[c])[:5]],
                         interior={'bin': f'clusters/{c}.bin', 'meta': f'clusters/{c}.json', 'grid': sm['grid'], 'leaves': len(subs), 'atlasPages': 0, 'atlasTiles': 0},
                         subworld=f'{dst}/sub/{c}', subCount=len(subs), subs=subs))
        # sub-world: the container's sub-containers in its own cube
        y = mw.cubify(Y); SW = D / 'sub' / str(c); cl = []; shapes = []; sblob = bytearray(); wblob = bytearray(); w2 = []; w2blob = bytearray(); nms = []; hulls = []
        Lp = L2[p]
        for s in subs:
            e = dict(byid[s]); q = Lp == s; e['pos'] = [round(float(v), 5) for v in y[q].mean(0)]
            e['radius'] = round(0.065 * (int(q.sum()) / (count / len(subs))) ** (1 / 3) * (150 / len(subs)) ** (1 / 3), 5); e.pop('container', None)
            cl.append(e)
            for f in (e['interior']['bin'], e['interior']['meta'], e['mosaic']):
                link(F / f, SW / f)
            for pg in range(e['interior']['atlasPages']):
                link(F / 'atlas' / f"{s}-{pg}.webp", SW / 'atlas' / f"{s}-{pg}.webp")
            link(AUX / FLAT / 'refs' / f'{s}.bin', AUX / dst / 'sub' / str(c) / 'refs' / f'{s}.bin')
            i = fidx[s]; r = sj[i]; shapes.append(dict(g=r['g'], n=r['n'], off=len(sblob) // 4, w=dict(r['w'], off=len(wblob) // 4)))
            sblob += sb[r['off'] * 4:(r['off'] + r['n']) * 4]; wblob += wb[r['w']['off'] * 4:(r['w']['off'] + r['w']['n']) * 4]
            qq = j2[i]; tt = dict(qq['t'], off=len(w2blob) // 4); w2blob += b2[qq['t']['off'] * 4:(qq['t']['off'] + qq['t']['n']) * 4]
            rr = dict(qq['r'], off=len(w2blob) // 4); w2blob += b2[qq['r']['off'] * 4:(qq['r']['off'] + qq['r']['n']) * 4]; w2.append(dict(g=qq['g'], n=qq['n'], t=tt, r=rr))
            nms.append(names[i]); hulls.append(dict(c=e['pos'], r=0.05, inr=0.5, v=[1, 0, 0, -1, 0, 0, 0, 1, 0, 0, 0, 1], f=[0, 2, 3, 1, 3, 2, 0, 1, 2, 0, 3, 1], purity=0, coverage=0.3))
        sd = {k: flat[k] for k in ('version', 'dataset', 'thumbs', 'unassigned', 'interiorAtlas', 'blobDirections', 'mosaic') if k in flat}
        sd.update(n=count, k=len(cl), labelsName=f'{dst}-sub-{c}', method=f'sub-containers of container {c} ({cutname})', layout=dict(name='map', fill=0.08), levels=3, leafLevel=16,
                  parent=dict(world=dst, id=c, label=ylab[c]), topAtlas=dict(file='top-atlas.webp', cellPx=64, cellsPerSide=max(1, math.ceil(math.sqrt(len(cl)))), tilesPerCell=4), clusters=cl)
        (SW / 'top.json').write_text(json.dumps(sd, separators=(',', ':'))); atlas(SW, cl, 64)
        o = AUX / 'shapes' / dst / 'sub' / str(c); o.mkdir(parents=True, exist_ok=True)
        (o / 'shapes.json').write_text(json.dumps(dict(clusters=shapes), separators=(',', ':'))); (o / 'shapes.bin').write_bytes(bytes(sblob)); (o / 'wrap.bin').write_bytes(bytes(wblob))
        (o / 'wrap2.json').write_text(json.dumps(dict(room=2, clusters=w2), separators=(',', ':'))); (o / 'wrap2.bin').write_bytes(bytes(w2blob))
        for d_, js in ((AUX / 'names' / dst / 'sub' / str(c), dict(version=2, models=None, cores=[], clusters=nms)),):
            d_.mkdir(parents=True, exist_ok=True); (d_ / ('names.json' if 'names' in str(d_) else 'hulls.json')).write_text(json.dumps(js, separators=(',', ':')))
        if c % 25 == 0:
            mw.log(dst, 'container', c, '/', K, round(time.time() - t0), 's')
    doc = {k: flat[k] for k in ('version', 'dataset', 'thumbs', 'unassigned', 'interiorAtlas', 'blobDirections') if k in flat}
    doc.update(n=N, k=K, labelsName=dst, method=f'{K} containers from {cutname} over the 2,049 sub-containers of world-monet-v1-leaf16 (hunt tiles plan E2); sub-worlds reuse its sub-containers',
               layout=dict(name='map', fill=0.08), levels=3, leafLevel=16, topAtlas=dict(file='top-atlas.webp', cellPx=64, cellsPerSide=math.ceil(math.sqrt(K)), tilesPerCell=4),
               mosaic=dict(px=512, tilesPerSide=8), cut=cutname, clusters=tops)
    (D / 'top.json').write_text(json.dumps(doc, separators=(',', ':'))); atlas(D, tops, 64)
    for t in tops:
        t['axes'] = [t['radius']] * 3
    (D / 'top.json').write_text(json.dumps(doc, separators=(',', ':')))
    np.save(ROOT / 'work' / 'e' / f'{dst}-rowlabels.npy', row_c.astype(np.int32))
    sidecars(dst, row_c, L2, P)
    (D / 'README.md').write_text(f"# {dst}\n\nMade by `pipeline/cluster/monet_regroup_world.py {cutname} {dst}` (branch tiles-20261122): {K} containers over the 2,049 sub-containers of world-monet-v1-leaf16 (cut `{cutname}`, hunt tiles plan E2). Sub-worlds link world-monet-v1-leaf16-flat's parts.\n")
    mw.log(dst, 'done', K, 'containers', round(time.time() - t0), 's')


def sidecars(dst, row_c, L2, P):
    """build_monet_aux's top-level shells, faces and map hulls for this cut (its world_points knows only the l1 / l2 labels,
    so it is given this cut's points), and faces + hulls for every sub-world (sub-world shells were copied above)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'pipeline' / 'world3d')); import build_monet_aux as ba
    top = json.loads((ROOT / dst / 'top.json').read_text()); Pd = P.astype(np.float64)
    def wp(world, t):
        if world == dst:
            return Pd, row_c
        c = int(world.rsplit('/', 1)[1]); p = np.flatnonzero(row_c == c); Y = Pd[p]
        a, b = np.percentile(Y, .5, axis=0), np.percentile(Y, 99.5, axis=0); cen = (a + b) / 2; half = (b - a).max() / 2 * 1.04
        idx = {cc['id']: i for i, cc in enumerate(t['clusters'])}; return (np.clip((Y - cen) / max(half, 1e-9), -1, 1) + 1) / 2, np.array([idx[int(x)] for x in L2[p]])
    ba.world_points = wp
    r = dict(shapes=ba.shapes(dst), faces=ba.faces(dst), map=ba.mapside(dst)); mw.log(dst, 'top sidecars', json.dumps(r))
    for t in top['clusters']:
        w = t['subworld']; ba.faces(w); ba.mapside(w)
    mw.log(dst, 'sub-world sidecars done')


def atlas(W, cl, cell):
    from PIL import Image
    n = len(cl); cols = max(1, math.ceil(math.sqrt(n))); sheet = Image.new('RGB', (cols * cell, math.ceil(n / cols) * cell), (20, 16, 14))
    for i, c in enumerate(cl):
        sheet.paste(Image.open(W / c['mosaic']).convert('RGB').resize((cell, cell), Image.LANCZOS), ((i % cols) * cell, (i // cols) * cell))
    sheet.save(W / 'top-atlas.webp', quality=80, method=4)


def publish_names(dst, run):
    """Names from a naming run (pipeline/naming, groups = this world's containers) into proto-aux/names/<dst>/names.json, the
    containers' labels in top.json, and each sub-world's parent label (its sub-containers keep the flat world's names)."""
    j = json.loads((CFG.naming / run / 'names.json').read_text()); g = {x['id']: x for x in j['groups']}
    D = ROOT / dst; top = json.loads((D / 'top.json').read_text())
    for c in top['clusters']:
        n = g.get(c['id'], {}).get('name')
        if n:
            c['label'] = n; c['labels'] = [n]
        sw = D / 'sub' / str(c['id']) / 'top.json'; sd = json.loads(sw.read_text()); sd['parent']['label'] = c['label']; sw.write_text(json.dumps(sd, separators=(',', ':')))
        nf = AUX / 'names' / dst / 'sub' / str(c['id']) / 'names.json'; nj = json.loads(nf.read_text()); nj['parent'] = c['label']; nf.write_text(json.dumps(nj, separators=(',', ':')))
    (D / 'top.json').write_text(json.dumps(top, separators=(',', ':')))
    out = dict(version=2, models=j.get('models'), cores=[], clusters=[dict(name=(g.get(c['id']) or {}).get('name') or c['label'], description=(g.get(c['id']) or {}).get('description') or '', named=0, cores=[]) for c in top['clusters']])
    (AUX / 'names' / dst).mkdir(parents=True, exist_ok=True); (AUX / 'names' / dst / 'names.json').write_text(json.dumps(out, separators=(',', ':')))
    mw.log(dst, 'names from', run, 'cost', j.get('cost'))


if __name__ == '__main__':
    if sys.argv[1] == 'names':
        publish_names(sys.argv[2], sys.argv[3]); sys.exit()
    main(sys.argv[1], sys.argv[2])
