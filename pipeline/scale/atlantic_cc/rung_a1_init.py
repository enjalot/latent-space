"""Initialize Atlantic-CC Rung A1 immutable shard queue, encoder lock, parity fixture, and SQLite lease DB.

Zero-waste ladder design:
  - Rung A1 = ALL 249 `contaminated-*.parquet` files (bundled into 10 shards, ~1.35M docs)
            + `part-00000.parquet` from every one of the 249 crawls (2013-20 .. 2026-22, ~100M docs).
  - Clean shards are ordered in golden-ratio stride across the 249 crawls so ANY prefix (10%, 25%, 50%, 100%)
    is already uniformly stratified across all 13 years (2013-2026)!
  - Future rungs (A2=300M, A3=1B, ...) simply append `part-00001`, `part-00002`, ... into the same queue/DB
    with zero re-embedding.

Outputs under `--work-dir` (default `/data/atlantic-cc/rung_a1`):
  - `encoder_lock.json` : exact HF model_id, commit SHA, rope_theta=250000.0, prompt, pooling, quant spec
  - `parity_ref_64.npz` : 64 frozen texts + exact fp32/bf16 & int8 reference vectors (every gsv/Colab worker
                          verifies median cos >= 0.999, min cos >= 0.995 before touching a single shard!)
  - `queue_a1.json`     : immutable list of shards (`shard_id`, `split`, `crawl`, `hf_paths`, `est_rows`)
  - `state.sqlite`      : WAL-mode lease/progress database shared by gsv worker and Colab A100 driver
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import sqlite3
import time
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import torch
from huggingface_hub import HfFileSystem

MODEL_ID = "jinaai/jina-embeddings-v5-text-nano-clustering"
MODEL_REV = "1f2f45acee2315af5aba78cf0d09e920727978e0"
ROPE_THETA = 250000.0
PREFIX = "Document: "
POOLING = "lasttoken"
MAX_TOKENS = 256
BUCKETS = [64, 128, 192, 256]
DIM = 768
QUANT_SPEC = "row_sym_int8_f16scale"

STUDY_PARQUET = Path("/data/atlantic-cc/study_v1/study_220k.parquet")


def quantize_row_sym_int8(vecs_f32: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Row-wise symmetric int8 quantization of L2-normalized float32 vectors.

    Returns:
        q: (N, D) int8
        scale: (N,) float16  where dequant(q, scale) ~= q.astype(f32) * scale[:, None]
    """
    vmax = np.max(np.abs(vecs_f32), axis=1)
    scale = np.maximum(vmax / 127.0, 1e-8).astype(np.float16)
    scale_f32 = scale.astype(np.float32)[:, None]
    q = np.clip(np.rint(vecs_f32 / scale_f32), -127.0, 127.0).astype(np.int8)
    return q, scale


def build_encoder_lock_and_parity(work_dir: Path) -> None:
    lock_p = work_dir / "encoder_lock.json"
    par_p = work_dir / "parity_ref_64.npz"
    if lock_p.exists() and par_p.exists():
        print(f"Encoder lock + parity fixture already exist at {lock_p}", flush=True)
        return

    from transformers import AutoModel, AutoTokenizer

    print(f"=== Building encoder_lock.json & parity_ref_64.npz ({MODEL_ID} @ {MODEL_REV[:12]}) ===", flush=True)
    tbl = pq.read_table(STUDY_PARQUET, columns=["text"])
    n_all = len(tbl)
    idx = np.linspace(0, n_all - 1, 64).round().astype(int)
    raw_texts = [(tbl["text"][int(i)].as_py() or " ")[:2000] for i in idx]
    char_cap = MAX_TOKENS * 6 + 64
    proc_texts = [PREFIX + t[:char_cap] for t in raw_texts]

    tok = AutoTokenizer.from_pretrained(MODEL_ID, revision=MODEL_REV)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    mdl = AutoModel.from_pretrained(MODEL_ID, revision=MODEL_REV, dtype=torch.bfloat16).to(dev).eval()
    hd = mdl.config.hidden_size // mdl.config.num_attention_heads
    inv = 1.0 / (ROPE_THETA ** (torch.arange(0, hd, 2, dtype=torch.float32) / hd))
    mdl.rotary_emb.inv_freq = inv.to(dev)

    enc = tok(proc_texts, padding="max_length", truncation=True, max_length=MAX_TOKENS, return_tensors="pt")
    enc = {k: v.to(dev) for k, v in enc.items()}
    with torch.inference_mode():
        out = mdl(**enc).last_hidden_state
        last_idx = enc["attention_mask"].sum(dim=1) - 1
        v = out[torch.arange(len(last_idx), device=dev), last_idx].float()
        v = torch.nn.functional.normalize(v, dim=1)
        vecs_f32 = v.cpu().numpy().astype(np.float32)
    del mdl
    if dev == "cuda":
        torch.cuda.empty_cache()

    q_i8, scale_f16 = quantize_row_sym_int8(vecs_f32)
    deq = q_i8.astype(np.float32) * scale_f16.astype(np.float32)[:, None]
    deq /= np.maximum(np.linalg.norm(deq, axis=1, keepdims=True), 1e-12)
    q_cos = (vecs_f32 * deq).sum(axis=1)
    print(
        f"  Parity 64 ref embedded on {dev}: int8 roundtrip cos med={np.median(q_cos):.6f} min={q_cos.min():.6f}",
        flush=True,
    )
    assert float(np.median(q_cos)) >= 0.9995, f"Unexpected int8 error: {np.median(q_cos)}"

    np.savez_compressed(
        par_p,
        texts=np.array(raw_texts, dtype=object),
        vecs_f32=vecs_f32,
        vecs_i8=q_i8,
        scales_f16=scale_f16,
    )

    lock = {
        "schema_version": 1,
        "model_id": MODEL_ID,
        "revision": MODEL_REV,
        "rope_theta": ROPE_THETA,
        "prefix": PREFIX,
        "pooling": POOLING,
        "max_tokens": MAX_TOKENS,
        "char_cap": char_cap,
        "buckets": BUCKETS,
        "dim": DIM,
        "quant_spec": QUANT_SPEC,
        "parity_min_median_cos": 0.999,
        "parity_min_worst_cos": 0.995,
        "int8_roundtrip_med_cos": round(float(np.median(q_cos)), 6),
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    lock_p.write_text(json.dumps(lock, indent=2) + "\n")
    print(f"Wrote {lock_p} and {par_p}", flush=True)


def list_crawl_parts(crawl_dir: str) -> tuple[str, list[str], list[str]]:
    fs = HfFileSystem()
    parts = sorted(fs.ls(crawl_dir, detail=False))
    cleans = [p for p in parts if "/part-" in p]
    conts = [p for p in parts if "/contaminated-" in p]
    return crawl_dir, cleans, conts


def build_queue(work_dir: Path, rounds: int = 1, contam_groups: int = 10) -> Path:
    q_p = work_dir / "queue_a1.json"
    if q_p.exists():
        print(f"Queue manifest already exists at {q_p}", flush=True)
        return q_p

    t0 = time.monotonic()
    fs = HfFileSystem()
    crawls = sorted(fs.ls("datasets/commoncrawl/atlantic-cc-v1.0/data-parquet", detail=False))
    print(f"=== Scanning {len(crawls)} Atlantic-CC crawls in parallel for Rung A1 (rounds={rounds}) ===", flush=True)

    crawl_info: list[tuple[str, list[str], list[str]]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        futs = [ex.submit(list_crawl_parts, c) for c in crawls]
        for fut in concurrent.futures.as_completed(futs):
            crawl_info.append(fut.result())
    crawl_info.sort(key=lambda x: x[0])

    all_contam: list[tuple[str, str]] = []
    for cdir, cleans, conts in crawl_info:
        cname = cdir.split("=")[-1]
        for cp in conts:
            all_contam.append((cname, cp))

    print(
        f"  Found {len(crawl_info)} crawls, {len(all_contam)} contaminated files ({time.monotonic() - t0:.1f}s)",
        flush=True,
    )

    shards: list[dict] = []
    sid = 0

    # 1. Contaminated shards FIRST (000000..000009): all ~1.35M contaminated docs across 2013-2026!
    #    Interleave round-robin into `contam_groups` buckets so each bucket spans all years.
    groups: list[list[tuple[str, str]]] = [[] for _ in range(contam_groups)]
    for i, item in enumerate(all_contam):
        groups[i % contam_groups].append(item)
    for gi, grp in enumerate(groups):
        if not grp:
            continue
        shards.append({
            "shard_id": sid,
            "rung": "A1",
            "split": "contaminated",
            "crawl": f"contaminated_grp_{gi:02d}",
            "hf_paths": [p for _, p in grp],
            "n_files": len(grp),
            "est_rows": 135_000,
        })
        sid += 1

    # 2. Clean shards in golden-ratio stride across all 249 crawls so ANY prefix is 2013-2026 stratified!
    n_c = len(crawl_info)
    # Find coprime stride closest to n_c / phi (~154 for 249)
    import math
    stride = int(round(n_c * 0.61803398875))
    while math.gcd(stride, n_c) != 1:
        stride += 1
    perm = [(i * stride) % n_c for i in range(n_c)]
    assert len(set(perm)) == n_c

    for r in range(rounds):
        for ci in perm:
            cdir, cleans, _ = crawl_info[ci]
            if r >= len(cleans):
                continue
            cname = cdir.split("=")[-1]
            shards.append({
                "shard_id": sid,
                "rung": f"A1_r{r}" if r > 0 else "A1",
                "split": "clean",
                "crawl": cname,
                "hf_paths": [cleans[r]],
                "n_files": 1,
                "est_rows": 400_000,
            })
            sid += 1

    est_total = sum(s["est_rows"] for s in shards)
    manifest = {
        "schema_version": 1,
        "dataset": "commoncrawl/atlantic-cc-v1.0",
        "rung": "A1",
        "rounds": rounds,
        "n_crawls": len(crawl_info),
        "n_shards": len(shards),
        "n_contam_shards": sum(1 for s in shards if s["split"] == "contaminated"),
        "n_clean_shards": sum(1 for s in shards if s["split"] == "clean"),
        "est_total_rows": est_total,
        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "shards": shards,
    }
    q_p.write_text(json.dumps(manifest, indent=2) + "\n")
    print(
        f"Wrote {q_p}: {len(shards)} shards ({manifest['n_contam_shards']} contam + {manifest['n_clean_shards']} clean), "
        f"est ~{est_total:,} docs!",
        flush=True,
    )
    return q_p


def init_sqlite(work_dir: Path, q_p: Path) -> Path:
    db_p = work_dir / "state.sqlite"
    manifest = json.loads(q_p.read_text())
    conn = sqlite3.connect(str(db_p), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS shards (
            shard_id INTEGER PRIMARY KEY,
            rung TEXT NOT NULL,
            split TEXT NOT NULL,
            crawl TEXT NOT NULL,
            hf_paths_json TEXT NOT NULL,
            est_rows INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            owner TEXT,
            leased_at REAL,
            heartbeat_at REAL,
            finished_at REAL,
            actual_rows INTEGER,
            elapsed_s REAL,
            docs_per_s REAL,
            vec_bytes INTEGER,
            meta_bytes INTEGER,
            vec_sha256 TEXT,
            error_msg TEXT
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            hardware TEXT,
            started_at REAL NOT NULL,
            ended_at REAL,
            shards_done INTEGER DEFAULT 0,
            docs_done INTEGER DEFAULT 0,
            cus_spent REAL DEFAULT 0.0,
            note TEXT
        );
        """
    )
    inserted = 0
    for s in manifest["shards"]:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO shards(shard_id, rung, split, crawl, hf_paths_json, est_rows)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (s["shard_id"], s["rung"], s["split"], s["crawl"], json.dumps(s["hf_paths"]), s["est_rows"]),
        )
        inserted += cur.rowcount
    conn.commit()
    conn.close()
    print(f"SQLite state ready at {db_p} (inserted={inserted}, total={len(manifest['shards'])})", flush=True)
    return db_p


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", type=Path, default=Path("/data/atlantic-cc/rung_a1"))
    ap.add_argument("--rounds", type=int, default=1, help="1 = ~100M clean + 1.35M contam (Rung A1)")
    args = ap.parse_args()

    args.work_dir.mkdir(parents=True, exist_ok=True)
    (args.work_dir / "shards").mkdir(exist_ok=True)
    (args.work_dir / "logs").mkdir(exist_ok=True)

    build_encoder_lock_and_parity(args.work_dir)
    q_p = build_queue(args.work_dir, rounds=args.rounds)
    init_sqlite(args.work_dir, q_p)


if __name__ == "__main__":
    main()
