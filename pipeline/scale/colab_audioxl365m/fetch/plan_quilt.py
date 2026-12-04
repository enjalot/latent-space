"""Build the K=6 district quilt candidate queue (tier-first, spread-aware, with per-tier backups)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from store import BUILD_ROOT, FETCH_ROOT, SP_ROOT, is_denied_host


def main() -> None:
    FETCH_ROOT.mkdir(parents=True, exist_ok=True)
    dist = np.load(BUILD_ROOT / "base/text/cell_district.i32.npy")
    has = np.load(SP_ROOT / "tables/has_clip.npy")
    lay = np.load(BUILD_ROOT / "base/layout.npz")
    cq = lay["cq"].astype(np.float32)
    cr = lay["cr"].astype(np.float32)

    D = int(dist.max()) + 1
    packed = np.bincount(dist, weights=has.astype(np.int64), minlength=D).astype(np.int32)
    need = np.maximum(0, 6 - packed)

    cand = pd.read_parquet(SP_ROOT / "candidates.parquet")
    # Drop denied hosts up front so cells automatically promote their next valid candidate
    denied_m = (cand["fetch_class"] == "web_file") & cand["host"].map(is_denied_host)
    n_denied = int(denied_m.sum())
    cand = cand[~denied_m].copy()
    print(f"Filtered {n_denied:,} denied web_file candidate rows", flush=True)

    # Keep only cells belonging to districts that still need clips for K=6
    cand["district"] = dist[cand["cell"].to_numpy()]
    cand = cand[need[cand["district"].to_numpy()] > 0].copy()

    # Best (lowest stage, then rank) candidate per (cell, stage) so each cell can participate in its lowest valid tier
    # and we retain all remaining candidates for that cell as retries!
    cell_best = (
        cand.sort_values(["cell", "stage", "rank"])
        .drop_duplicates("cell")
        .copy()
    )

    # Greedy spatial spread order within each (district, stage):
    # For each district & tier, keep up to `need[d] + 6` cells (generous backup buffer for dead links)
    # ordered so the first picks maximize spatial spread across the district.
    parts = []
    for st in (1, 2, 3, 4, 5):
        sub = cell_best[cell_best["stage"] == st].copy()
        if sub.empty:
            continue
        sub["q"] = cq[sub["cell"].to_numpy()]
        sub["r"] = cr[sub["cell"].to_numpy()]
        # Sort by district, then shared_video_pick (for YT), then score
        sub = sub.sort_values(
            ["district", "shared_video_pick", "score"],
            ascending=[True, False, False],
        )
        # Fast spread ordering per district when district has > 1 cell in this stage
        keep_idx = []
        tier_ord = []
        d_vals = sub["district"].to_numpy()
        c_vals = sub["cell"].to_numpy()
        q_vals = sub["q"].to_numpy()
        r_vals = sub["r"].to_numpy()
        idx_vals = sub.index.to_numpy()
        bounds = np.flatnonzero(np.r_[True, d_vals[1:] != d_vals[:-1], True])
        # Buffer: extra backup cells for web/inst/youtube in case of link rot
        buf = 0 if st == 1 else (2 if st == 2 else (4 if st == 3 else 8))
        for bi in range(len(bounds) - 1):
            a, b = int(bounds[bi]), int(bounds[bi + 1])
            d = int(d_vals[a])
            cap = int(need[d]) + buf
            n = b - a
            if n <= 2 or st == 5:
                # For YouTube preserve shared_video_pick ordering to minimize distinct videos!
                m = min(n, cap)
                keep_idx.extend(idx_vals[a:a + m].tolist())
                tier_ord.extend(range(m))
                continue
            # Greedy max-min hex distance starting from highest-scored cell (index 0)
            qs = q_vals[a:b]
            rs = r_vals[a:b]
            chosen = [0]
            min_d = np.maximum(
                np.maximum(np.abs(qs - qs[0]), np.abs(rs - rs[0])),
                np.abs((qs + rs) - (qs[0] + rs[0])),
            )
            min_d[0] = -1.0
            m = min(n, cap)
            for _ in range(1, m):
                nxt = int(np.argmax(min_d))
                if min_d[nxt] < 0:
                    break
                chosen.append(nxt)
                d_new = np.maximum(
                    np.maximum(np.abs(qs - qs[nxt]), np.abs(rs - rs[nxt])),
                    np.abs((qs + rs) - (qs[nxt] + rs[nxt])),
                )
                min_d = np.minimum(min_d, d_new)
                min_d[nxt] = -1.0
            for o, ci in enumerate(chosen):
                keep_idx.append(int(idx_vals[a + ci]))
                tier_ord.append(o)
        picked_cells = pd.DataFrame({"_idx": keep_idx, "tier_ord": tier_ord}).set_index("_idx")
        sel_cells = sub.loc[picked_cells.index, ["cell", "district", "stage"]].copy()
        sel_cells["tier_ord"] = picked_cells["tier_ord"].to_numpy()
        parts.append(sel_cells)
        print(f"  stage {st}: queued {len(sel_cells):,} cells (primary + backup buffer) across {sel_cells.district.nunique():,} districts", flush=True)

    q_cells = pd.concat(parts, ignore_index=True)
    # Join all candidate rows for those queued cells so each cell retains full fallback retries
    queue = cand.merge(q_cells[["cell", "tier_ord"]], on="cell", how="inner")
    queue = queue.sort_values(["stage", "tier_ord", "cell", "rank"]).reset_index(drop=True)
    out_p = FETCH_ROOT / "quilt_queue.parquet"
    queue.to_parquet(out_p, compression="zstd", index=False)
    print(f"Wrote {out_p} ({len(queue):,} candidate rows for {queue.cell.nunique():,} cells)", flush=True)


if __name__ == "__main__":
    main()
