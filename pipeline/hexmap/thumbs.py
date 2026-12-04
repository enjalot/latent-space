"""Thumbnail stores: sharded blobs with u64 offsets, addressed by 32-bit refs (format: docs/hexmap-format.md, "Stores").

ref = store << 28 | shard << 14 | row        store = collection index in the config (0..15); shard, row < 16,384
files: <out>/stores/<map name>/<key>/{shard:04d}.blob and {shard:04d}.offsets.u64 (u64, rows + 1)

A collection whose thumbnails already are such a store (`kind = "store"`: any sharded store with shard/row arrays;
`kind = "hexstore"`: a folder this pipeline wrote, rows in shard order) is used as it is. Every other source is
written into a new store: bytes copied (`encode = "copy"`) or re-encoded to WebP (`encode = "webp"`, longest side px),
shards closed at `shard_rows` rows or `shard_mib` MiB, whichever comes first (both settable per collection).

Default: copy. A source of WebP or JPEG thumbnails is never resized or re-compressed unless the collection asks for it
(`encode = "webp"`, with `px`); only `kind = "files"` sources in another format (PNG, TIFF, ...) are re-encoded by
default. A copied store's `px` is the collection's `px` if given, else measured (longest side of a sample of rows).
`store_dir` (per collection) writes the store into a folder of its own, e.g. one shared by several maps;
`same_layout_as` (a store folder) closes shards at that store's row counts, so refs into the earlier store stay valid.
A `hexstore` may be shared by maps that number the collection's rows differently: `rows` (a .npy, collection row ->
store row) maps them.
"""
from __future__ import annotations

import io
import json
import os
import time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from .adapters import open_thumbs
from .hexlib import log

STORE_SHIFT = 28


def store_dir(cfg, key, spec=None) -> Path:
    if spec and spec.get('store_dir'):                   # a folder of its own (e.g. shared by several maps)
        return Path(spec['store_dir'])
    return Path(cfg.sec('thumbs').get('stores_dir') or (cfg.out / 'stores' / cfg.map['name'])) / key     # one folder per map


def _is_web_image(b: bytes) -> bool:
    return b[:3] == b'\xff\xd8\xff' or (b[:4] == b'RIFF' and b[8:12] == b'WEBP')


def measure_px(src, n_rows, k=64):
    """Longest side over a spread sample of rows (copied stores keep the source's size)."""
    import io as _io
    from PIL import Image
    m = 0
    for i in np.linspace(0, n_rows - 1, min(k, n_rows)).astype(np.int64).tolist():
        b = src.get(int(i))
        if b:
            m = max(m, *Image.open(_io.BytesIO(b)).size)
    return int(m)


_T: dict = {}


def _job(span):
    from PIL import Image
    a, b = span
    if 'src' not in _T:
        _T['src'] = open_thumbs(_T['spec'])
    out = []
    for i in range(a, b):
        x = _T['src'].get(i) or b''
        if x and (_T['encode'] == 'webp' or (_T['encode'] == 'auto' and not _is_web_image(x))):
            try:
                im = Image.open(io.BytesIO(x)).convert('RGB'); im.thumbnail((_T['px'], _T['px']), Image.Resampling.LANCZOS)
                bio = io.BytesIO(); im.save(bio, 'WEBP', quality=80, method=4); x = bio.getvalue()
            except Exception:
                x = b''
        out.append(x)
    return a, out


def write_store(cfg, coll, n_rows, threads=8):
    """Writes the store of one collection (skips when done). Returns the store record (payload refs in work)."""
    spec = coll.thumbs; t = cfg.sec('thumbs'); d = store_dir(cfg, coll.key, spec); work = cfg.work / 'stores' / coll.key
    done = work / 'store.json'
    if done.exists():
        return json.loads(done.read_text())
    work.mkdir(parents=True, exist_ok=True)
    if spec.get('kind') == 'store':
        src = open_thumbs(spec); assert len(src) == n_rows, f'{coll.key}: store has {len(src)} rows, vectors {n_rows}'
        pay = (src.shard << 14) | src.local; has = src.has if src.has is not None else np.ones(n_rows, bool)
        np.save(work / 'payload.u32.npy', pay.astype(np.uint32)); np.save(work / 'has.npy', has)
        rec = dict(key=coll.key, kind='existing', px=int(spec.get('px', t['px'])), url=spec['url'], offsets_url=spec['offsets_url'],
                   local_blob=spec['blob'], local_offsets=spec['offsets'], rows=int(n_rows), missing=int((~has).sum()))
        done.write_text(json.dumps(rec, indent=1)); return rec
    if spec.get('kind') == 'hexstore':                       # a store this pipeline wrote earlier, used in place
        d = Path(spec['dir']); offs = sorted(d.glob('*.offsets.u64')); pay = []; has = []
        for k, f in enumerate(offs):
            o = np.fromfile(f, '<u8'); pay.append((np.uint32(k) << np.uint32(14)) | np.arange(len(o) - 1, dtype=np.uint32)); has.append(np.diff(o) > 0)
        pay = np.concatenate(pay); has = np.concatenate(has)
        if spec.get('rows'):                                  # this map numbers the rows differently: collection row -> store row
            rows = np.load(spec['rows']).astype(np.int64); assert len(np.unique(rows)) == len(rows) and rows.max() < len(pay); pay = pay[rows]; has = has[rows]
        assert len(pay) == n_rows, f'{coll.key}: store has {len(pay)} rows, vectors {n_rows}'
        np.save(work / 'payload.u32.npy', pay); np.save(work / 'has.npy', has)
        rec = dict(key=coll.key, kind='written', encode='in place', px=int(spec.get('px', t['px'])), dir=str(d), shards=len(offs), rows=int(n_rows),
                   bytes=int(sum((d / f.name.replace('.offsets.u64', '.blob')).stat().st_size for f in offs)), missing=int((~has).sum()))
        done.write_text(json.dumps(rec, indent=1)); return rec
    encode = spec.get('encode', 'auto' if spec.get('kind') == 'files' else 'copy')       # never resize a web image unless asked
    src = open_thumbs(spec); assert len(src) >= n_rows, f'{coll.key}: thumbnail source has {len(src)} rows, vectors {n_rows}'
    px = int(spec['px']) if spec.get('px') else (int(t['px']) if encode == 'webp' else measure_px(src, n_rows))
    del src
    cap = int(float(spec.get('shard_mib', t['shard_mib'])) * 2 ** 20); max_rows = min(int(spec.get('shard_rows', t['shard_rows'])), 16384)
    assert cap <= 256 * 2 ** 20, 'shards must stay under 256 MiB'
    d.mkdir(parents=True, exist_ok=True); _T.update(spec=spec, encode=encode, px=px)
    spans = [(a, min(a + 2048, n_rows)) for a in range(0, n_rows, 2048)]
    pay = np.zeros(n_rows, np.uint32); has = np.zeros(n_rows, bool); shard = 0; cur: list[bytes] = []; cur_b = 0; tot = 0; t0 = time.monotonic()
    fixed = None
    if spec.get('same_layout_as'):                           # shard boundaries of an earlier store: refs into it stay valid
        fixed = [len(np.fromfile(f, '<u8')) - 1 for f in sorted(Path(spec['same_layout_as']).glob('*.offsets.u64'))]
        assert sum(fixed) == n_rows, f'{coll.key}: layout store has {sum(fixed)} rows, vectors {n_rows}'

    def close():
        nonlocal shard, cur, cur_b
        if not cur:
            return
        off = np.zeros(len(cur) + 1, np.uint64); off[1:] = np.cumsum([len(x) for x in cur])
        (d / f'{shard:04d}.blob').write_bytes(b''.join(cur)); off.astype('<u8').tofile(d / f'{shard:04d}.offsets.u64')
        shard += 1; cur = []; cur_b = 0
    pool = get_context('fork').Pool(threads) if threads > 1 else None
    try:
        it = pool.imap(_job, spans, chunksize=1) if pool else map(_job, spans)
        for a, out in it:
            for j, x in enumerate(out):
                if cur and (len(cur) >= fixed[shard] if fixed else (len(cur) >= max_rows or cur_b + len(x) > cap)):
                    close()
                assert shard < 16384, 'more than 16,384 shards'
                pay[a + j] = (shard << 14) | len(cur); has[a + j] = bool(x); cur.append(x); cur_b += len(x); tot += len(x)
            if a // 2048 % 100 == 0:
                log(f'store {coll.key}: {a + len(out):,}/{n_rows:,} rows, {shard + 1} shards, {time.monotonic() - t0:.0f}s')
        close()
    finally:
        if pool:
            pool.close(); pool.join()
    np.save(work / 'payload.u32.npy', pay); np.save(work / 'has.npy', has)
    rec = dict(key=coll.key, kind='written', encode=encode, px=px, dir=str(d), shards=int(shard), rows=int(n_rows), bytes=int(tot),
               missing=int((~has).sum()), largest_shard_bytes=int(max((d / f'{s:04d}.blob').stat().st_size for s in range(shard))) if shard else 0,
               seconds=round(time.monotonic() - t0, 1))
    done.write_text(json.dumps(rec, indent=1)); log(f'store {coll.key}: {json.dumps(rec)}')
    return rec


def refs(cfg, coll, store_id):
    w = cfg.work / 'stores' / coll.key
    return (np.uint32(store_id) << np.uint32(STORE_SHIFT)) | np.load(w / 'payload.u32.npy'), np.load(w / 'has.npy')


def manifest_store(cfg, rec, store_id, bundle_dir: Path):
    """The manifest's description of a store (URLs: relative to the bundle folder unless url_root is set)."""
    if rec['kind'] == 'existing':
        blob, offs, lb, lo = rec['url'], rec['offsets_url'], rec['local_blob'], rec['local_offsets']
    else:
        root = cfg.map['url_root']; d = Path(rec['dir'])
        base = (f"{root.rstrip('/')}/{os.path.relpath(d, cfg.out)}/" if root else os.path.relpath(d, bundle_dir) + '/')
        blob, offs = base + '{shard:04d}.blob', base + '{shard:04d}.offsets.u64'; lb, lo = str(d / '{shard:04d}.blob'), str(d / '{shard:04d}.offsets.u64')
    out = dict(id=int(store_id), key=rec['key'], kind='sharded', px=rec['px'], blob=blob, offsets=offs, local_blob=lb, local_offsets=lo)
    if rec.get('shards') is not None:
        out['shards'] = int(rec['shards'])
    return out


class Reader:
    """Thumbnail bytes for refs, from the local files of manifest stores (each with local_blob / local_offsets)."""

    def __init__(self, stores):
        self.stores = {s['id']: s for s in stores}; self.fd: dict = {}

    def _f(self, p):
        fd = self.fd.get(p)
        if fd is None:
            if not os.path.exists(p):
                return None
            if len(self.fd) > 400:
                for v in self.fd.values():
                    os.close(v)
                self.fd.clear()
            fd = self.fd[p] = os.open(p, os.O_RDONLY)
        return fd

    def read(self, ref):
        ref = int(ref); s = self.stores.get(ref >> STORE_SHIFT)
        if s is None:
            return b''
        shard, row = (ref >> 14) & 0x3FFF, ref & 0x3FFF
        if s.get('shards') is not None and shard >= int(s['shards']):
            return b''
        fo = self._f(s['local_offsets'].format(shard=shard))
        if fo is None:
            return b''
        raw_o = os.pread(fo, 16, row * 8)
        if len(raw_o) < 16:
            return b''
        o = np.frombuffer(raw_o, '<u8'); a, b = int(o[0]), int(o[1])
        if b <= a:
            return b''
        fb = self._f(s['local_blob'].format(shard=shard))
        return os.pread(fb, b - a, a) if fb is not None else b''
