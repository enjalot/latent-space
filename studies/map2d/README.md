# map2d — findings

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
