"""Block assignment after absorption -> results/assign_<layout>_<mode>_<G>_<T>_<rule>.npz (block: per-row surviving-block id)."""
import sys
import numpy as np
from common import *
from absorb import absorb, cell_pos
name, mode, G, T, rule = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
Z = np.asarray(pca()); ijk, dims, pos = cell_pos(layout(name), mode, G)
ab = absorb(flat(ijk, dims), ijk, dims, Z, pos, T, rule)
surv = np.flatnonzero(ab['surv']); remap = np.full(len(ab['cnt']), -1); remap[surv] = np.arange(len(surv))
block = remap[ab['new']].astype(np.int32); assert (block >= 0).all()
np.savez(RESULTS / f'assign_{name}_{mode}_{G}_{T}_{rule}.npz', block=block, moved=ab['moved'], ijk=ab['b_ijk'][surv], dims=np.array(dims))
c = np.bincount(block); print(len(c), c.min(), np.median(c), c.max())
