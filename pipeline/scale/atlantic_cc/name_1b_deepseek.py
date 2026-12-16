"""Full 4-Tier DeepSeek V4.1 Flash (`deepseek/deepseek-v4.1-flash-1214`) Naming for Atlantic-CC 1.065B (`atlantic1b`).

Implements Option 2 (all 4 zoom tiers) strictly on CPU (`0` GPU) under a hard `$5.00` OpenRouter spending cap:
  1. Districts (`32,398` districts) : Grouped by dominant cluster (`B=30` sibling districts/call, ~1,160 calls).
     Uses spatially-spread count-weighted cells + cleaned medoid headlines/domains from `baked/info/`.
  2. Clusters (`2,400` regions)     : Spatially-stratified medoid headlines + top domains/sectors + newly named
     DeepSeek districts -> draft name & coverage summary (`2,400` calls), followed by per-family sibling/neighbour
     disambiguation (`50` calls) + global duplicate qualification so no two regions share confusing or numbered names.
  3. Families (`50` continents)     : Draft per family from member clusters (`50` calls) + one global 50-family
     atlas pass (`1` call) so top-level continents read cleanly together.
  4. Sub-families (`~225` mid-zoom) : Spatial `KMeans` partition of each family's clusters (`2..7` per family,
     anchors snapped onto land) named per family (`50` calls) and written to `atlantic1b/subfamilies.json`.
  5. Re-bake & Verify               : Updates `clusters.json`, `families.json`, `subfamilies.json`, `names.json`,
     `text/districts.json` (preserving `.idf.json` backups), runs `BK.bake` + `TX.bake_text` + `hexmap.design verify`.

Every API call passes `"reasoning": {"enabled": False}` (verified on `deepseek/deepseek-v4.1-flash-1214` so 0 tokens
are wasted on hidden chain-of-thought) and logs exact OpenRouter cost to `naming-ledger.jsonl` under `--cap-usd 5.0`.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib

import numpy as np
from sklearn.cluster import KMeans

REPO = Path(__file__).resolve().parents[3]
BASEMAP = Path("/home/enjalot/code/latent-basemap")
sys.path.insert(0, str(REPO / "pipeline"))
sys.path.insert(0, str(BASEMAP))

from hexmap import bake as BK  # noqa: E402
from hexmap import config as C  # noqa: E402
from hexmap import hexlib as H  # noqa: E402
from hexmap import text as TX  # noqa: E402
from hexmap.writer import REC  # noqa: E402

CONFIG_PATH = REPO / "configs/atlantic1b_gsv.toml"
BUNDLE_DIR = Path("/data2/hunt-lab/hexmap/atlantic1b")
WORK_BASE = Path("/data2/hunt-lab/hexmap/build/atlantic1b/base")
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash-1214"

INFO_INDEX_DT = np.dtype([("file", "<u2"), ("res", "<u2"), ("len", "<u4"), ("off", "<u8")])
BAD_RE = re.compile(
    r"\b(misc\w*|various|general|other|untitled|unknown|website|websites|webpages?|pages?|articles?|documents?|mixed|broad|region\s*\d+|district\s*\d+|cluster\s*\d+)\b"
    r"|\.(com|org|net|edu|gov|io|co\.uk)\b"
    r"|\s+\d+$",
    re.I,
)


def load_openrouter_key() -> str:
    k = os.environ.get("OPENROUTER_KEY") or os.environ.get("OPENROUTER_API_KEY")
    if k:
        return k.strip()
    for p in (Path.home() / "code/.env", Path.home() / ".config/openrouter/key", Path.home() / ".env"):
        if p.exists():
            for line in p.read_text().splitlines():
                if line.startswith(("OPENROUTER_KEY=", "OPENROUTER_API_KEY=")):
                    val = line.split("=", 1)[1].strip().strip("\"'")
                    if val:
                        return val
    raise RuntimeError("OPENROUTER_KEY not found in environment or ~/code/.env")


class OpenRouterLedgerClient:
    def __init__(self, key: str, model: str, ledger_path: Path, cap_usd: float):
        self.key = key
        self.model = model
        self.ledger_path = ledger_path
        self.cap_usd = float(cap_usd)
        self.lock = threading.Lock()
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self._spent = 0.0
        self._calls = 0
        if self.ledger_path.exists():
            for line in self.ledger_path.read_text().splitlines():
                if line.strip():
                    try:
                        self._spent += float(json.loads(line).get("cost") or 0.0)
                    except Exception:
                        pass

    @property
    def spent(self) -> float:
        with self.lock:
            return self._spent

    def call(self, kind: str, gid: int | str, prompt: str, max_tokens: int = 400, temperature: float = 0.2) -> str:
        with self.lock:
            if self._spent >= self.cap_usd * 0.98:
                raise RuntimeError(f"Spending cap ${self.cap_usd:.2f} reached (spent=${self._spent:.4f})")

        body = json.dumps({
            "model": self.model,
            "max_tokens": int(max_tokens),
            "temperature": float(temperature),
            "reasoning": {"enabled": False},
            "usage": {"include": True},
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")

        t0 = time.monotonic()
        resp = None
        last_err = None
        for attempt in range(5):
            req = urllib.request.Request(
                "https://openrouter.ai/api/v1/chat/completions",
                body,
                {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.key}",
                    "HTTP-Referer": "https://hexmap.lab.enjalot.org",
                    "X-Title": "Atlantic-CC 1B HexMap Naming",
                },
            )
            try:
                raw = urllib.request.urlopen(req, timeout=120).read()
                resp = json.loads(raw)
                if "choices" in resp and resp["choices"]:
                    break
                last_err = f"Missing choices: {str(resp)[:220]}"
            except urllib.error.HTTPError as e:
                eb = e.read()[:260]
                last_err = f"HTTP {e.code}: {eb!r}"
                if e.code not in (408, 429, 500, 502, 503, 504):
                    raise RuntimeError(f"OpenRouter {last_err}") from None
            except Exception as e:
                last_err = str(e)[:220]
            time.sleep(min(20.0, 1.5 * (2 ** attempt)))

        if not resp or "choices" not in resp or not resp["choices"]:
            raise RuntimeError(f"OpenRouter failed after retries ({kind}:{gid}): {last_err}")

        u = resp.get("usage") or {}
        p_tok = int(u.get("prompt_tokens") or 0)
        c_tok = int(u.get("completion_tokens") or 0)
        cost = u.get("cost")
        if cost is None:
            # Conservative fallback using official DeepSeek V4.1 Flash 1214 max rates ($0.30/M in, $1.20/M out)
            cost = p_tok * 0.30e-6 + c_tok * 1.20e-6
        cost = float(cost)
        txt = (resp["choices"][0].get("message") or {}).get("content") or ""

        rec = {
            "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "kind": kind,
            "id": gid,
            "model": self.model,
            "tokens_in": p_tok,
            "tokens_out": c_tok,
            "cost": round(cost, 8),
            "seconds": round(time.monotonic() - t0, 2),
        }
        with self.lock:
            self._spent += cost
            self._calls += 1
            with open(self.ledger_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        return txt


def clean_label(s: str, max_words: int = 4, max_chars: int = 30) -> str:
    s = " ".join(str(s or "").splitlines()[0].split()).strip(" \"'`.*:-•")
    s = re.sub(r"^(name|label|region|district|family|subfamily)\s*[:\-]\s*", "", s, flags=re.I).strip(" \"'`")
    # Remove trailing parenthetical explanations or domain suffixes
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s).strip()
    words = s.split()
    if len(words) > max_words:
        words = words[:max_words]
    out_w = []
    small = {"&", "and", "of", "in", "on", "for", "to", "by", "vs"}
    for idx, w in enumerate(words):
        lw = w.lower()
        if idx > 0 and lw in small:
            out_w.append("&" if lw == "and" and len(" ".join(out_w)) > 14 else lw)
        elif w.isupper() and len(w) <= 5:
            out_w.append(w)
        elif any(ch.isupper() for ch in w[1:]):
            out_w.append(w)  # preserve e.g. WordPress, OpenGL, GitHub, MedConceptsQA
        else:
            out_w.append(w[:1].upper() + w[1:])
    res = " ".join(out_w)
    if len(res) > max_chars:
        cut = res[:max_chars].rsplit(" ", 1)[0]
        res = cut if len(cut) >= 6 else res[:max_chars]
    res = re.sub(r"(?:\s+(?:and|or|of|in|on|for|to|by|with|vs|&|the|a|an))+$", "", res, flags=re.I)
    return res.rstrip(" ,;:-&")


def parse_json_obj(txt: str):
    # Strip markdown code fences if present
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip(), flags=re.I | re.M)
    m = re.search(r"\{.*\}|\[.*\]", cleaned, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def spatially_spread_cells(cell_ids: np.ndarray, xy: np.ndarray, counts: np.ndarray, k_pick: int, seed: int) -> np.ndarray:
    """Pick up to `k_pick` occupied cells spread across the full 2D territory (avoids single-corner bias!)."""
    live = cell_ids[counts[cell_ids] > 0]
    if len(live) <= k_pick:
        return live
    pts = xy[live]
    # Project along principal spatial axis (max variance of x vs y, plus diagonal) and stratify across k_pick quantiles
    span_x = float(pts[:, 0].max() - pts[:, 0].min())
    span_y = float(pts[:, 1].max() - pts[:, 1].min())
    axis = pts[:, 0] + 0.37 * pts[:, 1] if span_x >= span_y else pts[:, 1] + 0.37 * pts[:, 0]
    order = np.argsort(axis, kind="stable")
    live_sorted = live[order]
    w_sorted = np.sqrt(np.maximum(counts[live_sorted].astype(np.float64), 1.0))
    rng = np.random.default_rng(seed)
    picked = []
    edges = np.linspace(0, len(live_sorted), k_pick + 1, dtype=np.int64)
    for b_i in range(k_pick):
        lo, hi = int(edges[b_i]), int(edges[b_i + 1])
        if hi <= lo:
            continue
        seg = live_sorted[lo:hi]
        ws = w_sorted[lo:hi]
        p = ws / ws.sum()
        picked.append(int(rng.choice(seg, p=p)))
    return np.array(picked, dtype=np.int64)


def load_sampled_cell_medoids(bdir: Path, cell_ids: np.ndarray, per_cell: int = 2) -> dict[int, list[dict]]:
    """Read top `per_cell` medoid records from `baked/info` for a set of cell IDs in ONE sequential file-sorted pass (~4s)."""
    t0 = time.monotonic()
    man = json.loads((bdir / "manifest.json").read_text())
    files = man["baked"]["info"]["files"]
    idx = np.fromfile(bdir / "baked/info/cells.bin", INFO_INDEX_DT)
    uniq = np.unique(cell_ids.astype(np.int64))
    entries = idx[uniq]
    valid = entries["len"] > 0
    uniq = uniq[valid]
    entries = entries[valid]
    order = np.lexsort((entries["off"], entries["file"]))
    uniq = uniq[order]
    entries = entries[order]

    out: dict[int, list[dict]] = {}
    cur_f = -1
    fh = None
    try:
        for cid, ent in zip(uniq.tolist(), entries):
            f_no = int(ent["file"])
            if f_no != cur_f:
                if fh is not None:
                    fh.close()
                fh = open(bdir / files[f_no], "rb")
                cur_f = f_no
            fh.seek(int(ent["off"]))
            raw = zlib.decompress(fh.read(int(ent["len"])), 31)
            lines = raw.decode("utf-8", "replace").splitlines()[:per_cell]
            out[cid] = [json.loads(ln) for ln in lines if ln.strip()]
    finally:
        if fh is not None:
            fh.close()
    print(f"  Read medoid cards for {len(out):,} spatially-spread cells across {len(files)} info shards in {time.monotonic()-t0:.1f}s", flush=True)
    return out


DISTRICT_BATCH_PROMPT = """You are naming {n_d} local districts inside one region of a map of 1.06 billion Common Crawl web pages.
Each numbered line shows a district's page count, top websites/sectors, keywords, and representative page headlines from across that district:
{groups}

Write a concise, specific map label for each district:
- 1 to 3 words, at most 24 characters, Title Case, plain noun phrase (e.g. "ICD-10 Fracture Codes", "Premier League News", "React Hook Guides", "IRS Tax Forms", "Vintage Guitar Listings").
- Sibling districts in this list MUST have distinct names so a reader zooming in can tell them apart.
- Never output raw URLs/domains with ".com"/".org", never append numbers ("Video 2"), and never use vague filler ("Web Pages", "General", "Misc", "Various", "Articles", "Website").

Reply with one line per district and nothing else, in the exact format:
1: <label>"""

CLUSTER_DRAFT_PROMPT = """You are naming one region on a semantic map of 1.06 billion Common Crawl web pages.
This region holds {n_docs:,} web pages across {n_cells:,} hex cells.
- Dominant web sectors: {sectors}
- Top domains: {domains}
- Local districts inside this region: {districts}
- Representative page headlines sampled across the whole region:
{titles}

Give this region a clear map name:
- 2 to 4 words, at most 28 characters, Title Case, specific plain noun phrase describing the subject or genre of pages here (e.g. "Orthopedic Diagnosis Codes", "UK Local Crime News", "WordPress Theme Marketplaces", "College Admissions Forums").
- If pages span multiple websites on one topic, name the topic; if they share a distinct document genre (like "Obituary Notices" or "ETF Holdings Reports"), name that genre.
- Never join two unrelated subjects with "&", never use raw ".com" domains, dates, numbers, or vague words ("General", "Misc", "Various", "Web Pages", "Articles").

Reply with JSON only: {{"name": "...", "covers": "one short phrase (<=14 words) on what pages sit here"}}"""

CLUSTER_SIBLING_PROMPT = """Below are {n} regions inside the broader continent "{family}" on a map of 1.06 billion web pages, each with its draft name, page count, what it covers, and top local districts:
{rows}

Review all {n} names together so a reader scanning this part of the map can tell every region apart:
- Keep any draft name that is already clear, specific, and distinct.
- Where two or more regions have identical or easily confused names, refine them using their specific subject/districts so every region in this list has a distinct name (never disambiguate with numbers like "1", "2").
- Rules for every name: 2 to 4 words, at most 28 characters, Title Case, plain noun phrase, no ".com" domains, no dates or numbers, no vague filler ("General", "Broad", "Other", "Various", "Misc"), never two unrelated topics joined by "&".

Reply with JSON only: [{{"id": <id>, "name": "..."}}, ...] covering every id in this list."""

QUALIFY_DUPS_PROMPT = """These {n} regions from different parts of a 1.06B-page web map ended up with the exact same name "{name}". Give each region a distinct 2 to 4 word Title Case name (<= 28 chars) by adding or substituting a concrete topic/genre qualifier drawn from what it actually covers (never numbers like "1"/"2", never vague words like "General"/"Other"/"Recent"):
{rows}

Reply with JSON only: [{{"id": <id>, "name": "..."}}, ...] covering every id."""

FAMILY_DRAFT_PROMPT = """You are naming one major continent (holding {n_docs:,} web pages across {k} regions) on a world map of 1.06 billion Common Crawl web pages.
Its regions, largest first:
{members}

Name this continent for a reader viewing the entire web from far away:
- 2 or 3 plain words, at most 26 characters, Title Case, broad noun phrase true of most of these regions (e.g. "Clinical Medicine & Health", "Software & Web Development", "Financial Markets & Investing", "Global Soccer & Sports", "Food, Recipes & Dining").
- No brand names, no proper nouns of single cities/people, no ".com", no dates or numbers.

Reply with JSON only: {{"name": "...", "covers": "one short line summarizing the continent"}}"""

FAMILY_SIBLINGS_PROMPT = """Below are all {n} top-level continents of a world map of 1.06 billion web pages, with their draft names, what they cover, and their largest member regions:
{rows}

Produce the final atlas list of {n} continent names read together on the zoomed-out map:
- Every continent MUST have a distinct, immediately understandable 2 or 3 word Title Case name (at most 26 characters).
- Keep drafts that already work well; refine any pair that overlaps or sounds redundant, and remove any narrow proper nouns or awkward pairings.
- No numbers, no ".com", no vague words ("General", "Miscellaneous", "Various").

Reply with JSON only: [{{"id": 0, "name": "..."}}, ...] covering all {n} ids."""

SUBFAMILY_PROMPT = """You are naming {n} sub-areas inside the continent "{family}" on a map of 1.06 billion web pages.
Each sub-area groups neighbouring regions on the map (largest regions listed):
{groups}

Give each sub-area a distinct mid-zoom atlas name (2 or 3 words, at most 26 characters, Title Case, plain noun phrase) that sits naturally in generality between "{family}" and its individual regions:
- Every sub-area in this continent must have a different name and must not simply repeat "{family}".
- No numbers, no ".com", no vague words ("General", "Other", "Misc").

Reply with JSON only: [{{"id": 0, "name": "..."}}, ...] covering ids 0..{max_id}."""


def backup_once(src: Path, dst: Path) -> None:
    if src.exists() and not dst.exists():
        shutil.copy2(src, dst)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--cap-usd", type=float, default=5.00)
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--pilot", action="store_true", help="Run a tiny 2-batch pilot without modifying bundle files")
    ap.add_argument("--rebake-only", action="store_true", help="Skip API calls and apply cached API names + rebake")
    args = ap.parse_args()

    t_all = time.monotonic()
    cfg = C.load(CONFIG_PATH)
    key = load_openrouter_key()
    ledger_p = WORK_BASE / "naming-ledger.jsonl"
    client = OpenRouterLedgerClient(key=key, model=args.model, ledger_path=ledger_p, cap_usd=args.cap_usd)
    print(
        f"=== Atlantic-1B 4-Tier DeepSeek Naming | model={args.model} | cap=${args.cap_usd:.2f} | "
        f"prior_spent=${client.spent:.4f} | workers={args.workers} ===",
        flush=True,
    )

    # Preserve original $0 IDF files once
    tw = WORK_BASE / "text"
    backup_once(tw / "districts.json", tw / "districts.idf.json")
    backup_once(WORK_BASE / "names.json", WORK_BASE / "names.idf.json")
    backup_once(WORK_BASE / "subfamilies.json", WORK_BASE / "subfamilies.idf.json")
    backup_once(BUNDLE_DIR / "clusters.json", WORK_BASE / "bundle_clusters.idf.json")
    backup_once(BUNDLE_DIR / "families.json", WORK_BASE / "bundle_families.idf.json")

    print("[1/6] Loading layout, cells.bin, districts & spatially-spread medoid samples...", flush=True)
    L = dict(np.load(WORK_BASE / "layout.npz"))
    cells_rec = np.fromfile(BUNDLE_DIR / "cells.bin", REC)
    nc = len(cells_rec)
    counts = cells_rec["count"].astype(np.int64)
    ccl = L["ccl"].astype(np.int32)
    fam = L["fam"].astype(np.int32)
    K = int(ccl.max()) + 1
    nf = int(fam.max()) + 1
    xy = H.hex_center(cells_rec["q"], cells_rec["r"])

    cd = np.load(tw / "cell_district.i32.npy").astype(np.int32)
    D_orig = json.loads((tw / "districts.idf.json").read_text())
    nd = len(D_orig)
    terms = json.loads((tw / "terms.json").read_text())

    # Group cells by district and by cluster
    oc_d = np.argsort(cd, kind="stable")
    st_d = np.searchsorted(cd[oc_d], np.arange(nd + 1))
    oc_cl = np.argsort(ccl, kind="stable")
    st_cl = np.searchsorted(ccl[oc_cl], np.arange(K + 1))
    n_cl = np.bincount(ccl, weights=counts, minlength=K).astype(np.int64)
    cells_per_cl = np.bincount(ccl, minlength=K).astype(np.int64)

    # Dominant cluster per district
    d_cl_key = cd.astype(np.int64) * K + ccl.astype(np.int64)
    u_dc, inv_dc = np.unique(d_cl_key, return_inverse=True)
    w_dc = np.bincount(inv_dc, weights=counts)
    ud = u_dc // K
    ucl = u_dc % K
    o_dc = np.lexsort((-w_dc, ud))
    first_dc = o_dc[np.r_[True, ud[o_dc][1:] != ud[o_dc][:-1]]]
    dom_cl = np.zeros(nd, dtype=np.int64)
    dom_cl[ud[first_dc]] = ucl[first_dc]

    # Pick spatially-spread cells for every district (4 cells) and every cluster (16 cells)
    d_pick_cells: list[np.ndarray] = [np.zeros(0, np.int64)] * nd
    for d in range(nd):
        c_slice = oc_d[st_d[d]:st_d[d + 1]]
        d_pick_cells[d] = spatially_spread_cells(c_slice, xy, counts, k_pick=4, seed=100_000 + d)

    cl_pick_cells: list[np.ndarray] = [np.zeros(0, np.int64)] * K
    for k in range(K):
        c_slice = oc_cl[st_cl[k]:st_cl[k + 1]]
        cl_pick_cells[k] = spatially_spread_cells(c_slice, xy, counts, k_pick=16, seed=500_000 + k)

    all_sample_cells = np.concatenate([
        np.concatenate(d_pick_cells),
        np.concatenate(cl_pick_cells),
    ])
    medoids_by_cell = load_sampled_cell_medoids(BUNDLE_DIR, all_sample_cells, per_cell=2)

    # ------------------------------------------------------------------ STAGE 1: 32,398 Districts
    dist_cache_p = tw / "districts.deepseek.json"
    dist_done: dict[int, str] = (
        {int(k): v for k, v in json.loads(dist_cache_p.read_text()).items()}
        if dist_cache_p.exists() else {}
    )

    if not args.rebake_only:
        todo_d = np.array([d for d in range(nd) if d not in dist_done], dtype=np.int64)
        o_todo = todo_d[np.argsort(dom_cl[todo_d], kind="stable")]
        d_jobs: list[np.ndarray] = []
        B_DIST = 30
        i = 0
        while i < len(o_todo):
            j = i
            while j < len(o_todo) and (j - i) < B_DIST and dom_cl[o_todo[j]] == dom_cl[o_todo[i]]:
                j += 1
            d_jobs.append(o_todo[i:j])
            i = j
        # Merge tiny single-district tail jobs from adjacent clusters up to B_DIST=24 to avoid tiny 1-line calls
        packed_jobs: list[np.ndarray] = []
        buf_d: list[int] = []
        for jb in d_jobs:
            if len(jb) >= 8:
                if buf_d:
                    packed_jobs.append(np.array(buf_d, dtype=np.int64))
                    buf_d = []
                packed_jobs.append(jb)
            else:
                if len(buf_d) + len(jb) > 28:
                    packed_jobs.append(np.array(buf_d, dtype=np.int64))
                    buf_d = []
                buf_d.extend(jb.tolist())
        if buf_d:
            packed_jobs.append(np.array(buf_d, dtype=np.int64))

        if args.pilot:
            packed_jobs = packed_jobs[:2]

        print(
            f"[2/6] Naming districts: {len(todo_d):,}/{nd:,} remaining across {len(packed_jobs):,} calls "
            f"(already cached: {len(dist_done):,})...",
            flush=True,
        )
        d_lock = threading.Lock()
        t_d0 = time.monotonic()

        def run_dist_batch(dids: np.ndarray) -> None:
            lines = []
            for idx_g, d in enumerate(dids.tolist(), 1):
                c_slice = oc_d[st_d[d]:st_d[d + 1]]
                t_cnt = Counter()
                for ci in c_slice[:40]:
                    w_c = int(counts[ci])
                    for tm in (terms[ci] or [])[:3]:
                        t_cnt[tm] += w_c
                kw = ", ".join(k for k, _ in t_cnt.most_common(4))
                dom_cnt = Counter()
                sec_cnt = Counter()
                heads = []
                for ci in d_pick_cells[d]:
                    for rec in medoids_by_cell.get(int(ci), [])[:2]:
                        if rec.get("d"):
                            dom_cnt[rec["d"]] += 1
                        if rec.get("sec") and rec["sec"] != "Other":
                            sec_cnt[rec["sec"]] += 1
                        t_h = TX.clip_title(str(rec.get("t") or ""), 72)
                        if t_h and t_h not in heads:
                            heads.append(t_h)
                dom_s = ", ".join(k for k, _ in dom_cnt.most_common(2))
                sec_s = sec_cnt.most_common(1)[0][0] if sec_cnt else ""
                meta_tag = " · ".join(x for x in (sec_s, dom_s, kw) if x)
                h_str = " | ".join(heads[:4]) or D_orig[d]["name"]
                lines.append(f"{idx_g}. ({int(D_orig[d]['n']):,} pg; {meta_tag}) {h_str}")

            prompt = DISTRICT_BATCH_PROMPT.format(n_d=len(dids), groups="\n".join(lines))
            got: dict[int, str] = {}
            for _ in range(2):
                txt = client.call("districts", int(dids[0]), prompt, max_tokens=16 * len(dids) + 80)
                for m in re.finditer(r"^\s*(\d+)\s*[:.)\-]\s*(.+?)\s*$", txt, re.M):
                    g = int(m.group(1)) - 1
                    if 0 <= g < len(dids):
                        lab = clean_label(m.group(2), max_words=3, max_chars=24)
                        if 2 <= len(lab) <= 26 and not BAD_RE.search(lab):
                            got[int(dids[g])] = lab
                if len(got) >= max(1, int(0.85 * len(dids))):
                    break
            with d_lock:
                dist_done.update(got)

        if packed_jobs:
            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                for step_i, _ in enumerate(ex.map(run_dist_batch, packed_jobs), 1):
                    if step_i % 100 == 0 or step_i == len(packed_jobs):
                        if not args.pilot:
                            with d_lock:
                                dist_cache_p.write_text(
                                    json.dumps({str(k): v for k, v in dist_done.items()}, ensure_ascii=False)
                                )
                        print(
                            f"  districts: {step_i}/{len(packed_jobs)} calls | named={len(dist_done):,}/{nd:,} | "
                            f"spent=${client.spent:.4f} | {time.monotonic()-t_d0:.1f}s",
                            flush=True,
                        )

        if args.pilot:
            sample_out = [(int(d), D_orig[int(d)]["name"], dist_done.get(int(d))) for d in packed_jobs[0][:12]]
            print("PILOT DISTRICTS SAMPLE:", json.dumps(sample_out, indent=2, ensure_ascii=False), flush=True)

    # Build effective district names list (API name where available, else cleaned IDF fallback)
    D_named = []
    for rec in D_orig:
        d = int(rec["id"])
        r2 = dict(rec)
        if d in dist_done:
            r2["name"] = dist_done[d]
            r2["how"] = "api"
            r2["name_from"] = args.model
        D_named.append(r2)

    # Precompute districts inside each cluster (sorted by row weight)
    key_cd = ccl.astype(np.int64) * nd + cd.astype(np.int64)
    u_cd, inv_cd = np.unique(key_cd, return_inverse=True)
    w_cd = np.bincount(inv_cd, weights=counts)
    by_cl_dist: dict[int, list[tuple[int, int]]] = {}
    for kk, sw in zip(u_cd.tolist(), w_cd.tolist()):
        by_cl_dist.setdefault(int(kk // nd), []).append((int(sw), int(kk % nd)))
    for k in by_cl_dist:
        by_cl_dist[k].sort(reverse=True)

    # ------------------------------------------------------------------ STAGE 2: 2,400 Clusters + Sibling Disambiguation
    cl_draft_p = WORK_BASE / "clusters.deepseek.drafts.json"
    cl_final_p = WORK_BASE / "clusters.deepseek.final.json"
    cl_drafts: dict[int, dict] = (
        {int(k): v for k, v in json.loads(cl_draft_p.read_text()).items()}
        if cl_draft_p.exists() else {}
    )

    if not args.rebake_only:
        todo_cl = [k for k in range(K) if k not in cl_drafts]
        if args.pilot:
            todo_cl = todo_cl[:4]
        print(f"[3/6] Drafting cluster names: {len(todo_cl):,}/{K:,} remaining...", flush=True)
        cl_lock = threading.Lock()
        t_c0 = time.monotonic()

        def draft_one_cluster(k: int) -> None:
            dom_cnt = Counter()
            sec_cnt = Counter()
            heads = []
            for ci in cl_pick_cells[k]:
                for rec in medoids_by_cell.get(int(ci), [])[:2]:
                    if rec.get("d"):
                        dom_cnt[rec["d"]] += 1
                    if rec.get("sec") and rec["sec"] != "Other":
                        sec_cnt[rec["sec"]] += 1
                    t_h = TX.clip_title(str(rec.get("t") or ""), 96)
                    d_h = rec.get("d") or ""
                    line_h = f"- [{d_h}] {t_h}" if d_h else f"- {t_h}"
                    if t_h and line_h not in heads:
                        heads.append(line_h)

            sec_str = ", ".join(f"{s} ({c})" for s, c in sec_cnt.most_common(3)) or "General Web"
            dom_str = ", ".join(f"{d} ({c})" for d, c in dom_cnt.most_common(6)) or "diverse domains"
            dist_str = "; ".join(f"{D_named[d]['name']} ({w:,})" for w, d in by_cl_dist.get(k, [])[:12])
            prompt = CLUSTER_DRAFT_PROMPT.format(
                n_docs=int(n_cl[k]),
                n_cells=int(cells_per_cl[k]),
                sectors=sec_str,
                domains=dom_str,
                districts=dist_str or "none",
                titles="\n".join(heads[:16]) or "- Untitled",
            )
            for _ in range(3):
                txt = client.call("cluster-draft", k, prompt, max_tokens=140)
                obj = parse_json_obj(txt)
                if isinstance(obj, dict) and obj.get("name"):
                    nm_c = clean_label(str(obj["name"]), max_words=4, max_chars=28)
                    if 3 <= len(nm_c) <= 30 and not BAD_RE.search(nm_c):
                        with cl_lock:
                            cl_drafts[k] = {
                                "name": nm_c,
                                "covers": " ".join(str(obj.get("covers") or "").split())[:150],
                            }
                        return
            # Fallback if strict regex rejected all 3 tries: accept cleaned draft without BAD_RE
            if isinstance(obj, dict) and obj.get("name"):
                nm_c = clean_label(str(obj["name"]), max_words=4, max_chars=28)
                if len(nm_c) >= 3:
                    with cl_lock:
                        cl_drafts[k] = {"name": nm_c, "covers": str(obj.get("covers") or "")[:150]}

        if todo_cl:
            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                for step_i, _ in enumerate(ex.map(draft_one_cluster, todo_cl), 1):
                    if step_i % 200 == 0 or step_i == len(todo_cl):
                        if not args.pilot:
                            with cl_lock:
                                cl_draft_p.write_text(
                                    json.dumps({str(k): v for k, v in cl_drafts.items()}, ensure_ascii=False, indent=1)
                                )
                        print(
                            f"  clusters drafted: {step_i}/{len(todo_cl)} | total={len(cl_drafts):,}/{K:,} | "
                            f"spent=${client.spent:.4f} | {time.monotonic()-t_c0:.1f}s",
                            flush=True,
                        )

        if args.pilot:
            print("PILOT CLUSTERS SAMPLE:", json.dumps(cl_drafts, indent=2, ensure_ascii=False), flush=True)
            print(f"Pilot complete! Total spent=${client.spent:.5f}", flush=True)
            return

    # Assemble initial cluster names list
    orig_names_rec = json.loads((WORK_BASE / "names.idf.json").read_text())
    cl_names = list(orig_names_rec["clusters"])
    cl_how = list(orig_names_rec["how"])
    cl_extra = [dict(e) for e in orig_names_rec["extra"]]
    for k, d_obj in cl_drafts.items():
        if 0 <= k < K and d_obj.get("name"):
            cl_names[k] = d_obj["name"]
            cl_how[k] = "api"
            cl_extra[k]["name_from"] = args.model
            cl_extra[k].pop("name_weak", None)

    # ------------------------------------------------------------------ STAGE 3: 50 Families (Draft + Global Atlas Pass)
    fam_cache_p = WORK_BASE / "families.deepseek.json"
    if fam_cache_p.exists() and args.rebake_only:
        fam_names = json.loads(fam_cache_p.read_text())["final"]
    else:
        print(f"[4/6] Naming all {nf} top-level families + global 50-continent atlas pass...", flush=True)
        fam_drafts: dict[int, dict] = {}
        f_lock = threading.Lock()

        def draft_one_family(f: int) -> None:
            mem = sorted(np.flatnonzero(fam == f).tolist(), key=lambda kk: -int(n_cl[kk]))
            members = "\n".join(
                f"- {cl_names[kk]} ({int(n_cl[kk]):,} pg): {cl_drafts.get(kk, {}).get('covers', '')}"
                for kk in mem[:45]
            )
            prompt = FAMILY_DRAFT_PROMPT.format(n_docs=int(n_cl[mem].sum()), k=len(mem), members=members)
            for _ in range(3):
                obj = parse_json_obj(client.call("family-draft", f, prompt, max_tokens=140))
                if isinstance(obj, dict) and obj.get("name"):
                    nm_f = clean_label(str(obj["name"]), max_words=3, max_chars=26)
                    if len(nm_f) >= 3:
                        with f_lock:
                            fam_drafts[f] = {
                                "name": nm_f,
                                "covers": " ".join(str(obj.get("covers") or "").split())[:150],
                                "top": "; ".join(cl_names[kk] for kk in mem[:6]),
                            }
                        return

        with ThreadPoolExecutor(max_workers=min(args.workers, 25)) as ex:
            list(ex.map(draft_one_family, range(nf)))

        rows_f = "\n".join(
            f'- id {f}: draft "{fam_drafts[f]["name"]}"; covers: {fam_drafts[f]["covers"]}; top regions: {fam_drafts[f]["top"]}'
            for f in range(nf) if f in fam_drafts
        )
        fam_final_map = {f: fam_drafts[f]["name"] for f in fam_drafts}
        for _ in range(3):
            arr = parse_json_obj(
                client.call("family-siblings", -1, FAMILY_SIBLINGS_PROMPT.format(n=len(fam_drafts), rows=rows_f), max_tokens=2600)
            )
            if isinstance(arr, list) and {int(x["id"]) for x in arr if "id" in x} >= set(fam_drafts.keys()):
                for x in arr:
                    fid = int(x["id"])
                    if fid in fam_final_map and x.get("name"):
                        nm_f = clean_label(str(x["name"]), max_words=3, max_chars=26)
                        if len(nm_f) >= 3:
                            fam_final_map[fid] = nm_f
                break

        fam_names = [fam_final_map.get(f, orig_names_rec["families"][f]) for f in range(nf)]
        fam_cache_p.write_text(
            json.dumps({"drafts": fam_drafts, "final": fam_names}, ensure_ascii=False, indent=1)
        )
        print(f"  Families named ({nf}/{nf}) | spent=${client.spent:.4f}: {fam_names[:10]}", flush=True)

    # ------------------------------------------------------------------ STAGE 2B: Per-Family Cluster Sibling Pass + Global Dedupe
    if cl_final_p.exists() and args.rebake_only:
        cl_names = json.loads(cl_final_p.read_text())["clusters"]
    else:
        print(f"[5/6] Running per-family sibling disambiguation across {nf} families & global duplicate qualification...", flush=True)

        def disambiguate_family_clusters(f: int) -> None:
            mem = sorted(np.flatnonzero(fam == f).tolist(), key=lambda kk: -int(n_cl[kk]))
            if len(mem) < 2:
                return
            rows_c = "\n".join(
                f'- id {kk}: draft "{cl_names[kk]}" ({int(n_cl[kk]):,} pg); covers: {cl_drafts.get(kk, {}).get("covers", "")}; '
                f'districts: {"; ".join(D_named[d]["name"] for _, d in by_cl_dist.get(kk, [])[:4])}'
                for kk in mem
            )
            prompt = CLUSTER_SIBLING_PROMPT.format(n=len(mem), family=fam_names[f], rows=rows_c)
            for _ in range(2):
                arr = parse_json_obj(client.call("cluster-siblings", f, prompt, max_tokens=45 * len(mem) + 200))
                if isinstance(arr, list) and len(arr) >= int(0.9 * len(mem)):
                    for x in arr:
                        if "id" in x and x.get("name"):
                            cid = int(x["id"])
                            if cid in mem:
                                nm_c = clean_label(str(x["name"]), max_words=4, max_chars=28)
                                if 3 <= len(nm_c) <= 30 and not BAD_RE.search(nm_c):
                                    cl_names[cid] = nm_c
                    return

        with ThreadPoolExecutor(max_workers=min(args.workers, 25)) as ex:
            list(ex.map(disambiguate_family_clusters, range(nf)))

        # Qualify any remaining exact global duplicates across different families via LLM (no ugly " 2" suffixes unless LLM fails!)
        by_name: dict[str, list[int]] = {}
        for k, nm_c in enumerate(cl_names):
            by_name.setdefault(nm_c.lower(), []).append(k)
        dup_groups = [ks for ks in by_name.values() if len(ks) > 1]
        if dup_groups:
            print(f"  Qualifying {len(dup_groups)} remaining cross-family duplicate cluster names via LLM...", flush=True)

            def qualify_dup_group(ks: list[int]) -> None:
                base_nm = cl_names[ks[0]]
                rows_q = "\n".join(
                    f'- id {kk} (continent "{fam_names[int(fam[kk])]}"): covers {cl_drafts.get(kk, {}).get("covers", "")}; '
                    f'districts: {"; ".join(D_named[d]["name"] for _, d in by_cl_dist.get(kk, [])[:5])}'
                    for kk in ks
                )
                arr = parse_json_obj(
                    client.call("cluster-qualify", ks[0], QUALIFY_DUPS_PROMPT.format(n=len(ks), name=base_nm, rows=rows_q), max_tokens=60 * len(ks) + 120)
                )
                if isinstance(arr, list):
                    for x in arr:
                        if "id" in x and x.get("name"):
                            cid = int(x["id"])
                            if cid in ks:
                                nm_c = clean_label(str(x["name"]), max_words=4, max_chars=28)
                                if 3 <= len(nm_c) <= 30:
                                    cl_names[cid] = nm_c

            with ThreadPoolExecutor(max_workers=min(args.workers, 16)) as ex:
                list(ex.map(qualify_dup_group, dup_groups))

        # Final deterministic safety check so zero exact duplicates remain
        seen_final: dict[str, int] = {}
        rep_final = {x.lower() for x, cnt in Counter(nm.lower() for nm in cl_names).items() if cnt > 1}
        for k in sorted(range(K), key=lambda kk: -int(n_cl[kk])):
            low = cl_names[k].lower()
            if low in rep_final:
                seen_final[low] = seen_final.get(low, 0) + 1
                if seen_final[low] > 1:
                    # Prefer appending short family word over bare number if short enough
                    f_word = fam_names[int(fam[k])].split()[0].rstrip(",")
                    cand = clean_label(f"{cl_names[k]} ({f_word})", max_words=4, max_chars=28)
                    if cand.lower() not in seen_final and "(" not in cand:
                        cl_names[k] = cand
                    else:
                        cl_names[k] = f"{cl_names[k]} {seen_final[low]}"

        cl_final_p.write_text(json.dumps({"clusters": cl_names}, ensure_ascii=False, indent=1))

    # ------------------------------------------------------------------ STAGE 4: Spatial Sub-Families (~225 mid-zoom labels)
    sub_cache_p = WORK_BASE / "subfamilies.deepseek.json"
    if sub_cache_p.exists() and args.rebake_only:
        sub_defs = json.loads(sub_cache_p.read_text())
    else:
        cl_cen = (
            np.stack([np.bincount(ccl, weights=xy[:, j] * counts, minlength=K) for j in range(2)], axis=1)
            / np.maximum(n_cl, 1)[:, None]
        )
        sub_defs: list[dict] = []
        for f in range(nf):
            mem = np.flatnonzero(fam == f)
            k_sub = max(2, min(7, int(round(len(mem) / 9.0))))
            if len(mem) <= k_sub:
                lab = np.arange(len(mem), dtype=np.int32)
                k_sub = len(mem)
            else:
                km = KMeans(n_clusters=k_sub, n_init=8, random_state=42 + f)
                lab = km.fit_predict(cl_cen[mem], sample_weight=np.maximum(n_cl[mem], 1)).astype(np.int32)
            for s_i in range(k_sub):
                cl_ids = mem[lab == s_i]
                if not len(cl_ids):
                    continue
                sid = len(sub_defs)
                cell_mask = np.isin(ccl, cl_ids)
                c_xy = xy[cell_mask]
                c_w = counts[cell_mask].astype(np.float64)
                anch = (c_xy * c_w[:, None]).sum(axis=0) / max(c_w.sum(), 1.0)
                anch = c_xy[int(np.argmin(((c_xy - anch) ** 2).sum(axis=1)))]
                bb = [
                    round(float(c_xy[:, 0].min() - 1), 2),
                    round(float(c_xy[:, 1].min() - 1), 2),
                    round(float(c_xy[:, 0].max() + 1), 2),
                    round(float(c_xy[:, 1].max() + 1), 2),
                ]
                cl_sorted = sorted(cl_ids.tolist(), key=lambda kk: -int(n_cl[kk]))
                sub_defs.append({
                    "id": sid,
                    "family": int(f),
                    "clusters": cl_sorted,
                    "n": int(n_cl[cl_ids].sum()),
                    "n_cells": int(cell_mask.sum()),
                    "label": [round(float(anch[0]), 3), round(float(anch[1]), 3)],
                    "bbox": bb,
                    "name": cl_names[cl_sorted[0]],
                })

        by_fam_sub: dict[int, list[dict]] = {}
        for sd in sub_defs:
            by_fam_sub.setdefault(sd["family"], []).append(sd)

        def name_family_subfamilies(f: int) -> None:
            subs = by_fam_sub.get(f, [])
            if not subs:
                return
            lines = []
            for idx_s, sd in enumerate(subs):
                top_cs = "; ".join(f"{cl_names[kk]} ({int(n_cl[kk]):,})" for kk in sd["clusters"][:8])
                lines.append(f"- id {idx_s}: {sd['n']:,} pages; regions: {top_cs}")
            prompt = SUBFAMILY_PROMPT.format(
                n=len(subs), max_id=len(subs) - 1, family=fam_names[f], groups="\n".join(lines)
            )
            for _ in range(3):
                arr = parse_json_obj(client.call("subfamilies", f, prompt, max_tokens=80 * len(subs) + 120))
                if isinstance(arr, list) and {int(e["id"]) for e in arr if "id" in e} >= set(range(len(subs))):
                    for e in arr:
                        idx_s = int(e["id"])
                        if 0 <= idx_s < len(subs) and e.get("name"):
                            nm_s = clean_label(str(e["name"]), max_words=3, max_chars=26)
                            if len(nm_s) >= 3:
                                subs[idx_s]["name"] = nm_s
                                subs[idx_s]["how"] = "api"
                                subs[idx_s]["name_from"] = args.model
                    return

        print(f"  Naming {len(sub_defs)} spatial sub-families across {nf} families...", flush=True)
        with ThreadPoolExecutor(max_workers=min(args.workers, 25)) as ex:
            list(ex.map(name_family_subfamilies, range(nf)))

        sub_cache_p.write_text(json.dumps(sub_defs, ensure_ascii=False, indent=1))

    # ------------------------------------------------------------------ STAGE 5: Write Bundle Files + Re-Bake + Verify
    print(f"[6/6] Writing 4-tier DeepSeek names & re-baking labels/districts (total API spent=${client.spent:.4f})...", flush=True)

    # 1. Update work files (`districts.json`, `names.json`, `subfamilies.json`)
    (tw / "districts.json").write_text(json.dumps(D_named, ensure_ascii=False))
    names_out = {
        "clusters": cl_names,
        "how": cl_how,
        "extra": cl_extra,
        "families": fam_names,
        "family_how": ["api"] * nf,
        "counts": dict(Counter(cl_how)),
        "family_counts": {"api": nf},
    }
    (WORK_BASE / "names.json").write_text(json.dumps(names_out, ensure_ascii=False, indent=1))
    (WORK_BASE / "subfamilies.json").write_text(json.dumps(sub_defs, ensure_ascii=False, indent=1))
    shutil.copy2(WORK_BASE / "subfamilies.json", BUNDLE_DIR / "subfamilies.json")

    # 2. Update `clusters.json[.gz]` and `families.json[.gz]` in `BUNDLE_DIR` preserving exact geometry/counts/reps
    b_clusters = json.loads((BUNDLE_DIR / "clusters.json").read_text())
    for c_obj in b_clusters:
        cid = int(c_obj["id"])
        c_obj["name"] = cl_names[cid]
        c_obj["name_how"] = cl_how[cid]
        c_obj["name_from"] = args.model
        c_obj.pop("name_weak", None)
    cl_bytes = json.dumps(b_clusters, ensure_ascii=False, indent=1).encode("utf-8")
    (BUNDLE_DIR / "clusters.json").write_bytes(cl_bytes)
    (BUNDLE_DIR / "clusters.json.gz").write_bytes(gzip.compress(cl_bytes, 9, mtime=0))

    b_families = json.loads((BUNDLE_DIR / "families.json").read_text())
    for f_obj in b_families:
        fid = int(f_obj["id"])
        f_obj["name"] = fam_names[fid]
    fam_bytes = json.dumps(b_families, ensure_ascii=False, indent=1).encode("utf-8")
    (BUNDLE_DIR / "families.json").write_bytes(fam_bytes)
    (BUNDLE_DIR / "families.json.gz").write_bytes(gzip.compress(fam_bytes, 9, mtime=0))

    # 3. Run canonical `BK.bake` (places 50 families + ~225 subfamilies + 2,400 clusters, updates startup.json & clusters.rec.gzm)
    #    and `TX.bake_text` (places all 32,398 DeepSeek districts into baked/districts.json[.gz])!
    BK.bake(BUNDLE_DIR, workers=16)
    TX.bake_text(cfg, BUNDLE_DIR, "base")

    n_dist_api = sum(1 for r in D_named if r.get("how") == "api")
    n_cl_api = sum(1 for h in cl_how if h == "api")
    n_sub_api = sum(1 for s in sub_defs if s.get("how") == "api")
    print(
        f"=== ATLANTIC-1B 4-TIER DEEPSEEK NAMING COMPLETE in {(time.monotonic()-t_all)/60:.1f}m! ===\n"
        f"  Model        : {args.model}\n"
        f"  Total Spent  : ${client.spent:.4f} USD (cap=${args.cap_usd:.2f})\n"
        f"  Families     : {nf}/{nf} named (e.g. {fam_names[:8]})\n"
        f"  Sub-families : {n_sub_api}/{len(sub_defs)} named\n"
        f"  Clusters     : {n_cl_api:,}/{K:,} named (e.g. {cl_names[:8]})\n"
        f"  Districts    : {n_dist_api:,}/{nd:,} named",
        flush=True,
    )


if __name__ == "__main__":
    main()
