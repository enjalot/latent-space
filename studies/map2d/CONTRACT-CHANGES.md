# map2d-1 contract changes (append only, dated)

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
