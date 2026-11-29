# deploy: public static site + R2 data

Live (2026-11-29): https://enjalot.github.io/latent-space/ (3D map, MONET 104M by default; British Library by
`#world=world-v3-voronoi`) and https://enjalot.github.io/latent-space/hexmap/ (hexagon maps: MONET 103.6M with its
plus-8-collections toggle, and the British Library 1.08M; `#map=bl1m`). Each page links to the same data in the other. The site is public;
the repository is private.

> **Moved by the restructure (2026-11-29), for this folder:** the explanation pages (`story*`, `shapes`, `breach`,
> `gallery.css`, `story.css`, `membrane.js`, `surgery-view/`) left `visualizer/world3d/` for `experiments/explainers/`
> (never part of the site; `PAGES=story.html` no longer works), the viewer's harnesses went to `visualizer/world3d/tools/`
> (`build-pages.sh` excludes `tools`), `visualizer/text` is `experiments/text3d`, and every headless check finds
> Playwright through `tools/playwright.cjs` (`PLAYWRIGHT=<folder with node_modules/playwright-core>`; on gsv
> `python3 pipeline/settings.py world3d get playwright`). `check-site.mjs` now judges what is drawn by reading the WebGL frame
> back; screenshots are best effort (`notes`), because software GL needs minutes per screenshot on the 104M world.

The 3D page is a static page (no build step) that reads a lot of data by HTTP range. Publicly, the page goes on
GitHub Pages and the data on Cloudflare R2 (bucket `latent-craft`, `https://assets.latent.download/`, shared with
latent-craft, whose `docs/r2-operations.md` covers the bucket, tokens and cache rules).

| step | command | touches |
| --- | --- | --- |
| 1. what will be sent, what it costs | `uv run --with boto3 deploy/r2.py plan [--worlds …]` | nothing |
| 2. send the data | `uv run --with boto3 deploy/r2.py upload --publish` | R2 (resumable, never overwrites) |
| 3. check the bucket from outside | `uv run --with boto3 deploy/r2.py check` | reads public URLs |
| 4. build the site | `RELEASE=20261127a deploy/build-pages.sh` | `gsv:/data2/hunt-lab/pages-dist` |
| 5. check the site in a browser | `node deploy/check-site.mjs --live` (without `--live`: R2 answered from the LAN copy) | nothing |
| 6. publish the site | `deploy/publish-pages.sh --push` | `gh-pages` branch |

The hexagon map (`visualizer/hexmap/`, bundles `monet104-base` and `monet104-plus8`, `docs/hexmap-format.md`):

| step | command | touches |
| --- | --- | --- |
| plan | `uv run --with boto3 deploy/hexmap/r2.py plan monet104-base monet104-plus8 --data-root /data2/hunt-lab/hexmap --release hexmap-20261129a` | nothing |
| upload | same with `upload --publish` (resumable, never overwrites, immutable Cache-Control, `.gz`/`.gzm` stored as bytes) | R2 `hunt/hexmap-20261129a/` |
| verify | same with `verify`: GETs and range requests from outside on every file kind and every store, bytes compared with the local files | reads public URLs |
| build | `deploy/build-pages.sh` puts it at `/hexmap/` with a public `config.js` (`HEX_RELEASE`), and a link each way | `pages-dist` |
| check | `node deploy/check-hexmap.mjs` (build folder, live R2) or `--site` (the live site): every zoom rung, open water at 4 zooms, a book, a picture's information, the toggle, every map of the chooser, MONET thumbnails through the rewrite; fails on any 4xx/5xx | nothing |

Release `hunt/hexmap-20261129c/hexmap/` (current): the same three bundles re-baked with `baked-6` labels;
49,478 objects, 49,420 copied server-side from `hexmap-20261129b` and 58 uploaded (the re-baked `labels.json`,
manifests and their `.gz` copies). `hunt/hexmap-20261129b/` is superseded once the Pages build reading c is live
(deleting needs the owner's word). Release b:
49,478 objects, 20.18 GB (USD 0.30 a month). Made with `deploy/hexmap/r2.py release ... --from-release hexmap-20261129a`:
48,639 unchanged objects copied inside the bucket (CopyObject, metadata kept; 340 s) and 839 uploaded (2.35 GB: the
re-indexed manifests, the new `.gz` copies, the British Library bundle and store). `hunt/hexmap-20261129a/` (48,643 objects, 17.83 GB) was deleted on 2026-11-29 with the owner's word. Keys mirror `/hunt-lab/data/hexmap/`; MONET thumbnails come from the store already in the
bucket through the page's `rewrite`; the existing `latent_hunt_static_assets` cache rule covers `/hunt/`.
Build from committed state only: e.g.
`git worktree add --detach /data2/hunt-lab/pages-src HEAD`, then run the scripts there.

`export UV_CACHE_DIR=/data/cache/uv` first. Run long uploads under `systemd-run --user`.

- **Where the page looks:** `visualizer/world3d/config.js` (`DATA`, `MONET_THUMBS`, `SEARCH`). The LAN values are in the
  repo; `build-pages.sh` writes the public ones into the build. Search needs the SigLIP 2 service on gsv, so the public
  build hides it.
- **Keys:** `hunt/<release>/` mirrors `/hunt-lab/data/` (`cluster/<world>/…`, `cluster/proto-aux/…`). MONET thumbnails are the
  128 px store already in the bucket (`monet/thumbs/full-128-20260908a/shards/`); a MONET world sends `refs128/`
  (`deploy/refs128.py <world>`) instead of `refs/`. Objects are immutable (`max-age=31536000, immutable`): a rebuilt world
  means a new release name, and the old prefix can be deleted when no published site reads it.
- **Cloudflare cache rule:** `deploy/cloudflare_cache.py` shows the zone's cache rules and (`--apply`) adds
  `latent_hunt_static_assets`, which caches everything under `/hunt/` and respects the objects' Cache-Control. Added
  2026-11-27, next to latent-craft's `/monet/` rule.
- **Objects over 512 MB** (only the local-surgery world's own thumbnail blobs) need an exact-path cache bypass or
  re-sharding before that world is published; `r2.py plan` lists them.
