#!/usr/bin/env python3
"""Build a hybrid tiled pyramid + single-RTT native-thumbnail index for ShuffleSnap.

100% CPU (zero GPU). Reuses the saved ShuffleSnap layout `.npz` and a HexMap bundle:
  1. Composites the 32 px/tile lossless RGB canvas from `atlas/32` WebP sheets.
  2. Slices a JPEG tile pyramid with 512px tiles down to one overview.
  3. Resolves every placed cell's `rep_ref` against its shard `.offsets.u64` into:
       - `thumbs.bin` : grid_w * grid_h * 12 bytes (<u4 offset, <u4 length, <u2 shard, <u2 store)
       - `meta.bin`   : grid_w * grid_h * 8 bytes  (<i2 q, <i2 r, <u2 cluster, <u2 count)
       - `names.json` : compact cluster + family name arrays for hover/click inspection
       - `manifest.json`: grid dims, tile pyramid config, store URL templates, hexmap link id
"""
from __future__ import annotations

import argparse
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from layout import validate_layout
from PIL import Image

from render_poster import REC, composite_from_atlas

Image.MAX_IMAGE_PIXELS = None

THUMB_REC = np.dtype([
    ("offset", "<u4"),
    ("length", "<u4"),
    ("shard", "<u2"),
    ("store", "<u2"),
])

META_REC = np.dtype([
    ("q", "<i2"),
    ("r", "<i2"),
    ("cluster", "<u2"),
    ("count", "<u2"),
])


def resolve_store_paths(bundle_dir: Path, manifest: dict) -> tuple[list[dict], list[dict]]:
    """Return (fs_stores, web_stores) where web URLs are absolute paths under /hunt-lab/data/."""
    bundle_name = bundle_dir.name
    fs_stores: list[dict] = []
    web_stores: list[dict] = []
    for s in manifest["thumb_stores"]["stores"]:
        sid = int(s["id"])
        blob_tpl = s["blob"]
        off_tpl = s["offsets"]
        # Resolve filesystem path
        if blob_tpl.startswith("/hunt-lab/data/"):
            rel = blob_tpl[len("/hunt-lab/data/"):]
            fs_blob = Path("/data2/hunt-lab") / rel
            fs_off = Path("/data2/hunt-lab") / off_tpl[len("/hunt-lab/data/"):]
            web_blob = blob_tpl
        else:
            fs_blob = (bundle_dir / blob_tpl).resolve()
            fs_off = (bundle_dir / off_tpl).resolve()
            # Convert /data2/hunt-lab/... -> /hunt-lab/data/...
            rel = str(fs_blob).replace("/data2/hunt-lab/", "")
            web_blob = "/hunt-lab/data/" + rel
        fs_stores.append({
            "id": sid,
            "key": s["key"],
            "px": int(s.get("px", 128)),
            "blob_tpl": str(fs_blob),
            "off_tpl": str(fs_off),
        })
        web_stores.append({
            "id": sid,
            "key": s["key"],
            "px": int(s.get("px", 128)),
            "blob": web_blob,
        })
    return fs_stores, web_stores


def build_thumb_and_meta_tables(
    bundle_dir: Path,
    manifest: dict,
    cells: np.ndarray,
    keep_idx: np.ndarray,
    gx: np.ndarray,
    gy: np.ndarray,
    grid_w: int,
    grid_h: int,
    out_dir: Path,
) -> list[dict]:
    """Resolve rep_ref -> (offset, length, shard, store) for every cell on the grid."""
    t0 = time.perf_counter()
    fs_stores, web_stores = resolve_store_paths(bundle_dir, manifest)
    store_by_id = {s["id"]: s for s in fs_stores}

    n_grid = grid_w * grid_h
    thumbs = np.zeros(n_grid, dtype=THUMB_REC)
    meta = np.zeros(n_grid, dtype=META_REC)

    refs = cells["rep_ref"][keep_idx].astype(np.uint32)
    q_arr = cells["q"][keep_idx]
    r_arr = cells["r"][keep_idx]
    cl_arr = cells["cluster"][keep_idx]
    cnt_arr = cells["count"][keep_idx]

    grid_pos = gy.astype(np.int64) * grid_w + gx.astype(np.int64)
    meta["q"][grid_pos] = q_arr
    meta["r"][grid_pos] = r_arr
    meta["cluster"][grid_pos] = cl_arr
    meta["count"][grid_pos] = cnt_arr

    store_ids = (refs >> 28) & 0xF
    shard_ids = (refs >> 14) & 0x3FFF
    row_ids = refs & 0x3FFF

    # Group by (store, shard) so each .offsets.u64 file is read at most once
    ss_keys = (store_ids.astype(np.int64) << 16) | shard_ids.astype(np.int64)
    order = np.argsort(ss_keys, kind="mergesort")
    sorted_keys = ss_keys[order]
    split_pts = np.flatnonzero(np.diff(sorted_keys)) + 1
    starts = np.concatenate(([0], split_pts))
    ends = np.concatenate((split_pts, [len(order)]))

    missing_shards = 0
    for bi in range(len(starts)):
        s, e = int(starts[bi]), int(ends[bi])
        idx_slice = order[s:e]
        sid = int(store_ids[idx_slice[0]])
        sh = int(shard_ids[idx_slice[0]])
        st = store_by_id.get(sid)
        if st is None:
            missing_shards += 1
            continue
        off_path = Path(st["off_tpl"].format(shard=sh))
        if not off_path.exists():
            missing_shards += 1
            continue
        offs = np.fromfile(off_path, dtype="<u8")
        rows = row_ids[idx_slice]
        valid = rows + 1 < len(offs)
        if not np.all(valid):
            idx_slice = idx_slice[valid]
            rows = rows[valid]
        b0 = offs[rows]
        b1 = offs[rows + 1]
        if np.any(b1 < b0) or np.any(b1 > 2**32):
            raise ValueError(f"Invalid offsets in {off_path}")
        blen = b1 - b0
        gpos = grid_pos[idx_slice]
        thumbs["offset"][gpos] = b0.astype(np.uint32)
        thumbs["length"][gpos] = blen.astype(np.uint32)
        thumbs["shard"][gpos] = sh
        thumbs["store"][gpos] = sid

    if not np.all(thumbs["length"]):
        raise ValueError(f"Missing thumbnail ranges in {bundle_dir.name}")
    thumbs.tofile(out_dir / "thumbs.bin")
    meta.tofile(out_dir / "meta.bin")
    n_ok = int(np.count_nonzero(thumbs["length"]))
    print(
        f"  resolved {n_ok:,}/{n_grid:,} thumb byte ranges (missing_shards={missing_shards}) "
        f"in {time.perf_counter() - t0:.2f}s"
    )
    return web_stores


def slice_pyramid(
    canvas: np.ndarray,
    out_dir: Path,
    tile_size: int = 512,
    base_tile_px: int = 32,
    jpeg_quality: int = 86,
    workers: int = 16,
) -> dict:
    """Slice canvas into a multi-level 512x512 JPEG pyramid down to <= 1 tile."""
    t0 = time.perf_counter()
    tiles_root = out_dir / "tiles"
    tiles_root.mkdir(parents=True, exist_ok=True)

    # Levels: z = max_z down to 0 where each step halves dimensions
    full_h, full_w = canvas.shape[:2]
    max_dim = max(full_w, full_h)
    max_z = 0
    while (tile_size << max_z) < max_dim:
        max_z += 1

    levels = []
    cur_img = Image.fromarray(canvas, mode="RGB")
    total_tiles = 0

    for z in range(max_z, -1, -1):
        scale = 1 << (max_z - z)
        lw = max(1, (full_w + scale - 1) // scale)
        lh = max(1, (full_h + scale - 1) // scale)
        if z < max_z:
            cur_img = cur_img.resize((lw, lh), Image.Resampling.LANCZOS)

        z_dir = tiles_root / str(z)
        z_dir.mkdir(parents=True, exist_ok=True)
        nx = (lw + tile_size - 1) // tile_size
        ny = (lh + tile_size - 1) // tile_size
        arr = np.asarray(cur_img)

        jobs = [(tx, ty) for ty in range(ny) for tx in range(nx)]

        def save_tile(coord: tuple[int, int]) -> None:
            tx, ty = coord
            x0 = tx * tile_size
            y0 = ty * tile_size
            x1 = min(lw, x0 + tile_size)
            y1 = min(lh, y0 + tile_size)
            patch = arr[y0:y1, x0:x1]
            # Edge tiles keep their exact clipped dimensions so canvas draws without stretching
            Image.fromarray(patch, mode="RGB").save(
                z_dir / f"{tx}_{ty}.jpg",
                "JPEG",
                quality=jpeg_quality,
                subsampling=1 if z == max_z else 0,
            )

        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(save_tile, jobs))

        total_tiles += len(jobs)
        levels.append({
            "z": z,
            "w": lw,
            "h": lh,
            "nx": nx,
            "ny": ny,
            "tile_px": base_tile_px / scale,
        })

    levels.sort(key=lambda d: d["z"])
    dt = time.perf_counter() - t0
    print(f"  sliced {total_tiles:,} tiles across z=0..{max_z} in {dt:.2f}s")
    return {
        "tile_size": tile_size,
        "base_tile_px": base_tile_px,
        "max_z": max_z,
        "full_w": full_w,
        "full_h": full_h,
        "levels": levels,
        "total_tiles": total_tiles,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle", type=Path)
    ap.add_argument("--layout", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--hexmap-id", type=str, required=True, help="Map id in HexMap (#map=<id>)")
    ap.add_argument("--label", type=str, required=True)
    ap.add_argument("--noun", type=str, default="items")
    ap.add_argument("--threads", type=int, default=16)
    args = ap.parse_args()

    t_all = time.perf_counter()
    bundle_dir = args.bundle.resolve()
    manifest = json.loads((bundle_dir / "manifest.json").read_text())
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    z = np.load(args.layout)
    keep_idx = z["keep_idx"]
    gx = z["gx"]
    gy = z["gy"]
    grid_w = int(z["grid_w"])
    grid_h = int(z["grid_h"])
    rmsd = float(z["rmsd"])

    print(f"[{args.label}] loading cells.bin & compositing 32px base canvas ({grid_w}x{grid_h})...")
    cells = np.fromfile(bundle_dir / "cells.bin", REC)
    validate_layout(z, len(cells))
    canvas = composite_from_atlas(
        bundle_dir=bundle_dir,
        cells=cells,
        keep_idx=keep_idx,
        gx=gx,
        gy=gy,
        grid_w=grid_w,
        grid_h=grid_h,
        tile_px=32,
        atlas_px=32,
        block_size=int(manifest.get("atlas", {}).get("block", 16)),
        workers=args.threads,
    )

    pyr = slice_pyramid(canvas, out_dir, tile_size=512, base_tile_px=32, jpeg_quality=86, workers=args.threads)
    del canvas

    web_stores = build_thumb_and_meta_tables(
        bundle_dir, manifest, cells, keep_idx, gx, gy, grid_w, grid_h, out_dir
    )

    # Compact cluster & family names for hover/click HUD
    clusters = json.loads((bundle_dir / "clusters.json").read_text())
    families = json.loads((bundle_dir / "families.json").read_text())
    fam_names = {int(f["id"]): f.get("name", f"Family {f['id']}") for f in families}
    max_cid = max(int(c["id"]) for c in clusters)
    c_names = [""] * (max_cid + 1)
    c_fams = [0] * (max_cid + 1)
    for c in clusters:
        cid = int(c["id"])
        c_names[cid] = c.get("name", f"Cluster {cid}")
        c_fams[cid] = int(c.get("family", 0))
    max_fid = max(fam_names.keys()) if fam_names else 0
    f_names = [fam_names.get(i, f"Family {i}") for i in range(max_fid + 1)]
    (out_dir / "names.json").write_text(json.dumps({"clusters": c_names, "clusterFamily": c_fams, "families": f_names}))

    out_manifest = {
        "id": bundle_dir.name,
        "label": args.label,
        "hexmapId": args.hexmap_id,
        "noun": args.noun,
        "nRows": int(manifest.get("n_rows", 0)),
        "nCells": int(grid_w * grid_h),
        "gridW": grid_w,
        "gridH": grid_h,
        "rmsdCells": round(rmsd, 2),
        "maxNativePx": max(s["px"] for s in web_stores),
        "nativePxNote": (
            "256px native"
            if min(s["px"] for s in web_stores) >= 256
            else "128px native (MONET) / 256px native (BL, RxRx, NCT-CRC)"
        ),
        "pyramid": pyr,
        "stores": web_stores,
    }
    (out_dir / "manifest.json").write_text(json.dumps(out_manifest, indent=2) + "\n")
    print(f"[{args.label}] DONE in {time.perf_counter() - t_all:.2f}s -> {out_dir}")


if __name__ == "__main__":
    main()
