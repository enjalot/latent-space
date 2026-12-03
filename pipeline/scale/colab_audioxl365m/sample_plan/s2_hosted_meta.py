"""Stage 2: metadata-only read of the hosted audio configs (open, sharealike, noncommercial).

The local per-row facets (meta/*.npy) were joined from `links` only, so the ~4.1M hosted rows carry src_id = 0 and
lic_id = 0 locally. This reads (by HTTP range, never the `audio` column) each hosted parquet's
  audio_id, source_dataset, license, duration, silence_pct, tax_l1, short_caption
and records, per hosted row: config, file, row group and row-in-file, so a later fetch job can range-read exactly the
audio bytes it needs (as the packer does, but per row group instead of whole files).

Output: sample_plan/rows/hosted.parquet (one row per hosted clip that is on the map).
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import sys
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).parent))
import hfrange  # noqa: E402
from s1_links_pass import load_aid_lookup  # noqa: E402

OUT = Path('/data2/hunt-lab/hexmap/build/audioxl365m/sample_plan/rows')
COLS = ['audio_id', 'source_dataset', 'license', 'duration', 'silence_pct', 'tax_l1', 'short_caption']


def main():
    man = json.loads(hfrange.MANIFEST.read_text())
    jobs = [(cfg, rp) for cfg in ('noncommercial', 'open', 'sharealike') for rp in man['aud_files'][cfg]]
    aids_s, order = load_aid_lookup()
    N = len(aids_s)

    def work(job):
        cfg, rp = job
        for att in range(3):
            try:
                pf, rf = hfrange.open_pf(rp)
                md = pf.metadata
                ranges = []
                for g in range(md.num_row_groups):
                    rg = md.row_group(g)
                    for ci in range(rg.num_columns):
                        c = rg.column(ci)
                        if c.path_in_schema.split('.')[0] in COLS:
                            off = c.dictionary_page_offset if (c.has_dictionary_page and c.dictionary_page_offset) else c.data_page_offset
                            ranges.append((off, off + c.total_compressed_size))
                rf.add_spans(ranges)
                t = pf.read(columns=COLS)
                rg_of = np.concatenate([np.full(md.row_group(g).num_rows, g, np.int16) for g in range(md.num_row_groups)])
                return job, t, rg_of
            except Exception as ex:  # noqa: BLE001
                print(f'  retry {rp}: {ex}', flush=True)
                time.sleep(10)
        return job, None, None

    parts = []
    t0 = time.time()
    with cf.ThreadPoolExecutor(8) as pool:
        for i, (job, t, rg_of) in enumerate(pool.map(work, jobs)):
            if t is None:
                print('FAILED', job, flush=True)
                continue
            cfg, rp = job
            fa = t['audio_id'].to_numpy().astype(np.int64)
            pos = np.searchsorted(aids_s, fa)
            ok = (pos < N) & (aids_s[np.minimum(pos, N - 1)] == fa)
            idx = np.arange(len(fa))
            row = np.where(ok, order[np.minimum(pos, N - 1)], -1)
            parts.append(pa.table({
                'audio_id': fa, 'row': row, 'config': [cfg] * len(fa), 'file': [rp] * len(fa),
                'row_group': rg_of, 'row_in_file': idx.astype(np.int32),
                'source': t['source_dataset'], 'license': t['license'],
                'duration': t['duration'], 'silence_pct': t['silence_pct'], 'tax_l1': t['tax_l1'],
                'short_caption': t['short_caption'],
            }))
            if (i + 1) % 100 == 0:
                print(f'  [{i+1}/{len(jobs)}] {hfrange.BYTES[0]/2**20:.0f} MiB {(time.time()-t0)/60:.1f} min', flush=True)
    tbl = pa.concat_tables(parts)
    pq.write_table(tbl, OUT / 'hosted.parquet', compression='zstd')
    print('hosted rows', tbl.num_rows, 'on map', int(np.sum(tbl['row'].to_numpy() >= 0)), flush=True)
    (OUT / 'hosted_summary.json').write_text(json.dumps({'rows': tbl.num_rows, 'mib_read': hfrange.BYTES[0] / 2**20,
                                                         'requests': hfrange.REQS[0]}, indent=1))


if __name__ == '__main__':
    main()
