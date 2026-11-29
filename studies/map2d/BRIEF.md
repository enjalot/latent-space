# map2d — a 2D version of the basemap recipe on MONET 19.3M + the round 6 surgery arrivals

> Paths renamed on 2026-11-29: `proto/` became `visualizer/` (3D viewer `world3d/`, 2D map `hexmap/`, text viewer
> `text/`) and `experiments/`. Paths below are as they were when this was written; see the root `README.md`.

Shared brief for the two agents on this work (`pipeline` and `viewer`). Read `AGENTS.md` at the repo root first; its
machine rules (nothing on `/`, `UV_CACHE_DIR=/data/cache/uv`, `systemd-run --user` for anything over 5 minutes, commit
only your own paths, never push) all apply. Where this file and `AGENTS.md` disagree, this file wins: the GPU is free
today and may be used under the lease (see "Machine").

## What the owner asked for (2026-11-28)

> I want to do a 2D version of the latent basemap recipe with the monet data at 20m + surgery updates. We can use a
> similar cluster cutting and in 2D show thumbnail previews as we zoom in, with cells as we click on them. We can build
> the viewer into the latent-hunt-lab repo as a separate demo. I want to get a sense for how well the technique also
> might work in 2D, where hierarchical zoom levels are a little more natural but we can't pack as much info into as
> small a space.

So there are two deliverables: (1) a map the owner can pan and zoom, and (2) numbers that say what 2D costs and gains
against the 3D map built from the same vectors with the same recipe.

## The 3D original this mirrors

- Vectors: MONET pool, 19,334,153 rows, DINOv2 ViT-g reduced to PCA-768 (the space the 3D map and the surgery campaign
  used; find the exact arrays through `latent-basemap/experiments/local_surgery_20261123/common.py` and `s1_prep.py`).
- Recipe: e-means centroid chain 2^15 → 2^18; only the 2^15 level gets positions from a top layout; each finer level
  and then each row is placed against its 15 nearest parents (`micro_source10`, radius 0.45); rooms cut by k-means on
  map positions (Voronoi, about 10,000 rows each, 1,933 rooms); leaves of about 64 to 74 images.
- The 3D base map on disk: `gsv:/data2/latent-basemap-research/local-surgery-20261123/t0_monet19m/` (`pos_t0`, room
  table, `w15_t0`/`w18_t0` centroid positions, `q_old` queries, `truth_t0` exact neighbours, `score_t0.npz`,
  `t0_summary.json`). Its scores on the 1,536 queries: wider score 98.7 / 95.0 / 87.8 / 70.9 / 52.9 at
  15 / 100 / 400 / 2,000 / 10,000 neighbours, B15 12.9.
- Surgery, round 6 (adopted by the owner 2026-11-27): seven collections arrive in order (`bl250k`, `rxrx1`, `nct_crc`,
  `rxrx3`, `prelinger`, `gz2`, `nih_cxr`; 943,391 rows, 86 new rooms). No existing row moves. Near-novel collections
  dock beside their nearest rooms; far-novel ones become islands outside the map. Settings:
  `frozen-settings-r6-outskirts.json`; code `r6_outskirts_sequence.py` + `surgery_core.py`; result
  `r6_outskirts/forward_end_state/`; 3D world `gsv:/data2/hunt-lab/cluster/surgery-r6-e3dbal-flat/` built by
  `pipeline/cluster/surgery_world.py` (read `pipeline/cluster/README-surgery.md`).
- Plan and reports: `latent-labs/guides/plan-local-surgery-map-updates-20261123.md`,
  `latent-labs/research/campaigns/local-surgery-20261123/`.

## Decisions already made for the 2D version (by the managing session; say so if one proves wrong)

1. Same vectors, same centroid tables, same queries and truth as the 3D map. Reuse the existing 2^15 and 2^18
   centroids and row assignments; do not refit them. Only positions change.
2. Top layout: a 2D layout of the 2^15 centroids (UMAP is the default; the ruler campaign found UMAP of the 32K top
   about equal to the trained network). Up to three candidate top layouts may be scored on the query set before one is
   picked; pick on the 400 to 10,000 neighbour range. Record the others.
3. The map stays continuous: no pushing rooms apart. Clusters are regions of the plane with outlines and names.
4. Zoom hierarchy is a quadtree over the map (below). Clusters are cut the same way as in 3D (k-means on map position
   over the placement centroids, about 10,000 rows each) and are a separate overlay from the quadtree.
5. Surgery runs with the round 6 frozen settings, translated to 2D (outskirts ring instead of shell). Base rows do not
   move.
6. No spending. Names for 2D clusters are carried over from the 3D rooms by largest row overlap, with the overlap
   share stored so the viewer can show weak matches differently. Fresh naming is an option to report, not to run.
7. Licence: RxRx1, RxRx3 and Galaxy Zoo 2 images are non-commercial; everything stays on the LAN.

## Where things go

| what | where | owner |
| --- | --- | --- |
| pipeline code | `pipeline/map2d/` in this worktree (`~/code/latent-hunt-lab-map2d`, branch `map2d-20261128`) | pipeline |
| 2D placement / surgery code that needs latent-basemap internals | `~/code/latent-basemap/experiments/map2d_20261128/` (new folder; never edit the existing campaign files, import them) | pipeline |
| viewer code | `proto/map2d/` | viewer |
| data | `gsv:/data2/hunt-lab/map2d/` → `http://gsv.local:8800/hunt-lab/data/map2d/` (range requests work) | pipeline |
| working files | `gsv:/data2/hunt-lab/map2d/work/`, logs in `logs/` | pipeline |
| deployed page | `gsv:~/.agent/hunt-lab/map2d/` → `http://gsv.local:8800/hunt-lab/map2d/` | viewer |
| findings | `studies/map2d/README.md` (pipeline section, viewer section) | both, own section only |
| contract changes | `studies/map2d/CONTRACT-CHANGES.md` (append only, dated) | both |

Storage ceiling for `/data2/hunt-lab/map2d/`: 80 GiB. Never write under `/data2/monet`, the surgery campaign folder,
or another world's folder. Do not run `proto/cluster/deploy.sh` or touch `proto/cluster`, `proto/shared` (copy what
you need into `proto/map2d/`).

## Machine

- CPU: pipeline up to 24 threads and 48 GB (`-p MemoryMax=56G`); viewer builds are light.
- GPU: free as of this morning. If you use it, take the lease first (`GpuLease` in
  `latent-basemap/experiments/openalex/gpu.py`, the same one the ruler and surgery code use), then wait for free
  memory, keep score blocks near 4 GB, and exit the process to release memory. CPU is fine for everything here if the
  lease is busy.
- New dev servers are not needed. If you start one anyway it binds `127.0.0.1` only.

## Contract: bundle format `map2d-1`

A bundle is a folder `gsv:/data2/hunt-lab/map2d/<bundle>/`. The viewer takes `#bundle=<name>`. The pipeline's first
job is a **fixture bundle** `fixture-2m` in exactly this format from any cheap 2D layout of a 2M-row slice, so the
viewer has real files within the first hour. Then `monet2d-base` (19.3M) and `monet2d-surgery-r6` (base + arrivals).

**Coordinates.** Unit square, `x` right, `y` down, both in [0,1). The frame is fixed by the base map with a margin
wide enough to hold the outskirts islands, so base cells have identical ids in both real bundles.

**Quadtree.** Cell `(d, x, y)`, depth `d` from 0 (whole map) to `D` (`manifest.max_depth`, expected 11 to 13),
`x, y < 2^d`. A cell with at most `leaf_max` rows (default 64), or at depth `D`, is a **leaf** and is not subdivided.
Every row belongs to exactly one leaf.

**Files.**

- `manifest.json` — `format: "map2d-1"`, `name`, `n_rows`, `max_depth`, `leaf_max`, `tile_cells` (8), `thumb_px` (64),
  `collections` (array of `{id, key, name, n, kind: "base"|"near"|"far", colour, licence}`; id 0 is MONET),
  `thumb_stores` (how a row ref becomes bytes: URL template, offsets file, ref packing — for MONET the 128 px store at
  `/hunt-lab/data/monet-thumbs128/`, for arrivals the blobs the 3D surgery world already has; copy the scheme the
  cluster prototype uses), `levels` (per depth: cells, leaves, rows in leaves), `scores`, `built` (commands, time).
- `clusters.json` — array of `{id, name, name_overlap, n, cx, cy, state: "base"|"joined"|"new", collection_mix:
  {key: n}, polygon: [[x,y],…], rep: [refs…]}`. `polygon` is the cluster's region outline (Voronoi cell clipped to
  where its rows are), simplified to at most about 64 vertices.
- `tiles/{z}/{x}/{y}.webp` and `.bin` — tile `(z,x,y)` covers map cell `(z,x,y)` and shows its descendants at depth
  `z+3` (8×8 cells of 64 px, 512 px image; empty cells transparent). Each drawn cell shows one representative
  thumbnail (the row nearest the cell's median position). A leaf shallower than `z+3` is drawn once, scaled to fill
  its own square. `.bin` is a little-endian table, one 24-byte record per drawn cell:
  `u8 depth, u8 flags (1 leaf, 2 holds arrivals, 4 in a new cluster), u16 cluster, u32 x, u32 y (at its own depth),
  u32 count, u32 rep_ref, u8 collection (dominant), u8 arrival_share (0–255), u16 reserved`. Tiles exist only where
  there are rows, for `z` from 0 to `D-3`.
- `leaves.idx` (u64 offsets, one per leaf plus one, leaves in Morton order with a `leaves.keys.u64` table of
  `depth<<56 | morton`) and `leaves.bin` — per row in a leaf, 12 bytes: `u32 ref, u16 x, u16 y (position inside the
  leaf square, 0–65535), u8 collection, u8 reserved, u16 cluster`. Read by range request when a leaf is opened or is
  large on screen.
- `overview.webp` — 2048 px density picture of the whole map (count → brightness), drawn under the tiles while they load.
- `README.md` — schema as built, shapes, commands, anything that differs from this file.

`rep_ref` and row `ref` are 32-bit; the manifest says how to split a ref into collection store, shard and row. If 32
bits cannot hold it, say so in `CONTRACT-CHANGES.md` and widen it there before building.

Either agent may propose a change by appending to `CONTRACT-CHANGES.md`; the pipeline's `README.md` in the bundle is
the final word on what was built, and the viewer reads sizes and names from `manifest.json`, never from constants.

## Reporting

Final message to the managing session, under 500 words: what exists (paths, URLs), the findings that matter, what was
not done or not verified, open questions for the owner. Numbers with their N. Look at your own output (pictures of the
map, screenshots of the page) before reporting.
