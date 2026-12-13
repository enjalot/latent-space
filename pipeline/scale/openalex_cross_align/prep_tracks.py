"""Prepare Track 1A (1M matched titles) and Track 1B (500K matched title+abstract) on gsv CPU.

Zero GPU usage, zero network fetch:
  - Track 1A samples 1,000,000 works stratified across all 1,800 clusters of openalex125m,
    extracts byte-exact titles + fields/topics + DenseOn-full 2D/hierarchy refs, and slices
    the existing 125M GTE-title fp16 vectors directly from /data/fineweb1b/openalex_gte_f16/.
  - Track 1B samples 500,000 English works with full title+abstract stratified across all 26
    OpenAlex fields from the local cached corpus /data2/hunt-lab/hexmap/live/openalex/raw_months/_api_cache/.
"""
from __future__ import annotations

import glob
import json
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

OA125_DIR = Path("/data2/hunt-lab/hexmap/build/openalex125m")
GTE_DIR = Path("/data/fineweb1b/openalex_gte_f16")
API_CACHE_DIR = Path("/data2/hunt-lab/hexmap/live/openalex/raw_months/_api_cache")
EXP_DIR = Path("/data2/hunt-lab/experiments/cross_align_openalex_20261208")

SEED = 20261208
N_1A = 1_000_000
N_1B = 500_000
N_Q = 10_000


def compute_stratified_quotas(counts: np.ndarray, total_target: int, floor_per_group: int) -> np.ndarray:
    """Guarantee min(count, floor_per_group) per group, allocate remainder proportionally."""
    counts = np.asarray(counts, dtype=np.int64)
    assert counts.sum() >= total_target, f"Not enough rows ({counts.sum()}) for target {total_target}"
    quotas = np.minimum(counts, floor_per_group).astype(np.int64)
    rem = total_target - int(quotas.sum())
    if rem < 0:
        # Scale down proportionally if floors exceed target
        quotas = np.floor(counts * (total_target / counts.sum())).astype(np.int64)
        rem = total_target - int(quotas.sum())
    if rem > 0:
        cap = counts - quotas
        frac = cap * (rem / cap.sum())
        add = np.floor(frac).astype(np.int64)
        add = np.minimum(add, cap)
        quotas += add
        leftover = total_target - int(quotas.sum())
        if leftover > 0:
            rem_frac = frac - add
            elig = np.where(quotas < counts)[0]
            order = elig[np.argsort(-rem_frac[elig])]
            quotas[order[:leftover]] += 1
    assert int(quotas.sum()) == total_target
    assert np.all(quotas <= counts)
    return quotas


def prep_track1a() -> None:
    t0 = time.monotonic()
    out_dir = EXP_DIR / "track1a"
    out_dir.mkdir(parents=True, exist_ok=True)
    if (out_dir / "meta.json").exists() and (out_dir / "gte_title.f16.npy").exists():
        print("[Track 1A] Already prepared, skipping.", flush=True)
        return

    print("=== Preparing Track 1A (1,000,000 stratified titles) ===", flush=True)
    rng = np.random.default_rng(SEED)

    lz = np.load(OA125_DIR / "base/layout.npz")
    node_cl = lz["node_cl"].astype(np.int16)  # (1,048,576,) in 0..1799
    n_clusters = int(node_cl.max()) + 1
    print(f"  Loaded node_cl: {len(node_cl):,} cells -> {n_clusters} clusters", flush=True)

    parents = np.load(OA125_DIR / "map_v2_2d/parents.npz")
    p20_18 = parents["p1048576"][:, 0].astype(np.int32)
    p18_15 = parents["p262144"][:, 0].astype(np.int32)
    c20_to_c15 = p18_15[p20_18]  # (1,048,576,) -> 0..32767

    top15 = np.load(OA125_DIR / "map_v2_2d/top15.i32.npy", mmap_mode="r")
    n_total = len(top15)
    print(f"  Scanning {n_total:,} fine cell assignments...", flush=True)

    # Read fine cell c20 for all 125M rows (500 MB int32) and cluster id (250 MB int16)
    c20_all = np.empty(n_total, dtype=np.int32)
    cl_all = np.empty(n_total, dtype=np.int16)
    chunk = 5_000_000
    for a in range(0, n_total, chunk):
        b = min(n_total, a + chunk)
        c20_blk = np.asarray(top15[a:b, 0], dtype=np.int32)
        c20_all[a:b] = c20_blk
        cl_all[a:b] = node_cl[c20_blk]

    # Filter out rows with invalid cluster or empty titles (check title length via titles.off!)
    t_offs = np.fromfile(OA125_DIR / "records/titles.off", dtype=np.int64)
    assert len(t_offs) == n_total + 1
    t_lens = np.diff(t_offs)
    valid = (cl_all >= 0) & (cl_all < n_clusters) & (t_lens >= 5)
    print(f"  Valid rows (cl in 0..{n_clusters-1} & title>=5B): {int(valid.sum()):,}/{n_total:,}", flush=True)

    counts = np.bincount(cl_all[valid], minlength=n_clusters)
    quotas = compute_stratified_quotas(counts, N_1A, floor_per_group=250)
    print(f"  Quotas: min={quotas.min()}, median={int(np.median(quotas))}, max={quotas.max()}, sum={int(quotas.sum()):,}", flush=True)

    # Fast exact stratified sampling via over-sampling factor + exact per-cluster trim
    # For small clusters (quota >= 0.4 * count), keep all valid candidates; otherwise sample at 1.35x rate
    prob = np.where(counts > 0, np.minimum(1.0, (quotas * 1.35 + 32.0) / np.maximum(counts, 1)), 0.0)
    cand_ids = []
    cand_cls = []
    for a in range(0, n_total, chunk):
        b = min(n_total, a + chunk)
        v_blk = valid[a:b]
        cl_blk = cl_all[a:b]
        p_blk = np.where(v_blk, prob[np.clip(cl_blk, 0, n_clusters - 1)], 0.0)
        u = rng.random(b - a)
        keep = u < p_blk
        idx = np.nonzero(keep)[0]
        cand_ids.append(idx.astype(np.int64) + a)
        cand_cls.append(cl_blk[idx])
    cand_ids = np.concatenate(cand_ids)
    cand_cls = np.concatenate(cand_cls)
    print(f"  Oversampled candidates: {len(cand_ids):,} (trimming to exact {N_1A:,})", flush=True)

    # Group candidates by cluster via argsort
    order = np.argsort(cand_cls, kind="mergesort")
    cand_ids = cand_ids[order]
    cand_cls = cand_cls[order]
    bounds = np.searchsorted(cand_cls, np.arange(n_clusters + 1))

    selected_parts = []
    shortfalls = 0
    for c in range(n_clusters):
        lo, hi = int(bounds[c]), int(bounds[c + 1])
        q = int(quotas[c])
        if q == 0:
            continue
        pool = cand_ids[lo:hi]
        if len(pool) >= q:
            pick = rng.choice(pool, size=q, replace=False)
        else:
            # Rare fallback: pull directly from full array for this cluster
            shortfalls += 1
            full_pool = np.nonzero(valid & (cl_all == c))[0]
            pick = rng.choice(full_pool, size=q, replace=False)
        selected_parts.append(pick)
    row_ids = np.sort(np.concatenate(selected_parts).astype(np.int64))
    assert len(row_ids) == N_1A
    assert len(np.unique(row_ids)) == N_1A
    print(f"  Selected exact {len(row_ids):,} sorted unique row_ids (shortfall fallbacks={shortfalls})", flush=True)

    # Save DenseOn-full reference arrays
    sel_c20 = c20_all[row_ids]
    sel_c18 = p20_18[sel_c20]
    sel_c15 = c20_to_c15[sel_c20]
    sel_cl = cl_all[row_ids]
    del c20_all, cl_all, valid, t_lens

    layer = np.load(OA125_DIR / "map_v2_2d/layer.f32.npy", mmap_mode="r")
    sel_pos2d = np.asarray(layer[row_ids], dtype=np.float32)

    np.save(out_dir / "row_ids.i64.npy", row_ids)
    np.save(out_dir / "denseon_full_pos2d.f32.npy", sel_pos2d)
    np.save(out_dir / "denseon_full_c15.i32.npy", sel_c15)
    np.save(out_dir / "denseon_full_c18.i32.npy", sel_c18)
    np.save(out_dir / "denseon_full_c20.i32.npy", sel_c20)
    np.save(out_dir / "denseon_full_cl1800.i16.npy", sel_cl)

    # Stratified 10,000 query indices across the 1,800 clusters
    q_counts = np.bincount(sel_cl, minlength=n_clusters)
    q_quotas = compute_stratified_quotas(q_counts, N_Q, floor_per_group=5)
    q_parts = []
    cl_order = np.argsort(sel_cl, kind="mergesort")
    cl_bounds = np.searchsorted(sel_cl[cl_order], np.arange(n_clusters + 1))
    for c in range(n_clusters):
        qq = int(q_quotas[c])
        if qq > 0:
            q_parts.append(rng.choice(cl_order[cl_bounds[c]:cl_bounds[c + 1]], size=qq, replace=False))
    query_idx = np.sort(np.concatenate(q_parts).astype(np.int32))
    assert len(query_idx) == N_Q
    np.save(out_dir / "query_idx.i32.npy", query_idx)
    print(f"  Saved DenseOn-full refs + {len(query_idx):,} stratified query_idx", flush=True)

    # Extract byte-exact titles & openalex.rec metadata sequentially
    print("  Extracting 1M titles & OpenAlex metadata...", flush=True)
    r_offs = np.fromfile(OA125_DIR / "records/openalex.off", dtype=np.int64)
    titles: list[str] = []
    fields: list[str] = []
    topics: list[str] = []
    years = np.zeros(N_1A, dtype=np.int16)

    with open(OA125_DIR / "records/titles.bin", "rb") as tf, open(OA125_DIR / "records/openalex.rec", "rb") as rf:
        for i, rid in enumerate(row_ids.tolist()):
            tf.seek(int(t_offs[rid]))
            tb = tf.read(int(t_offs[rid + 1] - t_offs[rid]))
            titles.append(tb.decode("utf-8", errors="replace"))
            rf.seek(int(r_offs[rid]))
            rb = rf.read(int(r_offs[rid + 1] - r_offs[rid]))
            try:
                obj = json.loads(rb)
                fields.append(str(obj.get("f") or ""))
                topics.append(str(obj.get("tp") or ""))
                y = int(obj.get("y") or 0)
                years[i] = y if -32000 <= y <= 32000 else 0
            except Exception:
                fields.append("")
                topics.append("")
            if (i + 1) % 250_000 == 0:
                print(f"    extracted {i+1:,}/{N_1A:,} ({time.monotonic()-t0:.1f}s)", flush=True)

    tbl = pa.table({
        "row_id": pa.array(row_ids, type=pa.int64()),
        "title": pa.array(titles, type=pa.string()),
        "field": pa.array(fields, type=pa.string()),
        "topic": pa.array(topics, type=pa.string()),
        "year": pa.array(years, type=pa.int16()),
        "cl1800": pa.array(sel_cl, type=pa.int16()),
        "c15": pa.array(sel_c15, type=pa.int32()),
        "c20": pa.array(sel_c20, type=pa.int32()),
    })
    pq.write_table(tbl, out_dir / "titles.parquet", compression="zstd")
    print(f"  Wrote {out_dir / 'titles.parquet'} ({(out_dir / 'titles.parquet').stat().st_size / 1e6:.1f} MB)", flush=True)

    # Slice exact GTE-title vectors from /data/fineweb1b/openalex_gte_f16/
    print("  Slicing exact GTE-title fp16 vectors from 26 shards...", flush=True)
    man = json.loads((GTE_DIR / "manifest.json").read_text())
    gte_out = np.empty((N_1A, 768), dtype=np.float16)
    pos = 0
    for sh in man["shards"]:
        sid = int(sh["shard_id"])
        rs = int(sh["row_start"])
        re = int(sh["row_end"])
        lo = int(np.searchsorted(row_ids, rs, side="left"))
        hi = int(np.searchsorted(row_ids, re, side="left"))
        if hi > lo:
            arr = np.load(GTE_DIR / f"oa_{sid:02d}.f16.npy", mmap_mode="r")
            local_idx = row_ids[lo:hi] - rs
            gte_out[lo:hi] = arr[local_idx]
            pos += hi - lo
    assert pos == N_1A, f"Sliced {pos} != {N_1A}"
    norms = np.linalg.norm(gte_out[:10000].astype(np.float32), axis=1)
    assert np.isfinite(norms).all() and float(norms.min()) > 0.99, f"Bad GTE norms: min={norms.min()}"
    np.save(out_dir / "gte_title.f16.npy", gte_out)

    fc = Counter(fields)
    meta = {
        "track": "1A",
        "n_rows": N_1A,
        "n_queries": N_Q,
        "seed": SEED,
        "n_clusters_represented": int((np.bincount(sel_cl, minlength=n_clusters) > 0).sum()),
        "top_fields": fc.most_common(15),
        "gte_sample_min_norm": float(norms.min()),
        "gte_sample_mean_norm": float(norms.mean()),
        "wall_s": round(time.monotonic() - t0, 1),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    print(f"[Track 1A DONE] {N_1A:,} rows ready in {time.monotonic()-t0:.1f}s -> {out_dir}", flush=True)


def prep_track1b() -> None:
    t0 = time.monotonic()
    out_dir = EXP_DIR / "track1b"
    out_dir.mkdir(parents=True, exist_ok=True)
    if (out_dir / "meta.json").exists() and (out_dir / "texts.parquet").exists():
        print("[Track 1B] Already prepared, skipping.", flush=True)
        return

    print("=== Preparing Track 1B (500,000 stratified title+abstract works) ===", flush=True)
    rng = np.random.default_rng(SEED + 1)
    files = sorted(glob.glob(str(API_CACHE_DIR / "*.jsonl")))
    assert files, f"No api cache jsonl files in {API_CACHE_DIR}"

    by_field: dict[str, list[dict]] = defaultdict(list)
    seen_wids: set[int] = set()
    skipped = 0
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            for ln in f:
                if not ln.strip():
                    continue
                d = json.loads(ln)
                wid = int(d.get("wid") or 0)
                if wid <= 0 or wid in seen_wids:
                    skipped += 1
                    continue
                title = str(d.get("title") or "").strip()
                text = str(d.get("text") or "").strip()
                field = str(d.get("field") or "").strip()
                if not title or not field or len(text) < len(title) + 80:
                    skipped += 1
                    continue
                seen_wids.add(wid)
                by_field[field].append({
                    "wid": wid,
                    "title": title,
                    "text": text,
                    "field": field,
                    "topic": str(d.get("topic") or "").strip(),
                    "year": int(d.get("year") or 2026),
                })

    field_names = sorted(by_field.keys())
    counts = np.array([len(by_field[fn]) for fn in field_names], dtype=np.int64)
    print(f"  Valid cached abstract works: {int(counts.sum()):,} across {len(field_names)} fields (skipped {skipped:,})", flush=True)
    quotas = compute_stratified_quotas(counts, N_1B, floor_per_group=5000)

    selected: list[dict] = []
    sel_field_ids: list[int] = []
    for fi, fn in enumerate(field_names):
        pool = by_field[fn]
        q = int(quotas[fi])
        idx = rng.choice(len(pool), size=q, replace=False)
        for j in idx.tolist():
            selected.append(pool[j])
            sel_field_ids.append(fi)
    # Shuffle deterministically so shards/chunks are mixed
    perm = rng.permutation(len(selected))
    selected = [selected[i] for i in perm.tolist()]
    sel_field_ids_arr = np.array([sel_field_ids[i] for i in perm.tolist()], dtype=np.int16)

    # 10,000 stratified queries across fields
    q_quotas = compute_stratified_quotas(quotas, N_Q, floor_per_group=100)
    q_parts = []
    for fi in range(len(field_names)):
        pool = np.nonzero(sel_field_ids_arr == fi)[0]
        q_parts.append(rng.choice(pool, size=int(q_quotas[fi]), replace=False))
    query_idx = np.sort(np.concatenate(q_parts).astype(np.int32))
    assert len(query_idx) == N_Q
    np.save(out_dir / "query_idx.i32.npy", query_idx)

    n_words = np.array([len(d["text"].split()) for d in selected], dtype=np.int32)
    tbl = pa.table({
        "wid": pa.array([d["wid"] for d in selected], type=pa.int64()),
        "title": pa.array([d["title"] for d in selected], type=pa.string()),
        "text": pa.array([d["text"] for d in selected], type=pa.string()),
        "field": pa.array([d["field"] for d in selected], type=pa.string()),
        "topic": pa.array([d["topic"] for d in selected], type=pa.string()),
        "year": pa.array([d["year"] for d in selected], type=pa.int16()),
        "n_words": pa.array(n_words, type=pa.int32()),
    })
    pq.write_table(tbl, out_dir / "texts.parquet", compression="zstd")
    meta = {
        "track": "1B",
        "n_rows": N_1B,
        "n_queries": N_Q,
        "seed": SEED + 1,
        "n_fields": len(field_names),
        "field_counts": {fn: int(quotas[i]) for i, fn in enumerate(field_names)},
        "median_words": int(np.median(n_words)),
        "p90_words": int(np.percentile(n_words, 90)),
        "wall_s": round(time.monotonic() - t0, 1),
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    print(
        f"[Track 1B DONE] {N_1B:,} works (med={meta['median_words']}w, p90={meta['p90_words']}w, "
        f"{(out_dir / 'texts.parquet').stat().st_size / 1e6:.1f} MB) in {time.monotonic()-t0:.1f}s -> {out_dir}",
        flush=True,
    )


if __name__ == "__main__":
    prep_track1a()
    prep_track1b()
