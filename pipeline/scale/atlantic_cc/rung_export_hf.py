"""Streaming HuggingFace Parquet Exporter & Dataset Card Generator for Atlantic-CC (A1 / A2 / A3).

CPU-only, resumable, and zero-interference with running GPU workers:
  - Reads committed shards from `/data/atlantic-cc/rung_a1/shards/shard_NNNNNN/` (including `/archive` symlinks).
  - Packs each shard atomically into HF-native Parquet:
      `<out_dir>/data/<RUNG>/<split>/shard_NNNNNN.parquet`
    combining `meta.parquet` + `emb_i8` (`fixed_size_list<int8>[768]`, uncompressed/no-dict for fast scans)
    + `emb_scale` (`float32`, universally supported by PyArrow, DuckDB, Polars, LanceDB & HF Dataset Viewer).
  - Copies `encoder_lock.json` & `parity_ref_64.npz`, writes `shards_manifest.parquet`, and generates a complete
    `README.md` Dataset Card (`license: cc-by-nc-4.0`, YAML `configs`, exact dequantization & `rope_theta=250k`
    query-embedding code!).
  - Ready to push with:
      `hf upload-large-folder <user/repo-name> <out_dir> --repo-type dataset`
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

WORK_DIR_DEFAULT = Path("/data/atlantic-cc/rung_a1")
OUT_DIR_DEFAULT = Path("/archive/datasets/atlantic-cc-v1/hf_stage")


def export_one_shard(
    shard_dir: Path,
    out_root: Path,
    include_snippet: bool = False,
    row_group_rows: int = 32_768,
) -> dict[str, Any]:
    """Pack one committed shard into HF-native Parquet atomically. Skips if already verified on disk."""
    m = json.loads((shard_dir / "manifest.json").read_text())
    sid = int(m["shard_id"])
    rung = str(m["rung"])
    split = str(m["split"])
    rows = int(m["rows"])
    dim = int(m["dim"])

    dst_dir = out_root / "data" / rung / split
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst_p = dst_dir / f"shard_{sid:06d}.parquet"

    if dst_p.exists():
        try:
            pf_chk = pq.ParquetFile(dst_p)
            if pf_chk.metadata.num_rows == rows:
                return {
                    "shard_id": sid, "rung": rung, "split": split, "crawl": m["crawl"],
                    "rows": rows, "bytes": dst_p.stat().st_size, "skipped": True,
                    "rel_path": str(dst_p.relative_to(out_root)),
                    "vec_sha256": m["vec_sha256"],
                    "source_path": m["hf_paths"][0] if m.get("hf_paths") else "",
                }
        except Exception:
            dst_p.unlink(missing_ok=True)

    t0 = time.monotonic()
    vec_mm = np.memmap(shard_dir / "vec_i8.bin", dtype=np.int8, mode="r", shape=(rows, dim))
    scale_mm = np.memmap(shard_dir / "vec_scale.f16", dtype=np.float16, mode="r", shape=(rows,))
    meta_pf = pq.ParquetFile(shard_dir / "meta.parquet")
    assert meta_pf.metadata.num_rows == rows, f"meta rows mismatch in {shard_dir}"

    keep_cols = [c for c in meta_pf.schema_arrow.names if include_snippet or c != "snippet"]
    meta_fields = [meta_pf.schema_arrow.field(c) for c in keep_cols]
    out_schema = pa.schema(
        meta_fields + [
            # FIXED_LEN_BYTE_ARRAY(768): exact 1 byte/dim (768 B/row)!
            # Avoids Parquet's 4x INT32 physical bloat from fixed_size_list<int8>[768]!
            pa.field("emb_i8", pa.binary(dim)),
            pa.field("emb_scale", pa.float32()),
        ]
    )

    # Zstd on metadata columns, NONE on int8 embeddings (already high-entropy; avoids CPU burn & speeds random reads!)
    col_comp = {f.name: ("NONE" if f.name == "emb_i8" else "ZSTD") for f in out_schema}
    col_comp_lvl = {f.name: 3 for f in out_schema if f.name != "emb_i8"}
    dict_cols = [f.name for f in out_schema if f.name not in ("emb_i8", "emb_scale", "record_id", "url", "h1", "snippet")]

    tmp_p = dst_dir / f".tmp_shard_{sid:06d}_{os.getpid()}.parquet"
    tmp_p.unlink(missing_ok=True)

    writer = pq.ParquetWriter(
        tmp_p,
        out_schema,
        compression=col_comp,
        compression_level=col_comp_lvl,
        use_dictionary=dict_cols,
        write_statistics=True,
    )
    try:
        offset = 0
        for batch in meta_pf.iter_batches(batch_size=row_group_rows, columns=keep_cols):
            bn = batch.num_rows
            v_slice = np.ascontiguousarray(vec_mm[offset : offset + bn], dtype=np.int8)
            s_slice = np.ascontiguousarray(scale_mm[offset : offset + bn], dtype=np.float32)

            # Zero-copy FixedSizeBinaryArray(768) directly over the contiguous int8 buffer!
            emb_arr = pa.Array.from_buffers(pa.binary(dim), bn, [None, pa.py_buffer(v_slice)])
            scale_arr = pa.array(s_slice, type=pa.float32())

            arrays = [batch.column(i) for i in range(batch.num_columns)] + [emb_arr, scale_arr]
            tbl = pa.Table.from_arrays(arrays, schema=out_schema)
            writer.write_table(tbl, row_group_size=row_group_rows)
            offset += bn
        assert offset == rows, f"Wrote {offset} != {rows}"
    except BaseException:
        writer.close()
        tmp_p.unlink(missing_ok=True)
        raise
    else:
        writer.close()

    # Verify written Parquet row count before atomic replace
    assert pq.ParquetFile(tmp_p).metadata.num_rows == rows
    os.replace(tmp_p, dst_p)

    return {
        "shard_id": sid, "rung": rung, "split": split, "crawl": m["crawl"],
        "rows": rows, "bytes": dst_p.stat().st_size, "skipped": False,
        "elapsed_s": round(time.monotonic() - t0, 2),
        "rel_path": str(dst_p.relative_to(out_root)),
        "vec_sha256": m["vec_sha256"],
        "source_path": m["hf_paths"][0] if m.get("hf_paths") else "",
    }


def write_dataset_card_and_index(
    out_root: Path,
    work_dir: Path,
    exported: list[dict[str, Any]],
    include_snippet: bool,
) -> None:
    """Copy encoder_lock + parity_ref_64, write shards_manifest.parquet, and generate README.md."""
    shutil.copy2(work_dir / "encoder_lock.json", out_root / "encoder_lock.json")
    shutil.copy2(work_dir / "parity_ref_64.npz", out_root / "parity_ref_64.npz")
    lock = json.loads((work_dir / "encoder_lock.json").read_text())

    exported_sorted = sorted(exported, key=lambda x: int(x["shard_id"]))
    idx_tbl = pa.table({
        "shard_id": pa.array([int(x["shard_id"]) for x in exported_sorted], type=pa.int32()),
        "rung": pa.array([x["rung"] for x in exported_sorted], type=pa.string()),
        "split": pa.array([x["split"] for x in exported_sorted], type=pa.string()),
        "crawl": pa.array([x["crawl"] for x in exported_sorted], type=pa.string()),
        "rows": pa.array([int(x["rows"]) for x in exported_sorted], type=pa.int64()),
        "bytes": pa.array([int(x["bytes"]) for x in exported_sorted], type=pa.int64()),
        "rel_path": pa.array([x["rel_path"] for x in exported_sorted], type=pa.string()),
        "vec_sha256": pa.array([x["vec_sha256"] for x in exported_sorted], type=pa.string()),
        "source_path": pa.array([x["source_path"] for x in exported_sorted], type=pa.string()),
    })
    pq.write_table(idx_tbl, out_root / "shards_manifest.parquet", compression="zstd")

    # Group stats by (rung, split)
    by_rs: dict[tuple[str, str], dict[str, int]] = {}
    rungs_present = []
    for x in exported_sorted:
        r, sp = x["rung"], x["split"]
        if r not in rungs_present:
            rungs_present.append(r)
        st = by_rs.setdefault((r, sp), {"shards": 0, "rows": 0, "bytes": 0})
        st["shards"] += 1
        st["rows"] += int(x["rows"])
        st["bytes"] += int(x["bytes"])

    tot_rows = sum(int(x["rows"]) for x in exported_sorted)
    tot_bytes = sum(int(x["bytes"]) for x in exported_sorted)
    tot_shards = len(exported_sorted)

    # Build YAML configs block cleanly
    yaml_configs = ["configs:"]
    for i, r in enumerate(rungs_present):
        yaml_configs.append(f"  - config_name: {r}")
        if i == 0:
            yaml_configs.append("    default: true")
        yaml_configs.append("    data_files:")
        for sp in ("clean", "contaminated"):
            if (r, sp) in by_rs:
                yaml_configs.append(f"      - split: {sp}")
                yaml_configs.append(f"        path: data/{r}/{sp}/shard_*.parquet")
    if len(rungs_present) > 1:
        yaml_configs.append("  - config_name: all")
        yaml_configs.append("    data_files:")
        yaml_configs.append("      - split: clean")
        yaml_configs.append("        path: data/*/clean/shard_*.parquet")
        if any(sp == "contaminated" for _, sp in by_rs):
            yaml_configs.append("      - split: contaminated")
            yaml_configs.append("        path: data/*/contaminated/shard_*.parquet")

    summary_rows = []
    for r in rungs_present:
        for sp in ("clean", "contaminated"):
            if (r, sp) in by_rs:
                st = by_rs[(r, sp)]
                summary_rows.append(
                    f"| `{r}` | `{sp}` | {st['shards']:,} | {st['rows']:,} | {st['bytes'] / 1e9:.2f} GB |"
                )

    snippet_note = "`snippet` (<=240 chars) included." if include_snippet else "Raw page body text is omitted (join back to `commoncrawl/atlantic-cc-v1.0` via `record_id`); only URL, domain, Markdown `# H1` headline, curation metadata, and embeddings are stored."

    readme = f"""---
license: cc-by-nc-4.0
task_categories:
  - feature-extraction
  - text-retrieval
language:
  - multilingual
  - en
tags:
  - embeddings
  - common-crawl
  - atlantic-cc
  - jina-embeddings-v5
  - matryoshka
  - int8
  - latent-basemap
pretty_name: Atlantic-CC v1.0 Embeddings (Jina v5 Nano Clustering, 256 tok, 768d int8)
{chr(10).join(yaml_configs)}
---

# Atlantic-CC v1.0 Embeddings (`jina-embeddings-v5-text-nano-clustering`)

Stratified `2013–2026` document embeddings for [`commoncrawl/atlantic-cc-v1.0`](https://huggingface.co/datasets/commoncrawl/atlantic-cc-v1.0) (plus the full `contaminated` evaluation-overlap split), embedded with [`{lock['model_id']}`](https://huggingface.co/{lock['model_id']}) (`256` tokens, `768d` Matryoshka-ordered `int8` + per-row `float32` scale).

- **Total exported:** **`{tot_rows:,}` documents** across **`{tot_shards:,}` Parquet shards** (`{tot_bytes / 1e9:.2f} GB`).
- **Zero-waste stratified sampling:** Shards are selected across all `249` Atlantic-CC crawls (`CC-MAIN-2013-20` through `CC-SUPPLEMENTAL-2026-22`) in golden-ratio stride order, so every rung (`A1`, `A2`, `A3`) is globally deduplicated and uniformly stratified across 13 years of the web.
- **Metadata & provenance:** {snippet_note}

## Exported Splits

| Rung | Split | Shards | Documents | Size |
|---|---|---:|---:|---:|
{chr(10).join(summary_rows)}
| **Total** | — | **{tot_shards:,}** | **{tot_rows:,}** | **{tot_bytes / 1e9:.2f} GB** |

## Exact Encoder Specification (`encoder_lock.json`)

| Parameter | Value |
|---|---|
| Model | `{lock['model_id']}` |
| Pinned HF Revision | `{lock['revision']}` |
| Pooling | `{lock['pooling']}` + L2 normalize |
| Document Prefix | `{lock['prefix']!r}` |
| Max Tokens | `{lock['max_tokens']}` |
| **Pinned `rope_theta`** | **`{lock['rope_theta']}`** *(explicitly pinned in fp32 for cross-version `transformers` parity!)* |
| Quantization | Row-wise symmetric `int8` packed as `fixed_size_binary[768]` (`emb_i8`, exact `768 B/row`) + `float32` scale (`emb_scale`), `99.1%` `@15` recall vs `fp16` |
| Matryoshka Slicing | Prefix-ordered `768d` (slice `[:512]` / `[:256]` / `[:128]` and re-normalize) |

## Quickstart: Load & Dequantize

```python
import numpy as np
from datasets import load_dataset

ds = load_dataset("<YOUR_REPO_ID>", "A1", split="clean", streaming=True)
row = next(iter(ds))

# Zero-copy decode of 768d int8 bytes -> float32 unit vector (or slice [:512] / [:256] for Matryoshka!)
v = np.frombuffer(row["emb_i8"], dtype=np.int8).astype(np.float32) * float(row["emb_scale"])
v /= np.linalg.norm(v) + 1e-12
```

## Exact Query Embedding & Parity Verification

Every worker verified `median cos >= 0.999` against `parity_ref_64.npz` before writing a single shard. To embed new texts in the exact same vector space:

```python
import torch
from transformers import AutoModel, AutoTokenizer

model_id = "{lock['model_id']}"
rev = "{lock['revision']}"
tok = AutoTokenizer.from_pretrained(model_id, revision=rev)
mdl = AutoModel.from_pretrained(model_id, revision=rev, dtype=torch.bfloat16).to("cuda").eval()

# Pin EuroBERT rotary inv_freq to rope_theta = 250_000.0 in fp32 for exact parity across transformers 4.x/5.x
hd = mdl.config.hidden_size // mdl.config.num_attention_heads
mdl.rotary_emb.inv_freq = (1.0 / (250000.0 ** (torch.arange(0, hd, 2, dtype=torch.float32) / hd))).to("cuda")

texts = ["{lock['prefix']}" + "Your query or document text here"]
enc = tok(texts, padding=True, truncation=True, max_length={lock['max_tokens']}, return_tensors="pt").to("cuda")
with torch.inference_mode():
    h = mdl(**enc).last_hidden_state
    idx = enc["attention_mask"].sum(dim=1) - 1
    v = torch.nn.functional.normalize(h[torch.arange(len(idx), device=h.device), idx].float(), dim=1)
```

## License & Credits

- **License:** `CC-BY-NC-4.0` (inherited from `jinaai/jina-embeddings-v5-text-nano-clustering`).
- **Source corpus:** [`commoncrawl/atlantic-cc-v1.0`](https://huggingface.co/datasets/commoncrawl/atlantic-cc-v1.0) (Common Crawl / Marin Generative Curation).
- **Encoder:** [`jinaai/jina-embeddings-v5-text-nano-clustering`](https://huggingface.co/jinaai/jina-embeddings-v5-text-nano-clustering).
"""
    (out_root / "README.md").write_text(readme)
    print(
        f"Wrote {out_root / 'README.md'}, shards_manifest.parquet, encoder_lock.json & parity_ref_64.npz "
        f"({tot_shards} shards, {tot_rows:,} docs, {tot_bytes / 1e9:.2f} GB)",
        flush=True,
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="Export committed Atlantic-CC shards to HF-native Parquet staging folder")
    ap.add_argument("--work-dir", type=Path, default=WORK_DIR_DEFAULT)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR_DEFAULT)
    ap.add_argument("--rungs", type=str, default="A1", help="Comma-separated rungs to export, e.g. 'A1' or 'A1,A2'")
    ap.add_argument("--shard-ids", type=str, default="", help="Optional explicit shard IDs for smoke testing, e.g. '0,10'")
    ap.add_argument("--workers", type=int, default=4, help="Parallel CPU workers (keep modest so GPU worker isn't starved)")
    ap.add_argument("--include-snippet", action="store_true", help="Include <=240 char lead text snippet column")
    ap.add_argument("--allow-partial", action="store_true", help="Allow exporting even if selected rung(s) are not 100% done")
    args = ap.parse_args()

    os.nice(10)
    work_dir: Path = args.work_dir
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    shards_dir = work_dir / "shards"
    db_path = work_dir / "state.sqlite"

    rungs = [r.strip() for r in args.rungs.split(",") if r.strip()]
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    if args.shard_ids:
        want_ids = [int(x.strip()) for x in args.shard_ids.split(",") if x.strip()]
        placeholders = ",".join("?" for _ in want_ids)
        rows = conn.execute(
            f"SELECT shard_id, rung, status FROM shards WHERE shard_id IN ({placeholders}) ORDER BY shard_id",
            want_ids,
        ).fetchall()
    else:
        placeholders = ",".join("?" for _ in rungs)
        rows = conn.execute(
            f"SELECT shard_id, rung, status FROM shards WHERE rung IN ({placeholders}) ORDER BY shard_id",
            rungs,
        ).fetchall()
    conn.close()

    done_ids = [r[0] for r in rows if r[2] == "done"]
    not_done = [r[0] for r in rows if r[2] != "done"]
    print(f"=== HF Parquet Export (rungs={rungs}, out={out_dir}, workers={args.workers}) ===", flush=True)
    print(f"Selected shards: {len(rows)} total | {len(done_ids)} done | {len(not_done)} not done", flush=True)
    if not_done and not args.allow_partial and not args.shard_ids:
        raise SystemExit(
            f"Refusing partial export ({len(not_done)} shard(s) in {rungs} still pending/leased). "
            f"Wait until complete or pass --allow-partial."
        )

    t0 = time.monotonic()
    shard_dirs = [shards_dir / f"shard_{sid:06d}" for sid in done_ids]
    results: list[dict[str, Any]] = []
    done_n = 0
    written_n = 0
    with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(export_one_shard, sd, out_dir, args.include_snippet): sd
            for sd in shard_dirs
        }
        for fut in concurrent.futures.as_completed(futs):
            res = fut.result()
            results.append(res)
            done_n += 1
            if not res["skipped"]:
                written_n += 1
            if done_n % 20 == 0 or done_n == len(shard_dirs):
                tot_gb = sum(x["bytes"] for x in results) / 1e9
                tot_docs = sum(x["rows"] for x in results)
                print(
                    f"  exported {done_n}/{len(shard_dirs)} shards (newly written={written_n}) | "
                    f"{tot_docs:,} docs | {tot_gb:.2f} GB ({time.monotonic() - t0:.1f}s)",
                    flush=True,
                )

    write_dataset_card_and_index(out_dir, work_dir, results, args.include_snippet)
    print("\nReady to publish to HuggingFace:", flush=True)
    print(f"  hf upload-large-folder <YOUR_USER_OR_ORG>/atlantic-cc-jina-v5-nano-256 {out_dir} --repo-type dataset", flush=True)


if __name__ == "__main__":
    main()
