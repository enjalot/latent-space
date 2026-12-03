"""Rung 3 Phase 4 on gsv (CPU-only, 0 local GPU, 0 Colab CUs):
Build the complete verified ReLAION-Natural-514M hexmap-2 bundle (2^21 = 2,097,152 cells, 514.37M photos!):
  1. Downloads `map_v2_2d/`, `levels/{15,18}`, `records_shards/` (~25 GB total) from `gdrive:relaion514m/`.
  2. Runs polite representative-only thumbnail fetcher (`fetch_rep_thumbs_2m.py` -> 1 live 128px WebP/cell, ~5.5 GB!).
  3. Streams compact `records/relaion.{rec,off}` (NO trailing newline; host + naturalness bin + URL).
  4. Runs fast `rooms.npz` + `step_layout` (`2,400` clusters, `50` families).
  5. Builds $0 TF-IDF URL-slug semantic names for 50 families, ~250 spatial sub-families, and 2,400 regions!
  6. Runs `step_bundle`, `step_bake` (with sub-families), `step_info`, `step_facets` (`Naturalness`, `Source host`), `step_verify`.
  7. Mirrors verified bundle to `gdrive:relaion514m/bundle/relaion514m/`.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
import pyarrow.parquet as pq

REPO = Path("/home/enjalot/code/latent-hunt-lab-text2d")
BASEMAP = Path("/home/enjalot/code/latent-basemap-worktrees/recipe-v2-20261129")
WORK = Path("/data2/hunt-lab/hexmap/build/relaion514m")
OUT = Path("/data2/hunt-lab/hexmap")
CONFIG = REPO / "configs" / "relaion514m_gsv.toml"
REMOTE = "gdrive:relaion514m"

sys.path.insert(0, str(REPO / "pipeline"))
sys.path.insert(0, str(BASEMAP))
sys.path.insert(0, str(REPO / "pipeline/scale/colab_treeoflife233m"))

from run_phase4_gsv import fast_cut_rooms_kmeans, rclone_cmd  # noqa: E402

SLUG_STOP = set("""www http https com org net edu gov img image images photo photos pic pics picture pictures thumb thumbs
thumbnail thumbnails upload uploads content media files file static assets cdn wp includes themes cache cache1
large medium small original full big preview stock vector vectors illustration download free high res
jpg jpeg png webp gif bmp svg html htm php asp jsp default index main site blog post posts gallery album
product products item items catalog shop store page pages news article articles view show data dir pub
user users profile avatar cover banner header footer logo icon icons misc other temp tmp var src raw
width height size crop resize fit scale auto quality format web mobile desktop share print save copy
the and for with from that this into over under near about your our his her its one two three new old
best top get buy cheap sale online red blue green white black dark light color colour photo1 img1""".split())
_WORD = re.compile(r"[a-z]{3,20}")


def score_bin(s: float) -> str:
    if s >= 0.95: return "0.95–1.00"
    if s >= 0.90: return "0.90–0.95"
    if s >= 0.80: return "0.80–0.90"
    return "0.70–0.80"


def host_of(url: str) -> str:
    if not url:
        return ""
    try:
        h = urlparse(url).netloc.lower()
        if h.startswith("www."):
            h = h[4:]
        return h.split(":", 1)[0][:48]
    except Exception:
        return ""


def slug_tokens(url: str) -> list[str]:
    try:
        p = urlparse(url).path.lower()
    except Exception:
        return []
    toks = [w for w in _WORD.findall(p) if w not in SLUG_STOP]
    return toks[:12]


def stream_relaion_records(si: dict, rec_dir: Path, out_dir: Path) -> None:
    rec_p = out_dir / "relaion.rec"
    off_p = out_dir / "relaion.off"
    if rec_p.exists() and off_p.exists():
        print("records/relaion.{rec,off} already built — skipping.", flush=True)
        return

    t0 = time.monotonic()
    N = int(si["total_rows"])
    offs = np.empty(N + 1, dtype=np.uint64)
    offs[0] = 0
    pb = 0
    row_i = 0

    with open(rec_p, "wb", buffering=16 * 1024 * 1024) as fp:
        for sh in si["shards"]:
            sid = int(sh["shard_id"])
            pf = pq.ParquetFile(rec_dir / f"rec_{sid:02d}.parquet")
            for batch in pf.iter_batches(batch_size=131072, columns=["url", "natural_score"]):
                urls = batch.column(0).to_pylist()
                scores = batch.column(1).to_numpy(zero_copy_only=False)
                lines = []
                for u, sc in zip(urls, scores.tolist()):
                    u_s = u or ""
                    h = host_of(u_s)
                    sb = score_bin(float(sc))
                    t = f"{h} ({float(sc):.2f})" if h else f"Photo ({float(sc):.2f})"
                    d = {"t": t, "ns": sb}
                    if h: d["d"] = h
                    if u_s: d["u"] = u_s[:220]
                    b = json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    lines.append(b)
                    pb += len(b)
                    row_i += 1
                    offs[row_i] = pb
                fp.write(b"".join(lines))
            if (sid + 1) % 20 == 0 or sid == si["n_shards"] - 1:
                print(f"  streamed records shard {sid+1}/{si['n_shards']} ({row_i:,} rows, {pb/2**30:.2f} GiB, {time.monotonic()-t0:.0f}s)", flush=True)

    assert row_i == N
    offs.astype("<u8").tofile(off_p)
    print(f"Built records/relaion.{{rec,off}} ({pb/2**30:.2f} GiB) in {time.monotonic()-t0:.1f}s!", flush=True)


def build_url_slug_names(cfg, si: dict, rec_dir: Path, cell_mm: np.ndarray) -> None:
    """Deterministic $0 TF-IDF URL-slug naming for 2,400 regions, ~250 sub-families, and 50 families!"""
    from hexmap import hexlib as H
    from sklearn.cluster import KMeans

    w = cfg.target_work("base")
    names_p = w / "names.json"
    subf_p = w / "subfamilies.json"
    if names_p.exists() and subf_p.exists():
        print("names.json & subfamilies.json already built — skipping.", flush=True)
        return

    t0 = time.monotonic()
    lay = np.load(w / "layout.npz")
    coc = lay["cell_of_cent"]
    ccl = lay["ccl"]
    fam = lay["fam"]
    cq, cr = lay["cq"], lay["cr"]
    n_cl = int(ccl.max()) + 1
    n_fam = int(fam.max()) + 1

    cl_toks = [Counter() for _ in range(n_cl)]
    fam_toks = [Counter() for _ in range(n_fam)]
    df_tok = Counter()

    STRIDE = 150  # ~3.4M sampled URLs -> ~1,400 URLs/cluster!
    for sh in si["shards"]:
        sid = int(sh["shard_id"])
        sr = int(sh["start_row"])
        pf = pq.ParquetFile(rec_dir / f"rec_{sid:02d}.parquet")
        rcur = 0
        for batch in pf.iter_batches(batch_size=131072, columns=["url"]):
            bn = batch.num_rows
            idx = np.arange(0, bn, STRIDE)
            if len(idx) == 0:
                rcur += bn
                continue
            grows = sr + rcur + idx
            cells = coc[cell_mm[grows]]
            cls = ccl[cells]
            fms = fam[cls]
            urls = batch.column(0).to_pylist()
            for j, cl_i, fm_i in zip(idx.tolist(), cls.tolist(), fms.tolist()):
                if cl_i < 0:
                    continue
                toks = slug_tokens(urls[j] or "")
                if toks:
                    u_toks = set(toks)
                    for tk in u_toks:
                        cl_toks[cl_i][tk] += 1
                        fam_toks[fm_i][tk] += 1
            rcur += bn

    for k in range(n_cl):
        for tk, cnt in cl_toks[k].items():
            if cnt >= 2:
                df_tok[tk] += 1

    def top_tfidf(counter: Counter, topn: int = 3) -> list[str]:
        scored = []
        for tk, tf in counter.items():
            if tf < 2:
                continue
            df = df_tok.get(tk, 1)
            if df > n_cl * 0.45:
                continue
            idf = math.log((n_cl + 1.0) / (df + 1.0)) + 0.5
            scored.append((tf * idf, tk))
        scored.sort(reverse=True)
        return [w.title() for _, w in scored[:topn]]

    cl_names, cl_extra = [], []
    seen: dict[str, int] = {}
    for k in range(n_cl):
        ws = top_tfidf(cl_toks[k], 3)
        base = " · ".join(ws[:2]) if len(ws) >= 2 else (ws[0] if ws else f"Visual Scene {k}")
        nm = base[:26]
        if nm in seen:
            seen[nm] += 1
            nm = f"{nm[:22]} {seen[nm]}"
        else:
            seen[nm] = 1
        cl_names.append(nm)
        cl_extra.append({"keywords": ws})

    fam_names = []
    seen_f: dict[str, int] = {}
    for f in range(n_fam):
        ws = top_tfidf(fam_toks[f], 3)
        cand = " · ".join(ws[:2]) if len(ws) >= 2 else (ws[0] if ws else f"Photo Theme {f}")
        cand = cand[:26]
        if cand in seen_f:
            seen_f[cand] += 1
            cand = f"{cand[:22]} {seen_f[cand]}"
        else:
            seen_f[cand] = 1
        fam_names.append(cand)

    names_p.write_text(json.dumps({
        "clusters": cl_names, "how": ["labels"] * n_cl, "extra": cl_extra,
        "families": fam_names, "family_how": ["labels"] * n_fam,
        "counts": {"labels": n_cl}, "family_counts": {"labels": n_fam},
    }, indent=1, ensure_ascii=False))

    xy = H.hex_center(cq, cr)
    subfamilies = []
    sf_id = 0
    for fid in range(n_fam):
        f_cls = [k for k in range(n_cl) if int(fam[k]) == fid]
        if not f_cls:
            continue
        k_sub = max(1, min(6, round(len(f_cls) / 8.0)))
        pts = np.array([xy[ccl == k].mean(axis=0) for k in f_cls], dtype=np.float64)
        wts = np.array([float((ccl == k).sum()) for k in f_cls], dtype=np.float64)
        labels = (np.arange(len(f_cls)) % k_sub) if (k_sub == 1 or len(f_cls) <= k_sub) else KMeans(n_clusters=k_sub, n_init=5, random_state=fid).fit_predict(pts, sample_weight=wts)
        for s in range(k_sub):
            members = [f_cls[i] for i in range(len(f_cls)) if labels[i] == s]
            if not members:
                continue
            mc = np.isin(ccl, members)
            sub_xy = xy[mc]
            ct = Counter()
            for k in members:
                ct.update(cl_toks[k])
            ws = top_tfidf(ct, 2)
            sname = (" · ".join(ws) if ws else cl_names[members[0]])[:26]
            anchor = [round(float(sub_xy[:, 0].mean()), 2), round(float(sub_xy[:, 1].mean()), 2)]
            subfamilies.append({
                "id": sf_id, "family": fid, "name": sname, "clusters": members,
                "n": int(mc.sum()), "n_cells": int(mc.sum()),
                "label": anchor, "anchor": anchor,
                "bbox": [round(float(sub_xy[:, 0].min()), 2), round(float(sub_xy[:, 1].min()), 2),
                         round(float(sub_xy[:, 0].max()), 2), round(float(sub_xy[:, 1].max()), 2)],
            })
            sf_id += 1
    subf_p.write_text(json.dumps(subfamilies, indent=1, ensure_ascii=False))
    print(f"ReLAION URL-slug names built in {time.monotonic()-t0:.1f}s: {n_fam} fam, {len(subfamilies)} subfam, {n_cl} clusters", flush=True)


def main():
    t0 = time.monotonic()
    map_v2 = WORK / "map_v2_2d"
    rec_shards = WORK / "records_shards"
    rec_dir = WORK / "records"
    for d in (WORK, map_v2, rec_shards, rec_dir):
        d.mkdir(parents=True, exist_ok=True)

    dl_flags = ["--transfers=8", "--multi-thread-streams=4", "--multi-thread-cutoff=64M", "--drive-chunk-size=256M"]
    rclone_cmd(["copyto", f"{REMOTE}/shards_index.json", str(WORK / "shards_index.json")])
    si = json.loads((WORK / "shards_index.json").read_text())
    N = int(si["total_rows"])

    if not (map_v2 / "layer.f32.npy").exists():
        print("Fetching ReLAION map_v2_2d/ from Drive...", flush=True)
        rclone_cmd(["copy", f"{REMOTE}/map_v2_2d", str(map_v2), *dl_flags])
    if not (map_v2 / "top15.i32.npy").exists():
        c1 = np.load(map_v2 / "cell.i32.npy", mmap_mode="r")
        np.save(map_v2 / "top15.i32.npy", c1.reshape(-1, 1))
    if len(list(rec_shards.glob("rec_*.parquet"))) < si["n_shards"]:
        print("Fetching ReLAION records_shards/ (~25 GB) from Drive...", flush=True)
        rclone_cmd(["copy", f"{REMOTE}/records_shards", str(rec_shards), *dl_flags])

    # 1. Representative-only 2^21 thumbnail store (8 diverse 256px WebPs/hex, expanded to 28 candidates from cell.i32.npy!)
    per_cell = int(os.environ.get("REL_PER_CELL", "8"))
    thumb_px = int(os.environ.get("REL_THUMB_PX", "256"))
    store_work = WORK / "stores" / "relaion"
    store_dir = OUT / "stores" / "relaion514m" / "relaion"
    if not (store_work / "store.json").exists():
        print(f"Running polite representative-only thumbnail fetcher ({per_cell} live {thumb_px}px WebPs per 2^21 cell)...", flush=True)
        subprocess.run([
            sys.executable, "-u", str(REPO / "pipeline/scale/colab_relaion514m/fetch_rep_thumbs_2m.py"),
            "--medoids", str(map_v2 / "top10_medoids.npz"),
            "--cell-assign", str(map_v2 / "cell.i32.npy"),
            "--max-cands", "28",
            "--shards-index", str(WORK / "shards_index.json"),
            "--records-dir", str(rec_shards),
            "--store-dir", str(store_dir),
            "--work-store", str(store_work),
            "--per-cell", str(per_cell), "--px", str(thumb_px), "--concurrency", "192", "--per-host", "24",
        ], check=True)

    # 2. Stream compact records
    stream_relaion_records(si, rec_shards, rec_dir)

    # 3. Monkey-patch fast_cut_rooms_kmeans & run hexmap CPU pipeline
    import basemap.recipe.rooms as BR
    BR.cut_rooms_kmeans = fast_cut_rooms_kmeans
    import hexmap.config as HC
    import hexmap.recipe as HR
    import hexmap.steps as HS

    cfg = HC.load(CONFIG)
    m = cfg.work / "map"
    rec_p = cfg.work / "map.json"
    if not ((m / "rooms.npz").exists() and rec_p.exists()):
        print("== map (base) [fast gsv path]", flush=True)
        if not (m / "layer.f32.npy").exists():
            m.mkdir(parents=True, exist_ok=True)
            for f in ("top15.i32.npy", "cos1.f32.npy", "parents.npz"):
                if (map_v2 / f).exists() and not (m / f).exists():
                    os.symlink((map_v2 / f).resolve(), m / f)
            for f in ("recipe.json", "top.npy", "world.npz", "layer.f32.npy"):
                shutil.copyfile(map_v2 / f, m / f)
            HR.scale_map(cfg, m)
        if not (m / "rooms.npz").exists():
            W = np.load(m / "world.npz")["W"]
            c_mass = HR.finest_mass(m, len(W))
            k_rooms = max(256, int(round(N / float(cfg.sec("recipe").get("target_room_size", 24000)))))
            node_room, _ = fast_cut_rooms_kmeans(W, c_mass, k_rooms, seed=0)
            np.save(cfg.work / "room-labels.i32.npy", node_room.astype(np.int32))
            rmass, rcen, rrad = BR.room_stats(W, c_mass, node_room, int(node_room.max()) + 1)
            np.savez(
                m / "rooms.npz",
                c_mass=c_mass, node_room=node_room, node_room_display=node_room,
                rmass=rmass, rmass_home=rmass, rcen=rcen, rcen_home=rcen,
                rrad=rrad, rrad_home=rrad, rspaced=rcen, rspaced_home=rcen,
                centroid_radii=np.zeros(len(W), np.float32),
            )
        rec_p.write_text(json.dumps(dict(
            mode="existing",
            recipe=json.loads((m / "recipe.json").read_text()),
            scale=json.loads((m / "scale.json").read_text()),
            seconds=round(time.monotonic() - t0, 1),
        ), indent=1))

    os.environ["HEXMAP_THREADS"] = "16"
    HS.step_layout(cfg, "base")

    cell_mm = np.load(map_v2 / "cell.i32.npy", mmap_mode="r")
    build_url_slug_names(cfg, si, rec_shards, cell_mm)

    HS.step_bundle(cfg, "base")
    bdir = cfg.bundle_dir("base")
    shutil.copy2(cfg.target_work("base") / "subfamilies.json", bdir / "subfamilies.json")
    if not (bdir / "baked" / "blocks.json").exists():
        HS.step_bake(cfg, "base")
    if not (bdir / "baked" / "info" / "cells.bin").exists():
        HS.step_info(cfg, "base")
    HS.step_facets(cfg, "base")
    HS.step_verify(cfg, "base")

    # Clean up temporary 65GB relaion.rec after info & facets are baked to save /data2 NVMe space
    for tmpf in (rec_dir / "relaion.rec", rec_dir / "relaion.off"):
        tmpf.unlink(missing_ok=True)

    print("Mirroring verified relaion514m bundle to Drive...", flush=True)
    rclone_cmd(["copy", str(bdir), f"{REMOTE}/bundle/relaion514m", "--transfers=6", "--drive-chunk-size=256M"])
    rclone_cmd(["copyto", str(map_v2 / "score_514m.json"), f"{REMOTE}/map_v2_2d/score_514m.json"])
    print(f"RUNG 3 (ReLAION-Natural-514M) PHASE 4 COMPLETE in {(time.monotonic()-t0)/60:.1f} min!", flush=True)


if __name__ == "__main__":
    main()
