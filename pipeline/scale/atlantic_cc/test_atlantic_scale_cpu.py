"""CPU Regression Suite for Atlantic-CC Scale Pipeline (ACC-0..ACC-3).

Runs 100% on CPU (`CUDA_VISIBLE_DEVICES=""`) without touching GPU or /archive.
"""
from __future__ import annotations

import ast
import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "pipeline"))

from scale.atlantic_cc import decon_taxonomy as DT
from scale.atlantic_cc import metadata_clean as MC


def test_int64_global_row_indexing_above_2_5b():
    """Verify synthetic global row offsets > 2^31-1 (N = 2,500,000,050) do not overflow int32."""
    n_contam = 1_349_408
    N = 2_500_000_050
    assert N > (1 << 31) - 1

    # Simulate select_top_medoids_wave output local clean indices near end of 2.5B clean split
    local_clean = np.array([0, 100_000_000, 2_147_483_647, N - n_contam - 1], dtype=np.int64)
    cl_r = local_clean.astype(np.int64) + np.int64(n_contam)
    assert cl_r.dtype == np.int64
    assert int(cl_r[-1]) == N - 1
    assert int(cl_r[2]) == 2_147_483_647 + n_contam > (1 << 31)

    fw_p4_path = REPO / "pipeline/scale/colab_fineweb1b/run_phase4_gsv.py"
    import importlib.util
    spec = importlib.util.spec_from_file_location("_fw_p4_test", str(fw_p4_path))
    fw_p4 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fw_p4)

    # Test merge_balanced_medoids preserves int64 refs > 2^31
    nc = 3
    cl_c = np.array([0.9, 0.8, 0.7], dtype=np.float32)
    cl_s = np.array([0, 1, 2, 3], dtype=np.int64)
    co_r = np.array([42], dtype=np.int64)
    co_c = np.array([0.95], dtype=np.float32)
    co_s = np.array([0, 0, 1, 1], dtype=np.int64)
    sel_coll, sel_ref, sel_starts, _ = fw_p4.merge_balanced_medoids(
        [(0, cl_r[:3], cl_c, cl_s), (1, co_r, co_c, co_s)],
        nc=nc, cap_pure=64, cap_mixed=64, quota_each=32,
    )
    assert sel_ref.dtype == np.int64
    assert int(sel_ref.max()) == 2_147_483_647 + n_contam
    assert len(sel_starts) == nc + 1

    # Simulate shard binary search at offset > 2^31
    ord_ref = np.argsort(sel_ref, kind="stable")
    sorted_refs = sel_ref[ord_ref].astype(np.int64, copy=False)
    a_b = 2_147_483_640 + n_contam
    n_b = 500_000
    lo_m = int(np.searchsorted(sorted_refs, a_b, side="left"))
    hi_m = int(np.searchsorted(sorted_refs, a_b + n_b, side="left"))
    assert hi_m - lo_m == 1
    loc = int(sorted_refs[lo_m]) - a_b
    assert loc == 7


def test_decon_taxonomy_priority_and_superleak():
    """Verify Tier 1 > Tier 2 > Tier 4 priority and Tier 3 (3+ non-Paloma suites) detection."""
    # Paloma first in string, but Tier 1 MATH + Tier 2 SQuAD present -> picks MATH (Tier 1)
    pk, disp, tidx, tlbl = DT.resolve_decon_match("paloma_c4_100_domains|squad_completion|hendrycks_math_algebra")
    assert tidx == 0
    assert "Tier 1" in tlbl
    assert "MATH" in pk or "math" in pk.lower()

    # Paloma + Tier 2 QNLI -> picks QNLI (Tier 2)
    pk2, disp2, tidx2, tlbl2 = DT.resolve_decon_match("paloma_c4_en|qnli|squad_completion")
    assert tidx2 == 1
    assert "Tier 2" in tlbl2
    assert "Paloma" not in pk2
    assert "+2 more" in disp2

    # 3+ distinct non-Paloma suites -> Tier 3 Super-Leak
    pk3, disp3, tidx3, tlbl3 = DT.resolve_decon_match("paloma_c4_en|leaderboard_mmlu_pro|mmlu_high_school_us_history|qnli|squad_completion")
    assert tidx3 == 2
    assert "Tier 3" in tlbl3
    assert "MMLU-Pro" in pk3

    # Pure Paloma -> Tier 4
    pk4, _, tidx4, tlbl4 = DT.resolve_decon_match("paloma_c4_100_domains|paloma_mc4")
    assert tidx4 == 3
    assert "Tier 4" in tlbl4

    # Priority ev_vocab keeps Tier 1/2 ahead of Paloma
    ev_counts = {f"Suite{i}": 100 - i for i in range(26)}
    ev_counts["Paloma C4 100 Domains"] = 500_000
    vocab = DT.build_priority_ev_vocab(ev_counts, max_values=32, min_tier12_slots=24)
    assert len(vocab) <= 32
    assert vocab.index("Suite0") < vocab.index("Paloma C4 100 Domains")


def test_clean_h1_and_snippet_quality_and_speed():
    """Verify >= 90% chrome repair & >= 100K rows/s speed on real/gold fixtures."""
    cases = [
        ("install", "Click to install PyTorch 2.5 with CUDA 12.4 on Linux.", "https://pytorch.org/get-started/locally/", "pytorch.org"),
        ("325", "Deep learning optimization guide for transformers.", "https://example.com/posts/deep-learning-optimization", "example.com"),
        ("Monday, July 23, 2012", "Congress debated the new energy bill on Monday afternoon.", "https://news.example.com/2012/07/energy-bill-debate.html", "news.example.com"),
        ("| | Login | Register |", "Frequently asked questions about thyroid health.", "https://thyroidclinic.com/faq/thyroid-health-guide", "thyroidclinic.com"),
        ("[![Build](https://img.shields.io/badge/x.svg)](https://ci.org) [Fast Vector Search](https://github.com/org/repo)", "# Fast Vector Search\nHigh-speed HNSW index in Rust.", "https://github.com/org/repo", "github.com"),
        ("CRISPR Gene Editing - Wikipedia", "# CRISPR Gene Editing - Wikipedia\nCRISPR is a family of DNA sequences found in bacteria.", "https://en.wikipedia.org/wiki/CRISPR_gene_editing", "en.wikipedia.org"),
    ]
    for h1, sn, u, d in cases:
        ch, cs = MC.clean_h1_and_snippet(h1, sn, u, d)
        assert 4 <= len(ch) <= 120
        assert len(cs) <= 220
        assert not MC._is_junk_h1(ch, d), f"Failed to clean {h1!r} -> {ch!r}"
        assert "[![" not in cs and not cs.startswith("#")

    # Speed check (>= 100K rows/s)
    batch = cases * 20_000  # 120,000 rows
    t0 = time.monotonic()
    for h1, sn, u, d in batch:
        MC.clean_h1_and_snippet(h1, sn, u, d)
    dt = time.monotonic() - t0
    rps = len(batch) / max(dt, 1e-6)
    assert rps >= 100_000, f"Too slow: {rps:,.0f} rows/s < 100,000"

    # Also verify gold benchmark artifact if present
    bench_p = Path("/data/atlantic-cc/assets_v1/metadata_clean_benchmark.json")
    if bench_p.exists():
        b = json.loads(bench_p.read_text())
        assert b["overall_clean_after_pct"] >= 90.0


def test_domain_registry_12_sectors():
    """Verify all 12 Web Sectors are present and classified accurately."""
    assert len(MC.SECTOR_VOCAB) == 12
    samples = [
        ("arxiv.org", "Academic & Science"),
        ("github.com", "Software & Developer"),
        ("pubmed.ncbi.nlm.nih.gov", "Medicine & Health"),
        ("justice.gov", "Government, Law & Civic"),
        ("en.wikipedia.org", "Encyclopedias & Reference"),
        ("uk.reuters.com", "News & Journalism"),
        ("reddit.com", "Forums, Q&A & Communities"),
        ("myblog.blogspot.com", "Blogs & Personal Publishing"),
        ("amazon.com", "Commerce, Products & Reviews"),
        ("espn.com", "Arts, Culture, Entertainment & Sports"),
        ("khanacademy.org", "Education & Tutorials"),
    ]
    for dom, expected in samples:
        sid, sec, _ = MC.classify_domain(dom)
        assert sid >= 0
        assert sec == expected, f"{dom} -> {sec} != {expected}"

    reg_p = Path("/data/atlantic-cc/assets_v1/domain_registry.json")
    if reg_p.exists():
        reg = json.loads(reg_p.read_text())
        assert reg["registered_domains_count"] >= 5000
        assert len(reg["sector_domain_counts"]) == 12


def test_scripts_ast_repo_paths_and_configs():
    """Verify no dead latent-hunt-lab-text2d paths remain, AST parses cleanly, and TOMLs have 7 facets."""
    scripts = [
        REPO / "pipeline/scale/atlantic_cc/build_a1_hexmap.py",
        REPO / "pipeline/scale/atlantic_cc/build_1b_hexmap.py",
        REPO / "pipeline/scale/atlantic_cc/atlctl.py",
        REPO / "pipeline/scale/atlantic_cc/rung_export_hf.py",
        REPO / "pipeline/scale/atlantic_cc/decon_taxonomy.py",
        REPO / "pipeline/scale/atlantic_cc/metadata_clean.py",
        REPO / "pipeline/scale/atlantic_cc/opq_concept_lens.py",
    ]
    for p in scripts:
        txt = p.read_text()
        assert "latent-hunt-lab-text2d" not in txt, f"Dead path in {p}"
        ast.parse(txt, filename=str(p))

    import tomllib
    for cfg_name in ("atlantic100m_gsv.toml", "atlantic1b_gsv.toml"):
        cfg = tomllib.loads((REPO / "configs" / cfg_name).read_text())
        facet_keys = [f["key"] for f in cfg["facets"]]
        for req in ("year", "sector", "domain", "quality", "duplication", "leak_tier", "eval_match"):
            assert req in facet_keys, f"Missing facet {req} in {cfg_name}"
