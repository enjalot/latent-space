"""Round 5 — Standard interiors + balanced new-room cut selective hunt world (`surgery-r5-seq-e3dbal-flat`).

Plan: latent-labs/guides/plan-local-surgery-interiors-20261126.md

Key changes from `r4_d4_seq_hunt_world.py`:
  1. Reads the balanced-room-cut end state from `r5/forward_end_state/` (`frozen-settings-r5.json`,
     strictly verified via `verify_run_settings`).
  2. Replaces the Round 2-4 fixed 8x8x8 map-position voxel shortcut with the standard interior
     builder (`pipeline/cluster/interior.py` functions called directly — NOT copied):
       - Room-level 3D layout from each room's own 768-d frozen-PCA vectors (`room_pca` +
         `room_layout(mode='umap', alpha=0.5)` matching `run_worlds.sh` `world-v1-cleiden-blend`
         and `pipeline/grid` Study 4b equal-mass blend `alpha=0.5`),
       - Grid size chosen by `TARGET_LEAF = 74` (`select_grid`),
       - Sub-cluster landmarks (`build_landmarks`) and leaf tiles (`build_leaves`, `PER_LEAF = 8`),
       - Automatic fallback to `mode='global'` + `equal_mass_blend(alpha=0.5)` + `select_grid(74)`
         if room-level UMAP fails for any room (fallback rooms explicitly logged).
  3. Reuses exact R4 room names/descriptions when a new room's row membership is identical to an
     R4 room; names only changed commercial-safe rooms via Haiku (strict cap `$1.00`) and
     non-commercial rooms (`rxrx1`, `rxrx3`, `gz2`) strictly from local metadata (`$0.00`, 0 images
     sent externally).
  4. Leaves `world-monet-v1-e3dbal-flat`, `surgery-r4-seq-e3dbal-flat`, and all earlier surgery
     worlds 100% untouched. Stages dedicated viewer at `/data2/hunt-lab/cluster/surgery-r5-viewer/`.
  5. Verifies SHA-256 byte-identity of all 1,815 untouched MONET tile files AND all 1,805 existing
     room cluster files (`clusters/*.{bin,json}`), and maps former R4 key rooms (1805, 1846, 1882)
     to their R5 room IDs.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import io
import json
import math
import os
import re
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
    VIEWER_SRC,
    basisu,
    build_shapes_and_wrap2_for_meta,
    cover_crop,
    link,
    log,
    sha256_file,
)
from r4_d4_seq_hunt_world import DS_CONFIG, _local_metadata_name

DST_NAME = 'surgery-r5-seq-e3dbal-flat'
DST = ROOT / DST_NAME
VIEWER_DST = ROOT / 'surgery-r5-viewer'
R4_WORLD = ROOT / 'surgery-r4-seq-e3dbal-flat'
R4_NAMES = AUX / 'names' / 'surgery-r4-seq-e3dbal-flat' / 'names.json'
R5_END = SURGERY_DATA / 'r5' / 'forward_end_state'
R5_HUNT = SURGERY_DATA / 'r5' / 'hunt_world'
R5_FROZEN = SURGERY_DATA / 'frozen-settings-r5.json'

NAMING_CAP_USD = 1.00
INTERIOR_BLEND_ALPHA = 0.5  # From pipeline/cluster/run_worlds.sh (world-v1-cleiden-blend) & Study 4b

# Frozen-PCA 768-d fp16 vector paths per arriving dataset
DS_PCA_PATHS = {
    'bl250k':    SURGERY_DATA / 's0' / 'bl250k' / 'pca768.f16.npy',
    'rxrx1':     SURGERY_DATA / 's0' / 'rxrx1' / 'pca768.f16.npy',
    'nct_crc':   SURGERY_DATA / 'r3' / 'holdouts' / 'nct_crc' / 'pca768.f16.npy',
    'rxrx3':     SURGERY_DATA / 's0' / 'rxrx3' / 'pca768.f16.npy',
    'prelinger': SURGERY_DATA / 'r2' / 'b5_fresh' / 'prelinger' / 'pca768.f16.npy',
    'gz2':       SURGERY_DATA / 'r3' / 'holdouts' / 'gz2' / 'pca768.f16.npy',
    'nih_cxr':   SURGERY_DATA / 'r3' / 'holdouts' / 'nih_cxr' / 'pca768.f16.npy',
}

# Shared read-only state for fork worker pool (populated before fork, before umap/faiss import)
_WORK_CTX: dict = {}


def _gather_vectors_for_rows(row_ids: np.ndarray, ds_order: list[str], ds_ranges: dict[str, tuple[int, int]]) -> np.ndarray:
    """Gather exact 768-d fp32 vectors for `row_ids` (indices into concatenated arriving datasets)."""
    out = np.empty((len(row_ids), 768), dtype=np.float32)
    for ds_name in ds_order:
        la, lb = ds_ranges[ds_name]
        mask = (row_ids >= la) & (row_ids < lb)
        if not mask.any():
            continue
        loc = row_ids[mask] - la
        mm = np.load(DS_PCA_PATHS[ds_name], mmap_mode='r')
        out[mask] = np.asarray(mm[loc], dtype=np.float32)
    return out


def _interior_worker(job: tuple[int, int, str, np.ndarray]) -> dict:
    """CPU worker calling `interior.build_room_interior_from_vectors` directly (no copied code)."""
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

    # Build atlas pages (64px tiles, 32x32 per 2048px page, matching interior.py TILE/PAGE)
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

    # Write clusters/<cid>.bin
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

    # Write proto-aux/<world>/refs/<cid>.bin
    rfp = refs_dst / f'{cid}.bin'
    with open(rfp, 'wb') as f:
        f.write(row_offs[row_ids_s].astype('<u4').tobytes())
        f.write(row_lens[row_ids_s].astype('<u2').tobytes())
        f.write(all_shards_np[row_ids_s].astype('<u2').tobytes())
    r_files.append(rfp)

    # Representatives (64 unique rows from largest leaves for KTX2 near/mid tiles + 16-tile mosaic)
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

    # Shapes & wrap2 (exact build_shapes_and_wrap2_for_meta from r2_b6_bl_hunt_world.py)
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


LATEST_VIEWER_SRC = Path('/home/enjalot/.agent/hunt-lab/cluster-proto')
VIEWER_VER_TAG = '20261126030000'


def stage_viewer():
    """Stage dedicated viewer copy at /data2/hunt-lab/cluster/surgery-r5-viewer/ from the latest
    cluster-proto (Nov 24 HEAD 73f93ba) with a fresh cache-busting v/ tag and clean BUNDLES list.
    Never modifies /home/enjalot/.agent/hunt-lab/cluster-proto or ~/code/latent-hunt-lab."""
    if VIEWER_DST.exists():
        shutil.rmtree(VIEWER_DST)
    shutil.copytree(LATEST_VIEWER_SRC, VIEWER_DST)

    # Rename versioned bundle directory to fresh cache-busting tag so browsers never reuse stale modules
    old_v_dirs = [p for p in (VIEWER_DST / 'v').iterdir() if p.is_dir()]
    assert len(old_v_dirs) == 1, f'Expected 1 v/ subdir in {LATEST_VIEWER_SRC}, found {old_v_dirs}'
    old_ver = old_v_dirs[0].name
    new_v_dir = VIEWER_DST / 'v' / VIEWER_VER_TAG
    old_v_dirs[0].rename(new_v_dir)

    # Patch world.js (top-level + versioned copy): clean BUNDLES with R5 first + shard>=65529 blob routing
    world_js_files = [VIEWER_DST / 'world.js', new_v_dir / 'world.js']
    for wj in world_js_files:
        if not wj.exists():
            continue
        txt = wj.read_text()
        assert "'world-monet-104m-voronoi-flat':" in txt, f'Unexpected world.js layout in {wj}'
        txt = txt.replace(
            "  'world-v3-voronoi': 'British Library · map-aligned (Voronoi) cut · 138 clusters · refined interiors · keeps 77.5% of true neighbours together',",
            f"  '{DST_NAME}': 'MONET 19.3M + 7 Sequential Domains · Local Surgery R5 (standard interiors + balanced rooms)',\n"
            "  'world-v3-voronoi': 'British Library · map-aligned (Voronoi) cut · 138 clusters · refined interiors · keeps 77.5% of true neighbours together',",
        )
        txt = txt.replace(
            "export const MONET_WORLDS = ['world-monet-104m-voronoi-flat'];",
            f"export const MONET_WORLDS = ['{DST_NAME}', 'world-monet-104m-voronoi-flat'];",
        )
        txt = txt.replace(
            "export const BUNDLE_SHORT = { 'world-v3-voronoi': 'BL · Voronoi',",
            f"export const BUNDLE_SHORT = {{ '{DST_NAME}': 'MONET + 7 Domains Surgery R5', 'surgery-r4-seq-e3dbal-flat': 'MONET + 7 Domains Surgery R4', 'world-v3-voronoi': 'BL · Voronoi',",
        )
        # Route shards >= 65529 to the active surgery world's thumbs-{shard}.blob (supports both R5 and R4 if opened by hash)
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

    # Patch knobs.js (top-level + versioned copy): default world = surgery-r5-seq-e3dbal-flat, and allow any #world= by name
    for kj in (VIEWER_DST / 'knobs.js', new_v_dir / 'knobs.js'):
        if not kj.exists():
            continue
        txt = kj.read_text()
        txt = txt.replace("def: 'world-v3-voronoi'", f"def: '{DST_NAME}'")
        # Also allow opening any world on disk via #world=<name> (as world.js comment intended)
        txt = txt.replace(
            "if (item.key === 'world' && item.options.includes(raw.split('/sub/')[0])) return raw;",
            "if (item.key === 'world' && /^[a-z0-9-]+(\\/sub\\/\\d+)?$/i.test(raw)) return raw;",
        )
        kj.write_text(txt)

    # Patch HTML files to point at fresh cache-busting v/<VIEWER_VER_TAG>/ and set TILES_TIER='web' + default hash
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
    log(f'R5 staged latest cluster-proto viewer ({old_ver} -> {VIEWER_VER_TAG}) at {VIEWER_DST}')


def run_place():
    """Stage 1 (PY_OCT): Map R5 balanced forward_end_state new rooms into e3dbal-flat scene & layout coordinates
    with ALL 1,805 MONET rooms hard-pinned (zero displacement) and save r5_state.npz."""
    t0 = time.monotonic()
    R5_HUNT.mkdir(parents=True, exist_ok=True)
    from experiments.local_surgery_20261123.r2_b2_creep_24r import space_rooms_r2
    from experiments.local_surgery_20261123.r4_settings import verify_run_settings

    man = json.loads((R5_END / 'arrival_manifest.json').read_text())
    verify_run_settings(man, R5_FROZEN, context='r5_hunt_place_manifest')
    pos_arr = np.load(R5_END / 'pos_arrivals.f32.npy')
    rr_arr = np.load(R5_END / 'row_room_arrivals.i32.npy')
    rcen_h2 = np.load(R5_END / 'rcen.f64.npy')
    n0 = int(man['n_monet_rows'])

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
                'count': int(len(loc_rows)),
                'h2_center': rcen_h2[h2_rid].tolist(),
            })
    k_new = len(new_rooms_meta)
    log(f'R5 place: {k_new} balanced new rooms across {len(man["order"])} arriving domains')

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

    h2_tree = cKDTree(e3_pos_h2)
    h2_span = np.percentile(e3_pos_h2, 95, axis=0) - np.percentile(e3_pos_h2, 5, axis=0)
    sc_span = np.percentile(e3_pos_scene, 95, axis=0) - np.percentile(e3_pos_scene, 5, axis=0)
    ly_span = np.percentile(e3_pos_layout, 95, axis=0) - np.percentile(e3_pos_layout, 5, axis=0)
    scale_sc = float(np.median(sc_span / np.maximum(h2_span, 1e-6)))
    scale_ly = float(np.median(ly_span / np.maximum(h2_span, 1e-6)))

    new_pos_scene = np.zeros((k_new, 3), dtype=np.float64)
    new_pos_layout = np.zeros((k_new, 3), dtype=np.float64)
    new_near_monet = np.zeros((k_new, 5), dtype=np.int32)
    for bi, rm in enumerate(new_rooms_meta):
        hc = np.asarray(rm['h2_center'], dtype=np.float64)
        d5, idx5 = h2_tree.query(hc, k=5)
        w5 = 1.0 / np.maximum(d5, 1e-4) ** 2; w5 /= w5.sum()
        off_h2 = hc - (w5[:, None] * e3_pos_h2[idx5]).sum(axis=0)
        new_pos_scene[bi] = (w5[:, None] * e3_pos_scene[idx5]).sum(axis=0) + off_h2 * scale_sc
        new_pos_layout[bi] = (w5[:, None] * e3_pos_layout[idx5]).sum(axis=0) + off_h2 * scale_ly
        new_near_monet[bi] = [int(src_clusters[int(j)]['id']) for j in idx5]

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

    (R5_HUNT / 'new_rooms_meta.json').write_text(json.dumps(new_rooms_meta, indent=1))
    np.savez(
        R5_HUNT / 'r5_state.npz',
        new_pos_scene=new_pos_scene,
        new_r_scene=new_r_scene,
        new_near_monet=new_near_monet,
        all_ly_spaced=all_ly_spaced,
        place_wall_s=np.float64(time.monotonic() - t0),
    )
    log(f'R5 stage place DONE in {time.monotonic() - t0:.1f}s: 0/1,805 MONET rooms moved; {k_new} balanced new rooms placed.')


def _load_r4_room_memberships() -> dict[int, tuple[set[int], dict]]:
    """Load exact row-ID sets and names for Round 4's 93 new rooms (`1805..1897`)."""
    r4_top = json.loads((R4_WORLD / 'top.json').read_text())
    r4_names = json.loads(R4_NAMES.read_text())['clusters']
    out = {}
    for ci in range(1805, len(r4_top['clusters'])):
        cid = int(r4_top['clusters'][ci]['id'])
        n_c = int(r4_top['clusters'][ci]['count'])
        raw = (R4_WORLD / 'clusters' / f'{cid}.bin').read_bytes()
        rids = np.frombuffer(raw[:4 * n_c], dtype='<u4')
        out[cid] = (set(int(x) for x in rids), r4_names[ci])
    return out


def run_build(workers: int = 10):
    """Stage 2 (PY_HUNT): selective world build with standard `interior.py` interiors, licence-safe naming,
    selective KTX2 tiles, and strict SHA-256 verification."""
    t0_all = time.monotonic()
    R5_HUNT.mkdir(parents=True, exist_ok=True)
    DST.mkdir(parents=True, exist_ok=True)
    (DST / 'clusters').mkdir(exist_ok=True)
    (DST / 'atlas').mkdir(exist_ok=True)
    (DST / 'mosaic').mkdir(exist_ok=True)

    man = json.loads((R5_END / 'arrival_manifest.json').read_text())
    new_rooms_meta = json.loads((R5_HUNT / 'new_rooms_meta.json').read_text())
    st = np.load(R5_HUNT / 'r5_state.npz')
    new_pos_scene = st['new_pos_scene']
    new_r_scene = st['new_r_scene']
    new_near_monet = st['new_near_monet'].tolist()
    all_ly_spaced = st['all_ly_spaced']
    place_wall_s = float(st['place_wall_s'])
    k_new = len(new_rooms_meta)

    pos_arr = np.load(R5_END / 'pos_arrivals.f32.npy')
    rr_arr = np.load(R5_END / 'row_room_arrivals.i32.npy')

    # Load paths & labels aligned with pos_arr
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
    log('R5 Step 2: Symlinking all 1,805 untouched MONET rooms...')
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
        log(f'R5 packed {ds_name} (shard {sh_id}): {len(u_rows):,} thumbs -> {blob_bytes_by_ds[ds_name]/1e6:.1f} MB')
    blob_wall_s = time.monotonic() - t_blob0

    # Step 4: Build standard interiors in parallel using `interior.py` functions!
    log(f'R5 Step 4: Building {k_new} standard interiors via interior.py (UMAP + alpha={INTERIOR_BLEND_ALPHA} + TARGET_LEAF=74, workers={workers})...')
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
    jobs = [
        (bi, n_orig + bi, rm['dataset'], room_rows_list[bi])
        for bi, rm in enumerate(new_rooms_meta)
    ]
    # Largest rooms first for optimal load balancing across workers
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
                    f'max_leaf={res["max_leaf"]} ({100*res["max_leaf_share"]:.1f}%) '
                    f'fallback={res["used_fallback"]} layout={res["layout_s"]}s total={res["total_s"]}s'
                )
    interiors_wall_s = time.monotonic() - t_int0
    interiors_cpu_s = sum(r['total_s'] for r in results_by_bi.values())
    interiors_layout_cpu_s = sum(r['layout_s'] for r in results_by_bi.values())
    fallback_rooms = [
        {'cid': r['cid'], 'dataset': r['dataset'], 'count': r['count'], 'reason': r['fallback_reason']}
        for r in sorted(results_by_bi.values(), key=lambda x: x['cid'])
        if r['used_fallback']
    ]
    log(
        f'R5 interiors DONE in {interiors_wall_s:.1f}s wall ({interiors_cpu_s:.1f}s CPU, '
        f'{interiors_layout_cpu_s:.1f}s layout CPU); fallbacks={len(fallback_rooms)}'
    )

    # Assemble sidecars & check R4 membership overlap for name reuse and R4 key room lineage!
    r4_rooms = _load_r4_room_memberships()
    r4_by_exact = {frozenset(s): (r4_cid, nm) for r4_cid, (s, nm) in r4_rooms.items()}
    r4_key_lineage = {k: [] for k in (1805, 1846, 1882)}

    src_shapes_j = json.loads((AUX / 'shapes' / SRC_NAME / 'shapes.json').read_text())['clusters']
    src_shapes_b = bytearray((AUX / 'shapes' / SRC_NAME / 'shapes.bin').read_bytes())
    src_wrap_b = bytearray((AUX / 'shapes' / SRC_NAME / 'wrap.bin').read_bytes())
    src_wrap2_j = json.loads((AUX / 'shapes' / SRC_NAME / 'wrap2.json').read_text())['clusters']
    src_wrap2_b = bytearray((AUX / 'shapes' / SRC_NAME / 'wrap2.bin').read_bytes())
    src_hulls_j = json.loads((AUX / 'map' / SRC_NAME / 'hulls.json').read_text())['hulls']
    src_names_j = json.loads((AUX / 'names' / SRC_NAME / 'names.json').read_text())['clusters']

    new_clusters_json = []
    new_tile_rows = {}
    sheets_dir = R5_HUNT / 'sheets'
    sheets_dir.mkdir(exist_ok=True)
    naming_items = []
    room_bytes_by_cid = {}
    room_files_by_cid = {}
    ds_room_counters = {}
    total_new_rows_in_rooms = 0

    from s4_surgery_pages import make_contact_sheet

    for bi, (rm, row_ids) in enumerate(zip(new_rooms_meta, room_rows_list)):
        cid = n_orig + bi
        ds_name = rm['dataset']
        cfg = DS_CONFIG[ds_name]
        idx_in_ds = ds_room_counters.get(ds_name, 0)
        ds_room_counters[ds_name] = idx_in_ds + 1
        res = results_by_bi[bi]

        n_c = len(row_ids)
        total_new_rows_in_rooms += n_c
        rset = frozenset(int(x) for x in row_ids)
        exact_r4 = r4_by_exact.get(rset)

        for r4_k in (1805, 1846, 1882):
            r4_s = r4_rooms[r4_k][0]
            ov = len(rset & r4_s)
            if ov > 0:
                r4_key_lineage[r4_k].append({
                    'r5_cid': cid,
                    'dataset': ds_name,
                    'r5_count': n_c,
                    'overlap_rows': ov,
                    'share_of_r4_room': round(ov / max(1, len(r4_s)), 4),
                    'share_of_r5_room': round(ov / max(1, n_c), 4),
                    'leaves': res['leaf_count'],
                    'max_leaf': res['max_leaf'],
                    'max_leaf_share': res['max_leaf_share'],
                })

        rep_ids = res['rep_ids']
        new_tile_rows[cid] = [all_paths[i] for i in rep_ids[:64]]

        # Only build contact sheets for commercial_ok rooms whose membership changed
        if cfg['commercial_ok'] and exact_r4 is None:
            sheet_ims = []
            for gi in rep_ids[:12]:
                try:
                    with Image.open(all_paths[gi]) as im:
                        sheet_ims.append(im.convert('RGB'))
                except Exception:
                    sheet_ims.append(Image.new('RGB', (160, 160), (24, 24, 28)))
            (sheets_dir / f'{cid}.jpg').write_bytes(make_contact_sheet(sheet_ims, cell_px=160))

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
            'near_monet': new_near_monet[bi], 'hint': hint, 'lab_vals': lab_vals,
            'exact_r4': exact_r4,
        })
        room_files_by_cid[cid] = res['r_files_count']
        room_bytes_by_cid[cid] = res['r_files_bytes']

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

    for r4_k in r4_key_lineage:
        r4_key_lineage[r4_k].sort(key=lambda x: -x['overlap_rows'])

    # Step 5: Licence-safe naming (reuse R4 exact matches; Haiku ONLY for changed commercial_ok rooms <= $1.00)
    t_name0 = time.monotonic()
    cap_dir = R5_HUNT / 'captions'
    cap_dir.mkdir(exist_ok=True)
    naming_spent = 0.0
    n_reused_r4 = 0
    n_haiku_named = 0
    n_local_named = 0
    from llm import LAST, complete
    from s4_surgery_pages import CAPTION_PROMPT

    for it in naming_items:
        cid, bi, ds_name = it['cid'], it['bi'], it['dataset']
        if it['exact_r4'] is not None:
            r4_cid, r4_nm = it['exact_r4']
            res_n = {'name': r4_nm['name'], 'description': r4_nm.get('description', ''), 'source': f'reused_r4_{r4_cid}'}
            n_reused_r4 += 1
        elif not it['commercial_ok']:
            # STRICT LICENCE SAFETY: ZERO network / OpenRouter calls for RxRx1, RxRx3, Galaxy Zoo 2!
            res_n = _local_metadata_name(ds_name, it['idx_in_ds'], it['lab_vals'], it['count'])
            n_local_named += 1
        else:
            nf = cap_dir / f'{cid}.name.json'
            if nf.exists():
                res_n = json.loads(nf.read_text())
                naming_spent += float(res_n.get('total_cost', 0.0))
                n_haiku_named += 1
            elif naming_spent < NAMING_CAP_USD - 0.05:
                cf = cap_dir / f'{cid}.json'
                cap_cost = 0.0
                if cf.exists():
                    cj = json.loads(cf.read_text())
                    cap = cj['caption']
                    cap_cost = float(cj.get('cost', 0.0))
                else:
                    txt, _, _ = complete('openrouter', 'anthropic/claude-haiku-5.5', CAPTION_PROMPT, (sheets_dir / f'{cid}.jpg').read_bytes())
                    cap_cost = float(LAST.cost or 0.0)
                    m = re.search(r'\{.*\}', txt, re.S)
                    cap = json.loads(m.group(0)) if m else {'common': txt.strip()}
                    cf.write_text(json.dumps({'id': cid, 'caption': cap, 'cost': cap_cost}, indent=1))
                naming_spent += cap_cost
                near_txt = '\n'.join(
                    f"- {src_names_j[nid]['name']}: {src_names_j[nid].get('description','')}"
                    for nid in it['near_monet'] if nid < len(src_names_j)
                )
                prompt = (
                    f"You are naming a new {DS_CONFIG[ds_name]['pretty']} room ({it['count']:,} images) added to a visual map.\n"
                    f"GROUP: {cap.get('common','')} Subjects: {', '.join(cap.get('subjects',[]))}. {it['hint']}\n"
                    f"NEAREST EXISTING MONET ROOMS (contrast with these):\n{near_txt}\n"
                    'Reply with only JSON: {"name": "2-4 plain words", "description": "one useful sentence"}'
                )
                txt, _, _ = complete('openrouter', 'anthropic/claude-haiku-5.5', prompt)
                nm_cost = float(LAST.cost or 0.0)
                naming_spent += nm_cost
                m = re.search(r'\{.*\}', txt, re.S)
                res_n = json.loads(m.group(0)) if m else {'name': f'{DS_CONFIG[ds_name]["pretty"]} {it["idx_in_ds"] + 1}', 'description': ''}
                res_n['total_cost'] = round(cap_cost + nm_cost, 6)
                res_n['source'] = 'haiku_contrastive'
                nf.write_text(json.dumps(res_n, indent=1))
                n_haiku_named += 1
            else:
                res_n = {'name': f'{DS_CONFIG[ds_name]["pretty"]} {it["idx_in_ds"] + 1}', 'description': it['hint'], 'source': 'cap_fallback'}
                n_local_named += 1
        new_clusters_json[bi]['label'] = res_n['name']
        src_names_j.append({'name': res_n['name'], 'description': res_n.get('description', ''), 'named': 1, 'cores': []})
    naming_wall_s = time.monotonic() - t_name0
    log(
        f'R5 naming done: {n_reused_r4} reused exact R4, {n_haiku_named} Haiku (${naming_spent:.5f}), '
        f'{n_local_named} local-metadata (0 non-commercial sent)'
    )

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
        f'Local Surgery R5 (standard interior.py UMAP + alpha={INTERIOR_BLEND_ALPHA} equal-mass blend + '
        f'balanced new-room cut) adding {k_new} rooms across 7 sequential domains to {SRC_NAME}'
    )
    new_top['topAtlas'] = dict(file='top-atlas.webp', cellPx=64, cellsPerSide=tc, tilesPerCell=4, note='cluster i of top.json is at column i % cellsPerSide')
    new_top['clusters'] = all_clusters
    new_tl = dict(src_top['tilesLayout'])
    new_tl['world'] = DST_NAME
    new_tl['positions'] = [[round(float(x), 4) for x in p] for p in all_ly_spaced]
    new_tl['note'] = f'Exact {SRC_NAME} positions pinned for 0..1804; {k_new} balanced sequential-arrival rooms spaced cleanly'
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
        json.dumps(dict(stats=dict(keep=0.3, note='selective R5 update'), hulls=src_hulls_j), separators=(',', ':'))
    )
    nm_out = AUX / 'names' / DST_NAME; nm_out.mkdir(parents=True, exist_ok=True)
    (nm_out / 'names.json').write_text(
        json.dumps(
            dict(version=2, models={'caption': 'anthropic/claude-haiku-5.5 (changed commercial_ok only) + R4 reuse + local metadata (NC)', 'name': 'mixed'}, cores=[], clusters=src_names_j),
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
        pictures=f'Selective R5 update: 1,805 MONET near + 10 mid untouched; {k_new} near + {len(rebuilt_mid_files)} mid + far + colour built',
        seconds=round(time.monotonic() - t_tiles0, 1),
    )
    (dst_tiles / 'manifest.json').write_text(json.dumps(new_man, separators=(',', ':')))

    # Step 8: SHA-256 verification of all 1,815 untouched tile files AND all 1,805 existing room files!
    identical_tiles = 0
    mismatched_tiles = []
    untouched_tile_bytes = 0
    for rel in untouched_tile_files:
        sp_f, dp_f = src_tiles / rel, dst_tiles / rel
        if sha256_file(sp_f) == sha256_file(dp_f):
            identical_tiles += 1
            untouched_tile_bytes += sp_f.stat().st_size
        else:
            mismatched_tiles.append(str(rel))

    existing_room_files_checked = 0
    existing_room_files_identical = 0
    existing_room_files_mismatched = []
    for c in src_clusters:
        cid = c['id']
        for rel in (c['interior']['bin'], c['interior']['meta'], c['mosaic']):
            existing_room_files_checked += 1
            if sha256_file(SRC / rel) == sha256_file(DST / rel):
                existing_room_files_identical += 1
            else:
                existing_room_files_mismatched.append(rel)

    rebuilt_tile_files = [Path('near') / f'{n_orig + bi}.ktx2' for bi in range(k_new)] + rebuilt_mid_files + [
        Path('far.ktx2'), Path('colour.png'), Path('manifest.json')
    ]
    rebuilt_tile_bytes = sum((dst_tiles / rel).stat().st_size for rel in rebuilt_tile_files)
    stage_viewer()

    # Track shared files changed vs base world
    shared_files_changed = [
        'top.json', 'top.json.gz', 'top-atlas.webp',
        'proto-aux/faces/<world>/faces.webp', 'proto-aux/faces/<world>/faces.json',
        'proto-aux/shapes/<world>/shapes.json', 'proto-aux/shapes/<world>/shapes.bin',
        'proto-aux/shapes/<world>/wrap.bin', 'proto-aux/shapes/<world>/wrap2.json', 'proto-aux/shapes/<world>/wrap2.bin',
        'proto-aux/map/<world>/hulls.json',
        'proto-aux/names/<world>/names.json',
        'proto-aux/tiles/<world>/web/far.ktx2',
        'proto-aux/tiles/<world>/web/colour.png',
        'proto-aux/tiles/<world>/web/manifest.json',
    ] + [f'proto-aux/tiles/<world>/web/{mf}' for mf in rebuilt_mid_files]

    for base_d in (DST, AUX / 'shapes' / DST_NAME, AUX / 'faces' / DST_NAME, AUX / 'map' / DST_NAME, AUX / 'names' / DST_NAME, AUX / 'tiles' / DST_NAME, AUX / DST_NAME):
        for root, dirs, files in os.walk(base_d):
            os.chmod(root, 0o755)
            for f in files:
                fp = Path(root) / f
                if not fp.is_symlink():
                    os.chmod(fp, 0o644)

    # Sample room per dataset (for Playwright screenshot targeting)
    per_ds_sample = []
    for step_i, ds_name in enumerate(man['order'], start=1):
        ds_cids = [n_orig + bi for bi, rm in enumerate(new_rooms_meta) if rm['dataset'] == ds_name]
        per_ds_sample.append({
            'step': step_i,
            'dataset': ds_name,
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
        'lan_url': f'http://gsv.local:8800/hunt-lab/data/cluster/surgery-r5-viewer/#world={DST_NAME}',
        'interior_config': {
            'builder': 'pipeline/cluster/interior.py::build_room_interior_from_vectors',
            'mode': 'umap',
            'equal_mass_blend_alpha': INTERIOR_BLEND_ALPHA,
            'blend_source': 'pipeline/cluster/run_worlds.sh (world-v1-cleiden-blend --blend 0.5) & Study 4b; world-monet-v1-e3dbal-flat itself used centroid k-means leaves (e3_world_labels.py) without an alpha blend',
            'target_leaf': 74,
            'per_leaf': 8,
            'workers': workers,
            'fallback_count': len(fallback_rooms),
            'fallback_rooms': fallback_rooms,
        },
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
            'untouched_tile_files_mismatched': mismatched_tiles,
            'existing_room_files_checked': existing_room_files_checked,
            'existing_room_files_sha256_identical': existing_room_files_identical,
            'existing_room_files_mismatched': existing_room_files_mismatched,
            'rebuilt_tile_files_count': len(rebuilt_tile_files),
            'untouched_tile_bytes': untouched_tile_bytes,
            'rebuilt_tile_bytes': rebuilt_tile_bytes,
            'rebuilt_tile_bytes_share': round(rebuilt_tile_bytes / max(1, untouched_tile_bytes + rebuilt_tile_bytes), 5),
            'shared_files_changed': shared_files_changed,
        },
        'r4_key_room_lineage': r4_key_lineage,
        'per_dataset_summary': per_ds_sample,
        'naming': {
            'reused_exact_r4_rooms': n_reused_r4,
            'haiku_rooms': n_haiku_named,
            'local_metadata_rooms': n_local_named,
            'cost_usd': round(naming_spent, 5),
            'non_commercial_sent_to_api': 0,
            'wall_s': round(naming_wall_s, 1),
        },
        'wall_s': {
            'place': round(place_wall_s, 1),
            'blob_pack': round(blob_wall_s, 1),
            'interiors_wall': round(interiors_wall_s, 1),
            'interiors_cpu': round(interiors_cpu_s, 1),
            'interiors_layout_cpu': round(interiors_layout_cpu_s, 1),
            'naming': round(naming_wall_s, 1),
            'tiles': round(time.monotonic() - t_tiles0, 1),
            'total': round(place_wall_s + (time.monotonic() - t0_all), 1),
        },
    }
    (R5_HUNT / 'r5_hunt_summary.json').write_text(json.dumps(summary, indent=1))
    log('R5 HUNT WORLD COMPLETE:', json.dumps({
        'rooms': summary['counts'],
        'tiles_identical': f"{identical_tiles}/{len(untouched_tile_files)}",
        'existing_files_identical': f"{existing_room_files_identical}/{existing_room_files_checked}",
        'interiors_wall_s': summary['wall_s']['interiors_wall'],
        'fallbacks': len(fallback_rooms),
        'naming_cost': summary['naming']['cost_usd'],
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
