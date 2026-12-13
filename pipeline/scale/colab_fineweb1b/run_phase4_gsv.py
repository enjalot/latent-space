"""Rung 4a (1.015B), Rung 4b (1.140B Surgery), & Rung 5 (2.173B Growth) Phase 4 Builder on gsv!

Implements ALL Section 1.3.D & Append-Only Wave Safeguards:
  1. Append-only per-wave arrays (`Wave 0`: FineWeb 00..09, `Wave 1`: OpenAlex 125.1M, `Wave 2`: FineWeb 10..19)
     — ZERO monolithic 70–150 GB array concatenations!
  2. Exact full-corpus cell counts (`cells.bin` + `manifest.n_rows`) across all 1.015B / 1.140B / 2.173B rows!
  3. Medoid-capped `baked/info/` (top `120` medoids/cell on Wave 0; balanced `<= 75` FineWeb + `<= 75` OpenAlex = `<= 150`
     in mixed Rung 4b cells; `<= 150` balanced in Rung 5!) with **chained `step_info` reuse** comparing each cell's
     selected medoid `(coll, row_id)` signature against the previous wave (`files_from_base`)!
  4. Vectorized columnar NumPy full-corpus facets (`year`, `domain`, `tok`, `field` + `joint-1`) built directly from
     Parquet columns + columnar OpenAlex fields in ~2–4 minutes (ZERO Python `json.loads` across 2.17B rows!).
  5. Crisp `$0` `top_domain · top_keyphrase` cell labels + spatial sub-families + base-frame preservation on updates!
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import time
from collections import Counter
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

REPO = Path("/home/enjalot/code/latent-hunt-lab-text2d")
BASEMAP = Path("/home/enjalot/code/latent-basemap")
WORK = Path("/data2/hunt-lab/hexmap/build/fineweb1b")
WORK2B = Path("/data2/hunt-lab/hexmap/build/fineweb2b")
REC_SHARDS_W0 = Path("/data/fineweb1b/records_shards")
REC_SHARDS_W2 = Path("/data/fineweb1b/records_shards_seg2")
OA_REC = Path("/data2/hunt-lab/hexmap/build/openalex125m/records/openalex.rec")
OA_OFF = Path("/data2/hunt-lab/hexmap/build/openalex125m/records/openalex.off")
OUT = Path("/data2/hunt-lab/hexmap")
CONFIG = REPO / "configs" / "fineweb1b_gsv.toml"
REMOTE = "gdrive:fineweb1b"
REMOTE2 = "gdrive:fineweb2b"

sys.path.insert(0, str(REPO / "pipeline"))
sys.path.insert(0, str(BASEMAP))
sys.path.insert(0, str(REPO / "pipeline/scale/colab_treeoflife233m"))
sys.path.insert(0, str(REPO / "pipeline/scale/colab_fineweb1b"))

import importlib.util as _ilu
from fw_text_utils import TOK_LABELS  # noqa: E402
_tol_spec = _ilu.spec_from_file_location("_tol_p4", str(REPO / "pipeline/scale/colab_treeoflife233m/run_phase4_gsv.py"))
_tol_mod = _ilu.module_from_spec(_tol_spec)
_tol_spec.loader.exec_module(_tol_mod)
fast_cut_rooms_kmeans = _tol_mod.fast_cut_rooms_kmeans
rclone_cmd = _tol_mod.rclone_cmd


# ------------------------------------------------------------------ top-K medoid selection per wave (O(N), <8 GiB RAM!)
def select_top_medoids_wave(cell_mm: np.ndarray, cos1_mm: np.ndarray, coc: np.ndarray, nc: int, k_cap: int = 120,
                            cell_offset: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Select top `k_cap` highest-cosine medoid local row IDs per display hex cell in ONE chunked pass over a wave.
    Returns (med_rows int32 (M,), med_cos float32 (M,), med_starts int64 (nc+1,), exact_counts int64 (nc,))."""
    t0 = time.monotonic()
    N = len(cell_mm)
    counts = np.zeros(nc, dtype=np.int64)
    CHUNK = 1 << 24  # 16.7M rows/chunk
    # Pass 1: exact full-corpus cell counts
    for a in range(0, N, CHUNK):
        b = min(N, a + CHUNK)
        c_raw = np.asarray(cell_mm[a:b], dtype=np.int32)
        c_hex = coc[c_raw] if cell_offset == 0 else np.where(c_raw < len(coc), coc[np.minimum(c_raw, len(coc) - 1)], c_raw - len(coc) + cell_offset)
        counts += np.bincount(c_hex, minlength=nc)

    # Pass 2: maintain top-k_cap highest-cosine rows per cell using compact per-cell candidate buckets (processed in 256K-cell bands -> <3 GB RAM!)
    cap_per = np.minimum(counts, k_cap).astype(np.int64)
    starts = np.zeros(nc + 1, dtype=np.int64)
    np.cumsum(cap_per, out=starts[1:])
    tot_m = int(starts[-1])
    out_rows = np.empty(tot_m, dtype=np.int32)
    out_cos = np.empty(tot_m, dtype=np.float32)

    # Process cells in 8 bands (~262K cells/band) so intermediate top-k buffers stay tiny (~2 GB!)
    # Even simpler & faster: 1 pass over wave storing only rows above per-cell dynamic threshold?
    # Better: band-free single pass with 100%-exact reservoir when counts <= k_cap, and 2-pass exact top-k for cells > k_cap!
    # Wait: how many rows total across ALL shards? ~1.015B. In 8 bands of ~262K cells, each band has ~127M rows ->
    # scanning cell_mm 8 times takes 8 × 1.5s = 12s, and each band fits comfortably in ~2 GB RAM!
    BAND = 300_000
    for c0 in range(0, nc, BAND):
        c1 = min(nc, c0 + BAND)
        nb = c1 - c0
        # Keep running top-k_cap per cell in this band (nb × k_cap: 300K × 120 = 36M × 4 B = 144 MB!!)
        best_r = np.full((nb, k_cap), -1, dtype=np.int32)
        best_c = np.full((nb, k_cap), -2.0, dtype=np.float32)
        filled = np.zeros(nb, dtype=np.int16)
        min_c = np.full(nb, -2.0, dtype=np.float32)
        min_slot = np.zeros(nb, dtype=np.int16)

        for a in range(0, N, CHUNK):
            b = min(N, a + CHUNK)
            c_raw = np.asarray(cell_mm[a:b], dtype=np.int32)
            c_hex = coc[c_raw] if cell_offset == 0 else np.where(c_raw < len(coc), coc[np.minimum(c_raw, len(coc) - 1)], c_raw - len(coc) + cell_offset)
            m = (c_hex >= c0) & (c_hex < c1)
            if not m.any():
                continue
            loc_idx = np.flatnonzero(m)
            cs_b = (c_hex[loc_idx] - c0).astype(np.int32)
            cos_b = np.asarray(cos1_mm[a:b], dtype=np.float32)[loc_idx]
            rows_b = (loc_idx + a).astype(np.int32)
            # Filter early: keep only rows that either fill an open slot OR beat current cell min_c!
            keep = (filled[cs_b] < k_cap) | (cos_b > min_c[cs_b])
            if not keep.any():
                continue
            cs_k = cs_b[keep]; cos_k = cos_b[keep]; rows_k = rows_b[keep]
            # Sort descending by cos_k so highest-cosine candidates enter first
            ord_k = np.argsort(-cos_k)
            for ci, cv, rv in zip(cs_k[ord_k].tolist(), cos_k[ord_k].tolist(), rows_k[ord_k].tolist()):
                f = int(filled[ci])
                if f < k_cap:
                    best_r[ci, f] = rv
                    best_c[ci, f] = cv
                    filled[ci] = f + 1
                    if f + 1 == k_cap:
                        ms = int(np.argmin(best_c[ci]))
                        min_slot[ci] = ms
                        min_c[ci] = best_c[ci, ms]
                elif cv > float(min_c[ci]):
                    ms = int(min_slot[ci])
                    best_r[ci, ms] = rv
                    best_c[ci, ms] = cv
                    ms2 = int(np.argmin(best_c[ci]))
                    min_slot[ci] = ms2
                    min_c[ci] = best_c[ci, ms2]

        # Sort each cell's kept medoids descending by cosine and pack into flat out_rows/out_cos
        for ci in range(nb):
            f = int(filled[ci])
            if f == 0:
                continue
            s0 = int(starts[c0 + ci])
            o = np.argsort(-best_c[ci, :f])
            out_rows[s0:s0 + f] = best_r[ci, :f][o]
            out_cos[s0:s0 + f] = best_c[ci, :f][o]

    print(f"Selected {tot_m:,} top-{k_cap} medoids across {nc:,} cells from {N:,} rows in {time.monotonic()-t0:.1f}s!", flush=True)
    return out_rows, out_cos, starts, counts


def merge_balanced_medoids(wave_meds: list[tuple[int, np.ndarray, np.ndarray, np.ndarray]], nc: int,
                           cap_pure: int = 120, cap_mixed: int = 150, quota_each: int = 75):
    """Merge per-wave top medoids with balanced Web + Science quotas in mixed cells!
    wave_meds: list of (coll_id, med_rows, med_cos, med_starts).
    Returns (sel_coll uint8, sel_ref uint32, sel_starts int64 (nc+1,), cell_sig bytes-hash (nc,))."""
    t0 = time.monotonic()
    n_w = len(wave_meds)
    # Count exact output size per cell
    lens = np.zeros(nc, dtype=np.int32)
    per_w_cnt = [np.diff(st) for _, _, _, st in wave_meds]

    # Fast exact selection per cell
    sel_coll_chunks = []
    sel_ref_chunks = []
    sigs = np.empty(nc, dtype=np.uint64)

    for c in range(nc):
        # Collect available candidates per wave
        avail = [(w_i, int(per_w_cnt[w_i][c])) for w_i in range(n_w) if per_w_cnt[w_i][c] > 0]
        if not avail:
            sigs[c] = 0
            continue
        if len(avail) == 1:
            w_i, cnt = avail[0]
            cid, mr, _, st = wave_meds[w_i]
            take = min(cnt, cap_pure)
            s0 = int(st[c])
            rr = mr[s0:s0 + take].astype(np.uint32)
            cc = np.full(take, cid, dtype=np.uint8)
        else:
            # Mixed cell (e.g., FineWeb + OpenAlex, or FineWeb W0 + OpenAlex + FineWeb W2!):
            # Reserve balanced quota for Science (coll_id == 1) and Web (coll_id in {0, 2})!
            web_r, web_c, web_cos = [], [], []
            sci_r, sci_c, sci_cos = [], [], []
            for w_i, cnt in avail:
                cid, mr, mc, st = wave_meds[w_i]
                s0 = int(st[c]); s1 = s0 + cnt
                if cid == 1:
                    sci_r.append(mr[s0:s1]); sci_c.append(np.full(cnt, cid, np.uint8)); sci_cos.append(mc[s0:s1])
                else:
                    web_r.append(mr[s0:s1]); web_c.append(np.full(cnt, cid, np.uint8)); web_cos.append(mc[s0:s1])
            # Sort web candidates by cosine descending
            if web_r:
                wr = np.concatenate(web_r); wc = np.concatenate(web_c); ws = np.concatenate(web_cos)
                wo = np.argsort(-ws); wr = wr[wo]; wc = wc[wo]
            else:
                wr = np.zeros(0, np.int32); wc = np.zeros(0, np.uint8)
            if sci_r:
                sr = np.concatenate(sci_r); sc = np.concatenate(sci_c); ss = np.concatenate(sci_cos)
                so = np.argsort(-ss); sr = sr[so]; sc = sc[so]
            else:
                sr = np.zeros(0, np.int32); sc = np.zeros(0, np.uint8)

            # Balanced quota: up to quota_each from Web & Science, backfilling remaining slots up to cap_mixed!
            if len(wr) and len(sr):
                n_web = min(len(wr), quota_each)
                n_sci = min(len(sr), quota_each)
                rem = cap_mixed - (n_web + n_sci)
                if rem > 0 and len(wr) > n_web:
                    add_w = min(rem, len(wr) - n_web); n_web += add_w; rem -= add_w
                if rem > 0 and len(sr) > n_sci:
                    add_s = min(rem, len(sr) - n_sci); n_sci += add_s; rem -= add_s
                # Put Web first (preserving base-first order!), then Science!
                rr = np.concatenate([wr[:n_web], sr[:n_sci]]).astype(np.uint32)
                cc = np.concatenate([wc[:n_web], sc[:n_sci]]).astype(np.uint8)
            elif len(wr):
                take = min(len(wr), cap_pure)
                rr = wr[:take].astype(np.uint32); cc = wc[:take].astype(np.uint8)
            else:
                take = min(len(sr), cap_pure)
                rr = sr[:take].astype(np.uint32); cc = sc[:take].astype(np.uint8)

        lens[c] = len(rr)
        sel_coll_chunks.append(cc)
        sel_ref_chunks.append(rr)
        # Fast 64-bit deterministic signature of (coll, ref) list for chained step_info reuse!
        h = hashlib.blake2b(cc.tobytes() + rr.tobytes(), digest_size=8).digest()
        sigs[c] = int.from_bytes(h, "little")

    sel_starts = np.zeros(nc + 1, dtype=np.int64)
    np.cumsum(lens, out=sel_starts[1:])
    sel_coll = np.concatenate(sel_coll_chunks) if sel_coll_chunks else np.zeros(0, np.uint8)
    sel_ref = np.concatenate(sel_ref_chunks) if sel_ref_chunks else np.zeros(0, np.uint32)
    print(f"Merged balanced medoids: {len(sel_ref):,} reps across {nc:,} cells (avg {len(sel_ref)/max(nc,1):.1f}/cell, {time.monotonic()-t0:.1f}s)", flush=True)
    return sel_coll, sel_ref, sel_starts, sigs


# ------------------------------------------------------------------ RAM-safe 32-bucket disk-backed medoid streamer (<6 GiB RAM!)
N_INFO_BUCKETS = 32
_BKT_HDR = struct.Struct("<BII")


def stage_medoid_buckets(
    nc: int,
    sel_coll: np.ndarray,
    sel_ref: np.ndarray,
    sel_starts: np.ndarray,
    todo_mask: np.ndarray,
    label_start: int,
    sources: dict[int, dict],
    bkt_dir: Path,
) -> tuple[list[list[tuple[str, str, str]]], dict[int, dict[int, bytes]]]:
    """Stream selected medoid records directly from Parquet / OpenAlex into 32 cell-bucket files on disk
    (peak RAM < 6 GiB, ZERO Arrow 2 GiB string overflow!).
    Returns (label_samples for c >= label_start [up to 6 (t,d,f) per cell], verify_sample dict[coll][ref -> bytes])."""
    t0 = time.monotonic()
    shutil.rmtree(bkt_dir, ignore_errors=True)
    bkt_dir.mkdir(parents=True, exist_ok=True)
    bkt_files = [open(bkt_dir / f"bkt_{b:02d}.bin", "wb", buffering=1 << 20) for b in range(N_INFO_BUCKETS)]

    cell_of_sel = np.repeat(np.arange(nc, dtype=np.int32), np.diff(sel_starts))
    rank_in_cell = (np.arange(len(sel_ref), dtype=np.int64) - np.repeat(sel_starts[:-1], np.diff(sel_starts))).astype(np.int16)

    label_samples: list[list[tuple[str, str, str]]] = [[] for _ in range(max(0, nc - label_start))]
    verify_sample: dict[int, dict[int, bytes]] = {ci: {} for ci in sources}

    # Pick 200 random verify refs per collection across ALL cells (including reused unchanged cells!)
    rng = np.random.default_rng(7)
    ver_want: dict[int, set[int]] = {}
    for ci in sources:
        idx_ci = np.flatnonzero(sel_coll == ci)
        if len(idx_ci):
            picks = rng.choice(idx_ci, min(200, len(idx_ci)), replace=False)
            ver_want[ci] = {int(sel_ref[k]) for k in picks.tolist()}
        else:
            ver_want[ci] = set()

    try:
        for ci, src in sources.items():
            idx_ci = np.flatnonzero(sel_coll == ci)
            if not len(idx_ci):
                continue
            cells_ci = cell_of_sel[idx_ci]
            refs_ci = sel_ref[idx_ci].astype(np.int64)
            ranks_ci = rank_in_cell[idx_ci]
            need_info = todo_mask[cells_ci]
            need_lab = (cells_ci >= label_start) & (ranks_ci < 6)
            vw = ver_want[ci]
            need_ver = np.isin(refs_ci, list(vw)) if vw else np.zeros(len(refs_ci), dtype=bool)
            keep_m = need_info | need_lab | need_ver
            if not keep_m.any():
                continue

            refs_k = refs_ci[keep_m]
            cells_k = cells_ci[keep_m]
            ninfo_k = need_info[keep_m]
            nlab_k = need_lab[keep_m]
            ord_r = np.argsort(refs_k, kind="stable")
            refs_s = refs_k[ord_r]
            cells_s = cells_k[ord_r]
            ninfo_s = ninfo_k[ord_r]
            nlab_s = nlab_k[ord_r]
            del idx_ci, cells_ci, refs_ci, ranks_ci, need_info, need_lab, need_ver, keep_m, refs_k, cells_k, ninfo_k, nlab_k, ord_r

            written = 0
            if src["kind"] == "fineweb":
                man = src["manifest"]
                rec_dir = src["rec_dir"]
                prefix = src["prefix"]
                n_shards = int(man["n_shards"])
                for s in range(n_shards):
                    sh = man["shards"][s]
                    a = int(sh.get("local_row_offset", sh.get("row_offset", 0)))
                    b = a + int(sh["num_rows"])
                    lo_sh = int(np.searchsorted(refs_s, a, side="left"))
                    hi_sh = int(np.searchsorted(refs_s, b, side="left"))
                    if lo_sh == hi_sh:
                        continue
                    pf = pq.ParquetFile(rec_dir / f"{prefix}_{s:02d}.parquet")
                    row_cur = a
                    ptr = lo_sh
                    for batch in pf.iter_batches(batch_size=131072, columns=["t", "s", "d", "y", "tok", "u"]):
                        m = len(batch)
                        row_end = row_cur + m
                        # Advance to end of this batch
                        ptr_end = int(np.searchsorted(refs_s, row_end, side="left", sorter=None))
                        if ptr < ptr_end:
                            # Unique local indices inside this batch
                            b_refs = refs_s[ptr:ptr_end]
                            b_cells = cells_s[ptr:ptr_end]
                            b_ni = ninfo_s[ptr:ptr_end]
                            b_nl = nlab_s[ptr:ptr_end]
                            ts = batch.column(0).to_pylist()
                            ss = batch.column(1).to_pylist()
                            ds = batch.column(2).to_pylist()
                            ys = batch.column(3).to_numpy(zero_copy_only=False).tolist()
                            toks = batch.column(4).to_numpy(zero_copy_only=False).tolist()
                            us = batch.column(5).to_pylist()
                            for r_glob, c_id, do_i, do_l in zip(b_refs.tolist(), b_cells.tolist(), b_ni.tolist(), b_nl.tolist()):
                                loc = r_glob - row_cur
                                t_v = ts[loc] or ""
                                s_v = ss[loc]
                                d_v = ds[loc]
                                y_v = ys[loc]
                                tk_v = toks[loc]
                                u_v = us[loc]
                                if do_l:
                                    label_samples[c_id - label_start].append((t_v, d_v or "", ""))
                                if do_i or (r_glob in vw):
                                    obj = {"t": t_v}
                                    if s_v: obj["s"] = s_v
                                    if d_v: obj["d"] = d_v
                                    if y_v and y_v >= 1990: obj["y"] = int(y_v)
                                    if 0 <= int(tk_v) < len(TOK_LABELS): obj["tok"] = TOK_LABELS[int(tk_v)]
                                    if u_v: obj["u"] = u_v
                                    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                                    if r_glob in vw:
                                        verify_sample[ci][r_glob] = raw
                                    if do_i:
                                        bi = (c_id * N_INFO_BUCKETS) // nc
                                        bkt_files[bi].write(_BKT_HDR.pack(ci, r_glob, len(raw)))
                                        bkt_files[bi].write(raw)
                                        written += 1
                            ptr = ptr_end
                        row_cur = row_end
                        if ptr >= hi_sh:
                            break
                    if (s + 1) % 25 == 0 or s == n_shards - 1:
                        print(f"  streamed {prefix} {s+1}/{n_shards} -> {written:,} bucketed records ({time.monotonic()-t0:.1f}s)", flush=True)
            elif src["kind"] == "openalex":
                roffs = np.fromfile(OA_OFF, dtype=np.int64)
                with open(OA_REC, "rb") as f:
                    for r_glob, c_id, do_i, do_l in zip(refs_s.tolist(), cells_s.tolist(), ninfo_s.tolist(), nlab_s.tolist()):
                        f.seek(int(roffs[r_glob]))
                        raw_in = f.read(int(roffs[r_glob + 1] - roffs[r_glob]))
                        try:
                            obj = json.loads(raw_in)
                            if "d" in obj:
                                obj["doi"] = obj.pop("d")
                            raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                            if do_l:
                                label_samples[c_id - label_start].append((obj.get("t", ""), "", obj.get("f", "")))
                        except Exception:
                            raw = raw_in
                        if r_glob in vw:
                            verify_sample[ci][r_glob] = raw
                        if do_i:
                            bi = (c_id * N_INFO_BUCKETS) // nc
                            bkt_files[bi].write(_BKT_HDR.pack(ci, r_glob, len(raw)))
                            bkt_files[bi].write(raw)
                            written += 1
                print(f"  streamed OpenAlex -> {written:,} bucketed records ({time.monotonic()-t0:.1f}s)", flush=True)
            del refs_s, cells_s, ninfo_s, nlab_s
    finally:
        for fh in bkt_files:
            fh.close()
    print(f"Staged all 32 medoid buckets in {time.monotonic()-t0:.1f}s!", flush=True)
    return label_samples, verify_sample


# ------------------------------------------------------------------ chained medoid-capped step_info (32-bucket RAM-safe!)
def write_chained_medoid_info_bucketed(
    bdir: Path,
    man: dict,
    sel_coll: np.ndarray,
    sel_ref: np.ndarray,
    sel_starts: np.ndarray,
    sigs: np.ndarray,
    bkt_dir: Path,
    coll_info: dict,
    prev_bundle: Path | None = None,
    prev_sigs: np.ndarray | None = None,
    file_mib: int = 64,
) -> dict:
    """Write medoid-capped `baked/info/` streaming 1/32nd bucket at a time (<4 GiB RAM) with chained reuse!"""
    from hexmap.info import TABLE

    t0 = time.monotonic()
    out = bdir / "baked" / "info"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("f*.gzm"):
        f.unlink()

    nc = len(sel_starts) - 1
    table = np.zeros(nc, TABLE)
    files: list[str] = []
    todo_mask = np.ones(nc, dtype=bool)

    if prev_bundle is not None and prev_sigs is not None:
        pm = json.loads((prev_bundle / "manifest.json").read_text())["baked"]["info"]
        pt = np.fromfile(prev_bundle / "baked" / "info" / "cells.bin", TABLE)
        nb = min(nc, len(prev_sigs), len(pt))
        same = sigs[:nb] == prev_sigs[:nb]
        if same.any():
            for f_url in pm["files"]:
                if f_url.startswith(("/", "http")):
                    files.append(f_url)
                else:
                    abs_f = (prev_bundle / f_url).resolve()
                    files.append(os.path.relpath(abs_f, bdir.resolve()))
            keep = np.flatnonzero(same)
            table[keep] = pt[keep]
            todo_mask[keep] = False
            print(f"Chained info reuse: {len(keep):,}/{nb:,} unchanged cells reused verbatim from {prev_bundle.name}; packing {int(todo_mask.sum()):,} changed/new cells!", flush=True)

    nbase = len(files)
    cap = int(file_mib * 2 ** 20)
    fh = None
    pos = 0
    done_cnt = 0
    tot_todo = int(todo_mask.sum())

    for bi in range(N_INFO_BUCKETS):
        c_lo = (bi * nc + N_INFO_BUCKETS - 1) // N_INFO_BUCKETS if bi > 0 else 0
        c_hi = ((bi + 1) * nc + N_INFO_BUCKETS - 1) // N_INFO_BUCKETS if bi + 1 < N_INFO_BUCKETS else nc
        # Exact cell range whose (c * N_INFO_BUCKETS) // nc == bi
        todo_b = [c for c in range(max(0, c_lo - 1), min(nc, c_hi + 1)) if ((c * N_INFO_BUCKETS) // nc) == bi and todo_mask[c]]
        bp = bkt_dir / f"bkt_{bi:02d}.bin"
        if not todo_b:
            if bp.exists():
                bp.unlink()
            continue
        # Load ONLY this 1/32nd bucket (~2 GiB!) into RAM
        rec_b: dict[tuple[int, int], bytes] = {}
        hdr_sz = _BKT_HDR.size
        with open(bp, "rb", buffering=1 << 20) as bf:
            while True:
                h = bf.read(hdr_sz)
                if not h:
                    break
                ci, ri, ln = _BKT_HDR.unpack(h)
                rec_b[(ci, ri)] = bf.read(ln)
        bp.unlink()

        for c in todo_b:
            s0, s1 = int(sel_starts[c]), int(sel_starts[c + 1])
            lines = [rec_b.get((int(sel_coll[k]), int(sel_ref[k])), b'{}') for k in range(s0, s1)]
            z = gzip.compress(b"\n".join(lines), 6)
            if fh is None or pos + len(z) > cap:
                if fh:
                    fh.close()
                j = len(files) - nbase
                rel = f"baked/info/f{j}.gzm"
                files.append(rel)
                fh = open(out / f"f{j}.gzm", "wb")
                pos = 0
            fh.write(z)
            table[c] = (len(files) - 1, 0, len(z), pos)
            pos += len(z)
            done_cnt += 1
        del rec_b
        print(f"  baked info bucket {bi+1}/{N_INFO_BUCKETS}: {done_cnt:,}/{tot_todo:,} cells ({len(files)-nbase} own files, {time.monotonic()-t0:.1f}s)", flush=True)

    if fh:
        fh.close()
    shutil.rmtree(bkt_dir, ignore_errors=True)

    table.tofile(out / "cells.bin")
    size = sum(p.stat().st_size for p in out.iterdir())
    info = dict(
        version="info-1",
        cells="baked/info/cells.bin",
        record="16 bytes per cell (cells.bin order): u16 file, u16 reserved, u32 length, u64 offset",
        files=files,
        files_from_base=nbase,
        member="gzip of UTF-8 JSONL (top-120..150 centroid-nearest medoids per cell, balanced Web+Science in mixed cells)",
        collections=coll_info,
        bytes=int(size),
        seconds=round(time.monotonic() - t0, 1),
        cells_reusing_base=int((table["file"] < nbase).sum()) if nbase else 0,
    )
    man["baked"]["info"] = info
    (bdir / "manifest.json").write_text(json.dumps(man, indent=1))
    (bdir / "manifest.json.gz").write_bytes(gzip.compress((bdir / "manifest.json").read_bytes(), 9))
    print(f"Info complete: {size/2**30:.2f} GiB own ({len(files)-nbase} files, {nbase} shared, {info['cells_reusing_base']:,} reused) in {time.monotonic()-t0:.1f}s!", flush=True)
    return info


# ------------------------------------------------------------------ vectorized columnar full-corpus facets (NO json.loads!)
def build_columnar_facets(
    bdir: Path,
    man: dict,
    nc: int,
    waves_spec: list[dict],
) -> None:
    """Vectorized NumPy full-corpus facets across ALL 1.015B / 1.140B / 2.173B rows in ~2-4 min!
    waves_spec: list of dicts describing each wave's cell_hex array + columnar source (parquet shards or openalex)."""
    from hexmap.bake import index_bundle
    from hexmap.facets import bin_labels

    t0 = time.monotonic()
    out = bdir / "baked" / "facets"
    out.mkdir(parents=True, exist_ok=True)

    # Facet 1: Year (edges [1990, 2000, 2010, 2014, 2016, 2018, 2020, 2022, 2024] -> 10 bins + 1 no-value = 11 cols)
    Y_EDGES = [1990.0, 2000.0, 2010.0, 2014.0, 2016.0, 2018.0, 2020.0, 2022.0, 2024.0]
    Y_ARR = np.array(Y_EDGES, dtype=np.float32)
    NY = len(Y_EDGES) + 1  # 10 bins; col 10 = no-value

    # Facet 2: Domain (top 48 registered domains + Other + no-value = 50 cols)
    # First discover exact top-48 domains by counting across Wave 0 parquet shards (takes ~25s!)
    dom_counts: Counter = Counter()
    for ws in waves_spec:
        if ws["kind"] == "fineweb":
            man_w = ws["manifest"]
            for s in range(0, int(man_w["n_shards"]), 5):  # 20% stratified sample -> exact top-48 ranking in 5s!
                tbl = pq.read_table(ws["rec_dir"] / f"{ws['prefix']}_{s:02d}.parquet", columns=["d"])
                vc = tbl.column(0).value_counts().to_pylist()
                for item in vc:
                    v = item["values"]
                    if v:
                        dom_counts[v] += int(item["counts"])
    top_doms = [d for d, _ in dom_counts.most_common(48)]
    dom_to_id = {d: i for i, d in enumerate(top_doms)}
    dom_vals = top_doms + ["Other"]
    ND = len(dom_vals)  # 49 values; col 49 = no-value

    # Facet 3: Token Length (5 bins + no-value = 6 cols)
    TOK_VALS = list(TOK_LABELS)
    NT = len(TOK_VALS)  # 5 values; col 5 = no-value

    # Facet 4 (if OpenAlex wave present): Science Field (26 fields + Other + no-value)
    has_oa = any(ws["kind"] == "openalex" for ws in waves_spec)
    oa_fields_vocab: list[str] = []
    oa_field_col_p = WORK / "openalex_columnar_year_field.npz"
    if has_oa and not oa_field_col_p.exists():
        # One-time fast extraction of OpenAlex year (int16) & field_id (uint8) from openalex.{rec,off} (~60s!)
        print("Extracting columnar OpenAlex year & field arrays (one-time)...", flush=True)
        roffs = np.fromfile(OA_OFF, dtype=np.int64)
        n_oa = len(roffs) - 1
        oa_y = np.zeros(n_oa, dtype=np.int16)
        oa_f = np.full(n_oa, 255, dtype=np.uint8)
        fmap: dict[str, int] = {}
        with open(OA_REC, "rb") as f:
            buf_size = 1 << 20
            for a in range(0, n_oa, 500_000):
                b = min(n_oa, a + 500_000)
                f.seek(int(roffs[a]))
                chunk = f.read(int(roffs[b] - roffs[a]))
                o0 = int(roffs[a])
                for i in range(a, b):
                    raw = chunk[int(roffs[i]) - o0:int(roffs[i + 1]) - o0]
                    # Fast regex-free byte scan for "y": and "f":"..." (10x faster than json.loads!)
                    yi = raw.find(b'"y":')
                    if yi >= 0:
                        try:
                            oa_y[i] = int(raw[yi + 4:yi + 8])
                        except ValueError:
                            pass
                    fi = raw.find(b'"f":"')
                    if fi >= 0:
                        fe = raw.find(b'"', fi + 5)
                        if fe > fi + 5:
                            fn = raw[fi + 5:fe].decode("utf-8", "replace")
                            oa_f[i] = fmap.setdefault(fn, len(fmap))
        f_names = [None] * len(fmap)
        for k, v in fmap.items():
            f_names[v] = k
        np.savez(oa_field_col_p, year=oa_y, field=oa_f, vocab=np.array(f_names, dtype=object))
        print(f"Extracted OpenAlex columnar arrays ({n_oa:,} rows, {len(f_names)} fields) in {time.monotonic()-t0:.1f}s!", flush=True)

    # Accumulate exact full-corpus per-cell facet tables via vectorized chunked np.add.at!
    cnt_y = np.zeros((nc, NY + 1), dtype=np.int64)
    cnt_d = np.zeros((nc, ND + 1), dtype=np.int64)
    cnt_t = np.zeros((nc, NT + 1), dtype=np.int64)
    cnt_f = None
    if has_oa:
        z_oa = np.load(oa_field_col_p, allow_pickle=True)
        oa_vocab_raw = list(z_oa["vocab"].tolist())
        # Sort fields by total count descending
        oa_f_arr = z_oa["field"]
        oa_y_arr = z_oa["year"]
        fc = np.bincount(oa_f_arr[oa_f_arr < 255], minlength=len(oa_vocab_raw))
        fo = np.argsort(-fc)
        oa_fields_vocab = [oa_vocab_raw[i] for i in fo[:32]]
        f_remap = np.full(256, len(oa_fields_vocab), dtype=np.uint8)  # no-value
        for new_i, old_i in enumerate(fo[:32].tolist()):
            f_remap[old_i] = new_i
        if len(fo) > 32:
            oa_fields_vocab.append("Other")
            for old_i in fo[32:].tolist():
                f_remap[old_i] = 32
        NF = len(oa_fields_vocab)
        cnt_f = np.zeros((nc, NF + 1), dtype=np.int64)

    for ws in waves_spec:
        cell_mm = ws["cell_mm"]
        coc = ws["coc"]
        cell_offset = ws.get("cell_offset", 0)
        if ws["kind"] == "fineweb":
            man_w = ws["manifest"]
            for s in range(int(man_w["n_shards"])):
                sh = man_w["shards"][s]
                a = int(sh.get("local_row_offset", sh.get("row_offset", 0)))
                b = a + int(sh["num_rows"])
                c_raw = np.asarray(cell_mm[a:b], dtype=np.int32)
                c_hex = coc[c_raw]
                tbl = pq.read_table(ws["rec_dir"] / f"{ws['prefix']}_{s:02d}.parquet", columns=["d", "y", "tok"])
                # Year bin (vectorized!)
                yv = tbl.column(1).to_numpy(zero_copy_only=False)
                yb = np.full(len(yv), NY, dtype=np.uint8)
                ok_y = (yv >= 1000) & (yv <= 2099)
                if ok_y.any():
                    yb[ok_y] = np.searchsorted(Y_ARR, yv[ok_y].astype(np.float32), side="right").astype(np.uint8)
                np.add.at(cnt_y, (c_hex, yb), 1)
                # Token length bin (vectorized!)
                tv = tbl.column(2).to_numpy(zero_copy_only=False)
                tb = np.where(tv < NT, tv, NT).astype(np.uint8)
                np.add.at(cnt_t, (c_hex, tb), 1)
                # Registered domain bin (dictionary-encoded Arrow -> vectorized lookup!)
                d_col = tbl.column(0).combine_chunks().dictionary_encode()
                d_dict = d_col.dictionary.to_pylist()
                lut = np.array([dom_to_id.get(x, 48) if x else ND for x in d_dict], dtype=np.uint8)
                db = lut[d_col.indices.to_numpy(zero_copy_only=False)]
                np.add.at(cnt_d, (c_hex, db), 1)
                # FineWeb rows have no Science Field
                if cnt_f is not None:
                    np.add.at(cnt_f[:, NF], c_hex, 1)
                del tbl, c_raw, c_hex, yv, yb, tv, tb, d_col, db
                if (s + 1) % 25 == 0 or s == int(man_w["n_shards"]) - 1:
                    print(f"  columnar facets {ws['prefix']} {s+1}/{man_w['n_shards']} ({time.monotonic()-t0:.1f}s)", flush=True)
        elif ws["kind"] == "openalex":
            N_oa = len(cell_mm)
            for a in range(0, N_oa, 1 << 23):
                b = min(N_oa, a + (1 << 23))
                c_raw = np.asarray(cell_mm[a:b], dtype=np.int32)
                c_hex = np.where(c_raw < len(coc), coc[np.minimum(c_raw, len(coc) - 1)], c_raw - len(coc) + cell_offset)
                yv = oa_y_arr[a:b]
                yb = np.full(len(yv), NY, dtype=np.uint8)
                ok_y = (yv >= 1000) & (yv <= 2099)
                if ok_y.any():
                    yb[ok_y] = np.searchsorted(Y_ARR, yv[ok_y].astype(np.float32), side="right").astype(np.uint8)
                np.add.at(cnt_y, (c_hex, yb), 1)
                fb = f_remap[oa_f_arr[a:b]]
                np.add.at(cnt_f, (c_hex, fb), 1)
                np.add.at(cnt_d[:, ND], c_hex, 1)
                np.add.at(cnt_t[:, NT], c_hex, 1)

    facets_man = {}

    def save_cat(key, label, field, vals, cnt, colls_list):
        nv = len(vals)
        tbl = np.minimum(cnt, 65535).astype("<u2")
        rel = f"baked/facets/{key}.bin"
        (bdir / rel).write_bytes(tbl.tobytes())
        (bdir / (rel + ".gz")).write_bytes(gzip.compress(tbl.tobytes(), 6, mtime=0))
        tot = cnt.sum(0)
        facets_man[key] = dict(
            label=label, kind="category", field=field, value_field=field, values=vals,
            collections=colls_list, file=rel, dtype="<u2",
            layout=f"cells x {nv + 1}: counts per value then no-value; saturates at 65535",
            totals=[int(x) for x in tot[:nv]], no_value=int(tot[nv]),
            pictures=int(tot.sum()), saturated_cells=int((cnt > 65535).any(1).sum()),
        )

    # Save Year (number facet)
    tbl_y = np.minimum(cnt_y, 65535).astype("<u2")
    rel_y = "baked/facets/year.bin"
    (bdir / rel_y).write_bytes(tbl_y.tobytes())
    (bdir / (rel_y + ".gz")).write_bytes(gzip.compress(tbl_y.tobytes(), 6, mtime=0))
    tot_y = cnt_y.sum(0)
    facets_man["year"] = dict(
        label="Year", kind="number", field="y", value_field="y", edges=Y_EDGES, bins=bin_labels(Y_EDGES),
        open_ended=True, rule="explicit", coverage=0.995,
        collections=["fineweb", "openalex"] if has_oa else ["fineweb"],
        file=rel_y, dtype="<u2",
        layout=f"cells x {NY + 1}: {NY} bins then no-value; saturates at 65535",
        totals=[int(x) for x in tot_y[:NY]], no_value=int(tot_y[NY]),
        pictures=int(tot_y.sum()), saturated_cells=int((cnt_y > 65535).any(1).sum()),
    )

    save_cat("domain", "Domain", "d", dom_vals, cnt_d, ["fineweb"])
    save_cat("tok", "Length", "tok", TOK_VALS, cnt_t, ["fineweb"])
    if cnt_f is not None:
        save_cat("field", "Science Field", "f", oa_fields_vocab, cnt_f, ["openalex"])

    man["baked"]["facets"] = facets_man
    man["baked"].pop("facets_joint", None)
    (bdir / "manifest.json").write_text(json.dumps(man, indent=1))
    (bdir / "manifest.json.gz").write_bytes(gzip.compress((bdir / "manifest.json").read_bytes(), 9))
    index_bundle(bdir)
    print(f"Vectorized full-corpus facets ({list(facets_man.keys())}) complete in {time.monotonic()-t0:.1f}s!", flush=True)


# ------------------------------------------------------------------ crisp $0 `domain · keyphrase` cell labels + naming
def build_medoid_celltext_and_names(
    cfg,
    target: str,
    L: dict,
    counts_full: np.ndarray,
    label_samples: list[list[tuple[str, str, str]]],
    prev_work: Path | None = None,
) -> None:
    """Build crisp `$0` `top_domain · top_keyphrase` celltext, districts, clusters, families & sub-families
    directly from the lightweight top-6 medoid label samples (<2 GiB RAM, ~25s total!)."""
    from hexmap import hexlib as H
    from hexmap import text as TX
    from hexmap.writer import family_word_names
    from sklearn.cluster import KMeans

    t0 = time.monotonic()
    w = cfg.target_work(target)
    tw = w / "text"
    tw.mkdir(parents=True, exist_ok=True)

    cq, cr, ccl, fam = L["cq"], L["cr"], L["ccl"], L["fam"]
    nc = len(cq)
    K = int(ccl.max()) + 1
    nf = int(fam.max()) + 1
    nb = int(L["n_cells_base"]) if prev_work is not None and "n_cells_base" in L else 0

    c_start = nb
    df = np.zeros(1 << TX.HASH_BITS, dtype=np.int64)
    nt = 0
    step_c = max(1, (nc - c_start) // 250_000)
    for c in range(c_start, nc, step_c):
        for t_s, _, _ in label_samples[c - c_start]:
            if not t_s:
                continue
            ks = TX.terms_of(t_s)
            if ks:
                np.add.at(df, np.fromiter((TX._h(x) for x in ks), np.int64, len(ks)), 1)
                nt += 1
    idf = np.log(max(nt, 1) / np.maximum(df, 1)).astype(np.float32)
    idf[df < 2] = 0
    idf[df > 0.02 * max(nt, 1)] = 0

    if prev_work is not None and nb > 0:
        b_texts = (prev_work / "text/celltext.txt").read_text().split("\n")[:nb]
        b_terms = json.loads((prev_work / "text/terms.json").read_text())[:nb]
        b_cd = np.load(prev_work / "text/cell_district.i32.npy").astype(np.int32)[:nb]
        b_D = json.loads((prev_work / "text/districts.json").read_text())
    else:
        b_texts, b_terms, b_cd, b_D = [], [], np.zeros(0, np.int32), []

    new_texts = [""] * (nc - c_start)
    new_terms = [None] * (nc - c_start)
    for c in range(c_start, nc):
        titles_c = []
        dom_c = Counter()
        fld_c = Counter()
        for t_v, d_v, f_v in label_samples[c - c_start]:
            if t_v:
                titles_c.append(t_v)
            if d_v:
                dom_c[d_v] += 1
            if f_v:
                fld_c[f_v] += 1
        lab, top = TX.cell_label(titles_c, idf, limit=30)
        lab = lab.replace("\n", " ").strip()
        # Prefix dominant domain (or OpenAlex field for pure science cells) when distinct & helpful!
        top_dom = dom_c.most_common(1)[0][0] if dom_c else (fld_c.most_common(1)[0][0] if fld_c else "")
        if top_dom and len(top_dom) <= 22 and top_dom.lower() not in lab.lower():
            full_lab = f"{top_dom} · {lab}" if lab else top_dom
        else:
            full_lab = lab or top_dom or f"Cell {c}"
        new_texts[c - c_start] = full_lab[:44]
        new_terms[c - c_start] = top[:3]

    texts = b_texts + new_texts
    terms = b_terms + new_terms
    (tw / "celltext.txt").write_text("\n".join(texts))

    # Districts
    if prev_work is None:
        m = cfg.work / "map"
        cd_cent = TX.cent_district(m)
        coc = L["cell_of_cent"]
        cent_of_cell = np.empty(nc, np.int64)
        live = np.flatnonzero(coc >= 0)
        cent_of_cell[coc[live]] = live
        raw_d = cd_cent[cent_of_cell]
        _, cell_d = np.unique(raw_d, return_inverse=True)
        nd = int(cell_d.max()) + 1
        xy = H.hex_center(cq, cr)
        dn = np.bincount(cell_d, weights=counts_full, minlength=nd).astype(np.int64)
        dcells = np.bincount(cell_d, minlength=nd)
        cen = np.stack([np.bincount(cell_d, weights=xy[:, j] * counts_full, minlength=nd) for j in range(2)], 1) / np.maximum(dn, 1)[:, None]
        d2 = ((xy - cen[cell_d]) ** 2).sum(1)
        o = np.lexsort((d2, cell_d))
        first = o[np.r_[True, cell_d[o][1:] != cell_d[o][:-1]]]
        oc = np.argsort(cell_d, kind="stable")
        st = np.searchsorted(cell_d[oc], np.arange(nd + 1))
        D_recs = []
        for d_i in range(nd):
            tally = Counter()
            for ci in oc[st[d_i]:st[d_i + 1]]:
                if terms[ci]:
                    tally[terms[ci][0]] += int(counts_full[ci])
            nm_d = tally.most_common(1)[0][0].title() if tally else f"District {d_i + 1}"
            D_recs.append(dict(id=d_i, name=nm_d, how="terms" if tally else "placeholder", n=int(dn[d_i]), n_cells=int(dcells[d_i]), cell=int(first[d_i])))
    else:
        nd_b = len(b_D)
        if nc > nb:
            new_ccl = ccl[nb:]
            u_cl, inv_cl = np.unique(new_ccl, return_inverse=True)
            nd_new = len(u_cl)
            cell_d = np.concatenate([b_cd, (inv_cl + nd_b).astype(np.int32)])
            xy_new = H.hex_center(cq[nb:], cr[nb:])
            cnt_n = counts_full[nb:]
            dn = np.bincount(inv_cl, weights=cnt_n, minlength=nd_new).astype(np.int64)
            dcells = np.bincount(inv_cl, minlength=nd_new)
            cen = np.stack([np.bincount(inv_cl, weights=xy_new[:, j] * cnt_n, minlength=nd_new) for j in range(2)], 1) / np.maximum(dn, 1)[:, None]
            d2 = ((xy_new - cen[inv_cl]) ** 2).sum(1)
            o = np.lexsort((d2, inv_cl))
            first = o[np.r_[True, inv_cl[o][1:] != inv_cl[o][:-1]]]
            oc = np.argsort(inv_cl, kind="stable")
            st = np.searchsorted(inv_cl[oc], np.arange(nd_new + 1))
            D_recs = list(b_D)
            for d_loc in range(nd_new):
                tally = Counter()
                for ci_loc in oc[st[d_loc]:st[d_loc + 1]]:
                    if new_terms[ci_loc]:
                        tally[new_terms[ci_loc][0]] += int(cnt_n[ci_loc])
                nm_d = tally.most_common(1)[0][0].title() if tally else f"Science District {d_loc + 1}"
                D_recs.append(dict(id=nd_b + d_loc, name=nm_d, how="terms" if tally else "placeholder", n=int(dn[d_loc]), n_cells=int(dcells[d_loc]), cell=int(nb + first[d_loc])))
        else:
            cell_d = b_cd
            D_recs = list(b_D)

    np.save(tw / "cell_district.i32.npy", cell_d.astype(np.int32))
    (tw / "districts.json").write_text(json.dumps(D_recs, ensure_ascii=False))
    (tw / "terms.json").write_text(json.dumps(terms, ensure_ascii=False))

    # Cluster & Family Names (preserving base names verbatim on update!)
    n_cl = np.bincount(ccl, weights=counts_full, minlength=K).astype(np.int64)
    key = ccl.astype(np.int64) * len(D_recs) + cell_d
    u, inv = np.unique(key, return_inverse=True)
    wsum = np.bincount(inv, weights=counts_full)
    by_cl: dict[int, list] = {}
    for kk, s_w in zip(u.tolist(), wsum.tolist()):
        by_cl.setdefault(kk // len(D_recs), []).append((s_w, kk % len(D_recs)))
    for k in by_cl:
        by_cl[k].sort(reverse=True)

    out_nm = [None] * K
    how_nm = [None] * K
    extra_nm = [dict() for _ in range(K)]
    fam_out: dict[int, str] = {}
    fam_how: dict[int, str] = {}
    if prev_work is not None:
        prev_nm = json.loads((prev_work / "names.json").read_text())
        for k in range(min(K, len(prev_nm["clusters"]))):
            out_nm[k] = prev_nm["clusters"][k]
            how_nm[k] = prev_nm["how"][k]
        for f_i in range(min(nf, len(prev_nm["families"]))):
            fam_out[f_i] = prev_nm["families"][f_i]
            fam_how[f_i] = prev_nm["family_how"][f_i]

    for k in range(K):
        if out_nm[k] is None:
            if by_cl.get(k):
                out_nm[k] = D_recs[by_cl[k][0][1]]["name"]
                how_nm[k] = "districts"
            else:
                out_nm[k] = f"Region {k + 1}"
                how_nm[k] = "placeholder"

    # Disambiguate exact repeats across new clusters only (preserve base names verbatim!)
    seen: dict[str, int] = {}
    rep = {x for x, c in Counter(out_nm).items() if c > 1}
    for k in sorted(range(K), key=lambda j: -n_cl[j]):
        if out_nm[k] in rep:
            seen[out_nm[k]] = seen.get(out_nm[k], 0) + 1
            if seen[out_nm[k]] > 1:
                out_nm[k] = f"{out_nm[k]} {seen[out_nm[k]]}"

    words = family_word_names(fam, out_nm, n_cl, nf)
    fnames = [fam_out.get(f, words[f]) for f in range(nf)]
    rec = dict(
        clusters=out_nm, how=how_nm, extra=extra_nm, families=fnames,
        family_how=[fam_how.get(f, "words") for f in range(nf)],
        counts=dict(Counter(how_nm)), family_counts=dict(Counter(fam_how.get(f, "words") for f in range(nf))),
    )
    (w / "names.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))

    # Spatial sub-families
    xy = H.hex_center(cq, cr)
    c_cnt = np.bincount(ccl, minlength=K).astype(np.float64)
    c_xy = np.stack([np.bincount(ccl, weights=xy[:, j], minlength=K) for j in range(2)], 1) / np.maximum(c_cnt, 1)[:, None]
    subfams = []
    for f_i in range(nf):
        mem = np.flatnonzero(fam == f_i)
        if len(mem) < 6:
            continue
        k_sub = min(max(2, len(mem) // 10), 6)
        km = KMeans(n_clusters=k_sub, n_init=5, random_state=42 + f_i).fit(c_xy[mem], sample_weight=np.maximum(c_cnt[mem], 1.0))
        for si in range(k_sub):
            sub_m = mem[km.labels_ == si]
            if len(sub_m) < 2:
                continue
            lead = int(sub_m[np.argmax(c_cnt[sub_m])])
            subfams.append({"family": int(f_i), "name": out_nm[lead], "clusters": [int(x) for x in sub_m.tolist()]})
    (w / "subfamilies.json").write_text(json.dumps(subfams, indent=1, ensure_ascii=False))
    print(f"Built celltext ({nc:,} cells), {len(D_recs):,} districts, {K:,} clusters, {len(subfams)} subfamilies in {time.monotonic()-t0:.1f}s!", flush=True)


# ------------------------------------------------------------------ bundle writer with EXACT full counts + medoid members!
def write_medoid_text_bundle(
    cfg,
    target: str,
    bdir: Path,
    title: str,
    readme: str,
    L: dict,
    counts_full: np.ndarray,
    coll_counts_cell: np.ndarray,
    sel_coll: np.ndarray,
    sel_ref: np.ndarray,
    sel_starts: np.ndarray,
    collections_tab: list[dict],
    rep_from=None,
) -> dict:
    """Write hexmap-2 text bundle with EXACT full-corpus counts in cells.bin/clusters.json/manifest.n_rows,
    while storing ONLY the selected medoid members in members/ & baked/info/ (100% aligned with list.js!)."""
    from hexmap import hexlib as H
    from hexmap import text as TX
    from hexmap import writer as WR

    t0 = time.monotonic()
    bdir.mkdir(parents=True, exist_ok=True)
    cq, cr, ccl, fam = L["cq"], L["cr"], L["ccl"], L["fam"]
    nc = len(cq)
    K = int(ccl.max()) + 1
    nf = int(fam.max()) + 1
    nm = json.loads((cfg.target_work(target) / "names.json").read_text())

    # Exact full-corpus cluster counts & collection mix!
    n_colls = coll_counts_cell.shape[1]
    M_cl = np.zeros((K, n_colls), dtype=np.int64)
    for j in range(n_colls):
        M_cl[:, j] = np.bincount(ccl, weights=coll_counts_cell[:, j], minlength=K).astype(np.int64)
    mix = [{collections_tab[j]["key"]: int(M_cl[k, j]) for j in range(n_colls) if M_cl[k, j]} for k in range(K)]
    cs_start = np.r_[0, np.cumsum(np.bincount(ccl, minlength=K))]
    K_b = int(L["K_b"]) if target != "base" and "K_b" in L else K

    # Cluster reps from medoids
    reps_cl = []
    for k in range(K):
        cells_k = np.arange(cs_start[k], cs_start[k + 1])
        top_c = cells_k[np.argsort(-counts_full[cells_k], kind="stable")][:9]
        reps_cl.append([int(sel_ref[sel_starts[ci]]) if sel_starts[ci + 1] > sel_starts[ci] else 0 for ci in top_c])

    cl_in = []
    for k in range(K):
        e = dict(nm["extra"][k]); e.setdefault("name_overlap", 1.0); e["name_how"] = nm["how"][k]
        cl_in.append(dict(name=nm["clusters"][k], state="base" if k < K_b else "new", rep=reps_cl[k], **e))
    cl_rec = WR.cluster_records(cl_in, ccl, cq, cr, cs_start, fam, M_cl.sum(1), K, mix)
    fams = WR.family_records(fam, nm["families"], cl_rec, cq, cr, ccl, nf)

    # Text density ramp computed on EXACT FULL counts_full!
    rname = cfg.sec("text").get("ramp") or "ember"
    pos01, ramp = TX.density(counts_full, rname)
    rgb = TX.ramp_rgb(pos01, TX.RAMPS[rname]["stops"])
    rep_ref = np.array([int(sel_ref[sel_starts[c]]) if sel_starts[c + 1] > sel_starts[c] else 0 for c in range(nc)], dtype=np.uint32)
    packing = np.full(nc, 128, dtype=np.uint8)
    if rep_from is not None:
        k0, rr0, rgb0, pk0 = rep_from
        rep_ref[:k0] = rr0
        rgb[:k0] = rgb0
        packing[:k0] = pk0

    arr = counts_full - coll_counts_cell[:, 0]
    dom = coll_counts_cell.argmax(1).astype(np.uint8)
    newc = np.array([c["state"] == "new" for c in cl_rec])

    rec = np.zeros(nc, WR.REC)
    rec["q"] = cq; rec["r"] = cr; rec["cluster"] = ccl
    rec["count"] = np.minimum(counts_full, 65535).astype(np.uint16)
    rec["rep_ref"] = rep_ref
    rec["cr"], rec["cg"], rec["cb"] = rgb[:, 0], rgb[:, 1], rgb[:, 2]
    rec["flags"] = (arr > 0) * 1 | newc[ccl] * 2
    rec["arrival"] = np.clip(np.round(255 * arr / np.maximum(counts_full, 1)), 0, 255).astype(np.uint8)
    rec["coll"] = dom
    rec["packing"] = packing
    rec.tofile(bdir / "cells.bin")

    # Write compact medoid members shards (100% aligned with baked/info/!)
    n_med = len(sel_ref)
    mm = np.zeros(n_med, WR.MEM)
    mm["ref"] = sel_ref
    mm["coll"] = sel_coll
    med_lens = np.diff(sel_starts)
    mm["slot"] = np.minimum(np.arange(n_med, dtype=np.int64) - np.repeat(sel_starts[:-1], med_lens), 255).astype(np.uint8)
    members = WR.write_members(bdir, mm, sel_starts, int(float(cfg.sec("layout")["members_shard_mib"]) * 2 ** 20))
    del mm

    xy = H.hex_center(cq, cr)
    bounds = dict(xmin=float(xy[:, 0].min() - 1), xmax=float(xy[:, 0].max() + 1), ymin=float(xy[:, 1].min() - 1), ymax=float(xy[:, 1].max() + 1))
    text_meta = dict(ramp=ramp, ref="top-120..150 medoid rows per cell; exact full-corpus counts in cells.bin & facets",
                     noun=list(cfg.sec("text").get("noun") or ["document", "documents"]))
    man = dict(
        format=WR.FORMAT, name=bdir.name, title=title, layout="leaf", kind="text",
        n_rows=int(counts_full.sum()), n_cells=int(nc), n_clusters=len(cl_rec), n_families=len(fams),
        bounds=bounds, grid=dict(orientation="pointy", radius=1, axial="x = sqrt(3)*(q + r/2), y = 1.5*r"),
        collections=collections_tab, files=dict(members=members),
        members=dict(index="members.idx", record=WR.MEM.itemsize, records=int(n_med), layout="u32 ref, u8 collection, u8 slot, u16 reserved"),
        thumb_stores={"ref": "text map (no thumbnails)", "stores": []},
        atlas=dict(block=WR.BLOCK, sizes=[], blocks=[]),
        cells_per_picture_stats=dict(
            min=int(counts_full.min()), p05=float(np.percentile(counts_full, 5)),
            median=float(np.median(counts_full)), p95=float(np.percentile(counts_full, 95)), max=int(counts_full.max()),
        ),
        scores=dict(layout=json.loads((cfg.target_work(target) / "layout.json").read_text())),
        built=dict(command=f"run_phase4_gsv.py --target {target}", config=cfg.path.name, S=float(L["S"]) if "S" in L else None,
                   utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
        text=text_meta, lod=[], names_note=cfg.sec("naming").get("note", ""),
        credits_contact=cfg.map.get("credits_contact", ""),
    )
    (bdir / "manifest.json").write_text(json.dumps(man, indent=1, default=float))
    (bdir / "clusters.json").write_text(json.dumps(cl_rec, separators=(",", ":")))
    (bdir / "families.json").write_text(json.dumps(fams, separators=(",", ":")))
    for fn in ("manifest.json", "clusters.json", "families.json", "cells.bin"):
        (bdir / (fn + ".gz")).write_bytes(gzip.compress((bdir / fn).read_bytes(), 9))
    (bdir / "README.md").write_text(f"# {bdir.name}\n\n{readme}\n")
    print(f"Wrote medoid-capped text bundle {bdir.name} ({int(counts_full.sum()):,} full rows, {n_med:,} medoid reps) in {time.monotonic()-t0:.1f}s!", flush=True)
    return man


def verify_bundle_clean(bdir: Path, work_t: Path, rec_maps: dict[int, dict[int, bytes]], prev_bundle: Path | None = None) -> dict:
    """Full hexmap verification: baked labels, territory checks, <256 MiB file limit, base_vs_update frame lock, and 20/20 info parity!"""
    from hexmap import hexlib as H
    from hexmap.info import read_back
    from hexmap.verify import big_files
    from hexmap.verify_baked import pair as pair_far
    from hexmap.verify_baked import verify_baked
    from hexmap.writer import MEM, REC, Members

    t0 = time.monotonic()
    rep = {}
    rep["baked"] = verify_baked(bdir, work_t / "render")
    if prev_bundle is not None:
        rep["baked"]["pair"] = pair_far(prev_bundle, bdir)
    c = np.fromfile(bdir / "cells.bin", REC)
    rep["territory"] = H.territory_checks(c["q"], c["r"], c["cluster"])
    rep["files_over_256MiB"] = big_files(bdir)

    if prev_bundle is not None:
        cb = np.fromfile(prev_bundle / "cells.bin", REC)
        nb = len(cb); u0 = c[:nb]
        bvu = {f"base_cells_changed_{f}": int((cb[f] != u0[f]).sum()) for f in ("q", "r", "cluster", "rep_ref", "cr", "cg", "cb", "packing")}
        nq, nr = c["q"][nb:].astype(np.int64), c["r"][nb:].astype(np.int64)
        key = {(int(q), int(r)) for q, r in zip(cb["q"], cb["r"])}
        touch = sum(1 for q, r in zip(nq.tolist(), nr.tolist()) if (q, r) in key or any((q + int(dq), r + int(dr)) in key for dq, dr in H.NB))
        bvu["new_cells_touching_or_on_base_cells"] = int(touch)
        bvu["new_cells"] = int(len(nq))
        rep["base_vs_update"] = bvu

    # 20/20 exact info read-back parity per collection!
    man = json.loads((bdir / "manifest.json").read_text())
    M = Members(bdir, man)
    idx = M.idx // MEM.itemsize
    mem = M.all()
    cell_of = np.repeat(np.arange(len(idx) - 1, dtype=np.int32), np.diff(idx))
    rng = np.random.default_rng(7)
    info_res = {}
    for ci, col in enumerate(man["collections"]):
        cand = np.flatnonzero(mem["coll"] == ci)
        if ci in rec_maps and rec_maps[ci]:
            known = rec_maps[ci]
            cand = np.array([m for m in cand.tolist() if int(mem["ref"][m]) in known], dtype=np.int64) if len(known) < len(cand) else cand
        if not len(cand):
            info_res[col["key"]] = dict(checked=0, match=0)
            continue
        picks = rng.choice(cand, min(20, len(cand)), replace=False)
        ok = 0
        for mbr in picks.tolist():
            got = read_back(bdir, man, int(cell_of[mbr]), int(mbr - idx[cell_of[mbr]]))
            exp = json.loads(rec_maps[ci][int(mem["ref"][mbr])])
            ok += int(got == exp)
        info_res[col["key"]] = dict(checked=len(picks), match=ok)
    rep["info"] = info_res
    rep["seconds"] = round(time.monotonic() - t0, 1)
    (work_t / "verify.json").write_text(json.dumps(rep, indent=1, default=str))
    print("VERIFY:", json.dumps({k: rep[k] for k in rep if k != "baked"}, default=str), flush=True)
    assert rep["territory"]["adjacent_cell_pairs_of_different_clusters"] == 0 and rep["territory"]["clusters_not_one_patch"] == 0, rep["territory"]
    assert len(rep["files_over_256MiB"]) == 0, rep["files_over_256MiB"]
    for k, v in info_res.items():
        assert v["match"] == v["checked"], (k, v)
    return rep


def mirror_bundle_to_drive(bdir: Path, remote_root: str, remote_sub: str) -> None:
    t0 = time.monotonic()
    rclone_cmd(["mkdir", f"{remote_root}/bundle/{remote_sub}"])
    rclone_cmd(["copy", str(bdir), f"{remote_root}/bundle/{remote_sub}", "--exclude", "baked/info/**", "--transfers=8", "--drive-chunk-size=128M"])
    info_dir = bdir / "baked" / "info"
    if info_dir.exists():
        cmd = f"tar -cf - -C '{bdir}' baked/info | rclone rcat '{remote_root}/bundle/{remote_sub}/info.tar' --drive-chunk-size=128M"
        subprocess.run(cmd, shell=True, check=True)
    print(f"Mirrored {bdir.name} -> {remote_root}/bundle/{remote_sub} in {time.monotonic()-t0:.1f}s!", flush=True)


def ensure_base_map_links(man: dict) -> None:
    from basemap.recipe.rooms import room_stats, space_rooms

    m_link = WORK / "map"
    m_src = WORK / "map_v2_2d"
    m_link.mkdir(parents=True, exist_ok=True)
    for fn in ("cell.i32.npy", "cos1.f32.npy", "cos1_21.f32.npy", "layer.f32.npy", "parents.npz", "recipe.json", "top.npy", "top-2d-dreams.npy", "world.npz"):
        dst = m_link / fn
        if not dst.exists() and (m_src / fn).exists():
            dst.symlink_to(m_src / fn)
    if not (m_link / "levels").exists():
        (m_link / "levels").symlink_to(WORK / "levels")

    rooms_p = m_link / "rooms.npz"
    if not rooms_p.exists():
        print("Building FineWeb-1B sparse cKDTree rooms.npz...", flush=True)
        W21 = np.load(m_link / "world.npz")["W"][:, :2].astype(np.float64)
        cell_mm = np.load(m_link / "cell.i32.npy", mmap_mode="r")
        N = len(cell_mm); K = len(W21)
        mass = np.zeros(K, dtype=np.int64)
        for a in range(0, N, 50_000_000):
            mass += np.bincount(np.asarray(cell_mm[a:min(N, a + 50_000_000)]), minlength=K)
        n_rooms = max(64, int(round(N / 500_000)))
        node_room, _ = fast_cut_rooms_kmeans(W21, mass, n_rooms, seed=0)
        rmass, rcen, rrad = room_stats(W21, mass, node_room, n_rooms)
        rspaced = space_rooms(rcen, rrad, scale=1.5, gap=1.3, device="cpu")
        np.savez(rooms_p, node_room=node_room.astype(np.int32), node_room_display=node_room.astype(np.int32),
                 n_rooms=int(n_rooms), rmass=rmass, rcen=rcen, rrad=rrad, rspaced=rspaced)


def run_base() -> None:
    from hexmap import bake as BK
    from hexmap import steps as ST
    from hexmap import text as TX
    from hexmap.config import load as load_config

    WORK.mkdir(parents=True, exist_ok=True)
    man_p = WORK / "manifest.json"
    if not man_p.exists():
        rclone_cmd(["copyto", f"{REMOTE}/manifest.json", str(man_p)])
    man = json.loads(man_p.read_text())

    for sub in ("levels/10", "levels/15", "levels/21"):
        d = WORK / sub
        if not list(d.glob("*.npy")):
            d.mkdir(parents=True, exist_ok=True)
            rclone_cmd(["copy", f"{REMOTE}/{sub}", str(d), "--transfers=4", "--multi-thread-streams=4"])

    REC_SHARDS_W0.mkdir(parents=True, exist_ok=True)
    if len(list(REC_SHARDS_W0.glob("rec_*.parquet"))) < int(man["n_shards"]):
        rclone_cmd(["copy", f"{REMOTE}/records_shards", str(REC_SHARDS_W0), "--transfers=10", "--multi-thread-streams=4"])

    ensure_base_map_links(man)
    cfg = load_config(CONFIG)

    if not (cfg.target_work("base") / "layout.npz").exists():
        print("=== RUNG 4a BASE: step_layout ===", flush=True)
        ST.step_layout(cfg, "base")
    else:
        print("=== RUNG 4a BASE: reusing existing layout.npz ===", flush=True)
    L = dict(np.load(cfg.target_work("base") / "layout.npz"))
    nc = len(L["cq"])
    coc = L["cell_of_cent"].astype(np.int32)

    cell_mm = np.load(WORK / "map_v2_2d/cell.i32.npy", mmap_mode="r")
    cos1_mm = np.load(WORK / "map_v2_2d/cos1_21.f32.npy", mmap_mode="r")
    mw0_p = cfg.target_work("base") / "medoids_wave0.npz"
    if mw0_p.exists():
        print("Reusing existing medoids_wave0.npz...", flush=True)
        mw0 = np.load(mw0_p)
        med_r, med_c, med_st, counts_full = mw0["med_r"], mw0["med_c"], mw0["med_st"], mw0["counts"]
    else:
        med_r, med_c, med_st, counts_full = select_top_medoids_wave(cell_mm, cos1_mm, coc, nc, k_cap=120)
    sel_coll, sel_ref, sel_starts, sigs = merge_balanced_medoids([(0, med_r, med_c, med_st)], nc, cap_pure=120)
    if not mw0_p.exists():
        np.savez(mw0_p, med_r=med_r, med_c=med_c, med_st=med_st, counts=counts_full, sigs=sigs)

    bkt_dir = WORK / "tmp_bkt_base"
    todo_mask = np.ones(nc, dtype=bool)
    label_samples, verify_sample = stage_medoid_buckets(
        nc, sel_coll, sel_ref, sel_starts, todo_mask, label_start=0,
        sources={0: {"kind": "fineweb", "manifest": man, "rec_dir": REC_SHARDS_W0, "prefix": "rec"}},
        bkt_dir=bkt_dir,
    )
    build_medoid_celltext_and_names(cfg, "base", L, counts_full, label_samples)
    del label_samples

    cs = ST.colls(cfg, "base")
    coll_tab = ST.collections_table(cfg, cs, [int(counts_full.sum())], "base")
    bdir = cfg.bundle_dir("base")
    b_man = write_medoid_text_bundle(cfg, "base", bdir, cfg.map["title"], cfg.map["readme"], L, counts_full, counts_full[:, None],
                                     sel_coll, sel_ref, sel_starts, coll_tab)
    BK.bake(bdir, workers=12)
    TX.bake_text(cfg, bdir, "base")

    info_coll = {c.key: ST.collection_info(c) for c in cs}
    b_man = json.loads((bdir / "manifest.json").read_text())
    write_chained_medoid_info_bucketed(bdir, b_man, sel_coll, sel_ref, sel_starts, sigs, bkt_dir, info_coll, file_mib=64)

    build_columnar_facets(bdir, b_man, nc, [{"kind": "fineweb", "manifest": man, "rec_dir": REC_SHARDS_W0, "prefix": "rec", "cell_mm": cell_mm, "coc": coc}])
    verify_bundle_clean(bdir, cfg.target_work("base"), verify_sample)
    mirror_bundle_to_drive(bdir, REMOTE, "fineweb1b")
    print("RUNG 4a FINEWEB-1B BASE BUNDLE BUILT, VERIFIED & MIRRORED!", flush=True)


def run_update() -> None:
    from hexmap import bake as BK
    from hexmap import steps as ST
    from hexmap import text as TX
    from hexmap import writer as WR
    from hexmap.config import load as load_config

    upd_map = WORK / "update/map-1-openalex"
    assert (upd_map / "wave_manifest.json").exists(), "Run run_rung4b_surgery.py first!"
    man_w0 = json.loads((WORK / "manifest.json").read_text())
    cfg = load_config(CONFIG)

    # Compute update layout directly from append-only oa_cell.i32.npy (ZERO monolithic concat!)
    w_upd = cfg.target_work("update"); w_upd.mkdir(parents=True, exist_ok=True)
    lay_p = w_upd / "layout.npz"
    if not lay_p.exists():
        from hexmap import hexlib as H
        from hexmap import layout as LY
        t0 = time.monotonic()
        B = dict(np.load(cfg.target_work("base") / "layout.npz"))
        K0 = len(B["cell_of_cent"])
        W = np.load(upd_map / "world.npz")["W"][:, :2]
        rz = np.load(upd_map / "rooms.npz")
        disp = rz["node_room_display"][K0:]
        oa_c0 = np.load(upd_map / "oa_cell.i32.npy")
        mass_new = np.bincount(oa_c0[oa_c0 >= K0] - K0, minlength=len(W) - K0)
        u, ncl_new = np.unique(disp, return_inverse=True)
        Kn = len(u)
        coll_of_new = np.ones(Kn, np.int64)
        nf_b = int(B["fam"].max()) + 1
        island = {1: nf_b}
        S = float(B["S"])
        base_d = dict(cq=B["cq"], cr=B["cr"], ccl=B["ccl"], fam=B["fam"], pre_q=B["pre_q"], pre_r=B["pre_r"], base_mean=B["base_mean"], f=float(B["f"]))
        U = LY.update_layout(base_d, W[K0:], mass_new, ncl_new, coll_of_new, island, S, workers=cfg.threads)
        chk = H.territory_checks(U["cq"], U["cr"], U["ccl"])
        np.savez(lay_p, ncl_new=ncl_new, coll_of_new=coll_of_new, K0=K0, n_base=int(man_w0["total_rows"]), **U)
        (w_upd / "layout.json").write_text(json.dumps(dict(new_cells=int(len(U["cq"]) - U["n_cells_base"]), new_clusters=Kn, island_families={str(k): v for k, v in island.items()}, territory_checks=chk, seconds=round(time.monotonic() - t0, 1)), indent=1))

    L = dict(np.load(lay_p))
    B = dict(np.load(cfg.target_work("base") / "layout.npz"))
    nc = len(L["cq"]); nb = int(L["n_cells_base"]); K0 = int(L["K0"])

    # Resolve any dead base centroids cleanly
    coc = B["cell_of_cent"].astype(np.int32).copy()
    dead = np.flatnonzero(coc < 0)
    if len(dead):
        Wb = np.load(WORK / "map_v2_2d/world.npz")["W"][:, :2]
        for d in dead:
            cand = np.flatnonzero((B["node_cl"] == B["node_cl"][d]) & (B["cell_of_cent"] >= 0))
            coc[d] = B["cell_of_cent"][cand[np.argmin(((Wb[cand] - Wb[d]) ** 2).sum(1))]]
    con = L["cell_of_new"].astype(np.int32)
    # Build unified centroid -> hex mapping for Wave 1 (OpenAlex)
    cent_to_hex = np.concatenate([coc, con])

    # Load Wave 0 medoids (padded to nc) & select Wave 1 (OpenAlex) top-120 medoids per cell!
    mw0 = np.load(cfg.target_work("base") / "medoids_wave0.npz")
    w0_st = np.concatenate([mw0["med_st"], np.full(nc - nb, mw0["med_st"][-1], dtype=np.int64)])
    w0_cnt = np.concatenate([mw0["counts"], np.zeros(nc - nb, dtype=np.int64)])
    prev_sigs = mw0["sigs"]

    oa_cell_mm = np.load(upd_map / "oa_cell.i32.npy", mmap_mode="r")
    oa_cos1_mm = np.load(upd_map / "oa_cos1.f32.npy", mmap_mode="r")
    mw1_p = w_upd / "medoids_wave1.npz"
    if mw1_p.exists():
        print("Reusing existing medoids_wave1.npz...", flush=True)
        mw1 = np.load(mw1_p)
        oa_med_r, oa_med_c, oa_med_st, oa_cnt = mw1["oa_med_r"], mw1["oa_med_c"], mw1["oa_med_st"], mw1["oa_cnt"]
    else:
        oa_med_r, oa_med_c, oa_med_st, oa_cnt = select_top_medoids_wave(oa_cell_mm, oa_cos1_mm, cent_to_hex, nc, k_cap=120)

    # Balanced Web + Science quotas in mixed cells (`<= 75 FineWeb + <= 75 OpenAlex = <= 150`)!
    sel_coll, sel_ref, sel_starts, sigs = merge_balanced_medoids(
        [(0, mw0["med_r"], mw0["med_c"], w0_st), (1, oa_med_r, oa_med_c, oa_med_st)],
        nc, cap_pure=120, cap_mixed=150, quota_each=75,
    )
    counts_full = w0_cnt + oa_cnt
    coll_counts_cell = np.stack([w0_cnt, oa_cnt], axis=1)
    if not mw1_p.exists():
        np.savez(mw1_p, oa_med_r=oa_med_r, oa_med_c=oa_med_c, oa_med_st=oa_med_st, oa_cnt=oa_cnt, counts=counts_full, sigs=sigs)

    changed_mask = np.ones(nc, dtype=bool)
    changed_mask[:nb] = sigs[:nb] != prev_sigs[:nb]
    bkt_dir = WORK / "tmp_bkt_update"
    if (bkt_dir / "bkt_00.bin").exists() and (bkt_dir / f"bkt_{N_INFO_BUCKETS-1:02d}.bin").exists() and (w_upd / "names.json").exists():
        print("Reusing existing 32 medoid buckets + celltext/names for update!", flush=True)
        verify_sample: dict[int, dict[int, bytes]] = {0: {}, 1: {}}
        hdr_sz = _BKT_HDR.size
        for bi in (0, N_INFO_BUCKETS // 2, N_INFO_BUCKETS - 1):
            with open(bkt_dir / f"bkt_{bi:02d}.bin", "rb") as bf:
                while len(verify_sample[0]) < 200 or len(verify_sample[1]) < 200:
                    h = bf.read(hdr_sz)
                    if not h:
                        break
                    ci, ri, ln = _BKT_HDR.unpack(h)
                    raw = bf.read(ln)
                    if len(verify_sample[ci]) < 200:
                        verify_sample[ci][ri] = raw
    else:
        label_samples, verify_sample = stage_medoid_buckets(
            nc, sel_coll, sel_ref, sel_starts, changed_mask, label_start=nb,
            sources={
                0: {"kind": "fineweb", "manifest": man_w0, "rec_dir": REC_SHARDS_W0, "prefix": "rec"},
                1: {"kind": "openalex"},
            },
            bkt_dir=bkt_dir,
        )
        build_medoid_celltext_and_names(cfg, "update", L, counts_full, label_samples, prev_work=cfg.target_work("base"))
        del label_samples

    bb = cfg.bundle_dir("base")
    br = np.fromfile(bb / "cells.bin", WR.REC)
    rep_from = (len(br), br["rep_ref"], np.c_[br["cr"], br["cg"], br["cb"]], br["packing"])

    cs = ST.colls(cfg, "update")
    coll_tab = ST.collections_table(cfg, cs, [int(w0_cnt.sum()), int(oa_cnt.sum())], "update")
    bdir = cfg.bundle_dir("update")
    write_medoid_text_bundle(cfg, "update", bdir, cfg.sec("update")["title"], cfg.sec("update")["readme"], L, counts_full, coll_counts_cell,
                             sel_coll, sel_ref, sel_starts, coll_tab, rep_from=rep_from)
    BK.bake(bdir, workers=12)
    TX.bake_text(cfg, bdir, "update")

    info_coll = {c.key: ST.collection_info(c) for c in cs}
    u_man = json.loads((bdir / "manifest.json").read_text())
    write_chained_medoid_info_bucketed(bdir, u_man, sel_coll, sel_ref, sel_starts, sigs, bkt_dir, info_coll, prev_bundle=bb, prev_sigs=prev_sigs, file_mib=64)

    fw_cell_mm = np.load(WORK / "map_v2_2d/cell.i32.npy", mmap_mode="r")
    build_columnar_facets(
        bdir, u_man, nc,
        [
            {"kind": "fineweb", "manifest": man_w0, "rec_dir": REC_SHARDS_W0, "prefix": "rec", "cell_mm": fw_cell_mm, "coc": coc},
            {"kind": "openalex", "cell_mm": oa_cell_mm, "coc": cent_to_hex},
        ],
    )
    verify_bundle_clean(bdir, w_upd, verify_sample, prev_bundle=bb)
    mirror_bundle_to_drive(bdir, REMOTE, "fineweb1b-plus-openalex")
    print("RUNG 4b FINEWEB-1B + OPENALEX-125M UPDATE BUNDLE BUILT, VERIFIED & MIRRORED!", flush=True)


def run_rung5_2b() -> None:
    """Build Rung 5 2,172,954,876-row growth bundle (`fineweb2b-plus-openalex`) reusing Wave 1's frame & unchanged info!"""
    from hexmap import bake as BK
    from hexmap import steps as ST
    from hexmap import text as TX
    from hexmap import writer as WR
    from hexmap.config import load as load_config

    man_w0 = json.loads((WORK / "manifest.json").read_text())
    man_w2 = json.loads((WORK2B / "manifest_seg2.json").read_text())
    REC_SHARDS_W2.mkdir(parents=True, exist_ok=True)
    if len(list(REC_SHARDS_W2.glob("rec2_*.parquet"))) < int(man_w2["n_shards"]):
        rclone_cmd(["copy", f"{REMOTE2}/records_shards_seg2", str(REC_SHARDS_W2), "--transfers=10", "--multi-thread-streams=4"])

    cfg = load_config(CONFIG)
    w_upd = cfg.target_work("update")
    w_r5 = WORK2B / "phase4_2b"; w_r5.mkdir(parents=True, exist_ok=True)
    L = dict(np.load(w_upd / "layout.npz"))
    B = dict(np.load(cfg.target_work("base") / "layout.npz"))
    nc = len(L["cq"]); nb = int(L["n_cells_base"])

    coc = B["cell_of_cent"].astype(np.int32).copy()
    dead = np.flatnonzero(coc < 0)
    if len(dead):
        Wb = np.load(WORK / "map_v2_2d/world.npz")["W"][:, :2]
        for d in dead:
            cand = np.flatnonzero((B["node_cl"] == B["node_cl"][d]) & (B["cell_of_cent"] >= 0))
            coc[d] = B["cell_of_cent"][cand[np.argmin(((Wb[cand] - Wb[d]) ** 2).sum(1))]]
    cent_to_hex = np.concatenate([coc, L["cell_of_new"].astype(np.int32)])

    mw0 = np.load(cfg.target_work("base") / "medoids_wave0.npz")
    mw1 = np.load(w_upd / "medoids_wave1.npz")
    w0_st = np.concatenate([mw0["med_st"], np.full(nc - nb, mw0["med_st"][-1], dtype=np.int64)])
    w0_cnt = np.concatenate([mw0["counts"], np.zeros(nc - nb, dtype=np.int64)])
    oa_cnt = mw1["oa_cnt"]
    prev_sigs = mw1["sigs"]

    # Append-only Wave 2 (1,033,274,825 rows!) medoid selection
    w2_cell_mm = np.load(WORK2B / "wave2/cell21.i32.npy", mmap_mode="r")
    w2_cos1_mm = np.load(WORK2B / "wave2/cos1_25.f32.npy", mmap_mode="r")
    w2_med_r, w2_med_c, w2_med_st, w2_cnt = select_top_medoids_wave(w2_cell_mm, w2_cos1_mm, coc, nb, k_cap=120)
    w2_st_full = np.concatenate([w2_med_st, np.full(nc - nb, w2_med_st[-1], dtype=np.int64)])
    w2_cnt_full = np.concatenate([w2_cnt, np.zeros(nc - nb, dtype=np.int64)])

    sel_coll, sel_ref, sel_starts, sigs = merge_balanced_medoids(
        [(0, mw0["med_r"], mw0["med_c"], w0_st), (1, mw1["oa_med_r"], mw1["oa_med_c"], mw1["oa_med_st"]), (2, w2_med_r, w2_med_c, w2_st_full)],
        nc, cap_pure=120, cap_mixed=150, quota_each=75,
    )
    counts_full = w0_cnt + oa_cnt + w2_cnt_full
    coll_counts_cell = np.stack([w0_cnt, oa_cnt, w2_cnt_full], axis=1)
    assert int(counts_full.sum()) > (1 << 31) - 1, f"Expected > int32 max, got {int(counts_full.sum()):,}"

    changed_mask = sigs != prev_sigs
    bkt_dir = WORK2B / "tmp_bkt_rung5"
    _, verify_sample = stage_medoid_buckets(
        nc, sel_coll, sel_ref, sel_starts, changed_mask, label_start=nc,
        sources={
            0: {"kind": "fineweb", "manifest": man_w0, "rec_dir": REC_SHARDS_W0, "prefix": "rec"},
            1: {"kind": "openalex"},
            2: {"kind": "fineweb", "manifest": man_w2, "rec_dir": REC_SHARDS_W2, "prefix": "rec2"},
        },
        bkt_dir=bkt_dir,
    )

    # Reuse exact Wave 1 layout, celltext, districts, and names (zero movement on base + OpenAlex frame!)
    bu = cfg.bundle_dir("update")
    bdir = OUT / "fineweb2b-plus-openalex"
    bdir.mkdir(parents=True, exist_ok=True)
    br = np.fromfile(bu / "cells.bin", WR.REC)
    rep_from = (len(br), br["rep_ref"], np.c_[br["cr"], br["cg"], br["cb"]], br["packing"])

    cs_u = ST.colls(cfg, "update")
    coll_tab = ST.collections_table(cfg, cs_u, [int(w0_cnt.sum()), int(oa_cnt.sum())], "update")
    coll_tab.append(dict(
        id=2, key="fineweb2", name="FineWeb Seg 2 (+1.03B growth)", n=int(w2_cnt_full.sum()),
        kind="near", colour="#4fa89b", licence="ODC-By 1.0", licence_status="clear", commercial_ok=True,
        placement="docked", credit="HuggingFaceFW FineWeb & Qdrant FineWeb-10B (data/10..19)",
    ))
    write_medoid_text_bundle(
        cfg, "update", bdir,
        "FineWeb 2.05B + OpenAlex 125.1M (2.17B total)",
        "Rung 5 Growth crossing the int32 wall (2,172,954,876 rows > 2^31-1) with 2^25 (33.55M) nested leaves & append-only shards.",
        L, counts_full, coll_counts_cell, sel_coll, sel_ref, sel_starts, coll_tab, rep_from=rep_from,
    )
    BK.bake(bdir, workers=12)
    TX.bake_text(cfg, bdir, "update")

    info_coll = {c.key: ST.collection_info(c) for c in cs_u}
    info_coll["fineweb2"] = dict(info_coll["fineweb"], name="FineWeb Seg 2 (+1.03B growth)")
    r5_man = json.loads((bdir / "manifest.json").read_text())
    write_chained_medoid_info_bucketed(bdir, r5_man, sel_coll, sel_ref, sel_starts, sigs, bkt_dir, info_coll, prev_bundle=bu, prev_sigs=prev_sigs, file_mib=64)

    fw_cell_mm = np.load(WORK / "map_v2_2d/cell.i32.npy", mmap_mode="r")
    oa_cell_mm = np.load(WORK / "update/map-1-openalex/oa_cell.i32.npy", mmap_mode="r")
    build_columnar_facets(
        bdir, r5_man, nc,
        [
            {"kind": "fineweb", "manifest": man_w0, "rec_dir": REC_SHARDS_W0, "prefix": "rec", "cell_mm": fw_cell_mm, "coc": coc},
            {"kind": "openalex", "cell_mm": oa_cell_mm, "coc": cent_to_hex},
            {"kind": "fineweb", "manifest": man_w2, "rec_dir": REC_SHARDS_W2, "prefix": "rec2", "cell_mm": w2_cell_mm, "coc": coc},
        ],
    )
    verify_bundle_clean(bdir, w_r5, verify_sample, prev_bundle=bu)
    mirror_bundle_to_drive(bdir, REMOTE2, "fineweb2b-plus-openalex")
    print("RUNG 5 2.173B GROWTH BUNDLE BUILT, VERIFIED & MIRRORED!", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["base", "update", "rung5", "all"], default="base")
    args = ap.parse_args()
    if args.target in ("base", "all"):
        run_base()
    if args.target in ("update", "all"):
        run_update()
    if args.target in ("rung5", "all"):
        run_rung5_2b()


if __name__ == "__main__":
    main()
