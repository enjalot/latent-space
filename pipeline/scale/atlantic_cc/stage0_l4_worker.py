"""Stage 0 L4 Worker — Benchmark & Embed `atlantic-cc-study-v1` (220K docs) across models, truncations, and inference engines.

Runs cleanly on Colab L4 (24 GB, ~2.2 CUs/hr) or any CUDA GPU!
Workers:
  --worker 1 : jina-v5-nano suite (ret 128/256/512, formatted 256, clustering 256) + torch.compile A/B
  --worker 2 : ModernBERT suite (nomic-modernbert 128/256/512, lightonai/DenseOn 256, atlantic-cc-modernbert curator 256) + bge-small 256 + torch.compile A/B
  --worker 3 : Alibaba-NLP/gte-multilingual-base 256 (FineWeb-10B shared space) + jina-v5-small-retrieval 256 (Qwen3 596M) + vLLM & TEI engine benchmarks
"""
from __future__ import annotations

import argparse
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

L4_CUS_PER_HR = 2.73  # Exact observed Colab L4 rate (5.46 CUs/hr across 2 L4s on 2026-12-07)
A100_CUS_PER_HR = 6.5

CONFIGS_BY_WORKER: dict[int, list[dict[str, Any]]] = {
    1: [
        dict(
            config_id="jina_v5_nano_ret_128",
            model_id="jinaai/jina-embeddings-v5-text-nano-retrieval",
            revision="ac5d898c8d382b17167c33e5c8af644a3519b47d",
            pooling="lasttoken", prefix="Document: ", max_tokens=128,
            rope_theta=250000.0, text_col="text", token_budget=65536, compile_ab=False,
        ),
        dict(
            config_id="jina_v5_nano_ret_256",
            model_id="jinaai/jina-embeddings-v5-text-nano-retrieval",
            revision="ac5d898c8d382b17167c33e5c8af644a3519b47d",
            pooling="lasttoken", prefix="Document: ", max_tokens=256,
            rope_theta=250000.0, text_col="text", token_budget=65536, compile_ab=True,
        ),
        dict(
            config_id="jina_v5_nano_ret_512",
            model_id="jinaai/jina-embeddings-v5-text-nano-retrieval",
            revision="ac5d898c8d382b17167c33e5c8af644a3519b47d",
            pooling="lasttoken", prefix="Document: ", max_tokens=512,
            rope_theta=250000.0, text_col="text", token_budget=49152, compile_ab=False,
        ),
        dict(
            config_id="jina_v5_nano_ret_256_fmt",
            model_id="jinaai/jina-embeddings-v5-text-nano-retrieval",
            revision="ac5d898c8d382b17167c33e5c8af644a3519b47d",
            pooling="lasttoken", prefix="Document: ", max_tokens=256,
            rope_theta=250000.0, text_col="formatted_text", token_budget=65536, compile_ab=False,
        ),
        dict(
            config_id="jina_v5_nano_clust_256",
            model_id="jinaai/jina-embeddings-v5-text-nano-clustering",
            revision=None,
            pooling="lasttoken", prefix="Document: ", max_tokens=256,
            rope_theta=250000.0, text_col="text", token_budget=65536, compile_ab=False,
        ),
    ],
    2: [
        dict(
            config_id="nomic_modernbert_128",
            model_id="nomic-ai/modernbert-embed-base",
            revision=None,
            pooling="mean", prefix="search_document: ", max_tokens=128,
            rope_theta=None, text_col="text", token_budget=65536, compile_ab=False,
        ),
        dict(
            config_id="nomic_modernbert_256",
            model_id="nomic-ai/modernbert-embed-base",
            revision=None,
            pooling="mean", prefix="search_document: ", max_tokens=256,
            rope_theta=None, text_col="text", token_budget=65536, compile_ab=True,
        ),
        dict(
            config_id="nomic_modernbert_512",
            model_id="nomic-ai/modernbert-embed-base",
            revision=None,
            pooling="mean", prefix="search_document: ", max_tokens=512,
            rope_theta=None, text_col="text", token_budget=49152, compile_ab=False,
        ),
        dict(
            config_id="denseon_modernbert_256",
            model_id="lightonai/DenseOn",
            revision="cb9947ebccb33862d24e3c7ca2edb25e51acd887",
            pooling="cls", prefix="document: ", max_tokens=256,
            rope_theta=None, text_col="text", token_budget=65536, compile_ab=False,
        ),
        dict(
            config_id="bge_small_256",
            model_id="BAAI/bge-small-en-v1.5",
            revision=None,
            pooling="cls", prefix="", max_tokens=256,
            rope_theta=None, text_col="text", token_budget=98304, compile_ab=True,
        ),
        dict(
            config_id="atlantic_curator_modernbert_256",
            model_id="marin-community/atlantic-cc-modernbert",
            revision=None,
            pooling="curator_mean", prefix="", max_tokens=256,
            rope_theta=None, text_col="text", token_budget=98304, compile_ab=False,
            is_seq_cls=True,
        ),
    ],
    3: [
        dict(
            config_id="gte_multilingual_256",
            model_id="Alibaba-NLP/gte-multilingual-base",
            revision=None,
            pooling="cls", prefix="", max_tokens=256,
            rope_theta=None, text_col="text", token_budget=49152, compile_ab=True,
            trust_remote_code=True,
        ),
        dict(
            config_id="jina_v5_small_ret_256",
            model_id="jinaai/jina-embeddings-v5-text-small-retrieval",
            revision=None,
            pooling="lasttoken", prefix="Document: ", max_tokens=256,
            rope_theta=None, text_col="text", token_budget=32768, compile_ab=False,
        ),
    ],
}


def load_encoder(cfg: dict[str, Any]):
    from transformers import AutoModel, AutoModelForSequenceClassification, AutoTokenizer

    kw: dict[str, Any] = {"dtype": torch.bfloat16}
    if cfg.get("revision"):
        kw["revision"] = cfg["revision"]
    if cfg.get("trust_remote_code"):
        kw["trust_remote_code"] = True

    tok_kw = {}
    if cfg.get("revision"):
        tok_kw["revision"] = cfg["revision"]
    if cfg.get("trust_remote_code"):
        tok_kw["trust_remote_code"] = True
    tok = AutoTokenizer.from_pretrained(cfg["model_id"], **tok_kw)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    if cfg.get("is_seq_cls"):
        full_mdl = AutoModelForSequenceClassification.from_pretrained(cfg["model_id"], **kw).to("cuda").eval()
        # Extract ModernBertModel trunk (penultimate 512d representation before head/classifier)
        mdl = full_mdl.model
        return tok, mdl, full_mdl

    mdl = AutoModel.from_pretrained(cfg["model_id"], **kw).to("cuda").eval()
    if cfg.get("rope_theta") is not None:
        hd = mdl.config.hidden_size // mdl.config.num_attention_heads
        inv = 1.0 / (float(cfg["rope_theta"]) ** (torch.arange(0, hd, 2, dtype=torch.float32) / hd))
        mdl.rotary_emb.inv_freq = inv.to("cuda")
    return tok, mdl, None


def pool_hidden(h: torch.Tensor, attn_mask: torch.Tensor, mode: str) -> torch.Tensor:
    if mode == "cls":
        v = h[:, 0, :].float()
    elif mode == "lasttoken":
        idx = attn_mask.sum(dim=1) - 1
        v = h[torch.arange(h.size(0), device=h.device), idx, :].float()
    elif mode in ("mean", "curator_mean"):
        m = attn_mask.unsqueeze(-1).to(h.dtype)
        v = (h * m).sum(dim=1).float() / m.sum(dim=1).float().clamp_min(1.0)
    else:
        raise ValueError(mode)
    return torch.nn.functional.normalize(v, dim=1)


def make_dynamic_batches(char_lens: np.ndarray, max_tokens: int, token_budget: int) -> list[np.ndarray]:
    """Length-sorted dynamic token-budget batching (near-zero padding waste!)."""
    order = np.argsort(char_lens, kind="stable")
    # Estimate token length conservatively (~3.5 chars/token, clamped to [16, max_tokens])
    est_tok = np.clip((char_lens[order] / 3.5).astype(np.int32), 16, max_tokens)
    batches = []
    n = len(order)
    i = 0
    while i < n:
        cur_max = int(est_tok[i])
        bs = max(1, min(512, token_budget // max(cur_max, 16)))
        j = min(n, i + bs)
        # Re-check actual max in [i:j] since sorted ascending
        real_max = int(est_tok[j - 1])
        bs_adj = max(1, min(512, token_budget // max(real_max, 16)))
        j = min(n, i + bs_adj)
        batches.append(order[i:j])
        i = j
    return batches


def run_pass(
    tok,
    mdl,
    texts: list[str],
    prefix: str,
    pooling: str,
    max_tokens: int,
    token_budget: int,
    pad_to_multiple: int = 8,
    save_all: bool = True,
) -> tuple[np.ndarray | None, dict[str, float]]:
    n = len(texts)
    # Pre-truncate raw strings cheaply so Rust tokenizer doesn't scan 4K chars when max_tokens=128
    char_cap = max_tokens * 6 + 64
    proc_texts = [(prefix + t[:char_cap]) if prefix else t[:char_cap] for t in texts]
    char_lens = np.array([len(t) for t in proc_texts], dtype=np.int32)
    batches = make_dynamic_batches(char_lens, max_tokens, token_budget)

    # Warmup 2 batches (excluded from timing)
    with torch.inference_mode():
        for b_idx in batches[:2]:
            enc = tok(
                [proc_texts[k] for k in b_idx.tolist()],
                padding=True, truncation=True, max_length=max_tokens,
                pad_to_multiple_of=pad_to_multiple, return_tensors="pt",
            ).to("cuda", non_blocking=True)
            out = mdl(**enc).last_hidden_state
            v = pool_hidden(out, enc["attention_mask"], pooling)
            dim = int(v.shape[1])
            del enc, out, v
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()

    E = np.empty((n, dim), dtype=np.float16) if save_all else None
    t_total0 = time.monotonic()
    t_gpu = 0.0
    tot_tokens = 0
    for bi, b_idx in enumerate(batches):
        bt = [proc_texts[k] for k in b_idx.tolist()]
        enc = tok(
            bt, padding=True, truncation=True, max_length=max_tokens,
            pad_to_multiple_of=pad_to_multiple, return_tensors="pt",
        )
        tot_tokens += int(enc["attention_mask"].sum().item())
        enc = {k: v.to("cuda", non_blocking=True) for k, v in enc.items()}
        torch.cuda.synchronize()
        tg0 = time.monotonic()
        with torch.inference_mode():
            out = mdl(**enc).last_hidden_state
            v = pool_hidden(out, enc["attention_mask"], pooling)
            v16 = v.half().cpu().numpy()
        torch.cuda.synchronize()
        t_gpu += time.monotonic() - tg0
        if E is not None:
            E[b_idx] = v16
        del enc, out, v, v16
        if (bi + 1) % 200 == 0 or (bi + 1) == len(batches):
            dt = time.monotonic() - t_total0
            done = sum(len(x) for x in batches[:bi + 1])
            print(f"    batch {bi+1}/{len(batches)} | {done:,}/{n:,} ({done/max(dt,1e-3):.0f} docs/s)", flush=True)

    wall_s = time.monotonic() - t_total0
    peak_gib = torch.cuda.max_memory_allocated() / (1 << 30)
    dps = n / max(wall_s, 1e-6)
    gpu_dps = n / max(t_gpu, 1e-6)
    return E, {
        "n_docs": int(n),
        "dim": int(dim),
        "wall_s": round(wall_s, 2),
        "gpu_s": round(t_gpu, 2),
        "docs_per_s": round(dps, 1),
        "gpu_only_docs_per_s": round(gpu_dps, 1),
        "avg_real_tokens": round(tot_tokens / max(n, 1), 1),
        "tokens_per_s": round(tot_tokens / max(wall_s, 1e-6), 0),
        "peak_vram_gib": round(peak_gib, 2),
        "cus_per_100m_l4": round((1e8 / max(dps, 1e-6)) / 3600.0 * L4_CUS_PER_HR, 2),
        "cus_per_1b_l4": round((1e9 / max(dps, 1e-6)) / 3600.0 * L4_CUS_PER_HR, 1),
        "cus_per_10b_l4": round((1e10 / max(dps, 1e-6)) / 3600.0 * L4_CUS_PER_HR, 0),
    }


def run_compile_ab(tok, mdl, texts_20k: list[str], cfg: dict[str, Any]) -> dict[str, Any]:
    """Compare PyTorch SDPA vs torch.compile(mode='default', dynamic=True) on 20K docs (fixed bucket padding!)."""
    print(f"  [Engine A/B] Benchmarking torch.compile on 20K docs for {cfg['config_id']}...", flush=True)
    try:
        # Use dynamic=True so length-sorted dynamic batches compile cleanly without recompilation thrashing!
        mdl_c = torch.compile(mdl, mode="default", dynamic=True)
        # Extra warmup on 200 docs so compilation overhead is excluded from sustained throughput!
        _ = run_pass(tok, mdl_c, texts_20k[:512], cfg["prefix"], cfg["pooling"], cfg["max_tokens"], cfg["token_budget"], pad_to_multiple=32, save_all=False)
        _, stats_c = run_pass(tok, mdl_c, texts_20k, cfg["prefix"], cfg["pooling"], cfg["max_tokens"], cfg["token_budget"], pad_to_multiple=32, save_all=False)
        del mdl_c
        torch.cuda.empty_cache()
        return {"ok": True, **stats_c}
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}


def run_vllm_engine_benchmarks(texts_20k: list[str], out_root: Path) -> dict[str, Any]:
    """Worker 3 extra: benchmark vLLM (--task embed) head-to-head on L4 for Qwen3 (jina-v5-small) + bge-small + modernbert!"""
    results: dict[str, Any] = {}
    try:
        import vllm  # noqa: F401
    except ImportError:
        print("Installing vllm for Worker 3 engine benchmark...", flush=True)
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "vllm"], capture_output=True, text=True)
        if r.returncode != 0:
            return {"ok": False, "error": f"pip install vllm failed: {r.stderr[-400:]}"}

    from vllm import LLM

    # Test on 20K docs truncated cleanly to ~256 tok equivalent (~950 chars)
    tests = [
        ("vllm_jina_v5_small_256", "jinaai/jina-embeddings-v5-text-small-retrieval", "Document: ", 256),
        ("vllm_bge_small_256", "BAAI/bge-small-en-v1.5", "", 256),
        ("vllm_nomic_modernbert_256", "nomic-ai/modernbert-embed-base", "search_document: ", 256),
    ]
    for tid, mid, pref, mtok in tests:
        print(f"=== [vLLM Engine Benchmark] {tid} ({mid}) on 20K docs ===", flush=True)
        try:
            llm = LLM(model=mid, runner="pooling", dtype="bfloat16", max_model_len=max(512, mtok), gpu_memory_utilization=0.85, enforce_eager=False)
            prompts = [(pref + t[:mtok * 4]) for t in texts_20k]
            # Warmup
            _ = llm.embed(prompts[:256], use_tqdm=False)
            torch.cuda.synchronize()
            t0 = time.monotonic()
            outs = llm.embed(prompts, use_tqdm=False)
            torch.cuda.synchronize()
            wall_s = time.monotonic() - t0
            dps = len(prompts) / max(wall_s, 1e-6)
            results[tid] = {
                "ok": True, "model": mid, "n_docs": len(outs), "wall_s": round(wall_s, 2),
                "docs_per_s": round(dps, 1),
                "cus_per_1b_l4": round((1e9 / max(dps, 1e-6)) / 3600.0 * L4_CUS_PER_HR, 1),
            }
            print(f"  [{tid}] vLLM DONE: {dps:,.1f} docs/s -> {results[tid]['cus_per_1b_l4']} CUs/1B on L4!", flush=True)
            del llm
            gc.collect()
            torch.cuda.empty_cache()
        except Exception as e:
            results[tid] = {"ok": False, "error": str(e)[:400]}
            print(f"  [{tid}] vLLM err: {results[tid]['error']}", flush=True)
            gc.collect()
            torch.cuda.empty_cache()

    (out_root / "vllm_engine_bench.json").write_text(json.dumps(results, indent=2))
    return results


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", type=int, choices=[1, 2, 3], required=True)
    ap.add_argument("--study-parquet", default="/content/study_220k.parquet")
    ap.add_argument("--out-dir", default="/content/stage0_out")
    ap.add_argument("--rclone-remote", default="gdrive:atlantic_cc/study_v1/outputs")
    ap.add_argument("--skip-upload", action="store_true")
    ap.add_argument("--skip-vllm", action="store_true")
    args = ap.parse_args()

    gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"
    print(f"=== Stage 0 Worker {args.worker} | GPU: {gpu_name} | torch={torch.__version__} ===", flush=True)

    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    tbl = pq.read_table(args.study_parquet, columns=["text", "formatted_text", "modernbert_prob", "source"])
    texts_raw = tbl["text"].to_pylist()
    texts_fmt = tbl["formatted_text"].to_pylist()
    mb_probs = tbl["modernbert_prob"].to_numpy(zero_copy_only=False)
    del tbl
    print(f"Loaded {len(texts_raw):,} study docs from {args.study_parquet}", flush=True)

    for cfg in CONFIGS_BY_WORKER[args.worker]:
        cid = cfg["config_id"]
        cdir = out_root / cid
        cdir.mkdir(parents=True, exist_ok=True)
        # Skip if already uploaded to Drive!
        if not args.skip_upload:
            chk = subprocess.run(["rclone", "lsf", f"{args.rclone_remote}/{cid}/bench.json"], capture_output=True, text=True)
            if chk.returncode == 0 and "bench.json" in chk.stdout:
                print(f"[{cid}] Already exists on Drive — skipping!", flush=True)
                continue

        print(f"\n=== Running [{cid}] ({cfg['model_id']}, max_tok={cfg['max_tokens']}, col={cfg['text_col']}) ===", flush=True)
        tok, mdl, full_cls = load_encoder(cfg)
        src_texts = texts_fmt if cfg["text_col"] == "formatted_text" else texts_raw

        # Optional Curator sanity check: verify marin-community/atlantic-cc-modernbert reproduces modernbert_prob!
        curator_corr = None
        if full_cls is not None:
            valid_mb = np.flatnonzero(~np.isnan(mb_probs))[:256]
            if len(valid_mb) >= 32:
                preds = []
                with torch.inference_mode():
                    for a in range(0, len(valid_mb), 32):
                        sub_t = [src_texts[i][:1600] for i in valid_mb[a:a + 32].tolist()]
                        enc = tok(sub_t, padding=True, truncation=True, max_length=512, return_tensors="pt").to("cuda")
                        logits = full_cls(**enc).logits.float()
                        if logits.shape[-1] == 1:
                            p = torch.sigmoid(logits.squeeze(-1))
                        else:
                            p = torch.softmax(logits, dim=-1)[:, 1]
                        preds.append(p.cpu().numpy())
                pr = np.concatenate(preds)
                curator_corr = round(float(np.corrcoef(pr, mb_probs[valid_mb])[0, 1]), 4)
                print(f"  [Curator sanity check] Pearson r vs dataset modernbert_prob (n={len(valid_mb)}): {curator_corr}", flush=True)

        # Full 220K PyTorch SDPA bf16 pass
        E, stats = run_pass(
            tok, mdl, src_texts, cfg["prefix"], cfg["pooling"],
            cfg["max_tokens"], cfg["token_budget"], pad_to_multiple=8, save_all=True,
        )
        assert E is not None and np.isfinite(E).all(), f"Non-finite embeddings in {cid}!"
        np.save(cdir / "emb.f16.npy", E)
        del E

        # Optional torch.compile A/B on 20K docs
        compile_res = None
        if cfg.get("compile_ab"):
            compile_res = run_compile_ab(tok, mdl, src_texts[:20_000], cfg)
            print(f"  [torch.compile A/B] {compile_res}", flush=True)

        bench = {
            **cfg,
            "gpu": gpu_name,
            "torch_version": torch.__version__,
            "engine": "pytorch_sdpa_bf16",
            **stats,
            "compile_ab_20k": compile_res,
            "curator_prob_pearson_r": curator_corr,
        }
        (cdir / "bench.json").write_text(json.dumps(bench, indent=2))
        print(
            f"  [{cid}] DONE: {stats['docs_per_s']:,.1f} docs/s | peak={stats['peak_vram_gib']} GiB | "
            f"1B L4 = {stats['cus_per_1b_l4']} CUs | 10B L4 = {stats['cus_per_10b_l4']:.0f} CUs",
            flush=True,
        )

        # Upload immediately to Drive & clean local .npy to keep Colab disk light
        if not args.skip_upload:
            subprocess.run(["rclone", "copy", str(cdir), f"{args.rclone_remote}/{cid}"], check=True)
            (cdir / "emb.f16.npy").unlink(missing_ok=True)

        del mdl, full_cls, tok
        gc.collect()
        torch.cuda.empty_cache()

    if args.worker == 3 and not args.skip_vllm:
        v_res = run_vllm_engine_benchmarks(texts_raw[:20_000], out_root)
        if not args.skip_upload:
            subprocess.run(["rclone", "copy", str(out_root / "vllm_engine_bench.json"), f"{args.rclone_remote}/"], check=True)

    print(f"=== WORKER {args.worker} ALL CONFIGS COMPLETE! ===", flush=True)


if __name__ == "__main__":
    main()
