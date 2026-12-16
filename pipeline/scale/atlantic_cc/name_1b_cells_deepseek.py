"""DeepSeek V4.1 Flash (`deepseek/deepseek-v4.1-flash-1214`) Cell-Level Naming for `atlantic1b` (`>= min_docs` cells).

Streams top-4 cleaned medoid headlines + dominant domain for every cell with `count >= min_docs` (`1,557,554` cells at
`--min-docs 100`, covering `98.2%` of all `1.065B` documents) across `baked/info/f0..f216.gzm` in parallel (~12s, <450 MB RAM),
packs sibling cells by `(cluster, district)` into batches of `B=45`, calls `deepseek/deepseek-v4.1-flash-1214` with
`reasoning.enabled = false` under a hard `--cap-usd` ledger cap, streams crash-resumable checkpoints to
`base/text/celltext.deepseek.jsonl`, writes `base/text/celltext.api.json`, and runs `TX.bake_text` (~6s, `0` GPU).
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib

import numpy as np

REPO = Path(__file__).resolve().parents[3]
BASEMAP = Path("/home/enjalot/code/latent-basemap")
sys.path.insert(0, str(REPO / "pipeline"))
sys.path.insert(0, str(BASEMAP))

from hexmap import config as C  # noqa: E402
from hexmap import text as TX  # noqa: E402
from hexmap.writer import REC  # noqa: E402

CONFIG_PATH = REPO / "configs/atlantic1b_gsv.toml"
BUNDLE_DIR = Path("/data2/hunt-lab/hexmap/atlantic1b")
WORK_BASE = Path("/data2/hunt-lab/hexmap/build/atlantic1b/base")
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash-1214"
INFO_INDEX_DT = np.dtype([("file", "<u2"), ("res", "<u2"), ("len", "<u4"), ("off", "<u8")])

BAD_CELL_RE = re.compile(
    r"\b(misc\w*|various|general|other|untitled|unknown|webpages?|websites?|articles?|documents?|cell\s*\d+)\b"
    r"|\.(com|org|net|edu|gov|io|co\.uk)\b",
    re.I,
)

CELL_BATCH_PROMPT = """Each numbered line below is one hex cell inside region "{cluster}" on a map of 1.06 billion Common Crawl web pages.
Each line shows the cell's local district, top website, and up to 4 representative page headlines:
{groups}

For each cell, write a concise, specific label for what its pages are about and what sets it apart from neighbouring cells:
- 2 to 4 words, at most 28 characters, Title Case, specific noun phrase (e.g. "B737 Fleet Seating Charts", "XSLT Mailing List Threads", "Texas Landlord Lease Law", "ICD-10 Tibia Fracture Codes").
- Make sibling cells distinct where their headlines differ; never repeat a raw ".com"/".org" domain, never output vague filler ("Web Pages", "General", "Misc", "Articles"), and no trailing punctuation.

Reply with one line per cell and nothing else, in the exact format:
1: <label>"""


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


def clean_cell_label(s: str, max_words: int = 4, max_chars: int = 28) -> str:
    s = " ".join(str(s or "").splitlines()[0].split()).strip(" \"'`.*:-•")
    s = re.sub(r"^(cell|label|name)\s*[:\-]\s*", "", s, flags=re.I).strip(" \"'`")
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

    def call(self, gid: int, prompt: str, max_tokens: int) -> str:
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
                    "X-Title": "Atlantic-CC 1B Cell Naming",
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
            time.sleep(min(20.0, 1.2 * (2 ** attempt)))

        if not resp or "choices" not in resp or not resp["choices"]:
            raise RuntimeError(f"OpenRouter failed ({gid}): {last_err}")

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


def extract_cell_summaries(bdir: Path, target_cells: np.ndarray) -> dict[int, str]:
    """Parallel sequential pass over `baked/info/f*.gzm` extracting compact `[top_dom] H1 | H2 | H3 | H4` strings."""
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

    def _read_one_file(job):
        fn, f_cids, f_ents = job
        local_out: dict[int, str] = {}
        with open(bdir / files[fn], "rb") as fh:
            for cid, ent in zip(f_cids.tolist(), f_ents):
                fh.seek(int(ent["off"]))
                raw = zlib.decompress(fh.read(int(ent["len"])), 31)
                lines = raw.decode("utf-8", "replace").splitlines()[:6]
                doms = Counter()
                heads = []
                for ln in lines:
                    if not ln.strip():
                        continue
                    rec = json.loads(ln)
                    d = rec.get("d")
                    if d:
                        doms[d] += 1
                    th = TX.clip_title(str(rec.get("t") or ""), 54)
                    if th and th not in heads:
                        heads.append(th)
                    if len(heads) >= 4:
                        break
                top_d = doms.most_common(1)[0][0] if doms else ""
                h_join = " | ".join(heads) or "Untitled"
                local_out[cid] = f"[{top_d}] {h_join}" if top_d else h_join
        return local_out

    summaries: dict[int, str] = {}
    with ThreadPoolExecutor(max_workers=12) as ex:
        for d_part in ex.map(_read_one_file, file_jobs):
            summaries.update(d_part)

    print(
        f"  Extracted {len(summaries):,} cell medoid summaries across {len(file_jobs)} info shards in {time.monotonic()-t0:.1f}s",
        flush=True,
    )
    return summaries


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--min-docs", type=int, default=100)
    ap.add_argument("--batch-size", type=int, default=45)
    ap.add_argument("--cap-usd", type=float, default=20.0)
    ap.add_argument("--workers", type=int, default=48)
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--rebake-only", action="store_true")
    args = ap.parse_args()

    t_all = time.monotonic()
    cfg = C.load(CONFIG_PATH)
    tw = WORK_BASE / "text"
    key = load_openrouter_key()
    ledger_p = WORK_BASE / "cell-naming-ledger.jsonl"
    client = LedgerClient(key=key, model=args.model, ledger_path=ledger_p, cap_usd=args.cap_usd)

    cells_rec = np.fromfile(BUNDLE_DIR / "cells.bin", REC)
    counts = cells_rec["count"].astype(np.int64)
    ccl = cells_rec["cluster"].astype(np.int32)
    cd = np.load(tw / "cell_district.i32.npy").astype(np.int32)
    clusters = json.loads((BUNDLE_DIR / "clusters.json").read_text())
    cl_name_of = [c["name"] for c in clusters]
    districts = json.loads((tw / "districts.json").read_text())
    dist_name_of = [d["name"] for d in districts]

    jsonl_p = tw / "celltext.deepseek.jsonl"
    api_json_p = tw / "celltext.api.json"
    done: dict[int, str] = {}
    if api_json_p.exists():
        done.update({int(k): v for k, v in json.loads(api_json_p.read_text()).items()})
    if jsonl_p.exists():
        for ln in jsonl_p.read_text().splitlines():
            if ln.strip():
                cid_k, lab_v = json.loads(ln)
                done[int(cid_k)] = lab_v

    eligible = np.flatnonzero(counts >= args.min_docs)
    todo = np.array([int(c) for c in eligible.tolist() if int(c) not in done], dtype=np.int64)
    print(
        f"=== Atlantic-1B Cell Naming (>={args.min_docs} docs) | eligible={len(eligible):,} "
        f"({counts[eligible].sum()/counts.sum()*100:.2f}% of docs) | already_done={len(done):,} | "
        f"todo={len(todo):,} | cap=${args.cap_usd:.2f} | spent=${client.spent:.4f} ===",
        flush=True,
    )

    if not args.rebake_only and len(todo) > 0:
        # Sort todo cells by (cluster, district, -count) so every batch holds tight neighbouring cells inside ONE cluster!
        ord_t = np.lexsort((-counts[todo], cd[todo], ccl[todo]))
        todo_sorted = todo[ord_t]

        B = int(args.batch_size)
        jobs: list[np.ndarray] = []
        n_t = len(todo_sorted)
        i = 0
        while i < n_t:
            cl0 = int(ccl[todo_sorted[i]])
            j = i + 1
            while j < n_t and (j - i) < B and int(ccl[todo_sorted[j]]) == cl0:
                j += 1
            # Avoid tiny 1..7 cell remainders at the end of a cluster by merging into previous batch of same cluster if <= B+8
            if (j - i) < 8 and jobs and int(ccl[jobs[-1][0]]) == cl0 and len(jobs[-1]) + (j - i) <= B + 8:
                jobs[-1] = np.concatenate([jobs[-1], todo_sorted[i:j]])
            else:
                jobs.append(todo_sorted[i:j])
            i = j

        if args.pilot:
            jobs = jobs[:2]
            pilot_cells = np.concatenate(jobs)
            summaries = extract_cell_summaries(BUNDLE_DIR, pilot_cells)
        else:
            summaries = extract_cell_summaries(BUNDLE_DIR, todo_sorted)

        print(f"[2/3] Naming {sum(len(x) for x in jobs):,} cells across {len(jobs):,} calls (workers={args.workers})...", flush=True)
        w_lock = threading.Lock()
        stop_flag = [False]
        t0 = time.monotonic()
        jf = None if args.pilot else open(jsonl_p, "a", encoding="utf-8")

        def run_one_batch(cids: np.ndarray) -> None:
            if stop_flag[0]:
                return
            cl_nm = cl_name_of[int(ccl[cids[0]])]
            lines = []
            for g, c in enumerate(cids.tolist(), 1):
                d_nm = dist_name_of[int(cd[c])]
                s_txt = summaries.get(c, "")
                lines.append(f"{g}. ({d_nm}) {s_txt}")
            prompt = CELL_BATCH_PROMPT.format(cluster=cl_nm, groups="\n".join(lines))
            got: dict[int, str] = {}
            for _ in range(2):
                try:
                    txt = client.call(int(cids[0]), prompt, max_tokens=13 * len(cids) + 64)
                except RuntimeError as e:
                    if "Spending cap" in str(e):
                        stop_flag[0] = True
                        return
                    time.sleep(1.5)
                    continue
                for m in re.finditer(r"^\s*(\d+)\s*[:.)\-]\s*(.+?)\s*$", txt, re.M):
                    g = int(m.group(1)) - 1
                    if 0 <= g < len(cids):
                        lab = clean_cell_label(m.group(2), max_words=4, max_chars=28)
                        if 3 <= len(lab) <= 30 and not BAD_CELL_RE.search(lab):
                            got[int(cids[g])] = lab
                if len(got) >= max(1, int(0.84 * len(cids))):
                    break
            if got:
                with w_lock:
                    done.update(got)
                    if jf is not None:
                        for ck, lv in got.items():
                            jf.write(json.dumps([ck, lv], ensure_ascii=False) + "\n")
                        jf.flush()

        try:
            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                for step_i, _ in enumerate(ex.map(run_one_batch, jobs), 1):
                    if step_i % 500 == 0 or step_i == len(jobs):
                        dt = max(time.monotonic() - t0, 1e-3)
                        rate_c = step_i / dt
                        eta_m = (len(jobs) - step_i) / max(rate_c, 0.1) / 60.0
                        print(
                            f"  cells: {step_i:,}/{len(jobs):,} calls ({rate_c:.1f} calls/s) | "
                            f"named={len(done):,}/{len(eligible):,} | spent=${client.spent:.4f} | "
                            f"ETA={eta_m:.1f}m ({dt/60:.1f}m elapsed)",
                            flush=True,
                        )
        finally:
            if jf is not None:
                jf.close()

        if args.pilot:
            old_ct = (tw / "celltext.txt").read_text().splitlines()
            samp = [(int(c), int(counts[c]), old_ct[int(c)], done.get(int(c))) for c in jobs[0][:12]]
            print("PILOT CELLS SAMPLE:", json.dumps(samp, indent=2, ensure_ascii=False), flush=True)
            print(f"Pilot done! Spent=${client.spent:.5f}", flush=True)
            return

    print(f"[3/3] Writing celltext.api.json ({len(done):,} cells) & re-baking celltext.gzm (spent=${client.spent:.4f})...", flush=True)
    api_json_p.write_text(json.dumps({str(k): v for k, v in done.items()}, ensure_ascii=False))
    TX.bake_text(cfg, BUNDLE_DIR, "base")
    os.system(f"chmod -R a+rX {BUNDLE_DIR}")
    print(
        f"=== ATLANTIC-1B CELL NAMING COMPLETE in {(time.monotonic()-t_all)/60:.1f}m! ===\n"
        f"  Named cells : {len(done):,} / {len(eligible):,} (>={args.min_docs} docs)\n"
        f"  Total spent : ${client.spent:.4f} USD (cap=${args.cap_usd:.2f})",
        flush=True,
    )


if __name__ == "__main__":
    main()
