"""Adapters: how a collection's vectors, thumbnails and per-picture records are read. Chosen in the config by `kind`.

Vectors (`[collections.vectors]`), every reader gives float32 rows by slice or index array:
  kind = "npy"      files = [...]                       one or more .npy (float16/32), concatenated in order
                    rows = "subset.npy"                 optional: only these rows, in this order
  kind = "gather"   segments = [{files = [...], index = "pos.npy"}, ...]
                    each segment: rows `files`[index] (files concatenated); segments concatenated in order.
                    A segment may be built once from a larger source by a frozen PCA (see `materialize`):
                    build = {source = "x1536.npy", rows = "rows.npy", rows_offset = 0, model = "pca.npz",
                             block = 20000, digests = "optional.npy"}   and files = ["<cache>.f16.npy"]
  kind = "py"       adapter = "file.py:Class"           any object with __len__, dim, read(a, b), take(idx)

Thumbnails (`[collections.thumbs]`):
  kind = "store"    an existing sharded store that is served as it is (no copy):
                    url = "/served/path/{shard:04d}.blob", offsets_url = ".../{shard:04d}.offsets.u64",
                    blob = local template, offsets = local template, shard = "shard.npy", local = "local.npy"
                    (lists are concatenated; indexed by rows = "rows.npy" when given), lengths = optional
                    "len.npy" per row of the collection (0 = no thumbnail). px = 128.
  kind = "blob"     blob = "x.blob", offsets = "x.offsets.u64" (u64, n + 1)       copied into a new store
  kind = "files"    files = "list.txt" (one image path per line)                 re-encoded into a new store
  kind = "subset-shards"  root = dir with manifest.json {shard_rows, subsets: {name: {count}}} and
                    <subset>/offsets.bin (u32 offset, size pairs) + <subset>/NNNNN.blob; subsets = [order]
  kind = "hexstore" dir = a store folder this pipeline wrote ({shard:04d}.blob/.offsets.u64): used in place
  kind = "py"       adapter = "file.py:Class" with __len__ and get(i) -> bytes
  encode = "copy" (keep bytes; default for blob/store) | "webp" (re-encode, longest side px; default for files)

Records (`[collections.meta]`), one JSON object per row for the picture panel:
  kind = "records"  rec = "x.rec", off = "x.off" (u64, n + 1): row i = rec[off[i]:off[i+1]]
                    keys = "x.keys" (sorted u64) + key = "thumb": row i is found by its thumbnail key
                    (shard << 14 | local) instead of by position
  kind = "table"    path = "x.parquet" | ".csv", columns = {json_key = "column", ...}
  label = "<json key>"   the field used for local names of new clusters (optional)
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path

import numpy as np


def _load_py(spec):
    path, _, cls = spec.rpartition(':')
    sp = importlib.util.spec_from_file_location(f'hexmap_user_{abs(hash(path))}', path); m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m); return getattr(m, cls)


def _arr(spec, mmap=True):
    """A numpy array from `file.npy`, or `npz:file.npz:name`."""
    if spec.startswith('npz:'):
        f, _, k = spec[4:].rpartition(':'); return np.load(f)[k]
    return np.load(spec, mmap_mode='r' if mmap else None)


# ------------------------------------------------------------------ vectors
class Concat:
    """Several 2D arrays read as one (slices, sorted or unsorted index arrays)."""

    def __init__(self, arrays):
        self.parts = list(arrays); self.starts = np.cumsum([0] + [len(p) for p in self.parts]); self.n = int(self.starts[-1])
        self.dim = int(self.parts[0].shape[1])

    def __len__(self):
        return self.n

    def read(self, a, b):
        out = [np.asarray(p[max(a, s) - s:min(b, e) - s], np.float32) for p, s, e in zip(self.parts, self.starts[:-1], self.starts[1:]) if max(a, s) < min(b, e)]
        return out[0] if len(out) == 1 else (np.concatenate(out) if out else np.zeros((0, self.dim), np.float32))

    def take(self, idx):
        idx = np.asarray(idx, np.int64); out = np.empty((len(idx), self.dim), np.float32)
        for p, s, e in zip(self.parts, self.starts[:-1], self.starts[1:]):
            m = (idx >= s) & (idx < e)
            if m.any():
                loc = idx[m] - s; o = np.argsort(loc, kind='stable'); tmp = np.empty((len(loc), self.dim), np.float32)
                tmp[o] = np.asarray(p[loc[o]], np.float32); out[m] = tmp
        return out


class Reader:
    """Base for vector readers: __getitem__ with a slice or an index array (what basemap.recipe's placement uses)."""
    n = 0; dim = 0

    def __len__(self):
        return self.n

    @property
    def shape(self):
        return (self.n, self.dim)

    def __getitem__(self, key):
        if isinstance(key, slice):
            a, b, st = key.indices(self.n); assert st == 1; return self.read(a, b)
        return self.take(np.asarray(key))

    def blocks(self, size=262144):
        for a in range(0, self.n, size):
            yield a, self.read(a, min(self.n, a + size))


class NpyVectors(Reader):
    def __init__(self, files, rows=None):
        self.src = Concat([np.load(f, mmap_mode='r') for f in files]); self.rows = None if not rows else np.asarray(_arr(rows))
        self.n = len(self.rows) if self.rows is not None else len(self.src); self.dim = self.src.dim

    def read(self, a, b):
        if self.rows is None:
            return self.src.read(a, b)
        return self.take(np.arange(a, b))

    def take(self, idx):
        return self.src.take(np.asarray(idx) if self.rows is None else self.rows[np.asarray(idx)])


class GatherVectors(Reader):
    """Segments, each `files`[index] with files concatenated; consecutive reads gather in sorted runs."""

    def __init__(self, segments):
        self.segs = []
        for s in segments:
            src = Concat([np.load(f, mmap_mode='r') for f in s['files']]); idx = np.load(s['index'], mmap_mode='r') if s.get('index') else None
            self.segs.append((src, idx, len(idx) if idx is not None else len(src)))
        self.starts = np.cumsum([0] + [s[2] for s in self.segs]); self.n = int(self.starts[-1]); self.dim = self.segs[0][0].dim

    def _seg_take(self, k, loc):
        src, idx, _ = self.segs[k]
        pos = np.asarray(idx[loc] if idx is not None else loc, np.int64)
        if len(pos) and (np.diff(pos) > 0).all() and pos[-1] - pos[0] < 4 * len(pos) + 65536:
            return src.read(int(pos[0]), int(pos[-1]) + 1)[pos - pos[0]]      # a dense run: one read
        return src.take(pos)

    def read(self, a, b):
        return self.take(np.arange(a, b))

    def take(self, idx):
        idx = np.asarray(idx, np.int64); out = np.empty((len(idx), self.dim), np.float32)
        for k, (s, e) in enumerate(zip(self.starts[:-1], self.starts[1:])):
            m = (idx >= s) & (idx < e)
            if m.any():
                loc = idx[m] - s; o = np.argsort(loc, kind='stable'); tmp = np.empty((len(loc), self.dim), np.float32)
                tmp[o] = self._seg_take(k, loc[o]); out[m] = tmp
        return out


def open_vectors(spec: dict) -> Reader:
    k = spec.get('kind', 'npy')
    if k == 'npy':
        return NpyVectors(spec['files'], spec.get('rows'))
    if k == 'gather':
        return GatherVectors(spec['segments'])
    if k == 'py':
        return _load_py(spec['adapter'])()
    raise ValueError(f'vectors: unknown kind {k!r}')


def vector_segments_to_build(spec: dict):
    """Segments of a `gather` spec that carry a `build` block and whose cache file does not exist yet."""
    if spec.get('kind') != 'gather':
        return []
    return [s for s in spec['segments'] if s.get('build') and not Path(s['files'][0]).exists()]


_PC: dict = {}


def _pca_init(model, source):
    m = np.load(model); _PC.update(mean=np.ascontiguousarray(m['mean'], np.float32), comps=np.ascontiguousarray(m['components'], np.float32),
                                   src=np.load(source, mmap_mode='r'))


def _pca_block(args):
    from threadpoolctl import threadpool_limits
    a, b, want, block = args
    with threadpool_limits(limits=4):
        raw = np.asarray(_PC['src'][a:b], np.float32)[want - a]; m = len(raw)
        pad = np.zeros((block, raw.shape[1]), np.float32); pad[:m] = raw
        y = (pad - _PC['mean']) @ _PC['comps']; y /= np.linalg.norm(y, axis=1, keepdims=True) + np.float32(1e-12)
    return a, np.ascontiguousarray(y[:m].astype('<f2'))


def materialize(seg: dict, procs=8, log=print):
    """Build a segment's cache: rows `rows` (+ rows_offset) of `source`, frozen PCA (x - mean) @ components, renormalised,
    float16, computed in blocks of `block` source rows aligned to multiples of `block` and zero-padded to a full block (so
    the result does not depend on how the rows are split). Optional `digests` (BLAKE2b-128 per row, indexed by the
    values in `rows`) are checked."""
    from multiprocessing import get_context
    b = seg['build']; target = Path(seg['files'][0]); raw_rows = np.asarray(np.load(b['rows'])).astype(np.int64); rows = raw_rows + int(b.get('rows_offset', 0))
    assert (np.diff(rows) > 0).all(), 'rows must be strictly increasing'
    block = int(b.get('block', 20000)); comps = np.load(b['model'])['components']; d = comps.shape[1]; n = len(rows)
    src_n = len(np.load(b['source'], mmap_mode='r')); tasks = []
    for a in range((int(rows[0]) // block) * block, src_n, block):
        lo, hi = np.searchsorted(rows, [a, min(src_n, a + block)])
        if hi > lo:
            tasks.append((a, min(src_n, a + block), rows[lo:hi], block))
    pos = {t[0]: int(np.searchsorted(rows, t[2][0])) for t in tasks}
    target.parent.mkdir(parents=True, exist_ok=True); part = target.with_suffix('.part')
    with open(part, 'wb') as f:
        np.lib.format.write_array_header_1_0(f, {'descr': '<f2', 'fortran_order': False, 'shape': (n, d)}); base = f.tell(); f.truncate(base + n * d * 2)
    fd = os.open(part, os.O_WRONLY); dig = np.load(b['digests'], mmap_mode='r') if b.get('digests') else None; bad = 0; done = 0
    try:
        with get_context('spawn').Pool(int(procs), initializer=_pca_init, initargs=(b['model'], b['source'])) as pool:
            for k, (a, v) in enumerate(pool.imap_unordered(_pca_block, tasks, chunksize=4)):
                p0 = pos[a]; os.pwrite(fd, v.tobytes(), base + p0 * d * 2); done += len(v)
                if dig is not None:
                    h = np.array([np.void(hashlib.blake2b(memoryview(x).cast('B'), digest_size=16).digest()) for x in v], dtype='V16')
                    bad += int((h != np.asarray(dig[raw_rows[p0:p0 + len(v)]])).sum())     # digests are indexed by the values of `rows`
                if k % 200 == 199:
                    os.fdatasync(fd); log(f'materialize {target.name}: {done:,}/{n:,} rows, {bad} digest mismatches')
        os.fdatasync(fd)
    finally:
        os.close(fd)
    assert done == n and bad == 0, (done, n, bad)
    os.replace(part, target); return dict(rows=n, dim=d, digest_checked=dig is not None, digest_mismatches=bad)


# ------------------------------------------------------------------ thumbnails
class FileList:
    def __init__(self, files):
        self.paths = [ln.rstrip('\n') for ln in open(files, encoding='utf-8')]

    def __len__(self):
        return len(self.paths)

    def get(self, i):
        try:
            return Path(self.paths[i]).read_bytes()
        except OSError:
            return b''


class Blob:
    def __init__(self, blob, offsets):
        self.blob = blob; self.off = np.fromfile(offsets, '<u8'); self.fd = None

    def __len__(self):
        return len(self.off) - 1

    def get(self, i):
        if self.fd is None:
            self.fd = os.open(self.blob, os.O_RDONLY)
        a, b = int(self.off[i]), int(self.off[i + 1])
        return os.pread(self.fd, b - a, a) if b > a else b''


class SubsetShards:
    def __init__(self, root, subsets):
        self.root = Path(root); man = json.loads((self.root / 'manifest.json').read_text()); self.shard = int(man['shard_rows'])
        self.subsets = list(subsets); counts = [int(man['subsets'][s]['count']) for s in self.subsets]
        self.start = np.r_[0, np.cumsum(counts)]; self.off = [np.fromfile(self.root / s / 'offsets.bin', '<u4').reshape(-1, 2) for s in self.subsets]
        self.fds = {}

    def __len__(self):
        return int(self.start[-1])

    def get(self, i):
        s = int(np.searchsorted(self.start, i, side='right') - 1); j = int(i - self.start[s]); off, size = (int(v) for v in self.off[s][j])
        p = self.root / self.subsets[s] / f'{j // self.shard:05d}.blob'; fd = self.fds.get(p)
        if fd is None:
            fd = self.fds[p] = os.open(p, os.O_RDONLY)
        return os.pread(fd, size, off) if size else b''


class StoreRows:
    """An existing sharded store: (shard, local) per row of the collection; bytes read from the local files."""

    def __init__(self, spec):
        self.spec = spec; rows = np.load(spec['rows']) if spec.get('rows') else None

        def cat(v):                                  # one .npy or a list of them, concatenated
            return np.concatenate([np.asarray(np.load(f, mmap_mode='r')) for f in v]) if isinstance(v, list) else np.load(v, mmap_mode='r')
        sh, lo = cat(spec['shard']), cat(spec['local'])
        self.shard = np.asarray(sh[rows] if rows is not None else sh).astype(np.int64); self.local = np.asarray(lo[rows] if rows is not None else lo).astype(np.int64)
        del sh, lo
        assert self.shard.max() < (1 << 14) and self.local.max() < (1 << 14), 'store refs need shard and local row under 16,384'
        self.has = None
        if spec.get('lengths'):                      # per row of the collection (not per source row): 0 = no thumbnail
            self.has = np.asarray(np.load(spec['lengths'], mmap_mode='r')) > 0
            assert len(self.has) == len(self.shard)
        self._off = {}; self._fd = {}

    def __len__(self):
        return len(self.shard)

    def get(self, i):
        s, l = int(self.shard[i]), int(self.local[i]); p = self.spec['offsets'].format(shard=s)
        fd = self._fd.get(p) or self._fd.setdefault(p, os.open(p, os.O_RDONLY))
        o = np.frombuffer(os.pread(fd, 16, l * 8), '<u8'); a, b = int(o[0]), int(o[1])
        if b <= a:
            return b''
        q = self.spec['blob'].format(shard=s); fb = self._fd.get(q) or self._fd.setdefault(q, os.open(q, os.O_RDONLY))
        if len(self._fd) > 600:
            for v in self._fd.values():
                os.close(v)
            self._fd.clear()
        return os.pread(fb, b - a, a)


class HexStore:
    """A store folder written by hexmap.thumbs ({shard:04d}.blob + .offsets.u64), rows in shard order."""

    def __init__(self, d):
        self.d = Path(d); self.offs = [np.fromfile(f, '<u8') for f in sorted(self.d.glob('*.offsets.u64'))]
        self.starts = np.cumsum([0] + [len(o) - 1 for o in self.offs]); self.fd = {}

    def __len__(self):
        return int(self.starts[-1])

    def get(self, i):
        k = int(np.searchsorted(self.starts, i, side='right') - 1); j = i - int(self.starts[k]); o = self.offs[k]; a, b = int(o[j]), int(o[j + 1])
        if b <= a:
            return b''
        fd = self.fd.get(k) or self.fd.setdefault(k, os.open(self.d / f'{k:04d}.blob', os.O_RDONLY)); return os.pread(fd, b - a, a)


def open_thumbs(spec: dict):
    k = spec.get('kind')
    if k == 'hexstore':
        return HexStore(spec['dir'])
    if k == 'files':
        return FileList(spec['files'])
    if k == 'blob':
        return Blob(spec['blob'], spec['offsets'])
    if k == 'subset-shards':
        return SubsetShards(spec['root'] if 'root' in spec else spec['path'], spec['subsets'])
    if k == 'store':
        return StoreRows(spec)
    if k == 'py':
        return _load_py(spec['adapter'])()
    raise ValueError(f'thumbs: unknown kind {k!r}')


# ------------------------------------------------------------------ records
class Records:
    """Per-row JSON record bytes (kind records or table)."""

    def __init__(self, spec, thumb_keys=None):
        self.spec = spec; k = spec.get('kind', 'records'); self.kind = k
        if k == 'records':
            self.buf = np.memmap(spec['rec'], np.uint8, 'r'); self.off = np.fromfile(spec['off'], '<u8').astype(np.int64); self.pos = None
            if spec.get('keys'):
                assert thumb_keys is not None, 'records keyed by thumbnail need the collection thumbnail keys'
                ks = np.fromfile(spec['keys'], '<u8'); p = np.searchsorted(ks, thumb_keys.astype(np.uint64))
                assert (ks[np.minimum(p, len(ks) - 1)] == thumb_keys.astype(np.uint64)).all(), 'a thumbnail key has no record'
                self.pos = p.astype(np.int64)
        elif k == 'table':
            import pandas as pd
            cols = spec['columns']; p = spec['path']
            df = pd.read_parquet(p, columns=list(cols.values())) if p.endswith('.parquet') else pd.read_csv(p, usecols=list(cols.values()))
            self.cols = {j: df[c].values for j, c in cols.items()}
        else:
            raise ValueError(f'meta: unknown kind {k!r}')

    def get(self, rows) -> list[bytes]:
        rows = np.asarray(rows, np.int64)
        if self.kind == 'records':
            p = rows if self.pos is None else self.pos[rows]; a = self.off[p]; b = self.off[p + 1]
            return [bytes(self.buf[x:y]) for x, y in zip(a.tolist(), b.tolist())]
        out = []
        for r in rows.tolist():
            d = {}
            for j, v in self.cols.items():
                x = v[r]
                if x is None or (isinstance(x, float) and x != x) or x == '':
                    continue
                d[j] = x.item() if hasattr(x, 'item') else x
            out.append(json.dumps(d, ensure_ascii=False, separators=(',', ':')).encode())
        return out

    def labels(self, rows, field):
        """Values of one field for rows (strings; '' where absent)."""
        out = []
        for b in self.get(rows):
            try:
                v = json.loads(b).get(field, '')
            except ValueError:
                v = ''
            out.append(str(v) if v is not None else '')
        return out
