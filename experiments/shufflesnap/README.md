# ShuffleSnap data experiments

Run from here with the existing ShuffleSnap NumPy and Pillow environment. These programs use the CPU. The web client lives in `visualizer/shufflesnap`.

## A bounded native-page trial

`python pages.py --out /path/to/private/sample` reproduces the original patch and placement statistics in sample-results.json. `members.py` resolves the stored byte range through the original shard index and requires an exact source-hex member match.

`python pilot.py --out /data2/hunt-lab/hexmap/shufflesnap/tiled/monet104m/pilot-v1` builds four 64×64 patches on the lab data machine. Every payload is compared by SHA-256 and full source ID on readback. The 16,384 images occupy 43,292,432 bytes including per-page headers, plus four directories and a small index. The source blobs and the pyramid stay unchanged.

The optional index.json gives each patch's top left cell, key and shard byte size. For each 4×4 page, read adjacent little-endian uint32 offsets from key.idx (257 entries in row-major page order) and use a single inclusive range through end−1 from key.bin. Each page starts with ASCII SSP1, two uint32 grid coordinates and two uint16 dimensions. Each of 16 records is a uint32 source ref, byte offset relative to the image payload, and length. The payload begins at byte 208. The client validates the ranges, coordinates and directory before decoding. Up to 48 encoded pages are reused. Inspection remains on the original source metadata path.

[Try a patch](https://hexmap.lab.enjalot.org/shufflesnap/?pages=1#map=monet104m&cx=4992&cy=4992&tp=128) or remove the query for the direct path. Outside the patches, when a page fails or on an isolated pick, the original Range reader works independently. The pilot is opt-in.

Run `node measure.cjs` on Studio with playwright-core on NODE_PATH. The 15×9 viewport starts at four different locations, each in fresh Chrome contexts. The attached pilot-results.jsonl counts actual HTTP 206 responses including the cold directory, excluding whole-file requests such as the pilot index. All four page views reduced 144 reads to 13. Native bytes rose by about 35–47%. The visible canvas crop matched pixel for pixel, including when we made the server ignore the page ranges. The time until all 135 native images were cached was 657–721 ms direct and 664–679 ms packed. The viewer limits admission to four images per frame. This small LAN test supports request reduction, with no convincing latency win. Test on a higher-latency link and evaluate incremental storage before a full rollout.

## Review log · 12 December 2026

### Where to try it

[MONET + 8 in HexMap](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/#map=monet104) opens with the atlas. Press **Grid ⇄** or choose **ShuffleSnap** in Layout. [TreeOfLife](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/#map=treeoflife&layout=grid) and [Re‑LAION](https://hexmap.lab.enjalot.org/hunt-lab/hexmap-next/#map=relaion&layout=grid) also open directly as grids. [Individual MONET photos](https://hexmap.lab.enjalot.org/shufflesnap/) stay in their own viewer. All links here use the lab review services.

### Changes by workstream

| Commit | What changed |
| --- | --- |
| da88ebe, d1957ea | Brought the flight branch into main. Kept smooth camera scaling, batched block rendering, texture reuse and the earlier [flight measurements](https://hexmap-next.lab.enjalot.org/hunt-lab/hexmap-next/motion/). Companion tour changes are in the tour repositories at 5dd55ab and a454972. |
| affd77f | Preserved the split between the standalone grid and the Moonshine cluster morph. The old morph entry redirects to its article figure. |
| e173b61, cca70fe | Measured placement and page sizes, built four CPU-only test patches, connected the opt-in reader, bounded the cache and tested direct fallback. See the pilot above. |
| f2ac115, c456226 | Unified appearance, layout navigation and fit behavior. Fixed stale selection and book requests, validated exact source identity and both ends of native byte ranges, preserved fractional scale at phone sizes, and stopped redundant cell metadata fetches. |
| 4ec6d24 | Validated assignments, built compact transition records and audited Re‑LAION against the source. |
| d7a1482 | Added a reversible per-cell WebGL2 transition to the atlas shell. Included the tile client in the lab deploy stamp so its modules stay in sync. |
| 84fae93 | Checked in the CPU builders previously kept beside the data. Added checks for invalid placement, missing ranges, 32-bit offset overflow and failed band decodes. |
| 8cf9873, 316c7f5, fa67e4e | Separate Moonshine article repository. Preserved the original, fixed fragment navigation and stale morph state, illustrated the pyramid and corrected storage, sample and deployment claims. |

### Layout and rendering decisions

The two grids answer different questions. A representative grid gives equal area to every retained source cell, regardless of its member count. A photo grid gives equal area to each retained photo. A highly populated hex would have to fan out into many more squares than a sparse one in a full MONET morph. Keeping the modes separate avoids implying a one-to-one mapping that does not exist.

The initial atlas switch drew a transition on a temporary canvas, then handed input and drawing to an embedded copy of the standalone viewer. The second viewport reserved space around the header and sidebar. The live atlas now keeps one WebGL2 context, animation loop, canvas, camera and event target. One point per retained cell moves from the source hexagon to the assigned square. Both the normal hex pass and grid pass zoom out for a deep transition to keep overdraw low. The atlas paints the entire viewport, including behind its controls. Only fitting and choosing which cell to follow use the unobstructed area.

The photo grid uses the existing image pyramid, then the original thumbnail references at detail zoom. The root tile stays resident. Cached ancestors cover missing detail while the next images load. Native images use the same centered square crop as the pyramid. The renderer uploads up to four images per frame and evicts unused textures over a soft budget of 36 MiB on coarse pointers and 88 MiB elsewhere. Changing dataset disposes the caches and buffers. Hex-only filters and region preview mosaics keep their settings and are inactive while looking at the grid. The atlas overlays use the same type, count badges and selection styling in both views. Label positions use a retained member nearest each group's centroid.

The full MONET explorer still runs independently. Previously each axis forced the camera to the midpoint until the grid spanned the viewport on that axis. Crossing the threshold released accumulated wheel motion all at once. Both axes now release continuously from the fitted scale, bounded by the grid center limits. Studio reproduced a 171 CSS pixel displacement on an off-center zoom through 0.1 px per photo. The new regression zooms from 0.0702 to 0.2109 px and requires less than 0.01 CSS pixel drift.

Hex-only sessions skip the assignment download. Direct links and reduced motion skip animation. In the Moonshine player, the host pauses and sends a `layout` message carrying the destination camera. The same atlas frame acknowledges readiness after the transition. The host restores the track, time and play state. The data and viewer changes here are on the lab review copies.

### Assignment checks

Run `python overview.py` in the data environment to build all three assignments. Add `--audit-relaion` for the longer source and tile audit. Both the original overview-v1 and the current layout-v2 gzip files are written via temporary files. The build checks the permutation and the full source coordinates, counts, clusters, thumbnail stores and shards against the tiled metadata. See overview-results.jsonl for the original audit. Grid edge percentages use every horizontal and vertical pair at distance one.

The current layout file uses five consecutive little-endian columns, each four bytes per square in row-major order. They hold two signed 16-bit axial coordinates, two unsigned 16-bit values for region and count, the packed thumbnail reference, RGB plus a byte of label flags (1 for region and 2 for family), and the original 32-bit cell ID. The grid dimensions come from the manifest. The viewer verifies the file size, cell ID range and uniqueness, and region IDs before accepting the layout. The first grid visit downloads the following compressed sizes, in decimal MB.

| Bundle | Retained / source | Layout MB | Same region | Hex neighbors |
| --- | ---: | ---: | ---: | ---: |
| MONET + 8 | 1,077,395 / 1,077,400 | 13.98 | 94.24% | 66.23% |
| TreeOfLife | 903,430 / 957,919 | 11.35 | 94.33% | 66.56% |
| Re‑LAION | 1,982,977 / 2,095,721 | 24.78 | 95.32% | 65.21% |

Re‑LAION retains 500,784,486 of 514,367,913 members by source cell counts. All 2,400 regions survive. The rectangle excludes 112,734 cells with no usable 32px atlas pixels and ten with pixels. We checked all 1,982,977 selected offsets and lengths against their original shard indexes and decoded all 10,578 JPEG pyramid tiles. We did not decode every native thumbnail or verify every external source URL. Across 3,963,136 grid edges, roughly one in three connects hexes that were not immediate neighbors. Use this layout for visual browsing. Use the hex map for topological comparisons and the complete cell inventory. If complete coverage is required, retain the spare cells with padding in the final row and give missing representatives an explicit placeholder.

The full MONET layout has 103,649,675 source members, 103,490,289 resolved nonempty thumbnail ranges and 103,489,920 placed images. The last 369 were trimmed for band alignment. All 159 original completion markers report 650,880 successful decodes and zero errors. The existing 11-level pyramid occupies 143,760,758,546 bytes. The two grid indexes add 2,069,798,400 bytes. Retain z10 for now. At a fixed viewport, halving the handoff width would roughly quadruple simultaneous native image demand. Prefer a larger high-latency pilot with measured cache reuse before duplicating the native store. Consider writing source IDs directly during assignment to avoid reverse offset lookup on inspection.

### Verification and reproducibility

The lab data machine ran CPU-only checks with NumPy 2.5.5, Pillow 13.0.0 and shufflesnap 0.4.0. Existing data scripts remain in place. The versioned sources in builders are the starting point for future builds. Use a new staging directory for a new assignment. Reusing output from a different source risks mixing old tiles with new indexes.

- `python builders/verify.py` rebuilt thumbs.bin and meta.bin for all three representative layouts in temporary storage. All six files matched the deployed bytes. `python builders/build_morph_data.py --out-dir STAGING` reproduced both Moonshine morph datasets byte for byte.
- For new representative layouts, run builders/render_poster.py with the source bundle and an output directory to produce the assignment. Feed its NPZ to builders/build_tiles.py. Use builders/build_monet104m.py with an explicit output directory for the full layout, bands and coarsen phases. The large MONET pyramid was reused for this review. All four command-line entry points passed their help checks.
- The article builds with `npm run build`. Vite still flags the 986 KB minified application chunk. The [interactive diagram](https://shufflesnap.lab.enjalot.org/#pyramid-walk) uses one real z8 tile at (78,78), four z9 descendants and sixteen z10 descendants. Only one branch appears at a time. Studio tested direct figure links, quadrant changes, detail links, both morph datasets and narrow and wide layouts.
- Run `node check-atlas.cjs`, `node measure-transition.cjs`, `node measure-transition.cjs --capture` and `node measure.cjs` on Studio with playwright-core and Chrome. The atlas test checks canvas, context, camera and book identity, opens a real cell, checks a round trip and cursor lock, resizes the viewport, verifies the drawing buffer, forces a layout fetch failure and retries. It also checks the full MONET viewer at low and high zoom.

### Studio transition timings

Chrome with ANGLE Metal on an Apple M2 Max. MONET + 8 and Re‑LAION used 1350 × 850 CSS pixels. TreeOfLife used a 390 × 844 emulated phone viewport at 2×. Each cell below is the 95th percentile interval in milliseconds for forward / reverse. Each direction contributed 57 animation intervals.

| Dataset | Normal | With DevTools JPEG screencast |
| --- | ---: | ---: |
| MONET + 8 | 16.8 / 16.7 | 16.8 / 16.7 |
| TreeOfLife | 16.7 / 16.8 | 16.8 / 16.8 |
| Re‑LAION | 16.8 / 16.8 | 16.7 / 16.8 |

Maximum observed interval was 16.8 ms in both runs. No sampled interval exceeded 25 ms. These numbers describe animation callbacks during the flight. They exclude initial network wait and shader setup. They do not measure delivered video frames, OS-level recording performance or the GPU of a physical phone.
