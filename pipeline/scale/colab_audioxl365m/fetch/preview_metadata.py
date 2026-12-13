"""Add source segment bounds and honest preview timing without rewriting audio shards."""
import gzip
import json
import sqlite3
import numpy as np
from store import BUILD_ROOT, BUNDLE_ROOT, DB_PATH


def enrich(meta):
    start = np.load(BUILD_ROOT / 'sample_plan/rows/start.f32.npy', mmap_mode='r')
    end = np.load(BUILD_ROOT / 'sample_plan/rows/end.f32.npy', mmap_mode='r')
    with sqlite3.connect(DB_PATH) as db:
        columns = {r[1] for r in db.execute('PRAGMA table_info(clips)')}
        offset = 'preview_start_s' if 'preview_start_s' in columns else 'NULL'
        for cid, rid, dur, ps in db.execute(f'SELECT cell_id,row_id,duration_s,{offset} FROM clips'):
            m = meta.get(str(cid))
            if m is None: continue
            if dur is not None: m['preview_duration_s'] = round(dur, 3)
            if ps is not None: m['preview_start_s'] = round(ps, 3)
            if rid is not None and 0 <= rid < len(start):
                s, e = float(start[rid]), float(end[rid])
                if np.isfinite(s) and s >= 0: m['source_start_s'] = s
                if np.isfinite(e) and e > max(s, 0): m['source_end_s'] = e
    return meta


def write_tiles(meta):
    """Small metadata reads for a detail drawer, using the audio tiles' 16x16 grid."""
    layout = np.load(BUILD_ROOT / 'base/layout.npz')
    q, r = layout['cq'], layout['cr']
    groups = {}
    for cid, record in meta.items():
        cell = int(cid); key = (int(q[cell]) // 16, int(r[cell]) // 16)
        groups.setdefault(key, {})[cid] = record
    folder = BUNDLE_ROOT / 'baked/opus/meta'
    folder.mkdir(exist_ok=True)
    for (tq, tr), records in groups.items():
        path = folder / f'{tq}_{tr}.json.gz'; tmp = path.with_suffix('.gz.new')
        tmp.write_bytes(gzip.compress(json.dumps(records, separators=(',', ':')).encode(), 5))
        tmp.replace(path)
    return 'baked/opus/meta/{tq}_{tr}.json.gz'


if __name__ == '__main__':
    path = BUNDLE_ROOT / 'baked/opus/opus_meta.json.gz'
    data = enrich(json.loads(gzip.decompress(path.read_bytes())))
    tmp = path.with_suffix('.gz.new')
    tmp.write_bytes(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), 9))
    tmp.replace(path)
    pattern = write_tiles(data)
    path_m = BUNDLE_ROOT / 'manifest.json'
    manifest = json.loads(path_m.read_text())
    manifest['baked']['audio_opus']['meta_tile_pattern'] = pattern
    path_m.write_text(json.dumps(manifest, indent=1))
    path_m.with_suffix('.json.gz').write_bytes(gzip.compress(path_m.read_bytes(), 9))
    print(f'Updated timing for {sum("preview_duration_s" in m for m in data.values()):,} previews; {path.stat().st_size:,} bytes')
