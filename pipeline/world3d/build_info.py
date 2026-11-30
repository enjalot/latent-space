"""Per-image information, shown only when a single picture is open (owner, 2026-11-23).

  python build_info.py bl world-v3-voronoi                    British Library: book, year, volume, page, Flickr link
  python build_info.py monet104 world-monet-104m-voronoi-flat MONET 103.6M: source collection, original URL and size

Layout, the same for every world: proto-aux/info/<world>/<cluster id>.txt is one JSON object per image, back to back, in the
order of the cluster's interior file (clusters/<id>.bin); <cluster id>.idx is n + 1 little-endian u32 byte offsets into it.
The page fetches 8 bytes of the index and then one record, both by HTTP range, so opening a picture costs under 1 KB.
proto-aux/info/<world>/manifest.json marks the world as having information.

British Library fields (<bl_metadata>; a world row is its row_id):
  book (the library's record number), y year, t title, au author, pub publisher, pl place, vol volume, p page, f Flickr URL
MONET fields (pool-20m and pool-complement-88m light columns; pool-20m-urls and pool-complement-urls, by shard and local row):
  s source collection, u original URL, w / h original size, a aesthetic score
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import json, os, sys, time
from multiprocessing import get_context
from pathlib import Path
import numpy as np

ROOT = CFG.cluster; AUX = ROOT / 'proto-aux'


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def clusters_of(world):
    top = json.loads((ROOT / world / 'top.json').read_text()); out = []
    for c in top['clusters']:
        n = json.loads((ROOT / world / c['interior']['meta']).read_text())['count']; out.append((c['id'], np.fromfile(ROOT / world / c['interior']['bin'], dtype='<u4', count=n).astype(np.int64)))
    return out


def write(world, cid, recs):
    """recs: list of bytes, one per image"""
    out = AUX / 'info' / world; out.mkdir(parents=True, exist_ok=True); off = np.zeros(len(recs) + 1, np.int64); np.cumsum([len(r) for r in recs], out=off[1:]); assert off[-1] < 2 ** 32
    (out / f'{cid}.txt').write_bytes(b''.join(recs)); off.astype('<u4').tofile(out / f'{cid}.idx'); return int(off[-1])


def enc(d):
    return json.dumps({k: v for k, v in d.items() if v not in (None, '')}, ensure_ascii=False, separators=(',', ':')).encode()


def bl(world):
    import sqlite3
    t = time.monotonic(); db = sqlite3.connect(f'file:{CFG.bl_metadata}?mode=ro', uri=True)
    books = {b[0]: b[1:] for b in db.execute('select id, title, author, publisher, place from books')}
    img = {r[0]: r[1:] for r in db.execute('select row_id, book, year, volume, page, flickr from images')}; total = 0; n = 0
    for cid, rows in clusters_of(world):
        recs = []
        for r in rows.tolist():
            book, year, vol, page, flickr = img[r]; t_, au, pub, pl = books.get(book, (None,) * 4)
            recs.append(enc(dict(book=book, y=year, t=t_, au=au, pub=pub, pl=pl, vol=vol, p=page, f=flickr)))
        total += write(world, cid, recs); n += len(rows)
    (AUX / 'info' / world / 'manifest.json').write_text(json.dumps(dict(kind='bl', images=n, bytes=total, fields=['book', 'y', 't', 'au', 'pub', 'pl', 'vol', 'p', 'f'])))
    log(world, n, 'images', total, 'bytes', round(time.monotonic() - t), 's')


# ---------------------------------------------------------------- MONET 103.6M
NPOOL = 19344847; POOL = CFG.monet_pool; COMP = CFG.monet_complement
URLS = (CFG.monet_urls, CFG.monet_complement_urls); NPOOL_SHARDS = 2015
_M = {}


def _cols():
    if not _M:
        _M['aesthetic'] = (np.load(POOL / 'aesthetic.npy', mmap_mode='r'), np.load(COMP / 'aesthetic.npy', mmap_mode='r'))
        # the source collection is the shard's folder (v1.2.0/<source>/<part>/<file>.parquet; synthetic/<model> -> synthetic-<model>),
        # as pool-20m/source.npy has it; the complement's source and id columns are object arrays, too slow to load here
        _M['shards'] = ['-'.join(p.split('/')[1:-2]) for p in json.loads((COMP / 'full_shards.json').read_text())['shards']]
    return _M


def _shard(job):
    """One thumbnail shard: the records of the world rows in it, in the order given. Returns (shard, lengths) and writes the bytes."""
    import pyarrow.parquet as pq
    shard, grow, lrow, tmp = job; M = _cols(); f = URLS[shard >= NPOOL_SHARDS] / f'{shard:04d}.parquet'; url = w = h = None
    if f.exists():
        t = pq.read_table(f); names = t.column_names
        if 'url' in names:
            lr = t.column('local_row').to_numpy(); o = np.argsort(lr, kind='stable'); at = o[np.searchsorted(lr[o], lrow).clip(0, len(lr) - 1)]; ok = lr[at] == lrow
            U = t.column('url').to_pylist(); W = t.column('width').to_pylist(); H = t.column('height').to_pylist()
            url = [U[a] if k else None for a, k in zip(at.tolist(), ok.tolist())]; w = [W[a] if k else None for a, k in zip(at.tolist(), ok.tolist())]; h = [H[a] if k else None for a, k in zip(at.tolist(), ok.tolist())]
    recs = []; src = M['shards'][shard]
    for j, g in enumerate(grow.tolist()):
        p = g >= NPOOL; r = g - NPOOL if p else g; a = float(M['aesthetic'][p][r])
        recs.append(enc(dict(s=src, u=url[j] if url else None, w=w[j] if w else None, h=h[j] if h else None, a=round(a, 2) if a == a else None)))
    (tmp / f'{shard}.rec').write_bytes(b''.join(recs)); return shard, np.array([len(r) for r in recs], np.uint32), sum(1 for r in recs if b'"u":' in r)


def monet104(world, workers=24):
    sys.path.insert(0, str(CFG.basemap))
    try:
        from experiments.ruler_20261109 import n1
    except ImportError:
        sys.path.insert(0, str(CFG.basemap / 'research/campaigns/2026-11_recipe'))
        from ruler_20261109 import n1
    t = time.monotonic(); N = CFG.ruler_n; tmp = ROOT / 'work' / 'info104'; tmp.mkdir(parents=True, exist_ok=True)
    rows = np.load(N / 'rows.npy'); sh, lr = n1.global_prov(); s = np.asarray(sh[rows]).astype(np.int64); l = np.asarray(lr[rows]).astype(np.int64); del sh, lr
    o = np.argsort(s, kind='stable'); ss = s[o]; b = np.r_[0, np.flatnonzero(np.diff(ss)) + 1, len(ss)]; n = len(rows)
    jobs = [(int(ss[b[i]]), rows[o[b[i]:b[i + 1]]], l[o[b[i]:b[i + 1]]], tmp) for i in range(len(b) - 1)]; seg = {int(ss[b[i]]): (b[i], b[i + 1]) for i in range(len(b) - 1)}
    ln = np.zeros(n, np.uint32); withurl = 0; log('shards', len(jobs))
    with get_context('fork').Pool(workers) as pool:
        for k, (shard, lens, wu) in enumerate(pool.imap_unordered(_shard, jobs, chunksize=4)):
            a, e = seg[shard]; ln[o[a:e]] = lens; withurl += wu
            if k % 1000 == 0:
                log('shards', k, '/', len(jobs), round(time.monotonic() - t), 's')
    # one buffer of every record, shard by shard; off[position] = where a row's record starts in it
    total = int(ln.sum(dtype=np.int64)); big = np.empty(total, np.uint8); off = np.zeros(n, np.int64); at = 0
    for i in range(len(b) - 1):
        shard = int(ss[b[i]]); m = o[b[i]:b[i + 1]]; d = np.fromfile(tmp / f'{shard}.rec', np.uint8); big[at:at + len(d)] = d; off[m] = at + np.r_[0, np.cumsum(ln[m][:-1], dtype=np.int64)]; at += len(d)
    assert at == total; log('records', n, total, 'bytes;', withurl, 'with a URL', round(time.monotonic() - t), 's')
    pos_of = np.full(int(rows.max()) + 1, -1, np.int64); pos_of[rows] = np.arange(n); out = AUX / 'info' / world; out.mkdir(parents=True, exist_ok=True); images = 0
    for cid, r in clusters_of(world):
        p = pos_of[r]; assert (p >= 0).all(); le = ln[p].astype(np.int64); o2 = np.r_[0, np.cumsum(le)]; idx = np.repeat(off[p] - o2[:-1], le) + np.arange(o2[-1])
        big[idx].tofile(out / f'{cid}.txt'); o2.astype('<u4').tofile(out / f'{cid}.idx'); images += len(r)
    (out / 'manifest.json').write_text(json.dumps(dict(kind='monet', images=images, bytes=total, withUrl=withurl, fields=['s', 'u', 'w', 'h', 'a'])))
    for f in tmp.iterdir():
        f.unlink()
    log(world, images, 'images', total, 'bytes', round(time.monotonic() - t), 's')


if __name__ == '__main__':
    {'bl': bl, 'monet104': monet104}[sys.argv[1]](sys.argv[2])
