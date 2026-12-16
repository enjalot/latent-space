"""Unified 4-Tier + Cell (`>=100` docs) DeepSeek V4.1 Flash (`deepseek/deepseek-v4.1-flash-1214`) Naming for FineWeb 2.17B!

Names the full `fineweb2b-plus-openalex` (`2,172,954,876` rows across FineWeb + OpenAlex 125.1M) across ALL 5 levels:
  1. Districts (`32,556` districts: `32,025` Web + `531` OpenAlex scholarly outskirts)
  2. Clusters (`2,931` regions: `2,400` Web + `531` OpenAlex, with spatial sibling disambiguation in <=55-cluster batches
     + cross-family duplicate qualification)
  3. Families (`51` continents: `50` Web continents + `1` OpenAlex 125M scholarly continent, with 51-continent atlas pass)
  4. Sub-families (`~285` mid-zoom sub-areas: `2..7` per Web continent + `16` across the 531-cluster OpenAlex continent)
  5. Cells `>= min_docs` (`2,010,417` cells at `--min-docs 100`, covering `99.51%` of all `2.173B` documents!)

Because `fineweb1b` (`1.01B`), `fineweb1b-plus-openalex` (`1.14B`), and `fineweb2b-plus-openalex` (`2.17B`) share one
exact prefix-aligned ID space, Stage 6 automatically propagates the new names and `celltext.api.json` across ALL THREE
toggle bundles, re-bakes `BK.bake` + `TX.bake_text` on all three (`0` GPU), preserves `.idf.json` backups, and sets `a+rX`.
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
import subprocess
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

CONFIG_PATH = REPO / "configs/fineweb1b_gsv.toml"
HEXMAP_OUT = Path("/data2/hunt-lab/hexmap")
BUNDLE_2B = HEXMAP_OUT / "fineweb2b-plus-openalex"
BUNDLE_1B_OA = HEXMAP_OUT / "fineweb1b-plus-openalex"
BUNDLE_1B = HEXMAP_OUT / "fineweb1b"
WORK_ROOT = Path("/data2/hunt-lab/hexmap/build/fineweb1b")
WORK_BASE = WORK_ROOT / "base"
WORK_UPD = WORK_ROOT / "update"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash-1214"

INFO_INDEX_DT = np.dtype([("file", "<u2"), ("res", "<u2"), ("len", "<u4"), ("off", "<u8")])
BAD_RE = re.compile(
    r"\b(misc\w*|various|general|other|untitled|unknown|website|websites|webpages?|pages?|articles?|documents?|mixed|broad|region\s*\d+|district\s*\d+|cluster\s*\d+|cell\s*\d+)\b"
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


def clean_label(s: str, max_words: int = 4, max_chars: int = 28) -> str:
    s = " ".join(str(s or "").splitlines()[0].split()).strip(" \"'`.*:-•")
    s = re.sub(r"^(name|label|region|district|family|subfamily|cell)\s*[:\-]\s*", "", s, flags=re.I).strip(" \"'`")
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s).strip()
    words = s.split()[:max_words]
    small = {"&", "and", "of", "in", "on", "for", "to", "by", "vs"}
    out_w = []
    for idx, w in enumerate(words):
        lw = w.lower()
        if idx > 0 and lw in small:
            out_w.append("&" if lw == "and" and len(" ".join(out_w)) > 14 else lw)
        elif w.isupper() and len(w) <= 6:
            out_w.append(w)
        elif any(ch.isupper() for ch in w[1:]):
            out_w.append(w)
        else:
            out_w.append(w[:1].upper() + w[1:])
    res = " ".join(out_w)
    if len(res) > max_chars:
        cut = res[:max_chars].rsplit(" ", 1)[0]
        res = cut if len(cut) >= 6 else res[:max_chars]
    res = re.sub(r"(?:\s+(?:and|or|of|in|on|for|to|by|with|vs|&|the|a|an))+$", "", res, flags=re.I)
    return res.rstrip(" ,;:-&.")


def parse_json_obj(txt: str):
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip(), flags=re.I | re.M)
    m = re.search(r"\{.*\}|\[.*\]", cleaned, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


class LedgerClient:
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
            for ln in self.ledger_path.read_text().splitlines():
                if ln.strip():
                    try:
                        self._spent += float(json.loads(ln).get("cost") or 0.0)
                        self._calls += 1
                    except Exception:
                        pass

    @property
    def spent(self) -> float:
        with self.lock:
            return self._spent

    def call(self, kind: str, gid: int | str, prompt: str, max_tokens: int = 400) -> str:
        with self.lock:
            if self._spent >= self.cap_usd * 0.99:
                raise RuntimeError(f"Spending cap ${self.cap_usd:.2f} reached (spent=${self._spent:.4f})")

        body = json.dumps({
            "model": self.model,
            "max_tokens": int(max_tokens),
            "temperature": 0.2,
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
                    "X-Title": "FineWeb 2.17B HexMap Naming",
                },
            )
            try:
                raw = urllib.request.urlopen(req, timeout=120).read()
                resp = json.loads(raw)
                if "choices" in resp and resp["choices"]:
                    break
                last_err = f"No choices: {str(resp)[:180]}"
            except urllib.error.HTTPError as e:
                eb = e.read()[:220]
                last_err = f"HTTP {e.code}: {eb!r}"
                if e.code not in (408, 429, 500, 502, 503, 504):
                    raise RuntimeError(f"OpenRouter {last_err}") from None
            except Exception as e:
                last_err = str(e)[:180]
            time.sleep(min(20.0, 1.3 * (2 ** attempt)))

        if not resp or "choices" not in resp or not resp["choices"]:
            raise RuntimeError(f"OpenRouter failed ({kind}:{gid}): {last_err}")

        u = resp.get("usage") or {}
        p_tok = int(u.get("prompt_tokens") or 0)
        c_tok = int(u.get("completion_tokens") or 0)
        cost = u.get("cost")
        if cost is None:
            cost = p_tok * 0.30e-6 + c_tok * 1.20e-6
        cost = float(cost)
        txt = (resp["choices"][0].get("message") or {}).get("content") or ""

        rec = {
            "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "kind": kind,
            "id": gid,
            "tokens_in": p_tok,
            "tokens_out": c_tok,
            "cost": round(cost, 8),
            "s": round(time.monotonic() - t0, 2),
        }
        with self.lock:
            self._spent += cost
            self._calls += 1
            with open(self.ledger_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        return txt


def spatially_spread_cells(cell_ids: np.ndarray, xy: np.ndarray, counts: np.ndarray, k_pick: int, seed: int) -> np.ndarray:
    live = cell_ids[counts[cell_ids] > 0]
    if len(live) <= k_pick:
        return live
    pts = xy[live]
    span_x = float(pts[:, 0].max() - pts[:, 0].min())
    span_y = float(pts[:, 1].max() - pts[:, 1].min())
    axis = pts[:, 0] + 0.37 * pts[:, 1] if span_x >= span_y else pts[:, 1] + 0.37 * pts[:, 0]
    live_sorted = live[np.argsort(axis, kind="stable")]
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
        picked.append(int(rng.choice(seg, p=ws / ws.sum())))
    return np.array(picked, dtype=np.int64)


def load_sampled_medoids_parallel(bdir: Path, cell_ids: np.ndarray, per_cell: int = 2) -> dict[int, list[dict]]:
    t0 = time.monotonic()
    man = json.loads((bdir / "manifest.json").read_text())
    files = man["baked"]["info"]["files"]
    idx = np.fromfile(bdir / "baked/info/cells.bin", INFO_INDEX_DT)
    cids = np.unique(cell_ids.astype(np.int64))
    ents = idx[cids]
    ok = ents["len"] > 0
    cids = cids[ok]
    ents = ents[ok]
    ord_f = np.lexsort((ents["off"], ents["file"]))
    cids = cids[ord_f]
    ents = ents[ord_f]

    f_nos = ents["file"].astype(np.int32)
    u_files, starts = np.unique(f_nos, return_index=True)
    ends = np.r_[starts[1:], len(f_nos)]
    file_jobs = [(int(fn), cids[s:e], ents[s:e]) for fn, s, e in zip(u_files, starts, ends)]

    def _read_one(job):
        fn, fc, fe = job
        loc_out: dict[int, list[dict]] = {}
        fp = (bdir / files[fn]).resolve()
        with open(fp, "rb") as fh:
            for cid, ent in zip(fc.tolist(), fe):
                fh.seek(int(ent["off"]))
                raw = zlib.decompress(fh.read(int(ent["len"])), 31)
                lines = raw.decode("utf-8", "replace").splitlines()[:per_cell]
                loc_out[cid] = [json.loads(ln) for ln in lines if ln.strip()]
        return loc_out

    out: dict[int, list[dict]] = {}
    with ThreadPoolExecutor(max_workers=12) as ex:
        for d_part in ex.map(_read_one, file_jobs):
            out.update(d_part)
    print(f"  Read medoids for {len(out):,} spatially-spread cells across {len(file_jobs)} info shards in {time.monotonic()-t0:.1f}s", flush=True)
    return out


def extract_cell_summaries_parallel(bdir: Path, target_cells: np.ndarray) -> dict[int, str]:
    t0 = time.monotonic()
    man = json.loads((bdir / "manifest.json").read_text())
    files = man["baked"]["info"]["files"]
    idx = np.fromfile(bdir / "baked/info/cells.bin", INFO_INDEX_DT)
    cids = np.unique(target_cells.astype(np.int64))
    ents = idx[cids]
    ok = ents["len"] > 0
    cids = cids[ok]
    ents = ents[ok]
    ord_f = np.lexsort((ents["off"], ents["file"]))
    cids = cids[ord_f]
    ents = ents[ord_f]

    f_nos = ents["file"].astype(np.int32)
    u_files, starts = np.unique(f_nos, return_index=True)
    ends = np.r_[starts[1:], len(f_nos)]
    file_jobs = [(int(fn), cids[s:e], ents[s:e]) for fn, s, e in zip(u_files, starts, ends)]

    def _read_one(job):
        fn, fc, fe = job
        loc_out: dict[int, str] = {}
        fp = (bdir / files[fn]).resolve()
        with open(fp, "rb") as fh:
            for cid, ent in zip(fc.tolist(), fe):
                fh.seek(int(ent["off"]))
                raw = zlib.decompress(fh.read(int(ent["len"])), 31)
                lines = raw.decode("utf-8", "replace").splitlines()[:6]
                tags = Counter()
                heads = []
                for ln in lines:
                    if not ln.strip():
                        continue
                    rec = json.loads(ln)
                    tag = rec.get("d") or rec.get("tp") or rec.get("f")
                    if tag:
                        tags[str(tag)[:36]] += 1
                    th = TX.clip_title(str(rec.get("t") or ""), 54)
                    if th and th not in heads:
                        heads.append(th)
                    if len(heads) >= 4:
                        break
                top_tag = tags.most_common(1)[0][0] if tags else ""
                h_join = " | ".join(heads) or "Untitled"
                loc_out[cid] = f"[{top_tag}] {h_join}" if top_tag else h_join
        return loc_out

    summaries: dict[int, str] = {}
    with ThreadPoolExecutor(max_workers=12) as ex:
        for d_part in ex.map(_read_one, file_jobs):
            summaries.update(d_part)
    print(f"  Extracted {len(summaries):,} cell summaries across {len(file_jobs)} info shards in {time.monotonic()-t0:.1f}s", flush=True)
    return summaries


DISTRICT_BATCH_PROMPT = """You are naming {n_d} local districts inside one region of a map of 2.17 billion FineWeb web pages and OpenAlex scholarly papers.
Each numbered line shows a district's document count, top websites or scholarly fields/topics, keywords, and representative titles:
{groups}

Write a concise, specific map label for each district:
- 1 to 3 words, at most 24 characters, Title Case, plain noun phrase (e.g. "Roof Flashing Repair", "Wireless Network Coding", "React Hook Guides", "Pediatric Oncology Trials").
- Sibling districts in this list MUST have distinct names so a reader zooming in can tell them apart.
- Never output raw ".com"/".org" domains, never append numbers ("Network 2"), and never use vague filler ("Web Pages", "General", "Misc", "Various", "Articles", "Studies").

Reply with one line per district and nothing else, in the exact format:
1: <label>"""

CLUSTER_DRAFT_PROMPT = """You are naming one region on a semantic map of 2.17 billion FineWeb web pages and OpenAlex scholarly works.
This region holds {n_docs:,} documents across {n_cells:,} hex cells.
- Top domains or scholarly fields/topics: {domains}
- Local districts inside this region: {districts}
- Representative titles sampled across the whole region:
{titles}

Give this region a clear map name:
- 2 to 4 words, at most 28 characters, Title Case, specific plain noun phrase describing the subject or genre here (e.g. "Residential Roofing & Stucco", "MIMO Wireless Communications", "Fanfiction Story Archives", "Corporate Tax Compliance").
- Never join two unrelated subjects with "&", never use raw ".com" domains, dates, numbers, or vague words ("General", "Misc", "Various", "Web Pages", "Articles", "Research").

Reply with JSON only: {{"name": "...", "covers": "one short phrase (<=14 words) on what documents sit here"}}"""

CLUSTER_SIBLING_PROMPT = """Below are {n} neighbouring regions inside "{family}" on a map of 2.17 billion web pages and scholarly works, each with its draft name, document count, what it covers, and top local districts:
{rows}

Review all {n} names together so a reader scanning this area can tell every region apart:
- Keep any draft name that is already clear, specific, and distinct.
- Refine identical or easily confused names using their specific subject/districts so every region in this list is distinct (never disambiguate with numbers like "1", "2").
- Rules: 2 to 4 words, at most 28 characters, Title Case, plain noun phrase, no ".com", no dates/numbers, no vague filler ("General", "Broad", "Other", "Various", "Misc").

Reply with JSON only: [{{"id": <id>, "name": "..."}}, ...] covering every id in this list."""

QUALIFY_DUPS_PROMPT = """These {n} regions from different areas of a 2.17B-document map ended up with the exact same name "{name}". Give each region a distinct 2 to 4 word Title Case name (<= 28 chars) by adding or substituting a concrete topic/genre qualifier drawn from what it actually covers (never numbers like "1"/"2", never vague words like "General"/"Other"):
{rows}

Reply with JSON only: [{{"id": <id>, "name": "..."}}, ...] covering every id."""

FAMILY_DRAFT_PROMPT = """You are naming one major continent (holding {n_docs:,} documents across {k} regions) on a world map of 2.17 billion FineWeb web pages and OpenAlex scholarly papers.
Its regions, largest first:
{members}

Name this continent for a reader viewing the entire map from far away:
- 2 or 3 plain words, at most 26 characters, Title Case, broad noun phrase true of most of these regions.
- No brand names, no single-person/city proper nouns, no ".com", no dates or numbers.

Reply with JSON only: {{"name": "...", "covers": "one short line summarizing the continent"}}"""

FAMILY_SIBLINGS_PROMPT = """Below are all {n} top-level continents of a world map of 2.17 billion web pages and OpenAlex scholarly works, with their draft names, what they cover, and their largest member regions:
{rows}

Produce the final atlas list of {n} continent names read together on the zoomed-out map:
- Every continent MUST have a distinct, immediately understandable 2 or 3 word Title Case name (at most 26 characters).
- Keep drafts that already work well; refine any pair that overlaps, and remove narrow proper nouns or awkward pairings.
- No numbers, no ".com", no vague words ("General", "Miscellaneous", "Various").

Reply with JSON only: [{{"id": 0, "name": "..."}}, ...] covering all {n} ids."""

SUBFAMILY_PROMPT = """You are naming {n} sub-areas inside the continent "{family}" on a map of 2.17 billion web pages and scholarly works.
Each sub-area groups neighbouring regions on the map (largest regions listed):
{groups}

Give each sub-area a distinct mid-zoom atlas name (2 or 3 words, at most 26 characters, Title Case, plain noun phrase) sitting naturally in generality between "{family}" and its individual regions:
- Every sub-area must have a different name and must not simply repeat "{family}".
- No numbers, no ".com", no vague words ("General", "Other", "Misc").

Reply with JSON only: [{{"id": 0, "name": "..."}}, ...] covering ids 0..{max_id}."""

CELL_BATCH_PROMPT = """Each numbered line below is one hex cell inside region "{cluster}" on a map of 2.17 billion FineWeb web pages and OpenAlex scholarly works.
Each line shows the cell's local district, top domain or scholarly topic, and up to 4 representative titles:
{groups}

For each cell, write a concise, specific label for what its documents are about and what sets it apart from neighbouring cells:
- 2 to 4 words, at most 28 characters, Title Case, specific noun phrase (e.g. "Chimney Flashing Leaks", "MIMO Relay Channel Coding", "Teen Fantasy Fanfiction", "Roth IRA Tax Rules").
- Make sibling cells distinct where their titles differ; never output raw ".com"/".org" domains, never output vague filler ("Web Pages", "General", "Misc", "Articles", "Studies"), and no trailing punctuation.

Reply with one line per cell and nothing else, in the exact format:
1: <label>"""


def backup_once(src: Path, dst: Path) -> None:
    if src.exists() and not dst.exists():
        shutil.copy2(src, dst)


def wait_for_unit_if_active(unit_name: str) -> None:
    waited = False
    while subprocess.run(["systemctl", "--user", "is-active", "--quiet", unit_name]).returncode == 0:
        if not waited:
            print(f"  [queue] Waiting for `{unit_name}` to finish OpenRouter calls before starting FineWeb API workers...", flush=True)
            waited = True
        time.sleep(12)
    if waited:
        print(f"  [queue] `{unit_name}` finished — starting FineWeb OpenRouter workers now!", flush=True)


def update_bundle_json(bdir: Path, cl_names: list[str], fam_names: list[str], sub_defs: list[dict], model: str) -> None:
    b_clusters = json.loads((bdir / "clusters.json").read_text())
    for c_obj in b_clusters:
        cid = int(c_obj["id"])
        if cid < len(cl_names):
            c_obj["name"] = cl_names[cid]
            c_obj["name_how"] = "api"
            c_obj["name_from"] = model
            c_obj.pop("name_weak", None)
    cl_bytes = json.dumps(b_clusters, ensure_ascii=False, indent=1).encode("utf-8")
    (bdir / "clusters.json").write_bytes(cl_bytes)
    (bdir / "clusters.json.gz").write_bytes(gzip.compress(cl_bytes, 9, mtime=0))

    b_families = json.loads((bdir / "families.json").read_text())
    for f_obj in b_families:
        fid = int(f_obj["id"])
        if fid < len(fam_names):
            f_obj["name"] = fam_names[fid]
    fam_bytes = json.dumps(b_families, ensure_ascii=False, indent=1).encode("utf-8")
    (bdir / "families.json").write_bytes(fam_bytes)
    (bdir / "families.json.gz").write_bytes(gzip.compress(fam_bytes, 9, mtime=0))

    (bdir / "subfamilies.json").write_text(json.dumps(sub_defs, ensure_ascii=False, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--min-docs", type=int, default=100)
    ap.add_argument("--cap-usd", type=float, default=25.0)
    ap.add_argument("--workers", type=int, default=56)
    ap.add_argument("--wait-unit", default="", help="Optional systemd --user unit to wait for before OpenRouter calls")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--rebake-only", action="store_true")
    args = ap.parse_args()

    t_all = time.monotonic()
    cfg = C.load(CONFIG_PATH)
    key = load_openrouter_key()
    ledger_p = WORK_UPD / "fineweb2b-deepseek-ledger.jsonl"
    client = LedgerClient(key=key, model=args.model, ledger_path=ledger_p, cap_usd=args.cap_usd)

    # Back up original $0 IDF files in both update and base work dirs + all 3 bundles
    for w_dir in (WORK_UPD, WORK_BASE):
        backup_once(w_dir / "text/districts.json", w_dir / "text/districts.idf.json")
        backup_once(w_dir / "names.json", w_dir / "names.idf.json")
        backup_once(w_dir / "subfamilies.json", w_dir / "subfamilies.idf.json")
    for b_dir in (BUNDLE_2B, BUNDLE_1B_OA, BUNDLE_1B):
        backup_once(b_dir / "clusters.json", WORK_UPD / f"{b_dir.name}.clusters.idf.json")
        backup_once(b_dir / "families.json", WORK_UPD / f"{b_dir.name}.families.idf.json")

    print(
        f"=== FineWeb 2.17B Unified 4-Tier + Cell (>={args.min_docs}) DeepSeek Naming | "
        f"model={args.model} | cap=${args.cap_usd:.2f} | spent=${client.spent:.4f} ===",
        flush=True,
    )

    L_upd = dict(np.load(WORK_UPD / "layout.npz"))
    L_base = dict(np.load(WORK_BASE / "layout.npz"))
    nb = len(L_base["cq"])
    Kb = int(L_base["ccl"].max()) + 1
    nfb = int(L_base["fam"].max()) + 1

    cells_2b = np.fromfile(BUNDLE_2B / "cells.bin", REC)
    nc = len(cells_2b)
    counts = cells_2b["count"].astype(np.int64)
    ccl = L_upd["ccl"].astype(np.int32)
    fam = L_upd["fam"].astype(np.int32)
    K = int(ccl.max()) + 1
    nf = int(fam.max()) + 1
    xy = H.hex_center(cells_2b["q"], cells_2b["r"])

    tw_u = WORK_UPD / "text"
    tw_b = WORK_BASE / "text"
    cd = np.load(tw_u / "cell_district.i32.npy").astype(np.int32)
    D_orig = json.loads((tw_u / "districts.idf.json").read_text())
    D_base_orig = json.loads((tw_b / "districts.idf.json").read_text())
    nd = len(D_orig)
    nd_b = len(D_base_orig)
    terms = json.loads((tw_u / "terms.json").read_text())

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
    ud, ucl = u_dc // K, u_dc % K
    o_dc = np.lexsort((-w_dc, ud))
    first_dc = o_dc[np.r_[True, ud[o_dc][1:] != ud[o_dc][:-1]]]
    dom_cl = np.zeros(nd, dtype=np.int64)
    dom_cl[ud[first_dc]] = ucl[first_dc]

    # Pre-extract 4-tier spatially-spread medoids from local NVMe (overlaps cleanly with any running job!)
    print("[1/6] Extracting spatially-spread 4-tier medoid samples across 724 chained info shards...", flush=True)
    d_pick = [spatially_spread_cells(oc_d[st_d[d]:st_d[d + 1]], xy, counts, k_pick=4, seed=200_000 + d) for d in range(nd)]
    cl_pick = [spatially_spread_cells(oc_cl[st_cl[k]:st_cl[k + 1]], xy, counts, k_pick=16, seed=700_000 + k) for k in range(K)]
    if args.pilot:
        sample_4t = np.concatenate([np.concatenate(d_pick[:40]), np.concatenate(cl_pick[:4]), np.concatenate(cl_pick[-4:])])
    else:
        sample_4t = np.concatenate([np.concatenate(d_pick), np.concatenate(cl_pick)])
    medoids_4t = load_sampled_medoids_parallel(BUNDLE_2B, sample_4t, per_cell=2)

    if args.wait_unit and not args.pilot and not args.rebake_only:
        wait_for_unit_if_active(args.wait_unit)

    # ------------------------------------------------------------------ STAGE 1: 32,556 Districts
    dist_cache_p = tw_u / "districts.deepseek.json"
    dist_done: dict[int, str] = (
        {int(k): v for k, v in json.loads(dist_cache_p.read_text()).items()}
        if dist_cache_p.exists() else {}
    )

    if not args.rebake_only:
        todo_d = np.array([d for d in range(nd) if d not in dist_done], dtype=np.int64)
        o_todo = todo_d[np.argsort(dom_cl[todo_d], kind="stable")]
        raw_jobs: list[np.ndarray] = []
        i = 0
        while i < len(o_todo):
            j = i
            while j < len(o_todo) and (j - i) < 30 and dom_cl[o_todo[j]] == dom_cl[o_todo[i]]:
                j += 1
            raw_jobs.append(o_todo[i:j])
            i = j
        packed_d_jobs: list[np.ndarray] = []
        buf_d: list[int] = []
        for jb in raw_jobs:
            if len(jb) >= 10:
                if buf_d:
                    packed_d_jobs.append(np.array(buf_d, dtype=np.int64))
                    buf_d = []
                packed_d_jobs.append(jb)
            else:
                if len(buf_d) + len(jb) > 28:
                    packed_d_jobs.append(np.array(buf_d, dtype=np.int64))
                    buf_d = []
                buf_d.extend(jb.tolist())
        if buf_d:
            packed_d_jobs.append(np.array(buf_d, dtype=np.int64))

        if args.pilot:
            packed_d_jobs = [np.arange(0, 12, dtype=np.int64)]

        print(f"[2/6] Naming {len(todo_d):,}/{nd:,} districts across {len(packed_d_jobs):,} calls...", flush=True)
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
                tag_cnt = Counter()
                heads = []
                for ci in d_pick[d]:
                    for rec in medoids_4t.get(int(ci), [])[:2]:
                        tag = rec.get("d") or rec.get("tp") or rec.get("f")
                        if tag:
                            tag_cnt[str(tag)[:36]] += 1
                        th = TX.clip_title(str(rec.get("t") or ""), 72)
                        if th and th not in heads:
                            heads.append(th)
                tag_s = ", ".join(k for k, _ in tag_cnt.most_common(2))
                meta_tag = " · ".join(x for x in (tag_s, kw) if x)
                h_str = " | ".join(heads[:4]) or D_orig[d]["name"]
                lines.append(f"{idx_g}. ({int(counts[c_slice].sum()):,} doc; {meta_tag}) {h_str}")
            prompt = DISTRICT_BATCH_PROMPT.format(n_d=len(dids), groups="\n".join(lines))
            got: dict[int, str] = {}
            for _ in range(2):
                txt = client.call("districts", int(dids[0]), prompt, max_tokens=15 * len(dids) + 80)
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

        if packed_d_jobs:
            with ThreadPoolExecutor(max_workers=min(args.workers, 36)) as ex:
                for step_i, _ in enumerate(ex.map(run_dist_batch, packed_d_jobs), 1):
                    if step_i % 150 == 0 or step_i == len(packed_d_jobs):
                        if not args.pilot:
                            with d_lock:
                                dist_cache_p.write_text(json.dumps({str(k): v for k, v in dist_done.items()}, ensure_ascii=False))
                        print(
                            f"  districts: {step_i}/{len(packed_d_jobs)} | named={len(dist_done):,}/{nd:,} | "
                            f"spent=${client.spent:.4f} | {time.monotonic()-t_d0:.1f}s",
                            flush=True,
                        )

    D_named = []
    for rec in D_orig:
        d = int(rec["id"])
        r2 = dict(rec)
        r2["n"] = int(counts[oc_d[st_d[d]:st_d[d + 1]]].sum())
        if d in dist_done:
            r2["name"] = dist_done[d]
            r2["how"] = "api"
            r2["name_from"] = args.model
        D_named.append(r2)

    key_cd = ccl.astype(np.int64) * nd + cd.astype(np.int64)
    u_cd, inv_cd = np.unique(key_cd, return_inverse=True)
    w_cd = np.bincount(inv_cd, weights=counts)
    by_cl_dist: dict[int, list[tuple[int, int]]] = {}
    for kk, sw in zip(u_cd.tolist(), w_cd.tolist()):
        by_cl_dist.setdefault(int(kk // nd), []).append((int(sw), int(kk % nd)))
    for k in by_cl_dist:
        by_cl_dist[k].sort(reverse=True)

    # ------------------------------------------------------------------ STAGE 2: 2,931 Clusters
    cl_draft_p = WORK_UPD / "clusters.deepseek.drafts.json"
    cl_final_p = WORK_UPD / "clusters.deepseek.final.json"
    cl_drafts: dict[int, dict] = (
        {int(k): v for k, v in json.loads(cl_draft_p.read_text()).items()}
        if cl_draft_p.exists() else {}
    )

    if not args.rebake_only:
        todo_cl = [0, 1, K - 2, K - 1] if args.pilot else [k for k in range(K) if k not in cl_drafts]
        print(f"[3/6] Drafting {len(todo_cl):,}/{K:,} cluster names...", flush=True)
        cl_lock = threading.Lock()
        t_c0 = time.monotonic()

        def draft_cluster(k: int) -> None:
            tag_cnt = Counter()
            heads = []
            for ci in cl_pick[k]:
                for rec in medoids_4t.get(int(ci), [])[:2]:
                    tag = rec.get("d") or (f"{rec.get('f')} / {rec.get('tp')}" if rec.get("f") else rec.get("tp"))
                    if tag:
                        tag_cnt[str(tag)[:48]] += 1
                    th = TX.clip_title(str(rec.get("t") or ""), 96)
                    short_tag = rec.get("d") or rec.get("f") or ""
                    lh = f"- [{short_tag}] {th}" if short_tag else f"- {th}"
                    if th and lh not in heads:
                        heads.append(lh)
            dom_str = ", ".join(f"{d} ({c})" for d, c in tag_cnt.most_common(6)) or "diverse sources"
            dist_str = "; ".join(f"{D_named[d]['name']} ({w:,})" for w, d in by_cl_dist.get(k, [])[:12])
            prompt = CLUSTER_DRAFT_PROMPT.format(
                n_docs=int(n_cl[k]),
                n_cells=int(cells_per_cl[k]),
                domains=dom_str,
                districts=dist_str or "none",
                titles="\n".join(heads[:16]) or "- Untitled",
            )
            obj = None
            for _ in range(3):
                obj = parse_json_obj(client.call("cluster-draft", k, prompt, max_tokens=140))
                if isinstance(obj, dict) and obj.get("name"):
                    nm_c = clean_label(str(obj["name"]), max_words=4, max_chars=28)
                    if 3 <= len(nm_c) <= 30 and not BAD_RE.search(nm_c):
                        with cl_lock:
                            cl_drafts[k] = {"name": nm_c, "covers": " ".join(str(obj.get("covers") or "").split())[:150]}
                        return
            if isinstance(obj, dict) and obj.get("name"):
                nm_c = clean_label(str(obj["name"]), max_words=4, max_chars=28)
                if len(nm_c) >= 3:
                    with cl_lock:
                        cl_drafts[k] = {"name": nm_c, "covers": str(obj.get("covers") or "")[:150]}

        if todo_cl:
            with ThreadPoolExecutor(max_workers=min(args.workers, 36)) as ex:
                for step_i, _ in enumerate(ex.map(draft_cluster, todo_cl), 1):
                    if step_i % 300 == 0 or step_i == len(todo_cl):
                        if not args.pilot:
                            with cl_lock:
                                cl_draft_p.write_text(json.dumps({str(k): v for k, v in cl_drafts.items()}, ensure_ascii=False, indent=1))
                        print(
                            f"  clusters drafted: {step_i}/{len(todo_cl)} | total={len(cl_drafts):,}/{K:,} | "
                            f"spent=${client.spent:.4f} | {time.monotonic()-t_c0:.1f}s",
                            flush=True,
                        )

        if args.pilot:
            print("PILOT DISTRICTS:", [(int(d), D_orig[d]["name"], dist_done.get(d)) for d in range(6)], flush=True)
            print("PILOT CLUSTERS (Web + OpenAlex):", json.dumps(cl_drafts, indent=2, ensure_ascii=False), flush=True)
            print(f"Pilot done! Spent=${client.spent:.5f}", flush=True)
            return

    orig_names_u = json.loads((WORK_UPD / "names.idf.json").read_text())
    cl_names = list(orig_names_u["clusters"])
    cl_how = list(orig_names_u["how"])
    cl_extra = [dict(e) for e in orig_names_u["extra"]]
    for k, dobj in cl_drafts.items():
        if 0 <= k < K and dobj.get("name"):
            cl_names[k] = dobj["name"]
            cl_how[k] = "api"
            cl_extra[k]["name_from"] = args.model
            cl_extra[k].pop("name_weak", None)

    # ------------------------------------------------------------------ STAGE 3: 51 Families + Sibling Disambiguation + Sub-families
    fam_cache_p = WORK_UPD / "families.deepseek.json"
    if fam_cache_p.exists() and args.rebake_only:
        fam_names = json.loads(fam_cache_p.read_text())["final"]
    else:
        print(f"[4/6] Naming all {nf} continents + sibling disambiguation + spatial sub-families...", flush=True)
        fam_drafts: dict[int, dict] = {}
        f_lock = threading.Lock()

        def draft_family(f: int) -> None:
            mem = sorted(np.flatnonzero(fam == f).tolist(), key=lambda kk: -int(n_cl[kk]))
            members = "\n".join(
                f"- {cl_names[kk]} ({int(n_cl[kk]):,} doc): {cl_drafts.get(kk, {}).get('covers', '')}"
                for kk in mem[:50]
            )
            for _ in range(3):
                obj = parse_json_obj(client.call("family-draft", f, FAMILY_DRAFT_PROMPT.format(n_docs=int(n_cl[mem].sum()), k=len(mem), members=members), max_tokens=140))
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

        with ThreadPoolExecutor(max_workers=26) as ex:
            list(ex.map(draft_family, range(nf)))

        rows_f = "\n".join(
            f'- id {f}: draft "{fam_drafts[f]["name"]}"; covers: {fam_drafts[f]["covers"]}; top regions: {fam_drafts[f]["top"]}'
            for f in range(nf) if f in fam_drafts
        )
        fam_final_map = {f: fam_drafts[f]["name"] for f in fam_drafts}
        for _ in range(3):
            arr = parse_json_obj(client.call("family-siblings", -1, FAMILY_SIBLINGS_PROMPT.format(n=len(fam_drafts), rows=rows_f), max_tokens=2800))
            if isinstance(arr, list) and {int(x["id"]) for x in arr if "id" in x} >= set(fam_drafts.keys()):
                for x in arr:
                    fid = int(x["id"])
                    if fid in fam_final_map and x.get("name"):
                        nm_f = clean_label(str(x["name"]), max_words=3, max_chars=26)
                        if len(nm_f) >= 3:
                            fam_final_map[fid] = nm_f
                break
        fam_names = [fam_final_map.get(f, orig_names_u["families"][f]) for f in range(nf)]
        fam_cache_p.write_text(json.dumps({"drafts": fam_drafts, "final": fam_names}, ensure_ascii=False, indent=1))
        print(f"  Families named ({nf}/{nf}) | spent=${client.spent:.4f}: {fam_names[:10]} ... [50]={fam_names[-1]}", flush=True)

    # Cluster sibling disambiguation (splitting >65-cluster Family 50 into spatial chunks of <=55 so max_tokens never truncates!)
    cl_cen = (
        np.stack([np.bincount(ccl, weights=xy[:, j] * counts, minlength=K) for j in range(2)], axis=1)
        / np.maximum(n_cl, 1)[:, None]
    )
    if cl_final_p.exists() and args.rebake_only:
        cl_names = json.loads(cl_final_p.read_text())["clusters"]
    else:
        sib_batches: list[tuple[int, list[int]]] = []
        for f in range(nf):
            mem = np.flatnonzero(fam == f)
            if len(mem) <= 60:
                sib_batches.append((f, sorted(mem.tolist(), key=lambda kk: -int(n_cl[kk]))))
            else:
                n_chunks = int(np.ceil(len(mem) / 50.0))
                km_s = KMeans(n_clusters=n_chunks, n_init=5, random_state=100 + f).fit(cl_cen[mem])
                for c_idx in range(n_chunks):
                    part = mem[km_s.labels_ == c_idx]
                    if len(part) >= 2:
                        sib_batches.append((f, sorted(part.tolist(), key=lambda kk: -int(n_cl[kk]))))

        def run_sib_batch(item: tuple[int, list[int]]) -> None:
            f, mem = item
            if len(mem) < 2:
                return
            rows_c = "\n".join(
                f'- id {kk}: draft "{cl_names[kk]}" ({int(n_cl[kk]):,} doc); covers: {cl_drafts.get(kk, {}).get("covers", "")}; '
                f'districts: {"; ".join(D_named[d]["name"] for _, d in by_cl_dist.get(kk, [])[:4])}'
                for kk in mem
            )
            for _ in range(2):
                arr = parse_json_obj(client.call("cluster-siblings", f"{f}_{mem[0]}", CLUSTER_SIBLING_PROMPT.format(n=len(mem), family=fam_names[f], rows=rows_c), max_tokens=45 * len(mem) + 220))
                if isinstance(arr, list) and len(arr) >= int(0.88 * len(mem)):
                    for x in arr:
                        if "id" in x and x.get("name"):
                            cid = int(x["id"])
                            if cid in mem:
                                nm_c = clean_label(str(x["name"]), max_words=4, max_chars=28)
                                if 3 <= len(nm_c) <= 30 and not BAD_RE.search(nm_c):
                                    cl_names[cid] = nm_c
                    return

        with ThreadPoolExecutor(max_workers=26) as ex:
            list(ex.map(run_sib_batch, sib_batches))

        by_nm: dict[str, list[int]] = {}
        for k, nm_c in enumerate(cl_names):
            by_nm.setdefault(nm_c.lower(), []).append(k)
        dups = [ks for ks in by_nm.values() if len(ks) > 1]
        if dups:
            print(f"  Qualifying {len(dups)} cross-family duplicate cluster names via LLM...", flush=True)

            def qual_one(ks: list[int]) -> None:
                base_nm = cl_names[ks[0]]
                rows_q = "\n".join(
                    f'- id {kk} ("{fam_names[int(fam[kk])]}"): covers {cl_drafts.get(kk, {}).get("covers", "")}; '
                    f'districts: {"; ".join(D_named[d]["name"] for _, d in by_cl_dist.get(kk, [])[:5])}'
                    for kk in ks
                )
                arr = parse_json_obj(client.call("cluster-qualify", ks[0], QUALIFY_DUPS_PROMPT.format(n=len(ks), name=base_nm, rows=rows_q), max_tokens=60 * len(ks) + 120))
                if isinstance(arr, list):
                    for x in arr:
                        if "id" in x and x.get("name") and int(x["id"]) in ks:
                            nm_c = clean_label(str(x["name"]), max_words=4, max_chars=28)
                            if 3 <= len(nm_c) <= 30:
                                cl_names[int(x["id"])] = nm_c

            with ThreadPoolExecutor(max_workers=16) as ex:
                list(ex.map(qual_one, dups))

        seen_f: dict[str, int] = {}
        rep_f = {x.lower() for x, cnt in Counter(nm.lower() for nm in cl_names).items() if cnt > 1}
        for k in sorted(range(K), key=lambda kk: -int(n_cl[kk])):
            low = cl_names[k].lower()
            if low in rep_f:
                seen_f[low] = seen_f.get(low, 0) + 1
                if seen_f[low] > 1:
                    cl_names[k] = f"{cl_names[k]} {seen_f[low]}"
        cl_final_p.write_text(json.dumps({"clusters": cl_names}, ensure_ascii=False, indent=1))

    # Spatial Sub-families (2..7 per Web family; up to 16 across the 531-cluster OpenAlex continent!)
    sub_cache_p = WORK_UPD / "subfamilies.deepseek.json"
    if sub_cache_p.exists() and args.rebake_only:
        sub_defs = json.loads(sub_cache_p.read_text())
    else:
        sub_defs: list[dict] = []
        for f in range(nf):
            mem = np.flatnonzero(fam == f)
            max_sub = 16 if len(mem) > 150 else 7
            k_sub = max(2, min(max_sub, int(round(len(mem) / (32.0 if len(mem) > 150 else 9.0)))))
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

        def name_fam_subs(f: int) -> None:
            subs = by_fam_sub.get(f, [])
            if not subs:
                return
            lines = [
                f"- id {idx_s}: {sd['n']:,} docs; regions: {'; '.join(f'{cl_names[kk]} ({int(n_cl[kk]):,})' for kk in sd['clusters'][:8])}"
                for idx_s, sd in enumerate(subs)
            ]
            for _ in range(3):
                arr = parse_json_obj(
                    client.call("subfamilies", f, SUBFAMILY_PROMPT.format(n=len(subs), max_id=len(subs) - 1, family=fam_names[f], groups="\n".join(lines)), max_tokens=80 * len(subs) + 140)
                )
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

        with ThreadPoolExecutor(max_workers=26) as ex:
            list(ex.map(name_fam_subs, range(nf)))
        sub_cache_p.write_text(json.dumps(sub_defs, ensure_ascii=False, indent=1))
        print(f"  4-Tier Hierarchy COMPLETE ({len(sub_defs)} sub-families) | spent=${client.spent:.4f}", flush=True)

    # Free 4-tier medoid sample dict before loading 2.01M cell summaries
    del medoids_4t

    # ------------------------------------------------------------------ STAGE 5: All >=100-doc Cells (2,010,417 cells!)
    jsonl_p = tw_u / "celltext.deepseek.jsonl"
    api_u_p = tw_u / "celltext.api.json"
    cell_done: dict[int, str] = {}
    if api_u_p.exists():
        cell_done.update({int(k): v for k, v in json.loads(api_u_p.read_text()).items()})
    if jsonl_p.exists():
        for ln in jsonl_p.read_text().splitlines():
            if ln.strip():
                ck, lv = json.loads(ln)
                cell_done[int(ck)] = lv

    eligible = np.flatnonzero(counts >= args.min_docs)
    todo_cells = np.array([int(c) for c in eligible.tolist() if int(c) not in cell_done], dtype=np.int64)
    print(
        f"[5/6] Naming >= {args.min_docs}-doc cells: eligible={len(eligible):,} "
        f"({counts[eligible].sum()/counts.sum()*100:.2f}% of 2.173B rows) | todo={len(todo_cells):,} | spent=${client.spent:.4f}",
        flush=True,
    )

    if not args.rebake_only and len(todo_cells) > 0:
        ord_tc = np.lexsort((-counts[todo_cells], cd[todo_cells], ccl[todo_cells]))
        todo_sorted = todo_cells[ord_tc]
        B_CELL = 45
        c_jobs: list[np.ndarray] = []
        i = 0
        n_t = len(todo_sorted)
        while i < n_t:
            cl0 = int(ccl[todo_sorted[i]])
            j = i + 1
            while j < n_t and (j - i) < B_CELL and int(ccl[todo_sorted[j]]) == cl0:
                j += 1
            if (j - i) < 8 and c_jobs and int(ccl[c_jobs[-1][0]]) == cl0 and len(c_jobs[-1]) + (j - i) <= B_CELL + 8:
                c_jobs[-1] = np.concatenate([c_jobs[-1], todo_sorted[i:j]])
            else:
                c_jobs.append(todo_sorted[i:j])
            i = j

        summaries = extract_cell_summaries_parallel(BUNDLE_2B, todo_sorted)
        print(f"  Dispatching {len(c_jobs):,} cell-naming batches across {args.workers} workers...", flush=True)
        c_lock = threading.Lock()
        stop_flag = [False]
        t_cell0 = time.monotonic()

        with open(jsonl_p, "a", encoding="utf-8") as jf:
            def run_cell_batch(cids: np.ndarray) -> None:
                if stop_flag[0]:
                    return
                cl_nm = cl_names[int(ccl[cids[0]])]
                lines = [f"{g}. ({D_named[int(cd[c])]['name']}) {summaries.get(c, '')}" for g, c in enumerate(cids.tolist(), 1)]
                prompt = CELL_BATCH_PROMPT.format(cluster=cl_nm, groups="\n".join(lines))
                got: dict[int, str] = {}
                for _ in range(2):
                    try:
                        txt = client.call("cells", int(cids[0]), prompt, max_tokens=13 * len(cids) + 64)
                    except RuntimeError as e:
                        if "Spending cap" in str(e):
                            stop_flag[0] = True
                            return
                        time.sleep(1.5)
                        continue
                    for m in re.finditer(r"^\s*(\d+)\s*[:.)\-]\s*(.+?)\s*$", txt, re.M):
                        g = int(m.group(1)) - 1
                        if 0 <= g < len(cids):
                            lab = clean_label(m.group(2), max_words=4, max_chars=28)
                            if 3 <= len(lab) <= 30 and not BAD_RE.search(lab):
                                got[int(cids[g])] = lab
                    if len(got) >= max(1, int(0.84 * len(cids))):
                        break
                if got:
                    with c_lock:
                        cell_done.update(got)
                        for ck, lv in got.items():
                            jf.write(json.dumps([ck, lv], ensure_ascii=False) + "\n")
                        jf.flush()

            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                for step_i, _ in enumerate(ex.map(run_cell_batch, c_jobs), 1):
                    if step_i % 1000 == 0 or step_i == len(c_jobs):
                        dt = max(time.monotonic() - t_cell0, 1e-3)
                        rate_c = step_i / dt
                        eta_m = (len(c_jobs) - step_i) / max(rate_c, 0.1) / 60.0
                        print(
                            f"  cells: {step_i:,}/{len(c_jobs):,} ({rate_c:.1f} calls/s) | "
                            f"named={len(cell_done):,}/{len(eligible):,} | spent=${client.spent:.4f} | "
                            f"ETA={eta_m:.1f}m ({dt/60:.1f}m elapsed)",
                            flush=True,
                        )
        del summaries

    # ------------------------------------------------------------------ STAGE 6: Propagate & Re-Bake ALL THREE FineWeb Bundles!
    print(f"[6/6] Propagating DeepSeek names & re-baking fineweb2b-plus-openalex, fineweb1b-plus-openalex, and fineweb1b (spent=${client.spent:.4f})...", flush=True)

    # 1. Write full update work dir (used by both fineweb2b-plus-openalex and fineweb1b-plus-openalex)
    (tw_u / "districts.json").write_text(json.dumps(D_named, ensure_ascii=False))
    names_upd_out = {
        "clusters": cl_names,
        "how": cl_how,
        "extra": cl_extra,
        "families": fam_names,
        "family_how": ["api"] * nf,
        "counts": dict(Counter(cl_how)),
        "family_counts": {"api": nf},
    }
    (WORK_UPD / "names.json").write_text(json.dumps(names_upd_out, ensure_ascii=False, indent=1))
    (WORK_UPD / "subfamilies.json").write_text(json.dumps(sub_defs, ensure_ascii=False, indent=1))
    api_u_p.write_text(json.dumps({str(k): v for k, v in cell_done.items()}, ensure_ascii=False))

    # 2. Write exact prefix-aligned base work dir (used by fineweb1b: cells 0..nb-1, districts 0..nd_b-1, clusters 0..Kb-1, families 0..nfb-1)
    D_base_named = []
    for rec in D_base_orig:
        d = int(rec["id"])
        r2 = dict(rec)
        if d in dist_done:
            r2["name"] = dist_done[d]
            r2["how"] = "api"
            r2["name_from"] = args.model
        D_base_named.append(r2)
    (tw_b / "districts.json").write_text(json.dumps(D_base_named, ensure_ascii=False))

    sub_base = []
    for sd in sub_defs:
        if int(sd["family"]) < nfb:
            base_cls = [kk for kk in sd["clusters"] if kk < Kb]
            if base_cls:
                sd_b = dict(sd)
                sd_b["id"] = len(sub_base)
                sd_b["clusters"] = base_cls
                sub_base.append(sd_b)

    names_base_out = {
        "clusters": cl_names[:Kb],
        "how": cl_how[:Kb],
        "extra": cl_extra[:Kb],
        "families": fam_names[:nfb],
        "family_how": ["api"] * nfb,
        "counts": dict(Counter(cl_how[:Kb])),
        "family_counts": {"api": nfb},
    }
    (WORK_BASE / "names.json").write_text(json.dumps(names_base_out, ensure_ascii=False, indent=1))
    (WORK_BASE / "subfamilies.json").write_text(json.dumps(sub_base, ensure_ascii=False, indent=1))
    (tw_b / "celltext.api.json").write_text(
        json.dumps({str(k): v for k, v in cell_done.items() if k < nb}, ensure_ascii=False)
    )

    # 3. Update & re-bake all three toggle bundles!
    for bdir, target, c_nm, f_nm, s_df in [
        (BUNDLE_2B, "update", cl_names, fam_names, sub_defs),
        (BUNDLE_1B_OA, "update", cl_names, fam_names, sub_defs),
        (BUNDLE_1B, "base", cl_names[:Kb], fam_names[:nfb], sub_base),
    ]:
        print(f"  Re-baking {bdir.name} (target={target})...", flush=True)
        update_bundle_json(bdir, c_nm, f_nm, s_df, args.model)
        BK.bake(bdir, workers=16)
        TX.bake_text(cfg, bdir, target)
        os.system(f"chmod -R a+rX {bdir}")

    print(
        f"=== FINEWEB 2.17B (ALL 3 TOGGLE BUNDLES) DEEPSEEK NAMING COMPLETE in {(time.monotonic()-t_all)/60:.1f}m! ===\n"
        f"  Total Spent  : ${client.spent:.4f} USD (cap=${args.cap_usd:.2f})\n"
        f"  Families     : {nf}/{nf} named\n"
        f"  Sub-families : {len(sub_defs)} named\n"
        f"  Clusters     : {sum(1 for h in cl_how if h == 'api'):,}/{K:,} named\n"
        f"  Districts    : {len(dist_done):,}/{nd:,} named\n"
        f"  Cells >={args.min_docs}  : {len(cell_done):,}/{len(eligible):,} named",
        flush=True,
    )


if __name__ == "__main__":
    main()
