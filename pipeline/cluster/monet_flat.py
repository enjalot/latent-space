"""A flat MONET world: every sub-container of a three-level world at the top level, no containers above them.

  python monet_flat.py world-monet-v1-leaf16      ->  world-monet-v1-leaf16-flat  (+ its proto-aux sidecars)
  python monet_flat.py <world> <l2 row labels>    a world whose sub-containers are not labels-l2 (the E3 worlds)

Nothing is recomputed from images. The bundle is the three-level world's sub-worlds put side by side: interiors, interior
atlases, mosaics and thumbnail refs are symlinks to the sub-worlds' files; top.json, the two atlases of surface pictures,
the shape sidecars and the names are joined from the sub-worlds'. The one new thing is where each sub-container sits in
the whole map (the sub-worlds only know their place inside their container): the median map position of its images,
from the ruler compute's labels-l2 and the chained map.
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, math, os, sys, time
from pathlib import Path
import numpy as np
from PIL import Image

M = CFG.ruler_m; ROOT = CFG.cluster; AUX = ROOT / 'proto-aux'
src = sys.argv[1]; dst = src + '-flat'; S = ROOT / src; D = ROOT / dst
top = json.loads((S / 'top.json').read_text()); t0 = time.time()


def link(target, at):
    at.parent.mkdir(parents=True, exist_ok=True)
    if at.is_symlink() or at.exists(): at.unlink()
    os.symlink(target, at)


# where each sub-container is in the whole map: median of its images, and how far 30% / 90% of them reach from it
P = np.load(M / 'map' / 'coords3d.f32.npy'); L2 = np.load(sys.argv[2] if len(sys.argv) > 2 else M / 'labels-l2.i32.npy'); o = np.argsort(L2, kind='stable'); sl = L2[o]
place = {}
for g in np.unique(sl):
    m = o[np.searchsorted(sl, g):np.searchsorted(sl, g, 'right')]; X = P[m].astype(np.float64); c = np.median(X, 0); d = np.linalg.norm(X - c, axis=1)
    place[int(g)] = (c * 2 - 1, float(np.quantile(d, .3)) * 2, float(np.quantile(d, .9)) * 2)
print('places', len(place), round(time.time() - t0), 's', flush=True)

clusters = []; hulls = []; names = []; shapes = []; sblob = bytearray(); wblob = bytearray(); w2 = []; w2blob = bytearray(); bytes_linked = 0
total = sum(c['count'] for c in top['clusters'])
for C in top['clusters']:
    sub = f"sub/{C['id']}"; st = json.loads((S / sub / 'top.json').read_text())
    sj = json.loads((AUX / 'shapes' / src / sub / 'shapes.json').read_text())['clusters']; sb = (AUX / 'shapes' / src / sub / 'shapes.bin').read_bytes(); wb = (AUX / 'shapes' / src / sub / 'wrap.bin').read_bytes()
    j2 = json.loads((AUX / 'shapes' / src / sub / 'wrap2.json').read_text()); b2 = (AUX / 'shapes' / src / sub / 'wrap2.bin').read_bytes()
    nm = json.loads((AUX / 'names' / src / sub / 'names.json').read_text()) if (AUX / 'names' / src / sub / 'names.json').exists() else None
    for i, c in enumerate(st['clusters']):
        cid = c['id']; pos, core, spread = place[cid]
        x = {k: c[k] for k in ('id', 'kind', 'count', 'color', 'label', 'labels', 'reps', 'mosaicRows', 'mosaic', 'neighbours', 'interior')}
        x.update(pos=[round(float(v), 5) for v in pos], radius=round(float((c['count'] / total * 0.08 * 8 / 4.19) ** (1 / 3)), 5), axes=[1, 1, 1], rot=[[1, 0, 0], [0, 1, 0], [0, 0, 1]], blob=c.get('blob'), container=C['id'])
        clusters.append(x)
        hulls.append(dict(c=x['pos'], r=round(max(core, 1e-3), 5), inr=0.5, v=[1, 0, 0, -1, 0, 0, 0, 1, 0, 0, 0, 1], f=[0, 2, 3, 1, 3, 2, 0, 1, 2, 0, 3, 1], purity=0, coverage=0.3))
        names.append((nm['clusters'][i] if nm else dict(name=c['label'], description='', named=0, cores=[])))
        r = sj[i]; shapes.append(dict(g=r['g'], n=r['n'], off=len(sblob) // 4, w=dict(r['w'], off=len(wblob) // 4))); sblob += sb[r['off'] * 4:(r['off'] + r['n']) * 4]; wblob += wb[r['w']['off'] * 4:(r['w']['off'] + r['w']['n']) * 4]
        q = j2['clusters'][i]; tt = dict(q['t'], off=len(w2blob) // 4); w2blob += b2[q['t']['off'] * 4:(q['t']['off'] + q['t']['n']) * 4]; rr = dict(q['r'], off=len(w2blob) // 4); w2blob += b2[q['r']['off'] * 4:(q['r']['off'] + q['r']['n']) * 4]
        w2.append(dict(g=q['g'], n=q['n'], t=tt, r=rr))
        for f in (c['interior']['bin'], c['interior']['meta'], c['mosaic']): link(S / sub / f, D / f)
        for p in range(c['interior']['atlasPages']): link(S / sub / 'atlas' / f"{cid}-{p}.webp", D / 'atlas' / f"{cid}-{p}.webp"); bytes_linked += (S / sub / 'atlas' / f"{cid}-{p}.webp").stat().st_size
        link(AUX / src / sub / 'refs' / f'{cid}.bin', AUX / dst / 'refs' / f'{cid}.bin')
print('joined', len(clusters), 'sub-containers', round(time.time() - t0), 's', flush=True)

# the two atlases of surface pictures, from the mosaics: cell i = cluster i of top.json
n = len(clusters); T = top_T = 4
def atlas(cell, path):
    cols = math.ceil(math.sqrt(n)); sheet = Image.new('RGB', (cols * cell, math.ceil(n / cols) * cell), (20, 16, 14))
    for i, c in enumerate(clusters): sheet.paste(Image.open(D / c['mosaic']).convert('RGB').resize((cell, cell), Image.LANCZOS), ((i % cols) * cell, (i // cols) * cell))
    path.parent.mkdir(parents=True, exist_ok=True); sheet.save(path, quality=80, method=4); return cols, sheet.size, path.stat().st_size
tc, tsz, tb = atlas(64, D / 'top-atlas.webp'); fc, fsz, fb = atlas(128, AUX / 'faces' / dst / 'faces.webp')
(AUX / 'faces' / dst / 'faces.json').write_text(json.dumps(dict(cellPx=128, cols=fc, tiles=4, width=fsz[0], height=fsz[1], bytes=fb)))

doc = {k: top[k] for k in ('version', 'dataset', 'thumbs', 'unassigned', 'interiorAtlas', 'blobDirections') if k in top}
doc.update(n=total, k=n, labelsName='monet-v1-l2-flat', method=f"every sub-container of {src} at the top level (Leiden over centroids, nested level), placed at the median map position of its images",
           layout=dict(name='map', fill=0.08, units='scene fits [-1,1]^3; radius in the same units'), levels=2, flatOf=src, leafLevel=json.loads((S / 'sub' / str(top['clusters'][0]['id']) / 'top.json').read_text()).get('leafLevel'),
           topAtlas=dict(file='top-atlas.webp', cellPx=64, cellsPerSide=tc, tilesPerCell=4, note='cluster i of top.json is at column i % cellsPerSide'), mosaic=dict(px=256, tilesPerSide=4), clusters=clusters)
(D / 'top.json').write_text(json.dumps(doc, separators=(',', ':')))
out = AUX / 'shapes' / dst; out.mkdir(parents=True, exist_ok=True)
(out / 'shapes.json').write_text(json.dumps(dict(clusters=shapes), separators=(',', ':'))); (out / 'shapes.bin').write_bytes(bytes(sblob)); (out / 'wrap.bin').write_bytes(bytes(wblob))
(out / 'wrap2.json').write_text(json.dumps(dict(room=2, clusters=w2), separators=(',', ':'))); (out / 'wrap2.bin').write_bytes(bytes(w2blob))
(AUX / 'map' / dst).mkdir(parents=True, exist_ok=True); (AUX / 'map' / dst / 'hulls.json').write_text(json.dumps(dict(stats=dict(keep=0.3, note='placeholders: position and core radius only'), hulls=hulls), separators=(',', ':')))
(AUX / 'names' / dst).mkdir(parents=True, exist_ok=True); (AUX / 'names' / dst / 'names.json').write_text(json.dumps(dict(version=2, models=None, cores=[], clusters=names), separators=(',', ':')))
(D / 'README.md').write_text(f"# {dst}\n\nMade by `latent-hunt-lab/pipeline/cluster/monet_flat.py {src}`: the {n} sub-containers of `{src}` at the top level, two levels in all. Interiors, atlases, mosaics and refs are symlinks into `../{src}/sub/`.\n")
sz = lambda p: p.stat().st_size
print(json.dumps(dict(world=dst, clusters=n, images=total, topJson=sz(D / 'top.json'), topAtlas=[tsz, tb], faces=[fsz, fb], shapes=sz(out / 'shapes.bin') + sz(out / 'shapes.json'), wrap2=sz(out / 'wrap2.bin') + sz(out / 'wrap2.json'), wrap=sz(out / 'wrap.bin'), hulls=sz(AUX / 'map' / dst / 'hulls.json'), names=sz(AUX / 'names' / dst / 'names.json'), seconds=round(time.time() - t0))))
