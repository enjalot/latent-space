#!/usr/bin/env python3
"""Thumbnail refs into the 128 px MONET store for a world that has 256 px refs: proto-aux/<world>/refs128/<id>.bin, same
layout as refs/ (u32 off | u16 len | u16 shard). The 128 px release keeps the 256 px store's shards and row order, so each
256 px ref is turned back into its row (by its start offset) and looked up in the 128 px offsets.
Usage: python3 deploy/refs128.py world-monet-104m-voronoi-flat"""
import sys
from pathlib import Path
import numpy as np

S256 = Path('/data2/monet/pool-20m-thumbs256/shards'); S128 = Path('/data/latent-craft/releases/monet-thumbs128-20260908a/shards')
AUX = Path('/data2/hunt-lab/cluster/proto-aux'); NS = 10880
world = sys.argv[1]; src = AUX / world / 'refs'; out = AUX / world / 'refs128'; out.mkdir(exist_ok=True)
k256, o128 = [], []
for s in range(NS):
    a = np.fromfile(S256 / f'{s:04d}.offsets.u64', dtype='<u8'); b = np.fromfile(S128 / f'{s:04d}.offsets.u64', dtype='<u8'); assert len(a) == len(b), s
    k256.append(a + (np.uint64(s) << np.uint64(32))); o128.append(b)
k256 = np.concatenate(k256); o128 = np.concatenate(o128); assert (np.diff(k256.astype(np.int64)) >= 0).all()
total = gone = b256 = b128 = 0
for f in sorted(src.glob('*.bin')):
    buf = f.read_bytes(); n = len(buf) // 8
    off = np.frombuffer(buf, '<u4', n).astype(np.uint64); ln = np.frombuffer(buf, '<u2', n, n * 4); sh = np.frombuffer(buf, '<u2', n, n * 6)
    ok = (ln > 0) & (sh < NS); i = np.searchsorted(k256, off + (sh.astype(np.uint64) << np.uint64(32)), side='right') - 1; i[~ok] = 0
    assert (k256[i[ok]] & np.uint64(0xffffffff) == off[ok]).all(), f.name
    o = o128[i]; l = (o128[i + 1] - o).astype(np.int64); own = sh >= NS; o = np.where(ok, o, np.where(own, off, 0)); l = np.where(ok, l, np.where(own, ln, 0))      # a world's own blobs (shard ids past the store's) keep their refs; assert o.max() < 2**32 and 0 <= l.min() and l.max() < 65536
    (out / f.name).write_bytes(o.astype('<u4').tobytes() + l.astype('<u2').tobytes() + sh.tobytes())
    total += n; gone += int((l == 0).sum()); b256 += int(ln.sum()); b128 += int(l.sum())
print(f'{world}: {total:,} refs, {gone:,} without a thumbnail, mean {b256 / total:,.0f} bytes at 256 px, {b128 / total:,.0f} at 128 px')
