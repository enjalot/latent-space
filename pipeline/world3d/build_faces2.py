"""Twice as many pictures on a shape, at the same sharpness (replaces build_faces.py's sidecar for the named worlds).

Each cluster gets TWO blocks of tiles x tiles pictures: block A is its existing mosaic (the same pictures as before),
block B is as many new ones, the members nearest the centroids of a k-means over the cluster (so they spread over what
is inside), never repeating block A.

  proto-aux/faces/<world>/faces.webp   blocks of cellPx, 2 per cluster in top.json order (A then B), 16 or 8 columns
  proto-aux/faces/<world>/faces.json   { cellPx, cols, tiles, span: 2, width, height, bytes, rows: [[new rows per cluster]] }
  proto-aux/faces/<world>/near/<id>.webp   the same two blocks side by side at the bundle's mosaic size (the near surface)
The first version is kept beside it as faces.v1.{webp,json}.

  python build_faces2.py bl world-v2-cleiden65k
  python build_faces2.py monet world-monet-v1-leaf16        (its containers and every sub-world; leaf18 shares them)
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import sys, json, math, shutil, time
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / 'pipeline' / 'cluster'))
ROOT = CFG.cluster; AUX = ROOT / 'proto-aux' / 'faces'


def pick(X, k, banned_local):
    """k rows of X (unit vectors): the nearest member to each k-means centroid, largest groups first, skipping banned ones"""
    import faiss
    k = min(k, len(X) - len(banned_local)); 
    if k <= 0: return []
    km = faiss.Kmeans(X.shape[1], k, niter=12, seed=7, verbose=False, min_points_per_centroid=1); km.train(X)
    _, lab = km.index.search(X, 1); size = np.bincount(lab[:, 0], minlength=k); S = X @ km.centroids.T
    out = []; used = set(banned_local)
    for c in np.argsort(-size):
        for i in np.argsort(-S[:, c])[:len(used) + 1]:
            if int(i) not in used: used.add(int(i)); out.append(int(i)); break
    return out


def write(world, top, new_rows, image):
    """new_rows[i]: the T*T new rows of cluster i; image(row, px) -> PIL"""
    cs = top['clusters']; T = top['mosaic']['tilesPerSide']; px = top['mosaic']['px']; n = len(cs)
    out = AUX / world; (out / 'near').mkdir(parents=True, exist_ok=True)
    for f in ('faces.webp', 'faces.json'):
        if (out / f).exists() and not (out / f.replace('faces.', 'faces.v1.')).exists(): shutil.copyfile(out / f, out / f.replace('faces.', 'faces.v1.'))
    cols = 16 if 2 * n > 64 else 8; cell = 256; sheet = Image.new('RGB', (cols * cell, math.ceil(2 * n / cols) * cell), (20, 16, 14)); t = px // T
    for i, c in enumerate(cs):
        A = Image.open(ROOT / world / c['mosaic']).convert('RGB'); B = Image.new('RGB', (px, px), (20, 16, 14))
        for k, r in enumerate(new_rows[i][:T * T]): B.paste(image(r, t), ((k % T) * t, (k // T) * t))
        if len(new_rows[i]) < T * T:                                  # a tiny cluster: fill the rest of B with A's pictures again
            for k in range(len(new_rows[i]), T * T): B.paste(A.crop(((k % T) * t, (k // T) * t, (k % T) * t + t, (k // T) * t + t)), ((k % T) * t, (k // T) * t))
        near = Image.new('RGB', (2 * px, px)); near.paste(A, (0, 0)); near.paste(B, (px, 0)); near.save(out / 'near' / f"{c['id']}.webp", quality=82, method=4)
        for b, im in enumerate((A, B)):
            j = 2 * i + b; sheet.paste(im.resize((cell, cell), Image.LANCZOS), ((j % cols) * cell, (j // cols) * cell))
    sheet.save(out / 'faces.webp', quality=82, method=5); b = (out / 'faces.webp').stat().st_size
    (out / 'faces.json').write_text(json.dumps(dict(cellPx=cell, cols=cols, tiles=T, span=2, width=sheet.width, height=sheet.height, bytes=b, rows=[[int(r) for r in x] for x in new_rows])))
    return b, sheet.size


def bl(world):
    import common as C
    z = C.load_z(128); th = C.Thumbs(); top = json.loads((ROOT / world / 'top.json').read_text()); T = top['mosaic']['tilesPerSide']; rng = np.random.default_rng(11); new = []
    for c in top['clusters']:
        n = json.loads((ROOT / world / c['interior']['meta']).read_text())['count']; rows = np.fromfile(ROOT / world / c['interior']['bin'], dtype='<u4', count=n).astype(np.int64)
        have = set(c['mosaicRows']); s = rows if n <= 20000 else rng.choice(rows, 20000, replace=False); s = np.unique(np.r_[s, [r for r in have if r in set(rows.tolist())]])
        X = np.asarray(z[s], np.float32); X /= np.linalg.norm(X, axis=1, keepdims=True) + 1e-9
        new.append([int(s[i]) for i in pick(X, T * T, [int(i) for i in np.flatnonzero(np.isin(s, list(have)))])])
    b, size = write(world, top, new, th.image); print(world, len(new), 'clusters', size, f'{b / 1e6:.2f} MB', flush=True)


def monet(world):
    import io
    sys.path.insert(0, str(CFG.scope3d))
    from lsvoxel.monet_thumbs import MonetThumbStore
    M = CFG.ruler_m; POOL = CFG.monet_pool
    rows = np.load(M / 'rows.npy'); z = np.load(M / 'pca768.f16.npy', mmap_mode='r'); pos_of = np.full(19344847, -1, np.int64); pos_of[rows] = np.arange(len(rows))
    store = MonetThumbStore(); sh = np.load(POOL / 'prov_shard_idx.npy', mmap_mode='r'); lr = np.load(POOL / 'prov_local_row.npy', mmap_mode='r')

    def image(r, size):
        b = store.read(int(sh[r]), int(lr[r]))
        if not b: return Image.new('RGB', (size, size), (24, 20, 18))
        im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; q = min(w, h)
        return im.crop(((w - q) // 2, (h - q) // 2, (w - q) // 2 + q, (h - q) // 2 + q)).resize((size, size), Image.Resampling.LANCZOS)
    rng = np.random.default_rng(11); t0 = time.time(); total = 0

    def level(name, lab, cap):
        top = json.loads((ROOT / name / 'top.json').read_text()); T = top['mosaic']['tilesPerSide']; new = []
        for c in top['clusters']:
            m = order[np.searchsorted(sorted_lab[lab], c['id']):np.searchsorted(sorted_lab[lab], c['id'], 'right')] if False else members[lab][c['id']]
            have = pos_of[np.asarray(c['mosaicRows'], np.int64)]; s = m if len(m) <= cap else rng.choice(m, cap, replace=False); s = np.unique(np.r_[s, have[have >= 0]])
            X = np.asarray(z[s], np.float32); X /= np.linalg.norm(X, axis=1, keepdims=True) + 1e-9
            new.append([int(rows[s[i]]) for i in pick(X, T * T, [int(i) for i in np.flatnonzero(np.isin(s, have))])])
        return write(name, top, new, image)
    members = {}; order = None; sorted_lab = {}
    for key, f in (('l1', 'labels-l1.i32.npy'), ('l2', 'labels-l2.i32.npy')):
        L = np.load(M / f); o = np.argsort(L, kind='stable'); sl = L[o]; u = np.unique(sl); members[key] = {int(g): o[np.searchsorted(sl, g):np.searchsorted(sl, g, 'right')] for g in u}
    b, size = level(world, 'l1', 4000); print(world, 'containers', size, f'{b / 1e6:.2f} MB', round(time.time() - t0), 's', flush=True)
    top = json.loads((ROOT / world / 'top.json').read_text())
    for i, c in enumerate(top['clusters']):
        b, size = level(f"{world}/sub/{c['id']}", 'l2', 2000); total += b
        if i % 10 == 0: print('sub-worlds', i, '/', len(top['clusters']), f'{total / 1e6:.1f} MB so far', round(time.time() - t0), 's', flush=True)
    print(world, 'sub-worlds done', f'{total / 1e6:.1f} MB', round(time.time() - t0), 's', flush=True)


if __name__ == '__main__':
    kind, worlds = sys.argv[1], sys.argv[2:]
    for w in worlds: (bl if kind == 'bl' else monet)(w)
