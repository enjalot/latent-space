# map2d — findings

> Paths renamed on 2026-11-29: `proto/` became `visualizer/` (3D viewer `world3d/`, 2D map `hexmap/`, text viewer
> `text/`) and `experiments/`. Paths below are as they were when this was written; see the root `README.md`.

## Viewer

Code `proto/map2d/` (plain ES modules + WebGL2, no library, no build). Deploy `proto/map2d/deploy.sh` →
`gsv:~/.agent/hunt-lab/map2d/` → `http://gsv.local:8800/hunt-lab/map2d/` (no hash opens `monet2d-surgery-r6`;
`#bundle=monet2d-base|fixture-2m|viewer-synth`). Checks: `node proto/map2d/shots.mjs <jobs.json>` (headless
chrome-headless-shell, SwiftShader software GL); shots `gsv:/data2/hunt-lab/map2d/shots/real-*` (d = 1280×800, p = 390×844 dpr 3).

- `bundle.js` fetches (manifest/clusters `.gz` first; clusters load beside the first tiles), leaf rows by paged binary
  search on `leaves.start.u64`, thumbnails by two range requests; `gl.js` drawing (rects camera-relative in doubles on
  the CPU); `tiles.js` cache, scheduling, pictures; `main.js` camera, input, panel, controls, hash.
- Tiles: a child is fetched only when the parent's records say it is subdivided; coarse first, nearest the centre;
  6 in flight (4 phone); aborted when out of view; LRU past 120 tiles (56 phone).
- **Bottom of the zoom (after the real bundles, 2026-11-28).** A leaf at least 96 px on screen spreads its pictures over
  a grid filling its square. Leaves of ≤ 64 keep their shape (nearest free slot); bigger ones use a rank grid (columns by
  x, then y within a column; side ceil(√n)). Levels of detail inside: one picture per t×t block (t a power of two) drawn
  t times larger, so no picture is under 30 CSS px; t halves as you zoom until every picture shows. Only drawn blocks
  fetch thumbnails (atlas of 1,024 slots desktop, 512 phone, LRU; requests capped and cancelled). Rows of a leaf are one
  range request (26,161 rows = 314 KB); leaves not drawn for 60 frames are dropped past 400 leaves or 400K rows. The
  zoom limit rises inside such a square until one picture is ~240 px (level 22 for the 26,161 square); the readout says
  "Inside one spot: its N pictures spread out in a grid, 1 in M shown", and the square gets a frame and a caption.
  Panel lists a square's pictures 120 at a time.
- Names: 12 largest always, then by size, at most one per 16,000 px² of map on screen, no overlaps, one copy of a name
  within 260 px. Names under 50% overlap are slanted and paler (650 of 2,014); judged legible, left as is.

### Measured (monet2d-surgery-r6, headless SwiftShader on gsv, 2026-11-28)

- First view, desktop: 805,360 bytes, 9 requests (clusters.json.gz 583,716; overview 149,062; tiles 69,316); page
  ready ~0.27 s on the LAN. Phone: 762,816 bytes, 5 requests.
- Whole map to the bottom by wheel and drags (6 gestures, 152 frames): +2.1 MB, 373 requests total (tiles 1.66 MB).
  From level 12 into the 26,161 square down to every picture (60 wheel steps): 1.9 MB more, 798 requests in all
  (leaf rows 0.58 MB, thumbnails 1.25 MB).
- Script time per frame: p50 0.6 ms, p95 1.8 ms, max 4.4 ms (map); p95 1.4 ms inside the big square. Frame interval
  p95 66–183 ms is SwiftShader uploading textures in software; no GPU or real phone measured.

## Pipeline

Code: `pipeline/map2d/` (exporter `bundle.py`, cluster overlay `clusters.py`, drivers `fixture.py`, `build_real.py`,
measures `measure_depth.py`, `measure3d.py`) and `~/code/latent-basemap/experiments/map2d_20261128/` (`base2d.py`:
top layout, chain, rows, rooms, score; `surgery2d.py`: round 6 surgery in the plane). Bundles at
`gsv:/data2/hunt-lab/map2d/{fixture-2m,monet2d-base,monet2d-surgery-r6}/` →
`http://gsv.local:8800/hunt-lab/data/map2d/<bundle>/`. Logs in `/data2/hunt-lab/map2d/logs/`, working files in `work/`.

**Recipe.** Same vectors (hunt-monet PCA-768), same 2^15 / 2^18 centroids, same row → 2^18 assignments
(`top15-18`), same chain rule (micro_source10, K 15, radius .45) as `t0_monet19m`; only the 2^15 positions are new
(2D UMAP, cosine, seed 0). Rooms: mass-weighted k-means on the 2^18 placement positions, 1,933 rooms (as 3D). The map is
then scaled so the median room radius equals the 3D map's (0.2306), so round 6's distances (ring margin 5.0, clearance
4.5, island spacing 0.55, radius 1–2.8) mean the same in room radii.

**Scores on the 1,536 old queries** (exact top 0.1% = 19,334 neighbours; same `q_old` / `truth_t0`). The 3D row was
re-scored with the same CPU cKDTree scorer and matches the recorded GPU numbers to the last digit (second method).

| map | wide15 | wide100 | wide400 | wide2000 | wide10000 | B15 |
| --- | --- | --- | --- | --- | --- | --- |
| 3D (H2 N6 top) | 98.70 | 94.99 | 87.80 | 70.85 | 52.85 | 12.87 |
| **2D UMAP nn15 md0.1 (chosen)** | 98.72 | 94.78 | 87.08 | 61.10 | 44.07 | 12.31 |
| 2D UMAP nn50 md0.1 | 98.73 | 94.65 | 86.70 | 58.19 | 40.79 | 12.25 |
| 2D UMAP nn15 md0.8 | 98.73 | 94.82 | 86.25 | 48.02 | 26.36 | 12.41 |

2D keeps the near field (15–400 within 0.7 pt) and loses about 9–10 pt at 2,000 and 10,000: the plane cannot hold the
mid-range neighbourhoods the third axis holds.

**Surgery (round 6 in 2D, `monet2d-surgery-r6`).** Same frozen settings (sha-verified), same seeds; positions carried
as 3D with z = 0 through the campaign's own functions (asserted to stay 0); only the outskirts geometry is replaced
(ring of 256 directions instead of a Fibonacci shell; 2D PCA island layout; docking sweeps the outward half-plane).
Placement modes are identical to 3D (bl250k, prelinger near; rxrx1, nct_crc, gz2, nih_cxr new islands; rxrx3 docked
beside rxrx1), and so is the share of arrivals landing in new clusters (vector-determined; checked equal per
collection). 943,391 arrivals, 81 new clusters (3D: 86; the per-collection balance runs on 2D positions). No base row
moved: unit positions bitwise identical between the two bundles, and every base row's cell identical at the shallower
of its two leaf depths, read back from both `leaves.bin` (`verify-base-cells.json`).

| collection (queries) | 2D w400 / w2000 / w10000 / B15 | 3D w400 / w2000 / w10000 / B15 | in new clusters | base clusters joined 2D / 3D |
| --- | --- | --- | --- | --- |
| monet (1,536) | 87.38 / 61.56 / 44.62 / 12.22 | 88.11 / 71.34 / 53.52 / 12.82 | – | – |
| bl250k (1,024) | 79.38 / 61.85 / 34.14 / 11.51 | 85.45 / 73.27 / 42.77 / 11.93 | 78.6% | 1,150 / 1,084 |
| rxrx1 | 84.10 / 75.26 / 52.47 / 5.46 | 85.96 / 76.24 / 57.61 / 6.38 | 99.98% | 10 / 10 |
| nct_crc | 90.25 / 76.25 / 59.74 / 11.37 | 91.57 / 76.72 / 59.38 / 12.36 | 99.93% | 34 / 32 |
| rxrx3 | 72.57 / 62.43 / 44.24 / 4.24 | 73.98 / 63.18 / 46.88 / 4.53 | 99.88% | 22 / 21 |
| prelinger | 65.44 / 39.16 / 20.36 / 7.88 | 76.31 / 51.90 / 23.41 / 8.95 | 57.4% | 1,092 / 993 |
| gz2 | 76.02 / 63.51 / 41.02 / 6.17 | 78.74 / 66.15 / 46.00 / 7.04 | 99.94% | 11 / 10 |
| nih_cxr | 88.66 / 76.19 / 59.40 / 3.46 | 89.67 / 77.47 / 59.74 / 4.30 | 100% | 0 / 0 |

Islands cost little in 2D (0–5 pt); the near-novel collections that dock inside the map pay most (bl250k −6 to −11,
prelinger −11 to −13 pt at 400–2,000), the same mid-range loss as the base.

**Depth and occupancy** (`measure-depth.json`, 19.3M base rows, leaf_max 64, 21-bit positions; 3D = octree on pos_t0).

| depth | 2D rows in cells > 64 | 3D rows in cells > 64 | 2D share of cells holding rows | 3D share |
| --- | --- | --- | --- | --- |
| 8 | 99.96% | 99.78% | 9.6% | 0.055% |
| 10 | 99.0% | 98.1% | 3.3% | 0.0046% |
| 13 | 83.9% | 78.0% | 0.35% | 7e-7 |
| 16 | 39.6% | 32.4% | 0.043% | |
| 21 | 3.3% | 2.6% | 3e-6 | |

The recipe stacks each row within .45 of its centroid's gap, so rows sit in tight clumps of ~74 around the 262K fine
centroids: at the bundle's max_depth 13, 92.6% of rows are in depth-13 leaves and 16.2M rows (83.9%) are in the 73,262
over-full ones (largest 11,266; 26,161 in the surgery bundle, on an island). Leaf size is not a property the quadtree
can fix by going deeper: half the rows still share a cell of > 64 at depth 15–16. This is the same in 3D (octree), so
it is the placement, not the dimension. In 2D far more of the plane is used at shallow depths (9.6% of cells at
depth 8 against 0.055% of 3D cells), which is what makes the zoom levels feel natural.

**Clusters in the plane.** Rows nearest their own cluster centre: 99.92% (3D rooms: 99.90%). Rows in pixels their
cluster owns at a 2048² grid: 99.67% (3D at 128³, about as many cells: 72.98%; at 512³: 96.94%). Regions (occupied
pixels grown 4 px): 95.2% of clusters are one region; 99.29% of rows lie in their cluster's main region. Names carried
from the 3D rooms: median overlap 61%, 33% of clusters below 50% (stored as `name_overlap`).

## Pipeline, round 2 (hexagons)

Code `pipeline/hexmap/` (`hexlib.py` grid, even cartogram, growth; `place.py` place layout; `build.py` exporter and
fixture; `build_place.py`, `build_even.py` drivers; `measure.py`; `render.py` far-view pictures; `explore_place.py`).
Bundles `gsv:/data2/hunt-lab/hexmap/{fixture, monet-place-base, monet-place-surgery-r6, monet-even-base,
monet-even-surgery-r6}/` → `http://gsv.local:8800/hunt-lab/data/hexmap/<bundle>/` (3.5 GB in all). Inputs are round 1's
positions and clusters only; nothing was re-placed. Far-view pictures in `/data2/hunt-lab/hexmap/work/render/`.

**place.** Grid S = 2,600 hexagons per round 1 unit (median cluster 95 hexagons). Clusters cut over hexagons (majority,
grown 2 steps, largest part, holes filled), blend 0.5 towards an even spread inside the cluster, patches spaced
rigidly: uniform expansion 1.3, then one-hexagon steps until one water hexagon separates clusters, two separate the 45
families. Pictures per occupied region hexagon: no blend median 184 / p95 1,325 / max 17,262 with 73% of the region's
hexagons empty; blend 0.5: 110 / 491 / 12,230, 39% empty. Empty region hexagons then get one picture each so territories
stay solid, so **40% of place cells hold a single picture** (median 41, p95 394, max 12,214).

**even.** ceil(n/64) cells per cluster, discs from round 1 centres separated, territories grown concurrently with the
same water rule, pictures by co-bisection.

| measure (19.3M base) | place | even |
| --- | --- | --- |
| cells | 193,616 | 303,061 |
| pictures per cell median / p95 / max | 41 / 394 / 12,214 (min 1) | 64 / 64 / 64 (min 53) |
| cluster's 5 nearest clusters kept | 89.2% | 88.9% |
| displacement after similarity fit, cluster radii, median / p95 | 0.33 / 1.17 | 0.29 / 1.34 |
| true neighbours in same-or-adjacent hexagon, 15 / 100 (1,536 queries) | 59.9 / 48.7 | 45.0 / 31.1 |
| round 1 positions read the same way (grid with as many occupied hexagons) | 59.9 / 48.8 | 57.6 / 45.8 |
| hexagons across × down | 1,387 × 1,576 | 1,868 × 2,114 |
| land share of bounding box | 8.9% | 7.7% |
| territory size, cells min / median / max | 24 / 95 / 281 | 5 / 134 / 719 |
| territories not one patch / pairs of touching territories | 0 / 0 | 0 / 0 |
| cells with at most one neighbour of their own cluster | 314 (0.16%) | 0 |
| spacing push beyond the uniform expansion, cluster radii median / p95 / max | 0.0 / 0.66 / 5.1 | – |

The cartogram costs about 13 points of neighbour keeping at 15 and 15 at 100. The place layout costs nothing measurable
against its own reading of round 1.

**Surgery** (`hex-verify.json`): in both layouts every base cell keeps q, r, cluster, representative, colour and
packing, and its base pictures come first in `members.bin`, in the same order. Cells that arrivals joined differ only in
count, flags, arrival share and (place 464, even 61 cells) dominant collection. All other base cells are byte-identical.

| update | place | even |
| --- | --- | --- |
| new clusters / new cells | 81 / 11,088 | 81 / 13,777 |
| joined arrivals → cells gaining | 63,953 → 8,230 | 63,953 → 16,561 |
| gain per joined cell median / p95 / max | 2 / 29 / 1,470 | 1 / 13 / 570 |
| fullest base cell before → after | 12,214 → 12,227 | 64 → 634 (57 cells over 128) |
| new cluster moved from its dock, cluster radii median / p95 / max | 0.0 / 6.5 / 9.9 | 0.15 / 2.1 / 3.3 |
| near-novel collections (bl250k, prelinger), median move | 4.3, 4.0 | 1.6, 0.7 |

What the even update could not keep: the equal-count promise (joined cells reach 634 pictures; rebalancing them would
change base cells), and convergence. The disc separation hit its 2,000-iteration cap with base discs fixed; the grid
rule still guaranteed water, and no territory got stuck. Near-novel docks still had 65% free hexagons within 3 radii
(median). Each later arrival uses up water near popular docks, so moves grow and territories end up further from
their neighbours. Only one update round was run, so that is not measured. Not done: the per-cluster UMAP arm (step 4).

### Third layout `leaf`, exact lod rule, family names (2026-11-28, later)

**leaf** (`monet-leaf-base`, `monet-leaf-surgery-r6`): one hexagon per 2^18 fine centroid that has rows (262,104; 40
centroids have none). count = the centroid's mass: median 64, p95 159, largest 618; 7 centroids hold over 500, left as
they are. Per cluster, a compact connected patch of exactly as many hexagons, grown nearest-first around the centroids'
round 1 positions; centroids assigned to its hexagons minimising squared displacement (`linear_sum_assignment`).
Centroids moved median 4.2, p95 12.3, max 39 hexagons to their sites. Grid scale S = 3,500, picked on 150 random
clusters: S = 2,500 / 3,500 / 5,000 / 7,000 / 10,000 gives a median site move of 0.38 / 0.34 / 0.35 / 0.56 / 1.00 patch
radii. Patches are spaced as in `place`. Members in a cell are in Morton order of their round 1 positions around the
centroid.

| measure (19.3M base; 1,536 queries) | place | even | leaf |
| --- | --- | --- | --- |
| cells | 193,616 | 303,061 | 262,104 |
| pictures per cell median / p95 / max | 41 / 394 / 12,214 | 64 / 64 / 64 | 64 / 159 / 618 |
| cells holding one picture | 40% | 0 | p05 = 21 pictures |
| cluster's 5 nearest clusters kept | 89.2% | 88.9% | 86.0% |
| displacement after similarity fit, cluster radii median / p95 | 0.33 / 1.17 | 0.29 / 1.34 | 0.50 / 1.88 |
| same-or-adjacent hexagon, 15 / 100 | 59.9 / 48.7 | 45.0 / 31.1 | 52.1 / 38.5 |
| round 1 read the same way (as many occupied hexagons) | 59.9 / 48.8 | 57.6 / 45.8 | 58.3 / 46.6 |
| hexagons across × down | 1,387 × 1,576 | 1,868 × 2,114 | 1,873 × 2,149 |
| land share of bounding box | 8.9% | 7.7% | 6.5% |
| territory cells min / median / max | 24 / 95 / 281 | 5 / 134 / 719 | 6 / 120 / 556 |
| not one patch / touching pairs | 0 / 0 | 0 / 0 | 0 / 0 |
| cells with at most one own neighbour | 0.16% | 0 | 0.07% |
| spacing push beyond uniform expansion, radii median / p95 / max | 0 / 0.66 / 5.1 | – | 0 / 1.69 / 4.7 |

Leaf costs 6–8 points of neighbour keeping (between `place` and `even`): the patch packs a cluster's centroids tighter
than they sat.

**leaf surgery:** the round 6 run's 10,902 new centroids are 10,902 new cells. All belong to the 81 new clusters, so
no new centroid had to take a base cluster's shore. New cell mass: median 69, p95 153, max 1,836; 43 are over 500.
63,953 joined arrivals add to 16,754 existing cells: gain median 1, p95 13, max 593; the fullest base cell went from
618 to 717. New clusters moved from their dock median 0, p95 6.6, max 17 radii (bl250k 2.8, prelinger 9.6, islands 0).
Base cells are byte-identical apart from count, flags, arrival share and (45 cells) dominant collection, and their base
members come first in the same order (`hex-verify.json`).

**lod rule.** Coarse hexagon = cube rounding of (q / 2^L, r / 2^L) with ties half up; the code is in
CONTRACT-CHANGES ("lod rule made exact"). numpy's round-half-to-even was the source of the 732 mismatches. Sheets are
now addressed by record index (page = i // 256, slot = i % 256), so every (coarse hexagon, cluster) pair has its own
slot. Rebuilt for all seven bundles (fixture, place, even, leaf). Coarse hexagons shared by two clusters still occur by
design (e.g. place-base L3: 3,149), each with its own record and slot.

**Family names:** qwen2.5 7b (local ollama on 127.0.0.1), from the 20 largest member cluster names. One-word or repeated
answers get the family's most distinctive member word added (plain word counts). All 45 are distinct. Applied to every
bundle; far-novel island families keep their collection names. Record in `hex-family-names.json`. Quality is
uneven (for example "Pet & Pets", "Product Photos").

## World 104M (`world104`, 2026-11-28)

The `leaf` recipe on the full MONET world of the ruler 104M build (103,649,675 rows) plus several million arrivals by
local surgery. Code `pipeline/world104/` (`w104.py` paths, lease, vector reader; `vectors.py`; `base.py`; `leaf.py`;
`adds.py`; `surgery.py`; `world.py`; `hexout.py` writer; `famnames.py`). Working files
`gsv:/data2/hunt-lab/hexmap/world104/{work,raw,logs,thumbs}/`. Bundles `monet104-leaf-base`, `monet104-leaf-surgery`.

### Stage 0: what exists

**MONET 104M inputs** (`gsv:/data2/latent-basemap-research/ruler-20261109/n/monet-104m/`, read only):
- Centroids 2^15 / 2^18 / 2^20 (`levels/*/centroids.npy`, f32), parent lists `graphs.npz` (`par18_15`, `par20_18`, 30 each),
  every row's exact 15 nearest 2^20 centroids (`top15-20.i32.npy`, 103.6M x 15), 3D positions (`map/layer.f32.npy`),
  4,096 queries with their exact top 0.1% (103,649 rows each, `true-top.i32.npy`), 2^18 / 2^20 leaf labels.
- Vectors: segments A (69,655,660 rows) and B (8,285,610) exist; segment C (25,708,405 world rows, in a 25,733,252-row
  file) was deleted on 2026-11-20. **Regenerated** (`vectors.py regen`, the ruler's N2 operation from the DINOv2-1536
  complement store and the frozen PCA, 321 s on 8 processes, 39.5 GB at `world104/work/pca768-c.f16.npy`): all
  25,733,252 rows match the stored BLAKE2b-128 digests byte for byte. Read-back check: 1,000 rows per segment have unit
  norm; 2,000 random rows reproduce the build's stored cosine to their nearest 2^20 centroid within 4e-4 (f16 storage).
  So every row has its vector and its 15 nearest 2^20 centroids: **every row is placed and every measure is on all rows.**
- Thumbnails: the 128 px store covers all 103,816,750 rows (10,880 shards, at most 10,000 rows each, so the hexmap-1 ref
  packing of 14 + 14 bits holds); 159,386 world rows have a zero-length (failed) thumbnail and are never representatives.

**Additions.** BL: re-embedding 1,000 already-embedded BL images with my copy of `s0_embed.py`'s path (same
preprocessing, bf16 ViT-g/14 CLS, batch 128, frozen PCA) gives **bit-identical** vectors (1,000 of 1,000 rows, max abs
difference 0 in both the 1536-d and the PCA-768 vectors; `work/adds/verify-bl.json`), so the 250K saved vectors are reused
and the other 830,814 embedded. Per collection (licence; NC = non-commercial, LAN only):

| collection | used at 20M | full | on disk before | taken here | download | licence |
| --- | --- | --- | --- | --- | --- | --- |
| British Library book images | 250,000 | 1,080,814 | all (thumbs) | 1,080,814 | – | public domain |
| RxRx1 (WILDS) | 125,510 | 125,510 | all | 125,510 | – | CC BY-NC-SA 4.0 (NC) |
| NCT-CRC-HE-100K | 100,000 | 100,000 | all | 100,000 | – | CC BY 4.0 |
| RxRx3-core | 222,601 | 222,601 (core) | all | 222,601 | – | CC BY-NC-SA 4.0 (NC) |
| Prelinger frames | 23,125 | 23,125 frames extracted (1,864 films) | all | 23,125 | – (more needs the films) | public domain |
| Galaxy Zoo 2 | 166,850 (train) | 208,563 (train + test) | train | 208,563 | 0.53 GiB (test split) | CC BY-NC-SA 4.0 (NC) |
| NIH ChestX-ray14 | 55,305 (45 of 73 train shards) | 112,120 | 45 shards (as WebP) | 112,120 (expected) | ~19.8 GiB (38 shards, deleted after extraction) | public domain |
| Places365-Standard (new) | – | 1,803,460 | – | 1,803,460 | 24.3 GiB (256 px tar, streamed) | MIT CSAIL terms: non-commercial research/education (NC) |
| Quick, Draw! (new) | – | 50M drawings / 345 classes | – | 517,500 (first 1,500 per class) | 0.38 GiB (HTTP range of the bitmap files) | CC BY 4.0 |

Nothing else large and clean is on this machine: `/data/images` holds only the BL; `/data2/monet/*` are MONET subsets
(already the base); `/archive` holds text chunks. The two downloads add a big familiar block (Places365: scenes, to test
in-distribution growth at 1.8M) and a big new domain (line drawings, 28 x 28 bitmaps drawn dark on white and upscaled to
256 px before the usual preprocessing). Total downloads ~45 GiB. Total additions **4,193,693** (NIH count to be confirmed after extraction); 3.25M embedded here.

### Step 1: 2D positions of the 104M base

Recipe: the build's own 2^15 / 2^18 / 2^20 centroids, parent lists and every row's exact 15 nearest 2^20 centroids;
only positions are new. 2D UMAP of the 2^15 (cosine, 15 neighbours, min_dist 0.1, seed 0; 53 s), chained to 2^18 (44 s)
and 2^20 (139 s) by `basemap.recipe.place.chain_step` (K 15, radius 0.45), every row by `place_all` (micro_source10;
2,263 s on 20 processes). Scale: one factor (9.80) so the median ~10,000-row room radius equals the 3D 19.3M map's
0.2306, so round 6's distances mean the same in room radii.

Scores on the build's 4,096 queries against their exact top 0.1% (103,649 rows), own row excluded, exact cKDTree on the
CPU (`base.py score-cpu`). The 3D row reproduces the build's recorded GPU scores (`scores.json` chain-exact) to the last
digit at every k; B15 10.22 against 10.23 (tie order) — the second method.

| map (103.6M rows) | wide15 | wide100 | wide400 | wide2000 | wide10000 | B15 |
| --- | --- | --- | --- | --- | --- | --- |
| 3D (ruler N, chain c20-18-15, N6 top) | 99.58 | 98.23 | 93.51 | 84.98 | 68.58 | 10.22 |
| **2D (UMAP top, same chain)** | 99.47 | 98.26 | 93.42 | 84.54 | 60.15 | 9.43 |

At 104M the plane keeps the near field and 2,000 within 0.5 pt; only 10,000 loses (−8.4 pt). At 19.3M the loss started at
2,000 (−9.8): with five times the rows a true neighbourhood of 2,000 is a smaller share of the map.

### Step 2: clusters, families, names, the `leaf` layout, the base bundle

- Surgery rooms: 10,365 (mass-weighted k-means over the 2^20 positions, target 10,000 rows; median 7,212). Display
  clusters: **1,790** (same rule, the 3D world's count): rows median 48,869, p05 15,513, p95 129,320, min 3,619, max
  331,616 (the 3D world's balanced cut: 15,163 / 52,933 / 196,756). Kept: territories median 502 cells read fine with the
  continent levels; plain k-means has a wider spread than the 3D balance, not rebalanced (owner's call).
- Families: 45 (k-means over cluster centres, mass-weighted; same count as 20M, about 40 clusters each), named by qwen2.5
  7b on CPU (`famnames.py`, `work/leaf/family-names.json`).
- Names: carried from `world-monet-104m-voronoi-flat` by row overlap, using that world's `proto-aux/names` (its top.json
  labels are 174 CLIP placeholders). Median overlap 54.4%, 42% of clusters under 50%; 1,311 distinct names of 1,790 (two 2D
  clusters often take the same 3D name). Stored as `name_overlap` / `name_from`.
- Grid scale: the nearest-neighbour rule for the starting scale fails here (2^20 centroids sit in tight clumps round their
  2^18 parents), so S is area-matched: S = 20.78 hexagons per map unit (ladder on 150 clusters, median site move in patch
  radii 0.54 / 0.48 / 0.41 / **0.37** / 0.37 / 0.45 / 0.59 at 0.35 ... 2.8 x). Spacing converged in 78 iterations (277 s).

| measure | 19.3M leaf | **104M leaf** |
| --- | --- | --- |
| cells | 262,104 | 1,048,455 |
| pictures per cell median / p95 / max | 64 / 159 / 618 | 87 / 209 / 869 (229 over 500) |
| cluster's 5 nearest clusters kept | 86.0% | 87.0% |
| displacement after similarity fit, cluster radii median / p95 | 0.50 / 1.88 | 0.44 / 1.76 |
| true neighbours in same-or-adjacent hexagon, 15 / 100 (4,096 queries here) | 52.1 / 38.5 | 48.6 / 35.1 |
| the 2D map read the same way (as many occupied hexagons) | 58.3 / 46.6 | 54.9 / 43.2 |
| hexagons across x down | 1,873 x 2,149 | 3,666 x 3,683 |
| land share of bounding box | 6.5% | 7.8% |
| territory cells min / median / max | 6 / 120 / 556 | 34 / 502 / 3,076 |
| site move, hexagons median / p95 / max | 4.2 / 12.3 / 39 | 9.0 / 25.5 / 84 |
| not one patch / touching pairs | 0 / 0 | 0 / 0 |
| cells with at most one own neighbour | 0.07% | 0.01% |
| spacing push beyond uniform expansion, radii median / p95 / max | 0 / 1.69 / 4.7 | 0 / 1.56 / 4.76 |

Bundle `monet104-leaf-base`: cells.bin 21.0 MB (13.7 MB gz), clusters.json 554 KB (185 KB gz), manifest 263 KB (26 KB
gz; the atlas block list), members.bin 829 MB, 9,868 level-0 atlas blocks, lod1..4 299,364 / 91,131 / 31,150 / 12,307
records (1,170 / 356 / 122 / 49 sheet pages), atlas 2.7 GB. Build 183 s on 22 processes.

### Baked geometry and layout (`pipeline/hexmap/bake.py`, format `baked-2`)

`bake.py <bundle>` adds `baked/` (blocks, cells by block plus per-block gzip members, cluster and family borders as
polylines, far and far-meta tile pyramids, labels with zoom ranges for desktop and phone, fits, locate, slim startup)
and `manifest.baked`. It changes no other file. Formats are in CONTRACT-CHANGES (baked-1, baked-2). Time and peak
memory (gsv CPU):

| bundle | cells | baked size | seconds | peak RSS |
| --- | --- | --- | --- | --- |
| fixture | 28,509 | 2.4 MiB | 1.6 | 0.3 GB |
| monet-place-base / -surgery-r6 | 193,616 / 204,704 | 19.9 / 21.2 MiB | 12.6 / 13.9 | 0.5 GB |
| monet-leaf-base / -surgery-r6 | 262,104 / 273,006 | 27.0 / 28.7 MiB | 16.6 / 19.5 | 0.5 GB |
| monet-even-base / -surgery-r6 | 303,061 / 316,838 | 25.3 / 26.9 MiB | 16.6 / 18.9 | 0.5 GB |
| synthetic (leaf-surgery tiled 3×2) | 1,638,036 (12,084 clusters) | 173 MiB | 121 | 1.3 GB |

Checks (`verify_baked.py`, renders of the baked files alone in `/data2/hunt-lab/hexmap/work/render/baked-*`):
- No two labels shown at the same zoom overlap, at 400 zooms, for desktop and phone, in all seven bundles.
- Every cluster label box at its `z_min` covers only its own hexagons (checked at 0.1 map unit sampling; 0 failures).
- Base against surgery (frames identical): base cluster borders identical for all 1,933 clusters in all three layouts.
  Family borders are identical for 32 of 45 families (the others gained near-novel new clusters). On the deepest far
  level, no land pixel appears or vanishes away from new cells; colours there differ by at most 20/255 (lossy WebP
  re-encoding of tiles that also hold new cells).
- A bug found by this check and fixed: the place and leaf surgery builders checked new patches against the base's
  pre-spacing positions. Both surgery bundles were rebuilt, so the update numbers above changed slightly (place
  p95 move 7.7 radii, leaf 3.6).

### Step 3: additions by local surgery (4,182,481 rows, nine collections)

Round 6 frozen settings (`frozen-settings-r6-outskirts.json`, sha `ea24938…`, checked strict), `basemap.recipe.update.
apply_arrival` on the GPU with surgery2d.py's plane version of the outskirts placement, seed 0, on the 2^20 table
(1,048,576 centroids; z asserted 0 and existing centroids asserted unchanged after every step). Order: round 6's seven
(BL first, now all 1.08M) extended by Places365 and Quick, Draw!. Wall time 3 to 296 s per collection (total ~13 min).
New display clusters: the frozen per-collection balance (about 3,000 to 23,000 rows; base clusters are ~49,000).
Layout: each new cluster's patch built like the base (S 20.78), started at the uniform expansion of its centre, then
moved to the nearest translation with one water hexagon to every other cluster and two to other families, searched over
the **final** base cells by an FFT correlation of the occupancy grid (`world.py`). Scores at the end of the sequence,
1,024 queries per collection (+1,024 of the build's MONET queries), exact top 0.1% of all 107,832,156 rows (truth on
GPU, 262 s; checked: for MONET queries its base part equals the build's truth exactly through rank 10,000).

| collection | rows | placement | in new clusters | new clusters | move from dock, radii med / p95 / max | joined rows → base cells gaining | gain per cell med / p95 / max | w400 / w2000 / w10000 / B15 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| MONET (base queries) | 103.6M | – | – | – | – | – | – | 93.73 / 84.75 / 60.42 / 8.98 |
| British Library | 1,080,814 | docked | 86.6% | 95 | 2.26 / 5.79 / 8.61 | 145,092 → 29,216 | 2 / 15 / 958 | 87.19 / 72.79 / 44.16 / 11.71 |
| RxRx1 | 125,510 | island | 99.96% | 13 | 0 / 0.2 / 0.5 | 53 → 17 | 1 / 9 / 26 | 99.44 / 98.34 / 95.77 / 6.33 |
| NCT-CRC histology | 100,000 | island | 93.8% | 10 | 0.28 / 2.67 / 3.0 | 6,185 → 67 | 1 / 4 / **5,078** | 98.27 / 96.89 / 91.92 / 9.17 |
| RxRx3-core | 222,601 | beside RxRx1 | 99.98% | 23 | 0.88 / 3.88 / 4.12 | 47 → 34 | 1 / 2 / 8 | 97.98 / 96.49 / 92.97 / 4.10 |
| Prelinger | 23,125 | docked | 72.7% | 4 | 0 / 1.0 / 1.18 | 6,325 → 4,454 | 1 / 3 / 21 | 66.34 / 46.02 / 26.09 / 6.51 |
| Galaxy Zoo 2 | 208,563 | island | 99.6% | 20 | 0.25 / 4.39 / 5.71 | 773 → 36 | 1 / 34 / 595 | 96.20 / 92.85 / 84.34 / 6.47 |
| NIH chest X-rays | 100,908 | island | **59.0%** | 4 | 0 / 0.43 / 0.5 | 41,389 → 6 | 1 / 31,036 / **41,379** | 100 / 100 / 100 / 1.00 (degenerate) |
| Places365 | 1,803,460 | docked | 0.76% | 3 | 0.24 / 5.18 / 5.73 | 1,789,749 → 393,500 | 2 / 15 / 786 | 94.27 / 85.90 / 60.64 / 7.15 |
| Quick, Draw! | 517,500 | **docked** (far ratio 2.479 < 2.5) | 99.99% | 47 | **4.95 / 9.86 / 13.71** | 71 → 62 | 1 / 2 / 3 | 84.97 / 73.28 / 40.85 / 9.31 |

Placement modes for the seven round 6 collections are the same as at 19.3M. End map: 1,077,080 cells (28,625 new),
2,009 clusters (219 new), 50 families (45 + one per island collection); fullest base cell 869 → 41,603.
Verification (`work/leaf/verify.json`): every base cell keeps q, r, cluster, representative, colour and packing; base
members come first and in the same order in every base cell; the 636,290 base cells no arrival joined are byte-identical;
the 412,165 that were joined differ only in count, flags, arrival share and (224) dominant collection. No new cell
shares a hexagon with or touches a base cell, no two clusters touch, every territory is one patch.

**Where the technique strains at this size:**
- **Joined cells, not water, are what runs out.** A leaf cell is one centroid, and an arrival whose nearest centroid
  exists joins it with no cap: 41% of NIH (41,379 X-rays) fell on a single MONET centroid (MONET 104M holds X-ray-like
  images; at 19.3M NIH was 100% new), 5,078 histology tiles on another; the cell went 869 → 41,603 pictures (u16 still
  holds; ~24,000 more would overflow it). Their B15 of 1.0 and wide 100 is the symptom: tens of thousands of rows
  placed inside one centroid's 0.45 radius. The frozen settings have no overload split (the recipe notes it exists only
  in tier-1 experiments). Places365 (1.8M, familiar) behaved as hoped: 99.2% joined 393,500 base cells, median gain 2.
- **The far-novel threshold is a cliff.** Quick, Draw! (line drawings) scored far ratio 2.479 against the 2.5 cut, so it
  docked inside the continent instead of becoming an island; its 47 clusters found no free water near their docks
  (free share 0.0) and moved median 4.95, max 13.7 radii — 13 of the 14 widened searches in the whole update. BL
  (also docked) moved median 2.3 radii, with no free water at its docks either. Islands moved under 1 radius.
- Water never ran out outright: every patch found a legal place within two widenings of a 96-hexagon window, but docked
  material ends up 2–14 radii from where its vectors put it, and each docked collection uses up the coast near popular
  docks for the next.
- Scores: islands keep 85–96% at 2,000; docked near-novel collections pay (BL 72.8, Prelinger 46.0 at 2,000); Places
  matches the base (85.9 vs 84.8).

### Step 4: pictures

`gsv:/data2/hunt-lab/hexmap/world104/work/render/`: `monet104-leaf-base-far.png` (before),
`monet104-leaf-surgery-far.png` and `-far-arrivals.png` (after; arrival cells in collection colours, base dimmed),
close-ups `monet104-leaf-surgery-c{2000,1869,1947,1957}.png` (sketches docked in the interior; BL "aged printed text
pages"; Galaxy Zoo island; NIH island). Looked at: territories separate with water, island collections at the coast,
sketches as a white patch in the middle of the map among product/abstract clusters.

`bake.py` (baked-3, 6d83829) run on both: base 54 s, 89 MiB `baked/` (startup.json 61 KB); surgery 61 s, 100 MiB
(startup.json 75 KB).

Working folder after the run: 62 GB (the regenerated segment C vectors were deleted again; `vectors.py regen` rebuilds them in about 5 minutes, digest-checked). Places365 raw JPEGs (24 GB) kept for re-embedding.

### 104M names and label rules (2026-11-29)

**Names** (`pipeline/hexmap/rename104.py`, Haiku 5.5 via OpenRouter):
- **Families:** 45 drafts from member names plus a 16-picture contact sheet (MONET pictures only, drawn by count),
  then one sibling pass over all 45 together.
- **Clusters:** 857 weak or carried-over names renamed from 12-picture sheets plus their 6 nearest neighbours' names.
  Then 235 more where one family had several identical names. Pictures from Places365, RxRx1, RxRx3 and Galaxy Zoo 2
  were never sent.
- **Cost:** 1,159 calls, USD 0.31. Ledger at `gsv:/data2/hunt-lab/hexmap/work/naming104/ledger.jsonl`.
- **Mechanical fixes:** 3 Places folder-letter names fixed.
- **Shared names, by design:** 9 groups (57 clusters) still share a name inside a family. They are clusters of the
  non-commercial collections, named from their own labels ("RxRx3: CRISPR" and similar).
- **Weak names left:** 0 among licence-safe clusters.
- **Record:** old names are kept as `name_old` / `families[].name_old`. Base clusters and families are identical in
  both bundles.

**Labels** (`baked-4`, rules in CONTRACT-CHANGES):
- No label in the whole-map view on desktop or phone.
- No overlapping pair at 400 zooms, and no cluster name over water or another territory.
- Cluster names last until thumbnails appear (`z_thumb = 3.015`).
- 282 base clusters (7.2% of pictures) are too small for their name to fit before thumbnails, so they have no map
  name. In the surgery bundle: 418 (8.2%).
- Lines: 16 one-line, 447 two-line and 1,045 three-line names (base).
- Family outlines in `baked/family-outlines.json`.
- Bake time: 103 s (base), 110 s (surgery), 0.9 GB peak memory.
