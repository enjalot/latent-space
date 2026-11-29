"""Shared writer / reader for the text-worlds naming hierarchy (schema in <worlds>/<dataset>/hierarchy/README.md;
<worlds> is `worlds` in configs/text.toml).

Levels fine -> sub -> top. Ids at every level are renumbered so that children of one parent are contiguous:
fine ids are sorted by (top, sub), sub ids by top. Rows are listed in `rows.order` sorted by fine id, so every node at
every level is one contiguous run of `rows.order` (`<level>.start[k] : <level>.start[k+1]`).
"""
import json, sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()

ROOT = S.worlds
LEVELS = ('fine', 'sub', 'top')


def unit(x):
    x = np.asarray(x, np.float32); return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-12)


def groupsum(lab, X, k, w=None, chunk=1 << 18):
    """Sum of rows of X per label (float64), optionally weighted; X may be a memmap."""
    out = np.zeros((k, X.shape[1]), np.float64)
    for a in range(0, len(lab), chunk):
        l = lab[a:a + chunk]; x = np.asarray(X[a:a + chunk], np.float32)
        if w is not None:
            x = x * w[a:a + chunk, None].astype(np.float32)
        o = np.argsort(l, kind='stable'); ls = l[o]; st = np.flatnonzero(np.r_[True, ls[1:] != ls[:-1]])
        out[ls[st]] += np.add.reduceat(x[o].astype(np.float64), st, axis=0)
    return out


def renumber(row_fine, fine_sub, sub_top):
    """Renumber so children are contiguous. Returns new (row_fine, fine_sub, sub_top) plus the old ids per new id."""
    ks = len(sub_top); so = np.lexsort((np.arange(ks), sub_top)); snew = np.empty(ks, np.int64); snew[so] = np.arange(ks)
    fs = snew[fine_sub]; kf = len(fs); fo = np.lexsort((np.arange(kf), fs)); fnew = np.empty(kf, np.int64); fnew[fo] = np.arange(kf)
    return fnew[row_fine], fs[fo], sub_top[so], fo, so


def write(out, row_fine, fine_sub, sub_top, row_pos, sums, meta, pos_note):
    """row_fine (N,), fine_sub (kf,), sub_top (ks,) already contiguous-renumbered; row_pos (N,3) float; sums (kf,D) = summed
    (centred, if the dataset is centred) unit row vectors per fine node, or any weighted sum whose direction is the fine mean."""
    out = Path(out); out.mkdir(parents=True, exist_ok=True); N = len(row_fine); kf, ks, kt = len(fine_sub), len(sub_top), int(sub_top.max()) + 1
    assert (np.diff(fine_sub) >= 0).all() and (np.diff(sub_top) >= 0).all()
    order = np.argsort(row_fine, kind='stable').astype(np.int32); np.save(out / 'rows.order.i32.npy', order); np.save(out / 'rows.fine.i32.npy', row_fine.astype(np.int32))
    size_f = np.bincount(row_fine, minlength=kf).astype(np.int64); lab = dict(fine=np.arange(kf), sub=fine_sub, top=sub_top[fine_sub]); K = dict(fine=kf, sub=ks, top=kt)
    psum = np.stack([np.bincount(row_fine, weights=row_pos[:, j].astype(np.float64), minlength=kf) for j in range(3)], 1)
    stats = {}
    for lv in LEVELS:
        k = K[lv]; l = lab[lv]; size = np.bincount(l, weights=size_f, minlength=k).astype(np.int64); start = np.r_[0, np.cumsum(size)].astype(np.int64)
        pos = np.stack([np.bincount(l, weights=psum[:, j], minlength=k) for j in range(3)], 1) / np.maximum(size, 1)[:, None]
        S = np.zeros((k, sums.shape[1]), np.float64); np.add.at(S, l, sums) if lv != 'fine' else S.__iadd__(sums)
        np.save(out / f'{lv}.size.i64.npy', size); np.save(out / f'{lv}.start.i64.npy', start); np.save(out / f'{lv}.pos.f32.npy', pos.astype(np.float32)); np.save(out / f'{lv}.mean.f16.npy', unit(S).astype(np.float16))
        stats[lv] = dict(k=int(k), size_min=int(size.min()), size_p10=int(np.quantile(size, .1)), size_median=int(np.median(size)), size_p90=int(np.quantile(size, .9)), size_max=int(size.max()))
    np.save(out / 'fine.parent.i32.npy', fine_sub.astype(np.int32)); np.save(out / 'sub.parent.i32.npy', sub_top.astype(np.int32))
    np.save(out / 'sub.child_start.i32.npy', np.searchsorted(fine_sub, np.arange(ks + 1)).astype(np.int32)); np.save(out / 'top.child_start.i32.npy', np.searchsorted(sub_top, np.arange(kt + 1)).astype(np.int32))
    meta = dict(meta, n_rows=int(N), dim=int(sums.shape[1]), levels=stats, position_frame=pos_note); (out / 'meta.json').write_text(json.dumps(meta, indent=1)); return meta


class Hierarchy:
    """Reader. h = Hierarchy('openalex'); h.rows('sub', 12) -> row ids; h.parent['fine'] ; h.mean('top')."""
    def __init__(self, dataset, root=ROOT):
        self.dir = Path(root) / dataset / 'hierarchy'; self.meta = json.loads((self.dir / 'meta.json').read_text())
        ld = lambda n: np.load(self.dir / n, mmap_mode='r')
        self.order = ld('rows.order.i32.npy'); self.fine = ld('rows.fine.i32.npy')
        self.size = {lv: ld(f'{lv}.size.i64.npy') for lv in LEVELS}; self.start = {lv: ld(f'{lv}.start.i64.npy') for lv in LEVELS}; self.pos = {lv: ld(f'{lv}.pos.f32.npy') for lv in LEVELS}
        self.parent = dict(fine=ld('fine.parent.i32.npy'), sub=ld('sub.parent.i32.npy')); self.child_start = dict(sub=ld('sub.child_start.i32.npy'), top=ld('top.child_start.i32.npy'))

    def mean(self, lv):
        return np.load(self.dir / f'{lv}.mean.f16.npy').astype(np.float32)

    def rows(self, lv, k):
        return np.asarray(self.order[self.start[lv][k]:self.start[lv][k + 1]])

    def children(self, lv, k):
        a = self.child_start[lv]; return np.arange(a[k], a[k + 1])
