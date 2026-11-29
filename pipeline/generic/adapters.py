"""Thumbnail and metadata adapters for build_map.py: "give me the image bytes of row i" and "give me row i's fields".

An adapter is any object with
    __len__()            number of rows (must equal the number of vector rows)
    get(i) -> bytes      encoded image bytes of row i (any format Pillow reads), or b'' / None when there is none
and optionally
    meta(i) -> dict      a few short fields for the picture panel (title, date, link, ...); keys are free-form

`--thumbs SPEC` on the command line picks one:
    files:<list.txt>                 one image path per line, line i = row i
    blob:<file.blob>,<file.offsets>  one blob with u64 offsets (n + 1), row i = blob[off[i]:off[i+1]]
    py:<path/to/file.py>:<Class>     your own class; constructed with no arguments
    bl-release:<release dir>         the British Library release on gsv (example of a sharded store with u32 pairs)

Metadata (`--meta table.parquet|.csv --meta-cols a,b,c`) is read as a table with one row per vector row.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import numpy as np


class FileList:
    def __init__(self, listfile):
        self.paths = [ln.rstrip('\n') for ln in open(listfile, encoding='utf-8')]

    def __len__(self):
        return len(self.paths)

    def get(self, i):
        p = self.paths[i]
        try:
            return Path(p).read_bytes()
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


class BLRelease:
    """gsv:/data/latent-craft/releases/bl-20260907a/thumbs/bl/<subset>/{offsets.bin (u32 offset, size pairs), NNNNN.blob
    of 2,048 rows}; rows of the SigLIP 2 substrate are the subsets in this order, then by row inside the subset (the
    reader in the Latent Hunt game's scripts/build-corpus.py)."""
    SUBSETS = ('covers', 'medium', 'embellishments', 'plates')

    def __init__(self, release):
        import json
        self.root = Path(release) / 'thumbs' / 'bl'
        man = json.loads((self.root / 'manifest.json').read_text()); self.shard = int(man['shard_rows'])
        counts = [int(man['subsets'][s]['count']) for s in self.SUBSETS]
        self.start = np.r_[0, np.cumsum(counts)]
        self.off = [np.fromfile(self.root / s / 'offsets.bin', '<u4').reshape(-1, 2) for s in self.SUBSETS]
        self.fds = {}

    def __len__(self):
        return int(self.start[-1])

    def get(self, i):
        s = int(np.searchsorted(self.start, i, side='right') - 1); j = int(i - self.start[s]); off, size = (int(v) for v in self.off[s][j])
        p = self.root / self.SUBSETS[s] / f'{j // self.shard:05d}.blob'
        fd = self.fds.get(p)
        if fd is None:
            fd = self.fds[p] = os.open(p, os.O_RDONLY)
        return os.pread(fd, size, off) if size else b''


def open_thumbs(spec: str):
    kind, _, arg = spec.partition(':')
    if kind == 'files':
        return FileList(arg)
    if kind == 'blob':
        b, o = arg.split(','); return Blob(b, o)
    if kind == 'bl-release':
        return BLRelease(arg)
    if kind == 'py':
        path, _, cls = arg.rpartition(':')
        sp = importlib.util.spec_from_file_location('user_thumbs', path); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
        return getattr(m, cls)()
    raise SystemExit(f'--thumbs: unknown kind {kind!r} (files:, blob:, py:, bl-release:)')


def open_meta(path, cols=None):
    """A pandas DataFrame, one row per vector row, only `cols` (all when None)."""
    import pandas as pd
    p = str(path)
    df = pd.read_parquet(p, columns=cols) if p.endswith('.parquet') else pd.read_csv(p, usecols=cols)
    return df
