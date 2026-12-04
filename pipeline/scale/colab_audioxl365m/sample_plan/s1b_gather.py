"""Stage 1b: assemble the per-file links outputs into map-row-order arrays (in RAM, saved once).

rows/start.f32.npy, end.f32.npy, silence.u8.npy (255 unknown), media.u64.npy, kind.u8.npy (0 = not in links),
ytid.S11.npy (b'' unless YouTube).
"""
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

R = Path('/data2/hunt-lab/hexmap/build/audioxl365m/sample_plan/rows')
N = 364_959_166


def main():
    start = np.full(N, np.nan, np.float32)
    end = np.full(N, np.nan, np.float32)
    sil = np.full(N, 255, np.uint8)
    media = np.zeros(N, np.uint64)
    kind = np.zeros(N, np.uint8)
    yt = np.zeros(N, 'S11')
    files = sorted((R / 'links').glob('*.parquet'))
    assert len(files) == 384, len(files)
    for i, f in enumerate(files):
        t = pq.read_table(f)
        r = t['row'].to_numpy()
        start[r] = t['start'].to_numpy()
        end[r] = t['end'].to_numpy()
        sil[r] = t['silence'].to_numpy()
        media[r] = t['media'].to_numpy()
        k = t['kind'].to_numpy()
        kind[r] = k
        m = k == 1
        if m.any():
            yt[r[m]] = np.array(t['ytid'].to_numpy(zero_copy_only=False)[m], dtype='S11')
        if i % 32 == 0:
            print(i, flush=True)
    for name, a in [('start.f32', start), ('end.f32', end), ('silence.u8', sil), ('media.u64', media),
                    ('kind.u8', kind), ('ytid.S11', yt)]:
        np.save(R / f'{name}.npy', a)
    print('kind counts', np.bincount(kind, minlength=4).tolist(), flush=True)


if __name__ == '__main__':
    main()
