"""Streaming OpenAlex Parquet -> (vectors, records, titles, cohort) extractor.

Prevents the ~60 GB Python list OOM of openalex_records.py at 125.1M rows by streaming
Parquet shards in exact ascending `row` order, appending UTF-8 JSON records and titles
directly to disk, and tracking uint64 offsets incrementally (< 1.5 GB peak RAM).

Record format matches configs/prep/openalex_records.py verbatim:
  Fields: t title, y year, d DOI (https://doi.org/... link), f field, tp topic,
          ty type (omitted when 'article'); empty/None values omitted.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Iterable

import numpy as np
import pyarrow.parquet as pq


COLUMNS = [
    'row', 'openalex_id', 'doi', 'title', 'year', 'type', 'field', 'topic',
    'is_retracted', 'in_search_index', 'atlas_x', 'atlas_y', 'embedding',
]


def parse_work_ids(oaid_list: list[str]) -> np.ndarray:
    out = np.empty(len(oaid_list), dtype=np.uint64)
    for i, s in enumerate(oaid_list):
        if s.startswith('W'):
            out[i] = int(s[1:])
        elif '/W' in s:
            out[i] = int(s.rsplit('/W', 1)[1])
        else:
            out[i] = int(s)
    return out


def pack_flags(retracted_list: list) -> np.ndarray:
    """bit0=in_search_index (always 1 here); bit1=is_retracted==True; bit2=is_retracted is None."""
    out = np.ones(len(retracted_list), dtype=np.uint8)
    for i, r in enumerate(retracted_list):
        if r is True:
            out[i] = 3
        elif r is None:
            out[i] = 5
    return out


def extract_parquet_searchable(parquet_path: str | Path, check_norm_sample: int = 128) -> dict:
    """Read one HF Parquet file and return searchable-only numpy arrays + encoded records/titles."""
    table = pq.read_table(str(parquet_path), columns=COLUMNS)
    if len(table) == 0:
        return {
            'n': 0,
            'source_rows': np.empty(0, np.uint32),
            'work_ids': np.empty(0, np.uint64),
            'flags': np.empty(0, np.uint8),
            'coords': np.empty((0, 2), np.float32),
            'vectors': np.empty((0, 768), np.float16),
            'rec_buf': bytearray(),
            'rec_lens': np.empty(0, np.uint32),
            'title_buf': bytearray(),
            'title_lens': np.empty(0, np.uint32),
        }

    isi = table['in_search_index'].to_numpy(zero_copy_only=False)
    idx = np.flatnonzero(isi == True)  # noqa: E712
    n = int(len(idx))
    if n == 0:
        return {
            'n': 0,
            'source_rows': np.empty(0, np.uint32),
            'work_ids': np.empty(0, np.uint64),
            'flags': np.empty(0, np.uint8),
            'coords': np.empty((0, 2), np.float32),
            'vectors': np.empty((0, 768), np.float16),
            'rec_buf': bytearray(),
            'rec_lens': np.empty(0, np.uint32),
            'title_buf': bytearray(),
            'title_lens': np.empty(0, np.uint32),
        }

    rows_all = table['row'].to_numpy(zero_copy_only=False)
    sr = rows_all[idx].astype(np.uint32, copy=False)
    if n > 1 and not bool(np.all(sr[:-1] < sr[1:])):
        order = np.argsort(sr, kind='mergesort')
        idx = idx[order]
        sr = sr[order]

    # Zero-copy float16 matrix extraction from FixedSizeListArray[768]
    emb_col = table['embedding'].combine_chunks()
    emb_all = np.asarray(emb_col.values.to_numpy(zero_copy_only=False), dtype=np.float16).reshape(len(table), 768)
    vecs = np.ascontiguousarray(emb_all[idx], dtype=np.float16)
    del emb_all, emb_col

    if check_norm_sample > 0:
        step = max(1, n // check_norm_sample)
        norms = np.linalg.norm(vecs[::step].astype(np.float32), axis=1)
        if not np.isfinite(norms).all() or float(norms.min()) < 0.995 or float(norms.max()) > 1.005:
            raise ValueError(
                f'{parquet_path}: unit-norm check failed (min={norms.min():.5f}, max={norms.max():.5f})'
            )

    ax = table['atlas_x'].to_numpy(zero_copy_only=False)[idx].astype(np.float32)
    ay = table['atlas_y'].to_numpy(zero_copy_only=False)[idx].astype(np.float32)
    coords = np.ascontiguousarray(np.column_stack([ax, ay]), dtype=np.float32)

    # Filter table once for python-object columns
    sub = table.take(idx)
    del table
    work_ids = parse_work_ids(sub['openalex_id'].to_pylist())
    flags = pack_flags(sub['is_retracted'].to_pylist())

    titles_py = sub['title'].to_pylist()
    years_py = sub['year'].to_pylist()
    dois_py = sub['doi'].to_pylist()
    fields_py = sub['field'].to_pylist()
    topics_py = sub['topic'].to_pylist()
    types_py = sub['type'].to_pylist()
    del sub

    rec_buf = bytearray()
    rec_lens = np.empty(n, dtype=np.uint32)
    title_buf = bytearray()
    title_lens = np.empty(n, dtype=np.uint32)
    dumps = json.dumps

    for i in range(n):
        t = titles_py[i]
        y = years_py[i]
        d = dois_py[i]
        f = fields_py[i]
        tp = topics_py[i]
        ty = types_py[i]

        rec = {}
        if t:
            rec['t'] = t
        if y is not None and y != '':
            rec['y'] = y
        if d:
            rec['d'] = d if d.startswith('http') else 'https://doi.org/' + d
        if f:
            rec['f'] = f
        if tp:
            rec['tp'] = tp
        if ty and ty != 'article':
            rec['ty'] = ty

        rb = dumps(rec, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        rec_buf.extend(rb)
        rec_lens[i] = len(rb)

        tb = (t or '').encode('utf-8')
        title_buf.extend(tb)
        title_lens[i] = len(tb)

    return {
        'n': n,
        'source_rows': np.ascontiguousarray(sr, dtype=np.uint32),
        'work_ids': work_ids,
        'flags': flags,
        'coords': coords,
        'vectors': vecs,
        'rec_buf': rec_buf,
        'rec_lens': rec_lens,
        'title_buf': title_buf,
        'title_lens': title_lens,
    }


def concat_record_shards(
    shard_ids: Iterable[int],
    shards_dir: str | Path,
    out_dir: str | Path,
    expected_rows: int | None = None,
) -> dict:
    """Stream per-shard rec_{s:02d}.{bin,off} and titles_{s:02d}.{bin,off} into unified records/."""
    shards_dir = Path(shards_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    stats = {}
    for prefix, out_data_name, out_off_name in (
        ('rec', 'openalex.rec', 'openalex.off'),
        ('titles', 'titles.bin', 'titles.off'),
    ):
        data_p = out_dir / out_data_name
        off_p = out_dir / out_off_name
        total_bytes = 0
        total_rows = 0
        with open(data_p, 'wb') as fd, open(off_p, 'wb') as fo:
            np.array([0], dtype='<u8').tofile(fo)
            for s in shard_ids:
                sb = shards_dir / f'{prefix}_{s:02d}.bin'
                so = shards_dir / f'{prefix}_{s:02d}.off'
                offs = np.fromfile(so, dtype='<u8')
                n_s = len(offs) - 1
                if n_s > 0:
                    (offs[1:] + np.uint64(total_bytes)).astype('<u8').tofile(fo)
                with open(sb, 'rb') as fsrc:
                    while True:
                        chunk = fsrc.read(16 * 1024 * 1024)
                        if not chunk:
                            break
                        fd.write(chunk)
                sz = sb.stat().st_size
                assert int(offs[-1]) == sz, f'{sb}: size {sz} != off[-1] {int(offs[-1])}'
                total_bytes += sz
                total_rows += n_s
        if expected_rows is not None:
            assert total_rows == expected_rows, f'{prefix}: {total_rows} != {expected_rows}'
        stats[prefix] = {'rows': total_rows, 'bytes': total_bytes}
    return stats


def sha256_array(arr: np.ndarray) -> str:
    h = hashlib.sha256()
    mv = memoryview(np.ascontiguousarray(arr)).cast('B')
    step = 64 * 1024 * 1024
    for a in range(0, len(mv), step):
        h.update(mv[a:a + step])
    return h.hexdigest()
