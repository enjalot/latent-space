"""surgery-r5-joined-e3dbal-flat: the local-surgery R5 world with the arrivals that joined existing rooms put in those rooms.

  python surgery_joined_world.py [--src <surgery world>] [--dst <new world>] [--state <end state dir>] [--workers 16]

The other session's world (surgery-r5-seq-e3dbal-flat, read only here) holds the 899,343 arriving images that formed new
rooms and leaves out the 44,048 that the update placed in rooms the map already had: its 1,805 original clusters are
symlinks to world-monet-v1-e3dbal-flat. This builds a sibling world in which those images are members of the clusters
and leaves they were placed in (owner, 2026-11-26).

Where a joined image goes: the campaign records the fine (2^18) centroid each arrival was placed on (c0_arrivals); the
flyable world's clusters and leaves are unions of those centroids (work/e3w/dbal/node-l2.npy, node-leaf.npy), so the
image's cluster and leaf follow exactly. Its position inside the cluster is the cluster's own cube applied to its map
position (the cube is an affine map of map position, fitted here on the cluster's existing members).

What changes against the source world: clusters/<id>.{bin,json} and refs of clusters that gained images (the new images
are appended to their leaf; leaf pictures and the picture atlases are untouched), counts in top.json, and one new
thumbnail blob, thumbs-65528.blob, for the joined images. Everything else is a symlink into the source world.
Rows of joined images are arrival indices (0..943,390), as in the new rooms; they are told from MONET pool rows by their
refs (shard 65528).
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import io, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np

S = CFG.surgery; D = S / 'r5' / 'forward_end_state'; T = S / 't0_monet19m'
ROOT = CFG.cluster; AUX = ROOT / 'proto-aux'; SRC = 'surgery-r5-seq-e3dbal-flat'; DST = 'surgery-r5-joined-e3dbal-flat'
E3 = ROOT / 'work' / 'e3w' / 'dbal'; M = CFG.ruler_m; SHARD = 65528
sys.path.insert(0, str(Path(__file__).resolve().parent))


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def link(target, at):
    at.parent.mkdir(parents=True, exist_ok=True)
    if at.is_symlink() or at.exists():
        at.unlink()
    os.symlink(target, at)


def main(workers):
    import gzip
    import pyarrow.parquet as pq
    from PIL import Image
    from surgery_datasets import DS_CONFIG
    t = time.monotonic(); W = ROOT / DST; assert not (W / 'top.json').exists(), f'{DST} exists: nothing is overwritten'
    man = json.loads((D / 'arrival_manifest.json').read_text()); K0 = man['n_monet_rooms']; N0 = man['n_monet_rows']
    rr = np.load(D / 'row_room_arrivals.i32.npy'); c0 = np.load(D / 'c0_arrivals.i32.npy'); pos = np.load(D / 'pos_arrivals.f32.npy')
    J = np.flatnonzero(rr < K0); assert (c0[J] < 262144).all(); node_l2 = np.load(E3 / 'node-l2.npy'); node_leaf = np.load(E3 / 'node-leaf.npy')
    jc = node_l2[c0[J]]; jl = node_leaf[c0[J]]; assert (jc >= 0).all() and (jl >= 0).all(); log('joined images', len(J), 'into', len(np.unique(jc)), 'clusters')
    ds_of = np.zeros(len(rr), np.int16)
    for k, ds in enumerate(man['order']):
        a, b = man['arrived_slices'][ds]; ds_of[a - N0:b - N0] = k
    # thumbnails of the joined images: one blob, in J order
    paths = []
    for ds in man['order']:
        paths += pq.read_table(DS_CONFIG[ds]['meta'], columns=['path'])['path'].to_pylist()
    assert len(paths) == len(rr)

    def pack(i):
        try:
            im = Image.open(paths[i]).convert('RGB'); w, h = im.size; s = min(w, h); im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s)).resize((256, 256), Image.Resampling.LANCZOS)
        except Exception:
            im = Image.new('RGB', (256, 256), (28, 24, 22))
        for q in (76, 50, 30):
            buf = io.BytesIO(); im.save(buf, format='WEBP', quality=q)
            if buf.tell() <= 65535:
                break
        return buf.getvalue()[:65535]
    W.mkdir(parents=True, exist_ok=True); off = np.zeros(len(J), np.int64); ln = np.zeros(len(J), np.int64); cur = 0
    with open(W / f'thumbs-{SHARD}.blob', 'wb') as f, ThreadPoolExecutor(workers) as ex:
        for k, raw in enumerate(ex.map(pack, [int(i) for i in J], chunksize=64)):
            off[k] = cur; ln[k] = len(raw); f.write(raw); cur += len(raw)
    assert cur < 2 ** 32; log('thumbnails', len(J), cur, 'bytes', round(time.monotonic() - t), 's')
    # the source world: everything is linked, then the clusters that gained images are rewritten
    top = json.loads((ROOT / SRC / 'top.json').read_text())
    for f in (ROOT / SRC).glob('thumbs-*.blob'):
        link(f, W / f.name)
    for name in ('top-atlas.webp',):
        if (ROOT / SRC / name).exists():
            link(ROOT / SRC / name, W / name)
    for c in top['clusters']:
        for rel in (c['interior']['bin'], c['interior']['meta'], c['mosaic']):
            link((ROOT / SRC / rel).resolve(), W / rel)
        for p in range(c['interior']['atlasPages']):
            link((ROOT / SRC / 'atlas' / f"{c['id']}-{p}.webp").resolve(), W / 'atlas' / f"{c['id']}-{p}.webp")
        link((AUX / SRC / 'refs' / f"{c['id']}.bin").resolve(), AUX / DST / 'refs' / f"{c['id']}.bin")
    for side in ('shapes', 'names', 'faces', 'map', 'tiles'):
        if (AUX / side / SRC).exists():
            link(AUX / side / SRC, AUX / side / DST)
    rows_all = np.load(M / 'rows.npy'); pos_of = np.full(int(rows_all.max()) + 1, -1, np.int32); pos_of[rows_all] = np.arange(len(rows_all), dtype=np.int32); del rows_all
    p0 = np.load(T / 'pos_t0.f32.npy', mmap_mode='r'); order = np.argsort(jc, kind='stable'); bounds = np.r_[0, np.flatnonzero(np.diff(jc[order])) + 1, len(order)]
    by = {c['id']: c for c in top['clusters']}; gained = {}; unplaced = 0
    for bi in range(len(bounds) - 1):
        sel = order[bounds[bi]:bounds[bi + 1]]; cid = int(jc[sel[0]]); c = by[cid]
        meta = json.loads((ROOT / SRC / c['interior']['meta']).read_text()); n = meta['count']; raw = (ROOT / SRC / c['interior']['bin']).read_bytes()
        rows = np.frombuffer(raw, '<u4', n); xyz = np.frombuffer(raw, '<i2', n * 3, n * 4).reshape(n, 3)
        rf = (AUX / SRC / 'refs' / f'{cid}.bin').read_bytes(); roff = np.frombuffer(rf, '<u4', n); rlen = np.frombuffer(rf, '<u2', n, n * 4); rsh = np.frombuffer(rf, '<u2', n, n * 6)
        # the cluster's cube as an affine map of map position, from its own members
        mp = np.asarray(p0[np.sort(pos_of[rows])], np.float64)[np.argsort(np.argsort(pos_of[rows]))]; A = np.c_[mp, np.ones(n)]; coef, *_ = np.linalg.lstsq(A, xyz.astype(np.float64), rcond=None)
        nx = np.clip(np.round(np.c_[pos[J[sel]].astype(np.float64), np.ones(len(sel))] @ coef), -32767, 32767).astype('<i2')
        leaf_at = {l['leaf']: k for k, l in enumerate(meta['leaves'])}; want = [leaf_at.get(int(x), -1) for x in jl[sel]]
        if any(w < 0 for w in want):            # its leaf is not in this cluster (should not happen): the leaf of the nearest member
            from scipy.spatial import cKDTree
            leaf_of = np.zeros(n, np.int64)
            for k, l in enumerate(meta['leaves']):
                leaf_of[l['start']:l['start'] + l['count']] = k
            _, nn = cKDTree(xyz.astype(np.float64)).query(nx.astype(np.float64)); want = [w if w >= 0 else int(leaf_of[nn[q]]) for q, w in enumerate(want)]; unplaced += 1
        want = np.array(want); R, X, O, Ln, Sh = [], [], [], [], []; remap = np.zeros(n, np.int64); cur2 = 0
        for k, l in enumerate(meta['leaves']):
            a, b = l['start'], l['start'] + l['count']; add = np.flatnonzero(want == k); remap[a:b] = cur2 + np.arange(b - a)
            R += [rows[a:b], J[sel[add]].astype('<u4')]; X += [xyz[a:b], nx[add]]; O += [roff[a:b], off[sel[add]].astype('<u4')]; Ln += [rlen[a:b], ln[sel[add]].astype('<u2')]; Sh += [rsh[a:b], np.full(len(add), SHARD, '<u2')]
            l['start'] = int(cur2); l['count'] = int(b - a + len(add)); l['sample'] = [int(remap[i]) for i in l['sample']]; l['joined'] = int(len(add)); cur2 += b - a + len(add)
        meta['count'] = int(cur2); meta['joined'] = int(len(sel)); assert cur2 == n + len(sel)
        for rel in (c['interior']['bin'], c['interior']['meta']):
            (W / rel).unlink()
        with open(W / c['interior']['bin'], 'wb') as f:
            f.write(np.concatenate(R).astype('<u4').tobytes()); f.write(np.concatenate(X).astype('<i2').tobytes())
        (W / c['interior']['meta']).write_text(json.dumps(meta, separators=(',', ':')))
        rp = AUX / DST / 'refs' / f'{cid}.bin'; rp.unlink()
        with open(rp, 'wb') as f:
            f.write(np.concatenate(O).astype('<u4').tobytes()); f.write(np.concatenate(Ln).astype('<u2').tobytes()); f.write(np.concatenate(Sh).astype('<u2').tobytes())
        sets = np.bincount(ds_of[J[sel]], minlength=len(man['order'])); gained[cid] = dict(joined=int(len(sel)), by={man['order'][k]: int(v) for k, v in enumerate(sets) if v})
        c['count'] = int(cur2); c['joined'] = int(len(sel))
    top['n'] = int(sum(c['count'] for c in top['clusters'])); top['method'] = top.get('method', '') + f' · with the {len(J):,} arrivals that joined existing rooms placed in them'
    top['joinedFrom'] = SRC; s = json.dumps(top, separators=(',', ':')); (W / 'top.json').write_text(s); (W / 'top.json.gz').write_bytes(gzip.compress(s.encode(), 6))
    (ROOT / 'work' / 'surgery-joined').mkdir(parents=True, exist_ok=True); (ROOT / 'work' / 'surgery-joined' / 'gained.json').write_text(json.dumps(gained))
    (W / 'README.md').write_text(f"# {DST}\n\nMade by `latent-hunt-lab/pipeline/cluster/surgery_joined_world.py` from `../{SRC}` (another session's world, untouched) and the campaign state in\n`{CFG.host}:{D}`. Adds the {len(J):,} arriving images that the update placed in existing rooms to {len(gained):,} of the 1,805 original clusters\n(appended to the leaf their fine centroid belongs to). New thumbnails: `thumbs-{SHARD}.blob`. Everything else is a symlink into `../{SRC}`.\n")
    log('done', dict(images=top['n'], clustersGained=len(gained), nearestLeafFallbackClusters=unplaced, seconds=round(time.monotonic() - t)))


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--src', default=SRC, help='the surgery world to start from (new rooms only)'); ap.add_argument('--dst', default=DST, help='the world to write')
    ap.add_argument('--state', default=str(D), help="the campaign run's end state (arrival_manifest.json, row_room_arrivals, c0_arrivals, pos_arrivals)")
    ap.add_argument('--workers', type=int, default=16); a = ap.parse_args()
    SRC, DST, D = a.src, a.dst, Path(a.state)
    main(a.workers)
