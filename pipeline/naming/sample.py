"""Step 1 of naming: pick the images that stand for each group and make a contact sheet. See README.md."""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse, json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'cluster'))
import common as C

OUT = CFG.naming
NEAR, FAR, CELL = 8, 4, int(__import__('os').environ.get('NAMING_CELL', '256'))   # NAMING_CELL: smaller sheets for large runs (fewer image tokens)


def bl():
    return dict(n=C.N, z=C.load_z(128), thumbs=C.Thumbs())


def monet():
    """The MONET pool as the ruler compute sees it: image i is row i of hunt-monet/rows.npy (19,334,153 images),
    vectors are its PCA-768 file (same order), thumbnails come from the pool by rows[i]."""
    import io
    sys.path.insert(0, str(CFG.scope3d))
    from lsvoxel.monet_thumbs import MonetThumbStore
    M = CFG.ruler_m; POOL = CFG.monet_pool
    rows = np.load(M / 'rows.npy'); z = np.load(M / 'pca768.f16.npy', mmap_mode='r')
    store = MonetThumbStore(); sh = np.load(POOL / 'prov_shard_idx.npy', mmap_mode='r'); lr = np.load(POOL / 'prov_local_row.npy', mmap_mode='r')

    class T:
        def image(self, i, size):
            from PIL import Image
            r = int(rows[i]); b = store.read(int(sh[r]), int(lr[r]))
            if not b: return Image.new('RGB', (size, size), (24, 20, 18))
            im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; q = min(w, h)
            return im.crop(((w - q) // 2, (h - q) // 2, (w - q) // 2 + q, (h - q) // 2 + q)).resize((size, size), Image.Resampling.LANCZOS)
    return dict(n=len(rows), z=z, thumbs=T())


def monet104():
    """All 103.6M MONET world images as the ruler's 104M build stores them: image i is storage position i
    (n/monet-104m/rows.npy gives its global row). Vectors are that build's PCA-768, read through its own reader. The file
    holding the last quarter of them (segment C, 25.7M rows) was removed after the build, so `limit` says where the
    vectors stop: a group's median and its example images are taken from its members below that position."""
    import io
    sys.path.insert(0, str(CFG.scope3d)); sys.path.insert(0, str(CFG.basemap))
    from lsvoxel.monet_thumbs import MonetThumbStore
    try:
        from experiments.ruler_20261109 import n1
    except ImportError:
        sys.path.insert(0, str(CFG.basemap / 'research/campaigns/2026-11_recipe'))
        from ruler_20261109 import n1

    class Vectors(n1.Pop):                                    # segments A and B only
        def __init__(self):
            self.a = np.load(n1.OUT / 'seg-a-rolepos.npy'); self.b = np.load(n1.OUT / 'seg-b-m1pos.npy'); self.na, self.nb = len(self.a), len(self.b)
            self.head = np.load(n1.ROOT / 'f/q3/monet-ref19m.f16.npy', mmap_mode='r'); self.tail = np.load(n1.H2 / 'ref-tail.f16.npy', mmap_mode='r'); self.HEAD = len(self.head)
            self.B = np.load(n1.M1 / 'pca768.f16.npy', mmap_mode='r'); self.shape = (self.na + self.nb, 768)
            import mmap                                       # a few rows at a time from 100+ GB files: without this, readahead turns each 1.5 KB row into ~128 KB
            for arr in (self.head, self.tail, self.B): arr._mmap.madvise(mmap.MADV_RANDOM)

        def __getitem__(self, idx):
            idx = np.asarray(idx); assert idx.max() < self.na + self.nb; out = np.empty((len(idx), 768), np.float32); m = idx < self.na
            if m.any(): out[m] = self._gather_a(self.a[idx[m]]) if hasattr(self, '_gather_a') else self._a(self.a[idx[m]])
            if (~m).any(): out[~m] = np.asarray(self.B[np.sort(self.b[idx[~m] - self.na])], np.float32)[np.argsort(np.argsort(self.b[idx[~m] - self.na]))]
            return out
    z = Vectors(); rows = np.load(n1.OUT / 'rows.npy', mmap_mode='r'); sh, lr = n1.global_prov(); store = MonetThumbStore()

    class T:
        def image(self, i, size):
            from PIL import Image
            r = int(rows[i]); b = store.read(int(sh[r]), int(lr[r]))
            if not b: return Image.new('RGB', (size, size), (24, 20, 18))
            im = Image.open(io.BytesIO(b)).convert('RGB'); w, h = im.size; q = min(w, h)
            return im.crop(((w - q) // 2, (h - q) // 2, (w - q) // 2 + q, (h - q) // 2 + q)).resize((size, size), Image.Resampling.LANCZOS)
    return dict(n=len(rows), z=z, thumbs=T(), limit=z.shape[0])


DATASETS = {'bl': bl, 'monet': monet, 'monet104': monet104}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--labels', required=True); ap.add_argument('--run', required=True); ap.add_argument('--dataset', default='bl')
    ap.add_argument('--min', type=int, default=30, help='groups smaller than this are skipped')
    ap.add_argument('--cap', type=int, default=0, help='use at most this many randomly drawn members of a group for its median and nearest images (0 = all)')
    a = ap.parse_args()
    from PIL import Image
    d = DATASETS[a.dataset](); z = d['z']; lab = np.load(a.labels); assert len(lab) == d['n'], (len(lab), d['n'])
    run = OUT / a.run; (run / 'sheets').mkdir(parents=True, exist_ok=True)
    order = np.argsort(lab, kind='stable'); sorted_lab = lab[order]
    u, cnt = np.unique(sorted_lab[sorted_lab >= 0], return_counts=True); ids = [int(g) for g, k in zip(u, cnt) if k >= a.min]; size = dict(zip(u.tolist(), cnt.tolist()))
    med = np.zeros((len(ids), z.shape[1]), np.float32); groups = []; rng = np.random.default_rng(7); kept = []
    for gi, g in enumerate(ids):
        m = order[np.searchsorted(sorted_lab, g):np.searchsorted(sorted_lab, g, 'right')]
        if d.get('limit') is not None: m = m[m < d['limit']]             # only the members whose vectors are on disk
        if len(m) < NEAR: continue
        if a.cap and len(m) > a.cap: m = rng.choice(m, a.cap, replace=False)
        m = np.sort(m); Z = np.asarray(z[m], np.float32); Z /= np.linalg.norm(Z, axis=1, keepdims=True) + 1e-9
        c = np.median(Z, 0); c /= np.linalg.norm(c) + 1e-9; med[gi] = c; kept.append(gi)           # the group's MEDIAN vector: typical, not pulled by strays
        sim = Z @ c; near = np.argsort(-sim)[:NEAR]
        rest = np.setdiff1d(np.arange(len(m)), near); far = rng.choice(rest, min(FAR, len(rest)), replace=False) if len(rest) else np.array([], int)
        rows = [int(m[i]) for i in near] + [int(m[i]) for i in far]
        sheet = Image.new('RGB', (4 * CELL, 3 * CELL), (20, 18, 16))
        for k, r in enumerate(rows):
            sheet.paste(d['thumbs'].image(r, CELL - 6), ((k % 4) * CELL + 3, (k // 4) * CELL + 3))
        sheet.save(run / 'sheets' / f'{g}.jpg', quality=85)
        groups.append(dict(id=g, count=int(size[g]), rows=rows, near=NEAR, medianSim=round(float(np.median(sim)), 3)))
        if gi % 50 == 0: print(gi, '/', len(ids), flush=True)
    med = med[kept]; ids = [ids[i] for i in kept]                  # (a group with no usable members is left out)
    S = med @ med.T; np.fill_diagonal(S, -2)
    for gi, grp in enumerate(groups):
        o = np.argsort(-S[gi])[:5]; grp['neighbours'] = [dict(id=ids[j], sim=round(float(S[gi, j]), 3)) for j in o]
    (run / 'samples.json').write_text(json.dumps(dict(dataset=a.dataset, labels=a.labels, layout=f'{NEAR} nearest the median (rows 1-2), {FAR} random others (row 3)', groups=groups), indent=1))
    print('wrote', run / 'samples.json', len(groups), 'groups')


if __name__ == '__main__':
    main()
