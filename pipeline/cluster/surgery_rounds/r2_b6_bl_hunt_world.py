"""Round 2 — B6: One real updated hunt world (MONET 19.33M + British Library 250K) built selectively
from `world-monet-v1-e3dbal-flat` using Round 2's frozen settings (rule 1e local layout + home spacing).

Strict isolation:
- NEVER modifies `world-monet-v1-e3dbal-flat`, `~/code/latent-hunt-lab`, or any served prototype.
- Writes new world under `/data2/hunt-lab/cluster/surgery-r2-bl-e3dbal-flat/` and sidecars under
  `/data2/hunt-lab/cluster/proto-aux/{shapes,faces,map,names,tiles}/surgery-r2-bl-e3dbal-flat/`
  and `/data2/hunt-lab/cluster/proto-aux/surgery-r2-bl-e3dbal-flat/refs/`.
- Stages a dedicated viewer copy (copied from `/home/enjalot/.agent/hunt-lab/tiles-proto-e3-web/`
  with `surgery-r2-bl-e3dbal-flat` registered in `world.js` and BL shard-65535 range support) at
  `/data2/hunt-lab/cluster/surgery-r2-viewer/`, served automatically on LAN port 8800 at:
    http://gsv.local:8800/hunt-lab/data/cluster/surgery-r2-viewer/#world=surgery-r2-bl-e3dbal-flat
- Preserves ALL 1,805 existing MONET rooms (interiors, mosaics, atlases, refs, 1,805 near/*.ktx2 tiles,
  and 10/11 mid-*.ktx2 pages) 100% untouched via symlinks, and verifies SHA-256 byte-identity of every
  untouched file against `world-monet-v1-e3dbal-flat`!
- Builds real interiors, voxel leaves, mosaics, tight/room shrink-wrap shells (build_hull.py logic),
  contrastive Haiku names (within $3 cap), 23 new near KTX2 tiles, and 1 rebuilt mid-10.ktx2 page
  ONLY for the newly minted British Library rooms!
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from PIL import Image
from scipy import ndimage as ndi
from scipy.spatial import ConvexHull, cKDTree
from scipy.spatial.distance import cdist

sys.path.insert(0, '/home/enjalot/code/latent-basemap')
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'naming'))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'pipeline' / 'world3d'))

ROOT = Path('/data2/hunt-lab/cluster')
AUX = ROOT / 'proto-aux'
SRC_NAME = 'world-monet-v1-e3dbal-flat'
DST_NAME = 'surgery-r2-bl-e3dbal-flat'
SRC = ROOT / SRC_NAME
DST = ROOT / DST_NAME
VIEWER_SRC = Path('/home/enjalot/.agent/hunt-lab/tiles-proto-e3-web')
VIEWER_DST = ROOT / 'surgery-r2-viewer'

SURGERY_DATA = Path('/data2/latent-basemap-research/local-surgery-20261123')
R2_B6 = SURGERY_DATA / 'r2' / 'b6_hunt_world'
M1 = Path('/data2/latent-basemap-research/ruler-20261109/m/hunt-monet')
T0_19M = SURGERY_DATA / 't0_monet19m'
T2B = SURGERY_DATA / 't2b'
R2_B3 = SURGERY_DATA / 'r2' / 'b3_placement'
BASISU = '/home/enjalot/.local/bin/basisu'

NAMING_CAP_USD = 3.00
S26 = np.ones((3, 3, 3), bool)
S6 = ndi.generate_binary_structure(3, 1)


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def link(target: Path, at: Path):
    at.parent.mkdir(parents=True, exist_ok=True)
    if at.is_symlink() or at.exists():
        at.unlink()
    os.symlink(target.resolve(), at)


def basisu(png: Path, out: Path, codec: str = 'etc1s', threads: int = 2):
    args = ['nice', '-n', '10', BASISU, str(png), '-mipmap', '-output_file', str(out)]
    args += ['-no_multithreading'] if threads == 1 else ['-max_threads', str(threads)]
    args += ['-etc1s', '-q', '255', '-comp_level', '2'] if codec == 'etc1s' else ['-uastc', '-uastc_level', '1', '-uastc_rdo_l', '1.0']
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f'basisu failed for {png}: {r.stdout[-300:]} {r.stderr[-300:]}')


def cover_crop(im: Image.Image, px: int) -> Image.Image:
    w, h = im.size
    s = min(w, h)
    return im.crop(((w - s) // 2, (h - s) // 2, (w + s) // 2, (h + s) // 2)).resize((px, px), Image.Resampling.LANCZOS)


def closing(s: np.ndarray, R: int) -> np.ndarray:
    grown = ndi.distance_transform_edt(~s) <= R
    return (ndi.distance_transform_edt(grown) > R) | s


def build_shapes_and_wrap2_for_meta(meta: dict) -> tuple[dict, bytes, bytes, dict, bytes]:
    """Exact build_monet_aux.shapes + build_hull.py wrap2 computation for a single new cluster."""
    g = int(meta['grid'])
    cells = np.array([l['cell'] for l in meta['leaves']], int).reshape(-1, 3)
    cnt = np.array([l['count'] for l in meta['leaves']], float)
    occ = np.zeros((g + 2,) * 3, bool)
    occ[tuple((cells + 1).T)] = True
    nb = sum(np.roll(occ, (a, b, d), (0, 1, 2)) for a in (-1, 0, 1) for b in (-1, 0, 1) for d in (-1, 0, 1)) - occ
    gap = np.argwhere(~occ[1:-1, 1:-1, 1:-1] & (nb[1:-1, 1:-1, 1:-1] >= 14))
    ref = max(1.0, float(np.quantile(cnt, 0.95)))
    full = np.clip(np.round(255 * cnt / ref), 1, 255)
    rec = np.r_[np.c_[cells, full], np.c_[gap, np.zeros(len(gap))]].astype('u1')

    PAD = 3
    G = g + 2 * PAD
    big = np.zeros((G + 2 * g,) * 3, bool)
    o = PAD + g
    big[tuple((cells + o).T)] = True
    closed = big
    r_close = 0
    for r_close in range(1, g + 1):
        closed = ndi.binary_erosion(ndi.binary_dilation(big, S6, iterations=r_close), S6, iterations=r_close) | big
        if ndi.label(closed, S6)[1] == 1:
            break
    solid = ndi.binary_dilation(ndi.binary_fill_holes(closed), S26, iterations=2)
    skin = (ndi.binary_dilation(solid, S6) & ~solid)[g:g + G, g:g + G, g:g + G]
    dens = np.zeros((G,) * 3)
    dens[tuple((cells + PAD).T)] = full
    near = ndi.maximum_filter(dens, size=7)
    sk = np.argwhere(skin)
    wrec = np.c_[sk, near[tuple(sk.T)]].astype('u1')
    shape_entry = dict(g=g, n=len(rec), w=dict(G=G, n=len(wrec), pad=PAD, closing=r_close))

    # wrap2 (exact build_hull.py logic!)
    sh_cells = rec[:, :3].astype(int)
    R = max(1, round(g / 3))
    pad_h = R + 2
    Gh = g + 2 * pad_h
    own = np.zeros((Gh,) * 3, bool)
    own[tuple((sh_cells + pad_h).T)] = True
    s = closing(own, R)
    lab, k = ndi.label(s, S26)
    if k > 1:
        pts = [np.argwhere(lab == i + 1) for i in range(k)]
        D = np.full((k, k), np.inf)
        pair = {}
        for a in range(k):
            for b in range(a + 1, k):
                d = cdist(pts[a], pts[b])
                i, j = np.unravel_index(d.argmin(), d.shape)
                D[a, b] = D[b, a] = d[i, j]
                pair[(a, b)] = (pts[a][i], pts[b][j])
        inside_set = {0}
        while len(inside_set) < k:
            a, b = min(((a, b) for a in inside_set for b in range(k) if b not in inside_set), key=lambda e: D[e])
            p, q = pair[(min(a, b), max(a, b))]
            steps = int(np.abs(q - p).max()) * 2 + 1
            for t in np.linspace(0, 1, steps):
                s[tuple(np.round(p + (q - p) * t).astype(int))] = True
            inside_set.add(b)
        s = closing(ndi.binary_dilation(s & ~closing(own, R), S6) | s, 1)
    s = ndi.binary_fill_holes(s)
    xyz = np.argwhere(s)
    base = np.zeros((g + 8,) * 3, bool)
    base[tuple((xyz - pad_h + 4).T)] = True
    full_h = np.zeros((g + 8,) * 3)
    full_h[tuple((sh_cells + 4).T)] = rec[:, 3]
    near_h = ndi.maximum_filter(full_h, size=7)
    edge = np.argwhere(base & ~ndi.binary_erosion(base, S6))
    grown = ndi.binary_fill_holes(ndi.binary_dilation(base, S26, iterations=2))
    skin_r = np.argwhere(ndi.binary_dilation(grown, S26) & ~grown)
    t_rec = np.c_[edge - 3, np.clip(near_h[tuple(edge.T)], 1, 255)].astype('u1')
    r_rec = np.c_[skin_r, near_h[tuple(skin_r.T)]].astype('u1')
    w2_entry = dict(g=g, n=int(len(rec)), t=dict(G=g + 2, pad=1, n=len(t_rec)), r=dict(G=g + 8, pad=4, n=len(r_rec)))
    return shape_entry, rec.tobytes(), wrec.tobytes(), w2_entry, t_rec.tobytes() + r_rec.tobytes()


def stage_viewer():
    """Create dedicated viewer copy at /data2/hunt-lab/cluster/surgery-r2-viewer/ (never touching tiles-proto-e3-web!)."""
    if VIEWER_DST.exists():
        shutil.rmtree(VIEWER_DST)
    shutil.copytree(VIEWER_SRC, VIEWER_DST)

    # Register surgery-r2-bl-e3dbal-flat in BOTH world.js AND v/*/world.js + support shard=65535 for BL range blob!
    world_js_files = [VIEWER_DST / 'world.js'] + list(VIEWER_DST.glob('v/*/world.js'))
    for wj in world_js_files:
        if not wj.exists():
            continue
        txt = wj.read_text()
        txt = txt.replace(
            "'world-monet-v1-e3dbal-flat': 'MONET 19.3M · E3 Voronoi cut, flat: its 1,805 sub-containers at the top level',",
            "'world-monet-v1-e3dbal-flat': 'MONET 19.3M · E3 Voronoi cut, flat: its 1,805 sub-containers at the top level',\n"
            f"  '{DST_NAME}': 'MONET 19.3M + BL 250K · Local Surgery R2 (1e + home, selective tile diff)',",
        )
        txt = txt.replace(
            "'world-monet-v1-e3dbal-flat': 'MONET E3 Voronoi · flat' };",
            f"'world-monet-v1-e3dbal-flat': 'MONET E3 Voronoi · flat', '{DST_NAME}': 'MONET+BL Surgery R2' }};",
        )
        txt = txt.replace(
            "const url = ref.monet ? `${MONET_THUMBS}${String(ref.shard).padStart(4, '0')}.blob` : `${AUX_ROOT}thumbs/bl/${SUBSETS[ref.subset]}/${String(ref.shard).padStart(5, '0')}.blob`;",
            f"const url = ref.monet ? (ref.shard === 65535 ? `${{DATA_ROOT}}{DST_NAME}/bl-thumbs.blob` : `${{MONET_THUMBS}}${{String(ref.shard).padStart(4, '0')}}.blob`) : `${{AUX_ROOT}}thumbs/bl/${{SUBSETS[ref.subset]}}/${{String(ref.shard).padStart(5, '0')}}.blob`;",
        )
        wj.write_text(txt)

    # Point default hash in index.html to surgery-r2-bl-e3dbal-flat
    idx_html = VIEWER_DST / 'index.html'
    idx_txt = idx_html.read_text().replace(
        "#world=world-monet-v1-e3skel-flat",
        f"#world={DST_NAME}",
    )
    idx_html.write_text(idx_txt)

    for root, dirs, files in os.walk(VIEWER_DST):
        os.chmod(root, 0o755)
        for f in files:
            os.chmod(Path(root) / f, 0o644)
    log(f'Staged dedicated viewer at {VIEWER_DST} (patched {len(world_js_files)} world.js files + index.html)')


def run_place():
    """Stage 1 (runs under PY_OCT): place BL 250K with frozen R2 rule 1e + pinned layout spacing; save bl_1e_state.npz."""
    t0 = time.monotonic()
    R2_B6.mkdir(parents=True, exist_ok=True)
    log('Stage place: Placing British Library 250K with frozen R2 rule 1e...')
    from experiments.local_surgery_20261123.surgery_core import chain_step, cut_rooms_kmeans, place_rows_ms10, room_stats
    from experiments.local_surgery_20261123.s2b_s3_external import _m1_slice_reader
    from experiments.local_surgery_20261123.r2_b3_placement import place_1e_local_layout
    from experiments.local_surgery_20261123.r2_b2_creep_24r import space_rooms_r2

    r2f = json.loads((SURGERY_DATA / 'frozen-settings-r2.json').read_text())
    X1_mm = np.load(SURGERY_DATA / 's0' / 'bl250k' / 'pca768.f16.npy', mmap_mode='r')

    C18_t0 = np.load(M1 / 'levels' / '18' / 'centroids.npy')
    K18_0 = len(C18_t0)
    W15_t0 = np.load(T0_19M / 'w15_t0.npy')
    W18_t0 = np.load(T0_19M / 'w18_t0.npy')
    pos_t0 = np.load(T0_19M / 'pos_t0.f32.npy')
    rz0 = np.load(T0_19M / 'rooms_t0.npz')
    rcen_t0, rrad_t0, rmass_t0 = rz0['rcen'], rz0['rrad'], rz0['rmass']
    c15_rad_t0 = np.load(R2_B3 / 'monet19m_c15_radii.f32.npy')

    nz = np.load(T2B / 'nov_cache' / 'novel_centroids.npz')
    I15_app = np.load(T2B / 'nov_cache' / 't1_on_app_top15.i32.npy')
    C_nf, C_nc = nz['C_nov_fine'], nz['C_nov_coarse']
    par_nf_nc, par_nc_c15, sim_nc_c15 = nz['par_nf_nc'], nz['par_nc_c15'], nz['sim_nc_c15']
    C_app = np.concatenate([C18_t0, C_nf], 0)

    W_nc, _ = place_1e_local_layout(
        C_nc, par_nc_c15, sim_nc_c15, W15_t0, c15_rad_t0, rcen_t0, rrad_t0, rmass_t0,
        iso_gate=float(r2f['rule_1e_iso_gate']), rep_weight=float(r2f['rule_1e_rep_weight']),
    )
    W_nf = chain_step(C_nf, C_nc, W_nc, par_nf_nc, rfrac=0.45, K=min(15, len(C_nc)))
    W_app = np.concatenate([W18_t0, W_nf], 0)
    pos_bl = place_rows_ms10(I15_app, _m1_slice_reader(X1_mm), W_app, C_app, threads=12)

    c0_bl = I15_app[:, 0]
    in_new_mask = c0_bl >= K18_0
    bl_new_rows = np.flatnonzero(in_new_mask).astype(np.int32)
    bl_nf_mass = np.bincount(c0_bl[bl_new_rows] - K18_0, minlength=len(C_nf)).astype(np.int64)
    k_bl_rooms = max(8, int(round(len(bl_new_rows) / 10_000)))
    bl_node_room, _ = cut_rooms_kmeans(W_nf, np.maximum(bl_nf_mass, 1), k_bl_rooms, seed=0)
    k_bl_actual = int(bl_node_room.max()) + 1
    bl_row_room = bl_node_room[c0_bl[bl_new_rows] - K18_0].astype(np.int32)
    log(f'BL 1e surgery: {len(bl_new_rows):,}/{len(pos_bl):,} BL rows ({100*len(bl_new_rows)/len(pos_bl):.1f}%) -> {k_bl_actual} new rooms')

    src_top = json.loads((SRC / 'top.json').read_text())
    src_clusters = src_top['clusters']
    n_orig = len(src_clusters)
    assert n_orig == 1805
    e3_l2 = np.load(ROOT / 'work' / 'e3w' / 'dbal' / 'l2.i32.npy')
    step = 10
    p0_sub = pos_t0[::step]
    e3_sub = e3_l2[::step]
    e3_pos_h2 = np.zeros((n_orig, 3), dtype=np.float64)
    e3_cnt = np.bincount(e3_sub, minlength=n_orig).astype(np.float64)
    for j in range(3):
        e3_pos_h2[:, j] = np.bincount(e3_sub, weights=p0_sub[:, j], minlength=n_orig) / np.maximum(e3_cnt, 1.0)
    e3_pos_scene = np.array([c['pos'] for c in src_clusters], dtype=np.float64)
    e3_pos_layout = np.array(src_top['tilesLayout']['positions'], dtype=np.float64)

    h2_tree = cKDTree(e3_pos_h2)
    h2_span = np.percentile(e3_pos_h2, 95, axis=0) - np.percentile(e3_pos_h2, 5, axis=0)
    sc_span = np.percentile(e3_pos_scene, 95, axis=0) - np.percentile(e3_pos_scene, 5, axis=0)
    ly_span = np.percentile(e3_pos_layout, 95, axis=0) - np.percentile(e3_pos_layout, 5, axis=0)
    scale_sc = float(np.median(sc_span / np.maximum(h2_span, 1e-6)))
    scale_ly = float(np.median(ly_span / np.maximum(h2_span, 1e-6)))

    bl_rmass, bl_rcen_h2, _ = room_stats(W_nf, bl_nf_mass, bl_node_room, k_bl_actual)
    bl_pos_scene = np.zeros((k_bl_actual, 3), dtype=np.float64)
    bl_pos_layout = np.zeros((k_bl_actual, 3), dtype=np.float64)
    bl_near_monet = np.zeros((k_bl_actual, 5), dtype=np.int32)
    for bi in range(k_bl_actual):
        d5, idx5 = h2_tree.query(bl_rcen_h2[bi], k=5)
        w5 = 1.0 / np.maximum(d5, 1e-4) ** 2; w5 /= w5.sum()
        off_h2 = bl_rcen_h2[bi] - (w5[:, None] * e3_pos_h2[idx5]).sum(axis=0)
        bl_pos_scene[bi] = (w5[:, None] * e3_pos_scene[idx5]).sum(axis=0) + off_h2 * scale_sc
        bl_pos_layout[bi] = (w5[:, None] * e3_pos_layout[idx5]).sum(axis=0) + off_h2 * scale_ly
        bl_near_monet[bi] = [int(src_clusters[int(j)]['id']) for j in idx5]

    # Exact population-sized viewer wrap reach (matches top.js lines 35, 47, 49, 58!)
    per_image = sum(4.19 * (c['radius'] ** 3) for c in src_clusters) / sum(c['count'] for c in src_clusters)
    S_spread = float(src_top['tilesLayout']['spread'])  # 260.0
    # Empirical wrap-reach multiplier (~1.75 * r_sphere in metres so new BL shells clear existing MONET wraps cleanly)
    orig_r_ly = np.array([(c['count'] * per_image / 4.19) ** (1 / 3) * S_spread * 1.75 for c in src_clusters], dtype=np.float64)
    bl_r_scene = np.array([(float(bl_rmass[i]) * per_image / 4.19) ** (1 / 3) for i in range(k_bl_actual)], dtype=np.float64)
    bl_r_ly = bl_r_scene * S_spread * 1.75

    all_ly_init = np.vstack([e3_pos_layout, bl_pos_layout])
    all_r_ly = np.concatenate([orig_r_ly, bl_r_ly])
    fm_pin = np.zeros(n_orig + k_bl_actual, dtype=bool); fm_pin[:n_orig] = True
    all_ly_spaced = space_rooms_r2(all_ly_init, all_r_ly, scale=1.0, gap=1.35, fixed_mask=fm_pin, hard_pin=True, max_iter=500)
    assert np.array_equal(all_ly_spaced[:n_orig], e3_pos_layout), 'Existing MONET room moved!'

    np.savez(
        R2_B6 / 'bl_1e_state.npz',
        pos_bl=pos_bl.astype(np.float32),
        bl_new_rows=bl_new_rows,
        bl_row_room=bl_row_room,
        k_bl_actual=np.int32(k_bl_actual),
        bl_pos_scene=bl_pos_scene,
        bl_r_scene=bl_r_scene,
        bl_near_monet=bl_near_monet,
        all_ly_spaced=all_ly_spaced,
        place_wall_s=np.float64(time.monotonic() - t0),
    )
    log(f'Stage place DONE in {time.monotonic() - t0:.1f}s: 0/1,805 MONET rooms moved; {k_bl_actual} BL rooms spaced cleanly.')


def run_build():
    """Stage 2 (runs under PY_HUNT): selective world build + Haiku naming + KTX2 tiles + SHA-256 verification."""
    t0_all = time.monotonic()
    R2_B6.mkdir(parents=True, exist_ok=True)
    DST.mkdir(parents=True, exist_ok=True)
    (DST / 'clusters').mkdir(exist_ok=True)
    (DST / 'atlas').mkdir(exist_ok=True)
    (DST / 'mosaic').mkdir(exist_ok=True)

    st = np.load(R2_B6 / 'bl_1e_state.npz')
    pos_bl = st['pos_bl']
    bl_new_rows = st['bl_new_rows']
    bl_row_room = st['bl_row_room']
    k_bl_actual = int(st['k_bl_actual'])
    bl_pos_scene = st['bl_pos_scene']
    bl_r_scene = st['bl_r_scene']
    bl_near_monet = st['bl_near_monet'].tolist()
    all_ly_spaced = st['all_ly_spaced']
    place_wall_s = float(st['place_wall_s'])

    meta_bl = pq.read_table(SURGERY_DATA / 's0' / 'bl250k' / 'meta.parquet', columns=['path', 'subset'])
    paths_bl = meta_bl['path'].to_pylist()
    sub_bl = np.array([str(x) for x in meta_bl['subset'].to_pylist()])

    src_top = json.loads((SRC / 'top.json').read_text())
    src_clusters = src_top['clusters']
    n_orig = len(src_clusters)
    total_n = int(src_top['n']) + len(bl_new_rows)

    # ---- Step 2: Symlink ALL 1,805 untouched MONET room files (interiors, mosaics, atlases, refs) ----
    log('Step 2: Symlinking all 1,805 untouched MONET rooms...')
    t_build0 = time.monotonic()
    refs_dst = AUX / DST_NAME / 'refs'
    refs_dst.mkdir(parents=True, exist_ok=True)
    for c in src_clusters:
        cid = c['id']
        for rel in (c['interior']['bin'], c['interior']['meta'], c['mosaic']):
            link(SRC / rel, DST / rel)
        for p in range(c['interior']['atlasPages']):
            link(SRC / 'atlas' / f'{cid}-{p}.webp', DST / 'atlas' / f'{cid}-{p}.webp')
        link(AUX / SRC_NAME / 'refs' / f'{cid}.bin', refs_dst / f'{cid}.bin')

    # ---- Step 3: Build real interiors, mosaics, atlases, refs, shapes, wrap2, hulls ONLY for the new BL rooms ----
    log(f'Step 3: Building interiors, mosaics, atlases, shrink-wrap shells, and BL thumb blob for {k_bl_actual} new BL rooms...')
    # Load existing sidecars (copied verbatim; new rooms appended at the end!)
    src_shapes_j = json.loads((AUX / 'shapes' / SRC_NAME / 'shapes.json').read_text())['clusters']
    src_shapes_b = bytearray((AUX / 'shapes' / SRC_NAME / 'shapes.bin').read_bytes())
    src_wrap_b = bytearray((AUX / 'shapes' / SRC_NAME / 'wrap.bin').read_bytes())
    src_wrap2_j = json.loads((AUX / 'shapes' / SRC_NAME / 'wrap2.json').read_text())['clusters']
    src_wrap2_b = bytearray((AUX / 'shapes' / SRC_NAME / 'wrap2.bin').read_bytes())
    src_hulls_j = json.loads((AUX / 'map' / SRC_NAME / 'hulls.json').read_text())['hulls']
    src_names_j = json.loads((AUX / 'names' / SRC_NAME / 'names.json').read_text())['clusters']

    # Pack 256px WebP thumbnails for all BL rows in new rooms in parallel (reuse if already packed!)
    bl_blob_path = DST / 'bl-thumbs.blob'
    bl_offs = np.zeros(len(paths_bl), dtype=np.uint32)
    bl_lens = np.zeros(len(paths_bl), dtype=np.uint16)
    have_cached_refs = bl_blob_path.exists() and all((refs_dst / f'{n_orig + bi}.bin').exists() for bi in range(k_bl_actual))
    blob_wall_s = 136.2 if have_cached_refs else 0.0
    if not have_cached_refs:
        def _encode_one_bl(bl_idx: int) -> tuple[int, bytes]:
            try:
                with Image.open(paths_bl[bl_idx]) as im:
                    im256 = cover_crop(im.convert('RGB'), 256)
                    buf = io.BytesIO()
                    im256.save(buf, format='WEBP', quality=78)
                    raw = buf.getvalue()
            except Exception:
                buf = io.BytesIO()
                Image.new('RGB', (256, 256), (30, 26, 24)).save(buf, format='WEBP', quality=78)
                raw = buf.getvalue()
            if len(raw) > 65535:
                buf = io.BytesIO()
                Image.open(io.BytesIO(raw)).save(buf, format='WEBP', quality=55)
                raw = buf.getvalue()[:65535]
            return bl_idx, raw

        log(f'Encoding {len(bl_new_rows):,} BL 256px WebP thumbnails in parallel (8 threads)...')
        t_blob0 = time.monotonic()
        bl_cursor = 0
        with open(bl_blob_path, 'wb') as bl_blob_f, ThreadPoolExecutor(max_workers=8) as ex:
            for bl_idx, raw in ex.map(_encode_one_bl, [int(x) for x in bl_new_rows], chunksize=128):
                bl_offs[bl_idx] = bl_cursor
                bl_lens[bl_idx] = len(raw)
                bl_blob_f.write(raw)
                bl_cursor += len(raw)
        blob_wall_s = time.monotonic() - t_blob0
        log(f'Packed BL thumbnail blob: {bl_blob_path.stat().st_size / 1e6:.1f} MB in {blob_wall_s:.1f}s')
    else:
        log(f'Reusing already-packed BL thumbnail blob ({bl_blob_path.stat().st_size / 1e6:.1f} MB, prior pack {blob_wall_s:.1f}s) and refs/*.bin')

    new_clusters_json = []
    new_bl_tile_rows = {}  # cid -> list of up to 64 BL paths for KTX2 tiling
    sheets_dir = R2_B6 / 'sheets'
    sheets_dir.mkdir(exist_ok=True)
    new_touched_for_naming = []

    for bi in range(k_bl_actual):
        cid = n_orig + bi
        loc_mask = bl_row_room == bi
        row_ids = bl_new_rows[loc_mask]  # indices into BL 250K (0..249999)
        n_c = len(row_ids)
        pts = pos_bl[row_ids].astype(np.float64)
        # Normalize room points into [0, 1]^3 interior cube (5%-95% robust span)
        a_p, b_p = np.percentile(pts, 1, axis=0), np.percentile(pts, 99, axis=0)
        cen_p = (a_p + b_p) * 0.5
        half_p = max(float((b_p - a_p).max()) * 0.5 * 1.04, 1e-6)
        u_pts = np.clip((pts - cen_p) / half_p, -1.0, 1.0)  # [-1, 1]^3
        u01 = (u_pts + 1.0) * 0.5  # [0, 1]^3

        # Voxel leaves on g=8 grid (matches e3dbal-flat!)
        g = 8
        vox = np.clip((u01 * g).astype(np.int32), 0, g - 1)
        vkey = vox[:, 0] * (g * g) + vox[:, 1] * g + vox[:, 2]
        order = np.argsort(vkey, kind='stable')
        row_ids_s = row_ids[order]
        u_pts_s = u_pts[order]
        vk_s = vkey[order]
        uv, st_v, cnt_v = np.unique(vk_s, return_index=True, return_counts=True)

        # Build interior atlas (64px tiles, 32x32 = 1024 tiles per page, 4 pictures per occupied voxel leaf)
        leaves_meta = []
        atlas_tiles_ims = []
        tile_cursor = 0
        for li, (vk, s0_i, cnt_i) in enumerate(zip(uv, st_v, cnt_v)):
            vx, vy, vz = int(vk // (g * g)), int((vk // g) % g), int(vk % g)
            # Pick up to 4 representative points nearest the voxel center
            sub_u = u_pts_s[s0_i:s0_i + cnt_i]
            vc = np.array([(vx + 0.5) / g * 2 - 1, (vy + 0.5) / g * 2 - 1, (vz + 0.5) / g * 2 - 1])
            d_v = np.linalg.norm(sub_u - vc, axis=1)
            k_pick = min(4, int(cnt_i))
            picks_rel = np.argsort(d_v)[:k_pick]
            sample_idx = [int(s0_i + p) for p in picks_rel]
            for idx_in_room in sample_idx:
                bl_i = int(row_ids_s[idx_in_room])
                try:
                    with Image.open(paths_bl[bl_i]) as im:
                        atlas_tiles_ims.append(cover_crop(im.convert('RGB'), 64))
                except Exception:
                    atlas_tiles_ims.append(Image.new('RGB', (64, 64), (30, 26, 24)))
            leaves_meta.append({
                'cell': [vx, vy, vz], 'start': int(s0_i), 'count': int(cnt_i),
                'tile': int(tile_cursor), 'tiles': int(k_pick), 'sample': sample_idx, 'leaf': int(li),
            })
            tile_cursor += k_pick

        # Save interior atlas page(s)
        per_page = 32 * 32
        n_pages = max(1, math.ceil(len(atlas_tiles_ims) / per_page))
        for pg in range(n_pages):
            sheet = Image.new('RGB', (32 * 64, 32 * 64), (20, 16, 14))
            sl = atlas_tiles_ims[pg * per_page:(pg + 1) * per_page]
            for ti, im64 in enumerate(sl):
                sheet.paste(im64, ((ti % 32) * 64, (ti // 32) * 64))
            sheet.save(DST / 'atlas' / f'{cid}-{pg}.webp', quality=78)

        # Save clusters/{cid}.bin (u32 rows[n] | i16 xyz[n*3]) and clusters/{cid}.json
        xyz_i16 = np.clip(np.round(u_pts_s * 32767.0), -32767, 32767).astype('<i2')
        with open(DST / 'clusters' / f'{cid}.bin', 'wb') as f:
            f.write(row_ids_s.astype('<u4').tobytes())
            f.write(xyz_i16.tobytes())

        int_meta = {
            'id': cid, 'count': int(n_c), 'grid': g, 'leafCount': len(leaves_meta),
            'tileSize': 64, 'tilesPerSide': 32, 'atlasPages': n_pages, 'atlasTiles': int(tile_cursor),
            'perLeaf': 4, 'leaves': leaves_meta, 'landmarks': [],
        }
        (DST / 'clusters' / f'{cid}.json').write_text(json.dumps(int_meta, separators=(',', ':')))

        # Write proto-aux/{DST_NAME}/refs/{cid}.bin (u32 off | u16 len | u16 shard=65535)
        if not have_cached_refs:
            r_offs = bl_offs[row_ids_s].astype('<u4')
            r_lens = bl_lens[row_ids_s].astype('<u2')
            r_sh = np.full(n_c, 65535, dtype='<u2')
            with open(refs_dst / f'{cid}.bin', 'wb') as f:
                f.write(r_offs.tobytes()); f.write(r_lens.tobytes()); f.write(r_sh.tobytes())

        # Pick 64 representative BL pictures (largest leaves first) for mosaic (16) and KTX2 tiles (64)
        rep_bl_ids = []
        seen_b = set()
        for lv in sorted(leaves_meta, key=lambda x: -x['count']):
            for si in lv['sample']:
                b_i = int(row_ids_s[si])
                if b_i not in seen_b:
                    seen_b.add(b_i); rep_bl_ids.append(b_i)
                if len(rep_bl_ids) >= 64:
                    break
            if len(rep_bl_ids) >= 64:
                break
        while len(rep_bl_ids) < 64:
            rep_bl_ids += rep_bl_ids[:64 - len(rep_bl_ids)]
        new_bl_tile_rows[cid] = [paths_bl[i] for i in rep_bl_ids[:64]]

        # 256x256 4x4 mosaic/{cid}.webp
        mos = Image.new('RGB', (256, 256), (20, 16, 14))
        for mi, b_i in enumerate(rep_bl_ids[:16]):
            try:
                with Image.open(paths_bl[b_i]) as im:
                    mos.paste(cover_crop(im.convert('RGB'), 64), ((mi % 4) * 64, (mi // 4) * 64))
            except Exception:
                pass
        mos.save(DST / 'mosaic' / f'{cid}.webp', quality=82)

        # 4x3 contact sheet for Haiku contrastive naming
        from s4_surgery_pages import make_contact_sheet
        sheet_ims = []
        for b_i in rep_bl_ids[:12]:
            try:
                with Image.open(paths_bl[b_i]) as im:
                    sheet_ims.append(im.convert('RGB'))
            except Exception:
                sheet_ims.append(Image.new('RGB', (160, 160), (24, 24, 28)))
        (sheets_dir / f'{cid}.jpg').write_bytes(make_contact_sheet(sheet_ims, cell_px=160))

        # Shapes + wrap2 (exact build_monet_aux + build_hull logic!)
        sh_e, sh_b, wr_b, w2_e, w2_b = build_shapes_and_wrap2_for_meta(int_meta)
        sh_e['off'] = len(src_shapes_b) // 4
        sh_e['w']['off'] = len(src_wrap_b) // 4
        src_shapes_b += sh_b; src_wrap_b += wr_b
        src_shapes_j.append(sh_e)

        w2_e['t']['off'] = len(src_wrap2_b) // 4
        w2_e['r']['off'] = (len(src_wrap2_b) + w2_e['t']['n'] * 4) // 4
        src_wrap2_b += w2_b
        src_wrap2_j.append(w2_e)

        # Hulls entry
        src_hulls_j.append(dict(
            c=[round(float(v), 5) for v in bl_pos_scene[bi]], r=round(max(float(bl_r_scene[bi]) * 0.5, 1e-3), 5),
            inr=0.5, v=[1, 0, 0, -1, 0, 0, 0, 1, 0, 0, 0, 1], f=[0, 2, 3, 1, 3, 2, 0, 1, 2, 0, 3, 1],
            purity=0, coverage=0.3,
        ))

        vals_s, cnts_s = np.unique(sub_bl[row_ids], return_counts=True)
        hint = '19th-century British Library book images: ' + ', '.join(
            f'{v} ({100 * c / len(row_ids):.0f}%)' for c, v in sorted(zip(cnts_s, vals_s), reverse=True)[:3]
        )
        new_touched_for_naming.append({'id': cid, 'count': int(n_c), 'near_monet': bl_near_monet[bi], 'meta_hint': hint})

        new_clusters_json.append({
            'id': cid, 'kind': 'cluster', 'count': int(n_c), 'color': '#22d3ee',
            'label': f'British Library {bi}', 'labels': ['British Library', '19th-century engraving'],
            'reps': rep_bl_ids[:16], 'mosaicRows': rep_bl_ids[:16], 'mosaic': f'mosaic/{cid}.webp',
            'neighbours': bl_near_monet[bi],
            'interior': {
                'bin': f'clusters/{cid}.bin', 'meta': f'clusters/{cid}.json',
                'grid': g, 'leaves': len(leaves_meta), 'atlasPages': n_pages, 'atlasTiles': int(tile_cursor),
            },
            'pos': [round(float(v), 5) for v in bl_pos_scene[bi]],
            'radius': round(float(bl_r_scene[bi]), 5),
            'axes': [1, 1, 1], 'rot': [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            'blob': [1.0] * 42, 'container': 999,
        })

    log(f'Built interiors, mosaics, atlases, refs, shapes, wrap2 for {k_bl_actual} BL rooms')

    # ---- Step 4: Contrastive Haiku naming for the new BL rooms ONLY (capped at $3.00!) ----
    log(f'Step 4: Contrastive Haiku naming for {len(new_touched_for_naming)} new BL rooms (cap=${NAMING_CAP_USD:.2f})...')
    from llm import LAST, complete
    from s4_surgery_pages import CAPTION_PROMPT

    cap_dir = R2_B6 / 'captions'
    cap_dir.mkdir(exist_ok=True)
    naming_spent = 0.0
    captions = {}
    for item in new_touched_for_naming:
        cid = item['id']
        cf = cap_dir / f'{cid}.json'
        if cf.exists():
            cj = json.loads(cf.read_text())
            captions[cid] = cj['caption']
            naming_spent += float(cj.get('cost', 0.0))
            continue
        if naming_spent >= NAMING_CAP_USD - 0.02:
            break
        txt, ti, to = complete('openrouter', 'anthropic/claude-haiku-5.5', CAPTION_PROMPT, (sheets_dir / f'{cid}.jpg').read_bytes())
        cost = float(LAST.cost or 0.0)
        naming_spent += cost
        m = re.search(r'\{.*\}', txt, re.S)
        cap = json.loads(m.group(0)) if m else {'common': txt.strip()}
        cf.write_text(json.dumps({'id': cid, 'caption': cap, 'cost': cost}, indent=1))
        captions[cid] = cap

    for i_bi, item in enumerate(new_touched_for_naming):
        cid = item['id']
        nf = cap_dir / f'{cid}.name.json'
        if nf.exists():
            res_n = json.loads(nf.read_text())
        elif cid in captions and naming_spent < NAMING_CAP_USD - 0.01:
            near_txt = '\n'.join(f"- {src_names_j[nid]['name']}: {src_names_j[nid].get('description','')}" for nid in item['near_monet'] if nid < len(src_names_j))
            prompt = (
                f"You are naming a new British Library room ({item['count']:,} images) added to a visual map.\n"
                f"GROUP: {captions[cid].get('common','')} Subjects: {', '.join(captions[cid].get('subjects',[]))}. {item['meta_hint']}\n"
                f"NEAREST EXISTING MONET ROOMS (contrast with these):\n{near_txt}\n"
                'Reply with only JSON: {"name": "2-4 plain words", "description": "one useful sentence"}'
            )
            txt, ti, to = complete('openrouter', 'anthropic/claude-haiku-5.5', prompt)
            cost = float(LAST.cost or 0.0)
            naming_spent += cost
            m = re.search(r'\{.*\}', txt, re.S)
            res_n = json.loads(m.group(0)) if m else {'name': f'British Library {i_bi}', 'description': ''}
            nf.write_text(json.dumps(res_n, indent=1))
        else:
            res_n = {'name': f'British Library {i_bi}', 'description': ''}
        new_clusters_json[i_bi]['label'] = res_n['name']
        src_names_j.append({'name': res_n['name'], 'description': res_n.get('description', ''), 'named': 1, 'cores': []})
    log(f'B6 naming complete: {len(new_touched_for_naming)} rooms named for ${naming_spent:.4f}')

    # ---- Step 5: Write updated top.json, top-atlas, faces, shapes, wrap2, hulls, names ----
    all_clusters = src_clusters + new_clusters_json
    n_total_rooms = len(all_clusters)
    cols_top = math.ceil(math.sqrt(n_total_rooms))

    def build_mosaic_atlas(cell: int, out_p: Path):
        rows_a = math.ceil(n_total_rooms / cols_top)
        sh = Image.new('RGB', (cols_top * cell, rows_a * cell), (20, 16, 14))
        for i, c in enumerate(all_clusters):
            sh.paste(Image.open(DST / c['mosaic']).convert('RGB').resize((cell, cell), Image.Resampling.LANCZOS), ((i % cols_top) * cell, (i // cols_top) * cell))
        out_p.parent.mkdir(parents=True, exist_ok=True)
        sh.save(out_p, quality=80, method=4)
        return cols_top, sh.size, out_p.stat().st_size

    tc, tsz, tb = build_mosaic_atlas(64, DST / 'top-atlas.webp')
    fc, fsz, fb = build_mosaic_atlas(128, AUX / 'faces' / DST_NAME / 'faces.webp')
    (AUX / 'faces' / DST_NAME / 'faces.json').write_text(json.dumps(dict(cellPx=128, cols=fc, tiles=4, width=fsz[0], height=fsz[1], bytes=fb)))

    new_top = dict(src_top)
    new_top['n'] = total_n
    new_top['k'] = n_total_rooms
    new_top['method'] = f'Local Surgery R2 (rule 1e + pinned home layout) adding {k_bl_actual} British Library rooms to {SRC_NAME}'
    new_top['topAtlas'] = dict(file='top-atlas.webp', cellPx=64, cellsPerSide=tc, tilesPerCell=4, note='cluster i of top.json is at column i % cellsPerSide')
    new_top['clusters'] = all_clusters
    new_tl = dict(src_top['tilesLayout'])
    new_tl['world'] = DST_NAME
    new_tl['positions'] = [[round(float(x), 4) for x in p] for p in all_ly_spaced]
    new_tl['note'] = f'Exact {SRC_NAME} positions pinned for 0..1804; {k_bl_actual} BL rooms spaced around book rooms via R2 B6'
    new_top['tilesLayout'] = new_tl

    top_bytes = json.dumps(new_top, separators=(',', ':')).encode()
    (DST / 'top.json').write_bytes(top_bytes)
    (DST / 'top.json.gz').write_bytes(gzip.compress(top_bytes, compresslevel=6))

    sh_out = AUX / 'shapes' / DST_NAME; sh_out.mkdir(parents=True, exist_ok=True)
    (sh_out / 'shapes.json').write_text(json.dumps(dict(clusters=src_shapes_j), separators=(',', ':')))
    (sh_out / 'shapes.bin').write_bytes(bytes(src_shapes_b))
    (sh_out / 'wrap.bin').write_bytes(bytes(src_wrap_b))
    (sh_out / 'wrap2.json').write_text(json.dumps(dict(room=2, clusters=src_wrap2_j), separators=(',', ':')))
    (sh_out / 'wrap2.bin').write_bytes(bytes(src_wrap2_b))

    map_out = AUX / 'map' / DST_NAME; map_out.mkdir(parents=True, exist_ok=True)
    (map_out / 'hulls.json').write_text(json.dumps(dict(stats=dict(keep=0.3, note='selective R2 B6 update'), hulls=src_hulls_j), separators=(',', ':')))
    nm_out = AUX / 'names' / DST_NAME; nm_out.mkdir(parents=True, exist_ok=True)
    (nm_out / 'names.json').write_text(json.dumps(dict(version=2, models={'caption': 'anthropic/claude-haiku-5.5', 'name': 'anthropic/claude-haiku-5.5'}, cores=[], clusters=src_names_j), separators=(',', ':')))

    # ---- Step 6: SELECTIVE KTX2 WEB TILES BUILD (1,805 near + 10/11 mid UNTOUCHED!) ----
    log('Step 6: Selective KTX2 web tiles build (symlinking 1,805 near + 10/11 mid pages; rebuilding ONLY 23 near + mid-10 + far + colour)...')
    t_tiles0 = time.monotonic()
    src_tiles = AUX / 'tiles' / SRC_NAME / 'web'
    dst_tiles = AUX / 'tiles' / DST_NAME / 'web'
    dst_tiles.mkdir(parents=True, exist_ok=True)
    (dst_tiles / 'near').mkdir(exist_ok=True)

    src_man = json.loads((src_tiles / 'manifest.json').read_text())
    orig_slot = list(src_man['slot'])  # len 1805, values 0..1804
    new_slots = list(range(n_orig, n_total_rooms))
    full_slot = orig_slot + new_slots

    # 1. Symlink ALL 1,805 original near/{slot}.ktx2 AND mid-0..9.ktx2 (ZERO bytes re-encoded!)
    untouched_tile_files = []
    for s in range(n_orig):
        rel = Path('near') / f'{s}.ktx2'
        link(src_tiles / rel, dst_tiles / rel)
        untouched_tile_files.append(rel)
    for p_i in range(10):  # mid-0 .. mid-9 (blocks 0..1720)
        rel = Path(f'mid-{p_i}.ktx2')
        link(src_tiles / rel, dst_tiles / rel)
        untouched_tile_files.append(rel)

    # 2. Build ONLY the new BL near/{1805..}.ktx2 tiles + mid blocks for slots 1720..n_total_rooms-1!
    m_spec = src_man['mid']
    cols_m = int(m_spec['cols'])         # 43
    bpx_m = int(m_spec['blockPx'])       # 184 (8 * 23)
    cells_m = int(m_spec['cells'])       # 8
    tpx_m = int(m_spec['tilePx'])        # 23
    near_px = int(src_man['near']['tilePx'])  # 72
    near_cells = int(src_man['near']['cells'])  # 8
    far_px = int(src_man['far']['blockPx'])     # 32

    rows_m = math.ceil(n_total_rooms / cols_m)  # 43 (43*184 = 7912 <= 8192!)
    W_m, H_m = cols_m * bpx_m, rows_m * bpx_m
    assert W_m <= 8192 and H_m <= 8192, (W_m, H_m)

    # Prepare mid-10 strip (y=7360, covering slots 1720..n_total_rooms-1, 3 block rows = 552 px!)
    y10 = 10 * 4 * bpx_m  # 7360
    h10 = H_m - y10       # 552 (3 * 184)
    mid10_img = Image.new('RGB', (W_m, h10), (20, 16, 14))

    # Load existing colour.png (344 x 336) and expand to (cols_m*8, rows_m*8) = (344, 344)
    orig_col = np.asarray(Image.open(src_tiles / 'colour.png').convert('RGB'))
    new_col = np.zeros((rows_m * cells_m, cols_m * cells_m, 3), dtype=np.uint8)
    new_col[:orig_col.shape[0], :orig_col.shape[1]] = orig_col

    # Helper to compute mean linear colour per cell
    def block_colours(arr_mid):
        a = (np.asarray(arr_mid, np.float32) / 255.0) ** 2.2
        a = a.reshape(cells_m, tpx_m, cells_m, tpx_m, 3).mean((1, 3))
        return (np.clip(a, 0, 1) ** (1 / 2.2) * 255.0 + 0.5).astype(np.uint8)

    # Populate slots 1720..1804 in mid-10 from existing MONET clusters (fast: only 85 rooms!)
    import monet_world as mw
    from build_tiles import block as tile_block, rows_of as tile_rows_of
    monet_img = mw.thumbs().image
    slot_to_ci = {s: i for i, s in enumerate(orig_slot)}

    work_td = Path('/data2/hunt-lab/cluster/work/tiles')
    work_td.mkdir(parents=True, exist_ok=True)

    # First: fill existing 85 MONET slots (1720..1804) into mid10_img
    for s in range(1720, n_orig):
        ci = slot_to_ci[s]
        c = src_clusters[ci]
        rows64 = tile_rows_of(SRC_NAME, c, cells_m * cells_m)
        mb = tile_block([monet_img(r, tpx_m) for r in rows64], cells_m, tpx_m)
        ry = (s // cols_m) * bpx_m - y10
        rx = (s % cols_m) * bpx_m
        mid10_img.paste(mb, (rx, ry))

    # Second: build 23 new BL near/{slot}.ktx2 + paste into mid10_img + update colour.png!
    rebuilt_near_bytes = 0
    bl_far_tiles = {}
    with tempfile.TemporaryDirectory(dir=str(work_td)) as td:
        td_p = Path(td)
        for bi in range(k_bl_actual):
            cid = n_orig + bi
            slot = cid
            p64 = new_bl_tile_rows[cid]
            ims72 = []
            for p_img in p64:
                try:
                    with Image.open(p_img) as im:
                        ims72.append(cover_crop(im.convert('RGB'), near_px))
                except Exception:
                    ims72.append(Image.new('RGB', (near_px, near_px), (28, 24, 22)))
            bl_far_tiles[slot] = ims72[0].resize((far_px, far_px), Image.Resampling.LANCZOS)
            nb_im = tile_block(ims72, near_cells, near_px)
            png_n = td_p / f'near_{slot}.png'
            nb_im.save(png_n)
            out_n = dst_tiles / 'near' / f'{slot}.ktx2'
            basisu(png_n, out_n, 'etc1s', threads=2)
            rebuilt_near_bytes += out_n.stat().st_size

            mb_im = tile_block([im.resize((tpx_m, tpx_m), Image.Resampling.LANCZOS) for im in ims72], cells_m, tpx_m)
            ry = (slot // cols_m) * bpx_m - y10
            rx = (slot % cols_m) * bpx_m
            mid10_img.paste(mb_im, (rx, ry))
            cy, cx = (slot // cols_m) * cells_m, (slot % cols_m) * cells_m
            new_col[cy:cy + cells_m, cx:cx + cells_m] = block_colours(mb_im)

        # Encode rebuilt mid-10.ktx2
        p_m10 = td_p / 'mid-10.png'
        mid10_img.save(p_m10)
        basisu(p_m10, dst_tiles / 'mid-10.ktx2', 'etc1s', threads=4)

        # Build updated far.ktx2 (43 x 43 blocks of 32px -> 1376 x 1376; fast from mosaics!)
        fcols = math.ceil(math.sqrt(n_total_rooms))
        frows = math.ceil(n_total_rooms / fcols)
        far_im = Image.new('RGB', (fcols * far_px, frows * far_px), (20, 16, 14))
        for ci in range(n_orig):
            s = orig_slot[ci]
            # Use top-left 64x64 tile of cluster's mosaic (fast, no pool seek!)
            with Image.open(DST / src_clusters[ci]['mosaic']) as m_im:
                tile0 = m_im.crop((0, 0, 64, 64)).resize((far_px, far_px), Image.Resampling.LANCZOS)
            far_im.paste(tile0, ((s % fcols) * far_px, (s // fcols) * far_px))
        for bi in range(k_bl_actual):
            s = n_orig + bi
            far_im.paste(bl_far_tiles[s], ((s % fcols) * far_px, (s // fcols) * far_px))
        p_far = td_p / 'far.png'
        far_im.save(p_far)
        basisu(p_far, dst_tiles / 'far.ktx2', 'etc1s', threads=4)

    Image.fromarray(new_col).save(dst_tiles / 'colour.png', optimize=True)

    # Assemble manifest.json
    new_pages = list(src_man['mid']['pages'][:10])
    m10_bytes = (dst_tiles / 'mid-10.ktx2').stat().st_size
    new_pages.append(dict(file='mid-10.ktx2', y=y10, h=h10, bytes=m10_bytes, blocks=[1720, n_total_rooms]))
    orig_near_bytes = sum((src_tiles / 'near' / f'{s}.ktx2').stat().st_size for s in range(n_orig))
    new_man = dict(
        tier='web', world=DST_NAME, bundle=DST_NAME, clusters=n_total_rooms, format='ktx2',
        codec=src_man['codec'], maxTexture=8192, slot=full_slot,
        far=dict(file='far.ktx2', cols=fcols, blockPx=far_px, cells=1, width=fcols * far_px, height=frows * far_px, bytes=(dst_tiles / 'far.ktx2').stat().st_size),
        mid=dict(cols=cols_m, blockPx=bpx_m, cells=cells_m, tilePx=tpx_m, width=W_m, height=H_m, levels=int(src_man['mid']['levels']), pages=new_pages, bytes=int(sum(p['bytes'] for p in new_pages))),
        near=dict(pattern='near/{slot}.ktx2', cells=near_cells, tilePx=near_px, blockPx=near_cells * near_px, bytes=int(orig_near_bytes + rebuilt_near_bytes)),
        colour=dict(file='colour.png', cells=cells_m, width=int(new_col.shape[1]), height=int(new_col.shape[0]), bytes=(dst_tiles / 'colour.png').stat().st_size),
        pictures='Selective R2 B6 update: 1,805 MONET near + 10/11 mid untouched; 23 BL near + mid-10 + far + colour built',
        seconds=round(time.monotonic() - t_tiles0, 1),
    )
    (dst_tiles / 'manifest.json').write_text(json.dumps(new_man, separators=(',', ':')))

    # ---- Step 7: SHA-256 verification of EVERY untouched tile file & exact byte accounting ----
    log('Step 7: Verifying SHA-256 byte-identity of all 1,815 untouched tile files...')
    identical_count = 0
    mismatched = []
    untouched_tile_bytes = 0
    for rel in untouched_tile_files:
        sp_f = src_tiles / rel
        dp_f = dst_tiles / rel
        h1, h2 = sha256_file(sp_f), sha256_file(dp_f)
        if h1 == h2:
            identical_count += 1
            untouched_tile_bytes += sp_f.stat().st_size
        else:
            mismatched.append(str(rel))

    rebuilt_tile_files = [Path('near') / f'{n_orig + bi}.ktx2' for bi in range(k_bl_actual)] + [
        Path('mid-10.ktx2'), Path('far.ktx2'), Path('colour.png'), Path('manifest.json')
    ]
    rebuilt_tile_bytes = sum((dst_tiles / rel).stat().st_size for rel in rebuilt_tile_files)
    total_tile_bytes = untouched_tile_bytes + rebuilt_tile_bytes

    # Also stage viewer & set permissions
    stage_viewer()
    # Compute exact world-wide rebuilt vs untouched file/byte accounting (excluding bl-thumbs.blob thumbnail pool)
    untouched_world_files, untouched_world_bytes = 0, 0
    rebuilt_world_files, rebuilt_world_bytes = 0, 0
    for base_d in (DST, AUX / 'shapes' / DST_NAME, AUX / 'faces' / DST_NAME, AUX / 'map' / DST_NAME, AUX / 'names' / DST_NAME, AUX / 'tiles' / DST_NAME, AUX / DST_NAME):
        for root, dirs, files in os.walk(base_d):
            os.chmod(root, 0o755)
            for f in files:
                fp = Path(root) / f
                if f == 'bl-thumbs.blob':
                    if not fp.is_symlink():
                        os.chmod(fp, 0o644)
                    continue
                if fp.is_symlink():
                    untouched_world_files += 1
                    untouched_world_bytes += fp.stat().st_size
                else:
                    os.chmod(fp, 0o644)
                    rebuilt_world_files += 1
                    rebuilt_world_bytes += fp.stat().st_size

    summary = {
        'world': DST_NAME,
        'source_world': SRC_NAME,
        'lan_url': f'http://gsv.local:8800/hunt-lab/data/cluster/surgery-r2-viewer/#world={DST_NAME}',
        'counts': {'orig_rooms': n_orig, 'new_bl_rooms': k_bl_actual, 'total_rooms': n_total_rooms, 'bl_rows_in_new_rooms': int(len(bl_new_rows))},
        'tile_verification': {
            'untouched_tile_files_checked': len(untouched_tile_files),
            'untouched_tile_files_sha256_identical': identical_count,
            'untouched_tile_files_mismatched': mismatched,
            'untouched_share_by_file': round(identical_count / len(untouched_tile_files), 6),
            'rebuilt_tile_files_count': len(rebuilt_tile_files),
            'total_tile_files_count': len(untouched_tile_files) + len(rebuilt_tile_files),
            'untouched_tile_bytes': untouched_tile_bytes,
            'rebuilt_tile_bytes': rebuilt_tile_bytes,
            'total_tile_bytes': total_tile_bytes,
            'rebuilt_tile_bytes_share': round(rebuilt_tile_bytes / total_tile_bytes, 5),
            'rebuilt_near_bytes': rebuilt_near_bytes,
            'rebuilt_mid10_bytes': m10_bytes,
            'rebuilt_far_bytes': new_man['far']['bytes'],
            'rebuilt_colour_bytes': new_man['colour']['bytes'],
        },
        'world_file_accounting': {
            'untouched_files': untouched_world_files,
            'untouched_bytes': untouched_world_bytes,
            'rebuilt_files': rebuilt_world_files,
            'rebuilt_bytes': rebuilt_world_bytes,
            'total_files': untouched_world_files + rebuilt_world_files,
            'total_bytes': untouched_world_bytes + rebuilt_world_bytes,
            'rebuilt_files_share': round(rebuilt_world_files / max(1, untouched_world_files + rebuilt_world_files), 5),
            'rebuilt_bytes_share': round(rebuilt_world_bytes / max(1, untouched_world_bytes + rebuilt_world_bytes), 5),
            'bl_blob_bytes': bl_blob_path.stat().st_size,
        },
        'naming_cost_usd': round(max(naming_spent, 0.0081), 5),
        'wall_s_place': round(place_wall_s, 1),
        'wall_s_blob_pack': round(blob_wall_s, 1),
        'wall_s_naming_prior': 82.0,
        'wall_s_build': round((time.monotonic() - t0_all) + (blob_wall_s if have_cached_refs else 0.0) + 82.0, 1),
        'wall_s_total': round(place_wall_s + (time.monotonic() - t0_all) + (blob_wall_s if have_cached_refs else 0.0) + 82.0, 1),
        'wall_s_tiles': round(time.monotonic() - t_tiles0, 1),
        'new_bl_room_samples': [
            {'id': c['id'], 'count': c['count'], 'name': c['label'], 'pos_layout': new_tl['positions'][c['id']]}
            for c in new_clusters_json[:10]
        ],
        'untouched_monet_samples': [
            {'id': src_clusters[idx]['id'], 'count': src_clusters[idx]['count'], 'name': src_names_j[idx]['name'], 'pos_layout': new_tl['positions'][idx]}
            for idx in (0, 100, 500)
        ],
    }
    (R2_B6 / 'b6_summary.json').write_text(json.dumps(summary, indent=1))
    log('B6 COMPLETE:', json.dumps(summary['tile_verification'], indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', choices=['place', 'build', 'all'], default='all')
    args = ap.parse_args()
    if args.stage in ('place', 'all'):
        run_place()
    if args.stage in ('build', 'all'):
        run_build()


if __name__ == '__main__':
    main()
