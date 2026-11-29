"""Turn a worlds-track bundle (<worlds>/world-<name>/) into the hierarchy layout the builder reads,
with the bundle's LEAVES as cells: hier/<name>/ gets rows.order (rows in leaf order), fine.* = leaves, sub.*, top.*,
fine.sample.i32.npy (K x 4 row ids nearest each leaf's centre, -1 padded: the preview lines) and fine.hfine.i32.npy
(the naming hierarchy's fine node of each leaf: where a cell's name comes from).

    python pipeline/textpack/bundle.py world-openalex-v1          (writes <pack>/hier/<name>/; <worlds>, <pack>: configs/text.toml)
"""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); import textsettings  # noqa: E402
S = textsettings.load()
W = S.worlds; name = sys.argv[1]; world = W / name; out = S.pack / 'hier' / name; out.mkdir(parents=True, exist_ok=True)
top = json.loads((world / 'top.json').read_text()); H = W / top['dataset'] / 'hierarchy'; ks = top['k']; sparent = np.load(H / 'sub.parent.i32.npy'); assert len(sparent) == ks
order = []; fsize = []; fparent = []; sample = []; hfine = []
for s in range(ks):
    meta = json.loads((world / f'clusters/{s}.json').read_text()); n = meta['count']; rows = np.fromfile(world / f'clusters/{s}.bin', dtype='<u4', count=n); order.append(rows)
    for lf in meta['leaves']:
        fsize.append(lf['count']); fparent.append(s); hfine.append(lf.get('fine', -1)); sm = [int(rows[i]) for i in lf.get('sample', [])[:4]]; sample.append(sm + [-1] * (4 - len(sm)))
order = np.concatenate(order); fsize = np.array(fsize, np.int64); fparent = np.array(fparent, np.int32); kt = int(sparent.max()) + 1
assert fsize.sum() == len(order) and (np.diff(fparent) >= 0).all() and (np.diff(sparent) >= 0).all()
sv = lambda n, a: np.save(out / n, a)
sv('rows.order.i32.npy', order.astype(np.int32)); sv('fine.size.i64.npy', fsize); sv('fine.start.i64.npy', np.r_[0, np.cumsum(fsize)]); sv('fine.parent.i32.npy', fparent); sv('fine.sample.i32.npy', np.array(sample, np.int32)); sv('fine.hfine.i32.npy', np.array(hfine, np.int32))
ss = np.bincount(fparent, weights=fsize, minlength=ks).astype(np.int64); sv('sub.size.i64.npy', ss); sv('sub.start.i64.npy', np.r_[0, np.cumsum(ss)]); sv('sub.parent.i32.npy', sparent)
ts = np.bincount(sparent, weights=ss, minlength=kt).astype(np.int64); sv('top.size.i64.npy', ts); sv('top.start.i64.npy', np.r_[0, np.cumsum(ts)])
sv('sub.child_start.i32.npy', np.searchsorted(fparent, np.arange(ks + 1)).astype(np.int32)); sv('top.child_start.i32.npy', np.searchsorted(sparent, np.arange(kt + 1)).astype(np.int32))
(out / 'meta.json').write_text(json.dumps(dict(dataset=top['dataset'], kind=f'cells = leaves of the worlds-track bundle {name}', bundle=str(world), n_rows=int(len(order)), rows='hierarchy row ids of ' + str(H),
                                              levels=dict(fine=dict(k=len(fsize), min=int(fsize.min()), median=int(np.median(fsize)), max=int(fsize.max())), sub=dict(k=ks), top=dict(k=kt)),
                                              global_rows=str(H / 'rows.global.i64.npy') if (H / 'rows.global.i64.npy').exists() else None, sub_names=[c.get('label') for c in top['clusters']], top_names=[c.get('label') for c in top.get('containers', [])]), indent=1))
print(name, len(order), 'rows', len(fsize), 'leaves', ks, 'subs', kt, 'tops')
