# map2d — findings

## Viewer

Code `proto/map2d/` (plain ES modules + WebGL2, no library, no build). Deploy: `proto/map2d/deploy.sh` →
`gsv:~/.agent/hunt-lab/map2d/` → `http://gsv.local:8800/hunt-lab/map2d/#bundle=<name>` (scripts under `v/<stamp>/`).
Checks: `node proto/map2d/shots.mjs <jobs.json>` (headless chrome-headless-shell, SwiftShader); shots and job files in
`gsv:/data2/hunt-lab/map2d/shots/`. Scaffold bundle `gsv:/data2/hunt-lab/map2d/viewer-synth/` (100K rows, random
positions, real MONET thumbnails, two fake arriving collections) from `proto/map2d/tools/make_synth.py`.

- `bundle.js` every fetch (manifest, clusters, overview, tiles, leaf rows by paged binary search on
  `leaves.start.u64`, thumbnails by two range requests); `gl.js` drawing; `tiles.js` cache, scheduling, pictures;
  `main.js` camera, input, panel, controls, hash.
- Tile pyramid: a child tile is fetched only when the parent's records say the child is subdivided; coarse first,
  then nearest the centre; 6 requests in flight (4 on phones); requests for tiles that left the view are aborted;
  LRU eviction past 120 tiles (56 on phones), levels 0-1 kept. Deeper tiles depth-test over coarser ones, so a
  parent stays on screen until children arrive; the overview is drawn under everything.
- Pictures: a leaf whose pictures would be at least 12 CSS px gets its rows; each picture goes into a 128 px slot of a
  2048 px atlas page (4 pages desktop, 2 phone, LRU). Pictures are snapped to the free grid slot nearest their own
  position in the leaf (grid side ceil(sqrt(1.25 n))), so they do not overlap.

### Measured (fixture-2m, desktop 1280×800, dpr 1, headless SwiftShader on gsv, 2026-11-28)

- First view: 360,288 bytes in 6 requests, page ready ~0.9 s (233,649 of it is clusters.json).
- Zoom from the whole map to level 12 of 12 by wheel + two drags (~200 frames): 3.2 MB, 681 requests
  (tiles 1.92 MB, leaf rows 0.39 MB, thumbnails 0.60 MB). A step-by-step dive through 7 zooms to an over-full
  309-picture leaf: 6.5 MB, 2,945 requests (it loads pictures at each intermediate stop).
- Frame CPU (our JS per drawn frame): p50 1.5 ms, p95 15 ms. Frame interval p50 17 ms, p95 267 ms — the p95 is
  SwiftShader software GL doing texture uploads and mipmaps on the CPU; no GPU or real phone has been measured.
