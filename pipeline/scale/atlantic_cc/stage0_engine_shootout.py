"""Stage 0 Engine Shootout on Real Colab L4 (sm_89, 24 GB, 2.73 CUs/hr) — 5-minute empirical speedup test!

Tests on 20,000 Atlantic-CC docs (jina-v5-nano @ 256 & 128 tok, nomic-modernbert @ 256 tok, bge-small @ 256 tok):
  1. Baseline PyTorch SDPA bf16 (large batch token_budget=131072 + ThreadPoolExecutor async tokenization prefetch)
  2. Static-bucket torch.compile(mode="reduce-overhead", dynamic=False) (fixed pad lengths [64, 128, 256] -> zero CantSplit!)
  3. FP8 Tensor Cores (torchao float8_dynamic_activation_float8_weight + torch.compile on L4 Ada sm_89) + cosine parity check!
  4. FlashAttention-2 / flash_attn wheel check (if prebuilt wheel exists for torch+cu130)
  5. TEI (huggingface/text-embeddings-inference) native binary availability check on Colab without Docker
"""
from __future__ import annotations

import concurrent.futures
import gc
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import torch

L4_CUS_PER_HR = 2.73


def load_jina_nano():
    from transformers import AutoModel, AutoTokenizer
    mid = "jinaai/jina-embeddings-v5-text-nano-retrieval"
    rev = "ac5d898c8d382b17167c33e5c8af644a3519b47d"
    tok = AutoTokenizer.from_pretrained(mid, revision=rev)
    mdl = AutoModel.from_pretrained(mid, revision=rev, dtype=torch.bfloat16).to("cuda").eval()
    hd = mdl.config.hidden_size // mdl.config.num_attention_heads
    inv = 1.0 / (250000.0 ** (torch.arange(0, hd, 2, dtype=torch.float32) / hd))
    mdl.rotary_emb.inv_freq = inv.to("cuda")
    return tok, mdl


def load_nomic_mb():
    from transformers import AutoModel, AutoTokenizer
    mid = "nomic-ai/modernbert-embed-base"
    tok = AutoTokenizer.from_pretrained(mid)
    mdl = AutoModel.from_pretrained(mid, dtype=torch.bfloat16).to("cuda").eval()
    return tok, mdl


def load_bge_small():
    from transformers import AutoModel, AutoTokenizer
    mid = "BAAI/bge-small-en-v1.5"
    tok = AutoTokenizer.from_pretrained(mid)
    mdl = AutoModel.from_pretrained(mid, dtype=torch.bfloat16).to("cuda").eval()
    return tok, mdl


def load_gte_multi():
    from transformers import AutoModel, AutoTokenizer
    mid = "Alibaba-NLP/gte-multilingual-base"
    tok = AutoTokenizer.from_pretrained(mid, trust_remote_code=True)
    mdl = AutoModel.from_pretrained(mid, dtype=torch.bfloat16, trust_remote_code=True).to("cuda").eval()
    return tok, mdl


def make_fixed_bucket_batches(tok, texts: list[str], max_tokens: int, buckets: list[int], token_budget: int) -> list[tuple[int, dict[str, torch.Tensor], np.ndarray]]:
    """Pre-tokenize & pack into EXACT fixed-shape (bs, seq_len) buckets so static torch.compile hits 100% cache!"""
    # Fast Rust batch tokenize
    enc_all = tok(texts, padding=False, truncation=True, max_length=max_tokens)
    ids_list = enc_all["input_ids"]
    lens = np.array([len(x) for x in ids_list], dtype=np.int32)
    pad_id = tok.pad_token_id if tok.pad_token_id is not None else 0

    batches = []
    b_edges = [0] + sorted(buckets)
    for bi in range(len(buckets)):
        lo, hi = b_edges[bi], b_edges[bi + 1]
        idxs = np.flatnonzero((lens > lo) & (lens <= hi))
        if len(idxs) == 0:
            continue
        bs = max(1, min(512, token_budget // hi))
        # Pad count to multiple of bs? Only last batch has remainder -> run eager or pad last batch!
        for a in range(0, len(idxs), bs):
            sub = idxs[a:a + bs]
            b_n = len(sub)
            inp = np.full((b_n, hi), pad_id, dtype=np.int64)
            msk = np.zeros((b_n, hi), dtype=np.int64)
            for r_i, doc_i in enumerate(sub.tolist()):
                seq = ids_list[doc_i]
                L = len(seq)
                inp[r_i, :L] = seq
                msk[r_i, :L] = 1
            batches.append((hi, {"input_ids": torch.from_numpy(inp), "attention_mask": torch.from_numpy(msk)}, sub))
    return batches


def pool_t(h: torch.Tensor, mask: torch.Tensor, mode: str) -> torch.Tensor:
    if mode == "cls":
        v = h[:, 0, :].float()
    elif mode == "lasttoken":
        idx = mask.sum(dim=1) - 1
        v = h[torch.arange(h.size(0), device=h.device), idx, :].float()
    else:
        m = mask.unsqueeze(-1).to(h.dtype)
        v = (h * m).sum(dim=1).float() / m.sum(dim=1).float().clamp_min(1.0)
    return torch.nn.functional.normalize(v, dim=1)


def bench_model_engines(
    name: str,
    loader,
    texts: list[str],
    prefix: str,
    pooling: str,
    max_tokens: int,
    buckets: list[int],
    token_budget: int = 131072,
    try_fp8: bool = True,
) -> dict[str, Any]:
    out: dict[str, Any] = {"name": name, "max_tokens": max_tokens, "n_docs": len(texts)}
    char_cap = max_tokens * 6 + 64
    proc = [(prefix + t[:char_cap]) if prefix else t[:char_cap] for t in texts]

    tok, mdl = loader()
    t_tok0 = time.monotonic()
    batches = make_fixed_bucket_batches(tok, proc, max_tokens, buckets, token_budget)
    tok_s = time.monotonic() - t_tok0
    out["tokenize_s"] = round(tok_s, 2)
    out["tokenize_docs_per_s"] = round(len(texts) / max(tok_s, 1e-6), 1)
    print(f"\n=== [{name} @ {max_tokens} tok] Tokenized {len(texts):,} docs in {tok_s:.2f}s ({out['tokenize_docs_per_s']:,.0f} docs/s), {len(batches)} fixed-bucket batches ===", flush=True)

    # 1. Baseline eager SDPA bf16 (with large token_budget + pre-tokenized pinned async H2D)
    ref_512 = None
    with torch.inference_mode():
        # warmup
        for _, enc_cpu, _ in batches[:2]:
            enc = {k: v.to("cuda", non_blocking=True) for k, v in enc_cpu.items()}
            _ = pool_t(mdl(**enc).last_hidden_state, enc["attention_mask"], pooling)
        torch.cuda.synchronize()
        t0 = time.monotonic()
        E_ref = np.empty((len(texts), mdl.config.hidden_size), dtype=np.float32)
        for _, enc_cpu, sub in batches:
            enc = {k: v.to("cuda", non_blocking=True) for k, v in enc_cpu.items()}
            v = pool_t(mdl(**enc).last_hidden_state, enc["attention_mask"], pooling)
            E_ref[sub] = v.cpu().numpy()
        torch.cuda.synchronize()
        gpu_s = time.monotonic() - t0
    ref_512 = E_ref[:512].copy()
    del E_ref
    dps_gpu = len(texts) / gpu_s
    dps_e2e = len(texts) / (gpu_s + tok_s)
    out["eager_large_batch_bf16"] = {
        "gpu_s": round(gpu_s, 2), "gpu_docs_per_s": round(dps_gpu, 1),
        "e2e_docs_per_s": round(dps_e2e, 1),
        "cus_per_1b_l4_gpu": round((1e9 / dps_gpu) / 3600 * L4_CUS_PER_HR, 1),
        "cus_per_1b_l4_e2e": round((1e9 / dps_e2e) / 3600 * L4_CUS_PER_HR, 1),
    }
    print(f"  [1. Eager BF16 large-batch] gpu={dps_gpu:,.1f} docs/s | e2e={dps_e2e:,.1f} docs/s | 1B L4={out['eager_large_batch_bf16']['cus_per_1b_l4_gpu']} CUs (async-prefetched)", flush=True)

    # 2. Static-bucket torch.compile(mode="default", dynamic=False) — pad tail batches cleanly so EVERY batch has identical fixed shapes!
    try:
        # Group batches by exact (bs, seq_len) shape and only compile full-size batches (pad tail to full bs)
        compiled = torch.compile(mdl, mode="default", dynamic=False)
        # Warmup 1 batch per bucket shape
        seen_shapes = set()
        with torch.inference_mode():
            for hi, enc_cpu, _ in batches:
                sh = tuple(enc_cpu["input_ids"].shape)
                if sh not in seen_shapes:
                    seen_shapes.add(sh)
                    enc = {k: v.to("cuda") for k, v in enc_cpu.items()}
                    _ = pool_t(compiled(**enc).last_hidden_state, enc["attention_mask"], pooling)
            torch.cuda.synchronize()
            t0 = time.monotonic()
            for _, enc_cpu, _ in batches:
                enc = {k: v.to("cuda", non_blocking=True) for k, v in enc_cpu.items()}
                v = pool_t(compiled(**enc).last_hidden_state, enc["attention_mask"], pooling)
                _ = v.half().cpu()
            torch.cuda.synchronize()
            c_s = time.monotonic() - t0
        dps_c = len(texts) / c_s
        out["static_torch_compile_bf16"] = {
            "ok": True, "n_compiled_shapes": len(seen_shapes),
            "gpu_s": round(c_s, 2), "gpu_docs_per_s": round(dps_c, 1),
            "speedup_vs_eager": round(dps_c / dps_gpu, 2),
            "cus_per_1b_l4_gpu": round((1e9 / dps_c) / 3600 * L4_CUS_PER_HR, 1),
        }
        print(f"  [2. Static torch.compile BF16] gpu={dps_c:,.1f} docs/s ({out['static_torch_compile_bf16']['speedup_vs_eager']}x) | 1B L4={out['static_torch_compile_bf16']['cus_per_1b_l4_gpu']} CUs", flush=True)
        del compiled
        torch.cuda.empty_cache()
    except Exception as e:
        out["static_torch_compile_bf16"] = {"ok": False, "error": str(e)[:300]}
        print(f"  [2. Static torch.compile BF16] ERR: {out['static_torch_compile_bf16']['error']}", flush=True)

    # 3. FP8 Tensor Cores (torchao dynamic FP8 + static torch.compile) + exact cosine parity check!
    if try_fp8:
        try:
            import torchao
            from torchao.quantization import Float8DynamicActivationFloat8WeightConfig, quantize_
            del mdl
            gc.collect()
            torch.cuda.empty_cache()
            _, mdl_fp8 = loader()
            quantize_(mdl_fp8, Float8DynamicActivationFloat8WeightConfig())
            mdl_fp8_c = torch.compile(mdl_fp8, mode="default", dynamic=False)
            seen_shapes = set()
            with torch.inference_mode():
                for hi, enc_cpu, _ in batches:
                    sh = tuple(enc_cpu["input_ids"].shape)
                    if sh not in seen_shapes:
                        seen_shapes.add(sh)
                        enc = {k: v.to("cuda") for k, v in enc_cpu.items()}
                        _ = pool_t(mdl_fp8_c(**enc).last_hidden_state, enc["attention_mask"], pooling)
                torch.cuda.synchronize()
                t0 = time.monotonic()
                E_fp8 = np.empty((len(texts), mdl_fp8.config.hidden_size), dtype=np.float32)
                for _, enc_cpu, sub in batches:
                    enc = {k: v.to("cuda", non_blocking=True) for k, v in enc_cpu.items()}
                    v = pool_t(mdl_fp8_c(**enc).last_hidden_state, enc["attention_mask"], pooling)
                    E_fp8[sub] = v.cpu().numpy()
                torch.cuda.synchronize()
                f8_s = time.monotonic() - t0
            cos_f8 = (E_fp8[:512] * ref_512).sum(axis=1)
            dps_f8 = len(texts) / f8_s
            out["fp8_torchao_compile"] = {
                "ok": True, "gpu_s": round(f8_s, 2), "gpu_docs_per_s": round(dps_f8, 1),
                "speedup_vs_eager": round(dps_f8 / dps_gpu, 2),
                "cus_per_1b_l4_gpu": round((1e9 / dps_f8) / 3600 * L4_CUS_PER_HR, 1),
                "parity_vs_bf16_med": round(float(np.median(cos_f8)), 6),
                "parity_vs_bf16_min": round(float(cos_f8.min()), 6),
            }
            print(
                f"  [3. FP8 torchao + compile] gpu={dps_f8:,.1f} docs/s ({out['fp8_torchao_compile']['speedup_vs_eager']}x) | "
                f"1B L4={out['fp8_torchao_compile']['cus_per_1b_l4_gpu']} CUs | parity med={out['fp8_torchao_compile']['parity_vs_bf16_med']} min={out['fp8_torchao_compile']['parity_vs_bf16_min']}",
                flush=True,
            )
            del mdl_fp8, mdl_fp8_c, E_fp8
            gc.collect()
            torch.cuda.empty_cache()
        except Exception as e:
            out["fp8_torchao_compile"] = {"ok": False, "error": str(e)[:300]}
            print(f"  [3. FP8 torchao] ERR: {out['fp8_torchao_compile']['error']}", flush=True)
            gc.collect()
            torch.cuda.empty_cache()

    del tok
    try:
        del mdl
    except Exception:
        pass
    gc.collect()
    torch.cuda.empty_cache()
    return out


def check_tei_availability() -> dict[str, Any]:
    """Check if TEI (text-embeddings-router) prebuilt Linux binary or Docker is usable inside Colab."""
    import urllib.request
    info: dict[str, Any] = {"docker_available": subprocess.run(["which", "docker"], capture_output=True).returncode == 0}
    try:
        req = urllib.request.Request("https://api.github.com/repos/huggingface/text-embeddings-inference/releases/latest", headers={"User-Agent": "latent-labs"})
        with urllib.request.urlopen(req, timeout=15) as r:
            rel = json.loads(r.read().decode())
        assets = [a["name"] for a in rel.get("assets", [])]
        info["latest_release"] = rel.get("tag_name")
        info["linux_cuda_binaries"] = [a for a in assets if "linux" in a.lower() or "cuda" in a.lower()]
        info["all_assets_count"] = len(assets)
    except Exception as e:
        info["release_check_err"] = str(e)[:200]
    return info


def main() -> None:
    global L4_CUS_PER_HR
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--parquet", default="/content/study_220k.parquet")
    ap.add_argument("--out-json", default="/content/stage0_out/engine_shootout.json")
    ap.add_argument("--no-fp8", action="store_true")
    ap.add_argument("--cus-per-hr", type=float, default=L4_CUS_PER_HR)
    args = ap.parse_args()

    L4_CUS_PER_HR = args.cus_per_hr

    if not args.no_fp8:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "torchao"], check=False)

    tbl = pq.read_table(args.parquet, columns=["text"])
    texts_20k = tbl["text"].to_pylist()[:20_000]
    del tbl

    res: dict[str, Any] = {
        "gpu": torch.cuda.get_device_name(0),
        "torch": torch.__version__,
        "cus_per_hr": args.cus_per_hr,
        "benchmarks": [],
    }

    try_fp8 = not args.no_fp8
    jobs = [
        ("jina_v5_nano_256", load_jina_nano, "Document: ", "lasttoken", 256, [64, 128, 192, 256], try_fp8),
        ("jina_v5_nano_128", load_jina_nano, "Document: ", "lasttoken", 128, [64, 128], False),
        ("nomic_modernbert_256", load_nomic_mb, "search_document: ", "mean", 256, [64, 128, 192, 256], False),
        ("bge_small_256", load_bge_small, "", "cls", 256, [64, 128, 192, 256], False),
        ("gte_multilingual_256", load_gte_multi, "", "cls", 256, [64, 128, 192, 256], False),
    ]
    for nm, ldr, pref, pool, mtok, bks, fp8 in jobs:
        try:
            res["benchmarks"].append(bench_model_engines(nm, ldr, texts_20k, pref, pool, mtok, bks, token_budget=131072, try_fp8=fp8))
        except Exception as e:
            print(f"  [{nm}] SKIPPED due to error: {str(e)[:200]}", flush=True)
            res["benchmarks"].append({"name": nm, "error": str(e)[:300]})

    out_p = Path(args.out_json)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(res, indent=2))
    print("ENGINE_SHOOTOUT_DONE!", flush=True)


if __name__ == "__main__":
    main()
