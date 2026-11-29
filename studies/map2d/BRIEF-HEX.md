# hexmap — round 2 of the 2D map: hexagonal cells, territories, a map that reads like a board game

> Paths renamed on 2026-11-29: `proto/` became `visualizer/` (3D viewer `world3d/`, 2D map `hexmap/`, text viewer
> `text/`) and `experiments/`. Paths below are as they were when this was written; see the root `README.md`.

Follows `BRIEF.md` (round 1: quadtree tiles at true map positions). Its rules on where things go, the machine, and
what never to touch still apply, with one change: **do not write anything in `~/code/latent-basemap`.** Another agent
is tidying that repository (it is on `main` now, and round 1's placement code was moved to
`research/campaigns/2026-11_recipe/map2d_20261128/`). Read from it if you must; any code you need to change is copied
into `pipeline/hexmap/` here. Round 1's outputs under `/data2/hunt-lab/map2d/work/` (2D positions of every row, the
cluster table, the surgery state) are the inputs for this round; nothing needs re-placing.

Round 1's page stays as it is at `/hunt-lab/map2d/`. This round is a second demo: code in `pipeline/hexmap/` and
`proto/hexmap/`, data in `gsv:/data2/hunt-lab/hexmap/`, page at `~/.agent/hunt-lab/hexmap/`.

## What the owner said after using round 1 (2026-11-28), in their words, condensed

- "I want to try one thing, which is hexagonal tiles and then much more clean boundaries around the clusters as well
  as spacing so that they don't have any overlapping."
- "When we're zoomed out over the entire map, instead of having large single previews that cover over a cluster, we
  should be seeing these cluster boundaries, and we can do something similar to the far rendering in 3D where we use
  a pixel, a single color maybe, to represent the cells."
- "I don't want to have different size previews depending on the number of items in the cluster. The experience of
  density should be consistent and probably visualized in a slightly different way. I might have to experiment with
  some things, whether we actually use the space in between the cells to have some kind of brightness to signify
  density. But I definitely don't want you zooming in and then one thumbnail is larger for a single image or a small
  cluster versus a dense cluster having smaller previews. It's the inverse of what we want to convey."
- "Make sure the cluster names are a little more legible and can get out of the way. I want this to feel more like a
  board game and a real-world map, or a map in a video game, 2D like Civilization. As we're zooming in, we're sort of
  centered on something like a cluster or a family of clusters. I want that in the heads-up display."
- "I still want to be able to open the book of images like we did in 3D where the cubes or cells pack a bunch of
  images, so not necessarily having to zoom all the way down, although I'm open to being able to zoom all the way
  down. I liked at some point being able to just click open some package of things and scroll through them rather
  than needing to pan around."
- "I didn't really get to play with zooming all the way down because it wasn't clear how much further I had to go or
  how many images there were. If I am zooming in on a dense cluster, I want a sense that I can keep zooming."

## The design this round builds (managing session's reading; say so if the data argues against it)

The 3D world already solved the same complaints: clusters spaced apart, sized by population, filled with cells of
about 74 images, far cells drawn as one colour, glow for count, a book of pictures on click. This round is that, flat.

**Four levels, the same depth everywhere:**

| level | what | about how many | drawn as |
| --- | --- | --- | --- |
| family | a group of neighbouring clusters | 40 to 60 | a country: heavier border, wider water around it, big spaced-out name |
| cluster | the round 1 clusters (1,933 base + 81 new) | 2,014 | a territory: a connected patch of hexagons with a clean border |
| cell | one hexagon, a package of pictures | about 317,000 | far: one flat colour. near: one thumbnail, **every hexagon the same size** |
| picture | | 20.3M | inside an opened cell, or in the book |

- **Every hexagon holds about the same number of pictures** (target 64, state the spread). A cluster's territory has
  as many hexagons as its pictures need, so area on the map is count. A dense spot is a bigger territory, never a
  smaller thumbnail. The round 1 clumps (one spot with 26,161 pictures) become ordinary territories of ordinary cells.
- **Territories do not touch.** At least one empty hexagon of water between clusters, more between families. The
  water is where density or other readings can be drawn (the owner wants to experiment there), so cells carry what is
  needed for that: their count, and how tightly packed their pictures were on the round 1 map.
- **Where things sit.** Cluster territories keep their round 1 neighbours as far as a cartogram allows: start from the
  round 1 cluster centres, scale, remove overlap, then grow each territory to its quota on one global hexagon grid.
  Inside a territory, pictures keep their relative arrangement from the round 1 positions (equal-count assignment to
  the territory's hexagons). Measure what this costs: share of each cluster's 5 nearest clusters kept, displacement in
  cluster radii, and neighbour keeping at 15 and 100 counted as "same or adjacent hexagon", against the same reading
  on round 1 positions. If a per-cluster 2D UMAP of the vectors (seeded from the round 1 positions, as the 3D
  interiors do) clearly beats map positions inside territories, build the bundle from it; build the map-position
  version first so the page has data early.
- **Surgery is still visible in place.** The base layout is built from the 19.3M alone and never changes. New
  clusters take free hexagons nearest where they docked; far-novel collections are islands out at sea; arrivals that
  joined a base cluster go into that cluster's existing hexagons (those cells get fuller, and say so). Verify base
  cells are identical before and after, as in round 1.
- **Families** are cut over cluster centres on the round 1 map (contiguous groups; k-means or Leiden, your call, with
  the number reported). Family names cost nothing: derive them from the member cluster names with the local model
  (`OLLAMA_MODELS=/data/ollama`, qwen2.5) or by plain word counts. No paid API calls. Cluster names carry over from
  round 1 with their overlap share.

## Amendment, same day: the owner wants BOTH layouts, and a continent preview

The owner read the design above and said the cartogram is not what they meant, though they want to see it. Their
words: "I want to see what I described, where a hexagon can contain many images when you get down, just like in a 3D
map. The clusters are cuts of the cube cells, and then they contain more or less images, and we try to balance them,
the leaves we call them. … When we're displaying them zoomed out, you can think of a cluster as a continent, and it
may not show its individual hexes until you zoom in far enough, just like in 3D we were showing a preview of what you
would get. … The original prototype was both messy in the way that it was drawing and not doing a good job of
previewing with the way it was sizing and choosing things. So let's do both." Their worry about the cartogram: "adding
new data to a cartogram, I'm not sure how that's going to work" — so the surgery bundle of the cartogram must show
plainly what an update did and report what it could not keep.

So there are two layouts in the same `hexmap-1` format, and the page switches between them:

- **`place` (what the owner described; the default the page opens).** One hexagon grid over the round 1 map. A
  picture's hexagon is where it sits on that map. Hexagons hold more or fewer pictures (`count`), like leaves in the
  3D rooms. Grid size: chosen so a median cluster has roughly 100 to 150 hexagons, as a 3D room has leaves. Clusters
  are cut over hexagons (each hexagon belongs to exactly one cluster, so borders are clean), then spaced apart by
  moving each cluster's patch rigidly (as the 3D world spaces rooms) until no two touch, with one hexagon of water.
  "We try to balance them": inside a cluster, positions may be blended part-way towards an even spread before
  binning (the 3D interiors' equal-mass blend), enough to tame the clumps while keeping the cluster's shape. Report
  the spread of pictures per hexagon with no blend and with the blend chosen, and the largest hexagon. Surgery: base
  patches never move; new clusters sit where they landed, nudged to the nearest free water; joined arrivals go to the
  hexagon where they landed.
  Bundles `monet-place-base`, `monet-place-surgery-r6`. **Build these first.**
- **`even` (the cartogram above).** Bundles `monet-even-base`, `monet-even-surgery-r6` (the names in the contract
  section below, `monet-hex-*`, are replaced by these). `count` may exceed 65,535 in neither layout as far as round 1
  shows (largest spot 26,161); say so if that is wrong.

**Continent preview (both layouts).** Between the far view (flat colours) and the cell view (one thumbnail per
hexagon), a cluster is drawn as one shape filled with a preview of what is inside: fewer, sampled pictures, each
covering a group of hexagons, clipped to the territory's border, and **all the same size on screen**. For this the
bundle carries coarser levels: for `L` = 1, 2, 3, cells are grouped by the coarse hexagon containing them (axial
`(q, r)` divided by `2^L` and rounded on the hexagon lattice) **within one cluster**; `lod{L}.bin(.gz)` has one
20-byte record per group in the `cells.bin` layout (`q, r` of the coarse hexagon at its own level, `count` summed and
saturating, representative = the member cell nearest the group's centre with ties to the fuller cell), and
`atlas/{px}/L{L}/…` sheets for them. The page picks the level whose pictures are a steady size on screen (about 40 to
90 px), so zooming replaces pictures with more pictures of the same size until individual hexagons are reached.

## Contract: bundle format `hexmap-1`

A bundle is `gsv:/data2/hunt-lab/hexmap/<bundle>/` → `http://gsv.local:8800/hunt-lab/data/hexmap/<bundle>/`.
Bundles: `fixture` first (any 200 or so clusters, inside the first 40 minutes), then `monet-hex-base` and
`monet-hex-surgery-r6`.

**Grid.** Pointy-top hexagons, axial coordinates `(q, r)`, signed 16-bit. Centre of a cell in map units:
`x = sqrt(3) * (q + r/2)`, `y = 1.5 * r` (hexagon circumradius 1). `manifest.bounds` gives the extent in map units.

- `manifest.json(.gz)` — `format: "hexmap-1"`, `name`, `n_rows`, `n_cells`, `n_clusters`, `n_families`, `cell_target`,
  `bounds`, `collections` (as round 1), `thumb_stores` (as round 1; same ref packing), `atlas` (below), `scores`,
  `built`.
- `cells.bin(.gz)` — one 20-byte little-endian record per cell, sorted by cluster then by position:
  `i16 q, i16 r, u16 cluster, u16 count, u32 rep_ref, u8 r, u8 g, u8 b (mean colour of the representative
  thumbnail), u8 flags (1 holds arrivals, 2 in a new cluster), u8 arrival_share (0–255), u8 collection (dominant),
  u8 packing (0–255, how tightly its pictures sat on the round 1 map, by rank), u8 reserved`. The whole file is
  loaded at start (about 6 MB before gzip), so the far view needs nothing else.
- `clusters.json(.gz)` — `{id, name, name_overlap, family, n, n_cells, cell_start (index into cells.bin), state,
  collection_mix, label: [x, y] (a point well inside the territory), rep: [refs]}`. Borders are not stored: the page
  derives them from cell adjacency.
- `families.json` — `{id, name, n, n_clusters, label: [x, y], bbox}`.
- `members.idx` (u64 offsets, one per cell plus one, in `cells.bin` order) and `members.bin` — per picture 8 bytes:
  `u32 ref, u8 collection, u8 slot (its place inside the hexagon, in an order that keeps neighbours together),
  u16 reserved`. Range-read when a cell is opened.
- `atlas/` — representative thumbnails packed for drawing many hexagons at once. Cells are grouped in blocks of
  16×16 in `(q, r)`; `atlas/{px}/{bq}_{br}.webp` holds a block's representatives as a 16×16 sheet of square thumbnails
  at `px` = 32 and 96 (the page masks them to hexagons). Blocks with no cells do not exist; `manifest.atlas` lists the
  sizes and which blocks exist.
- `README.md` — schema as built and commands.

Changes go in `CONTRACT-CHANGES.md` under a "hexmap-1" heading, dated, before building.

## The page

A map, not a tile viewer. Reference feeling: a board game board, a printed atlas, a 2D strategy game map.

- **Far:** every cell a flat colour, territories with crisp borders that follow hexagon edges, water between, family
  borders and family names (spaced capitals, like country names). No thumbnails. This view must load fast and pan at
  full frame rate with all cells drawn.
- **Middle:** cluster names appear, family names step back. Names sit inside their territory, are legible over any
  picture (halo or plate, your call), never overlap, and fade once a territory is so large on screen that the name is
  no longer needed, because the heads-up display has taken over.
- **Near:** each hexagon shows its representative thumbnail, all the same size. Count is never encoded by size.
  Ship a small "density" switch for the owner to try: off; brightness of the water/edge around each hexagon by count;
  brightness by packing. Default: by count.
- **Open a cell:** click or tap a hexagon with thumbnails showing → the book: a sheet of that cell's pictures you
  scroll through, with next/previous cell so you can leaf through a territory without going back to the map, and a
  larger view of one picture. Copy the feel of the 3D prototype's sheet (`proto/cluster/sheet.js`).
- **All the way down (optional path, same everywhere):** keep zooming and a hexagon opens into its own pictures laid
  out inside it. Because cells are equal, this is one more step everywhere, never an open-ended dive.
- **Heads-up display:** always says what the view is centred on, as `family › cluster` with counts, updating as you
  move; clicking a part zooms to fit it. A **zoom ladder** (world · families · regions · cells · pictures) shows where
  you are and what is left, so it is always clear whether you can keep going and what the next step reveals.
- Surgery controls and the Original / After toggle from round 1 carry over. URL hash state and copy link too.
- Phone layout as before. No layout shift when values change. Few colours; the map's colour comes from the pictures.

## Standard from 2026-11-28 (owner): geometry and layout are precomputed — `hexmap-1` + `baked`

The owner: "let's make precomputing geometry and layout standard." The page should compute nothing about the map's
shape at load: no border tracing, no label placement search, no decoding of every cell before the first frame. All of
it is baked by the pipeline into the bundle, for every bundle at every size, by one tool that takes an existing
`hexmap-1` bundle and adds to it: `pipeline/hexmap/bake.py <bundle>`. Existing files stay as they are, so an unbaked
bundle still loads in an old page; `manifest.baked` (version, block size, levels, file list) says the baked files are
there, and the page then uses only them.

Baked files (all under `<bundle>/baked/`; little-endian; `.gz` beside anything over 100 KB):

- **Blocks.** The grid is cut into square blocks of `B` × `B` hexagons in `(q, r)` (B chosen so a block has at most
  about 20,000 cells; 128 expected). `blocks.json`: for each block that has land, its id, `(bq, br)`, bounds in map
  units, cell count, cluster ids present, byte ranges into the files below.
- **Cells by block.** `cells.blk.bin`: the same 20-byte records as `cells.bin`, reordered block by block, plus
  `cells.blk.idx` (u32 per record: its index in the original `cells.bin`, so `members.idx` and atlas lookups still
  work). Range-read per block.
- **Borders.** `borders.cluster.bin` and `borders.family.bin`: per block, line segments along hexagon edges where the
  cluster (or family) on the two sides differs or one side is water, as vertex pairs in map units (f32), already
  merged into polylines with a joint flag so the page can draw mitred lines without analysing anything. A coarse
  version for the far view, `borders.far.bin`: family outlines and cluster outlines simplified to what is visible
  when a hexagon is under 2 px.
- **Far view.** `far/{z}/{x}_{y}.webp` tile pyramid of the flat-colour map rendered by the pipeline (land colour per
  cell, water transparent), from the whole map in one 1024 px tile down to the level where a hexagon is about 3 px,
  and a second pyramid `far-add/…` with arrival share in one channel and the new-cluster flag in another, so the
  "light the additions" modes work on the far view without any cell data. Below that zoom the page switches to
  cells by block.
- **Labels.** `labels.json(.gz)`: every family and cluster name with an anchor well inside its land, the text's
  measured box at a reference size, and `z_min` / `z_max`: the zoom range over which it is shown, computed so that no
  two labels shown at the same zoom overlap (families first, then clusters by size) at desktop and at phone widths
  (two sets if one cannot serve both). The page draws what the table says; it does no collision search.
- **Fits.** For each family and cluster: bounding box and a centre, for "fit this on screen" and for the heads-up
  display's "what is the view centred on" lookup, plus a small grid index (`locate.bin`: block → cluster ids by
  coarse cell) so that lookup is a table read.

What stays in the page: drawing, cross-fades, the count glow, picking the hexagon under the pointer (arithmetic on
`(q, r)` plus a lookup in the loaded block), the book.
