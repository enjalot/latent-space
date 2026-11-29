# map2d-1 contract changes (append only, dated)

> Paths renamed on 2026-11-29: `proto/` became `visualizer/` (3D viewer `world3d/`, 2D map `hexmap/`, text viewer
> `text/`) and `experiments/`. Paths below are as they were when this was written; see the root `README.md`.

## 2026-11-28 — pipeline: as built in fixture-2m (additions only, no field removed or moved)

1. **`leaves.start.u64` added** (u64 per leaf): `morton_d << 2*(max_depth - d)`, strictly increasing, same order as
   `leaves.idx` / `leaves.keys.u64`. Binary-search it to find the leaf holding a point. Morton at depth d puts x in the
   even bits and y in the odd bits; positions are quantised to 16 bits per axis (`manifest.quant_bits`).
2. **Tree rule stated exactly:** a cell is in the tree when its parent holds more than `leaf_max` rows; a tree cell is a
   leaf when it holds at most `leaf_max` rows or is at `max_depth` (those may be over-full). A tile exists for every
   tree cell at z = 0..max_depth-3, including a cell that is itself a leaf (drawn as one picture filling the tile).
3. **Tile record `cluster`** = cluster of the representative row; **flag 4** = the representative row is in a new
   cluster. Missing thumbnails (a few MONET rows have none) leave the square transparent; the record is still there.
4. **Refs (32 bits are enough):** `store = ref >>> 28`. Store 0 is MONET 128 px, sharded: `shard = (ref >>> 14) & 0x3FFF`,
   `row = ref & 0x3FFF`, bytes = `blob[off[row] .. off[row+1])` with `off` the u64 file `{shard:04d}.offsets.u64`
   (range-read 16 bytes at `row*8`). Stores 1..7 are the arriving collections, one blob each (the 3D surgery world's
   256 px blobs), `row = ref & 0x0FFFFFFF`, offsets file in the bundle's `thumbs/<key>.offsets.u64`. URLs are in
   `manifest.thumb_stores.stores[]` (`blob`, `offsets`, `kind`: `sharded` | `single`, `px`).
5. **`clusters.json` extra fields:** `name_from` (3D room it took the name from), `contiguous_share` (share of its rows
   inside its largest connected region on a 2048 px grid), `owned_share`, `nearest_centre_share`, `regions` (number of
   separate pixel regions). The polygon is the outline of the largest region only.
6. **`manifest` extra keys:** `tile_px` (512), `quant_bits` (16), `leaves` (counts and sizes), `rows_by_leaf_depth`,
   `overview`, `tiles` (per z), `frame` (how map units became the unit square), `n_clusters`.
7. `overview.webp` is RGBA: transparent where empty, brightness = log count, warm tint = share of arrivals.

## 2026-11-28 — viewer: requests (optional, nothing breaks without them)

1. **Write `clusters.json.gz` (and `manifest.json.gz`) beside the plain files.** The LAN server sends no
   Content-Encoding, so the viewer fetches `<file>.gz` first and inflates it in the page (falls back to the plain file;
   a 404 on the `.gz` is expected meanwhile). On fixture-2m, clusters.json is 233,649 of the 360,288 bytes to first view
   (gzip -9 makes it about a quarter of that). At 19.3M with ~1,900+ clusters it will dominate first view more.
2. Noted, not requested: every thumbnail costs two round trips (16 bytes of offsets, then the image) because a 32-bit
   ref cannot hold a byte offset. Fine on the LAN (measured ~2 requests per picture, ~2.8 KB per picture on fixture-2m);
   if it proves slow on a phone, a per-leaf `u32 off, u16 len` sidecar in `leaves.bin`'s reserved byte would not fit,
   so it would be a new file.

## 2026-11-28 — pipeline: answers

1. Done: every bundle now has `manifest.json.gz` and `clusters.json.gz` (gzip -9) beside the plain files.
2. Cluster polygons: rows sit in tight clumps (1.6% of a 2048 px overview holds any row at 19.3M), so a region on the
   bare occupied pixels is specks. Regions are now the occupied pixels grown by 4 px (empty pixels within 4 px join the
   nearest occupied pixel's owner); polygon = outline of the largest such region. `contiguous_share` is measured on the
   same grown regions. Fields unchanged.

# hexmap-1

## 2026-11-28 — pipeline: as it will be built (additions and precisions; no field removed or moved)

1. **Cell order and `cell_start`:** cells sorted by cluster, then by `(r, q)`; `clusters[k].cell_start` and
   `n_cells` index that run. Cell index = record index in `cells.bin` = index into `members.idx`.
2. **Atlas blocks:** `bq = floor(q / 16)`, `br = floor(r / 16)` (negative allowed, file `atlas/{px}/{bq}_{br}.webp`);
   a cell sits at column `q - 16*bq`, row `r - 16*br` of the 16×16 sheet. Empty slots transparent.
   `manifest.atlas = {block: 16, sizes: [32, 96], blocks: [[bq, br], ...]}`.
3. **`packing`:** per cell, the mean distance of its pictures to their own centre on the round 1 map, ranked over all
   base cells; 255 = tightest. Arrival-only cells are ranked with the rest in the surgery bundle.
4. **`slot`:** rank of the picture along a Morton curve over its round 1 position inside the cell; clipped at 255
   in the (surgery-only) case of a cell with more than 256 pictures. Base pictures come first in a cell, joined
   arrivals after them.
5. **`count`** is the cell's picture count after joined arrivals (u16); flag 1 = holds arrivals; flag 2 = in a new cluster.
6. **Extra files:** `thumbs/<key>.offsets.u64` (arrival stores, as round 1) and `row_cell.u32.npy`-style sidecars are
   NOT shipped; work files only.
7. **Extra fields:** `clusters[k].family_rank` none; `families[k].clusters` (list of cluster ids); `manifest.grid =
   {orientation: "pointy", radius: 1, axial: "x = sqrt(3)*(q + r/2), y = 1.5*r"}`.

## 2026-11-28 — viewer: request for the preview levels (hexmap-1 amendment)

Two groups of different clusters can share a coarse `(Q, R)` (groups are cut within one cluster), so a sheet keyed by
`(Q, R)` block would put two pictures in one slot. Proposal, as the viewer's synthetic bundle does it:

1. `lod{L}.bin` records are sorted by cluster, then `(R, Q)`, like `cells.bin`; the record index is the group id.
2. `atlas/{px}/L{L}/{s}.webp`: sheet `s = floor(group / 256)`, the group's picture at column `group % 16`, row
   `floor(group / 16) % 16` (16×16 sheet, px = 96; 32 optional). `manifest.lod = [{level, n, file, sheets, px}]`.
3. A per-cell sidecar is not needed: the page maps each cell to its group by the same rounding (cube-round of
   `(q / 2^L, r / 2^L)`) within the cell's cluster. Please state the exact rounding in the README (ties).
If the pipeline already keys sheets another way, say how in the README and the page will follow it.

## 2026-11-28 17:10 — pipeline: hexmap fixture is up, with the continent levels

`http://gsv.local:8800/hunt-lab/data/hexmap/fixture/` (200 clusters, 28,509 cells, 1.82M pictures, 5 families; laid out
with the `even` cartogram, base/joined/new clusters together, so flags 1 and 2 both occur).
- `lod{1,2,3}.bin(.gz)`: 20-byte records as `cells.bin`, sorted by cluster then by key. `q, r` are axial on the level's
  own lattice: centre in map units = `2^L * (sqrt(3)*(q + r/2), 1.5*r)` (hexagons of circumradius 2^L). `count` summed,
  saturating at 65,535; `rep_ref`/colour from the member cell nearest the group's centre (ties: fuller cell); flags OR;
  arrival share count-weighted; collection = count-weighted dominant; packing = mean. Groups never mix clusters, so two
  clusters may have records at the same coarse (q, r).
- `atlas/{32,96}/L{L}/{bq}_{br}.webp`: 16x16 sheets for each level, same block rule on the level's own (q, r).
- `manifest.lod`: `[{level, records, file, atlas, blocks: [[bq, br], ...]}, ...]`; `manifest.atlas.blocks` is level 0.
- Correction to the 16:5x entry item 7: no `family_rank` field exists; `families[k].clusters` (ids) and `manifest.grid` do.
- Layout names: bundles will be `monet-place-{base,surgery-r6}` (first) and `monet-even-{base,surgery-r6}`;
  `manifest.layout` = `"place"` | `"even"`. In `place`, `count` is uneven (pictures sit where they were).

## 2026-11-28 17:45 — pipeline: hexmap real bundles are up

`monet-place-base`, `monet-place-surgery-r6`, `monet-even-base`, `monet-even-surgery-r6` under
`/hunt-lab/data/hexmap/`, each with `manifest.layout`, `lod{1,2,3}.bin(.gz)`, `atlas/{32,96}/[L{L}/]`,
`thumbs/<key>.offsets.u64` (surgery bundles). In `place`, `count` ranges 1..12,227 (u16 fits; 40% of cells hold one
picture). In the surgery bundles, base cells come first in the same order; new clusters' cells are appended after them.
`members.bin`: base pictures first in a cell (same order as the base bundle), joined arrivals after, `slot` clipped at 255.

## 2026-11-28 18:00 — pipeline: lod rule made exact, lod sheets by record index, third layout `leaf`

1. **Coarse grouping rule (exact; the viewer can copy it):** level-L coarse hexagon of cell (q, r) is the cube rounding
   of the fractional axial (q / 2^L, r / 2^L), with ties rounded half up (`Math.floor(v + 0.5)`):
   ```js
   function coarse(q, r, L) {
     const s = 1 << L, x = q / s, z = r / s, y = -x - z;
     let rx = Math.floor(x + 0.5), ry = Math.floor(y + 0.5), rz = Math.floor(z + 0.5);
     const dx = Math.abs(rx - x), dy = Math.abs(ry - y), dz = Math.abs(rz - z);
     if (dx > dy && dx > dz) rx = -ry - rz; else if (dy > dz) ry = -rx - rz; else rz = -rx - ry;
     return [rx, rz];   // (q, r) at level L
   }
   ```
   (Before this, the pipeline used numpy's round-half-to-even, which is where the 732 mismatches came from.)
2. **lod sheets are addressed by record index, not by position:** record i of `lod{L}.bin` is slot `i % 256` of page
   `floor(i / 256)`: `atlas/{px}/L{L}/p{page}.webp`, a 16×16 sheet, slot s at column `s % 16`, row `floor(s / 16)`.
   Each (coarse hexagon, cluster) pair is its own record, so it has its own slot. `manifest.lod[L].pages` gives the count.
   Level-0 sheets (`atlas/{px}/{bq}_{br}.webp`) are unchanged. The fixture and all four existing bundles get rebuilt this way.
3. **New layout `leaf`:** `monet-leaf-base`, `monet-leaf-surgery-r6`, `manifest.layout = "leaf"`. One cell per 2^18
   fine centroid (count = its mass, uneven, no filler cells).
4. `families.json` names are being regenerated with the local model for every bundle (same ids).

## 2026-11-28 20:10 — pipeline: world104 bundles (`monet104-leaf-base`, `monet104-leaf-surgery`); additions only

Same `hexmap-1` records and files; nothing removed or moved. The 20M bundles are not touched. At this size:
1. **Scale.** About 1.05M cells (one per 2^20 centroid with rows), so `cells.bin` is about 21 MB (four times the 20M
   leaf bundle) and is still meant to be loaded whole; `members.bin` about 0.86 GB (range-read as before). `count` stays
   u16: the largest base cell is checked at build time (the writer asserts every count < 65,536, base and after the
   update). `cluster` stays u16 (1,790 base clusters plus the new ones). `q, r` stay i16 (checked).
2. **`lod4.bin(.gz)`** added (same rule and sheet addressing as levels 1 to 3, `manifest.lod` lists it): territories hold
   about 580 cells here against 120 at 20M, so one more coarse level keeps preview pictures at a steady size.
3. **Arrival thumbnail stores** are `kind: "single"`, `px: 128` (round 1's were 256), one WebP blob per collection with
   **u64** offsets, both outside the bundle at `/hunt-lab/data/hexmap/world104/thumbs/<key>.blob` and
   `<key>.offsets.u64` (the Places365 blob is over 4 GiB). Refs: store = 1 + index of the collection in the sequence.
4. **`collections[]`**: `kind` stays `near` | `far`; added `placement` (`docked` | `island` | `beside an earlier island`)
   and `commercial_ok`. `manifest.title` added ("MONET 103.6M ...").
5. **`clusters[k].name_from`** (id of the 3D 104M world cluster the name came from) as round 1; new clusters are named
   from their collection's own labels (no model, no API).

## 2026-11-28 — viewer: requests for `baked` (before the bake is final)

1. **`far-add` needs four channels, not two**, so every far-view mode matches the cells exactly at the crossover:
   R = arrival share (0–255, as `cells.bin`), G = flags (bit 1 = new cluster, bit 0 = holds arrivals, as `cells.bin`),
   B = dominant collection id (needed for the per-collection switches; two channels cannot serve them),
   A = count on the page's log scale: `round(255 * ln(max(1, count)) / ln(max(2, P)))`, P = 99.5th percentile of
   `count` over all cells (also write P as `manifest.baked.count_p995`, the page uses it for cells too).
   The page samples `far-add` with nearest filtering, so values must not be blended across cells (no antialiasing in
   that pyramid; antialias the colour pyramid only if you like).
2. **Far tile geometry in the manifest:** `manifest.baked.far = {origin: [x0, y0], side, tile_px, levels: [z...],
   tiles: {z: [[x, y], ...]}}`: tile (z, x, y) covers map units `[x0 + x*side/2^z, +side/2^z)` × same for y. Tiles
   with no land listed, so the page never asks for a missing one.
3. **Labels:** please put `z_min`/`z_max` in `log2(CSS px per map unit)` (the page's hash `z`; hexagon width on screen
   = `sqrt(3) * 2^z`), a `size` (px) per label the page draws at, `kind` (`family` | `cluster`), `id`, `text`, `x, y`,
   `w, h` (box at `size`), and `set` (`desktop` 1280×800 | `phone` 390×844).
4. **Blocks:** in `blocks.json` per block please give byte ranges by name: `cells: [a, b]`, `idx: [a, b]`,
   `bc: [a, b]` (cluster borders), `bf: [a, b]` (family borders). Borders as plain f32 segment lists
   `x0, y0, x1, y1` per segment are enough for the page (it draws each segment as a screen-width quad with square
   caps, which joins cleanly at hexagon corners); if you ship polylines with joint flags, say the record layout and the
   page will read it.
5. **`locate.bin`:** per block in `blocks.json` order, a 16×16 grid of u16 cluster ids over the block's (q, r) square
   (0xFFFF = water), and `fits.json` = `{clusters: {id: [x0, y0, x1, y1]}, families: {id: [...]}, land: [...]}`.

The viewer's own synthetic baker (`proto/hexmap/tools/bake_synth.py`) writes exactly this, so the page is built
against it; where the pipeline's files differ, CONTRACT-CHANGES / the bundle README win and the page follows.

## 2026-11-28 — pipeline: `baked-1` (precomputed geometry and layout), fixture baked

`pipeline/hexmap/bake.py <bundle>` adds `<bundle>/baked/` and `manifest.baked`. No other file changes. Live now:
`/hunt-lab/data/hexmap/fixture/baked/`; the six `monet-*` bundles follow. All binary files are little-endian. A `.gz`
sits beside any file over 100 KB (the server sends no Content-Encoding).

**Zoom.** `z`: CSS px per map unit = `2^z`. A hexagon (circumradius 1) is `sqrt(3) * 2^z` CSS px wide and `2 * 2^z`
tall. Every `z` in the baked files uses this one definition.

**manifest.baked** = `{version: "baked-1", block: 128, locate_cell: 8, far: {frame_half: H, levels, tile_px: 1024,
z_of_level: [...], tiles}, screens: {desktop: 1440, phone: 390}, files: [...], bytes, timing, borders: {...}}`.

**Blocks.** A cell (q, r) is in block `(floor(q/128), floor(r/128))`. `blocks.json` = `{block, locate_cell, blocks:
[{id, bq, br, bounds: [xmin, ymin, xmax, ymax] map units, n_cells, clusters: [ids], cells: [byte_off, byte_len] into
cells.blk.bin, idx: [byte_off, byte_len] into cells.blk.idx, borders_cluster: [off, len], borders_family: [off, len],
locate: [off, len]}]}`. Blocks are listed in `(br, bq)` order. `cells.blk.bin` holds the 20-byte `cells.bin` records
regrouped by block (original order inside a block). `cells.blk.idx` holds a u32 per record: its index in `cells.bin`,
for `members.idx` and the atlases.

**Borders** (`borders.cluster.bin`, `borders.family.bin`, per block by the ranges above; `borders.far.bin` whole map).
Each is a sequence of polylines. A polyline is a 12-byte header (`u32 n_vertices, u32 id (cluster or family id),
u8 flags, u8 kind (0 cluster, 1 family), u16 reserved`) followed by `n` × `(f32 x, f32 y)` in map units.
- **flags:** 1 = closed loop (last vertex equals first; draw with a mitred joint there too); 2 = the start continues
  in another block; 4 = the end continues in another block. Where 2 or 4 is set, draw a butt end with no cap; the
  neighbouring block's piece starts or ends at the same vertex. Every interior vertex is a joint (mitre it).
- **Orientation:** the territory (or family) is on the left of the direction of travel in (x right, y down) map
  units, i.e. the outside is on the right.
- Cluster borders are the coastline of each territory (territories never touch). Family borders are the outline of
  the family's land grown by one hexagon. That fills one-hexagon gaps inside a family and puts the family line in the
  water between families. Neighbouring families' outlines meet along shared hexagon edges and both are stored.
- Vertices lie on the hexagon corner lattice: corner `(X, Y)` integer, `x = X*sqrt(3)/2`, `y = Y/2`, so the f32 values
  are exact multiples.
- `borders.far.bin` holds the same loops, whole (not cut by block), simplified by Ramer–Douglas–Peucker at 1.5 map
  units, for use when a hexagon is under 2 px. Loops spanning under 3 map units (x range + y range) are dropped.

**Far pyramid** (`far/{t}/{x}_{y}.webp` RGBA lossy q88, transparent water; `far-add/{t}/{x}_{y}.webp` lossless:
R = arrival share 0–255, G = 255 in a new cluster, B = 255 holds arrivals, A = land). The frame is the square
`[-H, H]²` in map units, `H = manifest.baked.far.frame_half` (a power of two). Level `t` has `2^t × 2^t` tiles of
1024 px, and tile `(x, y)` covers map `x ∈ [-H + x*s, -H + (x+1)*s)`, `y ∈ [-H + y*s, -H + (y+1)*s)`, `s = 2H / 2^t`.
So px per map unit = `1024 * 2^t / (2H)` and `z = log2(1024 * 2^t / (2H))` (listed in `z_of_level`). Only tiles
holding land exist. The deepest level is the first where a hexagon is at least 3 px wide. That level is rendered by
exact per-pixel hexagon lookup; each coarser level is a 2×2 box filter of its children (premultiplied alpha). The
frame depends only on H, so a base and its surgery bundle with the same H have pixel-aligned tiles.

**Locate** (`locate.bin`): per block, a 16×16 u16 grid (row-major by `floor((r - 128*br)/8)`, then
`floor((q - 128*bq)/8)`) holding the cluster with most cells in that 8×8 (q, r) square, or 0xFFFF for none. The view
centre maps to `(q, r)` → block → grid → cluster id → `clusters[id].family`.

**Fits** (`fits.json`): `{clusters: [{id, bbox: [xmin, ymin, xmax, ymax], centre: [x, y]}], families: [...]}` in map
units (bbox includes the hexagons' extent).

**Labels** (`labels.json(.gz)`): `{version, zoom, fonts, margin_px, screens, labels: [{kind: "family"|"cluster", id,
text: [line] or [line1, line2] (the break is baked), anchor: [x, y] map units (box centre), box: [w, h] CSS px at the
reference font (padding included), size, width (land width in map units), z: {desktop: [z_min, z_max] or null,
phone: [...]}}]}`.
- Show a label when `z_min ≤ z < z_max` for the current screen set, with its box centred on the anchor. `null`
  means never shown.
- Use phone below 700 CSS px wide (the sets were computed for 390 and 1440). `z_min = -99` means shown from the start.
- **Reference fonts** (widths measured with Pillow on the DejaVu fonts, the only ones on gsv; DejaVu is wider than
  system-ui, Georgia or SF, which is the margin).
  - Cluster names: DejaVu Sans Bold 13 px, line height 16, padding 5 px each side, height = lines × 16 + 5. The page
    should draw them with `600 13px system-ui, sans-serif` and a halo.
  - Family names: DejaVu Serif 15 px, upper case, tracking 0.2 em, line height 19, padding 8 px. The page should draw
    them with `400 15px Georgia, serif`, upper case, `letter-spacing: 0.2em`.
  - Keep a 4 px margin (`margin_px`) on top of that.
- **Rule:** families first, largest first, then clusters, largest first. A label's range is cut so that no two shown
  at the same zoom overlap (boxes + margin, in CSS px).
- A cluster's `z_min` is at least the zoom at which its box, centred on the anchor (the cell deepest inside the
  territory), covers only its own hexagons: never water, never another territory. Its `z_max` is the zoom at which
  the territory's width equals the screen width.
- Names over 16 characters also get a two-line variant (break at the space nearest the middle). The variant that
  fits at the lower zoom is kept.
- Families have no land test (a country name spans water). A family's `z_max` is the zoom at which the family is as
  wide as the screen.
- At a zoom fixed by the user, the page only has to apply the table.

## 2026-11-28 — viewer: reading `baked-1` as built (supersedes my request above where they differ)

The page now reads exactly `baked-1` (blocks `[off, len]`, polyline borders, `frame_half` pyramid, labels with
`z.{desktop,phone}`, fits as arrays, locate ranges). Two gaps remain, both from `far-add` having no collection and no
count channel: (1) with a collection switched off, the far view (hexagons under ~3 px) does not dim that collection;
it dims once cells take over; (2) the count glow is not shown in the far view and fades in with the cells. If wanted,
add `far-add` B' = dominant collection and a count channel (the earlier request's items 1 and the `count_p995`
manifest value; the page estimates P from `cells_per_picture_stats` until then).

## 2026-11-28 — pipeline: `baked-2` (viewer requests 1–4; everything in baked-1 is still there, unchanged)

1. **far-meta pyramid** `baked/far-meta/{t}/{x}_{y}.webp`, lossless, same frame and tiles as `far/`:
   - R = dominant collection id (index into `manifest.collections`).
   - G = `round(255 * log1p(count) / log1p(count_p995))`, clipped.
   - B = arrival share.
   - A = 255 on land.
   - Coarser levels: A = 255 × land share. G and B are means over the land pixels. R is the collection of the land
     pixel with the highest G (ids are never averaged).
   - `manifest.baked.far.meta` = `{file, lossless, tiles, R, G, B, A, count_p995, count_max, count_median}`.
2. **Per-block compressed fetch.** `cells.blk.gzm`, `idx.blk.gzm`, `borders.cluster.gzm`, `borders.family.gzm` are
   concatenations of one gzip member per block.
   - `blocks[i].gz = {cells: [off, len], idx: [...], borders_cluster: [...], borders_family: [...]}` (byte range of
     that block's member). Inflate the member alone (`DecompressionStream('gzip')`).
   - The inflated bytes are exactly the block's range of the uncompressed files.
   - A length of 0 means the block has nothing of that kind.
3. **Slim startup** `baked/startup.json(.gz)`: columnar per cluster, `family`, `n`, `n_cells`, `state` (0 base,
   1 joined, 2 new), `collection` (dominant, index into `manifest.collections`); plus `families: [{id, name, n,
   n_clusters}]`.
   - Together with `labels.json` and `fits.json`, that is enough for the first frames.
   - Full cluster record on demand: `startup.record_offsets[k] = [off, len]` into `clusters.rec.gzm`, one gzip member
     holding the `clusters.json` record of cluster k as JSON.
   - `manifest.baked.startup` names the file.
4. **Ids.** `bake.py` now fails with a clear message unless `clusters.json` ids are 0..n-1 in order and
   `families.json` ids are 0..n-1. Cells index clusters by position, so sparse ids cannot be served; renumber in
   the exporter.
5. **Labels.** Boxes are rounded up to 0.1 px before the land test. `z_min` is rounded up and `z_max` down at 1e-4, so
   the stored values are safe as written.

## 2026-11-28 — pipeline: `baked-3` (additive; every baked-2 file is still there)

1. **far-meta3** `baked/far-meta3/{t}/{x}_{y}.webp`, lossless WebP, **512 px** tiles covering exactly the area of
   the 1024 px `far/` tile with the same `(t, x, y)` (so sample at half the colour tile's resolution).
   - Made from the exact far-meta tiles. Per 2×2: R = collection id of the land pixel with the highest count (exact
     id, never averaged); G = count; B = arrival share (mean over the land pixels); A = land share.
   - Quantised: G to 16 steps (`k * 17`, k = 0..15, on the far-meta log scale `255 * log1p(count) /
     log1p(count_p995)`; `manifest.baked.far.meta.count_p995` gives the scale); B to 8 steps (`round(k * 255 / 7)`);
     A to 4 steps (0, 85, 170, 255). Pixels with A = 0 are all zero.
   - `manifest.baked.meta3` describes it. Same levels as the colour pyramid.
   - Options measured: `studies/map2d/hex-meta-options.json`.
2. **startup.json** gains:
   - `weak_name` (per cluster, 1 when `name_overlap < 0.5`), also listed in `columns`.
   - `find`: `{collection key: [[cluster id, share of that collection's pictures in the cluster, x, y], ...]}`, top 30
     by share, the point being the cluster's label anchor.

## 2026-11-29 — pipeline: `baked-4` label rules, family outlines (104M bundles re-baked)

Only the contents of `labels.json` change, plus one new file. Record fields are as before, plus `anchors` on clusters.
- **Cluster names.**
  - `z = [z_fit, z_thumb)` where `z_fit` is the zoom at which the box, centred on the anchor, covers only the
    territory's own hexagons. `z_thumb = log2(14 / sqrt(3)) = 3.0149` (hexagon 14 CSS px wide, the viewer's thumbnail
    switch); also in `labels.json.z_thumb`.
  - There is no thinning between cluster names: each box lies inside its own land, so two cannot overlap.
  - The text is the 1-, 2- or 3-line version that fits earliest (the break is baked).
  - A territory whose name fits only at or after `z_thumb` has `z: null`. The page shows no name for it.
  - `anchors: [[x, y, z_fit], ...]` gives up to 4 points well inside the land (cells at least 60% as deep as the
    deepest, spread out), each with its own `z_fit`. The first is `anchor`. While panning, use any anchor whose `z_fit`
    has been reached and which is on screen.
  - Desktop and phone sets are identical for clusters.
- **Family names.**
  - None in the whole-map view. A screen set's families start at the first zoom (at least whole-map + 0.3) at which,
    in a view centred on the map, at least a third of the families whose anchors are on screen can be shown without
    overlap (greedy by size).
  - A family's name ends at the earliest of: the zoom at which a third of its clusters show their names; the zoom at
    which the family is as wide as the screen; the first zoom at which any shown cluster name would overlap it.
  - Families still do not overlap each other (larger first).
- **`baked/family-outlines.json(.gz)`** = `{version, margin_map_units: 6, families: [{id, rings: [[[x, y], ...], ...],
  vertices, closing_radius}]}`: a smooth hull around each family's territories, outer rings only, at most about 300
  vertices per family, map units.
  - Method: closed with the smallest radius that leaves at most 3 pieces, opened back to 6 map units outside the land,
    Chaikin-smoothed, simplified.
  - Hulls of neighbouring families can overlap a little.
- `startup.weak_name` now follows `clusters[k].name_weak` when present (the renamed clusters are not weak).

## 2026-11-29 — pipeline: `info-1`, per-picture information (104M bundles)

`baked/info/` plus `manifest.baked.info`, built by `pipeline/hexmap/info104.py`.

**Index.** `baked/info/cells.bin` has 16 bytes per cell, in `cells.bin` order: `u16 file, u16 reserved, u32 length,
u64 offset` (little-endian). `file` indexes `manifest.baked.info.files`, a list of URL paths.

**Reading one picture: two range requests.**
1. Read 16 bytes of `cells.bin` at `cell * 16`.
2. Read `length` bytes at `offset` of `files[file]`. That is one gzip member: inflate it.

The inflated text has one JSON object per line. Line i is member i of the cell, in `members.bin` order, so the whole
book of a cell arrives in one fetch (a few KB).

**Sharing between the bundles.** In `monet104-leaf-surgery`, every base cell whose members did not change points at
the base bundle's files (`files_from_base` = how many leading entries of `files` belong to the base bundle). Only
changed and new cells have their own files, so base records are shared, not copied.

**Records.** Keys are short; empty or unknown values are left out. `manifest.baked.info.collections[key]` holds
`{name, description, home, licence, credit, fields: [{key, label, link}], missing}`. The page needs no per-collection
code: show each field with its label, as a link when `link` is true. `missing` states what the sources do not have.

# hexmap-2

## 2026-11-29 — pipeline: `hexmap-2` (the specification is now `docs/hexmap-format.md`; this file stays the change log)

For the viewer (layout as the visualizer's `resolveFile` already reads it):
1. **Members are sharded.** `manifest.files.members = {shards: [{url: "members/0000.bin", bytes}, ...]}` (128 MiB
   pieces; their concatenation is the old `members.bin`). `members.idx` is unchanged (u64 byte offsets into the
   logical file). There is no `members.bin` in a `hexmap-2` bundle.
2. **Every thumbnail store is `kind: "sharded"`** (no `single` blobs): refs are `store << 28 | shard << 14 | row`,
   shards of at most 16,384 rows and 64 MiB. Stores written by the pipeline sit in `<data root>/stores/<map name>/<key>/` and are
   named relative to the bundle (`../stores/<map name>/<key>/{shard:04d}.blob`); existing stores keep their absolute URL
   (`/hunt-lab/data/monet-thumbs128/...`), for `config.rewrite`.
3. **URLs in a manifest are relative to the bundle folder unless absolute**: stores, member shards, and
   `baked.info.files` (an update bundle names its base's info files as `../<base bundle>/baked/info/f<k>.gzm`).
4. `collections[].licence_status` (`clear` | `unclear`), `manifest.names_note` (how the names were made; show it
   instead of a fixed sentence), `clusters[].name_how`.
5. No file a browser fetches exceeds 256 MiB (checked by `python -m hexmap verify`).
6. Bundles from the generic pipeline: `monet104-base` and `monet104-plus8` (MONET 103.6M, plus 8 collections, no
   Places365), in `/data2/hunt-lab/hexmap/`. `monet104-leaf-*` stay until the owner removes them.
7. **Viewer request (checked 2026-11-29 06:40 on a deployed copy):** `visualizer/hexmap/bundle.js:88` rejects any format
   but `hexmap-1`; accepting `hexmap-2` is the only change the page needs (with it, `bl1m` and `monet104-base` open,
   books fill from sharded members and relative stores, records show). The names note is still a fixed sentence:
   please show `manifest.names_note` when present.

## 2026-11-29 (later) — pipeline: credits fields and names; nothing else changed

- `collections[]` and `baked.info.collections[key]` gain `licence_url`, `attribution`, `noncommercial` (bool), and the
  `licence` / `licence_status` wording changed; `manifest.credits_contact` (a placeholder for the owner's takedown
  address). Written by `python -m hexmap credits`: `monet104-base` changed only in `manifest.json(.gz)`.
- `monet104-plus8` was rebuilt so that the 34 label-made names are distinct (e.g. "RxRx3: crispr, compound 3",
  "RxRx1: RPE, HEPG2; HEPG2-02"): `clusters.json`, `baked/labels.json`, `baked/startup.json` and the cluster records
  changed with them; cells, members, stores and per-picture records are byte-for-byte what they were in content.
- `monet104-leaf-base`, `monet104-leaf-surgery` and the 19.3M bundles (`monet-*`, `fixture`, `viewer-*`) are deleted.

## 2026-11-29 — pipeline: `baked-6` cluster labels (owner's rule); questions for the viewer

- Cluster names sit on the territory's centre of mass and show from `labels.json.z_regions` to `z_thumb`, thinned
  only label against label (more pictures first). They overhang water and neighbours by design: the page should drop
  its clamp-to-land and draw each name at `anchor` for `z_min <= z < z_max`.
- `labels.json.z_regions` = log2(5.5 / sqrt(3)) mirrors `RUNGS` (regions `w: 5.5`) in `main.js`. Please read the rung's
  start from `z_regions` (or keep 5.5 in both places) so page and bake agree.
- `anchors` now holds only `[[x, y, z_min]]`. If the page no longer reads it, say so here and the next bake drops it.
- `far-add` stays: "Light the additions" still asks for it (`FAR.needFlags = state.mode === 1`).

## 2026-11-29 — pipeline + page: `baked-7` label wraps and sizes (owner: "less overlap from long text")

- `labels.json` cluster labels gain `scale` (1 or 0.88). The page draws a cluster name with font `13 * scale` px and
  line height `16 * scale` px (`visualizer/hexmap/main.js`, label drawing only; `bundle.js` passes `s`); `box` already
  includes the scale. Missing `scale` = 1, so older tables draw as before. Done by the `release` agent while the viewer
  agent is idle; `npm test` passes.
- `text` may now have up to 4 lines (was 3); the page already draws any number.
- `anchor` may sit up to a quarter of the box's smaller side off the centre of mass (still on the cluster's land).
- The page's `labels4` check compares version strings (`>= 'baked-4'`): fine through `baked-9`; a `baked-10` would
  compare lower. Worth a numeric compare before then.

## 2026-11-29 — pipeline: facets (`baked-8`), the British Library year; for the viewer agent

- `manifest.baked.facets.year` on `bl1m` (local bundle `gsv:/data2/hunt-lab/hexmap/bl1m`, served at
  `/hunt-lab/data/hexmap/bl1m/`): 24 bins (`before 1680`, `1680s` .. `1890s`, `1900 and later`) with `edges`, `bins`
  labels and whole-map `totals` for a histogram; `no_value` 5,291 of 1,080,814.
- `baked/facets/year.bin` (`.gz` 124 KB, listed in `present.gz`): 16,384 cells x 25 u16 (24 bins, then no year). The
  highlight can reuse the "Light the additions" path: per cell share = sum of the selected bins / row sum.
- The book: each record's year is field `y` (`value_field`); no new request.
- Far view: `bl1m` (16,384 cells, 12 blocks) fits the cell budget (700,000 / 250,000), so draw cells at every zoom
  while the filter is on. MONET has no facets (a large map would need per-bin far tiles; see the format doc).

