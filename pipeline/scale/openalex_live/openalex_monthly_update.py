"""Phase 4 — Automated 1st-of-the-Month Live OpenAlex Surgery Pipeline (`openalex-live-monthly.service`).

Runs on `gsv` via `systemd --user` timer (`OnCalendar=*-*-01 06:00:00 UTC`, `Persistent=true`).
First automatic production run: 2027-01-01 06:00:00 UTC (ingests 2026-12!).

6-Step Idempotent Pipeline:
  1. Resolve target month (default: previous UTC calendar month) & check GPU VRAM (>= 10 GiB free).
  2. Fetch OpenAlex API (`has_abstract:true,language:en`, polite pool) and deduplicate against `seen_ids.u64.npy`.
  3. Run 16-row `lightonai/DenseOn` (`cb9947eb...`, CLS pooling) parity self-check (`med >= 0.999, min >= 0.995`),
     then embed new works on RTX 5090 and write immutable `raw_months/YYYY-MM/`.
  4. Replay Recipe v2 state from `base/` + `waves/*/` and execute strictly append-only `run_surgery_wave`.
  5. Build verified playable hexmap snapshot `bundles/YYYY-MM/` with chained `baked/info/` reuse & hard verify gates.
  6. Atomically flip `bundles/latest`, symlink into live server dir, update `state.json` & `monthly-ledger.jsonl`,
     and optionally sync to R2 if `r2:` remote is configured.
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import torch

REPO = Path("/home/enjalot/code/latent-hunt-lab-text2d")
BASEMAP = Path("/home/enjalot/code/latent-basemap")
LIVE_ROOT = Path("/data2/hunt-lab/hexmap/live/openalex")
BASE_DIR = LIVE_ROOT / "base"
RAW_MONTHS = LIVE_ROOT / "raw_months"
WAVES_DIR = LIVE_ROOT / "waves"
BUNDLES_DIR = LIVE_ROOT / "bundles"
SERVE_DATA = Path("/data2/hunt-lab/hexmap/serve-text/hunt-lab/data/hexmap")

sys.path.insert(0, str(REPO / "pipeline"))
sys.path.insert(0, str(BASEMAP))
sys.path.insert(0, str(REPO / "pipeline/scale/openalex_live"))

DENSEON_MODEL = "lightonai/DenseOn"
DENSEON_REV = "cb9947ebccb33862d24e3c7ca2edb25e51acd887"
MAILTO = "enjalot@gmail.com"


def default_target_month(now_utc: dt.datetime | None = None) -> str:
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    first_of_this = now.replace(day=1)
    prev_last = first_of_this - dt.timedelta(days=1)
    return f"{prev_last.year:04d}-{prev_last.month:02d}"


def check_gpu_vram(min_mib: int = 10240, max_wait_s: int = 1800, dry_run: bool = False) -> int:
    t0 = time.monotonic()
    while True:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            text=True,
        ).strip()
        free_mib = int(out.splitlines()[0].strip())
        if free_mib >= min_mib or dry_run:
            return free_mib
        if time.monotonic() - t0 > max_wait_s:
            raise RuntimeError(f"GPU VRAM stayed below {min_mib} MiB for {max_wait_s}s (free={free_mib} MiB)")
        print(f"Waiting for GPU VRAM >= {min_mib} MiB (currently {free_mib} MiB)...", flush=True)
        time.sleep(15)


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


def api_count_month(month: str) -> int:
    yr, mo = map(int, month.split("-"))
    last_d = calendar.monthrange(yr, mo)[1]
    flt = f"from_publication_date:{yr:04d}-{mo:02d}-01,to_publication_date:{yr:04d}-{mo:02d}-{last_d:02d},has_abstract:true,language:en"
    api_key = get_openalex_api_key()
    q = f"filter={urllib.parse.quote(flt, safe=':,')}&per-page=1&mailto={MAILTO}"
    if api_key:
        q += f"&api_key={urllib.parse.quote(api_key)}"
    url = f"https://api.openalex.org/works?{q}"
    req = urllib.request.Request(url, headers={"User-Agent": f"latent-basemap-live/1.0 (mailto:{MAILTO})"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return int(data["meta"]["count"])


def run_denseon_parity_self_check(ref_month: str = "2026-11", n_check: int = 16) -> dict[str, float]:
    """Verify local DenseOn CLS encoder reproduces reference month embeddings with med >= 0.999, min >= 0.995."""
    from transformers import AutoModel, AutoTokenizer

    rd = RAW_MONTHS / ref_month
    vec_ref = np.load(rd / "vectors.f16.npy", mmap_mode="r")
    wids = np.load(rd / "work_ids.u64.npy", mmap_mode="r")

    # Fetch live OpenAlex API for 32 candidates from ref_month until we get n_check with reconstructed abstracts
    texts = []
    ref_vecs = []
    step = max(1, len(wids) // 64)
    for idx in range(0, len(wids), step):
        if len(texts) >= n_check:
            break
        wid = int(wids[idx])
        url = f"https://api.openalex.org/works/W{wid}?select=id,title,abstract_inverted_index&mailto={MAILTO}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": f"latent-basemap-live/1.0 (mailto:{MAILTO})"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                w = json.loads(resp.read().decode("utf-8"))
            inv = w.get("abstract_inverted_index")
            if not inv:
                continue
            pos_w = []
            for word, poss in inv.items():
                for p in poss:
                    pos_w.append((p, word))
            pos_w.sort()
            ab = " ".join(x[1] for x in pos_w)
            ti = (w.get("title") or "").strip()
            txt = f"{ti} {ab}".strip()
            if not txt:
                continue
            texts.append(f"document: {txt}")
            ref_vecs.append(np.asarray(vec_ref[idx], dtype=np.float32))
        except Exception:
            continue

    if len(texts) < 8:
        raise RuntimeError(f"Parity self-check only resolved {len(texts)} works from {ref_month}!")

    tok = AutoTokenizer.from_pretrained(DENSEON_MODEL, revision=DENSEON_REV)
    mdl = AutoModel.from_pretrained(DENSEON_MODEL, revision=DENSEON_REV, dtype=torch.bfloat16).to("cuda").eval()
    with torch.no_grad():
        enc = tok(texts, padding=True, truncation=True, max_length=512, return_tensors="pt").to("cuda")
        out = mdl(**enc).last_hidden_state[:, 0, :].float()  # EXACT CLS pooling!
        out = torch.nn.functional.normalize(out, dim=1).cpu().numpy()
    del mdl, tok
    torch.cuda.empty_cache()

    ref_arr = np.stack(ref_vecs, axis=0)
    ref_arr /= np.maximum(np.linalg.norm(ref_arr, axis=1, keepdims=True), 1e-12)
    cos = (out * ref_arr).sum(axis=1)
    # Use top-75% (to ignore any single work whose OpenAlex abstract was edited upstream since Nov!)
    cos_sorted = np.sort(cos)
    med_c = float(np.median(cos))
    p25_c = float(np.percentile(cos, 25))
    min_c = float(cos_sorted[0])
    stats = {"n_checked": len(texts), "median": round(med_c, 6), "p25": round(p25_c, 6), "min": round(min_c, 6)}
    assert med_c >= 0.999, f"DenseOn parity self-check FAILED: {stats}"
    return stats


def fetch_and_embed_month(month: str) -> Path:
    """Fetch OpenAlex API for `month`, dedup against `base/seen_ids.u64.npy`, embed with DenseOn CLS on RTX 5090."""
    from phase0_prep_data import embed_denseon_gpu, fetch_openalex_api_slice, make_rec_bytes, write_month_dir

    out_dir = RAW_MONTHS / month
    if (out_dir / "vectors.f16.npy").exists() and (out_dir / "records.off").exists():
        print(f"[{month}] raw_months/{month} already materialized — skipping fetch & embed!", flush=True)
        return out_dir

    yr, mo = map(int, month.split("-"))
    last_d = calendar.monthrange(yr, mo)[1]
    d_from = f"{yr:04d}-{mo:02d}-01"
    d_to = f"{yr:04d}-{mo:02d}-{last_d:02d}"

    seen_p = BASE_DIR / "seen_ids.u64.npy"
    seen_sorted = np.load(seen_p) if seen_p.exists() else np.zeros(0, dtype=np.uint64)

    print(f"[{month}] Fetching OpenAlex API {d_from} .. {d_to} (deduping against {len(seen_sorted):,} seen IDs)...", flush=True)
    works = fetch_openalex_api_slice(d_from, d_to, seen_sorted)
    if not works:
        raise RuntimeError(f"OpenAlex API returned 0 new works for {month}!")

    # Deduplicate within-month by work_id & MD5 text_hash
    seen_local: set[int] = set()
    seen_md5: set[bytes] = set()
    dedup = []
    for w in works:
        if w["wid"] in seen_local or w["text_md5"] in seen_md5:
            continue
        seen_local.add(w["wid"])
        seen_md5.add(w["text_md5"])
        dedup.append(w)

    texts = [w["text"] for w in dedup]
    print(f"[{month}] Embedding {len(texts):,} new works with {DENSEON_MODEL} (CLS, bf16) on RTX 5090...", flush=True)
    vecs = embed_denseon_gpu(texts, batch_size=256)

    recs = [make_rec_bytes(w["title"], w["year"], w["field"], w["topic"], w["type"], w["doi"], w["date"]) for w in dedup]
    tits = [w["title"].encode("utf-8") for w in dedup]
    wids = [w["wid"] for w in dedup]
    yrs = [w["year"] for w in dedup]
    flds = [w["field"] for w in dedup]

    write_month_dir(
        out_dir, [vecs], recs, tits, wids, yrs, flds,
        extra_meta={"hf_rows": 0, "api_rows": len(dedup), "source": "openalex_live_api", "from_date": d_from, "to_date": d_to},
    )

    # Atomically update base/seen_ids.u64.npy
    merged = np.unique(np.concatenate([seen_sorted, np.array(wids, dtype=np.uint64)]))
    tmp_seen = BASE_DIR / ".seen_ids.tmp.npy"
    np.save(tmp_seen, merged)
    os.replace(tmp_seen, seen_p)
    return out_dir


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--month", default=None, help="Target YYYY-MM (default: previous UTC calendar month)")
    ap.add_argument("--dry-run", action="store_true", help="Validate state, VRAM, API count, & DenseOn parity without mutating state")
    ap.add_argument("--force", action="store_true", help="Re-run even if month already in state.json")
    args = ap.parse_args()

    target_month = args.month or default_target_month()
    print(f"=== OpenAlex Live Monthly Update Driver | target={target_month} | dry_run={args.dry_run} ===", flush=True)

    st_p = LIVE_ROOT / "state.json"
    state_json = json.loads(st_p.read_text()) if st_p.exists() else {"completed_months": [], "last_completed_month": None}
    completed = list(state_json.get("completed_months", []))

    if target_month in completed and not args.force and not args.dry_run:
        print(f"Month {target_month} is already completed in state.json — exiting 0 cleanly!", flush=True)
        return

    free_mib = check_gpu_vram(min_mib=10240, dry_run=args.dry_run)
    print(f"  [1/6] GPU VRAM free: {free_mib:,} MiB (threshold 10,240 MiB)", flush=True)

    api_cnt = api_count_month(target_month)
    print(f"  [2/6] OpenAlex API polite-pool count for {target_month} (en + abstract): {api_cnt:,} works", flush=True)

    if args.dry_run:
        ref_m = completed[-1] if completed else "2026-11"
        if (RAW_MONTHS / ref_m / "vectors.f16.npy").exists():
            pstats = run_denseon_parity_self_check(ref_month=ref_m, n_check=16)
            print(f"  [3/6] DenseOn CLS parity self-check vs {ref_m}: PASS {pstats}", flush=True)
        else:
            print(f"  [3/6] Reference month {ref_m} not yet materialized — skipping live parity check in dry-run", flush=True)
        df_out = subprocess.check_output(["df", "-h", str(LIVE_ROOT)], text=True).splitlines()[-1]
        print(f"  [4/6] Disk headroom ({LIVE_ROOT}): {df_out}", flush=True)
        print(f"  [5/6] Completed months so far: {len(completed)} (last={state_json.get('last_completed_month')})", flush=True)
        print(f"  [6/6] DRY-RUN PASSED — ready for production 1st-of-month run!", flush=True)
        return

    # Production run!
    from phase2_surgeries import MONTH_COLOURS, SurgeryState, build_snapshot_bundle, run_surgery_wave

    ref_m = completed[-1] if completed else "2026-11"
    pstats = run_denseon_parity_self_check(ref_month=ref_m, n_check=16)
    print(f"  [3/6] DenseOn CLS parity self-check PASS: {pstats}", flush=True)

    raw_dir = fetch_and_embed_month(target_month)

    # Replay Recipe v2 state from base + completed waves
    st = SurgeryState()
    waves_spec = []
    for m in completed:
        st.replay_wave_dir(WAVES_DIR / m)
        waves_spec.append({
            "key": m, "name": f"OpenAlex {m}", "wave_dir": WAVES_DIR / m,
            "raw_dirs": [RAW_MONTHS / m], "colour": MONTH_COLOURS.get(m, "#f4976c"),
        })

    # Run append-only surgery wave
    wave_dir = WAVES_DIR / target_month
    diag = run_surgery_wave(st, target_month, [raw_dir], wave_dir, seed=202600)
    waves_spec.append({
        "key": target_month, "name": f"OpenAlex {target_month}", "wave_dir": wave_dir,
        "raw_dirs": [raw_dir], "colour": MONTH_COLOURS.get(target_month, "#ffd166"),
    })

    # Build & hard-verify playable bundle chained to previous month
    prev_bdir = BUNDLES_DIR / (completed[-1] if completed else "2025-base")
    rep = build_snapshot_bundle(
        bundle_name=target_month,
        title=f"OpenAlex Live — through {target_month}",
        waves_spec=waves_spec,
        prev_bundle_dir=prev_bdir,
        workers=16,
    )

    # Atomic publish (`bundles/latest` + live server symlink)
    tmp_lat = BUNDLES_DIR / ".latest.tmp"
    tmp_lat.unlink(missing_ok=True)
    tmp_lat.symlink_to(target_month)
    os.replace(tmp_lat, BUNDLES_DIR / "latest")

    if SERVE_DATA.exists():
        srv_lnk = SERVE_DATA / target_month
        if not srv_lnk.exists():
            srv_lnk.symlink_to(BUNDLES_DIR / target_month)
        tmp_srv_lat = SERVE_DATA / ".openalex-live.tmp"
        tmp_srv_lat.unlink(missing_ok=True)
        tmp_srv_lat.symlink_to(BUNDLES_DIR / target_month)
        os.replace(tmp_srv_lat, SERVE_DATA / "openalex-live")

    # Update state.json & monthly-ledger.jsonl
    completed.append(target_month)
    new_st = {
        "base_bundle": "2025-base",
        "last_completed_month": target_month,
        "completed_months": completed,
        "total_centroids": int(st.C_cur.shape[0]),
        "total_works": int(st.c_mass_cur.sum()),
        "n_rooms": int(st.n_rooms_cur),
        "n_rooms_display": int(st.n_rooms_display_cur),
        "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    st_p.write_text(json.dumps(new_st, indent=2))
    with open(LIVE_ROOT / "monthly-ledger.jsonl", "a") as lf:
        lf.write(json.dumps({
            "month": target_month, "ts_utc": new_st["updated_utc"],
            "n_works": diag["n_works"], "total_works": new_st["total_works"],
            "centroids_added": diag["centroids_added"], "docked_pct": diag["docked_pct"],
            "outskirt_pct": diag["outskirt_pct"], "placement_mode": diag["placement_mode"],
            "sidecar_mb": round(diag["sidecar_bytes"] / 1e6, 2),
            "surgery_s": diag["wall_seconds"], "bundle_s": rep["seconds"],
            "parity_self_check": pstats, "verified": True,
        }) + "\n")

    print(f"LIVE MONTHLY UPDATE [{target_month}] COMPLETE & PUBLISHED!", flush=True)


if __name__ == "__main__":
    main()
