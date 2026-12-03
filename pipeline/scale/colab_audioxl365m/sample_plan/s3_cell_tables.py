"""Stage 3 (local only): row -> bundle cell, and per-cell count tables by source and by licence.

cell(row) = layout.npz cell_of_cent[top15[row, 0]] (same rule the packer used: packed id = finest centroid).
Writes sample_plan/rows/cell.i32.npy and sample_plan/tables/cell_src.u32.npy (cells x 175), cell_lic.u32.npy (cells x 121),
cell_l1.u32.npy (cells x 12).
"""
from pathlib import Path

import numpy as np

B = Path('/data2/hunt-lab/hexmap/build/audioxl365m')
OUT = B / 'sample_plan'


def main():
    (OUT / 'tables').mkdir(parents=True, exist_ok=True)
    top = np.load(B / 'map/top15.i32.npy', mmap_mode='r')
    coc = np.load(B / 'base/layout.npz')['cell_of_cent'].astype(np.int32)
    N = top.shape[0]
    C = int(coc.max()) + 1
    cell = np.lib.format.open_memmap(OUT / 'rows/cell.i32.npy', mode='w+', dtype=np.int32, shape=(N,))
    src = np.load(B / 'meta/src_id.u8.npy', mmap_mode='r')
    lic = np.load(B / 'meta/lic_id.u8.npy', mmap_mode='r')
    l1 = np.load(B / 'meta/tax_l1.u8.npy', mmap_mode='r')
    NS, NL, N1 = 175, 121, 12
    cs = np.zeros(C * NS, np.uint32)
    cl = np.zeros(C * NL, np.uint32)
    c1 = np.zeros(C * N1, np.uint32)
    step = 20_000_000
    for a in range(0, N, step):
        b = min(N, a + step)
        c = coc[np.asarray(top[a:b, 0])]
        assert (c >= 0).all()
        cell[a:b] = c
        c64 = c.astype(np.int64)
        cs += np.bincount(c64 * NS + np.asarray(src[a:b]), minlength=C * NS).astype(np.uint32)
        cl += np.bincount(c64 * NL + np.asarray(lic[a:b]), minlength=C * NL).astype(np.uint32)
        c1 += np.bincount(c64 * N1 + np.asarray(l1[a:b]), minlength=C * N1).astype(np.uint32)
        print(a, flush=True)
    cell.flush()
    np.save(OUT / 'tables/cell_src.u32.npy', cs.reshape(C, NS))
    np.save(OUT / 'tables/cell_lic.u32.npy', cl.reshape(C, NL))
    np.save(OUT / 'tables/cell_l1.u32.npy', c1.reshape(C, N1))


if __name__ == '__main__':
    main()
