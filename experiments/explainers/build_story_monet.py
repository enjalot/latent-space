"""Sidecar builder for the MONET flat story page (storymonet.html).

Reads a flat MONET world (default: world-monet-v1-e3dbal-flat) and its existing
proto-aux shapes/wrap2 sidecars without modifying any existing bundle or sidecar
files, and writes a dedicated story sidecar under:
  <cluster>/proto-aux/story/<world>/

Outputs:
  meta.json             grid G, counts, cluster stats, sweep comparison
  grid-xyz.u8.bin       m x 3 uint8 occupied map voxel coordinates in [0, G-1]
  grid-count.u32.bin    m uint32 image counts per occupied map voxel
  grid-label.u16.bin    m uint16 majority cluster index per occupied map voxel
  grid-dest.u8.bin      m x 3 uint8 commonest interior cell of majority cluster (255 if none)
  voxel-source.u16.bin  total_shape_cells uint16 source map-voxel index per cluster shape cell
  wrap-faces.bin        wrapFaces x 6 bytes (<u2 clusterIdx, u1 x, u1 y, u1 z, u1 dir)
                        exact outward faces of each cluster's filled tight wrap2 shell

Usage:
  nice -n 15 <python> build_story_monet.py [--world world-monet-v1-e3dbal-flat] [--grid 112]
"""
import sys as _sys; from pathlib import Path as _Path; _sys.path.insert(0, str(_Path(__file__).resolve().parents[2] / "pipeline"))
import settings; CFG = settings.load('world3d')      # every machine path: configs/world3d.toml  # noqa: E402
import argparse, json, time
from pathlib import Path
import numpy as np
from scipy import ndimage as ndi

ROOT = CFG.cluster
AUX = ROOT / 'proto-aux'
M_DIR = CFG.ruler_m
DIRS = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]


def build_grid_arrays(P_f32, lab, cellkey, leaf_arr, sj, sb, G):
    """Quantize P_f32 in [0, 1]^3 onto a G^3 grid and compute map->shape & shape->map links."""
    V = np.clip((P_f32 * G).astype(np.int32), 0, G - 1)
    key = V[:, 0].astype(np.int64) * (G * G) + V[:, 1].astype(np.int64) * G + V[:, 2].astype(np.int64)
    vox_keys, vinv, vcnt = np.unique(key, return_inverse=True, return_counts=True)
    m = len(vox_keys)
    xyz_dtype = np.uint16 if G > 256 else np.uint8
    vx = (vox_keys // (G * G)).astype(xyz_dtype)
    vy = ((vox_keys // G) % G).astype(xyz_dtype)
    vz = (vox_keys % G).astype(xyz_dtype)
    gxyz = np.stack([vx, vy, vz], axis=1)

    # Majority cluster per map voxel
    have = lab < 65535
    pair_vc = vinv[have].astype(np.int64) * 65536 + lab[have].astype(np.int64)
    u_vc, c_vc = np.unique(pair_vc, return_counts=True)
    v_vc = u_vc >> 16
    order = np.lexsort((-c_vc, v_vc))
    first = np.r_[True, v_vc[order][1:] != v_vc[order][:-1]]
    major = np.full(m, 65535, dtype=np.uint16)
    major[v_vc[order][first]] = (u_vc[order][first] & 0xFFFF).astype(np.uint16)
    maj_hits = int(c_vc[order][first].sum())
    purity = maj_hits / int(have.sum())
    unique_maj = int(len(np.unique(major[major < 65535])))

    # Majority fine e-means leaf per map voxel
    assert int(leaf_arr.max()) < (1 << 20), f'leaf_arr max {int(leaf_arr.max())} exceeds 20 bits'
    pair_vl = vinv[have].astype(np.int64) * (1 << 20) + leaf_arr[have].astype(np.int64)
    u_vl, c_vl = np.unique(pair_vl, return_counts=True)
    v_vl = u_vl >> 20
    o_vl = np.lexsort((-c_vl, v_vl))
    f_vl = np.r_[True, v_vl[o_vl][1:] != v_vl[o_vl][:-1]]
    grid_leaf = np.zeros(m, dtype=np.uint32)
    grid_leaf[v_vl[o_vl][f_vl]] = (u_vl[o_vl][f_vl] & 0xFFFFF).astype(np.uint32)
    leaf_purity = int(c_vl[o_vl][f_vl].sum()) / int(have.sum())
    unique_grid_leaves = int(len(np.unique(grid_leaf)))

    # grid-dest.u8.bin: commonest interior cell of each voxel's majority cluster
    ok = have & (lab == major[vinv])
    pair_dest = vinv[ok].astype(np.int64) * (1 << 24) + cellkey[ok].astype(np.int64)
    u_d, c_d = np.unique(pair_dest, return_counts=True)
    v_d = u_d >> 24
    od = np.lexsort((-c_d, v_d))
    fd = np.r_[True, v_d[od][1:] != v_d[od][:-1]]
    dest = np.full((m, 3), 255, dtype=np.uint8)
    ck = u_d[od][fd] & 0xFFFFFF
    dest[v_d[od][fd]] = np.stack([ck >> 16, (ck >> 8) & 255, ck & 255], axis=1)

    # voxel-source.u16.bin: for every cluster shape cell, map voxel most of its images come from
    assert m <= 65535, f'm={m} exceeds uint16'
    pair_src = (lab[have].astype(np.int64) * (1 << 24) + cellkey[have].astype(np.int64)) * 65536 + vinv[have].astype(np.int64)
    u_s, c_s = np.unique(pair_src, return_counts=True)
    k_s = u_s >> 16
    os_ = np.lexsort((-c_s, k_s))
    fs = np.r_[True, k_s[os_][1:] != k_s[os_][:-1]]
    src_of = dict(zip(k_s[os_][fs].tolist(), (u_s[os_][fs] & 0xFFFF).tolist()))

    # voxel-leaf.u32.bin: for every cluster shape cell, majority fine leaf ID of its images
    pair_cl = (lab[have].astype(np.int64) * (1 << 24) + cellkey[have].astype(np.int64)) * (1 << 20) + leaf_arr[have].astype(np.int64)
    u_cl, c_cl = np.unique(pair_cl, return_counts=True)
    k_cl = u_cl >> 20
    o_cl = np.lexsort((-c_cl, k_cl))
    f_cl = np.r_[True, k_cl[o_cl][1:] != k_cl[o_cl][:-1]]
    leaf_of = dict(zip(k_cl[o_cl][f_cl].tolist(), (u_cl[o_cl][f_cl] & 0xFFFFF).tolist()))

    source = np.zeros(len(sb), dtype=np.uint16)
    vleaf = np.zeros(len(sb), dtype=np.uint32)
    gaps = 0
    for ci, rec in enumerate(sj):
        cells = sb[rec['off']:rec['off'] + rec['n'], :3].astype(np.int64)
        keys = ci * (1 << 24) + cells[:, 0] * 65536 + cells[:, 1] * 256 + cells[:, 2]
        got = np.array([src_of.get(int(k), -1) for k in keys], dtype=np.int32)
        got_l = np.array([leaf_of.get(int(k), -1) for k in keys], dtype=np.int32)
        ok3 = got >= 0
        if not ok3.all():
            for j in np.flatnonzero(~ok3):
                nn = int(np.argmin(((cells[ok3] - cells[j]) ** 2).sum(1)))
                got[j] = got[ok3][nn]
                got_l[j] = got_l[ok3][nn]
                gaps += 1
        source[rec['off']:rec['off'] + rec['n']] = got.astype(np.uint16)
        vleaf[rec['off']:rec['off'] + rec['n']] = got_l.astype(np.uint32)

    fed = np.zeros(m, dtype=bool)
    fed[source] = True
    orphans = int(((~fed) & (major < len(sj)) & (dest[:, 0] != 255)).sum())
    stats = dict(
        G=G,
        gridCount=m,
        shapeCells=len(sb),
        orphans=orphans,
        totalCubes=len(sb) + orphans,
        gapCells=gaps,
        maxCellCount=int(vcnt.max()),
        majPurity=round(purity, 4),
        clustersAsMajority=unique_maj,
        leafCount=int(len(np.unique(leaf_arr))),
        leafPurity=round(leaf_purity, 4),
        leavesOnGrid=unique_grid_leaves,
    )
    return gxyz, vcnt.astype(np.uint32), major, grid_leaf, dest, source, vleaf, stats


def build_wrap_faces(sj, sb, w2j, w2b):
    """Extract exact outward faces of every cluster's filled tight wrap2 shell."""
    chunks = []
    outside = 0
    pads = set()
    for ci, (srec, wrec) in enumerate(zip(sj, w2j)):
        t = wrec['t']
        G = t['G']
        pad = t['pad']
        pads.add(pad)
        tc = w2b[t['off']:t['off'] + t['n'], :3]
        occ = np.zeros((G, G, G), dtype=bool)
        occ[tc[:, 0], tc[:, 1], tc[:, 2]] = True
        solid = ndi.binary_fill_holes(occ)

        # Verify 100% enclosure of loose shape cells
        sc = sb[srec['off']:srec['off'] + srec['n'], :3]
        outside += int((~solid[sc[:, 0] + pad, sc[:, 1] + pad, sc[:, 2] + pad]).sum())

        for d, (dx, dy, dz) in enumerate(DIRS):
            nbr = np.zeros_like(solid)
            sx = slice(max(0, -dx), G - max(0, dx))
            sy = slice(max(0, -dy), G - max(0, dy))
            sz = slice(max(0, -dz), G - max(0, dz))
            tx = slice(max(0, dx), G - max(0, -dx))
            ty = slice(max(0, dy), G - max(0, -dy))
            tz = slice(max(0, dz), G - max(0, -dz))
            nbr[sx, sy, sz] = solid[tx, ty, tz]
            pts = np.argwhere(solid & ~nbr)
            if len(pts):
                rec = np.empty(len(pts), dtype=[('c', '<u2'), ('x', 'u1'), ('y', 'u1'), ('z', 'u1'), ('d', 'u1')])
                rec['c'] = ci
                rec['x'] = pts[:, 0]
                rec['y'] = pts[:, 1]
                rec['z'] = pts[:, 2]
                rec['d'] = d
                chunks.append(rec)
    faces = np.concatenate(chunks)
    assert pads == {1}, f'Unexpected wrap2 tight pads: {pads}'
    return faces, outside


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--world', default='world-monet-v1-e3dbal-flat')
    ap.add_argument('--grid', type=int, default=256)
    ap.add_argument('--coords', default=str(M_DIR / 'map' / 'coords3d.f32.npy'))
    ap.add_argument('--rows', default=str(M_DIR / 'rows.npy'), help='Path to rows.npy or "identity" if row ids are 0..N-1')
    ap.add_argument('--leaf', default=f'{CFG.cluster}/work/e3w/dbal/leaf.i32.npy')
    ap.add_argument('--cluster-size', type=float, default=0.38)
    ap.add_argument('--dataset-label', default='MONET')
    ap.add_argument('--leaf-label', default='e-means centroid leaves (from 2¹⁸ centroids)')
    ap.add_argument('--sweep', action='store_true', help='Also measure G=96,112,128 for comparison')
    args = ap.parse_args()

    t0 = time.time()
    W = ROOT / args.world
    top = json.loads((W / 'top.json').read_text())
    clusters = top['clusters']
    k = len(clusters)

    P = np.load(args.coords)
    leaf_arr = np.load(args.leaf)
    N = len(P)
    assert len(leaf_arr) == N, f'length mismatch: leaf={len(leaf_arr)}, P={N}'
    if args.rows == 'identity':
        row_to_idx = None
        print(f'Loaded coords3d {P.shape} (identity rows) in {time.time() - t0:.1f}s', flush=True)
    else:
        R = np.load(args.rows)
        assert len(R) == N, f'rows.npy ({len(R)}) != coords3d ({N})'
        row_to_idx = np.full(int(R.max()) + 1, -1, dtype=np.int32)
        row_to_idx[R] = np.arange(N, dtype=np.int32)
        print(f'Loaded coords3d {P.shape} and rows.npy (max={int(R.max()):,}) in {time.time() - t0:.1f}s', flush=True)

    # Read per-image cluster index and interior cell key from clusters/<id>.{json,bin}
    lab = np.full(N, 65535, dtype=np.uint16)
    cellkey = np.zeros(N, dtype=np.uint32)
    assigned = 0
    for ci, c in enumerate(clusters):
        meta = json.loads((W / c['interior']['meta']).read_text())
        n = meta['count']
        raw = (W / c['interior']['bin']).read_bytes()
        rows = np.frombuffer(raw, '<u4', n)
        didx = rows if row_to_idx is None else row_to_idx[rows]
        assert (didx >= 0).all() and (didx < N).all(), f'unmapped substrate row in cluster {c["id"]}'
        lab[didx] = ci
        for lf in meta['leaves']:
            cell = lf['cell']
            ck = (cell[0] << 16) | (cell[1] << 8) | cell[2]
            cellkey[didx[lf['start']:lf['start'] + lf['count']]] = ck
        assigned += n
    print(f'Read {assigned:,} rows across {k} clusters in {time.time() - t0:.1f}s', flush=True)

    sdir = AUX / 'shapes' / args.world
    sj = json.loads((sdir / 'shapes.json').read_text())['clusters']
    sb = np.fromfile(sdir / 'shapes.bin', 'u1').reshape(-1, 4)
    w2j = json.loads((sdir / 'wrap2.json').read_text())['clusters']
    w2b = np.fromfile(sdir / 'wrap2.bin', 'u1').reshape(-1, 4)

    wrap_faces, outside = build_wrap_faces(sj, sb, w2j, w2b)
    print(f'Built {len(wrap_faces):,} tight wrap outward faces ({wrap_faces.nbytes:,} bytes); shape cells outside filled wrap: {outside}', flush=True)

    sweep_stats = []
    if args.sweep:
        for G in (96, 112, 128):
            if G == args.grid:
                continue
            *_, st = build_grid_arrays(P, lab, cellkey, leaf_arr, sj, sb, G)
            sweep_stats.append(st)
            print(f'  sweep G={G}: {st}', flush=True)

    gxyz, gcnt, glabel, gleaf, gdest, vsrc, vleaf, stats = build_grid_arrays(P, lab, cellkey, leaf_arr, sj, sb, args.grid)
    sweep_stats.append(stats)
    sweep_stats.sort(key=lambda s: s['G'])
    print(f'Selected G={args.grid}: {stats}', flush=True)

    out = AUX / 'story' / args.world
    out.mkdir(parents=True, exist_ok=True)
    if args.grid > 256:
        gxyz.astype('<u2').tofile(out / 'grid-xyz.u16.bin')
    else:
        gxyz.astype('<u1').tofile(out / 'grid-xyz.u8.bin')
    gcnt.astype('<u4').tofile(out / 'grid-count.u32.bin')
    glabel.astype('<u2').tofile(out / 'grid-label.u16.bin')
    gleaf.astype('<u4').tofile(out / 'grid-leaf.u32.bin')
    gdest.astype('<u1').tofile(out / 'grid-dest.u8.bin')
    vsrc.astype('<u2').tofile(out / 'voxel-source.u16.bin')
    vleaf.astype('<u4').tofile(out / 'voxel-leaf.u32.bin')
    wrap_faces.tofile(out / 'wrap-faces.bin')

    meta = dict(
        world=args.world,
        datasetLabel=args.dataset_label,
        leafLabel=args.leaf_label,
        clusterSize=args.cluster_size,
        n=assigned,
        k=k,
        wrapFaces=int(len(wrap_faces)),
        wrapPad=1,
        outsideShapeCells=outside,
        **stats,
        sweep=sweep_stats,
    )
    (out / 'meta.json').write_text(json.dumps(meta, indent=2))
    print(f'Wrote story sidecar to {out} in {time.time() - t0:.1f}s', flush=True)


if __name__ == '__main__':
    main()
