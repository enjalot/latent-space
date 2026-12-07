# hexmap bundle format (`hexmap-2`, baked `baked-8`, per-picture `info-1`, design `design-1`)

The single specification of what `python -m hexmap` writes and the visualizer reads. The history of each rule is in
`studies/map2d/CONTRACT-CHANGES.md`; this file states the format as it is. Writer: `pipeline/hexmap/writer.py`,
`bake.py`, `info.py`, `thumbs.py`. Reader: `visualizer/hexmap/bundle.js`.

A **bundle** is a folder of static files read by HTTP (whole files and `Range` requests). All binary files are
little-endian. A `.gz` copy (gzip, no `Content-Encoding`) sits beside the files listed below; the page fetches
`<file>.gz` first and inflates it. **No file a browser fetches is larger than 256 MiB**: larger logical files are
sharded (below).

## Grid, zoom, units

- Pointy-top hexagons of circumradius 1, axial `(q, r)` (signed 16-bit). Centre in map units:
  `x = sqrt(3) * (q + r/2)`, `y = 1.5 * r` (x right, y down). `manifest.bounds` is the extent.
- Zoom `z`: CSS px per map unit = `2^z`; a hexagon is `sqrt(3) * 2^z` px wide.
- Coarse level `L` of a cell: cube rounding of `(q / 2^L, r / 2^L)` with ties half up:
  ```js
  function coarse(q, r, L) {
    const s = 1 << L, x = q / s, z = r / s, y = -x - z;
    let rx = Math.floor(x + 0.5), ry = Math.floor(y + 0.5), rz = Math.floor(z + 0.5);
    const dx = Math.abs(rx - x), dy = Math.abs(ry - y), dz = Math.abs(rz - z);
    if (dx > dy && dx > dz) rx = -ry - rz; else if (dy > dz) ry = -rx - rz; else rz = -rx - ry;
    return [rx, rz];
  }
  ```

## URLs inside a manifest

Every URL a manifest names (thumbnail stores, member shards, per-picture files) is either **relative**, resolved against
the bundle's own folder (`members/0000.bin`, `../stores/<map>/bl/{shard:04d}.blob`, `../monet104-base/baked/info/f0.gzm`),
or **absolute** (a path such as `/hunt-lab/data/monet-thumbs128/{shard:04d}.blob`, or a full `https://` URL).
A host maps absolute prefixes to its own locations (the visualizer's `config.js` `rewrite`). `{shard:04d}` is
replaced by the shard number, zero-padded to at least 4 digits.

## Sharded files

A file entry may be an object `{shards: [{url, bytes}, ...]}`: the logical file is the concatenation of the shards in
order. A byte range is read by splitting it at shard boundaries. Used for `manifest.files.members`; any other file
may use it too.

## Top-level files

| file | `.gz` | content |
| --- | --- | --- |
| `manifest.json` | yes | below |
| `cells.bin` | yes | 20 bytes per cell (below), sorted by cluster then `(r, q)` |
| `clusters.json` | yes | array, one record per cluster, ids `0..n-1` in order |
| `families.json` | yes | array, one record per family, ids `0..n-1` in order |
| `members.idx` | no | u64 byte offsets into the logical members file, one per cell plus one |
| `members/{k:04d}.bin` | no | shards of the logical members file (`manifest.files.members`) |
| `lod{1..4}.bin` | yes | continent levels (below) |
| `atlas/{px}/{bq}_{br}.webp` | no | level-0 sheets |
| `atlas/{px}/L{L}/p{page}.webp` | no | continent-level sheets |
| `baked/...` | | baked files (below) |
| `README.md` | no | what was built, counts |

**`cells.bin` record (20 bytes):** `i16 q, i16 r, u16 cluster, u16 count, u32 rep_ref, u8 r, u8 g, u8 b` (mean
colour of the representative's thumbnail), `u8 flags` (1 holds arrivals, 2 in a new cluster), `u8 arrival_share`
(0..255), `u8 collection` (dominant, index into `manifest.collections`), `u8 packing` (0..255, 255 = its pictures sat
tightest on the 2D map, by rank over base cells), `u8 reserved`. Cell index = record index.

**Members (8 bytes per picture):** `u32 ref, u8 collection, u8 slot, u16 reserved`. The pictures of cell `i` are
bytes `members.idx[i] .. members.idx[i+1]` of the logical file, in slot order: Morton order of their 2D map positions
over the cell's bounding box, base pictures first, then pictures that arrived in an update (their own Morton order).
`slot` = rank in the cell, clipped at 255.

**`clusters.json` record:** `id, name, name_overlap, family, n, n_cells, cell_start` (index of its first cell),
`state` (`base` | `new`), `collection_mix` (`{key: pictures}`), `label` ([x, y], the cell deepest inside the
territory), `rep` (up to 9 refs); optional `name_from`, `name_how` (`carry`, `labels`, `api`, `ollama`,
`placeholder`, `base`), `name_weak` (1 = the name is a weak guess).

**`families.json` record:** `id, name, n, n_clusters, label, bbox` ([x0, y0, x1, y1]), `clusters` (ids).

**Continent levels `lod{L}.bin`:** same 20-byte records, one per (coarse hexagon, cluster) group at level `L`
(groups never mix clusters), sorted by cluster then key; `q, r` on the level's own lattice (centre =
`2^L * (sqrt(3) * (q + r/2), 1.5 * r)`); `count` summed (saturating at 65,535); representative and colour from the
member cell nearest the group's centre (ties: the fuller cell); flags OR; arrival share count-weighted; collection
count-weighted dominant; packing mean. Sheet: record `i` is slot `i % 256` of page `i // 256`; slot `s` at column
`s % 16`, row `s // 16` of `atlas/{px}/L{L}/p{page}.webp`.

**Level-0 atlas:** cell `(q, r)` is in block `bq = floor(q / 16)`, `br = floor(r / 16)`, at column `q - 16 bq`, row
`r - 16 br` of the 16 x 16 sheet `atlas/{px}/{bq}_{br}.webp`; `px` = each of `atlas.sizes` (32 and 96; `bl1m` also
192, for large hexagons and high-density screens; continent pages come in the same sizes); empty slots transparent.

## `manifest.json`

`format: "hexmap-2"`, `name`, `title`, `layout: "leaf"`, `n_rows`, `n_cells`, `n_clusters`, `n_families`, `bounds`,
`grid`, `collections`, `files: {members: {shards}}`, `members: {index, record, records, layout}`, `thumb_stores`,
`atlas: {block, sizes, blocks}`, `lod: [{level, records, pages, file, atlas, addressing}]`,
`cells_per_picture_stats`, `scores`, `built`, `names_note`, and after baking `baked` (below).

**`collections[i]`:** `id` (= i), `key`, `name`, `n`, `kind` (`base` | `near` | `far`), `placement` (additions:
`docked` | `island` | `beside an earlier island`), `colour`, `licence` (the source's terms in words), `licence_status`
(`clear` | `unclear` | ...), `commercial_ok`, optional `credit`, `home`, `description`.

## Thumbnail stores

`ref` (32 bits) = `store << 28 | shard << 14 | row`: `store` = `thumb_stores.stores[].id` (0..15), `shard`, `row` <
16,384. Every store is `kind: "sharded"`: `blob` and `offsets` are URL templates with `{shard:04d}`; the offsets file
holds u64 byte offsets (rows + 1). A picture = two range requests: 16 bytes of the offsets file at `row * 8`, then the
blob range `[off[row], off[row+1])` (empty = no thumbnail). WebP or JPEG, longest side up to `px` (MONET 128; the
British Library, RxRx1, NCT-CRC and RxRx3 256: their sources' own files, not re-encoded; Prelinger, Galaxy Zoo 2, NIH
ChestX-ray14 and Quick, Draw! 128). Stores live outside the bundles
(`<data root>/stores/<map name>/<key>/`, a shared folder such as `stores/shared/bl-256/` used by both `bl1m` and
`monet104-plus8`, or an existing store elsewhere) and are shared by every bundle that lists them.

## Baked files (`baked/`, `manifest.baked`, version `baked-4`)

Added by `bake.py`; nothing above changes. `manifest.baked = {version, block: 128, locate_cell: 8, far: {...},
screens, files, bytes, timing, meta, meta3, startup, ...}`.

- **Blocks** `baked/blocks.json`: cell `(q, r)` is in block `(floor(q / 128), floor(r / 128))`. Per block (listed in
  `(br, bq)` order): `id, bq, br, bounds` (map units), `n_cells, clusters`, byte ranges `[off, len]` into
  `cells.blk.bin` (`cells`), `cells.blk.idx` (`idx`), `borders.cluster.bin` (`borders_cluster`), `borders.family.bin`
  (`borders_family`), `locate.bin` (`locate`), and `gz: {cells, idx, borders_cluster, borders_family}` ranges into the
  `.gzm` files (one gzip member per block; inflated bytes = that block's range of the plain file; length 0 = nothing).
- **Cells by block** `cells.blk.bin` (the 20-byte records regrouped by block, original order inside a block) and
  `cells.blk.idx` (u32 per record: its index in `cells.bin`).
- **Borders** (`borders.cluster.bin`, `borders.family.bin` per block; `borders.far.bin` whole map): polylines, each a
  12-byte header `u32 n_vertices, u32 id, u8 flags, u8 kind (0 cluster, 1 family), u16 reserved` then `n` x
  `(f32 x, f32 y)`. Flags: 1 closed loop, 2 the start continues in another block, 4 the end does (butt ends there).
  The territory is on the left of the direction of travel. Vertices are on the corner lattice (`x = X sqrt(3)/2`,
  `y = Y/2`, X, Y integers). Family borders outline the family's land grown by one hexagon. `borders.far.bin`:
  loops simplified by Ramer-Douglas-Peucker at 1.5 map units, loops under 3 map units dropped.
- **Far pyramids** `far/{t}/{x}_{y}.webp` (RGBA lossy, water transparent), `far-add/` (lossless: R arrival share, G
  255 in a new cluster, B 255 holds arrivals, A land), `far-meta/` (lossless: R dominant collection, G
  `255 log1p(count) / log1p(count_p995)`, B arrival share, A land share), `far-meta3/` (512 px tiles of the same area,
  quantised: G 16 steps, B 8, A 4, R exact). The frame is `[-H, H]^2`, `H = manifest.baked.far.frame_half` (a power
  of two); level `t` has `2^t x 2^t` tiles of 1024 px; tile `(x, y)` covers `[-H + x s, -H + (x+1) s)` in both axes,
  `s = 2H / 2^t`; `z = log2(1024 2^t / 2H)` (`z_of_level`); only tiles with land exist (`far.tiles`). The deepest
  level is the first where a hexagon is 3 px wide; coarser levels are 2 x 2 box filters.
- **Locate** `locate.bin`: per block, a 16 x 16 u16 grid (row-major by `floor((r - 128 br) / 8)`, then
  `floor((q - 128 bq) / 8)`) of the cluster with most cells in that square, `0xFFFF` = none.
- **Fits** `fits.json`: `{clusters: [{id, bbox, centre}], families: [...]}` in map units.
- **Labels** `labels.json`: `{version, zoom, fonts, margin_px, screens, z_regions, z_thumb, stats, labels: [{kind:
  family | cluster, id, text: [lines], anchor: [x, y], anchors, box: [w, h] CSS px, scale, size, width, z: {desktop:
  [z_min, z_max] | null, phone: ...}}]}`. Show a label when `z_min <= z < z_max`; `null` = never; phone set below 700
  CSS px. Named zooms, shared with the page: `z_regions = log2(5.5 / sqrt(3))` (the page's Regions rung: hexagons 5.5
  CSS px wide) and `z_thumb = log2(14 / sqrt(3))` (thumbnails from hexagons 14 px wide).
  - Clusters (baked-7): the anchor starts at the centre of mass of the territory's cells (or its cell nearest that
    point when the point is not on the territory). The line breaks (1 to 4 lines, at spaces or after a hyphen or slash,
    never after a short function word), the size and a shift of the anchor (at most a quarter of the box's smaller
    side at the middle of the regions range, towards the territory's deepest cell or on two rings, staying on its own
    land) are chosen together to fit the land around it: lowest share of the text area on other clusters' land plus 0.4
    x the share on water (mean of the start, middle and end of the regions range), with small penalties for more
    lines, uneven lines, a short orphan last word and the shift. `scale` is 1 or 0.88: draw the name's font, line
    height and padding at that fraction (`box` already includes it); 0.88 is used only when it removes at least half of
    a > 3% overhang onto other clusters' land. Pages reading an older table take `scale` as 1. A name need not fit inside its land. Range `[z_regions, z_thumb)`, thinned only against other cluster names: by
    pictures (most first), a name that would overlap one already placed starts at the zoom where they separate (null
    if that is at or after `z_thumb`). Desktop and phone sets are identical (overlaps between labels do not depend on
    the screen). `anchors` holds the anchor alone, `[[x, y, z_min]]` (kept for older pages; nothing to slide to).
  - Families (unchanged since baked-4): none in the whole-map view; from the first zoom where a third of the
    on-screen families fit, until a third of the family's clusters show names, the family is as wide as the screen,
    or the first zoom at which a cluster name then shown would overlap it: a family name yields to cluster names.
  - Reference fonts: DejaVu Sans Bold 13 px (clusters), DejaVu Serif 15 px upper case, tracking 0.2 em (families),
    bundled in `pipeline/hexmap/fonts/`.
- **Family outlines** `family-outlines.json`: `{version, margin_map_units, families: [{id, rings, vertices,
  closing_radius}]}`, smooth hulls around each family's land.
- **Startup** `startup.json`: columnar per cluster (`family, n, n_cells, state` 0 base 1 joined 2 new, `collection`,
  `weak_name`), `families`, `find: {collection key: [[cluster, share, x, y], ...]}` (top 30), `record_offsets` into
  `clusters.rec.gzm` (one gzip member per cluster record).

## What exists: `manifest.baked.present` (baked-5)

**Rule: the page never requests a file the bundle has not told it exists.** Every file is either always present
(the top-level files, every baked file named in `manifest.baked`, member shards, store shards named by refs) or listed:

- `present.far`, `present["far-add"]`, `present["far-meta"]`, `present["far-meta3"]`: per pyramid, `{level: [id, ...]}`
  with `id = y * 2^level + x`, sorted, for the tiles that were written (only tiles holding land are). A tile not
  listed is open water: draw nothing, request nothing. (About 3 KB for the 104M bundles.)
- `present.gz`: the files, relative to the bundle, that have a `.gz` copy beside them. Every file the page fetches
  whole has one in a baked-5 bundle (`manifest.json`, `clusters.json`, `families.json`, `cells.bin`, `lod{L}.bin`,
  `baked/{startup,fits,labels,blocks,family-outlines}.json`, `baked/{locate,borders.far}.bin`), so the page asks for
  `<file>.gz` exactly when listed and the plain file otherwise.
- Atlas sheets exist for every block of `manifest.atlas.blocks` (level 0) and every page of `manifest.lod[L].pages`;
  a per-picture record with `length` 0 is not fetched; `baked.family_outlines` names its file when it exists.

Bundles without `present` (baked-4 and older) are read as before: a far tile or `.gz` that answers 404 is treated as
absent and not asked again.

## Per-picture information (`baked/info/`, `manifest.baked.info`, `info-1`)

- `baked/info/cells.bin`: 16 bytes per cell in `cells.bin` order: `u16 file, u16 reserved, u32 length, u64 offset`.
- `file` indexes `manifest.baked.info.files` (URLs, relative or absolute as above). The bytes
  `[offset, offset + length)` of that file are one gzip member: UTF-8 text, one JSON object per line, line `i` =
  member `i` of the cell (members order). Files are at most 64 MiB.
- An update bundle points base cells whose members did not change at the base bundle's files (`files_from_base` =
  how many leading entries are the base's), so base records are stored once.
- `manifest.baked.info.collections[key] = {name, description, home, licence, licence_status, credit, fields:
  [{key, label, link}], missing}`: show each field of a record with its label, as a link when `link` is true.

## Facets (`baked/facets/<key>.bin`, `manifest.baked.facets`, baked-8)

A facet is a per-picture value from a collection's metadata that the page can filter on (so far `kind: number`, e.g.
the British Library year of publication). Declared in the map's config (`[[facets]] key, label, field, kind, bins,
coverage, collections, clean_field`); written by `python -m hexmap facets` after `info` (`pipeline/hexmap/facets.py`).

- `manifest.baked.facets[key] = {label, kind, field, value_field, parse, edges, bins, open_ended, rule, coverage,
  collections, file, dtype, layout, totals, no_value, pictures, saturated_cells, per_collection}`.
  - `edges` E (ascending, n + 1 numbers) make `n + 2` bins: bin 0 is `v < E[0]` ("before ..."), bin `i` is
    `E[i-1] <= v < E[i]`, the last is `v >= E[-1]` ("... and later"); `bins` are their display labels.
    `rule: decades` = decades clipped to the range holding `coverage` (0.995) of the pictures with a value.
  - `totals[i]`: pictures of the whole map in bin `i` (for a histogram under the slider); `no_value`: pictures with
    none; `pictures` = their sum = the map's pictures.
- `file` (`baked/facets/<key>.bin`, with a `.gz` copy listed in `manifest.baked.present.gz`): cells in `cells.bin`
  order, each `len(bins) + 1` little-endian u16: the cell's pictures in each bin, then its pictures with no value.
  Counts saturate at 65535 (`saturated_cells` says how many cells hit it; a cell holds at most 65535 pictures in
  `cells.bin`, so 0 in practice). For bins `[a, b]` the share of a cell inside is `sum(row[a..b]) / sum(row)`.
- Per picture: the value is in the cell's info records (field `value_field`, see "Per-picture information"), so the
  book reads it with the same two requests it already makes (the 16-byte index entry, then the gzip member).
- Parsing (`parse_number`): a number as it is if in 1000..2099; a string's first 4-digit number in 1000..2099
  (`"[1871]"` 1871, `"c. 1880"` 1880, `"1850-1860"` 1850); anything else (`"n.d."`, `"Unknown"`, `"18--"`, none) has no
  value. If the raw values are not all clean numbers the config sets `clean_field`, and the info step writes the
  parsed value into that record field (`value_field`); otherwise `value_field` is the raw `field`.
- **Category facets** (`kind: "category"`, text-1 maps and any other): the value is a record field holding a label
  (OpenAlex `f`, the field of study). `manifest.baked.facets[key] = {label, kind: "category", field, value_field,
  values: [label, ...] (most pictures first; at most `max_values`, default 64, the rest counted under "Other" when
  present as the last value), totals, no_value, pictures, file, dtype, layout}`; the file holds per cell
  `len(values) + 1` u16: the cell's pictures with each value, then those with none. A selection is any subset of
  `values`; the share of a cell inside is the sum of the chosen columns over the row's sum.
- **Facets together** (`manifest.baked.facets_joint`, `joint-1`; written when a map has two or more facets unless
  `facets_joint = false`): exact counts of pictures by their column in every facet at once, so a selection in
  several facets is counted, not estimated. `{version, keys, radix, index: "baked/facets/joint.json", far, bytes}`.
  A picture's `code` = sum over `keys` of `column[key] * (product of the radix of the keys before it)`; a facet's
  columns are its bins or values in order, the last one "no value" (`radix[i]` = its column count).
  - Far view: `baked/facets/joint.far.bin` (`.gz` in `present.gz`), little-endian: `u32 groups, u32 pairs, u32 level,
    u32 0; i16 Q[groups]; i16 R[groups]; u32 total[groups]; u16 pairs_per_group[groups]; u16 code[pairs];
    u32 count[pairs]`. A group is the cells sharing one level-`level` coarse hexagon `(Q, R)` (the `coarse` rule above,
    level 2 = about 16 cells; centre `2^level` x the hexagon centre). Enough for the far view and for map-wide totals
    of any selection; a few megabytes whatever the number of pictures.
  - Cells: `baked/facets/joint.blk.gzm`, one gzip member per block (`joint.json` `blocks.ranges[i] = [offset,
    length]`, block ids in order): `u16 pairs[cells of the block]` (cells.blk order), then each cell's pairs
    `(u16 code, u16 count)`, codes ascending. Fetched for the blocks in view once cells are drawn.
  - A page that reads these needs neither `baked/facets/<key>.bin` nor `cells.bin` for filtering.
- Far view: the far-meta tiles cannot carry an arbitrary range. A map whose cells all fit the page's cell budget
  (700,000 desktop, 250,000 phone; `bl1m` has 16,384 cells in 12 blocks, 0.2 MB of `cells.blk.bin.gz`) can draw cells
  at every zoom while a facet filter is on. A larger map (`monet104-plus8`: 1,076,854 cells) would need per-bin far
  tiles: for each bin (or each cumulative bin range, so a range is a difference of two tiles) a pyramid like
  `far-meta` holding per pixel the share of pictures in that bin, i.e. about `len(bins)` times the far-meta bytes
  (24 bins x 145 tiles for MONET), and the page summing the bins of the selected range per pixel. Not built: a facet
  on a large map is drawn only from the cell zoom on.
## Work locator (`baked/work_locate/`, `manifest.baked.work_locate`, `work-locate-1`)

Add-only, for maps of works with ids (OpenAlex): where a work is on the map, for the page's paper search. Made from the
bundle's own `manifest.baked.ids` (5-byte ids in members order), `members.idx` and `cells.bin` by
`python -m hexmap.design locate <bundle>` (`pipeline/hexmap/design_locate.py`); nothing else changes.

- `baked/work_locate/index.json`: `{version: "work-locate-1", n_works, record_bytes: 12, block_records: 2048,
  block_bytes: 24576, n_blocks, min_work_id, max_work_id, blocks_file, shards: [{file, bytes, block_start, blocks,
  records}], source: {bundle, n_rows}}`; file paths are relative to the bundle (or absolute URL paths).
- `blocks.u64`: little-endian u64 per block, the block's first work id (a binary search finds a work's block).
- `s{k}.bin`: records sorted by work id, 8192 blocks per shard: `u40 work id, u24 cell (index in cells.bin), i16 q,
  i16 r`. The page reads one 24 KB block per work by range request.
- `manifest.baked.work_locate = "baked/work_locate/index.json"` names it (the page searches only where it is named;
  a map's config may still name one, `maps[].search.workLocate`, for a bundle that has none). Search settings (`manifest.search`: `smr_base`, `smr_home`,
  `smr_ask`, `openalex_base`, `default_k`) are optional; the page has defaults.

## Text maps (`manifest.kind = "text"`, `manifest.baked.text`, `text-1`)

A map of titled rows with no pictures (`[map] kind = "text"`; writer `pipeline/hexmap/text.py`). Everything above holds
except:

- **No pictures.** `thumb_stores.stores` is `[]`, `atlas.sizes` and `atlas.blocks` are `[]`, `lod` is `[]`, and no
  `lod{L}.bin` or `atlas/` exists. A member's `ref` is its row number in the (single) collection; `rep_ref` is the row
  nearest the middle of the cell. The page draws no thumbnails, sheets or previews and requests none.
- **Colour is density.** A cell's `r, g, b` in `cells.bin` (and so the far pyramid) is its rows-per-cell on
  `manifest.text.ramp`: `{scale: "log", name, count_lo, count_p995, count_max, count_median, stops: [[position, "#rrggbb"], ...], type}`,
  position = `(log(count) - log(count_lo)) / (log(count_p995) - log(count_lo))` clipped to 0..1 (`count_lo` = the count
  2% of cells stay under, 1 when absent), linear RGB between stops. `type: "light"` (or `"dark"`), when present, says
  every colour of the ramp carries that one colour of type at 4.5:1 or better: the page then writes all cell text in
  it instead of choosing per cell (ramp `ember`; `[text] ramp`, and `python -m hexmap recolour` for a built bundle). The page shows the ramp as a
  legend and draws cells with the stored colour at every zoom.
- **Four depths of names.** Families and clusters as above (`labels.json`; cluster names end at `z_thumb`). Then:
  - **Districts** `baked/districts.json` (`.gz`): `{version, z: [z_district, z_cell], font, margin_px, stats,
    districts: [{id, name, text: [lines], anchor: [x, y], box: [w, h] CSS px, n, n_cells, z_min}]}`, ids `0..n-1` in
    order. A district is the set of cells under one node of the coarsest centroid level (about 30 cells). Show a
    district's name at its anchor when `z_min <= z < z_cell` (`z_min` null = never; names were thinned name against
    name, most rows first). Reference font: DejaVu Sans Bold 11 px, line 13 px.
  - **Cell text** `baked/celltext.gzm`: one gzip member per block of `blocks.json`; member `i` is the byte range
    `baked/text.json` `celltext.blocks[i] = [offset, length]` (block ids in order). Inflated: UTF-8 JSON
    `{t: [text], d: [district id], m: [0 | 1]}`, one entry per cell in the order of the block's records in
    `cells.blk.bin`; `m` = 1 where a text model wrote the text (otherwise it was made from terms shared by the cell's
    titles, or is the cut first title of a cell with nothing shared). From `z_cell` (hexagons 76 CSS px wide) the page
    writes each cell's text on its hexagon with its count under it.
- **Titles** are the per-picture records (`baked/info/`, unchanged): line `i` of a cell's member = the record of its
  member `i` (`t` title and the collection's other `fields`). A hover reads the same range as the opened list.
- `manifest.baked.text = {version, index: "baked/text.json", districts, z_district, z_cell, cells_by_model,
  district_stats, bytes}`; `baked/text.json` (`.gz`) adds `celltext: {file, blocks, member}`. Both `.json` files are
  in `present.gz`.

## Design additions (`manifest.design`, `design-1`)

Data for the 2D map's new design (`experiments/hexmap-design/`, `experiments/hexmap-color/`): a coast distance field,
sets a visitor can colour by, and picker thumbnails. Written by `python -m hexmap.design all <bundle>`
(`pipeline/hexmap/design*.py`) from a finished bundle's own files. **Not a baked version bump**: `manifest.baked` and
every existing file are unchanged; the step only adds files under `baked/design/` and the top-level manifest key
`design` (then rewrites `manifest.json.gz`). A page that does not know `design` works as before; a page that does
checks `manifest.design.version === "design-1"`. `bake.py` keeps the top-level key when it re-bakes, but a re-bake
changes the far tiles, so run `hexmap.design all` again after one (`design.made_from` records the `baked.version` and
far frame it was made from; the page may ignore `design` if they differ from `manifest.baked`).

`manifest.design = {version, made_from: {baked_version, frame_half, far_levels}, coast, sets, thumb, density, present,
bytes, timing}`.

### What exists: `design.present`

The same rule as `manifest.baked.present`: the page never requests a tile the bundle has not listed.
`design.present[pyramid] = {level: [y * 2^level + x, ...]}` (sorted) for the pyramids `coast` and `set:<key>` (one per
set). Kept beside, not inside, `baked.present` because `bake.py --index-only` rebuilds that one from its own four
pyramids. Whole files named below always exist; the `.json` files have a `.gz` copy, listed in `design.present.gz`.

### Coast distance field (`baked/design/coast/{t}/{x}_{y}.webp`, `design.coast`)

The signed distance from every point to the coast, in map units (hexagon circumradius = 1), for coast contours and
water bands at fixed map distances drawn by the shader (`experiments/hexmap-design/themes/system.js`: contours at 24,
12, 6 ... map units, each shown while 5 to 44 px from the coast).

- **Land** = the union of the bundle's hexagons (every cell of `cells.bin`, exact hexagon outlines); water = everything
  else, including the water between territories. Distance is Euclidean to the nearest point of the land's outline:
  positive in water, negative on land.
- **Tiling**: exactly the far pyramid's frame and addressing (`[-H, H]^2`, `H = baked.far.frame_half`, level `t` has
  `2^t x 2^t` tiles of 1024 px, tile `(x, y)` covers `[-H + x s, -H + (x + 1) s)`, `s = 2H / 2^t`, y down), with levels
  `0 .. design.coast.levels - 1`, one deeper than the far pyramid: the deepest is the first whose texel is at most 0.3 map
  units (`design.coast.texel` = its texel; 0.25 for every current bundle: far level `tmax + 1`; contours read from it
  are within 0.07 map units of the exact ones at p99 near the coast, under a pixel up to 15 px hexagons and 1.6 px at
  38 px; `--texel 0.15` adds a level at 0.125 for half the error and about 3x the bytes). Texel `(i, j)` of a
  tile is the value at the centre of that pixel. Sample with linear filtering and clamp-to-edge; magnify the deepest
  level beyond it (a distance field stays smooth under bilinear magnification).
- **Encoding** (lossless WebP, grey: R = G = B = v, A = 255; read R): coast at `v = 64`;
  water `d = 32 * ((v - 64) / 191)^2` for `v >= 64`; land `d = -4 * ((64 - v) / 64)^2` for `v < 64`. So water is
  clamped at 32 map units (`v = 255`, the outermost contour 24 plus a margin) and land at -4 (`v = 0`). The square root
  spends the steps near the coast: a step is 0.014 map units at d = 0.1, 0.05 at 1.5, 0.2 at 24. In GLSL, with `f` the
  sampled R in 0..1: `float u = f * 255.0 - 64.0; float d = u >= 0.0 ? 32.0 * (u / 191.0) * (u / 191.0) : -4.0 * (u / 64.0) * (u / 64.0);`.
  Interpolate the raw `f` (as the hardware does), then decode.
- **Absent tile** (not in `design.present.coast`): water at least 32 map units from land everywhere (`v = 255`): draw no
  contour, request nothing. Tiles wholly on land deeper than 4 units are present (constant 0, about 100 bytes).
- **Making**: the deepest level is computed per tile with a border of 32 map units plus 2 texels (so no seams): an exact
  Euclidean distance transform on the hexagon raster gives each texel its nearest land (or water) texel; the distance is
  then measured exactly to the hexagon of that texel and its six neighbours (a hexagon distance function), so it is the
  distance to the true hexagon outline, not to pixel centres. Coarser levels are 2 x 2 means of the decoded distances
  (an absent child counts as 32), re-encoded.
- `design.coast = {file, tile_px: 1024, levels, z_of_level, texel, encoding: {coast_v: 64, water_max: 32, land_max: 4},
  tiles, bytes}`; `z_of_level[t] = log2(1024 2^t / 2H)` as for the far pyramid.

### Sets (`design.sets`, `baked/design/sets.json`, `baked/design/sets/`)

A **set** is a way of grouping a map's items that a visitor can choose to colour by: `kind: "collection"` (the
collections of a map with more than one: each item's collection byte) or `kind: "facet"` (a facet of
`manifest.baked.facets`, regrouped). At most **12 groups** per set: an unordered set keeps its 11 largest values (by
items over the whole map) and puts the rest in a last group `other: true`; an ordered set (number facets, and category
facets whose values are numeric ranges such as durations or `<250`, `1k–2k`, `2k+`) merges adjacent bins, smallest adjacent pair first, until 12
remain. Items with no value form no group ("no group": a facet's `no_value`; never for collections).

- `manifest.design.sets` = list of `{key, label, kind, source, ordered, groups: [{id, label, n, other?}], no_group:
  {label, n}, n_items, files: {far, cells, table?}, tiles, bytes, counted?}`; `counted` (collection sets) says how:
  from the members when they hold every row; else (the 1B+ text maps keep 120 to 150 sampled members per cell) solved
  exactly per cell from each cell's total (the row sums of a facet with no saturated entry), facets whose value columns
  sum to the items of some collections (`domain`: FineWeb, or FineWeb + fineweb2) and, for a growth bundle, its base
  bundle's counts (same cells; `python -m hexmap.design sets <bundle> --base <base bundle>`); checked: no negative
  count, each collection's total = its manifest `n`. `dtype` is `<u2`, or `<u4` when a cell holds more than 65,535
  items of a group (`max_cell`; the 1.14B and 2.17B maps hold 119,210 OpenAlex works in one cell); `key` is `collection` for collections, else the
  facet key; `source` is `"collections"` or `"facets.<key>"`; group `id` = index (0 .. G-1, G <= 12); `n` = items in
  the group over the whole map. Group order: ordered sets in their natural order; unordered by size, largest first,
  `other` last. This is the order the palette is assigned in.
- `baked/design/sets.json` (`.gz`): `{version, sets: {key: {columns, blocks, adjacency}}}`:
  - `columns`: for each source column (a facet's bins or values in order, then its no-value column; for collections the
    collection ids), the group id it is counted in (-1 = no group).
  - `blocks[i] = [offset, length]`: the gzip member of block `i` (ids of `baked/blocks.json`) in `files.cells`.
  - `adjacency`: `G x G` (row-major) counts of neighbouring cell pairs (the 6 lattice neighbours, each pair once)
    whose dominant groups are `i` and `j`; the diagonal counts same-group pairs. For the palette: give the pairs with
    the largest off-diagonal counts the most different colours (unordered sets; ordered sets use their ramp).
- **Cells by block** `files.cells` = `baked/design/sets/<key>.blk.gzm`: one gzip member per block; inflated = `dtype`
  (u16 or u32) `[n_cells of the block][G + 1]`, cells in the block's `cells.blk.bin` order, columns the groups then "no group".
  Counts are exact (a cell holds at most 65,535 items).
- **Cells in `cells.bin` order** (collection sets only; facets already have `baked/facets/<key>.bin`, regroup it with
  `columns`): `files.table` = `baked/design/sets/collection.bin` (`.gz` in `design.present.gz`), `dtype [n_cells][G + 1]`.
- **Far view** `files.far` = `baked/design/sets/<key>/{t}/{x}_{y}.webp`: lossless RGBA, the far pyramid's tiling and
  levels (`0 .. baked.far.levels - 1`, 1024 px; listed in `design.present["set:<key>"]`), for drawing group outlines
  (edges where R changes between neighbouring texels; sample R with `texelFetch` or nearest filtering, never linear) and
  value-suppressed fills with no cell data:
  - R: the dominant group id (0 .. G-1); 255 on land whose items have no group; 0 in water.
  - G: purity = the dominant group's items / all items of the pixel (no-value items included), 16 steps:
    `round(15 * share) * 17`.
  - B: count, as `far-meta3` G (far-meta's `255 log1p(count) / log1p(count_p995)`, 16 steps).
  - A: land share, 16 steps (`round(15 * share) * 17`; 255 on land at the deepest level, 0 in water).
  - The deepest level holds each cell's own values (exact hexagons, 3 px wide). A coarser texel sums the per-group
    items of the deepest-level texels under it (each cell weighted by the texels it covers): R = argmax, G = that
    group's share; B the mean over land texels; A the land share. So ids are never averaged and a coarse texel's
    dominant group is the true majority of the area it covers.
- **Palette**: not baked. The study's search (`experiments/hexmap-color/colour.js`, `categorical('optimised', G, mode,
  [water, land, space])` for unordered sets, `ordered('quarters', G, mode)` for ordered ones: its "automatic" choice)
  takes 4 to 10 ms in node for 4 to 12 colours, and is deterministic. The page assigns its colours to groups so that
  `adjacency`'s heaviest pairs get the most different colours.

### Set presence and timeline strength (`design.presence`; `baked/design/sets/<key>-presence/`, `collection-strength/`)

The set far tiles store each texel's dominant group, so a group that is a minority everywhere (Prelinger on MONET plus
8, a thin month on a timeline) cannot be found far out. A **presence** pyramid per set says which groups occur at all:

- `baked/design/sets/<key>-presence/{t}/{x}_{y}.webp` for every set (listed in `design.present["presence:<key>"]`):
  lossless RGBA, the set's far pyramid's frame, levels and tile set (1024 px, levels `0 .. baked.far.levels - 1`).
  Bit `g` of the 16-bit mask `R | G << 8` is set when **some cell under the texel holds at least one item of group
  `g`** (group ids as `design.sets[].groups`; sets have at most 16 groups; a timeline set with more than 16 months
  would need a wider tile). B = 0; A = 255 where the texel holds land, 0 in water (read the bits only where A > 0).
  Deepest level: the cell under each texel (the same pixel-to-cell rule as every far tile); coarser levels: the OR of
  the 2 x 2 texels below, so a bit is set exactly when some deepest-level texel under it, i.e. some cell under it,
  holds the group. Exact at every level: a group present anywhere in a texel's area is never lost. (A cell is under a
  texel when it covers a deepest-level pixel centre inside it; every cell covers several, so none is missed.)
- **Strength, timeline sets only** (`design.presence.strength`): `baked/design/sets/collection-strength/{t}/{x}_{y}.webp`
  (listed in `design.present["strength:collection"]`), lossless RGBA, same tiling: 2 bits per month `m` at bit `2m`
  of `R | G << 8 | B << 16` (up to 12 groups): 0 none, 1 few, 2 some, 3 many, by that month's own distribution of
  per-cell counts (cells with any work of month `m`: at most its 33rd percentile = few, at most its 67th = some, above
  = many; the thresholds are in `design.presence.strength.thresholds[m]`). A per cell as above. Coarser levels: the
  largest strength of the 2 x 2 per month (so a texel shows the strongest cell under it). "Light by count" far out
  can use it: as of month `m`, a texel's strength for months `1..m` (largest, or summed and clipped) matches the cell
  view's per-cell rule at the level of these three steps.
- `design.presence = {version: "presence-1", sets: {key: {file, groups, tiles, bytes}}, strength: {set, file,
  thresholds, tiles, bytes} | null, rule}`. Written by `python -m hexmap.design presence <bundle>` after `sets`.

### Picker thumbnails (`baked/design/thumb-{dark,light}.webp`, `design.thumb`)

The whole map, land only, on a transparent background, for the dataset picker's card on either mode's water:
`design.thumb = {dark: {file, w, h, bytes}, light: {...}, bbox: [x0, y0, x1, y1] (map units shown), look, ramp,
picture_tuning}`. 320 px wide (a card about 160 CSS px wide at 2x), height by the land's aspect (at most 320),
fitted to the bounding box of all land with a 4% margin; lossy WebP with alpha, under 40 KB; no text in the image.
Per pixel: land share = the larger of 4 x 4 area samples and (cells whose centre falls in it) x hexagon area / pixel
area, so no island is lost; alpha = sqrt(share), at least 0.45 on any pixel holding land (the map's shape reads at card
size, where territories are under a pixel). Colour: picture maps, the mean of the cells' colours tuned per
`visualizer/hexmap/tuning.json` (see "Tuned far colour"), except that the light thumbnail caps luminance at 0.62
(`picture_tuning.thumbnail_overrides`: pale engravings otherwise sit at the water's lightness); text and audio maps, the cells'
mean density position, stretched over the occupied pixels' 2nd to 99th percentile onto `ramp[mode]`: the mode's
density ramp continued one step brighter (dark) or deeper (light), since no type sits on a thumbnail. The card's
title, item count and kind come from the manifest (`title`, `n_rows`, `kind`).

### Shared density bounds (`design.density`)

`design.density = {scale: "map", count_lo, count_hi}`: the map's 2nd and 99.5th percentile of count per cell, for the
design system's shared density scale `cw = clamp((ln count - ln count_lo) / (ln count_hi - ln count_lo), 0, 1)`.
On the far tiles count comes from far-meta (or far-meta3) G: `count = exp(G / 255 * ln(1 + count_p995)) - 1`.

### Tuned far colour (`baked/design/far-{dark,light}/`, `design.far_tuned`; picture maps)

The approved far look for picture maps is "one colour per cell, tuned for the mode", and count is not in the fill.
The tuning is nonlinear (a luminance floor in dark mode, a cap in light mode), so tuning the existing far tiles'
averaged colour in the shader differs from tuning each cell (up to about 40/255 in light mode; 1.5 to 4.6 mean and 7
to 17 p99 per channel, measured below). Hence two baked pyramids with the tuning applied **per cell before
averaging**, one per mode. No single pyramid recovers both modes exactly (the floor and the cap act on different
cells, so even raw mean plus per-mode corrections needs six channels), so two are the smallest exact form.

- **Constants: `visualizer/hexmap/tuning.json`**, read by the bake (`pipeline/hexmap/design_far.py`) and meant to be
  imported by the page for the cells' shader, so cells and tiles cannot drift; `design.far_tuned.tuning` records the
  values a bundle was baked with (compare it with the page's copy). Per cell, colours 0..1 (`cells.bin` r, g, b / 255),
  `lum(c) = dot(c, tuning.lum)`:
  `c = mix(vec3(lum(c)), c, saturation)`; if `lumFloor > 0` and `lum(c) < lumFloor`: `c = min(1, c * lumFloor /
  max(lum(c), floorMinLum))`; if `lumCeil > 0` and `lum(c) > lumCeil`: `c *= lumCeil / lum(c)`; `c = mix(c, tint,
  tintMix)`. Now: dark saturation 0.92, floor 0.3; light saturation 0.8, cap 0.72, tint #f3f0e9 at 0.1.
- Tiles: `design.far_tuned.files[mode]` = `baked/design/far-{mode}/{t}/{x}_{y}.webp`, the far pyramid's frame, levels
  and tile set (listed in `design.present["far-dark"]`, `["far-light"]`); **lossless** RGBA (here no larger than WebP
  q95, whose error is 3.4 mean, 17 p99 per channel), A = land share; deepest level: each pixel is its cell's tuned
  colour; coarser: 2 x 2 means with premultiplied alpha, as `baked/far/`. Draw them as they are: no tuning in the shader.
- Measured (`python -m hexmap.design verify`, `far_tuned`): the same view from these tiles and from the cells with the
  rule above, per channel on land, 0..255: mean 0.25, p99 0.5 (rounding) at the deepest far level and at a level 3
  coarser (cells averaged over each texel's deepest-level pixels), on every picture map and mode.

### Timeline (`design.timeline`, `baked/design/timeline.json`, `baked/design/timeline/`; maps that grow by month)

For a map whose collections are a base plus one collection per month, each added by local surgery (OpenAlex live:
`openalex_base` to the end of 2025, then `2026-01` ... `2026-11`), one bundle (the latest month) carries what the
page needs to show the map **as of month m** at every zoom. Month index `m`: 0 = the base, 1 = the first added month,
and so on; "as of m" = the works of groups `0..m`. Written by `python -m hexmap.design timeline <bundle>` after `sets`.

- **The collection set is the timeline**: its `design.sets` entry has `ordered: true` and `timeline: {unit: "month",
  base: 0, groups: [{id, key, date: "2026-01", label: "Jan 2026"}, ...]}`, groups in month order (group id = month
  index; not capped at 12 groups). Per-cell per-month counts are that set's `files.cells` (per block) and
  `files.table` (cells order), `dtype` as stated; totals equal the manifest's collections.
- `manifest.design.timeline = {version: "timeline-1", unit, set: "collection", months: [{m, key, date, label}],
  index: "baked/design/timeline.json", birth: {...}, far: {...}, coast_birth: {...}, coast_base: {...}, rule}`.
- **Birth of a cell** = the first month in which it holds any work (0 for every cell of the base; the base's cells
  never move). `baked/design/timeline/birth.blk.gzm`: one gzip member per block (ranges in `timeline.json`
  `birth.blocks`, block ids in order), inflated = `u8` per cell in `cells.blk.bin` order; `birth.bin` (+ `.gz`): `u8`
  per cell in `cells.bin` order. As of `m`, a cell with `birth > m` is not drawn; a cell's count as of `m` is the sum
  of its set columns `0..m`. Derived from the counts on the final layout: where a later month's surgery moved an
  earlier month's cells (it does, for a few hundred cells), "as of m" shows them where they are at the end, not where
  they were in month m's own bundle.
- **Regions and families**: `timeline.json` `clusters = {birth: [per cluster], counts: [[per month] per cluster]}`
  and `families` the same (ids as `clusters.json`, `families.json`). Hide a region's name while `birth > m`; the
  heads-up "as of March: N works" is the sum of `counts[0..m]`.
- **Far view** `baked/design/timeline/far/{t}/{x}_{y}.webp` (listed in `design.present["timeline-far"]`): lossless RGBA,
  the far pyramid's frame, levels and tiles (1024 px):
  - R: birth. Deepest level: the cell's birth (exact). Coarser: the month by which at least half of the texel's final
    land exists (area-weighted median of the deepest texels' birth).
  - G: the month with the most arrivals among the additions (1 ..), 0 = none: argmax over months >= 1 of the works
    summed over the texel's cells (each weighted by its deepest-level texels).
  - B: the additions' share of all the texel's works at the end, `share = (B / 255)^2` (a square root, so the small
    shares that are typical (additions are 3% of the works) keep their steps: 1% reads 26).
  - A: land share, 16 steps (as the set tiles).
  - **Rule** as of `m`: draw a texel's land when `R <= m`; light it as arrivals when `1 <= G <= m`, with strength B.
    Exact per cell at the deepest level for land (R); approximate everywhere for lighting (a texel whose largest month
    is after m but which already had smaller arrivals stays dark; B is the final share, not the share as of m), and
    for land at coarser levels (a texel half born shows all or nothing). From the cell zoom the page uses the cells'
    counts and birth: exact.
- **Coast birth** `baked/design/timeline/coast-birth/{t}/{x}_{y}.webp` (`design.present["coast-birth"]`): lossless
  grey (read R), the coast field's frame and levels: per texel the birth month of the land the coast distance is
  measured to (water: of the nearest land texel; land: of the cell itself); coarser levels: the largest of the 2 x 2.
  Tiles where every value is 0 are absent (= 0).
- **Coast of the base land** `baked/design/timeline/coast-base/{t}/{x}_{y}.webp` (`design.present["coast-base"]`):
  the coast field (same encoding) of the base land alone, for exactly the tiles listed in coast-birth (elsewhere it
  equals the final field). The coast field is the final land's; as of `m`, **read the distance from `coast` where coast
  birth <= m and from `coast-base` where it is > m**, so contours never ring land not yet born and older land keeps
  whole contours. Exact for the base month; for months in between, land born before `m` inside such texels is
  measured as water (a contour may cross its edge; the land is drawn over it).
- **`timeline.json`** (`.gz`): `{version, unit, months: [{m, key, label, works, cumulative, cells_born, regions_born:
  [{id, name, point: [x, y], works, works_this_month}], placement: {into_existing_cells, new_cells_beside_land,
  new_islands} (shares of the month's works, from the data), ledger: {beside_existing, outskirts} (the build's own
  shares), topics: [{topic, regions: [{id, name, point, works}]}], top_regions: [{id, name, point, works, share}]}],
  clusters, families, birth: {blocks}}`. `top_regions` = the regions holding most of the month's works; `topics` = the
  month's emerging topics as the build reported them, each with the regions whose name is that topic and that received
  works that month (empty when none matches). Month 0 (the base) has `works` and `cumulative` only.

### Region names (`design.names`, `baked/design/names.json`; regions added by surgery)

An add-only override of region names and their labels, for regions whose bundle names are poor (the OpenAlex live
2026 regions: month suffixes, numbering, one placeholder). The bundle's `clusters.json` and `baked/labels.json` are
not changed; **the page applies the override over them**:

- `names.json` (`.gz`): `{version: "names-1", model, spent_usd, ledger, regions: [{id, name, was, covers, works,
  topics}], labels: [label entries], findings: [...]}`. For each `regions[i]`, use `name` for cluster `id` wherever a
  region's name is shown (labels, lists, the book, search). `labels` holds complete `labels.json` entries (same
  fields, `kind` and `id`): replace the bundle's entry of the same kind and id with it. They are the bundle's own
  label rules (`bake.place_labels`: anchor, wrap, size, zoom range, thinned against every other name) run with the
  new names; every entry that differs from `labels.json` is listed (for OpenAlex live: the 44 renamed, no others).
- `design.names = {file, version, regions, labels, model, spent_usd, rule, timeline_names_updated}`. When a bundle has
  a timeline, `timeline.json` already carries the new names, and its months' `topics[].regions` are matched by the
  topics the regions' works carry (at least 10% of a sample), not by name.
- Made by `python -m hexmap.design names <bundle>` (`pipeline/hexmap/design_names.py`): a text model (OpenRouter, the
  model the map's other names came from; every call in `baked/design/names-ledger.jsonl`, under a spending cap)
  drafts a name from a sample of each region's titles, topics, fields and kinds of work and the names around it; one
  pass over all drafts groups regions of genuinely the same subject under one name and keeps the others distinct; a
  group's regions in separate places get a qualifier from their own works ("Species Occurrence Datasets: Spiders");
  adjacent ones would keep one name and be reported in `findings` (a surgery finding, not a naming one).

## Versions

- `presence-1` (2026-12-07): `design.presence`, set presence pyramids (16 bits per texel) and timeline strength (2 bits
  per month); additive.
- `names-1` (2026-12-07): `design.names`, `baked/design/names.json`: region name and label overrides; additive.
- `timeline-1` (2026-12-07): `design.timeline`, `baked/design/timeline*` for maps that grow by month; additive.
- `design-1` (2026-12-06): `manifest.design` and `baked/design/` (coast distance field, sets, picker thumbnails,
  density bounds, tuned far colour per mode for picture maps); additive, no baked version change.
- `baked-8` (2026-11-29): facets (`baked/facets/<key>.bin`, `manifest.baked.facets`); nothing else changed.
- `baked-7` (2026-11-29): cluster names' line breaks, size (`scale`) and a small anchor shift chosen to fit their
  territory; `stats.fit` (share of text outside own land, on other land). Same placement range and thinning as baked-6.
- `baked-6` (2026-11-29): cluster names on the centre of mass from the Regions rung to thumbnails, thinned label against
  label only. `baked-5`: `present` (far tiles, `.gz` copies).
- `hexmap-2` (2026-11-29): members sharded (`files.members`, `members/`), all thumbnail stores sharded (no single
  blobs over 256 MiB), manifest URLs relative to the bundle unless absolute, `collections[].licence_status`,
  `names_note`, cluster `name_how`. Everything else as `hexmap-1`.
- `hexmap-1` (2026-11-28): the first hexagon format (single `members.bin`, single-blob stores allowed).
