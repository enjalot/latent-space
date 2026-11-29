"""Sidecar for the shape gallery page (shapes.html): where each of a cluster's images sits in the ORIGINAL map, in the
same order as the bundle's interior file, so a page can move every image from its map place to its interior place.

  <cluster>/proto-aux/members/<bundle>/<id>.i16.bin   count x 3 int16, map position in scene units
        ((p * 2 - 1) * 32767, the frame of proto-aux/map/points.i16.bin), rows in the order of clusters/<id>.bin
  <cluster>/proto-aux/members/<bundle>/gallery.json   per cluster, in top.json order:
        { id, count, grid, leaves, pieces, fill, long, flat, spread, core }  and  picks: [{ index, why }]
        pieces = 26-connected groups of occupied interior cells; fill = occupied cells / grid^3;
        long, flat = ratios of the interior point cloud's principal standard deviations (1st/2nd, 2nd/3rd);
        spread, core = distance from the cluster's median map place holding 90% / 50% of its images (map width = 1)

  <cluster>/proto-aux/map/<bundle>/grid-dest.u8.bin   for the story page: per occupied voxel of the game's
        160^3 map grid (order of proto-aux/map/grid.bin), the interior cell (u8 x, y, z) of its majority cluster where
        most of that voxel's images of that cluster sit; 255,255,255 where the voxel has no majority cluster in the bundle
  <cluster>/proto-aux/map/<bundle>/voxel-source.u16.bin   for the story page: per voxel of every cluster's shape
        (order of proto-aux/shapes/<bundle>/shapes.bin), the index in grid.bin of the map voxel most of its images come from
  <cluster>/proto-aux/map/<bundle>/grid-parts.bin     the same in full: one 10-byte record per group of at least
        3 images sharing a map voxel, a cluster and an interior cell: u16 voxel (index into grid.bin), u16 cluster index,
        u8 x, y, z interior cell, u8 0, u16 image count

Does not touch the world bundles. Usage: <python> build_members.py [bundle ...]
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[2] / "pipeline"))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import sys, json
from pathlib import Path
import numpy as np
from scipy import ndimage as ndi

ROOT = CFG.cluster; OUT = ROOT / 'proto-aux' / 'members'
BUNDLES = sys.argv[1:] or ['world-v2-cleiden65k']
P = np.load(f'{CFG.scale}/bl-1m/coords3d.f32.npy').astype(np.float64)      # [0,1]^3, substrate row order
V = np.load(f'{CFG.scale}/bl-1m/voxel160.u8.npy'); KEY = V[:, 0].astype(np.int64) * 25600 + V[:, 1].astype(np.int64) * 160 + V[:, 2]
VOX, VINV = np.unique(KEY, return_inverse=True)                                   # the order of proto-aux/map/grid.bin
for bundle in BUNDLES:
    top = json.loads((ROOT / bundle / 'top.json').read_text()); out = OUT / bundle; out.mkdir(parents=True, exist_ok=True)
    recs = []; N = len(P); lab = np.full(N, 65535, np.int64); cellkey = np.zeros(N, np.int64)      # per image: cluster index, interior cell
    for c in top['clusters']:
        meta = json.loads((ROOT / bundle / c['interior']['meta']).read_text()); n = meta['count']; g = meta['grid']
        raw = (ROOT / bundle / c['interior']['bin']).read_bytes()
        rows = np.frombuffer(raw, '<u4', n); xyz = np.frombuffer(raw, '<i2', n * 3, n * 4).reshape(n, 3) / 32767
        m = P[rows]
        ci = len(recs); lab[rows] = ci
        for l in meta['leaves']: cellkey[rows[l['start']:l['start'] + l['count']]] = l['cell'][0] * 65536 + l['cell'][1] * 256 + l['cell'][2]
        np.clip((m * 2 - 1) * 32767, -32767, 32767).astype('<i2').tofile(out / f"{c['id']}.i16.bin")
        cells = np.array([l['cell'] for l in meta['leaves']], int).reshape(-1, 3)
        occ = np.zeros((g,) * 3, bool); occ[tuple(cells.T)] = True
        sd = np.sqrt(np.maximum(np.linalg.eigvalsh(np.cov(xyz.T))[::-1], 1e-12))
        d = np.linalg.norm(m - np.median(m, 0), axis=1)
        recs.append(dict(id=c['id'], count=n, grid=g, leaves=len(cells), pieces=int(ndi.label(occ, np.ones((3, 3, 3)))[1]),
                         fill=round(len(cells) / g ** 3, 4), long=round(float(sd[0] / sd[1]), 3), flat=round(float(sd[1] / sd[2]), 3),
                         spread=round(float(np.quantile(d, .9)), 4), core=round(float(np.quantile(d, .5)), 4)))
    # story page: where each map voxel's images go. Majority cluster per voxel (as build_map.py), then the commonest interior cell.
    major = np.fromfile(ROOT / 'proto-aux' / 'map' / bundle / 'grid.u16.bin', '<u2').astype(np.int64)
    ok = lab == major[VINV]; pair = VINV[ok] * (1 << 24) + cellkey[ok]
    u, cnt = np.unique(pair, return_counts=True); vox = u >> 24; o = np.lexsort((-cnt, vox)); first = np.r_[True, vox[o][1:] != vox[o][:-1]]
    dest = np.full((len(VOX), 3), 255, 'u1'); ck = (u[o][first] & 0xFFFFFF); dest[vox[o][first]] = np.stack([ck >> 16, (ck >> 8) & 255, ck & 255], 1)
    dest.tofile(ROOT / 'proto-aux' / 'map' / bundle / 'grid-dest.u8.bin')
    # every (map voxel, cluster, interior cell) group of images, so a map cell can split and each part go where its images go
    pair = VINV * (1 << 32) + lab * (1 << 24) + cellkey; u2, c2 = np.unique(pair[lab < 65535], return_counts=True)
    for k in (1, 2, 3, 5, 8): print('   parts with at least', k, 'images:', int((c2 >= k).sum()), 'holding', round(float(c2[c2 >= k].sum() / N), 3))
    keep = c2 >= 3; u2 = u2[keep]; c2 = c2[keep]
    rec = np.zeros(len(u2), dtype=[('vox', '<u2'), ('cluster', '<u2'), ('cell', 'u1', 3), ('pad', 'u1'), ('count', '<u2')])
    rec['vox'] = u2 >> 32; rec['cluster'] = (u2 >> 24) & 255; ck = u2 & 0xFFFFFF; rec['cell'] = np.stack([ck >> 16, (ck >> 8) & 255, ck & 255], 1); rec['count'] = np.minimum(c2, 65535)
    rec.tofile(ROOT / 'proto-aux' / 'map' / bundle / 'grid-parts.bin')
    print('   grid-parts.bin', len(rec), 'parts,', rec.nbytes, 'bytes')
    # story page, the other way round: for every voxel of every cluster's shape (order of proto-aux/shapes/<bundle>/shapes.bin),
    # the map voxel most of its images come from. A gap cell (no images) takes the source of the nearest cell that has one.
    sj = json.loads((ROOT / 'proto-aux' / 'shapes' / bundle / 'shapes.json').read_text())['clusters']; sb = np.fromfile(ROOT / 'proto-aux' / 'shapes' / bundle / 'shapes.bin', 'u1').reshape(-1, 4)
    have = lab < 65535; pair3 = (lab[have] * (1 << 24) + cellkey[have]) * (1 << 16) + VINV[have]
    u3, c3 = np.unique(pair3, return_counts=True); k3 = u3 >> 16; o3 = np.lexsort((-c3, k3)); f3 = np.r_[True, k3[o3][1:] != k3[o3][:-1]]
    src_of = dict(zip(k3[o3][f3].tolist(), (u3[o3][f3] & 0xFFFF).tolist())); source = np.zeros(len(sb), '<u2'); gaps = 0
    for ci, c in enumerate(sj):
        cells = sb[c['off']:c['off'] + c['n'], :3].astype(np.int64); keys = ci * (1 << 24) + cells[:, 0] * 65536 + cells[:, 1] * 256 + cells[:, 2]
        got = np.array([src_of.get(int(k), -1) for k in keys]); ok3 = got >= 0
        for j in np.flatnonzero(~ok3): got[j] = got[ok3][np.argmin(((cells[ok3] - cells[j]) ** 2).sum(1))]; gaps += 1
        source[c['off']:c['off'] + c['n']] = got
    source.tofile(ROOT / 'proto-aux' / 'map' / bundle / 'voxel-source.u16.bin')
    print('   voxel-source.u16.bin', len(source), 'cluster voxels from', len(np.unique(source)), 'of', len(VOX), 'map voxels;', gaps, 'gap cells')
    # a small, varied set: each pick is the extreme of one measure among clusters not picked yet
    picks = []; used = set()
    def pick(key, why, sign=1):
        i = max((i for i in range(len(recs)) if i not in used), key=lambda i: sign * recs[i][key]); used.add(i); picks.append(dict(index=i, why=why))
    pick('count', 'the largest'); pick('count', 'the smallest', -1); pick('pieces', 'the most separate pieces'); pick('long', 'the most stretched')
    pick('flat', 'the flattest'); pick('fill', 'the most solid'); pick('spread', 'the most scattered on the map'); pick('spread', 'the tightest on the map', -1)
    (out / 'gallery.json').write_text(json.dumps(dict(bundle=bundle, clusters=recs, picks=picks), separators=(',', ':')))
    print(bundle, len(recs), 'clusters;', 'picks:', [(p['why'], recs[p['index']]) for p in picks])
