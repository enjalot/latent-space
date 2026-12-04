"""Stage 1: one metadata-only pass over laion/laion-audio-xl `links/` (384 parquets) by HTTP range.

Reads only the columns needed for fetch planning (links holds no audio):
  audio_id, start, end, media_id, url, silence_pct, source_type
For each file it writes sample_plan/rows/links/<file>.parquet with one row per map row found:
  row (map row), start, end (f32 s), silence (u8: round(silence_pct*200), 255 unknown), media (u64 hash of media_id),
  kind (u8: 1 youtube, 2 direct file url, 3 landing page / release), ytid (YouTube id or '')
and sample_plan/rows/nonyt/<file>.parquet with (row, url, media_id, source_type) for kind != youtube.
`s1b_gather.py` then assembles map-row-order arrays in RAM and saves each once (scatter-writing memmaps per file
rewrote ~12 GB per flush, so that design was dropped).
Resumable: files with an output parquet are skipped.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).parent))
import hfrange  # noqa: E402

OUT = Path('/data2/hunt-lab/hexmap/build/audioxl365m/sample_plan')
ROWS = OUT / 'rows'
COLS = ['audio_id', 'start', 'end', 'media_id', 'url', 'silence_pct', 'source_type']


def load_aid_lookup():
    si = json.loads(Path('/data2/hunt-lab/hexmap/build/audioxl365m/shards_index.json').read_text())
    aids = np.concatenate([np.load(OUT / 'aids' / f'shard_{s:02d}.audio_id.i64.npy') for s in range(si['n_shards'])])
    assert len(aids) == si['total_rows']
    order = np.argsort(aids, kind='stable')
    return aids[order], order.astype(np.int64)


def classify(url: pd.Series, media: pd.Series) -> np.ndarray:
    u = url.fillna('').astype(str)
    m = media.fillna('').astype(str)
    yt = u.str.contains('youtube.com/watch', regex=False) | u.str.contains('youtu.be/', regex=False)
    file_ = (~yt) & m.str.match(r'^https?://') & (u == m)
    k = np.zeros(len(u), np.uint8)
    k[yt.values] = 1
    k[file_.values] = 2
    k[(~yt.values) & (~file_.values) & (u.str.len().values > 0)] = 3
    return k


def main():
    (ROWS / 'nonyt').mkdir(parents=True, exist_ok=True)
    (ROWS / 'links').mkdir(parents=True, exist_ok=True)
    man = json.loads(hfrange.MANIFEST.read_text())
    files = man['aud_files']['links']
    todo = [f for f in files if not (ROWS / 'links' / f.replace('/', '_')).exists()]
    aids_s, order = load_aid_lookup()
    N = len(aids_s)
    print(f'lookup ready N={N:,}; {len(todo)} files to read', flush=True)

    def work(rp):
        name = rp.replace('/', '_')
        t = None
        for att in range(3):
            try:
                t = hfrange.read_cols(rp, COLS)
                break
            except Exception as ex:  # noqa: BLE001
                print(f'  retry {rp}: {ex}', flush=True)
                time.sleep(10)
        if t is None:
            return rp, -1, -1
        df = t.to_pandas()
        fa = df['audio_id'].to_numpy(np.int64)
        pos = np.searchsorted(aids_s, fa)
        ok = (pos < N) & (aids_s[np.minimum(pos, N - 1)] == fa)
        vi = np.flatnonzero(ok)
        rows = order[pos[vi]]
        sub = df.iloc[vi]
        k = classify(sub['url'], sub['media_id'])
        sp = sub['silence_pct'].to_numpy(np.float64)
        sv = np.where(np.isfinite(sp), np.clip(np.rint(sp * 200), 0, 200), 255).astype(np.uint8)
        mid = sub['media_id'].fillna('').astype(str)
        mh = pd.util.hash_array(mid.to_numpy(object))
        yt = np.where((k == 1) & (mid.str.len().values == 11), mid.values, '')
        so = np.argsort(rows)
        pq.write_table(pa.table({
            'row': rows[so], 'start': sub['start'].to_numpy(np.float32)[so], 'end': sub['end'].to_numpy(np.float32)[so],
            'silence': sv[so], 'media': mh[so], 'kind': k[so], 'ytid': pa.array(yt[so].tolist(), pa.string()),
        }), ROWS / 'links' / (name + '.tmp'), compression='zstd')
        ny = k != 1
        pq.write_table(pa.table({
            'row': pa.array(rows[ny], pa.int64()),
            'url': pa.array(sub['url'][ny].astype(str).tolist()),
            'media_id': pa.array(mid[ny].tolist()),
            'source_type': pa.array(sub['source_type'][ny].fillna('').astype(str).tolist()),
        }), ROWS / 'nonyt' / name, compression='zstd')
        (ROWS / 'links' / (name + '.tmp')).rename(ROWS / 'links' / name)
        return rp, len(df), len(vi)

    t0 = time.time()
    tot = [0, 0]
    with cf.ThreadPoolExecutor(12) as pool:
        futs = [pool.submit(work, f) for f in todo]
        for i, fu in enumerate(cf.as_completed(futs)):
            rp, n, m = fu.result()
            if n < 0:
                print(f'  FAILED {rp}', flush=True)
                continue
            tot[0] += n
            tot[1] += m
            if (i + 1) % 12 == 0 or i + 1 == len(todo):
                print(f'  [{i+1}/{len(todo)}] rows={tot[0]:,} matched={tot[1]:,} {hfrange.BYTES[0]/2**30:.1f} GiB '
                      f'{(time.time()-t0)/60:.1f} min', flush=True)
    (ROWS / 'links_pass_summary.json').write_text(json.dumps({'rows': tot[0], 'matched': tot[1],
                                                              'gib_read': hfrange.BYTES[0] / 2**30, 'requests': hfrange.REQS[0]}, indent=1))
    print('done', tot, flush=True)


if __name__ == '__main__':
    main()
