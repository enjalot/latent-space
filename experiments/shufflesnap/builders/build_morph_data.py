#!/usr/bin/env python3
"""Prepare compact WebGL2 binary buffers + Oklab graph-separated cluster palettes for HexMap <-> ShuffleSnap morph.

Outputs per map under /data2/hunt-lab/hexmap/shufflesnap/morph/<map_id>/:
  - points.bin   : N * 16 bytes (<i2 q, <i2 r, <u2 gx, <u2 gy, <u2 cluster, <u2 family, u1 cr, u1 cg, u1 cb, u1 pad)
  - lookup_grid.u16 : grid_w * grid_h * 2 bytes (cluster_id per ShuffleSnap cell for instant hover/click)
  - manifest.json: dims, hex bounds, equal-area pitch, cluster/family names, and Oklab (L, C, h) palette arrays.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from layout import validate_layout

CELL_REC = np.dtype([
    ("q", "<i2"), ("r", "<i2"), ("cluster", "<u2"), ("count", "<u2"),
    ("rep_ref", "<u4"), ("cr", "u1"), ("cg", "u1"), ("cb", "u1"),
    ("flags", "u1"), ("arrival", "u1"), ("coll", "u1"), ("packing", "u1"), ("res", "u1"),
])

OUT_REC = np.dtype([
    ("q", "<i2"), ("r", "<i2"),
    ("gx", "<u2"), ("gy", "<u2"),
    ("cluster", "<u2"), ("family", "<u2"),
    ("cr", "u1"), ("cg", "u1"), ("cb", "u1"), ("pad", "u1"),
])

HEX_AREA_PITCH = math.sqrt(1.5 * math.sqrt(3.0))  # 1.6118548977 (unit hex area = 2.598 -> pitch = 1.6119)


def oklab_palette_graph(
    n_ids: int,
    adj: dict[int, set[int]],
    centroids: np.ndarray,
    counts: np.ndarray,
    n_hues: int = 18,
    tiers: list[tuple[float, float]] | None = None,
) -> list[list[float]]:
    """Assign Oklab [L, C, h_rad] per ID maximizing hue separation across touching neighbors.

    Uses a perceptually uniform Oklab ring of `n_hues` hues x lightness/chroma tiers,
    visiting IDs in descending size order so large neighboring clusters never collide.
    """
    if tiers is None:
        # All (L, C) pairs stay cleanly inside sRGB gamut across all 360 deg of Oklab hue
        tiers = [
            (0.73, 0.135),
            (0.65, 0.125),
            (0.80, 0.115),
        ]
    candidates = []
    # Interleave hues by golden-step order so even sequential picks rotate nicely
    golden_step = 7  # gcd(7, 18) = 1 -> nice rotation around 18-stop ring
    hue_order = [(i * golden_step) % n_hues for i in range(n_hues)]
    for ti, (L, C) in enumerate(tiers):
        for hi in hue_order:
            # Slight per-tier hue offset to break exact hue collisions
            h = (2.0 * math.pi) * ((hi + ti * 0.33) / n_hues)
            candidates.append((L, C, h))

    assigned: list[tuple[float, float, float] | None] = [None] * n_ids
    # Order by spatial angle / size so major clusters get distinct hues first
    order = np.argsort(-counts)

    for idx in order:
        cid = int(idx)
        nbrs = [assigned[nb] for nb in adj.get(cid, ()) if assigned[nb] is not None]
        if not nbrs:
            # Seed hue from spatial angle + golden rotation for smooth global aesthetic
            cx, cy = float(centroids[cid, 0]), float(centroids[cid, 1])
            ang = math.atan2(cy, cx)
            pick = int(((ang + math.pi) / (2.0 * math.pi)) * n_hues) % n_hues
            L, C = tiers[cid % len(tiers)]
            assigned[cid] = (L, C, (2.0 * math.pi) * (pick / n_hues))
            continue

        # Pick candidate maximizing minimum circular Oklab distance to all already-colored neighbors
        best_c = candidates[0]
        best_score = -1.0
        for cand in candidates:
            cL, cC, ch = cand
            min_d = 1e9
            for nL, nC, nh in nbrs:
                dh = abs(ch - nh)
                if dh > math.pi:
                    dh = 2.0 * math.pi - dh
                # Weight hue difference strongly, plus lightness contrast
                d = (dh / math.pi) * 1.0 + abs(cL - nL) * 2.2
                if d < min_d:
                    min_d = d
            if min_d > best_score:
                best_score = min_d
                best_c = cand
        assigned[cid] = best_c

    return [[round(v[0], 4), round(v[1], 4), round(v[2], 4)] for v in assigned]  # type: ignore[index]


def build_morph_dataset(bundle_dir: Path, layout_npz: Path, out_dir: Path, label: str, hexmap_id: str) -> None:
    t0 = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    cells = np.fromfile(bundle_dir / "cells.bin", CELL_REC)
    z = np.load(layout_npz)
    validate_layout(z, len(cells))
    ki = z["keep_idx"]
    gx = z["gx"].astype(np.uint16)
    gy = z["gy"].astype(np.uint16)
    grid_w = int(z["grid_w"])
    grid_h = int(z["grid_h"])

    sub = cells[ki]
    q = sub["q"].astype(np.int32)
    r = sub["r"].astype(np.int32)
    cl_id = sub["cluster"].astype(np.int32)

    clusters = json.loads((bundle_dir / "clusters.json").read_text())
    families = json.loads((bundle_dir / "families.json").read_text())
    max_cid = max(int(c["id"]) for c in clusters)
    n_cl = max_cid + 1
    c_names = [""] * n_cl
    c_fams = np.zeros(n_cl, dtype=np.int32)
    for c in clusters:
        cid = int(c["id"])
        c_names[cid] = c.get("name", f"Cluster {cid}")
        c_fams[cid] = int(c.get("family", 0))

    max_fid = max(int(f["id"]) for f in families)
    n_fam = max_fid + 1
    f_names = [""] * n_fam
    for f in families:
        f_names[int(f["id"])] = f.get("name", f"Family {f['id']}")

    fam_id = c_fams[cl_id]

    # Build cluster/family adjacency from BOTH:
    # (1) ShuffleSnap 4-neighbor grid edges (where clusters literally touch edge-to-edge), and
    # (2) HexMap k=6 nearest cluster centroids (so nearby islands across narrow water channels also contrast!)
    lut_grid = np.full((grid_h, grid_w), 0xFFFF, dtype=np.uint16)
    lut_grid[gy, gx] = cl_id.astype(np.uint16)
    cl_adj: dict[int, set[int]] = defaultdict(set)
    fam_adj: dict[int, set[int]] = defaultdict(set)

    # ShuffleSnap horizontal & vertical touching pairs
    for a_slice, b_slice in [
        (lut_grid[:, :-1], lut_grid[:, 1:]),
        (lut_grid[:-1, :], lut_grid[1:, :]),
    ]:
        m = (a_slice != b_slice) & (a_slice != 0xFFFF) & (b_slice != 0xFFFF)
        au = a_slice[m].astype(np.int32)
        bu = b_slice[m].astype(np.int32)
        pairs = np.unique((np.minimum(au, bu).astype(np.int64) << 16) | np.maximum(au, bu).astype(np.int64))
        for p in pairs.tolist():
            u, v = p >> 16, p & 0xFFFF
            cl_adj[u].add(v); cl_adj[v].add(u)
            fu, fv = int(c_fams[u]), int(c_fams[v])
            if fu != fv:
                fam_adj[fu].add(fv); fam_adj[fv].add(fu)

    # Cluster & family centroids & cell counts
    hx = math.sqrt(3.0) * (q.astype(np.float64) + 0.5 * r.astype(np.float64)) / HEX_AREA_PITCH
    hy = 1.5 * r.astype(np.float64) / HEX_AREA_PITCH
    hx_mid = 0.5 * (hx.min() + hx.max())
    hy_mid = 0.5 * (hy.min() + hy.max())
    hx_c = hx - hx_mid
    hy_c = hy - hy_mid

    cl_cnt = np.bincount(cl_id, minlength=n_cl).astype(np.int64)
    cl_cent = np.zeros((n_cl, 2), dtype=np.float64)
    np.add.at(cl_cent[:, 0], cl_id, hx_c)
    np.add.at(cl_cent[:, 1], cl_id, hy_c)
    cl_cent /= np.maximum(cl_cnt[:, None], 1)

    # Add k=6 nearest HexMap cluster centroids so nearby islands never collide in hue
    d2_cl = np.sum((cl_cent[:, None, :] - cl_cent[None, :, :]) ** 2, axis=2)
    np.fill_diagonal(d2_cl, np.inf)
    nn_cl = np.argpartition(d2_cl, 6, axis=1)[:, :6]
    for u in range(n_cl):
        if cl_cnt[u] == 0:
            continue
        for v in nn_cl[u].tolist():
            if cl_cnt[v] > 0:
                cl_adj[u].add(v); cl_adj[v].add(u)

    fam_cnt = np.bincount(fam_id, minlength=n_fam).astype(np.int64)
    fam_cent = np.zeros((n_fam, 2), dtype=np.float64)
    np.add.at(fam_cent[:, 0], fam_id, hx_c)
    np.add.at(fam_cent[:, 1], fam_id, hy_c)
    fam_cent /= np.maximum(fam_cnt[:, None], 1)
    d2_fam = np.sum((fam_cent[:, None, :] - fam_cent[None, :, :]) ** 2, axis=2)
    np.fill_diagonal(d2_fam, np.inf)
    nn_fam = np.argpartition(d2_fam, min(5, n_fam - 2), axis=1)[:, :min(5, n_fam - 2)]
    for u in range(n_fam):
        for v in nn_fam[u].tolist():
            fam_adj[u].add(v); fam_adj[v].add(u)

    cl_oklab = oklab_palette_graph(n_cl, cl_adj, cl_cent, cl_cnt, n_hues=18)
    fam_oklab = oklab_palette_graph(
        n_fam, fam_adj, fam_cent, fam_cnt, n_hues=15,
        tiers=[(0.74, 0.14), (0.64, 0.13), (0.81, 0.11)]
    )

    # Write points.bin (16 bytes/cell)
    out = np.empty(len(ki), dtype=OUT_REC)
    out["q"] = sub["q"]
    out["r"] = sub["r"]
    out["gx"] = gx
    out["gy"] = gy
    out["cluster"] = cl_id.astype(np.uint16)
    out["family"] = fam_id.astype(np.uint16)
    out["cr"] = sub["cr"]
    out["cg"] = sub["cg"]
    out["cb"] = sub["cb"]
    out["pad"] = 0
    out.tofile(out_dir / "points.bin")

    # Write lookup_grid.u16 (already populated above for instant hover in ShuffleSnap state)
    lut_grid.tofile(out_dir / "lookup_grid.u16")

    manifest = {
        "id": bundle_dir.name,
        "label": label,
        "hexmapId": hexmap_id,
        "nPoints": int(len(ki)),
        "gridW": grid_w,
        "gridH": grid_h,
        "hexPitch": HEX_AREA_PITCH,
        "hexCenter": [round(float(hx_mid), 4), round(float(hy_mid), 4)],
        "hexSpan": [round(float(hx.max() - hx.min()), 2), round(float(hy.max() - hy.min()), 2)],
        "nClusters": n_cl,
        "nFamilies": n_fam,
        "clusterNames": c_names,
        "clusterFamily": c_fams.tolist(),
        "clusterCounts": cl_cnt.tolist(),
        "familyNames": f_names,
        "clusterOklab": cl_oklab,
        "familyOklab": fam_oklab,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest))
    print(
        f"[{label}] wrote {len(ki):,} points ({(out_dir/'points.bin').stat().st_size/1e6:.1f} MB), "
        f"hexSpan={manifest['hexSpan']}, grid={grid_w}x{grid_h}, "
        f"cl_edges={sum(len(v) for v in cl_adj.values())//2:,} in {time.perf_counter()-t0:.2f}s"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    base = Path("/data2/hunt-lab/hexmap/shufflesnap")
    build_morph_dataset(
        Path("/data2/hunt-lab/hexmap/monet104-plus8"),
        base / "out/monet104-plus8_layout_quality_a1.00.npz",
        args.out_dir / "monet104-plus8",
        label="MONET + 8 (1.08M cells)",
        hexmap_id="monet104",
    )
    build_morph_dataset(
        Path("/data2/hunt-lab/hexmap/treeoflife233m"),
        base / "out/treeoflife233m_layout_quality_a1.00.npz",
        args.out_dir / "treeoflife233m",
        label="TreeOfLife 233M (903K cells)",
        hexmap_id="treeoflife",
    )


if __name__ == "__main__":
    main()
