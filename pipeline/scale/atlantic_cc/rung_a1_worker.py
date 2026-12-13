"""Portable Atlantic-CC Rung A1 GPU Embedding Worker (runs identically on gsv RTX 5090 & Colab A100/L4!).

Key properties:
  - Locked encoder parity: reads `encoder_lock.json` + `parity_ref_64.npz`, pins `rope_theta = 250000.0` in fp32,
    and HARD-ASSERTS median cos >= 0.999 and min cos >= 0.995 on the compiled model BEFORE touching any shard!
  - Static-bucket `torch.compile(mode="default", dynamic=False)` BF16 with fixed padded shapes `(bs, 64/128/192/256)`:
    only 4 compiled graphs ever -> zero recompilation stalls, ~2,966 docs/s on RTX 5090 / ~2,832 docs/s on Colab A100!
  - Async producer thread reads Parquet row groups, extracts clean Atlantic-CC metadata, and packs fixed-shape
    tokenized batches while the GPU embeds the previous macro-chunk (`queue.Queue(maxsize=2)`).
  - Quantizes L2-normalized 768d vectors to `row_sym_int8_f16scale` directly on GPU (`vec_i8.bin` + `vec_scale.f16`),
    streaming SHA-256 on write, with atomic `.tmp -> shard_NNNNNN` directory commit!
  - Graceful pause & resume:
      * Checks `<work_dir>/PAUSE` sentinel before claiming each shard.
      * First SIGTERM/SIGINT finishes the current ~2 min shard cleanly and commits it before exiting (zero lost work!).
      * Second SIGTERM/SIGINT aborts immediately and cleans `.tmp` cleanly.
  - Two run modes:
      * `--mode local` : claims pending/expired shards atomically from `<work_dir>/state.sqlite` (with heartbeat thread).
      * `--mode colab` : stateless GPU worker on Colab; either processes `--shard-ids 258,257,...` OR runs a warm
                         persistent `--inbox-dir` loop so `torch.compile` runs ONCE per Colab session while `gsv`
                         downloads & verifies completed shards in parallel!
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import queue
import re
import shutil
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
from huggingface_hub import HfFileSystem

H1_RE = re.compile(r"^\s*#{1,2}\s+(.{3,160})$", re.MULTILINE)
YEAR_RE = re.compile(r"(20\d{2})")
WS_RE = re.compile(r"\s+")

STOP_REQUESTED = False
STOP_COUNT = 0


def _sig_handler(signum, _frame):
    global STOP_REQUESTED, STOP_COUNT
    STOP_COUNT += 1
    STOP_REQUESTED = True
    if STOP_COUNT == 1:
        print(
            f"\n[signal {signum}] Graceful pause requested: finishing current shard cleanly and committing before exit "
            f"(send signal again to abort immediately).",
            flush=True,
        )
    else:
        print(f"\n[signal {signum}] Immediate abort requested!", flush=True)
        raise KeyboardInterrupt("Immediate abort requested")


def extract_domain_section(url: str) -> tuple[str, str]:
    try:
        u = urllib.parse.urlsplit(url or "")
        host = (u.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        parts = [p for p in (u.path or "").split("/") if p]
        sec = parts[0].lower()[:32] if parts else ""
        return host[:120], sec
    except Exception:
        return "", ""


def extract_h1_and_snippet(text: str) -> tuple[str, str]:
    t = (text or "").strip()
    m = H1_RE.search(t[:1200])
    if m:
        h1 = WS_RE.sub(" ", m.group(1)).strip()
    else:
        first_line = t.split("\n", 1)[0].strip()
        h1 = WS_RE.sub(" ", first_line)
    snip = WS_RE.sub(" ", t[:400]).strip()
    return h1[:160], snip[:240]


def load_locked_encoder(lock: dict[str, Any], use_compile: bool = True, token_budget: int = 131072):
    """Load exact pinned model + rope_theta, optionally static-compile for fixed bucket shapes."""
    from transformers import AutoModel, AutoTokenizer

    model_id = lock["model_id"]
    rev = lock["revision"]
    rope_theta = float(lock["rope_theta"])
    buckets = [int(b) for b in lock["buckets"]]

    tok = AutoTokenizer.from_pretrained(model_id, revision=rev)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    mdl = AutoModel.from_pretrained(model_id, revision=rev, dtype=torch.bfloat16).to("cuda").eval()
    hd = mdl.config.hidden_size // mdl.config.num_attention_heads
    inv = 1.0 / (rope_theta ** (torch.arange(0, hd, 2, dtype=torch.float32) / hd))
    mdl.rotary_emb.inv_freq = inv.to("cuda")

    bucket_bs = {hi: max(1, min(512, token_budget // hi)) for hi in buckets}
    # Ensure bs is multiple of 8 for Tensor Core alignment
    bucket_bs = {hi: max(8, (bs // 8) * 8) for hi, bs in bucket_bs.items()}

    if use_compile:
        print(f"Compiling static BF16 graphs for shapes {[(bucket_bs[h], h) for h in buckets]}...", flush=True)
        t0 = time.monotonic()
        run_mdl = torch.compile(mdl, mode="default", dynamic=False)
        pad_id = tok.pad_token_id if tok.pad_token_id is not None else 0
        with torch.inference_mode():
            for hi in buckets:
                bs = bucket_bs[hi]
                dummy_ids = torch.full((bs, hi), pad_id, dtype=torch.int64, device="cuda")
                dummy_msk = torch.ones((bs, hi), dtype=torch.int64, device="cuda")
                _ = run_mdl(input_ids=dummy_ids, attention_mask=dummy_msk).last_hidden_state
        torch.cuda.synchronize()
        print(f"Static torch.compile warmup done in {time.monotonic() - t0:.1f}s", flush=True)
    else:
        run_mdl = mdl

    return tok, mdl, run_mdl, bucket_bs


def gpu_embed_and_quantize_batch(
    run_mdl,
    inp_cpu: torch.Tensor,
    msk_cpu: torch.Tensor,
    real_n: int,
    pooling: str,
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    """Run one fixed-shape batch on GPU and return (int8 [real_n, D], f16_scale [real_n], optional f32)."""
    inp = inp_cpu.to("cuda", non_blocking=True)
    msk = msk_cpu.to("cuda", non_blocking=True)
    with torch.inference_mode():
        h = run_mdl(input_ids=inp, attention_mask=msk).last_hidden_state
        h = h[:real_n]
        m = msk[:real_n]
        if pooling == "lasttoken":
            idx = (m.sum(dim=1) - 1).clamp_min(0)
            v = h[torch.arange(real_n, device=h.device), idx, :].float()
        elif pooling == "cls":
            v = h[:, 0, :].float()
        else:
            mf = m.unsqueeze(-1).float()
            v = (h.float() * mf).sum(dim=1) / mf.sum(dim=1).clamp_min(1.0)
        v = torch.nn.functional.normalize(v, dim=1)
        vmax = v.abs().amax(dim=1)
        scale_f16 = (vmax / 127.0).clamp_min(1e-8).to(torch.float16)
        scale_f32 = scale_f16.float().unsqueeze(1)
        q = torch.clamp(torch.round(v / scale_f32), -127.0, 127.0).to(torch.int8)
        q_np = q.cpu().numpy()
        s_np = scale_f16.cpu().numpy()
    return q_np, s_np, None


def verify_parity(tok, run_mdl, lock: dict[str, Any], parity_path: Path, bucket_bs: dict[int, int]) -> dict[str, float]:
    """Hard parity gate against frozen 64-doc reference vectors using the EXACT compiled inference path."""
    data = np.load(parity_path, allow_pickle=True)
    raw_texts = [str(x) for x in data["texts"].tolist()]
    ref_f32 = data["vecs_f32"].astype(np.float32)

    prefix = lock["prefix"]
    max_tok = int(lock["max_tokens"])
    char_cap = int(lock["char_cap"])
    pooling = lock["pooling"]
    pad_id = tok.pad_token_id if tok.pad_token_id is not None else 0

    proc = [prefix + t[:char_cap] for t in raw_texts]
    enc = tok(proc, padding=False, truncation=True, max_length=max_tok)
    ids_list = enc["input_ids"]

    # Pad into the max_tokens static bucket so we test the EXACT compiled graph!
    bs = bucket_bs[max_tok]
    n = len(ids_list)
    assert n <= bs, f"Parity ref {n} > bucket bs {bs}"
    inp = np.full((bs, max_tok), pad_id, dtype=np.int64)
    msk = np.zeros((bs, max_tok), dtype=np.int64)
    for r_i, seq in enumerate(ids_list):
        L = len(seq)
        inp[r_i, :L] = seq
        msk[r_i, :L] = 1
    # Dummy valid mask for padded tail rows so lasttoken index doesn't underflow inside graph
    msk[n:, 0] = 1

    q_np, s_np, _ = gpu_embed_and_quantize_batch(
        run_mdl, torch.from_numpy(inp), torch.from_numpy(msk), n, pooling
    )
    deq = q_np.astype(np.float32) * s_np.astype(np.float32)[:, None]
    deq /= np.maximum(np.linalg.norm(deq, axis=1, keepdims=True), 1e-12)
    cos = (deq * ref_f32).sum(axis=1)
    med = float(np.median(cos))
    mn = float(cos.min())
    stats = {"median_cos": round(med, 6), "min_cos": round(mn, 6)}
    print(f"[parity gate] 64-doc compiled int8 vs ref: med={med:.6f} min={mn:.6f}", flush=True)
    if med < float(lock["parity_min_median_cos"]) or mn < float(lock["parity_min_worst_cos"]):
        raise RuntimeError(f"PARITY GATE FAILED: {stats} vs lock thresholds {lock}")
    return stats


def pack_chunk_fixed_buckets(
    tok,
    texts: list[str],
    prefix: str,
    char_cap: int,
    max_tokens: int,
    buckets: list[int],
    bucket_bs: dict[int, int],
) -> list[tuple[torch.Tensor, torch.Tensor, np.ndarray, int]]:
    """Tokenize a macro-chunk (~40K docs) into EXACT fixed-shape `(bs, hi)` padded batches."""
    proc = [(prefix + (t or "")[:char_cap]) if prefix else (t or "")[:char_cap] for t in texts]
    enc = tok(proc, padding=False, truncation=True, max_length=max_tokens)
    ids_list = enc["input_ids"]
    lens = np.array([len(x) for x in ids_list], dtype=np.int32)
    pad_id = tok.pad_token_id if tok.pad_token_id is not None else 0

    batches = []
    edges = [0] + sorted(buckets)
    for bi, hi in enumerate(sorted(buckets)):
        lo = edges[bi]
        if bi == 0:
            idxs = np.flatnonzero(lens <= hi)
        else:
            idxs = np.flatnonzero((lens > lo) & (lens <= hi))
        if len(idxs) == 0:
            continue
        bs = bucket_bs[hi]
        for a in range(0, len(idxs), bs):
            sub = idxs[a : a + bs]
            real_n = len(sub)
            inp = np.full((bs, hi), pad_id, dtype=np.int64)
            msk = np.zeros((bs, hi), dtype=np.int64)
            for r_i, doc_i in enumerate(sub.tolist()):
                seq = ids_list[doc_i]
                L = len(seq)
                if L > 0:
                    inp[r_i, :L] = seq
                    msk[r_i, :L] = 1
                else:
                    msk[r_i, 0] = 1
            if real_n < bs:
                msk[real_n:, 0] = 1
            batches.append((torch.from_numpy(inp), torch.from_numpy(msk), sub, real_n))
    return batches


META_SCHEMA = pa.schema([
    ("record_id", pa.string()),
    ("url", pa.string()),
    ("domain", pa.string()),
    ("url_section", pa.string()),
    ("crawl", pa.string()),
    ("year", pa.int16()),
    ("h1", pa.string()),
    ("snippet", pa.string()),
    ("fasttext_score", pa.float32()),
    ("pooled_prob", pa.float32()),
    ("modernbert_prob", pa.float32()),
    ("exact_copies", pa.int64()),
    ("fuzzy_cluster_size", pa.int64()),
    ("decon_matches", pa.string()),
    ("is_contaminated", pa.bool_()),
])


def _open_hf_parquet_with_retry(fs: HfFileSystem, hf_path: str, scratch_dir: Path, max_retries: int = 5) -> Path:
    """Download one HF Parquet file into local scratch with exponential backoff retry."""
    local_p = scratch_dir / Path(hf_path).name
    for attempt in range(max_retries):
        try:
            tmp_p = scratch_dir / f".dl_{os.getpid()}_{Path(hf_path).name}"
            if tmp_p.exists():
                tmp_p.unlink()
            fs.get_file(hf_path, str(tmp_p))
            os.replace(tmp_p, local_p)
            return local_p
        except Exception as e:
            wait_s = min(60, 5 * (2 ** attempt))
            print(f"  [retry {attempt + 1}/{max_retries}] HF download failed for {hf_path}: {e}; sleeping {wait_s}s", flush=True)
            if attempt == max_retries - 1:
                raise
            time.sleep(wait_s)
    raise RuntimeError("unreachable")


def resolve_shard_target_dir(out_shards_dir: Path, sid: int, archive_dir: Path | None, min_free_gb: float = 150.0) -> tuple[Path, Path | None]:
    """Return (actual_final_dir, symlink_path_or_None).

    Keeps Rung A1 (shard_id < 259) on fast local NVMe while automatically routing Rung A2/A3 (shard_id >= 259)
    or low-space overflow onto `archive_dir` with a transparent symlink in `out_shards_dir/shard_NNNNNN`.
    """
    link_p = out_shards_dir / f"shard_{sid:06d}"
    if archive_dir is not None:
        free_gb = shutil.disk_usage(out_shards_dir).free / 1e9
        if sid >= 259 or free_gb < min_free_gb:
            archive_dir.mkdir(parents=True, exist_ok=True)
            return archive_dir / f"shard_{sid:06d}", link_p
    return link_p, None


def process_shard(
    shard: dict[str, Any],
    tok,
    run_mdl,
    lock: dict[str, Any],
    bucket_bs: dict[int, int],
    out_shards_dir: Path,
    scratch_dir: Path,
    chunk_rows: int = 40_000,
    heartbeat_cb=None,
    archive_dir: Path | None = None,
) -> dict[str, Any]:
    """Stream-download, embed, quantize, and atomically commit ONE shard (`~400K` clean or `~135K` contam)."""
    sid = int(shard["shard_id"])
    split = shard["split"]
    is_contam = split == "contaminated"
    hf_paths: list[str] = shard["hf_paths"]
    dim = int(lock["dim"])
    prefix = lock["prefix"]
    char_cap = int(lock["char_cap"])
    max_tokens = int(lock["max_tokens"])
    buckets = [int(b) for b in lock["buckets"]]
    pooling = lock["pooling"]

    link_dir = out_shards_dir / f"shard_{sid:06d}"
    if (link_dir / "manifest.json").exists():
        m = json.loads((link_dir / "manifest.json").read_text())
        print(f"[shard {sid:06d}] Already committed on disk ({m['rows']:,} rows) — skipping!", flush=True)
        return m

    final_dir, symlink_target = resolve_shard_target_dir(out_shards_dir, sid, archive_dir)
    if (final_dir / "manifest.json").exists():
        if symlink_target is not None and not symlink_target.exists() and not symlink_target.is_symlink():
            os.symlink(final_dir, symlink_target)
        m = json.loads((final_dir / "manifest.json").read_text())
        print(f"[shard {sid:06d}] Already committed in archive ({m['rows']:,} rows) — skipping!", flush=True)
        return m

    tmp_dir = final_dir.parent / f".tmp_shard_{sid:06d}_{os.getpid()}"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    shard_scratch = scratch_dir / f"s_{sid:06d}_{os.getpid()}"
    shard_scratch.mkdir(parents=True, exist_ok=True)

    t0 = time.monotonic()
    vec_p = tmp_dir / "vec_i8.bin"
    scale_p = tmp_dir / "vec_scale.f16"
    meta_p = tmp_dir / "meta.parquet"

    sha_vec = hashlib.sha256()
    total_rows = 0
    t_dl_s = 0.0
    t_gpu_s = 0.0

    # Background producer reads row groups -> extracts metadata + packs fixed-bucket batches
    q_chunks: queue.Queue = queue.Queue(maxsize=2)
    prod_err: list[BaseException] = []

    def producer():
        nonlocal t_dl_s
        try:
            fs = HfFileSystem()
            buf_texts: list[str] = []
            buf_cols: dict[str, list] = {f.name: [] for f in META_SCHEMA}

            def flush_buf():
                if not buf_texts:
                    return
                texts_local = list(buf_texts)
                cols_local = {k: list(v) for k, v in buf_cols.items()}
                buf_texts.clear()
                for v in buf_cols.values():
                    v.clear()
                batches = pack_chunk_fixed_buckets(
                    tok, texts_local, prefix, char_cap, max_tokens, buckets, bucket_bs
                )
                pa_tbl = pa.table(cols_local, schema=META_SCHEMA)
                q_chunks.put((len(texts_local), batches, pa_tbl))

            for hp in hf_paths:
                # Extract crawl name from HF path
                crawl_name = ""
                for seg in hp.split("/"):
                    if seg.startswith("crawl="):
                        crawl_name = seg.split("=", 1)[1]
                        break
                ym = YEAR_RE.search(crawl_name)
                yr = int(ym.group(1)) if ym else 2020

                td0 = time.monotonic()
                lp = _open_hf_parquet_with_retry(fs, hp, shard_scratch)
                t_dl_s += time.monotonic() - td0

                try:
                    pf = pq.ParquetFile(lp)
                    want_cols = [
                        c for c in [
                            "record_id", "url", "text", "fasttext_score", "pooled_prob",
                            "modernbert_prob", "exact_copies", "fuzzy_cluster_size", "decon_matches",
                        ] if c in pf.schema_arrow.names
                    ]
                    for rg in range(pf.num_row_groups):
                        tbl = pf.read_row_group(rg, columns=want_cols)
                        d = tbl.to_pydict()
                        n_rg = len(d["text"])
                        has_dm = "decon_matches" in d
                        for i in range(n_rg):
                            url = d["url"][i] or ""
                            raw_t = d["text"][i] or ""
                            dom, sec = extract_domain_section(url)
                            h1, snip = extract_h1_and_snippet(raw_t)
                            buf_texts.append(raw_t[:char_cap])
                            buf_cols["record_id"].append((d["record_id"][i] or "")[:128])
                            buf_cols["url"].append(url[:500])
                            buf_cols["domain"].append(dom)
                            buf_cols["url_section"].append(sec)
                            buf_cols["crawl"].append(crawl_name)
                            buf_cols["year"].append(yr)
                            buf_cols["h1"].append(h1)
                            buf_cols["snippet"].append(snip)
                            ft = d["fasttext_score"][i]
                            pp = d["pooled_prob"][i]
                            mp = d["modernbert_prob"][i]
                            buf_cols["fasttext_score"].append(float(ft) if ft is not None else float("nan"))
                            buf_cols["pooled_prob"].append(float(pp) if pp is not None else float("nan"))
                            buf_cols["modernbert_prob"].append(float(mp) if mp is not None else float("nan"))
                            buf_cols["exact_copies"].append(int(d["exact_copies"][i] or 1))
                            buf_cols["fuzzy_cluster_size"].append(int(d["fuzzy_cluster_size"][i] or 1))
                            if is_contam and has_dm and d["decon_matches"][i]:
                                dm_str = "|".join(sorted(set(str(x) for x in d["decon_matches"][i])))[:256]
                            else:
                                dm_str = ""
                            buf_cols["decon_matches"].append(dm_str)
                            buf_cols["is_contaminated"].append(is_contam)

                        if len(buf_texts) >= chunk_rows:
                            flush_buf()
                finally:
                    if lp.exists():
                        lp.unlink()

            flush_buf()
        except BaseException as e:
            prod_err.append(e)
        finally:
            q_chunks.put(None)

    t_prod = threading.Thread(target=producer, daemon=True)
    t_prod.start()

    pq_writer = pq.ParquetWriter(meta_p, META_SCHEMA, compression="zstd", compression_level=3)
    try:
        with open(vec_p, "wb") as fv, open(scale_p, "wb") as fs_out:
            while True:
                item = q_chunks.get()
                if item is None:
                    break
                n_chunk, batches, pa_tbl = item
                q_chunk = np.empty((n_chunk, dim), dtype=np.int8)
                s_chunk = np.empty((n_chunk,), dtype=np.float16)

                tg0 = time.monotonic()
                for inp_cpu, msk_cpu, sub, real_n in batches:
                    q_b, s_b, _ = gpu_embed_and_quantize_batch(run_mdl, inp_cpu, msk_cpu, real_n, pooling)
                    q_chunk[sub] = q_b
                    s_chunk[sub] = s_b
                torch.cuda.synchronize()
                t_gpu_s += time.monotonic() - tg0

                raw_v = q_chunk.tobytes()
                sha_vec.update(raw_v)
                fv.write(raw_v)
                fs_out.write(s_chunk.tobytes())
                pq_writer.write_table(pa_tbl)
                total_rows += n_chunk

                del q_chunk, s_chunk, raw_v, batches, pa_tbl
                if heartbeat_cb is not None:
                    heartbeat_cb(total_rows)

            fv.flush()
            os.fsync(fv.fileno())
            fs_out.flush()
            os.fsync(fs_out.fileno())
    except BaseException:
        pq_writer.close()
        shutil.rmtree(tmp_dir, ignore_errors=True)
        shutil.rmtree(shard_scratch, ignore_errors=True)
        raise
    else:
        pq_writer.close()

    t_prod.join()
    shutil.rmtree(shard_scratch, ignore_errors=True)
    if prod_err:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise prod_err[0]

    # Hard verification before atomic directory commit
    vec_bytes = vec_p.stat().st_size
    scale_bytes = scale_p.stat().st_size
    meta_bytes = meta_p.stat().st_size
    assert vec_bytes == total_rows * dim, f"vec_i8.bin size mismatch: {vec_bytes} != {total_rows * dim}"
    assert scale_bytes == total_rows * 2, f"vec_scale.f16 size mismatch: {scale_bytes} != {total_rows * 2}"
    meta_rows = pq.ParquetFile(meta_p).metadata.num_rows
    assert meta_rows == total_rows, f"meta.parquet rows mismatch: {meta_rows} != {total_rows}"

    elapsed_s = time.monotonic() - t0
    dps = total_rows / max(elapsed_s, 1e-6)
    gpu_dps = total_rows / max(t_gpu_s, 1e-6)
    manifest = {
        "shard_id": sid,
        "rung": shard["rung"],
        "split": split,
        "crawl": shard["crawl"],
        "hf_paths": hf_paths,
        "rows": total_rows,
        "dim": dim,
        "quant_spec": lock["quant_spec"],
        "model_id": lock["model_id"],
        "revision": lock["revision"],
        "rope_theta": lock["rope_theta"],
        "vec_bytes": vec_bytes,
        "scale_bytes": scale_bytes,
        "meta_bytes": meta_bytes,
        "vec_sha256": sha_vec.hexdigest(),
        "elapsed_s": round(elapsed_s, 2),
        "dl_s": round(t_dl_s, 2),
        "gpu_s": round(t_gpu_s, 2),
        "e2e_docs_per_s": round(dps, 1),
        "gpu_docs_per_s": round(gpu_dps, 1),
        "gpu_name": torch.cuda.get_device_name(0),
        "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    (tmp_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    os.replace(tmp_dir, final_dir)
    if symlink_target is not None and not symlink_target.exists() and not symlink_target.is_symlink():
        os.symlink(final_dir, symlink_target)
    print(
        f"[shard {sid:06d} | {shard['crawl']}] DONE {total_rows:,} rows in {elapsed_s:.1f}s "
        f"(e2e={dps:,.0f} docs/s, gpu={gpu_dps:,.0f} docs/s, dl={t_dl_s:.1f}s, "
        f"vec={vec_bytes/1e6:.1f}MB, meta={meta_bytes/1e6:.1f}MB)",
        flush=True,
    )
    return manifest


def claim_next_shard(db_path: Path, owner: str, order: str = "asc", lease_ttl_s: float = 1800.0) -> dict[str, Any] | None:
    """Atomically reclaim expired leases and claim the next pending shard."""
    now = time.time()
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE;")
        # Reclaim stale leases
        conn.execute(
            """
            UPDATE shards
            SET status = 'pending', owner = NULL, leased_at = NULL, heartbeat_at = NULL
            WHERE status = 'leased' AND COALESCE(heartbeat_at, leased_at, 0) < ?
            """,
            (now - lease_ttl_s,),
        )
        ord_sql = "ASC" if order == "asc" else "DESC"
        row = conn.execute(
            f"""
            SELECT shard_id, rung, split, crawl, hf_paths_json, est_rows
            FROM shards
            WHERE status = 'pending'
            ORDER BY
                CASE rung WHEN 'A1' THEN 1 WHEN 'A2' THEN 2 WHEN 'A3' THEN 3 ELSE 4 END ASC,
                shard_id {ord_sql}
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            conn.execute("COMMIT;")
            return None
        sid, rung, split, crawl, hf_paths_json, est_rows = row
        conn.execute(
            """
            UPDATE shards
            SET status = 'leased', owner = ?, leased_at = ?, heartbeat_at = ?, error_msg = NULL
            WHERE shard_id = ?
            """,
            (owner, now, now, sid),
        )
        conn.execute("COMMIT;")
        return {
            "shard_id": sid,
            "rung": rung,
            "split": split,
            "crawl": crawl,
            "hf_paths": json.loads(hf_paths_json),
            "est_rows": est_rows,
        }
    except BaseException:
        conn.execute("ROLLBACK;")
        raise
    finally:
        conn.close()


def update_heartbeat(db_path: Path, shard_id: int, owner: str) -> None:
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        conn.execute(
            "UPDATE shards SET heartbeat_at = ? WHERE shard_id = ? AND owner = ? AND status = 'leased'",
            (time.time(), shard_id, owner),
        )
        conn.commit()
    finally:
        conn.close()


def mark_shard_done(db_path: Path, manifest: dict[str, Any], owner: str) -> None:
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        conn.execute(
            """
            UPDATE shards
            SET status = 'done', owner = ?, finished_at = ?, heartbeat_at = ?,
                actual_rows = ?, elapsed_s = ?, docs_per_s = ?,
                vec_bytes = ?, meta_bytes = ?, vec_sha256 = ?, error_msg = NULL
            WHERE shard_id = ?
            """,
            (
                owner, time.time(), time.time(),
                int(manifest["rows"]), float(manifest["elapsed_s"]), float(manifest["e2e_docs_per_s"]),
                int(manifest["vec_bytes"]), int(manifest["meta_bytes"]), manifest["vec_sha256"],
                int(manifest["shard_id"]),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def release_shard(db_path: Path, shard_id: int, owner: str, error_msg: str | None = None, mark_failed: bool = False) -> None:
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        new_st = "failed" if mark_failed else "pending"
        conn.execute(
            """
            UPDATE shards
            SET status = ?, owner = NULL, leased_at = NULL, heartbeat_at = NULL, error_msg = ?
            WHERE shard_id = ? AND owner = ? AND status = 'leased'
            """,
            (new_st, (error_msg or "")[:500] if error_msg else None, shard_id, owner),
        )
        conn.commit()
    finally:
        conn.close()


def run_local_mode(args, tok, run_mdl, lock, bucket_bs) -> None:
    work_dir: Path = args.work_dir
    db_path = work_dir / "state.sqlite"
    shards_dir = work_dir / "shards"
    pause_flag = work_dir / "PAUSE"
    scratch_dir = Path(args.scratch_dir)
    scratch_dir.mkdir(parents=True, exist_ok=True)

    run_id = f"{args.owner}_{int(time.time())}"
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.execute(
        "INSERT INTO runs(run_id, owner, hardware, started_at, note) VALUES (?, ?, ?, ?, ?)",
        (run_id, args.owner, torch.cuda.get_device_name(0), time.time(), f"order={args.order}"),
    )
    conn.commit()
    conn.close()

    done_count = 0
    done_docs = 0
    try:
        while not STOP_REQUESTED:
            if pause_flag.exists():
                print(f"[pause] Found {pause_flag} — pausing cleanly!", flush=True)
                break
            if args.max_shards > 0 and done_count >= args.max_shards:
                print(f"[limit] Reached --max-shards={args.max_shards} — stopping cleanly!", flush=True)
                break

            shard = claim_next_shard(db_path, args.owner, order=args.order)
            if shard is None:
                print("[queue] No pending shards left — all done!", flush=True)
                break

            sid = int(shard["shard_id"])
            hb_stop = threading.Event()

            def _hb_loop():
                while not hb_stop.wait(15.0):
                    try:
                        update_heartbeat(db_path, sid, args.owner)
                    except Exception:
                        pass

            hb_t = threading.Thread(target=_hb_loop, daemon=True)
            hb_t.start()
            try:
                manifest = process_shard(
                    shard, tok, run_mdl, lock, bucket_bs, shards_dir, scratch_dir,
                    chunk_rows=args.chunk_rows,
                    archive_dir=args.archive_dir,
                )
                mark_shard_done(db_path, manifest, args.owner)
                done_count += 1
                done_docs += int(manifest["rows"])
            except KeyboardInterrupt:
                release_shard(db_path, sid, args.owner, error_msg="interrupted")
                raise
            except Exception as e:
                print(f"[shard {sid:06d}] ERROR: {e}", flush=True)
                release_shard(db_path, sid, args.owner, error_msg=str(e), mark_failed=False)
                time.sleep(10.0)
            finally:
                hb_stop.set()
                hb_t.join(timeout=2.0)
    finally:
        conn = sqlite3.connect(str(db_path), timeout=30.0)
        conn.execute(
            "UPDATE runs SET ended_at = ?, shards_done = ?, docs_done = ? WHERE run_id = ?",
            (time.time(), done_count, done_docs, run_id),
        )
        conn.commit()
        conn.close()
        print(f"[worker exit] completed {done_count} shards ({done_docs:,} docs) in this session.", flush=True)


def run_colab_mode(args, tok, run_mdl, lock, bucket_bs) -> None:
    """Stateless Colab mode: process explicit --shard-ids OR watch --inbox-dir for warm-GPU commands."""
    manifest_all = json.loads(Path(args.manifest).read_text())
    by_id = {int(s["shard_id"]): s for s in manifest_all["shards"]}
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    scratch_dir = Path(args.scratch_dir)
    scratch_dir.mkdir(parents=True, exist_ok=True)

    if args.shard_ids:
        sids = [int(x.strip()) for x in args.shard_ids.split(",") if x.strip()]
        for sid in sids:
            if STOP_REQUESTED:
                break
            m = process_shard(
                by_id[sid], tok, run_mdl, lock, bucket_bs, out_dir, scratch_dir,
                chunk_rows=args.chunk_rows,
            )
            (out_dir / f"shard_{sid:06d}.ready").write_text(json.dumps(m) + "\n")
        return

    if args.inbox_dir:
        inbox = Path(args.inbox_dir)
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "WORKER_READY").write_text(
            json.dumps({"gpu": torch.cuda.get_device_name(0), "pid": os.getpid(), "ts": time.time()}) + "\n"
        )
        print(f"[colab warm worker] Ready and watching {inbox} ...", flush=True)
        while not STOP_REQUESTED:
            if (inbox / "STOP").exists():
                print("[colab warm worker] Received STOP sentinel — exiting cleanly.", flush=True)
                break
            reqs = sorted(inbox.glob("*.req"))
            if not reqs:
                time.sleep(1.0)
                continue
            req = reqs[0]
            sid = int(req.stem)
            req.unlink(missing_ok=True)
            try:
                m = process_shard(
                    by_id[sid], tok, run_mdl, lock, bucket_bs, out_dir, scratch_dir,
                    chunk_rows=args.chunk_rows,
                )
                (out_dir / f"shard_{sid:06d}.ready").write_text(json.dumps(m) + "\n")
            except Exception as e:
                (out_dir / f"shard_{sid:06d}.err").write_text(str(e) + "\n")
                print(f"[colab warm worker] shard {sid:06d} ERROR: {e}", flush=True)
        return

    raise ValueError("In --mode colab, specify either --shard-ids or --inbox-dir")


def main() -> None:
    signal.signal(signal.SIGTERM, _sig_handler)
    signal.signal(signal.SIGINT, _sig_handler)

    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["local", "colab"], default="local")
    ap.add_argument("--work-dir", type=Path, default=Path("/data/atlantic-cc/rung_a1"))
    ap.add_argument("--owner", type=str, default="gsv-5090")
    ap.add_argument("--order", choices=["asc", "desc"], default="asc")
    ap.add_argument("--max-shards", type=int, default=0, help="0 = run until queue empty or paused")
    ap.add_argument("--chunk-rows", type=int, default=40_000)
    ap.add_argument("--token-budget", type=int, default=131072)
    ap.add_argument("--no-compile", action="store_true")
    ap.add_argument("--scratch-dir", type=str, default="/tmp/atlantic_a1_scratch")
    ap.add_argument("--archive-dir", type=Path, default=Path("/archive/datasets/atlantic-cc-v1/shards"))
    # Colab mode args
    ap.add_argument("--manifest", type=Path, default=None)
    ap.add_argument("--lock", type=Path, default=None)
    ap.add_argument("--parity", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--shard-ids", type=str, default="")
    ap.add_argument("--inbox-dir", type=Path, default=None)
    args = ap.parse_args()

    os.environ.setdefault("TOKENIZERS_PARALLELISM", "true")
    torch.backends.cuda.matmul.allow_tf32 = True

    lock_p = args.lock or (args.work_dir / "encoder_lock.json")
    par_p = args.parity or (args.work_dir / "parity_ref_64.npz")
    lock = json.loads(lock_p.read_text())

    print(
        f"=== Atlantic-CC Rung A1 Worker (mode={args.mode}, owner={args.owner}, gpu={torch.cuda.get_device_name(0)}) ===",
        flush=True,
    )
    tok, mdl, run_mdl, bucket_bs = load_locked_encoder(
        lock, use_compile=(not args.no_compile), token_budget=args.token_budget
    )
    verify_parity(tok, run_mdl, lock, par_p, bucket_bs)

    if args.mode == "local":
        run_local_mode(args, tok, run_mdl, lock, bucket_bs)
    else:
        run_colab_mode(args, tok, run_mdl, lock, bucket_bs)


if __name__ == "__main__":
    main()
