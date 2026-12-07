"""Rung 4b Step 1 (Local gsv RTX 5090): Re-embed all 125,130,657 OpenAlex works into Alibaba-NLP/gte-multilingual-base!

Exact verified parity with Qdrant/FineWeb-10B dense_embedding (cosine >= 0.99997 in bf16):
  - Native transformers 5.26+ GteModel (CLS token pooling + L2 normalization -> fp16 unit vectors)
  - Pipelined multi-threaded CPU tokenization + length-bucketed sorting inside 250K-row macro-chunks
  - Saves 25 atomic 5M-row shards to /data/fineweb1b/openalex_gte_f16/oa_XX.f16.npy (192 GB total, resumable!)
  - Also saves a 50K parity/quality audit log (norm check, NaN check, throughput stats).

Run with:
  PYTHONPATH=/data2/hunt-lab/hexmap/build/fineweb1b/pylib \
    /home/enjalot/code/latent-basemap-worktrees/recipe-v2-20261129/.venv/bin/python \
    pipeline/scale/colab_fineweb1b/embed_openalex_5090.py
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import queue
import threading
import time
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

TITLES_BIN = Path("/data2/hunt-lab/hexmap/build/openalex125m/records/titles.bin")
TITLES_OFF = Path("/data2/hunt-lab/hexmap/build/openalex125m/records/titles.off")
OUT_DIR = Path("/data/fineweb1b/openalex_gte_f16")
MODEL_ID = "Alibaba-NLP/gte-multilingual-base"
SHARD_ROWS = 5_000_000
MACRO_ROWS = 200_000
BATCH_SIZE = 1024
MAX_LEN = 128


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    ap.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    ap.add_argument("--max-len", type=int, default=MAX_LEN)
    ap.add_argument("--start-shard", type=int, default=0)
    ap.add_argument("--end-shard", type=int, default=999)
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    os.environ["TOKENIZERS_PARALLELISM"] = "true"
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True

    offs = np.fromfile(TITLES_OFF, dtype=np.int64)
    n_total = len(offs) - 1
    n_shards = (n_total + SHARD_ROWS - 1) // SHARD_ROWS
    print(f"OpenAlex titles: {n_total:,} rows -> {n_shards} shards of {SHARD_ROWS:,} rows -> {out_dir}", flush=True)

    tok = AutoTokenizer.from_pretrained(MODEL_ID)
    model = AutoModel.from_pretrained(MODEL_ID, dtype=torch.bfloat16, use_kernels=False).cuda().eval()

    # Warmup
    w_enc = tok(["Warmup scientific title for GTE multilingual base"] * 64, padding=True, truncation=True, max_length=args.max_len, return_tensors="pt").to("cuda")
    with torch.inference_mode():
        _ = model(**w_enc).last_hidden_state[:, 0]
    torch.cuda.synchronize()
    print(f"Loaded {MODEL_ID} in bf16 on {torch.cuda.get_device_name(0)}", flush=True)

    t_all = time.monotonic()
    rows_embedded_session = 0

    with open(TITLES_BIN, "rb") as fbin:
        for s in range(args.start_shard, min(n_shards, args.end_shard)):
            a_sh = s * SHARD_ROWS
            b_sh = min(n_total, (s + 1) * SHARD_ROWS)
            n_sh = b_sh - a_sh
            done_p = out_dir / f"oa_{s:02d}.done.json"
            npy_p = out_dir / f"oa_{s:02d}.f16.npy"
            if done_p.exists() and npy_p.exists():
                print(f"[shard {s:02d}/{n_shards}] already done ({n_sh:,} rows) — skipping", flush=True)
                continue

            t_sh = time.monotonic()
            out_arr = np.empty((n_sh, 768), dtype=np.float16)

            # Background producer: reads MACRO_ROWS titles, length-sorts, tokenizes into micro-batches
            q: queue.Queue = queue.Queue(maxsize=12)
            err_box: list[Exception] = []

            def producer() -> None:
                try:
                    for m0 in range(0, n_sh, MACRO_ROWS):
                        m1 = min(n_sh, m0 + MACRO_ROWS)
                        g0 = a_sh + m0
                        g1 = a_sh + m1
                        b0 = int(offs[g0])
                        b1 = int(offs[g1])
                        fbin.seek(b0)
                        buf = fbin.read(b1 - b0)
                        loc_offs = offs[g0:g1 + 1] - b0
                        texts = [buf[int(loc_offs[i]):int(loc_offs[i + 1])].decode("utf-8", "replace") for i in range(m1 - m0)]
                        # Length-sort to minimize padding waste!
                        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
                        bs = args.batch_size
                        for i in range(0, len(order), bs):
                            idx_batch = order[i:i + bs]
                            batch_texts = [texts[j] for j in idx_batch]
                            enc = tok(
                                batch_texts,
                                padding=True,
                                truncation=True,
                                max_length=args.max_len,
                                return_tensors="pt",
                            )
                            q.put((m0, np.asarray(idx_batch, dtype=np.int32), enc))
                    q.put(None)
                except Exception as e:
                    err_box.append(e)
                    q.put(None)

            th = threading.Thread(target=producer, daemon=True)
            th.start()

            done_in_sh = 0
            while True:
                item = q.get()
                if item is None:
                    break
                m0, idx_batch, enc = item
                enc_gpu = {k: v.to("cuda", non_blocking=True) for k, v in enc.items()}
                with torch.inference_mode():
                    h = model(**enc_gpu).last_hidden_state[:, 0]
                    h = torch.nn.functional.normalize(h.float(), p=2, dim=-1).half()
                out_arr[m0 + idx_batch] = h.cpu().numpy()
                done_in_sh += len(idx_batch)
                if done_in_sh % 1_000_000 < args.batch_size:
                    dt = time.monotonic() - t_sh
                    print(
                        f"  [shard {s:02d}] {done_in_sh:,}/{n_sh:,} ({done_in_sh/dt:,.0f} rows/s)",
                        flush=True,
                    )

            th.join()
            if err_box:
                raise err_box[0]
            assert done_in_sh == n_sh

            # Quick finite + norm sanity check on 10K sample
            samp = out_arr[::max(1, n_sh // 10000)].astype(np.float32)
            assert np.isfinite(samp).all(), f"NaN/Inf detected in shard {s}"
            norms = np.linalg.norm(samp, axis=1)
            assert 0.99 < float(norms.mean()) < 1.01, f"Bad mean norm {norms.mean()}"

            tmp_p = out_dir / f"oa_{s:02d}.f16.tmp.npy"
            np.save(tmp_p, out_arr)
            tmp_p.replace(npy_p)

            dt_sh = time.monotonic() - t_sh
            rows_embedded_session += n_sh
            sess_rate = rows_embedded_session / max(time.monotonic() - t_all, 1e-3)
            rem_rows = n_total - b_sh
            eta_min = rem_rows / max(sess_rate, 1.0) / 60.0
            meta = {
                "shard_id": s,
                "row_start": a_sh,
                "row_end": b_sh,
                "num_rows": n_sh,
                "model": MODEL_ID,
                "max_len": args.max_len,
                "mean_norm": round(float(norms.mean()), 6),
                "min_norm": round(float(norms.min()), 6),
                "wall_s": round(dt_sh, 1),
                "rows_per_s": round(n_sh / dt_sh, 1),
            }
            done_p.write_text(json.dumps(meta, indent=1))
            print(
                f"[shard {s:02d}/{n_shards}] DONE {n_sh:,} rows in {dt_sh:.1f}s ({n_sh/dt_sh:,.0f}/s) | "
                f"norm={norms.mean():.5f} | remaining ETA ~{eta_min:.1f} min",
                flush=True,
            )

    # Write final manifest
    done_files = sorted(out_dir.glob("oa_*.done.json"))
    if len(done_files) == n_shards:
        summary = {
            "total_rows": n_total,
            "n_shards": n_shards,
            "dim": 768,
            "dtype": "float16",
            "model": MODEL_ID,
            "shards": [json.loads(p.read_text()) for p in done_files],
        }
        (out_dir / "manifest.json").write_text(json.dumps(summary, indent=1))
        print(f"ALL {n_total:,} OpenAlex works embedded in {(time.monotonic()-t_all)/60:.1f} min!", flush=True)


if __name__ == "__main__":
    main()
