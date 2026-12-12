# Smooth movement across the basemaps

12 December 2026 · Rendering review and experiment log

[Fly the route](https://flying-tour.lab.enjalot.org/) · [Explore a stop](https://hexmap-tours.lab.enjalot.org/series-01-bl1m) · [Pan across MONET](https://hexmap.lab.enjalot.org/shufflesnap/#map=monet104m&cx=5000&cy=5000&tp=32) · [Compare layouts](https://hexmap.lab.enjalot.org/shufflesnap/morph.html)

**Keep the tiled pyramid, give every member a persistent identity, and make the hex map and photo grid linked views.** The two views answer different questions. The map shows how regions relate and where there is little data. The photo grid gives every represented member equal space. A global morph is useful for explaining the transformation at the aggregate level. A 100-million-image viewer should fetch only the part being explored.

## What changed on screen

The flyover has smoother zoom across keyframes and does less work when it climbs away from pictures and returns. A field guide responds immediately to pan and pinch. It uses the stop's existing pictures while moving and starts additional detail reads after a 95 ms pause. ShuffleSnap fills missing tiles from the closest cached parent, starts native photos progressively, and keeps the point under the wheel cursor fixed. Its tabs now distinguish individual photos from aggregate cells. The inspector for the large grid links to the base MONET hex, including its source count.

[Watch the five-second 1080p60 recording](https://hexmap-next.lab.enjalot.org/hunt-lab/hexmap-next/motion/flight.mp4) of the first crossing. This example was rendered at fixed time steps. It demonstrates the export path. The live numbers below were measured separately.

## Studio measurements

Chrome on an Apple M2 Max, ANGLE Metal verified in the browser. The harness paired animation callbacks with a Chrome DevTools tab screencast at JPEG quality 80. The default viewport was 1440 × 900 at 2× device scale, captured up to 1920 × 1200. The 4K viewport was 1920 × 1080 at 2×, captured up to 3840 × 2160. No software GPU browser tests were run on the development machine.

| Workload | Worst animation interval before | After | Observation |
|---|---:|---:|---|
| Flight at 1×, 22 seconds | 16.8 ms | 16.8 ms | 1,321 intervals per run |
| Flight at 2×, 45 seconds, 4K | 16.8 ms | 16.8 ms | 2,701 intervals per run |
| Field guide wheel zoom, 12 seconds | 199.9 ms | 16.8 ms | Four intervals over 50 ms fell to zero |
| MONET grid, 12 seconds | 166.6 ms | 16.8 ms | Two intervals over 50 ms fell to zero |
| MONET grid, 4K | 16.8 ms | 16.8 ms | Both runs stayed on time |
| Aggregate morph at both sizes | 16.8 ms | 16.8 ms | Both runs stayed on time |

The 4K flight on the first article figure ran from route second 24 to 114. It passed through widths from 128 down to 4.5 CSS pixels. The viewer records a rolling window of 600 CPU samples. Over that last window the median stayed at 0.6 ms, p95 went from 2.6 to 1.4 ms and p99 from 4.4 to 1.6 ms. This measures JavaScript and draw submission time. It excludes asynchronous GPU execution. Both runs loaded 42 geometry blocks and had zero missing visible geometry blocks in the sampled draws. Completed 96 px sheet uploads fell from 276 to 192. Small sheet uploads rose from 172 to 186. Recorded resource bytes for the map stayed around 36 MB.

The capture clock matters. The initial 123 ms gap in the original 4K test was between starting capture and starting playback, including a 100 ms rate-setting wait. I moved that wait before capture. The final recording had one 33 ms interval at the end. The field guide's largest captured interval fell from 272 to 83 ms. Three 83 ms intervals remained at approximately 3.15, 6.28 and 9.43 seconds, when the oscillating gesture hit the home limit and the camera stopped changing. The zoom value changed on 713 of 721 sampled frames after the change, compared with 655 of 688 before. A screencast can omit unchanged frames. Its timestamps and animation callbacks cannot establish what a particular desktop recorder presents.

The grid test pans at five cells per second, zooms from 32 to 128 CSS pixels, pans at native scale and pulls back to about half a pixel per cell. The initial 1440-wide run hit the worst stalls entering native detail. The first optimization still produced an 83 ms interval, so I limited first use of new bitmaps per frame. Two subsequent trials and the final run all peaked at 16.8 ms. The final tab capture had a 43 ms startup interval and no subsequent gap over 25 ms. The larger grid run ended with 48 pyramid images and 303 native images cached, down from 210 and 577. Its measured resource transfer fell from 86.9 to 65.5 MB. The target level had 11 of 12 tiles ready at the last moving frame. Lower-resolution fallback remains necessary. The original smaller grid run filled Chrome's default resource timing buffer, so its byte total is excluded.

These are representative traces on one GPU. Request timing and cache warmth vary. A small-screen check used a 390 × 844 viewport on Studio. Real phones, the user's desktop capture app and the full 19-minute route remain unmeasured. The 1× verification overlapped a separate short browser check. The 4K comparison was run independently.

## Change log

### The flying tour

- In the flight viewer's `embed.js`, changed log-width interpolation to the monotone cubic already used for position. Route files, keyframe times and speed controls stay intact. On the default shortest 30-stop route, adjacent linear zoom segments differed by up to 0.212 octaves per second at a join. The new curve shares one tangent on both sides, with zero slope at a turn or plateau. The article now describes the actual playback curve.
- In `near.js`, grouped cell indices by sheet and block. Changing a layer updates only affected blocks. The desktop embed holds one large atlas through a wide shot, uses smaller images when appropriate and can preload the landing. Retained 32 and 96 px arrays occupy about 244 MiB together at the default desktop layer limits. This trades more memory during a wide shot for less allocation churn. Phone layer limits remain smaller.
- Capped outstanding sheet jobs including decoded images awaiting upload. The desktop embed checks time and bytes after each strip, targeting 1.4 ms or 4 MiB, so one strip can cross the target. Geometry gets a separate 2 ms target. Pending work includes speculative reads. The number of sampled draws with any sheet pending rose from 302 to 470 out of 2,703 in the 4K run.
- In `gl.js` and `main.js`, share uniforms across whole-block draws and reuse the vertex attributes bound at creation. Subranges and special detail buffers still rebind. Skip the hidden standalone navigation display in embeds. Map names, pills, borders and the host captions remain.
- In `blocks.js`, track active loads directly and count resident blocks from load and eviction totals. Bound profiling history. Prevent a cancelled worker result from taking the place of a newer request.
- In the article's `RouteOverview.tsx`, retain the flown path, extend it as the camera advances, and stroke the same path for glow, casing and color. Rewind or projection changes rebuild it.
- In `tools/record.mjs`, added Studio Metal verification, clean framing and fixed-time export. Each frame seeks the paused player, confirms the requested time in the embedded map, and waits for three settled frames. A 15-second timeout surfaces a stuck view. Rendering takes longer than the resulting movie. This is useful for a final take even when the recorder competes for GPU time.

### Field-guide stops

- In `StopMap.tsx`, a single scheduled draw reads the latest camera. An incoming picture or React commit can no longer cancel a pending draw. The fade loop invalidates the canvas directly. Zoom anchoring uses the clamped scale.
- In `render.js`, reuse sorted region, family and district lists. Bilinear sampling during motion returns to high-quality filtering at rest. The opaque canvas still draws the original vectors, text, highlights and picture clips.
- In `sharp.js`, delay new high-resolution work during motion, discard stale queue entries and close late decodes. Check for partial responses and the correct payload length before accepting native images.
- The second British Library figure passed all nine interaction checks including plain scroll, pinch anchoring, finger release, zoom bounds, pan bounds and Escape. The live map passed the 2× dark gesture checks on MONET and OpenAlex, including unchanged pictures on release.

### ShuffleSnap

The previously standalone viewer source is now also in `experiments/shufflesnap/viewer`. Its served copy uses the same files. The existing tile and binary formats were left intact.

- Select the nearest available level in log scale subject to a viewport memory limit. Sample the relevant rectangle of the best cached ancestor for each missing tile. Use shared physical pixel boundaries. Prioritize the center, then prefetch up to two tiles along the leading edge. Cancel stale tile and native reads.
- Replace fixed image counts with estimated decoded RGBA budgets. Desktop allows 192 MiB of pyramid tiles and 128 MiB of native images. Small screens allow 96 and 48 MiB respectively. The old 420-tile cache could retain 1.64 GiB at 1024². These limits exclude browser copies, pending jobs, canvas surfaces and other GPU allocations.
- Use 64-column index ranges for all three datasets. The large map's 12-byte thumbnail records alone occupy 1,241,879,040 bytes. Reject a full response before reading it, validate partial lengths and cancel outstanding work on map switches. Limit concurrent native loads to six and first display to four images per frame. Fast changes in zoom or position get a 90 ms grace period before new native work.
- Wheel zoom eases over 105 ms with direct pinch and reduced-motion paths. A remaining finger can pan after a pinch. Hover, inspection, map tabs and source links stay available. Removed costly background blur over moving imagery. The Studio smoke test confirmed wheel anchoring, inspector detail, all three datasets, narrow controls and 197 successful partial reads before switching to the morph.
- The morph uses 32 × 32 typed pages for axial picking and skips color calculations outside the viewport. Corrected the pointy hex distance field and removed the 96-device-pixel size clamp that cut off large hexes. Shape edges retain shader antialiasing. Removed multisampling and drawing-buffer preservation. Picking uses the exact endpoints because the two static lookup tables cannot identify an interpolated point reliably. A locked cluster can still be followed through the transition.

## Checking detail during motion

A separate pass compared the original and revised map modules on the same article. With capture off, it sampled 30 seconds from route second 24 at 2× speed, in a 1920 × 1080 viewport at 2× device scale. It counted centers of loaded picture cells inside the viewport per draw, including repeat sightings. The check reads layer bindings, so a corrupt or visually poor image would still count as present.

| Width in CSS pixels | Original | Revised |
|---|---:|---:|
| At least 14, counted cell observations | 317,041 | 317,004 |
| At least 14, no image bound | 120 | 0 |
| At least 14, only a small image while large requested | 7,447 | 269 |
| At least 32, only a small image while large requested | 13 | 104 |
| At least 64, missing or using smaller detail | 0 | 0 |

There is a small cost to pacing uploads between 32 and 64 px. The overall reduction in fallback is concentrated near the threshold where photos first appear. The pending count by itself is a poor quality metric. Use a separate count of what's actually in the viewport.

## What the layout preserves

I checked the actual outputs of `build_monet104m.py`, `build_tiles.py` and `build_morph_data.py`. The large ShuffleSnap grid uses base MONET. The flying article uses MONET with eight additional collections, with 106,028,696 members represented by approximately 1.08 million cells. The smaller photo grids and morph show representatives or aggregate colors. An apparent match in coordinates between these products is insufficient for selecting an individual member. Use the source bundle and member reference.

The 10,170 × 10,176 MONET grid has **103,489,920 occupied positions**. Of 103,649,675 input members, 159,386 lacked a nonempty resolved range. The builder then removed 369 valid entries from high within-cell slots to fit the rectangle. These are separate causes of missing data. A future writer should retain all 103,490,289 valid entries, use explicit empty slots or a mask for padding, and record a reason for every unavailable member. At the existing height, one more column suffices with 9,807 empty slots. Do this on the next versioned layout, since changing the stride or re-solving would invalidate existing grid coordinates.

ShuffleSnap places members at their source hex centers, adds seeded disk jitter and solves a rectangular assignment. The published x/y correlations of 0.99177 and 0.99075 describe global alignment. For local behavior I sampled 100,000 origins per distance with seed 42, checking a positive horizontal and vertical neighbor at each origin. Distance in the source is the axial hex distance. These are pairs of grid positions, weighted by population. They do not measure similarity of the underlying embeddings.

| Separation in grid cells | Same source hex | Within one hex | Same region | Median / p95 source distance |
|---:|---:|---:|---:|---:|
| 1 | 85.14% | 99.06% | 99.41% | 0 / 1 |
| 8 | 19.92% | 74.93% | 95.44% | 1 / 4 |
| 32 | 0.03% | 2.30% | 82.71% | 4 / 42 |
| 128 | 0% | 0% | 40.03% | 24 / 97 |
| 512 | 0% | 0% | 0.33% | 125 / 242 |

**Use the grid for browsing and the hex map for context.** Neighboring grid photos usually belong together, but random jitter does not rank photos within a cell. At 32 cells of separation there are already large jumps across seams. The grid erases open water and gives dense regions more area. Distance in that view is unsafe as a similarity score.

For the next display iteration, keep the overview and region names visible in a small locator during grid browsing. Show a region boundary overlay on demand. When switching views, keep the selected member centered using an explicit reverse lookup. With no selection, use the center cell and show the covered source footprint. The two views use different scales. For a more coherent close view, compare the current jitter against within-hex ordering by local embedding neighborhoods. Evaluate nearest-neighbor recall, region crossings, rare-region exposure and movement of old members between builds before changing the live solve.

## Native page prototype

`experiments/shufflesnap/pages.py` reads a 32 × 32 patch starting at (4992, 4992). It reverses the existing byte ranges through the shard offset tables and verifies each recovered reference against the source hex's member list. All 1,024 references were distinct. It packs unchanged encoded thumbnails into 4 × 4, 8 × 8 and 16 × 16 pages, reads every page back and compares every ID and payload byte. All three round trips passed. A production writer can carry the original reference directly through the assignment.

Each page contains an SSP1 magic, grid origin, width and height, followed by a 12-byte reference, offset and length record per slot, then concatenated image bytes. A directory maps page origins to byte ranges within a shard. The sample uses one shard per alternative. Do not create millions of tiny files. Keep directories partitioned by a coarser tile and fetch only the relevant directory.

| Cold access | Existing row index + native reads | 4 × 4 | 8 × 8 | 16 × 16 |
|---|---:|---:|---:|---:|
| One pick | 2 / 3 KB | 1 / 43 KB | 1 / 180 KB | 1 / 641 KB |
| 15 × 9 viewport | 144 / 260 KB | 12 / 400 KB | 6 / 934 KB | 2 / 1,293 KB |
| Pan covering 27 × 9 | 252 / 514 KB | 21 / 766 KB | 8 / 1,293 KB | 2 / 1,293 KB |
| Full 32 × 32 patch | 1,056 / 2,446 KB | 64 / 2,434 KB | 16 / 2,434 KB | 4 / 2,433 KB |

Each entry gives estimated reads and actual payload size rounded to decimal KB. The model assumes the page directory is cached, a cold direct index, and deduplication across the pan. It excludes HTTP overhead, decode time and retries. It is one real patch with one alignment. **The experiment measures packing efficiency. Live network latency still needs testing.**

I would trial 4 × 4 pages for dense native views and retain direct ranges for single picks. Collect cold and warm measurements across many regions and alignments on the actual network before duplicating hundreds of GB of payloads. A cheaper first step is a spatially paged index referencing the current blobs. This saves index requests and preserves identity without copying images, but leaves individual image requests. Treat page choice as an optional manifest capability so old datasets continue to work.

For 100M+ images, keep the prefiltered pyramid as the primary display. The existing eleven WebP levels reach 650,880 × 651,264 pixels at 64 px per member. Generate those levels from aligned logical tiles, version the assignment and thumbnail store together, and include source bundle, member ID, coverage totals and a reverse index. Keep promotion to native images local to the viewport. Never scale the current 16-byte per-point morph to 100M resident points. That would require 1.6 GB for the vertex stream alone and submit 100M vertices every frame. Use progressively refined aggregate tiles for the overview and morph only the visible members of a selected region. Index a moving block by the union of its source and destination bounds so crossing points do not disappear.

## Reproduction and release scope

Both Moonshine builds and type checks passed with Vite's large-chunk advisory. The viewer's 14 existing unit checks and new continuous-zoom and texture-lifecycle tests passed. Browser checks used Studio Chrome with Metal. The capture console reported a missing article favicon. No map asset failure was recorded in the final motion traces. The fixed-time sample has 300 distinct decoded frames at 1920 × 1080 and 60 fps. Its recorded route times match 29 + frame / 60 to floating-point precision.

On Studio, run the scripts in a private scratch directory with `playwright-core` available through `NODE_PATH`. The motion harness is in `visualizer/hexmap/tools`, the inspector test is in `experiments/shufflesnap`, and the recording tool is in the flying article. The recording tool uses the article's development-only controls. Use a fresh output directory for each take.

```sh
node motion.cjs normal flight grid morph stop
W=1920 H=1080 CW=3840 CH=2160 DURATION=45000 RATE=2 node motion.cjs stress flight grid morph
W=1920 H=1080 DURATION=30000 RATE=2 CAPTURE=0 COVERAGE=1 node motion.cjs detail flight
node smoke.cjs
node record.mjs --studio --locked --sitback --clean --fps 60 --seconds 5 --from 29 --w 1920 --h 1080 --out ./take --url https://flying-tour.lab.enjalot.org/
ffmpeg -framerate 60 -i take/f%04d.png -c:v libx264 -crf 16 -pix_fmt yuv420p -movflags +faststart -n flight.mp4
```

On the data machine run `pages.py --out <private-directory>` using the existing ShuffleSnap Python environment. Use `--root` to point at a different data root. Exact counts and byte sizes are in `experiments/shufflesnap/sample-results.json`. The sample pages stay outside the served viewer. The local Moonshine articles, review viewer and ShuffleSnap copies are updated. No full layout rebuild or public release was performed.
