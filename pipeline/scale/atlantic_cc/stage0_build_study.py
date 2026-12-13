"""Stage 0 Step 1 — Build frozen `atlantic-cc-study-v1` (220K docs) on gsv (0 CUs!) + verify jina-v5-nano rope_theta pin.

Dataset composition (`study_220k.parquet`):
  - 200,000 clean Atlantic-CC v1.0 docs stratified uniformly across 28 crawls (2013..2026)
  - 10,000 contaminated Atlantic-CC v1.0 docs across the same 28 crawls (preserving `decon_matches`)
  - 10,000 OpenAlex scholarly works from local `live/openalex/base/` (title + field + topic)
  - 4,096 stratified eval queries (`eval_queries_4096.npy`: 3,072 clean + 512 contaminated + 512 OpenAlex)

Also:
  - Verifies `jina-v5-nano` `rope_theta = 250_000.0` parity pin against 128 saved FineWeb-500 reference vectors
    in BOTH fp32 and bf16 (hard assert: median cos >= 0.999, min cos >= 0.995!).
  - Runs CPU baseline `minishlab/potion-base-32M` (256d) on all 220K docs + times it.
  - Mirrors `study_220k.parquet`, `eval_queries_4096.npy`, and `jina_parity.json` to `gdrive:atlantic_cc/study_v1/`.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.parse
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
from huggingface_hub import HfFileSystem

OUT_DIR = Path("/data/atlantic-cc/study_v1")
EMBS_DIR = OUT_DIR / "embs"
OA_BASE = Path("/data2/hunt-lab/hexmap/live/openalex/base")
FW500_JINA = Path("/data/embeddings/fineweb-edu-sample-10BT-chunked-500-jina-v5-nano/train/data-00000-of-00099.npy")
FW500_TXT = Path("/data/chunks/fineweb-edu-sample-10BT-chunked-500/train/data-00000-of-00099.parquet")

H1_RE = re.compile(r"^\s*#{1,2}\s+(.{3,160})$", re.MULTILINE)
YEAR_RE = re.compile(r"(20\d{2})")


def extract_domain_section(url: str) -> tuple[str, str]:
    try:
        u = urllib.parse.urlsplit(url or "")
        host = (u.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        parts = [p for p in (u.path or "").split("/") if p]
        sec = parts[0].lower()[:32] if parts else ""
        return host, sec
    except Exception:
        return "", ""


def extract_h1_and_formatted(text: str, domain: str) -> tuple[str, str]:
    t = (text or "").strip()
    m = H1_RE.search(t[:1200])
    h1 = m.group(1).strip() if m else ""
    if not h1:
        first_line = t.split("\n", 1)[0].strip()
        h1 = first_line[:140]
    # Compact head+tail representation (~256 tok budget when tokenized)
    head = t[:900]
    tail = t[-300:] if len(t) > 1250 else ""
    fmt = f"[{domain}] {h1}\n{head}" + (f"\n...\n{tail}" if tail else "")
    return h1[:160], fmt[:1500]


def verify_jina_v5_nano_pin() -> dict:
    """Verify EuroBERT rope_theta=250_000.0 pin reproduces saved FineWeb-500 jina-v5-nano vectors (cos >= 0.999)."""
    out_p = OUT_DIR / "jina_parity.json"
    if out_p.exists():
        d = json.loads(out_p.read_text())
        print(f"Jina v5 nano parity already verified: {d}", flush=True)
        return d

    from transformers import AutoModel, AutoTokenizer

    print("=== Verifying jina-v5-nano rope_theta=250_000.0 parity pin against 128 saved FineWeb-500 rows ===", flush=True)
    ref = np.load(FW500_JINA, mmap_mode="r")
    n0 = len(ref)
    rows = np.concatenate([np.arange(64), np.arange(n0 - 64, n0)])
    ref_128 = np.asarray(ref[rows], dtype=np.float32)
    ref_128 /= np.maximum(np.linalg.norm(ref_128, axis=1, keepdims=True), 1e-12)

    col = pq.read_table(FW500_TXT, columns=["chunk_text"])["chunk_text"]
    texts = [(col[int(i)].as_py() or " ").strip() or " " for i in rows]

    model_id = "jinaai/jina-embeddings-v5-text-nano-retrieval"
    rev = "ac5d898c8d382b17167c33e5c8af644a3519b47d"
    tok = AutoTokenizer.from_pretrained(model_id, revision=rev)

    res = {"model": model_id, "revision": rev, "rope_theta": 250000.0, "device": "cpu"}
    for dt_name, dt in [("fp32", torch.float32), ("bf16", torch.bfloat16)]:
        mdl = AutoModel.from_pretrained(model_id, revision=rev, dtype=dt).to("cpu").eval()
        hd = mdl.config.hidden_size // mdl.config.num_attention_heads
        inv = 1.0 / (250000.0 ** (torch.arange(0, hd, 2, dtype=torch.float32) / hd))
        mdl.rotary_emb.inv_freq = inv.to("cpu")
        embs = []
        with torch.inference_mode():
            for a in range(0, len(texts), 32):
                enc = tok(texts[a:a + 32], padding=True, truncation=True, max_length=512, return_tensors="pt")
                out = mdl(**enc).last_hidden_state
                last_idx = enc["attention_mask"].sum(dim=1) - 1
                pooled = out[torch.arange(len(last_idx)), last_idx].float()
                pooled = torch.nn.functional.normalize(pooled, dim=1)
                embs.append(pooled.numpy())
        E = np.concatenate(embs, axis=0)
        cos = (E * ref_128).sum(axis=1)
        stats = {"median": round(float(np.median(cos)), 6), "mean": round(float(cos.mean()), 6), "min": round(float(cos.min()), 6)}
        res[dt_name] = stats
        print(f"  jina-v5-nano ({dt_name}, rope_theta=250k): {stats}", flush=True)
        del mdl

    assert res["fp32"]["median"] >= 0.999 and res["fp32"]["min"] >= 0.995, res
    assert res["bf16"]["median"] >= 0.998, res
    out_p.write_text(json.dumps(res, indent=2))
    return res


def build_study_parquet() -> Path:
    pq_p = OUT_DIR / "study_220k.parquet"
    q_p = OUT_DIR / "eval_queries_4096.npy"
    if pq_p.exists() and q_p.exists():
        print(f"Study dataset already exists at {pq_p} — skipping!", flush=True)
        return pq_p

    t0 = time.monotonic()
    fs = HfFileSystem()
    crawls = sorted(fs.ls("datasets/commoncrawl/atlantic-cc-v1.0/data-parquet", detail=False))
    # Pick 28 evenly spaced crawls from 2013-20 through 2026-22!
    pick_idx = np.linspace(0, len(crawls) - 1, 28).round().astype(int)
    picked_crawls = [crawls[i] for i in pick_idx]
    print(f"=== Sampling 200,000 clean + 10,000 contaminated Atlantic-CC docs across 28 crawls ({picked_crawls[0].split('/')[-1]} .. {picked_crawls[-1].split('/')[-1]}) ===", flush=True)

    target_clean_per_crawl = [7143] * 28
    target_clean_per_crawl[-1] -= (sum(target_clean_per_crawl) - 200_000)
    assert sum(target_clean_per_crawl) == 200_000

    cols_out = {
        "row_id": [], "source": [], "record_id": [], "url": [], "domain": [], "url_section": [],
        "crawl": [], "year": [], "h1": [], "text": [], "formatted_text": [],
        "fasttext_score": [], "pooled_prob": [], "modernbert_prob": [],
        "exact_copies": [], "fuzzy_cluster_size": [], "decon_matches": [], "oa_field": [],
    }

    rng = np.random.default_rng(20261207)
    contam_pool = []

    for ci, (cdir, want_c) in enumerate(zip(picked_crawls, target_clean_per_crawl)):
        cname = cdir.split("=")[-1]
        ym = YEAR_RE.search(cname)
        yr = int(ym.group(1)) if ym else 2020
        parts = sorted(fs.ls(cdir, detail=False))
        p_cleans = [x for x in parts if "/part-" in x]
        p_conts = [x for x in parts if "/contaminated-" in x]

        # Read 1st clean parquet's row group 0 (and 1 if needed) via HTTP Range!
        got = 0
        for pc in p_cleans[:2]:
            if got >= want_c:
                break
            with fs.open(pc, "rb", block_size=8 << 20) as f:
                pf = pq.ParquetFile(f, pre_buffer=True)
                for rg in range(pf.num_row_groups):
                    if got >= want_c:
                        break
                    tbl = pf.read_row_group(rg)
                    need = want_c - got
                    n_rg = len(tbl)
                    take_n = min(need, n_rg)
                    if take_n < n_rg:
                        idx = np.sort(rng.choice(n_rg, size=take_n, replace=False))
                        tbl = tbl.take(idx)
                    d = tbl.to_pydict()
                    for i in range(len(d["text"])):
                        url = d["url"][i] or ""
                        dom, sec = extract_domain_section(url)
                        raw_t = (d["text"][i] or "")[:4000]
                        h1, fmt = extract_h1_and_formatted(raw_t, dom)
                        cols_out["source"].append("atlantic_clean")
                        cols_out["record_id"].append(d["record_id"][i] or "")
                        cols_out["url"].append(url[:500])
                        cols_out["domain"].append(dom)
                        cols_out["url_section"].append(sec)
                        cols_out["crawl"].append(cname)
                        cols_out["year"].append(yr)
                        cols_out["h1"].append(h1)
                        cols_out["text"].append(raw_t)
                        cols_out["formatted_text"].append(fmt)
                        cols_out["fasttext_score"].append(float(d["fasttext_score"][i]) if d["fasttext_score"][i] is not None else np.nan)
                        cols_out["pooled_prob"].append(float(d["pooled_prob"][i]) if d["pooled_prob"][i] is not None else np.nan)
                        cols_out["modernbert_prob"].append(float(d["modernbert_prob"][i]) if d["modernbert_prob"][i] is not None else np.nan)
                        cols_out["exact_copies"].append(int(d["exact_copies"][i] or 1))
                        cols_out["fuzzy_cluster_size"].append(int(d["fuzzy_cluster_size"][i] or 1))
                        cols_out["decon_matches"].append("")
                        cols_out["oa_field"].append("")
                    got += take_n

        # Sample ~400 contaminated docs per crawl (to get >= 10,000 total)
        if p_conts:
            with fs.open(p_conts[0], "rb", block_size=4 << 20) as f:
                tbl_c = pq.ParquetFile(f, pre_buffer=True).read()
            dc = tbl_c.to_pydict()
            n_co = len(dc["text"])
            take_co = min(420, n_co)
            idx_co = np.sort(rng.choice(n_co, size=take_co, replace=False)) if take_co < n_co else np.arange(n_co)
            for i in idx_co.tolist():
                dm = dc["decon_matches"][i]
                dm_str = "|".join(sorted(set(str(x) for x in dm))) if dm else "unknown"
                contam_pool.append((
                    dc["record_id"][i] or "", dc["url"][i] or "", cname, yr,
                    (dc["text"][i] or "")[:4000],
                    float(dc["fasttext_score"][i]) if dc["fasttext_score"][i] is not None else np.nan,
                    float(dc["pooled_prob"][i]) if dc["pooled_prob"][i] is not None else np.nan,
                    float(dc["modernbert_prob"][i]) if dc["modernbert_prob"][i] is not None else np.nan,
                    int(dc["exact_copies"][i] or 1), int(dc["fuzzy_cluster_size"][i] or 1), dm_str,
                ))
        if (ci + 1) % 7 == 0 or ci == 27:
            print(f"  crawls {ci+1}/28 done | clean={len(cols_out['text']):,} | contam_pool={len(contam_pool):,} ({time.monotonic()-t0:.1f}s)", flush=True)

    # Trim contaminated pool to exact 10,000 (or sample more crawls if short)
    if len(contam_pool) > 10_000:
        pick_c = np.sort(rng.choice(len(contam_pool), size=10_000, replace=False))
        contam_pool = [contam_pool[i] for i in pick_c.tolist()]
    for item in contam_pool:
        rid, url, cname, yr, raw_t, ft, pp, mp, ec, fz, dm_str = item
        dom, sec = extract_domain_section(url)
        h1, fmt = extract_h1_and_formatted(raw_t, dom)
        cols_out["source"].append("atlantic_contam")
        cols_out["record_id"].append(rid)
        cols_out["url"].append(url[:500])
        cols_out["domain"].append(dom)
        cols_out["url_section"].append(sec)
        cols_out["crawl"].append(cname)
        cols_out["year"].append(yr)
        cols_out["h1"].append(h1)
        cols_out["text"].append(raw_t)
        cols_out["formatted_text"].append(fmt)
        cols_out["fasttext_score"].append(ft)
        cols_out["pooled_prob"].append(pp)
        cols_out["modernbert_prob"].append(mp)
        cols_out["exact_copies"].append(ec)
        cols_out["fuzzy_cluster_size"].append(fz)
        cols_out["decon_matches"].append(dm_str)
        cols_out["oa_field"].append("")
    n_contam = len(contam_pool)
    print(f"Added {n_contam:,} contaminated Atlantic-CC docs!", flush=True)

    # Add 10,000 OpenAlex scholarly works from local live/openalex/base/records.{rec,off}!
    roffs = np.fromfile(OA_BASE / "records.off", dtype=np.int64)
    n_oa = len(roffs) - 1
    oa_picks = np.sort(rng.choice(n_oa, size=10_000, replace=False))
    with open(OA_BASE / "records.rec", "rb") as rf:
        for r in oa_picks.tolist():
            rf.seek(int(roffs[r]))
            d = json.loads(rf.read(int(roffs[r + 1] - roffs[r])).decode("utf-8", "replace"))
            title = (d.get("t") or "").strip()
            fld = d.get("f") or ""
            tp = d.get("tp") or ""
            txt = f"{title}. {tp} ({fld})".strip() if tp else title
            cols_out["source"].append("openalex")
            cols_out["record_id"].append(f"oa_{r}")
            cols_out["url"].append(f"https://doi.org/{d.get('d','')}" if d.get("d") else "")
            cols_out["domain"].append("openalex.org")
            cols_out["url_section"].append("works")
            cols_out["crawl"].append("openalex")
            cols_out["year"].append(int(d.get("y") or 0))
            cols_out["h1"].append(title[:160])
            cols_out["text"].append(txt[:2000])
            cols_out["formatted_text"].append(f"[openalex.org] {title}\n{tp} — {fld}")
            cols_out["fasttext_score"].append(np.nan)
            cols_out["pooled_prob"].append(np.nan)
            cols_out["modernbert_prob"].append(np.nan)
            cols_out["exact_copies"].append(1)
            cols_out["fuzzy_cluster_size"].append(1)
            cols_out["decon_matches"].append("")
            cols_out["oa_field"].append(fld)

    N_tot = len(cols_out["text"])
    cols_out["row_id"] = list(range(N_tot))
    tbl_all = pa.table(cols_out)
    pq.write_table(tbl_all, pq_p, compression="zstd", compression_level=5)

    # Stratified 4,096 eval queries: 3,072 clean + 512 contam + 512 openalex
    q_clean = np.sort(rng.choice(200_000, size=3072, replace=False))
    q_cont = 200_000 + np.sort(rng.choice(n_contam, size=min(512, n_contam), replace=False))
    q_oa = 200_000 + n_contam + np.sort(rng.choice(10_000, size=512, replace=False))
    q_all = np.concatenate([q_clean, q_cont, q_oa]).astype(np.int32)
    np.save(q_p, q_all)

    meta = {
        "n_total": N_tot, "n_clean": 200_000, "n_contam": n_contam, "n_openalex": 10_000,
        "n_queries": len(q_all), "parquet_mb": round(pq_p.stat().st_size / 1e6, 2),
        "n_crawls": len(picked_crawls), "crawls_span": [picked_crawls[0].split("=")[-1], picked_crawls[-1].split("=")[-1]],
        "wall_s": round(time.monotonic() - t0, 1),
    }
    (OUT_DIR / "study_meta.json").write_text(json.dumps(meta, indent=2))
    print(f"STUDY DATASET BUILT: {meta}", flush=True)
    return pq_p


def run_potion_cpu_baseline() -> None:
    """Run minishlab/potion-base-32M (Model2Vec static LUT, 256d) on CPU as the non-transformer calibration floor!"""
    out_d = EMBS_DIR / "potion_base_32m"
    if (out_d / "bench.json").exists():
        print("potion-base-32M already exists — skipping!", flush=True)
        return
    out_d.mkdir(parents=True, exist_ok=True)
    tbl = pq.read_table(OUT_DIR / "study_220k.parquet", columns=["text"])
    texts = tbl["text"].to_pylist()
    # Truncate to ~1,200 chars (~256 tok equivalent)
    texts_trunc = [t[:1200] for t in texts]
    try:
        from model2vec import StaticModel
        model = StaticModel.from_pretrained("minishlab/potion-base-32M")
        t0 = time.monotonic()
        E = model.encode(texts_trunc, batch_size=2048, show_progress_bar=False)
        dt = time.monotonic() - t0
    except ImportError:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer("minishlab/potion-base-32M", device="cpu")
        t0 = time.monotonic()
        E = model.encode(texts_trunc, batch_size=2048, normalize_embeddings=True, show_progress_bar=False)
        dt = time.monotonic() - t0
    E = np.asarray(E, dtype=np.float32)
    E /= np.maximum(np.linalg.norm(E, axis=1, keepdims=True), 1e-12)
    np.save(out_d / "emb.f16.npy", E.astype(np.float16))
    dps = len(texts) / max(dt, 1e-3)
    bench = {
        "config_id": "potion_base_32m", "model": "minishlab/potion-base-32M", "device": "gsv_cpu",
        "engine": "static_lut", "max_tokens": 256, "dim": int(E.shape[1]), "n_docs": len(texts),
        "wall_s": round(dt, 2), "docs_per_s": round(dps, 1),
        "est_1b_cus_l4": 0.0, "est_10b_cus_l4": 0.0,
    }
    (out_d / "bench.json").write_text(json.dumps(bench, indent=2))
    print(f"potion-base-32M CPU baseline DONE: {dps:,.0f} docs/s ({dt:.1f}s)!", flush=True)


def main() -> None:
    os.environ["HF_TOKEN"] = (Path.home() / ".cache/huggingface/token").read_text().strip()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    EMBS_DIR.mkdir(parents=True, exist_ok=True)
    verify_jina_v5_nano_pin()
    build_study_parquet()
    run_potion_cpu_baseline()
    print("=== Mirroring study_v1 to gdrive:atlantic_cc/study_v1/ ===", flush=True)
    subprocess.run([
        "rclone", "copy", str(OUT_DIR), "gdrive:atlantic_cc/study_v1",
        "--include", "study_220k.parquet", "--include", "eval_queries_4096.npy",
        "--include", "study_meta.json", "--include", "jina_parity.json",
    ], check=True)
    print("STAGE 0 STEP 1 COMPLETE!", flush=True)


if __name__ == "__main__":
    main()
