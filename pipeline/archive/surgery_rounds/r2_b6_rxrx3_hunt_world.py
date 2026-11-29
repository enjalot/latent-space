"""Round 2 — B6 (optional second world): Real updated hunt world for MONET 19.33M + RxRx3-core (222.6K microscopy wells)
built selectively from `world-monet-v1-e3dbal-flat` using Round 2's frozen settings (rule 1e + pinned home layout).

Strict isolation & data-locality guarantees:
- NEVER modifies `world-monet-v1-e3dbal-flat`, `~/code/latent-hunt-lab`, or any served prototype.
- RxRx3 images NEVER leave this machine: room names are generated locally from `meta.parquet`
  (`perturbation_type`, `well_type_label`, `gene`/`treatment`, `experiment_name`) with ZERO external API calls ($0.00).
- Symlinks all 1,805 untouched MONET rooms (interiors, mosaics, atlases, refs, 1,805 near/*.ktx2 + 10/11 mid-*.ktx2)
  and verifies 100% SHA-256 byte-identity of all 1,815 untouched tile files.
- Registers `surgery-r2-rxrx3-e3dbal-flat` alongside `surgery-r2-bl-e3dbal-flat` in `/data2/hunt-lab/cluster/surgery-r2-viewer/`.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from PIL import Image
from scipy.spatial import cKDTree

sys.path.insert(0, '/home/enjalot/code/latent-basemap')
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'pipeline' / 'world3d'))

from r2_b6_bl_hunt_world import (
    AUX,
    M1,
    R2_B3,
    R2_B6,
    ROOT,
    SRC,
    SRC_NAME,
    SURGERY_DATA,
    T0_19M,
    VIEWER_DST,
    basisu,
    build_shapes_and_wrap2_for_meta,
    cover_crop,
    link,
    log,
    sha256_file,
)

DST_NAME = 'surgery-r2-rxrx3-e3dbal-flat'
DST = ROOT / DST_NAME
T3_RX3 = SURGERY_DATA / 't3' / 'rxrx3'
STATE_NPZ = R2_B6 / 'rxrx3_1e_state.npz'


def register_rxrx3_in_viewer():
    world_js_files = [VIEWER_DST / 'world.js'] + list(VIEWER_DST.glob('v/*/world.js'))
    for wj in world_js_files:
        if not wj.exists():
            continue
        txt = wj.read_text()
        if DST_NAME not in txt:
            txt = txt.replace(
                "'surgery-r2-bl-e3dbal-flat': 'MONET 19.3M + BL 250K · Local Surgery R2 (1e + home, selective tile diff)',",
                "'surgery-r2-bl-e3dbal-flat': 'MONET 19.3M + BL 250K · Local Surgery R2 (1e + home, selective tile diff)',\n"
                f"  '{DST_NAME}': 'MONET 19.3M + RxRx3-core 223K · Local Surgery R2 (1e + home, selective tile diff)',",
            )
            txt = txt.replace(
                "'surgery-r2-bl-e3dbal-flat': 'MONET+BL Surgery R2' };",
                f"'surgery-r2-bl-e3dbal-flat': 'MONET+BL Surgery R2', '{DST_NAME}': 'MONET+RxRx3 Surgery R2' }};",
            )
            txt = txt.replace(
                "ref.shard === 65535 ? `${DATA_ROOT}surgery-r2-bl-e3dbal-flat/bl-thumbs.blob`",
                "ref.shard === 65535 ? `${DATA_ROOT}surgery-r2-bl-e3dbal-flat/bl-thumbs.blob` : ref.shard >= 65530 ? `${DATA_ROOT}surgery-r2-rxrx3-e3dbal-flat/rxrx3-thumbs-${65534 - ref.shard}.blob`",
            )
            wj.write_text(txt)
            os.chmod(wj, 0o644)
    log(f'Registered {DST_NAME} in {VIEWER_DST} ({len(world_js_files)} world.js files)')


def run_place():
    t0 = time.monotonic()
    R2_B6.mkdir(parents=True, exist_ok=True)
    log('Stage place (RxRx3): Placing RxRx3-core 222.6K with frozen R2 rule 1e...')
    from experiments.local_surgery_20261123.surgery_core import chain_step, cut_rooms_kmeans, place_rows_ms10, room_stats
    from experiments.local_surgery_20261123.s2b_s3_external import _m1_slice_reader
    from experiments.local_surgery_20261123.r2_b3_placement import place_1e_local_layout
    from experiments.local_surgery_20261123.r2_b2_creep_24r import space_rooms_r2

    r2f = json.loads((SURGERY_DATA / 'frozen-settings-r2.json').read_text())
    X1_mm = np.load(SURGERY_DATA / 's0' / 'rxrx3' / 'pca768.f16.npy', mmap_mode='r')

    C18_t0 = np.load(M1 / 'levels' / '18' / 'centroids.npy')
    K18_0 = len(C18_t0)
    W15_t0 = np.load(T0_19M / 'w15_t0.npy')
    W18_t0 = np.load(T0_19M / 'w18_t0.npy')
    pos_t0 = np.load(T0_19M / 'pos_t0.f32.npy')
    rz0 = np.load(T0_19M / 'rooms_t0.npz')
    rcen_t0, rrad_t0, rmass_t0 = rz0['rcen'], rz0['rrad'], rz0['rmass']
    c15_rad_t0 = np.load(R2_B3 / 'monet19m_c15_radii.f32.npy')

    nz = np.load(T3_RX3 / 'nov_cache' / 'novel_centroids.npz')
    I15_app = np.load(T3_RX3 / 'nov_cache' / 't1_on_app_top15.i32.npy')
    C_nf, C_nc = nz['C_nov_fine'], nz['C_nov_coarse']
    par_nf_nc, par_nc_c15, sim_nc_c15 = nz['par_nf_nc'], nz['par_nc_c15'], nz['sim_nc_c15']
    C_app = np.concatenate([C18_t0, C_nf], 0)

    W_nc, _ = place_1e_local_layout(
        C_nc, par_nc_c15, sim_nc_c15, W15_t0, c15_rad_t0, rcen_t0, rrad_t0, rmass_t0,
        iso_gate=float(r2f['rule_1e_iso_gate']), rep_weight=float(r2f['rule_1e_rep_weight']),
    )
    W_nf = chain_step(C_nf, C_nc, W_nc, par_nf_nc, rfrac=0.45, K=min(15, len(C_nc)))
    W_app = np.concatenate([W18_t0, W_nf], 0)
    pos_rx = place_rows_ms10(I15_app, _m1_slice_reader(X1_mm), W_app, C_app, threads=12)

    c0_rx = I15_app[:, 0]
    in_new_mask = c0_rx >= K18_0
    rx_new_rows = np.flatnonzero(in_new_mask).astype(np.int32)
    rx_nf_mass = np.bincount(c0_rx[rx_new_rows] - K18_0, minlength=len(C_nf)).astype(np.int64)
    k_rx_rooms = max(8, int(round(len(rx_new_rows) / 10_000)))
    rx_node_room, _ = cut_rooms_kmeans(W_nf, np.maximum(rx_nf_mass, 1), k_rx_rooms, seed=0)
    k_rx_actual = int(rx_node_room.max()) + 1
    rx_row_room = rx_node_room[c0_rx[rx_new_rows] - K18_0].astype(np.int32)
    log(f'RxRx3 1e surgery: {len(rx_new_rows):,}/{len(pos_rx):,} rows ({100*len(rx_new_rows)/len(pos_rx):.2f}%) -> {k_rx_actual} new rooms')

    src_top = json.loads((SRC / 'top.json').read_text())
    src_clusters = src_top['clusters']
    n_orig = len(src_clusters)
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

    rx_rmass, rx_rcen_h2, _ = room_stats(W_nf, rx_nf_mass, rx_node_room, k_rx_actual)
    rx_pos_scene = np.zeros((k_rx_actual, 3), dtype=np.float64)
    rx_pos_layout = np.zeros((k_rx_actual, 3), dtype=np.float64)
    rx_near_monet = np.zeros((k_rx_actual, 5), dtype=np.int32)
    for bi in range(k_rx_actual):
        d5, idx5 = h2_tree.query(rx_rcen_h2[bi], k=5)
        w5 = 1.0 / np.maximum(d5, 1e-4) ** 2; w5 /= w5.sum()
        off_h2 = rx_rcen_h2[bi] - (w5[:, None] * e3_pos_h2[idx5]).sum(axis=0)
        rx_pos_scene[bi] = (w5[:, None] * e3_pos_scene[idx5]).sum(axis=0) + off_h2 * scale_sc
        rx_pos_layout[bi] = (w5[:, None] * e3_pos_layout[idx5]).sum(axis=0) + off_h2 * scale_ly
        rx_near_monet[bi] = [int(src_clusters[int(j)]['id']) for j in idx5]

    per_image = sum(4.19 * (c['radius'] ** 3) for c in src_clusters) / sum(c['count'] for c in src_clusters)
    S_spread = float(src_top['tilesLayout']['spread'])
    orig_r_ly = np.array([(c['count'] * per_image / 4.19) ** (1 / 3) * S_spread * 1.75 for c in src_clusters], dtype=np.float64)
    rx_r_scene = np.array([(float(rx_rmass[i]) * per_image / 4.19) ** (1 / 3) for i in range(k_rx_actual)], dtype=np.float64)
    rx_r_ly = rx_r_scene * S_spread * 1.75

    all_ly_init = np.vstack([e3_pos_layout, rx_pos_layout])
    all_r_ly = np.concatenate([orig_r_ly, rx_r_ly])
    fm_pin = np.zeros(n_orig + k_rx_actual, dtype=bool); fm_pin[:n_orig] = True
    all_ly_spaced = space_rooms_r2(all_ly_init, all_r_ly, scale=1.0, gap=1.35, fixed_mask=fm_pin, hard_pin=True, max_iter=500)
    assert np.array_equal(all_ly_spaced[:n_orig], e3_pos_layout), 'Existing MONET room moved!'

    np.savez(
        STATE_NPZ,
        pos_rx=pos_rx.astype(np.float32),
        rx_new_rows=rx_new_rows,
        rx_row_room=rx_row_room,
        k_rx_actual=np.int32(k_rx_actual),
        rx_pos_scene=rx_pos_scene,
        rx_r_scene=rx_r_scene,
        rx_near_monet=rx_near_monet,
        all_ly_spaced=all_ly_spaced,
        place_wall_s=np.float64(time.monotonic() - t0),
    )
    log(f'Stage place (RxRx3) DONE in {time.monotonic() - t0:.1f}s: 0/1,805 MONET rooms moved; {k_rx_actual} RxRx3 rooms spaced.')


def run_build():
    t0_all = time.monotonic()
    DST.mkdir(parents=True, exist_ok=True)
    (DST / 'clusters').mkdir(exist_ok=True)
    (DST / 'atlas').mkdir(exist_ok=True)
    (DST / 'mosaic').mkdir(exist_ok=True)

    st = np.load(STATE_NPZ)
    pos_rx = st['pos_rx']
    rx_new_rows = st['rx_new_rows']
    rx_row_room = st['rx_row_room']
    k_rx_actual = int(st['k_rx_actual'])
    rx_pos_scene = st['rx_pos_scene']
    rx_r_scene = st['rx_r_scene']
    rx_near_monet = st['rx_near_monet'].tolist()
    all_ly_spaced = st['all_ly_spaced']
    place_wall_s = float(st['place_wall_s'])

    meta_rx = pq.read_table(SURGERY_DATA / 's0' / 'rxrx3' / 'meta.parquet', columns=['path', 'perturbation_type', 'well_type_label', 'experiment_name'])
    paths_rx = meta_rx['path'].to_pylist()
    pert_rx = np.array([str(x) for x in meta_rx['perturbation_type'].to_pylist()])
    wtype_rx = np.array([str(x) for x in meta_rx['well_type_label'].to_pylist()])
    exp_rx = np.array([str(x) for x in meta_rx['experiment_name'].to_pylist()])

    src_top = json.loads((SRC / 'top.json').read_text())
    src_clusters = src_top['clusters']
    n_orig = len(src_clusters)
    total_n = int(src_top['n']) + len(rx_new_rows)

    log('Step 2 (RxRx3): Symlinking all 1,805 untouched MONET rooms...')
    refs_dst = AUX / DST_NAME / 'refs'
    refs_dst.mkdir(parents=True, exist_ok=True)
    for c in src_clusters:
        cid = c['id']
        for rel in (c['interior']['bin'], c['interior']['meta'], c['mosaic']):
            link(SRC / rel, DST / rel)
        for p in range(c['interior']['atlasPages']):
            link(SRC / 'atlas' / f'{cid}-{p}.webp', DST / 'atlas' / f'{cid}-{p}.webp')
        link(AUX / SRC_NAME / 'refs' / f'{cid}.bin', refs_dst / f'{cid}.bin')

    log(f'Step 3 (RxRx3): Packing pre-encoded 256px RxRx3 WebP blobs ({len(rx_new_rows):,} rows, sharded <=3.5 GB)...')
    t_blob0 = time.monotonic()
    old_single = DST / 'rxrx3-thumbs.blob'
    if old_single.exists():
        old_single.unlink()
    rx_offs = np.zeros(len(paths_rx), dtype=np.uint32)
    rx_lens = np.zeros(len(paths_rx), dtype=np.uint16)
    rx_shards = np.zeros(len(paths_rx), dtype=np.uint16)
    shard_idx = 0
    cursor = 0
    blob_paths = [DST / f'rxrx3-thumbs-{shard_idx}.blob']
    bf = open(blob_paths[-1], 'wb')
    for ri in rx_new_rows:
        r_i = int(ri)
        raw = Path(paths_rx[r_i]).read_bytes()
        if len(raw) > 65535:
            raw = raw[:65535]
        if cursor + len(raw) > 3_500_000_000:
            bf.close()
            shard_idx += 1
            cursor = 0
            blob_paths.append(DST / f'rxrx3-thumbs-{shard_idx}.blob')
            bf = open(blob_paths[-1], 'wb')
        rx_offs[r_i] = cursor
        rx_lens[r_i] = len(raw)
        rx_shards[r_i] = 65534 - shard_idx
        bf.write(raw)
        cursor += len(raw)
    bf.close()
    blob_total_bytes = sum(p.stat().st_size for p in blob_paths)
    blob_wall_s = time.monotonic() - t_blob0
    log(f'Packed {len(blob_paths)} RxRx3 WebP blobs: {blob_total_bytes / 1e6:.1f} MB in {blob_wall_s:.1f}s (zero re-encoding)')

    src_shapes_j = json.loads((AUX / 'shapes' / SRC_NAME / 'shapes.json').read_text())['clusters']
    src_shapes_b = bytearray((AUX / 'shapes' / SRC_NAME / 'shapes.bin').read_bytes())
    src_wrap_b = bytearray((AUX / 'shapes' / SRC_NAME / 'wrap.bin').read_bytes())
    src_wrap2_j = json.loads((AUX / 'shapes' / SRC_NAME / 'wrap2.json').read_text())['clusters']
    src_wrap2_b = bytearray((AUX / 'shapes' / SRC_NAME / 'wrap2.bin').read_bytes())
    src_hulls_j = json.loads((AUX / 'map' / SRC_NAME / 'hulls.json').read_text())['hulls']
    src_names_j = json.loads((AUX / 'names' / SRC_NAME / 'names.json').read_text())['clusters']

    new_clusters_json = []
    new_rx_tile_rows = {}
    for bi in range(k_rx_actual):
        cid = n_orig + bi
        loc_mask = rx_row_room == bi
        row_ids = rx_new_rows[loc_mask]
        n_c = len(row_ids)
        pts = pos_rx[row_ids].astype(np.float64)
        a_p, b_p = np.percentile(pts, 1, axis=0), np.percentile(pts, 99, axis=0)
        cen_p = (a_p + b_p) * 0.5
        half_p = max(float((b_p - a_p).max()) * 0.5 * 1.04, 1e-6)
        u_pts = np.clip((pts - cen_p) / half_p, -1.0, 1.0)
        u01 = (u_pts + 1.0) * 0.5

        g = 8
        vox = np.clip((u01 * g).astype(np.int32), 0, g - 1)
        vkey = vox[:, 0] * (g * g) + vox[:, 1] * g + vox[:, 2]
        order = np.argsort(vkey, kind='stable')
        row_ids_s = row_ids[order]
        u_pts_s = u_pts[order]
        vk_s = vkey[order]
        uv, st_v, cnt_v = np.unique(vk_s, return_index=True, return_counts=True)

        leaves_meta = []
        atlas_tiles_ims = []
        tile_cursor = 0
        for li, (vk, s0_i, cnt_i) in enumerate(zip(uv, st_v, cnt_v)):
            vx, vy, vz = int(vk // (g * g)), int((vk // g) % g), int(vk % g)
            sub_u = u_pts_s[s0_i:s0_i + cnt_i]
            vc = np.array([(vx + 0.5) / g * 2 - 1, (vy + 0.5) / g * 2 - 1, (vz + 0.5) / g * 2 - 1])
            d_v = np.linalg.norm(sub_u - vc, axis=1)
            k_pick = min(4, int(cnt_i))
            picks_rel = np.argsort(d_v)[:k_pick]
            sample_idx = [int(s0_i + p) for p in picks_rel]
            for idx_in_room in sample_idx:
                ri = int(row_ids_s[idx_in_room])
                with Image.open(paths_rx[ri]) as im:
                    atlas_tiles_ims.append(im.convert('RGB').resize((64, 64), Image.Resampling.LANCZOS))
            leaves_meta.append({
                'cell': [vx, vy, vz], 'start': int(s0_i), 'count': int(cnt_i),
                'tile': int(tile_cursor), 'tiles': int(k_pick), 'sample': sample_idx, 'leaf': int(li),
            })
            tile_cursor += k_pick

        per_page = 32 * 32
        n_pages = max(1, math.ceil(len(atlas_tiles_ims) / per_page))
        for pg in range(n_pages):
            sheet = Image.new('RGB', (32 * 64, 32 * 64), (10, 14, 18))
            sl = atlas_tiles_ims[pg * per_page:(pg + 1) * per_page]
            for ti, im64 in enumerate(sl):
                sheet.paste(im64, ((ti % 32) * 64, (ti // 32) * 64))
            sheet.save(DST / 'atlas' / f'{cid}-{pg}.webp', quality=78)

        xyz_i16 = np.clip(np.round(u_pts_s * 32767.0), -32767, 32767).astype('<i2')
        with open(DST / 'clusters' / f'{cid}.bin', 'wb') as f:
            f.write(row_ids_s.astype('<u4').tobytes()); f.write(xyz_i16.tobytes())

        int_meta = {
            'id': cid, 'count': int(n_c), 'grid': g, 'leafCount': len(leaves_meta),
            'tileSize': 64, 'tilesPerSide': 32, 'atlasPages': n_pages, 'atlasTiles': int(tile_cursor),
            'perLeaf': 4, 'leaves': leaves_meta, 'landmarks': [],
        }
        (DST / 'clusters' / f'{cid}.json').write_text(json.dumps(int_meta, separators=(',', ':')))

        with open(refs_dst / f'{cid}.bin', 'wb') as f:
            f.write(rx_offs[row_ids_s].astype('<u4').tobytes())
            f.write(rx_lens[row_ids_s].astype('<u2').tobytes())
            f.write(rx_shards[row_ids_s].astype('<u2').tobytes())

        rep_ids = []
        seen = set()
        for lv in sorted(leaves_meta, key=lambda x: -x['count']):
            for si in lv['sample']:
                ri = int(row_ids_s[si])
                if ri not in seen:
                    seen.add(ri); rep_ids.append(ri)
                if len(rep_ids) >= 64:
                    break
            if len(rep_ids) >= 64:
                break
        while len(rep_ids) < 64:
            rep_ids += rep_ids[:64 - len(rep_ids)]
        new_rx_tile_rows[cid] = [paths_rx[i] for i in rep_ids[:64]]

        mos = Image.new('RGB', (256, 256), (10, 14, 18))
        for mi, ri in enumerate(rep_ids[:16]):
            with Image.open(paths_rx[ri]) as im:
                mos.paste(im.convert('RGB').resize((64, 64), Image.Resampling.LANCZOS), ((mi % 4) * 64, (mi // 4) * 64))
        mos.save(DST / 'mosaic' / f'{cid}.webp', quality=82)

        sh_e, sh_b, wr_b, w2_e, w2_b = build_shapes_and_wrap2_for_meta(int_meta)
        sh_e['off'] = len(src_shapes_b) // 4
        sh_e['w']['off'] = len(src_wrap_b) // 4
        src_shapes_b += sh_b; src_wrap_b += wr_b
        src_shapes_j.append(sh_e)
        w2_e['t']['off'] = len(src_wrap2_b) // 4
        w2_e['r']['off'] = (len(src_wrap2_b) + w2_e['t']['n'] * 4) // 4
        src_wrap2_b += w2_b
        src_wrap2_j.append(w2_e)

        src_hulls_j.append(dict(
            c=[round(float(v), 5) for v in rx_pos_scene[bi]], r=round(max(float(rx_r_scene[bi]) * 0.5, 1e-3), 5),
            inr=0.5, v=[1, 0, 0, -1, 0, 0, 0, 1, 0, 0, 0, 1], f=[0, 2, 3, 1, 3, 2, 0, 1, 2, 0, 3, 1],
            purity=0, coverage=0.3,
        ))

        # Local metadata-only room name (ZERO external API calls — RxRx images stay strictly local!)
        pv, pc = np.unique(pert_rx[row_ids], return_counts=True)
        top_p = pv[int(np.argmax(pc))]
        top_p_pct = 100.0 * pc.max() / len(row_ids)
        ev, ec = np.unique(exp_rx[row_ids], return_counts=True)
        top_e = ev[int(np.argmax(ec))]
        wv, wc = np.unique(wtype_rx[row_ids], return_counts=True)
        top_w = wv[int(np.argmax(wc))]
        room_name = f'RxRx3 {top_p} · {top_e} (#{bi + 1})'
        room_desc = f'HUVEC fluorescence microscopy wells ({n_c:,} wells; {top_p_pct:.0f}% {top_p}, plurality plate {top_e}, well type {top_w}). Local metadata name; images never sent off-machine.'
        src_names_j.append({'name': room_name, 'description': room_desc, 'named': 1, 'cores': []})

        new_clusters_json.append({
            'id': cid, 'kind': 'cluster', 'count': int(n_c), 'color': '#a855f7',
            'label': room_name, 'labels': ['RxRx3-core', 'HUVEC microscopy', top_p],
            'reps': rep_ids[:16], 'mosaicRows': rep_ids[:16], 'mosaic': f'mosaic/{cid}.webp',
            'neighbours': rx_near_monet[bi],
            'interior': {
                'bin': f'clusters/{cid}.bin', 'meta': f'clusters/{cid}.json',
                'grid': g, 'leaves': len(leaves_meta), 'atlasPages': n_pages, 'atlasTiles': int(tile_cursor),
            },
            'pos': [round(float(v), 5) for v in rx_pos_scene[bi]],
            'radius': round(float(rx_r_scene[bi]), 5),
            'axes': [1, 1, 1], 'rot': [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            'blob': [1.0] * 42, 'container': 999,
        })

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
    new_top['method'] = f'Local Surgery R2 (rule 1e + pinned home layout) adding {k_rx_actual} RxRx3 microscopy rooms to {SRC_NAME}'
    new_top['topAtlas'] = dict(file='top-atlas.webp', cellPx=64, cellsPerSide=tc, tilesPerCell=4, note='cluster i of top.json is at column i % cellsPerSide')
    new_top['clusters'] = all_clusters
    new_tl = dict(src_top['tilesLayout'])
    new_tl['world'] = DST_NAME
    new_tl['positions'] = [[round(float(x), 4) for x in p] for p in all_ly_spaced]
    new_tl['note'] = f'Exact {SRC_NAME} positions pinned for 0..1804; {k_rx_actual} RxRx3 rooms spaced cleanly via R2 B6'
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
    (map_out / 'hulls.json').write_text(json.dumps(dict(stats=dict(keep=0.3, note='selective R2 B6 RxRx3 update'), hulls=src_hulls_j), separators=(',', ':')))
    nm_out = AUX / 'names' / DST_NAME; nm_out.mkdir(parents=True, exist_ok=True)
    (nm_out / 'names.json').write_text(json.dumps(dict(version=2, models={'caption': 'local-metadata', 'name': 'local-metadata'}, cores=[], clusters=src_names_j), separators=(',', ':')))

    log('Step 6 (RxRx3): Selective KTX2 web tiles build...')
    t_tiles0 = time.monotonic()
    src_tiles = AUX / 'tiles' / SRC_NAME / 'web'
    dst_tiles = AUX / 'tiles' / DST_NAME / 'web'
    dst_tiles.mkdir(parents=True, exist_ok=True)
    (dst_tiles / 'near').mkdir(exist_ok=True)

    src_man = json.loads((src_tiles / 'manifest.json').read_text())
    orig_slot = list(src_man['slot'])
    full_slot = orig_slot + list(range(n_orig, n_total_rooms))

    untouched_tile_files = []
    for s in range(n_orig):
        rel = Path('near') / f'{s}.ktx2'
        link(src_tiles / rel, dst_tiles / rel)
        untouched_tile_files.append(rel)
    for p_i in range(10):
        rel = Path(f'mid-{p_i}.ktx2')
        link(src_tiles / rel, dst_tiles / rel)
        untouched_tile_files.append(rel)

    m_spec = src_man['mid']
    cols_m, bpx_m, cells_m, tpx_m = int(m_spec['cols']), int(m_spec['blockPx']), int(m_spec['cells']), int(m_spec['tilePx'])
    near_px, near_cells, far_px = int(src_man['near']['tilePx']), int(src_man['near']['cells']), int(src_man['far']['blockPx'])
    rows_m = math.ceil(n_total_rooms / cols_m)
    W_m, H_m = cols_m * bpx_m, rows_m * bpx_m
    y10 = 10 * 4 * bpx_m
    h10 = H_m - y10
    mid10_img = Image.new('RGB', (W_m, h10), (14, 16, 20))
    orig_col = np.asarray(Image.open(src_tiles / 'colour.png').convert('RGB'))
    new_col = np.zeros((rows_m * cells_m, cols_m * cells_m, 3), dtype=np.uint8)
    new_col[:orig_col.shape[0], :orig_col.shape[1]] = orig_col

    def block_colours(arr_mid):
        a = (np.asarray(arr_mid, np.float32) / 255.0) ** 2.2
        a = a.reshape(cells_m, tpx_m, cells_m, tpx_m, 3).mean((1, 3))
        return (np.clip(a, 0, 1) ** (1 / 2.2) * 255.0 + 0.5).astype(np.uint8)

    import monet_world as mw
    from build_tiles import block as tile_block, rows_of as tile_rows_of
    monet_img = mw.thumbs().image
    slot_to_ci = {s: i for i, s in enumerate(orig_slot)}
    work_td = Path('/data2/hunt-lab/cluster/work/tiles'); work_td.mkdir(parents=True, exist_ok=True)

    for s in range(1720, n_orig):
        ci = slot_to_ci[s]
        rows64 = tile_rows_of(SRC_NAME, src_clusters[ci], cells_m * cells_m)
        mb = tile_block([monet_img(r, tpx_m) for r in rows64], cells_m, tpx_m)
        mid10_img.paste(mb, ((s % cols_m) * bpx_m, (s // cols_m) * bpx_m - y10))

    rebuilt_near_bytes = 0
    rx_far_tiles = {}
    with tempfile.TemporaryDirectory(dir=str(work_td)) as td:
        td_p = Path(td)
        for bi in range(k_rx_actual):
            cid = n_orig + bi
            slot = cid
            ims72 = [Image.open(p).convert('RGB').resize((near_px, near_px), Image.Resampling.LANCZOS) for p in new_rx_tile_rows[cid]]
            rx_far_tiles[slot] = ims72[0].resize((far_px, far_px), Image.Resampling.LANCZOS)
            nb_im = tile_block(ims72, near_cells, near_px)
            png_n = td_p / f'near_{slot}.png'
            nb_im.save(png_n)
            out_n = dst_tiles / 'near' / f'{slot}.ktx2'
            basisu(png_n, out_n, 'etc1s', threads=2)
            rebuilt_near_bytes += out_n.stat().st_size

            mb_im = tile_block([im.resize((tpx_m, tpx_m), Image.Resampling.LANCZOS) for im in ims72], cells_m, tpx_m)
            mid10_img.paste(mb_im, ((slot % cols_m) * bpx_m, (slot // cols_m) * bpx_m - y10))
            cy, cx = (slot // cols_m) * cells_m, (slot % cols_m) * cells_m
            new_col[cy:cy + cells_m, cx:cx + cells_m] = block_colours(mb_im)

        p_m10 = td_p / 'mid-10.png'; mid10_img.save(p_m10)
        basisu(p_m10, dst_tiles / 'mid-10.ktx2', 'etc1s', threads=4)

        fcols = math.ceil(math.sqrt(n_total_rooms))
        frows = math.ceil(n_total_rooms / fcols)
        far_im = Image.new('RGB', (fcols * far_px, frows * far_px), (14, 16, 20))
        for ci in range(n_orig):
            s = orig_slot[ci]
            with Image.open(DST / src_clusters[ci]['mosaic']) as m_im:
                tile0 = m_im.crop((0, 0, 64, 64)).resize((far_px, far_px), Image.Resampling.LANCZOS)
            far_im.paste(tile0, ((s % fcols) * far_px, (s // fcols) * far_px))
        for bi in range(k_rx_actual):
            s = n_orig + bi
            far_im.paste(rx_far_tiles[s], ((s % fcols) * far_px, (s // fcols) * far_px))
        p_far = td_p / 'far.png'; far_im.save(p_far)
        basisu(p_far, dst_tiles / 'far.ktx2', 'etc1s', threads=4)

    Image.fromarray(new_col).save(dst_tiles / 'colour.png', optimize=True)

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
        pictures='Selective R2 B6 RxRx3 update: 1,805 MONET near + 10/11 mid untouched; 22 RxRx3 near + mid-10 + far + colour built',
        seconds=round(time.monotonic() - t_tiles0, 1),
    )
    (dst_tiles / 'manifest.json').write_text(json.dumps(new_man, separators=(',', ':')))

    identical_count, mismatched, untouched_tile_bytes = 0, [], 0
    for rel in untouched_tile_files:
        if sha256_file(src_tiles / rel) == sha256_file(dst_tiles / rel):
            identical_count += 1
            untouched_tile_bytes += (src_tiles / rel).stat().st_size
        else:
            mismatched.append(str(rel))

    rebuilt_tile_files = [Path('near') / f'{n_orig + bi}.ktx2' for bi in range(k_rx_actual)] + [
        Path('mid-10.ktx2'), Path('far.ktx2'), Path('colour.png'), Path('manifest.json')
    ]
    rebuilt_tile_bytes = sum((dst_tiles / rel).stat().st_size for rel in rebuilt_tile_files)
    total_tile_bytes = untouched_tile_bytes + rebuilt_tile_bytes

    untouched_world_files, untouched_world_bytes = 0, 0
    rebuilt_world_files, rebuilt_world_bytes = 0, 0
    for base_d in (DST, AUX / 'shapes' / DST_NAME, AUX / 'faces' / DST_NAME, AUX / 'map' / DST_NAME, AUX / 'names' / DST_NAME, AUX / 'tiles' / DST_NAME, AUX / DST_NAME):
        for root, dirs, files in os.walk(base_d):
            os.chmod(root, 0o755)
            for f in files:
                fp = Path(root) / f
                if f.startswith('rxrx3-thumbs'):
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

    register_rxrx3_in_viewer()

    summary = {
        'world': DST_NAME,
        'source_world': SRC_NAME,
        'lan_url': f'http://gsv.local:8800/hunt-lab/data/cluster/surgery-r2-viewer/#world={DST_NAME}',
        'counts': {'orig_rooms': n_orig, 'new_rxrx3_rooms': k_rx_actual, 'total_rooms': n_total_rooms, 'rxrx3_rows_in_new_rooms': int(len(rx_new_rows))},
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
            'rxrx3_blob_bytes': blob_total_bytes,
        },
        'naming_cost_usd': 0.0,
        'naming_note': 'Local metadata names only; zero RxRx3 images sent off-machine.',
        'wall_s_place': round(place_wall_s, 1),
        'wall_s_blob_pack': round(blob_wall_s, 1),
        'wall_s_build': round(time.monotonic() - t0_all, 1),
        'wall_s_total': round(place_wall_s + (time.monotonic() - t0_all), 1),
        'wall_s_tiles': round(time.monotonic() - t_tiles0, 1),
        'new_rxrx3_room_samples': [
            {'id': c['id'], 'count': c['count'], 'name': c['label'], 'pos_layout': new_tl['positions'][c['id']]}
            for c in new_clusters_json[:10]
        ],
    }
    (R2_B6 / 'b6_rxrx3_summary.json').write_text(json.dumps(summary, indent=1))
    log('B6 RxRx3 COMPLETE:', json.dumps(summary['tile_verification'], indent=1))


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
