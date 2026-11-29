"""Per-picture records for the picture panel (`baked/info/`, format in docs/hexmap-format.md, "Per-picture information").

cells.bin: 16 bytes per cell (u16 file, u16 reserved, u32 length, u64 offset); each cell is one gzip member of JSON
lines (member i of the cell = line i) inside files f<k>.gzm of at most `[info] file_mib`. An update bundle points its
unchanged base cells at the base bundle's files (`files_from_base`).
"""
from __future__ import annotations

import gzip
import json
import os
import time
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from .adapters import Records
from .facets import clean_records, clean_specs
from .hexlib import log
from .writer import MEM, Members

TABLE = np.dtype([('file', '<u2'), ('res', '<u2'), ('len', '<u4'), ('off', '<u8')])
_G: dict = {}


def _chunk(job):
    k, cells = job; M = _G['M']; parts = []; lens = []
    for c in cells:
        mem = M.cell(int(c))
        coll = mem['coll'].astype(np.int64); loc = _G['local_of_ref'](mem['ref'], coll)
        recs = [b''] * len(mem)
        for ci in np.unique(coll):
            m = np.flatnonzero(coll == ci); R = _G['R'][int(ci)]
            got = R.get(loc[m]) if R is not None else [b'{}'] * len(m)
            for want, field, cf in _G.get('clean', []):         # facets with a clean_field: the parsed value beside the raw one
                if R is not None and (want is None or _G['keys'][int(ci)] in want):
                    got = clean_records(got, field, cf)
            for j, b in zip(m.tolist(), got):
                recs[j] = b
        z = gzip.compress(b'\n'.join(recs), 6); parts.append(z); lens.append(len(z))
    return k, parts, lens


def write_info(cfg, bdir: Path, man: dict, local_of_ref, records: list, coll_info: dict, reuse=None, workers=8):
    """records: per collection index, a Records or None. local_of_ref(refs, coll) -> collection row of each member.
    reuse: (base bundle dir, number of base cells, mask of base cells whose members are unchanged)."""
    out = bdir / 'baked' / 'info'; out.mkdir(parents=True, exist_ok=True)
    for f in out.glob('f*.gzm'):
        f.unlink()
    M = Members(bdir, man); nc = len(M.idx) - 1; table = np.zeros(nc, TABLE); files: list[str] = []; t0 = time.monotonic()
    todo = np.arange(nc)
    if reuse is not None:
        bb, nb, same = reuse; bm = json.loads((bb / 'manifest.json').read_text())['baked']['info']; bt = np.fromfile(bb / 'baked' / 'info' / 'cells.bin', TABLE)
        files = [os.path.relpath(bb / 'baked' / 'info' / Path(f).name, bdir) if not f.startswith(('/', 'http')) else f for f in bm['files']]
        keep = np.flatnonzero(same); table[keep] = bt[keep]; todo = np.setdiff1d(todo, keep)
    nbase = len(files); cap = int(float(cfg.sec('info')['file_mib']) * 2 ** 20)
    _G.update(M=M, R=records, local_of_ref=local_of_ref, clean=clean_specs(cfg), keys=list(coll_info))
    chunks = [(i, todo[i:i + 2000]) for i in range(0, len(todo), 2000)]; fh = None; pos = 0
    with get_context('fork').Pool(workers) as pool:
        for k, parts, lens in pool.imap(_chunk, chunks, chunksize=1):
            cells = todo[k:k + 2000]
            for c, z in zip(cells.tolist(), parts):
                if fh is None or pos + len(z) > cap:
                    if fh:
                        fh.close()
                    j = len(files) - nbase; rel = f'baked/info/f{j}.gzm'; root = cfg.map['url_root']
                    files.append(f"{root.rstrip('/')}/{bdir.name}/{rel}" if root else rel); fh = open(out / f'f{j}.gzm', 'wb'); pos = 0
                fh.write(z); table[c] = (len(files) - 1, 0, len(z), pos); pos += len(z)
            if k // 2000 % 50 == 0:
                log(f'info {k + len(cells):,}/{len(todo):,} cells, {time.monotonic() - t0:.0f}s')
    if fh:
        fh.close()
    _G.clear(); table.tofile(out / 'cells.bin')
    size = sum(p.stat().st_size for p in out.iterdir())
    info = dict(version='info-1', cells='baked/info/cells.bin', record='16 bytes per cell (cells.bin order): u16 file, u16 reserved, u32 length, u64 offset',
                files=files, files_from_base=nbase, member='gzip of UTF-8 text: one JSON object per line, line i = member i of the cell in members order',
                collections=coll_info, bytes=int(size), seconds=round(time.monotonic() - t0, 1),
                cells_reusing_base=int((table['file'] < nbase).sum()) if nbase else 0)
    man['baked']['info'] = info; (bdir / 'manifest.json').write_text(json.dumps(man, indent=1))
    (bdir / 'manifest.json.gz').write_bytes(gzip.compress((bdir / 'manifest.json').read_bytes(), 9))
    log(f'info: {size / 2 ** 20:.1f} MiB, {len(files) - nbase} own files, {nbase} shared, {time.monotonic() - t0:.0f}s')
    return info


def read_back(bdir: Path, man: dict, cell: int, k: int):
    """One picture's record as the page reads it: cells.bin entry -> gzip member in files[file] -> line k."""
    info = man['baked']['info']; e = np.fromfile(bdir / info['cells'], TABLE, count=1, offset=cell * 16)[0]; url = info['files'][int(e['file'])]
    p = (bdir / url) if not url.startswith('/') else Path(url)       # relative URLs: from the bundle folder
    with open(p, 'rb') as f:
        f.seek(int(e['off'])); z = f.read(int(e['len']))
    return json.loads(gzip.decompress(z).decode().split('\n')[k])
