"""Eval-Contamination Taxonomy & Tier Priority Resolver for Atlantic-CC (1.35M contaminated docs).

Replaces naive `decon_matches.split("|")[0]` truncation with a fast cached resolver:
  - Priority: Tier 1 (Reasoning/Math/Code) > Tier 2 (Knowledge/QA/NLU) > Tier 4 (Perplexity/Holdout)
  - Super-Leak Detection: Tier 3 when >= 3 distinct non-holdout (Tier 1/2) canonical suites match
  - Throughput: >500K rows/s via dict/LRU memoization over unique pipe-delimited strings
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

TAXONOMY_PATH = Path("/data/atlantic-cc/assets_v1/decon_taxonomy.json")

LEAK_TIER_VOCAB = [
    "Tier 1: Reasoning/Math/Code",
    "Tier 2: Knowledge/QA/NLU",
    "Tier 3: Multi-Suite Super-Leak (3+)",
    "Tier 4: Paloma Perplexity Holdout",
]

_DEFAULT_TAGS: dict[str, dict[str, Any]] = {}
_SUITE_TIER: dict[str, int] = {}
_LOADED = False


def _ensure_loaded(taxonomy_path: Path = TAXONOMY_PATH) -> None:
    global _LOADED, _DEFAULT_TAGS, _SUITE_TIER
    if _LOADED:
        return
    if taxonomy_path.exists():
        data = json.loads(taxonomy_path.read_text())
        _DEFAULT_TAGS = data.get("tags", {})
        for _, info in _DEFAULT_TAGS.items():
            cs = info.get("canonical_suite", "")
            lt = int(info.get("leak_tier", 2))
            if cs:
                prev = _SUITE_TIER.get(cs, 9)
                if lt < prev:
                    _SUITE_TIER[cs] = lt
    _LOADED = True


def _fallback_classify_tag(tag: str) -> tuple[str, str, int, int]:
    """Deterministic fallback when taxonomy JSON is unavailable (e.g. isolated unit tests).
    Returns (canonical_suite, human_label, leak_tier, release_year).
    """
    tl = tag.lower().strip()
    if tl.startswith("paloma_"):
        lbl = "Paloma " + tag[7:].replace("_", " ").replace("-", " ").title()[:20]
        return "Paloma", lbl, 4, 2024
    if tl.startswith("uncheatable_"):
        lbl = "Uncheatable " + tag[12:].replace("_", " ").title()[:16]
        return "UncheatableEval", lbl, 4, 2024
    if any(k in tl for k in ("wikitext", "lambada", "pile_", "c4_", "dolma_")):
        return tag.split("_")[0].title(), tag[:28], 4, 2020
    if any(k in tl for k in ("gsm8k", "math", "humaneval", "mbpp", "arc_", "arc-", "bbh", "gpqa", "mmlu_pro", "logieval", "logiqa", "terminal", "scicode", "theorem", "livecode", "hle", "agieval_lsat", "minerva", "mgsm")):
        if "mmlu_pro" in tl:
            return "MMLU-Pro", "MMLU-Pro", 1, 2024
        if "gsm8k" in tl:
            return "GSM8K", "GSM8K", 1, 2021
        if "math" in tl and "mathqa" not in tl:
            return "MATH", "MATH", 1, 2021
        if "humaneval" in tl:
            return "HumanEval", "HumanEval", 1, 2021
        if "gpqa" in tl:
            return "GPQA", "GPQA", 1, 2023
        if "bbh" in tl:
            return "BBH", "BBH", 1, 2022
        if "logieval" in tl:
            return "LogiEval", "LogiEval", 1, 2023
        if "logiqa" in tl:
            return "LogiQA", "LogiQA", 1, 2020
        return tag.split("_")[0].upper()[:24], tag[:28], 1, 2022
    if "mmlu" in tl:
        return "MMLU", "MMLU", 2, 2021
    if "squad" in tl:
        return "SQuAD", "SQuAD", 2, 2016
    if "qnli" in tl:
        return "QNLI", "QNLI", 2, 2019
    if "hellaswag" in tl:
        return "HellaSwag", "HellaSwag", 2, 2019
    if "triviaqa" in tl:
        return "TriviaQA", "TriviaQA", 2, 2017
    if "med_concepts_qa" in tl:
        return "MedConceptsQA", "MedConceptsQA", 2, 2024
    if "lima" == tl:
        return "LIMA", "LIMA", 2, 2023
    return tag[:24], tag[:28], 2, 2021


def get_tag_info(tag: str) -> dict[str, Any]:
    _ensure_loaded()
    info = _DEFAULT_TAGS.get(tag)
    if info is not None:
        return info
    cs, hl, lt, ry = _fallback_classify_tag(tag)
    return {
        "canonical_suite": cs,
        "human_label": hl,
        "leak_tier": lt,
        "release_year": ry,
        "category": "Perplexity/Holdout" if lt == 4 else ("Reasoning/Math" if lt == 1 else "Knowledge/QA"),
    }


def get_suite_tier(suite_or_label: str) -> int:
    _ensure_loaded()
    if suite_or_label in _SUITE_TIER:
        return _SUITE_TIER[suite_or_label]
    if suite_or_label.startswith("Paloma") or suite_or_label.startswith("Uncheatable"):
        return 4
    return 2


# Rank order for tie-breaking among tags within the same tier (higher priority first)
_TIER_PRIORITY_MAP = {1: 0, 2: 1, 4: 2}


@lru_cache(maxsize=65536)
def resolve_decon_match(decon_str: str | None) -> tuple[str, str, int, str]:
    """Resolve a pipe-delimited `decon_matches` string.

    Returns (primary_suite_or_label, display_ev, leak_tier_idx, leak_tier_label):
      - Tier 1 > Tier 2 > Tier 4 priority for `primary`
      - Tier 3 (`leak_tier_idx == 2`) triggered when >= 3 distinct non-Tier-4 canonical suites hit
      - For Tier 4 (Paloma / UncheatableEval), `primary` uses concise `human_label` (e.g. `Paloma C4 100 Domains`)
        so individual Paloma corpora stay distinguishable, while Tier 1/2 aggregate at `canonical_suite` (e.g. `MMLU-Pro`).
    """
    _ensure_loaded()
    raw = (decon_str or "").strip()
    if not raw:
        return ("Unknown", "Unknown", 3, LEAK_TIER_VOCAB[3])

    tags = [t.strip() for t in raw.split("|") if t.strip()]
    if not tags:
        return ("Unknown", "Unknown", 3, LEAK_TIER_VOCAB[3])

    parsed = []
    non_holdout_suites: list[str] = []
    seen_non_holdout = set()
    all_suites: list[str] = []
    seen_all = set()

    for idx, tag in enumerate(tags):
        info = get_tag_info(tag)
        cs = str(info.get("canonical_suite") or tag)
        hl = str(info.get("human_label") or cs)
        lt = int(info.get("leak_tier", 2))
        cnt = int(info.get("count", 0))
        if cs not in seen_all:
            seen_all.add(cs)
            all_suites.append(cs)
        if lt != 4 and cs not in seen_non_holdout:
            seen_non_holdout.add(cs)
            non_holdout_suites.append(cs)
        # Primary bucket key: canonical_suite for Tier 1/2; human_label for Tier 4 holdouts
        ev_key = hl if lt == 4 else cs
        # Sort priority: (tier_rank (0=T1,1=T2,2=T4), -tag_count, original_order)
        parsed.append((_TIER_PRIORITY_MAP.get(lt, 1), -cnt, idx, lt, cs, hl, ev_key))

    parsed.sort(key=lambda x: (x[0], x[1], x[2]))
    best = parsed[0]
    best_tier = best[3]
    primary_key = best[6][:48]

    # Compute leak_tier_idx
    if len(non_holdout_suites) >= 3:
        tier_idx = 2  # Tier 3: Multi-Suite Super-Leak (3+)
    elif best_tier == 1:
        tier_idx = 0  # Tier 1: Reasoning/Math/Code
    elif best_tier == 2:
        tier_idx = 1  # Tier 2: Knowledge/QA/NLU
    else:
        tier_idx = 3  # Tier 4: Paloma Perplexity Holdout

    n_extra = len(all_suites) - 1
    if n_extra > 0:
        disp = f"{primary_key} (+{n_extra} more)"
    else:
        disp = primary_key
    return (primary_key, disp[:64], tier_idx, LEAK_TIER_VOCAB[tier_idx])


def build_priority_ev_vocab(
    ev_counts: dict[str, int],
    max_values: int = 32,
    min_tier12_slots: int = 24,
) -> list[str]:
    """Select top `max_values` eval_match facet labels, guaranteeing top Tier 1/2 suites first."""
    _ensure_loaded()
    tier12: list[tuple[int, int, str]] = []
    tier4: list[tuple[int, str]] = []
    for k, c in ev_counts.items():
        if not k or k == "Unknown":
            continue
        t = get_suite_tier(k)
        if t in (1, 2):
            tier12.append((t, -int(c), k))
        else:
            tier4.append((-int(c), k))

    # Sort Tier 1/2 by count descending (preserving all top suites before Tier 4!)
    tier12.sort(key=lambda x: (x[1], x[0], x[2]))
    tier4.sort(key=lambda x: (x[0], x[1]))

    # Keep all Tier 1/2 up to max_values (at least min_tier12_slots if available), then backfill with Tier 4
    chosen_t12 = [k for _, _, k in tier12[:max(min_tier12_slots, max_values - min(len(tier4), max_values - min_tier12_slots))]]
    # Explicitly guarantee at least min_tier12_slots (or all available Tier 1/2 if fewer), leaving room for top Tier 4
    if len(tier12) > min_tier12_slots and len(tier4) > 0:
        n_t4 = min(len(tier4), max_values - min_tier12_slots)
        n_t12 = max_values - n_t4
        chosen = [k for _, _, k in tier12[:n_t12]] + [k for _, k in tier4[:n_t4]]
    else:
        chosen = [k for _, _, k in tier12] + [k for _, k in tier4]
        chosen = chosen[:max_values]
    return chosen
