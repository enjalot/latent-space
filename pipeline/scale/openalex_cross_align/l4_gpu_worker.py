"""Colab L4 GPU Worker for OpenAlex Cross-Embedding Map Alignment (Track 1A, Track 1B, Track 2).

Tasks:
  --task embed      : Embed texts from a Parquet column using exact locked models:
                        - denseon : lightonai/DenseOn (rev cb9947eb..., "document: ", CLS, bf16)
                        - gte     : Alibaba-NLP/gte-multilingual-base (trust_remote_code, "", CLS, bf16)
                        - jinav5  : jinaai/jina-embeddings-v5-text-nano-clustering
                                    (rev 1f2f45ac..., "Document: ", lasttoken, rope_theta=250000.0 fp32, bf16)
  --task hierarchy  : Fit Recipe v2 spherical e-means (or deterministic spherical k-means fallback)
                      coarse -> fine hierarchy, compute exact p_fine_coarse (k=15), exact top15 + cos1,
                      and exact 10,000-query k=100 ground-truth neighbors on GPU.
  --task fit125m    : Fit 32,768 -> 262,144 -> 1,048,576 spherical e-means centroids on a multi-million-row
                      fp16 sample for Track 2 (125M GTE-title).
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import torch

os.environ["TOKENIZERS_PARALLELISM"] = "true"
torch.backends.cuda.matmul.allow_tf32 = True
torch.backends.cudnn.allow_tf32 = True

MODEL_SPECS: dict[str, dict[str, Any]] = {
    "denseon": dict(
        model_id="lightonai/DenseOn",
        revision="cb9947ebccb33862d24e3c7ca2edb25e51acd887",
        pooling="cls",
        prefix="document: ",
        rope_theta=None,
        trust_remote_code=False,
        token_budget_128=65536,
        token_budget_512=49152,
    ),
    "gte": dict(
        model_id="Alibaba-NLP/gte-multilingual-base",
        revision=None,
        pooling="cls",
        prefix="",
        rope_theta=None,
        trust_remote_code=True,
        token_budget_128=65536,
        token_budget_512=49152,
    ),
    "jinav5": dict(
        model_id="jinaai/jina-embeddings-v5-text-nano-clustering",
        revision="1f2f45acee2315af5aba78cf0d09e920727978e0",
        pooling="lasttoken",
        prefix="Document: ",
        rope_theta=250000.0,
        trust_remote_code=False,
        token_budget_128=65536,
        token_budget_512=49152,
    ),
}


def load_encoder(spec: dict[str, Any]):
    from transformers import AutoModel, AutoTokenizer

    kw: dict[str, Any] = {"torch_dtype": torch.bfloat16}
    tok_kw: dict[str, Any] = {}
    if spec.get("revision"):
        kw["revision"] = spec["revision"]
        tok_kw["revision"] = spec["revision"]
    if spec.get("trust_remote_code"):
        kw["trust_remote_code"] = True
        tok_kw["trust_remote_code"] = True

    tok = AutoTokenizer.from_pretrained(spec["model_id"], **tok_kw)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    mdl = AutoModel.from_pretrained(spec["model_id"], **kw).to("cuda").eval()
    if spec.get("rope_theta") is not None:
        hd = mdl.config.hidden_size // mdl.config.num_attention_heads
        inv = 1.0 / (float(spec["rope_theta"]) ** (torch.arange(0, hd, 2, dtype=torch.float32) / hd))
        mdl.rotary_emb.inv_freq = inv.to("cuda")
    return tok, mdl


def pool_hidden(h: torch.Tensor, attn_mask: torch.Tensor, mode: str) -> torch.Tensor:
    if mode == "cls":
        v = h[:, 0, :].float()
    elif mode == "lasttoken":
        idx = attn_mask.sum(dim=1) - 1
        v = h[torch.arange(h.size(0), device=h.device), idx, :].float()
    else:
        raise ValueError(f"Unknown pooling mode: {mode}")
    return torch.nn.functional.normalize(v, dim=1)


def make_dynamic_batches(char_lens: np.ndarray, max_tokens: int, token_budget: int) -> list[np.ndarray]:
    order = np.argsort(char_lens, kind="stable")
    est_tok = np.clip((char_lens[order] / 3.5).astype(np.int32), 16, max_tokens)
    batches = []
    n = len(order)
    i = 0
    while i < n:
        cur_max = int(est_tok[i])
        bs = max(1, min(512, token_budget // max(cur_max, 16)))
        j = min(n, i + bs)
        real_max = int(est_tok[j - 1])
        bs_adj = max(1, min(512, token_budget // max(real_max, 16)))
        j = min(n, i + bs_adj)
        batches.append(order[i:j])
        i = j
    return batches


def task_embed(args: argparse.Namespace) -> None:
    out_p = Path(args.out_npy)
    meta_p = out_p.with_suffix(".meta.json")
    if out_p.exists() and meta_p.exists():
        print(f"[embed] Already exists: {out_p}, skipping.", flush=True)
        return
    out_p.parent.mkdir(parents=True, exist_ok=True)

    spec = MODEL_SPECS[args.model]
    max_len = int(args.max_len)
    token_budget = int(spec["token_budget_128"] if max_len <= 128 else spec["token_budget_512"])

    t0 = time.monotonic()
    tbl = pq.read_table(args.parquet, columns=[args.text_col])
    raw_texts = tbl[args.text_col].to_pylist()
    n = len(raw_texts)
    del tbl
    print(f"[embed {args.model} max_len={max_len}] Loaded {n:,} texts from {args.parquet}", flush=True)

    tok, mdl = load_encoder(spec)
    prefix = spec["prefix"]
    char_cap = max_len * 6 + 64
    proc_texts = [(prefix + (t or "")[:char_cap]) if prefix else (t or "")[:char_cap] for t in raw_texts]
    del raw_texts
    char_lens = np.array([len(t) for t in proc_texts], dtype=np.int32)
    batches = make_dynamic_batches(char_lens, max_len, token_budget)
    print(f"  Planned {len(batches):,} dynamic batches (token_budget={token_budget})", flush=True)

    out = np.empty((n, 768), dtype=np.float16)
    done = 0
    t_gpu = time.monotonic()
    with torch.inference_mode():
        for bi, idxs in enumerate(batches):
            btxt = [proc_texts[i] for i in idxs.tolist()]
            enc = tok(
                btxt,
                padding=True,
                truncation=True,
                max_length=max_len,
                pad_to_multiple_of=8,
                return_tensors="pt",
            ).to("cuda", non_blocking=True)
            h = mdl(**enc).last_hidden_state
            v = pool_hidden(h, enc["attention_mask"], spec["pooling"])
            out[idxs] = v.half().cpu().numpy()
            done += len(idxs)
            if (bi + 1) % 250 == 0 or bi == len(batches) - 1:
                dt = time.monotonic() - t_gpu
                print(
                    f"  [{args.model} {max_len}] {done:,}/{n:,} ({done/max(dt,1e-3):,.0f} docs/s, {dt:.1f}s)",
                    flush=True,
                )

    norms = np.linalg.norm(out[: min(20000, n)].astype(np.float32), axis=1)
    assert np.isfinite(norms).all() and float(norms.min()) > 0.99, f"Bad norms: min={norms.min()}"

    tmp_p = out_p.with_suffix(".tmp.npy")
    np.save(tmp_p, out)
    os.replace(tmp_p, out_p)

    dt_all = time.monotonic() - t0
    dt_gpu = time.monotonic() - t_gpu
    meta = {
        "model_key": args.model,
        **spec,
        "max_len": max_len,
        "n_rows": n,
        "wall_s": round(dt_all, 2),
        "gpu_s": round(dt_gpu, 2),
        "docs_per_s": round(n / max(dt_gpu, 1e-3), 1),
        "min_norm": round(float(norms.min()), 6),
        "mean_norm": round(float(norms.mean()), 6),
        "gpu_name": torch.cuda.get_device_name(0),
    }
    meta_p.write_text(json.dumps(meta, indent=2))
    print(f"[embed DONE] {out_p} ({n:,}x768 fp16, {meta['docs_per_s']:,.0f} docs/s, {dt_all:.1f}s)", flush=True)
    del mdl, tok, out, proc_texts
    gc.collect()
    torch.cuda.empty_cache()


def fit_spherical_centroids_gpu(
    V_gpu_f16: torch.Tensor,
    k: int,
    seed: int,
    epochs: int = 3,
) -> tuple[np.ndarray, str]:
    """Fit k unit centroids on GPU using faiss.contrib.e_means if available, else deterministic spherical k-means."""
    n, d = V_gpu_f16.shape
    t0 = time.monotonic()
    # Try Recipe v2 canonical faiss.contrib.e_means first!
    try:
        from faiss.contrib.e_means import Emeans

        em = Emeans(d, k, nepochs=epochs, seed=seed, spherical=True)
        # If V fits comfortably in fp32 (<= 1.2M rows = 3.7 GB), pass directly; else stream from CPU/GPU
        if n * d * 4 <= 4 * (1024 ** 3):
            Xt = V_gpu_f16.float()
            C, _ = em.train(Xt)
            del Xt
        else:
            rng = np.random.default_rng(seed)
            init_idx = torch.from_numpy(rng.choice(n, k, replace=False)).to(V_gpu_f16.device)
            start = torch.nn.functional.normalize(V_gpu_f16[init_idx].float(), dim=1)
            em.begin(n, start)
            del start
            B = int(em.recipe["batch_size"])
            for ep in range(epochs):
                perm = torch.randperm(n, device=V_gpu_f16.device)
                for a in range(0, n, B):
                    xb = torch.nn.functional.normalize(V_gpu_f16[perm[a : a + B]].float(), dim=1)
                    em.update(xb)
                em.end_epoch()
            C = em.finalize()
        C_np = C.float().cpu().numpy()
        del C
        C_np /= np.maximum(np.linalg.norm(C_np, axis=1, keepdims=True), 1e-12)
        torch.cuda.empty_cache()
        print(f"    [e_means k={k} seed={seed}] done in {time.monotonic()-t0:.1f}s", flush=True)
        return C_np.astype(np.float32), "faiss_e_means"
    except Exception as exc:
        print(f"    [e_means unavailable ({exc}); using deterministic spherical k-means]", flush=True)

    # Fallback: deterministic full-pass spherical k-means in PyTorch GPU
    rng = np.random.default_rng(seed)
    init_idx = torch.from_numpy(rng.choice(n, size=k, replace=False)).to(V_gpu_f16.device)
    C = torch.nn.functional.normalize(V_gpu_f16[init_idx].float(), dim=1)
    bs = 32768
    for ep in range(max(epochs, 5)):
        sums = torch.zeros((k, d), device=V_gpu_f16.device, dtype=torch.float32)
        cnts = torch.zeros(k, device=V_gpu_f16.device, dtype=torch.float32)
        Ct = C.half().t().contiguous()
        for a in range(0, n, bs):
            xb = V_gpu_f16[a : a + bs]
            if k <= 32768:
                best_i = (xb @ Ct).argmax(dim=1)
            else:
                best_s = torch.full((len(xb),), -1e4, device=xb.device, dtype=torch.float16)
                best_i = torch.zeros(len(xb), device=xb.device, dtype=torch.long)
                for ca in range(0, k, 32768):
                    cb = min(k, ca + 32768)
                    ms, mi = (xb @ Ct[:, ca:cb]).max(dim=1)
                    up = ms > best_s
                    best_s = torch.where(up, ms, best_s)
                    best_i = torch.where(up, mi + ca, best_i)
            sums.index_add_(0, best_i, xb.float())
            cnts.index_add_(0, best_i, torch.ones(len(xb), device=xb.device, dtype=torch.float32))
        alive = cnts > 0
        C[alive] = torch.nn.functional.normalize(sums[alive], dim=1)
        dead = (~alive).nonzero(as_tuple=False).squeeze(1)
        if dead.numel() > 0:
            re_idx = torch.from_numpy(rng.choice(n, size=int(dead.numel()), replace=True)).to(V_gpu_f16.device)
            C[dead] = torch.nn.functional.normalize(V_gpu_f16[re_idx].float(), dim=1)
    C_np = C.cpu().numpy()
    del C
    torch.cuda.empty_cache()
    print(f"    [spherical_kmeans k={k} seed={seed}] done in {time.monotonic()-t0:.1f}s", flush=True)
    return C_np.astype(np.float32), "spherical_kmeans_gpu"


def exact_topk_gpu(
    Q_f16: torch.Tensor,
    B_f16: torch.Tensor,
    k: int,
    exclude_self_idx: np.ndarray | None = None,
    q_chunk: int = 1024,
) -> tuple[np.ndarray, np.ndarray]:
    """Exact cosine top-k of Q against B on GPU."""
    nq = len(Q_f16)
    Bt = B_f16.t().contiguous()
    idx_out = np.empty((nq, k), dtype=np.int32)
    val_out = np.empty((nq, k), dtype=np.float32)
    with torch.inference_mode():
        for a in range(0, nq, q_chunk):
            b = min(nq, a + q_chunk)
            sims = (Q_f16[a:b] @ Bt).float()
            if exclude_self_idx is not None:
                rows = torch.arange(b - a, device=sims.device)
                cols = torch.from_numpy(exclude_self_idx[a:b]).to(sims.device, dtype=torch.long)
                sims[rows, cols] = -1e9
            tv, ti = torch.topk(sims, k=k, dim=1, largest=True, sorted=True)
            idx_out[a:b] = ti.cpu().numpy().astype(np.int32)
            val_out[a:b] = tv.cpu().numpy().astype(np.float32)
    return idx_out, val_out


def task_hierarchy(args: argparse.Namespace) -> None:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sizes = [int(x) for x in args.sizes.split(",")]
    seeds = [int(x) for x in args.seeds.split(",")]
    assert len(sizes) == 2, f"Expected 2 sizes (coarse,fine), got {sizes}"
    kc, kf = sizes

    t0 = time.monotonic()
    V_np = np.load(args.vecs_npy)
    n, d = V_np.shape
    print(f"[hierarchy {out_dir.name}] Loaded {V_np.shape} {V_np.dtype} onto GPU...", flush=True)
    V_gpu = torch.from_numpy(V_np).to("cuda", dtype=torch.float16)
    del V_np

    # 1. Exact 10K-query k=100 ground truth (Level 0 & Level 4)
    gt_idx_p = out_dir / "gt_knn100.i32.npy"
    gt_cos_p = out_dir / "gt_cos100.f16.npy"
    if args.query_idx_npy and not gt_idx_p.exists():
        t_gt = time.monotonic()
        q_idx = np.load(args.query_idx_npy).astype(np.int64)
        Q_gpu = V_gpu[torch.from_numpy(q_idx).to("cuda")]
        knn_idx, knn_cos = exact_topk_gpu(Q_gpu, V_gpu, k=100, exclude_self_idx=q_idx, q_chunk=512)
        np.save(gt_idx_p, knn_idx)
        np.save(gt_cos_p, knn_cos.astype(np.float16))
        del Q_gpu
        print(f"  [exact 10K kNN@100] done in {time.monotonic()-t_gt:.1f}s (med cos1={np.median(knn_cos[:,0]):.4f})", flush=True)

    # 2. Fit coarse -> fine hierarchy for each seed
    for seed in seeds:
        sdir = out_dir / f"seed_{seed}"
        if (sdir / "meta.json").exists():
            print(f"  [seed {seed}] already exists, skipping.", flush=True)
            continue
        sdir.mkdir(parents=True, exist_ok=True)
        ts = time.monotonic()
        Cc, tr_c = fit_spherical_centroids_gpu(V_gpu, kc, seed=seed * 10 + 1, epochs=3)
        Cf, tr_f = fit_spherical_centroids_gpu(V_gpu, kf, seed=seed * 10 + 2, epochs=3)

        Cc_gpu = torch.from_numpy(Cc).to("cuda", dtype=torch.float16)
        Cf_gpu = torch.from_numpy(Cf).to("cuda", dtype=torch.float16)

        # Parent links: each fine centroid -> 15 nearest coarse centroids
        p_fc, _ = exact_topk_gpu(Cf_gpu, Cc_gpu, k=15, q_chunk=2048)
        # Exact row assignments: each row -> 15 nearest fine centroids
        top15, cos_top15 = exact_topk_gpu(V_gpu, Cf_gpu, k=15, q_chunk=8192)
        cos1 = cos_top15[:, 0].astype(np.float32)

        np.save(sdir / "c_coarse.f32.npy", Cc)
        np.save(sdir / "c_fine.f32.npy", Cf)
        np.save(sdir / "p_fine_coarse.i32.npy", p_fc)
        np.save(sdir / "top15.i32.npy", top15)
        np.save(sdir / "cos1.f32.npy", cos1)

        smeta = {
            "seed": seed,
            "n_rows": n,
            "kc": kc,
            "kf": kf,
            "trainer_coarse": tr_c,
            "trainer_fine": tr_f,
            "median_cos1": round(float(np.median(cos1)), 5),
            "mean_cos1": round(float(np.mean(cos1)), 5),
            "active_fine": int(len(np.unique(top15[:, 0]))),
            "active_coarse": int(len(np.unique(p_fc[top15[:, 0], 0]))),
            "wall_s": round(time.monotonic() - ts, 2),
        }
        (sdir / "meta.json").write_text(json.dumps(smeta, indent=2))
        print(
            f"  [seed {seed} DONE] med_cos1={smeta['median_cos1']:.4f}, "
            f"active_fine={smeta['active_fine']}/{kf}, active_coarse={smeta['active_coarse']}/{kc}, {smeta['wall_s']}s",
            flush=True,
        )
        del Cc_gpu, Cf_gpu
        torch.cuda.empty_cache()

    del V_gpu
    gc.collect()
    torch.cuda.empty_cache()
    print(f"[hierarchy DONE] {out_dir} in {time.monotonic()-t0:.1f}s", flush=True)


def task_fit125m(args: argparse.Namespace) -> None:
    """Fit 32,768 -> 262,144 -> 1,048,576 spherical e-means centroids on a multi-million-row fp16 sample."""
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sizes = [int(x) for x in args.sizes.split(",")]
    t0 = time.monotonic()

    V_np = np.load(args.vecs_npy)
    n, d = V_np.shape
    print(f"[fit125m] Loaded sample {V_np.shape} {V_np.dtype}", flush=True)
    V_gpu = torch.from_numpy(V_np).to("cuda", dtype=torch.float16)
    del V_np

    prev_gpu = None
    prev_k = None
    for idx_s, k in enumerate(sizes):
        c_p = out_dir / f"c_{k}.f32.npy"
        if c_p.exists():
            C = np.load(c_p)
            print(f"  [k={k}] already exists, loaded.", flush=True)
        else:
            C, tr = fit_spherical_centroids_gpu(V_gpu, k, seed=100 + idx_s, epochs=3)
            np.save(c_p, C)
            (out_dir / f"c_{k}.meta.json").write_text(json.dumps({"k": k, "n_sample": n, "trainer": tr}, indent=2))
        C_gpu = torch.from_numpy(C).to("cuda", dtype=torch.float16)
        if prev_gpu is not None:
            par_p = out_dir / f"p_{k}_{prev_k}.i32.npy"
            if not par_p.exists():
                par, _ = exact_topk_gpu(C_gpu, prev_gpu, k=15, q_chunk=4096)
                np.save(par_p, par)
                print(f"  [parent links {k} -> {prev_k}] saved {par.shape}", flush=True)
        prev_gpu = C_gpu
        prev_k = k
        torch.cuda.empty_cache()

    print(f"[fit125m DONE] {out_dir} in {time.monotonic()-t0:.1f}s", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True, choices=["embed", "hierarchy", "fit125m"])
    ap.add_argument("--parquet", default="")
    ap.add_argument("--text-col", default="title")
    ap.add_argument("--model", default="denseon", choices=list(MODEL_SPECS.keys()))
    ap.add_argument("--max-len", type=int, default=128)
    ap.add_argument("--out-npy", default="")
    ap.add_argument("--vecs-npy", default="")
    ap.add_argument("--query-idx-npy", default="")
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--sizes", default="4096,16384")
    ap.add_argument("--seeds", default="0,1")
    args = ap.parse_args()

    if args.task == "embed":
        task_embed(args)
    elif args.task == "hierarchy":
        task_hierarchy(args)
    elif args.task == "fit125m":
        task_fit125m(args)


if __name__ == "__main__":
    main()
