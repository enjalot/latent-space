# Track GRID — data studies

Question: if the top level is a coarse grid of big blocks and each block opens into a fresh UMAP of only its own
images on a finer grid, what grid size, density threshold and inner grid make a world that is fun to fly through?

Everything here is British Library SigLIP2, **N = 1,080,814**, unless a row says otherwise. CPU only.

- Gallery (look at this first): http://gsv.local:8800/hunt-lab/grid-gallery/
- World bundle for the prototype: `gsv:/data2/hunt-lab/grid/world-v1/` → http://gsv.local:8800/hunt-lab/data/grid/world-v1/
  (schema + JS loader: `world-v1-schema.md` here, same text as the bundle's README)
- Code: `pipeline/archive/grid/` (run with `/data/latent-basemap/umap06dev-env/bin/python`, read-only env with umap 0.6)
- Data: `gsv:/data2/hunt-lab/grid/` (README there)

## Recommended parameter set

| parameter | value | why |
| --- | --- | --- |
| top-level layout | fresh 3D UMAP, mean-centred + PCA96, cosine, n_neighbors 30, **min_dist 0.6** (`c_md06`) | flattens the density: largest block 25K instead of 93K at the same G, one connected mass |
| grid | uniform cubic, **G = 12** | 375 blocks; 27 in view from beside the mass; every block's interior fits two levels |
| threshold | **T = 10** | removes 38 specks, moves 160 images (0.015%) |
| absorption rule | **`point_embed_26`**: each image goes to the surviving touching block whose mean embedding is closest; any-distance fallback if no touching block survives | images stay within one block of where they were and land in blocks they resemble |
| block face | 4×4 mosaic of 32 px thumbs, **k-means medoids** (16 clusters in the block, one medoid each) | shows what most of the block is plus what else is in it; agrees with the render study's coverage numbers |
| interior | fresh **3D** UMAP per block (block-local mean-centring, n_neighbors 15, min_dist 0.3), coordinates blended half-way to a per-axis rank transform (**α = 0.5**) | predictable leaf sizes without filling the room solid |
| inner grid | per block, the **g ≤ 20** whose mean leaf is closest to **12 images** | median block g = 8 and 101 leaves; largest block g = 15 and 1,948 leaves |
| draw size | cubes at about **55–70% of the cell** (design suggestion, see finding 3) | triples the number of blocks in view |

What the player gets: a 12-block-wide world (at 24 m per block: 288 m across, 4 s per block at the game's 6 m/s, close
to today's 320 m world). 375 blocks instead of 14,688 voxels. A typical image lives in a block of 9,200 images; the
median block holds 1,228 images in about 100 leaf cells, each a fan of about 9 images (median) — a few minutes to
skim. The largest block (25,476 images) is about 1,950 leaves.

## The real alternatives

| | recommended | alt A (built: `world-v1-alt`) | alt B (not built) | alt C (not built) |
| --- | --- | --- | --- | --- |
| layout / G | `c_md06` / 12 | `c_md03` (min_dist 0.3) / 16 | existing game layout / 24 | `c_md06` / 8 |
| blocks after T=10 | 375 | 500 | 790 | 168 |
| median / typical / largest block | 1,228 / 9,192 / 25,476 | 610 / 8,187 / 24,462 | 138 / 12,156 / 37,818 | 1,827 / 24,766 / 68,420 |
| true 15-NN in same block / same or touching | 63.5% / 98.0% | 66.6% / 96.5% | 75.6% / 93.1% | 73.7% / 98.9% |
| islands (images off the main mass) | 2 (11) | 6 (4,877) | 46 (7,139) | 1 |
| images in buried blocks | 74% | 66% | 48% | 61% |
| leaf cells in all interiors | 86,328 | 89,128 | – | – |

- **A** keeps a little more neighbourhood structure for 33% more blocks and a lumpier world (median block half the size
  with the same largest block).
- **B** keeps today's map, so existing targets and cluster tints stay where they are. It pays with twice the blocks,
  46 islands, a very unequal world (median 138 vs largest 37,818, which is at the two-level limit) and worse absorption
  (dissolved images resemble their new block at cosine 0.51, against 0.70 for that block's own images).
- **C** is the "much coarser" extreme: fewer than 170 blocks, but a typical image's block is 25K and the largest 68K,
  beyond what two levels hold at 12-image leaves (37K). It needs deep leaves (hundreds of images) or a third level.

The tradeoff in one line: **min_dist and G trade evenness against neighbour recall.** Higher min_dist gives fewer,
more equal blocks that all fit two levels; lower min_dist keeps more true neighbours in the same block but leaves
giant blocks and islands.

## Findings

### 1. Top-level layout (`sweep.json`)

Existing coords are continuous (`/data/latent-scope-3d/umap/bl/umap-001/coords3d.npy`, min_dist 0, raw embeddings).
Four fresh fits on mean-centred PCA96 (7 min each on 12 threads under heavy machine load). All at G = 12, uniform:

| layout | blocks | fill | median | typical image's block | largest | Gini | buried images | islands | same-block recall | same or touching | in view |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| existing (min_dist 0, raw) | 332 | 19.2% | 272 | 35,017 | 93,455 | 0.84 | 34% | 8 | 83.4% | 95.6% | 28 |
| fresh, centred, min_dist 0 | 296 | 17.1% | 361 | 24,930 | 63,763 | 0.82 | 42% | 4 | 80.6% | 94.7% | 26 |
| fresh, min_dist 0.3 | 318 | 18.4% | 609 | 15,408 | 39,475 | 0.75 | 55% | 4 | 72.2% | 97.3% | 30 |
| **fresh, min_dist 0.6** | **413** | **23.9%** | **892** | **9,191** | **25,476** | **0.69** | **74%** | **2** | **63.5%** | **98.0%** | **27** |
| fresh, min_dist 0.99 | 609 | 35.2% | 799 | 5,040 | 13,520 | 0.64 | 84% | 2 | 52.2% | 98.2% | 23 |

"Typical image's block" = point-weighted mean block size (what a random image experiences). Coarsening the existing
layout gives a world where half the images sit in a dozen blocks. min_dist is the dial; mean-centring alone changes
little. At equal typical block size (~9K) the existing layout needs G ≈ 28 and 1,100+ blocks to get there; min_dist
0.6 needs 413.

### 2. Grid size (`sweep.json`, recommended layout, uniform)

| G | blocks | fill | median | typical | largest | <10 blocks | <10 images | touching | in view | buried images | islands | recall | recall ±1 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 6 | 95 | 44.0% | 3,961 | 47K | 128K | 5.3% | 0.002% | 19.4 | 14 | 61% | 1 | 79.3% | 99.4% |
| 8 | 179 | 35.0% | 1,513 | 25K | 68K | 6.2% | 0.004% | 20.4 | 18 | 61% | 1 | 73.7% | 98.9% |
| 10 | 288 | 28.8% | 1,008 | 15K | 37K | 6.3% | 0.007% | 21.3 | 22 | 72% | 1 | 68.2% | 98.5% |
| **12** | **413** | **23.9%** | **892** | **9,191** | **25K** | **9.2%** | **0.015%** | **21.9** | **27** | **74%** | **2** | **63.5%** | **98.0%** |
| 16 | 801 | 19.6% | 532 | 4,248 | 12K | 9.9% | 0.027% | 22.9 | 30.5 | 79% | 2 | 54.7% | 97.0% |
| 20 | 1,353 | 16.9% | 332 | 2,371 | 7,020 | 11.7% | 0.054% | 23.3 | 36.5 | 83% | 2 | 47.7% | 95.6% |
| 24 | 2,072 | 15.0% | 244 | 1,475 | 4,571 | 13.3% | 0.095% | 23.7 | 41 | 85% | 2 | 41.6% | 94.0% |
| 32 | 4,225 | 12.9% | 127 | 675 | 2,055 | 16.6% | 0.236% | 24.1 | 39 | 87% | 5 | 32.4% | 89.8% |
| 40 | 7,351 | 11.5% | 78 | 369 | 1,194 | 19.3% | 0.483% | 24.3 | 42 | 88% | 7 | 25.2% | 84.4% |
| game today (160³, old layout) | 14,688 | 0.36% | 17 | 404 | 3,129 | 40.7% | 1.76% | 19.9 | 59 | 64% | 845 | 40.6% | 78.6% |

- "In view" = distinct first-hit blocks over 600 rays from an empty cell beside a count-weighted block (a proxy, not
  a render). It grows slowly with G (14 → 42): crowding is not what limits G; block size and recall are.
- G ≤ 10 leaves blocks too big for two levels (finding 4); G ≥ 16 doubles the block count for each step and the
  top level stops being "coarse". G = 12 is the smallest grid where every block fits two levels.
- **Non-cubic grids.** Anisotropic cubic cells on PCA-rotated axes (12×12×11) save 8% of blocks (379) with the same
  recall (64.4%): a free but small win. Stretched cells: no gain. **Equal-mass quantile edges per axis** fill the box
  (78% at G = 12) and lower the Gini (0.54), but give 1,348 blocks, recall 43% (from 64%) and still a 21K largest
  block: per-axis quantiles do not equalise cells, they only warp the map. Not recommended.

### 3. A coarse block world is a solid mass (`gaps.json`)

74% of images are in blocks whose six faces are all covered. Hovering beside the mass the player sees 24 of 375
blocks (6.5% of the world). Drawing each block smaller than its cell opens sightlines:

| cube side ÷ cell | 1.0 | 0.85 | 0.7 | 0.55 | 0.4 |
| --- | ---: | ---: | ---: | ---: | ---: |
| blocks in view, outside the mass | 24.5 | 35 | 49 | 76 | 89 |
| blocks in view, from inside a dissolved block | 19 | 26 | 43 | 91.5 | 117 |
| sky share of the view (outside) | 45% | 50% | 55% | 63% | 75% |

At 55% the player sees a fifth of the world from one spot and can fly between blocks. The game's existing clearance
field (blocks shrink as the camera nears) is the other way through. This is a render/prototype decision; the numbers
are a ray proxy.

### 4. Small-block absorption (`absorb.json`)

At G = 12 (recommended layout, rule `point_embed_26`):

| T | 5 | 10 | 20 | 50 | 100 |
| --- | ---: | ---: | ---: | ---: | ---: |
| blocks surviving (of 413) | 392 | 375 | 359 | 334 | 319 |
| images moved | 47 | 160 | 394 | 1,263 | 2,308 |
| share of all images | 0.004% | 0.015% | 0.036% | 0.12% | 0.21% |

On a coarse grid the threshold is a cosmetic clean-up of specks at the edge of the mass, not a density control.
Rules at G = 12, T = 10 (160 images moved, 38 blocks dissolved):

| rule | mean move (blocks) | max move | lands in a non-touching block | cosine, moved image ↔ new block mean | purity drop of receiving blocks |
| --- | ---: | ---: | ---: | ---: | ---: |
| whole block → nearest surviving touching block by centroid | 0.79 | 1.7 | 0% | 0.750 | 0.0019 |
| whole block → nearest surviving block, any distance | 0.79 | 1.7 | 0% | 0.750 | 0.0019 |
| **per image → most similar touching block (embedding)** | 0.87 | 2.5 | 0% | **0.797** | **0.0008** |
| per image → most similar block anywhere | 1.30 | 12.5 | 14% | 0.805 | 0.0003 |
| per image → nearest block in the layout | 0.76 | 1.3 | 0% | 0.758 | 0.0017 |

Native images of the receiving blocks sit at cosine 0.75 to their own block mean, so with `point_embed_26` the
newcomers fit as well as the residents. Every dissolved block had a surviving touching neighbour at T ≤ 10 (the any-distance
fallback was used by 2.8% of moved images at T = 20, 0.9% at T = 50). The rule matters more on the clumpier layouts: on the existing layout at
G = 24, whole-block hand-over lands images at cosine 0.37, per-image 0.51, anywhere 0.66 (with 74% landing in
non-touching blocks). Not tried: pooling adjacent small blocks into one before absorbing.

### 5. Interior worlds (`interior.json`)

40 test blocks (10 to 25,476 images, stratified by log size); pooled numbers use the 23 blocks with ≥ 300 images.
Neighbour truth = exact cosine 10-NN inside the block.

- **Laying a raw UMAP on a uniform inner grid does not work.** Stray satellites squash the bulk into a few cells: 3
  of 23 blocks never reach a 12-image leaf even at g = 64, and the mean g is 21.
- **Blend toward equal mass.** Mixing cube-normalised coordinates with a per-axis rank transform:

| α (0 = UMAP shape, 1 = equal mass) | inner g (mean) | median / p90 leaf | largest ÷ mean leaf | cells used | same-leaf recall | same or touching leaf | blocks missing the target |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 21.0 | 16.7 / 77.6 | 6.0 | 17% | 39% | 86% | 3 |
| 0.25 | 14.8 | 8.7 / 27.0 | 6.5 | 26% | 35% | 84% | 0 |
| **0.5** | **10.9** | **9.0 / 26.4** | **6.3** | **39%** | **34%** | **84%** | **0** |
| 0.75 | 9.1 | 8.8 / 26.2 | 6.5 | 54% | 33% | 83% | 0 |
| 1 | 8.2 | 8.6 / 26.6 | 7.3 | 66% | 34% | 81% | 0 |

  (3D, leaf target 12.) α = 0.5 keeps the recall of α = 0.25, needs a smaller grid, and leaves 61% of cells empty so
  there is air to fly through. α = 1 packs the room two-thirds solid.
- **Leaf size.** Target 12 gives a median leaf of 9 images (the game fans ~8) and a p90 of 26. Target 48: same-leaf
  recall 52%, same-or-touching 93%, g ≈ 6. Bigger leaves keep more neighbours together but each takes longer to fan.
- **3D vs 2D sheet** (α = 0.5, leaf 12): 3D 34% / 84% at g ≈ 11; 2D 28% / 69% at g ≈ 25 (a 25×25 wall). The sheet
  shows every leaf with no occlusion; 3D keeps more neighbours within one step. 3D is in the bundle; a sheet or a
  shell on the block's inner walls is an open design option.
- **UMAP parameters matter less.** n_neighbors 8/15/30: within 2 points. min_dist 0.05 → 0.8: same-leaf recall
  40% → 26%, largest leaf 10× → 4× the mean. 0.3 is the middle.
- **How the recipe adapts with size** (all 375 built interiors): g runs from 1 (blocks of ~10 images: one leaf) to
  20; median g = 8, 101 leaves; 9 blocks sit at the g = 20 cap; mean leaf stays at 12 (median over blocks), the
  largest leaf in the world holds 470 images. Blocks under ~16 images use a PCA layout instead of UMAP. Fit time:
  2.5 s median, 83 s for the slowest, 4 min for all 375 on 12 processes with 1 numba thread each.
- **Very large blocks.** Two levels with 12-image leaves and g ≤ 20 hold about 37,000 images per block
  (0.39 × 20³ × 12). BL at G = 12 fits (largest 25,476). Beyond that: a third level (measured need at MONET scale,
  below), not a cap-and-sample, because sampling hides images from a hunt.

### 6. Budget (`budget.json`, measured from the bundles)

| | world-v1 (recommended) | world-v1-alt | game today |
| --- | ---: | ---: | ---: |
| top-level blocks (instances, one draw call, one texture) | 375 | 500 | 14,688 voxels |
| top.json gzip (without the 64-image reps) | 32 KB | 42 KB | 240 KB world.json |
| texture: 1 medoid, 64 px per block | 268 KB (1280²) | 373 KB | – |
| texture: 4×4 × 32 px per block | 1.22 MB (2560²) | 1.65 MB (2944²) | 619 KB overview KTX2 |
| texture: 8×8 × 32 px per block | 4.84 MB (5120²) | 6.88 MB | – |
| before flight (json + 4×4) | 1.25 MB | 1.69 MB | ~1.8 MB |
| enter a block: bin.gz + 32 px leaf atlas, median / max | 40 KB / 913 KB | 19 KB / 816 KB | ≤ 72 chunk atlases streamed |
| interior instances (leaf cells), median / max | 101 / 2,007 | 48 / 1,951 | – |
| everything (all interiors) | 36 MB | 37 MB | – |

The whole top level is smaller than what the game loads before flight today, never streams, and is one draw. The
4×4 atlas at 2560² is 26 MB as raw RGBA on the GPU; the render study (`studies/render/README.md`) measured KTX2 at
2.7 MB for 2048² and 10.7 MB for 4096², so ship it as KTX2 on phones. WebP sizes here are q75; no KTX2 was built.

### 7. Scale preview (`scale.json`)

Uniform grid on the scale agent's substrates. MONET 2M / 19M / 104M share one frame, so these are **measured at each
N**, not extrapolated. Their layout is a parametric-UMAP head, as clumpy as the existing BL layout.

| dataset | kind | G | blocks ≥ 10 | median block | typical image's block | largest block | inner g needed, typical / largest | images beyond two-level capacity | …with 48-image leaves, g ≤ 24 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BL 1.08M, recommended layout | measured | 12 | 375 | 1,228 | 9,192 | 25,476 | 13 / 18 | 0% | 0% |
| MONET 2M | measured | 12 | 209 | 4,457 | 23,764 | 58,358 | 18 / 24 | 25% | 0% |
| MONET 2M | measured | 24 | 726 | 929 | 9,648 | 29,484 | 13 / 19 | 0% | 0% |
| MONET 19M | measured | 12 | 272 | 20,040 | 229,791 | 563,391 | 37 / 50 | 93% | 15% |
| MONET 19M | measured | 24 | 1,162 | 319 | 93,159 | 285,430 | 28 / 40 | 75% | 0% |
| MONET 19M | measured | 48 | 4,478 | 54 | 49,762 | 187,757 | 22 / 35 | 50% | 0% |
| MONET 104M | measured | 12 | 333 | 46,334 | 1,233,645 | 3,036,956 | 65 / 87 | 100% | 86% |
| MONET 104M | measured | 24 | 1,654 | 307 | 499,535 | 1,541,974 | 48 / 70 | 97% | 46% |
| MONET 104M | measured | 48 | 7,507 | 91 | 266,385 | 1,011,694 | 39 / 61 | 92% | 23% |
| OpenAlex 2M (std frame) | measured | 12 | 79 | 8,694 | 68,378 | 133,485 | 25 / 31 | 74% | 0% |
| OpenAlex 2M (std frame) | measured | 24 | 284 | 3,399 | 18,290 | 51,523 | 16 / 23 | 4% | 0% |
| flat layout × 19M | **extrapolated** | 12 | 413 | 15,965 | 164,498 | 455,979 | 33 / 47 | 87% | 5% |
| flat layout × 19M | **extrapolated** | 24 | 2,072 | 4,367 | 26,406 | 81,813 | 18 / 26 | 28% | 0% |
| flat layout × 104M | **extrapolated** | 12 | 413 | 85,680 | 882,801 | 2,447,077 | 58 / 81 | 99% | 68% |
| flat layout × 104M | **extrapolated** | 24 | 2,072 | 23,437 | 141,713 | 439,063 | 32 / 46 | 87% | 0% |
| flat layout × 104M | **extrapolated** | 48 | 11,651 | 4,994 | 21,546 | 86,929 | 17 / 27 | 15% | 0% |

- **Measured:** the number of top-level blocks is set by G, not N (209 → 333 blocks at G = 12 from 2M to 104M). What
  grows is the inside: the typical block goes 24K → 230K → 1.2M.
- **Measured:** two levels with browsable leaves are enough up to about 2M (MONET 2M needs G = 24; OpenAlex 2M needs
  G = 24 and still has 4% over). At 19M, 50–93% of images sit in blocks over capacity for any G ≤ 48. At 104M it is
  92–100%.
- **Extrapolated** ("flat" rows = the block shares of the recommended BL layout multiplied up to N; no flattened
  layout has been fitted at those sizes, and a real one would also occupy more cells): flattening helps a lot but
  does not remove the need. 19M would fit two levels at G = 48 (11,651 blocks, no longer a coarse top level), or at
  G = 24 with deep leaves. 104M does not fit at G = 24 with 12-image leaves (87% over).
- **Where a third level is forced:** between 2M and 19M. Three levels (top G = 12, block grid ≤ 20, sub-block grid
  ≤ 20, 12-image leaves) hold about 117M images *per top block*, so three levels cover 104M with a wide margin (the
  largest measured block is 3.0M). The same recipe applies recursively: a leaf cell with too many images becomes a
  block with its own UMAP.
- Absorption at scale behaves as on BL: the < 10 rule dissolves 14–46% of occupied cells and under 0.1% of images
  at G ≤ 24 (scale agent's `studies/scale/README.md` has the full occupancy tables). Per-image embedding hand-over
  was not run on MONET / OpenAlex.

## Files here

| file | content |
| --- | --- |
| `sweep.json` | studies 1–2: one record per (layout, mode, G); `records[]` fields: `occupied, fill, min…max, ptw` (typical image's block), `gini, u{T}b / u{T}p` (share of blocks / images under T), `n26, n124` (touching blocks, blocks within 2), `buriedPts, comps, offMain, recall, recallAdj, chance, seen, seenP90, sky, log2hist`. Modes: `uniform, aniso, anisorot, stretch, quantile`; `game160` = today's world. |
| `absorb.json` | study 3: one record per (layout ∈ {c_md06, c_md03, old}, G ∈ {8…32}, T, rule). |
| `gaps.json` | visibility vs cube size, outside / inside. |
| `interior.json` | study 4: `recipes` (UMAP sweep), `norm` (α × leaf target × 2D/3D), `per_block_rec`. |
| `budget.json` | study 5. |
| `scale.json` | study 6: `records` (same fields as sweep, per substrate and G) + `implied` (table above, all G). |
| `gallery_text.json` | gallery captions. |
| `world-v1-schema.md` | bundle schema + JS loader. |

Block lists for previews (i, j, k, count per config): `gsv:/data2/hunt-lab/grid/results/blocks_<layout>.json`,
`scale_blocks_<substrate>.json`, and the merged `~/.agent/hunt-lab/grid-gallery/data/gallery.json` (`views`,
keys `<layout>|<mode>|<G>`, `absorb|<G>|<T>` with a `gone` list, `scale|<substrate>|<G>`), which the gallery's
`gallery.js` shows how to draw.

## Not done / not verified

- Nothing was played. "In view" and "buried" are ray and adjacency proxies on the grid, not renders.
- One UMAP seed per layout; no repeat fits. The fresh layouts use a PCA96 kNN graph whose 15-NN recall against the
  full 1152-d space is 59%; a higher-dimensional graph may recover some same-block recall. Not tested.
- Neighbour recall uses exact 15-NN for a 20,000-image sample. Only 3 sampled images were among the 160 moved at the
  recommended setting, so "recall of moved images" in `absorb.json` is noise there.
- No fresh flattened layout exists for MONET or OpenAlex; OpenAlex was only run in its standard frame (the scale
  agent also has a tight frame).
- No KTX2 textures; no six-face (per-side) mosaics; block cluster labels in `top.json` were named by eye from one
  contact sheet.
- The interior blend still leaves visible empty margins in blocks with satellites (see gallery interiors).
- kd-tree / equal-count splits and pooling of adjacent small blocks were not tried.

## Open questions for the owner

1. **Solid mass or open lattice?** Three quarters of the images are in buried blocks. Draw blocks at ~55% of the
   cell, keep full-size cubes and tunnel with the clearance field, or accept only the shell at the top level?
2. **Evenness or neighbourhood?** Is 64% of true neighbours in the same block (98% within one block) enough for the
   hot/cold hunt, or is alt A / the existing map worth their giant blocks and islands?
3. **Keep the current map?** A fresh layout moves every target and cluster tint. Alt B avoids that.
4. **Leaf size:** 12-image leaves (median 9, like today's fan) or deeper leaves with fewer cells?
5. **Interior form:** 3D room (built), 2D wall, or the block's inner walls as a shell?
6. **At MONET scale:** a third level of the same kind, or sampled interiors with search for the rest?
7. **T:** 10 is harmless at this G; is there a reason to go to 50 (41 fewer blocks, 0.12% of images moved)?
