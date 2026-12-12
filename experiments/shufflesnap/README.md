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

The source atlas uses WebGL2. The photo renderer uses Canvas 2D and cached pyramid tiles, followed by bounded native thumbnail reads. The temporary WebGL2 canvas draws one point per retained hex with its source color. One draw per frame interpolates the shape and position. The photo tiles take over at the end. At high zoom the camera pulls back during the transition to limit point overdraw. The first click fetches a gzip sidecar and prewarms the overview. An unchanged round trip restores the original camera. A moved grid targets the source of its center square. The cell book targets the exact selected hex. In the reverse direction, a missing source hex maps to the nearest retained cell. The top bar, map selector, appearance, side panel, fit and link controls stay in place. Hex-specific overlays and filters are hidden in the grid and preserved for the return.

The plain atlas, embedded tour frames and public object-store configuration do not load the sidecar. Direct links and reduced-motion preferences skip animation. The same-origin frame pauses its render loop in hex view. A dataset switch removes that frame and aborts pending layout work. The frame keeps its caches for fast return on the same map, which costs memory. Profile real phones before raising texture budgets. For a wider rollout, add content hashes for the source, assignment, tiles and sidecar to one release manifest. Dimension checks alone cannot catch a stale permutation with identical dimensions.

### Assignment checks

Run `python overview.py --audit-relaion` in this directory with the data environment. This rewrites only the three generated overview-v1.bin.gz files via temporary files. Each little-endian record contains signed 16-bit q and r, three RGB bytes and one padding byte. Destination x and y come from the row-major vertex index. The audit compares saved assignments, source cells, the entire row-major metadata index and the source references. The output is recorded in overview-results.jsonl. Grid edge percentages use every horizontal and vertical pair at distance one.

| Bundle | Retained / source | Sidecar MB | Same region | Hex neighbors |
| --- | ---: | ---: | ---: | ---: |
| MONET + 8 | 1,077,395 / 1,077,400 | 6.55 | 94.24% | 66.23% |
| TreeOfLife | 903,430 / 957,919 | 5.39 | 94.33% | 66.56% |
| Re‑LAION | 1,982,977 / 2,095,721 | 11.95 | 95.32% | 65.21% |

Re‑LAION retains 500,784,486 of 514,367,913 members by source cell counts. All 2,400 regions survive. The rectangle excludes 112,734 cells with no usable 32px atlas pixels and ten with pixels. We checked all 1,982,977 selected offsets and lengths against their original shard indexes and decoded all 10,578 JPEG pyramid tiles. We did not decode every native thumbnail or verify every external source URL. Across 3,963,136 grid edges, roughly one in three connects hexes that were not immediate neighbors. Use this layout for visual browsing. Use the hex map for topological comparisons and the complete cell inventory. If complete coverage is required, retain the spare cells with padding in the final row and give missing representatives an explicit placeholder.

The full MONET layout has 103,649,675 source members, 103,490,289 resolved nonempty thumbnail ranges and 103,489,920 placed images. The last 369 were trimmed for band alignment. All 159 original completion markers report 650,880 successful decodes and zero errors. The existing 11-level pyramid occupies 143,760,758,546 bytes. The two grid indexes add 2,069,798,400 bytes. Retain z10 for now. At a fixed viewport, halving the handoff width would roughly quadruple simultaneous native image demand. Prefer a larger high-latency pilot with measured cache reuse before duplicating the native store. Consider writing source IDs directly during assignment to avoid reverse offset lookup on inspection.

### Verification and reproducibility

The lab data machine ran CPU-only checks with NumPy 2.5.5, Pillow 13.0.0 and shufflesnap 0.4.0. Existing data scripts remain in place. The versioned sources in builders are the starting point for future builds. Use a new staging directory for a new assignment. Reusing output from a different source risks mixing old tiles with new indexes.

- `python builders/verify.py` rebuilt thumbs.bin and meta.bin for all three representative layouts in temporary storage. All six files matched the deployed bytes. `python builders/build_morph_data.py --out-dir STAGING` reproduced both Moonshine morph datasets byte for byte.
- For new representative layouts, run builders/render_poster.py with the source bundle and an output directory to produce the assignment. Feed its NPZ to builders/build_tiles.py. Use builders/build_monet104m.py with an explicit output directory for the full layout, bands and coarsen phases. The large MONET pyramid was reused for this review. All four command-line entry points passed their help checks.
- The article builds with `npm run build`. Vite still flags the 986 KB minified application chunk. The [interactive diagram](https://shufflesnap.lab.enjalot.org/#pyramid-walk) uses one real z8 tile at (78,78), four z9 descendants and sixteen z10 descendants. Only one branch appears at a time. Studio tested direct figure links, quadrant changes, detail links, both morph datasets and narrow and wide layouts.
- Run `node check-atlas.cjs`, `node measure-transition.cjs`, `node measure-transition.cjs --capture` and `node measure.cjs` on Studio with playwright-core and Chrome. The atlas check exercised deep links, book selection, round trips within 0.001 map units of the target, copy links, a simulated unavailable layout and retry, reduced motion, MONET metadata and cross-viewer navigation. The page benchmark was repeated after the final viewport adjustments. It reproduced the response counts, bytes and equal pixels from the initial run.

### Studio transition timings

Chrome with ANGLE Metal on an Apple M2 Max. MONET + 8 and Re‑LAION used 1350 × 850 CSS pixels. TreeOfLife used a 390 × 844 emulated phone viewport at 2×. Each cell below is the 95th percentile interval in milliseconds for forward / reverse. Each direction contributed 68–70 animation intervals.

| Dataset | Normal | With DevTools JPEG screencast |
| --- | ---: | ---: |
| MONET + 8 | 16.7 / 16.7 | 16.8 / 16.7 |
| TreeOfLife | 16.7 / 16.7 | 16.8 / 16.7 |
| Re‑LAION | 16.8 / 16.8 | 16.8 / 16.7 |

Maximum observed interval was 16.8 ms in both runs. No sampled interval exceeded 25 ms. These numbers describe animation callbacks during the flight. They exclude initial network wait and shader setup. They do not measure delivered video frames, OS-level recording performance or the GPU of a physical phone.
