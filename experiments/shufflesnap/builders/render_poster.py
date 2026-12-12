#!/usr/bin/env python3
"""Render gigapixel ShuffleSnap posters directly from HexMap bundles (100% CPU, no GPU).

Reads a bundle's `cells.bin` and pre-baked square `atlas/{tile_px}/{bq}_{br}.webp`
sheets, snaps all hex cells onto a dense rectangular grid via Kyle McDonald's
ShuffleSnap (`shufflesnap.assign`), and composites the full-resolution image plus
a 4096px overview preview and a 1:1 detail crop.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from layout import validate_layout
from PIL import Image
import shufflesnap as ss

Image.MAX_IMAGE_PIXELS = None

REC = np.dtype([
    ("q", "<i2"), ("r", "<i2"), ("cluster", "<u2"), ("count", "<u2"),
    ("rep_ref", "<u4"), ("cr", "u1"), ("cg", "u1"), ("cb", "u1"),
    ("flags", "u1"), ("arrival", "u1"), ("coll", "u1"), ("packing", "u1"), ("res", "u1"),
])


def best_flush_rect(n: int, aspect: float = 1.0, max_aspect_drift: float = 0.08) -> tuple[int, int]:
    """Find (W, H) with W*H <= n closest to n and near desired aspect W/H."""
    target_h = math.sqrt(n / aspect)
    lo = max(1, int(math.floor(target_h * (1.0 - max_aspect_drift))))
    hi = max(lo + 1, int(math.ceil(target_h * (1.0 + max_aspect_drift))))
    best = (int(math.floor(math.sqrt(n))), int(math.floor(math.sqrt(n))))
    best_key = (n, 1e9)
    for h in range(lo, hi + 1):
        w = n // h
        if w < 1:
            continue
        rem = n - w * h
        drift = abs((w / h) - aspect)
        key = (rem, drift)
        if key < best_key:
            best_key = key
            best = (w, h)
    return best


def composite_from_atlas(
    bundle_dir: Path,
    cells: np.ndarray,
    keep_idx: np.ndarray,
    gx: np.ndarray,
    gy: np.ndarray,
    grid_w: int,
    grid_h: int,
    tile_px: int,
    atlas_px: int,
    block_size: int = 16,
    workers: int = 16,
) -> np.ndarray:
    """Decode each 16x16 WebP atlas sheet once and scatter tiles into the output canvas."""
    q = cells["q"][keep_idx].astype(np.int32)
    r = cells["r"][keep_idx].astype(np.int32)
    bq = np.floor_divide(q, block_size)
    br = np.floor_divide(r, block_size)
    lq = q - bq * block_size
    lr = r - br * block_size

    # Group kept cells by (bq, br)
    block_keys = (bq.astype(np.int64) << 32) | (br.astype(np.int64) & 0xFFFFFFFF)
    order = np.argsort(block_keys, kind="mergesort")
    sorted_keys = block_keys[order]
    split_pts = np.flatnonzero(np.diff(sorted_keys)) + 1
    starts = np.concatenate(([0], split_pts))
    ends = np.concatenate((split_pts, [len(order)]))

    out_h = grid_h * tile_px
    out_w = grid_w * tile_px
    canvas = np.zeros((out_h, out_w, 3), dtype=np.uint8)
    atlas_dir = bundle_dir / "atlas" / str(atlas_px)

    # Pre-extract arrays for fast worker indexing
    lq_o = lq[order]
    lr_o = lr[order]
    gx_o = gx[order]
    gy_o = gy[order]
    bq_u = bq[order[starts]]
    br_u = br[order[starts]]
    cr_o = cells["cr"][keep_idx][order]
    cg_o = cells["cg"][keep_idx][order]
    cb_o = cells["cb"][keep_idx][order]

    missing_blocks = 0

    def process_block(bi: int) -> int:
        s, e = int(starts[bi]), int(ends[bi])
        p = atlas_dir / f"{int(bq_u[bi])}_{int(br_u[bi])}.webp"
        if not p.exists():
            # Fallback to cell RGB color
            for k in range(s, e):
                y0 = int(gy_o[k]) * tile_px
                x0 = int(gx_o[k]) * tile_px
                canvas[y0:y0 + tile_px, x0:x0 + tile_px, 0] = cr_o[k]
                canvas[y0:y0 + tile_px, x0:x0 + tile_px, 1] = cg_o[k]
                canvas[y0:y0 + tile_px, x0:x0 + tile_px, 2] = cb_o[k]
            return 1
        with Image.open(p) as im:
            rgb = im.convert("RGB")
            if tile_px != atlas_px:
                arr_src = None
                for k in range(s, e):
                    sx = int(lq_o[k]) * atlas_px
                    sy = int(lr_o[k]) * atlas_px
                    patch = rgb.crop((sx, sy, sx + atlas_px, sy + atlas_px)).resize(
                        (tile_px, tile_px), Image.Resampling.LANCZOS
                    )
                    y0 = int(gy_o[k]) * tile_px
                    x0 = int(gx_o[k]) * tile_px
                    canvas[y0:y0 + tile_px, x0:x0 + tile_px] = np.asarray(patch)
            else:
                arr_src = np.asarray(rgb)
                for k in range(s, e):
                    sx = int(lq_o[k]) * atlas_px
                    sy = int(lr_o[k]) * atlas_px
                    y0 = int(gy_o[k]) * tile_px
                    x0 = int(gx_o[k]) * tile_px
                    canvas[y0:y0 + tile_px, x0:x0 + tile_px] = arr_src[
                        sy:sy + atlas_px, sx:sx + atlas_px
                    ]
        return 0

    n_blocks = len(starts)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for miss in ex.map(process_block, range(n_blocks)):
            missing_blocks += miss

    if missing_blocks:
        print(f"  warning: {missing_blocks}/{n_blocks} atlas blocks missing (filled with cell RGB)")
    return canvas


def find_valid_cells(
    bundle_dir: Path,
    cells: np.ndarray,
    atlas_px: int,
    block_size: int = 16,
    workers: int = 16,
) -> np.ndarray:
    """Return boolean mask of cells whose atlas slot has non-empty pixels (alpha > 0)."""
    q = cells["q"].astype(np.int32)
    r = cells["r"].astype(np.int32)
    bq = np.floor_divide(q, block_size)
    br = np.floor_divide(r, block_size)
    lq = q - bq * block_size
    lr = r - br * block_size

    block_keys = (bq.astype(np.int64) << 32) | (br.astype(np.int64) & 0xFFFFFFFF)
    order = np.argsort(block_keys, kind="mergesort")
    sorted_keys = block_keys[order]
    split_pts = np.flatnonzero(np.diff(sorted_keys)) + 1
    starts = np.concatenate(([0], split_pts))
    ends = np.concatenate((split_pts, [len(order)]))

    bq_u = bq[order[starts]]
    br_u = br[order[starts]]
    lq_o = lq[order]
    lr_o = lr[order]
    atlas_dir = bundle_dir / "atlas" / str(atlas_px)
    valid = np.zeros(len(cells), dtype=bool)

    def check_block(bi: int) -> None:
        s, e = int(starts[bi]), int(ends[bi])
        p = atlas_dir / f"{int(bq_u[bi])}_{int(br_u[bi])}.webp"
        if not p.exists():
            return
        with Image.open(p) as im:
            arr = np.asarray(im)
        has_a = arr.ndim == 3 and arr.shape[2] == 4
        if not has_a:
            valid[order[s:e]] = True
            return
        for k in range(s, e):
            sx = int(lq_o[k]) * atlas_px
            sy = int(lr_o[k]) * atlas_px
            if arr[sy:sy + atlas_px, sx:sx + atlas_px, 3].max() > 0:
                valid[order[k]] = True

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(check_block, range(len(starts))))
    return valid


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle", type=Path, help="Path to HexMap bundle directory")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--name", type=str, default=None)
    ap.add_argument("--tile-px", type=int, default=32, help="Output pixel size per tile")
    ap.add_argument("--atlas-px", type=int, default=None, help="Source atlas size (default: smallest >= tile-px)")
    ap.add_argument("--aspect", type=float, default=1.0, help="Target W/H aspect ratio")
    ap.add_argument("--preset", type=str, default="quality", choices=["fast", "balanced", "quality"])
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--jpeg-quality", type=int, default=92)
    ap.add_argument("--preview-px", type=int, default=4096)
    ap.add_argument("--reuse-layout", action="store_true", help="Reuse existing layout .npz if present")
    args = ap.parse_args()

    bundle_dir = args.bundle.resolve()
    manifest = json.loads((bundle_dir / "manifest.json").read_text())
    name = args.name or manifest.get("name") or bundle_dir.name
    avail_atlas = sorted(int(s) for s in manifest.get("atlas", {}).get("sizes", [32]))
    atlas_px = args.atlas_px
    if atlas_px is None:
        ge = [s for s in avail_atlas if s >= args.tile_px]
        atlas_px = ge[0] if ge else avail_atlas[-1]

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    layout_path = out_dir / f"{name}_layout_{args.preset}_a{args.aspect:.2f}.npz"

    t_all = time.perf_counter()
    cells = np.fromfile(bundle_dir / "cells.bin", REC)
    n_total = len(cells)

    if args.reuse_layout and layout_path.exists():
        t0 = time.perf_counter()
        z = np.load(layout_path)
        validate_layout(z, len(cells))
        keep_idx = z["keep_idx"]
        gx = z["gx"]
        gy = z["gy"]
        grid_w = int(z["grid_w"])
        grid_h = int(z["grid_h"])
        rmsd = float(z["rmsd"])
        solve_s = 0.0
        print(f"[{name}] reused layout {layout_path.name}: {grid_w}x{grid_h} ({len(keep_idx):,} cells, rmsd={rmsd:.2f})")
    else:
        t_val = time.perf_counter()
        valid_mask = find_valid_cells(
            bundle_dir=bundle_dir,
            cells=cells,
            atlas_px=atlas_px,
            block_size=int(manifest.get("atlas", {}).get("block", 16)),
            workers=args.threads,
        )
        valid_idx = np.flatnonzero(valid_mask)
        n_empty = n_total - len(valid_idx)
        if n_empty > 0:
            print(f"[{name}] filtered out {n_empty:,} empty/alpha=0 atlas cells ({len(valid_idx):,} valid) in {time.perf_counter()-t_val:.2f}s")

        grid_w, grid_h = best_flush_rect(len(valid_idx), aspect=args.aspect)
        n_keep = grid_w * grid_h
        n_drop = len(valid_idx) - n_keep
        if n_drop > 0:
            # Drop the fewest lowest-count valid cells to get an exact flush rectangle
            sub = np.argpartition(cells["count"][valid_idx], n_drop)[n_drop:]
            keep_idx = valid_idx[sub]
            keep_idx.sort()
        else:
            keep_idx = valid_idx

        q = cells["q"][keep_idx].astype(np.float64)
        r = cells["r"][keep_idx].astype(np.float64)
        x = math.sqrt(3.0) * (q + 0.5 * r)
        y = 1.5 * r
        xy = np.stack([x, y], axis=1)

        t0 = time.perf_counter()
        grid = ss.Grid.rectangle(grid_w, grid_h)
        res = ss.assign(xy, grid, preset=args.preset, normalize="fit", threads=args.threads, seed=0)
        solve_s = time.perf_counter() - t0
        gx = res.xy[:, 0].astype(np.int32)
        gy = res.xy[:, 1].astype(np.int32)
        rmsd = math.sqrt(res.cost / len(keep_idx))

        # Sanity check orientation correlation with input (x, y)
        corr_x = float(np.corrcoef(x, gx)[0, 1])
        corr_y = float(np.corrcoef(y, gy)[0, 1])
        print(
            f"[{name}] solved {len(keep_idx):,}/{n_total:,} cells (dropped {n_drop}) -> "
            f"{grid_w}x{grid_h} in {solve_s:.2f}s (preset={args.preset}, rmsd={rmsd:.2f} cells, "
            f"corr_x={corr_x:+.3f}, corr_y={corr_y:+.3f})"
        )
        np.savez_compressed(
            layout_path,
            keep_idx=keep_idx,
            gx=gx,
            gy=gy,
            grid_w=grid_w,
            grid_h=grid_h,
            rmsd=rmsd,
            n_total=n_total,
            solve_s=solve_s,
            corr_x=corr_x,
            corr_y=corr_y,
        )

    # Composite full image
    t1 = time.perf_counter()
    canvas = composite_from_atlas(
        bundle_dir=bundle_dir,
        cells=cells,
        keep_idx=keep_idx,
        gx=gx,
        gy=gy,
        grid_w=grid_w,
        grid_h=grid_h,
        tile_px=args.tile_px,
        atlas_px=atlas_px,
        block_size=int(manifest.get("atlas", {}).get("block", 16)),
        workers=args.threads,
    )
    comp_s = time.perf_counter() - t1
    out_h, out_w = canvas.shape[:2]
    print(f"[{name}] composited {out_w}x{out_h} ({out_w*out_h/1e6:.1f} MP) from atlas/{atlas_px} in {comp_s:.2f}s")

    # Save full-res JPEG
    t2 = time.perf_counter()
    full_img = Image.fromarray(canvas, mode="RGB")
    full_path = out_dir / f"{name}_shufflesnap_{grid_w}x{grid_h}_t{args.tile_px}.jpg"
    full_img.save(full_path, "JPEG", quality=args.jpeg_quality, subsampling=0)
    save_s = time.perf_counter() - t2
    full_mb = full_path.stat().st_size / (1024 * 1024)
    print(f"[{name}] saved {full_path.name} ({full_mb:.1f} MiB) in {save_s:.2f}s")

    # Save overview preview
    scale = min(args.preview_px / out_w, args.preview_px / out_h)
    pw = max(1, int(round(out_w * scale)))
    ph = max(1, int(round(out_h * scale)))
    prev_path = out_dir / f"{name}_shufflesnap_preview_{pw}x{ph}.jpg"
    full_img.resize((pw, ph), Image.Resampling.LANCZOS).save(prev_path, "JPEG", quality=92)

    # Save 1:1 center detail crop (2048x2048)
    cw = min(2048, out_w)
    ch = min(2048, out_h)
    cx0 = (out_w - cw) // 2
    cy0 = (out_h - ch) // 2
    crop_path = out_dir / f"{name}_shufflesnap_crop1to1_t{args.tile_px}.jpg"
    full_img.crop((cx0, cy0, cx0 + cw, cy0 + ch)).save(crop_path, "JPEG", quality=94)

    # Save metadata summary JSON
    meta = {
        "name": name,
        "bundle": str(bundle_dir),
        "n_total_cells": n_total,
        "n_placed_cells": int(len(keep_idx)),
        "grid_w": grid_w,
        "grid_h": grid_h,
        "tile_px": args.tile_px,
        "atlas_px": atlas_px,
        "output_w": out_w,
        "output_h": out_h,
        "megapixels": round(out_w * out_h / 1e6, 2),
        "preset": args.preset,
        "rmsd_cells": round(rmsd, 3),
        "solve_s": round(solve_s, 2),
        "composite_s": round(comp_s, 2),
        "save_s": round(save_s, 2),
        "total_s": round(time.perf_counter() - t_all, 2),
        "full_path": str(full_path),
        "full_mib": round(full_mb, 2),
        "preview_path": str(prev_path),
        "crop_path": str(crop_path),
        "layout_path": str(layout_path),
    }
    meta_path = out_dir / f"{name}_shufflesnap_t{args.tile_px}.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    print(f"[{name}] total {meta['total_s']:.2f}s -> {full_path}")


if __name__ == "__main__":
    main()
