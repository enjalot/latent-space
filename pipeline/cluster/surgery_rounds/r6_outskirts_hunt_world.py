"""Round 6 — Far-novel outskirt seeding selective 20M hunt world (`surgery-r6-outskirts-e3dbal-flat`).

Strictly isolated from all existing worlds and viewers:
  - Leaves `world-monet-v1-e3dbal-flat`, `surgery-r4-seq-e3dbal-flat`, `surgery-r5-seq-e3dbal-flat`,
    `surgery-r5-joined-e3dbal-flat`, and `surgery-r5-viewer` 100% untouched.
  - Writes fresh world to `/data2/hunt-lab/cluster/surgery-r6-outskirts-e3dbal-flat/` and
    dedicated viewer to `/data2/hunt-lab/cluster/surgery-r6-outskirts-viewer/`.
  - Uses exact Umeyama H2 -> scene/layout similarity transform for outskirt islands (and
    Umeyama-rotated local IDW offset for interior-docked near-novel rooms) with all 1,805
    MONET rooms hard-pinned (`0` displacement).
  - Builds standard `interior.py` interiors (UMAP + alpha=0.5 + TARGET_LEAF=74).
  - Zero external LLM API spend ($0.00):
      * Non-commercial datasets (`rxrx1`, `rxrx3`, `gz2`): local metadata naming only.
      * Commercial-safe datasets (`bl250k`, `nct_crc`, `prelinger`, `nih_cxr`): matched by
        maximum row-ID overlap against verified R5 (`surgery-r5-seq-e3dbal-flat`) and R4 rooms.
  - Symlinks all 1,805 untouched MONET rooms and 1,815 untouched KTX2 tile files, verifying
    SHA-256 byte-identity of every single one.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import io
import json
import math
import os
import shutil
import sys
import tempfile
import time
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from PIL import Image
from scipy.spatial import cKDTree

sys.path.insert(0, '/home/enjalot/code/latent-basemap')
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'naming'))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'pipeline' / 'world3d'))

from r2_b6_bl_hunt_world import (
    AUX,
    ROOT,
    SRC,
    SRC_NAME,
    SURGERY_DATA,
    T0_19M,
    basisu,
    build_shapes_and_wrap2_for_meta,
    cover_crop,
    link,
    log,
    sha256_file,
)
from r4_d4_seq_hunt_world import DS_CONFIG, _local_metadata_name
from r5_seq_hunt_world import (
    DS_PCA_PATHS,
    INTERIOR_BLEND_ALPHA,
    LATEST_VIEWER_SRC,
    _gather_vectors_for_rows,
)

DST_NAME = 'surgery-r6-outskirts-e3dbal-flat'
DST = ROOT / DST_NAME
VIEWER_DST = ROOT / 'surgery-r6-outskirts-viewer'
VIEWER_VER_TAG = '20261126213000'

R5_WORLD = ROOT / 'surgery-r5-seq-e3dbal-flat'
R5_NAMES = AUX / 'names' / 'surgery-r5-seq-e3dbal-flat' / 'names.json'
R6_END = SURGERY_DATA / 'r6_outskirts' / 'forward_end_state'
R6_HUNT = SURGERY_DATA / 'r6_outskirts' / 'hunt_world'
R6_FROZEN = SURGERY_DATA / 'frozen-settings-r6-outskirts.json'

_WORK_CTX: dict = {}


def _fit_umeyama(A: np.ndarray, B: np.ndarray) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
    """Fit isotropic similarity transform B ≈ scale * ((A - ma) @ R.T) + mb with det(R) = +1."""
    ma, mb = A.mean(axis=0), B.mean(axis=0)
    Ac, Bc = A - ma, B - mb
    H = (Ac.T @ Bc) / len(A)
    U, S, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    D = np.diag([1.0, 1.0, d])
    R = Vt.T @ D @ U.T
    scale = float(np.trace(np.diag(S) @ D) / max((Ac ** 2).sum() / len(A), 1e-12))
    return scale, R, ma, mb


def _interior_worker(job: tuple[int, int, str, np.ndarray]) -> dict:
    """CPU worker calling `interior.build_room_interior_from_vectors` directly."""
    os.environ['OMP_NUM_THREADS'] = '1'
    os.environ['NUMBA_NUM_THREADS'] = '1'
    bi, cid, ds_name, row_ids = job

    import interior as int_mod

    ctx = _WORK_CTX
    t0 = time.monotonic()
    pts = ctx['pos_arr'][row_ids].astype(np.float64)
    xg = _gather_vectors_for_rows(row_ids, ctx['ds_order'], ctx['ds_local_range'])

    res = int_mod.build_room_interior_from_vectors(
        cid_out=cid,
        rows=row_ids,
        xg=xg,
        seed=20261126 + cid,
        mode='umap',
        alpha=INTERIOR_BLEND_ALPHA,
        global_coords=pts,
        target_leaf=int_mod.TARGET_LEAF,
        per_leaf=int_mod.PER_LEAF,
    )

    row_ids_s = res['rows_s'].astype(np.int32)
    y_s = res['y_s']
    leaves_meta = res['leaves']
    tiles = res['tiles']
    landmarks = res['landmarks']
    g = res['grid']
    all_paths = ctx['all_paths']
    dst = ctx['dst']
    refs_dst = ctx['refs_dst']
    row_offs = ctx['row_offs']
    row_lens = ctx['row_lens']
    all_shards_np = ctx['all_shards_np']

    t_atlas0 = time.monotonic()
    per_page = int_mod.PAGE * int_mod.PAGE
    n_pages = max(1, math.ceil(len(tiles) / per_page))
    r_files = []
    for pg in range(n_pages):
        chunk = tiles[pg * per_page:(pg + 1) * per_page]
        rws = max(1, (len(chunk) + int_mod.PAGE - 1) // int_mod.PAGE)
        sheet = Image.new('RGB', (int_mod.PAGE * int_mod.TILE, rws * int_mod.TILE), (20, 16, 14))
        for ti, gi in enumerate(chunk):
            try:
                with Image.open(all_paths[int(gi)]) as im:
                    im64 = cover_crop(im.convert('RGB'), int_mod.TILE)
            except Exception:
                im64 = Image.new('RGB', (int_mod.TILE, int_mod.TILE), (28, 24, 22))
            sheet.paste(im64, ((ti % int_mod.PAGE) * int_mod.TILE, (ti // int_mod.PAGE) * int_mod.TILE))
        ap = dst / 'atlas' / f'{cid}-{pg}.webp'
        sheet.save(ap, format='WEBP', quality=76, method=4)
        r_files.append(ap)
    atlas_s = time.monotonic() - t_atlas0

    xyz_i16 = np.clip(np.round(y_s * 32767.0), -32767, 32767).astype('<i2')
    bp = dst / 'clusters' / f'{cid}.bin'
    with open(bp, 'wb') as f:
        f.write(row_ids_s.astype('<u4').tobytes())
        f.write(xyz_i16.tobytes())
    r_files.append(bp)

    int_meta = {
        'id': int(cid),
        'count': int(len(row_ids_s)),
        'grid': int(g),
        'leafCount': len(leaves_meta),
        'tileSize': int_mod.TILE,
        'tilesPerSide': int_mod.PAGE,
        'atlasPages': int(n_pages),
        'atlasTiles': int(len(tiles)),
        'perLeaf': int_mod.PER_LEAF,
        'leaves': leaves_meta,
        'landmarks': landmarks,
    }
    jp = dst / 'clusters' / f'{cid}.json'
    jp.write_text(json.dumps(int_meta, separators=(',', ':')))
    r_files.append(jp)

    rfp = refs_dst / f'{cid}.bin'
    with open(rfp, 'wb') as f:
        f.write(row_offs[row_ids_s].astype('<u4').tobytes())
        f.write(row_lens[row_ids_s].astype('<u2').tobytes())
        f.write(all_shards_np[row_ids_s].astype('<u2').tobytes())
    r_files.append(rfp)

    rep_ids = []
    seen_r = set()
    for lv in sorted(leaves_meta, key=lambda x: -x['count']):
        for si in lv['sample']:
            gi = int(row_ids_s[si])
            if gi not in seen_r:
                seen_r.add(gi)
                rep_ids.append(gi)
            if len(rep_ids) >= 64:
                break
        if len(rep_ids) >= 64:
            break
    while len(rep_ids) < 64:
        rep_ids += rep_ids[:64 - len(rep_ids)]

    mos = Image.new('RGB', (256, 256), (20, 16, 14))
    for mi, gi in enumerate(rep_ids[:16]):
        try:
            with Image.open(all_paths[gi]) as im:
                mos.paste(cover_crop(im.convert('RGB'), 64), ((mi % 4) * 64, (mi // 4) * 64))
        except Exception:
            pass
    mp = dst / 'mosaic' / f'{cid}.webp'
    mos.save(mp, format='WEBP', quality=82)
    r_files.append(mp)

    sh_e, sh_b, wr_b, w2_e, w2_b = build_shapes_and_wrap2_for_meta(int_meta)
    lc = np.array([l['count'] for l in leaves_meta], dtype=np.int64)
    return {
        'bi': bi,
        'cid': int(cid),
        'dataset': ds_name,
        'count': int(len(row_ids_s)),
        'grid': int(g),
        'leaf_count': len(leaves_meta),
        'max_leaf': int(lc.max()),
        'max_leaf_share': round(float(lc.max() / max(1, len(row_ids_s))), 4),
        'landmarks_count': len(landmarks),
        'atlas_pages': int(n_pages),
        'atlas_tiles': int(len(tiles)),
        'used_fallback': bool(res['used_fallback']),
        'fallback_reason': res['fallback_reason'],
        'layout_s': float(res['layout_seconds']),
        'atlas_s': round(atlas_s, 2),
        'total_s': round(time.monotonic() - t0, 2),
        'rep_ids': rep_ids[:64],
        'r_files_count': len(r_files),
        'r_files_bytes': int(sum(p.stat().st_size for p in r_files)),
        'sh_e': sh_e,
        'sh_b': sh_b,
        'wr_b': wr_b,
        'w2_e': w2_e,
        'w2_b': w2_b,
    }


def stage_viewer():
    """Stage dedicated viewer at `/data2/hunt-lab/cluster/surgery-r6-outskirts-viewer/` with
    both R6 Outskirts (default) and R5 Baseline registered for instant side-by-side comparison."""
    if VIEWER_DST.exists():
        shutil.rmtree(VIEWER_DST)
    shutil.copytree(LATEST_VIEWER_SRC, VIEWER_DST)

    old_v_dirs = [p for p in (VIEWER_DST / 'v').iterdir() if p.is_dir()]
    assert len(old_v_dirs) == 1, f'Expected 1 v/ subdir in {LATEST_VIEWER_SRC}, found {old_v_dirs}'
    old_ver = old_v_dirs[0].name
    new_v_dir = VIEWER_DST / 'v' / VIEWER_VER_TAG
    old_v_dirs[0].rename(new_v_dir)

    for wj in (VIEWER_DST / 'world.js', new_v_dir / 'world.js'):
        if not wj.exists():
            continue
        txt = wj.read_text()
        assert "'world-monet-104m-voronoi-flat':" in txt, f'Unexpected world.js layout in {wj}'
        txt = txt.replace(
            "  'world-v3-voronoi': 'British Library · map-aligned (Voronoi) cut · 138 clusters · refined interiors · keeps 77.5% of true neighbours together',",
            f"  '{DST_NAME}': 'MONET 19.3M + 7 Domains · Local Surgery R6 Outskirts (far-novel coastal islands + standard interiors)',\n"
            "  'world-v3-voronoi': 'British Library · map-aligned (Voronoi) cut · 138 clusters · refined interiors · keeps 77.5% of true neighbours together',",
        )
        txt = txt.replace(
            "export const MONET_WORLDS = ['world-monet-104m-voronoi-flat'];",
            f"export const MONET_WORLDS = ['{DST_NAME}', 'surgery-r5-joined-e3dbal-flat', 'world-monet-104m-voronoi-flat'];",
        )
        txt = txt.replace(
            "export const BUNDLE_SHORT = { 'surgery-r5-joined-e3dbal-flat':",
            f"export const BUNDLE_SHORT = {{ '{DST_NAME}': 'MONET + 7 Domains R6 Outskirts', 'surgery-r5-joined-e3dbal-flat':",
        )
        txt = txt.replace(
            "export const BUNDLE_SHORT = { 'world-v3-voronoi': 'BL · Voronoi',",
            f"export const BUNDLE_SHORT = {{ '{DST_NAME}': 'MONET + 7 Domains R6 Outskirts', 'world-v3-voronoi': 'BL · Voronoi',",
        )
        if 'WORLD_SHARDS' not in txt:
            old_thumb = "export async function fetchThumb(ref, signal) {\n  if (ref.monet && !ref.len) throw new Error('no thumbnail for this image');\n  const url = ref.monet ? `${MONET_THUMBS}${String(ref.shard).padStart(4, '0')}.blob` : `${AUX_ROOT}thumbs/bl/${SUBSETS[ref.subset]}/${String(ref.shard).padStart(5, '0')}.blob`;"
            new_thumb = (
                "export async function fetchThumb(ref, signal) {\n"
                "  if (ref.monet && !ref.len) throw new Error('no thumbnail for this image');\n"
                f"  const surgeryWorld = (new URLSearchParams(location.hash.slice(1)).get('world') || '{DST_NAME}').split('/sub/')[0];\n"
                f"  const blobWorld = surgeryWorld.startsWith('surgery-') ? surgeryWorld : '{DST_NAME}';\n"
                "  const url = ref.monet ? (ref.shard >= 65529 ? `${DATA_ROOT}${blobWorld}/thumbs-${ref.shard}.blob` : `${MONET_THUMBS}${String(ref.shard).padStart(4, '0')}.blob`) : `${AUX_ROOT}thumbs/bl/${SUBSETS[ref.subset]}/${String(ref.shard).padStart(5, '0')}.blob`;"
            )
            assert old_thumb in txt, f'Could not find fetchThumb snippet in {wj}'
            txt = txt.replace(old_thumb, new_thumb)
        wj.write_text(txt)

    for kj in (VIEWER_DST / 'knobs.js', new_v_dir / 'knobs.js'):
        if not kj.exists():
            continue
        txt = kj.read_text()
        txt = txt.replace("def: 'world-v3-voronoi'", f"def: '{DST_NAME}'")
        txt = txt.replace(
            "if (item.key === 'world' && item.options.includes(raw.split('/sub/')[0])) return raw;",
            "if (item.key === 'world' && /^[a-z0-9-]+(\\/sub\\/\\d+)?$/i.test(raw)) return raw;",
        )
        kj.write_text(txt)

    for hp in VIEWER_DST.glob('*.html'):
        txt = hp.read_text().replace(old_ver, VIEWER_VER_TAG)
        if hp.name == 'index.html':
            txt = txt.replace(
                '<script type="importmap">',
                f"<script>window.TILES_TIER='web'; if (!location.hash) history.replaceState(null, '', '#world={DST_NAME}');</script>\n<script type=\"importmap\">",
            )
        hp.write_text(txt)

    for root, dirs, files in os.walk(VIEWER_DST):
        os.chmod(root, 0o755)
        for f in files:
            os.chmod(Path(root) / f, 0o644)
    log(f'R6 staged dedicated viewer ({old_ver} -> {VIEWER_VER_TAG}) at {VIEWER_DST}')


def run_place():
    """Stage 1 (PY_OCT): Map R6 balanced forward_end_state new rooms into e3dbal-flat scene & layout
    coordinates using Umeyama alignment (outskirt islands keep exact coastal rim geometry; interior
    near-novel rooms dock beside their local MONET relatives) with all 1,805 MONET rooms hard-pinned."""
    t0 = time.monotonic()
    R6_HUNT.mkdir(parents=True, exist_ok=True)
    from experiments.local_surgery_20261123.r2_b2_creep_24r import space_rooms_r2
    from experiments.local_surgery_20261123.r4_settings import verify_run_settings

    man = json.loads((R6_END / 'arrival_manifest.json').read_text())
    verify_run_settings(man, R6_FROZEN, context='r6_hunt_place_manifest')
    rr_arr = np.load(R6_END / 'row_room_arrivals.i32.npy')
    rcen_h2 = np.load(R6_END / 'rcen.f64.npy')
    n0 = int(man['n_monet_rows'])
    placement_modes = man['placement_modes']

    new_rooms_meta = []
    for ds_name in man['order']:
        ga, gb = man['arrived_slices'][ds_name]
        ra, rb = man['arrived_rooms'][ds_name]
        la, lb = ga - n0, gb - n0
        for h2_rid in range(ra, rb):
            loc_rows = np.flatnonzero(rr_arr == h2_rid)
            if len(loc_rows) == 0:
                continue
            ds_mask = (loc_rows >= la) & (loc_rows < lb)
            if int(ds_mask.sum()) == 0:
                continue
            new_rooms_meta.append({
                'h2_rid': int(h2_rid),
                'dataset': ds_name,
                'placement_mode': placement_modes.get(ds_name, 'interior_1c'),
                'count': int(len(loc_rows)),
                'h2_center': rcen_h2[h2_rid].tolist(),
            })
    k_new = len(new_rooms_meta)
    log(f'R6 place: {k_new} balanced new rooms across {len(man["order"])} arriving domains')

    src_top = json.loads((SRC / 'top.json').read_text())
    src_clusters = src_top['clusters']
    n_orig = len(src_clusters)
    assert n_orig == 1805

    pos_t0 = np.load(T0_19M / 'pos_t0.f32.npy')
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

    # Fit exact Umeyama similarity transforms H2 -> scene & H2 -> layout (proper 3D rotation!)
    scale_sc, R_sc, ma_h2, mb_sc = _fit_umeyama(e3_pos_h2, e3_pos_scene)
    scale_ly, R_ly, _, mb_ly = _fit_umeyama(e3_pos_h2, e3_pos_layout)
    h2_tree = cKDTree(e3_pos_h2)

    new_pos_scene = np.zeros((k_new, 3), dtype=np.float64)
    new_pos_layout = np.zeros((k_new, 3), dtype=np.float64)
    new_near_monet = np.zeros((k_new, 5), dtype=np.int32)
    for bi, rm in enumerate(new_rooms_meta):
        hc = np.asarray(rm['h2_center'], dtype=np.float64)
        d5, idx5 = h2_tree.query(hc, k=5)
        new_near_monet[bi] = [int(src_clusters[int(j)]['id']) for j in idx5]
        if rm['placement_mode'] == 'interior_1c':
            # Local 5-NN IDW anchor + Umeyama-rotated offset keeps near-novel rooms docked cleanly inside MONET
            w5 = 1.0 / np.maximum(d5, 1e-4) ** 2; w5 /= w5.sum()
            off_h2 = hc - (w5[:, None] * e3_pos_h2[idx5]).sum(axis=0)
            new_pos_scene[bi] = (w5[:, None] * e3_pos_scene[idx5]).sum(axis=0) + (off_h2 @ R_sc.T) * scale_sc
            new_pos_layout[bi] = (w5[:, None] * e3_pos_layout[idx5]).sum(axis=0) + (off_h2 @ R_ly.T) * scale_ly
        else:
            # Outskirt island: exact Umeyama preserves exact coastal ring radius, island shape, and separation!
            new_pos_scene[bi] = scale_sc * ((hc - ma_h2) @ R_sc.T) + mb_sc
            new_pos_layout[bi] = scale_ly * ((hc - ma_h2) @ R_ly.T) + mb_ly

    per_image = sum(4.19 * (c['radius'] ** 3) for c in src_clusters) / sum(c['count'] for c in src_clusters)
    S_spread = float(src_top['tilesLayout']['spread'])
    orig_r_ly = np.array([(c['count'] * per_image / 4.19) ** (1 / 3) * S_spread * 1.75 for c in src_clusters], dtype=np.float64)
    new_r_scene = np.array([(float(rm['count']) * per_image / 4.19) ** (1 / 3) for rm in new_rooms_meta], dtype=np.float64)
    new_r_ly = new_r_scene * S_spread * 1.75

    all_ly_init = np.vstack([e3_pos_layout, new_pos_layout])
    all_r_ly = np.concatenate([orig_r_ly, new_r_ly])
    fm_pin = np.zeros(n_orig + k_new, dtype=bool); fm_pin[:n_orig] = True
    all_ly_spaced = space_rooms_r2(all_ly_init, all_r_ly, scale=1.0, gap=1.35, fixed_mask=fm_pin, hard_pin=True, max_iter=500)
    assert np.array_equal(all_ly_spaced[:n_orig], e3_pos_layout), 'Existing MONET room moved!'

    # Log viewer-layout domain centers & pairwise distances for verification
    ly_com = e3_pos_layout.mean(axis=0)
    for ds_name in man['order']:
        idxs = [n_orig + bi for bi, rm in enumerate(new_rooms_meta) if rm['dataset'] == ds_name]
        if not idxs:
            continue
        ctr = all_ly_spaced[idxs].mean(axis=0)
        r_com = float(np.linalg.norm(ctr - ly_com))
        d_monet = float(np.linalg.norm(e3_pos_layout - ctr[None, :], axis=1).min())
        log(f'  layout {ds_name:10s} ({len(idxs):2d} rooms): ctr={np.round(ctr,1).tolist()} dist_to_com={r_com:.1f} nearest_monet={d_monet:.1f}')

    (R6_HUNT / 'new_rooms_meta.json').write_text(json.dumps(new_rooms_meta, indent=1))
    np.savez(
        R6_HUNT / 'r6_state.npz',
        new_pos_scene=new_pos_scene,
        new_r_scene=new_r_scene,
        new_near_monet=new_near_monet,
        all_ly_spaced=all_ly_spaced,
        place_wall_s=np.float64(time.monotonic() - t0),
    )
    log(f'R6 stage place DONE in {time.monotonic() - t0:.1f}s: 0/1,805 MONET rooms moved; {k_new} balanced new rooms placed.')


def _load_r5_room_memberships_by_ds() -> dict[str, list[tuple[int, set[int], dict]]]:
    """Load exact row-ID sets and verified names for Round 5's new rooms grouped by dataset."""
    r5_top = json.loads((R5_WORLD / 'top.json').read_text())
    r5_names = json.loads(R5_NAMES.read_text())['clusters']
    by_ds: dict[str, list[tuple[int, set[int], dict]]] = {}
    for ci in range(1805, len(r5_top['clusters'])):
        cl = r5_top['clusters'][ci]
        cid = int(cl['id'])
        n_c = int(cl['count'])
        ds_name = cl['labels'][1] if len(cl.get('labels', [])) > 1 else 'unknown'
        raw = (R5_WORLD / 'clusters' / f'{cid}.bin').read_bytes()
        rids = np.frombuffer(raw[:4 * n_c], dtype='<u4')
        by_ds.setdefault(ds_name, []).append((cid, set(int(x) for x in rids), r5_names[ci]))
    return by_ds


def _assign_zero_cost_names(
    naming_items: list[dict],
    room_rows_list: list[np.ndarray],
    r5_by_ds: dict[str, list[tuple[int, set[int], dict]]],
) -> tuple[dict[int, dict], dict[str, int]]:
    """Assign crisp names at $0.00 external API spend:
    - Non-commercial datasets (`rxrx1`, `rxrx3`, `gz2`): `_local_metadata_name` (exact R5 rule).
    - Commercial-safe datasets (`bl250k`, `nct_crc`, `prelinger`, `nih_cxr`): match to verified R5
      Haiku names by highest row-ID overlap (greedy 1-to-1 first, then best-overlap with distinct
      roman numeral suffix if a dataset split into extra rooms).
    """
    out: dict[int, dict] = {}
    stats = {'reused_exact_r5': 0, 'reused_overlap_r5': 0, 'local_metadata': 0}

    # Group commercial items by dataset for clean greedy 1-to-1 R5 name matching
    comm_by_ds: dict[str, list[tuple[dict, set[int]]]] = {}
    for it, row_ids in zip(naming_items, room_rows_list):
        if not it['commercial_ok']:
            out[it['cid']] = _local_metadata_name(it['dataset'], it['idx_in_ds'], it['lab_vals'], it['count'])
            stats['local_metadata'] += 1
        else:
            comm_by_ds.setdefault(it['dataset'], []).append((it, set(int(x) for x in row_ids)))

    roman = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII']
    for ds_name, items_ds in comm_by_ds.items():
        r5_list = r5_by_ds.get(ds_name, [])
        # Score all (r6_cid, r5_idx) pairs by Jaccard & overlap
        pairs = []
        for idx6, (it, s6) in enumerate(items_ds):
            for idx5, (r5_cid, s5, r5_nm) in enumerate(r5_list):
                ov = len(s6 & s5)
                jacc = ov / max(1, len(s6 | s5))
                exact = (s6 == s5)
                pairs.append((exact, jacc, ov, idx6, idx5))
        pairs.sort(reverse=True)

        assigned6: dict[int, tuple[int, bool, float]] = {}
        used5: set[int] = set()
        # Pass 1: greedy 1-to-1 matching
        for exact, jacc, ov, idx6, idx5 in pairs:
            if idx6 in assigned6 or idx5 in used5:
                continue
            assigned6[idx6] = (idx5, exact, jacc)
            used5.add(idx5)
        # Pass 2: any remaining R6 rooms (when R6 has more rooms than R5) take best-overlap R5 room
        for exact, jacc, ov, idx6, idx5 in pairs:
            if idx6 in assigned6:
                continue
            assigned6[idx6] = (idx5, False, jacc)

        # Deduplicate names cleanly if Pass 2 reused an R5 name
        name_counts: dict[str, int] = {}
        for idx6, (it, _) in enumerate(items_ds):
            if idx6 in assigned6:
                idx5, exact, jacc = assigned6[idx6]
                r5_cid, _, r5_nm = r5_list[idx5]
                base_name = r5_nm['name']
                name_counts[base_name] = name_counts.get(base_name, 0) + 1
                cnt = name_counts[base_name]
                final_name = base_name if cnt == 1 else f'{base_name} {roman[min(cnt - 1, len(roman) - 1)]}'
                out[it['cid']] = {
                    'name': final_name,
                    'description': r5_nm.get('description', it['hint']),
                    'source': f'reused_r5_exact_{r5_cid}' if exact else f'reused_r5_overlap_{r5_cid}_j{jacc:.2f}',
                }
                if exact:
                    stats['reused_exact_r5'] += 1
                else:
                    stats['reused_overlap_r5'] += 1
            else:
                out[it['cid']] = {
                    'name': f'{DS_CONFIG[ds_name]["pretty"]} {it["idx_in_ds"] + 1}',
                    'description': it['hint'],
                    'source': 'local_fallback',
                }
                stats['local_metadata'] += 1
    return out, stats


def run_build(workers: int = 10):
    """Stage 2 (PY_HUNT): selective world build with standard `interior.py` interiors, zero-cost
    R5-matched + local metadata naming, selective KTX2 tiles, and strict SHA-256 verification."""
    t0_all = time.monotonic()
    R6_HUNT.mkdir(parents=True, exist_ok=True)
    DST.mkdir(parents=True, exist_ok=True)
    (DST / 'clusters').mkdir(exist_ok=True)
    (DST / 'atlas').mkdir(exist_ok=True)
    (DST / 'mosaic').mkdir(exist_ok=True)

    man = json.loads((R6_END / 'arrival_manifest.json').read_text())
    new_rooms_meta = json.loads((R6_HUNT / 'new_rooms_meta.json').read_text())
    st = np.load(R6_HUNT / 'r6_state.npz')
    new_pos_scene = st['new_pos_scene']
    new_r_scene = st['new_r_scene']
    new_near_monet = st['new_near_monet'].tolist()
    all_ly_spaced = st['all_ly_spaced']
    place_wall_s = float(st['place_wall_s'])
    k_new = len(new_rooms_meta)

    pos_arr = np.load(R6_END / 'pos_arrivals.f32.npy')
    rr_arr = np.load(R6_END / 'row_room_arrivals.i32.npy')

    all_paths = []
    all_labels = []
    all_shards = []
    ds_local_range = {}
    cur_loc = 0
    for ds_name in man['order']:
        cfg = DS_CONFIG[ds_name]
        tb = pq.read_table(cfg['meta'], columns=['path', cfg['lcol']])
        ps = tb['path'].to_pylist()
        ls = [str(x) for x in tb[cfg['lcol']].to_pylist()]
        ds_local_range[ds_name] = (cur_loc, cur_loc + len(ps))
        all_paths.extend(ps)
        all_labels.extend(ls)
        all_shards.extend([cfg['shard']] * len(ps))
        cur_loc += len(ps)
    assert len(all_paths) == len(pos_arr), (len(all_paths), len(pos_arr))
    all_shards_np = np.asarray(all_shards, dtype=np.uint16)

    src_top = json.loads((SRC / 'top.json').read_text())
    src_clusters = src_top['clusters']
    n_orig = len(src_clusters)
    n_total_rooms = n_orig + k_new

    # Step 2: Symlink ALL 1,805 untouched MONET rooms!
    log('R6 Step 2: Symlinking all 1,805 untouched MONET rooms...')
    refs_dst = AUX / DST_NAME / 'refs'
    refs_dst.mkdir(parents=True, exist_ok=True)
    for c in src_clusters:
        cid = c['id']
        for rel in (c['interior']['bin'], c['interior']['meta'], c['mosaic']):
            link(SRC / rel, DST / rel)
        for p in range(c['interior']['atlasPages']):
            link(SRC / 'atlas' / f'{cid}-{p}.webp', DST / 'atlas' / f'{cid}-{p}.webp')
        link(AUX / SRC_NAME / 'refs' / f'{cid}.bin', refs_dst / f'{cid}.bin')

    # Step 3: Pack per-dataset WebP thumbnail blobs for rows landing in new rooms
    used_row_indices_by_ds = {ds: [] for ds in man['order']}
    room_rows_list = []
    for rm in new_rooms_meta:
        h2_rid = rm['h2_rid']
        loc_rows = np.flatnonzero(rr_arr == h2_rid).astype(np.int32)
        room_rows_list.append(loc_rows)
        for ds_name in man['order']:
            la, lb = ds_local_range[ds_name]
            sub = loc_rows[(loc_rows >= la) & (loc_rows < lb)]
            if len(sub) > 0:
                used_row_indices_by_ds[ds_name].append(sub)

    row_offs = np.zeros(len(all_paths), dtype=np.uint32)
    row_lens = np.zeros(len(all_paths), dtype=np.uint16)
    blob_bytes_by_ds = {}
    t_blob0 = time.monotonic()

    def _pack_one_img(idx: int) -> tuple[int, bytes]:
        try:
            with Image.open(all_paths[idx]) as im:
                im256 = cover_crop(im.convert('RGB'), 256)
                buf = io.BytesIO()
                im256.save(buf, format='WEBP', quality=76)
                raw = buf.getvalue()
        except Exception:
            buf = io.BytesIO()
            Image.new('RGB', (256, 256), (28, 24, 22)).save(buf, format='WEBP', quality=76)
            raw = buf.getvalue()
        if len(raw) > 65535:
            buf = io.BytesIO()
            Image.open(io.BytesIO(raw)).save(buf, format='WEBP', quality=50)
            raw = buf.getvalue()[:65535]
        return idx, raw

    for ds_name in man['order']:
        sh_id = DS_CONFIG[ds_name]['shard']
        blob_p = DST / f'thumbs-{sh_id}.blob'
        chunks = used_row_indices_by_ds[ds_name]
        u_rows = np.unique(np.concatenate(chunks)) if chunks else np.zeros(0, np.int32)
        cursor = 0
        with open(blob_p, 'wb') as bf, ThreadPoolExecutor(max_workers=10) as ex:
            for r_idx, raw in ex.map(_pack_one_img, [int(x) for x in u_rows], chunksize=128):
                row_offs[r_idx] = cursor
                row_lens[r_idx] = len(raw)
                bf.write(raw)
                cursor += len(raw)
        blob_bytes_by_ds[ds_name] = int(blob_p.stat().st_size)
        log(f'R6 packed {ds_name} (shard {sh_id}): {len(u_rows):,} thumbs -> {blob_bytes_by_ds[ds_name]/1e6:.1f} MB')
    blob_wall_s = time.monotonic() - t_blob0

    # Step 4: Build standard interiors in parallel via `interior.py`
    log(f'R6 Step 4: Building {k_new} standard interiors via interior.py (workers={workers})...')
    t_int0 = time.monotonic()
    _WORK_CTX.clear()
    _WORK_CTX.update(
        pos_arr=pos_arr,
        ds_order=list(man['order']),
        ds_local_range=ds_local_range,
        all_paths=all_paths,
        dst=DST,
        refs_dst=refs_dst,
        row_offs=row_offs,
        row_lens=row_lens,
        all_shards_np=all_shards_np,
    )
    jobs = [(bi, n_orig + bi, rm['dataset'], room_rows_list[bi]) for bi, rm in enumerate(new_rooms_meta)]
    jobs_sorted = sorted(jobs, key=lambda j: -len(j[3]))
    results_by_bi = {}
    with get_context('fork').Pool(workers) as pool:
        for res in pool.imap_unordered(_interior_worker, jobs_sorted, chunksize=1):
            results_by_bi[res['bi']] = res
            done_n = len(results_by_bi)
            if done_n % 10 == 0 or done_n == k_new or res['used_fallback']:
                log(
                    f'  interior {done_n:2d}/{k_new} cid={res["cid"]} ({res["dataset"]}) '
                    f'n={res["count"]:,} g={res["grid"]} leaves={res["leaf_count"]} '
                    f'fallback={res["used_fallback"]} total={res["total_s"]}s'
                )
    interiors_wall_s = time.monotonic() - t_int0
    fallback_rooms = [
        {'cid': r['cid'], 'dataset': r['dataset'], 'count': r['count'], 'reason': r['fallback_reason']}
        for r in sorted(results_by_bi.values(), key=lambda x: x['cid'])
        if r['used_fallback']
    ]
    log(f'R6 interiors DONE in {interiors_wall_s:.1f}s wall; fallbacks={len(fallback_rooms)}')

    # Step 5: Assemble sidecars + $0.00 naming (R5 overlap match + local metadata)
    src_shapes_j = json.loads((AUX / 'shapes' / SRC_NAME / 'shapes.json').read_text())['clusters']
    src_shapes_b = bytearray((AUX / 'shapes' / SRC_NAME / 'shapes.bin').read_bytes())
    src_wrap_b = bytearray((AUX / 'shapes' / SRC_NAME / 'wrap.bin').read_bytes())
    src_wrap2_j = json.loads((AUX / 'shapes' / SRC_NAME / 'wrap2.json').read_text())['clusters']
    src_wrap2_b = bytearray((AUX / 'shapes' / SRC_NAME / 'wrap2.bin').read_bytes())
    src_hulls_j = json.loads((AUX / 'map' / SRC_NAME / 'hulls.json').read_text())['hulls']
    src_names_j = json.loads((AUX / 'names' / SRC_NAME / 'names.json').read_text())['clusters']

    new_clusters_json = []
    new_tile_rows = {}
    naming_items = []
    ds_room_counters = {}
    total_new_rows_in_rooms = 0

    for bi, (rm, row_ids) in enumerate(zip(new_rooms_meta, room_rows_list)):
        cid = n_orig + bi
        ds_name = rm['dataset']
        cfg = DS_CONFIG[ds_name]
        idx_in_ds = ds_room_counters.get(ds_name, 0)
        ds_room_counters[ds_name] = idx_in_ds + 1
        res = results_by_bi[bi]
        n_c = len(row_ids)
        total_new_rows_in_rooms += n_c

        rep_ids = res['rep_ids']
        new_tile_rows[cid] = [all_paths[i] for i in rep_ids[:64]]

        sh_e = dict(res['sh_e'])
        sh_e['off'] = len(src_shapes_b) // 4
        sh_e['w'] = dict(sh_e['w'], off=len(src_wrap_b) // 4)
        src_shapes_b += res['sh_b']
        src_wrap_b += res['wr_b']
        src_shapes_j.append(sh_e)

        w2_e = {
            'g': res['w2_e']['g'],
            'n': res['w2_e']['n'],
            't': dict(res['w2_e']['t'], off=len(src_wrap2_b) // 4),
            'r': dict(res['w2_e']['r'], off=(len(src_wrap2_b) + res['w2_e']['t']['n'] * 4) // 4),
        }
        src_wrap2_b += res['w2_b']
        src_wrap2_j.append(w2_e)

        src_hulls_j.append(dict(
            c=[round(float(v), 5) for v in new_pos_scene[bi]],
            r=round(max(float(new_r_scene[bi]) * 0.5, 1e-3), 5),
            inr=0.5,
            v=[1, 0, 0, -1, 0, 0, 0, 1, 0, 0, 0, 1],
            f=[0, 2, 3, 1, 3, 2, 0, 1, 2, 0, 3, 1],
            purity=0,
            coverage=0.3,
        ))

        lab_vals = [all_labels[int(i)] for i in row_ids]
        vals_s, cnts_s = np.unique(lab_vals, return_counts=True)
        hint = f'{cfg["pretty"]} images: ' + ', '.join(
            f'{v} ({100 * c / len(row_ids):.0f}%)' for c, v in sorted(zip(cnts_s, vals_s), reverse=True)[:3]
        )
        naming_items.append({
            'bi': bi, 'cid': cid, 'dataset': ds_name, 'idx_in_ds': idx_in_ds,
            'commercial_ok': cfg['commercial_ok'], 'count': int(n_c),
            'hint': hint, 'lab_vals': lab_vals,
        })

        new_clusters_json.append({
            'id': cid, 'kind': 'cluster', 'count': int(n_c), 'color': cfg['color'],
            'label': f'{cfg["pretty"]} {idx_in_ds + 1}', 'labels': [cfg['pretty'], ds_name],
            'reps': rep_ids[:16], 'mosaicRows': rep_ids[:16], 'mosaic': f'mosaic/{cid}.webp',
            'neighbours': new_near_monet[bi],
            'interior': {
                'bin': f'clusters/{cid}.bin', 'meta': f'clusters/{cid}.json',
                'grid': res['grid'], 'leaves': res['leaf_count'],
                'atlasPages': res['atlas_pages'], 'atlasTiles': res['atlas_tiles'],
            },
            'pos': [round(float(v), 5) for v in new_pos_scene[bi]],
            'radius': round(float(new_r_scene[bi]), 5),
            'axes': [1, 1, 1], 'rot': [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            'blob': [1.0] * 42, 'container': 999,
        })

    t_name0 = time.monotonic()
    r5_by_ds = _load_r5_room_memberships_by_ds()
    names_by_cid, name_stats = _assign_zero_cost_names(naming_items, room_rows_list, r5_by_ds)
    for bi, it in enumerate(naming_items):
        res_n = names_by_cid[it['cid']]
        new_clusters_json[bi]['label'] = res_n['name']
        src_names_j.append({'name': res_n['name'], 'description': res_n.get('description', ''), 'named': 1, 'cores': []})
    naming_wall_s = time.monotonic() - t_name0
    log(f'R6 zero-cost naming done ($0.00): {name_stats}')

    # Step 6: Write shared monolithic sidecars
    all_clusters = src_clusters + new_clusters_json
    cols_top = math.ceil(math.sqrt(n_total_rooms))

    def build_mosaic_atlas(cell: int, out_p: Path):
        rows_a = math.ceil(n_total_rooms / cols_top)
        sh = Image.new('RGB', (cols_top * cell, rows_a * cell), (20, 16, 14))
        for i, c in enumerate(all_clusters):
            sh.paste(
                Image.open(DST / c['mosaic']).convert('RGB').resize((cell, cell), Image.Resampling.LANCZOS),
                ((i % cols_top) * cell, (i // cols_top) * cell),
            )
        out_p.parent.mkdir(parents=True, exist_ok=True)
        sh.save(out_p, quality=80, method=4)
        return cols_top, sh.size, out_p.stat().st_size

    tc, _, _ = build_mosaic_atlas(64, DST / 'top-atlas.webp')
    fc, fsz, fb = build_mosaic_atlas(128, AUX / 'faces' / DST_NAME / 'faces.webp')
    (AUX / 'faces' / DST_NAME / 'faces.json').write_text(
        json.dumps(dict(cellPx=128, cols=fc, tiles=4, width=fsz[0], height=fsz[1], bytes=fb))
    )

    new_top = dict(src_top)
    new_top['n'] = int(src_top['n']) + int(total_new_rows_in_rooms)
    new_top['k'] = n_total_rooms
    new_top['method'] = (
        f'Local Surgery R6 Outskirts (far-novel coastal island seeding + standard interior.py UMAP + '
        f'alpha={INTERIOR_BLEND_ALPHA} equal-mass blend + balanced rooms) adding {k_new} rooms across 7 domains to {SRC_NAME}'
    )
    new_top['topAtlas'] = dict(file='top-atlas.webp', cellPx=64, cellsPerSide=tc, tilesPerCell=4, note='cluster i of top.json is at column i % cellsPerSide')
    new_top['clusters'] = all_clusters
    new_tl = dict(src_top['tilesLayout'])
    new_tl['world'] = DST_NAME
    new_tl['positions'] = [[round(float(x), 4) for x in p] for p in all_ly_spaced]
    new_tl['note'] = f'Exact {SRC_NAME} positions pinned for 0..1804; {k_new} R6 outskirt-seeded balanced rooms spaced cleanly'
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
    (map_out / 'hulls.json').write_text(
        json.dumps(dict(stats=dict(keep=0.3, note='selective R6 outskirts update'), hulls=src_hulls_j), separators=(',', ':'))
    )
    nm_out = AUX / 'names' / DST_NAME; nm_out.mkdir(parents=True, exist_ok=True)
    (nm_out / 'names.json').write_text(
        json.dumps(
            dict(version=2, models={'caption': 'R5 verified name reuse (overlap-matched) + local metadata (NC); $0.00 API', 'name': 'reused_zero_cost'}, cores=[], clusters=src_names_j),
            separators=(',', ':'),
        )
    )

    # Step 7: Selective KTX2 Web Tiles (1,805 near + 10 mid-0..9 UNTOUCHED; build new near + mid-10.. + far + colour)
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
    mid_fits_8192 = bool(W_m <= 8192 and H_m <= 8192)

    orig_col = np.asarray(Image.open(src_tiles / 'colour.png').convert('RGB'))
    new_col = np.zeros((rows_m * cells_m, cols_m * cells_m, 3), dtype=np.uint8)
    new_col[:orig_col.shape[0], :orig_col.shape[1]] = orig_col

    def block_colours(arr_mid):
        a = (np.asarray(arr_mid, np.float32) / 255.0) ** 2.2
        a = a.reshape(cells_m, tpx_m, cells_m, tpx_m, 3).mean((1, 3))
        return (np.clip(a, 0, 1) ** (1 / 2.2) * 255.0 + 0.5).astype(np.uint8)

    mid_page_imgs = {}
    mid_page_meta = {}
    n_mid_pages_total = math.ceil(rows_m / 4)
    for pi in range(10, n_mid_pages_total):
        r_start = pi * 4
        r_end = min(rows_m, (pi + 1) * 4)
        y_p = r_start * bpx_m
        h_p = (r_end - r_start) * bpx_m
        mid_page_imgs[pi] = Image.new('RGB', (W_m, h_p), (20, 16, 14))
        mid_page_meta[pi] = {'y': y_p, 'h': h_p, 's_start': r_start * cols_m, 's_end': min(n_total_rooms, r_end * cols_m)}

    import monet_world as mw
    from build_tiles import block as tile_block, rows_of as tile_rows_of
    monet_img = mw.thumbs().image
    slot_to_ci = {s: i for i, s in enumerate(orig_slot)}
    for s in range(1720, n_orig):
        ci = slot_to_ci[s]
        rows64 = tile_rows_of(SRC_NAME, src_clusters[ci], cells_m * cells_m)
        mb = tile_block([monet_img(r, tpx_m) for r in rows64], cells_m, tpx_m)
        pi = (s // cols_m) // 4
        mid_page_imgs[pi].paste(mb, ((s % cols_m) * bpx_m, (s // cols_m) * bpx_m - mid_page_meta[pi]['y']))

    work_td = Path('/data2/hunt-lab/cluster/work/tiles')
    work_td.mkdir(parents=True, exist_ok=True)
    near_bytes_by_cid = {}
    far_tiles = {}
    with tempfile.TemporaryDirectory(dir=str(work_td)) as td:
        td_p = Path(td)
        for bi in range(k_new):
            cid = n_orig + bi
            slot = cid
            ims72 = []
            for p_img in new_tile_rows[cid]:
                try:
                    with Image.open(p_img) as im:
                        ims72.append(cover_crop(im.convert('RGB'), near_px))
                except Exception:
                    ims72.append(Image.new('RGB', (near_px, near_px), (28, 24, 22)))
            far_tiles[slot] = ims72[0].resize((far_px, far_px), Image.Resampling.LANCZOS)
            nb_im = tile_block(ims72, near_cells, near_px)
            png_n = td_p / f'near_{slot}.png'
            nb_im.save(png_n)
            out_n = dst_tiles / 'near' / f'{slot}.ktx2'
            basisu(png_n, out_n, 'etc1s', threads=2)
            near_bytes_by_cid[cid] = int(out_n.stat().st_size)

            mb_im = tile_block([im.resize((tpx_m, tpx_m), Image.Resampling.LANCZOS) for im in ims72], cells_m, tpx_m)
            pi = (slot // cols_m) // 4
            mid_page_imgs[pi].paste(mb_im, ((slot % cols_m) * bpx_m, (slot // cols_m) * bpx_m - mid_page_meta[pi]['y']))
            cy, cx = (slot // cols_m) * cells_m, (slot % cols_m) * cells_m
            new_col[cy:cy + cells_m, cx:cx + cells_m] = block_colours(mb_im)

        new_pages = list(src_man['mid']['pages'][:10])
        rebuilt_mid_files = []
        for pi in range(10, n_mid_pages_total):
            pm = td_p / f'mid-{pi}.png'
            mid_page_imgs[pi].save(pm)
            out_m = dst_tiles / f'mid-{pi}.ktx2'
            basisu(pm, out_m, 'etc1s', threads=4)
            rebuilt_mid_files.append(Path(f'mid-{pi}.ktx2'))
            new_pages.append(dict(
                file=f'mid-{pi}.ktx2', y=mid_page_meta[pi]['y'], h=mid_page_meta[pi]['h'],
                bytes=int(out_m.stat().st_size), blocks=[mid_page_meta[pi]['s_start'], mid_page_meta[pi]['s_end']],
            ))

        fcols = math.ceil(math.sqrt(n_total_rooms))
        frows = math.ceil(n_total_rooms / fcols)
        far_im = Image.new('RGB', (fcols * far_px, frows * far_px), (20, 16, 14))
        for ci in range(n_orig):
            s = orig_slot[ci]
            with Image.open(DST / src_clusters[ci]['mosaic']) as m_im:
                tile0 = m_im.crop((0, 0, 64, 64)).resize((far_px, far_px), Image.Resampling.LANCZOS)
            far_im.paste(tile0, ((s % fcols) * far_px, (s // fcols) * far_px))
        for bi in range(k_new):
            s = n_orig + bi
            far_im.paste(far_tiles[s], ((s % fcols) * far_px, (s // fcols) * far_px))
        p_far = td_p / 'far.png'
        far_im.save(p_far)
        basisu(p_far, dst_tiles / 'far.ktx2', 'etc1s', threads=4)

    Image.fromarray(new_col).save(dst_tiles / 'colour.png', optimize=True)
    orig_near_bytes = sum((src_tiles / 'near' / f'{s}.ktx2').stat().st_size for s in range(n_orig))
    rebuilt_near_bytes = sum(near_bytes_by_cid.values())
    new_man = dict(
        tier='web', world=DST_NAME, bundle=DST_NAME, clusters=n_total_rooms, format='ktx2',
        codec=src_man['codec'], maxTexture=8192, slot=full_slot,
        far=dict(file='far.ktx2', cols=fcols, blockPx=far_px, cells=1, width=fcols * far_px, height=frows * far_px, bytes=(dst_tiles / 'far.ktx2').stat().st_size),
        mid=dict(cols=cols_m, blockPx=bpx_m, cells=cells_m, tilePx=tpx_m, width=W_m, height=H_m, levels=int(src_man['mid']['levels']), pages=new_pages, bytes=int(sum(p['bytes'] for p in new_pages))),
        near=dict(pattern='near/{slot}.ktx2', cells=near_cells, tilePx=near_px, blockPx=near_cells * near_px, bytes=int(orig_near_bytes + rebuilt_near_bytes)),
        colour=dict(file='colour.png', cells=cells_m, width=int(new_col.shape[1]), height=int(new_col.shape[0]), bytes=(dst_tiles / 'colour.png').stat().st_size),
        pictures=f'Selective R6 outskirts update: 1,805 MONET near + 10 mid untouched; {k_new} near + {len(rebuilt_mid_files)} mid + far + colour built',
        seconds=round(time.monotonic() - t_tiles0, 1),
    )
    (dst_tiles / 'manifest.json').write_text(json.dumps(new_man, separators=(',', ':')))

    # Step 8: SHA-256 verification of all 1,815 untouched tile files AND all 1,805 existing room files!
    identical_tiles = 0
    mismatched_tiles = []
    for rel in untouched_tile_files:
        if sha256_file(src_tiles / rel) == sha256_file(dst_tiles / rel):
            identical_tiles += 1
        else:
            mismatched_tiles.append(str(rel))

    existing_room_files_checked = 0
    existing_room_files_identical = 0
    existing_room_files_mismatched = []
    for c in src_clusters:
        for rel in (c['interior']['bin'], c['interior']['meta'], c['mosaic']):
            existing_room_files_checked += 1
            if sha256_file(SRC / rel) == sha256_file(DST / rel):
                existing_room_files_identical += 1
            else:
                existing_room_files_mismatched.append(rel)

    assert len(mismatched_tiles) == 0, f'Tile mismatch: {mismatched_tiles[:5]}'
    assert len(existing_room_files_mismatched) == 0, f'Room mismatch: {existing_room_files_mismatched[:5]}'

    stage_viewer()

    for base_d in (DST, AUX / 'shapes' / DST_NAME, AUX / 'faces' / DST_NAME, AUX / 'map' / DST_NAME, AUX / 'names' / DST_NAME, AUX / 'tiles' / DST_NAME, AUX / DST_NAME):
        for root, dirs, files in os.walk(base_d):
            os.chmod(root, 0o755)
            for f in files:
                fp = Path(root) / f
                if not fp.is_symlink():
                    os.chmod(fp, 0o644)

    per_ds_sample = []
    for step_i, ds_name in enumerate(man['order'], start=1):
        ds_cids = [n_orig + bi for bi, rm in enumerate(new_rooms_meta) if rm['dataset'] == ds_name]
        per_ds_sample.append({
            'step': step_i,
            'dataset': ds_name,
            'placement_mode': man['placement_modes'].get(ds_name),
            'new_rooms': len(ds_cids),
            'cids': ds_cids,
            'sample_cid': ds_cids[0] if ds_cids else None,
            'sample_name': new_clusters_json[ds_cids[0] - n_orig]['label'] if ds_cids else None,
            'thumb_blob_bytes': blob_bytes_by_ds[ds_name],
        })

    summary = {
        'settings_file': man['settings_file'],
        'settings_sha256': man['settings_sha256'],
        'settings_used': man['settings_used'],
        'world': DST_NAME,
        'source_world': SRC_NAME,
        'lan_url': f'http://gsv.local:8800/hunt-lab/data/cluster/surgery-r6-outskirts-viewer/#world={DST_NAME}',
        'counts': {
            'orig_rooms': n_orig,
            'new_rooms': k_new,
            'total_rooms': n_total_rooms,
            'new_rows_in_rooms': int(total_new_rows_in_rooms),
        },
        'mid_atlas_dims': {'width': W_m, 'height': H_m, 'fits_8192': mid_fits_8192, 'mid_pages_rebuilt': [str(x) for x in rebuilt_mid_files]},
        'tile_verification': {
            'untouched_tile_files_checked': len(untouched_tile_files),
            'untouched_tile_files_sha256_identical': identical_tiles,
            'existing_room_files_checked': existing_room_files_checked,
            'existing_room_files_sha256_identical': existing_room_files_identical,
        },
        'per_dataset_summary': per_ds_sample,
        'naming': {**name_stats, 'cost_usd': 0.0, 'non_commercial_sent_to_api': 0, 'wall_s': round(naming_wall_s, 1)},
        'fallback_count': len(fallback_rooms),
        'fallback_rooms': fallback_rooms,
        'wall_s': {
            'place': round(place_wall_s, 1),
            'blob_pack': round(blob_wall_s, 1),
            'interiors_wall': round(interiors_wall_s, 1),
            'naming': round(naming_wall_s, 1),
            'tiles': round(time.monotonic() - t_tiles0, 1),
            'total': round(place_wall_s + (time.monotonic() - t0_all), 1),
        },
    }
    (R6_HUNT / 'r6_hunt_summary.json').write_text(json.dumps(summary, indent=1))
    log('R6 HUNT WORLD COMPLETE:', json.dumps({
        'rooms': summary['counts'],
        'tiles_identical': f'{identical_tiles}/{len(untouched_tile_files)}',
        'existing_files_identical': f'{existing_room_files_identical}/{existing_room_files_checked}',
        'naming_cost': 0.0,
        'fallbacks': len(fallback_rooms),
        'total_s': summary['wall_s']['total'],
    }))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', choices=['place', 'build', 'viewer', 'all'], default='all')
    ap.add_argument('--workers', type=int, default=10)
    args = ap.parse_args()
    if args.stage == 'viewer':
        stage_viewer()
        return
    if args.stage in ('place', 'all'):
        run_place()
    if args.stage in ('build', 'all'):
        run_build(workers=args.workers)


if __name__ == '__main__':
    main()
