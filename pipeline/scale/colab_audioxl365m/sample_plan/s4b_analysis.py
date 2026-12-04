"""Re-run only the plan analysis (plan_analysis.run) from saved stage-4 outputs, without rebuilding candidates.

Optional override: hosted_nc lower bound from the stage-2 evidence (every one of the 640 noncommercial parquet files
answered ranged reads), instead of the 5-request liveness stratum.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

import plan_analysis

B = Path('/data2/hunt-lab/hexmap/build/audioxl365m')
SP = B / 'sample_plan'
R = SP / 'rows'
T = SP / 'tables'


def main():
    cand = pd.read_parquet(SP / 'candidates.parquet')
    m = cand.fetch_class == 'hosted_nc'
    n_files = 640
    lo = n_files / (n_files + 1.96 ** 2)          # Wilson lower bound for 640/640
    cand.loc[m, 'p_low'] = lo
    lv = json.loads((SP / 'liveness.json').read_text())
    P = {k: v['p_used'] for k, v in lv['classes'].items()}
    has = np.load(T / 'has_clip.npy')
    cce = np.load(T / 'cell_class_fetchable.i64.npy')
    cls = np.load(R / 'cls.u8.npy')
    N = len(cls)
    med = np.load(B / 'map_v2_2d/top10_medoids.npz')['rows']
    mrank = np.zeros(N, np.uint8)
    for j in range(10):
        v = med[:, j]
        v = v[v >= 0]
        cur = mrank[v]
        mrank[v] = np.where(cur == 0, j + 1, cur)
    del med
    hosted = pq.read_table(R / 'hosted.parquet').to_pandas()
    hosted = hosted[hosted.row >= 0].drop_duplicates('row')
    voc = json.loads((B / 'meta/vocabs.json').read_text())
    l1 = np.load(B / 'meta/tax_l1.u8.npy')
    names = list(voc['tax_l1'])
    h_l1 = hosted.tax_l1.fillna('').map({s: i for i, s in enumerate(names)}).fillna(0).to_numpy().astype(np.uint8)
    l1[hosted.row.to_numpy()] = np.where(h_l1 > 0, h_l1, l1[hosted.row.to_numpy()])
    l3 = np.load(B / 'meta/tax_l3.u16.npy', mmap_mode='r')
    cell = np.load(R / 'cell.i32.npy', mmap_mode='r')
    plan_analysis.run(cand, has, cce, P, SP, T, pool_path=T / 'pool.parquet', all_src=None, src=None, cls=cls,
                      mrank=mrank, hosted=hosted, l3=l3, l1=l1, cell=cell)


if __name__ == '__main__':
    main()
