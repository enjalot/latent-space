#!/usr/bin/env python3
"""Build a 423.9-gigapixel (64 px/tile) WebP ShuffleSnap pyramid for 103.49M MONET images.

100% CPU (zero GPU), ~10-12 GB peak RAM, 0 GB temp disk, band-by-band resumable.

Layout:
  - Grid: 10,170 x 10,176 = 103,489,920 cells
  - Base z=10 (64 px/tile): 650,880 x 651,264 px -> 636 x 636 tiles of 1024x1024 WebP (q=78, method=2)
  - 159 horizontal bands of 64 grid rows (= 4 tile rows at z=10, 2 at z=9, 1 at z=8)
  - Each band uses a single reused 8.00 GB POSIX SharedMemory canvas, populated via sorted os.pread()
    from /data2/hunt-lab/monet-thumbs128/*.blob across 16 CPU worker processes.
  - Deep zoom (>= 88 px/tile) Range-fetches native 128px thumbs directly from the existing shards
    via row-major thumbs.bin (12 B/cell) and meta.bin (8 B/cell).

Usage:
  python build_monet104m.py --out-dir STAGING --phase layout
  python build_monet104m.py --out-dir STAGING --phase bands [--start-band 0 --end-band 159]
  python build_monet104m.py --out-dir STAGING --phase coarsen
  python build_monet104m.py --out-dir STAGING --phase all
"""
from __future__ import annotations

import argparse
import gc
import io
import json
import math
import os
import resource
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import shared_memory
from pathlib import Path

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None

BUNDLE_DIR = Path("/data2/hunt-lab/hexmap/monet104-base")
THUMBS_DIR = Path("/data2/hunt-lab/monet-thumbs128")

GRID_W = 10170  # 10170 * 10176 = 103,489,920 (keeps 99.9996% of 103,490,289 valid MONET thumbs!)
GRID_H = 10176  # 159 * 64 exact full bands
N_GRID = GRID_W * GRID_H  # 103,489,920
TILE_PX = 64
TILE_SIZE = 1024  # 16 x 16 cells per z_max tile
BAND_ROWS = 64    # 4 tile rows at z=10, 2 at z=9, 1 at z=8
N_BANDS = GRID_H // BAND_ROWS  # 159
MAX_Z = 10        # 1024 * 2^10 = 1,048,576 >= 651,264; z=10 is 64px, z=0 is 0.0625px (1x1 tile)
WEBP_QUALITY = 78
WEBP_METHOD = 2

CELL_REC = np.dtype([
    ("q", "<i2"), ("r", "<i2"), ("cluster", "<u2"), ("count", "<u2"),
    ("rep_ref", "<u4"), ("cr", "u1"), ("cg", "u1"), ("cb", "u1"),
    ("flags", "u1"), ("arrival", "u1"), ("coll", "u1"), ("packing", "u1"), ("res", "u1"),
])
MEM_REC = np.dtype([("ref", "<u4"), ("coll", "u1"), ("slot", "u1"), ("res", "<u2")])
THUMB_REC = np.dtype([("offset", "<u4"), ("length", "<u4"), ("shard", "<u2"), ("store", "<u2")])
META_REC = np.dtype([("q", "<i2"), ("r", "<i2"), ("cluster", "<u2"), ("count", "<u2")])


def rss_gb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024.0 * 1024.0)


# ---------------------------------------------------------------------------
# Phase 1: Resolve byte ranges + global 103.49M ShuffleSnap solve
# ---------------------------------------------------------------------------

def run_layout(out_dir: Path, threads: int, preset: str) -> None:
    import shufflesnap as ss

    out_dir.mkdir(parents=True, exist_ok=True)
    meta_json = out_dir / "layout_meta.json"
    thumbs_path = out_dir / "thumbs.bin"
    meta_path = out_dir / "meta.bin"
    if meta_json.exists() and thumbs_path.exists() and meta_path.exists():
        print(f"[layout] already complete ({meta_json}); skipping.")
        return

    t_all = time.perf_counter()
    print(f"[layout] loading cells.bin & members.idx from {BUNDLE_DIR}...", flush=True)
    manifest = json.loads((BUNDLE_DIR / "manifest.json").read_text())
    cells = np.fromfile(BUNDLE_DIR / "cells.bin", CELL_REC)
    idx_bytes = np.fromfile(BUNDLE_DIR / "members.idx", dtype="<u8")
    idx_rec = (idx_bytes // 8).astype(np.int64)
    n_cells = len(cells)
    n_total = int(idx_rec[-1])
    counts = np.diff(idx_rec).astype(np.int32)
    assert len(counts) == n_cells

    # Read all member refs (414 MB)
    refs = np.empty(n_total, dtype=np.uint32)
    pos = 0
    for sh in manifest["files"]["members"]["shards"]:
        arr = np.fromfile(BUNDLE_DIR / sh["url"], MEM_REC)
        refs[pos:pos + len(arr)] = arr["ref"]
        pos += len(arr)
    assert pos == n_total
    print(f"[layout] loaded {n_total:,} member refs across {n_cells:,} cells in {time.perf_counter()-t_all:.1f}s (RSS={rss_gb():.2f} GB)", flush=True)

    # Resolve offset + length for every ref against the 10,880 .offsets.u64 files
    t1 = time.perf_counter()
    shards = ((refs >> 14) & 0x3FFF).astype(np.uint16)
    rows = (refs & 0x3FFF).astype(np.uint16)
    del refs

    offsets = np.zeros(n_total, dtype=np.uint32)
    lengths = np.zeros(n_total, dtype=np.uint32)

    order = np.argsort(shards, kind="mergesort")
    s_sorted = shards[order]
    sp = np.flatnonzero(np.diff(s_sorted)) + 1
    starts = np.concatenate(([0], sp))
    ends = np.concatenate((sp, [n_total]))

    for bi in range(len(starts)):
        s, e = int(starts[bi]), int(ends[bi])
        sh_id = int(s_sorted[s])
        off_p = THUMBS_DIR / f"{sh_id:04d}.offsets.u64"
        if not off_p.exists():
            continue
        o = np.fromfile(off_p, dtype="<u8")
        sl = order[s:e]
        r_sl = rows[sl].astype(np.int64)
        ok = r_sl + 1 < len(o)
        if not np.all(ok):
            sl = sl[ok]
            r_sl = r_sl[ok]
        b0 = o[r_sl]
        b1 = o[r_sl + 1]
        if np.any(b1 < b0) or np.any(b1 > 2**32):
            raise ValueError(f"Invalid offsets in {off_p}")
        offsets[sl] = b0.astype(np.uint32)
        lengths[sl] = (b1 - b0).astype(np.uint32)

    del order, s_sorted, sp, starts, ends, rows
    gc.collect()

    valid_mask = lengths > 0
    n_valid = int(valid_mask.sum())
    print(f"[layout] resolved {n_valid:,}/{n_total:,} valid thumbs (dropped {n_total - n_valid:,} zero-len) in {time.perf_counter()-t1:.1f}s (RSS={rss_gb():.2f} GB)", flush=True)
    assert n_valid >= N_GRID, f"not enough valid thumbs: {n_valid} < {N_GRID}"

    # Build cell_of_member (u32, 414 MB) and trim excess (~0.085%) from largest cells' tail slots
    cell_of = np.repeat(np.arange(n_cells, dtype=np.uint32), counts)
    # Keep only valid entries
    valid_idx = np.flatnonzero(valid_mask)
    del valid_mask
    n_excess = n_valid - N_GRID
    if n_excess > 0:
        # Compute slot-within-cell for each member; drop items with largest slot index (only trims huge cells!)
        slot_in_cell = np.arange(n_total, dtype=np.int64) - np.repeat(idx_rec[:-1], counts)
        v_slots = slot_in_cell[valid_idx]
        del slot_in_cell
        # Keep the N_GRID items with smallest slot_in_cell (so every cell keeps its lowest-rank representatives)
        keep_sub = np.argpartition(v_slots, N_GRID)[:N_GRID]
        keep_idx = valid_idx[keep_sub]
        keep_idx.sort()
        del v_slots, keep_sub
    else:
        keep_idx = valid_idx
    del valid_idx, idx_bytes, idx_rec, counts

    k_off = offsets[keep_idx]
    k_len = lengths[keep_idx]
    k_sh = shards[keep_idx]
    k_cell = cell_of[keep_idx]
    del offsets, lengths, shards, cell_of, keep_idx
    gc.collect()

    # Build jittered 2D coordinates from hex cell centers
    t2 = time.perf_counter()
    cq = cells["q"].astype(np.float32)
    cr = cells["r"].astype(np.float32)
    hx = (math.sqrt(3.0) * (cq + 0.5 * cr)).astype(np.float32)
    hy = (1.5 * cr).astype(np.float32)

    rng = np.random.default_rng(42)
    xy = np.empty((N_GRID, 2), dtype=np.float32)
    # Add small disk jitter (radius <= 0.72) inside each unit hex cell
    chunk = 8_000_000
    for s in range(0, N_GRID, chunk):
        e = min(N_GRID, s + chunk)
        m = e - s
        ang = rng.uniform(0.0, 2.0 * math.pi, size=m).astype(np.float32)
        rad = (0.72 * np.sqrt(rng.random(size=m, dtype=np.float32))).astype(np.float32)
        c_sl = k_cell[s:e]
        xy[s:e, 0] = hx[c_sl] + rad * np.cos(ang)
        xy[s:e, 1] = hy[c_sl] + rad * np.sin(ang)
    del hx, hy, cq, cr
    gc.collect()

    print(f"[layout] running shufflesnap.assign on {N_GRID:,} points -> {GRID_W}x{GRID_H} (preset={preset}, threads={threads}, RSS={rss_gb():.2f} GB)...", flush=True)
    t_ss = time.perf_counter()
    res = ss.assign(xy, ss.Grid.rectangle(GRID_W, GRID_H), preset=preset, normalize="fit", threads=threads, seed=0)
    solve_s = time.perf_counter() - t_ss
    rmsd = math.sqrt(res.cost / N_GRID)

    gx = res.xy[:, 0].astype(np.int32)
    gy = res.xy[:, 1].astype(np.int32)
    # Sample correlation on 200k points
    samp = np.arange(0, N_GRID, N_GRID // 200_000)
    corr_x = float(np.corrcoef(xy[samp, 0], gx[samp])[0, 1])
    corr_y = float(np.corrcoef(xy[samp, 1], gy[samp])[0, 1])
    del xy, res
    gc.collect()
    print(f"[layout] solved in {solve_s:.1f}s (rmsd={rmsd:.2f} cells, corr_x={corr_x:+.4f}, corr_y={corr_y:+.4f}, RSS={rss_gb():.2f} GB)", flush=True)

    # Write thumbs.bin (1.24 GB) and meta.bin (828 MB) in row-major grid order (gy * GRID_W + gx)
    t3 = time.perf_counter()
    gpos = gy.astype(np.int64) * GRID_W + gx.astype(np.int64)
    del gx, gy

    thumbs_mm = np.memmap(thumbs_path, dtype=THUMB_REC, mode="w+", shape=(N_GRID,))
    thumbs_mm["offset"][gpos] = k_off
    thumbs_mm["length"][gpos] = k_len
    thumbs_mm["shard"][gpos] = k_sh
    thumbs_mm["store"][gpos] = 0
    thumbs_mm.flush()
    del thumbs_mm, k_off, k_len, k_sh
    gc.collect()

    meta_mm = np.memmap(meta_path, dtype=META_REC, mode="w+", shape=(N_GRID,))
    meta_mm["q"][gpos] = cells["q"][k_cell]
    meta_mm["r"][gpos] = cells["r"][k_cell]
    meta_mm["cluster"][gpos] = cells["cluster"][k_cell]
    meta_mm["count"][gpos] = cells["count"][k_cell]
    meta_mm.flush()
    del meta_mm, k_cell, gpos
    gc.collect()

    # Compact cluster & family names for click inspector
    clusters = json.loads((BUNDLE_DIR / "clusters.json").read_text())
    families = json.loads((BUNDLE_DIR / "families.json").read_text())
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

    meta_info = {
        "grid_w": GRID_W,
        "grid_h": GRID_H,
        "n_grid": N_GRID,
        "n_total_members": n_total,
        "n_valid_members": n_valid,
        "preset": preset,
        "solve_s": round(solve_s, 2),
        "rmsd_cells": round(rmsd, 3),
        "corr_x": round(corr_x, 5),
        "corr_y": round(corr_y, 5),
        "total_layout_s": round(time.perf_counter() - t_all, 2),
    }
    meta_json.write_text(json.dumps(meta_info, indent=2) + "\n")
    print(f"[layout] wrote thumbs.bin + meta.bin + names.json in {time.perf_counter()-t3:.1f}s (total {meta_info['total_layout_s']:.1f}s)", flush=True)


# ---------------------------------------------------------------------------
# Phase 2: 159-band streaming WebP render (8.0 GB shared canvas, 0 GB temp disk)
# ---------------------------------------------------------------------------

_SHM = None
_CANVAS = None
_CANVAS_SHAPE = None


def _init_worker(shm_name: str, shape: tuple[int, int, int]) -> None:
    global _SHM, _CANVAS, _CANVAS_SHAPE
    try:
        os.nice(15)
    except OSError:
        pass
    _SHM = shared_memory.SharedMemory(name=shm_name)
    _CANVAS = np.ndarray(shape, dtype=np.uint8, buffer=_SHM.buf)
    _CANVAS_SHAPE = shape


def _decode_shard_chunk(tasks: list[tuple[int, np.ndarray, np.ndarray, np.ndarray, np.ndarray]]) -> tuple[int, int]:
    """Decode sorted offsets for a batch of shards and write 64x64 patches directly into _CANVAS."""
    ok = 0
    err = 0
    for sh_id, offs, lens, lxs, lys in tasks:
        p = THUMBS_DIR / f"{sh_id:04d}.blob"
        try:
            fd = os.open(p, os.O_RDONLY)
        except OSError:
            err += len(offs)
            continue
        try:
            for i in range(len(offs)):
                b0 = int(offs[i])
                bl = int(lens[i])
                if bl <= 0:
                    err += 1
                    continue
                raw = os.pread(fd, bl, b0)
                try:
                    with Image.open(io.BytesIO(raw)) as im:
                        if im.mode != "RGB":
                            im = im.convert("RGB")
                        if im.size == (128, 128):
                            a = np.asarray(im, dtype=np.uint16)
                            ds = ((a[0::2, 0::2] + a[0::2, 1::2] + a[1::2, 0::2] + a[1::2, 1::2] + 2) >> 2).astype(np.uint8)
                        else:
                            w, h = im.size
                            if w != h:
                                s = min(w, h)
                                im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
                            ds = np.asarray(im.resize((64, 64), Image.Resampling.BILINEAR), dtype=np.uint8)
                        y0 = int(lys[i]) * 64
                        x0 = int(lxs[i]) * 64
                        _CANVAS[y0:y0 + 64, x0:x0 + 64] = ds
                        ok += 1
                except Exception:
                    err += 1
        finally:
            os.close(fd)
    return ok, err


def _save_tile_strip(job: tuple[int, int, int, int, int, str, int]) -> int:
    """Save a slice [tx0, tx1) of one tile row for z=10/9/8 from _CANVAS."""
    z, local_ty, global_ty, tx0, tx1, out_dir_s, factor = job
    z_row_dir = Path(out_dir_s) / "tiles" / str(z) / str(global_ty)
    z_row_dir.mkdir(parents=True, exist_ok=True)
    src_tile_span = TILE_SIZE * factor
    canvas_w = GRID_W * TILE_PX
    y0 = local_ty * src_tile_span
    y1 = y0 + src_tile_span
    for tx in range(tx0, tx1):
        x0 = tx * src_tile_span
        x1 = min(canvas_w, x0 + src_tile_span)
        patch = _CANVAS[y0:y1, x0:x1]
        if factor == 1:
            im = Image.fromarray(patch, mode="RGB")
        elif factor == 2:
            # Handle any odd width cleanly (here GRID_W*64 = 650,880 is divisible by 64, so always exact!)
            a = patch.astype(np.uint16)
            ds = ((a[0::2, 0::2] + a[0::2, 1::2] + a[1::2, 0::2] + a[1::2, 1::2] + 2) >> 2).astype(np.uint8)
            im = Image.fromarray(ds, mode="RGB")
        else:
            a = patch.astype(np.uint16)
            d1 = (a[0::2, 0::2] + a[0::2, 1::2] + a[1::2, 0::2] + a[1::2, 1::2] + 2) >> 2
            ds = ((d1[0::2, 0::2] + d1[0::2, 1::2] + d1[1::2, 0::2] + d1[1::2, 1::2] + 2) >> 2).astype(np.uint8)
            im = Image.fromarray(ds, mode="RGB")
        im.save(z_row_dir / f"{tx}.webp", "WEBP", quality=WEBP_QUALITY, method=WEBP_METHOD)
    return tx1 - tx0


def run_bands(out_dir: Path, workers: int, start_band: int, end_band: int) -> None:
    thumbs_path = out_dir / "thumbs.bin"
    assert thumbs_path.exists(), f"missing {thumbs_path}; run --phase layout first"
    done_dir = out_dir / "bands_done"
    done_dir.mkdir(parents=True, exist_ok=True)

    thumbs_mm = np.memmap(thumbs_path, dtype=THUMB_REC, mode="r", shape=(GRID_H, GRID_W))
    canvas_shape = (BAND_ROWS * TILE_PX, GRID_W * TILE_PX, 3)  # (4096, 650880, 3) = 8.00 GB
    nbytes = int(np.prod(canvas_shape))

    pending = [b for b in range(start_band, min(end_band, N_BANDS)) if not (done_dir / f"b{b:03d}.done").exists()]
    if not pending:
        print(f"[bands] all bands in [{start_band}, {end_band}) already done!")
        return

    print(f"[bands] rendering {len(pending)} bands (out of {N_BANDS}), canvas={canvas_shape} ({nbytes/1e9:.2f} GB), workers={workers}", flush=True)

    shm = shared_memory.SharedMemory(create=True, size=nbytes)
    try:
        canvas = np.ndarray(canvas_shape, dtype=np.uint8, buffer=shm.buf)
        t_run = time.perf_counter()
        completed = 0

        with ProcessPoolExecutor(
            max_workers=workers,
            initializer=_init_worker,
            initargs=(shm.name, canvas_shape),
        ) as ex:
            for b in pending:
                tb0 = time.perf_counter()
                canvas.fill(10)  # subtle dark fallback if any single webp fails decode

                # Slice band's 64 x 10,170 thumbs (7.8 MB)
                gy0 = b * BAND_ROWS
                sub = np.array(thumbs_mm[gy0:gy0 + BAND_ROWS, :], copy=True)
                sh_arr = sub["shard"].ravel()
                off_arr = sub["offset"].ravel()
                len_arr = sub["length"].ravel()
                n_band = len(sh_arr)
                lys_all = np.repeat(np.arange(BAND_ROWS, dtype=np.uint16), GRID_W)
                lxs_all = np.tile(np.arange(GRID_W, dtype=np.uint16), BAND_ROWS)

                # Sort by (shard, offset) for coalesced NVMe pread
                keys = (sh_arr.astype(np.uint64) << 32) | off_arr.astype(np.uint64)
                order = np.argsort(keys, kind="mergesort")
                sh_s = sh_arr[order]
                off_s = off_arr[order]
                len_s = len_arr[order]
                lx_s = lxs_all[order]
                ly_s = lys_all[order]

                sp = np.flatnonzero(np.diff(sh_s)) + 1
                starts = np.concatenate(([0], sp))
                ends = np.concatenate((sp, [n_band]))

                # Partition shards into ~64 chunks for balanced worker dispatch
                n_sh = len(starts)
                n_chunks = min(n_sh, workers * 4)
                chunks = []
                for ci in range(n_chunks):
                    c0 = (ci * n_sh) // n_chunks
                    c1 = ((ci + 1) * n_sh) // n_chunks
                    tasks = []
                    for si in range(c0, c1):
                        s, e = int(starts[si]), int(ends[si])
                        tasks.append((int(sh_s[s]), off_s[s:e], len_s[s:e], lx_s[s:e], ly_s[s:e]))
                    chunks.append(tasks)

                ok_tot = err_tot = 0
                for ok, err in ex.map(_decode_shard_chunk, chunks):
                    ok_tot += ok
                    err_tot += err
                if err_tot or ok_tot != n_band:
                    raise RuntimeError(f"Band {b} incomplete ({ok_tot}/{n_band} decoded)")
                t_dec = time.perf_counter() - tb0

                t_enc0 = time.perf_counter()
                row_jobs = []
                full_w = GRID_W * TILE_PX
                nx10 = math.ceil(full_w / TILE_SIZE)
                nx9 = math.ceil(full_w / (TILE_SIZE * 2))
                nx8 = math.ceil(full_w / (TILE_SIZE * 4))
                for l_ty in range(4):
                    for s_i in range(4):
                        row_jobs.append((MAX_Z, l_ty, b * 4 + l_ty, (s_i * nx10) // 4, ((s_i + 1) * nx10) // 4, str(out_dir), 1))
                for l_ty in range(2):
                    for s_i in range(2):
                        row_jobs.append((MAX_Z - 1, l_ty, b * 2 + l_ty, (s_i * nx9) // 2, ((s_i + 1) * nx9) // 2, str(out_dir), 2))
                row_jobs.append((MAX_Z - 2, 0, b, 0, nx8, str(out_dir), 4))
                tiles_written = sum(ex.map(_save_tile_strip, row_jobs))
                t_enc = time.perf_counter() - t_enc0

                (done_dir / f"b{b:03d}.done").write_text(f"ok={ok_tot} err={err_tot} dec={t_dec:.1f}s enc={t_enc:.1f}s\n")
                completed += 1
                avg_b = (time.perf_counter() - t_run) / completed
                rem_min = avg_b * (len(pending) - completed) / 60.0
                print(
                    f"[band {b:03d}/{N_BANDS-1}] ok={ok_tot:,} err={err_tot} tiles={tiles_written:,} "
                    f"dec={t_dec:.1f}s enc={t_enc:.1f}s total={t_dec+t_enc:.1f}s | done={completed}/{len(pending)} ETA={rem_min:.1f}m",
                    flush=True,
                )
    finally:
        shm.close()
        shm.unlink()


# ---------------------------------------------------------------------------
# Phase 3: Coarsen z=7..0 from z=8 + write manifest.json
# ---------------------------------------------------------------------------

def _coarsen_row(job: tuple[int, int, int, int, int, str]) -> int:
    z, ty, child_nx, child_ny, nx, out_dir_s = job
    out_root = Path(out_dir_s) / "tiles"
    child_z = z + 1
    row_dir = out_root / str(z) / str(ty)
    row_dir.mkdir(parents=True, exist_ok=True)
    for tx in range(nx):
        # Gather 2x2 child tiles (clipped at right/bottom edge)
        pieces = []
        w_tot = 0
        h_tot = 0
        for dy in (0, 1):
            cy = ty * 2 + dy
            if cy >= child_ny:
                continue
            row_w = 0
            row_h = 0
            for dx in (0, 1):
                cx = tx * 2 + dx
                if cx >= child_nx:
                    continue
                cp = out_root / str(child_z) / str(cy) / f"{cx}.webp"
                with Image.open(cp) as cim:
                    arr = np.asarray(cim.convert("RGB"))
                pieces.append((dx, dy, arr))
                row_w += arr.shape[1]
                row_h = max(row_h, arr.shape[0])
            w_tot = max(w_tot, row_w)
            h_tot += row_h
        # Stitch child block and resize 2x
        buf = np.zeros((h_tot, w_tot, 3), dtype=np.uint8)
        for dx, dy, arr in pieces:
            ph, pw = arr.shape[:2]
            ox = TILE_SIZE if dx == 1 else 0
            oy = TILE_SIZE if dy == 1 else 0
            buf[oy:oy + ph, ox:ox + pw] = arr
        tw = max(1, (w_tot + 1) // 2)
        th = max(1, (h_tot + 1) // 2)
        im = Image.fromarray(buf, mode="RGB").resize((tw, th), Image.Resampling.LANCZOS)
        im.save(row_dir / f"{tx}.webp", "WEBP", quality=WEBP_QUALITY + 4, method=3)
    return nx


def run_coarsen(out_dir: Path, workers: int) -> None:
    t0 = time.perf_counter()
    # Check all bands exist
    done_dir = out_dir / "bands_done"
    for band in range(N_BANDS):
        marker = done_dir / f"b{band:03d}.done"
        if not marker.is_file() or marker.read_text().split()[:2] != [f"ok={GRID_W*BAND_ROWS}", "err=0"]:
            raise ValueError(f"Missing or incomplete band {band}")

    full_w = GRID_W * TILE_PX
    full_h = GRID_H * TILE_PX
    levels = []
    for z in range(MAX_Z, -1, -1):
        scale = 1 << (MAX_Z - z)
        lw = max(1, (full_w + scale - 1) // scale)
        lh = max(1, (full_h + scale - 1) // scale)
        nx = (lw + TILE_SIZE - 1) // TILE_SIZE
        ny = (lh + TILE_SIZE - 1) // TILE_SIZE
        levels.append({"z": z, "w": lw, "h": lh, "nx": nx, "ny": ny, "tile_px": TILE_PX / scale})
    levels.sort(key=lambda d: d["z"])

    with ProcessPoolExecutor(max_workers=workers) as ex:
        for z in range(MAX_Z - 3, -1, -1):
            cur = levels[z]
            ch = levels[z + 1]
            jobs = [(z, ty, ch["nx"], ch["ny"], cur["nx"], str(out_dir)) for ty in range(cur["ny"])]
            nt = sum(ex.map(_coarsen_row, jobs))
            print(f"[coarsen] z={z} ({cur['w']}x{cur['h']}, {cur['nx']}x{cur['ny']} = {nt:,} tiles)", flush=True)

    # Save a 4096px preview from z=2 (2544x2544) or z=3 (5088x5088)
    z3 = levels[3]
    canvas = np.zeros((z3["h"], z3["w"], 3), dtype=np.uint8)
    for ty in range(z3["ny"]):
        for tx in range(z3["nx"]):
            with Image.open(out_dir / "tiles" / "3" / str(ty) / f"{tx}.webp") as im:
                arr = np.asarray(im.convert("RGB"))
            y0, x0 = ty * TILE_SIZE, tx * TILE_SIZE
            canvas[y0:y0 + arr.shape[0], x0:x0 + arr.shape[1]] = arr
    Image.fromarray(canvas, "RGB").resize((4096, 4096), Image.Resampling.LANCZOS).save(
        out_dir / "preview_4096.jpg", "JPEG", quality=92
    )

    lay = json.loads((out_dir / "layout_meta.json").read_text())
    total_tiles = sum(lv["nx"] * lv["ny"] for lv in levels)
    out_manifest = {
        "id": "monet104m",
        "label": "MONET 104M (All)",
        "hexmapId": "monet104",
        "noun": "pictures",
        "nRows": lay["n_total_members"],
        "nCells": N_GRID,
        "gridW": GRID_W,
        "gridH": GRID_H,
        "rmsdCells": lay["rmsd_cells"],
        "maxNativePx": 128,
        "nativePxNote": "128px native (R2/local MONET shards)",
        "nativeThresholdPx": 88,
        "thumbsRangeMode": True,
        "pyramid": {
            "tile_size": TILE_SIZE,
            "base_tile_px": TILE_PX,
            "max_z": MAX_Z,
            "full_w": full_w,
            "full_h": full_h,
            "tile_ext": "webp",
            "tile_pattern": "tiles/{z}/{ty}/{tx}.webp",
            "levels": levels,
            "total_tiles": total_tiles,
        },
        "stores": [
            {
                "id": 0,
                "key": "monet",
                "px": 128,
                "blob": "/hunt-lab/data/monet-thumbs128/{shard:04d}.blob",
            }
        ],
    }
    (out_dir / "manifest.json").write_text(json.dumps(out_manifest, indent=2) + "\n")
    print(f"[coarsen] DONE in {time.perf_counter()-t0:.1f}s -> {out_dir / 'manifest.json'}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", choices=["layout", "bands", "coarsen", "all"], required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--preset", type=str, default="fast", choices=["fast", "balanced"])
    ap.add_argument("--start-band", type=int, default=0)
    ap.add_argument("--end-band", type=int, default=N_BANDS)
    args = ap.parse_args()

    try:
        os.nice(15)
    except OSError:
        pass

    if args.phase in ("layout", "all"):
        run_layout(args.out_dir, threads=args.workers, preset=args.preset)
    if args.phase in ("bands", "all"):
        run_bands(args.out_dir, workers=args.workers, start_band=args.start_band, end_band=args.end_band)
    if args.phase in ("coarsen", "all"):
        run_coarsen(args.out_dir, workers=args.workers)


if __name__ == "__main__":
    main()
