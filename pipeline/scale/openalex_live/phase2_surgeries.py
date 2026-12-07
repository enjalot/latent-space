"""Phase 2 — Single Jan-Nov 2026 Surgery (2A) + 11 Sequential Monthly Surgeries 2026-01..2026-11 (2B & 2C).

Strict Recipe v2 (`FROZEN_RECIPE_V2`) on local gsv RTX 5090 (0 Colab CUs!):
  - Strictly append-only wave sidecars (`waves/YYYY-MM/`, ~25-40 MB/mo), never rewriting 8.8 GB base arrays.
  - Holds `rspaced_home` fixed to frozen `2025-base` rooms across all sequential months (zero room creep).
  - Builds verified playable hexmap bundles (`bundles/2026-single-jan-nov/` and all 11 `bundles/2026-01..2026-11/`)
    with chained `baked/info/` reuse (`files_from_base`), exact `base_vs_update` frame lock, clickable `baked/ids/`,
    vectorized columnar NumPy `facets` (`year`, `field`, `joint-1`), and hard `verify` gates.
  - Updates `live/openalex/state.json` and appends to `live/openalex/monthly-ledger.jsonl`.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import sys
import time
from collections import Counter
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
SINGLE_DIR = LIVE_ROOT / "single_2026"
BUNDLES_DIR = LIVE_ROOT / "bundles"
HEXWORK = LIVE_ROOT / "hexwork"
CONFIG = REPO / "configs" / "openalex_live_base.toml"

sys.path.insert(0, str(REPO / "pipeline"))
sys.path.insert(0, str(BASEMAP))
sys.path.insert(0, str(REPO / "pipeline/scale/openalex_live"))

# Distinct seasonal palette for monthly 2026 collections so users can color/filter by month
MONTH_COLOURS = {
    "2026-01": "#f6bd60",
    "2026-02": "#f5a25d",
    "2026-03": "#f28482",
    "2026-04": "#e76f51",
    "2026-05": "#e07a5f",
    "2026-06": "#d96b94",
    "2026-07": "#c77dff",
    "2026-08": "#9d79f2",
    "2026-09": "#64dfdf",
    "2026-10": "#52b788",
    "2026-11": "#95d5b2",
    "2026-12": "#ffd166",
    "2026-single-jan-nov": "#f4976c",
}


def serialize_islands(islands: list[dict[str, Any]], out_dir: Path) -> None:
    meta = []
    arrs: dict[str, np.ndarray] = {}
    for i, isl in enumerate(islands):
        d = {}
        for k, v in isl.items():
            if isinstance(v, np.ndarray):
                ak = f"isl_{i}_{k}"
                arrs[ak] = v
                d[k] = f"__arr__:{ak}"
            elif isinstance(v, (np.floating, np.integer)):
                d[k] = v.item()
            else:
                d[k] = v
        meta.append(d)
    (out_dir / "outskirt_islands.json").write_text(json.dumps(meta, indent=2, default=str))
    np.savez(out_dir / "outskirt_islands.npz", **arrs)


def deserialize_islands(in_dir: Path) -> list[dict[str, Any]]:
    jp = in_dir / "outskirt_islands.json"
    if not jp.exists():
        return []
    meta = json.loads(jp.read_text())
    z = np.load(in_dir / "outskirt_islands.npz") if (in_dir / "outskirt_islands.npz").exists() else {}
    out = []
    for d in meta:
        item = {}
        for k, v in d.items():
            if isinstance(v, str) and v.startswith("__arr__:"):
                item[k] = np.array(z[v.split(":", 1)[1]])
            else:
                item[k] = v
        out.append(item)
    return out


class SurgeryState:
    """In-memory Recipe v2 state initialized from frozen <=2025 base and advanced append-only across waves."""

    def __init__(self) -> None:
        t0 = time.monotonic()
        self.C15_t0 = np.load(BASE_DIR / "levels/15/centroids.npy").astype(np.float32)
        wz = np.load(BASE_DIR / "world.npz")
        self.W15_t0 = wz["W15"][:, :2].astype(np.float64)
        self.W_base = wz["W"][:, :2].astype(np.float64)
        self.K0 = len(self.W_base)

        hz = np.load(BASE_DIR / "c15_hub.npz")
        self.c15_radii = hz["c15_radii"].astype(np.float32)
        self.c15_hub_r = hz["c15_hub_r"].astype(np.float32)

        c1s = json.loads((BASE_DIR / "cos1_stats.json").read_text())
        self.cos1_p01 = float(c1s["cos1_p01"])
        self.median_cos1_t0 = float(c1s["median_cos1_t0"])

        rz = np.load(BASE_DIR / "rooms.npz")
        self.rcen_t0 = rz["rcen"].astype(np.float64)
        self.rrad_t0 = rz["rrad"].astype(np.float64)
        self.rmass_t0 = rz["rmass"].astype(np.float64)
        self.rspaced_home = rz["rspaced"].astype(np.float64)

        # Mutable cumulative state (initialized to frozen 2025-base)
        self.C_cur = np.load(BASE_DIR / "levels/20/centroids.f16.npy").astype(np.float32)
        self.W_cur = self.W_base.copy()
        self.rad_cur = np.full(self.K0, 0.5, dtype=np.float32)
        self.c_mass_cur = np.load(BASE_DIR / "c_mass.i64.npy").astype(np.int64)
        self.node_room_cur = rz["node_room"].astype(np.int32)
        self.node_room_display_cur = rz["node_room_display"].astype(np.int32)
        self.n_rooms_cur = int(rz["n_rooms"])
        self.n_rooms_display_cur = int(self.node_room_display_cur.max()) + 1
        self.rspaced_cur = self.rspaced_home.copy()
        self.obs_cen = self.rcen_t0.copy()
        self.obs_rad = self.rrad_t0.copy()
        self.prior_outskirt_islands: list[dict[str, Any]] = []
        self.step_count = 0
        print(
            f"Initialized SurgeryState from 2025-base (K0={self.K0:,}, rooms={self.n_rooms_cur:,}, "
            f"med_cos1={self.median_cos1_t0:.4f}) in {time.monotonic()-t0:.1f}s",
            flush=True,
        )

    def replay_wave_dir(self, wave_dir: Path) -> None:
        """Advance state from an already-completed append-only wave directory on disk (~0.2s)."""
        C_add = np.load(wave_dir / "C_added.f16.npy").astype(np.float32)
        W_add = np.load(wave_dir / "W_added.f32.npy").astype(np.float64)
        rad_add = np.load(wave_dir / "rad_added.f32.npy").astype(np.float32)
        nr_add = np.load(wave_dir / "node_room_added.i32.npy").astype(np.int32)
        nrd_add = np.load(wave_dir / "node_room_display_added.i32.npy").astype(np.int32)
        if len(C_add) > 0:
            self.C_cur = np.concatenate([self.C_cur, C_add], axis=0)
            self.W_cur = np.concatenate([self.W_cur, W_add], axis=0)
            self.rad_cur = np.concatenate([self.rad_cur, rad_add], axis=0)
            self.node_room_cur = np.concatenate([self.node_room_cur, nr_add], axis=0)
            self.node_room_display_cur = np.concatenate([self.node_room_display_cur, nrd_add], axis=0)
        rs = np.load(wave_dir / "rooms_state.npz")
        self.c_mass_cur = rs["c_mass"].astype(np.int64)
        self.rspaced_cur = rs["rspaced"].astype(np.float64)
        self.obs_cen = rs["rcen"].astype(np.float64)
        self.obs_rad = rs["rrad"].astype(np.float64)
        self.n_rooms_cur = int(rs["n_rooms"])
        self.n_rooms_display_cur = int(rs["n_rooms_display"])
        self.prior_outskirt_islands = deserialize_islands(wave_dir)
        self.step_count += 1


def extract_emerging_topics(raw_dirs: list[Path], outskirt_mask: np.ndarray, top_k: int = 12) -> dict[str, Any]:
    """Summarize dominant fields, topics, and sample titles among works landing in newly spawned centroids."""
    idx_nov = np.flatnonzero(outskirt_mask)
    if len(idx_nov) == 0:
        return {"n_outskirt_works": 0, "top_fields": [], "top_topics": [], "sample_titles": []}

    # Sample up to 2,000 outskirt works across raw_dirs
    rng = np.random.default_rng(42)
    picks = np.sort(rng.choice(idx_nov, min(2000, len(idx_nov)), replace=False))

    # Map global pick index across raw_dirs
    offs = [0]
    for rd in raw_dirs:
        n_r = len(np.fromfile(rd / "records.off", dtype=np.int64)) - 1
        offs.append(offs[-1] + n_r)

    fields_c: Counter = Counter()
    topics_c: Counter = Counter()
    sample_titles: list[str] = []

    for di, rd in enumerate(raw_dirs):
        lo, hi = offs[di], offs[di + 1]
        sub = picks[(picks >= lo) & (picks < hi)] - lo
        if len(sub) == 0:
            continue
        roffs = np.fromfile(rd / "records.off", dtype=np.int64)
        with open(rd / "records.rec", "rb") as f:
            for r in sub.tolist():
                f.seek(int(roffs[r]))
                d = json.loads(f.read(int(roffs[r + 1] - roffs[r])).decode("utf-8", "replace"))
                if d.get("f"):
                    fields_c[d["f"]] += 1
                if d.get("tp"):
                    topics_c[d["tp"]] += 1
                if d.get("t") and len(sample_titles) < 15:
                    sample_titles.append(d["t"][:140])

    return {
        "n_outskirt_works": int(len(idx_nov)),
        "top_fields": [[k, int(v)] for k, v in fields_c.most_common(8)],
        "top_topics": [[k, int(v)] for k, v in topics_c.most_common(top_k)],
        "sample_titles": sample_titles[:10],
    }


def run_surgery_wave(
    state: SurgeryState,
    wave_key: str,
    raw_dirs: list[Path],
    wave_dir: Path,
    seed: int = 2026,
) -> dict[str, Any]:
    """Run one exact Recipe v2 Local Surgery wave and save strictly append-only sidecars to `wave_dir`."""
    from basemap.recipe.config import FROZEN_RECIPE_V2, FROZEN_RECIPE_V2_SHA256
    from basemap.recipe.update import apply_arrival, update_rooms

    if (wave_dir / "outskirt_diag.json").exists() and (wave_dir / "layer.f32.npy").exists():
        print(f"[{wave_key}] Surgery sidecars already exist — replaying state from disk!", flush=True)
        state.replay_wave_dir(wave_dir)
        return json.loads((wave_dir / "outskirt_diag.json").read_text())

    wave_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()

    # Load arriving fp16 vectors
    if len(raw_dirs) == 1:
        X_arr = np.load(raw_dirs[0] / "vectors.f16.npy")
    else:
        X_arr = np.concatenate([np.load(rd / "vectors.f16.npy") for rd in raw_dirs], axis=0)
    n_arr = len(X_arr)
    K_prev = len(state.C_cur)
    step_idx = state.step_count + 1
    print(f"=== Surgery Wave [{wave_key}] (step {step_idx}): {n_arr:,} arriving works vs {K_prev:,} centroids ===", flush=True)

    # Exact Recipe v2 `apply_arrival` on RTX 5090
    res = apply_arrival(
        X_arr=X_arr,
        C_cur=state.C_cur,
        W_cur=state.W_cur,
        rad_cur=state.rad_cur,
        C15_t0=state.C15_t0,
        W15_t0=state.W15_t0,
        obs_cen=state.obs_cen,
        obs_rad=state.obs_rad,
        frozen=FROZEN_RECIPE_V2,
        cos1_p01=state.cos1_p01,
        seed=seed + step_idx,
        tag=wave_key,
        device="cuda",
        threads=16,
        rcen_t0=state.rcen_t0,
        rrad_t0=state.rrad_t0,
        rmass_t0=state.rmass_t0,
        prior_outskirt_islands=state.prior_outskirt_islands,
        c_mass_cur=state.c_mass_cur,
        median_cos1_t0=state.median_cos1_t0,
        c15_radii=state.c15_radii,
        c15_hub_r=state.c15_hub_r,
    )

    C_next = res["C_next"]
    W_next = res["W_next"]
    rad_next = res["rad_next"]
    I15_app = res["I15_app"]
    c0_arr = I15_app[:, 0].astype(np.int32)
    pos_arr = res["pos_arr"].astype(np.float32)
    k_nf_nov = int(res["k_nf_nov"])
    ov_pids = np.asarray(res["overload_parent_ids"], dtype=np.int32)
    k_ov = len(ov_pids)
    k_added = len(C_next) - K_prev

    # Exact cos1 of arriving works against their winning centroid
    dev = torch.device("cuda")
    cos1_arr = np.empty(n_arr, dtype=np.float32)
    for a in range(0, n_arr, 65536):
        b = min(n_arr, a + 65536)
        xa = torch.nn.functional.normalize(torch.from_numpy(np.ascontiguousarray(X_arr[a:b], np.float32)).to(dev), dim=1)
        ca = torch.nn.functional.normalize(torch.from_numpy(np.ascontiguousarray(C_next[c0_arr[a:b]], np.float32)).to(dev), dim=1)
        cos1_arr[a:b] = (xa * ca).sum(dim=1).cpu().numpy()
        del xa, ca
    torch.cuda.empty_cache()

    # Exact Recipe v2 `update_rooms` holding `rspaced_home` FIXED to frozen 2025-base!
    # Cap dwarf merges at 6x base median room radius so distant interior rooms never merge into 1-hex filaments.
    rm_frozen = {**FROZEN_RECIPE_V2, "new_room_balance_max_merge_dist_mult": 6.0}
    rm = update_rooms(
        W_next=W_next,
        c0_arr=c0_arr,
        K_prev=K_prev,
        c_mass_cur=state.c_mass_cur,
        node_room_cur=state.node_room_cur,
        rspaced_cur=state.rspaced_cur,
        rspaced_home=state.rspaced_home,
        frozen=rm_frozen,
        seed=seed,
        step=step_idx,
        device="cuda",
        pos_arr=pos_arr,
        overload_parent_ids=ov_pids,
    )

    # Re-offset cumulative `node_room_display` cleanly across sequential arrivals
    nrd_added = np.empty(k_added, dtype=np.int32)
    n_disp_next = state.n_rooms_display_cur
    if k_nf_nov > 0:
        u_d, inv_d = np.unique(rm["node_room_display"][K_prev:K_prev + k_nf_nov], return_inverse=True)
        nrd_added[:k_nf_nov] = state.n_rooms_display_cur + inv_d.astype(np.int32)
        n_disp_next = state.n_rooms_display_cur + len(u_d)
    if k_ov > 0:
        nrd_added[k_nf_nov:k_added] = state.node_room_display_cur[ov_pids]

    # Save strictly append-only sidecars!
    C_added = C_next[K_prev:].astype(np.float16) if k_added > 0 else np.zeros((0, 768), dtype=np.float16)
    W_added = W_next[K_prev:].astype(np.float32) if k_added > 0 else np.zeros((0, 2), dtype=np.float32)
    rad_added = rad_next[K_prev:].astype(np.float32) if k_added > 0 else np.zeros((0,), dtype=np.float32)
    nr_added = rm["node_room"][K_prev:].astype(np.int32) if k_added > 0 else np.zeros((0,), dtype=np.int32)

    np.save(wave_dir / "C_added.f16.npy", C_added)
    np.save(wave_dir / "W_added.f32.npy", W_added)
    np.save(wave_dir / "rad_added.f32.npy", rad_added)
    np.save(wave_dir / "overload_parent_ids.i32.npy", ov_pids)
    np.save(wave_dir / "cell.i32.npy", c0_arr)
    np.save(wave_dir / "cos1.f32.npy", cos1_arr)
    np.save(wave_dir / "layer.f32.npy", pos_arr)
    np.save(wave_dir / "node_room_added.i32.npy", nr_added)
    np.save(wave_dir / "node_room_display_added.i32.npy", nrd_added)
    np.savez(
        wave_dir / "rooms_state.npz",
        c_mass=rm["c_mass"].astype(np.int64),
        rmass=rm["rmass"],
        rcen=rm["rcen"],
        rrad=rm["rrad"],
        rspaced=rm["rspaced"],
        n_rooms=int(rm["n_rooms"]),
        n_rooms_display=int(n_disp_next),
    )
    serialize_islands(res["outskirt_islands"], wave_dir)

    # Emerging topic birth summary for outskirt works
    outskirt_mask = (c0_arr >= K_prev) & (c0_arr < K_prev + k_nf_nov)
    ov_mask = c0_arr >= (K_prev + k_nf_nov)
    emerging = extract_emerging_topics(raw_dirs, outskirt_mask)

    od_raw = res["outskirt_diag"] or {}
    # Make JSON-safe copy of outskirt_diag
    od_clean = json.loads(json.dumps(od_raw, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)))
    diag = {
        "wave": wave_key,
        "step": step_idx,
        "recipe_sha256": FROZEN_RECIPE_V2_SHA256,
        "n_works": int(n_arr),
        "centroids_before": int(K_prev),
        "centroids_after": int(len(C_next)),
        "centroids_added": int(k_added),
        "k_nf_novel": int(k_nf_nov),
        "k_nf_overload": int(k_ov),
        "k_nc": int(res["meta"]["k_nc"]),
        "n_new_rooms": int(rm["new_rooms"][1] - rm["new_rooms"][0]),
        "n_new_display_rooms": int(n_disp_next - state.n_rooms_display_cur),
        "docked_works": int((c0_arr < K_prev).sum()),
        "docked_pct": round(100.0 * float((c0_arr < K_prev).mean()), 3),
        "outskirt_works": int(outskirt_mask.sum()),
        "outskirt_pct": round(100.0 * float(outskirt_mask.mean()), 3),
        "overload_works": int(ov_mask.sum()),
        "overload_pct": round(100.0 * float(ov_mask.mean()), 3),
        "median_cos1": round(float(np.median(cos1_arr)), 5),
        "placement_mode": str(od_clean.get("placement_mode", "docked_only")),
        "far_ratio_d15_over_d_int": od_clean.get("far_ratio_d15_over_d_int"),
        "outskirt_diag": od_clean,
        "emerging": emerging,
        "meta": res["meta"],
        "timings": res["timings"],
        "wall_seconds": round(time.monotonic() - t0, 2),
        "sidecar_bytes": int(sum(p.stat().st_size for p in wave_dir.iterdir() if p.is_file())),
    }
    (wave_dir / "outskirt_diag.json").write_text(json.dumps(diag, indent=2))

    # Advance live in-memory state
    state.C_cur = C_next
    state.W_cur = W_next
    state.rad_cur = rad_next
    state.c_mass_cur = rm["c_mass"].astype(np.int64)
    state.node_room_cur = rm["node_room"].astype(np.int32)
    state.node_room_display_cur = np.concatenate([state.node_room_display_cur, nrd_added], axis=0) if k_added > 0 else state.node_room_display_cur
    state.n_rooms_cur = int(rm["n_rooms"])
    state.n_rooms_display_cur = int(n_disp_next)
    state.rspaced_cur = rm["rspaced"].astype(np.float64)
    state.obs_cen = rm["rcen"].astype(np.float64)
    state.obs_rad = rm["rrad"].astype(np.float64)
    state.prior_outskirt_islands = res["outskirt_islands"]
    state.step_count = step_idx

    print(
        f"  [{wave_key}] DONE in {diag['wall_seconds']:.1f}s | +{k_added} centroids ({k_nf_nov} nov, {k_ov} ov) | "
        f"docked={diag['docked_pct']:.1f}%, outskirt={diag['outskirt_pct']:.1f}% | mode={diag['placement_mode']} | "
        f"sidecar={diag['sidecar_bytes']/1e6:.1f} MB | top_topics={[x[0] for x in emerging['top_topics'][:3]]}",
        flush=True,
    )
    return diag


def _read_titles_for_rows(raw_dirs: list[Path], row_indices: list[int], offs: list[int]) -> list[str]:
    out = []
    # Group by raw_dir
    for r in row_indices:
        # binary search dir
        di = int(np.searchsorted(offs[1:], r, side="right"))
        loc = r - offs[di]
        t_off = np.fromfile(raw_dirs[di] / "titles.off", dtype=np.int64, count=2, offset=loc * 8)
        with open(raw_dirs[di] / "titles.bin", "rb") as f:
            f.seek(int(t_off[0]))
            out.append(f.read(int(t_off[1] - t_off[0])).decode("utf-8", "replace"))
    return out


def build_snapshot_bundle(
    bundle_name: str,
    title: str,
    waves_spec: list[dict[str, Any]],
    prev_bundle_dir: Path,
    workers: int = 16,
) -> dict[str, Any]:
    """Build & hard-verify a playable hexmap bundle for any cumulative sequence of 2026 waves on top of `2025-base`.

    `waves_spec`: list of dicts:
      - `key`: e.g. "2026-01" or "2026-single-jan-nov"
      - `name`: human label, e.g. "OpenAlex 2026-01"
      - `wave_dir`: Path to append-only surgery sidecars
      - `raw_dirs`: list[Path] of raw_months dirs belonging to this collection
      - `colour`: hex colour
    """
    from hexmap import bake as BK
    from hexmap import hexlib as H
    from hexmap import info as INF
    from hexmap import layout as LY
    from hexmap import text as TX
    from hexmap import verify as V
    from hexmap import writer as WR
    from hexmap.adapters import Records
    from hexmap.config import load as load_config
    from hexmap.verify_baked import pair as pair_far
    from hexmap.verify_baked import verify_baked
    from phase1_build_base import build_openalex_columnar_facets

    bdir = BUNDLES_DIR / bundle_name
    work_dir = HEXWORK / bundle_name
    if (bdir / "manifest.json").exists() and (work_dir / "verify.json").exists():
        print(f"[bundle:{bundle_name}] Already built & verified — skipping!", flush=True)
        return json.loads((work_dir / "verify.json").read_text())

    t0 = time.monotonic()
    bdir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    base_bdir = BUNDLES_DIR / "2025-base"
    cfg = load_config(CONFIG)

    print(f"=== Building Playable Snapshot Bundle: {bundle_name} ({len(waves_spec)} 2026 wave(s)) ===", flush=True)

    # 1. Load frozen base layout + base metadata
    B = dict(np.load(HEXWORK / "base" / "layout.npz"))
    K0 = len(B["cell_of_cent"])
    nb = len(B["cq"])
    K_b = int(B["ccl"].max()) + 1
    nf_b = int(B["fam"].max()) + 1
    S = float(B["S"])

    # Collect cumulative new centroids & masses across waves_spec
    W_new_parts = []
    disp_parts = []
    coll_of_cent_parts = []
    island: dict[int, int] = {}
    for wi, ws in enumerate(waves_spec, start=1):
        wd = ws["wave_dir"]
        diag = json.loads((wd / "outskirt_diag.json").read_text())
        W_add = np.load(wd / "W_added.f32.npy").astype(np.float64)
        nrd_add = np.load(wd / "node_room_display_added.i32.npy").astype(np.int32)
        if len(W_add) > 0:
            W_new_parts.append(W_add)
            disp_parts.append(nrd_add)
            coll_of_cent_parts.append(np.full(len(W_add), wi, dtype=np.int64))
            if str(diag.get("placement_mode", "")).startswith("outskirt"):
                island[wi] = nf_b + len(island)

    # Cumulative mass on new centroids from the final wave's rooms_state.npz
    last_rs = np.load(waves_spec[-1]["wave_dir"] / "rooms_state.npz")
    c_mass_tot = last_rs["c_mass"].astype(np.int64)
    K_tot = len(c_mass_tot)
    K_new = K_tot - K0

    if K_new > 0:
        W_new = np.concatenate(W_new_parts, axis=0)
        disp_new = np.concatenate(disp_parts, axis=0)
        coll_of_cent = np.concatenate(coll_of_cent_parts, axis=0)
        mass_new = c_mass_tot[K0:].astype(np.int64)
        assert len(W_new) == K_new == len(disp_new) == len(mass_new), (len(W_new), K_new)
        u_cl, ncl_new = np.unique(disp_new, return_inverse=True)
        Kn = len(u_cl)
        coll_of_new = np.zeros(Kn, dtype=np.int64)
        np.maximum.at(coll_of_new, ncl_new, coll_of_cent)
        base_d = dict(
            cq=B["cq"], cr=B["cr"], ccl=B["ccl"], fam=B["fam"],
            pre_q=B["pre_q"], pre_r=B["pre_r"], base_mean=B["base_mean"], f=float(B["f"]),
        )
        U = LY.update_layout(base_d, W_new, mass_new, ncl_new, coll_of_new, island, S, workers=workers)
    else:
        U = dict(
            cq=B["cq"].copy(), cr=B["cr"].copy(), ccl=B["ccl"].copy(), fam=B["fam"].copy(),
            cell_of_new=np.zeros(0, dtype=np.int64), n_cells_base=nb, K_b=K_b,
        )
        coll_of_new = np.zeros(0, dtype=np.int64)

    cq, cr, ccl, fam = U["cq"], U["cr"], U["ccl"], U["fam"]
    nc = len(cq)
    n_new_cells = nc - nb
    K = int(ccl.max()) + 1
    nf = int(fam.max()) + 1
    chk_t = H.territory_checks(cq, cr, ccl)
    assert chk_t["adjacent_cell_pairs_of_different_clusters"] == 0 and chk_t["clusters_not_one_patch"] == 0, chk_t
    np.savez(work_dir / "layout.npz", **U)

    # 2. Map every row (base + all waves) -> hex cell, local ref, coll id, and 2D pos
    coc_b = B["cell_of_cent"].astype(np.int32).copy()
    dead = np.flatnonzero(coc_b < 0)
    if len(dead):
        Wb = np.load(BASE_DIR / "world.npz")["W"][:, :2]
        for d in dead:
            cand = np.flatnonzero((B["node_cl"] == B["node_cl"][d]) & (B["cell_of_cent"] >= 0))
            coc_b[d] = B["cell_of_cent"][cand[np.argmin(((Wb[cand] - Wb[d]) ** 2).sum(1))]]
    con = U["cell_of_new"].astype(np.int32)
    coc_all = np.concatenate([coc_b, con], axis=0)

    cell_base = np.load(BASE_DIR / "cell.i32.npy", mmap_mode="r")
    pos_base = np.load(BASE_DIR / "layer.f32.npy", mmap_mode="r")
    N_base = len(cell_base)

    wave_cells = [np.load(ws["wave_dir"] / "cell.i32.npy") for ws in waves_spec]
    wave_pos = [np.load(ws["wave_dir"] / "layer.f32.npy") for ws in waves_spec]
    counts = [N_base] + [len(wc) for wc in wave_cells]
    N_tot = sum(counts)

    row_cell = np.empty(N_tot, dtype=np.int32)
    for a in range(0, N_base, 1 << 24):
        b = min(N_base, a + (1 << 24))
        row_cell[a:b] = coc_b[np.asarray(cell_base[a:b], dtype=np.int32)]
    off = N_base
    for wc in wave_cells:
        rc_w = coc_all[wc]
        row_cell[off:off + len(wc)] = rc_w
        off += len(wc)
    assert (row_cell >= 0).all()

    pos_all = np.empty((N_tot, 2), dtype=np.float32)
    for a in range(0, N_base, 1 << 24):
        b = min(N_base, a + (1 << 24))
        pos_all[a:b] = pos_base[a:b, :2]
    off = N_base
    for wp in wave_pos:
        pos_all[off:off + len(wp)] = wp[:, :2]
        off += len(wp)

    coll_arr = np.repeat(np.arange(len(counts), dtype=np.uint8), counts)
    ref_arr = np.concatenate([np.arange(k, dtype=np.uint32) for k in counts])
    has_arr = np.ones(N_tot, dtype=bool)

    # 3. Member order (base members FIRST in exact order -> guarantees base_vs_update = 0 diffs!)
    order, starts = WR.member_order(row_cell, nc, pos_all, n_base=N_base, has=has_arr)
    cs_start = np.r_[0, np.cumsum(np.bincount(ccl, minlength=K))]
    reps = WR.cluster_reps(order, starts, cs_start, has_arr, ref_arr)

    # Per-cluster collection mix
    M_mix = np.zeros((K, len(counts)), dtype=np.int64)
    ccl32 = ccl.astype(np.int32)
    for a in range(0, N_tot, 1 << 24):
        b = min(N_tot, a + (1 << 24))
        np.add.at(M_mix, (ccl32[row_cell[a:b]], coll_arr[a:b].astype(np.int32)), 1)

    coll_keys = ["openalex_base"] + [ws["key"] for ws in waves_spec]
    mix = [{coll_keys[j]: int(M_mix[k, j]) for j in range(len(counts)) if M_mix[k, j]} for k in range(K)]

    # 4. Incremental Text, Districts, Cluster & Family Names (base copied verbatim; new cells from 2026 topics/titles!)
    b_tw = HEXWORK / "base" / "text"
    b_texts = (b_tw / "celltext.txt").read_text().split("\n")
    b_cd = np.load(b_tw / "cell_district.i32.npy").astype(np.int32)
    b_D = json.loads((b_tw / "districts.json").read_text())
    b_nm = json.loads((HEXWORK / "base" / "names.json").read_text())

    # Open record readers for all waves (single merged or per-wave)
    wave_recs: list[list[tuple[int, int, Path, np.ndarray]]] = []
    for ws in waves_spec:
        segs = []
        o = 0
        for rd in ws["raw_dirs"]:
            ro = np.fromfile(rd / "records.off", dtype=np.int64)
            n_r = len(ro) - 1
            segs.append((o, o + n_r, rd, ro))
            o += n_r
        wave_recs.append(segs)

    def _read_wave_rec(wi: int, loc_row: int) -> dict[str, Any]:
        for lo, hi, rd, ro in wave_recs[wi - 1]:
            if lo <= loc_row < hi:
                lr = loc_row - lo
                with open(rd / "records.rec", "rb") as f:
                    f.seek(int(ro[lr]))
                    return json.loads(f.read(int(ro[lr + 1] - ro[lr])).decode("utf-8", "replace"))
        return {}

    new_texts = [""] * n_new_cells
    new_cell_topics: list[Counter] = [Counter() for _ in range(n_new_cells)]
    new_cell_fields: list[Counter] = [Counter() for _ in range(n_new_cells)]
    for ci_loc in range(n_new_cells):
        c_glob = nb + ci_loc
        s0, s1 = int(starts[c_glob]), int(starts[c_glob + 1])
        m_rows = order[s0:min(s1, s0 + 24)]
        t_terms: Counter = Counter()
        for r_g in m_rows.tolist():
            ci_c = int(coll_arr[r_g])
            if ci_c == 0:
                continue
            d = _read_wave_rec(ci_c, int(ref_arr[r_g]))
            if d.get("tp"):
                new_cell_topics[ci_loc][d["tp"]] += 1
            if d.get("f"):
                new_cell_fields[ci_loc][d["f"]] += 1
            if d.get("t"):
                for k_t, surf in TX.terms_of(d["t"]).items():
                    t_terms[surf] += 1
        if new_cell_topics[ci_loc]:
            lbl = new_cell_topics[ci_loc].most_common(1)[0][0]
        elif t_terms:
            lbl = " / ".join(w for w, _ in t_terms.most_common(2))
        elif new_cell_fields[ci_loc]:
            lbl = new_cell_fields[ci_loc].most_common(1)[0][0]
        else:
            lbl = "2026 Emerging Research"
        new_texts[ci_loc] = lbl.replace("\n", " ").strip()[:44]

    # New cluster names & new districts
    cl_names = list(b_nm["clusters"])
    cl_how = list(b_nm["how"])
    cl_extra = list(b_nm["extra"])
    seen_cl = Counter(cl_names)
    new_D = list(b_D)
    new_cd = np.zeros(n_new_cells, dtype=np.int32)
    nd_b = len(b_D)
    xy_new = H.hex_center(cq[nb:], cr[nb:]) if n_new_cells > 0 else np.zeros((0, 2))
    cnt_all = np.diff(starts)

    for k_new in range(K_b, K):
        c_m = np.flatnonzero(ccl[nb:] == k_new)
        t_c: Counter = Counter()
        f_c: Counter = Counter()
        for ci_loc in c_m.tolist():
            t_c.update(new_cell_topics[ci_loc])
            f_c.update(new_cell_fields[ci_loc])
        wi_src = int(coll_of_new[k_new - K_b]) if (k_new - K_b) < len(coll_of_new) else len(waves_spec)
        w_tag = waves_spec[max(0, wi_src - 1)]["key"]
        core_nm = t_c.most_common(1)[0][0] if t_c else (f_c.most_common(1)[0][0] if f_c else "Emerging Topic")
        nm_cand = f"{core_nm} ({w_tag})"
        seen_cl[nm_cand] += 1
        if seen_cl[nm_cand] > 1:
            nm_cand = f"{nm_cand} #{seen_cl[nm_cand]}"
        cl_names.append(nm_cand)
        cl_how.append("topics")
        cl_extra.append({})
        # One district per new cluster
        d_id = nd_b + (k_new - K_b)
        if len(c_m):
            new_cd[c_m] = d_id
            w_m = cnt_all[nb + c_m].astype(np.float64)
            cen_d = (xy_new[c_m] * w_m[:, None]).sum(0) / max(w_m.sum(), 1.0)
            best_c = int(nb + c_m[np.argmin(((xy_new[c_m] - cen_d) ** 2).sum(1))])
            new_D.append(dict(id=d_id, name=core_nm[:44], how="topics", n=int(w_m.sum()), n_cells=int(len(c_m)), cell=best_c))

    # Family names (base + any new outskirt island families)
    fam_names = list(b_nm["families"])
    fam_how = list(b_nm["family_how"])
    inv_isl = {v: k for k, v in island.items()}
    for f_i in range(nf_b, nf):
        wi_src = inv_isl.get(f_i, len(waves_spec))
        w_tag = waves_spec[max(0, wi_src - 1)]["key"]
        fam_names.append(f"2026 Outskirts ({w_tag})")
        fam_how.append("topics")

    tw = work_dir / "text"
    tw.mkdir(parents=True, exist_ok=True)
    all_texts = b_texts + new_texts
    all_cd = np.concatenate([b_cd, new_cd], axis=0) if n_new_cells > 0 else b_cd
    (tw / "celltext.txt").write_text("\n".join(all_texts))
    np.save(tw / "cell_district.i32.npy", all_cd.astype(np.int32))
    (tw / "districts.json").write_text(json.dumps(new_D, ensure_ascii=False))
    (work_dir / "names.json").write_text(json.dumps(dict(
        clusters=cl_names, how=cl_how, extra=cl_extra, families=fam_names, family_how=fam_how,
    ), indent=1, ensure_ascii=False))

    # 5. Write bundle (`write_bundle` reusing exact base `rep_from`!)
    br = np.fromfile(base_bdir / "cells.bin", WR.REC)
    rep_from = (len(br), br["rep_ref"], np.c_[br["cr"], br["cg"], br["cb"]], br["packing"])

    cl_in = []
    for k in range(K):
        e = dict(cl_extra[k]); e.setdefault("name_overlap", 1.0); e["name_how"] = cl_how[k]
        cl_in.append(dict(name=cl_names[k], state="base" if k < K_b else "new", rep=reps[k], **e))
    cl_rec = WR.cluster_records(cl_in, ccl, cq, cr, cs_start, fam, M_mix.sum(1), K, mix)
    fams_rec = WR.family_records(fam, fam_names, cl_rec, cq, cr, ccl, nf)

    # Collections table
    base_coll_meta = json.loads((base_bdir / "manifest.json").read_text())["collections"][0]
    colls_tbl = [dict(base_coll_meta, id=0, n=int(counts[0]))]
    for wi, ws in enumerate(waves_spec, start=1):
        wd = ws["wave_dir"]
        diag = json.loads((wd / "outskirt_diag.json").read_text())
        pl = str(diag.get("placement_mode", ""))
        placement = "island" if pl == "outskirt_new_island" else ("beside an earlier island" if pl == "outskirt_paired" else "docked")
        colls_tbl.append(dict(
            id=wi, key=ws["key"], name=ws["name"], n=int(counts[wi]),
            kind="far" if placement != "docked" else "near",
            colour=ws.get("colour", MONTH_COLOURS.get(ws["key"], "#f4976c")),
            licence="CC0 (OpenAlex data)", licence_status="clear", commercial_ok=True,
            credit="OpenAlex API & maximerivest/openalex-denseon-embeddings",
            placement=placement,
        ))

    WR.write_bundle(
        bdir, bundle_name, cq, cr, ccl, order, starts,
        pos_all,
        ref_arr, coll_arr, has_arr, colls_tbl, cl_rec, fams_rec, [],
        scores={"waves": [ws["key"] for ws in waves_spec]},
        built={"command": f"phase2_surgeries.py {bundle_name}", "S": S},
        readme=f"OpenAlex live surgery snapshot {bundle_name}: <=2025 frozen base + {', '.join(ws['key'] for ws in waves_spec)}.",
        workers=workers, base_rows=N_base, rep_from=rep_from, title=title,
        members_shard_bytes=128 * (1 << 20),
        text={"noun": ["work", "works"], "ramp": "ember"},
        extra={"names_note": "Base <=2025 regions keep DeepSeek V4 Flash names; 2026 emerging clusters named from OpenAlex topics."},
    )
    del pos_all

    # 6. Bake geometry + text!
    BK.bake(bdir, workers=workers)
    _bake_text_direct(bdir, all_texts, all_cd, new_D)

    # 7. Chained `baked/info/` reuse against `prev_bundle_dir`!
    man = json.loads((bdir / "manifest.json").read_text())
    base_fields = cfg.base().get("fields", [])
    info_coll = {
        "openalex_base": dict(
            name="OpenAlex <= 2025 base", licence="CC0 (OpenAlex data)", licence_status="clear",
            commercial_ok=True, credit="OpenAlex & Maxime Rivest", fields=base_fields,
        )
    }
    rec_readers = [Records({"kind": "records", "rec": str(BASE_DIR / "records.rec"), "off": str(BASE_DIR / "records.off")})]
    for ws in waves_spec:
        info_coll[ws["key"]] = dict(
            name=ws["name"], licence="CC0 (OpenAlex data)", licence_status="clear",
            commercial_ok=True, credit="OpenAlex Live 2026", fields=base_fields,
        )
        rec_readers.append(_MultiRecords(ws["raw_dirs"]))

    prev_M = WR.Members(prev_bundle_dir)
    cur_M = WR.Members(bdir, man)
    n_prev = len(prev_M.idx) - 1
    same_mask = (np.diff(cur_M.idx)[:n_prev] == np.diff(prev_M.idx))
    # CRITICAL: Only base cells [0..nb) keep fixed cell indices across cumulative update_layout calls;
    # new cells [nb..n_prev) can reorder as new clusters are added, so always repack new cells (~0.2s)!
    if n_prev > nb:
        same_mask[nb:] = False
    n_reused = int(same_mask.sum())
    print(f"  chained baked/info/ reuse vs {prev_bundle_dir.name}: {n_reused:,}/{nc:,} cells reused ({100.0*n_reused/nc:.1f}%)", flush=True)
    INF.write_info(cfg, bdir, man, lambda refs, c: refs.astype(np.int64), rec_readers, info_coll,
                   reuse=(prev_bundle_dir, n_prev, same_mask), workers=workers)

    # 8. Multi-wave `baked/ids/` (40-bit OpenAlex work IDs for clickable OpenAlex + SMR links!)
    _write_multi_wave_ids(bdir, waves_spec, cfg.base().get("ids")["links"])

    # 9. Vectorized columnar NumPy facets (`year`, `field`, `joint-1`) across base + all 2026 waves!
    base_vocab = json.loads((BASE_DIR / "field_vocab.json").read_text())
    v_to_id = {v: i for i, v in enumerate(base_vocab)}
    facet_waves = [{
        "cell_mm": cell_base, "coc": coc_b,
        "years": np.load(BASE_DIR / "years.i16.npy"),
        "fields": np.load(BASE_DIR / "fields.u8.npy"),
        "vocab": base_vocab,
    }]
    for ws, wc in zip(waves_spec, wave_cells):
        ys = np.concatenate([np.load(rd / "years.i16.npy") for rd in ws["raw_dirs"]])
        f_parts = []
        for rd in ws["raw_dirs"]:
            f_strs = json.loads((rd / "fields.json").read_text())
            f_parts.append(np.array([v_to_id.get(s, 255) for s in f_strs], dtype=np.uint8))
        fs = np.concatenate(f_parts)
        facet_waves.append({"cell_mm": wc, "coc": coc_all, "years": ys, "fields": fs, "vocab": base_vocab})
    build_openalex_columnar_facets(bdir, nc, facet_waves, collections_keys=coll_keys)

    # 10. Hard Verification Gate!
    rep: dict[str, Any] = {}
    rep["baked"] = verify_baked(bdir, work_dir / "render")
    rep["baked"]["pair"] = pair_far(base_bdir, bdir)
    c_arr = np.fromfile(bdir / "cells.bin", WR.REC)
    rep["territory"] = H.territory_checks(c_arr["q"], c_arr["r"], c_arr["cluster"])
    rep["files_over_256MiB"] = V.big_files(bdir)
    rep["base_vs_update"] = V.base_unchanged(base_bdir, bdir)
    rep["info"] = _verify_multi_info(bdir, rec_readers, coll_keys, n=25)
    rep["seconds"] = round(time.monotonic() - t0, 1)
    (work_dir / "verify.json").write_text(json.dumps(rep, indent=1, default=str))

    # Assert EVERY hard invariant!
    assert rep["territory"]["adjacent_cell_pairs_of_different_clusters"] == 0
    assert rep["territory"]["clusters_not_one_patch"] == 0
    assert len(rep["files_over_256MiB"]) == 0
    bvu = rep["base_vs_update"]
    for f in ("q", "r", "cluster", "rep_ref", "cr", "cg", "cb", "packing"):
        assert bvu[f"base_cells_changed_{f}"] == 0, bvu
    assert bvu["base_members_not_first_in_order"] == 0, bvu
    assert bvu["new_cells_touching_or_on_base_cells"] == 0, bvu
    for k_c, iv in rep["info"].items():
        assert iv["match"] == iv["checked"], (k_c, iv)

    print(
        f"  [bundle:{bundle_name}] VERIFIED PASS in {rep['seconds']:.1f}s | cells={nc:,} (+{n_new_cells:,}) | "
        f"base_changed=0 | info=100% ({len(rep['info'])} colls)",
        flush=True,
    )
    return rep


class _MultiRecords:
    """Records adapter over one or more `raw_months/YYYY-MM/` directories."""

    def __init__(self, raw_dirs: list[Path]):
        self.segs = []
        o = 0
        for rd in raw_dirs:
            ro = np.fromfile(rd / "records.off", dtype=np.int64)
            n = len(ro) - 1
            self.segs.append((o, o + n, str(rd / "records.rec"), ro))
            o += n

    def get(self, rows) -> list[bytes]:
        rows_list = rows.tolist() if hasattr(rows, "tolist") else list(rows)
        out = [b"{}"] * len(rows_list)
        # Group indices by segment
        by_seg: dict[int, list[tuple[int, int]]] = {}
        for idx, r in enumerate(rows_list):
            for si, (lo, hi, _, _) in enumerate(self.segs):
                if lo <= r < hi:
                    by_seg.setdefault(si, []).append((idx, r - lo))
                    break
        for si, pairs in by_seg.items():
            _, _, rec_p, ro = self.segs[si]
            with open(rec_p, "rb") as f:
                for idx, lr in pairs:
                    f.seek(int(ro[lr]))
                    out[idx] = f.read(int(ro[lr + 1] - ro[lr]))
        return out


def _bake_text_direct(bdir: Path, texts: list[str], cell_district: np.ndarray, districts: list[dict]) -> None:
    from hexmap import hexlib as H
    from hexmap import text as TX
    from hexmap.bake import gz_members, index_bundle, wgz

    t0 = time.monotonic()
    out = bdir / "baked"
    c = np.fromfile(bdir / "cells.bin", np.dtype([("q", "<i2"), ("r", "<i2"), ("rest", "V16")]))
    xy = H.hex_center(c["q"], c["r"])
    labs, stats = TX.place_districts(districts, xy)
    wgz(
        out / "districts.json",
        json.dumps(
            dict(version=TX.VERSION, z=[round(TX.Z_DISTRICT, 4), round(TX.Z_CELL, 4)],
                 font=TX.DISTRICT_FONT, margin_px=TX.MARGIN, stats=stats, districts=labs),
            ensure_ascii=False, separators=(",", ":"),
        ).encode(),
    )
    blocks = json.loads((out / "blocks.json").read_text())["blocks"]
    idx = np.frombuffer((out / "cells.blk.idx").read_bytes(), "<u4")
    parts = []
    for b in blocks:
        ids = idx[b["idx"][0] // 4:(b["idx"][0] + b["idx"][1]) // 4].tolist()
        parts.append(json.dumps(
            dict(t=[texts[i] for i in ids], d=[int(cell_district[i]) for i in ids], m=[0] * len(ids)),
            ensure_ascii=False, separators=(",", ":"),
        ).encode())
    blob, ranges = gz_members(parts)
    (out / "celltext.gzm").write_bytes(blob)
    rec = dict(
        version=TX.VERSION, districts="baked/districts.json",
        z_district=round(TX.Z_DISTRICT, 4), z_cell=round(TX.Z_CELL, 4),
        celltext=dict(file="baked/celltext.gzm", blocks=ranges, member="gzip of UTF-8 JSON {t, d, m}"),
        cells_by_model=0, district_stats=stats,
        bytes=int(len(blob) + (out / "districts.json").stat().st_size), seconds=round(time.monotonic() - t0, 1),
    )
    wgz(out / "text.json", json.dumps(rec, separators=(",", ":")).encode())
    man = json.loads((bdir / "manifest.json").read_text())
    man["baked"]["text"] = {k: v for k, v in rec.items() if k != "celltext"} | {"index": "baked/text.json"}
    (bdir / "manifest.json").write_text(json.dumps(man, indent=1))
    index_bundle(bdir)


def _write_multi_wave_ids(bdir: Path, waves_spec: list[dict[str, Any]], links: list[dict]) -> None:
    from hexmap.bake import index_bundle
    from hexmap.writer import Members

    man = json.loads((bdir / "manifest.json").read_text())
    M = Members(bdir, man)
    n = M.n
    ids_per_coll = [np.load(BASE_DIR / "work_ids.u64.npy", mmap_mode="r")]
    for ws in waves_spec:
        ids_per_coll.append(np.concatenate([np.load(rd / "work_ids.u64.npy") for rd in ws["raw_dirs"]]))

    out = bdir / "baked" / "ids"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("s*.bin"):
        f.unlink()
    per = (192 * (1 << 20)) // 5
    shards = []
    buf = []
    held = 0
    mem_dt = np.dtype([("ref", "<u4"), ("coll", "<u1"), ("rest", "V3")])

    def flush(final: bool = False) -> None:
        nonlocal buf, held
        while held >= per or (final and held):
            b_arr = np.concatenate(buf) if len(buf) > 1 else buf[0]
            part, rest = b_arr[:per], b_arr[per:]
            fp = out / f"s{len(shards)}.bin"
            fp.write_bytes(part.tobytes())
            shards.append(dict(file=f"baked/ids/{fp.name}", bytes=int(part.size), records=int(part.size // 5)))
            buf = [rest] if len(rest) else []
            held = len(rest)

    for a in range(0, n, 1 << 24):
        b = min(n, a + (1 << 24))
        sl = np.frombuffer(M.bytes(a * 8, b * 8), mem_dt)
        ref = sl["ref"].astype(np.int64)
        col = sl["coll"].astype(np.int32)
        w = np.empty(len(ref), dtype=np.uint64)
        for ci in np.unique(col).tolist():
            m = col == ci
            w[m] = ids_per_coll[ci][ref[m]]
        raw8 = w.astype("<u8").view(np.uint8).reshape(-1, 8)[:, :5].copy()
        buf.append(raw8)
        held += len(raw8)
        flush(False)
    flush(True)
    man["baked"]["ids"] = dict(record_bytes=5, shards=shards, links=links)
    (bdir / "manifest.json").write_text(json.dumps(man, indent=1))
    (bdir / "manifest.json.gz").write_bytes(gzip.compress((bdir / "manifest.json").read_bytes(), 9, mtime=0))
    index_bundle(bdir)


def _verify_multi_info(bdir: Path, rec_readers: list, coll_keys: list[str], n: int = 25) -> dict[str, Any]:
    from hexmap.info import read_back
    from hexmap.verify import _members_old

    man = json.loads((bdir / "manifest.json").read_text())
    idx, mem = _members_old(bdir)
    cell = np.repeat(np.arange(len(idx) - 1), np.diff(idx))
    rng = np.random.default_rng(7)
    res = {}
    for ci, (ck, R) in enumerate(zip(coll_keys, rec_readers)):
        cand = np.flatnonzero(mem["coll"] == ci)
        if not len(cand):
            res[ck] = dict(checked=0, match=0)
            continue
        picks = rng.choice(cand, min(n, len(cand)), replace=False)
        rows = mem["ref"][picks].astype(np.int64)
        ok = 0
        bad = []
        for mbr, row in zip(picks.tolist(), rows.tolist()):
            got = read_back(bdir, man, int(cell[mbr]), int(mbr - idx[cell[mbr]]))
            exp = json.loads(R.get([row])[0])
            ok += int(got == exp)
            if got != exp and len(bad) < 2:
                bad.append(dict(member=mbr, got=got, expected=exp))
        res[ck] = dict(checked=int(len(picks)), match=int(ok), mismatches=bad)
    return res


def run_single_jan_nov(months: list[str]) -> None:
    """Phase 2A: Single Jan-Nov 2026 wave (~3.55M works) against frozen 2025-base."""
    state = SurgeryState()
    raw_dirs = [RAW_MONTHS / m for m in months]
    diag = run_surgery_wave(state, "2026-single-jan-nov", raw_dirs, SINGLE_DIR, seed=202600)
    ws = [{
        "key": "2026-single-jan-nov",
        "name": "OpenAlex 2026 Jan-Nov (single wave)",
        "wave_dir": SINGLE_DIR,
        "raw_dirs": raw_dirs,
        "colour": MONTH_COLOURS["2026-single-jan-nov"],
    }]
    build_snapshot_bundle(
        bundle_name="2026-single-jan-nov",
        title="OpenAlex <= 2025 + Jan-Nov 2026 (Single Surgery)",
        waves_spec=ws,
        prev_bundle_dir=BUNDLES_DIR / "2025-base",
        workers=16,
    )
    print(f"PHASE 2A (Single Jan-Nov 2026) COMPLETE! diag={diag['docked_pct']}% docked, {diag['outskirt_pct']}% outskirt", flush=True)


def run_monthly_sequence(months: list[str]) -> None:
    """Phase 2B & 2C: 11 sequential append-only monthly surgeries + 11 playable verified bundles!"""
    state = SurgeryState()
    ledger_p = LIVE_ROOT / "monthly-ledger.jsonl"
    existing_ledger_months: set[str] = set()
    if ledger_p.exists():
        for ln in ledger_p.read_text().splitlines():
            if ln.strip():
                try:
                    existing_ledger_months.add(json.loads(ln)["month"])
                except Exception:
                    pass

    waves_so_far: list[dict[str, Any]] = []
    prev_bdir = BUNDLES_DIR / "2025-base"
    monthly_diags = []

    for m in months:
        wd = WAVES_DIR / m
        rd = RAW_MONTHS / m
        diag = run_surgery_wave(state, m, [rd], wd, seed=202600)
        monthly_diags.append(diag)

        waves_so_far.append({
            "key": m,
            "name": f"OpenAlex {m}",
            "wave_dir": wd,
            "raw_dirs": [rd],
            "colour": MONTH_COLOURS.get(m, "#f4976c"),
        })
        rep = build_snapshot_bundle(
            bundle_name=m,
            title=f"OpenAlex Live — through {m}",
            waves_spec=list(waves_so_far),
            prev_bundle_dir=prev_bdir,
            workers=16,
        )
        prev_bdir = BUNDLES_DIR / m

        # Update state.json & append to monthly-ledger.jsonl
        st_obj = {
            "base_bundle": "2025-base",
            "last_completed_month": m,
            "completed_months": [w["key"] for w in waves_so_far],
            "total_centroids": int(state.C_cur.shape[0]),
            "total_works": int(state.c_mass_cur.sum()),
            "n_rooms": int(state.n_rooms_cur),
            "n_rooms_display": int(state.n_rooms_display_cur),
            "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        (LIVE_ROOT / "state.json").write_text(json.dumps(st_obj, indent=2))
        if m not in existing_ledger_months:
            entry = {
                "month": m,
                "ts_utc": st_obj["updated_utc"],
                "n_works": diag["n_works"],
                "total_works": st_obj["total_works"],
                "centroids_added": diag["centroids_added"],
                "k_nf_novel": diag["k_nf_novel"],
                "k_nf_overload": diag["k_nf_overload"],
                "docked_pct": diag["docked_pct"],
                "outskirt_pct": diag["outskirt_pct"],
                "placement_mode": diag["placement_mode"],
                "far_ratio": diag["far_ratio_d15_over_d_int"],
                "sidecar_mb": round(diag["sidecar_bytes"] / 1e6, 2),
                "surgery_s": diag["wall_seconds"],
                "bundle_s": rep["seconds"],
                "top_topics": [x[0] for x in diag["emerging"]["top_topics"][:5]],
                "verified": True,
            }
            with open(ledger_p, "a") as lf:
                lf.write(json.dumps(entry) + "\n")
            existing_ledger_months.add(m)

    # Atomic `latest` symlink -> last completed month
    lat = BUNDLES_DIR / "latest"
    tmp_lat = BUNDLES_DIR / ".latest.tmp"
    tmp_lat.unlink(missing_ok=True)
    tmp_lat.symlink_to(months[-1])
    os.replace(tmp_lat, lat)

    print(f"PHASE 2B/2C COMPLETE! All {len(months)} monthly waves & verified bundles built! latest -> {months[-1]}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["single", "monthly", "both"], default="both")
    ap.add_argument("--months", default="2026-01,2026-02,2026-03,2026-04,2026-05,2026-06,2026-07,2026-08,2026-09,2026-10,2026-11")
    args = ap.parse_args()
    months = [m.strip() for m in args.months.split(",") if m.strip()]
    if args.mode in ("single", "both"):
        run_single_jan_nov(months)
    if args.mode in ("monthly", "both"):
        run_monthly_sequence(months)


if __name__ == "__main__":
    main()
