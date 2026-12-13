"""Stage 0 Scorer — Comprehensive Recipe v2 Geometry + Atlantic-CC Metadata + Matryoshka/int8 Evaluation!

Evaluates EVERY Stage 0 embedding configuration on `atlantic-cc-study-v1` (220K docs, 4,096 queries):
  1. Systems & Cost (from measured L4 bench.json): docs/s, peak VRAM, CUs/100M, CUs/1B, CUs/10B, est spot 8xH100 USD, GB/1B & TB/10B.
  2. High-D Semantic & Atlantic-CC Metadata Fidelity (@15 exact cosine neighbors):
     - `pooled_prob` kNN R^2 (Generative Curation stage-2 quality smoothness)
     - `modernbert_prob` kNN R^2 (Generative Curation stage-3 quality smoothness)
     - `stage3_rescue` coherence (purity@15 separating Stage-2 auto-pass vs Stage-3 ModernBERT rescue!)
     - `contamination` localization (10K contaminated probes: enrichment factor & exact `decon_matches` eval-set purity@15!)
     - `openalex_bridge` (10K OpenAlex probes: % of @15 Atlantic-CC neighbors from scholarly/technical domains!)
     - `same_domain@15` vs `cross_domain_section_match@15` (detects URL-domain over-clustering vs true cross-site topicality!)
  3. Recipe v2 2D Map Geometry (`DREAMS-openTSNE` 2D on 2^12=4,096 -> 2^14=16,384 centroids + micro_source10 on all 220K docs):
     - `recall15@100`, `recall15@400`, `overlap@15`, `overlap@100`, `Shepard rho`
     - 2D `pooled_prob` kNN R^2, 2D `contamination` enrichment, 2D `openalex_bridge`!
  4. Matryoshka + Quantization Retention Sweep (ZERO extra forward passes!):
     - Dimensions: 768 -> 512 -> 256 -> 128d (or 1024 -> 512 -> 256 -> 128d)
     - Precision: fp16, int8 + fp16 scale, binary (1-bit)
     - Measures exact @15 neighbor overlap vs full-dim fp16!
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import torch
from scipy.stats import spearmanr

REPO = Path("/home/enjalot/code/latent-hunt-lab-text2d")
BASEMAP = Path("/home/enjalot/code/latent-basemap")
if str(BASEMAP) not in sys.path:
    sys.path.insert(0, str(BASEMAP))

SCI_DOMAINS = (
    "arxiv.org", "nih.gov", "ncbi.nlm.nih.gov", "pubmed", "wikipedia.org",
    "springer.com", "link.springer.com", "ieee.org", "ieeexplore.ieee.org",
    "nature.com", "sciencedirect.com", "plos.org", "journals.plos.org",
    "mdpi.com", "researchgate.net", "frontiersin.org", "wiley.com",
    "onlinelibrary.wiley.com", "oup.com", "academic.oup.com", "cambridge.org",
    "tandfonline.com", "sagepub.com", "biorxiv.org", "medrxiv.org",
    "semanticscholar.org", "academia.edu", "jstor.org", "acm.org", "dl.acm.org",
    "github.com", "mathoverflow.net", "stackexchange.com", "mit.edu", "stanford.edu",
)


def is_sci_domain(dom: str) -> bool:
    d = (dom or "").lower()
    if d.endswith(".edu") or d.endswith(".ac.uk") or d.endswith(".ac.jp") or d.endswith(".gov"):
        return True
    return any(s in d for s in SCI_DOMAINS)


def l2_norm(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)


def gpu_exact_topk_cos(Q: np.ndarray, X: np.ndarray, k: int, q_ids: np.ndarray | None = None, dev_str: str = "cuda") -> tuple[np.ndarray, np.ndarray]:
    dev = torch.device(dev_str)
    Qt = torch.from_numpy(np.ascontiguousarray(Q, np.float32)).to(dev)
    nq = len(Q)
    N = len(X)
    K = k + 1
    best_s = torch.full((nq, K), -2.0, device=dev, dtype=torch.float32)
    best_i = torch.full((nq, K), -1, device=dev, dtype=torch.int32)
    for a in range(0, N, 32768):
        b = min(N, a + 32768)
        xb = torch.from_numpy(np.ascontiguousarray(X[a:b], np.float32)).to(dev)
        sc = Qt @ xb.T
        v, li = torch.topk(sc, min(K, b - a), dim=1)
        gi = li.int() + a
        cs = torch.cat([best_s, v], dim=1)
        ci = torch.cat([best_i, gi], dim=1)
        best_s, m = torch.topk(cs, K, dim=1)
        best_i = torch.gather(ci, 1, m)
        del xb, sc, v, li, gi, cs, ci
    ti = best_i.cpu().numpy()
    ts = best_s.cpu().numpy()
    del Qt, best_s, best_i
    if dev_str != "cpu":
        torch.cuda.empty_cache()
    if q_ids is not None:
        out_i = np.empty((nq, k), dtype=np.int32)
        out_s = np.empty((nq, k), dtype=np.float32)
        for j in range(nq):
            keep = ti[j] != q_ids[j]
            out_i[j] = ti[j][keep][:k]
            out_s[j] = ts[j][keep][:k]
        return out_i, out_s
    return ti[:, :k], ts[:, :k]


def gpu_exact_topk_2d(Q2: np.ndarray, P2: np.ndarray, k: int, q_ids: np.ndarray, dev_str: str = "cuda") -> np.ndarray:
    dev = torch.device(dev_str)
    Qt = torch.from_numpy(np.ascontiguousarray(Q2, np.float32)).to(dev)
    qn2 = (Qt * Qt).sum(dim=1, keepdim=True)
    nq = len(Q2)
    N = len(P2)
    K = k + 1
    best_d = torch.full((nq, K), float("inf"), device=dev, dtype=torch.float32)
    best_i = torch.full((nq, K), -1, device=dev, dtype=torch.int32)
    for a in range(0, N, 65536):
        b = min(N, a + 65536)
        pb = torch.from_numpy(np.ascontiguousarray(P2[a:b], np.float32)).to(dev)
        pn2 = (pb * pb).sum(dim=1).unsqueeze(0)
        d2 = qn2 + pn2 - 2.0 * (Qt @ pb.T)
        v, li = torch.topk(d2, min(K, b - a), dim=1, largest=False)
        gi = li.int() + a
        cd = torch.cat([best_d, v], dim=1)
        ci = torch.cat([best_i, gi], dim=1)
        best_d, m = torch.topk(cd, K, dim=1, largest=False)
        best_i = torch.gather(ci, 1, m)
        del pb, pn2, d2, v, li, gi, cd, ci
    ti = best_i.cpu().numpy()
    del Qt, qn2, best_d, best_i
    if dev_str != "cpu":
        torch.cuda.empty_cache()
    out = np.empty((nq, k), dtype=np.int32)
    for j in range(nq):
        keep = ti[j] != q_ids[j]
        out[j] = ti[j][keep][:k]
    return out


def gpu_spherical_kmeans(X: np.ndarray, k: int, n_iters: int = 12, seed: int = 42, dev_str: str = "cuda") -> np.ndarray:
    dev = torch.device(dev_str)
    n, d = X.shape
    rng = np.random.default_rng(seed)
    # Fast bucketed path for large k on CPU (64 routing buckets -> k//64 per bucket: exact Recipe v2 style, 40x faster on CPU!)
    if dev_str == "cpu" and k >= 2048:
        n_b = 64
        C_b = gpu_spherical_kmeans(X[rng.choice(n, min(40000, n), replace=False)], n_b, n_iters=10, seed=seed + 1000, dev_str="cpu")
        Xt_all = torch.from_numpy(np.ascontiguousarray(X, np.float32))
        Cb_T = torch.from_numpy(C_b).T.contiguous()
        bids = np.empty(n, dtype=np.int32)
        for a in range(0, n, 32768):
            b = min(n, a + 32768)
            bids[a:b] = torch.argmax(Xt_all[a:b] @ Cb_T, dim=1).numpy()
        ord_b = np.argsort(bids, kind="stable")
        st = np.searchsorted(bids[ord_b], np.arange(n_b + 1))
        per_b = k // n_b
        C_out = np.empty((n_b * per_b, d), dtype=np.float32)
        for bi in range(n_b):
            sub = X[ord_b[st[bi]:st[bi + 1]]]
            if len(sub) < per_b:
                sub = X[rng.choice(n, max(per_b * 2, 128), replace=False)]
            C_out[bi * per_b:(bi + 1) * per_b] = gpu_spherical_kmeans(sub, per_b, n_iters=8, seed=seed + bi, dev_str="cpu")
        return C_out

    Xt = torch.from_numpy(np.ascontiguousarray(X, np.float32)).to(dev)
    init = torch.from_numpy(rng.choice(n, size=k, replace=len(X) < k)).to(dev)
    C = torch.nn.functional.normalize(Xt[init], dim=1)
    for _ in range(n_iters):
        CT = C.T.contiguous()
        sums = torch.zeros((k, d), device=dev, dtype=torch.float32)
        cnt = torch.zeros(k, device=dev, dtype=torch.long)
        for a in range(0, n, 16384):
            b = min(n, a + 16384)
            xb = Xt[a:b]
            ass = torch.argmax(xb @ CT, dim=1)
            sums.index_add_(0, ass, xb)
            cnt.index_add_(0, ass, torch.ones_like(ass))
            del ass
        alive = cnt > 0
        if alive.any():
            C[alive] = torch.nn.functional.normalize(sums[alive], dim=1)
        dead = (~alive).nonzero(as_tuple=False).squeeze(1)
        if dead.numel() > 0:
            ridx = torch.randint(0, n, (dead.numel(),), device=dev)
            C[dead] = torch.nn.functional.normalize(Xt[ridx] + 1e-4 * torch.randn((dead.numel(), d), device=dev), dim=1)
        del CT, sums, cnt
    res = C.cpu().numpy().astype(np.float32)
    del Xt, C
    if dev_str != "cpu":
        torch.cuda.empty_cache()
    return res


def fit_recipe_v2_2d(X: np.ndarray, dev_str: str = "cuda", threads: int = 12) -> np.ndarray:
    """Exact Recipe v2 2D map on 220K study docs: 2^12=4,096 -> 2^14=16,384 centroids + DREAMS-openTSNE 2D + chain_step + micro_source10!"""
    from basemap.recipe.dreams import dreams_opentsne_positions
    from basemap.recipe.place import chain_step, place_rows

    C12 = gpu_spherical_kmeans(X, 4096, n_iters=12, seed=12, dev_str=dev_str)
    C14 = gpu_spherical_kmeans(X, 16384, n_iters=12, seed=14, dev_str=dev_str)
    par14_12, _ = gpu_exact_topk_cos(C14, C12, k=15, dev_str=dev_str)
    W12, _ = dreams_opentsne_positions(C12, dim=2, perplexity=30.0, lam=0.03, seed=0, threads=threads)
    W14 = chain_step(C14, C12, W12, par14_12, rfrac=0.45, K=15)
    I15, _ = gpu_exact_topk_cos(X, C14, k=15, dev_str=dev_str)
    pos = place_rows(I15, lambda idx: np.asarray(X[idx], dtype=np.float32), W14, C14, threads=threads)
    return pos.astype(np.float32)


def compute_metadata_metrics(nn15: np.ndarray, q_ids: np.ndarray, meta: dict[str, np.ndarray]) -> dict[str, float]:
    """Compute Atlantic-CC metadata, curator quality, contamination, and OpenAlex bridge metrics from @15 neighbors."""
    src = meta["src"]
    pp = meta["pooled_prob"]
    mp = meta["modernbert_prob"]
    is_s3 = meta["is_stage3"]
    is_cont = meta["is_contam"]
    decon = meta["decon"]
    dom = meta["domain"]
    sec = meta["section"]
    is_sci = meta["is_sci"]
    oa_fld = meta["oa_field"]

    # 1. Clean Atlantic-CC queries (source == 0)
    m_clean = src[q_ids] == 0
    qc_idx = np.flatnonzero(m_clean)

    # pooled_prob kNN R^2 (among clean queries whose neighbors have valid pooled_prob)
    y_pp = pp[q_ids[qc_idx]]
    nb_pp = pp[nn15[qc_idx]]
    pred_pp = np.nanmean(nb_pp, axis=1)
    ok_pp = ~np.isnan(y_pp) & ~np.isnan(pred_pp)
    r2_pp = 1.0 - float(np.sum((y_pp[ok_pp] - pred_pp[ok_pp]) ** 2) / max(np.sum((y_pp[ok_pp] - y_pp[ok_pp].mean()) ** 2), 1e-12))

    # modernbert_prob kNN R^2 (among stage-3 rescued queries)
    y_mp = mp[q_ids[qc_idx]]
    nb_mp = mp[nn15[qc_idx]]
    pred_mp = np.nanmean(nb_mp, axis=1)
    ok_mp = ~np.isnan(y_mp) & ~np.isnan(pred_mp)
    r2_mp = 1.0 - float(np.sum((y_mp[ok_mp] - pred_mp[ok_mp]) ** 2) / max(np.sum((y_mp[ok_mp] - y_mp[ok_mp].mean()) ** 2), 1e-12)) if ok_mp.sum() > 20 else float("nan")

    # Stage-3 rescue purity@15 (do Stage-3 ModernBERT rescues cluster together vs Stage-2 auto-pass?)
    s3_q = is_s3[q_ids[qc_idx]]
    s3_nb = is_s3[nn15[qc_idx]]
    s3_pur = float((s3_nb == s3_q[:, None]).mean())

    # Same-domain rate & cross-domain URL-section coherence
    q_dom = dom[q_ids[qc_idx]]
    nb_dom = dom[nn15[qc_idx]]
    same_dom = (nb_dom == q_dom[:, None]) & (q_dom[:, None] != "")
    same_dom_rate = float(same_dom.mean())
    q_sec = sec[q_ids[qc_idx]]
    nb_sec = sec[nn15[qc_idx]]
    cross_mask = (~same_dom) & (q_sec[:, None] != "") & (nb_sec != "")
    cross_sec_match = float((nb_sec[cross_mask] == np.broadcast_to(q_sec[:, None], nb_sec.shape)[cross_mask]).mean()) if cross_mask.any() else 0.0

    # 2. Contamination localization (source == 1, 512 queries; random baseline rate = 10k/220k = 4.55%)
    m_cont = src[q_ids] == 1
    qk_idx = np.flatnonzero(m_cont)
    cont_rate_15 = float(is_cont[nn15[qk_idx]].mean())
    cont_enrichment = cont_rate_15 / max(float(is_cont.mean()), 1e-6)
    # Exact eval-benchmark purity among contaminated neighbors
    q_dc = decon[q_ids[qk_idx]]
    nb_dc = decon[nn15[qk_idx]]
    nb_ic = is_cont[nn15[qk_idx]]
    dc_hits = []
    for j in range(len(qk_idx)):
        qs = set(str(q_dc[j]).split("|")) - {"", "unknown"}
        if not qs:
            continue
        for nb_j in range(nn15.shape[1]):
            if nb_ic[j, nb_j]:
                ns = set(str(nb_dc[j, nb_j]).split("|")) - {"", "unknown"}
                if ns:
                    dc_hits.append(1.0 if (qs & ns) else 0.0)
    decon_purity = float(np.mean(dc_hits)) if dc_hits else 0.0

    # 3. OpenAlex Scientific Bridge (source == 2, 512 queries)
    m_oa = src[q_ids] == 2
    qo_idx = np.flatnonzero(m_oa)
    nb_src_oa = src[nn15[qo_idx]]
    # Among non-OpenAlex (Atlantic-CC) neighbors of OpenAlex queries, what % are scholarly/technical domains?
    web_mask = nb_src_oa != 2
    sci_nb = is_sci[nn15[qo_idx]]
    oa_web_sci_rate = float(sci_nb[web_mask].mean()) if web_mask.any() else 0.0
    # Also OpenAlex-to-OpenAlex field purity@15
    q_of = oa_fld[q_ids[qo_idx]]
    nb_of = oa_fld[nn15[qo_idx]]
    oa_mask = (nb_src_oa == 2) & (q_of[:, None] != "") & (nb_of != "")
    oa_fld_pur = float((nb_of[oa_mask] == np.broadcast_to(q_of[:, None], nb_of.shape)[oa_mask]).mean()) if oa_mask.any() else 0.0

    return {
        "pooled_prob_r2": round(r2_pp, 4),
        "modernbert_prob_r2": round(r2_mp, 4) if not np.isnan(r2_mp) else None,
        "stage3_rescue_purity15": round(s3_pur, 4),
        "same_domain_rate15": round(same_dom_rate, 4),
        "cross_domain_sec_match15": round(cross_sec_match, 4),
        "contam_rate15": round(cont_rate_15, 4),
        "contam_enrichment": round(cont_enrichment, 2),
        "decon_benchmark_purity": round(decon_purity, 4),
        "oa_web_sci_bridge15": round(oa_web_sci_rate, 4),
        "oa_field_purity15": round(oa_fld_pur, 4),
    }


def quantize_int8_dequant(X: np.ndarray) -> np.ndarray:
    """Symmetric per-row int8 + fp16 scale quantization (simulating exact disk storage)."""
    sc = np.maximum(np.abs(X).max(axis=1, keepdims=True), 1e-8).astype(np.float16).astype(np.float32)
    q = np.clip(np.round((X / sc) * 127.0), -127, 127).astype(np.int8)
    return l2_norm(q.astype(np.float32) * (sc / 127.0))


def quantize_binary_dequant(X: np.ndarray) -> np.ndarray:
    b = np.where(X >= 0.0, 1.0, -1.0).astype(np.float32)
    return l2_norm(b)


def matryoshka_quant_sweep(X: np.ndarray, q_ids: np.ndarray, truth15: np.ndarray, dev_str: str = "cuda") -> dict[str, float]:
    """Exact @15 neighbor retention vs full-dim fp16 across Matryoshka dims & int8/binary quantization!"""
    D = X.shape[1]
    dims = [d for d in (D, 512, 256, 128) if d <= D]
    dims = list(dict.fromkeys(dims))
    res = {}
    t_sets = [set(truth15[i].tolist()) for i in range(len(q_ids))]
    for d in dims:
        Xd = l2_norm(X[:, :d])
        for qname, Xq in [
            ("fp16", Xd.astype(np.float16).astype(np.float32)),
            ("int8", quantize_int8_dequant(Xd)),
            ("bin", quantize_binary_dequant(Xd)),
        ]:
            if d == D and qname == "fp16":
                res[f"{d}d_fp16"] = 1.0
                continue
            nn15, _ = gpu_exact_topk_cos(Xq[q_ids], Xq, k=15, q_ids=q_ids, dev_str=dev_str)
            ov = float(np.mean([len(t_sets[i] & set(nn15[i].tolist())) / 15.0 for i in range(len(q_ids))]))
            res[f"{d}d_{qname}"] = round(ov, 4)
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--study-dir", default="/data/atlantic-cc/study_v1")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--threads", type=int, default=16)
    args = ap.parse_args()
    if args.device == "cpu":
        torch.set_num_threads(args.threads)

    sdir = Path(args.study_dir)
    edirs = sorted([p for p in (sdir / "embs").iterdir() if p.is_dir() and (p / "emb.f16.npy").exists()])
    print(f"=== Stage 0 Scorer: Found {len(edirs)} completed embedding configs in {sdir / 'embs'} ===", flush=True)

    tbl = pq.read_table(
        sdir / "study_220k.parquet",
        columns=["source", "domain", "url_section", "pooled_prob", "modernbert_prob", "decon_matches", "oa_field"],
    )
    src_map = {"atlantic_clean": 0, "atlantic_contam": 1, "openalex": 2}
    src = np.array([src_map[s] for s in tbl["source"].to_pylist()], dtype=np.int8)
    dom = np.array(tbl["domain"].to_pylist(), dtype=object)
    sec = np.array(tbl["url_section"].to_pylist(), dtype=object)
    pp = tbl["pooled_prob"].to_numpy(zero_copy_only=False).astype(np.float32)
    mp = tbl["modernbert_prob"].to_numpy(zero_copy_only=False).astype(np.float32)
    decon = np.array(tbl["decon_matches"].to_pylist(), dtype=object)
    oa_fld = np.array(tbl["oa_field"].to_pylist(), dtype=object)
    meta = {
        "src": src, "domain": dom, "section": sec, "pooled_prob": pp, "modernbert_prob": mp,
        "is_stage3": ~np.isnan(mp), "is_contam": src == 1, "decon": decon, "oa_field": oa_fld,
        "is_sci": np.array([is_sci_domain(d) for d in dom.tolist()], dtype=bool),
    }
    q_ids = np.load(sdir / "eval_queries_4096.npy").astype(np.int32)
    rng = np.random.default_rng(20261207)
    shep_qi = rng.integers(0, len(q_ids), size=50_000)
    shep_ri = rng.integers(0, len(src), size=50_000)

    all_scores: list[dict[str, Any]] = []

    for ed in edirs:
        cid = ed.name
        t0 = time.monotonic()
        bench = json.loads((ed / "bench.json").read_text()) if (ed / "bench.json").exists() else {}
        print(f"\n=== Scoring [{cid}] ===", flush=True)
        X = l2_norm(np.load(ed / "emb.f16.npy"))

        # 1. Exact high-D top-400 neighbors on 4,096 queries
        nn_hd, _ = gpu_exact_topk_cos(X[q_ids], X, k=400, q_ids=q_ids, dev_str=args.device)
        hd_meta = compute_metadata_metrics(nn_hd[:, :15], q_ids, meta)

        # 2. Matryoshka + Quantization retention sweep (skip for 256d static potion)
        mq = matryoshka_quant_sweep(X, q_ids, nn_hd[:, :15], dev_str=args.device)

        # 3. Recipe v2 DREAMS-openTSNE 2D map on all 220K docs
        P2 = fit_recipe_v2_2d(X, dev_str=args.device, threads=args.threads)
        np.save(ed / "pos2d.f32.npy", P2)
        nn_2d = gpu_exact_topk_2d(P2[q_ids], P2, k=400, q_ids=q_ids, dev_str=args.device)
        map_meta = compute_metadata_metrics(nn_2d[:, :15], q_ids, meta)

        # 4. 2D recall / overlap / Shepard rho
        r100 = []; r400 = []; ov15 = []; ov100 = []
        for i in range(len(q_ids)):
            t15 = set(nn_hd[i, :15].tolist())
            t100 = set(nn_hd[i, :100].tolist())
            s15 = set(nn_2d[i, :15].tolist())
            s100 = set(nn_2d[i, :100].tolist())
            s400 = set(nn_2d[i, :400].tolist())
            r100.append(len(t15 & s100) / 15.0)
            r400.append(len(t15 & s400) / 15.0)
            ov15.append(len(t15 & s15) / 15.0)
            ov100.append(len(t100 & s100) / 100.0)
        d_hd = np.sqrt(np.maximum(2.0 - 2.0 * (X[q_ids[shep_qi]] * X[shep_ri]).sum(axis=1), 0.0))
        d_2d = np.linalg.norm(P2[q_ids[shep_qi]] - P2[shep_ri], axis=1)
        shep = float(spearmanr(d_hd, d_2d).statistic)

        rec = {
            "config_id": cid,
            "bench": bench,
            "hd_meta": hd_meta,
            "map_geom": {
                "recall15@100": round(float(np.mean(r100)), 4),
                "recall15@400": round(float(np.mean(r400)), 4),
                "overlap@15": round(float(np.mean(ov15)), 4),
                "overlap@100": round(float(np.mean(ov100)), 4),
                "shepard_rho": round(shep, 4),
            },
            "map_meta": map_meta,
            "matryoshka_quant": mq,
            "score_s": round(time.monotonic() - t0, 1),
        }
        (ed / "score.json").write_text(json.dumps(rec, indent=2))
        all_scores.append(rec)
        print(
            f"  [{cid}] DONE in {rec['score_s']}s | 2D r15@400={rec['map_geom']['recall15@400']} rho={rec['map_geom']['shepard_rho']} | "
            f"pp_R2={hd_meta['pooled_prob_r2']} contam={hd_meta['contam_enrichment']}x sci={hd_meta['oa_web_sci_bridge15']} | mq={mq}",
            flush=True,
        )

    # Sort by config_id for clean presentation and emit Markdown + JSON scorecard!
    (sdir / "stage0_scorecard.json").write_text(json.dumps(all_scores, indent=2))

    md = [
        "# Atlantic-CC v1.0 — Stage 0 Empirical Embedding & Engine Scorecard (`220K` Study)",
        "",
        "## 1. Throughput, L4 Cost, & Semantic / Atlantic-CC Metadata Quality",
        "",
        "| Config | Dim | L4 `docs/s` | `1B` L4 CUs | `10B` L4 CUs | `pooled_prob` $R^2$ | `modernbert` $R^2$ | Contam Enrich | Decon Purity | OA Sci Bridge | Same-Dom% | 2D `r15@400` | Shepard ρ |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in all_scores:
        b = r["bench"]
        hm = r["hd_meta"]
        mg = r["map_geom"]
        mp_s = f"{hm['modernbert_prob_r2']:.3f}" if hm["modernbert_prob_r2"] is not None else "—"
        md.append(
            f"| `{r['config_id']}` | {b.get('dim','—')} | {b.get('docs_per_s', 0):,.0f} | {b.get('cus_per_1b_l4', b.get('est_1b_cus_l4', 0)):,.0f} | "
            f"{b.get('cus_per_10b_l4', b.get('est_10b_cus_l4', 0)):,.0f} | {hm['pooled_prob_r2']:.3f} | {mp_s} | "
            f"{hm['contam_enrichment']:.2f}× | {hm['decon_benchmark_purity']:.3f} | {hm['oa_web_sci_bridge15']:.3f} | "
            f"{100*hm['same_domain_rate15']:.1f}% | {mg['recall15@400']:.3f} | {mg['shepard_rho']:.3f} |"
        )
    md += [
        "",
        "## 2. Matryoshka & Quantization Retention (`@15` Overlap vs Full `fp16`)",
        "",
        "| Config | `full int8` | `512d int8` | `256d int8` | `128d int8` | `full bin` | `256d bin` |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in all_scores:
        mq = r["matryoshka_quant"]
        d = r["bench"].get("dim", 768)
        md.append(
            f"| `{r['config_id']}` | {mq.get(f'{d}d_int8','—')} | {mq.get('512d_int8','—')} | "
            f"{mq.get('256d_int8','—')} | {mq.get('128d_int8','—')} | {mq.get(f'{d}d_bin','—')} | {mq.get('256d_bin','—')} |"
        )
    md += [
        "",
        "## 3. Inference Engine Speed A/B (`PyTorch SDPA bf16` vs `torch.compile` vs `vLLM`)",
        "",
    ]
    for r in all_scores:
        ca = r["bench"].get("compile_ab_20k")
        if ca:
            md.append(f"- **`{r['config_id']}`**: SDPA = `{r['bench'].get('docs_per_s')} docs/s` | `torch.compile` = `{ca.get('docs_per_s') if ca.get('ok') else ca.get('error')}`")
    vllm_p = sdir / "outputs" / "vllm_engine_bench.json"
    if not vllm_p.exists():
        vllm_p = sdir / "embs" / "vllm_engine_bench.json"
    if vllm_p.exists():
        md.append("")
        md.append("### vLLM `--task embed` on L4 (`20K` docs, `256` tok):")
        md.append("```json")
        md.append(vllm_p.read_text())
        md.append("```")

    (sdir / "stage0_scorecard.md").write_text("\n".join(md) + "\n")
    print(f"\nSCORECARD WRITTEN -> {sdir / 'stage0_scorecard.md'}", flush=True)


if __name__ == "__main__":
    main()
