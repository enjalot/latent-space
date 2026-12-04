"""5-tier acoustic naming overhaul for LAION-Audio-XL 365M (ultra-low CPU/RAM footprint).

Fixes all three naming root causes:
  1. Uses the actual LEAF of `tax_l3` (after last '/') instead of left-truncating prefixes like
     "Music/World - regional music" or "Sound effects - designed sounds".
  2. Resolves ALL 254 ISO-639-3 languages from `meta/lang_id.u8.npy` via `pycountry` into clean
     human language names (no more "Other languages" or "Non-English speech").
  3. Uses the 10.4M rich `short_caption`s in `meta/medoid_records.parquet`:
     - `--stage cells`    : $0, ~60s, 1 core, ~3 GB RAM -> builds 1,046,727 distinct cell names
                            combining leaf taxonomy + dominant ISO language + district-contrastive
                            TF-IDF phrases from each cell's 10 medoid captions, plus district evidence.
     - `--stage deepseek` : ~$0.65, network I/O bound (<2% CPU on gsv) -> DeepSeek V4 Flash
                            sibling-contrastive naming for 32,760 districts, 1,800 regions,
                            ~220 sub-families, and 45 families (explicitly anti-Western-centric).
     - `--stage bake`     : ~20s, 2 cores -> lightweight rebake of ONLY names/labels/districts/celltext
                            (leaves borders, blocks, facets, far pyramids, and Opus audio untouched).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import json
import math
import os
import re
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pycountry
import requests

REPO = Path("/home/enjalot/code/latent-hunt-lab-text2d")
sys.path.insert(0, str(REPO / "pipeline"))

BUILD = Path("/data2/hunt-lab/hexmap/build/audioxl365m")
BUNDLE = Path("/data2/hunt-lab/hexmap/audioxl365m")
WORK_BASE = BUILD / "base"
TEXT_DIR = WORK_BASE / "text"
NAME_WORK = BUILD / "naming_v2"
CONFIG_PATH = REPO / "configs" / "audioxl365m_gsv.toml"

# Clean human language names for tricky ISO-639-3 codes (all 254 resolve via pycountry)
LANG_OVERRIDES = {
    "cmn": "Mandarin",
    "zho": "Chinese",
    "yue": "Cantonese",
    "wuu": "Wu Chinese",
    "nan": "Min Nan",
    "hak": "Hakka",
    "ara": "Arabic",
    "arb": "Arabic",
    "arz": "Egyptian Arabic",
    "apc": "Levantine Arabic",
    "fas": "Persian",
    "pes": "Persian",
    "ell": "Greek",
    "swa": "Swahili",
    "swh": "Swahili",
    "nno": "Norwegian",
    "nob": "Norwegian",
    "nor": "Norwegian",
    "msa": "Malay",
    "zsm": "Malay",
    "ind": "Indonesian",
    "tgl": "Tagalog",
    "fil": "Filipino",
    "hat": "Haitian Creole",
    "pcm": "Nigerian Pidgin",
    "mri": "Māori",
    "hye": "Armenian",
    "kat": "Georgian",
    "aze": "Azerbaijani",
    "azj": "Azerbaijani",
    "uzb": "Uzbek",
    "kaz": "Kazakh",
    "kir": "Kyrgyz",
    "pus": "Pashto",
    "pan": "Punjabi",
    "ori": "Odia",
    "nep": "Nepali",
    "sin": "Sinhala",
    "khm": "Khmer",
    "mya": "Burmese",
    "bod": "Tibetan",
    "mon": "Mongolian",
    "lav": "Latvian",
    "est": "Estonian",
    "sqi": "Albanian",
    "hbs": "Serbo-Croatian",
    "srp": "Serbian",
    "hrv": "Croatian",
    "bos": "Bosnian",
    "slv": "Slovenian",
    "slk": "Slovak",
    "ces": "Czech",
    "cym": "Welsh",
    "gle": "Irish",
    "gla": "Scottish Gaelic",
    "eus": "Basque",
    "cat": "Catalan",
    "glg": "Galician",
    "afr": "Afrikaans",
    "amh": "Amharic",
    "orm": "Oromo",
    "som": "Somali",
    "hau": "Hausa",
    "yor": "Yoruba",
    "ibo": "Igbo",
    "zul": "Zulu",
    "xho": "Xhosa",
    "kin": "Kinyarwanda",
    "mlg": "Malagasy",
    "jav": "Javanese",
    "sun": "Sundanese",
    "ceb": "Cebuano",
    "ilo": "Ilocano",
    "war": "Waray",
    "bik": "Bikol",
    "eng": "English",
    "spa": "Spanish",
    "fra": "French",
    "deu": "German",
    "ita": "Italian",
    "por": "Portuguese",
    "rus": "Russian",
    "ukr": "Ukrainian",
    "pol": "Polish",
    "nld": "Dutch",
    "swe": "Swedish",
    "dan": "Danish",
    "fin": "Finnish",
    "tur": "Turkish",
    "heb": "Hebrew",
    "hin": "Hindi",
    "ben": "Bengali",
    "urd": "Urdu",
    "tam": "Tamil",
    "tel": "Telugu",
    "mar": "Marathi",
    "guj": "Gujarati",
    "kan": "Kannada",
    "mal": "Malayalam",
    "tha": "Thai",
    "vie": "Vietnamese",
    "jpn": "Japanese",
    "kor": "Korean",
    "lat": "Latin",
    "bre": "Breton",
    "kur": "Kurdish",
    "ckb": "Kurdish",
    "kmr": "Kurdish",
    "grn": "Guaraní",
    "que": "Quechua",
    "aym": "Aymara",
    "lao": "Lao",
    "tgk": "Tajik",
    "tuk": "Turkmen",
    "bel": "Belarusian",
    "bul": "Bulgarian",
    "mkd": "Macedonian",
    "ron": "Romanian",
    "hun": "Hungarian",
    "lit": "Lithuanian",
    "isl": "Icelandic",
    "mlt": "Maltese",
    "bak": "Bashkir",
    "tat": "Tatar",
    "chv": "Chuvash",
    "sah": "Yakut",
}


def build_lang_names(vocab_langs: list[str]) -> list[str]:
    out = [""]
    for code in vocab_langs[1:]:
        if code in LANG_OVERRIDES:
            out.append(LANG_OVERRIDES[code])
            continue
        hit = pycountry.languages.get(alpha_3=code) or pycountry.languages.get(bibliographic=code)
        if hit:
            name = re.sub(r"\s*\([^)]*\)", "", hit.name).strip()
            name = name.split(",")[0].strip()
            out.append(name)
        else:
            out.append(code.upper())
    return out


# Generic audio caption stopwords for district-contrastive TF-IDF phrase extraction
AUD_STOP = set("""
a an and the of in on with for to by at from or as is are its it this that their his her was were be been being
have has had not but into than then there these those which who whom whose what when where why how can could may
might shall should will would do does did done using used use based via between among within without during after
before under over about against through toward towards some any all each both more most other such no nor only own
same so too very while also then just even still well much many few
audio clip sound sounds sounding heard hear hearing noise noises noisy background ambient ambience recording
recorded track music musical song songs speech speaking speaks spoken speaker voice voices vocal vocals person
people man woman male female someone human delivers delivering delivery talks talking talk says saying said
followed follows begins beginning starts starting ends ending continues continuous steady repeated repeating
repeatedly various several multiple different distinct brief short long low high soft loud gentle faint quiet
clear crisp sharp deep light heavy fast slow quick sudden rhythmic rhythm tone tones pitch pitched
""".split())
_TOK_RE = re.compile(r"[A-Za-z][A-Za-z'\-]{2,}")


def clean_tax_leaf(raw_l3: str, dom_lang: str = "") -> str:
    """Extract the concrete leaf from `tax_l3`, stripping Western-centric & redundant prefixes."""
    if not raw_l3:
        return ""
    parts = [p.strip() for p in raw_l3.split("/") if p.strip()]
    leaf = parts[-1]
    # Clean double-spaced hyphens ("Bhangra  -  Punjabi dhol music" -> "Bhangra / Punjabi dhol")
    leaf = re.sub(r"\s+-\s+", " / ", leaf)
    leaf = re.sub(r"\s+", " ", leaf).strip()

    # Strip Western-centric / generic catch-all phrases
    leaf = re.sub(r"^(?:Unidentified\s+)?Non-English\s+", "", leaf, flags=re.I)
    leaf = re.sub(r"\bWorld\s*/\s*regional music\b", "Regional music", leaf, flags=re.I)
    leaf = re.sub(r"\bconversational speech\b", "conversation", leaf, flags=re.I)
    leaf = re.sub(r"\baccent conversation\b", "accent speech", leaf, flags=re.I)
    leaf = re.sub(r"\bbroadcast news speech\b", "broadcast news", leaf, flags=re.I)
    leaf = re.sub(r"\bmonologue\s*/\s*narration\b", "monologue", leaf, flags=re.I)
    leaf = re.sub(r"\bsound effects?\b", "", leaf, flags=re.I)
    leaf = re.sub(r"\s+music$", "", leaf, flags=re.I) if len(leaf) > 18 else leaf
    leaf = re.sub(r"\s+", " ", leaf).strip(" /-,")

    # If leaf has "A / B", prefer the more specific/compact half when >28 chars
    if " / " in leaf and len(leaf) > 28:
        a, b = [x.strip() for x in leaf.split(" / ", 1)]
        leaf = b if (4 <= len(b) <= 28 and len(a) > 16) else a

    # Inject real dominant language if taxonomy is generic or doesn't mention it yet
    if dom_lang:
        low_leaf = leaf.lower()
        low_lang = dom_lang.lower()
        generic_speech = any(
            k in low_leaf
            for k in ("monologue", "narration", "broadcast", "conversation", "speech", "dialogue", "lecture",
                      "commentary", "singing", "vocal", "pop", "folk", "ballad", "regional", "multi-language", "chant", "sermon", "interview", "podcast", "radio")
        )
        if generic_speech and low_lang not in low_leaf:
            if "multi-language" in low_leaf:
                leaf = re.sub(r"multi-language\s*", f"{dom_lang} ", leaf, flags=re.I).strip()
            elif "regional" in low_leaf:
                leaf = f"{dom_lang} {leaf.replace('Regional', '').strip()}"
            else:
                leaf = f"{dom_lang} {leaf[0].lower() + leaf[1:]}" if leaf else dom_lang
    return leaf[:36].strip()


_DANGLING_END = {
    "and", "or", "of", "with", "in", "on", "to", "for", "the", "a", "an",
    "by", "at", "from", "into", "over", "under", "through", "between",
}


def strip_dangling_tail(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip(" ·,-/:;()&")
    parts = s.split(" ")
    while len(parts) > 1 and parts[-1].lower().strip(" ·,-/:;()&") in _DANGLING_END:
        parts.pop()
    return " ".join(parts).strip(" ·,-/:;()&")


def clip_phrase(s: str, limit: int = 30) -> str:
    s = re.sub(r"\s+", " ", s).strip(" ·,-/:;()&")
    if len(s) <= limit:
        return strip_dangling_tail(s)
    # Always break on a word boundary so we never cut mid-word (e.g. "conversatio")
    cut = s[:limit + 1].rsplit(" ", 1)[0].strip(" ·,-/:;()&")
    if len(cut) >= 6:
        return strip_dangling_tail(cut)
    return strip_dangling_tail(s[:limit])


def title_clean(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r"\s+", " ", s).strip()
    return s[0].upper() + s[1:]


def extract_caption_terms(captions: list[str]) -> Counter:
    """Extract informative unigrams & bigrams from a cell's medoid captions."""
    c = Counter()
    for cap in captions:
        if not cap:
            continue
        toks = [w.lower().strip("'-") for w in _TOK_RE.findall(cap)]
        seen_in_cap = set()
        prev = None
        for w in toks:
            if len(w) < 3 or w in AUD_STOP:
                prev = None
                continue
            if w not in seen_in_cap:
                c[w] += 1
                seen_in_cap.add(w)
            if prev is not None:
                bg = f"{prev} {w}"
                if bg not in seen_in_cap:
                    c[bg] += 1
                    seen_in_cap.add(bg)
            prev = w
    return c


def stage_cells() -> None:
    """Build 1,046,727 specific cell labels + compact district evidence JSON (for DeepSeek)."""
    t0 = time.monotonic()
    NAME_WORK.mkdir(parents=True, exist_ok=True)
    voc = json.loads((BUILD / "meta/vocabs.json").read_text())
    vl1 = voc["tax_l1"]
    vl3 = voc["tax_l3"]
    vlg = build_lang_names(voc["lang_id"])

    a_l1 = np.load(BUILD / "meta/tax_l1.u8.npy", mmap_mode="r")
    a_l3 = np.load(BUILD / "meta/tax_l3.u16.npy", mmap_mode="r")
    a_lg = np.load(BUILD / "meta/lang_id.u8.npy", mmap_mode="r")
    med = np.load(BUILD / "map_v2_2d/top10_medoids.npz")["rows"]  # (M, 10)
    lay = np.load(WORK_BASE / "layout.npz")
    coc = lay["cell_of_cent"]
    ccl = lay["ccl"]
    fam = lay["fam"]
    cq = lay["cq"]
    nc = len(cq)
    cell_d = np.load(TEXT_DIR / "cell_district.i32.npy")
    nd = int(cell_d.max()) + 1

    cent_of_cell = np.empty(nc, dtype=np.int64)
    live = np.flatnonzero(coc >= 0)
    cent_of_cell[coc[live]] = live

    # Load medoid short_captions cleanly into a compact dict (~10M strings, ~1.5 GB RAM)
    print("Loading medoid_records.parquet short_captions...", flush=True)
    tbl = pq.read_table(BUILD / "meta/medoid_records.parquet", columns=["row", "short_caption"])
    rows_arr = tbl["row"].to_numpy(zero_copy_only=False)
    caps_list = tbl["short_caption"].to_pylist()
    cap_map = {int(r): c.strip() for r, c in zip(rows_arr.tolist(), caps_list) if c and len(c.strip()) >= 6}
    del tbl, rows_arr, caps_list
    print(f"  loaded {len(cap_map):,} non-empty medoid captions in {time.monotonic()-t0:.1f}s", flush=True)

    # Group cells by district so we can compute district-contrastive caption phrases in 1 low-RAM pass
    oc = np.argsort(cell_d, kind="stable")
    st = np.searchsorted(cell_d[oc], np.arange(nd + 1))

    cell_texts = [""] * nc
    district_ev = []

    for d in range(nd):
        cs = oc[st[d]:st[d + 1]]
        d_terms = Counter()
        d_l3 = Counter()
        d_l1 = Counter()
        d_lg = Counter()
        d_caps_pool = []
        cell_info = []

        for ci in cs.tolist():
            cent = int(cent_of_cell[ci])
            mrows = med[cent]
            mrows = mrows[mrows >= 0]
            if len(mrows) == 0:
                cell_info.append((ci, "", "", Counter()))
                continue
            c3 = Counter(int(x) for x in a_l3[mrows] if x > 0)
            c1 = Counter(int(x) for x in a_l1[mrows] if x > 0)
            clg = Counter(int(x) for x in a_lg[mrows] if x > 0)
            d_l3.update(c3)
            d_l1.update(c1)
            d_lg.update(clg)

            # Dominant language for this cell (if >= 35% of medoids, or >= 25% if Non-English/Multi-language)
            dom_lg = ""
            if clg:
                top_lg_id, top_lg_n = clg.most_common(1)[0]
                if top_lg_n >= max(3, int(0.35 * len(mrows))):
                    dom_lg = vlg[top_lg_id]
                elif top_lg_n >= 2 and c3 and any(k in vl3[c3.most_common(1)[0][0]].lower() for k in ("non-english", "multi-language")):
                    dom_lg = vlg[top_lg_id]

            raw_l3 = vl3[c3.most_common(1)[0][0]] if c3 else (vl1[c1.most_common(1)[0][0]] if c1 else "")
            leaf = clean_tax_leaf(raw_l3, dom_lg)

            caps = [cap_map[int(r)] for r in mrows.tolist() if int(r) in cap_map]
            if caps and len(d_caps_pool) < 12:
                d_caps_pool.append(caps[0])
            t_cnt = extract_caption_terms(caps)
            d_terms.update(t_cnt)
            cell_info.append((ci, leaf, dom_lg, t_cnt))

        # Assign district-contrastive cell names: pick each cell's most distinctive caption phrase vs district
        for ci, leaf, dom_lg, t_cnt in cell_info:
            leaf_clean = title_clean(leaf)
            best_phrase = ""
            if t_cnt:
                leaf_words = set(re.findall(r"[a-z]{3,}", leaf_clean.lower()))
                # Also add stems (strip trailing s) to avoid "Songbirds · Birds" or "Piano · Piano plays"
                leaf_stems = leaf_words | {w[:-1] for w in leaf_words if w.endswith("s") and len(w) > 3}
                best_sc = -1.0
                for term, tf in t_cnt.items():
                    if tf < 2 and len(t_cnt) > 4:
                        continue
                    tw = set(term.split())
                    tw_stems = tw | {w[:-1] for w in tw if w.endswith("s") and len(w) > 3}
                    # Skip terms that overlap heavily with leaf words (avoids "Piano · Piano plays")
                    if tw_stems & leaf_stems:
                        continue
                    df_d = d_terms[term]
                    spec = (tf / max(1.0, df_d)) * (1.45 if " " in term else 1.0)
                    sc = tf * (0.4 + spec)
                    if sc > best_sc:
                        best_sc = sc
                        best_phrase = term
            if best_phrase:
                bp = title_clean(best_phrase)
                if leaf_clean:
                    short_leaf = clip_phrase(leaf_clean, 20)
                    if len(short_leaf) + len(bp) + 3 <= 34:
                        cell_texts[ci] = f"{short_leaf} · {bp}"
                    else:
                        # Prefer leaf if already specific + language; otherwise phrase · short leaf
                        cand_a = f"{clip_phrase(leaf_clean, 17)} · {clip_phrase(bp, 14)}"
                        cell_texts[ci] = clip_phrase(cand_a, 34)
                else:
                    cell_texts[ci] = clip_phrase(f"{dom_lg} {bp}" if (dom_lg and dom_lg.lower() not in bp.lower()) else bp, 32)
            else:
                cell_texts[ci] = clip_phrase(leaf_clean or (f"{dom_lg} speech" if dom_lg else "Audio"), 32)

        # Save compact district evidence for DeepSeek naming
        tot_med_d = sum(d_l1.values()) or 1
        top_langs = [(vlg[i], round(n / tot_med_d, 2)) for i, n in d_lg.most_common(3) if n / tot_med_d >= 0.12]
        dom_d_lang = top_langs[0][0] if (top_langs and top_langs[0][1] >= 0.30) else ""
        top_leaves = [clean_tax_leaf(vl3[i], dom_d_lang) for i, _ in d_l3.most_common(3)]
        top_leaves = list(dict.fromkeys(x for x in top_leaves if x))
        cl_id = int(Counter(int(ccl[ci]) for ci in cs).most_common(1)[0][0])
        district_ev.append({
            "id": d,
            "cluster": cl_id,
            "family": int(fam[cl_id]),
            "n_cells": int(len(cs)),
            "langs": top_langs,
            "leaves": top_leaves[:3],
            "l1": vl1[d_l1.most_common(1)[0][0]] if d_l1 else "",
            "caps": d_caps_pool[:5],
            "fallback": clip_phrase(top_leaves[0] if top_leaves else (vl1[d_l1.most_common(1)[0][0]] if d_l1 else f"Audio {d}"), 26),
        })

        if (d + 1) % 5000 == 0 or d + 1 == nd:
            print(f"  [cells {d+1:,}/{nd:,} districts] ({time.monotonic()-t0:.1f}s)", flush=True)

    (TEXT_DIR / "celltext.txt").write_text("\n".join(cell_texts), encoding="utf-8")
    (NAME_WORK / "district_evidence.json").write_text(json.dumps(district_ev, ensure_ascii=False), encoding="utf-8")

    uniq = len(set(cell_texts))
    top10 = Counter(cell_texts).most_common(10)
    print(f"STAGE CELLS DONE in {time.monotonic()-t0:.1f}s: {nc:,} cells -> {uniq:,} UNIQUE cell names (was 639)!", flush=True)
    print("  Top 10 cell names:", top10, flush=True)
    print("  Sample cell names:", cell_texts[::50000][:12], flush=True)


def load_openrouter_key() -> str:
    if os.environ.get("OPENROUTER_KEY"):
        return os.environ["OPENROUTER_KEY"]
    env_p = Path.home() / "code" / ".env"
    if env_p.exists():
        for line in env_p.read_text().splitlines():
            if line.startswith(("OPENROUTER_KEY=", "OPENROUTER_API_KEY=")):
                val = line.split("=", 1)[1].strip().strip("\"'")
                os.environ["OPENROUTER_KEY"] = val
                return val
    raise RuntimeError("OPENROUTER_KEY not found in env or ~/code/.env")


def call_deepseek(prompt: str, api_key: str, model: str = "deepseek/deepseek-v4-flash", max_tokens: int = 1200) -> tuple[str | None, float]:
    """Call OpenRouter DeepSeek with exponential backoff; returns (text, cost_usd)."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://enjalot.github.io/latent-space/",
        "X-Title": "LAION-Audio-XL Map Naming",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": max_tokens,
        "reasoning": {"enabled": False},
    }
    for att in range(1, 5):
        try:
            r = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=payload, timeout=60)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(min(30, 2 ** att))
                continue
            r.raise_for_status()
            data = r.json()
            txt = data["choices"][0]["message"]["content"]
            usage = data.get("usage") or {}
            # OpenRouter returns usage.cost when available; otherwise estimate ($0.07/M in, $0.25/M out)
            cost = float(usage.get("cost") or (usage.get("prompt_tokens", 0) * 0.07e-6 + usage.get("completion_tokens", 0) * 0.25e-6))
            return txt, cost
        except Exception:
            if att == 4:
                return None, 0.0
            time.sleep(min(20, 2 ** att))
    return None, 0.0


def parse_json_array(txt: str | None) -> list[dict] | None:
    if not txt:
        return None
    s = txt.strip()
    m = re.search(r"\[.*\]", s, re.S)
    if not m:
        return None
    try:
        arr = json.loads(m.group(0))
        return arr if isinstance(arr, list) else None
    except Exception:
        return None


DISTRICT_PROMPT = """You are naming sibling audio districts inside one region of a world map of 365M sounds, speech, music, and environmental audio.

Rules:
- For EACH numbered district, write a short, specific, evocative map label (1 to 4 words, max 26 chars, Title Case, plain noun phrase, no quotes).
- NEVER use generic or Western-centric catch-alls like "World Music", "Other Languages", "Non-English Speech", "Sound Effects", "Audio", or "Miscellaneous".
- Name the ACTUAL language, musical genre/tradition/instrument, speaking context, animal, or physical sound source shown in the captions and language tags.
- Sibling districts MUST be clearly distinguishable from each other by name alone.
- Return ONLY a JSON array of objects: [{{"id": 0, "name": "..."}}, ...] covering every id.

Districts:
{items}"""

REGION_PROMPT = """You are naming sibling acoustic regions inside the same broad sound family on a map of 365M audio clips.

Rules:
- For EACH numbered region, write a crisp, distinctive map label (1 to 4 words, max 26 chars, Title Case, no quotes).
- NEVER use generic catch-alls like "World Music", "Other Languages", "Non-English Speech", or "Sound Effects". Use concrete languages, genres, instruments, or sound sources.
- Sibling regions MUST be easy to tell apart by name alone.
- Return ONLY a JSON array: [{{"id": 0, "name": "..."}}, ...] covering every id.

Regions:
{items}"""

SUBFAMILY_PROMPT = """You are naming {n} sub-regions inside the "{family}" sound continent on a map of 365M audio clips.
Write a short, concrete label (1 to 4 words, max 26 chars, Title Case, no quotes, no "World Music"/"Other Languages") for each sub-region so siblings are distinct.
Return ONLY a JSON array: [{{"id": 0, "name": "..."}}, ...] covering every id.

Sub-regions:
{items}"""

FAMILY_PROMPT = """You are naming the {n} major continents on a world map of 365M audio clips (speech, music, nature, animals, mechanical, domestic, foley).
Write a short, distinctive, evocative continent name (1 to 3 words, max 24 chars, Title Case, no quotes, no "World Music"/"Other Languages"/"Non-English") for each id so all {n} are unique.
Return ONLY a JSON array: [{{"id": 0, "name": "..."}}, ...] covering every id.

Continents:
{items}"""


def stage_deepseek(parallel: int = 16, cap_usd: float = 3.0) -> None:
    """Contrastively name 32,760 districts -> 1,800 regions -> ~220 sub-families -> 45 families via DeepSeek."""
    t0 = time.monotonic()
    api_key = load_openrouter_key()
    ev = json.loads((NAME_WORK / "district_evidence.json").read_text())
    nd = len(ev)

    cache_p = NAME_WORK / "deepseek_districts.jsonl"
    d_names: dict[int, str] = {}
    spent = 0.0
    if cache_p.exists():
        for line in cache_p.read_text().splitlines():
            if not line.strip():
                continue
            obj = json.loads(line)
            if "id" in obj and obj.get("name"):
                d_names[int(obj["id"])] = str(obj["name"])
            if "cost" in obj:
                spent += float(obj["cost"])
    print(f"DeepSeek districts: {len(d_names):,}/{nd:,} cached (spent=${spent:.4f}, cap=${cap_usd:.2f})", flush=True)

    # Group districts by cluster (sibling batches of <= 25)
    by_cl: dict[int, list[dict]] = {}
    for d in ev:
        by_cl.setdefault(d["cluster"], []).append(d)

    batches = []
    for cl_id, ds in sorted(by_cl.items()):
        todo = [d for d in ds if d["id"] not in d_names]
        if not todo:
            continue
        for i in range(0, len(todo), 25):
            batches.append((cl_id, todo[i:i + 25]))

    print(f"  running {len(batches):,} sibling district batches (parallel={parallel})...", flush=True)
    lock_file = open(cache_p, "a", encoding="utf-8")
    import threading
    wlock = threading.Lock()
    stop = threading.Event()
    done_b = 0

    def run_batch(batch):
        nonlocal spent, done_b
        if stop.is_set():
            return
        cl_id, items = batch
        lines = []
        for local_i, d in enumerate(items):
            lg_s = ", ".join(f"{l} {int(p*100)}%" for l, p in d["langs"]) if d["langs"] else "none"
            lf_s = "; ".join(d["leaves"][:2]) or d["l1"]
            cp_s = " | ".join(c[:85] for c in d["caps"][:3])
            lines.append(f"{local_i}. tax=[{lf_s}] lang=[{lg_s}] samples=[{cp_s}]")
        prompt = DISTRICT_PROMPT.format(items="\n".join(lines))
        txt, cost = call_deepseek(prompt, api_key, max_tokens=min(1400, 60 * len(items) + 120))
        arr = parse_json_array(txt)
        with wlock:
            spent += cost
            if arr:
                for entry in arr:
                    try:
                        li = int(entry["id"])
                        nm = clip_phrase(str(entry["name"]), 26)
                        if 0 <= li < len(items) and nm:
                            did = items[li]["id"]
                            d_names[did] = nm
                            lock_file.write(json.dumps({"id": did, "name": nm}, ensure_ascii=False) + "\n")
                    except Exception:
                        pass
            lock_file.write(json.dumps({"batch_cl": cl_id, "cost": round(cost, 6)}) + "\n")
            lock_file.flush()
            done_b += 1
            if spent >= cap_usd:
                stop.set()
            if done_b % 100 == 0 or done_b == len(batches):
                print(
                    f"  [districts {done_b}/{len(batches)} batches] named={len(d_names):,}/{nd:,} "
                    f"spent=${spent:.4f} ({(time.monotonic()-t0)/60:.1f}m)",
                    flush=True,
                )

    with concurrent.futures.ThreadPoolExecutor(max_workers=parallel) as pool:
        list(pool.map(run_batch, batches))
    lock_file.close()

    # Write updated base/text/districts.json (preserving existing id, n, n_cells, cell)
    old_dists = json.loads((TEXT_DIR / "districts.json").read_text())
    ev_by_id = {d["id"]: d for d in ev}
    for rec in old_dists:
        did = int(rec["id"])
        if did in d_names:
            rec["name"] = d_names[did]
            rec["how"] = "deepseek"
        else:
            rec["name"] = ev_by_id[did]["fallback"]
            rec["how"] = "leaf_lang"
    (TEXT_DIR / "districts.json").write_text(json.dumps(old_dists, ensure_ascii=False), encoding="utf-8")
    print(f"Districts updated: {len(d_names):,}/{nd:,} DeepSeek-named, {len({r['name'] for r in old_dists}):,} unique names!", flush=True)

    # 2. Name 1,800 Regions (45 family-grouped batches, chunks of <= 45)
    lay = np.load(WORK_BASE / "layout.npz")
    fam_of_cl = lay["fam"]
    n_cl = len(fam_of_cl)
    n_fam = int(fam_of_cl.max()) + 1

    cl_names: dict[int, str] = {}
    cl_cache_p = NAME_WORK / "deepseek_regions.json"
    if cl_cache_p.exists():
        cl_names = {int(k): v for k, v in json.loads(cl_cache_p.read_text()).items()}

    # Build region summaries from newly named districts
    cl_batches = []
    for fid in range(n_fam):
        cls_in_f = [k for k in range(n_cl) if int(fam_of_cl[k]) == fid and k not in cl_names]
        for i in range(0, len(cls_in_f), 40):
            cl_batches.append((fid, cls_in_f[i:i + 40]))

    def run_cl_batch(b):
        nonlocal spent
        fid, cls_list = b
        lines = []
        for li, cid in enumerate(cls_list):
            ds = by_cl.get(cid, [])
            ds_sorted = sorted(ds, key=lambda x: -x["n_cells"])
            d_lbls = "; ".join(dict.fromkeys(d_names.get(d["id"], d["fallback"]) for d in ds_sorted[:8]))
            lgs = Counter()
            for d in ds:
                for l, p in d["langs"]:
                    lgs[l] += p * d["n_cells"]
            lg_s = ", ".join(l for l, _ in lgs.most_common(2)) or "none"
            lines.append(f"{li}. districts=[{d_lbls}] langs=[{lg_s}]")
        prompt = REGION_PROMPT.format(items="\n".join(lines))
        txt, cost = call_deepseek(prompt, api_key, max_tokens=1600)
        arr = parse_json_array(txt)
        with wlock:
            spent += cost
            if arr:
                for e in arr:
                    try:
                        li = int(e["id"])
                        nm = clip_phrase(str(e["name"]), 26)
                        if 0 <= li < len(cls_list) and nm:
                            cl_names[cls_list[li]] = nm
                    except Exception:
                        pass

    if cl_batches:
        print(f"Naming {sum(len(x[1]) for x in cl_batches):,} regions in {len(cl_batches)} family batches...", flush=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(12, parallel)) as pool:
            list(pool.map(run_cl_batch, cl_batches))
        cl_cache_p.write_text(json.dumps({str(k): v for k, v in cl_names.items()}, indent=1, ensure_ascii=False))

    # Fill any missed region with its largest district name
    final_cl_names = []
    for k in range(n_cl):
        if k in cl_names:
            final_cl_names.append(cl_names[k])
        else:
            ds = sorted(by_cl.get(k, []), key=lambda x: -x["n_cells"])
            final_cl_names.append(d_names.get(ds[0]["id"], ds[0]["fallback"]) if ds else f"Sound Region {k}")

    # 3. Name 45 Families (1 global batch)
    fam_lines = []
    for fid in range(n_fam):
        cls_in_f = [k for k in range(n_cl) if int(fam_of_cl[k]) == fid]
        # Pick top regions by district count
        cls_sorted = sorted(cls_in_f, key=lambda k: -len(by_cl.get(k, [])))
        sample_r = "; ".join(dict.fromkeys(final_cl_names[k] for k in cls_sorted[:10]))
        fam_lines.append(f"{fid}. regions=[{sample_r}]")
    txt_f, cost_f = call_deepseek(FAMILY_PROMPT.format(n=n_fam, items="\n".join(fam_lines)), api_key, max_tokens=1800)
    spent += cost_f
    arr_f = parse_json_array(txt_f) or []
    fam_map = {int(e["id"]): clip_phrase(str(e["name"]), 24) for e in arr_f if "id" in e and e.get("name")}
    final_fam_names = [fam_map.get(f, f"Sound Family {f}") for f in range(n_fam)]

    # 4. Name ~220 Sub-families (preserving existing spatial clusters from subfamilies.json!)
    subf = json.loads((WORK_BASE / "subfamilies.json").read_text())
    by_sf_fam: dict[int, list[dict]] = {}
    for sf in subf:
        by_sf_fam.setdefault(int(sf["family"]), []).append(sf)

    def run_sf_fam(fid: int):
        nonlocal spent
        sfs = by_sf_fam.get(fid, [])
        if not sfs:
            return
        lines = []
        for li, sf in enumerate(sfs):
            r_list = "; ".join(dict.fromkeys(final_cl_names[int(k)] for k in sf["clusters"][:10]))
            lines.append(f"{li}. regions=[{r_list}]")
        prompt = SUBFAMILY_PROMPT.format(n=len(sfs), family=final_fam_names[fid], items="\n".join(lines))
        txt, cost = call_deepseek(prompt, api_key, max_tokens=800)
        arr = parse_json_array(txt)
        with wlock:
            spent += cost
            if arr:
                for e in arr:
                    try:
                        li = int(e["id"])
                        nm = clip_phrase(str(e["name"]), 26)
                        if 0 <= li < len(sfs) and nm:
                            sfs[li]["name"] = nm
                            sfs[li]["how"] = "deepseek"
                    except Exception:
                        pass

    print(f"Naming {len(subf)} sub-families across {n_fam} families...", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(12, parallel)) as pool:
        list(pool.map(run_sf_fam, range(n_fam)))

    # Save updated names.json & subfamilies.json
    old_names = json.loads((WORK_BASE / "names.json").read_text())
    old_names["clusters"] = final_cl_names
    old_names["families"] = final_fam_names
    old_names["how"] = ["deepseek"] * n_cl
    old_names["family_how"] = ["deepseek"] * n_fam
    (WORK_BASE / "names.json").write_text(json.dumps(old_names, indent=1, ensure_ascii=False), encoding="utf-8")
    (WORK_BASE / "subfamilies.json").write_text(json.dumps(subf, indent=1, ensure_ascii=False), encoding="utf-8")

    print(
        f"DEEPSEEK NAMING COMPLETE in {(time.monotonic()-t0)/60:.1f}m | total spent=${spent:.4f}\n"
        f"  Families ({n_fam}): {final_fam_names[:12]}\n"
        f"  Sample regions: {final_cl_names[:12]}\n"
        f"  Sample subfamilies: {[s['name'] for s in subf[:12]]}\n"
        f"  Unique districts: {len({r['name'] for r in old_dists}):,}/{nd:,}",
        flush=True,
    )


def stage_bake() -> None:
    """Lightweight rebake of ONLY names, labels, startup, districts, and celltext (~20s, <2 GB RAM)."""
    from hexmap import bake as BK
    from hexmap import config as HC
    from hexmap import text as TX

    t0 = time.monotonic()
    cfg = HC.load(CONFIG_PATH)
    names_rec = json.loads((WORK_BASE / "names.json").read_text())
    cl_names = [strip_dangling_tail(n) for n in names_rec["clusters"]]
    fam_names = [strip_dangling_tail(n) for n in names_rec["families"]]
    names_rec["clusters"] = cl_names
    names_rec["families"] = fam_names
    (WORK_BASE / "names.json").write_text(json.dumps(names_rec, indent=1, ensure_ascii=False))

    subf = json.loads((WORK_BASE / "subfamilies.json").read_text())
    for sf in subf:
        sf["name"] = strip_dangling_tail(sf["name"])
    (WORK_BASE / "subfamilies.json").write_text(json.dumps(subf, indent=1, ensure_ascii=False))

    d_path = TEXT_DIR / "districts.json"
    if d_path.exists():
        dists = json.loads(d_path.read_text())
        for rec in dists:
            if rec.get("name"):
                rec["name"] = strip_dangling_tail(rec["name"])
        d_path.write_text(json.dumps(dists, ensure_ascii=False))

    # 1. Update clusters.json, families.json, subfamilies.json in BUNDLE
    cl_json = json.loads((BUNDLE / "clusters.json").read_text())
    cl_list = cl_json["clusters"] if isinstance(cl_json, dict) and "clusters" in cl_json else cl_json
    for item in cl_list:
        cid = int(item["id"])
        if 0 <= cid < len(cl_names):
            item["name"] = cl_names[cid]
    (BUNDLE / "clusters.json").write_text(json.dumps(cl_json, ensure_ascii=False, separators=(",", ":")))

    fam_json = json.loads((BUNDLE / "families.json").read_text())
    fam_list = fam_json["families"] if isinstance(fam_json, dict) and "families" in fam_json else fam_json
    for item in fam_list:
        fid = int(item["id"])
        if 0 <= fid < len(fam_names):
            item["name"] = fam_names[fid]
    (BUNDLE / "families.json").write_text(json.dumps(fam_json, ensure_ascii=False, separators=(",", ":")))
    (BUNDLE / "subfamilies.json").write_text(json.dumps(subf, indent=1, ensure_ascii=False))

    # 2. Re-run place_labels -> baked/labels.json + startup.json (if startup contains names)
    c = np.fromfile(BUNDLE / "cells.bin", dtype=BK.REC)
    labs, _cbox, label_stats = BK.place_labels(c, cl_list, fam_list, BK.SCREENS, subfamilies=subf)
    out = BUNDLE / "baked"
    old_lab = json.loads((out / "labels.json").read_text())
    old_lab["stats"] = label_stats
    old_lab["labels"] = labs
    BK.wgz(out / "labels.json", json.dumps(old_lab, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    # Update clusters.rec.gzm + startup.json (record_offsets, find places, family names)
    st_p = out / "startup.json"
    if st_p.exists():
        man = json.loads((BUNDLE / "manifest.json").read_text())
        keys = [cc["key"] for cc in man["collections"]]
        recs, roffs = BK.gz_members([json.dumps(cr, ensure_ascii=False, separators=(",", ":")).encode("utf-8") for cr in cl_list])
        (out / "clusters.rec.gzm").write_bytes(recs)
        st_j = json.loads(st_p.read_text())
        st_j["record_offsets"] = roffs
        st_j["find"] = BK.find_places(cl_list, keys)
        st_j["families"] = [dict(id=f["id"], name=f["name"], n=f["n"], n_clusters=f["n_clusters"]) for f in fam_list]
        BK.wgz(st_p, json.dumps(st_j, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    # 3. Re-bake districts.json + celltext.gzm + text.json + index_bundle (.gz refreshes)
    TX.bake_text(cfg, BUNDLE, target="base")
    print(f"LIGHTWEIGHT NAME REBAKE COMPLETE in {time.monotonic()-t0:.1f}s!", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["cells", "deepseek", "bake", "all"], required=True)
    ap.add_argument("--parallel", type=int, default=16)
    ap.add_argument("--cap-usd", type=float, default=3.0)
    a = ap.parse_args()

    if a.stage in ("cells", "all"):
        stage_cells()
    if a.stage in ("deepseek", "all"):
        stage_deepseek(parallel=a.parallel, cap_usd=a.cap_usd)
    if a.stage in ("bake", "all"):
        stage_bake()


if __name__ == "__main__":
    main()
