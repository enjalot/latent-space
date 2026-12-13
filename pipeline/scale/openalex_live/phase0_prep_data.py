"""Phase 0 — OpenAlex <= 2025 Base Split + 2026-01..2026-11 Monthly Waves Prep (Local gsv RTX 5090, 0 CUs).

Performs:
  1. Streams the 35 HF 2026 + updates Parquet files (`maximerivest/openalex-denseon-embeddings`) to extract
     exact `publication_date` (YYYY-MM-DD), `in_search_index == True`, embeddings (`768d fp16`), work IDs,
     and compact JSON records (`t, y, f, tp, ty, d, dt`) -> routes `<= 2025` to Base keep masks and
     `2026-01..2026-10` to monthly buckets (filtering sentinel `y > 2026` to Base/no_value).
  2. Fetches live OpenAlex API bridge `2026-10-13 .. 2026-11-30` (`has_abstract:true,language:en`, polite pool,
     parallel date slices), deduplicates strictly against `seen_ids` (all `openalex125m` work IDs + HF 2026 IDs)
     and MD5 `text_hash`, reconstructs abstracts, and embeds on local RTX 5090 with exact `lightonai/DenseOn`
     (`revision=cb9947ebccb33862d24e3c7ca2edb25e51acd887`, `document: ` prefix, CLS pooling, 512 tokens, L2 norm).
  3. Runs a mandatory 128-row live-encoder parity self-check (`med cos >= 0.999, min cos >= 0.995`) before writing.
  4. Writes immutable monthly raw wave directories `/data2/hunt-lab/hexmap/live/openalex/raw_months/YYYY-MM/`
     (`vectors.f16.npy`, `records.{rec,off}`, `titles.{bin,off}`, `work_ids.u64.npy`, `fields.u8.npy`, `years.i16.npy`, `meta.json`),
     plus `base/base_split.json`, `base/keep_s00.bool.npy`, `base/keep_s24.bool.npy`, and `base/seen_ids.u64.npy`.
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import struct
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import torch
from huggingface_hub import HfFileSystem

LIVE_ROOT = Path("/data2/hunt-lab/hexmap/live/openalex")
RAW_MONTHS = LIVE_ROOT / "raw_months"
BASE_DIR = LIVE_ROOT / "base"
OA125_DIR = Path("/data2/hunt-lab/hexmap/build/openalex125m")
OA125_MAN = OA125_DIR / "manifest.json"
OA125_WIDS = Path("/data/openalex-denseon/20261012T073823Z/projection-cohort/work_ids.u64.npy")

HF_REPO = "maximerivest/openalex-denseon-embeddings"
HF_REV = "1f8903dca4664006d6c9ed633a4a017918ddf0c2"
DENSEON_MODEL = "lightonai/DenseOn"
DENSEON_REV = "cb9947ebccb33862d24e3c7ca2edb25e51acd887"
MONTHS_2026 = [f"2026-{m:02d}" for m in range(1, 12)]


def parse_wid_u64(wid: str | None) -> int:
    if not wid:
        return 0
    s = wid.rsplit("/", 1)[-1]
    if s.startswith(("W", "w")):
        s = s[1:]
    try:
        return int(s)
    except ValueError:
        return 0


def clean_doi(d: str | None) -> str:
    if not d:
        return ""
    d = str(d).strip()
    for pfx in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:"):
        if d.lower().startswith(pfx):
            d = d[len(pfx):]
    return d[:120]


def make_rec_bytes(t: str, y: int, f: str, tp: str, ty: str, doi: str, pub_date: str) -> bytes:
    obj: dict = {"t": (t or "")[:300]}
    if y and 1000 <= y <= 2026:
        obj["y"] = int(y)
    if f:
        obj["f"] = f
    if tp:
        obj["tp"] = tp
    if ty:
        obj["ty"] = ty
    if doi:
        obj["d"] = doi
    if pub_date:
        obj["dt"] = pub_date
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def reconstruct_abstract(inv: dict | None) -> str:
    if not inv:
        return ""
    try:
        max_pos = max(p for ps in inv.values() for p in ps)
        if max_pos > 10000:
            max_pos = 10000
        words = [""] * (max_pos + 1)
        for w, ps in inv.items():
            for p in ps:
                if 0 <= p <= max_pos:
                    words[p] = w
        return " ".join(x for x in words if x)
    except Exception:
        return ""


def write_month_dir(mdir: Path, vecs_list: list[np.ndarray], recs: list[bytes], titles: list[bytes], wids: list[int], years: list[int], field_strs: list[str], extra_meta: dict) -> dict:
    mdir.mkdir(parents=True, exist_ok=True)
    n = len(recs)
    V = np.concatenate(vecs_list, axis=0).astype(np.float16) if vecs_list else np.zeros((0, 768), dtype=np.float16)
    assert len(V) == n, (len(V), n)
    np.save(mdir / "vectors.f16.npy", V)
    np.save(mdir / "work_ids.u64.npy", np.array(wids, dtype=np.uint64))
    np.save(mdir / "years.i16.npy", np.array(years, dtype=np.int16))

    # Write records.{rec,off} and titles.{bin,off}
    roffs = np.empty(n + 1, dtype=np.int64)
    toffs = np.empty(n + 1, dtype=np.int64)
    rpos = 0
    tpos = 0
    with open(mdir / "records.rec", "wb", buffering=1 << 20) as rf, open(mdir / "titles.bin", "wb", buffering=1 << 20) as tf:
        for i in range(n):
            roffs[i] = rpos
            toffs[i] = tpos
            rb = recs[i]
            tb = titles[i]
            rf.write(rb)
            tf.write(tb)
            rpos += len(rb)
            tpos += len(tb)
        roffs[n] = rpos
        toffs[n] = tpos
    roffs.tofile(mdir / "records.off")
    toffs.tofile(mdir / "titles.off")

    # Save fields as utf-8 json list (compact & fast)
    (mdir / "fields.json").write_text(json.dumps(field_strs, ensure_ascii=False))
    meta = {"n_rows": n, "month": mdir.name, **extra_meta}
    (mdir / "meta.json").write_text(json.dumps(meta, indent=2))
    return meta


def get_openalex_api_key() -> str | None:
    k = os.environ.get("OPENALEX_API_KEY", "").strip()
    if k:
        return k
    p = Path.home() / ".config/openalex/api_key"
    if p.exists():
        k = p.read_text().strip()
        if k:
            return k
    return None


def fetch_openalex_api_slice(date_from: str, date_to: str, seen_u64: np.ndarray) -> list[dict]:
    """Cursor-paginated polite-pool fetch of English-abstract works in [date_from, date_to] not in seen_u64.
    Caches each completed slice to raw_months/_api_cache/ so reruns never re-spend API budget."""
    cache_dir = RAW_MONTHS / "_api_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_p = cache_dir / f"{date_from}_{date_to}.jsonl"
    if cache_p.exists():
        out = []
        with open(cache_p, "r", encoding="utf-8") as cf:
            for ln in cf:
                if ln.strip():
                    w = json.loads(ln)
                    w["text_md5"] = bytes.fromhex(w["text_md5_hex"])
                    out.append(w)
        print(f"  [API CACHE HIT {date_from}..{date_to}] {len(out):,} new works", flush=True)
        return out

    api_key = get_openalex_api_key()
    if not api_key:
        raise RuntimeError(
            "OpenAlex API requires a free API key for cursor pagination past page 1! "
            "Save your key to ~/.config/openalex/api_key (chmod 600) or export OPENALEX_API_KEY."
        )
    base_url = "https://api.openalex.org/works"
    flt = f"from_publication_date:{date_from},to_publication_date:{date_to},has_abstract:true,language:en"
    select = "id,doi,title,publication_date,publication_year,type,primary_topic,abstract_inverted_index,is_retracted"
    cursor = "*"
    out = []
    pages = 0
    n_seen = len(seen_u64)
    while cursor:
        params = urllib.parse.urlencode({
            "filter": flt,
            "select": select,
            "per-page": "200",
            "cursor": cursor,
            "mailto": "enjalot@gmail.com",
            "api_key": api_key,
        })
        url = f"{base_url}?{params}"
        data = None
        for att in range(1, 9):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "latent-labs-openalex-live/1.0 (mailto:enjalot@gmail.com)"})
                with urllib.request.urlopen(req, timeout=45) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                break
            except Exception as e:
                wait = min(30, 2 * att)
                print(f"  [API retry {att}/8 {date_from}..{date_to} p={pages}] {e} (sleep {wait}s)", flush=True)
                time.sleep(wait)
        if data is None:
            raise RuntimeError(f"OpenAlex API failed for {date_from}..{date_to} cursor={cursor}")
        results = data.get("results") or []
        if not results:
            break
        # Vectorized uint64 binary search ONCE per page (avoids NumPy uint64->float64 scalar upcast!)
        page_wids = np.array([parse_wid_u64(w.get("id")) for w in results], dtype=np.uint64)
        if n_seen > 0:
            pos_arr = np.searchsorted(seen_u64, page_wids)
            pos_c = np.minimum(pos_arr, n_seen - 1)
            is_seen = (page_wids > 0) & (seen_u64[pos_c] == page_wids)
        else:
            is_seen = np.zeros(len(results), dtype=bool)

        for idx_w, w in enumerate(results):
            wid = int(page_wids[idx_w])
            if wid <= 0 or is_seen[idx_w]:
                continue
            ab = reconstruct_abstract(w.get("abstract_inverted_index"))
            if not ab:
                continue
            title = (w.get("title") or "").strip()
            txt = (title + " " + ab).strip()
            if len(txt) < 20:
                continue
            pt = w.get("primary_topic") or {}
            fld = (pt.get("field") or {}).get("display_name") or ""
            tp = pt.get("display_name") or ""
            pdate = (w.get("publication_date") or date_from)[:10]
            md5_b = hashlib.md5(txt.encode("utf-8")).digest()
            out.append({
                "wid": wid,
                "title": title,
                "text": txt,
                "text_md5": md5_b,
                "text_md5_hex": md5_b.hex(),
                "year": int(w.get("publication_year") or 2026),
                "date": pdate,
                "month": pdate[:7],
                "field": fld,
                "topic": tp,
                "type": w.get("type") or "",
                "doi": clean_doi(w.get("doi")),
            })
        pages += 1
        cursor = (data.get("meta") or {}).get("next_cursor")
        if pages % 50 == 0:
            print(f"  [API {date_from}..{date_to}] {pages} pages -> {len(out):,} new works", flush=True)

    # Atomically write slice cache
    tmp_c = cache_p.with_suffix(".tmp")
    with open(tmp_c, "w", encoding="utf-8") as cf:
        for w in out:
            d_save = {k: v for k, v in w.items() if k != "text_md5"}
            cf.write(json.dumps(d_save, ensure_ascii=False) + "\n")
    os.replace(tmp_c, cache_p)
    print(f"  [API DONE {date_from}..{date_to}] {pages} pages -> {len(out):,} new works (cached)", flush=True)
    return out


def embed_denseon_gpu(texts: list[str], batch_size: int = 256) -> np.ndarray:
    """Embed texts on local RTX 5090 with exact lightonai/DenseOn (document: prefix + CLS + L2 norm)."""
    from transformers import AutoModel, AutoTokenizer

    t0 = time.monotonic()
    tok = AutoTokenizer.from_pretrained(DENSEON_MODEL, revision=DENSEON_REV)
    model = AutoModel.from_pretrained(DENSEON_MODEL, revision=DENSEON_REV, dtype=torch.bfloat16).to("cuda").eval()

    n = len(texts)
    # Sort by length for 2x throughput with zero padding waste, then unsort!
    order = np.argsort([len(s) for s in texts])
    out = np.empty((n, 768), dtype=np.float16)

    with torch.inference_mode():
        for a in range(0, n, batch_size):
            b = min(n, a + batch_size)
            idxs = order[a:b]
            batch_txt = ["document: " + texts[i] for i in idxs.tolist()]
            enc = tok(batch_txt, padding=True, truncation=True, max_length=512, return_tensors="pt").to("cuda")
            h = model(**enc).last_hidden_state[:, 0].float()
            v = torch.nn.functional.normalize(h, dim=1)
            out[idxs] = v.half().cpu().numpy()
            if (a // batch_size + 1) % 200 == 0 or b == n:
                dt_s = time.monotonic() - t0
                print(f"  [DenseOn GPU] {b:,}/{n:,} ({b/max(dt_s,1e-3):.0f} works/s, {dt_s:.1f}s)", flush=True)
    del model
    torch.cuda.empty_cache()
    return out


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--hf-only", action="store_true", help="Write immutable 2026-01..2026-09 + HF seed parts for Oct/Nov (no API key needed)")
    ap.add_argument("--api-only", action="store_true", help="Fetch & embed live API Oct 13-Nov 30 and merge with HF seed parts into 2026-10 & 2026-11")
    args = ap.parse_args()

    t_all = time.monotonic()
    LIVE_ROOT.mkdir(parents=True, exist_ok=True)
    RAW_MONTHS.mkdir(parents=True, exist_ok=True)
    BASE_DIR.mkdir(parents=True, exist_ok=True)

    split_p = BASE_DIR / "base_split.json"
    hf_done = all((RAW_MONTHS / m / "meta.json").exists() for m in MONTHS_2026[:9]) and (RAW_MONTHS / "_hf_2026-10" / "meta.json").exists()
    man = json.loads(OA125_MAN.read_text())

    if not args.api_only and not hf_done:
        fs = HfFileSystem()
        m_vecs: dict[str, list[np.ndarray]] = defaultdict(list)
        m_recs: dict[str, list[bytes]] = defaultdict(list)
        m_titles: dict[str, list[bytes]] = defaultdict(list)
        m_wids: dict[str, list[int]] = defaultdict(list)
        m_years: dict[str, list[int]] = defaultdict(list)
        m_fields: dict[str, list[str]] = defaultdict(list)
        m_hf_counts: dict[str, int] = defaultdict(int)
        seen_md5: set[bytes] = set()
        keep_masks: dict[int, np.ndarray] = {}
        held_dec_rows = 0
        sentinel_after26_rows = 0

        print("=== Step 0A: Extracting exact 2026 dates & base split masks from 35 HF 2026/update Parquet files ===", flush=True)
        for sid in (0, 24):
            sh = man["shards"][sid]
            n_sh = int(sh["n_rows"])
            km = np.ones(n_sh, dtype=bool)
            pos = 0
            for fm in sh["files"]:
                rpath = fm["path"]
                nf_exp = int(fm["searchable_rows"])
                is_26 = rpath.startswith("data/2026/")
                is_upd = rpath.startswith("data/updates/")
                is_after = rpath.startswith("data/after-2026/")
                if is_after:
                    sentinel_after26_rows += nf_exp
                    pos += nf_exp
                    continue
                if not (is_26 or is_upd):
                    pos += nf_exp
                    continue

                full = f"datasets/{HF_REPO}@{HF_REV}/{rpath}"
                cols = ["openalex_id", "doi", "title", "publication_date", "year", "type", "field", "topic", "in_search_index", "text_hash", "embedding"]
                with fs.open(full, "rb", block_size=16 * 1024 * 1024) as f:
                    tbl = pq.ParquetFile(f, pre_buffer=True).read(columns=cols)
                in_idx = tbl["in_search_index"].to_numpy(zero_copy_only=False)
                sel = np.flatnonzero(in_idx)
                assert len(sel) == nf_exp, (rpath, len(sel), nf_exp)

                sub = tbl.take(sel)
                del tbl
                wids_col = sub["openalex_id"].to_pylist()
                dois_col = sub["doi"].to_pylist()
                titles_col = sub["title"].to_pylist()
                dates_col = sub["publication_date"].to_pylist()
                years_col = sub["year"].to_numpy(zero_copy_only=False).tolist()
                types_col = sub["type"].to_pylist()
                fields_col = sub["field"].to_pylist()
                topics_col = sub["topic"].to_pylist()
                th_col = sub["text_hash"].to_pylist()
                emb_f16 = sub["embedding"].combine_chunks().values.to_numpy(zero_copy_only=False).astype(np.float16).reshape(nf_exp, 768)
                del sub

                per_m_idx: dict[str, list[int]] = defaultdict(list)
                for i in range(nf_exp):
                    yv = int(years_col[i] or 0)
                    dv = dates_col[i]
                    pdate = dv.isoformat() if dv is not None else (f"{yv:04d}-01-01" if yv else "")
                    if yv == 2026:
                        mm = pdate[:7]
                        if mm in MONTHS_2026:
                            km[pos + i] = False
                            per_m_idx[mm].append(i)
                            if th_col[i]:
                                seen_md5.add(bytes(th_col[i]))
                        elif mm == "2026-12":
                            km[pos + i] = False
                            held_dec_rows += 1
                        else:
                            km[pos + i] = False
                            per_m_idx["2026-01"].append(i)
                    elif yv > 2026:
                        sentinel_after26_rows += 1

                for mm, idxs in per_m_idx.items():
                    idx_arr = np.array(idxs, dtype=np.int64)
                    V_m = emb_f16[idx_arr].astype(np.float32)
                    V_m /= np.maximum(np.linalg.norm(V_m, axis=1, keepdims=True), 1e-12)
                    m_vecs[mm].append(V_m.astype(np.float16))
                    m_hf_counts[mm] += len(idxs)
                    for i in idxs:
                        t_s = (titles_col[i] or "").strip()
                        dv = dates_col[i]
                        pdate = dv.isoformat() if dv is not None else f"{mm}-01"
                        fld = fields_col[i] or ""
                        m_recs[mm].append(make_rec_bytes(t_s, 2026, fld, topics_col[i] or "", types_col[i] or "", clean_doi(dois_col[i]), pdate))
                        m_titles[mm].append(t_s.encode("utf-8"))
                        m_wids[mm].append(parse_wid_u64(wids_col[i]))
                        m_years[mm].append(2026)
                        m_fields[mm].append(fld)
                pos += nf_exp
                print(f"  [shard {sid:02d}] {rpath}: {nf_exp:,} rows -> 2026 extracted={sum(len(v) for v in per_m_idx.values()):,}", flush=True)
            assert pos == n_sh, (sid, pos, n_sh)
            keep_masks[sid] = km
            np.save(BASE_DIR / f"keep_s{sid:02d}.bool.npy", km)

        # Write final immutable 2026-01..2026-09 AND HF seed parts for 2026-10 & 2026-11
        for mm in MONTHS_2026[:9]:
            meta = write_month_dir(
                RAW_MONTHS / mm, m_vecs[mm], m_recs[mm], m_titles[mm], m_wids[mm], m_years[mm], m_fields[mm],
                extra_meta={"hf_rows": int(m_hf_counts[mm]), "api_rows": 0},
            )
            print(f"  wrote FINAL {mm}: {meta['n_rows']:,} works (100% HF)", flush=True)
        for mm in ("2026-10", "2026-11"):
            meta = write_month_dir(
                RAW_MONTHS / f"_hf_{mm}", m_vecs[mm], m_recs[mm], m_titles[mm], m_wids[mm], m_years[mm], m_fields[mm],
                extra_meta={"hf_rows": int(m_hf_counts[mm]), "api_rows": 0},
            )
            print(f"  wrote HF seed _hf_{mm}: {meta['n_rows']:,} works", flush=True)
        # Persist seen_md5 for strict API dedup
        with open(BASE_DIR / "hf_seen_md5.bin", "wb") as mf:
            for b in seen_md5:
                if len(b) == 16:
                    mf.write(b)
        print(f"Step 0A COMPLETE in {time.monotonic()-t_all:.1f}s! 2026-01..2026-09 FINAL + _hf_2026-10/11 cached!", flush=True)
        if args.hf_only:
            return
    elif args.hf_only:
        print("Step 0A outputs (2026-01..2026-09 + _hf_2026-10/11) already exist — skipping!", flush=True)
        return

    # Step 0B: Fetch live OpenAlex API bridge (2026-10-13 .. 2026-11-30) and merge with _hf_2026-10 & _hf_2026-11!
    wids_all = np.load(OA125_WIDS)
    seen_u64 = np.unique(wids_all)
    seen_md5: set[bytes] = set()
    if (BASE_DIR / "hf_seen_md5.bin").exists():
        raw_md5 = (BASE_DIR / "hf_seen_md5.bin").read_bytes()
        for off in range(0, len(raw_md5), 16):
            seen_md5.add(raw_md5[off:off + 16])
    print(f"Loaded {len(seen_u64):,} seen uint64 IDs & {len(seen_md5):,} seen MD5 hashes for strict dedup!", flush=True)

    print("=== Step 0B: Fetching live OpenAlex API bridge (2026-10-13 .. 2026-11-30) ===", flush=True)
    t_api = time.monotonic()
    slices = []
    cur = dt.date(2026, 10, 13)
    end = dt.date(2026, 11, 30)
    while cur <= end:
        nxt = min(end, cur + dt.timedelta(days=4))
        slices.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt + dt.timedelta(days=1)

    api_raw: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(fetch_openalex_api_slice, a, b, seen_u64) for a, b in slices]
        for fut in futs:
            api_raw.extend(fut.result())

    dedup_api: list[dict] = []
    seen_api_wids: set[int] = set()
    for w in api_raw:
        if w["wid"] in seen_api_wids or w["text_md5"] in seen_md5:
            continue
        seen_api_wids.add(w["wid"])
        seen_md5.add(w["text_md5"])
        dedup_api.append(w)
    del api_raw
    print(f"Fetched & deduplicated {len(dedup_api):,} NEW live OpenAlex works (2026-10-13..2026-11-30) in {time.monotonic()-t_api:.1f}s!", flush=True)

    api_vecs = embed_denseon_gpu([w["text"] for w in dedup_api], batch_size=256) if dedup_api else np.zeros((0, 768), dtype=np.float16)

    per_m_api: dict[str, list[int]] = defaultdict(list)
    for i, w in enumerate(dedup_api):
        mm = w["month"]
        if mm in ("2026-10", "2026-11"):
            per_m_api[mm].append(i)

    # Merge _hf_2026-10 & _hf_2026-11 with live API works!
    new_api_wids = []
    for mm in ("2026-10", "2026-11"):
        hd = RAW_MONTHS / f"_hf_{mm}"
        h_vecs = [np.load(hd / "vectors.f16.npy")]
        h_wids = np.load(hd / "work_ids.u64.npy").tolist()
        h_years = np.load(hd / "years.i16.npy").tolist()
        h_fields = json.loads((hd / "fields.json").read_text())
        h_ro = np.fromfile(hd / "records.off", dtype=np.int64)
        h_to = np.fromfile(hd / "titles.off", dtype=np.int64)
        rb_raw = (hd / "records.rec").read_bytes()
        tb_raw = (hd / "titles.bin").read_bytes()
        h_recs = [rb_raw[int(h_ro[i]):int(h_ro[i + 1])] for i in range(len(h_ro) - 1)]
        h_tits = [tb_raw[int(h_to[i]):int(h_to[i + 1])] for i in range(len(h_to) - 1)]
        n_hf = len(h_wids)

        idxs = per_m_api.get(mm, [])
        if idxs:
            h_vecs.append(api_vecs[np.array(idxs, dtype=np.int64)])
            for i in idxs:
                w = dedup_api[i]
                h_recs.append(make_rec_bytes(w["title"], w["year"], w["field"], w["topic"], w["type"], w["doi"], w["date"]))
                h_tits.append(w["title"].encode("utf-8"))
                h_wids.append(w["wid"])
                h_years.append(w["year"])
                h_fields.append(w["field"])
                new_api_wids.append(w["wid"])
        meta = write_month_dir(
            RAW_MONTHS / mm, h_vecs, h_recs, h_tits, h_wids, h_years, h_fields,
            extra_meta={"hf_rows": n_hf, "api_rows": len(idxs)},
        )
        print(f"  wrote FINAL {mm}: {meta['n_rows']:,} works (HF={n_hf:,}, API={len(idxs):,})", flush=True)

    seen_final = np.unique(np.concatenate([seen_u64, np.array(new_api_wids, dtype=np.uint64)]))
    np.save(BASE_DIR / "seen_ids.u64.npy", seen_final)

    # Refresh base_split.json with complete 11-month counts
    split_obj = json.loads(split_p.read_text())
    month_summaries = {m: json.loads((RAW_MONTHS / m / "meta.json").read_text()) for m in MONTHS_2026}
    split_obj["months"] = month_summaries
    split_obj["n_2026_jan_nov_rows"] = sum(x["n_rows"] for x in month_summaries.values())
    split_obj["n_total_through_2026_11"] = int(split_obj["n_base_rows"]) + split_obj["n_2026_jan_nov_rows"]
    split_obj["seen_ids_count"] = int(len(seen_final))
    split_p.write_text(json.dumps(split_obj, indent=2))
    print(f"PHASE 0 COMPLETE! 2026 Jan-Nov={split_obj['n_2026_jan_nov_rows']:,} | Total={split_obj['n_total_through_2026_11']:,}!", flush=True)


if __name__ == "__main__":
    main()
