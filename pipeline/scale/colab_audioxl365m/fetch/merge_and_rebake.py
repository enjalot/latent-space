"""Merge original 79,831 open/sharealike Opus clips + newly fetched quilt/pilot clips and rebake audio-opus-2."""
from __future__ import annotations

import gzip
import json
import sqlite3
import struct
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "pipeline"))
from hexmap.bake import index_bundle

from store import BUILD_ROOT, BUNDLE_ROOT, DB_PATH, SHARDS_DIR


def main() -> None:
    t0 = time.monotonic()
    lay = np.load(BUILD_ROOT / "base/layout.npz")
    coc = lay["cell_of_cent"]
    cq = lay["cq"]
    cr = lay["cr"]
    nc = len(cq)
    cent_of_cell = np.empty(nc, dtype=np.int64)
    live = np.flatnonzero(coc >= 0)
    cent_of_cell[coc[live]] = live

    # 1. Load original 79,831 open/sharealike packed clips (indexed by centroid_id -> remapped to cell_id)
    opus_src = BUILD_ROOT / "opus"
    M = 1 << 20
    wf_cent = np.fromfile(opus_src / "waveforms.bin", dtype=np.uint8).reshape(M, 33)
    wf_cell = np.ascontiguousarray(wf_cent[cent_of_cell]).copy()

    idx_dt = np.dtype([("shard", "<u2"), ("res", "<u2"), ("length", "<u4"), ("offset", "<u8")])
    idx_cent = np.fromfile(opus_src / "opus_cells.bin", dtype=idx_dt)
    idx_cell = np.ascontiguousarray(idx_cent[cent_of_cell])

    base_shards = {int(sp.stem.split("_")[1]): sp.read_bytes() for sp in sorted(opus_src.glob("opus_*.opuspack"))}
    base_meta_raw = json.loads(gzip.decompress((opus_src / "opus_meta.json.gz").read_bytes()).decode("utf-8"))
    meta_out: dict[str, dict] = {}
    for k_str, v in base_meta_raw.items():
        ci = int(coc[int(k_str)])
        if ci >= 0:
            v2 = dict(v)
            v2.setdefault("u", "https://huggingface.co/datasets/laion/laion-audio-xl")
            meta_out[str(ci)] = v2

    # Map cell_id -> raw Ogg/Opus bytes (starting with original 79,831 clips)
    clip_bytes: dict[int, bytes] = {}
    base_cells = np.flatnonzero(idx_cell["length"] > 0)
    for ci in base_cells.tolist():
        rec = idx_cell[ci]
        clip_bytes[ci] = base_shards[int(rec["shard"])][int(rec["offset"]):int(rec["offset"]) + int(rec["length"])]
    del base_shards
    n_base = len(clip_bytes)

    # 2. Overlay newly fetched clips from fetch_quilt/state.db
    extra_shards = {int(sp.stem.split("_")[1]): sp.read_bytes() for sp in sorted(SHARDS_DIR.glob("extra_*.opuspack"))}
    tier_counts: dict[str, int] = {}
    n_added = 0
    if DB_PATH.exists():
        conn = sqlite3.connect(str(DB_PATH), timeout=30)
        # Load source URLs from successful attempts + timestamped start_s from sample_plan/rows/start.f32.npy
        url_by_cell: dict[int, str] = {}
        for c_id, u_s in conn.execute("SELECT cell_id, url FROM attempts WHERE status='ok' AND url IS NOT NULL"):
            url_by_cell[int(c_id)] = str(u_s)
        start_mm = None
        start_p = BUILD_ROOT / "sample_plan/rows/start.f32.npy"
        if start_p.exists():
            start_mm = np.load(start_p, mmap_mode="r")
        for row in conn.execute(
            "SELECT cell_id, tier, row_id, audio_id, source, licence, caption, tax_l1, shard, offset, length, wf, sc_u8 "
            "FROM clips"
        ):
            cid, tier, rid, aid, src, lic, cap, tl1, sh, off, ln, wf_b, sc_u8 = row
            cid = int(cid)
            if cid in clip_bytes:
                continue  # never overwrite original open/sharealike packed clip
            sh_data = extra_shards.get(int(sh))
            if sh_data is None or off + ln > len(sh_data):
                continue
            clip_bytes[cid] = sh_data[off:off + ln]
            wf_cell[cid, :32] = np.frombuffer(wf_b, dtype=np.uint8)
            wf_cell[cid, 32] = int(sc_u8)
            u_link = url_by_cell.get(cid, "")
            if u_link and "youtube.com/watch?v=" in u_link and "&t=" not in u_link and start_mm is not None and rid is not None:
                st_s = float(start_mm[int(rid)])
                if np.isfinite(st_s) and st_s >= 1.0:
                    u_link = f"{u_link}&t={int(st_s)}s"
            entry = {
                "aid": int(aid) if aid is not None else 0,
                "l1": tl1 or "",
                "cap": (cap or "")[:120],
                "lic": lic or "",
                "attr": (src or "")[:80],
            }
            if u_link:
                entry["u"] = u_link
            meta_out[str(cid)] = entry
            tier_counts[tier] = tier_counts.get(tier, 0) + 1
            n_added += 1
        conn.close()
    del extra_shards

    from preview_metadata import enrich, write_tiles
    enrich(meta_out)
    meta_pattern = write_tiles(meta_out)

    # 3. Repack spatially into 16x16 (tq, tr) tiles (audio-opus-2)
    TS = 16
    SHIFT = 4
    tiles: dict[tuple[int, int], list[int]] = {}
    for ci in sorted(clip_bytes.keys()):
        key = (int(cq[ci]) >> SHIFT, int(cr[ci]) >> SHIFT)
        tiles.setdefault(key, []).append(ci)

    opus_dst = BUNDLE_ROOT / "baked" / "opus"
    opus_dst.mkdir(parents=True, exist_ok=True)
    for old in list(opus_dst.glob("opus_tile_*.atiles")) + list(opus_dst.glob("opus_*.opuspack")):
        old.unlink(missing_ok=True)

    SHARD_CAP = 64 * 1024 * 1024
    tile_idx_dt = np.dtype([
        ("tq", "<i2"), ("tr", "<i2"),
        ("shard", "<u2"), ("count", "<u2"),
        ("byte_len", "<u4"), ("byte_off", "<u8"),
    ])
    sorted_keys = sorted(tiles.keys())
    tile_idx = np.zeros(len(sorted_keys), dtype=tile_idx_dt)

    shard_id = 0
    cur_buf = bytearray()
    total_audio_bytes = 0

    def flush_shard():
        nonlocal shard_id, cur_buf
        if not cur_buf:
            return
        (opus_dst / f"opus_tile_{shard_id:04d}.atiles").write_bytes(cur_buf)
        shard_id += 1
        cur_buf = bytearray()

    for ti, (tq, tr) in enumerate(sorted_keys):
        cids = tiles[(tq, tr)]
        n_c = len(cids)
        hdr = bytearray(4 + 12 * n_c)
        struct.pack_into("<HH", hdr, 0, n_c, 0)
        payload = bytearray()
        for j, ci in enumerate(cids):
            cb = clip_bytes[ci]
            struct.pack_into("<III", hdr, 4 + 12 * j, ci, len(payload), len(cb))
            payload.extend(cb)
        blob = bytes(hdr) + bytes(payload)
        if cur_buf and len(cur_buf) + len(blob) > SHARD_CAP:
            flush_shard()
        off = len(cur_buf)
        cur_buf.extend(blob)
        total_audio_bytes += len(blob)
        tile_idx[ti] = (tq, tr, shard_id, n_c, len(blob), off)
    flush_shard()

    wf_gz_p = BUNDLE_ROOT / "baked" / "waveforms.bin.gz"
    wf_gz_p.write_bytes(gzip.compress(wf_cell.tobytes(), compresslevel=9))
    (opus_dst / "audio_tiles.bin").write_bytes(tile_idx.tobytes())
    tiles_gz_p = opus_dst / "audio_tiles.bin.gz"
    tiles_gz_p.write_bytes(gzip.compress(tile_idx.tobytes(), compresslevel=9))
    (opus_dst / "opus_meta.json.gz").write_bytes(
        gzip.compress(json.dumps(meta_out, separators=(",", ":")).encode("utf-8"), 9)
    )

    n_packed = len(clip_bytes)
    man_p = BUNDLE_ROOT / "manifest.json"
    man = json.loads(man_p.read_text())
    man.setdefault("baked", {})["audio_opus"] = {
        "version": "audio-opus-2",
        "waveforms": "baked/waveforms.bin.gz",
        "waveform_stride": 33,
        "n_bins": 32,
        "tile_size": TS,
        "tiles": "baked/opus/audio_tiles.bin.gz",
        "n_tiles": len(sorted_keys),
        "tile_shard_pattern": "baked/opus/opus_tile_{shard:04d}.atiles",
        "n_shards": shard_id,
        "meta": "baked/opus/opus_meta.json.gz",
        "meta_tile_pattern": meta_pattern,
        "cells_packed": n_packed,
        "total_cells": nc,
        "hover_duration_s": 2.0,
        "duration_s": 3.0,
        "codec": "audio/ogg; codecs=opus",
    }
    man_p.write_text(json.dumps(man, indent=1))
    (BUNDLE_ROOT / "manifest.json.gz").write_bytes(gzip.compress(man_p.read_bytes(), 9))
    index_bundle(BUNDLE_ROOT)

    # District quilt stats
    dist = np.load(BUILD_ROOT / "base/text/cell_district.i32.npy")
    D = int(dist.max()) + 1
    has_now = np.zeros(nc, dtype=np.int64)
    has_now[list(clip_bytes.keys())] = 1
    dc = np.bincount(dist, weights=has_now, minlength=D)
    print(
        f"REBAKE COMPLETE in {time.monotonic()-t0:.1f}s:\n"
        f"  cells_packed: {n_packed:,} / {nc:,} ({100*n_packed/nc:.2f}%) [base={n_base:,} + added={n_added:,}]\n"
        f"  added by tier: {tier_counts}\n"
        f"  districts ({D:,}): >=1: {int((dc>=1).sum()):,} | >=3: {int((dc>=3).sum()):,} | >=6: {int((dc>=6).sum()):,}\n"
        f"  tiles: {len(sorted_keys):,} across {shard_id} shards ({total_audio_bytes/2**20:.1f} MiB), "
        f"wf={wf_gz_p.stat().st_size/2**20:.2f} MiB gz",
        flush=True,
    )


if __name__ == "__main__":
    main()
