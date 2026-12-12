# visualizer/shufflesnap — companion gigapixel grid viewer

A companion pan-and-zoom photo grid viewer to [`visualizer/hexmap/`](../hexmap/). Every image in a collection (up to **103.5M individual MONET photos** on a `10,170 × 10,176` grid, or **903K representative TreeOfLife cells**) is packed edge-to-edge using ShuffleSnap while preserving local embedding neighborhoods.

Plain static ES modules (Canvas2D, no build step, no dependencies) that read a multi-level WebP image pyramid far out, switch smoothly to HTTP `Range` reads of native 128px/256px WebP shards near in, and resolve per-image metadata directly from the sibling HexMap bundle's `baked/info/` tables on tap.

## Datasets

Configured in [`config.js`](config.js):

- **MONET 104M** (`monet104m`, default hero view) — all 103,489,920 MONET photos packed into a 424-gigapixel 11-level WebP pyramid (`z=0..10`), switching to native 128px shard Range reads when zoomed in, with HexMap `info-1` metadata (`source collection`, `original URL`, `dimensions`, `aesthetic score`) and full-screen lightbox inspection.
- **TreeOfLife 233M** (`treeoflife233m`) — 903,430 representative organism cells with native 256px shard Range reads, taxonomy/source metadata, and high-res external image upgrade in full-screen view.

## Run locally

Serve this folder and `/hunt-lab/data/` with a static server that supports HTTP `Range` requests (such as `moonshine_range_server.py`, `npx http-server`, or Caddy; plain `python -m http.server` does not support `Range`).
